"""Turn an uploaded file into text or page images, or say why it can't be read."""
import io
import threading
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium
from PIL import Image, ImageOps, ImageStat, UnidentifiedImageError

MAX_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 40_000_000
MAX_TEXT_PAGES = 10
MAX_IMAGE_PAGES = 3
MIN_TEXT_CHARS = 40  # fewer than this on a page means it is probably a scan
MAX_SIDE = 1600
BLANK_STDDEV = 3.0

_PDFIUM_LOCK = threading.Lock()  # PDFium crashes if two threads use it at once


class UnreadableFile(Exception):
    """Carries a reason code: too_large, locked, corrupt, unsupported or blank."""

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
    data = path.read_bytes()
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
        if not force_image:
            pages = [pdf[i].get_textpage().get_text_bounded().strip()
                     for i in range(min(len(pdf), MAX_TEXT_PAGES))]
            # One scanned page is enough to need images: its content isn't in the text.
            if pages and all(len(page) >= MIN_TEXT_CHARS for page in pages):
                return Document(text="\n\n".join(pages))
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


def _read_image(data: bytes) -> Document:
    try:
        image = Image.open(io.BytesIO(data))
        if image.width * image.height > MAX_PIXELS:
            raise UnreadableFile("too_large")
        image = ImageOps.exif_transpose(image)
        image.load()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise UnreadableFile("corrupt") from error
    return _from_images([image])


def _from_images(images: list[Image.Image]) -> Document:
    encoded = []
    for image in images:
        image = image.convert("RGB")
        if ImageStat.Stat(image.convert("L")).stddev[0] < BLANK_STDDEV:
            continue
        image.thumbnail((MAX_SIDE, MAX_SIDE))
        buffer = io.BytesIO()
        image.save(buffer, "JPEG", quality=85)
        encoded.append(buffer.getvalue())
    if not encoded:
        raise UnreadableFile("blank")
    return Document(images=tuple(encoded))
