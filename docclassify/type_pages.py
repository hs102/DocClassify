"""Writing, publishing and testing document types.

The test upload follows the API's rule: file names and content are never logged or stored.
"""
import asyncio
import hashlib
import re
import secrets
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
from importlib.resources import files

from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from . import doctypes, verdict, web
from .checks import ApiError, Check, Outcome, check_length
from .store import ApiKey, StoredType, definition_json
from .web import Page, Web

MAX_NAME, MAX_RULE, MAX_RULES = 100, 500, 20
BLANK_ROWS = 3  # so rules can be added without JavaScript
NOT_FOUND = (404, "not_found", "There is no document type with that key.")
DONE = {"saved": "Draft saved.", "published": "Published. The API now uses this version.",
        "discarded": "Draft discarded.", "restored": "Restored as a draft. Test it, then publish it.",
        "shadow_on": "Shadow mode is on.", "shadow_off": "Shadow mode is off.",
        "unchanged": "There is nothing to publish."}
FIELDS = (("accept", "Must be true"), ("reject", "Must not be true"))


def starter_types() -> dict[str, doctypes.DocType]:
    return doctypes.load(files("docclassify") / "starter_types.toml")


def suggest_key(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:64]


def in_words(probability: float) -> str:
    if probability >= verdict.HIGH:
        return "Yes, very likely"
    if probability >= 0.65:
        return "Probably yes"
    if probability > 0.35:
        return "Unsure"
    return "Probably not" if probability > verdict.LOW else "No, very unlikely"


def _digest(definition: doctypes.DocType) -> str:
    return hashlib.sha256(definition_json(definition).encode()).hexdigest()


def _from_form(page: Page) -> tuple[str, list[str], list[str]]:
    rules = {field: [text.replace("\r\n", "\n").strip() for text in page.form.getlist(field)
                     if isinstance(text, str) and text.strip()] for field, _ in FIELDS}
    return " ".join(page.field("name").split()), rules["accept"], rules["reject"]


def _build(key: str, name: str, accept: list[str], reject: list[str]) -> doctypes.DocType:
    """Raise ValueError with a message for the person editing."""
    if not name or len(name) > MAX_NAME:
        raise ValueError(f"Enter a name, {MAX_NAME} characters at most.")
    if not doctypes.KEY_PATTERN.fullmatch(key):
        raise ValueError("The key is 1 to 64 characters: small letters a to z, digits and underscores.")
    if key in doctypes.RESERVED_KEYS | {"new"}:
        raise ValueError(f"The key \"{key}\" is reserved. Choose another.")
    if not accept:
        raise ValueError("Write at least one \"Must be true\" rule.")
    if max(len(accept), len(reject)) > MAX_RULES or any(len(rule) > MAX_RULE for rule in accept + reject):
        raise ValueError(f"Use at most {MAX_RULES} rules of each kind, {MAX_RULE} characters each.")
    return doctypes.validate(key, {"name": name, "accept": accept, "reject": reject})


def _changes(old: doctypes.DocType | None, new: doctypes.DocType) -> list[tuple[str, list, list]]:
    """For each kind of rule: (heading, added, removed)."""
    result = []
    for field, heading in FIELDS:
        before, after = getattr(old, field) if old else (), getattr(new, field)
        result.append((heading, [r for r in after if r not in before], [r for r in before if r not in after]))
    return result


VERDICTS = ("match", "no_match", "needs_review")


def summaries(store, org: int, usage: list[dict]) -> list[dict]:
    """One row per document type, with this month's results. Busiest first."""
    published, drafts, counts = store.document_types(org), store.drafts(org), {}
    for row in usage:
        result = row["result"] if row["result"] in VERDICTS else "error"
        counts.setdefault(row["type"], Counter())[result] += row["count"]
    types = []
    for key in {*published, *drafts}:
        current, mine = drafts.get(key) or published[key].doc_type, counts.get(key, Counter())
        types.append({"key": key, "name": current.name, "draft": key in drafts,
                      "rules": len(current.accept) + len(current.reject),
                      "version": published[key].version if key in published else None,
                      "shadow": key in published and published[key].shadow,
                      "counts": mine, "total": sum(mine.values())})
    return sorted(types, key=lambda t: (-t["total"], t["name"].lower()))


class TypePages:
    def __init__(self, web: Web):
        self.web, self.store, self.checker = web, web.store, web.checker

    def routes(self) -> list:
        route = self.web.route
        return [
            route("/types", self.list_types),
            route("/types/new", self.new_form),
            route("/types/new", self.create, method="POST"),
            route("/types/{key}", self.edit_form),
            route("/types/{key}", self.save, method="POST"),
            route("/types/{key}/publish", self.confirm_publish),
            route("/types/{key}/publish", self.publish, method="POST"),
            route("/types/{key}/discard", self.discard, method="POST"),
            route("/types/{key}/shadow", self.shadow, method="POST"),
            route("/types/{key}/restore", self.restore, method="POST"),
            route("/types/{key}/widget", self.widget),
            route("/types/{key}/test", self.test_form),
            route("/types/{key}/test", self.test_file, method="POST", upload=True),
        ]

    def _load(self, page) -> tuple[str, StoredType | None, doctypes.DocType | None]:
        """(key, published type, draft) of this organisation, or a 404."""
        key, org = page.request.path_params["key"], page.session.org_id
        published, draft = self.store.document_types(org).get(key), self.store.drafts(org).get(key)
        if not published and not draft:
            raise ApiError(*NOT_FOUND)
        return key, published, draft

    def _editor(self, page, status=200, **values):
        values.setdefault("key", "")
        values.setdefault("name", "")
        rules = {field: list(values.pop(field, [])) for field, _ in FIELDS}
        groups = [(field, heading, rules[field] + [""] * min(BLANK_ROWS, max(0, MAX_RULES - len(rules[field]))))
                  for field, heading in FIELDS]
        return self.web.render("type_edit.html", page, status, groups=groups, max_rule=MAX_RULE,
                               max_name=MAX_NAME, **values)

    def list_types(self, page):
        org = page.session.org_id
        usage = self.store.month_usage(org, datetime.now(timezone.utc).strftime("%Y-%m"))
        types = sorted(summaries(self.store, org, usage), key=lambda t: t["name"].lower())
        return self.web.render("types.html", page, types=types)

    def new_form(self, page):
        templates = starter_types()
        chosen = templates.get(page.request.query_params.get("template", ""))
        values = {}
        if chosen:
            values = {"name": chosen.name.capitalize(), "key": chosen.key, "accept": chosen.accept,
                      "reject": chosen.reject}
        return self._editor(page, new=True, templates=templates, **values)

    def create(self, page):
        name, accept, reject = _from_form(page)
        key = page.field("key") or suggest_key(name)
        try:
            draft = _build(key, name, accept, reject)
            self.store.save_draft(page.session.org_id, draft, page.session.user_id, new=True)
        except ValueError as error:
            return self._editor(page, 400, new=True, templates=starter_types(), error=str(error), key=key,
                                name=name, accept=accept, reject=reject)
        return self._after_save(page, key)

    def _after_save(self, page, key):
        if page.field("action") == "publish":
            return self.web.redirect(f"/types/{key}/publish")
        return self.web.redirect(f"/types/{key}?done=saved")

    def edit_form(self, page, status=200, **values):
        key, published, draft = self._load(page)
        current = draft or published.doc_type
        values = {"name": current.name, "accept": current.accept, "reject": current.reject} | values
        return self._editor(page, status, key=key, published=published, draft=draft,
                            versions=self.store.versions(page.session.org_id, key),
                            notice=DONE.get(page.request.query_params.get("done", "")), **values)

    def save(self, page):
        key, _, _ = self._load(page)
        name, accept, reject = _from_form(page)
        try:
            self.store.save_draft(page.session.org_id, _build(key, name, accept, reject), page.session.user_id)
        except ValueError as error:
            return self.edit_form(page, 400, error=str(error), name=name, accept=accept, reject=reject)
        return self._after_save(page, key)

    def confirm_publish(self, page, notice=None):
        key, published, draft = self._load(page)
        if not draft:
            return self.web.redirect(f"/types/{key}?done=unchanged")
        old = published.doc_type if published else None
        return self.web.render("publish.html", page, key=key, draft=draft, old=old, published=published,
                               changes=_changes(old, draft), digest=_digest(draft), notice=notice)

    def publish(self, page):
        key, _, draft = self._load(page)
        if draft and page.field("definition") == _digest(draft):
            if self.store.publish_draft(page.session.org_id, key, draft):
                return self.web.redirect(f"/types/{key}?done=published")
        return self.confirm_publish(page, "The draft changed while you were looking. Check it again.")

    def discard(self, page):
        key, published, _ = self._load(page)
        self.store.discard_draft(page.session.org_id, key)
        return self.web.redirect(f"/types/{key}?done=discarded" if published else "/")

    def shadow(self, page):
        key, published, _ = self._load(page)
        state = page.field("state")
        if not published or state not in ("on", "off"):
            raise ApiError(400, "invalid_request", "Publish the type before changing shadow mode.")
        self.store.set_shadow(page.session.org_id, key, state == "on")
        return self.web.redirect(f"/types/{key}?done=shadow_{state}")

    def restore(self, page):
        key, _, _ = self._load(page)
        for version, _, definition in self.store.versions(page.session.org_id, key):
            if str(version) == page.field("version"):
                self.store.save_draft(page.session.org_id, replace(definition, key=key), page.session.user_id)
                return self.web.redirect(f"/types/{key}?done=restored")
        raise ApiError(404, "not_found", "There is no such version.")

    def test_form(self, page):
        key, published, draft = self._load(page)
        return self.web.render("test.html", page, key=key, name=(draft or published.doc_type).name,
                               draft=draft, published=published)

    def widget(self, page):
        """The code a business copies to add the upload widget to its own page."""
        key, published, draft = self._load(page)
        return self.web.render("widget.html", page, key=key, name=(published.doc_type if published else draft).name,
                               published=published, base=self.web.base_url)

    async def test_file(self, page):
        """Check one sample file against the draft, or the published version. Returns a table row."""
        request, org = page.request, page.session.org_id
        key, published, draft = await run_in_threadpool(self._load, page)
        check_length(request)
        self.checker.slots.take(org)
        try:
            try:
                async with asyncio.timeout(web.UPLOAD_SECONDS):
                    expected, data = await self._read_sample(request)
            except TimeoutError:
                raise ApiError(408, "too_slow", "The file took too long to arrive.") from None
            await self.web.check_access(page)  # before begin, which records and charges the check
            types = await run_in_threadpool(self.store.document_types, org)
            # A console test is never a shadow check: the person testing wants the answer.
            target = StoredType(draft, 0, False) if draft else replace(published, shadow=False)
            check = Check(f"chk_{secrets.token_urlsafe(16)}", ApiKey(None, org, "test"), target,
                          types | {key: target})
            await self.checker.begin(check, key, "console", False)
            outcome = await self.checker.run(check, data)
        finally:
            self.checker.slots.release(org)
        return await run_in_threadpool(self._row, page, check, expected, outcome)

    async def _read_sample(self, request) -> tuple[str, bytes]:
        invalid = ApiError(400, "invalid_request", "Choose a file and say whether it should match.")
        if request.headers.get("content-type", "").split(";")[0].strip().lower() != "multipart/form-data":
            raise invalid
        async with request.form(max_files=1, max_fields=1, max_part_size=1024) as form:
            expected, upload = form.get("expected"), form.get("file")
            if expected not in ("match", "other") or not isinstance(upload, UploadFile):
                raise invalid
            return expected, await upload.read()

    def _row(self, page, check: Check, expected: str, outcome: Outcome):
        rules, kind = [], None
        if outcome.error:
            mark = "unchecked"
            result = "Could not be read" if outcome.error.status == 422 else "Check failed"
            message = outcome.error.message
        else:
            result = outcome.decision.verdict
            message = outcome.decision.reason
            if result == "needs_review":
                mark = "review"
            elif expected == "match" and result == "no_match":
                mark = "flagged"
            elif expected == "other" and result == "match":
                mark = "accepted"
            else:
                mark = "ok"
            for field, heading in FIELDS:
                for i, rule in enumerate(getattr(check.type.doc_type, field)):
                    probability = outcome.answers[f"{field}_{i}"]["noul"]
                    rules.append((heading, rule, in_words(probability), f"{probability:.2f}"))
            choice = outcome.answers["kind"]["choice"]
            kind = (check.types[choice].doc_type.name if choice in check.types
                    else {"other": "some other kind of document", "unreadable": "too unclear to tell"}[choice])
        return self.web.render("test_row.html", expected=expected, mark=mark, result=result, message=message,
                               rules=rules, kind=kind)
