"""What outside developers read: the /docs page and /openapi.json.

Both describe what api.py does and change nothing about it. tests/test_docs.py holds them to the app.
"""
import json

from fastapi.openapi.utils import get_openapi

from .checks import FILE_MESSAGES, INTERNAL_ERROR, LIMIT_MESSAGE, invalid_token, token_used_up

# Every error the API can answer with: (status, code, what happened, what to do).
ERRORS = (
    (400, "invalid_request", "The form, JSON body, origin or Content-Length is wrong.",
     "Fix your code. The message says what to send."),
    (401, "invalid_api_key", "The API key is missing, wrong or revoked.",
     "Check the Authorization header. Create a new key if it was revoked."),
    (401, "invalid_token", "Widget: the token is missing, wrong or expired, or its key was revoked.",
     "Get a new token. The widget does this once by itself."),
    (403, "wrong_origin", "Widget: the token was made for another website.",
     "Send the page's own origin when you ask for the token."),
    (404, "unknown_document_type", "Your organisation has not published a type with that key.",
     "Use a key from GET /v1/document-types, or publish the type in the console."),
    (404, "not_found", "Wrong address, or no such check for this organisation and mode.",
     "Check the URL and the id. A live key cannot read a test check."),
    (405, "method_not_allowed", "That address does not take this method.", "Use the method shown here."),
    (408, "too_slow", "A file took more than 2 minutes to arrive, or a token request more than 30 seconds.",
     "Let the upload through. Send a smaller file if it keeps happening."),
    (411, "length_required", "No Content-Length header, or the body was sent chunked.",
     "Send the whole body with its length. Most HTTP clients do."),
    (413, "too_large", "The request is over 10 MB (a token request over 4 KB).",
     "For a file, ask the user for a smaller copy. Check the size before sending."),
    (422, "too_large", "The file is over 10 MB, or the image over 40 million pixels.",
     "Show the message to the user."),
    (422, "too_many_pages", "The PDF has more than 100 pages.", "Show the message to the user."),
    (422, "locked", "The file is password-protected.", "Show the message to the user."),
    (422, "corrupt", "The file could not be opened.", "Show the message to the user."),
    (422, "unsupported", "The file is not a PDF, JPG or PNG.", "Show the message to the user."),
    (422, "blank", "The file looks blank.", "Show the message to the user."),
    (422, "blurry", "The image is too blurry to read.", "Show the message to the user."),
    (422, "timed_out", "The file took too long to open.", "Show the message to the user."),
    (429, "too_many_requests", "Too many checks or widget tokens at once.",
     "Let the upload through. Wait the Retry-After seconds before the next call."),
    (429, "token_used_up", "Widget: the token has done its 10 checks.",
     "Get a new token. The widget does this once by itself."),
    (429, "monthly_limit_reached", "This month's checks are used up.",
     "Let the uploads through. An owner can see the limit on the Usage page."),
    (500, "internal_error", "Something failed on our side.", "Let the upload through."),
    (503, "model_unavailable", "The check could not be completed.",
     "Let the upload through. Retry-After says when to try again."),
    (503, "service_unavailable", "The service cannot open files at the moment.",
     "Let the upload through. Retry-After says when to try again."),
)

# The sections of the page, in order: (id, heading). The heading is also the contents link.
SECTIONS = (
    ("about", "What it does"), ("key", "Get a key"), ("first", "First request"), ("result", "Read the result"),
    ("types", "Document types"), ("shadow", "Shadow mode"), ("later", "Read a check later"),
    ("widget", "Upload widget"), ("limits", "Limits"), ("errors", "Errors"), ("privacy", "Privacy"),
)

_CURL = """status=$(curl -sS --max-time 30 -o result.json -w '%{http_code}' \\
  {base}/v1/checks \\
  -H "Authorization: Bearer $DOCCLASSIFY_API_KEY" \\
  -F expected_type=bank_statement \\
  -F file=@statement.pdf) || status=000

case $status in
  200) cat result.json ;;  # read "verdict"
  422) cat result.json ;;  # show error.message and ask for another file
  000|429|5??) echo "Not checked: let the upload through" ;;
  *) echo "Fix the request ($status), and let the upload through"; cat result.json ;;
esac"""

_PYTHON = """import os

import requests


def check(path, expected_type):
    \"\"\"A warning to show the person uploading, or None. Never blocks the upload.\"\"\"
    try:
        with open(path, "rb") as file:
            response = requests.post(
                "{base}/v1/checks",
                headers={"Authorization": f"Bearer {os.environ['DOCCLASSIFY_API_KEY']}"},
                data={"expected_type": expected_type},
                files={"file": file},
                timeout=30,
            )
        body = response.json()
    except (requests.RequestException, ValueError):
        return None  # no answer: let the upload through
    if response.status_code == 422:
        return body["error"]["message"]  # we could not read the file
    if response.status_code != 200:
        return None  # 429 or 5xx: let it through. Other 4xx: also log it and fix the request
    if body["verdict"] == "no_match":
        return body["message"]
    return None  # match, needs_review (flag it for your staff) or shadow mode


print(check("statement.pdf", "bank_statement") or "No warning")"""

_NODE = """// Node 18 or later, saved as check.mjs
import { readFile } from "node:fs/promises";

async function check(path, expectedType) {
  const form = new FormData();
  form.append("expected_type", expectedType);
  form.append("file", new Blob([await readFile(path)]), "upload");
  try {
    const response = await fetch("{base}/v1/checks", {
      method: "POST",
      headers: { Authorization: `Bearer ${process.env.DOCCLASSIFY_API_KEY}` },
      body: form,
      signal: AbortSignal.timeout(30_000),
    });
    const body = await response.json();
    if (response.status === 422) return body.error.message;
    if (response.status === 200 && body.verdict === "no_match") return body.message;
  } catch {
    // No answer: let the upload through.
  }
  return null; // anything else, including 429 and 5xx: let it through
}

console.log((await check("statement.pdf", "bank_statement")) ?? "No warning");"""

_PHP = """<?php
function check(string $path, string $expectedType): ?string
{
    $curl = curl_init("{base}/v1/checks");
    curl_setopt_array($curl, [
        CURLOPT_POST => true,
        CURLOPT_HTTPHEADER => ["Authorization: Bearer " . getenv("DOCCLASSIFY_API_KEY")],
        CURLOPT_POSTFIELDS => [
            "expected_type" => $expectedType,
            "file" => new CURLFile($path, null, "upload"),
        ],
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_TIMEOUT => 30,
    ]);
    $response = curl_exec($curl);
    $status = curl_getinfo($curl, CURLINFO_RESPONSE_CODE);
    $body = is_string($response) ? json_decode($response, true) : null;

    if ($status === 422) {
        return $body["error"]["message"] ?? null;
    }
    if ($status === 200 && ($body["verdict"] ?? null) === "no_match") {
        return $body["message"];
    }
    return null; // no answer, 429 or 5xx: let the upload through
}

echo check("statement.pdf", "bank_statement") ?? "No warning", PHP_EOL;"""

_CSHARP = """using System.Net;
using System.Net.Http.Headers;
using System.Text.Json;

using var http = new HttpClient { Timeout = TimeSpan.FromSeconds(30) };
http.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue(
    "Bearer", Environment.GetEnvironmentVariable("DOCCLASSIFY_API_KEY"));

async Task<string?> Check(string path, string expectedType)
{
    using var form = new MultipartFormDataContent();
    form.Add(new StringContent(expectedType), "expected_type");
    form.Add(new ByteArrayContent(await File.ReadAllBytesAsync(path)), "file", "upload");
    try
    {
        using var response = await http.PostAsync("{base}/v1/checks", form);
        using var body = JsonDocument.Parse(await response.Content.ReadAsStringAsync());
        var root = body.RootElement;
        if (response.StatusCode == HttpStatusCode.UnprocessableEntity)
            return root.GetProperty("error").GetProperty("message").GetString();
        if (response.StatusCode == HttpStatusCode.OK && root.GetProperty("verdict").GetString() == "no_match")
            return root.GetProperty("message").GetString();
    }
    catch (Exception e) when (e is HttpRequestException or TaskCanceledException or JsonException)
    {
        // No answer: let the upload through.
    }
    return null; // anything else, including 429 and 5xx: let it through
}

Console.WriteLine(await Check("statement.pdf", "bank_statement") ?? "No warning");"""

# The main request: (id, language, code).
EXAMPLES = (("curl", "curl", _CURL), ("python", "Python (requests)", _PYTHON), ("node", "Node (fetch)", _NODE),
            ("php", "PHP (curl)", _PHP), ("csharp", "C# (HttpClient)", _CSHARP))

_GET = """curl --max-time 10 {base}{path} \\
  -H "Authorization: Bearer $DOCCLASSIFY_API_KEY\""""

_CHECK = {"id": "chk_4bqk2Vd0yT1mWc8ZrN5xAg", "mode": "live", "expected_type": "bank_statement",
          "type_version": 1, "shadow": False, "verdict": "no_match", "reason_code": "different_document_type",
          "message": "This looks like another document type (utility bill). Please upload your bank statement instead."}
_MATCH = _CHECK | {"verdict": "match", "reason_code": "type_match",
                   "message": "Document type match: bank statement."}
_REVIEW = _CHECK | {"verdict": "needs_review", "reason_code": "uncertain",
                    "message": "We are not sure this is your bank statement. A person may need to check it."}
_SHADOW = _CHECK | {"shadow": True, "verdict": None, "reason_code": None, "message": None}
_WIDGET_KEYS = ("id", "shadow", "verdict", "reason_code", "message")
_RECORD = {"id": _CHECK["id"], "mode": "live", "expected_type": "bank_statement", "type_version": 1,
           "source": "widget", "shadow": False, "verdict": "no_match", "reason_code": "different_document_type",
           "error_code": None, "kept": True, "created_at": "2026-11-02T09:14:07.512+00:00"}
_TYPES = {"document_types": [{"key": "bank_statement", "name": "bank statement", "version": 1, "shadow": False}]}
_TOKEN = {"token": "dcw_9vQm3bXk1tYc7LpR2sWf8nHd4JgA6eZu0oTiBqCxEwM", "expires_at": "2026-11-02T09:29:07.512+00:00",
          "shadow": False}


def error_body(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message}}


def get_example(base: str, path: str) -> str:
    return _GET.replace("{base}", base).replace("{path}", path)


def page_values(base: str) -> dict:
    return {
        "base": base, "sections": SECTIONS, "errors": ERRORS,
        "examples": [(key, name, code.replace("{base}", base)) for key, name, code in EXAMPLES],
        "response": json.dumps(_CHECK, indent=2), "record": json.dumps(_RECORD, indent=2),
        "list_types": get_example(base, "/v1/document-types"),
        "read_check": get_example(base, "/v1/checks/$CHECK_ID"),
    }


# OpenAPI

def _object(properties: dict) -> dict:
    return {"type": "object", "properties": properties, "required": list(properties)}


def _nullable(values: list | None = None) -> dict:
    return {"type": ["string", "null"]} | ({"enum": [*values, None]} if values else {})


def _ref(name: str) -> dict:
    return {"$ref": f"#/components/schemas/{name}"}


_STRING, _BOOLEAN, _INTEGER = {"type": "string"}, {"type": "boolean"}, {"type": "integer"}
_VERDICT = {
    "shadow": _BOOLEAN | {"description": "True in shadow mode. Verdict, reason_code and message are then null."},
    "verdict": _nullable(["match", "no_match", "needs_review"]),
    "reason_code": _nullable(["type_match", "different_document_type", "criteria_not_met", "unclear_document",
                              "uncertain"]),
    "message": _nullable() | {"description": "Safe to show the person who uploaded the file."},
}
_CHECKED = {"id": _STRING, "mode": _STRING | {"enum": ["test", "live"]}, "expected_type": _STRING,
            "type_version": _INTEGER}
SCHEMAS = {
    "Check": _object(_CHECKED | _VERDICT),
    "WidgetCheck": _object({"id": _STRING} | _VERDICT),
    "CheckRecord": _object(_CHECKED | {
        "source": _STRING | {"enum": ["api", "widget", "console"]},
        "shadow": _BOOLEAN,
        "verdict": _VERDICT["verdict"],
        "reason_code": _VERDICT["reason_code"],
        "error_code": _nullable([*FILE_MESSAGES, "model_unavailable", "service_unavailable", "internal_error",
                                 "incomplete"]) | {"description": "Why there is no verdict. incomplete: not "
                                                                  "finished."},
        "kept": _BOOLEAN | {"description": "The person was warned in the widget and used the file anyway."},
        "created_at": _STRING | {"format": "date-time"},
    }),
    "DocumentTypes": _object({"document_types": {"type": "array", "items": _object(
        {"key": _STRING, "name": _STRING, "version": _INTEGER, "shadow": _BOOLEAN})}}),
    "WidgetToken": _object({"token": _STRING, "expires_at": _STRING | {"format": "date-time"}, "shadow": _BOOLEAN}),
    "Health": _object({"status": _STRING}),
    "Error": _object({"error": _object({
        "code": _STRING | {"enum": sorted({code for _, code, _, _ in ERRORS})},
        "message": _STRING,
    })}),
}

_KEY = [(401, "invalid_api_key", "A valid API key is required.")]
_WIDGET = [(401, "invalid_token", invalid_token().message),
           (403, "wrong_origin", "This token is for another website.")]
_CRASH = [INTERNAL_ERROR]
_NOT_FOUND = [(404, "not_found", "There is nothing at this address.")]
_UNKNOWN = [(404, "unknown_document_type", "There is no document type with that key.")]
_LENGTH = [(411, "length_required", "Send the request with a Content-Length header."),
           (400, "invalid_request", "The request is not valid.")]
_UPLOAD = [
    *_LENGTH,
    (408, "too_slow", "The file took too long to arrive."),
    (413, "too_large", FILE_MESSAGES["too_large"]),
    *((422, code, message) for code, message in FILE_MESSAGES.items()),
    (429, "too_many_requests", "Too many checks at once. Please try again shortly."),
    (429, "monthly_limit_reached", LIMIT_MESSAGE),
    (503, "model_unavailable", "The check could not be completed. Please try again."),
    (503, "service_unavailable", "The service is unavailable. Please try again later."),
]


def _multipart(properties: dict) -> dict:
    return {"required": True, "content": {"multipart/form-data": {"schema": _object(properties)}}}


_FILE = {"type": "string", "format": "binary", "description": "PDF, JPG or PNG, 10 MB and 100 pages at most."}
_API_KEY, _WIDGET_TOKEN = [{"apiKey": []}], [{"widgetToken": []}]

# (method, path): what is said about each route.
OPERATIONS = {
    ("post", "/v1/checks"): dict(
        summary="Check a file", security=_API_KEY,
        description="Says whether the file is the expected document type. On a 429, a 5xx or no answer, "
                    "let the upload through.",
        request=_multipart({"expected_type": _STRING | {"description": "A key from GET /v1/document-types."},
                            "file": _FILE}),
        success=(200, "Check", {"no_match": _CHECK, "match": _MATCH, "needs_review": _REVIEW, "shadow": _SHADOW}),
        errors=[*_KEY, *_UPLOAD, *_UNKNOWN, *_CRASH,
                (400, "invalid_request", "Send multipart form data with expected_type and file.")]),
    ("get", "/v1/checks/{check_id}"): dict(
        summary="Read a check", security=_API_KEY,
        description="The result of an earlier check by your organisation, with a key of the same mode. "
                    "In shadow mode the verdict and reason_code are null.",
        success=(200, "CheckRecord", {"kept": _RECORD}),
        errors=[*_KEY, *_NOT_FOUND, *_CRASH]),
    ("get", "/v1/document-types"): dict(
        summary="List document types", security=_API_KEY,
        description="The published types of your organisation.",
        success=(200, "DocumentTypes", {"one": _TYPES}),
        errors=[*_KEY, *_CRASH]),
    ("post", "/v1/widget-tokens"): dict(
        summary="Create a widget token", security=_API_KEY,
        description="Call this from your server. The token is for one document type and one website, "
                    "lasts 15 minutes and allows 10 checks.",
        request={"required": True, "content": {"application/json": {
            "schema": _object({"document_type": _STRING, "origin": _STRING | {
                "description": "https://host[:port] with nothing after it. http only for localhost."}})
            | {"additionalProperties": False},
            "example": {"document_type": "bank_statement", "origin": "https://your-site.example"}}}},
        success=(201, "WidgetToken", {"token": _TOKEN}),
        errors=[*_KEY, *_UNKNOWN, *_LENGTH, *_CRASH,
                (400, "invalid_request", "Send JSON with document_type and origin."),
                (400, "invalid_request", "The origin is https://host[:port] with nothing after it. "
                                         "http is only for localhost."),
                (408, "too_slow", "The request took too long to arrive."),
                (413, "too_large", "The request body is too large."),
                (429, "too_many_requests", "Too many widget tokens at once. Please try again later.")]),
    ("post", "/v1/widget/checks"): dict(
        summary="Check a file from the browser", security=_WIDGET_TOKEN,
        description="Made by the upload widget. The Origin header must be the one the token was made for.",
        request=_multipart({"file": _FILE}),
        success=(200, "WidgetCheck", {"no_match": {key: _CHECK[key] for key in _WIDGET_KEYS},
                                      "shadow": {key: _SHADOW[key] for key in _WIDGET_KEYS}}),
        errors=[*_WIDGET, *_UPLOAD, *_UNKNOWN, *_CRASH,
                (400, "invalid_request", "Send multipart form data with file only."),
                (429, "token_used_up", token_used_up().message)]),
    ("post", "/v1/widget/checks/{check_id}/keep"): dict(
        summary="Record \"Use it anyway\"", security=_WIDGET_TOKEN,
        description="For a no_match check made with the same token.",
        success=(204, None, {}),
        errors=[*_WIDGET, *_NOT_FOUND, *_CRASH]),
    ("get", "/health"): dict(
        summary="Is the service up", security=[],
        description="Needs no key.",
        success=(200, "Health", {"ok": {"status": "ok"}}),
        errors=[]),
}


def _content(schema: str, examples: dict) -> dict:
    return {"application/json": {"schema": _ref(schema),
                                 "examples": {name: {"value": value} for name, value in examples.items()}}}


def _responses(success: tuple, errors: list) -> dict:
    status, schema, examples = success
    responses = {str(status): {"description": "Success"} | ({"content": _content(schema, examples)} if schema else {})}
    by_status = {}
    for status, code, message in sorted(errors, key=lambda e: e[0]):
        named = by_status.setdefault(status, {})
        name = code if code not in named else f"{code}_{len(named) + 1}"
        if error_body(code, message) not in named.values():
            named[name] = error_body(code, message)
    for status, named in by_status.items():
        codes = dict.fromkeys(body["error"]["code"] for body in named.values())
        responses[str(status)] = {"description": ", ".join(codes), "content": _content("Error", named)}
    return responses


def openapi(app, base: str) -> dict:
    """FastAPI lists the routes. The rest is written here, because the app reads bodies itself."""
    schema = get_openapi(
        title="DocClassify", version="1", routes=app.routes, servers=[{"url": base}],
        description=f"Checks that an uploaded document is the type you asked for. Guide: {base}/docs. "
                    "Errors are {\"error\": {\"code\", \"message\"}}. A wrong address answers 404 not_found, "
                    "a wrong method 405 method_not_allowed.")
    for path, methods in schema["paths"].items():
        for method, operation in methods.items():
            said = OPERATIONS.get((method, path))
            if not said:
                continue
            operation.update(summary=said["summary"], description=said["description"], security=said["security"],
                             responses=_responses(said["success"], said["errors"]))
            if "request" in said:
                operation["requestBody"] = said["request"]
    schema["components"] = {"schemas": SCHEMAS, "securitySchemes": {
        "apiKey": {"type": "http", "scheme": "bearer",
                   "description": "An API key from the console: dc_test_... or dc_live_.... Keep it on your server."},
        "widgetToken": {"type": "http", "scheme": "bearer",
                        "description": "A token from POST /v1/widget-tokens (dcw_...), safe to give a browser."},
    }}
    return schema


def add_routes(app, web) -> None:
    """The public page at /docs, and the fuller /openapi.json."""
    values = page_values(web.base_url)
    app.router.routes.append(web.route("/docs", lambda page: web.render("docs.html", **values), public=True))

    def described() -> dict:
        if not app.openapi_schema:
            app.openapi_schema = openapi(app, web.base_url)
        return app.openapi_schema

    app.openapi = described
