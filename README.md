# DocClassify

DocClassify checks that an uploaded document is the type a business asked for, while the user is still on the upload page.

A business describes its document types in plain language, such as what counts as a salary slip or a bank statement. Its portal then sends us the expected type and the file, and gets back a verdict with a reason it can show the user.

> **Status: early development.** The model test tool works. The API below is a proposal and may change.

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

### Example response (proposed)

```json
{
  "expected_type": "bank_statement",
  "verdict": "no_match",
  "reason_code": "different_document_type",
  "message": "This looks like a utility bill. Please upload a bank statement."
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

## Plan

See [docs/PLAN.md](docs/PLAN.md) for the phases, open decisions and pass marks.
