"""Every test runs against a throwaway data folder and SQLite file - never data/, never a key.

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
os.environ["DATABASE_URL"] = "sqlite:///{0}".format(TMP / "test.db")
os.environ["SAMESHOT_SECRET"] = "test-secret"
for name in ("OPENROUTER_API_KEY", "GOOGLE_API_KEY", "RESEND_API_KEY", "MAIL_FROM",
             "SAMESHOT_ALLOWED_EMAILS", "SAMESHOT_AUTH", "SAMESHOT_SERVER_KEY", "APP_URL"):
    os.environ[name] = ""

from sameshot import db, store  # noqa: E402

store.DATA_DIR = TMP / "data"

import app as app_module  # noqa: E402


@pytest.fixture(autouse=True)
def clean_state():
    """Empty tables and an empty data folder for every test."""
    with db.engine().begin() as conn:
        for table in (db.sessions, db.magic_links, db.users):
            conn.execute(table.delete())
    shutil.rmtree(store.DATA_DIR, ignore_errors=True)
    store.DATA_DIR.mkdir(parents=True)
    yield


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    return TestClient(app_module.app)


@pytest.fixture
def links(monkeypatch):
    """Capture login links instead of printing or emailing them."""
    from sameshot import auth
    sent = []

    def deliver(email, link):
        sent.append(link)
        return "console"

    monkeypatch.setattr(auth, "_deliver", deliver)
    return sent


def token_of(link: str) -> str:
    return link.split("token=", 1)[1]
