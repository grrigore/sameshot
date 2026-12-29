"""Login without passwords.

A visitor types their email, gets a one-time link, and the link sets a signed session
cookie. There is nothing to leak: no password table, links expire in 15 minutes and burn
on first use, and the cookie only carries a session id that the database can revoke.

Who may log in is an allow-list in the environment (SAMESHOT_ALLOWED_EMAILS) - the way
to "send it to a few people". Leave it empty to let anyone in.

On your own machine there is no link at all: a caller on the same machine is the single
owner of the install (see `local_user`). Servers set SAMESHOT_AUTH=login to turn that off.

Delivery: Resend's HTTP API when RESEND_API_KEY is set; otherwise the link is printed to
the server log, which is exactly what you want on a laptop.
"""
import hashlib
import logging
import os
import re
import secrets
from datetime import timedelta
from typing import Any, Dict, Optional

import requests
from itsdangerous import BadSignature, URLSafeSerializer
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from . import config, db

log = logging.getLogger("sameshot.auth")

LINK_TTL = timedelta(minutes=15)
SESSION_TTL = timedelta(days=30)
COOKIE = "sameshot_session"
# Each dot can only match in one place, so a long bad address fails at once instead of being
# retried at every dot.
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+$")
EMAIL_MAX = 254     # the longest address mail can be delivered to


class AuthError(Exception):
    pass


# ------------------------------------------------------------------ config

def app_url() -> str:
    return os.environ.get("APP_URL", "http://localhost:8000").rstrip("/")


def secret() -> str:
    value = config.get("SAMESHOT_SECRET")
    if value:
        return value
    # A laptop without a configured secret still gets a working, if non-persistent, login.
    path = db.DATA_DIR / ".secret"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.is_file():
        path.write_text(secrets.token_urlsafe(48), encoding="utf-8")
    return path.read_text(encoding="utf-8").strip()


def allowed_emails() -> Optional[set]:
    raw = config.get("SAMESHOT_ALLOWED_EMAILS")
    if not raw:
        return None
    return {item.strip().lower() for item in raw.split(",") if item.strip()}


def _serializer() -> URLSafeSerializer:
    return URLSafeSerializer(secret(), salt="session")


# --------------------------------------------------------- local single user

LOCAL_USER_ID = "u_local"
LOCAL_EMAIL = "local@localhost"


def local_login_enabled() -> bool:
    """Whether a caller on this machine may skip the login link.

    `SAMESHOT_AUTH=auto` (the default) allows it, so `./run.sh` opens straight into the app.
    `login` never does - the Compose file sets it, because a server has no local owner. An
    allow-list also turns it off: naming who may log in means more than one person does.
    """
    if config.get("SAMESHOT_AUTH", "auto").lower() != "auto":
        return False
    return allowed_emails() is None


def local_user() -> Optional[Dict[str, Any]]:
    """The owner of a single-person install, created on first use.

    An install that already has exactly one account (someone who logged in by link before
    this mode existed) keeps it, so their clips stay theirs. With two or more accounts the
    install is shared, there is no single owner, and everyone logs in by link.
    """
    with db.engine().begin() as conn:
        rows = conn.execute(select(db.users.c.id, db.users.c.email, db.users.c.is_admin).limit(2)).all()
        if len(rows) > 1:
            return None
        if rows:
            row = rows[0]
            return {"id": row.id, "email": row.email, "is_admin": bool(row.is_admin), "local": True}
        try:
            conn.execute(db.users.insert().values(
                id=LOCAL_USER_ID, email=LOCAL_EMAIL, created_at=db.now(), last_login_at=db.now(),
                is_admin=True,
            ))
        except IntegrityError:
            pass  # a concurrent first request created it; it is the same row
    return {"id": LOCAL_USER_ID, "email": LOCAL_EMAIL, "is_admin": True, "local": True}


# ------------------------------------------------------------- magic links

def request_link(email: str) -> Dict[str, Any]:
    """Create a link for `email` and deliver it. Returns how it was delivered."""
    email = email.strip().lower()
    if len(email) > EMAIL_MAX or not EMAIL_RE.match(email):
        raise AuthError("That does not look like an email address.")
    allowed = allowed_emails()
    if allowed is not None and email not in allowed:
        # Same answer as success, so the form cannot be used to probe who is on the list.
        log.info("login requested for %s - not on the allow-list, no link sent", email)
        return {"delivered": "none"}

    token = secrets.token_urlsafe(32)
    with db.engine().begin() as conn:
        conn.execute(db.magic_links.insert().values(
            token_hash=_hash(token), email=email,
            created_at=db.now(), expires_at=db.now() + LINK_TTL,
        ))
    link = "{0}/auth/verify?token={1}".format(app_url(), token)
    return {"delivered": _deliver(email, link)}


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _deliver(email: str, link: str) -> str:
    api_key = os.environ.get("RESEND_API_KEY", "").strip()
    sender = os.environ.get("MAIL_FROM", "").strip()
    if not api_key or not sender:
        log.warning("MAGIC LINK for %s (no email provider configured): %s", email, link)
        print("\n  Login link for {0}:\n  {1}\n".format(email, link), flush=True)
        return "console"
    response = requests.post(
        "https://api.resend.com/emails",
        headers={"Authorization": "Bearer " + api_key, "Content-Type": "application/json"},
        json={
            "from": sender,
            "to": [email],
            "subject": "Your SameShot login link",
            "text": "Open this link to log in (it works once, for 15 minutes):\n\n{0}\n".format(link),
        },
        timeout=20,
    )
    if response.status_code >= 400:
        log.error("Resend refused the email (%s): %s", response.status_code, response.text[:200])
        raise AuthError("Could not send the email. Try again in a minute.")
    return "email"


def redeem(token: str) -> Dict[str, Any]:
    """Burn the link, create (or find) the user, open a session. Returns the session id."""
    token_hash = _hash(token or "")
    with db.engine().begin() as conn:
        row = conn.execute(select(db.magic_links).where(db.magic_links.c.token_hash == token_hash)).first()
        if not row or row.used_at is not None or row.expires_at < db.now():
            raise AuthError("This link is no longer valid. Ask for a new one.")
        conn.execute(update(db.magic_links).where(db.magic_links.c.token_hash == token_hash)
                     .values(used_at=db.now()))

        user = conn.execute(select(db.users).where(db.users.c.email == row.email)).first()
        if user is None:
            user_id = "u_" + secrets.token_hex(8)
            conn.execute(db.users.insert().values(
                id=user_id, email=row.email, created_at=db.now(), last_login_at=db.now(),
                is_admin=False,
            ))
        else:
            user_id = user.id
            conn.execute(update(db.users).where(db.users.c.id == user_id).values(last_login_at=db.now()))

        session_id = "s_" + secrets.token_urlsafe(24)
        conn.execute(db.sessions.insert().values(
            id=session_id, user_id=user_id, created_at=db.now(), expires_at=db.now() + SESSION_TTL,
        ))
    return {"session_id": session_id, "user_id": user_id, "email": row.email}


# ---------------------------------------------------------------- sessions

def cookie_value(session_id: str) -> str:
    return _serializer().dumps(session_id)


def user_from_cookie(value: Optional[str]) -> Optional[Dict[str, Any]]:
    if not value:
        return None
    try:
        session_id = _serializer().loads(value)
    except BadSignature:
        return None
    with db.engine().connect() as conn:
        row = conn.execute(
            select(db.sessions.c.user_id, db.sessions.c.expires_at, db.sessions.c.revoked_at,
                   db.users.c.email, db.users.c.is_admin)
            .join(db.users, db.users.c.id == db.sessions.c.user_id)
            .where(db.sessions.c.id == session_id)
        ).first()
    if not row or row.revoked_at is not None or row.expires_at < db.now():
        return None
    return {"id": row.user_id, "email": row.email, "is_admin": bool(row.is_admin)}


def revoke(value: Optional[str]) -> None:
    if not value:
        return
    try:
        session_id = _serializer().loads(value)
    except BadSignature:
        return
    with db.engine().begin() as conn:
        conn.execute(update(db.sessions).where(db.sessions.c.id == session_id).values(revoked_at=db.now()))
