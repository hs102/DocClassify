import io
import json
import logging
import os
import socket
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from PIL import Image

from docclassify import files, sandbox
from docclassify.sandbox import Sandbox, SandboxError

pytestmark = pytest.mark.usefixtures("weak_sandbox")
SAMPLES = Path(__file__).parent.parent / "samples"
linux_only = pytest.mark.skipif(sys.platform != "linux", reason="needs Linux namespaces")


def unready(code):
    return (sys.executable, "-c", code)


def script(code):
    """A stand-in worker that reports ready, then runs the code."""
    return unready("import sys; sys.stdout.write('R'); sys.stdout.flush()\n" + code)


def replying(output: str):
    return script(f"import sys; sys.stdin.buffer.read(); sys.stdout.write({output!r})")


def alive(pid):
    if os.name == "nt":
        import ctypes
        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x1000, False, pid)  # query only
        if not handle:
            return False
        code = ctypes.c_ulong()
        kernel.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel.CloseHandle(handle)
        return code.value == 259  # still running
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def wait_until(condition, seconds=10):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "timed out waiting"
        time.sleep(0.05)


@pytest.fixture
def make():
    made = []

    def build(**options):
        made.append(Sandbox(**options))
        return made[-1]

    yield build
    for box in made:
        box.close()


def code_of(box, data=b"x"):
    with pytest.raises(files.UnreadableFile) as error:
        box.read(data)
    return error.value.code


def test_real_worker_reads_like_the_direct_call(make):
    box = make()
    for name in ("slip_a.pdf", "slip_b.jpg", "power.pdf"):
        data = (SAMPLES / name).read_bytes()
        assert box.read(data) == files.read_bytes(data)
    assert code_of(box, b"PK\x03\x04") == "unsupported"
    assert code_of(box, b"%PDF-1.4 nonsense") == "corrupt"
    assert code_of(box, bytes(files.MAX_BYTES + 1)) == "too_large"


def test_timeout_kills_the_worker(make, tmp_path):
    box = make(workers=1, timeout=3, command=script(
        f"import os,time; open(os.path.join({str(tmp_path)!r}, str(os.getpid())), 'w').close(); time.sleep(60)"))
    started = time.monotonic()
    assert code_of(box) == "timed_out"
    assert time.monotonic() - started < 8
    # The replacement starts alongside, so either may report first: exactly one must be left.
    pids = lambda: [int(path.name) for path in tmp_path.iterdir()]
    wait_until(lambda: len(pids()) == 2 and sum(alive(pid) for pid in pids()) == 1)


@pytest.mark.parametrize("command", [
    script("import sys; sys.stdin.buffer.read(); sys.exit(3)"),
    script("import os; os._exit(1)"),  # dies without even reading
])
def test_crash(make, command):
    assert code_of(make(command=command), bytes(1_000_000)) == "corrupt"


@pytest.mark.parametrize("output", [
    "", "not json", "[1]", "{}", '{"text": 1}', '{"text": "a", "extra": 1}', '{"images": []}',
    '{"images": "abc"}', '{"images": ["!!!"]}', '{"images": ["AAAA"]}', '{"error": "made_up"}',
    '{"error": []}', '{"images": ["/9j/", "/9j/", "/9j/", "/9j/"]}', "[" * 100_000,
])
def test_bad_output(make, output):
    command = replying(output) if len(output) < 1000 else script("import sys; sys.stdout.write('[' * 100000)")
    assert code_of(make(workers=1, command=command)) == "corrupt"


def test_output_is_capped(make):
    box = make(command=script("import sys\nwhile True: sys.stdout.write('a' * 65536)"), max_output=100_000)
    assert code_of(box) == "corrupt"


def test_worker_that_cannot_isolate_is_a_server_fault(make):
    for code in ("import sys; sys.exit(70)", "import sys; sys.exit(1)", "print('not ready')"):
        with pytest.raises(SandboxError):
            make(command=unready(code)).read(b"x")
        with pytest.raises(SandboxError):
            make(command=unready(code)).check()


def test_startup_check(make):
    make().check()
    with pytest.raises(SandboxError):
        make(command=replying("nonsense")).check()


def test_slow_start_is_not_blamed_on_the_file(make):
    slow = "import sys,time; time.sleep(1.5); sys.stdout.write('R'); sys.stdout.flush(); sys.stdin.buffer.read(); "
    box = make(timeout=1, command=unready(slow + "sys.stdout.write('{\"text\": \"ok\"}')"))
    assert box.read(b"x").text == "ok"
    with pytest.raises(SandboxError):
        make(start_timeout=0.2, command=unready("import time; time.sleep(30)")).read(b"x")


def test_a_child_holding_the_pipe_cannot_hold_up_the_server(make):
    box = make(workers=1, timeout=2, command=script(
        "import subprocess,sys,time\n"
        "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(12)'], stdout=sys.stdout)\n"
        "time.sleep(60)"))
    started = time.monotonic()
    assert code_of(box) == "timed_out"
    assert time.monotonic() - started < 9


def test_workers_get_no_secrets(make, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-secret")
    monkeypatch.setenv("SOME_OTHER_TOKEN", "secret-too")
    box = make(command=script("import sys,os,json; sys.stdin.buffer.read(); "
                              "print(json.dumps({'text': json.dumps(dict(os.environ))}))"))
    seen = json.loads(box.read(b"x").text)
    assert "OPENROUTER_API_KEY" not in seen and "SOME_OTHER_TOKEN" not in seen
    assert not any("secret" in value for value in seen.values())


def test_weak_sandbox_needs_permission(monkeypatch, caplog):
    monkeypatch.setattr(sandbox.sys, "platform", "win32")
    monkeypatch.delenv(sandbox.WEAK_SANDBOX_VARIABLE, raising=False)
    with pytest.raises(SandboxError, match=sandbox.WEAK_SANDBOX_VARIABLE):
        Sandbox()
    monkeypatch.setenv(sandbox.WEAK_SANDBOX_VARIABLE, "1")
    with caplog.at_level(logging.WARNING):
        Sandbox(workers=0).close()
    assert len([r for r in caplog.records if "Weak sandbox" in r.message]) == 1


def test_concurrent_reads(make):
    box = make()
    data = [(SAMPLES / name).read_bytes() for name in ("slip_a.pdf", "slip_b.jpg")]
    with ThreadPoolExecutor(6) as pool:
        routes = [d.route for d in pool.map(box.read, data * 8)]
    assert routes == ["text", "image"] * 8
    wait_until(lambda: len(box._idle) == 2 and not box._busy)


def test_survives_a_dead_idle_worker(make):
    box = make()
    for process in box._idle:
        process.kill()
        process.wait()
    assert box.read((SAMPLES / "slip_a.pdf").read_bytes()).route == "text"


def test_close_leaves_no_processes(make, tmp_path):
    # One file per worker: appends to a shared file can overwrite each other on Windows.
    box = make(workers=2, command=script(
        f"import os,time; open(os.path.join({str(tmp_path)!r}, str(os.getpid())), 'w').close(); time.sleep(60)"))
    errors = []

    def read():
        try:
            box.read(b"x")
        except SandboxError as error:
            errors.append(error)

    thread = threading.Thread(target=read)
    thread.start()
    pids = lambda: [int(path.name) for path in tmp_path.iterdir()]
    wait_until(lambda: len(pids()) == 3 and len(box._idle) == 2)
    processes = list(box._idle) + list(box._busy)
    box.close()
    box.close()
    thread.join(10)
    assert not thread.is_alive() and errors
    assert all(p.poll() is not None for p in processes)
    wait_until(lambda: not any(alive(pid) for pid in pids()))
    with pytest.raises(SandboxError):
        box.read(b"x")


@linux_only
def test_worker_cannot_reach_the_network_or_read_files(make, tmp_path):
    secret = tmp_path / "secret"
    secret.write_text("key")
    with socket.create_server(("127.0.0.1", 0)) as listener:
        port = listener.getsockname()[1]
        socket.create_connection(("127.0.0.1", port), timeout=2).close()  # reachable from outside
        code = f"""
import json, socket, sys
from docclassify import worker
worker._warm_up()
worker._isolate()
sys.stdin.buffer.read()
found = []
try:
    socket.create_connection(("127.0.0.1", {port}), timeout=2)
    found.append("network")
except OSError:
    pass
try:
    open({str(secret)!r}).read()
    found.append("file")
except OSError:
    pass
print(json.dumps({{"text": "reached: " + ",".join(found)}}))
"""
        assert make(command=script(code)).read(b"x").text == "reached: "


@linux_only
def test_isolation_failure_fails_closed(make):
    box = make(command=unready("from docclassify import worker; worker.CLONE_NEWNET = 1; worker.main()"))
    with pytest.raises(SandboxError):
        box.read((SAMPLES / "slip_a.pdf").read_bytes())
