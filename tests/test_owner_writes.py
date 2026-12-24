"""Owner-only writes check the role inside the transaction that makes the change."""
import pytest

from console_world import add_user
from docclassify.accounts import NotOwner

# One call for each owner-only write, on the targets made by `targets`.
WRITES = {
    "create_invite": lambda s, t, by: s.create_invite(t["org"], "new@acme.test", "member", by=by),
    "cancel_invite": lambda s, t, by: s.cancel_invite(t["org"], t["invite"], by=by),
    "set_role": lambda s, t, by: s.set_role(t["org"], t["member"], "owner", by=by),
    "disable_user": lambda s, t, by: s.disable_user(t["org"], t["member"], by=by),
    "enable_user": lambda s, t, by: s.enable_user(t["org"], t["gone"], by=by),
    "create_key": lambda s, t, by: s.create_key(t["org"], "test", by=by),
    "revoke_key": lambda s, t, by: s.revoke_key(t["key"], t["org"], by=by),
    "set_monthly_limit": lambda s, t, by: s.set_monthly_limit(t["org"], 5, by=by),
}
# The same eight as the console's forms.
ROUTES = {
    "create_invite": ("/team/invite", {"email": "new@acme.test", "role": "member"}),
    "cancel_invite": ("/team/invites/{invite}/cancel", {}),
    "set_role": ("/team/{member}/role", {"role": "owner"}),
    "disable_user": ("/team/{member}/disable", {}),
    "enable_user": ("/team/{gone}/enable", {}),
    "create_key": ("/keys", {"mode": "test", "name": "new"}),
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
