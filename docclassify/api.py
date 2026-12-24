"""HTTP API: a portal sends the expected type and a file, and gets a verdict.

File names and document content are never logged, stored or put in an error message.
"""
import asyncio
import logging
import os
import secrets
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from dataclasses import dataclass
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

from . import files, verdict
from .models import FREE_MODELS, Client, ModelError, load_key
from .sandbox import Sandbox, SandboxError
from .store import ApiKey, Store, StoredType, default_path

MAX_REQUEST_BYTES = files.MAX_BYTES + 64 * 1024
MAX_FIELD_BYTES = 1024
MAX_CHECKS = 16  # at once, for everyone; each uses a worker process
MAX_CHECKS_PER_ORG = 8  # at once, so one customer cannot hold up the others
RETRY_AFTER = {"Retry-After": "30"}
# Uploads must stay in memory: anything over this size would be written to disk.
MultiPartParser.spool_max_size = MAX_REQUEST_BYTES + 1

FILE_MESSAGES = {
    "too_large": "This file or image is too large. Please upload a smaller copy, 10 MB at most.",
    "too_many_pages": "This file has too many pages. Please upload 100 pages or fewer.",
    "locked": "This file is password-protected. Please upload a copy without a password.",
    "corrupt": "We could not open this file. It may be damaged. Please upload another copy.",
    "unsupported": "This file type is not supported. Please upload a PDF, JPG or PNG.",
    "blank": "This file looks blank. Please upload a copy that shows the content.",
    "blurry": "This image is too blurry to read. Please upload a sharper photo or scan.",
    "timed_out": "This file took too long to open. Please upload a simpler copy.",
}
HTTP_ERRORS = {404: ("not_found", "There is nothing at this address."),
               405: ("method_not_allowed", "This method is not allowed here.")}
# The body is parsed by hand, after authentication, so it has to be described here.
CHECK_BODY = {"requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
    "type": "object", "required": ["expected_type", "file"],
    "properties": {"expected_type": {"type": "string"}, "file": {"type": "string", "format": "binary"}},
}}}}}

log = logging.getLogger(__name__)


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, headers: dict | None = None):
        super().__init__(code)
        self.status, self.code, self.message, self.headers = status, code, message, headers


def error_response(status: int, code: str, message: str, headers: dict | None = None) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status, headers)


INTERNAL_ERROR = (500, "internal_error", "Something went wrong on our side.")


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
                await error_response(*INTERNAL_ERROR)(scope, receive, send)


class Slots:
    """Counts each organisation's checks in progress, including shadow checks still waiting."""

    def __init__(self, limit: int):
        self._limit = limit
        self._used = Counter()
        self._lock = threading.Lock()

    def take(self, org_id: int) -> None:
        with self._lock:
            if self._used[org_id] >= self._limit:
                raise ApiError(429, "too_many_requests", "Too many checks at once. Please try again shortly.",
                               {"Retry-After": "2"})
            self._used[org_id] += 1

    def release(self, org_id: int) -> None:
        with self._lock:
            self._used[org_id] -= 1
            if not self._used[org_id]:
                del self._used[org_id]


@dataclass(frozen=True)
class Check:
    """One accepted upload."""
    id: str
    key: ApiKey
    type: StoredType
    types: dict[str, StoredType]


@dataclass(frozen=True)
class Outcome:
    decision: verdict.Verdict | None = None
    error: ApiError | None = None


def run_check(store: Store, reader, client: Client, model: str, check: Check, data: bytes) -> Outcome:
    """Read the file, ask the model and complete the usage record. Never raises for a failed check."""
    start = time.monotonic()
    route, decision, error, cost = None, None, None, 0.0
    try:
        try:
            document = reader.read(data)
        except files.UnreadableFile as failure:
            error = ApiError(422, failure.code, FILE_MESSAGES.get(failure.code, FILE_MESSAGES["corrupt"]))
        except SandboxError:
            log.error("Check %s: the file sandbox failed", check.id)
            error = ApiError(503, "service_unavailable", "The service is unavailable. Please try again later.",
                             RETRY_AFTER)
        else:
            route = document.route
            all_types = {key: stored.doc_type for key, stored in check.types.items()}
            expected = check.type.doc_type
            try:
                answer = client.ask(model, document, verdict.build_questions(expected, all_types))
                cost = answer.cost
                decision = verdict.decide(expected, all_types, answer.answers)
            except Exception as failure:
                # Never the message: an upstream error body can echo the document.
                log.warning("Check %s: model failed (%s, status %s)", check.id, type(failure).__name__,
                            getattr(failure, "status", None) if isinstance(failure, ModelError) else None)
                error = ApiError(503, "model_unavailable", "The check could not be completed. Please try again.",
                                 RETRY_AFTER)
    except Exception as failure:
        log.error("Check %s failed: %s", check.id, type(failure).__name__)
        error = ApiError(*INTERNAL_ERROR)
    try:
        store.finish_check(
            check.id, route=route, verdict=decision and decision.verdict,
            reason_code=decision and decision.reason_code, error_code=error and error.code,
            duration_ms=round((time.monotonic() - start) * 1000), cost=cost)
    except Exception as failure:
        log.error("Check %s: could not record usage (%s)", check.id, type(failure).__name__)
        return Outcome(error=ApiError(*INTERNAL_ERROR))
    return Outcome(decision, error)


def create_app(store: Store, reader, client: Client, model: str) -> FastAPI:
    """Build the app. `reader` has read(bytes) and close(), and is closed when the app shuts down."""
    slots = Slots(MAX_CHECKS_PER_ORG)
    # Separate from the threads that authenticate, so slow checks cannot block other requests.
    pool = ThreadPoolExecutor(MAX_CHECKS, thread_name_prefix="check")
    logging.getLogger("python_multipart").setLevel(logging.ERROR)  # it can log parts of a bad body

    @asynccontextmanager
    async def lifespan(app):
        try:
            yield
        finally:
            await run_in_threadpool(reader.close)
            pool.shutdown(wait=False)

    app = FastAPI(title="DocClassify", lifespan=lifespan,
                  telemetry={"logs": False, "auto_configure": False})  # its logs can quote exceptions
    app.add_middleware(SafeErrors)

    @app.exception_handler(ApiError)
    async def api_error(request, error):
        return error_response(error.status, error.code, error.message, error.headers)

    @app.exception_handler(HTTPException)
    async def http_error(request, error):
        code, message = HTTP_ERRORS.get(error.status_code, ("invalid_request", "The request is not valid."))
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

    def check_length(request: Request) -> None:
        # A chunked body is not held to its Content-Length, so it is refused.
        length = request.headers.get("content-length")
        if length is None or "transfer-encoding" in request.headers:
            raise ApiError(411, "length_required", "Send the request with a Content-Length header.")
        if not (length.isascii() and length.isdigit()):
            raise ApiError(400, "invalid_request", "The request is not valid.")
        if int(length) > MAX_REQUEST_BYTES:
            raise ApiError(413, "too_large", FILE_MESSAGES["too_large"])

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
            expected, data = await read_form(request)
            types = await run_in_threadpool(store.document_types, key.org_id)
            if expected not in types:
                raise ApiError(404, "unknown_document_type", "There is no document type with that key.")
            check = Check(f"chk_{secrets.token_urlsafe(16)}", key, types[expected], types)
            await run_in_threadpool(
                store.begin_check, check_id=check.id, key=key, type_key=expected,
                type_version=check.type.version, model=model, shadow=check.type.shadow)
            body = {"id": check.id, "mode": key.mode, "expected_type": expected,
                    "type_version": check.type.version, "shadow": check.type.shadow,
                    "verdict": None, "reason_code": None, "message": None}

            def run():
                return asyncio.get_running_loop().run_in_executor(
                    pool, run_check, store, reader, client, model, check, data)

            async def run_shadow():
                try:
                    await run()
                finally:
                    slots.release(key.org_id)

            if check.type.shadow:
                response = JSONResponse(body, background=BackgroundTask(run_shadow))
                waiting = True
                return response
            outcome = await run()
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
