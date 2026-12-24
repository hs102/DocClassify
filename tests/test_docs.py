"""The /docs page and /openapi.json, held to what the app does."""
import ast
import asyncio
import importlib.util
import json
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import uvicorn
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from docclassify import api, checks, files, models, store as store_module, web
from docclassify.sandbox import SandboxError
from test_api import ROOT, World

SOURCE = ROOT / "docclassify"
ORIGIN = "https://your-site.example"


@pytest.fixture
def world(tmp_path):
    world = World(tmp_path / "docs.db")
    yield world
    world.store.close()


class Page(HTMLParser):
    """The text of each <pre> by id, the ids and links, and the error codes in the table."""

    def __init__(self, html):
        super().__init__()
        self.pre, self.ids, self.links, self.errors, self._in = {}, [], [], [], None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "a":
            self.links.append(attrs["href"])
        if "data-error" in attrs:
            self.errors.append(attrs["data-error"])
        if tag == "pre":
            self._in = attrs["id"]
            self.pre[self._in] = ""

    def handle_endtag(self, tag):
        if tag == "pre":
            self._in = None

    def handle_data(self, data):
        if self._in:
            self.pre[self._in] += data


def test_the_page_is_public_and_keeps_to_itself(world):
    response = world.http.get("/docs")
    assert response.status_code == 200 and not response.cookies
    for name, value in web.HEADERS:
        assert response.headers[name.decode()] == value.decode()
    html = response.text
    assert "style=" not in html and "<style" not in html
    base = world.app.state.console.web.base_url
    for address in re.findall(r"(?:https?:)?//[A-Za-z0-9\[][^\s\"'<>\\]*", re.sub(r"(?m)^\s*//.*$", "", html)):
        assert address.startswith(base) or urlsplit(address).hostname.endswith(".example"), address
    page = Page(html)
    assert len(page.ids) == len(set(page.ids))
    assert {link[1:] for link in page.links if link.startswith("#")} <= set(page.ids)


def codes_in_the_source() -> set:
    """Every (status, code) the API can answer with, read from the code that raises them."""
    found = {(status, code) for status, (code, _) in api.HTTP_ERRORS.items()}
    found.add(checks.INTERNAL_ERROR[:2])
    for name in ("api.py", "checks.py", "files.py", "sandbox.py"):
        tree = ast.parse((SOURCE / name).read_text(encoding="utf-8"))
        # NotOwner comes only from the console's own pages, so its answer is not part of the API.
        skipped = {id(node) for function in ast.walk(tree) if getattr(function, "name", None) == "not_owner"
                   for node in ast.walk(function)}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or id(node) in skipped:
                continue
            called = getattr(node.func, "id", getattr(node.func, "attr", None))
            values = [a.value if isinstance(a, ast.Constant) else None for a in node.args]
            if called == "ApiError" and len(values) > 1 and values[1]:
                found.add((values[0], values[1]))
            if called == "UnreadableFile" and values and values[0]:
                assert values[0] in checks.FILE_MESSAGES
    return found | {(422, code) for code in checks.FILE_MESSAGES}


def test_every_error_is_on_the_page_and_no_other(world):
    html = world.http.get("/docs").text
    rows = re.findall(r'<tr data-error="(\w+)"><td>(\d+)</td>', html)
    assert {(int(status), code) for code, status in rows} == codes_in_the_source()
    assert all(f"<code>{code}</code>" in html.replace("<wbr>", "") for code, _ in rows)


def resolve(document, schema):
    if "$ref" in schema:
        for part in schema["$ref"].removeprefix("#/").split("/"):
            document = document[part]
        return document
    return schema


def fits(document, schema, value):
    """Enough of JSON Schema for what we publish."""
    schema = resolve(document, schema)
    kinds = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
    python = {"object": dict, "array": list, "string": str, "integer": int, "boolean": bool, "null": type(None)}
    assert type(value) in [python[kind] for kind in kinds], (value, schema)
    if "enum" in schema:
        assert value in schema["enum"], (value, schema["enum"])
    if isinstance(value, dict):
        assert set(value) == set(schema["properties"]) == set(schema["required"]), value
        for name, item in value.items():
            fits(document, schema["properties"][name], item)
    if isinstance(value, list):
        for item in value:
            fits(document, schema["items"], item)


def operations(document):
    return {(method, path): operation for path, methods in document["paths"].items()
            for method, operation in methods.items()}


def test_openapi_is_well_formed_and_lists_the_api(world):
    served_schema = world.http.get("/openapi.json")
    assert served_schema.status_code == 200
    document = served_schema.json()
    assert document["openapi"].startswith("3.1") and document["info"]["title"] and document["info"]["version"]
    served = {(method.lower(), route.path) for route in world.app.routes if isinstance(route, APIRoute)
              for method in route.methods if route.path.startswith("/v1/") or route.path == "/health"}
    assert set(operations(document)) == served and len(served) == 7
    schemes = document["components"]["securitySchemes"]
    assert all(s["type"] == "http" and s["scheme"] == "bearer" for s in schemes.values())
    for (method, path), operation in operations(document).items():
        assert operation["summary"] and operation["description"] and operation["responses"]
        assert operation["summary"] != path
        for requirement in operation["security"]:
            assert set(requirement) <= set(schemes)
        wanted = "widgetToken" if path.startswith("/v1/widget/") else "apiKey"
        assert operation["security"] == ([] if path == "/health" else [{wanted: []}])
        assert ("requestBody" in operation) == (method == "post" and not path.endswith("/keep"))
        assert {p["name"] for p in operation.get("parameters", [])} == set(re.findall(r"\{(\w+)\}", path))
        for response in operation["responses"].values():
            assert response["description"]
            for content in response.get("content", {}).values():
                assert content["examples"]
                for example in content["examples"].values():
                    fits(document, content["schema"], example["value"])
    for ref in re.findall(r'"\$ref": ?"#/([^"]+)"', served_schema.text):
        resolve(document, {"$ref": "#/" + ref})
    assert "HTTPValidationError" not in served_schema.text


def send(app, method, path, headers, parts=()):
    """Call the app with exactly these headers. After `parts` the body never arrives."""
    sent, parts = [], list(parts)

    async def receive():
        if parts:
            return {"type": "http.request", "body": parts.pop(0), "more_body": True}
        await asyncio.Event().wait()

    async def reply(message):
        sent.append(message)

    async def call():
        async with asyncio.timeout(10):
            await app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method,
                       "scheme": "http", "path": path, "raw_path": path.encode(), "query_string": b"",
                       "root_path": "", "server": ("test", 80), "client": ("test", 1),
                       "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()]}, receive, reply)

    asyncio.run(call())
    return sent[0]["status"], json.loads(b"".join(m.get("body", b"") for m in sent[1:]))


def real_answers(world, monkeypatch):
    """Drive the app into every answer. Returns {(method, path, status): [bodies]}."""
    seen = {}
    types = world.store.document_types
    checker = world.app.state.console.web.checker
    key = {"Authorization": f"Bearer {world.key}"}

    def note(method, path, status, body):
        seen.setdefault((method, path, status), []).append(body)

    def call(method, template, path=None, **kwargs):
        response = world.http.request(method, path or template, **kwargs)
        body = response.json() if response.content else None
        note(method.lower(), template, response.status_code, body)
        return body

    def crash(*args):
        raise RuntimeError("boom")

    def token_headers():
        token = call("POST", "/v1/widget-tokens", headers=key,
                     json={"document_type": "bank_statement", "origin": ORIGIN})["token"]
        return {"Authorization": f"Bearer {token}", "Origin": ORIGIN}

    widget = token_headers()
    file = {"file": ("statement.pdf", b"text")}
    uploads = [("/v1/checks", key, {"expected_type": "bank_statement"}),
               ("/v1/widget/checks", widget, {})]
    for path, headers, data in uploads:
        def upload(**kwargs):
            return call("POST", path, headers=kwargs.pop("headers", headers), data=data, files=file, **kwargs)

        for accept, kind in ((0.01, "utility_bill"), (0.99, "bank_statement"), (0.5, "bank_statement")):
            world.client.accept, world.client.kind = accept, kind
            upload()
        world.store.set_shadow(world.org, "bank_statement", True)
        upload()
        world.store.set_shadow(world.org, "bank_statement", False)
        for code in checks.FILE_MESSAGES:
            world.reader.error = files.UnreadableFile(code)
            headers = token_headers() if path.startswith("/v1/widget/") else headers
            upload(headers=headers)
        if path.startswith("/v1/widget/"):
            headers = token_headers()
        world.reader.error = SandboxError("no")
        upload(headers=headers)
        world.reader.error, world.client.error = None, models.ModelError("down")
        upload(headers=headers)
        world.client.error = None
        call("POST", path, headers=headers)

        multipart = headers | {"content-type": "multipart/form-data; boundary=x"}
        for extra in ({}, {"content-length": "nonsense"}, {"content-length": str(api.MAX_REQUEST_BYTES + 1)}):
            note("post", path, *send(world.app, "POST", path, multipart | extra))
        with monkeypatch.context() as patch:
            patch.setattr(web, "UPLOAD_SECONDS", 0.1)
            note("post", path, *send(world.app, "POST", path, multipart | {"content-length": "100"}, [b"--x\r\n"]))
        for _ in range(checks.MAX_CHECKS_PER_ORG):
            checker.slots.take(world.org)
        upload(headers=headers)
        for _ in range(checks.MAX_CHECKS_PER_ORG):
            checker.slots.release(world.org)
        world.store.set_plan_limit(world.org, 0)
        upload(headers=headers)
        world.store.set_plan_limit(world.org, 1000)
        for stand_in in (lambda org: {}, crash):
            monkeypatch.setattr(world.store, "document_types", stand_in)
            upload(headers=headers)
            monkeypatch.setattr(world.store, "document_types", types)

    call("POST", "/v1/checks", data={"expected_type": "bank_statement"}, files=file)
    widget = token_headers()
    call("POST", "/v1/widget/checks", headers=widget | {"Origin": "https://other.example"}, files=file)
    call("POST", "/v1/widget/checks", headers={"Origin": ORIGIN}, files=file)
    with sqlite3.connect(world.path) as db:
        db.execute("UPDATE widget_tokens SET uses_left = 0")
    call("POST", "/v1/widget/checks", headers=widget, files=file)

    keep = "/v1/widget/checks/{check_id}/keep"
    widget = token_headers()
    world.client.accept, world.client.kind = 0.01, "utility_bill"
    check_id = call("POST", "/v1/widget/checks", headers=widget, files=file)["id"]
    kept = keep.replace("{check_id}", check_id)
    call("POST", keep, kept, headers=widget)
    call("POST", keep, keep.replace("{check_id}", "chk_none"), headers=widget)
    call("POST", keep, kept, headers=widget | {"Origin": "https://other.example"})
    call("POST", keep, kept, headers={"Origin": ORIGIN})
    with monkeypatch.context() as patch:
        patch.setattr(world.store, "keep_check", crash)
        call("POST", keep, kept, headers=widget)

    read = "/v1/checks/{check_id}"
    call("GET", read, read.replace("{check_id}", check_id), headers=key)
    call("GET", read, read.replace("{check_id}", "chk_none"), headers=key)
    call("GET", read, read.replace("{check_id}", check_id))
    with monkeypatch.context() as patch:
        patch.setattr(world.store, "check_record", crash)
        call("GET", read, read.replace("{check_id}", check_id), headers=key)

    call("GET", "/v1/document-types", headers=key)
    call("GET", "/v1/document-types")
    with monkeypatch.context() as patch:
        patch.setattr(world.store, "document_types", crash)
        call("GET", "/v1/document-types", headers=key)

    tokens = "/v1/widget-tokens"
    good = {"document_type": "bank_statement", "origin": ORIGIN}
    call("POST", tokens, json=good)
    call("POST", tokens, headers=key, json={})
    call("POST", tokens, headers=key, json=good | {"origin": "http://your-site.example"})
    call("POST", tokens, headers=key, json=good | {"document_type": "none"})
    call("POST", tokens, headers=key, content=b"x" * 5000)
    plain = key | {"content-type": "application/json"}
    for extra in ({}, {"content-length": "nonsense"}):
        note("post", tokens, *send(world.app, "POST", tokens, plain | extra))
    with monkeypatch.context() as patch:
        patch.setattr(web, "FORM_SECONDS", 0.1)
        note("post", tokens, *send(world.app, "POST", tokens, plain | {"content-length": "100"}, [b"{"]))
    with monkeypatch.context() as patch:
        patch.setattr(store_module, "MAX_WIDGET_TOKENS", 0)
        call("POST", tokens, headers=key, json=good)
    with monkeypatch.context() as patch:
        patch.setattr(world.store, "document_types", crash)
        call("POST", tokens, headers=key, json=good)

    call("GET", "/health")
    return seen


def test_the_examples_are_what_the_app_answers(world, monkeypatch):
    document = world.http.get("/openapi.json").json()
    seen = real_answers(world, monkeypatch)
    published = set()
    for (method, path), operation in operations(document).items():
        for status, response in operation["responses"].items():
            published.add((method, path, int(status)))
            real = seen.get((method, path, int(status)))
            assert real, f"{method} {path} never answered {status}"
            if "content" not in response:
                assert real == [None] * len(real)
                continue
            [content] = response["content"].values()
            for name, example in content["examples"].items():
                value = example["value"]
                if int(status) >= 400:
                    assert value in real, (method, path, status, value)
                    continue
                # Ids, times and tokens differ; a verdict and its words must not.
                varies = {"id", "mode", "expected_type", "created_at", "token", "expires_at", "source",
                          "document_types", "kept"}
                same = [body for body in real if all(body[k] == v for k, v in value.items() if k not in varies)]
                assert same and set(same[0]) == set(value), (method, path, name, real)
                for body in real:
                    fits(document, content["schema"], body)
    assert set(seen) <= published, "the app gave answers that openapi.json does not list"
    codes = {(status, body["error"]["code"]) for (_, _, status), bodies in seen.items() if status >= 400
             for body in bodies}
    # Wrong addresses and methods belong to no route, so they are in the description instead.
    assert codes | {(405, "method_not_allowed")} == codes_in_the_source()
    listed = seen[("get", "/v1/document-types", 200)][0]["document_types"][0]
    assert set(listed) == set(document["components"]["schemas"]["DocumentTypes"]["properties"]["document_types"]
                              ["items"]["properties"])


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def server(world):
    """The app on a real port, with that port as its base address."""
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    app = api.create_app(world.store, world.reader, world.client, "fake/model", base)
    running = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=running.run, daemon=True)
    thread.start()
    end = time.monotonic() + 10
    while not running.started and time.monotonic() < end:
        time.sleep(0.02)
    assert running.started
    yield base, Page(TestClient(app).get("/docs").text).pre
    running.should_exit = True
    thread.join(10)


def bash():
    if sys.platform != "win32":
        return shutil.which("bash")
    git = shutil.which("git")  # not the bash in System32, which starts WSL
    found = git and next((str(p / "bin" / "bash.exe") for p in Path(git).parents
                          if (p / "bin" / "bash.exe").is_file()), None)
    return found or None


def run(command, code, folder, key, **env):
    script = folder / "example"
    script.write_text(code, encoding="utf-8", newline="\n")
    environment = os.environ | {"DOCCLASSIFY_API_KEY": key, "NO_PROXY": "127.0.0.1", "PYTHONIOENCODING": "utf-8"} | env
    done = subprocess.run([*command, script.name], cwd=folder, env=environment, capture_output=True,
                          encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    return done.stdout


def outcomes(world, server, folder, example):
    """A verdict, an unreadable file, our failure and no answer at all."""
    base, pre = server
    (folder / "statement.pdf").write_bytes(b"made-up statement")
    world.client.accept, world.client.kind = 0.01, "utility_bill"
    yield example(pre)
    world.reader.error = files.UnreadableFile("locked")
    yield example(pre)
    world.reader.error, world.client.error = None, models.ModelError("down")
    yield example(pre)
    nowhere = f"http://127.0.0.1:{free_port()}"
    yield example({key: code.replace(base, nowhere) for key, code in pre.items()})


WRONG = "This looks like another document type (utility bill). Please upload your bank statement instead."


def test_the_python_example_runs(world, server, tmp_path):
    env = {}
    if not importlib.util.find_spec("requests"):  # not one of ours; httpx takes the same arguments
        (tmp_path / "requests.py").write_text("from httpx import HTTPError as RequestException, post\n")
        env["PYTHONPATH"] = str(tmp_path)
    said = [out.strip() for out in outcomes(world, server, tmp_path, lambda pre: run(
        [sys.executable], pre["example-python"], tmp_path, world.key, **env))]
    assert said == [WRONG, checks.FILE_MESSAGES["locked"], "No warning", "No warning"]


@pytest.mark.skipif(not (bash() and shutil.which("curl")), reason="needs bash and curl")
def test_the_curl_examples_run(world, server, tmp_path):
    said = list(outcomes(world, server, tmp_path, lambda pre: run([bash()], pre["example-curl"], tmp_path,
                                                                  world.key)))
    assert json.loads(said[0])["message"] == WRONG
    assert json.loads(said[1])["error"]["code"] == "locked"
    assert said[2:] == ["Not checked: let the upload through\n"] * 2
    check_id = json.loads(said[0])["id"]
    pre = server[1]
    listed = json.loads(run([bash()], pre["curl-types"], tmp_path, world.key))
    assert "bank_statement" in [t["key"] for t in listed["document_types"]]
    record = json.loads(run([bash()], pre["curl-read"], tmp_path, world.key, CHECK_ID=check_id))
    assert (record["id"], record["verdict"]) == (check_id, "no_match")
    assert set(pre) >= {"example-curl", "curl-types", "curl-read"}
    assert [name for name in pre if name.startswith("curl")] == ["curl-types", "curl-read"]


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_the_node_example_runs(world, server, tmp_path):
    def example(pre):
        (tmp_path / "check.mjs").write_text(pre["example-node"], encoding="utf-8")
        return run([shutil.which("node")], 'await import("./check.mjs");', tmp_path, world.key)

    said = [out.strip() for out in outcomes(world, server, tmp_path, example)]
    assert said == [WRONG, checks.FILE_MESSAGES["locked"], "No warning", "No warning"]
