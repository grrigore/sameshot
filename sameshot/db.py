"""Database: users, magic links, sessions.

Postgres in production (the compose file), SQLite locally so `./run.sh` keeps working with
nothing else installed. Project payloads and media stay on disk under data/users/<id>/ -
they are large files, and a few people on one box do not need object storage yet.
"""
import os
from datetime import datetime
from pathlib import Path

from sqlalchemy import Boolean, Column, DateTime, MetaData, String, Table, create_engine, text
from sqlalchemy.engine import Engine

from . import config

ROOT = Path(__file__).resolve().parent.parent
# Everything a run writes - uploads, renders, the SQLite file, the cookie secret - lives here.
DATA_DIR = Path(config.get("SAMESHOT_DATA_DIR") or ROOT / "data")


def _sqlite_file() -> Path:
    """sameshot.db - or vidprompt.db, when an install from before the rename already has one."""
    current, legacy = DATA_DIR / "sameshot.db", DATA_DIR / "vidprompt.db"
    return legacy if legacy.is_file() and not current.is_file() else current


DEFAULT_URL = "sqlite:///{0}".format(_sqlite_file())

metadata = MetaData()

users = Table(
    "users", metadata,
    Column("id", String(24), primary_key=True),
    Column("email", String(320), unique=True, nullable=False),
    Column("created_at", DateTime, nullable=False),
    Column("last_login_at", DateTime),
    Column("is_admin", Boolean, nullable=False, default=False),
)

magic_links = Table(
    "magic_links", metadata,
    Column("token_hash", String(64), primary_key=True),
    Column("email", String(320), nullable=False),
    Column("created_at", DateTime, nullable=False),
    Column("expires_at", DateTime, nullable=False),
    Column("used_at", DateTime),
)

sessions = Table(
    "sessions", metadata,
    Column("id", String(48), primary_key=True),
    Column("user_id", String(24), nullable=False),
    Column("created_at", DateTime, nullable=False),
    Column("expires_at", DateTime, nullable=False),
    Column("revoked_at", DateTime),
)

_engine = None


def url() -> str:
    return os.environ.get("DATABASE_URL", "").strip() or DEFAULT_URL


def engine() -> Engine:
    global _engine
    if _engine is None:
        target = url()
        if target.startswith("sqlite"):
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            _engine = create_engine(target, future=True, connect_args={"check_same_thread": False})
        else:
            _engine = create_engine(target, future=True, pool_pre_ping=True)
        metadata.create_all(_engine)
    return _engine


def now() -> datetime:
    return datetime.utcnow()


def ping() -> bool:
    with engine().connect() as conn:
        conn.execute(text("SELECT 1"))
    return True
