"""Google and Microsoft sign-in, against a fake provider, and the real code exchange against a local server."""
import base64
import dataclasses
import hashlib
import json
import logging
import re
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from console_world import BASE, PASSWORD, Browser, add_user, console_routes
from docclassify import api, auth, sso, store
from docclassify.store import Store

PAST = "2000-01-01T00:00:00.000+00:00"
TENANT = "11111111-2222-3333-4444-555555555555"
PROVIDERS = ("google", "microsoft")
NAMES = {"google": "Google", "microsoft": "Microsoft"}


def jwt(claims) -> str:
    def part(value):
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip("=")

    return f"{part({'alg': 'RS256'})}.{part(claims)}.signature"


def person(key, **changes) -> dict:
    """The claims of one account at a provider, without the nonce."""
    claims = {"aud": f"{key}-client", "exp": int(time.time()) + 600, "email": "someone@elsewhere.test",
              "name": "Pat Provider"}
    if key == "google":
        claims |= {"iss": "https://accounts.google.com", "sub": "g-1"}
    else:
        claims |= {"iss": f"https://login.microsoftonline.com/{TENANT}/v2.0", "tid": TENANT, "oid": "o-1"}
    return {name: value for name, value in (claims | changes).items() if value is not None}


class World:
    """The console with both providers, whose token endpoint is faked."""

    def __init__(self, console, base=BASE, tenant="organizations"):
        self.console, self.store, self.base = console, console.store, base
        self.providers = {"google": sso.google("google-client", "google-secret-value"),
                          "microsoft": sso.microsoft("microsoft-client", "microsoft-secret-value", tenant)}
        self.codes, self.exchanges = {}, []
        for key, provider in self.providers.items():
            provider.exchange = self._exchange(key)
        self.app = api.create_app(console.store, console.reader, console.client, "m", base, providers=self.providers)

    def _exchange(self, key):
        def exchange(code, redirect_uri, verifier):
            self.exchanges.append((key, code, redirect_uri, verifier))
            if (key, code) not in self.codes:
                raise sso.SsoError("http_400")
            return jwt(self.codes.pop((key, code)))  # a code works once

        return exchange

    def browser(self, email=None):
        browser = Browser(self.app, self.base)
        if email:
            assert browser.login(email).status_code == 303
        return browser

    def start(self, browser, path) -> dict:
        response = browser.get(path)
        assert response.status_code == 303, response.text
        return self.params(response.headers["location"])

    def params(self, url) -> dict:
        return {name: values[0] for name, values in parse_qs(urlsplit(url).query).items()} | {"url": url}

    def callback(self, browser, key, params, claims=None, code="the-code", **query):
        """What the browser does when the provider sends it back."""
        self.codes[key, code] = {"nonce": params["nonce"]} | (person(key) if claims is None else claims)
        query = {"code": code, "state": params["state"]} | query
        return browser.get(f"/sso/{key}/callback?" + urlencode({k: v for k, v in query.items() if v is not None}))

    def sign_in(self, browser, key, claims=None):
        return self.callback(browser, key, self.start(browser, f"/sso/{key}"), claims)

    def connect(self, browser, key, claims=None, password=PASSWORD):
        response = browser.post(f"/account/connect/{key}", {"password": password})
        assert response.status_code == 200, response.text
        link = re.search(r'<a [^>]*href="(https://[^"]+)"', response.text).group(1).replace("&amp;", "&")
        return self.callback(browser, key, self.params(link), claims)

    def identities(self):
        return self.console.sql("SELECT provider, subject, user_id FROM identities ORDER BY provider, user_id")

    def attach(self, user_id, key, subject):
        self.console.sql("INSERT INTO identities VALUES (?, ?, ?, 'label', ?)", (key, subject, user_id, PAST))

    def invite(self, email="new@acme.test", role="member"):
        return self.store.create_invite(self.console.org, email, role)

    def stale(self):
        """As if everyone signed in long ago."""
        self.console.sql("UPDATE sessions SET created_at = ?, connect_until = ?", (PAST, PAST))


@pytest.fixture
def world(console):
    return World(console)


SUBJECTS = {"google": "g-1", "microsoft": f"{TENANT}:o-1"}


def signed_in(browser) -> bool:
    return browser.get("/").status_code == 200


def csrf(browser):
    browser.csrf = re.search(r'name="csrf" value="([^"]+)"', browser.get("/").text).group(1)


# Nothing changes until a provider is configured


def test_without_providers_nothing_is_shown_or_reachable(console):
    visitor, owner = console.browser(), console.owner()
    token = console.store.create_invite(console.org, "n@acme.test", "member")
    reset = console.store.create_reset("member@acme.test")
    pages = [visitor.get(path).text for path in ("/login", f"/invite/{token}", f"/reset/{reset}")] + [
        owner.get("/").text]
    for page in pages:
        assert "Continue with" not in page and "/sso/" not in page and 'href="/account"' not in page
        assert "Google" not in page
    for path in ("/sso/google", f"/invite/{token}/sso/google", "/sso/google/callback?code=x&state=y", "/account"):
        assert owner.get(path).status_code == 404, path
    assert owner.post("/account/connect/google").status_code == 404
    assert owner.post("/account/disconnect/google").status_code == 404
    assert not [path for _, path in console_routes(console.app) if "sso" in path or "account" in path]


def test_only_the_configured_provider_appears(console):
    app = api.create_app(console.store, console.reader, console.client, "m", BASE,
                         providers={"google": sso.google("id", "secret")})
    browser = Browser(app)
    page = browser.get("/login").text
    assert "Continue with Google" in page and "Microsoft" not in page
    assert browser.get("/sso/microsoft").status_code == 404
    assert browser.get("/sso/microsoft/callback?code=x&state=y").status_code == 404


def test_settings_come_from_the_environment_or_the_env_file(tmp_path, monkeypatch):
    names = [f"DOCCLASSIFY_{p}_{n}" for p in ("GOOGLE", "MICROSOFT") for n in ("CLIENT_ID", "CLIENT_SECRET")]
    for name in [*names, "DOCCLASSIFY_MICROSOFT_TENANT"]:
        monkeypatch.delenv(name, raising=False)
    env = tmp_path / ".env"
    assert sso.providers(env) == {}
    env.write_text('DOCCLASSIFY_GOOGLE_CLIENT_ID="from-file"\nDOCCLASSIFY_GOOGLE_CLIENT_SECRET=s\n'
                   "DOCCLASSIFY_MICROSOFT_CLIENT_ID=only-half\n", encoding="utf-8-sig")
    assert list(sso.providers(env)) == ["google"] and sso.providers(env)["google"].client_id == "from-file"
    monkeypatch.setenv("DOCCLASSIFY_GOOGLE_CLIENT_ID", "from-environment")
    monkeypatch.setenv("DOCCLASSIFY_MICROSOFT_CLIENT_SECRET", "hidden-secret")
    found = sso.providers(env)
    assert found["google"].client_id == "from-environment"
    assert "/organizations/oauth2/v2.0/token" in found["microsoft"].token_endpoint
    assert "hidden-secret" not in repr(found)
    monkeypatch.setenv("DOCCLASSIFY_MICROSOFT_TENANT", TENANT)
    assert TENANT in sso.providers(env)["microsoft"].authorize_endpoint
    monkeypatch.setenv("DOCCLASSIFY_MICROSOFT_TENANT", "a/../b?x")
    with pytest.raises(ValueError):
        sso.providers(env)


def test_buttons_on_the_sign_in_and_invite_pages(world):
    visitor = world.browser()
    token = world.invite()
    for path, start in (("/login", ""), (f"/invite/{token}", f"/invite/{token}")):
        page = visitor.get(path).text
        for key in PROVIDERS:
            assert f"Continue with {NAMES[key]}" in page and f'href="{start}/sso/{key}"' in page
            assert f"/static/{key}.svg" in page
        assert "style=" not in page
    for key in PROVIDERS:
        logo = visitor.get(f"/static/{key}.svg")
        assert logo.status_code == 200 and logo.headers["content-type"] == "image/svg+xml"


# The request to the provider


@pytest.mark.parametrize("key, endpoint", [
    ("google", "https://accounts.google.com/o/oauth2/v2/auth"),
    ("microsoft", "https://login.microsoftonline.com/organizations/oauth2/v2.0/authorize")])
def test_the_authorize_url_and_pkce(world, key, endpoint):
    browser = world.browser()
    params = world.start(browser, f"/sso/{key}")
    url = params.pop("url")
    assert url.split("?")[0] == endpoint
    assert set(params) == {"client_id", "redirect_uri", "response_type", "scope", "state", "nonce",
                           "code_challenge", "code_challenge_method", "prompt"}
    assert params["client_id"] == f"{key}-client" and params["redirect_uri"] == f"{BASE}/sso/{key}/callback"
    assert (params["response_type"], params["scope"], params["prompt"], params["code_challenge_method"]) == (
        "code", "openid email profile", "select_account", "S256")
    assert len({params["state"], params["nonce"]}) == 2 and len(params["state"]) >= 32
    assert "secret" not in url
    world.callback(browser, key, params)
    [(_, _, redirect_uri, verifier)] = world.exchanges
    assert redirect_uri == params["redirect_uri"] and 43 <= len(verifier) <= 128
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    assert challenge == params["code_challenge"] and verifier not in url


def test_the_redirect_uri_never_comes_from_the_request(world):
    response = world.browser().get("/sso/google", headers={"host": "evil.example"})
    assert world.params(response.headers["location"])["redirect_uri"] == f"{BASE}/sso/google/callback"


@pytest.mark.parametrize("base, name, secure", [(BASE, "sso", False),
                                                ("https://docs.example.com", "__Host-sso", True)])
def test_the_flow_cookie(console, base, name, secure):
    world = World(console, base)
    browser = world.browser()
    response = browser.get("/sso/google")
    cookie = response.headers["set-cookie"]
    lower = cookie.lower()
    assert cookie.startswith(f"{name}=") and "httponly" in lower and "samesite=lax" in lower
    assert "path=/" in lower and "max-age=600" in lower and ("secure" in lower) is secure
    done = world.callback(browser, "google", world.params(response.headers["location"]))
    cleared = [c for c in done.headers.get_list("set-cookie") if c.startswith(f"{name}=")]
    assert cleared and "max-age=0" in cleared[0].lower() and ("secure" in cleared[0].lower()) is secure


# Signing in


@pytest.mark.parametrize("key", PROVIDERS)
def test_a_connected_identity_signs_in(world, key):
    world.attach(world.console.member_id, key, SUBJECTS[key])
    browser = world.browser()
    response = world.sign_in(browser, key)
    assert (response.status_code, response.headers["location"]) == (303, "/")
    assert "Mo" in browser.get("/").text


@pytest.mark.parametrize("key", PROVIDERS)
def test_an_email_address_never_finds_an_account(world, key):
    browser = world.browser()
    response = world.sign_in(browser, key, person(key, email="owner@acme.test"))
    assert response.status_code == 403 and "not connected" in response.text
    assert "owner@acme.test" not in response.text and "Account" in response.text
    assert 'href="/login"' in response.text
    assert not signed_in(browser) and world.identities() == []
    assert world.console.sql("SELECT * FROM sessions") == []
    # The same words whether or not that address has an account.
    other = world.sign_in(world.browser(), key, person(key, email="nobody@acme.test"))
    assert other.text == response.text


def test_google_accepts_both_spellings_of_its_issuer_and_a_one_item_audience(world):
    world.attach(world.console.owner_id, "google", "g-1")
    claims = person("google", iss="accounts.google.com", aud=["google-client"], exp=int(time.time()) - 30)
    assert world.sign_in(world.browser(), "google", claims).headers["location"] == "/"


BAD_CLAIMS = [
    ("google", {"iss": "https://accounts.google.com.evil.test"}, "bad_iss"),
    ("google", {"iss": None}, "bad_iss"),
    ("google", {"aud": "someone-else"}, "bad_aud"),
    ("google", {"aud": ["google-client", "someone-else"]}, "bad_aud"),
    ("google", {"exp": 1}, "expired"),
    ("google", {"exp": None}, "expired"),
    ("google", {"exp": "9999999999"}, "expired"),
    ("google", {"nonce": "another"}, "bad_nonce"),
    ("google", {"nonce": 5}, "bad_nonce"),
    ("google", {"sub": None}, "no_subject"),
    ("google", {"sub": ""}, "no_subject"),
    ("microsoft", {"iss": "https://login.microsoftonline.com/other/v2.0"}, "bad_iss"),
    ("microsoft", {"oid": None}, "no_subject"),
    ("microsoft", {"tid": None}, "bad_tid"),
    ("microsoft", {"tid": "not-a-guid", "iss": "https://login.microsoftonline.com/not-a-guid/v2.0"}, "bad_tid"),
    ("microsoft", {"aud": "google-client"}, "bad_aud"),
    ("microsoft", {"exp": int(time.time()) - 90}, "expired"),
]


@pytest.mark.parametrize("key, changes, kind", BAD_CLAIMS)
def test_every_claim_is_checked(world, caplog, key, changes, kind):
    world.attach(world.console.owner_id, key, SUBJECTS[key])
    browser = world.browser()
    params = world.start(browser, f"/sso/{key}")
    claims = {name: value for name, value in (person(key) | {"nonce": params["nonce"]} | changes).items()
              if value is not None}
    world.codes[key, "c"] = claims
    with caplog.at_level(logging.WARNING, "docclassify"):
        response = browser.get(f"/sso/{key}/callback?code=c&state={params['state']}")
    assert response.status_code == 400 and 'href="/login"' in response.text
    assert not signed_in(browser) and world.console.sql("SELECT * FROM sessions") == []
    [line] = [r.getMessage() for r in caplog.records if r.name.startswith("docclassify")]
    assert line == f"Sign-in with {key} failed: {kind}"


@pytest.mark.parametrize("token", ["", "a.b", "a.!!!.c", "a." + base64.urlsafe_b64encode(b"[1]").decode() + ".c"])
def test_a_token_that_cannot_be_read(world, token):
    world.providers["google"].exchange = lambda *args: token
    assert world.sign_in(world.browser(), "google").status_code == 400


def test_another_tenant_is_refused_when_one_is_set(console):
    world = World(console, tenant=TENANT.upper())
    world.attach(console.owner_id, "microsoft", SUBJECTS["microsoft"])
    assert world.sign_in(world.browser(), "microsoft").status_code == 303
    other = "99999999-2222-3333-4444-555555555555"
    claims = person("microsoft", tid=other, iss=f"https://login.microsoftonline.com/{other}/v2.0")
    assert world.sign_in(world.browser(), "microsoft", claims).status_code == 400


@pytest.mark.parametrize("query", [
    {"state": None}, {"state": "wrong"}, {"state": ""}, {"code": None}, {"error": "access_denied"}])
def test_bad_callbacks(world, query):
    world.attach(world.console.owner_id, "google", "g-1")
    browser = world.browser()
    response = world.callback(browser, "google", world.start(browser, "/sso/google"), **query)
    assert response.status_code == 400 and 'href="/login"' in response.text
    assert world.exchanges == [] and not signed_in(browser)
    assert "sso" not in browser.http.cookies


@pytest.mark.parametrize("cookie", [
    None, "rubbish", base64.urlsafe_b64encode(b"[]").decode(), base64.urlsafe_b64encode(b'{"state": 1}').decode()])
def test_a_missing_or_broken_cookie(world, cookie):
    browser = world.browser()
    params = world.start(browser, "/sso/google")
    browser.http.cookies.clear()
    if cookie:
        browser.http.cookies.set("sso", cookie)
    assert world.callback(browser, "google", params).status_code == 400 and world.exchanges == []


def test_state_cannot_be_replayed(world):
    world.attach(world.console.owner_id, "google", "g-1")
    browser = world.browser()
    params = world.start(browser, "/sso/google")
    assert world.callback(browser, "google", params).status_code == 303
    browser.http.cookies.delete("session")
    assert world.callback(browser, "google", params).status_code == 400
    assert len(world.exchanges) == 1 and not signed_in(browser)


def test_state_from_one_provider_does_not_work_at_the_other(world):
    world.attach(world.console.owner_id, "microsoft", SUBJECTS["microsoft"])
    browser = world.browser()
    params = world.start(browser, "/sso/google")
    assert world.callback(browser, "microsoft", params).status_code == 400
    assert world.exchanges == [] and not signed_in(browser)


def test_a_disabled_user_cannot_sign_in_and_keeps_the_identity(world):
    console = world.console
    world.attach(console.member_id, "google", "g-1")
    assert world.store.disable_user(console.org, console.member_id)
    browser = world.browser()
    assert world.sign_in(browser, "google").status_code == 403
    assert not signed_in(browser) and len(world.identities()) == 1
    assert world.store.enable_user(console.org, console.member_id)
    assert world.sign_in(browser, "google").status_code == 303


# Invites


@pytest.mark.parametrize("key", PROVIDERS)
def test_accepting_an_invite(world, key):
    token = world.invite("new@acme.test", "owner")
    browser = world.browser()
    params = world.start(browser, f"/invite/{token}/sso/{key}")
    assert token not in params["url"]
    response = world.callback(browser, key, params, person(key, email="different@elsewhere.test"))
    assert response.headers["location"] == "/"
    [user] = world.console.sql("SELECT * FROM users WHERE email = 'new@acme.test'")
    assert (user["name"], user["role"], user["password_hash"]) == ("Pat Provider", "owner", "")
    assert world.identities() == [{"provider": key, "subject": SUBJECTS[key], "user_id": user["id"]}]
    assert world.store.invite(token) is None and "Pat Provider" in browser.get("/").text
    assert world.browser().get(f"/invite/{token}/sso/{key}").status_code == 404
    again = world.browser()
    assert world.sign_in(again, key).status_code == 303 and signed_in(again)


@pytest.mark.parametrize("name", [None, "  ", 7])
def test_the_name_falls_back_to_the_invited_address(world, name):
    token = world.invite("new.person@acme.test")
    browser = world.browser()
    claims = person("google", name=name)
    world.callback(browser, "google", world.start(browser, f"/invite/{token}/sso/google"), claims)
    assert world.console.sql("SELECT name FROM users WHERE email = 'new.person@acme.test'") == [
        {"name": "new.person"}]


@pytest.mark.parametrize("meanwhile", ["expired", "accepted", "cancelled"])
def test_an_invite_that_stopped_working_meanwhile(world, meanwhile):
    token = world.invite()
    browser = world.browser()
    params = world.start(browser, f"/invite/{token}/sso/google")
    if meanwhile == "expired":
        world.console.sql("UPDATE invites SET expires_at = ?", (PAST,))
    elif meanwhile == "accepted":
        world.store.accept_invite(token, "First", auth.hash_password(PASSWORD))
    else:
        world.console.sql("DELETE FROM invites WHERE used_at IS NULL")
    users = len(world.console.sql("SELECT * FROM users"))
    response = world.callback(browser, "google", params)
    assert response.status_code == 400 and "no longer valid" in response.text
    assert len(world.console.sql("SELECT * FROM users")) == users and world.identities() == []
    assert not signed_in(browser)


def test_one_identity_cannot_belong_to_two_users(world):
    world.attach(world.console.owner_id, "google", "g-1")
    token = world.invite()
    browser = world.browser()
    response = world.callback(browser, "google", world.start(browser, f"/invite/{token}/sso/google"))
    assert response.status_code == 400 and "already connected" in response.text
    assert world.store.invite(token)  # not used up
    assert world.console.sql("SELECT * FROM users WHERE email = 'new@acme.test'") == []

    member = world.browser("member@acme.test")
    response = world.connect(member, "google")
    assert response.status_code == 400 and "already connected" in response.text
    assert [row["user_id"] for row in world.identities()] == [world.console.owner_id]


def test_an_invite_for_an_existing_address_is_refused(world):
    token = world.store.create_invite(world.console.other, "owner@acme.test", "member")
    browser = world.browser()
    response = world.callback(browser, "google", world.start(browser, f"/invite/{token}/sso/google"))
    assert response.status_code == 400 and "already has an account" in response.text
    assert world.identities() == [] and not signed_in(browser)


# The Account page


@pytest.mark.parametrize("email", ["owner@acme.test", "member@acme.test"])
def test_the_account_page(world, email):
    browser = world.browser(email)
    assert 'href="/account"' in browser.get("/").text
    page = browser.get("/account").text
    assert email in page and "Acme" in page and "style=" not in page
    for key in PROVIDERS:
        assert f'action="/account/connect/{key}"' in page
    assert page.count('type="password"') == 2  # always, however recent the sign-in is
    assert world.browser().get("/account").headers["location"] == "/login"


@pytest.mark.parametrize("key", PROVIDERS)
def test_connecting_and_disconnecting(world, key):
    browser = world.browser("member@acme.test")
    response = browser.post(f"/account/connect/{key}", {"password": PASSWORD})
    # A redirect after a form post would be blocked by form-action 'self'.
    assert response.status_code == 200 and 'http-equiv="refresh"' in response.text
    assert "form-action 'self'" in response.headers["content-security-policy"]
    assert "location" not in response.headers
    done = world.connect(browser, key, person(key, email="mo@elsewhere.test"))
    assert done.headers["location"] == "/account"
    assert world.identities() == [{"provider": key, "subject": SUBJECTS[key], "user_id": world.console.member_id}]
    page = browser.get("/account").text
    assert "mo@elsewhere.test" in page and f'action="/account/disconnect/{key}"' in page
    assert f'action="/account/connect/{key}"' not in page
    assert world.sign_in(world.browser(), key).status_code == 303
    assert browser.post(f"/account/disconnect/{key}", {"password": PASSWORD}).headers["location"] == "/account"
    assert world.identities() == []
    assert world.sign_in(world.browser(), key).status_code == 403


def test_one_identity_per_provider(world):
    world.attach(world.console.member_id, "google", "another")
    response = world.connect(world.browser("member@acme.test"), "google")
    assert response.status_code == 400 and len(world.identities()) == 1


@pytest.mark.parametrize("action", ["connect", "disconnect"])
def test_changes_need_the_csrf_token_and_our_origin(world, action):
    browser = world.browser("member@acme.test")
    path = f"/account/{action}/google"
    assert browser.post(path, csrf="wrong").status_code == 403
    assert browser.post(path, headers={"origin": "https://evil.example"}).status_code == 403
    assert world.browser().post(path).headers["location"] == "/login"
    assert browser.get(path).status_code == 405


def test_changes_need_the_password_every_time(world):
    world.attach(world.console.member_id, "microsoft", "m")
    browser = world.browser("member@acme.test")
    assert world.connect(browser, "google").status_code == 303
    for path in ("/account/connect/google", "/account/disconnect/microsoft"):
        for data in ({}, {"password": "not the password"}):
            response = browser.post(path, data)
            assert response.status_code == 403 and 'type="password"' in response.text
            assert "https://accounts.google.com" not in response.text
            assert not [c for c in response.headers.get_list("set-cookie") if c.startswith("sso=")]
    assert len(world.identities()) == 2


def test_the_password_at_confirmation_is_throttled(world):
    browser = world.browser("member@acme.test")
    world.stale()
    for _ in range(5):
        assert browser.post("/account/connect/google", {"password": "guess"}).status_code == 403
    assert browser.post("/account/connect/google", {"password": PASSWORD}).status_code == 429
    assert world.browser().login("member@acme.test").status_code == 303  # counted apart from signing in


def test_someone_without_a_password_signs_in_again_to_confirm(world):
    token = world.invite()
    browser = world.browser()
    world.callback(browser, "google", world.start(browser, f"/invite/{token}/sso/google"))
    csrf(browser)
    world.stale()
    assert 'type="password"' not in browser.get("/account").text
    for password in ("", "anything at all"):
        response = browser.post("/account/connect/microsoft", {"password": password})
        assert response.status_code == 403 and "sign in again" in response.text
    world.sign_in(browser, "google")
    csrf(browser)
    assert world.connect(browser, "microsoft", password="").status_code == 303


def test_the_last_way_in_cannot_be_removed(world):
    token = world.invite()
    browser = world.browser()
    world.callback(browser, "google", world.start(browser, f"/invite/{token}/sso/google"))
    csrf(browser)
    response = browser.post("/account/disconnect/google")
    assert response.status_code == 409 and "only way" in response.text and len(world.identities()) == 1
    world.connect(browser, "microsoft", password="")
    assert browser.post("/account/disconnect/google").status_code == 303
    assert browser.post("/account/disconnect/microsoft").status_code == 409


def test_an_identity_of_a_provider_that_is_off_is_not_a_way_in(world):
    console = world.console
    world.attach(console.member_id, "google", "g-1")
    world.attach(console.member_id, "microsoft", "m")
    console.sql("UPDATE users SET password_hash = '' WHERE id = ?", (console.member_id,))
    app = api.create_app(console.store, console.reader, console.client, "m", BASE,
                         providers={"google": world.providers["google"]})
    browser = Browser(app)
    world.sign_in(browser, "google")
    csrf(browser)
    assert browser.post("/account/disconnect/google").status_code == 409


def test_a_connection_not_finished_in_time_is_refused(world):
    browser = world.browser("member@acme.test")
    response = browser.post("/account/connect/google", {"password": PASSWORD})
    params = world.params(re.search(r'<a [^>]*href="(https://[^"]+)"', response.text).group(1).replace("&amp;", "&"))
    world.stale()
    response = world.callback(browser, "google", params)
    assert response.status_code == 400 and 'href="/account"' in response.text and world.identities() == []


def forged(purpose="connect", value=None) -> str:
    flow = {"state": "s" * 32, "nonce": "n" * 32, "verifier": "v" * 64, "provider": "google",
            "purpose": purpose, "for": value}
    return base64.urlsafe_b64encode(json.dumps(flow).encode()).decode().rstrip("=")


@pytest.mark.parametrize("began", [True, False])
def test_a_forged_connect_cookie(world, began):
    """Whoever holds a session can write any cookie. Only a connection the session itself began counts."""
    browser = world.browser("member@acme.test")
    if began:
        assert browser.post("/account/connect/google", {"password": PASSWORD}).status_code == 200
        browser.http.cookies.delete("sso")
    browser.http.cookies.set("sso", forged())
    response = world.callback(browser, "google", {"state": "s" * 32, "nonce": "n" * 32})
    assert response.status_code == 400 and world.identities() == []


@pytest.mark.parametrize("byte", [b"\xa0", b"\x85", b"\x1f"])
@pytest.mark.parametrize("purpose", ["login", "connect"])
def test_a_sibling_site_cannot_plant_our_cookies(console, byte, purpose):
    """Browsers refuse it a __Host- cookie, but not one whose name only looks the same after trimming."""
    world = World(console, "https://docs.example.com")
    world.attach(console.other_id, "google", "g-1")
    victim = world.browser("member@acme.test")
    header = b"__Host-session=" + victim.http.cookies["__Host-session"].encode()
    victim.http.cookies.clear()
    world.codes["google", "c"] = person("google") | {"nonce": "n" * 32}
    response = victim.http.get(f"/sso/google/callback?code=c&state={'s' * 32}", headers=[
        (b"cookie", header + b"; " + byte + b"__Host-sso=" + forged(purpose).encode())])
    assert response.status_code == 400 and world.exchanges == [] and len(world.identities()) == 1
    planted = victim.http.get("/", headers=[(b"cookie", byte + header)])
    assert planted.headers["location"] == "/login"
    assert victim.http.get("/", headers=[(b"cookie", header)]).status_code == 200


def test_disconnecting_ends_the_other_sessions(world):
    """One of them may belong to whoever connected it."""
    world.attach(world.console.member_id, "google", "g-1")
    thief, owner = world.browser(), world.browser("owner@acme.test")
    world.sign_in(thief, "google")
    member = world.browser("member@acme.test")
    assert signed_in(thief)
    assert member.post("/account/disconnect/google", {"password": PASSWORD}).status_code == 303
    assert signed_in(member) and signed_in(owner) and not signed_in(thief)


@pytest.mark.parametrize("site, direct", [("same-origin", True), (None, True), ("cross-site", False),
                                          ("same-site", False), ("none", False)])
def test_an_invite_link_from_elsewhere_shows_our_page_first(world, site, direct):
    token = world.invite()
    response = world.browser().get(f"/invite/{token}/sso/google", headers={"sec-fetch-site": site} if site else {})
    assert response.headers["location"].startswith("https://accounts.google.com/" if direct else f"/invite/{token}")


def test_an_identity_of_a_disabled_user_can_move(world):
    console = world.console
    world.attach(console.other_id, "google", "g-1")
    member = world.browser("member@acme.test")
    assert world.connect(member, "google").status_code == 400
    console.sql("UPDATE users SET disabled_at = ? WHERE id = ?", (PAST, console.other_id))
    assert world.connect(member, "google").status_code == 303
    assert [row["user_id"] for row in world.identities()] == [console.member_id]


def test_made_up_answers_are_limited_and_real_ones_are_not(world):
    world.attach(world.console.owner_id, "google", "g-1")
    for _ in range(25):
        assert world.sign_in(world.browser(), "google").status_code == 303
    browser = world.browser()
    for _ in range(20):
        params = world.start(browser, "/sso/google")
        assert browser.get(f"/sso/google/callback?code=made-up&state={params['state']}").status_code == 400
    before = len(world.exchanges)
    assert "wait 15 minutes" in world.sign_in(browser, "google").text and len(world.exchanges) == before


def test_a_cookie_with_odd_characters_is_a_bad_request(world):
    browser = world.browser()
    browser.http.cookies.set("sso", forged("invite", "\ud800"))
    assert world.callback(browser, "google", {"state": "s" * 32, "nonce": "n" * 32}).status_code == 400


def test_connect_finished_by_another_users_session(world):
    member = world.browser("member@acme.test")
    page = member.post("/account/connect/google", {"password": PASSWORD}).text
    params = world.params(re.search(r'<a [^>]*href="(https://[^"]+)"', page).group(1).replace("&amp;", "&"))
    owner = world.browser("owner@acme.test")
    owner.http.cookies.set("sso", member.http.cookies["sso"])
    assert world.callback(owner, "google", params).status_code == 400 and world.identities() == []


def test_store_checks_again_while_writing(world):
    member = world.browser("member@acme.test")
    token = member.http.cookies["session"]
    world.stale()
    assert world.store.attach_identity(token, "state", "google", "g", "label") is False
    assert world.store.begin_connect(token, "", "state") is False
    assert world.store.create_identity_session("google", "g") is None
    assert world.identities() == []


# Passwords


@pytest.mark.parametrize("password", ["", PASSWORD, "anything at all"])
def test_no_password_signs_in_a_user_without_one(world, password, monkeypatch):
    world.console.sql("UPDATE users SET password_hash = '' WHERE id = ?", (world.console.member_id,))
    calls = []
    real = auth._scrypt
    monkeypatch.setattr(auth, "_scrypt", lambda *args: calls.append(args[2:]) or real(*args))
    assert auth.verify_password(password, "") is False
    response = world.browser().login("member@acme.test", password)
    assert response.status_code == 401 and "not right" in response.text
    assert calls[0] == calls[1] and len(calls) == 2  # as much work as a wrong password
    # Not even if the hash came out as the placeholder's.
    monkeypatch.setattr(auth, "_scrypt", lambda *args: bytes(32))
    assert auth.verify_password(password, "") is False and auth.verify_password(password, None) is False


def test_reset_removes_identities_and_says_so(world):
    console = world.console
    world.attach(console.member_id, "google", "g-1")
    world.attach(console.owner_id, "google", "g-2")
    token = world.store.create_reset("member@acme.test")
    visitor = world.browser()
    assert "disconnect" in visitor.get(f"/reset/{token}").text
    assert visitor.post(f"/reset/{token}", {"password": "a new long password"}).status_code == 303
    assert [row["user_id"] for row in world.identities()] == [console.owner_id]
    assert world.sign_in(world.browser(), "google").status_code == 403


# Logs and headers


def test_nothing_secret_is_logged(world, caplog):
    world.attach(world.console.owner_id, "google", "g-1")
    with caplog.at_level(logging.DEBUG):
        browser = world.browser()
        params = world.start(browser, "/sso/google")
        world.callback(browser, "google", params, person("google", email="private@mail.test"), code="SECRET-CODE")
        failed = world.browser()
        params2 = world.start(failed, "/sso/google")
        failed.get(f"/sso/google/callback?state={params2['state']}&error=PROVIDER-TEXT&error_description=MORE-TEXT")
        world.sign_in(world.browser(), "microsoft", person("microsoft", email="private@mail.test"))
    ours = " ".join(r.getMessage() for r in caplog.records if not r.name.startswith("httpx"))
    for secret in ("SECRET-CODE", "PROVIDER-TEXT", "MORE-TEXT", "private@mail.test", "secret-value",
                   params["state"], params["nonce"], world.exchanges[0][3], "eyJ"):
        assert secret not in ours, secret


@pytest.mark.parametrize("path, shown", [
    ("/sso/google/callback?code=abc123&state=abc123", "/sso/google/callback?[hidden]"),
    ("/sso/google/callback/?code=abc123", "/sso/google/callback/?[hidden]"),
    ("/invite/abc123/sso/google", "/invite/[hidden]"),
    ("/sso/google", "/sso/google"),
])
def test_the_access_log_hides_the_callback_query(world, path, shown):
    log = logging.getLogger("uvicorn.access")
    record = log.makeRecord(log.name, logging.INFO, "f", 1, '%s - "%s %s HTTP/%s" %d',
                            ("127.0.0.1:1", "GET", path, "1.1", 200), None)
    assert log.filter(record)
    assert shown in record.getMessage() and "abc123" not in record.getMessage()


def test_the_content_security_policy_is_unchanged(world):
    member = world.browser("member@acme.test")
    pages = [world.browser().get("/login"), member.get("/account"), member.post("/account/connect/google", {"password": PASSWORD}),
             world.sign_in(world.browser(), "google")]
    for response in pages:
        assert response.headers["content-security-policy"] == (
            "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; "
            "base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
        assert response.headers["cache-control"] == "no-store"


# Migration


def test_a_version_3_database_keeps_its_users_and_sessions(tmp_path):
    path = tmp_path / "old.db"
    token = "an-old-session"
    with sqlite3.connect(path) as db:
        for statements in store.MIGRATIONS[:3]:
            for statement in statements:
                db.execute(statement)
        db.execute("PRAGMA user_version = 3")
        db.execute("INSERT INTO organisations (id, name, created_at) VALUES (1, 'Old', ?)", (PAST,))
        db.execute("INSERT INTO users VALUES (1, 1, 'a@old.test', 'A', 'hash', 'owner', ?, NULL)", (PAST,))
        db.execute("INSERT INTO sessions VALUES (?, 1, 'csrf', ?, '2999-01-01')",
                   (hashlib.sha256(token.encode()).hexdigest(), PAST))
    opened = Store(path)
    assert opened.session(token).email == "a@old.test" and opened.login_details("a@old.test") == (1, "hash")
    assert not opened.signed_in_recently(token) and opened.identities(1) == {}
    opened.close()
    with sqlite3.connect(path) as db:
        assert db.execute("PRAGMA user_version").fetchone() == (4,)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


# The real exchange


class Endpoint(BaseHTTPRequestHandler):
    seen: list = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        self.seen.append(("GET", self.path))
        self.answer(200, b'{"id_token": "followed"}')

    def do_POST(self):
        body = self.rfile.read(int(self.headers["content-length"])).decode()
        self.seen.append(("POST", self.path, self.headers["content-type"], parse_qs(body)))
        try:
            if self.path == "/ok":
                self.answer(200, b'{"id_token": "the-token", "access_token": "x"}')
            elif self.path == "/big":
                self.answer(200, json.dumps({"id_token": "t", "pad": "x" * sso.MAX_ANSWER}).encode())
            elif self.path == "/slow":
                time.sleep(1)
                self.answer(200, b"{}")
            elif self.path == "/trickle":
                self.send_response(200)
                self.end_headers()
                for _ in range(20):
                    self.wfile.write(b" ")
                    time.sleep(0.1)
            elif self.path in ("/redirect", "/redirect307"):
                self.send_response(302 if self.path == "/redirect" else 307)
                self.send_header("location", "/elsewhere")
                self.end_headers()
            elif self.path == "/bad-json":
                self.answer(200, b"<html>")
            elif self.path == "/no-token":
                self.answer(200, b'["id_token"]')
            elif self.path == "/refused":
                self.answer(400, b'{"error": "invalid_grant"}')
        except OSError:  # the client gave up
            pass

    def answer(self, status, body):
        self.send_response(status)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture(scope="module")
def server():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Endpoint)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def exchange(url):
    provider = dataclasses.replace(sso.google("client", "the-secret"), token_endpoint=url)
    return provider.exchange("the-code", "https://a.test/cb", "the-verifier")


def test_the_real_exchange(server):
    Endpoint.seen.clear()
    assert exchange(f"{server}/ok") == "the-token"
    [(_, _, kind, form)] = Endpoint.seen
    assert kind == "application/x-www-form-urlencoded"
    assert form == {"grant_type": ["authorization_code"], "code": ["the-code"], "client_id": ["client"],
                    "client_secret": ["the-secret"], "redirect_uri": ["https://a.test/cb"],
                    "code_verifier": ["the-verifier"]}


@pytest.mark.parametrize("path, kind", [
    ("big", "too_large"), ("redirect", "http_302"), ("redirect307", "http_307"), ("bad-json", "bad_answer"),
    ("no-token", "bad_answer"), ("refused", "http_400")])
def test_bad_answers(server, path, kind):
    Endpoint.seen.clear()
    with pytest.raises(sso.SsoError) as error:
        exchange(f"{server}/{path}")
    assert error.value.kind == kind and str(error.value) == kind
    assert len(Endpoint.seen) == 1  # nothing followed


@pytest.mark.parametrize("path", ["slow", "trickle"])
def test_a_slow_answer_is_given_up(server, monkeypatch, path):
    monkeypatch.setattr(sso, "TIMEOUT", 0.3)
    start = time.monotonic()
    with pytest.raises(sso.SsoError) as error:
        exchange(f"{server}/{path}")
    assert error.value.kind == "network" and time.monotonic() - start < 1


def test_the_shipped_timeout_and_size():
    assert (sso.TIMEOUT, sso.MAX_ANSWER) == (10, 64 * 1024)
