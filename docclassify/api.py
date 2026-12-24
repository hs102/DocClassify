"""HTTP API: a portal sends the expected type and a file, and gets a verdict.

File names and document content are never logged, stored or put in an error message.
"""
import asyncio
import logging
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.formparsers import MultiPartParser

from . import auth, console, web
from .accounts import NotOwner
# FILE_MESSAGES and MAX_CHECKS_PER_ORG are also read from here.
from .checks import (FILE_MESSAGES, INTERNAL_ERROR, MAX_CHECKS_PER_ORG, MAX_REQUEST_BYTES, ApiError, Check,
                     Checker, check_length)
from .models import FREE_MODELS, Client, ModelError, load_key
from .sandbox import Sandbox, SandboxError
from .store import ApiKey, Store, default_path

MAX_FIELD_BYTES = 1024
# Uploads must stay in memory: anything over this size would be written to disk.
MultiPartParser.spool_max_size = MAX_REQUEST_BYTES + 1

HTTP_ERRORS = {404: ("not_found", "There is nothing at this address."),
               405: ("method_not_allowed", "This method is not allowed here.")}
# The body is parsed by hand, after authentication, so it has to be described here.
CHECK_BODY = {"requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
    "type": "object", "required": ["expected_type", "file"],
    "properties": {"expected_type": {"type": "string"}, "file": {"type": "string", "format": "binary"}},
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


def create_app(store: Store, reader, client: Client, model: str, base_url: str | None = None) -> FastAPI:
    """Build the app. `reader` has read(bytes) and close(), and is closed when the app shuts down."""
    checker = Checker(store, reader, client, model)
    slots = checker.slots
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

    async def read_form(request: Request) -> tuple[str, bytes]:
        invalid = ApiError(400, "invalid_request", "Send multipart form data with expected_type and file.")
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "multipart/form-data":
            raise invalid
        async with request.form(max_files=1, max_fields=1, max_part_size=MAX_FIELD_BYTES) as form:
            expected, upload = form.get("expected_type"), form.get("file")
            if not isinstance(expected, str) or not expected or not isinstance(upload, UploadFile):
                raise invalid
            return expected, await upload.read()

    @app.post("/v1/checks", openapi_extra=CHECK_BODY)
    async def create_check(request: Request):
        key = await authenticate(request)  # first, so strangers cannot make us read a body
        check_length(request)
        slots.take(key.org_id)
        waiting = False  # a shadow check keeps its slot after the response
        try:
            try:
                async with asyncio.timeout(web.UPLOAD_SECONDS):
                    expected, data = await read_form(request)
            except TimeoutError:
                raise ApiError(408, "too_slow", "The file took too long to arrive.") from None
            await authenticate(request)  # again: the key may have been revoked while the body arrived
            types = await run_in_threadpool(store.document_types, key.org_id)
            if expected not in types:
                raise ApiError(404, "unknown_document_type", "There is no document type with that key.")
            check = Check(f"chk_{secrets.token_urlsafe(16)}", key, types[expected], types)
            await checker.begin(check, expected, "api", check.type.shadow)
            body = {"id": check.id, "mode": key.mode, "expected_type": expected,
                    "type_version": check.type.version, "shadow": check.type.shadow,
                    "verdict": None, "reason_code": None, "message": None}

            async def run_shadow():
                try:
                    await checker.run(check, data)
                finally:
                    slots.release(key.org_id)

            if check.type.shadow:
                response = JSONResponse(body, background=BackgroundTask(run_shadow))
                waiting = True
                return response
            outcome = await checker.run(check, data)
        finally:
            if not waiting:
                slots.release(key.org_id)
        if outcome.error:
            raise outcome.error
        return JSONResponse(body | {"verdict": outcome.decision.verdict,
                                    "reason_code": outcome.decision.reason_code,
                                    "message": outcome.decision.reason})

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
