"""Upgrading old databases, sign-in, sessions, resets, invites and the last owner."""
import logging
import sqlite3
import threading

import pytest

from console_world import BASE, PASSWORD, Browser, add_user
from docclassify import admin, api, auth
from docclassify.accounts import LastOwner
from docclassify.store import ApiKey, Store, _hash

PAST = "2000-01-01T00:00:00.000+00:00"
NOBODY = auth._NOBODY  # as shipped, before any test makes hashing cheap

# The schema as Phase 1 shipped it.
PHASE_1 = """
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
KEY = "dc_live_an-old-key"


def phase_1_database(path):
    db = sqlite3.connect(path)
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(PHASE_1)
    db.execute("INSERT INTO organisations VALUES (7, 'Old Co', ?)", (PAST,))
    db.execute("INSERT INTO api_keys VALUES (3, 7, 'live', ?, 'dc_live_an-o', ?, NULL)", (_hash(KEY), PAST))
    db.execute("INSERT INTO document_type_versions VALUES (7, 'slip', 1, ?, ?)",
               ('{"accept": ["A payslip."], "name": "slip", "reject": []}', PAST))
    db.execute("INSERT INTO document_types VALUES (7, 'slip', 1, 1)")
    db.execute("INSERT INTO checks VALUES ('chk_old', 7, 3, 'live', 'slip', 1, 'm', 'text', 'match', "
               "'type_match', NULL, 0, 12, 0.5, ?)", (PAST,))
    db.commit()
    db.close()


def test_a_phase_1_database_is_upgraded_without_losing_anything(tmp_path):
    path = tmp_path / "old.db"
    phase_1_database(path)
    with sqlite3.connect(path) as db:
        before = {table: db.execute(f"SELECT * FROM {table}").fetchall() for table in
                  ("organisations", "api_keys", "document_types", "document_type_versions", "checks")}
    Store(path).close()
    store = Store(path)  # opening it again changes nothing
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (4,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        for table, rows in before.items():
            columns = len(rows[0])
            assert [row[:columns] for row in db.execute(f"SELECT * FROM {table}")] == rows
        assert db.execute("SELECT source FROM checks").fetchall() == [("api",)]
    assert store.authenticate(KEY) == ApiKey(3, 7, "live")
    assert store.document_types(7)["slip"].shadow
    assert store.limits(7) == (1000, None, 1000)
    store.begin_check(check_id="chk_new", key=ApiKey(None, 7, "test"), type_key="slip", type_version=0,
                      model="m", shadow=False, source="console")
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        store._db.execute("DELETE FROM document_type_versions")
    store.close()


def test_a_database_from_a_newer_version_is_refused(tmp_path):
    with sqlite3.connect(tmp_path / "new.db") as db:
        db.execute("PRAGMA user_version = 99")
    with pytest.raises(RuntimeError, match="newer"):
        Store(tmp_path / "new.db")


def test_passwords_are_scrypt_with_stored_parameters():
    stored = auth.hash_password(PASSWORD)
    assert stored.split("$")[:4] == ["scrypt", "32768", "8", "3"] and PASSWORD not in stored
    assert stored != auth.hash_password(PASSWORD)  # salted
    assert auth.verify_password(PASSWORD, stored) and not auth.verify_password(PASSWORD + "x", stored)
    assert not auth.verify_password(PASSWORD, None)


def test_unknown_emails_cost_the_same_and_say_the_same(console, monkeypatch):
    monkeypatch.setattr(auth, "_NOBODY", NOBODY)
    calls = []
    real = auth._scrypt

    def spy(password, salt, n, r, p):
        calls.append((n, r, p))
        return real(password, salt, n, r, p)

    monkeypatch.setattr(auth, "_scrypt", spy)
    monkeypatch.setitem(auth.SCRYPT, "n", 2**15)
    console.sql("UPDATE users SET password_hash = ? WHERE email = 'owner@acme.test'",
                (auth.hash_password(PASSWORD),))
    calls.clear()
    wrong = console.browser().login("owner@acme.test", "wrong password here")
    unknown = console.browser().login("nobody@acme.test", "wrong password here")
    assert calls == [(2**15, 8, 3)] * 2
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.text.replace("owner@", "") == unknown.text.replace("nobody@", "")


def test_sign_in_sets_a_safe_cookie_and_a_new_session(console):
    browser = console.browser()
    response = browser.login(" OWNER@acme.test ")
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "path=/" in cookie
    assert "secure" not in cookie  # http on localhost
    first = browser.http.cookies["session"]
    assert first.encode() not in console.path.read_bytes()
    assert browser.login("owner@acme.test").status_code == 303
    assert browser.http.cookies["session"] != first
    assert console.store.session(first) is None
    assert browser.get("/login").headers["location"] == "/"


@pytest.mark.parametrize("base, secure", [
    ("https://docs.example.com", True), ("http://docs.example.com", True),
    ("http://localhost:8000", False), ("https://localhost", True),
])
def test_the_cookie_is_secure_except_on_local_http(console, base, secure):
    app = api.create_app(console.store, console.reader, console.client, "m", base)
    response = Browser(app, base).post("/login", {"email": "owner@acme.test", "password": PASSWORD})
    assert response.status_code == 303
    assert ("secure" in response.headers["set-cookie"].lower()) is secure


def test_sessions_expire_and_sign_out_ends_them(console):
    browser = console.owner()
    assert browser.get("/").status_code == 200
    expires, created = console.sql("SELECT expires_at, created_at FROM sessions")[0].values()
    assert expires[:10] > created[:10]
    console.sql("UPDATE sessions SET expires_at = ?", (PAST,))
    assert browser.get("/").headers["location"] == "/login"

    browser = console.owner()
    token = browser.http.cookies["session"]
    assert browser.post("/logout").headers["location"] == "/login"
    assert console.store.session(token) is None
    browser.http.cookies.set("session", token)
    assert browser.get("/").status_code == 303


def test_login_is_throttled_for_each_email(console):
    browser = console.browser()
    for _ in range(5):
        assert browser.login("owner@acme.test", "wrong password here").status_code == 401
    assert browser.login("owner@acme.test").status_code == 429
    assert browser.login("member@acme.test").status_code == 303


def test_login_is_throttled_for_each_address(console):
    browser = console.browser()
    for i in range(20):
        assert browser.login(f"guess{i}@acme.test", "wrong password here").status_code == 401
    assert browser.login("owner@acme.test").status_code == 429


def test_the_throttle_forgets_and_stays_small():
    now = [0.0]
    throttle = auth.Throttle(per_email=2, per_address=1000, window=10, size=50, clock=lambda: now[0])
    assert throttle.attempt("a", "x") and throttle.attempt("a", "x") and not throttle.attempt("a", "x")
    for i in range(500):
        throttle.attempt(f"{i}" * 500, f"address{i}")
    assert len(throttle) <= 2 * 3 * 50  # two kinds, three rows
    now[0] = 11
    assert throttle.attempt("a", "x")
    assert len(throttle) == 2 * 3  # the old tries are gone


def test_successful_logins_do_not_count(console):
    browser = console.browser()
    for _ in range(25):
        assert browser.login("owner@acme.test").status_code == 303


def test_password_reset(console):
    browser = console.owner()
    token = console.store.create_reset("OWNER@acme.test")
    visitor = console.browser()
    assert "owner@acme.test" in visitor.get(f"/reset/{token}").text
    assert visitor.post(f"/reset/{token}", {"password": "short"}).status_code == 400
    assert visitor.post(f"/reset/{token}", {"password": "a new long password"}).headers["location"] == "/login?reset=1"
    assert browser.get("/").status_code == 303  # every session ended
    assert visitor.get(f"/reset/{token}").status_code == 404
    assert visitor.post(f"/reset/{token}", {"password": "another long password"}).status_code == 404
    assert console.browser().login("owner@acme.test").status_code == 401
    assert console.browser().login("owner@acme.test", "a new long password").status_code == 303


def test_reset_links_expire(console):
    token = console.store.create_reset("owner@acme.test")
    console.sql("UPDATE password_resets SET expires_at = ?", (PAST,))
    assert console.browser().get(f"/reset/{token}").status_code == 404
    with pytest.raises(ValueError):
        console.store.create_reset("nobody@acme.test")


def test_disabling_someone_signs_them_out(console):
    member, owner = console.member(), console.owner()
    assert owner.get(f"/team/{console.member_id}/disable").status_code == 200
    assert owner.post(f"/team/{console.member_id}/disable").status_code == 303
    assert member.get("/").status_code == 303
    assert console.sql("SELECT * FROM sessions WHERE user_id = ?", (console.member_id,)) == []
    assert console.browser().login("member@acme.test").status_code == 401


def invite_link(response):
    assert response.status_code == 200, response.text
    return response.text.split(BASE)[1].split("<")[0]


def test_invite_creates_one_account_once(console):
    owner = console.owner()
    path = invite_link(owner.post("/team/invite", {"email": "New@acme.test", "role": "member", "password": PASSWORD}))
    token = path.rsplit("/", 1)[1]
    assert token.encode() not in console.path.read_bytes()
    visitor = console.browser()
    assert "Acme" in visitor.get(path).text and "new@acme.test" in visitor.get(path).text
    assert visitor.post(path, {"name": "Nia", "password": "short"}).status_code == 400
    assert visitor.post(path, {"name": "", "password": PASSWORD}).status_code == 400
    assert visitor.post(path, {"name": "Nia", "password": PASSWORD}).headers["location"] == "/"
    assert "Nia" in visitor.get("/").text
    [user] = console.sql("SELECT org_id, role FROM users WHERE email = 'new@acme.test'")
    assert user == {"org_id": console.org, "role": "member"}
    assert console.browser().get(path).status_code == 404
    assert console.browser().post(path, {"name": "Eve", "password": PASSWORD}).status_code == 404
    assert owner.post("/team/invite", {"email": "new@acme.test", "role": "member", "password": PASSWORD}).status_code == 400


def test_invites_expire_are_replaced_and_can_be_cancelled(console):
    first = console.store.create_invite(console.org, "a@acme.test", "member")
    second = console.store.create_invite(console.org, "a@acme.test", "member")
    assert console.store.invite(first) is None and console.store.invite(second)
    console.sql("UPDATE invites SET expires_at = ? WHERE used_at IS NULL", (PAST,))
    assert console.browser().get(f"/invite/{second}").status_code == 404
    with pytest.raises(ValueError):
        console.store.accept_invite(second, "A", "hash")

    third = console.store.create_invite(console.org, "a@acme.test", "member")
    [pending] = console.store.pending_invites(console.org)
    assert console.owner().post(f"/team/invites/{pending['id']}/cancel").status_code == 303
    assert console.store.invite(third) is None


def test_one_email_belongs_to_one_organisation(console):
    token = console.store.create_invite(console.other, "owner@acme.test", "owner")
    response = console.browser().post(f"/invite/{token}", {"name": "X", "password": PASSWORD})
    assert response.status_code == 400 and "already has an account" in response.text
    assert console.sql("SELECT org_id FROM users WHERE email = 'owner@acme.test'") == [{"org_id": console.org}]


def test_the_last_owner_stays(console):
    owner = console.owner()
    assert owner.post(f"/team/{console.owner_id}/role", {"role": "member", "password": PASSWORD}).status_code == 409
    assert owner.post(f"/team/{console.owner_id}/disable").status_code == 409
    with pytest.raises(LastOwner):
        console.store.disable_user(console.org, console.owner_id)
    assert owner.post(f"/team/{console.owner_id}/role", {"role": "owner", "password": PASSWORD}).status_code == 303
    assert owner.post(f"/team/{console.owner_id}/role", {"role": "boss", "password": PASSWORD}).status_code == 400
    assert owner.post(f"/team/{console.member_id}/role", {"role": "owner", "password": PASSWORD}).status_code == 303
    assert owner.post(f"/team/{console.owner_id}/role", {"role": "member", "password": PASSWORD}).status_code == 303
    assert owner.get("/team").status_code == 403


def test_a_disabled_owner_does_not_count(console):
    second = add_user(console.store, console.org, "second@acme.test")
    assert console.store.disable_user(console.org, second)
    with pytest.raises(LastOwner):
        console.store.set_role(console.org, console.owner_id, "member")


def test_nothing_secret_is_logged(console, caplog):
    with caplog.at_level(logging.DEBUG):
        token = console.store.create_invite(console.org, "b@acme.test", "member")
        browser = console.browser()
        browser.post(f"/invite/{token}", {"name": "B", "password": "a very secret passphrase"})
        browser.login("b@acme.test", "a very secret passphrase")
    ours = [r.getMessage() for r in caplog.records if not r.name.startswith("httpx")]
    assert not any("secret passphrase" in line or token in line for line in ours)


def test_the_access_log_hides_link_tokens(console):
    log = logging.getLogger("uvicorn.access")
    for path, shown in [("/invite/abc123", "/invite/[hidden]"), ("/reset/abc123?x=1", "/reset/[hidden]"),
                        ("/usage?month=2026-01", "/usage?month=2026-01")]:
        record = log.makeRecord(log.name, logging.INFO, "f", 1, '%s - "%s %s HTTP/%s" %d',
                                ("127.0.0.1:1", "GET", path, "1.1", 200), None)
        assert log.filter(record)
        assert shown in record.getMessage() and "abc123" not in record.getMessage()


def test_admin_commands_for_people(tmp_path, monkeypatch, capsys, quick_passwords):
    monkeypatch.setenv("DOCCLASSIFY_DB", str(tmp_path / "admin.db"))
    monkeypatch.setenv("DOCCLASSIFY_BASE_URL", "https://console.example.com/")
    admin.main(["create-org", "Acme"])
    admin.main(["invite", "1", "Boss@acme.test", "--role", "owner"])
    token = capsys.readouterr().out.strip().split("https://console.example.com/invite/")[1]
    store = Store(tmp_path / "admin.db")
    assert store.invite(token).role == "owner"
    store.accept_invite(token, "Boss", auth.hash_password(PASSWORD))
    admin.main(["reset-password", "boss@acme.test"])
    assert "https://console.example.com/reset/" in capsys.readouterr().out
    admin.main(["set-plan-limit", "1", "5000"])
    assert store.limits(1) == (5000, None, 5000)
    store.close()
    for bad in (["invite", "9", "a@b.test"], ["invite", "1", "nonsense"], ["reset-password", "no@b.test"],
                ["set-plan-limit", "1", "-1"], ["set-plan-limit", "9", "5"]):
        with pytest.raises(SystemExit):
            admin.main(bad)


def test_a_flood_of_logins_is_refused_not_queued(monkeypatch):
    monkeypatch.setattr(auth, "_WAITING", threading.BoundedSemaphore(1))
    assert auth._WAITING.acquire(blocking=False)
    with pytest.raises(auth.Busy):
        auth.verify_password("a password", None)
    auth._WAITING.release()
    assert auth.verify_password("a password", None) is False


@pytest.mark.parametrize("change", ["disable", "demote"])
def test_a_former_owner_cannot_return_through_an_invite(console, change):
    second = add_user(console.store, console.org, "second@acme.test")
    link = console.store.create_invite(console.org, "way-back@acme.test", "owner")
    kept = console.store.create_invite(console.other, "someone@other.test", "member")
    if change == "disable":
        assert console.store.disable_user(console.org, second)
    else:
        assert console.store.set_role(console.org, second, "member")
    assert console.store.invite(link) is None and console.store.invite(kept)


def test_disabled_members_can_be_enabled_again(console):
    owner = console.owner()
    owner.post(f"/team/{console.member_id}/disable")
    assert console.browser().login("member@acme.test").status_code == 401
    assert owner.post(f"/team/{console.other_id}/enable").status_code == 404
    assert owner.post(f"/team/{console.member_id}/enable", {"password": PASSWORD}).status_code == 303
    assert console.browser().login("member@acme.test").status_code == 303


def test_a_reset_lifts_the_login_block(console):
    visitor = console.browser()
    for _ in range(5):
        visitor.login("owner@acme.test", "wrong password")
    assert visitor.login("owner@acme.test").status_code == 429
    token = console.store.create_reset("owner@acme.test")
    assert visitor.post(f"/reset/{token}", {"password": "a new long password"}).status_code == 303
    assert visitor.login("owner@acme.test", "a new long password").status_code == 303


def test_a_flood_cannot_unblock_an_account():
    throttle = auth.Throttle(per_email=2, per_address=1000, size=20)
    assert [throttle.attempt("victim", "1.1.1.1") for _ in range(3)] == [True, True, False]
    for i in range(200):
        throttle.attempt(f"user{i}", f"2.2.2.{i}")
    assert not throttle.attempt("victim", "3.3.3.3")


def test_other_logins_never_reset_the_count():
    """Not even with one between every two guesses, whatever was tried before."""
    throttle = auth.Throttle(per_email=5, per_address=1000, size=500)
    guesses = 0
    for i in range(3000):
        throttle.attempt(f"user{i // 5}", f"2.2.{i // 250}.{i % 250}")
        if i % 10 == 0:
            guesses += throttle.attempt("victim", f"1.1.1.{i % 250}")
    assert guesses <= 5


def test_a_flood_rarely_blocks_anyone_else():
    throttle = auth.Throttle()
    for i in range(10_000):
        throttle.attempt(f"user{i // 5}", f"2.{i // 60_000}.{i // 250}.{i % 250}")
    assert sum(not throttle.attempt(f"real{i}", f"3.3.{i // 250}.{i % 250}") for i in range(1000)) <= 5


def test_an_ipv6_network_counts_as_one_address():
    throttle = auth.Throttle(per_email=100, per_address=2)
    assert [throttle.attempt(f"u{i}", f"2001:db8::{i}") for i in range(3)] == [True, True, False]
    assert throttle.attempt("u9", "2001:db8:0:1::1")


def test_https_cookie_is_tied_to_this_host(console):
    app = api.create_app(console.store, console.reader, console.client, "fake/model", "https://docs.example.com")
    response = Browser(app, "https://docs.example.com").login("owner@acme.test")
    assert response.headers["set-cookie"].startswith("__Host-session=")


@pytest.mark.parametrize("change", ["disable", "demote"])
def test_access_is_checked_again_after_the_form_arrives(console, change):
    """A form sent slowly must not outlive the sender's rights."""
    owner = console.owner()
    add_user(console.store, console.org, "second@acme.test")

    def body():
        yield f"csrf={owner.csrf}&email=way-back%40acme.test&".encode()
        if change == "disable":
            console.store.disable_user(console.org, console.owner_id)
        else:
            console.store.set_role(console.org, console.owner_id, "member")
        yield b"role=owner"

    length = len(f"csrf={owner.csrf}&email=way-back%40acme.test&role=owner")
    response = owner.http.post("/team/invite", content=body(), headers={
        "content-type": "application/x-www-form-urlencoded", "content-length": str(length)})
    assert response.status_code == 403
    assert console.store.pending_invites(console.org) == []
