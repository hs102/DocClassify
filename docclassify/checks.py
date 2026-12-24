"""One check of one file, shared by the API and the console's test page.

File names and document content are never logged, stored or put in an error message.
"""
import asyncio
import logging
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request

from . import files, verdict
from .models import Client, ModelError
from .sandbox import SandboxError
from .store import ApiKey, LimitReached, Store, StoredType, TokenInvalid, TokenUsedUp

MAX_REQUEST_BYTES = files.MAX_BYTES + 64 * 1024
MAX_CHECKS = 16  # at once, for everyone; each uses a worker process
MAX_CHECKS_PER_ORG = 8  # at once, so one customer cannot hold up the others
MAX_WIDGET_CHECKS_PER_ORG = 5  # of those, so visitors cannot hold up the customer's own servers
MAX_WIDGET_UPLOADS_PER_ORG = 20  # files still arriving, each up to 10 MB of memory
MAX_WIDGET_UPLOADS_PER_TOKEN = 2
RETRY_AFTER = {"Retry-After": "30"}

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
LIMIT_MESSAGE = ("This organisation has used all of its checks for this month. An owner can see the "
                 "limit on the usage page. It starts again on the 1st (UTC).")

log = logging.getLogger(__name__)


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, headers: dict | None = None):
        super().__init__(code)
        self.status, self.code, self.message, self.headers = status, code, message, headers


INTERNAL_ERROR = (500, "internal_error", "Something went wrong on our side.")


def token_used_up() -> ApiError:
    return ApiError(429, "token_used_up", "This token has no checks left. Get a new one.")


def invalid_token() -> ApiError:
    return ApiError(401, "invalid_token", "A valid widget token is required.", {"WWW-Authenticate": "Bearer"})


def check_length(request: Request, limit: int = MAX_REQUEST_BYTES,
                 message: str = FILE_MESSAGES["too_large"]) -> None:
    """Refuse a body that is too big before reading any of it."""
    # A chunked body is not held to its Content-Length, so it is refused.
    length = request.headers.get("content-length")
    if length is None or "transfer-encoding" in request.headers:
        raise ApiError(411, "length_required", "Send the request with a Content-Length header.")
    if not (length.isascii() and length.isdigit()):
        raise ApiError(400, "invalid_request", "The request is not valid.")
    if int(length) > limit:
        raise ApiError(413, "too_large", message)


class Slots:
    """Counts what is in progress for each organisation or token, including shadow checks still waiting."""

    def __init__(self, limit: int):
        self._limit = limit
        self._used = Counter()
        self._lock = threading.Lock()

    def take(self, key: int | str) -> None:
        with self._lock:
            if self._used[key] >= self._limit:
                raise ApiError(429, "too_many_requests", "Too many checks at once. Please try again shortly.",
                               {"Retry-After": "2"})
            self._used[key] += 1

    def release(self, key: int | str) -> None:
        with self._lock:
            self._used[key] -= 1
            if not self._used[key]:
                del self._used[key]


@dataclass(frozen=True)
class Check:
    """One accepted upload."""
    id: str
    key: ApiKey  # a console test has no key id
    type: StoredType
    types: dict[str, StoredType]


@dataclass(frozen=True)
class Outcome:
    decision: verdict.Verdict | None = None
    error: ApiError | None = None
    answers: dict | None = None  # the model's answers, only when they led to a decision


def run_check(store: Store, reader, client: Client, model: str, check: Check, data: bytes) -> Outcome:
    """Read the file, ask the model and complete the usage record. Never raises for a failed check."""
    start = time.monotonic()
    route, decision, answers, error, cost = None, None, None, None, 0.0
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
                answers = answer.answers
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
    return Outcome(decision, error, answers)


class Checker:
    """What every check needs, whether it came from the API or the console."""

    def __init__(self, store: Store, reader, client: Client, model: str):
        self.store, self.reader, self.client, self.model = store, reader, client, model
        self.slots = Slots(MAX_CHECKS_PER_ORG)
        self.widget_slots = Slots(MAX_WIDGET_CHECKS_PER_ORG)
        self.org_uploads = Slots(MAX_WIDGET_UPLOADS_PER_ORG)
        self.token_uploads = Slots(MAX_WIDGET_UPLOADS_PER_TOKEN)
        # Separate from the threads that authenticate, so slow checks cannot block other requests.
        self.pool = ThreadPoolExecutor(MAX_CHECKS, thread_name_prefix="check")

    def take(self, org_id: int, widget: bool = False) -> None:
        """Take a place for a check. Give it back with release()."""
        if widget:
            self.widget_slots.take(org_id)
        try:
            self.slots.take(org_id)
        except ApiError:
            if widget:
                self.widget_slots.release(org_id)
            raise

    def release(self, org_id: int, widget: bool = False) -> None:
        self.slots.release(org_id)
        if widget:
            self.widget_slots.release(org_id)

    @contextmanager
    def widget_upload(self, org_id: int, token: str):
        """Hold a place while a widget's file arrives. A check's place is taken only after that, because
        anyone with a token can send a file as slowly as they like."""
        self.token_uploads.take(token)
        try:
            self.org_uploads.take(org_id)
            try:
                yield
            finally:
                self.org_uploads.release(org_id)
        finally:
            self.token_uploads.release(token)

    async def begin(self, check: Check, type_key: str, source: str, shadow: bool,
                    widget_token: str | None = None) -> None:
        """Count the check against the monthly limit, and the token if any, and record it, before doing it."""
        try:
            await run_in_threadpool(
                self.store.begin_check, check_id=check.id, key=check.key, type_key=type_key,
                type_version=check.type.version, model=self.model, shadow=shadow, source=source,
                widget_token=widget_token)
        except LimitReached:
            raise ApiError(429, "monthly_limit_reached", LIMIT_MESSAGE) from None
        except TokenInvalid:
            raise invalid_token() from None
        except TokenUsedUp:
            raise token_used_up() from None

    async def run(self, check: Check, data: bytes) -> Outcome:
        return await asyncio.get_running_loop().run_in_executor(
            self.pool, run_check, self.store, self.reader, self.client, self.model, check, data)
