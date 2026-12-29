"""Every test runs against a throwaway data folder - never data/, never a key.

The environment is set before `app` is imported: the app reads it at import time, and the
`.env` loader only fills variables that are not already present, so the developer's real keys
in `.env` never reach a test.
"""
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="sameshot-tests-"))
for name in ("OPENROUTER_API_KEY", "GOOGLE_API_KEY", "SAMESHOT_SERVER_KEY"):
    os.environ[name] = ""

from sameshot import store  # noqa: E402

store.DATA_DIR = TMP / "data"

import app as app_module  # noqa: E402


@pytest.fixture(autouse=True)
def clean_state():
    """An empty data folder for every test."""
    shutil.rmtree(store.DATA_DIR, ignore_errors=True)
    store.DATA_DIR.mkdir(parents=True)
    yield


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    return TestClient(app_module.app)
