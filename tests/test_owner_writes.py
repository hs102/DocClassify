"""Owner-only writes check the role inside the transaction that makes the change."""
import re

import pytest

from console_world import PASSWORD, add_user
from docclassify.accounts import NotOwner
from test_sso import world  # noqa: F401 (a fixture)


def proof(store, user_id):
    """What the console passes on once the user's password was right."""
    [(email, password_hash)] = store._rows("SELECT email, password_hash FROM users WHERE id = ?", (user_id,))
    return store.create_session(user_id, password_hash) or "", password_hash


# One call for each owner-only write, on the targets made by `targets`.
WRITES = {
    "create_invite": lambda s, t, by: s.create_invite(t["org"], "new@acme.test", "member", by=by, proof=proof(s, by)),
    "cancel_invite": lambda s, t, by: s.cancel_invite(t["org"], t["invite"], by=by),
    "set_role": lambda s, t, by: s.set_role(t["org"], t["member"], "owner", by=by, proof=proof(s, by)),
    "disable_user": lambda s, t, by: s.disable_user(t["org"], t["member"], by=by),
    "enable_user": lambda s, t, by: s.enable_user(t["org"], t["gone"], by=by, proof=proof(s, by)),
    "create_key": lambda s, t, by: s.create_key(t["org"], "test", by=by, proof=proof(s, by)),
    "revoke_key": lambda s, t, by: s.revoke_key(t["key"], t["org"], by=by),
    "set_monthly_limit": lambda s, t, by: s.set_monthly_limit(t["org"], 5, by=by),
}
# The same eight as the console's forms.
ROUTES = {
    "create_invite": ("/team/invite", {"email": "new@acme.test", "role": "member", "password": PASSWORD}),
    "cancel_invite": ("/team/invites/{invite}/cancel", {}),
    "set_role": ("/team/{member}/role", {"role": "owner", "password": PASSWORD}),
    "disable_user": ("/team/{member}/disable", {}),
    "enable_user": ("/team/{gone}/enable", {"password": PASSWORD}),
    "create_key": ("/keys", {"mode": "test", "name": "new", "password": PASSWORD}),
    "revoke_key": ("/keys/{key}/revoke", {}),
    "set_monthly_limit": ("/usage/limit", {"limit": "5"}),
}


def targets(world) -> dict:
    """Something for every write to change."""
    store, org = world.store, world.org
    member = add_user(store, org, "target@acme.test", "member")
    gone = add_user(store, org, "gone@acme.test", "member")
    store.disable_user(org, gone)
    store.create_invite(org, "waiting@acme.test", "member")
    return {"org": org, "member": member, "gone": gone, "key": store.create_key(org, "live")[0],
            "invite": store.pending_invites(org)[0]["id"]}


def former_owner(world, how: str) -> int:
    add_user(world.store, world.org, "boss@acme.test")
    if how == "demoted":
        world.store.set_role(world.org, world.owner_id, "member")
    else:
        world.store.disable_user(world.org, world.owner_id)
    return world.owner_id


ACTORS = {
    "demoted owner": lambda world: former_owner(world, "demoted"),
    "disabled owner": lambda world: former_owner(world, "disabled"),
    "member": lambda world: world.member_id,
    "another organisation's owner": lambda world: world.other_id,
}


@pytest.mark.parametrize("actor", ACTORS)
@pytest.mark.parametrize("method", WRITES)
def test_only_a_current_owner_may_write(console, method, actor):
    by = ACTORS[actor](console)
    made = targets(console)  # after any demotion, which would cancel the invite
    before = console.dump()
    with pytest.raises(NotOwner):
        WRITES[method](console.store, made, by)
    assert console.dump() == before


@pytest.mark.parametrize("method", WRITES)
def test_a_current_owner_may_write(console, method):
    made = targets(console)
    before = console.dump()
    WRITES[method](console.store, made, console.owner_id)
    assert console.dump() != before


def test_an_owner_revoking_a_key_has_to_name_the_organisation(console):
    key = targets(console)["key"]
    before = console.dump()
    with pytest.raises(NotOwner):
        console.store.revoke_key(key, by=console.owner_id)
    assert console.dump() == before


@pytest.mark.parametrize("method", ROUTES)
def test_an_owner_demoted_while_their_request_runs_changes_nothing(console, monkeypatch, method):
    add_user(console.store, console.org, "boss@acme.test")
    made = targets(console)
    browser = console.owner()
    demote, original = console.store.set_role, getattr(console.store, method)
    before = []

    def demoted_first(*args, **kwargs):
        demote(console.org, console.owner_id, "member")
        before.append(console.dump())  # demoting cancels invites, so only now
        return original(*args, **kwargs)

    monkeypatch.setattr(console.store, method, demoted_first)
    path, form = ROUTES[method]
    response = browser.post(path.format(**made), form)
    assert response.status_code == 403, response.text
    assert "Your access has changed" in response.text
    assert console.dump() == before[0]


# Whoever holds a stolen session must not be able to let themselves in for good.

LETS_IN = ("create_invite", "set_role", "enable_user", "create_key")


def without_password(method, made, **extra):
    path, form = ROUTES[method]
    return path.format(**made), {name: value for name, value in form.items() if name != "password"} | extra


@pytest.mark.parametrize("method", LETS_IN)
@pytest.mark.parametrize("extra", [{}, {"password": ""}, {"password": "not the password"}])
def test_a_session_alone_lets_nobody_in(console, method, extra):
    made = targets(console)
    owner, before = console.owner(), console.dump()
    path, form = without_password(method, made, **extra)
    response = owner.post(path, form)
    assert response.status_code == (200 if not extra and method in ("set_role", "enable_user") else 403)
    assert 'type="password"' in response.text
    assert console.dump() == before


@pytest.mark.parametrize("method", LETS_IN)
def test_the_store_wants_proof_too(console, method):
    made = targets(console)
    good = proof(console.store, console.owner_id)
    member = proof(console.store, console.member_id)
    call = {
        "create_invite": lambda p: console.store.create_invite(made["org"], "n@acme.test", "owner",
                                                               by=console.owner_id, proof=p),
        "set_role": lambda p: console.store.set_role(made["org"], made["member"], "owner", by=console.owner_id, proof=p),
        "enable_user": lambda p: console.store.enable_user(made["org"], made["gone"], by=console.owner_id, proof=p),
        "create_key": lambda p: console.store.create_key(made["org"], "live", by=console.owner_id, proof=p),
    }[method]
    before = console.dump()
    for bad in (None, (good[0], ""), (good[0], "another hash"), ("", good[1]), member):
        with pytest.raises(NotOwner):
            call(bad)
    assert console.dump() == before
    call(good)
    assert console.dump() != before


@pytest.mark.parametrize("method", ["set_role", "enable_user"])
def test_the_password_page_finishes_the_change(console, method):
    made = targets(console)
    owner, before = console.owner(), console.dump()
    path, form = without_password(method, made)
    page = owner.post(path, form).text
    assert 'role="alert"' not in page  # nothing went wrong yet
    hidden = dict(re.findall(r'type="hidden" name="(\w+)" value="([^"]*)"', page))
    assert owner.post(path, hidden | {"password": PASSWORD}).status_code == 303
    assert console.dump() != before


def test_a_wrong_password_keeps_what_was_typed(console):
    owner = console.owner()
    page = owner.post("/team/invite", {"email": '"x@acme.test', "role": "owner", "password": "wrong"}).text
    assert 'value="&#34;x@acme.test"' in page and '<option value="owner" selected>' in page
    page = owner.post("/keys", {"name": "Portal", "mode": "live", "password": "wrong"}).text
    assert 'value="Portal"' in page and '<option value="live" selected>' in page
    assert 'value="wrong"' not in page


def test_guessing_the_password_with_a_stolen_session_is_limited(console):
    owner, before = console.owner(), console.dump()
    statuses = [owner.post("/keys", {"mode": "live", "password": f"guess {i}"}).status_code for i in range(6)]
    assert statuses == [403] * 5 + [429]
    assert owner.post("/keys", {"mode": "live", "password": PASSWORD}).status_code == 429
    assert console.dump() == before


@pytest.mark.parametrize("method", LETS_IN)
def test_an_owner_without_a_password_needs_a_recent_sign_in(world, method):  # noqa: F811
    console = world.console
    made = targets(console)
    world.attach(console.owner_id, "google", "g-1")
    console.sql("UPDATE users SET password_hash = '' WHERE id = ?", (console.owner_id,))
    owner = world.browser()
    assert world.sign_in(owner, "google").status_code == 303
    owner.csrf = re.search(r'name="csrf" value="([^"]+)"', owner.get("/").text).group(1)
    path, form = without_password(method, made)
    world.stale()
    before = console.dump()
    response = owner.post(path, form)
    assert response.status_code == 403 and "sign in again" in response.text
    assert 'type="password"' not in response.text and console.dump() == before
    assert "sign in again" in owner.get("/keys").text and "sign in again" in owner.get("/team").text

    assert world.sign_in(owner, "google").status_code == 303
    owner.csrf = re.search(r'name="csrf" value="([^"]+)"', owner.get("/").text).group(1)
    assert owner.post(path, form).status_code in (200, 303)
    assert console.dump() != before


def test_strangers_failing_to_sign_in_do_not_block_a_signed_in_owner(console):
    owner, stranger = console.owner(), console.browser()
    for _ in range(6):
        blocked = stranger.login("owner@acme.test", "wrong password")
    assert blocked.status_code == 429
    assert owner.post("/keys", {"mode": "test", "password": PASSWORD}).status_code == 200
