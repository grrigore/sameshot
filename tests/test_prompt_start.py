"""Start from a prompt: a draft with generated options, one picked as the original."""
import base64
import itertools
import subprocess

import pytest

import app as app_module
from sameshot import openrouter, store
from sameshot.frames import ffmpeg_bin
from tests.test_photos import FakeModel, wait

KEY = {"x-openrouter-key": "sk-or-v1-test"}


@pytest.fixture
def generated(monkeypatch, tmp_path):
    """Every generation returns a small PNG; calls are counted, and one can be made to fail."""
    png = tmp_path / "gen.png"
    subprocess.run([ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                    "-i", "color=c=0x336699:s=320x180", "-frames:v", "1", str(png)], check=True)
    uri = "data:image/png;base64," + base64.b64encode(png.read_bytes()).decode()
    calls = {"n": 0, "fail_on": None, "instructions": [], "images": []}
    counter = itertools.count(1)

    def edit_image_billed(key, model, instruction, uris):
        n = next(counter)
        calls["n"] = n
        calls["instructions"].append(instruction)
        calls["images"].append(len(uris))
        if calls["fail_on"] == n:
            raise RuntimeError("model refused")
        return {"uri": uri, "cost": 0.13}

    monkeypatch.setattr(openrouter, "edit_image_billed", edit_image_billed)
    monkeypatch.setattr(app_module.llm, "pick", lambda *a, **k: FakeModel())
    return calls


def start(client, prompt="a golden retriever on a beach", count=4):
    response = client.post("/api/projects/from-prompt", json={"prompt": prompt, "count": count}, headers=KEY)
    assert response.status_code == 200, response.text
    job = response.json()
    return job["project_id"], wait(job)


def owner(client):
    return client.get("/api/me").json()["user"]["id"]


def test_a_prompt_makes_a_draft_with_options(client, generated):
    project_id, result = start(client)
    project = store.load(owner(client), project_id)
    assert project["draft"] is True and project["kind"] == "image"
    assert len(project["candidates"]) == 4 and result["cost"] == pytest.approx(0.52)
    assert all(images == 0 for images in generated["images"])          # text to image: no input photo
    assert "a golden retriever on a beach" in generated["instructions"][0]
    assert project["poster"] and client.get(project["candidates"][0]["url"]).status_code == 200


def test_a_draft_cannot_be_read_or_edited_until_picked(client, generated):
    project_id, _ = start(client, count=1)
    for path, body in (("analyze", {}), ("edit", {"change": "x"}), ("batch", {"changes": ["x"]}),
                       ("render", {"variant_id": "base", "mode": "image"})):
        response = client.post("/api/projects/{0}/{1}".format(project_id, path), json=body, headers=KEY)
        assert response.status_code == 400, path


def test_picking_turns_the_draft_into_a_photo(client, generated):
    project_id, _ = start(client, count=2)
    candidate = store.load(owner(client), project_id)["candidates"][1]
    project = client.post("/api/projects/{0}/pick".format(project_id), json={"candidate_id": candidate["id"]}).json()
    assert project["draft"] is False and project["picked"] == candidate["id"]
    assert (project["width"], project["height"]) == (320, 180)
    assert client.get(project["source_url"]).status_code == 200
    # From here it is an ordinary photo: it can be read.
    wait(client.post("/api/projects/{0}/analyze".format(project_id), json={}, headers=KEY).json())
    assert store.load(owner(client), project_id)["analysis"]["summary"] == "a brown wall"
    # The original does not change once chosen.
    again = client.post("/api/projects/{0}/pick".format(project_id), json={"candidate_id": candidate["id"]})
    assert again.status_code == 400
    regen = client.post("/api/projects/{0}/regenerate".format(project_id), json={"prompt": "x"}, headers=KEY)
    assert regen.status_code == 400


def test_more_options_for_a_draft(client, generated):
    project_id, _ = start(client, count=1)
    wait(client.post("/api/projects/{0}/regenerate".format(project_id),
                     json={"prompt": "the same dog, at sunset", "count": 2}, headers=KEY).json())
    project = store.load(owner(client), project_id)
    assert len(project["candidates"]) == 3 and project["prompt"] == "the same dog, at sunset"


def test_one_failed_option_does_not_sink_the_rest(client, generated):
    generated["fail_on"] = 2
    project_id, result = start(client, count=3)
    assert result["made"] == 2 and len(result["failures"]) == 1


@pytest.mark.parametrize("body", [{"prompt": "   "}, {"prompt": "x" * 1001}])
def test_prompt_is_validated(client, generated, body):
    assert client.post("/api/projects/from-prompt", json=body, headers=KEY).status_code == 400


def test_option_count_is_capped(client, generated):
    _, result = start(client, count=9)
    assert result["made"] == app_module.MAX_PROMPT_OPTIONS


def test_unknown_option_is_refused(client, generated):
    project_id, _ = start(client, count=1)
    assert client.post("/api/projects/{0}/pick".format(project_id), json={"candidate_id": "c_nope"}).status_code == 404
