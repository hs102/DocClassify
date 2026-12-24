"""Read ONE untrusted file from stdin, write the result to stdout as JSON, and exit.

Run by sandbox.py in a fresh process. On Linux it cuts itself off from the network and the
filesystem before it sees the file.
"""
import base64
import ctypes
import io
import json
import os
import sys
import tempfile

from PIL import Image

from . import files

READY = b"R"  # sent once isolated; only then does the parent hand over the file
ISOLATION_FAILED = 70  # exit code: the server cannot sandbox, so it is not the file's fault
CLONE_NEWUSER = 0x10000000
CLONE_NEWNET = 0x40000000
MAX_MEMORY = 1024 ** 3
MAX_CPU_SECONDS = 10


def _warm_up() -> None:
    """Exercise both file types, so nothing has to be imported after the filesystem is gone."""
    Image.init()
    image = Image.new("RGB", (64, 64), "white")
    image.paste((0, 0, 0), (16, 16, 48, 48))
    for kind in ("PNG", "JPEG", "PDF"):
        buffer = io.BytesIO()
        image.save(buffer, kind)
        for force_image in (False, True):
            try:
                files.read_bytes(buffer.getvalue(), force_image)
            except files.UnreadableFile:
                pass
    "".encode("utf-16-le").decode("utf-16-le")  # PDFium's text extraction uses this codec


def _isolate() -> None:
    """Drop network and filesystem access and cap resources. Raises if any step fails."""
    import resource  # not available on Windows

    empty = tempfile.mkdtemp()
    os.chdir(empty)
    os.rmdir(empty)  # still usable as a root, and nothing can be created in it
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.unshare(CLONE_NEWUSER | CLONE_NEWNET) != 0:
        raise OSError(ctypes.get_errno(), "unshare failed")
    os.chroot(".")  # allowed by the new user namespace; hides .env and the rest of the disk
    for limit, value in ((resource.RLIMIT_AS, MAX_MEMORY), (resource.RLIMIT_CPU, MAX_CPU_SECONDS),
                         (resource.RLIMIT_FSIZE, 0), (resource.RLIMIT_CORE, 0)):
        resource.setrlimit(limit, (value, value))


def _result(data: bytes) -> dict:
    try:
        document = files.read_bytes(data)
    except files.UnreadableFile as error:
        return {"error": error.code}
    if document.text is not None:
        return {"text": document.text}
    return {"images": [base64.b64encode(image).decode() for image in document.images]}


def main() -> None:
    if sys.platform == "linux":
        try:
            _warm_up()
            _isolate()
        except BaseException:
            sys.exit(ISOLATION_FAILED)
    sys.stdout.buffer.write(READY)
    sys.stdout.buffer.flush()
    result = _result(sys.stdin.buffer.read())
    sys.stdout.buffer.write(json.dumps(result).encode())
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
