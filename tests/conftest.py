import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))  # tests import fake_backend directly

from fake_backend import FakeBackend


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for key in list(os.environ):
        if key.startswith("MEMDECK_"):
            monkeypatch.delenv(key, raising=False)


@pytest.fixture
def fake():
    return FakeBackend()
