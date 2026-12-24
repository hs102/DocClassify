"""The console: signing in, the overview, API keys, usage and the team. Types are in type_pages."""
import base64
import calendar
import csv
import hashlib
import hmac
import io
import json
import logging
import re
import secrets
from collections import Counter
from datetime import datetime, timezone
from functools import partial
from importlib.resources import files

from starlette.responses import Response

from . import auth, sso, type_pages
from .accounts import ROLES, LastOwner
from .checks import ApiError
from .store import MODES
from .web import Page, Web, templates

CHANNELS = ("all", "live", "test", "widget", "console")
MONTHS_OFFERED = 24
HIGH_SHARE, ENOUGH_CHECKS = 0.15, 20  # when to point out a type's results
NOT_FOUND = (404, "not_found", "There is nothing at this address.")
ACCESS_CHANGED = (403, "access_changed", "Your access has changed. Reload the page.")
BAD_LINK = (404, "bad_link", "This link is no longer valid. Ask for a new one.")
RESULTS = {"match": "Match", "no_match": "No match", "needs_review": "Needs review",
           "incomplete": "Not finished"}
STATIC = {"app.css": "text/css", "app.js": "text/javascript", "theme.js": "text/javascript",
          "logo.svg": "image/svg+xml", "logo-light.svg": "image/svg+xml", "chevron.svg": "image/svg+xml",
          "favicon.svg": "image/svg+xml", "icon-180.png": "image/png",
          "google.svg": "image/svg+xml", "microsoft.svg": "image/svg+xml",
          "geist.woff2": "font/woff2"}
FLOW_SECONDS = 600  # to get from our page to the provider and back

log = logging.getLogger(__name__)


def result_name(result: str) -> str:
    return RESULTS.get(result) or f"Not checked: {result.replace('_', ' ')}"


def _encode_flow(flow: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(flow).encode()).decode().rstrip("=")


def _decode_flow(cookie: str) -> dict | None:
    """What the flow cookie says, if it has the right shape. Nothing in it is trusted."""
    try:
        flow = json.loads(base64.urlsafe_b64decode(cookie + "=" * (-len(cookie) % 4)))
    except (ValueError, RecursionError):
        return None
    wanted = {"state", "nonce", "verifier", "provider", "purpose"}
    if not isinstance(flow, dict) or not all(
            isinstance(flow.get(name), str) and flow[name] and flow[name].isascii() for name in wanted):
        return None
    kind = {"login": type(None), "invite": str, "connect": type(None)}.get(flow["purpose"])
    return flow if kind and isinstance(flow.get("for"), kind) and str(flow["for"]).isascii() else None


def _same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8", "surrogatepass"), b.encode("utf-8", "surrogatepass"))


def _id(page: Page) -> int:
    number = page.request.path_params["id"]
    if number > 2**62:  # more than SQLite holds
        raise ApiError(*NOT_FOUND)
    return number


class Console:
    def __init__(self, web: Web):
        self.web, self.store = web, web.store
        self.throttle = auth.Throttle()
        self.proofs = auth.Throttle()  # apart, or strangers failing to sign in could block a signed-in owner
        self.callbacks = auth.Throttle(per_email=20)  # answers from providers, by address only
        folder = files("docclassify") / "static"
        self.static = {name: (folder / name).read_bytes() for name in STATIC}
        templates.globals["version"] = hashlib.sha256(b"".join(self.static.values())).hexdigest()[:12]

    def routes(self) -> list:
        route = self.web.route
        return (self.sso_routes() if self.web.providers else []) + [
            route("/static/{name}", self.static_file, public=True),
            route("/login", self.login_form, public=True),
            route("/login", self.login, method="POST", public=True),
            route("/logout", self.web.sign_out, method="POST"),
            route("/invite/{token}", self.invite_form, public=True),
            route("/invite/{token}", self.accept_invite, method="POST", public=True),
            route("/reset/{token}", self.reset_form, public=True),
            route("/reset/{token}", self.reset, method="POST", public=True),
            route("/", self.overview),
            route("/keys", self.keys, owner=True),
            route("/keys", self.create_key, method="POST", owner=True),
            route("/keys/{id:int}/revoke", self.confirm_revoke, owner=True),
            route("/keys/{id:int}/revoke", self.revoke, method="POST", owner=True),
            route("/usage", self.usage),
            route("/usage.csv", self.usage_csv),
            route("/usage/limit", self.set_limit, method="POST", owner=True),
            route("/team", self.team, owner=True),
            route("/team/invite", self.create_invite, method="POST", owner=True),
            route("/team/invites/{id:int}/cancel", self.cancel_invite, method="POST", owner=True),
            route("/team/{id:int}/role", self.set_role, method="POST", owner=True),
            route("/team/{id:int}/disable", self.confirm_disable, owner=True),
            route("/team/{id:int}/disable", self.disable, method="POST", owner=True),
            route("/team/{id:int}/enable", self.enable, method="POST", owner=True),
        ]

    def static_file(self, page):
        name = page.request.path_params["name"]
        if name not in self.static:
            raise ApiError(*NOT_FOUND)
        # Pages ask for app.css and app.js by version, so a new release is never mixed with old files.
        return Response(self.static[name], media_type=STATIC[name], headers={"Cache-Control": "public, max-age=86400"})

    # Signing in

    def login_form(self, page):
        token = self.web.token(page)
        if token and self.store.session(token):
            return self.web.redirect("/")
        notice = "Your password has been changed. Sign in with it." if "reset" in page.request.query_params else None
        return self.web.render("login.html", notice=notice)

    def login(self, page):
        email, password = page.field("email").lower(), page.secret("password")
        address = _address(page)
        if not self.throttle.attempt(email, address):
            return self.web.render("login.html", status=429, email=email,
                                   error="Too many attempts. Please wait 15 minutes and try again.")
        details = self.store.login_details(email)
        try:
            right = auth.verify_password(password, details[1] if details else None)
        except auth.Busy:
            return self.web.render("login.html", status=503, email=email,
                                   error="Too many people are signing in. Please try again in a moment.")
        token = self.store.create_session(*details) if right else None
        if not token:
            return self.web.render("login.html", status=401, email=email,
                                   error="The email address or password is not right.")
        self.throttle.succeeded(email, address)
        return self.web.sign_in(page, token)

    def invite_form(self, page, error=None, status=200):
        invite = self.store.invite(page.request.path_params["token"])
        if not invite:
            raise ApiError(*BAD_LINK)
        return self.web.render("set_password.html", status=status, invite=invite, email=invite.email,
                               invite_token=page.request.path_params["token"], name=page.field("name"), error=error)

    def accept_invite(self, page):
        token, name = page.request.path_params["token"], page.field("name")
        if not self.store.invite(token):  # before hashing, so bad links cost us nothing
            raise ApiError(*BAD_LINK)
        password = page.secret("password")
        try:
            if not name or len(name) > 100:
                raise ValueError("Enter your name, 100 characters at most")
            auth.check_new_password(password)
            password_hash = auth.hash_password(password)
            user_id = self.store.accept_invite(token, name, password_hash)
        except ValueError as error:  # includes auth.Busy
            return self.invite_form(page, str(error), 400)
        return self.web.sign_in(page, self.store.create_session(user_id, password_hash))

    def reset_form(self, page, error=None, status=200):
        email = self.store.reset_email(page.request.path_params["token"])
        if not email:
            raise ApiError(*BAD_LINK)
        return self.web.render("set_password.html", status=status, email=email, error=error)

    def reset(self, page):
        token, password = page.request.path_params["token"], page.secret("password")
        email = self.store.reset_email(token)
        if not email:
            raise ApiError(*BAD_LINK)
        try:
            auth.check_new_password(password)
            password_hash = auth.hash_password(password)
        except ValueError as error:  # includes auth.Busy
            return self.reset_form(page, str(error), 400)
        if not self.store.use_reset(token, password_hash):
            raise ApiError(*BAD_LINK)
        self.throttle.clear(email)  # whoever has the link may sign in at once
        self.proofs.clear(email)
        return self.web.forget(self.web.redirect("/login?reset=1"))

    # Signing in with Google or Microsoft. These pages exist only when one of them is configured.

    def sso_routes(self) -> list:
        route = self.web.route
        return [
            route("/sso/{provider}", self.sso_login, public=True),
            route("/sso/{provider}/callback", self.sso_callback, public=True),
            route("/invite/{token}/sso/{provider}", self.sso_invite, public=True),
            route("/account", self.account),
            route("/account/connect/{provider}", self.connect, method="POST"),
            route("/account/disconnect/{provider}", self.disconnect, method="POST"),
        ]

    def _provider(self, page) -> sso.Provider:
        provider = self.web.providers.get(page.request.path_params["provider"])
        if not provider:
            raise ApiError(*NOT_FOUND)
        return provider

    def _redirect_uri(self, provider) -> str:
        return f"{self.web.base_url}/sso/{provider.key}/callback"  # never built from the request

    def _begin(self, provider, purpose: str, value: str | None = None) -> tuple[str, str, str]:
        """(the provider's address, the cookie that has to come back with the answer, the state)"""
        state, nonce, verifier = (secrets.token_urlsafe(size) for size in (32, 32, 48))
        url = provider.authorize_url(self._redirect_uri(provider), state, nonce, verifier)
        return url, _encode_flow({"state": state, "nonce": nonce, "verifier": verifier, "provider": provider.key,
                                  "purpose": purpose, "for": value}), state

    def _keep_flow(self, response: Response, cookie: str) -> Response:
        response.set_cookie(self.web.flow_cookie, cookie, max_age=FLOW_SECONDS, path="/",
                            secure=self.web.secure_cookie, httponly=True, samesite="lax")
        return response

    def _leave(self, provider, purpose: str, value: str | None = None) -> Response:
        url, cookie, _ = self._begin(provider, purpose, value)
        return self._keep_flow(self.web.redirect(url), cookie)

    def sso_login(self, page):
        return self._leave(self._provider(page), "login")

    def sso_invite(self, page):
        provider, token = self._provider(page), page.request.path_params["token"]
        if not self.store.invite(token):
            raise ApiError(*BAD_LINK)
        if page.request.headers.get("sec-fetch-site", "same-origin") != "same-origin":
            # A link from elsewhere would skip the page that says whose organisation this is.
            return self.web.redirect(f"/invite/{token}")
        return self._leave(provider, "invite", token)

    def sso_callback(self, page):
        response = self._finish(page, self._provider(page))
        response.delete_cookie(self.web.flow_cookie, path="/", secure=self.web.secure_cookie, httponly=True,
                               samesite="lax")
        return response

    def _finish(self, page, provider) -> Response:
        query = page.request.query_params
        flow = _decode_flow(self.web.cookie_from(page.request, self.web.flow_cookie))
        if not flow or flow["provider"] != provider.key or not _same(query.get("state", ""), flow["state"]):
            return self._failed(provider, "bad_state", None)
        if "error" in query:  # also when the person cancels
            return self._failed(provider, "provider_error", flow)
        if not query.get("code"):
            return self._failed(provider, "no_code", flow)
        address = _address(page)  # each answer costs a request to the provider, and anyone can make one up
        if not self.callbacks.attempt(address, address):
            return self._failed(provider, "throttled", flow, "Too many attempts. Please wait 15 minutes and try again.")
        try:
            who = provider.identity(query["code"], self._redirect_uri(provider), flow["verifier"], flow["nonce"])
        except sso.SsoError as error:
            return self._failed(provider, error.kind, flow)
        self.callbacks.succeeded(address, address)

        if flow["purpose"] == "connect":
            try:
                if not self.store.attach_identity(self.web.token(page), flow["state"], provider.key, who.subject,
                                                  who.email):
                    return self._failed(provider, "not_begun_here", flow)
            except ValueError as error:
                return self._failed(provider, "already_connected", flow, f"{error}.")
            return self.web.redirect("/account")

        if flow["purpose"] == "invite":
            try:
                self.store.accept_invite_with_identity(flow["for"], provider.key, who.subject, who.email, who.name)
            except ValueError as error:
                return self._failed(provider, "invite_refused", flow, f"{error}.")
        token = self.store.create_identity_session(provider.key, who.subject)
        if token:
            return self.web.sign_in(page, token)
        # The same words whether or not the address has an account.
        log.warning("Sign-in with %s failed: not_connected", provider.key)
        return self.web.render(
            "sso_message.html", status=403, title="Not connected", back="/login", back_label="Back to sign in",
            message=f"This {provider.name} account is not connected to an account here. Sign in with your password "
                    f"and connect {provider.name} under Account, or use your invite link.")

    def _failed(self, provider, kind: str, flow: dict | None, message: str | None = None) -> Response:
        log.warning("Sign-in with %s failed: %s", provider.key, kind)
        back, label = "/login", "Back to sign in"
        if flow and flow["purpose"] == "invite":
            back, label = f"/invite/{flow['for']}", "Back to the invite"
        elif flow and flow["purpose"] == "connect":
            back, label = "/account", "Back to your account"
        return self.web.render(
            "sso_message.html", status=400, title="That did not work", back=back, back_label=label,
            message=message or f"Signing in with {provider.name} was not completed. Please try again.")

    # The account

    def account(self, page, status=200, **values):
        return self.web.render("account.html", page, status, connected=self.store.identities(page.session.user_id),
                               **self._asks(page), **values)

    def _asks(self, page) -> dict:
        """What a page with a form that needs proof has to show: a password box, or that the sign-in is too old."""
        ask = self.store.has_password(page.session.user_id)
        return {"ask_password": ask, "stale": not ask and not self.store.signed_in_recently(self.web.token(page))}

    def _prove(self, page, refuse) -> tuple[tuple[str, str] | None, Response | None]:
        """Changing how someone signs in, or letting anyone or anything in, takes their password every time, so
        that a stolen session is not enough. Without a password it takes a recent sign-in. Returns the proof for
        the store, or a refusal made with `refuse(page, status, error=...)`."""
        token = self.web.token(page)
        if not self.store.has_password(page.session.user_id):
            if self.store.signed_in_recently(token):
                return (token, ""), None
            return None, refuse(page, 403, error="Sign out and sign in again, then try again.")
        email, password, address = page.session.email, page.secret("password"), _address(page)
        if not password:
            return None, refuse(page, 403, error="Enter your password to continue.")
        if not self.proofs.attempt(email, address):
            return None, refuse(page, 429, error="Too many attempts. Please wait 15 minutes and try again.")
        details = self.store.login_details(email)
        try:
            right = auth.verify_password(password, details[1] if details else None)
        except auth.Busy as error:
            return None, refuse(page, 503, error=str(error))
        if not right:
            return None, refuse(page, 403, error="That password is not right.")
        self.proofs.succeeded(email, address)
        return (token, details[1]), None

    def connect(self, page):
        provider = self._provider(page)
        proof, refused = self._prove(page, self.account)
        if refused:
            return refused
        url, cookie, state = self._begin(provider, "connect")
        if not self.store.begin_connect(*proof, state):
            raise ApiError(*ACCESS_CHANGED)
        # A redirect after a form post would be stopped by form-action 'self', so the page moves on itself.
        return self._keep_flow(self.web.render("leaving.html", page, provider=provider, url=url), cookie)

    def disconnect(self, page):
        provider = self._provider(page)
        proof, refused = self._prove(page, self.account)
        if refused:
            return refused
        try:
            if not self.store.detach_identity(*proof, provider.key, tuple(self.web.providers)):
                raise ApiError(*ACCESS_CHANGED)
        except ValueError as error:
            return self.account(page, 409, error=f"{error}.")
        return self.web.redirect("/account")

    # Overview

    def overview(self, page):
        org, month = page.session.org_id, _this_month()
        rows = self.store.month_usage(org, month)
        types = type_pages.summaries(self.store, org, rows)
        split = _count(rows)
        has_key = any(not key["revoked_at"] for key in self.store.keys(org))
        tested = self.store.has_console_checks(org)
        return self.web.render(
            "overview.html", page, month=month, types=types, split=split, total=sum(split.values()),
            **_by_day(rows, month), attention=_attention(types), has_type=bool(types), tested=tested,
            has_key=has_key, new=not (types and tested and has_key))

    # API keys

    def keys(self, page, status=200, **values):
        return self.web.render("keys.html", page, status, keys=self.store.keys(page.session.org_id),
                               **self._asks(page), **values)

    def create_key(self, page):
        mode, name = page.field("mode"), " ".join(page.field("name").split())
        if mode not in MODES or len(name) > 60:
            return self.keys(page, 400, error="Choose test or live, and a name of 60 characters at most.")
        proof, refused = self._prove(page, partial(self.keys, name=name, mode=mode))
        if refused:
            return refused
        _, key = self.store.create_key(page.session.org_id, mode, name, by=page.session.user_id, proof=proof)
        return self.keys(page, new_key=key)

    def _active_key(self, page) -> dict:
        number = _id(page)
        for key in self.store.keys(page.session.org_id):
            if key["id"] == number and not key["revoked_at"]:
                return key
        raise ApiError(*NOT_FOUND)

    def confirm_revoke(self, page):
        key = self._active_key(page)
        return self.web.render(
            "confirm.html", page, title="Revoke this key?", button="Revoke key", back="/keys",
            message=f"{key['name'] or 'Unnamed key'} ({key['prefix']}..., {key['mode']}) will stop working "
                    "at once. This cannot be undone.")

    def revoke(self, page):
        self.store.revoke_key(self._active_key(page)["id"], page.session.org_id, by=page.session.user_id)
        return self.web.redirect("/keys")

    # Usage

    def _usage(self, page) -> tuple[str, str, list[dict]]:
        query = page.request.query_params
        month, channel = query.get("month") or _this_month(), query.get("source") or "all"
        if not re.fullmatch(r"[1-9][0-9]{3}-(0[1-9]|1[0-2])", month) or channel not in CHANNELS:
            raise ApiError(400, "invalid_request", "Choose a month and a source from the lists.")
        rows = self.store.month_usage(page.session.org_id, month)
        return month, channel, [row for row in rows if channel in ("all", row["channel"])]

    def usage(self, page, status=200, **values):
        month, channel, rows = self._usage(page)
        breakdown, totals = Counter(), Counter()
        for row in rows:
            totals[row["type"]] += row["count"]
            breakdown[row["type"], row["result"]] += row["count"]
        now = datetime.now(timezone.utc)
        months = [f"{(now.year * 12 + now.month - 1 - back) // 12}-{(now.month - 1 - back) % 12 + 1:02}"
                  for back in range(MONTHS_OFFERED)]
        plan, own, _ = self.store.limits(page.session.org_id)
        return self.web.render(
            "usage.html", page, status, month=month, months=months, channel=channel, channels=CHANNELS,
            **_by_day(rows, month), total=sum(breakdown.values()),
            breakdown=[(kind, result_name(result), count) for (kind, result), count in sorted(
                breakdown.items(), key=lambda item: (-totals[item[0][0]], item[0][0], -item[1]))],
            plan=plan, own=own, **values)

    def usage_csv(self, page):
        month, channel, rows = self._usage(page)
        out = io.StringIO()
        writer = csv.DictWriter(out, ("date", "type", "channel", "result", "count"))
        writer.writeheader()
        writer.writerows(rows)
        return Response(out.getvalue(), media_type="text/csv; charset=utf-8", headers={
            "Content-Disposition": f'attachment; filename="usage-{month}-{channel}.csv"'})

    def set_limit(self, page):
        text = page.field("limit")
        try:
            if text and not (text.isascii() and text.isdigit() and len(text) <= 13):
                raise ValueError("Enter a whole number, or leave the box empty")
            self.store.set_monthly_limit(page.session.org_id, int(text) if text else None, by=page.session.user_id)
        except ValueError as error:
            return self.usage(page, 400, error=str(error))
        return self.web.redirect("/usage")

    # Team

    def team(self, page, status=200, **values):
        org = page.session.org_id
        return self.web.render("team.html", page, status, users=self.store.users(org),
                               invites=self.store.pending_invites(org), **self._asks(page), **values)

    def create_invite(self, page):
        email, role = page.field("email"), page.field("role")
        refuse = partial(self.team, invite_email=email, invite_role=role)
        proof, refused = self._prove(page, refuse)
        if refused:
            return refused
        try:
            token = self.store.create_invite(page.session.org_id, email, role, by=page.session.user_id, proof=proof)
        except ValueError as error:
            return refuse(page, 400, error=str(error))
        return self.team(page, link=f"{self.web.base_url}/invite/{token}")

    def cancel_invite(self, page):
        if not self.store.cancel_invite(page.session.org_id, _id(page), by=page.session.user_id):
            raise ApiError(*NOT_FOUND)
        return self.web.redirect("/team")

    def _member(self, page, disabled: bool) -> dict:
        number = _id(page)
        for user in self.store.users(page.session.org_id):
            if user["id"] == number and bool(user["disabled_at"]) == disabled:
                return user
        raise ApiError(*NOT_FOUND)

    def _confirm_access(self, page, title: str, button: str, message: str, **fields):
        """The refusal for the buttons in the list of members, which have no room for a password: a page that
        asks for it and posts the same form again."""
        def refuse(page, status, error):
            asks = self._asks(page)
            if asks["ask_password"] and "password" not in page.form:
                status, error = 200, None  # the first press of the button, so nothing went wrong
            return self.web.render("confirm.html", page, status, title=title, button=button, message=message,
                                   back="/team", fields=fields, harmless=True, error=error, **asks)
        return refuse

    def set_role(self, page):
        user, role = self._member(page, disabled=False), page.field("role")
        if role not in ROLES:
            return self.team(page, 400, error="The role is owner or member")
        proof, refused = self._prove(page, self._confirm_access(
            page, "Change this role?", "Change role",
            f"{user['name']} ({user['email']}) will be {'an owner' if role == 'owner' else 'a member'}.", role=role))
        if refused:
            return refused
        try:
            if not self.store.set_role(page.session.org_id, user["id"], role, by=page.session.user_id, proof=proof):
                raise ApiError(*NOT_FOUND)
        except LastOwner as error:
            return self.team(page, 409, error=str(error))
        return self.web.redirect("/team")

    def confirm_disable(self, page):
        user = self._member(page, disabled=False)
        return self.web.render(
            "confirm.html", page, title="Disable this member?", button="Disable member", back="/team",
            message=f"{user['name']} ({user['email']}) will be signed out and will not be able to "
                    "sign in again." + (" Every invite that is still waiting will be cancelled, in case "
                                        "they made one." if user["role"] == "owner" else ""))

    def disable(self, page):
        try:
            if not self.store.disable_user(page.session.org_id, _id(page), by=page.session.user_id):
                raise ApiError(*NOT_FOUND)
        except LastOwner as error:
            return self.team(page, 409, error=str(error))
        return self.web.redirect("/team")

    def enable(self, page):
        user = self._member(page, disabled=True)
        proof, refused = self._prove(page, self._confirm_access(
            page, "Enable this member?", "Enable member",
            f"{user['name']} ({user['email']}) will be able to sign in again as {user['role']}."))
        if refused:
            return refused
        if not self.store.enable_user(page.session.org_id, user["id"], by=page.session.user_id, proof=proof):
            raise ApiError(*NOT_FOUND)
        return self.web.redirect("/team")


def _address(page: Page) -> str:
    return page.request.client.host if page.request.client else ""


def _count(rows: list[dict]) -> Counter:
    """Checks for each verdict. Everything without one counts as an error."""
    counts = Counter()
    for row in rows:
        counts[row["result"] if row["result"] in type_pages.VERDICTS else "error"] += row["count"]
    return counts


def _by_day(rows: list[dict], month: str) -> dict:
    days = []
    for day in range(1, calendar.monthrange(*map(int, month.split("-")))[1] + 1):
        counts = _count([row for row in rows if row["date"] == f"{month}-{day:02}"])
        days.append({"day": day, "counts": counts, "total": sum(counts.values())})
    return {"daily": days, "scale": _scale(max(day["total"] for day in days))}


def _scale(highest: int) -> int:
    """The top of the chart: a round, even number, so that half of it is whole."""
    power = 1
    while True:
        for step in (2, 4, 6, 8, 10, 12, 16):
            if step * power >= highest:
                return step * power
        power *= 10


def _attention(types: list[dict]) -> list[tuple[str, str, str]]:
    """(link, type name, reason), for what a person should look at."""
    items = []
    for t in types:
        page = f"/types/{t['key']}"
        if t["total"] >= ENOUGH_CHECKS:
            for name, words in (("needs_review", "sent to review"), ("error", "could not be checked")):
                share = t["counts"][name] / t["total"]
                if share >= HIGH_SHARE:
                    items.append((f"{page}/test" if name == "needs_review" else "/usage", t["name"],
                                  f"{share:.0%} of checks were {words}." if name == "needs_review"
                                  else f"{share:.0%} of files {words}."))
        if t["draft"]:
            items.append((page, t["name"], "Has changes that are not published." if t["version"]
                          else "Not published yet, so the API cannot use it."))
        if t["shadow"]:
            items.append((page, t["name"], "In shadow mode: your users see no result."))
    return items


def _this_month() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def add_routes(app, web: Web) -> None:
    console = Console(web)
    app.state.console = console
    app.router.routes.extend(console.routes() + type_pages.TypePages(web).routes())
