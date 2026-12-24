"""The whole product on this computer, to show to people. One command:

    uv run python examples/demo.py

It opens the console and a made-up employer's website that uses the upload widget. The checks are real,
by the free AI model, so use only the made-up files in samples_bahrain/: that model's privacy terms have
not been reviewed. Earlier activity in the console is invented, and everything is deleted at the end.

The free model allows only so much a minute. Run this once beforehand, about 15 minutes, to ask it about
the sample files and keep its answers in .cache/, so that they come at once while people watch:

    uv run python examples/demo.py --prepare
"""
import argparse
import csv
import logging
import os
import random
import secrets
import socket
import sqlite3
import sys
import tempfile
import threading
import webbrowser
from datetime import datetime, timezone
from importlib.resources import files
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "examples")]

import uvicorn  # noqa: E402

from docclassify import api, auth, doctypes, files as reading, verdict  # noqa: E402
from docclassify.models import FREE_MODELS, Client, ModelError, load_key  # noqa: E402
from docclassify.sandbox import Sandbox  # noqa: E402
from docclassify.store import Store  # noqa: E402

CONSOLE, PORTAL = 8771, 8780
SAMPLES, ANSWERS = ROOT / "samples_bahrain", ROOT / ".cache" / "demo"
EMAIL, PASSWORD = "owner@demo.test", "demopassword123"  # only reachable from this computer
# Type: checks on a working day, and the share that match, need review and do not match. The rest failed.
HISTORY = {"salary_slip": (48, .83, .06, .09), "cpr_card": (52, .9, .03, .05), "bank_statement": (40, .78, .05, .14),
           "work_contract": (21, .74, .17, .07), "invoice": (17, .85, .06, .07), "cv": (12, .88, .05, .06)}


class FreeClient:
    """Asks the second free model when the first is over its limit. Answers are kept, never documents."""

    def __init__(self, key: str, **options):
        self._client = Client(key, ANSWERS, **options)

    def ask(self, model, document, questions):
        try:
            return self._client.ask(model, document, questions)
        except ModelError as error:
            if error.status != 429:
                raise
        return self._client.ask(next(other for other in FREE_MODELS if other != model), document, questions)


def prepare(key: str) -> None:
    """Ask about every sample of the types on the employer's page, as each of those types."""
    import widget_portal
    kinds = [kind for _, kind, _ in widget_portal.DOCUMENTS]
    types = doctypes.load(files("docclassify") / "starter_types.toml")
    names = {"account_statement": "bank_statement"}  # the samples call it by another name
    with (SAMPLES / "labels.csv").open(encoding="utf-8", newline="") as labels:
        samples = {row["file"]: names.get(row["expected_type"], row["expected_type"]) for row in csv.DictReader(labels)}
    asks = [(name, kind) for name, own in samples.items() if own in kinds for kind in kinds]
    asks.sort(key=lambda ask: samples[ask[0]] != ask[1])  # the likely ones first, in case someone stops early
    client, failed = Client(key, ANSWERS, interval=3.5, attempts=6), 0
    for number, (name, kind) in enumerate(asks, 1):
        try:
            document = reading.read(SAMPLES / name)
            answers = client.ask(FREE_MODELS[0], document, verdict.build_questions(types[kind], types)).answers
            result = verdict.decide(types[kind], types, answers).verdict
        except (ModelError, verdict.InvalidAnswer) as error:
            result, failed = f"no answer ({getattr(error, 'status', None) or type(error).__name__})", failed + 1
        print(f"{number}/{len(asks)}  {name} as {kind}: {result}", flush=True)
    print(f"Ready. {failed} without an answer: run this again to retry those." if failed else "Ready.")


def seed(store: Store, path: Path) -> str:
    """The employer, with a month of invented activity. Returns the portal's API key."""
    org = store.create_org("Northwind HR (demo)")
    types = doctypes.load(files("docclassify") / "starter_types.toml")
    store.publish(org, types)
    owner = store.accept_invite(store.create_invite(org, EMAIL, "owner"), "Noura Haddad", auth.hash_password(PASSWORD))
    member = store.create_invite(org, "sam@demo.test", "member")
    store.accept_invite(member, "Sam Okafor", auth.hash_password(secrets.token_urlsafe(16)))
    store.set_plan_limit(org, 10_000)
    store.set_shadow(org, "utility_bill", True)
    contract = types["work_contract"]
    store.save_draft(org, doctypes.validate("work_contract", {
        "name": contract.name, "accept": [*contract.accept, "It is signed by both parties."],
        "reject": list(contract.reject)}), owner)
    key_id, key = store.create_key(org, "live", "Job applications")

    rng, now, rows = random.Random(4), datetime.now(timezone.utc), []
    for day in range(1, now.day):  # today shows only what is really checked
        weekend = datetime(now.year, now.month, day).weekday() in (4, 5)  # Friday and Saturday
        for kind, (usual, match, review, no_match) in HISTORY.items():
            for _ in range(int(usual * (.2 if weekend else 1) * rng.uniform(.7, 1.25))):
                verdict, = rng.choices(("match", "needs_review", "no_match", None),
                                       (match, review, no_match, 1 - match - review - no_match))
                rows.append((f"demo_{len(rows)}", org, key_id, kind, verdict,
                             None if verdict else rng.choice(("blurry", "locked", "blank")),
                             f"{now:%Y-%m}-{day:02}T{rng.randint(5, 14):02}:00:00.000+00:00",
                             rng.choices(("api", "widget", "console"), (30, 68, 2))[0]))
    db = sqlite3.connect(path)
    db.executemany("INSERT INTO checks (id, org_id, api_key_id, mode, type_key, type_version, model, verdict, "
                   "error_code, shadow, duration_ms, cost, created_at, source) "
                   "VALUES (?, ?, ?, 'live', ?, 1, 'demo', ?, ?, 0, 900, 0, ?, ?)", rows)
    db.commit()
    db.close()
    return key


def main() -> None:
    parser = argparse.ArgumentParser(description="Show DocClassify on this computer.")
    parser.add_argument("--no-browser", action="store_true", help="do not open the pages")
    parser.add_argument("--prepare", action="store_true", help="ask about the sample files beforehand, and stop")
    arguments = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")
    try:
        key = load_key(ROOT / ".env")
    except ModelError as error:
        sys.exit(str(error))
    if arguments.prepare:
        return prepare(key)
    for port in (CONSOLE, PORTAL):
        with socket.socket() as probe:
            if probe.connect_ex(("127.0.0.1", port)) == 0:
                sys.exit(f"Port {port} is in use. Is the demo already running?")
    if sys.platform != "linux":
        os.environ["DOCCLASSIFY_ALLOW_WEAK_SANDBOX"] = "1"  # the files are our own

    console = f"http://127.0.0.1:{CONSOLE}"
    with tempfile.TemporaryDirectory(prefix="docclassify-demo-", ignore_cleanup_errors=True) as folder:
        path = Path(folder) / "demo.db"
        store, reader = Store(path), Sandbox()
        try:
            os.environ |= {"DOCCLASSIFY_API_KEY": seed(store, path), "DOCCLASSIFY_URL": console}
            import widget_portal  # reads those two when imported
            app = api.create_app(store, reader, FreeClient(key, interval=0, attempts=1, timeout=8), FREE_MODELS[0], console)
            portal = uvicorn.Server(uvicorn.Config(widget_portal.app, port=PORTAL, log_level="warning"))
            threading.Thread(target=portal.run, daemon=True).start()
            print(f"\n  Employer's website  {widget_portal.ORIGIN}\n  Console             {console}\n"
                  f"                      {EMAIL} / {PASSWORD}\n  API docs            {console}/docs\n\n"
                  f"  Files to try        {ROOT / 'samples_bahrain'}\n"
                  "  Use only those: they are made up. Press Ctrl+C to stop.\n", flush=True)
            if not arguments.no_browser:
                threading.Timer(2, lambda: [webbrowser.open(url) for url in (console, widget_portal.ORIGIN)]).start()
            uvicorn.run(app, host="127.0.0.1", port=CONSOLE, log_level="warning")
        except KeyboardInterrupt:
            pass
        finally:
            reader.close()
            store.close()


if __name__ == "__main__":
    main()
