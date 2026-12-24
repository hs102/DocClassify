# DocClassify

DocClassify checks that an uploaded document is the type a business asked for, while the user is still on the upload page.

A business describes its document types in plain language, such as what counts as a salary slip or a bank statement. Its portal then sends us the expected type and the file, and gets back a verdict with a reason it can show the user.

> **Status: early development.** The model test tool and the core API run locally. There is no console, upload widget or hosted service yet, and the API may change.

## How it will work

1. **Define:** the business writes accept and reject rules for each document type in the DocClassify console.
2. **Test:** it tries those rules on sample files before publishing them.
3. **Integrate:** its portal calls the API, or uses our upload widget.
4. **Check:** each upload gets one of three verdicts.

| Verdict | Meaning |
|---|---|
| `match` | The file looks like the expected document type |
| `no_match` | It looks like something else |
| `needs_review` | We are not sure, so a person should look |

Unreadable, password-protected and unsupported files return an error instead of a verdict.

### Example response

```json
{
  "id": "chk_4bqk2Vd0yT1mWc8ZrN5xAg",
  "mode": "live",
  "expected_type": "bank_statement",
  "type_version": 1,
  "shadow": false,
  "verdict": "no_match",
  "reason_code": "different_document_type",
  "message": "This looks like another document type (utility bill). Please upload your bank statement instead."
}
```

## What it does not do

- **It does not prove a document is genuine.** A good forgery can still match its type.
- **It does not judge people.** It checks what a document is, not whether someone qualifies for a loan, a job or a service.

## Principles

- Warn the user by default instead of blocking the upload.
- Delete files after checking by default, and never log their contents.
- Keep the AI model replaceable.

## Test the models

You need [uv](https://docs.astral.sh/uv/) and an [OpenRouter](https://openrouter.ai/keys) key in a file named `.env`:

```
OPENROUTER_API_KEY=your-key
```

```
uv sync
uv run python -m docclassify.evaluate samples
```

`samples/` holds made-up documents, created by `make_samples.py`. The rules are in `doctypes.toml`. Keep real documents in `documents/`, which git ignores.

## Run the API locally

This uses the same `.env` file. Create a customer, a key and its document types:

```
uv run python -m docclassify.admin create-org "Demo Portal"
uv run python -m docclassify.admin create-key 1 --mode test
uv run python -m docclassify.admin publish 1 doctypes.toml
```

The key is shown once. Then start the server. Windows and macOS cannot fully isolate uploaded files, so you have to accept that first. **Use this setting for development only.** In PowerShell:

```
$env:DOCCLASSIFY_ALLOW_WEAK_SANDBOX = "1"
uv run python -m docclassify.api
```

Check a document (on Windows, type `curl.exe`):

```
curl http://127.0.0.1:8000/v1/checks -H "Authorization: Bearer YOUR_KEY" -F expected_type=bank_statement -F file=@samples/power.pdf
```

`GET /v1/document-types` lists your document types. `usage 1` on the admin command shows the results so far.

### Errors

Errors look like `{"error": {"code": "locked", "message": "..."}}`.

| Status | Code | Meaning |
|---|---|---|
| 400 | `invalid_request` | The form is missing `expected_type` or `file` |
| 401 | `invalid_api_key` | The key is missing, wrong or revoked |
| 404 | `unknown_document_type` | You have not published that type |
| 404, 405 | `not_found`, `method_not_allowed` | Wrong address or method |
| 411, 413 | `length_required`, `too_large` | No `Content-Length`, or over 10 MB |
| 422 | `blank`, `blurry`, `locked`, `corrupt`, `unsupported`, `too_large`, `too_many_pages`, `timed_out` | We could not read the file; the message is safe to show the user |
| 429 | `too_many_requests` | More than 8 checks at once; wait for `Retry-After` and try again |
| 500, 503 | `internal_error`, `model_unavailable`, `service_unavailable` | Our problem, not the user's |

**If you get a 429, a 5xx or no answer, let the upload through.** A DocClassify outage should not stop your users.

### Shadow mode

`uv run python -m docclassify.admin shadow 1 bank_statement on` lets a customer try a document type on real traffic. The API answers at once with `"shadow": true` and no verdict, so users see no difference. The real result is recorded and shows up in `usage`. Problems with the request itself, such as a wrong key or a file over 10 MB, are still returned as errors.

### Settings

| Variable | Default |
|---|---|
| `DOCCLASSIFY_MODEL` | `perplexity/pplx-decider-v1.3:free` |
| `DOCCLASSIFY_DB` | `data/docclassify.db` |
| `DOCCLASSIFY_HOST`, `DOCCLASSIFY_PORT` | `127.0.0.1`, `8000` |

## Plan

See [docs/PLAN.md](docs/PLAN.md) for the phases, open decisions and pass marks.
