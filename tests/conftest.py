import os

import pytest


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for key in list(os.environ):
        if key.startswith("MEMDECK_"):
            monkeypatch.delenv(key, raising=False)
