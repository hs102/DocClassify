"""The test page's upload, the monthly limit, and keeping documents out of storage and logs."""
import asyncio
import logging
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from console_world import BASE, add_user, outcome_of
from docclassify import api, files, models, web
from docclassify.checks import Slots
from docclassify.sandbox import SandboxError
from docclassify.store import ApiKey, LimitReached, Store
from test_api import FILE_NAME, SECRET


@pytest.fixture
def owner(console):
    console.publish()
    return console.owner()


@pytest.mark.parametrize("accept, reject, kind, expected, mark", [
    (0.99, 0.01, "salary_slip", "match", "ok"),
    (0.99, 0.01, "salary_slip", "other", "accepted"),
    (0.01, 0.01, "utility_bill", "match", "flagged"),
    (0.01, 0.01, "utility_bill", "other", "ok"),
    (0.5, 0.01, "salary_slip", "match", "review"),
    (0.5, 0.01, "salary_slip", "other", "review"),
])
def test_each_result_is_marked(console, owner, accept, reject, kind, expected, mark):
    console.client.accept, console.client.reject, console.client.kind = accept, reject, kind
    response = console.test(owner, expected=expected)
    assert outcome_of(response) == mark
    assert ('class="wrong"' in response.text) is (mark in ("flagged", "accepted"))
    assert f"({accept:.2f})" in response.text and "Uploader sees" in response.text
    [record] = console.sql("SELECT * FROM checks")
    assert (record["mode"], record["source"], record["api_key_id"], record["type_version"], record["shadow"]) == (
        "test", "console", None, 1, 0)


def test_the_draft_is_tested_when_there_is_one(console, owner):
    console.draft(accept=["A brand new rule."])
    asked = []
    ask = console.client.ask
    console.client.ask = lambda model, document, questions: asked.append(questions) or ask(model, document, questions)
    response = console.test(owner)
    assert "A brand new rule." in response.text and outcome_of(response) == "ok"
    assert "A brand new rule." in asked[0]["accept_0"]["instructions"]
    assert set(asked[0]["kind"]["criteria"]) >= {"salary_slip", "passport", "other", "unreadable"}
    assert console.sql("SELECT type_version FROM checks") == [{"type_version": 0}]
    assert "your draft" in owner.get("/types/salary_slip/test").text


def test_a_type_that_was_never_published(console):
    console.draft()
    assert outcome_of(console.test(console.owner())) == "ok"


def test_shadow_types_still_show_their_result(console, owner):
    console.store.set_shadow(console.org, "salary_slip", True)
    assert outcome_of(console.test(owner)) == "ok"
    assert console.sql("SELECT shadow, verdict FROM checks") == [{"shadow": 0, "verdict": "match"}]


@pytest.mark.parametrize("answers", [
    {}, {"accept_0": {"noul": float("nan")}}, {"accept_0": "yes"}, {"accept_0": {"noul": 2}},
    {"kind": {"choice": "<script>"}}, None,
])
def test_malformed_model_answers(console, owner, answers):
    ask = console.client.ask

    def broken(*args):
        real = ask(*args)
        replaced = None if answers is None else (real.answers | answers if answers else {})
        return models.Answer(replaced, real.seconds, real.cost)

    console.client.ask = broken
    response = console.test(owner)
    assert outcome_of(response) == "unchecked" and "could not be completed" in response.text
    assert "<script>" not in response.text
    assert console.sql("SELECT verdict, error_code FROM checks") == [
        {"verdict": None, "error_code": "model_unavailable"}]


@pytest.mark.parametrize("code", [*api.FILE_MESSAGES])
def test_unreadable_files(console, owner, code):
    console.reader.error = files.UnreadableFile(code)
    response = console.test(owner)
    assert outcome_of(response) == "unchecked" and "Could not be read" in response.text
    assert api.FILE_MESSAGES[code] in response.text and console.client.calls == 0
    assert console.sql("SELECT error_code FROM checks") == [{"error_code": code}]


@pytest.mark.parametrize("failure", [SandboxError(), models.ModelError(f"HTTP 500: {SECRET}", 500)])
def test_service_failures(console, owner, failure, caplog):
    if isinstance(failure, SandboxError):
        console.reader.error = failure
    else:
        console.client.error = failure
    with caplog.at_level(logging.DEBUG):
        response = console.test(owner)
    assert outcome_of(response) == "unchecked" and SECRET not in response.text + caplog.text


@pytest.mark.parametrize("kwargs, status", [
    ({"files": {"file": ("a", b"x")}}, 400),
    ({"files": {"file": ("a", b"x")}, "data": {"expected": "maybe"}}, 400),
    ({"files": {"other": ("a", b"x")}, "data": {"expected": "match"}}, 400),
    ({"files": [("file", ("a", b"x")), ("file", ("b", b"y"))], "data": {"expected": "match"}}, 400),
    ({"content": b"x", "headers": {"content-type": "text/plain"}}, 400),
    ({"content": b"x", "headers": {"content-type": "multipart/form-data"}}, 400),
    ({"content": b"x", "headers": {"content-length": str(api.MAX_REQUEST_BYTES + 1)}}, 413),
    ({"content": b"x", "headers": {"transfer-encoding": "chunked"}}, 411),
])
def test_bad_uploads(console, owner, kwargs, status):
    headers = {"x-csrf-token": owner.csrf} | kwargs.pop("headers", {})
    response = owner.http.post("/types/salary_slip/test", headers=headers, **kwargs)
    assert response.status_code == status and "data-error" in response.text
    assert console.sql("SELECT * FROM checks") == []
    assert outcome_of(console.test(owner)) == "ok"  # no slot was lost


def test_the_console_shares_the_organisations_slots(console, owner):
    gate, ask = threading.Event(), console.client.ask
    console.client.ask = lambda *args: gate.wait(20) and ask(*args)
    _, key = console.store.create_key(console.org, "test")

    def api_check():
        return owner.http.post("/v1/checks", headers={"Authorization": f"Bearer {key}"},
                               data={"expected_type": "passport"}, files={"file": ("f", b"x")})

    with ThreadPoolExecutor(api.MAX_CHECKS_PER_ORG) as pool:
        busy = [pool.submit(api_check) for _ in range(api.MAX_CHECKS_PER_ORG)]
        for _ in range(500):
            if len(console.sql("SELECT id FROM checks")) == api.MAX_CHECKS_PER_ORG:
                break
            threading.Event().wait(0.02)
        response = console.test(owner)
        gate.set()
        assert {f.result().status_code for f in busy} == {200}
    assert response.status_code == 429 and 'data-code="too_many_requests"' in response.text


def test_nothing_of_the_document_is_kept(console, owner, caplog, monkeypatch):
    def refuse(self):
        raise AssertionError("an upload was written to disk")

    monkeypatch.setattr(tempfile.SpooledTemporaryFile, "rollover", refuse)
    with caplog.at_level(logging.DEBUG):
        response = console.test(owner)
        assert outcome_of(console.test(owner, data=b"a" * (files.MAX_BYTES - 1))) == "ok"
        console.reader.error = files.UnreadableFile("locked")
        console.test(owner)
    assert SECRET not in response.text and FILE_NAME not in response.text
    console.store.close()
    stored = b"".join(p.read_bytes() for p in console.path.parent.iterdir())
    for secret in (SECRET, FILE_NAME):
        assert secret.encode() not in stored and secret not in caplog.text


def api_call(console, browser, key):
    return browser.http.post("/v1/checks", headers={"Authorization": f"Bearer {key}"},
                             data={"expected_type": "passport"}, files={"file": ("f", b"x")})


@pytest.mark.parametrize("shadow", [False, True])
def test_the_api_refuses_at_the_limit(console, owner, shadow):
    console.store.set_shadow(console.org, "passport", shadow)
    console.store.set_monthly_limit(console.org, 1)
    _, key = console.store.create_key(console.org, "live")
    assert api_call(console, owner, key).status_code == 200
    response = api_call(console, owner, key)
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "monthly_limit_reached" and response.json()["error"]["message"]
    refused = console.test(owner)
    assert refused.status_code == 429 and 'data-code="monthly_limit_reached"' in refused.text
    assert len(console.sql("SELECT id FROM checks")) == 1 and console.client.calls <= 1


def test_concurrent_requests_cannot_pass_the_limit(console, owner):
    console.store.set_monthly_limit(console.org, 5)
    _, key = console.store.create_key(console.org, "test")
    with ThreadPoolExecutor(8) as pool:
        codes = [r.status_code for r in pool.map(lambda _: api_call(console, owner, key), range(30))]
    assert codes.count(200) == 5 and set(codes) == {200, 429}
    assert len(console.sql("SELECT id FROM checks")) == 5


def test_several_processes_cannot_pass_the_limit(tmp_path):
    stores = [Store(tmp_path / "limit.db") for _ in range(4)]
    org = stores[0].create_org("Acme")
    stores[0].set_plan_limit(org, 25)

    def one(i):
        try:
            stores[i % 4].begin_check(check_id=f"chk_{i}", key=ApiKey(None, org, "test"), type_key="t",
                                      type_version=1, model="m", shadow=False, source="console")
            return True
        except LimitReached:
            return False

    with ThreadPoolExecutor(16) as pool:
        assert sum(pool.map(one, range(120))) == 25
    assert stores[0].checks_this_month(org) == 25
    for store in stores:
        store.close()


def test_earlier_months_do_not_count(console, owner):
    console.store.set_monthly_limit(console.org, 1)
    console.test(owner)
    console.sql("UPDATE checks SET created_at = '2000-01-31T23:59:59.999+00:00'")
    assert outcome_of(console.test(owner)) == "ok"
    assert console.test(owner).status_code == 429


def test_banners(console, owner):
    console.store.set_monthly_limit(console.org, 5)
    for _ in range(3):
        console.test(owner)
    assert "Close to the monthly limit" not in owner.get("/").text
    console.test(owner)
    for path in ("/", "/usage", "/keys", "/types/passport/test"):
        assert "Close to the monthly limit" in owner.get(path).text
    console.test(owner)
    assert "Monthly limit reached" in owner.get("/").text
    assert "Monthly limit reached" not in console.browser("owner@other.test").get("/").text


def test_owners_set_the_limit_within_the_plan(console, owner):
    assert owner.post("/usage/limit", {"limit": "50"}).status_code == 303
    assert console.store.limits(console.org) == (1000, 50, 50)
    for bad in ("1001", "-1", "1.5", "lots", "9" * 30, "²"):
        assert owner.post("/usage/limit", {"limit": bad}).status_code == 400, bad
    assert console.store.limits(console.org) == (1000, 50, 50)
    console.store.set_plan_limit(console.org, 20)
    assert console.store.limits(console.org) == (20, 50, 20)  # never above the plan
    console.store.set_plan_limit(console.org, 2000)
    assert owner.post("/usage/limit", {"limit": ""}).status_code == 303
    assert console.store.limits(console.org) == (2000, None, 2000)  # follows the plan again
    assert console.store.limits(console.other) == (1000, None, 1000)


@pytest.fixture
def slots(monkeypatch):
    """The slot counters that uploads took from."""
    used, take = [], Slots.take
    monkeypatch.setattr(Slots, "take", lambda self, org: used.append(self) or take(self, org))
    return used


def upload_of(browser):
    """(headers, body) of a test upload, to be sent piece by piece."""
    request = httpx.Request("POST", BASE, data={"expected": "match"}, files={"file": (FILE_NAME, SECRET.encode())})
    body = request.read()
    return {"content-type": request.headers["content-type"], "content-length": str(len(body)),
            "x-csrf-token": browser.csrf}, body


@pytest.mark.parametrize("change", ["disable", "demote", "sign_out"])
def test_access_is_checked_again_after_the_file_arrives(console, owner, slots, monkeypatch, change):
    """A file sent slowly must not outlive the sender's rights."""
    add_user(console.store, console.org, "second@acme.test")
    read = []
    monkeypatch.setattr(console.reader, "read", read.append)
    headers, data = upload_of(owner)

    def body():
        yield data[:20]
        if change == "disable":
            console.store.disable_user(console.org, console.owner_id)
        elif change == "demote":
            console.store.set_role(console.org, console.owner_id, "member")
        else:
            console.store.delete_session(owner.http.cookies["session"])
        yield data[20:]

    response = owner.http.post("/types/salary_slip/test", content=body(), headers=headers)
    assert response.status_code == 403 and 'data-code="access_changed"' in response.text
    assert console.sql("SELECT * FROM checks") == []
    assert read == [] and console.client.calls == 0
    assert slots and not slots[0]._used


def test_a_file_that_never_finishes_arriving(console, owner, slots, monkeypatch):
    monkeypatch.setattr(web, "UPLOAD_SECONDS", 0.2, raising=False)
    headers, data = upload_of(owner)
    headers |= {"host": BASE.removeprefix("http://"), "cookie": f"session={owner.http.cookies['session']}"}
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
             "scheme": "http", "path": "/types/salary_slip/test", "raw_path": b"/types/salary_slip/test",
             "root_path": "", "query_string": b"", "client": ("127.0.0.1", 50000), "server": ("127.0.0.1", 8000),
             "headers": [(name.encode(), value.encode()) for name, value in headers.items()]}
    sent, parts = [], [data[:20]]

    async def receive():
        if parts:
            return {"type": "http.request", "body": parts.pop(), "more_body": True}
        await asyncio.Event().wait()  # the rest never comes

    async def send(message):
        sent.append(message)

    async def call():
        async with asyncio.timeout(10):  # so a missing limit fails the test instead of hanging it
            await console.app(scope, receive, send)

    asyncio.run(call())
    assert sent[0]["status"] == 408
    assert b'data-code="too_slow"' in b"".join(m.get("body", b"") for m in sent)
    assert console.sql("SELECT * FROM checks") == []
    assert slots and not slots[0]._used
