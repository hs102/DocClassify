"""Run labelled documents through decision models and report the mistakes.

labels.csv columns: file, expected_type, should_match (yes/no), note
"""
import argparse
import csv
import math
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from . import doctypes, files, verdict
from .models import FREE_MODELS, Client, ModelError, load_key

FIELDS = ["model", "file", "expected_type", "should_match", "route", "verdict", "reason",
          "outcome", "min_accept", "max_reject", "kind", "seconds", "cost", "note"]


def outcome(should_match: bool, result: str) -> str:
    if result in ("needs_review", "unreadable", "error"):
        return {"needs_review": "review"}.get(result, result)
    if result == "match":
        return "correct" if should_match else "wrongly_accepted"
    return "wrongly_flagged" if should_match else "correct"


def check(client: Client, model: str, label: dict, folder: Path, types: dict, force_image: bool) -> dict:
    row = {field: "" for field in FIELDS} | {"model": model, **{k: label[k] for k in
           ("file", "expected_type", "should_match")}, "note": label.get("note", "")}
    expected = types[label["expected_type"]]
    try:
        document = files.read(folder / label["file"], force_image)
        row["route"] = document.route
        answer = client.ask(model, document, verdict.build_questions(expected, types))
        decision = verdict.decide(expected, types, answer.answers)
        a = answer.answers
        row |= {
            "verdict": decision.verdict, "reason": decision.reason, "kind": a["kind"]["choice"],
            "min_accept": round(min(v["noul"] for k, v in a.items() if k.startswith("accept")), 3),
            "max_reject": round(max((v["noul"] for k, v in a.items() if k.startswith("reject")), default=0), 3),
            "seconds": round(answer.seconds, 3), "cost": answer.cost,
        }
    except files.UnreadableFile as error:
        row |= {"verdict": "unreadable", "reason": error.code}
    except (ModelError, verdict.InvalidAnswer) as error:
        row |= {"verdict": "error", "reason": str(error)}
    row["outcome"] = outcome(label["should_match"] == "yes", row["verdict"])
    return row


def percentile(values: list[float], share: float) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(share * len(ordered)) - 1)]


def summarise(rows: list[dict]) -> dict:
    def count(group, *names):
        return sum(r["outcome"] in names for r in group)

    decided = [r for r in rows if r["outcome"] not in ("unreadable", "error")]
    good = [r for r in decided if r["should_match"] == "yes"]
    bad = [r for r in decided if r["should_match"] == "no"]
    times = [r["seconds"] for r in decided]
    return {
        "good": len(good), "wrongly_flagged": count(good, "wrongly_flagged"),
        "bad": len(bad), "caught": count(bad, "correct"), "wrongly_accepted": count(bad, "wrongly_accepted"),
        "decided": len(decided), "review": count(decided, "review"),
        "unreadable": count(rows, "unreadable"), "errors": count(rows, "error"),
        "p50": percentile(times, 0.5) if times else None,
        "p95": percentile(times, 0.95) if times else None,
        "cost": sum(r["cost"] for r in decided),
    }


def print_report(model: str, rows: list[dict]) -> None:
    s = summarise(rows)
    print(f"\n=== {model}")
    print(f"  Good documents wrongly flagged : {s['wrongly_flagged']} of {s['good']}")
    print(f"  Wrong documents caught         : {s['caught']} of {s['bad']}")
    print(f"  Wrong documents accepted       : {s['wrongly_accepted']} of {s['bad']}")
    print(f"  Sent to review                 : {s['review']} of {s['decided']}")
    print(f"  Stopped before the model       : {s['unreadable']}")
    print(f"  Failed requests                : {s['errors']}")
    if s["p50"] is not None:
        print(f"  Response time                  : {s['p50']:.2f}s typical, {s['p95']:.2f}s at the 95th percentile")
    print(f"  Cost                           : ${s['cost']:.5f}")
    for r in rows:
        if r["outcome"] != "correct":
            scores = f" [accept {r['min_accept']}, reject {r['max_reject']}, kind {r['kind']}]" if r["kind"] else ""
            print(f"    {r['outcome']:<17}{r['file']} as {r['expected_type']}{scores}"
                  + (f" ({r['reason']})" if not r["kind"] else ""))


def read_labels(path: Path, types: dict) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        labels = list(csv.DictReader(handle))
    for number, label in enumerate(labels, start=2):
        if label["expected_type"] not in types:
            raise SystemExit(f"{path} line {number}: unknown type {label['expected_type']!r}")
        if label["should_match"] not in ("yes", "no"):
            raise SystemExit(f"{path} line {number}: should_match must be yes or no")
        if not (path.parent / label["file"]).is_file():
            raise SystemExit(f"{path} line {number}: missing file {label['file']}")
    if not labels:
        raise SystemExit(f"{path} has no documents")
    return labels


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("folder", type=Path, help="folder containing labels.csv and the documents")
    parser.add_argument("--model", action="append", help="OpenRouter model ID (repeatable); default: the free models")
    parser.add_argument("--types", type=Path, default=Path("doctypes.toml"))
    parser.add_argument("--force-image", action="store_true", help="send PDFs as images even if they contain text")
    parser.add_argument("--no-cache", action="store_true", help="ask again instead of reusing saved answers")
    args = parser.parse_args()

    types = doctypes.load(args.types)
    labels = read_labels(args.folder / "labels.csv", types)
    try:
        client = Client(load_key(Path(".env")), None if args.no_cache else Path(".cache"))
    except ModelError as error:
        sys.exit(str(error))
    models = args.model or list(FREE_MODELS)
    jobs = [(model, label) for label in labels for model in models]
    print(f"Checking {len(labels)} documents with {len(models)} model(s)...", flush=True)
    with ThreadPoolExecutor(max_workers=6) as pool:
        rows = list(pool.map(lambda job: check(client, *job, args.folder, types, args.force_image), jobs))

    for model in models:
        print_report(model, [r for r in rows if r["model"] == model])
    Path("results").mkdir(exist_ok=True)
    output = Path("results") / f"{datetime.now():%Y%m%d-%H%M%S}.csv"
    with output.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"\nEvery result: {output}")
    if any(r["outcome"] == "error" for r in rows):
        sys.exit(1)


if __name__ == "__main__":
    main()
