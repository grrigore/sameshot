"""A website the owner visits must not be able to drive the app on their machine."""
import pytest

EVIL = "https://evil.example"


def test_a_domain_pointed_at_this_machine_is_not_local(client):
    """DNS rebinding: the request arrives from loopback, under the attacker's name."""
    assert client.get("/api/projects", headers={"host": "evil.example:8000"}).status_code == 403
    assert client.get("/api/settings/keys", headers={"host": "evil.example:8000"}).status_code == 403


@pytest.mark.parametrize("host", ["localhost:8000", "127.0.0.1:8000", "[::1]:8000", "sameshot.localhost:8000"])
def test_the_ways_the_owner_types_it_still_work(client, host):
    assert client.get("/api/projects", headers={"host": host}).status_code == 200


@pytest.mark.parametrize("origin", [EVIL, "null", "http://localhost:3000"])
def test_another_site_cannot_change_anything(client, origin):
    """A POST with no Content-Type needs no preflight, so the server has to refuse it."""
    response = client.post("/api/projects/from-prompt", content=b'{"prompt": "a dog", "count": 1}',
                           headers={"origin": origin})
    assert response.status_code == 403
    assert client.delete("/api/projects/any", headers={"origin": origin}).status_code == 403


def test_the_app_itself_can_post(client):
    response = client.post("/api/examples/dog-on-the-beach", headers={"origin": "http://testserver"})
    assert response.status_code == 200
