"""SQLite storage for organisations, keys, document types and usage. Holds no document data."""
import hashlib
import json
import os
import secrets
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import doctypes
from .accounts import Accounts, Proof

MODES = ("test", "live")

DEFAULT_PLAN_LIMIT = 1000
WIDGET_TOKEN_MINUTES = 15
WIDGET_TOKEN_USES = 10
MAX_WIDGET_TOKENS = 10_000  # for each API key at once

# One tuple of statements per schema version. Never change one that has shipped; add another.
MIGRATIONS = (
    # 1: Phase 1. "IF NOT EXISTS" because those databases carry no version number.
    (
        """CREATE TABLE IF NOT EXISTS organisations (
            id INTEGER PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS api_keys (
            id INTEGER PRIMARY KEY, org_id INTEGER NOT NULL REFERENCES organisations(id),
            mode TEXT NOT NULL CHECK (mode IN ('test', 'live')), hash TEXT NOT NULL UNIQUE,
            prefix TEXT NOT NULL, created_at TEXT NOT NULL, revoked_at TEXT)""",
        """CREATE TABLE IF NOT EXISTS document_types (
            org_id INTEGER NOT NULL REFERENCES organisations(id), key TEXT NOT NULL,
            current_version INTEGER NOT NULL, shadow INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (org_id, key))""",
        """CREATE TABLE IF NOT EXISTS document_type_versions (
            org_id INTEGER NOT NULL REFERENCES organisations(id), key TEXT NOT NULL, version INTEGER NOT NULL,
            definition TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY (org_id, key, version))""",
        """CREATE TRIGGER IF NOT EXISTS versions_no_update BEFORE UPDATE ON document_type_versions
            BEGIN SELECT RAISE(ABORT, 'versions are immutable'); END""",
        """CREATE TRIGGER IF NOT EXISTS versions_no_delete BEFORE DELETE ON document_type_versions
            BEGIN SELECT RAISE(ABORT, 'versions are immutable'); END""",
        """CREATE TABLE IF NOT EXISTS checks (
            id TEXT PRIMARY KEY, org_id INTEGER NOT NULL REFERENCES organisations(id),
            api_key_id INTEGER NOT NULL REFERENCES api_keys(id), mode TEXT NOT NULL, type_key TEXT NOT NULL,
            type_version INTEGER NOT NULL, model TEXT NOT NULL, route TEXT, verdict TEXT, reason_code TEXT,
            error_code TEXT, shadow INTEGER NOT NULL, duration_ms INTEGER NOT NULL, cost REAL NOT NULL,
            created_at TEXT NOT NULL)""",
        "CREATE INDEX IF NOT EXISTS checks_by_org ON checks (org_id, created_at)",
    ),
    # 2: the customer console.
    (
        f"ALTER TABLE organisations ADD COLUMN plan_limit INTEGER NOT NULL DEFAULT {DEFAULT_PLAN_LIMIT}",
        "ALTER TABLE organisations ADD COLUMN monthly_limit INTEGER",  # NULL: the same as plan_limit
        "ALTER TABLE api_keys ADD COLUMN name TEXT NOT NULL DEFAULT ''",
        "ALTER TABLE api_keys ADD COLUMN last_used_at TEXT",
        """CREATE TABLE users (
            id INTEGER PRIMARY KEY, org_id INTEGER NOT NULL REFERENCES organisations(id),
            email TEXT NOT NULL UNIQUE, name TEXT NOT NULL, password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('owner', 'member')), created_at TEXT NOT NULL,
            disabled_at TEXT)""",
        """CREATE TABLE sessions (
            hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), csrf TEXT NOT NULL,
            created_at TEXT NOT NULL, expires_at TEXT NOT NULL)""",
        """CREATE TABLE invites (
            id INTEGER PRIMARY KEY, hash TEXT NOT NULL UNIQUE,
            org_id INTEGER NOT NULL REFERENCES organisations(id), email TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('owner', 'member')), expires_at TEXT NOT NULL,
            used_at TEXT)""",
        """CREATE TABLE password_resets (
            hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), expires_at TEXT NOT NULL)""",
        """CREATE TABLE type_drafts (
            org_id INTEGER NOT NULL REFERENCES organisations(id), key TEXT NOT NULL,
            definition TEXT NOT NULL, updated_at TEXT NOT NULL, updated_by INTEGER REFERENCES users(id),
            PRIMARY KEY (org_id, key))""",
        # SQLite cannot drop NOT NULL, so checks is rebuilt.
        """CREATE TABLE checks_new (
            id TEXT PRIMARY KEY, org_id INTEGER NOT NULL REFERENCES organisations(id),
            api_key_id INTEGER REFERENCES api_keys(id), mode TEXT NOT NULL, type_key TEXT NOT NULL,
            type_version INTEGER NOT NULL, model TEXT NOT NULL, route TEXT, verdict TEXT, reason_code TEXT,
            error_code TEXT, shadow INTEGER NOT NULL, duration_ms INTEGER NOT NULL, cost REAL NOT NULL,
            created_at TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'api' CHECK (source IN ('api', 'console')))""",
        """INSERT INTO checks_new SELECT id, org_id, api_key_id, mode, type_key, type_version, model, route,
            verdict, reason_code, error_code, shadow, duration_ms, cost, created_at, 'api' FROM checks""",
        "DROP TABLE checks",
        "ALTER TABLE checks_new RENAME TO checks",
        "CREATE INDEX checks_by_org ON checks (org_id, created_at)",
    ),
    # 3: the upload widget.
    (
        """CREATE TABLE widget_tokens (
            hash TEXT PRIMARY KEY, org_id INTEGER NOT NULL REFERENCES organisations(id),
            api_key_id INTEGER NOT NULL REFERENCES api_keys(id), type_key TEXT NOT NULL, origin TEXT NOT NULL,
            expires_at TEXT NOT NULL, uses_left INTEGER NOT NULL)""",
        "CREATE INDEX widget_tokens_by_expiry ON widget_tokens (expires_at)",
        "CREATE INDEX widget_tokens_by_key ON widget_tokens (api_key_id)",
        # SQLite cannot change a CHECK, so checks is rebuilt. widget_token has no foreign key: tokens are
        # deleted once they expire.
        """CREATE TABLE checks_new (
            id TEXT PRIMARY KEY, org_id INTEGER NOT NULL REFERENCES organisations(id),
            api_key_id INTEGER REFERENCES api_keys(id), mode TEXT NOT NULL, type_key TEXT NOT NULL,
            type_version INTEGER NOT NULL, model TEXT NOT NULL, route TEXT, verdict TEXT, reason_code TEXT,
            error_code TEXT, shadow INTEGER NOT NULL, duration_ms INTEGER NOT NULL, cost REAL NOT NULL,
            created_at TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'api' CHECK (source IN ('api', 'console', 'widget')),
            kept INTEGER NOT NULL DEFAULT 0, widget_token TEXT)""",
        """INSERT INTO checks_new (id, org_id, api_key_id, mode, type_key, type_version, model, route, verdict,
            reason_code, error_code, shadow, duration_ms, cost, created_at, source)
            SELECT id, org_id, api_key_id, mode, type_key, type_version, model, route, verdict,
            reason_code, error_code, shadow, duration_ms, cost, created_at, source FROM checks""",
        "DROP TABLE checks",
        "ALTER TABLE checks_new RENAME TO checks",
        "CREATE INDEX checks_by_org ON checks (org_id, created_at)",
    ),
    # 4: sign-in with Google and Microsoft. A user who only uses those has password_hash ''.
    (
        """CREATE TABLE identities (
            provider TEXT NOT NULL, subject TEXT NOT NULL, user_id INTEGER NOT NULL REFERENCES users(id),
            email TEXT NOT NULL, created_at TEXT NOT NULL,
            UNIQUE (provider, subject), UNIQUE (user_id, provider))""",
        # The one provider answer a session is waiting for, set once the person has proved who they are.
        "ALTER TABLE sessions ADD COLUMN connect_state TEXT",
        "ALTER TABLE sessions ADD COLUMN connect_until TEXT",
    ),
)


class LimitReached(Exception):
    """The organisation has used its checks for this month."""


class TokenInvalid(Exception):
    """The widget token is unknown or expired, or its API key was revoked."""


class TooManyTokens(Exception):
    """The API key has too many widget tokens that have not expired."""


class TokenUsedUp(Exception):
    """The widget token has no uses left."""


@dataclass(frozen=True)
class ApiKey:
    id: int | None  # None for a console test
    org_id: int
    mode: str


@dataclass(frozen=True)
class WidgetToken:
    hash: str
    key: ApiKey  # the key that asked for it
    type_key: str
    origin: str
    uses_left: int


@dataclass(frozen=True)
class StoredType:
    doc_type: doctypes.DocType
    version: int
    shadow: bool


def definition_json(t: doctypes.DocType) -> str:
    """How a definition is stored. Raises ValueError if it is not valid."""
    raw = {"name": t.name, "accept": list(t.accept), "reject": list(t.reject)}
    doctypes.validate(t.key, raw)
    return json.dumps(raw, sort_keys=True)


def _parse(key: str, definition: str) -> doctypes.DocType:
    return doctypes.validate(key, json.loads(definition))


def default_path() -> Path:
    return Path(os.environ.get("DOCCLASSIFY_DB") or "data/docclassify.db")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


class Store(Accounts):
    """One connection shared between threads, used by one of them at a time."""

    def __init__(self, path: Path | str):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=10)
        self._lock = threading.Lock()
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.execute("PRAGMA recursive_triggers=ON")  # without it, REPLACE skips versions_no_delete
        self._migrate()

    def _migrate(self) -> None:
        with self._write() as db:  # the version is read under the write lock, so only one process upgrades
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > len(MIGRATIONS):
                raise RuntimeError("The database is from a newer version of DocClassify")
            for statements in MIGRATIONS[version:]:
                for statement in statements:
                    db.execute(statement)
            db.execute(f"PRAGMA user_version = {len(MIGRATIONS)}")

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

    def create_key(self, org_id: int, mode: str, name: str = "", *, by: int | None = None,
                   proof: Proof | None = None) -> tuple[int, str]:
        """Return the key's id and the key itself, which cannot be recovered later."""
        if mode not in MODES:
            raise ValueError("The mode is test or live")
        self._require_org(org_id)
        key = f"dc_{mode}_{secrets.token_urlsafe(32)}"
        with self._write() as db:
            self._require_proven_owner(db, org_id, by, proof)
            row = db.execute("INSERT INTO api_keys (org_id, mode, hash, prefix, created_at, name) "
                             "VALUES (?, ?, ?, ?, ?, ?)", (org_id, mode, _hash(key), key[:12], _now(), name))
            return row.lastrowid, key

    def revoke_key(self, key_id: int, org_id: int | None = None, *, by: int | None = None) -> None:
        """Give org_id to limit this to that organisation's keys."""
        with self._write() as db:
            self._require_owner(db, org_id, by)
            done = db.execute("UPDATE api_keys SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL "
                              "AND org_id = COALESCE(?, org_id)", (_now(), key_id, org_id)).rowcount
        if not done:
            raise ValueError(f"No active key with id {key_id}")

    def keys(self, org_id: int) -> list[dict]:
        rows = self._rows("SELECT id, name, prefix, mode, created_at, last_used_at, revoked_at FROM api_keys "
                          "WHERE org_id = ? ORDER BY id DESC", (org_id,))
        names = ("id", "name", "prefix", "mode", "created_at", "last_used_at", "revoked_at")
        return [dict(zip(names, row)) for row in rows]

    def authenticate(self, key: str) -> ApiKey | None:
        rows = self._rows("SELECT id, org_id, mode, last_used_at FROM api_keys "
                          "WHERE hash = ? AND revoked_at IS NULL", (_hash(key),))
        if not rows:
            return None
        key_id, org_id, mode, last_used = rows[0]
        now = _now()
        if not last_used or last_used[:16] != now[:16]:  # at most one write a minute for each key
            with self._write() as db:
                db.execute("UPDATE api_keys SET last_used_at = ? WHERE id = ?", (now, key_id))
        return ApiKey(key_id, org_id, mode)

    def publish(self, org_id: int, types: dict[str, doctypes.DocType]) -> dict[str, int]:
        """Make these definitions current. An unchanged definition keeps its version."""
        self._require_org(org_id)
        definitions = {key: definition_json(replace(t, key=key)) for key, t in types.items()}
        with self._write() as db:
            return {key: self._publish(db, org_id, key, definition) for key, definition in definitions.items()}

    def _publish(self, db, org_id: int, key: str, definition: str) -> int:
        current = db.execute(
            "SELECT v.version, v.definition FROM document_types t JOIN document_type_versions v "
            "ON v.org_id = t.org_id AND v.key = t.key AND v.version = t.current_version "
            "WHERE t.org_id = ? AND t.key = ?", (org_id, key)).fetchone()
        if current and current[1] == definition:
            return current[0]
        version = current[0] + 1 if current else 1
        db.execute("INSERT INTO document_type_versions (org_id, key, version, definition, created_at) "
                   "VALUES (?, ?, ?, ?, ?)", (org_id, key, version, definition, _now()))
        db.execute("INSERT INTO document_types (org_id, key, current_version) VALUES (?, ?, ?) "
                   "ON CONFLICT (org_id, key) DO UPDATE SET current_version = excluded.current_version",
                   (org_id, key, version))
        return version

    def save_draft(self, org_id: int, t: doctypes.DocType, user_id: int | None, *, new: bool = False) -> None:
        """A draft that matches the published definition is no draft, so it is removed."""
        definition = definition_json(t)
        with self._write() as db:
            current = db.execute(
                "SELECT v.definition FROM document_types t JOIN document_type_versions v "
                "ON v.org_id = t.org_id AND v.key = t.key AND v.version = t.current_version "
                "WHERE t.org_id = ? AND t.key = ?", (org_id, t.key)).fetchone()
            if new and (current or db.execute("SELECT 1 FROM type_drafts WHERE org_id = ? AND key = ?",
                                              (org_id, t.key)).fetchone()):
                raise ValueError("You already have a document type with that key")
            if current and current[0] == definition:
                db.execute("DELETE FROM type_drafts WHERE org_id = ? AND key = ?", (org_id, t.key))
                return
            db.execute("INSERT INTO type_drafts (org_id, key, definition, updated_at, updated_by) "
                       "VALUES (?, ?, ?, ?, ?) ON CONFLICT (org_id, key) DO UPDATE SET "
                       "definition = excluded.definition, updated_at = excluded.updated_at, "
                       "updated_by = excluded.updated_by", (org_id, t.key, definition, _now(), user_id))

    def drafts(self, org_id: int) -> dict[str, doctypes.DocType]:
        rows = self._rows("SELECT key, definition FROM type_drafts WHERE org_id = ? ORDER BY key", (org_id,))
        return {key: _parse(key, definition) for key, definition in rows}

    def discard_draft(self, org_id: int, key: str) -> None:
        with self._write() as db:
            db.execute("DELETE FROM type_drafts WHERE org_id = ? AND key = ?", (org_id, key))

    def publish_draft(self, org_id: int, key: str, expected: doctypes.DocType) -> int | None:
        """Publish the draft if it is still the one the person was shown. Returns None if it is not."""
        with self._write() as db:
            row = db.execute("SELECT definition FROM type_drafts WHERE org_id = ? AND key = ?",
                             (org_id, key)).fetchone()
            if not row or row[0] != definition_json(expected):
                return None
            version = self._publish(db, org_id, key, row[0])
            db.execute("DELETE FROM type_drafts WHERE org_id = ? AND key = ?", (org_id, key))
            return version

    def versions(self, org_id: int, key: str) -> list[tuple[int, str, doctypes.DocType]]:
        """Newest first: (version, published at, definition)."""
        rows = self._rows("SELECT version, created_at, definition FROM document_type_versions "
                          "WHERE org_id = ? AND key = ? ORDER BY version DESC", (org_id, key))
        return [(version, at, _parse(key, definition)) for version, at, definition in rows]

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
        return {key: StoredType(_parse(key, definition), version, bool(shadow))
                for key, version, shadow, definition in rows}

    def limits(self, org_id: int) -> tuple[int, int | None, int]:
        """(plan limit, the owner's own limit or None, the limit that applies)."""
        plan, own = self._rows("SELECT plan_limit, monthly_limit FROM organisations WHERE id = ?", (org_id,))[0]
        return plan, own, plan if own is None else min(own, plan)

    def set_plan_limit(self, org_id: int, limit: int) -> None:
        if not 0 <= limit <= 10**12:
            raise ValueError("A limit is a whole number, 0 or more")
        self._require_org(org_id)
        with self._write() as db:
            db.execute("UPDATE organisations SET plan_limit = ? WHERE id = ?", (limit, org_id))

    def set_monthly_limit(self, org_id: int, limit: int | None, *, by: int | None = None) -> None:
        """None means the same as the plan limit."""
        with self._write() as db:
            self._require_owner(db, org_id, by)
            plan = db.execute("SELECT plan_limit FROM organisations WHERE id = ?", (org_id,)).fetchone()[0]
            if limit is not None and not 0 <= limit <= plan:
                raise ValueError(f"Choose a number from 0 to {plan}, the limit of your plan")
            db.execute("UPDATE organisations SET monthly_limit = ? WHERE id = ?", (limit, org_id))

    def checks_this_month(self, org_id: int) -> int:
        return self._rows("SELECT COUNT(*) FROM checks WHERE org_id = ? AND created_at >= ?",
                          (org_id, _now()[:7]))[0][0]

    def has_console_checks(self, org_id: int) -> bool:
        return bool(self._rows("SELECT 1 FROM checks WHERE org_id = ? AND source = 'console' LIMIT 1", (org_id,)))

    def begin_check(self, *, check_id: str, key: ApiKey, type_key: str, type_version: int, model: str,
                    shadow: bool, source: str = "api", widget_token: str | None = None) -> None:
        """Record the check before doing it, so a crash or forced stop cannot lose it.

        Raises LimitReached, and with `widget_token` (its hash) TokenInvalid or TokenUsedUp. Counting and
        recording share one transaction, so checks arriving together cannot pass a limit.
        """
        with self._write() as db:
            now = _now()
            if widget_token:
                token = db.execute(
                    "SELECT t.uses_left FROM widget_tokens t JOIN api_keys k ON k.id = t.api_key_id "
                    "WHERE t.hash = ? AND t.expires_at > ? AND k.revoked_at IS NULL",
                    (widget_token, now)).fetchone()
                if not token:
                    raise TokenInvalid
                if token[0] < 1:
                    raise TokenUsedUp
            over = db.execute(
                "SELECT (SELECT COUNT(*) FROM checks WHERE org_id = o.id AND created_at >= ?) "
                ">= MIN(COALESCE(o.monthly_limit, o.plan_limit), o.plan_limit) "
                "FROM organisations o WHERE o.id = ?", (now[:7], key.org_id)).fetchone()[0]
            if over:
                raise LimitReached
            if widget_token:
                db.execute("UPDATE widget_tokens SET uses_left = uses_left - 1 WHERE hash = ?", (widget_token,))
            db.execute("INSERT INTO checks (id, org_id, api_key_id, mode, type_key, type_version, model, "
                       "error_code, shadow, duration_ms, cost, created_at, source, widget_token) "
                       "VALUES (?, ?, ?, ?, ?, ?, ?, 'incomplete', ?, 0, 0, ?, ?, ?)",
                       (check_id, key.org_id, key.id, key.mode, type_key, type_version, model, int(shadow), now,
                        source, widget_token))

    def create_widget_token(self, key: ApiKey, type_key: str, origin: str) -> tuple[str, str]:
        """Return the token, which is stored only as a hash, and when it expires. Raises TooManyTokens."""
        token = f"dcw_{secrets.token_urlsafe(32)}"
        expires = datetime.now(timezone.utc) + timedelta(minutes=WIDGET_TOKEN_MINUTES)
        expires_at = expires.isoformat(timespec="milliseconds")
        with self._write() as db:
            db.execute("DELETE FROM widget_tokens WHERE expires_at <= ?", (_now(),))
            if db.execute("SELECT COUNT(*) FROM widget_tokens WHERE api_key_id = ?",
                          (key.id,)).fetchone()[0] >= MAX_WIDGET_TOKENS:
                raise TooManyTokens
            db.execute("INSERT INTO widget_tokens (hash, org_id, api_key_id, type_key, origin, expires_at, "
                       "uses_left) VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (_hash(token), key.org_id, key.id, type_key, origin, expires_at, WIDGET_TOKEN_USES))
        return token, expires_at

    def widget_token(self, token: str) -> WidgetToken | None:
        """A token that has not expired and whose key is not revoked, even if it has no uses left."""
        rows = self._rows(
            "SELECT t.hash, k.id, k.org_id, k.mode, t.type_key, t.origin, t.uses_left FROM widget_tokens t "
            "JOIN api_keys k ON k.id = t.api_key_id "
            "WHERE t.hash = ? AND t.expires_at > ? AND k.revoked_at IS NULL", (_hash(token), _now()))
        if not rows:
            return None
        token_hash, key_id, org_id, mode, type_key, origin, uses_left = rows[0]
        return WidgetToken(token_hash, ApiKey(key_id, org_id, mode), type_key, origin, uses_left)

    def keep_check(self, check_id: str, widget_token: str) -> bool:
        """The person was warned and used the file anyway. Only for a check made with this token."""
        with self._write() as db:
            return bool(db.execute("UPDATE checks SET kept = 1 WHERE id = ? AND widget_token = ? "
                                   "AND verdict = 'no_match' AND shadow = 0",
                                   (check_id, widget_token)).rowcount)

    def check_record(self, org_id: int, mode: str, check_id: str) -> dict | None:
        names = ("id", "mode", "expected_type", "type_version", "source", "shadow", "verdict", "reason_code",
                 "error_code", "kept", "created_at")
        rows = self._rows(
            "SELECT id, mode, type_key, type_version, source, shadow, verdict, reason_code, error_code, kept, "
            "created_at FROM checks WHERE id = ? AND org_id = ? AND mode = ?", (check_id, org_id, mode))
        return dict(zip(names, rows[0])) if rows else None

    def month_usage(self, org_id: int, month: str) -> list[dict]:
        """Counts for one UTC month (YYYY-MM). The channel is live or test for the API,
        and otherwise the source: widget or console."""
        rows = self._rows(
            "SELECT substr(created_at, 1, 10), type_key, CASE source WHEN 'api' THEN mode ELSE source END, "
            "COALESCE(verdict, error_code), COUNT(*) FROM checks WHERE org_id = ? AND created_at >= ? "
            "AND created_at < ? GROUP BY 1, 2, 3, 4 ORDER BY 1, 2, 3, 4",
            (org_id, month, month + "~"))  # "~" sorts after every day of the month
        names = ("date", "type", "channel", "result", "count")
        return [dict(zip(names, row)) for row in rows]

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
