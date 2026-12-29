"""Who gets an answer, and which key gets spent - over HTTP."""
import pytest

import app as app_module
from sameshot import store

PROXIED = {"X-Forwarded-For": "203.0.113.7"}


def test_it_opens_with_no_login(client):
    assert client.get("/").status_code == 200
    assert client.get("/api/projects").json() == []


@pytest.mark.parametrize("method, url", [
    ("GET", "/"), ("GET", "/static/app.js"), ("GET", "/api/config"), ("GET", "/api/projects"),
    ("GET", "/media/any/source.mp4"), ("GET", "/api/settings/keys"),
    ("PUT", "/api/settings/keys/OPENROUTER_API_KEY"), ("DELETE", "/api/projects/any"),
    ("POST", "/api/projects/from-prompt"),
])
@pytest.mark.parametrize("headers", [PROXIED, {"host": "sameshot.example.com"}])
def test_nobody_else_gets_anything(client, method, url, headers):
    """There is no login, so a caller from anywhere but this machine is refused outright."""
    assert client.request(method, url, headers=headers).status_code == 403


def test_a_caller_from_another_address_is_refused():
    from fastapi.testclient import TestClient
    neighbour = TestClient(app_module.app, client=("192.168.1.20", 50000))
    assert neighbour.get("/api/projects", headers={"host": "localhost:8000"}).status_code == 403


def test_media_path_cannot_climb_out(client):
    project = store.create(store.owner(), "beach.mp4")
    (store.DATA_DIR / "secret.txt").write_text("secret")
    assert client.get("/media/{0}/project.json".format(project["id"])).status_code == 200
    assert client.get("/media/{0}/..%2F..%2F..%2Fsecret.txt".format(project["id"])).status_code == 404


def test_the_machine_key_is_used_and_can_be_turned_off(client, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-machine")
    monkeypatch.setattr(app_module, "_VIDEO_MODEL_CACHE", [{"id": "google/veo-3.1"}])
    assert "openrouter" in client.get("/api/config").json()["server_keys"]
    monkeypatch.setenv("SAMESHOT_SERVER_KEY", "never")
    assert client.get("/api/config").json()["server_keys"] == []
    own = client.get("/api/config", headers={"x-openrouter-key": "sk-or-v1-own"})
    assert own.json()["server_keys"] == ["openrouter"]
