"""Ask an OpenRouter decision model typed questions about a document."""
import base64
import hashlib
import http.client
import json
import math
import os
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from .files import Document

URL = "https://openrouter.ai/api/v1/decisions"
FREE_MODELS = ("perplexity/pplx-decider-v1.3:free", "perplexity/pplx-decider-flash-v1.3:free")
RETRY_STATUSES = {429, 500, 502, 503, 504}


class ModelError(Exception):
    """The message may echo the request, so never log or return it from the API."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status  # HTTP status, safe to log


@dataclass(frozen=True)
class Answer:
    answers: dict
    seconds: float  # the successful request only, without queueing or retries
    cost: float


def _cost(result: dict) -> float:
    """What the provider says it charged, or 0 if that is not a usable number."""
    cost = (result.get("usage") or {}).get("cost")
    usable = isinstance(cost, (int, float)) and not isinstance(cost, bool) and math.isfinite(cost) and cost > 0
    return float(cost) if usable else 0.0


def load_key(env_file: Path) -> str:
    key = os.environ.get("OPENROUTER_API_KEY", "")
    if not key and env_file.exists():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            name, _, value = line.partition("=")
            if name.strip() == "OPENROUTER_API_KEY":
                key = value.strip().strip("\"'")
    if not key:
        raise ModelError(f"No OPENROUTER_API_KEY found. Add it to {env_file}")
    return key


def build_body(model: str, document: Document, questions: dict) -> dict:
    body = {
        "model": model,
        "questions": questions,
        # Refuse any provider that keeps or trains on what we send.
        "provider": {"data_collection": "deny", "zdr": True},
    }
    if document.text is not None:
        body["state"] = {"document": document.text}
    else:
        # The reference is replaced wherever it appears, so it must not occur by chance.
        assets = {f"asset-{hashlib.sha256(image).hexdigest()[:24]}": image for image in document.images}
        body["state"] = list(assets)
        body["assets"] = {
            name: {"type": "image", "format": "jpeg", "data_base64": base64.b64encode(image).decode()}
            for name, image in assets.items()
        }
    return body


class Pacer:
    """Spaces out requests to stay under OpenRouter's 20 a minute for free models."""

    def __init__(self, interval: float):
        self.interval = interval
        self._next = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next)
            self._next = start + self.interval
        time.sleep(start - now)


class Client:
    def __init__(self, key: str, cache_dir: Path | None = None, interval: float = 3.1, attempts: int = 5,
                 timeout: float = 45):
        self._key = key
        self._cache_dir = cache_dir
        self._pacer = Pacer(interval)
        self._attempts = attempts
        self._timeout = timeout

    def ask(self, model: str, document: Document, questions: dict) -> Answer:
        payload = json.dumps(build_body(model, document, questions), sort_keys=True).encode()
        cache = None
        if self._cache_dir:
            # Holds the answers only, never the document.
            cache = self._cache_dir / f"{hashlib.sha256(payload).hexdigest()}.json"
            if cache.exists():
                return Answer(**json.loads(cache.read_text(encoding="utf-8")))
        answer = self._send(payload)
        missing = questions.keys() - answer.answers.keys()
        if missing:
            raise ModelError(f"The model skipped: {', '.join(sorted(missing))}")
        if cache:
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(answer.__dict__), encoding="utf-8")
        return answer

    def _send(self, payload: bytes) -> Answer:
        request = urllib.request.Request(URL, payload, {
            "Authorization": f"Bearer {self._key}", "Content-Type": "application/json"})
        for attempt in range(self._attempts):
            status = None
            self._pacer.wait()
            start = time.monotonic()
            try:
                with urllib.request.urlopen(request, timeout=self._timeout) as response:
                    result = json.load(response)
                return Answer(result["answers"], time.monotonic() - start, _cost(result))
            except urllib.error.HTTPError as error:
                status = error.code
                message = f"HTTP {error.code}: {error.read().decode(errors='replace')[:300]}"
                retry = error.code in RETRY_STATUSES
            except (OSError, http.client.HTTPException) as error:  # URLError and timeouts are OSErrors
                message, retry = f"Network problem: {error}", True
            except (ValueError, KeyError, TypeError, AttributeError) as error:
                message, retry = f"Unexpected response: {type(error).__name__}", False
            if not retry or attempt == self._attempts - 1:
                raise ModelError(message, status)
            time.sleep(min(2 ** (attempt + 1), 20))
        raise AssertionError("unreachable")
