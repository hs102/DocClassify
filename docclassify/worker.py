"""Read ONE untrusted file from stdin, write the result to stdout as JSON, and exit.

Run by sandbox.py in a fresh process. On Linux, bubblewrap has already cut it off from the network,
the disk and other processes; it checks that this worked before it asks for the file.
"""
import base64
import io
import json
import os
import socket
import sys

from PIL import Image

from . import files

READY = b"R"  # sent once isolated; only then does the parent hand over the file
ISOLATION_FAILED = 70  # exit code: the server cannot sandbox, so it is not the file's fault
MAX_MEMORY = 1024 ** 3
MAX_CPU_SECONDS = 10


def _warm_up() -> None:
    """Load what reading a file needs while the worker is idle, so the check itself is quick."""
    Image.init()
    image = Image.new("RGB", (64, 64), "white")
    image.paste((0, 0, 0), (16, 16, 48, 48))
    for kind in ("PNG", "PDF"):
        buffer = io.BytesIO()
        image.save(buffer, kind)
        try:
            files.read_bytes(buffer.getvalue(), force_image=True)
        except files.UnreadableFile:
            pass  # such a tiny image can count as blurry; the code is loaded either way


def _mounts_allowed() -> bool:
    """Whether only code folders are mounted, all read-only apart from our own /proc."""
    with open("/proc/self/mountinfo", encoding="utf-8") as handle:
        mounts = [(fields[4], fields[5].split(",")) for fields in map(str.split, handle)]
    names = {"bin", "lib", "lib64", "pyvenv.cfg", "ld.so.cache", os.path.basename(os.path.dirname(__file__))}
    system = ("/usr/bin/", "/usr/lib/", "/usr/lib64/")  # the host may have mounts of its own in here
    return all(path.startswith("/proc") or ("ro" in options and (
        path == "/" or path.startswith(system) or os.path.basename(path) in names)) for path, options in mounts)


def _verify_isolation() -> None:
    """Raise unless this process is shut in, as far as it can tell from the inside."""
    with open("/proc/self/status", encoding="ascii") as handle:
        status = dict(line.rstrip("\n").split(":\t", 1) for line in handle if ":\t" in line)
    isolated = (
        all(int(status[name], 16) == 0 for name in ("CapInh", "CapPrm", "CapEff", "CapBnd", "CapAmb"))
        and status["NoNewPrivs"].strip() == "1"
        and {name for _, name in socket.if_nameindex()} <= {"lo"}  # its own loopback, not the server's
        and not os.path.exists("/etc/passwd")  # the server's disk is not visible
        and _mounts_allowed()
        and all(int(pid) <= os.getpid() for pid in os.listdir("/proc") if pid.isdigit())
    )
    if not isolated:
        raise OSError("not isolated")


def _limit_resources() -> None:
    import resource  # not available on Windows

    for limit, value in ((resource.RLIMIT_AS, MAX_MEMORY), (resource.RLIMIT_CPU, MAX_CPU_SECONDS),
                         (resource.RLIMIT_FSIZE, 0), (resource.RLIMIT_CORE, 0),
                         (resource.RLIMIT_NPROC, 0)):  # no new processes or threads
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
            _verify_isolation()
            _warm_up()
            _limit_resources()
        except BaseException:
            sys.exit(ISOLATION_FAILED)
    sys.stdout.buffer.write(READY)
    sys.stdout.buffer.flush()
    result = _result(sys.stdin.buffer.read())
    sys.stdout.buffer.write(json.dumps(result).encode())
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()
