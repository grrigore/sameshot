"""Who gets in, and whose key gets spent - over HTTP, the way a visitor would hit it."""
import pytest

import app as app_module
from conftest import token_of
from sameshot import auth, store

PROXIED = {"X-Forwarded-For": "203.0.113.7"}


def login(client, links, email):
    auth.request_link(email)
    response = client.get("/auth/verify?token=" + token_of(links[-1]), follow_redirects=False)
    assert response.status_code == 303
    client.cookies.clear()   # each test says explicitly whose cookie it sends
    return response.cookies[auth.COOKIE]


def get_as(client, url, cookie=None):
    client.cookies.clear()
    if cookie:
        client.cookies.set(auth.COOKIE, cookie)
    return client.get(url, headers=PROXIED)


def test_local_caller_goes_straight_in(client):
    user = client.get("/api/me").json()["user"]
    assert user["local"] is True
    assert client.get("/api/projects").status_code == 200


@pytest.mark.parametrize("env", [
    {"SAMESHOT_AUTH": "login"},
    {"SAMESHOT_ALLOWED_EMAILS": "ana@example.com"},
])
def test_local_auto_login_can_be_turned_off(client, monkeypatch, env):
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert client.get("/api/me").json()["user"] is None
    assert client.get("/api/projects").status_code == 401


def test_a_proxied_request_is_never_local(client):
    assert client.get("/api/me", headers=PROXIED).json()["user"] is None
    assert client.get("/api/projects", headers=PROXIED).status_code == 401


def test_media_is_served_only_to_its_owner(client, links):
    ana = login(client, links, "ana@example.com")
    bob = login(client, links, "bob@example.com")
    ana_id = auth.user_from_cookie(ana)["id"]
    project = store.create(ana_id, "beach.mp4")
    (store.project_dir(ana_id, project["id"]) / "source.mp4").write_bytes(b"clip")
    url = "/media/{0}/source.mp4".format(project["id"])

    assert get_as(client, url, ana).status_code == 200
    assert get_as(client, url, bob).status_code == 404
    assert get_as(client, url).status_code == 401


def test_media_path_cannot_climb_out(client):
    owner = client.get("/api/me").json()["user"]["id"]
    project = store.create(owner, "beach.mp4")
    url = "/media/{0}/..%2F..%2F..%2Ftest.db".format(project["id"])
    assert client.get(url).status_code == 404


def test_key_store_answers_local_callers_only(client):
    assert client.get("/api/settings/keys", headers=PROXIED).status_code == 403
    assert client.put("/api/settings/keys/OPENROUTER_API_KEY", json={"value": "sk-or-v1-x"},
                      headers=PROXIED).status_code == 403
    assert client.delete("/api/settings/keys/OPENROUTER_API_KEY", headers=PROXIED).status_code == 403


def test_machine_key_is_never_offered_through_a_proxy(client, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-machine")
    monkeypatch.setattr(app_module, "_VIDEO_MODEL_CACHE", [{"id": "google/veo-3.1"}])
    assert "openrouter" in client.get("/api/config").json()["server_keys"]
    assert client.get("/api/config", headers=PROXIED).json()["server_keys"] == []


def test_visitor_key_header_is_used(client, monkeypatch):
    monkeypatch.setattr(app_module, "_VIDEO_MODEL_CACHE", [{"id": "google/veo-3.1"}])
    response = client.get("/api/config", headers=dict(PROXIED, **{"x-openrouter-key": "sk-or-v1-own"}))
    assert response.json()["server_keys"] == ["openrouter"]
