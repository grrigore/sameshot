from datetime import timedelta

import pytest
from sqlalchemy import select, update

from conftest import token_of
from sameshot import auth, db


def test_link_logs_in_once(links):
    auth.request_link("Ana@Example.com")
    session = auth.redeem(token_of(links[0]))
    assert session["email"] == "ana@example.com"
    with pytest.raises(auth.AuthError):
        auth.redeem(token_of(links[0]))


def test_expired_link_is_refused(links):
    auth.request_link("ana@example.com")
    with db.engine().begin() as conn:
        conn.execute(update(db.magic_links).values(expires_at=db.now() - timedelta(minutes=1)))
    with pytest.raises(auth.AuthError):
        auth.redeem(token_of(links[0]))


def test_tokens_are_stored_hashed(links):
    auth.request_link("ana@example.com")
    with db.engine().connect() as conn:
        stored = conn.execute(select(db.magic_links.c.token_hash)).scalar_one()
    assert stored != token_of(links[0])


def test_allow_list_sends_nothing_to_strangers(links, monkeypatch):
    monkeypatch.setenv("SAMESHOT_ALLOWED_EMAILS", "ana@example.com")
    assert auth.request_link("eve@example.com") == {"delivered": "none"}
    assert links == []


def test_rejects_non_email():
    with pytest.raises(auth.AuthError):
        auth.request_link("not-an-email")


def test_cookie_round_trip_and_revoke(links):
    auth.request_link("ana@example.com")
    cookie = auth.cookie_value(auth.redeem(token_of(links[0]))["session_id"])
    assert auth.user_from_cookie(cookie)["email"] == "ana@example.com"
    assert auth.user_from_cookie(cookie + "x") is None
    auth.revoke(cookie)
    assert auth.user_from_cookie(cookie) is None


def test_local_user_is_created_once():
    first = auth.local_user()
    second = auth.local_user()
    assert first["id"] == second["id"] == auth.LOCAL_USER_ID
    assert first["local"] is True


def test_local_user_keeps_an_existing_single_account(links):
    auth.request_link("ana@example.com")
    auth.redeem(token_of(links[0]))
    assert auth.local_user()["email"] == "ana@example.com"


def test_no_local_user_on_a_shared_install(links):
    for email in ("ana@example.com", "bob@example.com"):
        auth.request_link(email)
        auth.redeem(token_of(links[-1]))
    assert auth.local_user() is None


@pytest.mark.parametrize("env, expected", [
    ({}, True),
    ({"SAMESHOT_AUTH": "auto"}, True),
    ({"SAMESHOT_AUTH": "login"}, False),
    ({"SAMESHOT_ALLOWED_EMAILS": "ana@example.com"}, False),
])
def test_local_login_switch(monkeypatch, env, expected):
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert auth.local_login_enabled() is expected
