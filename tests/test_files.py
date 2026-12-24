import io
from pathlib import Path

import pytest
from PIL import Image, ImageDraw, ImageFilter
from reportlab.pdfgen import canvas

from docclassify import files

SAMPLES = Path(__file__).parent.parent / "samples"
READABLE = sorted(p for p in SAMPLES.iterdir() if p.suffix in (".pdf", ".jpg") and p.name != "blank.jpg")


def encode(image, kind="JPEG"):
    buffer = io.BytesIO()
    image.save(buffer, kind)
    return buffer.getvalue()


def page_images(path):
    """The page as a picture, whether the sample is a photo, a scan or a digital PDF."""
    document = files.read(path, force_image=True)
    return Image.open(io.BytesIO(document.images[0])).convert("RGB")


def blurred(image):
    return image.filter(ImageFilter.GaussianBlur(8 * image.width / 1240))


@pytest.mark.parametrize("path", READABLE, ids=lambda p: p.name)
def test_samples_pass_and_become_blurry_when_blurred(path):
    image = page_images(path)  # also shows the sample passes
    with pytest.raises(files.UnreadableFile, match="blurry"):
        files.read_bytes(encode(blurred(image)))


def test_a_legible_page_is_kept_when_others_are_blurry():
    sharp = page_images(SAMPLES / "slip_b.jpg")
    buffer = io.BytesIO()
    blurred(sharp).save(buffer, "PDF", save_all=True, append_images=[sharp])
    assert len(files.read_bytes(buffer.getvalue()).images) == 1


def test_blank_and_blurry_are_told_apart():
    image = Image.new("RGB", (1240, 1000), "white")
    with pytest.raises(files.UnreadableFile, match="blank"):
        files.read_bytes(encode(image, "PNG"))
    ImageDraw.Draw(image).rectangle((200, 200, 900, 700), fill="black")
    with pytest.raises(files.UnreadableFile, match="blurry"):
        files.read_bytes(encode(image.filter(ImageFilter.GaussianBlur(30)), "PNG"))


@pytest.mark.parametrize("pages, code", [(100, None), (101, "too_many_pages")])
def test_page_limit(pages, code):
    buffer = io.BytesIO()
    pdf = canvas.Canvas(buffer)
    for _ in range(pages):
        pdf.drawString(50, 700, "A payslip with enough text on it to count as digital")
        pdf.showPage()
    pdf.save()
    if code:
        with pytest.raises(files.UnreadableFile, match=code):
            files.read_bytes(buffer.getvalue())
    else:
        assert files.read_bytes(buffer.getvalue()).route == "text"


def test_read_bytes_checks_size():
    with pytest.raises(files.UnreadableFile, match="too_large"):
        files.read_bytes(b"%PDF-" + bytes(files.MAX_BYTES))


def test_extracted_text_is_capped(monkeypatch):
    monkeypatch.setattr(files, "MAX_TEXT_CHARS", 50)
    data = (Path(__file__).parent.parent / "samples" / "slip_a.pdf").read_bytes()
    assert len(files.read_bytes(data).text) == 50


def test_enormous_images_are_too_large_not_damaged():
    buffer = io.BytesIO()
    Image.new("1", (15000, 15000)).save(buffer, "PNG")
    with pytest.raises(files.UnreadableFile, match="too_large"):
        files.read_bytes(buffer.getvalue())


@pytest.mark.parametrize("name, route", [
    ("payslip_ar.pdf", "image"), ("cv_ar.pdf", "image"), ("invoice_both.pdf", "image"),
    ("payslip_en.pdf", "text"), ("quotation_en.pdf", "text"),
])
def test_arabic_pdfs_are_read_as_images(name, route):
    """PDFium returns many Arabic words with their letters reversed."""
    assert files.read(SAMPLES.parent / "samples_bahrain" / name).route == route
