"""The console: signing in, the overview, API keys, usage and the team. Types are in type_pages."""
import calendar
import csv
import hashlib
import io
import re
from collections import Counter
from datetime import datetime, timezone
from importlib.resources import files

from starlette.responses import Response

from . import auth, type_pages
from .accounts import LastOwner
from .checks import ApiError
from .store import MODES
from .web import Page, Web, templates

CHANNELS = ("all", "live", "test", "widget", "console")
MONTHS_OFFERED = 24
HIGH_SHARE, ENOUGH_CHECKS = 0.15, 20  # when to point out a type's results
NOT_FOUND = (404, "not_found", "There is nothing at this address.")
BAD_LINK = (404, "bad_link", "This link is no longer valid. Ask for a new one.")
RESULTS = {"match": "Match", "no_match": "No match", "needs_review": "Needs review",
           "incomplete": "Not finished"}
STATIC = {"app.css": "text/css", "app.js": "text/javascript", "theme.js": "text/javascript",
          "logo.svg": "image/svg+xml", "logo-light.svg": "image/svg+xml", "chevron.svg": "image/svg+xml",
          "favicon.svg": "image/svg+xml", "icon-180.png": "image/png",
          "geist.woff2": "font/woff2"}


def result_name(result: str) -> str:
    return RESULTS.get(result) or f"Not checked: {result.replace('_', ' ')}"


def _id(page: Page) -> int:
    number = page.request.path_params["id"]
    if number > 2**62:  # more than SQLite holds
        raise ApiError(*NOT_FOUND)
    return number


class Console:
    def __init__(self, web: Web):
        self.web, self.store = web, web.store
        self.throttle = auth.Throttle()
        folder = files("docclassify") / "static"
        self.static = {name: (folder / name).read_bytes() for name in STATIC}
        templates.globals["version"] = hashlib.sha256(b"".join(self.static.values())).hexdigest()[:12]

    def routes(self) -> list:
        route = self.web.route
        return [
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
        token = page.request.cookies.get(self.web.cookie)
        if token and self.store.session(token):
            return self.web.redirect("/")
        notice = "Your password has been changed. Sign in with it." if "reset" in page.request.query_params else None
        return self.web.render("login.html", notice=notice)

    def login(self, page):
        email, password = page.field("email").lower(), page.secret("password")
        address = page.request.client.host if page.request.client else ""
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
                               name=page.field("name"), error=error)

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
        return self.web.forget(self.web.redirect("/login?reset=1"))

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
        return self.web.render("keys.html", page, status, keys=self.store.keys(page.session.org_id), **values)

    def create_key(self, page):
        mode, name = page.field("mode"), " ".join(page.field("name").split())
        if mode not in MODES or len(name) > 60:
            return self.keys(page, 400, error="Choose test or live, and a name of 60 characters at most.")
        _, key = self.store.create_key(page.session.org_id, mode, name, by=page.session.user_id)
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
                               invites=self.store.pending_invites(org), **values)

    def create_invite(self, page):
        try:
            token = self.store.create_invite(page.session.org_id, page.field("email"), page.field("role"),
                                             by=page.session.user_id)
        except ValueError as error:
            return self.team(page, 400, error=str(error))
        return self.team(page, link=f"{self.web.base_url}/invite/{token}")

    def cancel_invite(self, page):
        if not self.store.cancel_invite(page.session.org_id, _id(page), by=page.session.user_id):
            raise ApiError(*NOT_FOUND)
        return self.web.redirect("/team")

    def set_role(self, page):
        try:
            if not self.store.set_role(page.session.org_id, _id(page), page.field("role"),
                                       by=page.session.user_id):
                raise ApiError(*NOT_FOUND)
        except LastOwner as error:
            return self.team(page, 409, error=str(error))
        except ValueError as error:
            return self.team(page, 400, error=str(error))
        return self.web.redirect("/team")

    def confirm_disable(self, page):
        number = _id(page)
        for user in self.store.users(page.session.org_id):
            if user["id"] == number and not user["disabled_at"]:
                return self.web.render(
                    "confirm.html", page, title="Disable this member?", button="Disable member", back="/team",
                    message=f"{user['name']} ({user['email']}) will be signed out and will not be able to "
                            "sign in again." + (" Every invite that is still waiting will be cancelled, in case "
                                                "they made one." if user["role"] == "owner" else ""))
        raise ApiError(*NOT_FOUND)

    def disable(self, page):
        try:
            if not self.store.disable_user(page.session.org_id, _id(page), by=page.session.user_id):
                raise ApiError(*NOT_FOUND)
        except LastOwner as error:
            return self.team(page, 409, error=str(error))
        return self.web.redirect("/team")

    def enable(self, page):
        if not self.store.enable_user(page.session.org_id, _id(page), by=page.session.user_id):
            raise ApiError(*NOT_FOUND)
        return self.web.redirect("/team")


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
