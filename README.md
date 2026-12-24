# DocClassify

DocClassify checks that an uploaded document is the type a business asked for, while the user is still on the upload page.

A business describes its document types in plain language, such as what counts as a salary slip or a bank statement. Its portal then sends us the expected type and the file, and gets back a verdict with a reason it can show the user.

> **Status: early development.** The model test tool, the core API and the customer console run locally. The upload widget is new and there is no hosted service yet, and the API may change.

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

`samples/` holds made-up documents, created by `make_samples.py`. `samples_bahrain/` holds more, in English and Arabic, for nine types used in Bahrain, with its own rules in `types.toml` (add `--types samples_bahrain/types.toml`). The identity cards and passports are plain mock-ups marked SPECIMEN. The rules are in `doctypes.toml`. Keep real documents in `documents/`, which git ignores.

## Show it to someone

With the key in `.env`, double-click `demo.cmd` on Windows, or run:

```
uv run python examples/demo.py
```

It opens the console and a made-up employer's website that uses the upload widget. The checks are real, by the free AI model; the past activity in the console is invented. **Use only the files in `samples_bahrain/`**, because that model's privacy terms have not been reviewed. Everything is deleted when it stops.

The free model allows only so much a minute. Add `--prepare` once beforehand (about 15 minutes) to keep its answers for the sample files, so they come at once while people watch.

## Run the API and console locally

This uses the same `.env` file. Create a customer, a key and its document types:

```
uv run python -m docclassify.admin create-org "Demo Portal"
uv run python -m docclassify.admin create-key 1 --mode test
uv run python -m docclassify.admin publish 1 doctypes.toml
```

The key is shown once. Then start the server.

**On Linux,** uploaded files are opened in a [bubblewrap](https://github.com/containers/bubblewrap) sandbox with no network and no access to the server's files. Install it with `apt install bubblewrap`, then run `uv run python -m docclassify.api`. If the sandbox does not work, the server refuses to start. It also refuses if its own folder is somewhere the sandbox has to share, such as inside `/usr/lib`.

**On Windows and macOS** that isolation is not available, so you have to accept a weaker one. **Use this for development only, with made-up documents.** In PowerShell:

```
$env:DOCCLASSIFY_ALLOW_WEAK_SANDBOX = "1"
uv run python -m docclassify.api
```

Check a document (on Windows, type `curl.exe`):

```
curl http://127.0.0.1:8000/v1/checks -H "Authorization: Bearer YOUR_KEY" -F expected_type=bank_statement -F file=@samples/power.pdf
```

`usage 1` on the admin command shows the results so far.

For developers who call the API, the server has its own documentation at http://127.0.0.1:8000/docs (no sign-in) and a description of every route at `/openapi.json`: requests, responses, limits, errors and examples.

### Open the console

The same server has a web console where staff write document types, test them on sample files, manage API keys and watch usage. There is no open sign-up: accounts are created from invite links. Create the first owner:

```
uv run python -m docclassify.admin create-org "Demo Portal"
uv run python -m docclassify.admin invite 1 you@example.com --role owner
```

(Skip `create-org` if you already made the organisation.) Start the server, open the printed link, choose a password, and you are signed in. Later visits go to http://127.0.0.1:8000/login. The link works once, for 7 days.

- Owners can also invite people from the Team page. No email is sent, so pass the link on yourself.
- Inviting someone, changing a role, enabling a member and creating an API key ask for the owner's password each time, so a stolen session alone cannot be used to keep access. Owners who sign in only with Google or Microsoft have no password to ask for. They need to have signed in during the last 10 minutes, so for them a session stolen within that time is enough.
- `reset-password you@example.com` prints a one-time link that lasts 24 hours.
- `set-plan-limit 1 5000` sets how many checks a month an organisation's plan allows (1,000 by default). Owners can set a lower limit of their own on the Usage page. Every check counts, including tests in the console, and at the limit new checks are refused.

### Google and Microsoft sign-in

Off until you add the settings below to `.env` or the environment; each button appears once its id and secret are there. Registering is free.

| | Google | Microsoft |
|---|---|---|
| Where | [Google Cloud console](https://console.cloud.google.com/apis/credentials): OAuth client ID, type Web application | [Microsoft Entra admin center](https://entra.microsoft.com): App registrations, accounts in any organizational directory |
| Redirect address | `http://127.0.0.1:8000/sso/google/callback` | `http://localhost:8000/sso/microsoft/callback` |
| Settings | `DOCCLASSIFY_GOOGLE_CLIENT_ID`, `DOCCLASSIFY_GOOGLE_CLIENT_SECRET` | `DOCCLASSIFY_MICROSOFT_CLIENT_ID`, `DOCCLASSIFY_MICROSOFT_CLIENT_SECRET` |

The redirect address is `DOCCLASSIFY_BASE_URL` plus the path, and people have to open the console at that same address. Microsoft's form accepts `localhost` but not `127.0.0.1`, so to try both on one machine set `DOCCLASSIFY_BASE_URL=http://localhost:8000` and register that with Google too.

Accounts still need an invite. People choose Google or Microsoft on the invite page, or connect one later under Account. An email address alone never signs anyone in, because another company's Microsoft administrator can set it to anything. `DOCCLASSIFY_MICROSOFT_TENANT` limits sign-in to one company.

To change the logo, put your own files in `docclassify/static/` under the same names and restart the server:

| File | Used in | Size |
|---|---|---|
| `logo.svg` | Sidebar and sign-in page, on a dark background | 24 px high, up to 168 px wide (now 127 x 24) |
| `logo-light.svg` | The same places in the light theme, on a light background | The same size as `logo.svg` |
| `favicon.svg` | Browser tab | Square, 32 x 32 |
| `icon-180.png` | Phone home screen | 180 x 180, no transparency |

For anything but local use, serve the console over HTTPS and set `DOCCLASSIFY_BASE_URL` to its address. Behind a reverse proxy, also set `FORWARDED_ALLOW_IPS` to the proxy's address. Otherwise all visitors look like one, and a few wrong passwords can block everyone's sign-in.

### Upload widget

The widget checks a file while the person is still on the upload page, and warns them if it looks like the wrong document. It never blocks an upload. The **Widget** tab of each document type in the console has the code to copy.

To try it, create a key in the console and start the pretend portal in a second terminal, then open http://127.0.0.1:8780:

```
$env:DOCCLASSIFY_API_KEY = "YOUR_KEY"
uv run python examples/widget_portal.py
```

How it works and why: [docs/WIDGET.md](docs/WIDGET.md).

### Shadow mode

`uv run python -m docclassify.admin shadow 1 bank_statement on` lets a customer try a document type on real traffic without users seeing any result. It can also be turned on from the type's page in the console. The `/docs` page says what the API answers then, and lists every error.

### Settings

| Variable | Default |
|---|---|
| `DOCCLASSIFY_MODEL` | `perplexity/pplx-decider-v1.3:free` |
| `DOCCLASSIFY_DB` | `data/docclassify.db` |
| `DOCCLASSIFY_BASE_URL` | `http://127.0.0.1:8000` (used in invite and reset links, and for cookie and origin checks) |
| `DOCCLASSIFY_HOST`, `DOCCLASSIFY_PORT` | `127.0.0.1`, `8000` |

## Tests

`uv run pytest` runs them here, but the file sandbox can be tested on Linux only. To run everything before each `git push`, and stop the push if something fails, switch this on once:

```
git config core.hooksPath .githooks
```

On Windows it needs WSL with Ubuntu 24.04, `bubblewrap` and `uv`; see `.githooks/pre-push`. It takes about two minutes and nothing leaves this computer.

## Third-party assets

The console uses the [Geist](https://github.com/vercel/geist-font) font under the SIL Open Font License; see `docclassify/static/geist-license.txt`.

## Plan

See [docs/PLAN.md](docs/PLAN.md) for the phases, open decisions and pass marks.
