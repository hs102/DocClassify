"""A console with two organisations and a fake model, shared by the console tests."""
import re
import sqlite3

from fastapi.testclient import TestClient

from docclassify import api, auth, doctypes
from docclassify.store import Store
from test_api import FILE_NAME, SECRET, TYPES, FakeClient, FakeReader

BASE = "http://127.0.0.1:8000"
PASSWORD = "correct horse battery"


def add_user(store, org_id, email, role="owner", name="Sam"):
    token = store.create_invite(org_id, email, role)
    return store.accept_invite(token, name, auth.hash_password(PASSWORD))


class Browser:
    """One signed-in (or anonymous) visitor."""

    def __init__(self, app, base=BASE):
        self.http = TestClient(app, base_url=base, follow_redirects=False, raise_server_exceptions=False)
        self.csrf = ""

    def get(self, path, **kwargs):
        return self.http.get(path, **kwargs)

    def post(self, path, data=None, *, csrf=None, headers=None, **kwargs):
        token = self.csrf if csrf is None else csrf
        data = dict(data or {})
        if token and "files" not in kwargs:
            data.setdefault("csrf", token)
        elif token:
            headers = {"X-CSRF-Token": token} | (headers or {})
        # Without a body httpx sends no content type, so say what a browser's empty form says.
        if "files" not in kwargs:
            headers = {"content-type": "application/x-www-form-urlencoded"} | (headers or {})
        return self.http.post(path, data=data, headers=headers, **kwargs)

    def login(self, email, password=PASSWORD):
        response = self.post("/login", {"email": email, "password": password})
        if response.status_code == 303:
            page = self.get("/").text
            self.csrf = re.search(r'name="csrf" value="([^"]+)"', page).group(1)
        return response


class ConsoleWorld:
    def __init__(self, path):
        self.path = path
        self.store = Store(path)
        self.reader, self.client = FakeReader(), FakeClient()
        self.app = api.create_app(self.store, self.reader, self.client, "fake/model", BASE)
        self.org = self.store.create_org("Acme")
        self.other = self.store.create_org("Other")
        self.owner_id = add_user(self.store, self.org, "owner@acme.test")
        self.member_id = add_user(self.store, self.org, "member@acme.test", "member", "Mo")
        self.other_id = add_user(self.store, self.other, "owner@other.test")

    def browser(self, email=None):
        browser = Browser(self.app)
        if email:
            assert browser.login(email).status_code == 303
        return browser

    def owner(self):
        return self.browser("owner@acme.test")

    def member(self):
        return self.browser("member@acme.test")

    def publish(self, org=None):
        self.store.publish(org or self.org, TYPES)

    def draft(self, key="salary_slip", name="salary slip", accept=("It is a payslip.",), reject=()):
        definition = doctypes.validate(key, {"name": name, "accept": list(accept), "reject": list(reject)})
        self.store.save_draft(self.org, definition, self.owner_id)

    def sql(self, sql, parameters=()):
        with sqlite3.connect(self.path) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(sql, parameters)]

    def dump(self):
        """Everything the console can change, except sessions and when a key was last used."""
        tables = ("organisations", "api_keys", "users", "invites", "password_resets", "type_drafts",
                  "document_types", "document_type_versions", "checks")
        return {table: self.sql(f"SELECT * FROM {table}") for table in tables}

    def test(self, browser, key="salary_slip", expected="match", data=SECRET.encode(), **kwargs):
        return browser.post(f"/types/{key}/test", {"expected": expected},
                            files={"file": (FILE_NAME, data)}, **kwargs)


def console_routes(app):
    """Every route of the console as (method, path), so tests cannot miss a new one."""
    found = []
    for route in app.routes:
        path = getattr(route, "path", "")
        if path and not path.startswith(("/v1", "/health", "/openapi", "/widget.js")):
            found += [(method, path) for method in route.methods - {"HEAD"}]
    return found


def concrete(path, key="salary_slip", number=1):
    return (path.replace("{key}", key).replace("{id:int}", str(number)).replace("{token}", "nonsense")
            .replace("{name}", "app.css"))


def outcome_of(response):
    assert response.status_code == 200, response.text
    return re.search(r'data-outcome="(\w+)"', response.text).group(1)
