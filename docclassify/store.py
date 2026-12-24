"""SQLite storage for organisations, keys, document types and usage. Holds no document data."""
import hashlib
import json
import os
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import doctypes

MODES = ("test", "live")

SCHEMA = """
CREATE TABLE IF NOT EXISTS organisations (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS api_keys (
    id INTEGER PRIMARY KEY, org_id INTEGER NOT NULL REFERENCES organisations(id),
    mode TEXT NOT NULL CHECK (mode IN ('test', 'live')), hash TEXT NOT NULL UNIQUE,
    prefix TEXT NOT NULL, created_at TEXT NOT NULL, revoked_at TEXT);
CREATE TABLE IF NOT EXISTS document_types (
    org_id INTEGER NOT NULL REFERENCES organisations(id), key TEXT NOT NULL,
    current_version INTEGER NOT NULL, shadow INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (org_id, key));
CREATE TABLE IF NOT EXISTS document_type_versions (
    org_id INTEGER NOT NULL REFERENCES organisations(id), key TEXT NOT NULL, version INTEGER NOT NULL,
    definition TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY (org_id, key, version));
CREATE TRIGGER IF NOT EXISTS versions_no_update BEFORE UPDATE ON document_type_versions
    BEGIN SELECT RAISE(ABORT, 'versions are immutable'); END;
CREATE TRIGGER IF NOT EXISTS versions_no_delete BEFORE DELETE ON document_type_versions
    BEGIN SELECT RAISE(ABORT, 'versions are immutable'); END;
CREATE TABLE IF NOT EXISTS checks (
    id TEXT PRIMARY KEY, org_id INTEGER NOT NULL REFERENCES organisations(id),
    api_key_id INTEGER NOT NULL REFERENCES api_keys(id), mode TEXT NOT NULL, type_key TEXT NOT NULL,
    type_version INTEGER NOT NULL, model TEXT NOT NULL, route TEXT, verdict TEXT, reason_code TEXT,
    error_code TEXT, shadow INTEGER NOT NULL, duration_ms INTEGER NOT NULL, cost REAL NOT NULL,
    created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS checks_by_org ON checks (org_id, created_at);
"""


@dataclass(frozen=True)
class ApiKey:
    id: int
    org_id: int
    mode: str


@dataclass(frozen=True)
class StoredType:
    doc_type: doctypes.DocType
    version: int
    shadow: bool


def default_path() -> Path:
    return Path(os.environ.get("DOCCLASSIFY_DB") or "data/docclassify.db")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


class Store:
    """One connection shared between threads, used by one of them at a time."""

    def __init__(self, path: Path | str):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
        self._lock = threading.Lock()
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.execute("PRAGMA recursive_triggers=ON")  # without it, REPLACE skips versions_no_delete
        self._db.executescript(SCHEMA)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @contextmanager
    def _write(self):
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                yield self._db
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise

    def _rows(self, sql: str, parameters: tuple = ()) -> list[tuple]:
        with self._lock:
            return self._db.execute(sql, parameters).fetchall()

    def _require_org(self, org_id: int) -> None:
        if not self._rows("SELECT 1 FROM organisations WHERE id = ?", (org_id,)):
            raise ValueError(f"No organisation with id {org_id}")

    def create_org(self, name: str) -> int:
        if not name.strip():
            raise ValueError("An organisation needs a name")
        with self._write() as db:
            return db.execute("INSERT INTO organisations (name, created_at) VALUES (?, ?)",
                              (name.strip(), _now())).lastrowid

    def create_key(self, org_id: int, mode: str) -> tuple[int, str]:
        """Return the key's id and the key itself, which cannot be recovered later."""
        if mode not in MODES:
            raise ValueError("The mode is test or live")
        self._require_org(org_id)
        key = f"dc_{mode}_{secrets.token_urlsafe(32)}"
        with self._write() as db:
            row = db.execute("INSERT INTO api_keys (org_id, mode, hash, prefix, created_at) VALUES (?, ?, ?, ?, ?)",
                             (org_id, mode, _hash(key), key[:12], _now()))
            return row.lastrowid, key

    def revoke_key(self, key_id: int) -> None:
        with self._write() as db:
            done = db.execute("UPDATE api_keys SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
                              (_now(), key_id)).rowcount
        if not done:
            raise ValueError(f"No active key with id {key_id}")

    def authenticate(self, key: str) -> ApiKey | None:
        rows = self._rows("SELECT id, org_id, mode FROM api_keys WHERE hash = ? AND revoked_at IS NULL",
                          (_hash(key),))
        return ApiKey(*rows[0]) if rows else None

    def publish(self, org_id: int, types: dict[str, doctypes.DocType]) -> dict[str, int]:
        """Make these definitions current. An unchanged definition keeps its version."""
        self._require_org(org_id)
        definitions = {}
        for key, t in types.items():
            raw = {"name": t.name, "accept": list(t.accept), "reject": list(t.reject)}
            doctypes.validate(key, raw)
            definitions[key] = json.dumps(raw, sort_keys=True)
        versions = {}
        with self._write() as db:
            for key, definition in definitions.items():
                current = db.execute(
                    "SELECT v.version, v.definition FROM document_types t JOIN document_type_versions v "
                    "ON v.org_id = t.org_id AND v.key = t.key AND v.version = t.current_version "
                    "WHERE t.org_id = ? AND t.key = ?", (org_id, key)).fetchone()
                if current and current[1] == definition:
                    versions[key] = current[0]
                    continue
                versions[key] = current[0] + 1 if current else 1
                db.execute("INSERT INTO document_type_versions (org_id, key, version, definition, created_at) "
                           "VALUES (?, ?, ?, ?, ?)", (org_id, key, versions[key], definition, _now()))
                db.execute("INSERT INTO document_types (org_id, key, current_version) VALUES (?, ?, ?) "
                           "ON CONFLICT (org_id, key) DO UPDATE SET current_version = excluded.current_version",
                           (org_id, key, versions[key]))
        return versions

    def set_shadow(self, org_id: int, key: str, shadow: bool) -> None:
        with self._write() as db:
            done = db.execute("UPDATE document_types SET shadow = ? WHERE org_id = ? AND key = ?",
                              (int(shadow), org_id, key)).rowcount
        if not done:
            raise ValueError(f"Organisation {org_id} has no type {key!r}")

    def document_types(self, org_id: int) -> dict[str, StoredType]:
        rows = self._rows(
            "SELECT t.key, v.version, t.shadow, v.definition FROM document_types t "
            "JOIN document_type_versions v ON v.org_id = t.org_id AND v.key = t.key "
            "AND v.version = t.current_version WHERE t.org_id = ? ORDER BY t.key", (org_id,))
        return {key: StoredType(doctypes.validate(key, json.loads(definition)), version, bool(shadow))
                for key, version, shadow, definition in rows}

    def begin_check(self, *, check_id: str, key: ApiKey, type_key: str, type_version: int, model: str,
                    shadow: bool) -> None:
        """Record the check before doing it, so a crash or forced stop cannot lose it."""
        with self._write() as db:
            db.execute("INSERT INTO checks (id, org_id, api_key_id, mode, type_key, type_version, model, "
                       "error_code, shadow, duration_ms, cost, created_at) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?, 'incomplete', ?, 0, 0, ?)",
                       (check_id, key.org_id, key.id, key.mode, type_key, type_version, model, int(shadow), _now()))

    def finish_check(self, check_id: str, *, route: str | None, verdict: str | None, reason_code: str | None,
                     error_code: str | None, duration_ms: int, cost: float) -> None:
        with self._write() as db:
            db.execute("UPDATE checks SET route = ?, verdict = ?, reason_code = ?, error_code = ?, "
                       "duration_ms = ?, cost = ? WHERE id = ?",
                       (route, verdict, reason_code, error_code, duration_ms, cost, check_id))

    def usage(self, org_id: int) -> list[dict]:
        rows = self._rows(
            "SELECT mode, type_key, type_version, COALESCE(verdict, error_code), shadow, COUNT(*) FROM checks "
            "WHERE org_id = ? GROUP BY 1, 2, 3, 4, 5 ORDER BY 1, 2, 3, 4, 5", (org_id,))
        names = ("mode", "type", "version", "result", "shadow", "count")
        return [dict(zip(names, row)) for row in rows]
