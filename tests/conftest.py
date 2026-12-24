import sys

import pytest

from docclassify.sandbox import WEAK_SANDBOX_VARIABLE


@pytest.fixture
def weak_sandbox(monkeypatch):
    """Windows and macOS cannot isolate workers, so tests have to opt in there."""
    if sys.platform != "linux":
        monkeypatch.setenv(WEAK_SANDBOX_VARIABLE, "1")
