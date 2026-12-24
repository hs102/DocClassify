"""A made-up job application page, to show the upload widget in a business's own form.

    DOCCLASSIFY_API_KEY=... uv run python examples/widget_portal.py

Then open http://127.0.0.1:8780 (not "localhost": a token works for one website address only).
DocClassify is expected at DOCCLASSIFY_URL, http://127.0.0.1:8000 by default.
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request
from html import escape

import uvicorn
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Route

HOST, PORT = "127.0.0.1", 8780
ORIGIN = f"http://{HOST}:{PORT}"
# Field name, document type in DocClassify, label.
DOCUMENTS = [("identity", "cpr_card", "CPR card"),
             ("payslip", "salary_slip", "Latest payslip"),
             ("contract", "work_contract", "Work contract from your last job"),
             ("statement", "bank_statement", "Bank statement")]
URL = os.environ.get("DOCCLASSIFY_URL", "http://127.0.0.1:8000").rstrip("/")
KEY = os.environ.get("DOCCLASSIFY_API_KEY", "")

STYLE = """
body { margin: 0; background: #f6f5f2; color: #1d2320; font: 15px/1.5 system-ui, "Segoe UI", sans-serif; }
header { background: #123c36; color: #fff; padding: 14px 24px; font-weight: 600; }
main { max-width: 34rem; margin: 32px auto; padding: 28px; background: #fff; border: 1px solid #e3e1db; border-radius: 10px; }
h1 { margin: 0 0 4px; font-size: 22px; }
p { margin: 0 0 20px; color: #58615d; }
.field { margin-bottom: 20px; }
label { display: block; margin-bottom: 6px; font-weight: 600; }
input[type=text] { box-sizing: border-box; width: 100%; padding: 8px 10px; border: 1px solid #8b918e; border-radius: 6px; font: inherit; }
button[type=submit], button[type=reset] { padding: 9px 18px; border: 1px solid #123c36; border-radius: 6px; font: inherit; cursor: pointer; }
button[type=submit] { background: #123c36; color: #fff; }
button[type=reset] { background: none; color: #123c36; }
dt { margin-top: 16px; font-weight: 600; }
dd { margin: 0; color: #58615d; }
a { color: #123c36; }
"""


def page(body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Northwind HR</title><style>{STYLE}</style>
<script src="{escape(URL)}/widget.js" defer></script></head>
<body><header>Northwind HR</header><main>{body}</main></body></html>""", status)


def home(request):
    fields = "".join(f"""<div class="field"><label for="{escape(name)}">{escape(label)}</label>
<input type="file" id="{escape(name)}" name="{escape(name)}" accept=".pdf,image/*"
  data-docclassify="{escape(kind)}" data-token-url="/docclassify-token" data-color="#123c36"></div>"""
                     for name, kind, label in DOCUMENTS)
    return page(f"""<h1>Apply for a job</h1><p>Add your details and four documents.</p>
<form method="post" action="/apply" enctype="multipart/form-data">
<div class="field"><label for="name">Your name</label><input type="text" id="name" name="name" autocomplete="name"></div>
{fields}
<button type="submit">Send application</button> <button type="reset">Start again</button>
</form>""")


def call(path: str, body: dict | None = None) -> dict:
    """Call DocClassify from the server, where the API key is safe."""
    request = urllib.request.Request(
        URL + path, None if body is None else json.dumps(body).encode(),
        {"Authorization": f"Bearer {KEY}", "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def token(request):
    # A real portal checks here that the person is signed in, and refuses them if not.
    # Without that, anyone can fetch tokens and use up the business's checks.
    kind = request.query_params.get("document_type")
    if kind not in {kind for _, kind, _ in DOCUMENTS}:
        return JSONResponse({"error": "unknown document type"}, 404)
    try:
        answer = call("/v1/widget-tokens", {"document_type": kind, "origin": ORIGIN})
    except (urllib.error.URLError, OSError, ValueError) as error:
        print(f"No token from DocClassify: {error}", file=sys.stderr)
        return JSONResponse({"error": "unavailable"}, 502)  # the widget then shows nothing
    return JSONResponse(answer, headers={"Cache-Control": "no-store"})


def describe(check_id: str, expected: str) -> str:
    """What the business learns about one upload, read from DocClassify and not from the page."""
    if not check_id:
        return "No check: review this document by hand."
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", check_id):
        return "Not a check id: review this document by hand."
    try:
        check = call(f"/v1/checks/{check_id}")
    except (urllib.error.URLError, OSError, ValueError):
        return "The check could not be read: review this document by hand."
    # The id came from the page, so make sure it is a check of the right kind of document.
    if check.get("expected_type") != expected:
        return "That check was for another document type: review this document by hand."
    if check.get("shadow"):
        return "Checked in shadow mode: no verdict is returned."
    if check.get("error_code"):
        return f"Not checked ({check['error_code']})."
    reason = f" ({check['reason_code']})" if check.get("reason_code") else ""
    kept = ". The person chose to use it anyway" if check.get("kept") else ""
    return f"Verdict: {check.get('verdict')}{reason}{kept}."


async def apply(request):
    # The files themselves would be saved here, as they were before the widget.
    async with request.form() as form:
        name = str(form.get("name", ""))
        sent = []
        for field, kind, label in DOCUMENTS:
            file = form.get(field)
            chosen = bool(getattr(file, "filename", ""))
            sent.append((label, kind, chosen, str(form.get(f"{field}_check", ""))))
    rows = ""
    for label, kind, chosen, check_id in sent:
        result = await run_in_threadpool(describe, check_id, kind) if chosen else "No file sent."
        rows += f"<dt>{escape(label)}</dt><dd>{escape(result)}</dd>"
    return page(f"""<h1>What the business sees</h1><p>Application from {escape(name) or "(no name)"}.</p>
<dl>{rows}</dl><p><a href="/">Start another application</a></p>""")


app = Starlette(routes=[Route("/", home), Route("/docclassify-token", token),
                        Route("/apply", apply, methods=["POST"])])

if __name__ == "__main__":
    if not KEY:
        sys.exit("Set DOCCLASSIFY_API_KEY to an API key from the DocClassify console.")
    uvicorn.run(app, host=HOST, port=PORT)
