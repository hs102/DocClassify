"""The upload widget in a real browser, against a stub of the API (docs/WIDGET.md).

Playwright is not a project dependency:

    uv run --no-sync --with playwright pytest -q tests/test_widget_browser.py
"""
import json
import re
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sync_api = pytest.importorskip("playwright.sync_api")
expect = sync_api.expect

SCRIPT = Path(__file__).parents[1] / "docclassify" / "static" / "widget.js"
FILE = {"name": "secret-name.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-first-file"}
OTHER = {"name": "other.pdf", "mimeType": "application/pdf", "buffer": b"%PDF-second-file"}
FIELD = '<input type="file" name="payslip" id="f" data-docclassify="salary_slip" data-token-url="/token" {}>'


def answer(verdict="match", message="It is a salary slip.", reason="ok", check="chk_1", shadow=False):
    return 200, {"id": check, "shadow": shadow, "verdict": verdict, "reason_code": reason, "message": message}


def failure(status, code, message="No."):
    return status, {"error": {"code": code, "message": message}}


WRONG = answer("no_match", "This looks like a bank statement, not a salary slip.", "wrong_type")


class Stub:
    """The business's page and the API, on two ports so that CORS is real."""

    def __init__(self):
        self.servers = []
        for handler in (self.page_handler(), self.api_handler()):
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
            server.daemon_threads = True
            server.handle_error = lambda *args: None  # aborted uploads are expected
            threading.Thread(target=server.serve_forever, daemon=True).start()
            self.servers.append(server)
        self.page_url, self.api_url = (f"http://127.0.0.1:{s.server_port}" for s in self.servers)
        self.releases = []
        self.reset()

    def reset(self):
        for release in self.releases:
            release.set()
        self.releases = []
        self.answers = []  # one per upload, the last one repeats
        self.token_answers = []
        self.body, self.css, self.scripts = FIELD.format(""), "", 1
        self.token_calls, self.uploads, self.keeps, self.submits = [], [], [], []
        self.shadow, self.lifetime = False, 900

    def hold(self, then):
        """An answer that waits until release.set()."""
        release = threading.Event()
        self.releases.append(release)
        return ("hold", release, then), release

    def close(self):
        self.reset()
        for server in self.servers:
            server.shutdown()
            server.server_close()

    def page_handler(stub):
        class Page(Handler):
            def do_GET(self):
                path = self.path.partition("?")[0]
                if path == "/":
                    script = f'<script src="{stub.api_url}/widget.js" defer></script>' * stub.scripts
                    html = (f'<!doctype html><html lang="en"><meta charset="utf-8"><title>Portal</title>'
                            f'<link rel="stylesheet" href="/page.css">{script}'
                            f'<form method="post" action="/submit" enctype="multipart/form-data">{stub.body}'
                            '<p><button type="submit" id="send">Send</button>'
                            '<button type="reset" id="reset">Reset</button></p></form>')
                    self.send(200, html.encode(), "text/html", {"Content-Security-Policy": (
                        f"default-src 'none'; script-src {stub.api_url}; connect-src 'self' {stub.api_url}; "
                        "style-src 'self'; form-action 'self'")})
                elif path == "/page.css":
                    self.send(200, stub.css.encode(), "text/css")
                elif path == "/token":
                    stub.token_calls.append(self.path)
                    expires = datetime.now(timezone.utc) + timedelta(seconds=stub.lifetime)
                    good = (200, {"token": f"dcw_{len(stub.token_calls)}", "expires_at": expires.isoformat(),
                                  "shadow": stub.shadow})
                    self.reply(stub.token_answers.pop(0) if stub.token_answers else good)
                else:
                    self.send(404, b"", "text/plain")

            def do_POST(self):
                stub.submits.append(self.read())
                self.send(200, b"<!doctype html><h1>Received</h1>", "text/html")
        return Page

    def api_handler(stub):
        class Api(Handler):
            cors = {"Access-Control-Allow-Origin": "*"}

            def do_OPTIONS(self):
                self.send(204, b"", None, {**self.cors, "Access-Control-Allow-Methods": "POST",
                                           "Access-Control-Allow-Headers": "Authorization"})

            def do_GET(self):
                self.send(200, SCRIPT.read_bytes(), "text/javascript")

            def do_POST(self):
                token = self.headers.get("Authorization", "")
                if self.path.endswith("/keep"):
                    stub.keeps.append((self.path, token))
                    return self.send(204, b"", None, self.cors)
                reply = stub.answers.pop(0) if len(stub.answers) > 1 else (stub.answers or [answer()])[0]
                if reply == "stall":  # never reads the body, so the upload cannot finish
                    release = threading.Event()
                    stub.releases.append(release)
                    stub.uploads.append((token, b""))
                    release.wait(30)
                    self.close_connection = True
                    return
                stub.uploads.append((token, self.read()))
                self.reply(reply, self.cors)
        return Api


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def read(self):
        return self.rfile.read(int(self.headers.get("Content-Length", 0)))

    def send(self, status, body, kind, headers=None):
        self.send_response(status)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        if kind:
            self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def reply(self, reply, headers=None):
        if reply[0] == "hold":
            reply[1].wait(30)
            reply = reply[2]
        if reply == "drop":
            self.close_connection = True
            return
        status, body = reply
        try:
            self.send(status, body if isinstance(body, bytes) else json.dumps(body).encode(), "application/json", headers)
        except OSError:
            self.close_connection = True  # the browser gave up first


# Records what the page would see. Init scripts are not subject to the page's CSP.
RECORD = """
window.results = [];
window.violations = [];
document.addEventListener("docclassify:result", (event) => window.results.push(event.detail));
document.addEventListener("securitypolicyviolation", (event) => window.violations.push(event.violatedDirective));
"""


def launch(playwright):
    for channel in ("msedge", "chrome", None):
        try:
            return playwright.chromium.launch(**({"channel": channel} if channel else {}))
        except sync_api.Error:
            pass
    pytest.skip("no browser could be launched")


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as playwright:
        browser = launch(playwright)
        yield browser
        browser.close()


@pytest.fixture(scope="module")
def server():
    stub = Stub()
    yield stub
    stub.close()


class Portal:
    def __init__(self, page, stub):
        self.page, self.stub = page, stub
        self.host = page.locator("docclassify-note")
        self.message = page.get_by_role("status")
        self.field = page.locator("#f")
        self.errors = []
        page.on("pageerror", lambda error: self.errors.append(str(error)))

    def open(self, clock=False):
        self.page.add_init_script(RECORD)
        if clock:
            self.page.clock.install()
        self.page.goto(self.stub.page_url)

    def choose(self, file=FILE, field="#f"):
        self.page.set_input_files(field, file)

    def until(self, condition):
        for _ in range(500):
            if condition():
                return
            self.page.wait_for_timeout(10)
        raise AssertionError("the stub never got there")

    def results(self):
        return self.page.evaluate("window.results")

    def shows(self, state, text):
        expect(self.host).to_have_attribute("data-state", state)
        expect(self.message).to_have_text(text)
        expect(self.message).to_be_visible()

    def shows_nothing(self):
        expect(self.host).not_to_have_attribute("data-state", re.compile(".*"))
        expect(self.message).to_have_text("")
        expect(self.page.get_by_role("button", name="Use it anyway")).to_have_count(0)


@pytest.fixture
def portal(browser, server):
    server.reset()
    context = browser.new_context()
    portal = Portal(context.new_page(), server)
    yield portal
    assert portal.errors == []
    context.close()


def test_checking_then_match(portal):
    held, release = portal.stub.hold(answer())
    portal.stub.answers = [held]
    portal.open()
    expect(portal.message).to_have_text("")  # the live region is there before anything is said
    portal.choose()
    portal.shows("checking", "Checking your document")
    expect(portal.field).to_be_enabled()
    release.set()
    portal.shows("match", "Looks right")

    hidden = portal.page.locator("input[type=hidden]")
    expect(hidden).to_have_attribute("name", "payslip_check")
    expect(hidden).to_have_value("chk_1")
    assert portal.results() == [{"id": "chk_1", "verdict": "match", "reason_code": "ok",
                                 "message": "It is a salary slip.", "kept": False}]
    token, body = portal.stub.uploads[0]
    assert token == "Bearer dcw_1" and b"%PDF-first-file" in body and b"secret-name" not in body
    assert portal.stub.token_calls == ["/token?document_type=salary_slip"]
    assert portal.page.evaluate("window.violations") == []


def test_needs_review_says_added(portal):
    portal.stub.answers = [answer("needs_review", "A person should look.", "unsure")]
    portal.open()
    portal.choose()
    portal.shows("needs_review", "Added")
    expect(portal.page.get_by_role("button", name="Use it anyway")).to_have_count(0)


def test_no_match_then_use_it_anyway(portal):
    portal.stub.answers = [WRONG]
    portal.open()
    portal.choose()
    portal.shows("no_match", "This looks like a bank statement, not a salary slip.")
    for name in ("Choose another file", "Use it anyway"):
        box = portal.page.get_by_role("button", name=name).bounding_box()
        assert box["width"] >= 24 and box["height"] >= 24
    portal.page.get_by_role("button", name="Use it anyway").press("Enter")
    portal.shows("needs_review", "Added")
    expect(portal.field).to_be_focused()
    portal.until(lambda: portal.stub.keeps)
    assert portal.stub.keeps == [("/v1/widget/checks/chk_1/keep", "Bearer dcw_1")]
    assert [r["kept"] for r in portal.results()] == [False, True]
    assert portal.field.evaluate("field => field.files.length") == 1
    assert portal.stub.submits == []


def test_choose_another_file_opens_the_picker(portal):
    portal.stub.answers = [WRONG, answer(check="chk_2")]
    portal.open()
    portal.choose()
    with portal.page.expect_file_chooser() as chooser:
        portal.page.get_by_role("button", name="Choose another file").click()
    chooser.value.set_files(OTHER)
    portal.shows("match", "Looks right")
    expect(portal.page.locator("input[type=hidden]")).to_have_value("chk_2")


def test_a_message_inside_a_label_does_not_open_the_picker(portal):
    portal.stub.body = f"<label>Payslip {FIELD.format('')}</label>"
    portal.stub.answers = [WRONG]
    portal.open()
    portal.choose()
    opened = []
    portal.page.on("filechooser", opened.append)
    portal.message.click()
    portal.page.get_by_role("button", name="Use it anyway", exact=True).click()
    portal.shows("needs_review", "Added")
    assert opened == []


def test_a_file_that_cannot_be_read(portal):
    portal.stub.body = FIELD.format('data-text-no-match="Wrong document."')
    portal.stub.answers = [failure(422, "password_protected", "This PDF has a password.")]
    portal.open()
    portal.choose()
    portal.shows("no_match", "This PDF has a password.")
    expect(portal.page.locator("input[type=hidden]")).to_have_count(0)
    portal.page.get_by_role("button", name="Use it anyway").click()
    portal.shows("needs_review", "Added")
    assert portal.results()[0] == {"id": None, "verdict": None, "reason_code": "password_protected",
                                   "message": "This PDF has a password.", "kept": False}
    assert portal.stub.keeps == []


def test_the_business_s_words_colour_theme_and_field_name(portal):
    portal.stub.body = FIELD.format(
        'data-text-no-match="Please add your payslip." data-text-choose="Pick again" data-text-keep="Send it" '
        'data-text-review="Got it" data-result-name="payslip_id" data-color="#ffee00" data-theme="dark"')
    portal.stub.answers = [WRONG]
    portal.open()
    portal.choose()
    portal.shows("no_match", "Please add your payslip.")
    choose = portal.page.get_by_role("button", name="Pick again")
    expect(choose).to_have_css("background-color", "rgb(255, 238, 0)")
    expect(choose).to_have_css("color", "rgb(0, 0, 0)")  # readable on their yellow
    expect(portal.page.locator(".box")).to_have_css("background-color", "rgb(22, 24, 26)")
    expect(portal.page.locator("input[type=hidden]")).to_have_attribute("name", "payslip_id")
    portal.page.get_by_role("button", name="Send it").click()
    portal.shows("needs_review", "Got it")


def test_a_bad_colour_is_ignored_and_right_to_left_works(portal):
    portal.stub.body = f'<div dir="rtl">{FIELD.format("data-color=\'red; }\'")}</div>'
    portal.stub.answers = [WRONG]
    portal.open()
    portal.choose()
    choose = portal.page.get_by_role("button", name="Choose another file")
    expect(choose).to_have_css("background-color", "rgb(0, 103, 186)")
    expect(choose).to_have_css("color", "rgb(255, 255, 255)")
    assert portal.page.locator("svg").bounding_box()["x"] > portal.message.bounding_box()["x"]


def test_hostile_words_are_only_text(portal):
    hostile = "<img src=x onerror=alert(1)><b>bold</b>"
    portal.stub.body = FIELD.format('data-text-keep="<i>keep</i>"')
    portal.stub.answers = [answer("no_match", hostile)]
    portal.open()
    portal.choose()
    portal.shows("no_match", hostile)
    expect(portal.page.get_by_role("button", name="<i>keep</i>")).to_be_visible()
    assert portal.page.locator("img, b, i").count() == 0


def test_the_page_s_styles_cannot_break_it(portal):
    portal.stub.css = ("button, div, span, svg, docclassify-note { display: none !important; }"
                       "* { visibility: hidden !important; text-transform: uppercase !important; }"
                       "#f { visibility: visible !important; }")
    portal.stub.answers = [WRONG]
    portal.open()
    portal.choose()
    portal.shows("no_match", "This looks like a bank statement, not a salary slip.")
    expect(portal.page.get_by_role("button", name="Use it anyway")).to_be_visible()
    expect(portal.message).to_have_css("text-transform", "none")


FAILURES = {
    "network": {"answers": ["drop"]},
    "401": {"answers": [failure(401, "invalid_token")]},
    "403": {"answers": [failure(403, "wrong_origin")]},
    "408": {"answers": [failure(408, "upload_too_slow")]},
    "413": {"answers": [failure(413, "file_too_large")]},
    "429 used up": {"answers": [failure(429, "token_used_up")]},
    "429 limit": {"answers": [failure(429, "monthly_limit_reached")]},
    "500": {"answers": [failure(500, "internal_error")]},
    "503 page": {"answers": [(503, b"<h1>down</h1>")]},
    "bad json": {"answers": [(200, b"{oops")]},
    "null": {"answers": [(200, b"null")]},
    "odd answer": {"answers": [(200, {"hello": 1})]},
    "token route 500": {"token_answers": [(500, b"broken")]},
    "token route 401": {"token_answers": [(401, {"error": "sign in"})]},
    "token bad json": {"token_answers": [(200, b"<html>sign in</html>")]},
    "token empty": {"token_answers": [(200, {})]},
    "token network": {"token_answers": ["drop", "drop"]},  # the browser may repeat a dropped GET
}


@pytest.mark.parametrize("name", FAILURES)
def test_a_failure_shows_nothing_and_the_form_still_works(portal, name):
    for attribute, value in FAILURES[name].items():
        setattr(portal.stub, attribute, list(value))
    portal.open()
    with portal.page.expect_event("requestfailed" if "network" in name else "response",
                                  lambda r: ("/token" if "token" in name else "/v1/widget/checks") in r.url
                                  and getattr(r, "request", r).method != "OPTIONS"):
        portal.choose()
    portal.page.wait_for_timeout(100)
    portal.shows_nothing()
    assert portal.results() == []
    expect(portal.page.locator("input[type=hidden]")).to_have_count(0)
    portal.page.click("#send")
    expect(portal.page.locator("h1")).to_have_text("Received")
    assert b"%PDF-first-file" in portal.stub.submits[0]


def test_no_token_route_and_no_api(portal):
    portal.stub.body = '<input type="file" name="payslip" id="f" data-docclassify="salary_slip">'
    portal.open()
    portal.choose()
    portal.page.wait_for_timeout(100)
    portal.shows_nothing()
    assert portal.stub.uploads == []


@pytest.mark.parametrize("code", ["invalid_token", "token_used_up"])
def test_a_spent_token_is_replaced_once(portal, code):
    portal.stub.answers = [failure(401 if code == "invalid_token" else 429, code), answer()]
    portal.open()
    portal.choose()
    portal.shows("match", "Looks right")
    assert [token for token, _ in portal.stub.uploads] == ["Bearer dcw_1", "Bearer dcw_2"]


def test_a_token_is_reused_until_it_is_about_to_expire(portal):
    portal.open(clock=True)
    portal.choose()
    portal.shows("match", "Looks right")
    portal.choose(OTHER)
    portal.until(lambda: len(portal.stub.uploads) == 2)
    portal.shows("match", "Looks right")
    assert len(portal.stub.token_calls) == 1
    portal.page.clock.fast_forward(875_000)  # under 30 seconds left
    portal.choose()
    portal.until(lambda: len(portal.stub.uploads) == 3)
    assert portal.stub.uploads[2][0] == "Bearer dcw_2"


@pytest.mark.parametrize("slow", ["answer", "token"])
def test_gives_up_after_ten_seconds(portal, slow):
    held, release = portal.stub.hold(answer() if slow == "answer" else (500, {}))
    setattr(portal.stub, "answers" if slow == "answer" else "token_answers", [held])
    portal.open(clock=True)
    portal.choose()
    portal.until(lambda: portal.stub.uploads if slow == "answer" else portal.stub.token_calls)
    if slow == "answer":
        portal.shows("checking", "Checking your document")
        portal.page.wait_for_timeout(100)
    portal.page.clock.fast_forward(10_100)
    portal.shows_nothing()
    release.set()
    portal.page.wait_for_timeout(100)
    portal.shows_nothing()
    assert portal.results() == []
    assert len(portal.stub.uploads) == (slow == "answer")


def test_an_upload_has_sixty_seconds(portal):
    portal.stub.answers = ["stall"]
    portal.open(clock=True)
    # Made in the page: handing 30 MB to the browser from here takes half a minute.
    portal.field.evaluate("""field => {
      const data = new DataTransfer();
      data.items.add(new File([new Uint8Array(30 * 1024 * 1024)], "big.pdf"));
      field.files = data.files;
      field.dispatchEvent(new Event("change", { bubbles: true }));
    }""")
    portal.until(lambda: portal.stub.uploads)
    portal.page.clock.fast_forward(30_000)
    portal.shows("checking", "Checking your document")
    portal.page.clock.fast_forward(31_000)
    portal.shows_nothing()


@pytest.mark.parametrize("slow", ["answer", "token"])
def test_an_older_file_s_answer_is_never_shown(portal, slow):
    old = answer("no_match", "Old answer.", check="chk_old")
    held, release = portal.stub.hold(old if slow == "answer" else (500, {}))
    if slow == "answer":
        portal.stub.answers = [held, answer(check="chk_new")]
    else:
        portal.stub.token_answers = [held]
        portal.stub.answers = [answer(check="chk_new")]
    portal.open()
    portal.choose()
    portal.until(lambda: portal.stub.uploads if slow == "answer" else portal.stub.token_calls)
    portal.choose(OTHER)
    portal.shows("match", "Looks right")
    release.set()
    portal.page.wait_for_timeout(200)
    portal.shows("match", "Looks right")
    expect(portal.page.locator("input[type=hidden]")).to_have_value("chk_new")
    assert [r["id"] for r in portal.results()] == ["chk_new"]


@pytest.mark.parametrize("how", ["reset", "no file", "two files"])
def test_clearing_the_choice(portal, how):
    portal.stub.body = FIELD.format("multiple")
    portal.stub.answers = [WRONG]
    portal.open()
    portal.choose()
    portal.shows("no_match", WRONG[1]["message"])
    if how == "reset":
        portal.page.click("#reset")
    else:
        portal.choose([] if how == "no file" else [FILE, OTHER])
    portal.shows_nothing()
    expect(portal.page.locator("input[type=hidden]")).to_have_count(0)
    assert len(portal.stub.uploads) == 1


def test_reset_cancels_a_running_check(portal):
    held, release = portal.stub.hold(answer())
    portal.stub.answers = [held]
    portal.open()
    portal.choose()
    portal.shows("checking", "Checking your document")
    portal.page.click("#reset")
    portal.shows_nothing()
    release.set()
    portal.page.wait_for_timeout(200)
    portal.shows_nothing()
    assert portal.results() == []


@pytest.mark.parametrize("by", ["token", "answer"])
def test_shadow_shows_nothing(portal, by):
    held, release = portal.stub.hold((200, {"id": "chk_s", "shadow": True, "verdict": None,
                                            "reason_code": None, "message": None}))
    portal.stub.shadow = by == "token"
    portal.stub.answers = [held]
    portal.open()
    portal.choose()
    portal.until(lambda: portal.stub.uploads)
    portal.page.wait_for_timeout(100)
    if by == "token":
        portal.shows_nothing()
    release.set()
    expect(portal.page.locator("input[type=hidden]")).to_have_value("chk_s")
    portal.shows_nothing()
    assert portal.results() == [{"id": "chk_s", "verdict": None, "reason_code": None, "message": None, "kept": False}]


def test_fields_added_later_and_fields_without_a_name(portal):
    portal.stub.body = ""
    portal.open()
    portal.page.evaluate("""() => {
      const holder = document.createElement("div");
      const field = document.createElement("input");
      field.type = "file";
      field.id = "f";
      field.dataset.docclassify = "salary_slip";
      field.dataset.tokenUrl = "/token";
      holder.append(field);
      document.querySelector("form").prepend(holder);
    }""")
    portal.choose()
    portal.shows("match", "Looks right")
    expect(portal.page.locator("input[type=hidden]")).to_have_count(0)
    assert len(portal.results()) == 1


def test_loading_the_script_twice_does_nothing_more(portal):
    portal.stub.scripts = 2
    portal.open()
    portal.choose()
    portal.shows("match", "Looks right")
    expect(portal.host).to_have_count(1)
    assert len(portal.stub.uploads) == 1 and len(portal.results()) == 1
