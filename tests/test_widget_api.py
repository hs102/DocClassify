"""The server side of the upload widget: tokens, checks from a browser, CORS and reading a check back."""
import asyncio
import logging
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from docclassify import api, checks, files, models, store
from docclassify.store import MIGRATIONS, ApiKey, Store
from test_api import FILE_NAME, SECRET, World, error_of

ORIGIN = "https://portal.example"


@pytest.fixture
def world(tmp_path):
    world = World(tmp_path / "widget.db")
    yield world
    world.store.close()


def bearer(secret):
    return {"Authorization": f"Bearer {secret}"}


def ask_token(world, document_type="salary_slip", origin=ORIGIN, key=None):
    return world.http.post("/v1/widget-tokens", json={"document_type": document_type, "origin": origin},
                           headers=bearer(key or world.key))


def token_for(world, **kwargs):
    response = ask_token(world, **kwargs)
    assert response.status_code == 201, response.text
    return response.json()["token"]


def upload(world, token, origin=ORIGIN, data=SECRET.encode()):
    headers = bearer(token) | ({"Origin": origin} if origin else {})
    return world.http.post("/v1/widget/checks", files={"file": (FILE_NAME, data)}, headers=headers)


def keep(world, token, check_id, origin=ORIGIN):
    return world.http.post(f"/v1/widget/checks/{check_id}/keep", headers=bearer(token) | {"Origin": origin})


def read_check(world, check_id, key=None):
    return world.http.get(f"/v1/checks/{check_id}", headers=bearer(key or world.key))


def sql(world, statement, *parameters):
    db = sqlite3.connect(world.path)
    try:
        with db:
            return db.execute(statement, parameters).fetchall()
    finally:
        db.close()


def uses_left(world):
    [(left,)] = sql(world, "SELECT uses_left FROM widget_tokens")
    return left


def assert_cors(response):
    assert response.headers["access-control-allow-origin"] == "*"
    assert "access-control-allow-credentials" not in response.headers


def cors_error(response):
    assert_cors(response)
    return error_of(response)


def test_the_happy_path(world):
    before = datetime.now(timezone.utc)
    response = ask_token(world)
    assert response.status_code == 201
    body = response.json()
    assert set(body) == {"token", "expires_at", "shadow"}
    assert body["token"].startswith("dcw_") and body["shadow"] is False
    lasts = datetime.fromisoformat(body["expires_at"]) - before
    assert timedelta(minutes=14) < lasts <= timedelta(minutes=16)

    response = upload(world, body["token"])
    assert response.status_code == 200
    assert_cors(response)
    result = response.json()
    assert set(result) == {"id", "shadow", "verdict", "reason_code", "message"}
    assert (result["shadow"], result["verdict"], result["reason_code"]) == (False, "match", "type_match")
    assert result["message"]
    [record] = world.records()
    assert (record["id"], record["source"], record["api_key_id"], record["mode"], record["kept"]) == (
        result["id"], "widget", world.key_id, "test", 0)
    assert record["widget_token"] and record["widget_token"] != body["token"]
    assert uses_left(world) == 9
    assert [row["channel"] for row in world.store.month_usage(world.org, record["created_at"][:7])] == ["widget"]


def test_usage_channels(world):
    token = token_for(world)
    upload(world, token)
    world.check()
    world.store.begin_check(check_id="chk_console", key=ApiKey(None, world.org, "test"), type_key="salary_slip",
                            type_version=1, model="m", shadow=False, source="console")
    month = world.records()[0]["created_at"][:7]
    assert sorted(row["channel"] for row in world.store.month_usage(world.org, month)) == [
        "console", "test", "widget"]


@pytest.mark.parametrize("sent, stored", [
    ("https://portal.example", "https://portal.example"),
    ("HTTPS://Portal.Example", "https://portal.example"),
    ("https://portal.example:443", "https://portal.example"),
    ("https://portal.example:8443", "https://portal.example:8443"),
    ("http://localhost", "http://localhost"),
    ("http://localhost:80", "http://localhost"),
    ("http://LOCALHOST:3000", "http://localhost:3000"),
    ("http://127.0.0.1:8000", "http://127.0.0.1:8000"),
    ("http://[::1]:5000", "http://[::1]:5000"),
    ("http://[0:0:0:0:0:0:0:1]", "http://[::1]"),
])
def test_origins_are_normalised_as_a_browser_sends_them(world, sent, stored):
    token = token_for(world, origin=sent)
    assert sql(world, "SELECT origin FROM widget_tokens") == [(stored,)]
    assert upload(world, token, origin=stored).status_code == 200


@pytest.mark.parametrize("origin", [
    "", "null", "*", "portal.example", "//portal.example", "ftp://portal.example", "https://",
    "https://portal.example/", "https://portal.example/upload", "https://portal.example?a=1",
    "https://portal.example#a", "https://user@portal.example", "https://user:pass@portal.example",
    "http://portal.example", "http://localhost.example", "http://192.168.0.1", "https://portal.example:",
    "https://portal.example:0", "https://portal.example:99999", "https://portal.example:x",
    "https://portal example", " https://portal.example", "https://portal.example\n", "https://[nonsense]",
    "https://p\u00f6rtal.example", "https://*.portal.example", 5, None,
    "https://[::ffff:1.2.3.4]", f"https://{'a' * 300}.example",
])
def test_bad_origins_are_refused(world, origin):
    assert error_of(ask_token(world, origin=origin)) == (400, "invalid_request")
    assert sql(world, "SELECT * FROM widget_tokens") == []


@pytest.mark.parametrize("body", [
    b"", b"not json", b"[1]", b'"x"', b"\xff", b"{}", b'{"document_type": "salary_slip"}',
    b'{"origin": "https://portal.example"}', b'{"document_type": 1, "origin": "https://portal.example"}',
    b'{"document_type": "salary_slip", "origin": "https://portal.example", "uses": 99}',
    b"[" * 4000,
])
def test_malformed_token_requests(world, body):
    response = world.http.post("/v1/widget-tokens", content=body, headers=bearer(world.key))
    assert error_of(response) == (400, "invalid_request")


def test_other_token_errors(world):
    assert error_of(ask_token(world, document_type="nothing")) == (404, "unknown_document_type")
    assert error_of(ask_token(world, key="dc_test_wrong")) == (401, "invalid_api_key")
    response = world.http.post("/v1/widget-tokens", content=b" " * 4097, headers=bearer(world.key))
    assert error_of(response) == (413, "too_large")
    response = world.http.post("/v1/widget-tokens", content=iter([b"{}"]), headers=bearer(world.key))
    assert error_of(response) == (411, "length_required")
    assert "access-control-allow-origin" not in response.headers
    assert sql(world, "SELECT * FROM widget_tokens") == []


def test_a_key_revoked_while_a_token_request_arrives(world):
    request = world.http.build_request("POST", "/v1/widget-tokens",
                                       json={"document_type": "salary_slip", "origin": ORIGIN},
                                       headers=bearer(world.key))
    data = request.read()

    def body():
        yield data[:5]
        world.store.revoke_key(world.key_id)
        yield data[5:]

    response = world.http.post("/v1/widget-tokens", content=body(), headers=dict(request.headers))
    assert error_of(response) == (401, "invalid_api_key")
    assert sql(world, "SELECT * FROM widget_tokens") == []


@pytest.mark.parametrize("header", [None, "Bearer", "Bearer dcw_wrong", "Basic abc", "api key"])
def test_bad_tokens_are_refused(world, header):
    headers = {"Origin": ORIGIN}
    if header:
        headers["Authorization"] = f"Bearer {world.key}" if header == "api key" else header
    response = world.http.post("/v1/widget/checks", files={"file": ("a", b"x")}, headers=headers)
    assert cors_error(response) == (401, "invalid_token")
    assert cors_error(world.http.post("/v1/widget/checks/chk_x/keep", headers=headers)) == (401, "invalid_token")
    assert world.records() == []


def test_a_token_is_not_an_api_key(world):
    token = token_for(world)
    assert error_of(world.check(key=token)) == (401, "invalid_api_key")
    assert error_of(ask_token(world, key=token)) == (401, "invalid_api_key")


@pytest.mark.parametrize("origin", [None, "null", "https://evil.example", "https://portal.example:8443",
                                    "http://portal.example"])
def test_wrong_origin(world, origin):
    token = token_for(world)
    assert cors_error(upload(world, token, origin=origin)) == (403, "wrong_origin")
    assert world.records() == [] and uses_left(world) == 10


def raw_upload(world, headers):
    """Send only headers, and report whether the app tried to read the body."""
    sent, reads = [], []

    async def receive():
        reads.append(1)
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
             "scheme": "http", "path": "/v1/widget/checks", "raw_path": b"/v1/widget/checks", "query_string": b"",
             "root_path": "", "server": ("test", 80), "client": ("test", 1),
             "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()]}
    asyncio.run(world.app(scope, receive, send))
    assert (b"access-control-allow-origin", b"*") in sent[0]["headers"]
    return sent[0]["status"], bool(reads)


def test_refusals_come_before_the_body_is_read(world):
    good = {"authorization": f"Bearer {token_for(world)}", "origin": ORIGIN,
            "content-type": "multipart/form-data; boundary=x"}
    assert raw_upload(world, good | {"authorization": "Bearer dcw_no", "content-length": "10"}) == (401, False)
    assert raw_upload(world, good | {"origin": "https://evil.example", "content-length": "10"}) == (403, False)
    assert raw_upload(world, good) == (411, False)
    assert raw_upload(world, good | {"content-length": str(api.MAX_REQUEST_BYTES + 1)}) == (413, False)
    assert uses_left(world) == 10


def test_an_expired_token(world):
    token = token_for(world)
    check_id = upload(world, token).json()["id"]
    past = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(timespec="milliseconds")
    sql(world, "UPDATE widget_tokens SET expires_at = ?", past)
    assert cors_error(upload(world, token)) == (401, "invalid_token")
    assert cors_error(keep(world, token, check_id)) == (401, "invalid_token")
    assert len(world.records()) == 1
    token_for(world)  # making one clears out the expired ones
    assert len(sql(world, "SELECT * FROM widget_tokens")) == 1


def test_a_revoked_key_stops_its_tokens(world):
    token = token_for(world)
    world.store.revoke_key(world.key_id)
    assert cors_error(upload(world, token)) == (401, "invalid_token")
    assert world.records() == []


def arriving(world, token, meanwhile):
    """An upload where `meanwhile` happens after the token was accepted and before the body has arrived."""
    request = world.http.build_request("POST", "/v1/widget/checks", files={"file": (FILE_NAME, SECRET.encode())},
                                       headers=bearer(token) | {"Origin": ORIGIN})
    data = request.read()

    def body():
        yield data[:20]
        meanwhile()
        yield data[20:]

    return world.http.post("/v1/widget/checks", content=body(), headers=dict(request.headers))


def test_a_key_revoked_while_the_file_arrives(world):
    token = token_for(world)
    response = arriving(world, token, lambda: world.store.revoke_key(world.key_id))
    assert cors_error(response) == (401, "invalid_token")
    assert world.records() == [] and uses_left(world) == 10


def test_ten_uses(world):
    token = token_for(world)
    assert [upload(world, token).status_code for _ in range(10)] == [200] * 10
    assert cors_error(upload(world, token)) == (429, "token_used_up")
    assert len(world.records()) == 10 and uses_left(world) == 0


def test_concurrent_uses_stop_at_ten(tmp_path, monkeypatch):
    for name in ("CHECKS_PER_ORG", "WIDGET_CHECKS_PER_ORG", "WIDGET_UPLOADS_PER_ORG", "WIDGET_UPLOADS_PER_TOKEN"):
        monkeypatch.setattr(checks, f"MAX_{name}", 100)
    world = World(tmp_path / "many.db")
    token = token_for(world)
    together = threading.Barrier(16)

    def one(_):
        return arriving(world, token, lambda: together.wait(20)).status_code

    with ThreadPoolExecutor(16) as pool:
        statuses = sorted(pool.map(one, range(16)))
    assert statuses == [200] * 10 + [429] * 6
    assert len(world.records()) == 10 and uses_left(world) == 0
    world.store.close()


def test_the_monthly_limit_takes_no_use(world):
    token = token_for(world)
    world.store.set_plan_limit(world.org, 0)
    assert cors_error(upload(world, token)) == (429, "monthly_limit_reached")
    assert world.records() == [] and uses_left(world) == 10


def test_slots_are_shared_with_the_api(world, monkeypatch):
    monkeypatch.setattr(checks, "MAX_CHECKS_PER_ORG", 0)
    world.app = api.create_app(world.store, world.reader, world.client, "fake/model")
    world.http = TestClient(world.app)
    assert cors_error(upload(world, token_for(world))) == (429, "too_many_requests")
    assert uses_left(world) == 10


@pytest.mark.parametrize("problem, column, value", [
    (None, "verdict", "no_match"),
    (files.UnreadableFile("locked"), "error_code", "locked"),
    ("model", "error_code", "model_unavailable"),
])
def test_shadow_mode(world, problem, column, value):
    world.store.set_shadow(world.org, "salary_slip", True)
    world.client.accept, world.client.kind = 0.01, "utility_bill"
    if problem == "model":
        world.client.error = models.ModelError("down")
    else:
        world.reader.error = problem
    assert ask_token(world).json()["shadow"] is True
    response = upload(world, token_for(world))
    assert response.status_code == 200
    body = response.json()
    assert body == {"id": body["id"], "shadow": True, "verdict": None, "reason_code": None, "message": None}
    [record] = world.records()
    assert record["shadow"] == 1 and record[column] == value
    seen = read_check(world, body["id"]).json()
    assert (seen["shadow"], seen["verdict"], seen["reason_code"]) == (True, None, None)


@pytest.mark.parametrize("code", ["blank", "locked", "unsupported"])
def test_file_errors(world, code):
    world.reader.error = files.UnreadableFile(code)
    assert cors_error(upload(world, token_for(world))) == (422, code)
    assert world.records()[0]["error_code"] == code and uses_left(world) == 9


@pytest.mark.parametrize("parts", [
    {"files": {"other": ("a", b"x")}},
    {"files": {"file": ("a", b"x")}, "data": {"expected_type": "passport"}},
    {"files": [("file", ("a", b"x")), ("file", ("b", b"y"))]},
    {"data": {"file": "x"}},
    {"json": {"file": "x"}},
])
def test_only_one_part_called_file(world, parts):
    headers = bearer(token_for(world)) | {"Origin": ORIGIN}
    assert cors_error(world.http.post("/v1/widget/checks", headers=headers, **parts)) == (400, "invalid_request")
    assert world.records() == [] and uses_left(world) == 10


def test_a_crash_is_a_bare_500_with_cors_headers(world, monkeypatch, caplog):
    token = token_for(world)

    def explode(*args):
        raise RuntimeError(SECRET)

    monkeypatch.setattr(world.store, "document_types", explode)
    with caplog.at_level(logging.DEBUG):
        response = upload(world, token)
    assert cors_error(response) == (500, "internal_error")
    assert SECRET not in response.text + caplog.text and token not in caplog.text


@pytest.mark.parametrize("path", ["/v1/widget/checks", "/v1/widget/checks/chk_x/keep"])
def test_preflight(world, path):
    response = world.http.options(path, headers={"Origin": "https://any.example",
                                                 "Access-Control-Request-Method": "POST"})
    assert response.status_code == 204 and response.content == b""
    assert_cors(response)
    assert response.headers["access-control-allow-methods"] == "POST"
    assert response.headers["access-control-allow-headers"] == "Authorization"
    assert response.headers["access-control-max-age"] == "600"


def test_other_widget_errors_have_cors_headers(world):
    assert cors_error(world.http.get("/v1/widget/checks")) == (405, "method_not_allowed")
    assert cors_error(world.http.get("/v1/widget/nothing")) == (404, "not_found")


def test_no_cors_headers_anywhere_else(world):
    origin = {"Origin": ORIGIN}
    check_id = world.check().json()["id"]
    for response in (world.http.options("/v1/checks", headers=origin),
                     world.http.post("/v1/checks", headers=origin),
                     world.http.options("/v1/widget-tokens", headers=origin),
                     world.http.get(f"/v1/checks/{check_id}", headers=bearer(world.key) | origin),
                     ask_token(world), world.check(), world.http.get("/health", headers=origin)):
        assert not [name for name in response.headers if name.startswith("access-control")]


def test_keep(world):
    token, other = token_for(world), token_for(world)
    good = upload(world, token).json()["id"]
    assert cors_error(keep(world, token, good)) == (404, "not_found")  # there was no warning to ignore
    world.client.accept = 0.01
    check_id = upload(world, token).json()["id"]
    api_check = world.check().json()["id"]
    for refused in (keep(world, other, check_id), keep(world, token, api_check), keep(world, token, "chk_none")):
        assert cors_error(refused) == (404, "not_found")
    assert cors_error(keep(world, token, check_id, origin="https://evil.example")) == (403, "wrong_origin")
    assert {r["kept"] for r in world.records()} == {0}
    for _ in range(2):
        response = keep(world, token, check_id)
        assert response.status_code == 204 and response.content == b""
        assert_cors(response)
    assert {r["id"]: r["kept"] for r in world.records()} == {good: 0, check_id: 1, api_check: 0}
    assert read_check(world, check_id).json()["kept"] is True


def test_keep_after_the_uses_run_out(world):
    token = token_for(world)
    world.client.accept = 0.01
    check_id = [upload(world, token).json()["id"] for _ in range(10)][-1]
    assert keep(world, token, check_id).status_code == 204


def test_reading_a_check(world):
    check_id = upload(world, token_for(world)).json()["id"]
    response = read_check(world, check_id)
    assert response.status_code == 200
    body = response.json()
    assert body == {"id": check_id, "mode": "test", "expected_type": "salary_slip", "type_version": 1,
                    "source": "widget", "shadow": False, "verdict": "match", "reason_code": "type_match",
                    "error_code": None, "kept": False, "created_at": world.records()[0]["created_at"]}
    assert body["shadow"] is False and body["kept"] is False
    assert read_check(world, world.check().json()["id"]).json()["source"] == "api"


def test_reading_a_check_across_organisation_and_mode(world):
    check_id = world.check().json()["id"]
    _, live = world.store.create_key(world.org, "live")
    other = world.store.create_org("Other")
    _, theirs = world.store.create_key(other, "test")
    for key in (live, theirs):
        assert error_of(read_check(world, check_id, key=key)) == (404, "not_found")
    assert error_of(read_check(world, "chk_none")) == (404, "not_found")
    assert error_of(read_check(world, check_id, key="dc_test_wrong")) == (401, "invalid_api_key")


def test_a_running_check_is_incomplete(world):
    world.store.begin_check(check_id="chk_running", key=ApiKey(world.key_id, world.org, "test"),
                            type_key="salary_slip", type_version=1, model="m", shadow=False)
    assert read_check(world, "chk_running").json()["error_code"] == "incomplete"


def test_nothing_secret_is_stored_or_logged(world, caplog):
    with caplog.at_level(logging.DEBUG):
        token = token_for(world)
        check_id = upload(world, token).json()["id"]
        keep(world, token, check_id)
    world.store.close()
    stored = b"".join(p.read_bytes() for p in world.path.parent.iterdir())
    for secret in (token, token[4:], world.key, SECRET, FILE_NAME):
        assert secret.encode() not in stored
        assert secret not in caplog.text


def test_the_script(world, tmp_path, monkeypatch):
    script = tmp_path / "widget.js"
    script.write_bytes(b"console.log(1);\n")
    monkeypatch.setattr(api, "WIDGET_JS", script)
    http = TestClient(api.create_app(world.store, world.reader, world.client, "fake/model"))
    response = http.get("/widget.js")
    assert response.status_code == 200 and response.content == b"console.log(1);\n"
    assert response.headers["content-type"].split(";")[0] == "text/javascript"
    assert response.headers["cache-control"] == "public, max-age=3600"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_a_missing_script(world, tmp_path, monkeypatch):
    monkeypatch.setattr(api, "WIDGET_JS", tmp_path / "none.js")
    http = TestClient(api.create_app(world.store, world.reader, world.client, "fake/model"))
    assert error_of(http.get("/widget.js", headers={"Accept": "text/html"})) == (404, "not_found")


def test_a_version_2_database_keeps_its_checks(tmp_path):
    path = tmp_path / "v2.db"
    db = sqlite3.connect(path)
    for statement in [*MIGRATIONS[0], *MIGRATIONS[1]]:
        db.execute(statement)
    db.execute("PRAGMA user_version = 2")
    db.execute("INSERT INTO organisations (id, name, created_at) VALUES (1, 'Old', 'then')")
    db.execute("INSERT INTO api_keys (id, org_id, mode, hash, prefix, created_at) "
               "VALUES (2, 1, 'live', 'h', 'p', 'then')")
    rows = [("chk_a", 1, 2, "live", "slip", 1, "m", "text", "match", "type_match", None, 0, 12, 0.5, "t1", "api"),
            ("chk_b", 1, None, "test", "slip", 0, "m", None, None, None, "blank", 1, 3, 0.0, "t2", "console")]
    db.executemany(f"INSERT INTO checks VALUES ({', '.join('?' * 16)})", rows)
    db.commit()
    db.close()
    Store(path).close()
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (len(MIGRATIONS),)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
        assert db.execute("SELECT * FROM checks ORDER BY id").fetchall() == [(*row, 0, None) for row in rows]
        assert db.execute("SELECT 1 FROM sqlite_master WHERE type = 'index' AND name = 'checks_by_org'").fetchone()
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("UPDATE checks SET source = 'other'")


def limited(world, monkeypatch, **limits):
    for name, value in limits.items():
        monkeypatch.setattr(checks, name, value)
    world.app = api.create_app(world.store, world.reader, world.client, "fake/model")
    world.http = TestClient(world.app, raise_server_exceptions=False)


def test_a_slow_upload_does_not_hold_up_the_api(world, monkeypatch):
    limited(world, monkeypatch, MAX_CHECKS_PER_ORG=1)
    during = []
    assert arriving(world, token_for(world), lambda: during.append(world.check().status_code)).status_code == 200
    assert during == [200] and world.check().status_code == 200


def test_widget_checks_leave_places_for_the_api(world, monkeypatch):
    limited(world, monkeypatch, MAX_WIDGET_CHECKS_PER_ORG=0)
    assert cors_error(upload(world, token_for(world))) == (429, "too_many_requests")
    assert world.check().status_code == 200


@pytest.mark.parametrize("limit, same_token", [("MAX_WIDGET_UPLOADS_PER_TOKEN", True),
                                               ("MAX_WIDGET_UPLOADS_PER_ORG", False)])
def test_uploads_at_the_same_time_are_limited(world, monkeypatch, limit, same_token):
    limited(world, monkeypatch, **{limit: 1})
    token = token_for(world)
    second = token if same_token else token_for(world)
    during = []
    assert arriving(world, token, lambda: during.append(upload(world, second))).status_code == 200
    assert cors_error(during[0]) == (429, "too_many_requests")
    assert upload(world, second).status_code == 200


def test_a_used_up_token_is_refused_before_the_body_is_read(world):
    token, read = token_for(world), []
    sql(world, "UPDATE widget_tokens SET uses_left = 0")
    assert cors_error(arriving(world, token, lambda: read.append(1))) == (429, "token_used_up")
    assert not read


def test_a_key_has_a_limited_number_of_tokens(world, monkeypatch):
    monkeypatch.setattr(store, "MAX_WIDGET_TOKENS", 2)
    token_for(world), token_for(world)
    assert error_of(ask_token(world)) == (429, "too_many_requests")
    _, other = world.store.create_key(world.org, "live")
    assert ask_token(world, key=other).status_code == 201
    sql(world, "UPDATE widget_tokens SET expires_at = '2020'")
    assert ask_token(world).status_code == 201
