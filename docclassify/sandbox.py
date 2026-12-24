"""Read files in throwaway worker processes, so a hostile file cannot reach the server."""
import base64
import binascii
import io
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PIL import Image

from . import files
from .store import default_path
from .worker import ISOLATION_FAILED, READY

WEAK_SANDBOX_VARIABLE = "DOCCLASSIFY_ALLOW_WEAK_SANDBOX"
# Nothing else is passed on, so workers never see API keys or other secrets.
ALLOWED_ENVIRONMENT = ("SYSTEMROOT", "WINDIR", "SYSTEMDRIVE") if os.name == "nt" else ("LANG", "LC_ALL", "LD_LIBRARY_PATH")
COMMAND = (sys.executable, "-I", "-B", "-m", "docclassify.worker")
MAX_OUTPUT = 32 * 1024 * 1024
ERROR_CODES = {"too_large", "too_many_pages", "locked", "corrupt", "unsupported", "blank", "blurry"}

log = logging.getLogger(__name__)


class SandboxError(Exception):
    """The server cannot read files safely. Not the fault of the file."""


def isolated(command: tuple[str, ...]) -> tuple[str, ...]:
    """Wrap a command in bubblewrap: no network, no view of other processes, and a read-only disk that
    holds only Python and this package. The project folder, with .env and the database, is left out."""
    bwrap = shutil.which("bwrap")
    if not bwrap:
        raise SandboxError("bubblewrap is needed to read files safely. Install it, e.g. apt install bubblewrap")
    # Only the parts of each Python that hold code: a virtual environment can be the project folder.
    shared = {f"{prefix}/{part}" for part in ("bin", "lib", "lib64", "pyvenv.cfg")
              for prefix in ("/usr", sys.prefix, sys.base_prefix, os.path.realpath(sys.base_prefix))}
    shared = {path for path in shared if os.path.exists(path)} | {str(Path(__file__).resolve().parent)}
    _refuse_private(shared)
    arguments = [bwrap, "--unshare-all", "--unshare-user", "--disable-userns", "--die-with-parent",
                 "--new-session", "--cap-drop", "ALL", "--uid", "65534", "--gid", "65534",
                 "--ro-bind-try", "/etc/ld.so.cache", "/etc/ld.so.cache"]
    for path in ("/lib", "/lib64", "/bin"):
        if os.path.islink(path):
            arguments += ["--symlink", os.readlink(path), path]
        else:
            arguments += ["--ro-bind-try", path, path]
    for path in sorted(shared):
        arguments += ["--ro-bind", path, path]
    arguments += ["--proc", "/proc", "--remount-ro", "/", "--chdir", "/", "--"]
    return (*arguments, *command)


def _refuse_private(shared: set[str]) -> None:
    """Refuse to start if sharing these paths would show a file reader our secrets or data."""
    private = [Path.cwd(), Path(".env").resolve(), default_path().resolve(), Path.home()]
    for path in map(os.path.realpath, shared):
        if any(secret.is_relative_to(path) for secret in private):
            raise SandboxError(f"File readers need {path}, but this server's folder, .env or database is inside "
                               "it. Move them somewhere else, such as /srv.")


def _environment() -> dict[str, str]:
    return {name: os.environ[name] for name in ALLOWED_ENVIRONMENT if name in os.environ}


def _parse(output: bytes) -> files.Document:
    """The worker handled a hostile file, so accept only the exact shapes we expect."""
    try:
        result = json.loads(output)
        if isinstance(result, dict) and len(result) == 1:
            [(kind, value)] = result.items()
            if kind == "error" and value in ERROR_CODES:
                raise files.UnreadableFile(value)
            if kind == "text" and isinstance(value, str):
                return files.Document(text=value)
            if kind == "images" and isinstance(value, list) and 1 <= len(value) <= files.MAX_IMAGE_PAGES:
                images = tuple(base64.b64decode(image, validate=True) for image in value)
                if all(image.startswith(b"\xff\xd8\xff") for image in images):
                    return files.Document(images=images)
    except (ValueError, TypeError, RecursionError, binascii.Error):
        pass  # the output is not quoted: it may hold document content
    raise files.UnreadableFile("corrupt")


class Sandbox:
    """A small pool of pre-started workers. Each reads one file and is then replaced."""

    def __init__(self, workers: int = 2, timeout: float = 10.0, command: tuple[str, ...] | None = None,
                 max_output: int = MAX_OUTPUT, start_timeout: float = 20.0):
        if sys.platform != "linux":
            if os.environ.get(WEAK_SANDBOX_VARIABLE) != "1":
                raise SandboxError("This system cannot cut workers off from the network or disk. "
                                   f"For development only, set {WEAK_SANDBOX_VARIABLE}=1.")
            log.warning("Weak sandbox: file readers can reach the network and disk. Do not use in production.")
        self._size = workers
        self._timeout = timeout  # for reading the file, not for starting the worker
        self._start_timeout = start_timeout
        if command is None:
            command = isolated(COMMAND) if sys.platform == "linux" else COMMAND
        self._command = tuple(command)
        # Linux kills a --die-with-parent worker when the THREAD that started it ends, so one thread
        # that lives as long as the sandbox starts them all.
        self._spawner = ThreadPoolExecutor(1, thread_name_prefix="spawn")
        self._max_output = max_output
        self._lock = threading.Lock()
        self._idle: deque[subprocess.Popen] = deque()
        self._busy: set[subprocess.Popen] = set()
        self._refills: set[threading.Thread] = set()
        self._starting = 0
        self._closed = False
        for _ in range(workers):
            self._idle.append(self._spawn())

    def _spawn(self) -> subprocess.Popen:
        try:
            return self._spawner.submit(
                subprocess.Popen, self._command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,  # tracebacks could quote the file
                env=_environment()).result()
        except (OSError, RuntimeError) as error:  # RuntimeError: the sandbox has just been closed
            raise SandboxError("Could not start a file reader") from error

    def _take(self) -> subprocess.Popen:
        while True:
            with self._lock:
                if self._closed:
                    raise SandboxError("The sandbox is closed")
                process = self._idle.popleft() if self._idle else None
            if process is None:
                process = self._spawn()
            elif process.poll() is not None:  # died while waiting
                _discard(process)
                if process.returncode == ISOLATION_FAILED:
                    self._refill()
                    raise SandboxError("A file reader could not isolate itself")
                continue
            with self._lock:
                if not self._closed:
                    self._busy.add(process)
                    return process
            _discard(process)

    def _refill(self) -> None:
        with self._lock:
            if self._closed or len(self._idle) + self._starting >= self._size:
                return
            self._starting += 1
            thread = threading.Thread(target=self._add_worker)
            self._refills.add(thread)
            thread.start()

    def _add_worker(self) -> None:
        process = None
        try:
            process = self._spawn()
        except SandboxError:
            log.error("Could not start a replacement file reader")
        finally:
            with self._lock:
                self._starting -= 1
                self._refills.discard(threading.current_thread())
                if process and not self._closed:
                    self._idle.append(process)
                    process = None
            if process:
                _discard(process)

    def check(self) -> None:
        """Read a small image, to find out at startup whether workers can isolate themselves."""
        image = Image.new("RGB", (64, 64), "white")
        image.paste((0, 0, 0), (16, 16, 48, 48))
        buffer = io.BytesIO()
        image.save(buffer, "PNG")
        try:
            self.read(buffer.getvalue())
        except files.UnreadableFile as error:
            raise SandboxError("File readers start but cannot read a test image") from error

    def read(self, data: bytes) -> files.Document:
        if len(data) > files.MAX_BYTES:
            raise files.UnreadableFile("too_large")
        process = self._take()
        threads: list[threading.Thread] = []
        try:
            self._refill()
            output = self._exchange(process, data, threads)
        finally:
            _discard(process, threads)
            with self._lock:
                self._busy.discard(process)
        if self._closed:
            raise SandboxError("The sandbox is closed")
        if process.returncode != 0:
            raise files.UnreadableFile("corrupt")
        return _parse(output)

    def _exchange(self, process: subprocess.Popen, data: bytes, threads: list[threading.Thread]) -> bytes:
        """Wait until the worker is ready, send the file, and collect a bounded amount of output."""
        output = bytearray()
        started, too_much = threading.Event(), threading.Event()

        def receive():
            try:
                while chunk := process.stdout.read1(65536):
                    if len(output) + len(chunk) > self._max_output:
                        too_much.set()
                        process.kill()
                        return
                    output.extend(chunk)
                    started.set()
            except (OSError, ValueError):
                pass
            finally:
                started.set()

        def send():
            try:
                process.stdin.write(data)
                process.stdin.close()
            except (OSError, ValueError):
                pass  # the worker is gone; its exit code says why

        def run(target):
            thread = threading.Thread(target=target, daemon=True)
            threads.append(thread)
            thread.start()
            return thread

        receiver = run(receive)
        # Until it is ready the worker has not seen the file, so any failure is ours.
        if not started.wait(self._start_timeout) or not output.startswith(READY):
            raise SandboxError("A file reader could not start or isolate itself")
        run(send)
        try:
            process.wait(self._timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise files.UnreadableFile("timed_out") from None
        receiver.join(1.0)
        if too_much.is_set() or receiver.is_alive():
            raise files.UnreadableFile("corrupt")
        return bytes(output[len(READY):])

    def close(self) -> None:
        """Stop every worker. Safe to call twice."""
        with self._lock:
            self._closed = True
            idle, busy = list(self._idle), list(self._busy)
            self._idle.clear()
            refills = list(self._refills)
        for process in busy:
            process.kill()  # the thread reading from it cleans up
        for process in idle:
            _discard(process)
        for thread in refills:
            thread.join()
        self._spawner.shutdown()


def _discard(process: subprocess.Popen, threads: list[threading.Thread] = ()) -> None:
    """Kill if still running, reap, and close the pipes."""
    if process.poll() is None:
        process.kill()
    process.wait()
    for thread in threads:
        thread.join(1.0)
    if any(thread.is_alive() for thread in threads):
        return  # something the worker started holds a pipe open, and closing it here would block
    for pipe in (process.stdin, process.stdout):
        try:
            pipe.close()
        except (OSError, ValueError):
            pass
