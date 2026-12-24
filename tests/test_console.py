"""Who may do what, document types, keys, usage, escaping and headers."""
import re
import tomllib
from importlib.resources import files
from pathlib import Path

import pytest

from console_world import PASSWORD, concrete, console_routes
from docclassify import console as console_pages
from docclassify import doctypes, type_pages
from docclassify.store import ApiKey

ROOT = Path(__file__).parent.parent
PUBLIC_POSTS = {"/login", "/invite/{token}", "/reset/{token}"}
OWNER_ONLY = {
    ("GET", "/keys"), ("POST", "/keys"), ("GET", "/keys/{id:int}/revoke"), ("POST", "/keys/{id:int}/revoke"),
    ("POST", "/usage/limit"), ("GET", "/team"), ("POST", "/team/invite"),
    ("POST", "/team/invites/{id:int}/cancel"), ("POST", "/team/{id:int}/role"),
    ("GET", "/team/{id:int}/disable"), ("POST", "/team/{id:int}/disable"), ("POST", "/team/{id:int}/enable"),
}


def request(browser, method, path, **kwargs):
    return browser.get(path) if method == "GET" else browser.post(path, **kwargs)


def posts(app):
    return [path for method, path in console_routes(app) if method == "POST"]


@pytest.mark.parametrize("kind", ["no token", "wrong token", "other site", "null origin"])
def test_every_state_change_needs_the_token_and_our_origin(console, kind):
    console.publish()
    console.draft()
    browser = console.owner()
    good = browser.csrf
    before = console.dump()
    csrf, headers = good, {}
    if kind == "no token":
        csrf = ""
    elif kind == "wrong token":
        csrf = "nonsense"
    elif kind == "other site":
        headers = {"origin": "https://evil.example"}
    else:
        headers = {"origin": "null", "sec-fetch-site": "cross-site"}
    routes = posts(console.app)
    assert PUBLIC_POSTS < set(routes) and len(routes) >= 17
    for path in routes:
        if path in PUBLIC_POSTS and "token" in kind:
            continue  # no session, so only the origin can be checked
        response = browser.post(concrete(path), csrf=csrf, headers=headers)
        assert response.status_code == 403, path
        assert ("bad_origin" if headers else "bad_csrf_token") in response.text, path
    assert console.dump() == before
    assert browser.get("/").status_code == 200  # still signed in


@pytest.mark.parametrize("headers", [
    {}, {"origin": "http://127.0.0.1:8000"}, {"origin": "null", "sec-fetch-site": "same-origin"}])
def test_our_own_forms_are_accepted(console, headers):
    assert console.owner().post("/logout", headers=headers).status_code == 303


def test_nothing_changes_without_signing_in(console):
    console.publish()
    before = console.dump()
    visitor = console.browser()
    for method, path in console_routes(console.app):
        if path in PUBLIC_POSTS or path == "/docs" or path.startswith("/static"):  # /docs is public
            continue
        response = request(visitor, method, concrete(path))
        if (method, path) == ("POST", "/types/{key}/test"):
            assert response.status_code == 401, path
        else:
            assert (response.status_code, response.headers.get("location")) == (303, "/login"), path
    assert console.dump() == before and console.client.calls == 0


def test_only_owners_manage_keys_people_and_the_limit(console):
    console.publish()
    console.draft()
    member = console.member()
    token = member.csrf
    routes = console_routes(console.app)
    assert OWNER_ONLY <= set(routes)
    before = console.dump()
    for method, path in routes:
        if (method, path) in OWNER_ONLY:
            response = request(member, method, concrete(path, number=console.owner_id))
            assert response.status_code == 403 and "Only an owner" in response.text, (method, path)
    assert console.dump() == before
    for method, path in routes:  # and nothing else is closed to members
        if (method, path) not in OWNER_ONLY and path not in {"/logout", *PUBLIC_POSTS}:
            member.csrf = token
            if (method, path) == ("POST", "/types/{key}/test"):
                response = console.test(member)
            else:
                response = request(member, method, concrete(path))
            assert response.status_code != 403, (method, path)
    page = member.get("/usage").text
    assert 'href="/keys"' not in page and 'href="/team"' not in page and 'action="/usage/limit"' not in page


def test_other_organisations_get_404_for_every_id(console):
    console.publish()
    console.draft()
    key_id, _ = console.store.create_key(console.org, "live")
    console.store.create_invite(console.org, "pending@acme.test", "member")
    invite_id = console.store.pending_invites(console.org)[0]["id"]
    numbers = {"/keys/": key_id, "/team/invites/": invite_id, "/team/": console.member_id}
    stranger = console.browser("owner@other.test")
    before = console.dump()
    tried = 0
    for method, path in console_routes(console.app):
        if "{key}" in path:
            url = concrete(path)
        elif "{id:int}" in path:
            url = concrete(path, number=next(n for prefix, n in numbers.items() if path.startswith(prefix)))
        else:
            assert "{" not in path or "{token}" in path or "{name}" in path, f"cover the new route {path}"
            continue
        tried += 1
        data = {"version": "1", "role": "member", "state": "on", "name": "x", "accept": "y",
                "definition": "x", "expected": "match"}
        if path == "/types/{key}/test" and method == "POST":
            response = console.test(stranger)
        else:
            response = request(stranger, method, url, **({"data": data} if method == "POST" else {}))
        assert response.status_code == 404, (method, path)
    assert tried >= 15 and console.dump() == before and console.client.calls == 0


@pytest.mark.parametrize("number", [0, 999999, 10**30])
def test_ids_that_do_not_exist(console, number):
    owner = console.owner()
    for path in ("/keys/{}/revoke", "/team/{}/disable", "/team/invites/{}/cancel"):
        assert owner.post(path.format(number)).status_code == 404


def test_a_new_organisation_is_told_how_to_start(console):
    page = console.owner().get("/").text
    assert "Get started" in page and 'href="/types/new"' in page and 'href="/keys"' in page


def form(name="Salary slip", accept=("It is a payslip.",), reject=(), action="save", **more):
    return {"name": name, "accept": [*accept, "", ""], "reject": [*reject, ""], "action": action} | more


def test_draft_publish_and_restore(console):
    member = console.member()
    assert member.post("/types/new", form()).headers["location"] == "/types/salary_slip?done=saved"
    assert console.store.document_types(console.org) == {}
    assert member.post("/types/new", form()).status_code == 400  # the key is taken
    listed = member.get("/types").text
    assert "Unpublished changes" in listed and "Not published" in listed

    response = member.post("/types/salary_slip", form(accept=["It shows net pay."], action="publish"))
    assert response.headers["location"] == "/types/salary_slip/publish"
    page = member.get("/types/salary_slip/publish").text
    assert "Added:</strong> It shows net pay." in page and "first version" in page
    digest = re.search(r'name="definition" value="(\w+)"', page).group(1)
    member.post("/types/salary_slip", form(accept=["Something else."]))
    stale = member.post("/types/salary_slip/publish", {"definition": digest})
    assert "changed while you were looking" in stale.text
    assert console.store.document_types(console.org) == {}
    digest = re.search(r'name="definition" value="(\w+)"', stale.text).group(1)
    assert member.post("/types/salary_slip/publish", {"definition": digest}).headers["location"].endswith("published")
    assert console.store.document_types(console.org)["salary_slip"].version == 1
    assert console.store.drafts(console.org) == {}

    member.post("/types/salary_slip", form(accept=["It shows net pay."], reject=["It is an offer."]))
    page = member.get("/types/salary_slip/publish").text
    assert "Removed:</strong> Something else." in page and "version 1 with version 2" in page
    digest = re.search(r'name="definition" value="(\w+)"', page).group(1)
    member.post("/types/salary_slip/publish", {"definition": digest})

    assert member.post("/types/salary_slip/restore", {"version": "1"}).headers["location"].endswith("restored")
    assert console.store.drafts(console.org)["salary_slip"].accept == ("Something else.",)
    assert console.store.document_types(console.org)["salary_slip"].version == 2
    assert member.post("/types/salary_slip/restore", {"version": "9"}).status_code == 404
    assert member.post("/types/salary_slip/discard").status_code == 303
    assert console.store.drafts(console.org) == {}

    # Saving what is already published leaves no draft.
    member.post("/types/salary_slip", form(accept=["It shows net pay."], reject=["It is an offer."]))
    assert console.store.drafts(console.org) == {}
    assert member.get("/types/salary_slip/publish").headers["location"].endswith("unchanged")


def test_shadow_mode(console):
    console.draft()
    member = console.member()
    assert member.post("/types/salary_slip/shadow", {"state": "on"}).status_code == 400  # not published
    console.publish()
    assert member.post("/types/salary_slip/shadow", {"state": "on"}).status_code == 303
    assert console.store.document_types(console.org)["salary_slip"].shadow
    assert "Shadow mode: on" in member.get("/types/salary_slip").text
    member.post("/types/salary_slip/shadow", {"state": "off"})
    assert not console.store.document_types(console.org)["salary_slip"].shadow


def test_discarding_a_new_type_removes_it(console):
    console.draft()
    owner = console.owner()
    assert owner.post("/types/salary_slip/discard").headers["location"] == "/"
    assert owner.get("/types/salary_slip").status_code == 404


@pytest.mark.parametrize("data", [
    form(name=""), form(name="x" * 101), form(accept=[]), form(accept=["x" * 501]),
    form(accept=[f"rule {i}" for i in range(21)]), form(key="Bad Key"), form(key="other"), form(key="new"),
    form(name="???"),
])
def test_invalid_types_are_explained_and_not_saved(console, data):
    response = console.owner().post("/types/new", data)
    assert response.status_code == 400 and 'role="alert"' in response.text
    assert console.store.drafts(console.org) == {}


def test_editor_works_without_javascript_and_keeps_the_key(console):
    console.publish()
    owner = console.owner()
    page = owner.get("/types/passport").text
    assert page.count('name="accept"') == 1 + type_pages.BLANK_ROWS
    assert 'name="key"' not in page
    owner.post("/types/passport", form(name="Renamed", key="hijack"))
    assert list(console.store.drafts(console.org)) == ["passport"]


def test_starter_templates(console):
    shipped = (files("docclassify") / "starter_types.toml").read_text(encoding="utf-8")
    tested = {}
    for path in ("samples_bahrain/types.toml", "doctypes.toml"):  # every template has sample documents
        tested |= tomllib.loads((ROOT / path).read_text(encoding="utf-8"))
    assert tomllib.loads(shipped).items() <= tested.items()
    owner = console.owner()
    assert len(type_pages.starter_types()) == 11
    for key, template in doctypes.load(ROOT / "doctypes.toml").items():
        page = owner.get(f"/types/new?template={key}").text
        assert f'value="{key}"' in page and template.accept[0].split(":")[0][:20] in page
    assert owner.get("/types/new?template=nope").status_code == 200


def test_api_keys(console):
    console.publish()
    owner = console.owner()
    page = owner.post("/keys", {"mode": "live", "name": "Portal", "password": PASSWORD}).text
    key = re.search(r"dc_live_[\w-]{40,}", page).group(0)
    assert console.store.authenticate(key).org_id == console.org
    listed = owner.get("/keys").text
    assert key not in listed and key[:12] in listed and "Portal" in listed
    [row] = console.store.keys(console.org)
    assert row["last_used_at"] and row["mode"] == "live"
    assert owner.post("/keys", {"mode": "admin"}).status_code == 400
    assert "cannot be undone" in owner.get(f"/keys/{row['id']}/revoke").text
    assert console.store.authenticate(key)  # asking is not revoking
    assert owner.post(f"/keys/{row['id']}/revoke").status_code == 303
    assert console.store.authenticate(key) is None
    assert "Revoked" in owner.get("/keys").text
    assert owner.post(f"/keys/{row['id']}/revoke").status_code == 404


def test_usage_and_csv(console):
    console.publish()
    owner = console.owner()
    _, live = console.store.create_key(console.org, "live")
    headers = {"Authorization": f"Bearer {live}"}
    assert owner.http.post("/v1/checks", headers=headers, data={"expected_type": "passport"},
                           files={"file": ("f", b"x")}).status_code == 200
    console.test(owner)
    console.test(owner)
    month = console.sql("SELECT created_at FROM checks")[0]["created_at"][:7]

    page = owner.get("/usage").text
    assert "3</strong> checks in " in page and "<svg" in page and "Show as a table" in page
    assert "style=" not in page  # the policy forbids inline styles
    for source, total in (("live", 1), ("test", 0), ("console", 2), ("all", 3)):
        assert f"{total}</strong> checks" in owner.get(f"/usage?source={source}").text
    assert "0</strong> checks" in owner.get("/usage?month=2001-02").text

    download = owner.get(f"/usage.csv?month={month}&source=console")
    assert download.headers["content-type"].startswith("text/csv")
    assert "attachment" in download.headers["content-disposition"]
    lines = download.text.splitlines()
    assert lines[0] == "date,type,channel,result,count" and len(lines) == 2
    assert lines[1].endswith(",salary_slip,console,match,2")
    for bad in ("month=2026-13", "month=x", "month=0000-01", "source=all2"):
        assert owner.get(f"/usage?{bad}").status_code == 400
        assert owner.get(f"/usage.csv?{bad}").status_code == 400


HOSTILE = '"><script>alert(1)</script>{{77*77}}'


def test_hostile_names_and_rules_are_escaped(console):
    org = console.store.create_org(HOSTILE)
    token = console.store.create_invite(org, "h@h.test", "owner")
    browser = console.browser()
    invite_page = browser.get(f"/invite/{token}").text
    browser.post(f"/invite/{token}", {"name": HOSTILE, "password": "correct horse battery"})
    browser.login("h@h.test")
    browser.post("/types/new", form(name=HOSTILE, key="bad", accept=[HOSTILE], reject=[HOSTILE + "2"]))
    browser.post("/keys", {"mode": "test", "name": HOSTILE[:60], "password": PASSWORD})
    pages = [invite_page] + [browser.get(path).text for path in (
        "/", "/types/bad", "/types/bad/publish", "/types/bad/test", "/keys", "/team", "/keys/1/revoke",
        f"/team/{console.sql('SELECT id FROM users WHERE org_id = ?', (org,))[0]['id']}/disable")]
    pages.append(console.test(browser, key="bad").text)
    digest = re.search(r'name="definition" value="(\w+)"', pages[3]).group(1)
    browser.post("/types/bad/publish", {"definition": digest})
    pages.append(browser.get("/types/bad").text)
    for page in pages:
        assert "<script>alert" not in page
        assert "5929<" not in page  # the template syntax in the name was not evaluated
    assert sum("&lt;script&gt;" in page for page in pages) >= 8


@pytest.mark.parametrize("path, status", [
    ("/", 200), ("/types/new", 200), ("/types/passport", 200), ("/types/passport/test", 200), ("/keys", 200),
    ("/usage", 200), ("/usage.csv", 200), ("/team", 200), ("/static/app.css", 200), ("/static/app.js", 200),
    ("/types/missing", 404), ("/static/nope", 404), ("/usage?month=x", 400), ("/logout", 405),
])
def test_security_headers_and_html_errors(console, path, status):
    console.publish()
    response = console.owner().get(path)
    assert response.status_code == status
    policy = response.headers["content-security-policy"]
    assert "default-src 'self'" in policy and "frame-ancestors 'none'" in policy and "unsafe" not in policy
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
    # Only our own public files may be cached, never a page.
    public = path.startswith("/static/") and status == 200
    assert response.headers.get_list("cache-control") == ["public, max-age=86400" if public else "no-store"]
    if status != 200:
        assert response.headers["content-type"].startswith("text/html") and "data-error" in response.text


def test_pages_have_no_inline_script_or_style_and_plain_words(console):
    folder = files("docclassify")
    for template in (folder / "templates").iterdir():
        text = template.read_text(encoding="utf-8")
        assert not re.search(r"\sstyle=|<style|\son\w+=|<script(?![^>]*\bsrc=)", text), template.name
        assert not re.search(r"verified|authentic|\|safe", text, re.I), template.name


def test_the_api_keeps_its_json_errors(console):
    browser = console.browser()
    for path, status in (("/v1/nowhere", 404), ("/nowhere", 404), ("/v1/checks", 405)):
        response = browser.get(path)
        assert response.status_code == status and response.json()["error"]["code"]
    assert "content-security-policy" not in browser.get("/v1/document-types").headers
    page = browser.get("/nowhere", headers={"accept": "text/html,*/*"})
    assert page.status_code == 404 and "data-error" in page.text
    assert "data-error" not in browser.get("/v1/nowhere", headers={"accept": "text/html"}).text


def test_crashes_show_a_page_and_say_nothing(console, monkeypatch, caplog):
    owner = console.owner()

    def explode(*args):
        raise RuntimeError("SECRET-DETAIL")

    monkeypatch.setattr(console.store, "drafts", explode)
    response = owner.get("/")
    assert response.status_code == 500 and "data-error" in response.text
    assert response.headers["content-security-policy"]
    assert "SECRET-DETAIL" not in response.text + caplog.text


@pytest.mark.parametrize("headers, status", [
    ({"content-length": "300000"}, 413), ({"transfer-encoding": "chunked"}, 411)])
def test_form_size_is_limited(console, headers, status):
    assert console.browser().post("/login", headers=headers).status_code == status


def test_overview_points_out_what_needs_attention(console):
    member = console.member()
    console.store.publish(console.org, type_pages.starter_types())
    console.store.set_shadow(console.org, "passport", True)
    member.post("/types/new", form(name="Lease", key="lease"))
    key = console.store.create_key(console.org, "live")
    api_key = ApiKey(key[0], console.org, "live")
    for i in range(20):
        console.store.begin_check(check_id=f"c{i}", key=api_key, type_key="salary_slip", type_version=1,
                                  model="m", shadow=False)
        console.store.finish_check(f"c{i}", route="text", verdict="needs_review" if i < 5 else "match",
                                   reason_code="uncertain", error_code=None, duration_ms=1, cost=0)
    page = member.get("/").text
    assert "25% of checks were sent to review." in page and "In shadow mode" in page
    assert "Not published yet, so the API cannot use it." in page
    assert page.count('<rect class="match"') == 2  # one day, and one row of the table
    assert "style=" not in page
    listed = member.get("/types").text
    assert "Lease" in listed and 'href="/types/lease/test"' in listed


def test_odd_months_are_a_bad_request(console):
    assert console.member().get("/usage.csv?month=\u0662026-12").status_code == 400
    assert console.member().get("/usage.csv?month=2\u0660\u0662\u0666-12").status_code == 400


@pytest.mark.parametrize("highest, scale", [(0, 2), (1, 2), (3, 4), (17, 20), (192, 200), (1601, 2000)])
def test_the_chart_ends_on_a_round_number(highest, scale):
    assert console_pages._scale(highest) == scale


def test_the_widget_page_shows_code_for_this_type(console):
    console.publish()
    page = console.member().get("/types/salary_slip/widget").text
    assert "data-docclassify=&#34;salary_slip&#34;" in page and "http://127.0.0.1:8000/widget.js" in page
    assert "Publish this type first" not in page and "style=" not in page
    console.draft(key="lease", name="lease")
    assert "Publish this type first" in console.member().get("/types/lease/widget").text
    assert console.member().get("/types/missing/widget").status_code == 404
