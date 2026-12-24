import asyncio
import io
import json
import logging
import sqlite3
import tempfile
import threading
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from docclassify import api, doctypes, files, models, web
from docclassify.sandbox import Sandbox, SandboxError
from docclassify.store import Store

ROOT = Path(__file__).parent.parent
TYPES = doctypes.load(ROOT / "doctypes.toml")
SECRET = "SECRET-DOCUMENT-TEXT"
FILE_NAME = "secret-file-name.pdf"


class FakeReader:
    error = None
    closed = False

    def read(self, data):
        if self.error:
            raise self.error
        return files.Document(text=data.decode(errors="replace"))

    def close(self):
        self.closed = True


class FakeClient:
    def __init__(self):
        self.accept, self.reject, self.kind, self.error = 0.99, 0.01, "salary_slip", None
        self.calls = 0

    def ask(self, model, document, questions):
        self.calls += 1
        if self.error:
            raise self.error
        answers = {name: {"noul": self.accept if name.startswith("accept") else self.reject}
                   for name in questions if name != "kind"}
        return models.Answer(answers | {"kind": {"choice": self.kind}}, 0.1, 0.002)


class World:
    def __init__(self, path):
        self.path = path
        self.store = Store(path)
        self.reader, self.client = FakeReader(), FakeClient()
        self.org = self.store.create_org("Acme")
        self.store.publish(self.org, TYPES)
        self.key_id, self.key = self.store.create_key(self.org, "test")
        self.app = api.create_app(self.store, self.reader, self.client, "fake/model")
        self.http = TestClient(self.app, raise_server_exceptions=False)

    def check(self, expected="salary_slip", data=SECRET.encode(), key=None, **kwargs):
        return self.http.post("/v1/checks", data={"expected_type": expected},
                              files={"file": (FILE_NAME, data)},
                              headers={"Authorization": f"Bearer {key or self.key}"}, **kwargs)

    def records(self):
        with sqlite3.connect(self.path) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute("SELECT * FROM checks")]


@pytest.fixture
def world(tmp_path):
    world = World(tmp_path / "api.db")
    yield world
    world.store.close()


def error_of(response):
    body = response.json()
    assert list(body) == ["error"] and set(body["error"]) == {"code", "message"}
    assert body["error"]["message"]
    return response.status_code, body["error"]["code"]


def raw_post(app, headers):
    """Send only headers, and report whether the app tried to read the body."""
    sent, reads = [], []

    async def receive():
        reads.append(1)
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
             "scheme": "http", "path": "/v1/checks", "raw_path": b"/v1/checks", "query_string": b"",
             "root_path": "", "server": ("test", 80), "client": ("test", 1),
             "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()]}
    asyncio.run(app(scope, receive, send))
    body = json.loads(b"".join(m.get("body", b"") for m in sent[1:]))
    return sent[0]["status"], body["error"]["code"], bool(reads)


@pytest.mark.parametrize("header", [None, "Bearer", "Bearer dc_test_wrong", "Basic abc"])
def test_bad_keys_are_refused_before_the_body_is_read(world, header):
    headers = {"content-length": "100", "content-type": "multipart/form-data; boundary=x"}
    if header:
        headers["authorization"] = header
    assert raw_post(world.app, headers) == (401, "invalid_api_key", False)
    assert world.records() == []


def test_revoked_key(world):
    assert world.check().status_code == 200
    world.store.revoke_key(world.key_id)
    assert error_of(world.check()) == (401, "invalid_api_key")
    response = world.http.get("/v1/document-types", headers={"Authorization": f"Bearer {world.key}"})
    assert error_of(response) == (401, "invalid_api_key")


@pytest.mark.parametrize("headers, expected", [
    ({}, (411, "length_required")),
    ({"content-length": "10", "transfer-encoding": "chunked"}, (411, "length_required")),
    ({"content-length": "nonsense"}, (400, "invalid_request")),
    ({"content-length": str(api.MAX_REQUEST_BYTES + 1)}, (413, "too_large")),
])
def test_length_is_checked_before_the_body_is_read(world, headers, expected):
    headers |= {"authorization": f"Bearer {world.key}", "content-type": "multipart/form-data; boundary=x"}
    assert raw_post(world.app, headers) == (*expected, False)


@pytest.mark.parametrize("accept, reject, kind, verdict, reason", [
    (0.99, 0.01, "salary_slip", "match", "type_match"),
    (0.01, 0.01, "utility_bill", "no_match", "different_document_type"),
    (0.01, 0.01, "other", "no_match", "criteria_not_met"),
    (0.99, 0.99, "salary_slip", "no_match", "criteria_not_met"),
    (0.99, 0.01, "unreadable", "needs_review", "unclear_document"),
    (0.5, 0.01, "salary_slip", "needs_review", "uncertain"),
])
def test_every_verdict(world, accept, reject, kind, verdict, reason):
    world.client.accept, world.client.reject, world.client.kind = accept, reject, kind
    body = world.check().json()
    assert set(body) == {"id", "mode", "expected_type", "type_version", "shadow", "verdict",
                         "reason_code", "message"}
    assert (body["verdict"], body["reason_code"]) == (verdict, reason)
    assert (body["mode"], body["expected_type"], body["type_version"], body["shadow"]) == (
        "test", "salary_slip", 1, False)
    assert body["message"]
    [record] = world.records()
    assert (record["id"], record["verdict"], record["reason_code"], record["cost"], record["route"]) == (
        body["id"], verdict, reason, 0.002, "text")


def test_live_keys_are_recorded_as_live(world):
    _, live = world.store.create_key(world.org, "live")
    assert world.check(key=live).json()["mode"] == "live"
    assert world.records()[0]["mode"] == "live"


def test_organisations_are_isolated(world):
    other = world.store.create_org("Other")
    _, key = world.store.create_key(other, "test")
    assert error_of(world.check(key=key)) == (404, "unknown_document_type")
    listed = world.http.get("/v1/document-types", headers={"Authorization": f"Bearer {key}"}).json()
    assert listed == {"document_types": []}
    world.store.publish(other, {"mine": doctypes.validate("mine", {"name": "mine", "accept": ["x"]})})
    assert error_of(world.check("mine")) == (404, "unknown_document_type")
    assert world.records() == [] and world.client.calls == 0


def test_document_types(world):
    world.store.set_shadow(world.org, "passport", True)
    listed = world.http.get("/v1/document-types",
                            headers={"Authorization": f"Bearer {world.key}"}).json()["document_types"]
    assert {"key": "passport", "name": "passport", "version": 1, "shadow": True} in listed
    assert {t["key"] for t in listed} == set(TYPES)


@pytest.mark.parametrize("request_parts", [
    {"data": {"expected_type": "salary_slip"}},
    {"files": {"file": ("a", b"x")}},
    {"json": {"expected_type": "salary_slip"}},
    {"data": {"expected_type": "salary_slip", "extra": "1"}, "files": {"file": ("a", b"x")}},
    {"data": {"expected_type": "salary_slip"}, "files": [("file", ("a", b"x")), ("file", ("b", b"y"))]},
    {"data": {"expected_type": "s" * 5000}, "files": {"file": ("a", b"x")}},
    {"content": b"rubbish", "headers": {"content-type": "multipart/form-data; boundary=x"}},
    {"content": b"rubbish", "headers": {"content-type": "multipart/form-data"}},
])
def test_malformed_requests(world, request_parts):
    headers = {"Authorization": f"Bearer {world.key}"} | request_parts.pop("headers", {})
    response = world.http.post("/v1/checks", headers=headers, **request_parts)
    assert error_of(response) == (400, "invalid_request")
    assert world.records() == []


@pytest.mark.parametrize("code", [*api.FILE_MESSAGES])
def test_unreadable_files(world, code):
    world.reader.error = files.UnreadableFile(code)
    assert error_of(world.check()) == (422, code)
    [record] = world.records()
    assert (record["error_code"], record["verdict"], record["route"]) == (code, None, None)


@pytest.mark.parametrize("failure", [
    models.ModelError(f"HTTP 500: {SECRET}", 500), KeyError(SECRET), RuntimeError(SECRET)])
def test_model_failure(world, failure, caplog):
    world.client.error = failure
    with caplog.at_level(logging.DEBUG):
        response = world.check()
    assert error_of(response) == (503, "model_unavailable")
    assert response.headers["retry-after"] and SECRET not in response.text
    assert SECRET not in caplog.text and FILE_NAME not in caplog.text
    assert world.records()[0]["error_code"] == "model_unavailable"


def test_sandbox_failure(world):
    world.reader.error = SandboxError("nope")
    response = world.check()
    assert error_of(response) == (503, "service_unavailable")
    assert response.headers["retry-after"]
    assert world.records()[0]["error_code"] == "service_unavailable"


def test_framework_errors_have_the_same_shape(world):
    assert error_of(world.http.get("/nowhere")) == (404, "not_found")
    assert error_of(world.http.get("/v1/checks")) == (405, "method_not_allowed")

    @world.app.get("/typed")
    def typed(number: int):
        return number

    assert error_of(world.http.get("/typed?number=x")) == (422, "invalid_request")


def test_unhandled_errors_say_and_log_nothing(world, monkeypatch, caplog):
    def explode(*args):
        raise RuntimeError(SECRET)

    monkeypatch.setattr(world.store, "document_types", explode)
    strict = TestClient(world.app)  # would raise if the exception escaped to the server
    with caplog.at_level(logging.DEBUG):
        response = strict.post("/v1/checks", data={"expected_type": "salary_slip"},
                               files={"file": (FILE_NAME, b"x")},
                               headers={"Authorization": f"Bearer {world.key}"})
    assert error_of(response) == (500, "internal_error")
    assert SECRET not in response.text + caplog.text


def test_health_needs_no_key(world):
    assert world.http.get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize("problem, column, value", [
    (None, "verdict", "no_match"),
    (files.UnreadableFile("locked"), "error_code", "locked"),
    ("model", "error_code", "model_unavailable"),
    (SandboxError(), "error_code", "service_unavailable"),
])
def test_shadow_mode_returns_nothing_and_records_the_truth(world, problem, column, value):
    world.store.set_shadow(world.org, "salary_slip", True)
    world.client.accept, world.client.kind = 0.01, "utility_bill"
    if problem == "model":
        world.client.error = models.ModelError("down")
    else:
        world.reader.error = problem
    response = world.check()
    body = response.json()
    assert response.status_code == 200 and body["shadow"] is True
    assert (body["verdict"], body["reason_code"], body["message"]) == (None, None, None)
    [record] = world.records()
    assert record["id"] == body["id"] and record["shadow"] == 1 and record[column] == value


def test_shadow_mode_still_reports_request_errors(world):
    world.store.set_shadow(world.org, "salary_slip", True)
    assert error_of(world.check("nothing")) == (404, "unknown_document_type")
    assert error_of(world.check(key="dc_test_wrong")) == (401, "invalid_api_key")


def test_records_hold_no_file_name_or_text(world, caplog):
    with caplog.at_level(logging.DEBUG):
        world.check()
    world.store.close()
    stored = b"".join(p.read_bytes() for p in world.path.parent.iterdir())
    assert SECRET.encode() not in stored and FILE_NAME.encode() not in stored
    assert SECRET not in caplog.text and FILE_NAME not in caplog.text


def test_upload_never_touches_disk(world, monkeypatch):
    def refuse(self):
        raise AssertionError("an upload was written to disk")

    monkeypatch.setattr(tempfile.SpooledTemporaryFile, "rollover", refuse)
    assert world.check(data=b"a" * (files.MAX_BYTES - 1)).status_code == 200


def test_concurrent_checks(world):
    with ThreadPoolExecutor(8) as pool:
        responses = list(pool.map(lambda _: world.check(), range(24)))
    assert {r.status_code for r in responses} == {200}
    assert len({r.json()["id"] for r in responses}) == 24 == len(world.records())


def test_shutdown_closes_the_reader(world):
    with TestClient(world.app):
        assert not world.reader.closed
    assert world.reader.closed


def test_with_the_real_sandbox(world, weak_sandbox):
    app = api.create_app(world.store, Sandbox(), world.client, "fake/model")
    with TestClient(app) as http:
        def check(name):
            return http.post("/v1/checks", data={"expected_type": "salary_slip"},
                             files={"file": (name, (ROOT / "samples" / name).read_bytes())},
                             headers={"Authorization": f"Bearer {world.key}"})

        assert check("slip_a.pdf").json()["verdict"] == "match"
        assert check("slip_b.jpg").json()["verdict"] == "match"
        assert error_of(check("blank.jpg")) == (422, "blank")


def test_client_timeout_status_and_bad_responses(monkeypatch):
    seen = []

    def fake(request, timeout):
        seen.append(timeout)
        if len(seen) == 1:
            raise urllib.error.HTTPError("u", 400, "x", {}, io.BytesIO(b"{}"))
        return io.BytesIO(b"not json")

    monkeypatch.setattr(models.urllib.request, "urlopen", fake)
    client = models.Client("k", interval=0, attempts=2, timeout=10)
    with pytest.raises(models.ModelError) as error:
        client.ask("m", files.Document(text="t"), {"q": {}})
    assert error.value.status == 400
    with pytest.raises(models.ModelError) as error:
        client.ask("m", files.Document(text="t"), {"q": {}})
    assert seen == [10, 10] and error.value.status is None


def test_malformed_model_answer_is_not_a_match(world):
    world.client.accept = float("nan")
    assert error_of(world.check()) == (503, "model_unavailable")
    [record] = world.records()
    assert (record["verdict"], record["error_code"]) == (None, "model_unavailable")


class Gate:
    """Holds up every check until it is opened."""

    def __init__(self, world):
        self.open, self.ask = threading.Event(), world.client.ask
        world.client.ask = self

    def __call__(self, *args):
        assert self.open.wait(20)
        return self.ask(*args)


@pytest.mark.parametrize("shadow", [False, True])
def test_one_customer_cannot_hold_up_another(world, shadow):
    world.store.set_shadow(world.org, "salary_slip", shadow)
    other = world.store.create_org("Other")
    world.store.publish(other, TYPES)
    _, other_key = world.store.create_key(other, "live")
    gate = Gate(world)
    with ThreadPoolExecutor(api.MAX_CHECKS_PER_ORG + 1) as pool:
        busy = [pool.submit(world.check) for _ in range(api.MAX_CHECKS_PER_ORG)]
        end = time.monotonic() + 10
        while len(world.records()) < api.MAX_CHECKS_PER_ORG and time.monotonic() < end:
            time.sleep(0.02)
        assert {r["error_code"] for r in world.records()} == {"incomplete"}  # recorded before the work is done
        assert error_of(world.check()) == (429, "too_many_requests")
        theirs = pool.submit(world.check, key=other_key)
        time.sleep(0.3)
        assert not theirs.done()  # let in, and only waiting for the model
        gate.open.set()
        assert theirs.result().json()["verdict"] == "match"
        assert {f.result().status_code for f in busy} == {200}
    assert world.check().status_code == 200  # the slots were given back
    assert {r["verdict"] for r in world.records()} == {"match"}


def test_failed_requests_give_their_slot_back(world):
    for _ in range(api.MAX_CHECKS_PER_ORG + 2):
        assert error_of(world.check(expected="nope")) == (404, "unknown_document_type")


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/docs/oauth2-redirect"])
def test_no_pages_with_scripts_from_other_sites(world, path):
    response = world.http.get(path)
    assert response.status_code == 404 and "content-security-policy" in response.headers


def test_a_key_revoked_while_the_file_arrives(world):
    request = world.http.build_request("POST", "/v1/checks", data={"expected_type": "salary_slip"},
                                       files={"file": (FILE_NAME, SECRET.encode())},
                                       headers={"Authorization": f"Bearer {world.key}"})
    data = request.read()

    def body():
        yield data[:20]
        world.store.revoke_key(world.key_id)
        yield data[20:]

    assert error_of(world.http.post("/v1/checks", content=body(), headers=dict(request.headers))) == (
        401, "invalid_api_key")
    assert world.records() == []


def test_a_file_that_never_finishes_arriving(world, monkeypatch):
    monkeypatch.setattr(web, "UPLOAD_SECONDS", 0.2)
    sent, parts = [], [b"--x\r\n"]

    async def receive():
        if parts:
            return {"type": "http.request", "body": parts.pop(), "more_body": True}
        await asyncio.Event().wait()  # the rest never comes

    async def send(message):
        sent.append(message)

    async def call():
        async with asyncio.timeout(10):  # so a missing limit fails the test instead of hanging it
            await world.app({
                "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
                "scheme": "http", "path": "/v1/checks", "raw_path": b"/v1/checks", "query_string": b"",
                "root_path": "", "server": ("test", 80), "client": ("test", 1),
                "headers": [(b"authorization", f"Bearer {world.key}".encode()), (b"content-length", b"100"),
                            (b"content-type", b"multipart/form-data; boundary=x")]}, receive, send)

    asyncio.run(call())
    assert sent[0]["status"] == 408 and b'"too_slow"' in sent[1]["body"]
    assert world.records() == []
    assert world.check().status_code == 200
