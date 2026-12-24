"""What every console page shares: sign-in, CSRF, roles, templates and security headers."""
import asyncio
import calendar
import hmac
import logging
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from jinja2 import Environment, PackageLoader
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response
from starlette.routing import Route

from .accounts import SESSION_DAYS, Session
from .checks import ApiError, Checker, check_length

FORM_SECONDS = 30
UPLOAD_SECONDS = 120  # files are several MB and phones are slow
MAX_FORM_BYTES = 256 * 1024  # 40 rules of 500 characters, percent-encoded
CONSOLE_PATHS = {"", "login", "logout", "invite", "reset", "types", "keys", "usage", "usage.csv", "team", "static",
                 "sso", "account", "docs"}
NOT_CONSOLE = {"v1", "health", "openapi.json", "widget.js"}
HEADERS = [
    (b"content-security-policy", b"default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; "
                                 b"base-uri 'none'; form-action 'self'; frame-ancestors 'none'"),
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"cache-control", b"no-store"),
]
TITLES = {403: "Not allowed", 404: "Page not found", 500: "Something went wrong"}
_SECRET_PATH = re.compile(r"^/(invite|reset)/.+")
_SSO_QUERY = re.compile(r"^(/sso/[^?]*\?).*")  # the callback's holds the code

templates = Environment(loader=PackageLoader("docclassify"), autoescape=True, trim_blocks=True,
                        lstrip_blocks=True)
templates.filters["n"] = "{:,}".format
templates.filters["cap"] = lambda text: text[:1].upper() + text[1:]
templates.filters["month"] = lambda month: f"{calendar.month_name[int(month[5:])]} {month[:4]}"
templates.filters["when"] = lambda at: at[:16].replace("T", " ") if at else "Never"


def _first(path: str) -> str:
    return path.split("/")[1] if path.startswith("/") else path


def wants_html(scope) -> bool:
    """Whether an error here should be a page. /v1 always keeps its JSON shape."""
    first = _first(scope["path"])
    if first in NOT_CONSOLE:
        return False
    return first in CONSOLE_PATHS or b"text/html" in dict(scope["headers"]).get(b"accept", b"")


def error_page(status: int, code: str, message: str, headers: dict | None = None) -> HTMLResponse:
    """Needs no database, so it works when something else has failed."""
    html = templates.get_template("error.html").render(
        title=TITLES.get(status, "That did not work"), code=code, message=message)
    return HTMLResponse(html, status, headers)


class SecurityHeaders:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or _first(scope["path"]) in NOT_CONSOLE:
            return await self.app(scope, receive, send)

        async def add(message):
            if message["type"] == "http.response.start":
                own = message.get("headers", [])
                named = {name.lower() for name, _ in own}
                message["headers"] = [*own, *(h for h in HEADERS if h[0] not in named)]
            await send(message)

        await self.app(scope, receive, add)


class _HideTokens(logging.Filter):
    """Invite and reset links carry their token in the path, and a sign-in callback its code in the query. The
    server would log both."""

    def filter(self, record):
        if isinstance(record.args, tuple) and len(record.args) == 5:
            args = list(record.args)
            args[2] = _SSO_QUERY.sub(r"\1[hidden]", _SECRET_PATH.sub(r"/\1/[hidden]", str(args[2])))
            record.args = tuple(args)
        return True


_hide_tokens = _HideTokens()


def hide_tokens_in_access_log() -> None:
    logging.getLogger("uvicorn.access").addFilter(_hide_tokens)  # adding it twice has no effect


@dataclass
class Page:
    """One request for a console page."""
    request: Request
    session: Session | None
    form: FormData

    def field(self, name: str) -> str:
        value = self.form.get(name)
        return value.strip() if isinstance(value, str) else ""

    def secret(self, name: str) -> str:
        """A password, exactly as typed."""
        value = self.form.get(name)
        return value if isinstance(value, str) else ""


class Web:
    def __init__(self, checker: Checker, base_url: str, providers: dict | None = None):
        self.checker, self.store, self.base_url = checker, checker.store, base_url.rstrip("/")
        self.providers = providers or {}  # for signing in with Google or Microsoft
        parts = urlsplit(self.base_url)
        self.origin = f"{parts.scheme}://{parts.netloc}"
        self.secure_cookie = not (parts.scheme == "http" and parts.hostname in ("localhost", "127.0.0.1", "::1"))
        # Browsers accept a __Host- cookie only from this exact host, so a sibling site cannot plant one.
        self.cookie = "__Host-session" if self.secure_cookie else "session"
        self.flow_cookie = "__Host-sso" if self.secure_cookie else "sso"

    def cookie_from(self, request: Request, name: str) -> str:
        """Our cookie by its exact name. Starlette trims more than browsers do, so a sibling site could pass off
        its "\\xa0__Host-session" as ours, although the browser refuses it a real __Host- cookie."""
        found = []
        for header in request.headers.getlist("cookie"):
            for pair in header.split(";"):
                key, _, value = pair.strip(" \t").partition("=")
                if key == name:
                    found.append(value)
        return found[0] if len(found) == 1 else ""

    def token(self, page: Page) -> str:
        return self.cookie_from(page.request, self.cookie)

    def render(self, template: str, page: Page | None = None, status: int = 200, **values) -> HTMLResponse:
        session = page.session if page else None
        if session:
            used, limit = self.store.checks_this_month(session.org_id), self.store.limits(session.org_id)[2]
            values |= {"used": used, "limit": limit,
                       "alert": "full" if used >= limit else "near" if used >= 0.8 * limit else None,
                       "section": _first(page.request.url.path)}
        html = templates.get_template(template).render(session=session, providers=list(self.providers.values()),
                                                       **values)
        return HTMLResponse(html, status)

    def redirect(self, path: str) -> RedirectResponse:
        return RedirectResponse(path, 303)

    def sign_in(self, page: Page, token: str, path: str = "/") -> Response:
        if old := self.token(page):
            self.store.delete_session(old)
        response = self.redirect(path)
        response.set_cookie(self.cookie, token, max_age=SESSION_DAYS * 86400, path="/", secure=self.secure_cookie,
                            httponly=True, samesite="lax")
        return response

    def sign_out(self, page: Page) -> Response:
        self.store.delete_session(self.token(page))
        return self.forget(self.redirect("/login"))

    def forget(self, response: Response) -> Response:
        response.delete_cookie(self.cookie, path="/", secure=self.secure_cookie, httponly=True, samesite="lax")
        return response

    def check_origin(self, request: Request) -> None:
        origin = request.headers.get("origin")
        if origin is None or origin in (self.origin, f"{request.url.scheme}://{request.headers.get('host')}"):
            return
        # Our no-referrer policy makes browsers send "null" for our own forms. Sec-Fetch-Site is set
        # by the browser, not by pages, and says where the request really came from.
        if origin == "null" and request.headers.get("sec-fetch-site") == "same-origin":
            return
        raise ApiError(403, "bad_origin", "This request came from another website, so it was refused.")

    async def check_access(self, page: Page) -> None:
        """Call once a body has arrived. It can be sent slowly on purpose, and someone disabled, demoted or
        signed out meanwhile must not finish what they started."""
        now = await run_in_threadpool(self.store.session, self.token(page))
        if now != page.session:
            raise ApiError(403, "access_changed", "Your access has changed. Reload the page.")

    def route(self, path: str, handler, *, method: str = "GET", public: bool = False, owner: bool = False,
              upload: bool = False) -> Route:
        """Wrap a handler with the checks, in order: sign-in, origin, role, size, CSRF token.

        `handler` takes a Page. It runs in a thread, unless it is an upload, which is async, reads
        its own body and must send the CSRF token in a header.
        """
        async def endpoint(request: Request):
            session = None
            if not public:
                token = self.cookie_from(request, self.cookie)
                session = await run_in_threadpool(self.store.session, token) if token else None
                if not session:
                    if upload:
                        raise ApiError(401, "signed_out", "You have been signed out. Please sign in again.")
                    return self.redirect("/login")
            posting = request.method == "POST"
            if posting:
                self.check_origin(request)
            if owner and session.role != "owner":
                raise ApiError(403, "owners_only", "Only an owner of your organisation can do this.")
            page = Page(request, session, FormData())
            if posting:
                sent = request.headers.get("x-csrf-token")
                if not upload:
                    check_length(request, MAX_FORM_BYTES, "This form is too large.")
                    kind = request.headers.get("content-type", "").split(";")[0].strip().lower()
                    if kind == "application/x-www-form-urlencoded":
                        try:
                            async with asyncio.timeout(FORM_SECONDS):
                                page.form = await request.form(max_fields=100, max_part_size=MAX_FORM_BYTES)
                        except TimeoutError:
                            raise ApiError(408, "too_slow", "The form took too long to arrive.") from None
                    if session:
                        await self.check_access(page)
                    sent = sent or page.field("csrf")
                if session and not (sent and hmac.compare_digest(sent.encode(), session.csrf.encode())):
                    raise ApiError(403, "bad_csrf_token", "This page is out of date. Reload it and try again.")
            if upload:
                return await handler(page)
            return await run_in_threadpool(handler, page)

        return Route(path, endpoint, methods=[method])
