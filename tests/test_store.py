import sqlite3
from pathlib import Path

import pytest

from docclassify import admin, doctypes
from docclassify.store import Store

TOML = Path(__file__).parent.parent / "doctypes.toml"
TYPES = doctypes.load(TOML)


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path / "db" / "test.db")
    yield store
    store.close()


def test_key_is_stored_only_as_a_hash(store, tmp_path):
    org = store.create_org("Acme")
    key_id, key = store.create_key(org, "live")
    assert key.startswith("dc_live_") and len(key) > 40
    assert store.authenticate(key).org_id == org
    assert store.authenticate(key + "x") is None
    store.close()
    stored = b"".join(p.read_bytes() for p in (tmp_path / "db").iterdir())
    assert key.encode() not in stored and key[-32:].encode() not in stored


def test_revoked_keys_stop_working(store):
    key_id, key = store.create_key(store.create_org("Acme"), "test")
    store.revoke_key(key_id)
    assert store.authenticate(key) is None
    with pytest.raises(ValueError):
        store.revoke_key(key_id)


def test_publishing_makes_versions_only_for_changes(store):
    org = store.create_org("Acme")
    assert set(store.publish(org, TYPES).values()) == {1}
    assert set(store.publish(org, TYPES).values()) == {1}
    changed = doctypes.validate("passport", {"name": "passport", "accept": ["It is a passport."]})
    assert store.publish(org, {"passport": changed}) == {"passport": 2}
    assert store.document_types(org)["passport"].version == 2
    assert store.document_types(org)["salary_slip"].version == 1
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        with store._write() as db:
            db.execute("UPDATE document_type_versions SET definition = '{}'")


def test_organisations_see_only_their_own_types(store):
    one, two = store.create_org("One"), store.create_org("Two")
    store.publish(one, TYPES)
    assert store.document_types(two) == {}
    with pytest.raises(ValueError):
        store.set_shadow(two, "passport", True)
    assert store.usage(two) == []


@pytest.mark.parametrize("key, value", [
    ("Bad-Key", {"name": "x", "accept": ["y"]}),
    ("a" * 65, {"name": "x", "accept": ["y"]}),
    ("other", {"name": "x", "accept": ["y"]}),
    ("unreadable", {"name": "x", "accept": ["y"]}),
    ("ok", {"name": " ", "accept": ["y"]}),
    ("ok", {"accept": ["y"]}),
    ("ok", {"name": "x", "accept": []}),
    ("ok", {"name": "x", "accept": "not a list"}),
    ("ok", {"name": "x", "accept": [""]}),
    ("ok", {"name": "x", "accept": ["y"], "reject": [3]}),
])
def test_invalid_types_are_refused(key, value):
    with pytest.raises(ValueError):
        doctypes.validate(key, value)


def test_admin_commands(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DOCCLASSIFY_DB", str(tmp_path / "admin.db"))
    admin.main(["create-org", "Acme"])
    admin.main(["create-key", "1", "--mode", "test"])
    key = capsys.readouterr().out.split()[-1]
    admin.main(["publish", "1", str(TOML)])
    admin.main(["shadow", "1", "passport", "on"])
    admin.main(["usage", "1"])
    assert "passport: version 1" in capsys.readouterr().out
    store = Store(tmp_path / "admin.db")
    assert store.authenticate(key) and store.document_types(1)["passport"].shadow
    store.close()
    admin.main(["revoke-key", "1"])
    with pytest.raises(SystemExit, match="No organisation"):
        admin.main(["create-key", "9", "--mode", "test"])


@pytest.mark.parametrize("sql", [
    "UPDATE document_type_versions SET definition = 'x'",
    "DELETE FROM document_type_versions",
    "INSERT OR REPLACE INTO document_type_versions SELECT org_id, key, version, 'x', created_at "
    "FROM document_type_versions",
])
def test_published_versions_cannot_change(store, sql):
    org = store.create_org("Acme")
    store.publish(org, {"slip": doctypes.validate("slip", {"name": "slip", "accept": ["A payslip."]})})
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        store._db.execute(sql)
