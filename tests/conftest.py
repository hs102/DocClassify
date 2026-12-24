import sys

import pytest

from docclassify import auth
from docclassify.sandbox import WEAK_SANDBOX_VARIABLE


@pytest.fixture
def weak_sandbox(monkeypatch):
    """Windows and macOS cannot isolate workers, so tests have to opt in there."""
    if sys.platform != "linux":
        monkeypatch.setenv(WEAK_SANDBOX_VARIABLE, "1")


@pytest.fixture
def quick_passwords(monkeypatch):
    """Cheap scrypt parameters, so tests that create many accounts stay fast."""
    monkeypatch.setitem(auth.SCRYPT, "n", 2**10)
    monkeypatch.setattr(auth, "_NOBODY", auth._NOBODY.replace(f"${2**15}$", f"${2**10}$"))


@pytest.fixture
def console(tmp_path, quick_passwords):
    from console_world import ConsoleWorld  # imports the app, so only when needed
    world = ConsoleWorld(tmp_path / "console.db")
    yield world
    world.store.close()
