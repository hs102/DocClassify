"""HTTP API: a portal sends the expected type and a file, and gets a verdict.

File names and document content are never logged, stored or put in an error message.
"""
import asyncio
import ipaddress
import json
import logging
import os
import re
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.formparsers import MultiPartParser

from . import auth, console, web
from .accounts import NotOwner
# FILE_MESSAGES and MAX_CHECKS_PER_ORG are also read from here.
from .checks import (FILE_MESSAGES, INTERNAL_ERROR, MAX_CHECKS_PER_ORG, MAX_REQUEST_BYTES, ApiError, Check,
                     Checker, check_length, invalid_token, token_used_up)
from .models import FREE_MODELS, Client, ModelError, load_key
from .sandbox import Sandbox, SandboxError
from .store import ApiKey, Store, StoredType, TooManyTokens, WidgetToken, default_path

MAX_FIELD_BYTES = 1024
MAX_TOKEN_REQUEST_BYTES = 4 * 1024
WIDGET_JS = Path(__file__).parent / "static" / "widget.js"
# Any website may call the widget routes: the token and its origin say who is allowed, and no cookie is used.
ANY_ORIGIN = (b"access-control-allow-origin", b"*")
PREFLIGHT = {"Access-Control-Allow-Methods": "POST", "Access-Control-Allow-Headers": "Authorization",
             "Access-Control-Max-Age": "600"}
_ORIGIN = re.compile(r"(https?)://(\[[0-9a-f:.]+\]|[a-z0-9_-]+(?:\.[a-z0-9_-]+)*\.?)(?::([0-9]{1,5}))?")
# Uploads must stay in memory: anything over this size would be written to disk.
MultiPartParser.spool_max_size = MAX_REQUEST_BYTES + 1

HTTP_ERRORS = {404: ("not_found", "There is nothing at this address."),
               405: ("method_not_allowed", "This method is not allowed here.")}
# The body is parsed by hand, after authentication, so it has to be described here.
CHECK_BODY = {"requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
    "type": "object", "required": ["expected_type", "file"],
    "properties": {"expected_type": {"type": "string"}, "file": {"type": "string", "format": "binary"}},
}}}}}
TOKEN_BODY = {"requestBody": {"required": True, "content": {"application/json": {"schema": {
    "type": "object", "required": ["document_type", "origin"],
    "properties": {"document_type": {"type": "string"}, "origin": {"type": "string"}},
}}}}}
WIDGET_BODY = {"requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
    "type": "object", "required": ["file"], "properties": {"file": {"type": "string", "format": "binary"}},
}}}}}

log = logging.getLogger(__name__)


def error_response(status: int, code: str, message: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status, headers)


class SafeErrors:
    """Turn crashes into a bare 500. Letting them propagate would log a traceback, which may quote the file."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        started = False

        async def tracked(message):
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, receive, tracked)
        except Exception as error:
            if scope["type"] != "http":
                raise
            log.error("Request failed: %s", type(error).__name__)
            if not started:
                if web.wants_html(scope):
                    response = web.error_page(*INTERNAL_ERROR)
                else:
                    response = error_response(*INTERNAL_ERROR)
                await response(scope, receive, send)


class WidgetCors:
    """CORS for /v1/widget/ only. It wraps SafeErrors, so that a crash can be read by the page too."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/v1/widget/"):
            return await self.app(scope, receive, send)

        async def add(message):
            if message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []), ANY_ORIGIN]
            await send(message)

        if scope["method"] == "OPTIONS":
            return await Response(status_code=204, headers=PREFLIGHT)(scope, receive, add)
        await self.app(scope, receive, add)


def browser_origin(origin: str) -> str | None:
    """The origin as a browser would send it, or None if it is not one we allow."""
    match = _ORIGIN.fullmatch(origin.lower()) if origin.isascii() and len(origin) <= 300 else None
    if not match:
        return None
    scheme, host, port = match.groups()
    if host.startswith("["):
        try:
            address = ipaddress.IPv6Address(host[1:-1])
        except ValueError:
            return None
        if address.ipv4_mapped:  # Python and browsers write these differently
            return None
        host = f"[{address.compressed}]"
    if scheme == "http" and host not in ("localhost", "127.0.0.1", "[::1]"):
        return None
    if port is None:
        return f"{scheme}://{host}"
    number = int(port)
    if not 0 < number < 65536:
        return None
    return f"{scheme}://{host}" if number == {"http": 80, "https": 443}[scheme] else f"{scheme}://{host}:{number}"


def create_app(store: Store, reader, client: Client, model: str, base_url: str | None = None) -> FastAPI:
    """Build the app. `reader` has read(bytes) and close(), and is closed when the app shuts down."""
    checker = Checker(store, reader, client, model)
    logging.getLogger("python_multipart").setLevel(logging.ERROR)  # it can log parts of a bad body

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            await run_in_threadpool(reader.close)
            checker.pool.shutdown(wait=False)

    # No built-in docs pages: they run scripts from another site, next to the console's session cookie.
    app = FastAPI(title="DocClassify", lifespan=lifespan, docs_url=None, redoc_url=None,
                  telemetry={"logs": False, "auto_configure": False})  # its logs can quote exceptions
    app.add_middleware(SafeErrors)
    app.add_middleware(WidgetCors)  # outside SafeErrors, so its 500 gets the header
    app.add_middleware(web.SecurityHeaders)  # outermost, so error pages get the headers too
    web.hide_tokens_in_access_log()

    @app.exception_handler(ApiError)
    async def api_error(request, error):
        if web.wants_html(request.scope):
            return web.error_page(error.status, error.code, error.message, error.headers)
        return error_response(error.status, error.code, error.message, error.headers)

    @app.exception_handler(NotOwner)
    async def not_owner(request, error):
        return await api_error(request, ApiError(403, "access_changed",
                                                 "Your access has changed. Reload the page."))

    @app.exception_handler(HTTPException)
    async def http_error(request, error):
        code, message = HTTP_ERRORS.get(error.status_code, ("invalid_request", "The request is not valid."))
        if web.wants_html(request.scope):
            return web.error_page(error.status_code, code, message, error.headers)
        return error_response(error.status_code, code, message, error.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, error):
        return error_response(422, "invalid_request", "The request is not valid.")

    async def authenticate(request: Request) -> ApiKey:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() == "bearer" and token.strip():
            key = await run_in_threadpool(store.authenticate, token.strip())
            if key:
                return key
        raise ApiError(401, "invalid_api_key", "A valid API key is required.", {"WWW-Authenticate": "Bearer"})

    async def read_form(request: Request, with_type: bool) -> tuple[str | None, bytes]:
        fields = "expected_type and file" if with_type else "file only"
        invalid = ApiError(400, "invalid_request", f"Send multipart form data with {fields}.")
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "multipart/form-data":
            raise invalid
        async with request.form(max_files=1, max_fields=int(with_type), max_part_size=MAX_FIELD_BYTES) as form:
            expected, upload = form.get("expected_type"), form.get("file")
            if with_type and (not isinstance(expected, str) or not expected) or not isinstance(upload, UploadFile):
                raise invalid
            return expected, await upload.read()

    async def receive_upload(request: Request, with_type: bool = True) -> tuple[str | None, bytes]:
        try:
            async with asyncio.timeout(web.UPLOAD_SECONDS):
                return await read_form(request, with_type)
        except TimeoutError:
            raise ApiError(408, "too_slow", "The file took too long to arrive.") from None

    async def find_type(org_id: int, type_key: str) -> tuple[StoredType, dict[str, StoredType]]:
        types = await run_in_threadpool(store.document_types, org_id)
        if type_key not in types:
            raise ApiError(404, "unknown_document_type", "There is no document type with that key.")
        return types[type_key], types

    def new_check(key: ApiKey, type_key: str, found: tuple[StoredType, dict[str, StoredType]]) -> Check:
        return Check(f"chk_{secrets.token_urlsafe(16)}", key, *found)

    async def check_upload(org_id: int, accept, widget: bool = False) -> JSONResponse:
        """What every uploaded check shares: a slot, shadow mode and the reply.

        `accept` records the check, and returns it, the file and the start of the reply.
        """
        checker.take(org_id, widget)
        waiting = False  # a shadow check keeps its slot after the response
        try:
            check, data, body = await accept()
            body |= {"shadow": check.type.shadow, "verdict": None, "reason_code": None, "message": None}

            async def run_shadow():
                try:
                    await checker.run(check, data)
                finally:
                    checker.release(org_id, widget)

            if check.type.shadow:
                response = JSONResponse(body, background=BackgroundTask(run_shadow))
                waiting = True
                return response
            outcome = await checker.run(check, data)
        finally:
            if not waiting:
                checker.release(org_id, widget)
        if outcome.error:
            raise outcome.error
        return JSONResponse(body | {"verdict": outcome.decision.verdict,
                                    "reason_code": outcome.decision.reason_code,
                                    "message": outcome.decision.reason})

    @app.post("/v1/checks", openapi_extra=CHECK_BODY)
    async def create_check(request: Request):
        key = await authenticate(request)  # first, so strangers cannot make us read a body
        check_length(request)

        async def accept():
            expected, data = await receive_upload(request)
            await authenticate(request)  # again: the key may have been revoked while the body arrived
            check = new_check(key, expected, await find_type(key.org_id, expected))
            await checker.begin(check, expected, "api", check.type.shadow)
            return check, data, {"id": check.id, "mode": key.mode, "expected_type": expected,
                                 "type_version": check.type.version}

        return await check_upload(key.org_id, accept)

    @app.get("/v1/checks/{check_id}")
    async def read_check(check_id: str, request: Request):
        key = await authenticate(request)
        record = await run_in_threadpool(store.check_record, key.org_id, key.mode, check_id)
        if not record:
            raise ApiError(404, *HTTP_ERRORS[404])
        record |= {"shadow": bool(record["shadow"]), "kept": bool(record["kept"])}
        if record["shadow"]:
            record |= {"verdict": None, "reason_code": None}
        return record

    async def read_token_request(request: Request) -> tuple[str, str]:
        invalid = ApiError(400, "invalid_request", "Send JSON with document_type and origin.")
        try:
            async with asyncio.timeout(web.FORM_SECONDS):
                data = await request.body()
        except TimeoutError:
            raise ApiError(408, "too_slow", "The request took too long to arrive.") from None
        try:
            body = json.loads(data)
        except (ValueError, RecursionError):
            raise invalid from None
        if not isinstance(body, dict) or set(body) != {"document_type", "origin"} or not all(
                isinstance(value, str) for value in body.values()):
            raise invalid
        origin = browser_origin(body["origin"])
        if not origin:
            raise ApiError(400, "invalid_request", "The origin is https://host[:port] with nothing after it. "
                                                   "http is only for localhost.")
        return body["document_type"], origin

    @app.post("/v1/widget-tokens", status_code=201, openapi_extra=TOKEN_BODY)
    async def create_widget_token(request: Request):
        key = await authenticate(request)
        check_length(request, MAX_TOKEN_REQUEST_BYTES, "The request body is too large.")
        type_key, origin = await read_token_request(request)
        await authenticate(request)  # again: the key may have been revoked while the body arrived
        stored, _ = await find_type(key.org_id, type_key)
        try:
            token, expires_at = await run_in_threadpool(store.create_widget_token, key, type_key, origin)
        except TooManyTokens:
            raise ApiError(429, "too_many_requests", "Too many widget tokens at once. Please try again later.",
                           {"Retry-After": "60"}) from None
        return JSONResponse({"token": token, "expires_at": expires_at, "shadow": stored.shadow}, 201)

    async def widget_token(request: Request) -> WidgetToken:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        found = None
        if scheme.lower() == "bearer" and token.strip():
            found = await run_in_threadpool(store.widget_token, token.strip())
        if not found:
            raise invalid_token()
        if request.headers.get("origin") != found.origin:
            raise ApiError(403, "wrong_origin", "This token is for another website.")
        return found

    @app.post("/v1/widget/checks", openapi_extra=WIDGET_BODY)
    async def create_widget_check(request: Request):
        token = await widget_token(request)
        if token.uses_left < 1:
            raise token_used_up()
        check_length(request)
        with checker.widget_upload(token.key.org_id, token.hash):
            _, data = await receive_upload(request, with_type=False)

        async def accept():
            check = new_check(token.key, token.type_key, await find_type(token.key.org_id, token.type_key))
            # This checks the token again, in the transaction that takes a use.
            await checker.begin(check, token.type_key, "widget", check.type.shadow, token.hash)
            return check, data, {"id": check.id}

        return await check_upload(token.key.org_id, accept, widget=True)

    @app.post("/v1/widget/checks/{check_id}/keep", status_code=204)
    async def keep_widget_check(check_id: str, request: Request):
        token = await widget_token(request)
        if not await run_in_threadpool(store.keep_check, check_id, token.hash):
            raise ApiError(404, *HTTP_ERRORS[404])
        return Response(status_code=204)

    widget_js = WIDGET_JS.read_bytes() if WIDGET_JS.is_file() else None

    @app.get("/widget.js")
    async def widget_script():
        if widget_js is None:
            raise HTTPException(404)
        return Response(widget_js, media_type="text/javascript",
                        headers={"Cache-Control": "public, max-age=3600", "X-Content-Type-Options": "nosniff"})

    @app.get("/v1/document-types")
    async def list_document_types(request: Request):
        key = await authenticate(request)
        types = await run_in_threadpool(store.document_types, key.org_id)
        return {"document_types": [
            {"key": name, "name": t.doc_type.name, "version": t.version, "shadow": t.shadow}
            for name, t in types.items()]}

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    console.add_routes(app, web.Web(checker, base_url or auth.base_url()))
    return app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    try:
        client = Client(load_key(Path(".env")), None, interval=0, attempts=2, timeout=10)
        reader = Sandbox()
        try:
            reader.check()  # better to refuse to start than to fail every check
        except SandboxError:
            reader.close()
            raise
    except (ModelError, SandboxError) as error:
        raise SystemExit(str(error))
    store = Store(default_path())
    model = os.environ.get("DOCCLASSIFY_MODEL") or FREE_MODELS[0]
    try:
        uvicorn.run(create_app(store, reader, client, model), host=os.environ.get("DOCCLASSIFY_HOST", "127.0.0.1"),
                    port=int(os.environ.get("DOCCLASSIFY_PORT", "8000")))
    finally:
        reader.close()
        store.close()


if __name__ == "__main__":
    main()
