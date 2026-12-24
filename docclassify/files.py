"""Turn an uploaded file into text or page images, or say why it can't be read."""
import io
import threading
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageFilter, ImageOps, ImageStat, UnidentifiedImageError

MAX_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 40_000_000
MAX_PAGES = 100
MAX_TEXT_PAGES = 10
MAX_IMAGE_PAGES = 3
MAX_TEXT_CHARS = 30_000  # plenty to recognise a type; a small PDF can hold millions
RTL_SHARE = 0.1
MIN_TEXT_CHARS = 40  # fewer than this on a page means it is probably a scan
MAX_SIDE = 1600
BLANK_STDDEV = 3.0
# Blur check. Deliberately lenient: rejecting a good file is the worst mistake we can make.
SHARPNESS_SIDE = 800  # every page is measured at this size
SHARPNESS_SHARE = 0.999  # judge the strongest edges, so a page with little text still passes
MIN_SHARPNESS = 12  # made-up samples score 53 or more; blurred beyond reading (radius 8), 4 or less
_EDGES = ImageFilter.Kernel((3, 3), (0, 1, 0, 1, -4, 1, 0, 1, 0), scale=1, offset=128)

_PDFIUM_LOCK = threading.Lock()  # PDFium crashes if two threads use it at once


class UnreadableFile(Exception):
    """Carries a reason code: too_large, too_many_pages, locked, corrupt, unsupported, blank or
    blurry. The sandbox adds timed_out."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Document:
    text: str | None = None
    images: tuple[bytes, ...] = ()

    @property
    def route(self) -> str:
        return "text" if self.text is not None else "image"


def read(path: Path, force_image: bool = False) -> Document:
    if path.stat().st_size > MAX_BYTES:
        raise UnreadableFile("too_large")
    return read_bytes(path.read_bytes(), force_image)


def read_bytes(data: bytes, force_image: bool = False) -> Document:
    if len(data) > MAX_BYTES:
        raise UnreadableFile("too_large")
    if data.startswith(b"%PDF-"):
        with _PDFIUM_LOCK:
            return _read_pdf(data, force_image)
    if data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")):
        return _read_image(data)
    raise UnreadableFile("unsupported")


def _read_pdf(data: bytes, force_image: bool) -> Document:
    try:
        pdf = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as error:
        raise UnreadableFile("locked" if "password" in str(error).lower() else "corrupt") from error
    try:
        if len(pdf) > MAX_PAGES:
            raise UnreadableFile("too_many_pages")
        if not force_image:
            pages = [pdf[i].get_textpage().get_text_bounded().strip()
                     for i in range(min(len(pdf), MAX_TEXT_PAGES))]
            # One scanned page is enough to need images: its content isn't in the text.
            if pages and all(len(page) >= MIN_TEXT_CHARS for page in pages) and not _right_to_left("".join(pages)):
                return Document(text="\n\n".join(pages)[:MAX_TEXT_CHARS])
        images = []
        for i in range(min(len(pdf), MAX_IMAGE_PAGES)):
            page = pdf[i]
            scale = min(2.0, MAX_SIDE / max(page.get_size()))
            bitmap = page.render(scale=scale)
            images.append(bitmap.to_pil().copy())  # keep no PDFium memory after unlocking
            bitmap.close()
    except pdfium.PdfiumError as error:
        raise UnreadableFile("corrupt") from error
    finally:
        pdf.close()
    return _from_images(images)


def _right_to_left(text: str) -> bool:
    """Whether much of it is Arabic or Hebrew. PDFium returns many of those words with their letters
    reversed, so the page is shown to the model instead."""
    letters = [c for c in text if c.isalpha()]
    return sum(unicodedata.bidirectional(c) in ("R", "AL") for c in letters) > RTL_SHARE * len(letters)


def _read_image(data: bytes) -> Document:
    try:
        image = Image.open(io.BytesIO(data))
        if image.width * image.height > MAX_PIXELS:
            raise UnreadableFile("too_large")
        image = ImageOps.exif_transpose(image)
        image.load()
    except Image.DecompressionBombError as error:
        raise UnreadableFile("too_large") from error
    except (UnidentifiedImageError, OSError) as error:
        raise UnreadableFile("corrupt") from error
    return _from_images([image])


def _from_images(images: list[Image.Image]) -> Document:
    encoded = []
    blurry = False
    for image in images:
        image = image.convert("RGB")
        if ImageStat.Stat(image.convert("L")).stddev[0] < BLANK_STDDEV:
            continue
        if sharpness(image) < MIN_SHARPNESS:
            blurry = True
            continue
        image.thumbnail((MAX_SIDE, MAX_SIDE))
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=85)
        encoded.append(buffer.getvalue())
    if not encoded:
        raise UnreadableFile("blurry" if blurry else "blank")
    return Document(images=tuple(encoded))


def sharpness(image: Image.Image) -> int:
    """How abrupt the sharpest edges are, from 0 to 128. Blur spreads edges out and lowers it."""
    grey = image.convert("L")
    scale = SHARPNESS_SIDE / max(grey.size)
    size = (max(5, round(grey.width * scale)), max(5, round(grey.height * scale)))
    grey = grey.resize(size, Image.Resampling.BILINEAR).filter(ImageFilter.MedianFilter(3))  # drop noise
    edges = grey.filter(_EDGES).crop((2, 2, size[0] - 2, size[1] - 2)).histogram()
    wanted, seen = SHARPNESS_SHARE * sum(edges), 0
    for strength in range(129):
        seen += edges[128 + strength] if strength < 128 else 0
        seen += edges[128 - strength] if strength else 0
        if seen >= wanted:
            return strength
    return 128
