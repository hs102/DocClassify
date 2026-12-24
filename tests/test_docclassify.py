import io
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from reportlab.lib.pdfencrypt import StandardEncryption
from reportlab.pdfgen import canvas

from docclassify import doctypes, evaluate, files, models, verdict

TYPES = doctypes.load(Path(__file__).parent.parent / "doctypes.toml")
SLIP = TYPES["salary_slip"]


def answers(accept=(0.99, 0.99), reject=0.01, kind="salary_slip"):
    return {"accept_0": {"noul": accept[0]}, "accept_1": {"noul": accept[1]},
            "reject_0": {"noul": reject}, "kind": {"choice": kind}}


@pytest.mark.parametrize("given, expected", [
    (answers(), "match"),
    (answers(accept=(0.99, 0.05)), "no_match"),       # one failed requirement is enough
    (answers(reject=0.95), "no_match"),
    (answers(accept=(0.99, 0.5)), "needs_review"),
    (answers(reject=0.5), "needs_review"),
    (answers(kind="bank_statement"), "needs_review"),  # the answers disagree
    (answers(accept=(0.01, 0.01), kind="unreadable"), "needs_review"),
])
def test_verdicts(given, expected):
    assert verdict.decide(SLIP, TYPES, given).verdict == expected


def test_reason_names_what_was_uploaded():
    result = verdict.decide(SLIP, TYPES, answers(accept=(0.01, 0.01), kind="utility_bill"))
    assert "utility bill" in result.reason and "salary slip" in result.reason


def test_every_question_is_answered_by_decide():
    questions = verdict.build_questions(SLIP, TYPES)
    assert set(questions) == {"accept_0", "accept_1", "reject_0", "kind"}
    assert {"other", "unreadable", *TYPES} == set(questions["kind"]["criteria"])


def make_pdf(path, text, password=None):
    pdf = canvas.Canvas(str(path), encrypt=StandardEncryption(password) if password else None)
    pdf.drawString(50, 700, text)
    pdf.save()
    return path


def make_image(path, blank=False):
    image = Image.new("RGB", (600, 600), "white")
    if not blank:
        ImageDraw.Draw(image).rectangle((50, 50, 400, 300), fill="black")
    image.save(path)
    return path


def test_digital_pdf_uses_text(tmp_path):
    path = make_pdf(tmp_path / "a.pdf", "A payslip with enough text on it to count as digital")
    assert "payslip" in files.read(path).text
    assert files.read(path, force_image=True).route == "image"


def test_scanned_pdf_and_photo_use_images(tmp_path):
    assert files.read(make_image(tmp_path / "scan.pdf")).route == "image"
    assert files.read(make_image(tmp_path / "photo.png")).route == "image"


def test_unreadable_files(tmp_path):
    (tmp_path / "a.docx").write_bytes(b"PK\x03\x04")
    (tmp_path / "bad.pdf").write_bytes(b"%PDF-1.4 nonsense")
    (tmp_path / "bad.png").write_bytes(b"\x89PNG\r\n\x1a\nnonsense")
    cases = {
        "unsupported": tmp_path / "a.docx",
        "corrupt": tmp_path / "bad.pdf",
        "locked": make_pdf(tmp_path / "locked.pdf", "secret", password="pw"),
        "blank": make_image(tmp_path / "blank.png", blank=True),
    }
    for code, path in cases.items():
        with pytest.raises(files.UnreadableFile) as error:
            files.read(path)
        assert error.value.code == code
    with pytest.raises(files.UnreadableFile, match="corrupt"):
        files.read(tmp_path / "bad.png")


def test_too_large(tmp_path, monkeypatch):
    monkeypatch.setattr(files, "MAX_BYTES", 10)
    with pytest.raises(files.UnreadableFile, match="too_large"):
        files.read(make_image(tmp_path / "a.png"))


def test_request_refuses_providers_that_keep_data():
    for document in (files.Document(text="hi"), files.Document(images=(b"x",))):
        assert models.build_body("m", document, {})["provider"] == {"data_collection": "deny", "zdr": True}


def test_images_are_top_level_state_items():
    body = models.build_body("m", files.Document(images=(b"one", b"two")), {})
    assert body["state"] == list(body["assets"]) and len(body["assets"]) == 2


def http_error(code):
    return urllib.error.HTTPError("u", code, "x", {}, io.BytesIO(b"{}"))


def test_retries_rate_limits_but_not_bad_requests(monkeypatch):
    monkeypatch.setattr(models.time, "sleep", lambda _: None)
    replies = [http_error(429), io.BytesIO(b'{"answers": {"q": {"noul": 1}}, "usage": {"cost": 0}}')]
    calls = []

    def fake(request, timeout):
        calls.append(1)
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(models.urllib.request, "urlopen", fake)
    client = models.Client("k", interval=0)
    assert client.ask("m", files.Document(text="t"), {"q": {}}).answers == {"q": {"noul": 1}}
    assert len(calls) == 2
    replies.append(http_error(400))
    with pytest.raises(models.ModelError, match="400"):
        client.ask("m", files.Document(text="t"), {"q": {}})
    assert len(calls) == 3


def test_summary_counts():
    def row(should_match, result):
        return {"should_match": "yes" if should_match else "no", "seconds": 1.0, "cost": 0.0,
                "outcome": evaluate.outcome(should_match, result)}

    s = evaluate.summarise([row(True, "match"), row(True, "no_match"), row(False, "no_match"),
                            row(False, "match"), row(False, "needs_review"), row(True, "unreadable"),
                            row(True, "error")])
    assert (s["good"], s["wrongly_flagged"]) == (2, 1)
    assert (s["bad"], s["caught"], s["wrongly_accepted"]) == (3, 1, 1)
    assert (s["decided"], s["review"], s["unreadable"], s["errors"]) == (5, 1, 1, 1)


def test_pdfs_can_be_read_from_several_threads(tmp_path):
    text = make_pdf(tmp_path / "a.pdf", "A payslip with enough text on it to count as digital")
    scan = make_image(tmp_path / "scan.pdf")
    with ThreadPoolExecutor(6) as pool:
        routes = [d.route for d in pool.map(files.read, [text, scan] * 60)]
    assert routes == ["text", "image"] * 60


NAN, INF = float("nan"), float("inf")


@pytest.mark.parametrize("bad", [
    answers(accept=(0.99, NAN)), answers(accept=(NAN, 0.99)), answers(reject=NAN), answers(accept=(5, 99)),
    answers(reject=-3), answers(accept=(INF, INF)), answers(accept=(True, True)), answers(accept=("0.99", 0.99)),
    answers(accept=(None, 0.99)), answers(kind="made_up"), answers(kind=None), answers(kind=["salary_slip"]),
    {}, {"accept_0": 1}, answers() | {"kind": "salary_slip"},
])
def test_malformed_answers_never_give_a_verdict(bad):
    with pytest.raises(verdict.InvalidAnswer):
        verdict.decide(SLIP, TYPES, bad)


@pytest.mark.parametrize("cost, expected", [
    (0.002, 0.002), (1, 1.0), (None, 0), (NAN, 0), (INF, 0), (-1, 0), ("SECRET", 0), ({"a": 1}, 0), (True, 0)])
def test_unusable_costs_become_zero(cost, expected):
    assert models._cost({"usage": {"cost": cost}}) == expected
    assert models._cost({}) == models._cost({"usage": None}) == 0
