"""Photo projects end to end over HTTP: upload, read, edit, batch, animate - models stubbed.

The images and the clip are generated with ffmpeg, so the diff numbers are real: a white
box on a brown photo is a known share of the frame.
"""
import base64
import json
import subprocess
import time

import pytest

import app as app_module
from sameshot import framediff, generate, jobs, openrouter, stills, store
from sameshot.frames import ffmpeg_bin

KEY = {"x-openrouter-key": "sk-or-v1-test"}


def ffmpeg(*args):
    subprocess.run([ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture
def photos(tmp_path):
    brown = tmp_path / "beach.png"
    boxed = tmp_path / "boxed.png"
    clip = tmp_path / "anim.mp4"
    ffmpeg("-f", "lavfi", "-i", "color=c=0x884422:s=320x240", "-frames:v", "1", str(brown))
    # 80x80 of 320x240 is 8.3% of the frame.
    ffmpeg("-f", "lavfi", "-i", "color=c=0x884422:s=320x240",
           "-vf", "drawbox=x=100:y=80:w=80:h=80:color=white:t=fill", "-frames:v", "1", str(boxed))
    ffmpeg("-f", "lavfi", "-i", "color=c=0x884422:s=320x240:d=2", "-pix_fmt", "yuv420p", str(clip))
    # 200x160 of 320x240 is 41.7% of the frame: what a re-composed shot looks like to the diff.
    recomposed = tmp_path / "recomposed.png"
    ffmpeg("-f", "lavfi", "-i", "color=c=0x884422:s=320x240",
           "-vf", "drawbox=x=60:y=40:w=200:h=160:color=white:t=fill", "-frames:v", "1", str(recomposed))
    return {"brown": brown, "boxed": boxed, "clip": clip, "recomposed": recomposed}


SPEC = {"summary": "a brown wall", "subjects": [{"id": "wall", "what": "wall", "appearance": "brown"}],
        "lighting": "flat", "style": "photo", "camera": "medium shot", "text": ""}


class FakeModel:
    """Reads a photo into SPEC, and writes an edit that names the change it was given."""
    label = "fake"

    def chat(self, messages, **kwargs):
        if messages[0]["content"] == stills.READ_SYSTEM:
            return {"content": json.dumps(SPEC)}
        user = messages[-1]["content"]
        change = user.split("Requested edit: ", 1)[1].split("\n", 1)[0]
        if "explode" in change:
            raise RuntimeError("model refused")
        edited = "" if change == stills.NO_CHANGE else change
        # The rewriter's word for how much should change, keyed on the change for the tests.
        scope = "detail" if "collar" in change else "camera" if "zoom" in change else "subject" if "dog" in change else ""
        return {"content": json.dumps({
            "scope": scope,
            "prompt": "Subject: a brown wall. " + edited,
            "image_edit_instruction": edited,
            "video_prompt": "Subject: a brown wall.\n[00:00-00:08] Static medium shot. The wall. SFX: silence.\nStyle: photo.",
            "negative_prompt": "text",
            "changed": [edited] if edited else [], "preserved": ["framing"],
        })}


@pytest.fixture
def stubbed(monkeypatch, photos):
    monkeypatch.setattr(app_module.llm, "pick", lambda *a, **k: FakeModel())
    edited_uri = "data:image/png;base64," + base64.b64encode(photos["boxed"].read_bytes()).decode()
    edits = []

    def edit_image_billed(key, model, instruction, uris):
        edits.append(instruction)
        return {"uri": edited_uri, "cost": 0.13}

    monkeypatch.setattr(openrouter, "edit_image_billed", edit_image_billed)
    return edits


def wait(job):
    for _ in range(300):
        fresh = jobs.get(job["id"])
        if fresh["status"] in ("done", "error"):
            assert fresh["status"] == "done", fresh["error"]
            return fresh["result"]
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def post(client, url, body):
    response = client.post(url, json=body, headers=KEY)
    assert response.status_code == 200, response.text
    return response.json()


def upload(client, path, name="beach.png"):
    with path.open("rb") as handle:
        response = client.post("/api/projects", files={"file": (name, handle, "image/png")})
    assert response.status_code == 200, response.text
    return response.json()


def read_photo(client, photos):
    project = upload(client, photos["brown"])
    wait(post(client, "/api/projects/{0}/analyze".format(project["id"]), {}))
    return project["id"]


def owner(client):
    return client.get("/api/me").json()["user"]["id"]


def test_photo_upload(client, photos):
    project = upload(client, photos["brown"])
    assert project["kind"] == "image"
    assert (project["width"], project["height"]) == (320, 240)
    assert project["frames"] == [] and project["poster"]


def test_unsupported_photo_format_is_refused(client, photos):
    with photos["brown"].open("rb") as handle:
        response = client.post("/api/projects", files={"file": ("x.gif", handle, "image/gif")})
    assert response.status_code == 400


def test_read_and_edit_a_photo(client, photos, stubbed):
    project_id = read_photo(client, photos)
    project = store.load(owner(client), project_id)
    base = store.find_variant(project, "base")
    assert project["analysis"]["summary"] == "a brown wall"
    assert base["image_edit_instruction"] == "" and base["video_prompt"]

    result = wait(post(client, "/api/projects/{0}/edit".format(project_id), {"change": "add a white box"}))
    variant = store.find_variant(store.load(owner(client), project_id), result["variant_id"])
    assert variant["image_edit_instruction"] == "add a white box"


def test_photo_edit_gets_cost_and_fidelity(client, photos, stubbed):
    project_id = read_photo(client, photos)
    variant_id = wait(post(client, "/api/projects/{0}/edit".format(project_id), {"change": "add a white box"}))["variant_id"]
    render = wait(post(client, "/api/projects/{0}/render".format(project_id),
                       {"variant_id": variant_id, "mode": "image"}))["render"]
    assert render["kind"] == "image" and render["cost"] == 0.13
    assert render["seconds"] >= 0
    assert 88 <= render["fidelity"]["kept"] <= 96       # the box is 8.3% of the frame
    stored = generate_render(client, project_id, render["id"])
    assert stored["fidelity"] == render["fidelity"]


def generate_render(client, project_id, render_id):
    return app_module.generate.find_render(store.load(owner(client), project_id), render_id)


@pytest.mark.parametrize("variant, mode", [("base", "image"), ("base", "text"), ("base", "frame_locked")])
def test_photo_refuses_modes_that_make_no_sense(client, photos, stubbed, variant, mode):
    project_id = read_photo(client, photos)
    response = client.post("/api/projects/{0}/render".format(project_id),
                           json={"variant_id": variant, "mode": mode}, headers=KEY)
    assert response.status_code == 400


def test_batch_makes_one_edit_per_change_and_survives_a_failure(client, photos, stubbed):
    project_id = read_photo(client, photos)
    result = wait(post(client, "/api/projects/{0}/batch".format(project_id),
                       {"changes": ["at night", "in snow", "At Night", "explode", " "]}))
    assert [r["change"] for r in result["results"]] == ["at night", "in snow"]
    assert [f["change"] for f in result["failures"]] == ["explode"]
    assert result["cost"] == pytest.approx(0.26)
    project = store.load(owner(client), project_id)
    renders = [r for v in project["variants"] for r in v.get("renders", [])]
    assert len(renders) == 2 and all(r.get("fidelity") for r in renders)


def test_batch_limits(client, photos, stubbed):
    project_id = read_photo(client, photos)
    too_many = ["change {0}".format(i) for i in range(app_module.MAX_BATCH + 1)]
    for changes in ([], ["  "], too_many):
        response = client.post("/api/projects/{0}/batch".format(project_id), json={"changes": changes}, headers=KEY)
        assert response.status_code == 400


def test_batch_is_for_photos_only(client):
    project = store.create(owner(client), "clip.mp4")
    project.update({"kind": "video", "analysis": SPEC})
    store.save(project)
    response = client.post("/api/projects/{0}/batch".format(project["id"]), json={"changes": ["x"]}, headers=KEY)
    assert response.status_code == 400


def test_animate_an_edited_photo(client, photos, stubbed, monkeypatch):
    project_id = read_photo(client, photos)
    variant_id = wait(post(client, "/api/projects/{0}/edit".format(project_id), {"change": "add a white box"}))["variant_id"]
    edit = wait(post(client, "/api/projects/{0}/render".format(project_id),
                     {"variant_id": variant_id, "mode": "image"}))["render"]

    sent = {}
    monkeypatch.setattr(openrouter, "create_video", lambda key, **kw: sent.update(kw) or {"id": "vid_1"})
    monkeypatch.setattr(openrouter, "wait_for_video",
                        lambda key, job_id, on_status=None: {"unsigned_urls": ["https://x/v.mp4"], "usage": {"cost": 1.6}})
    monkeypatch.setattr(openrouter, "download_video",
                        lambda key, url, dest: dest.write_bytes(photos["clip"].read_bytes()) or dest)
    render = wait(post(client, "/api/projects/{0}/render".format(project_id),
                       {"variant_id": variant_id, "mode": "animate", "from_render": edit["id"], "duration": 4}))["render"]

    assert render["kind"] == "video" and render["mode"] == "animate" and render["cost"] == 1.6
    assert render["first_frame"] == edit["url"]
    assert sent["prompt"].startswith("Subject: a brown wall.\n[00:00-00:08]")   # the video prompt, not the photo one
    assert sent["first_frame"].startswith("data:image/png;base64,")
    assert render["fidelity"]["samples"] == 8


def test_diff_endpoint_uses_one_sample_for_a_photo_edit(client, photos, stubbed):
    project_id = read_photo(client, photos)
    variant_id = wait(post(client, "/api/projects/{0}/edit".format(project_id), {"change": "add a white box"}))["variant_id"]
    render = wait(post(client, "/api/projects/{0}/render".format(project_id),
                       {"variant_id": variant_id, "mode": "image"}))["render"]
    cached = client.get("/api/projects/{0}/framediff/{1}?count=16".format(project_id, render["id"])).json()
    assert cached["count"] == 1 and len(cached["rows"]) == 1
    assert cached["summary"]["kept"] == render["fidelity"]["kept"]


@pytest.mark.parametrize("suffix", [".jpg", ".png", ".webp"])
def test_diff_and_thumbnail_work_for_every_photo_format(tmp_path, photos, suffix):
    """With `-ss 0`, ffmpeg writes no frame from a real-sized JPEG and still exits 0.

    A tiny flat test image does not trigger it, so this uses a busy 1280x720 frame - the
    size of an actual photo. (How much of the frame changed is checked on flat images in
    test_photo_edit_gets_cost_and_fidelity; on a busy pattern a white box only registers
    where it lands on dark pixels.)
    """
    from sameshot import framediff
    from sameshot.frames import make_poster
    source = tmp_path / ("source" + suffix)
    edited = tmp_path / ("edited" + suffix)
    ffmpeg("-f", "lavfi", "-i", "testsrc2=s=1280x720", "-frames:v", "1", "-q:v", "2", str(source))
    ffmpeg("-i", str(source), "-vf", "drawbox=x=400:y=200:w=320:h=240:color=white:t=fill",
           "-frames:v", "1", "-q:v", "2", str(edited))
    rows = framediff.build(source, edited, tmp_path / "diff", 0, 0, count=1, source_is_still=True, render_is_still=True)
    assert len(rows) == 1 and framediff.summarize(rows)["kept"] < 100
    assert make_poster(source, tmp_path / "poster.jpg", still=True) is not None


def test_a_failed_comparison_is_not_a_perfect_score(tmp_path):
    from sameshot import framediff
    missing = tmp_path / "missing.jpg"
    assert framediff.build(missing, missing, tmp_path / "diff", 0, 0, count=1, source_is_still=True, render_is_still=True) == []
    with pytest.raises(ValueError):
        framediff.summarize([])


def test_a_colour_change_at_equal_brightness_is_seen(tmp_path):
    """Blue on brown at almost the same luma: invisible to a luma diff, obvious to a person."""
    from sameshot import framediff
    source, edited = tmp_path / "a.png", tmp_path / "b.png"
    ffmpeg("-f", "lavfi", "-i", "color=c=0x884422:s=320x240", "-frames:v", "1", str(source))
    ffmpeg("-f", "lavfi", "-i", "color=c=0x884422:s=320x240",
           "-vf", "drawbox=x=100:y=80:w=80:h=80:color=0x2255ee:t=fill", "-frames:v", "1", str(edited))
    rows = framediff.build(source, edited, tmp_path / "diff", 0, 0, count=1, source_is_still=True, render_is_still=True)
    assert 88 <= framediff.summarize(rows)["kept"] <= 96


def test_a_small_edit_still_registers_on_a_photo(tmp_path):
    """A recoloured collar is a fraction of a percent of the frame. The coarse clip mask
    erased it and reported kept 100%; the photo mask has to see it."""
    from sameshot import framediff
    source, edited = tmp_path / "a.png", tmp_path / "b.png"
    ffmpeg("-f", "lavfi", "-i", "color=c=0x884422:s=480x270", "-frames:v", "1", str(source))
    ffmpeg("-f", "lavfi", "-i", "color=c=0x884422:s=480x270",
           "-vf", "drawbox=x=200:y=120:w=30:h=12:color=0x2255ee:t=fill", "-frames:v", "1", str(edited))
    still = framediff.summarize(framediff.build(source, edited, tmp_path / "s", 0, 0, count=1,
                                                source_is_still=True, render_is_still=True))
    clip = framediff.summarize(framediff.build(source, edited, tmp_path / "c", 0, 0, count=1,
                                               source_is_still=True))
    assert 99.0 < still["kept"] < 100.0          # 30x12 of 480x270 is 0.28%
    assert still["area"] > 2 * clip["area"]      # the clip mask erodes most of it away


def test_every_photo_edit_is_sent_inside_the_fixed_frame(client, photos, stubbed):
    project_id = read_photo(client, photos)
    variant_id = wait(post(client, "/api/projects/{0}/edit".format(project_id), {"change": "add a white box"}))["variant_id"]
    render = wait(post(client, "/api/projects/{0}/render".format(project_id),
                       {"variant_id": variant_id, "mode": "image"}))["render"]
    assert stubbed == [generate.PHOTO_FRAME + "add a white box"]
    assert "same size and in the same position" in stubbed[0]
    assert render["prompt"] == stubbed[0]          # what is shown is what was sent


def test_an_edit_about_the_camera_is_sent_as_written(client, photos, stubbed):
    project_id = read_photo(client, photos)
    wait(post(client, "/api/projects/{0}/batch".format(project_id), {"changes": ["zoom out a little"]}))
    assert stubbed == ["zoom out a little"]


def recompose(monkeypatch, photos):
    """The image model answers with a shot where 41.7% of the frame is different."""
    uri = "data:image/png;base64," + base64.b64encode(photos["recomposed"].read_bytes()).decode()
    monkeypatch.setattr(openrouter, "edit_image_billed", lambda *a: {"uri": uri, "cost": 0.13})


def test_a_detail_that_changes_half_the_frame_is_flagged(client, photos, stubbed, monkeypatch):
    project_id = read_photo(client, photos)
    recompose(monkeypatch, photos)
    result = wait(post(client, "/api/projects/{0}/batch".format(project_id), {"changes": ["make the collar blue"]}))
    fidelity = result["results"][0]["fidelity"]
    assert fidelity["scope"] == "detail" and fidelity["moved"] is True and fidelity["kept"] < 70
    stored = generate_render(client, project_id, result["results"][0]["render_id"])
    assert stored["fidelity"]["moved"] is True


def test_a_whole_subject_may_change_that_much(client, photos, stubbed, monkeypatch):
    project_id = read_photo(client, photos)
    recompose(monkeypatch, photos)
    result = wait(post(client, "/api/projects/{0}/batch".format(project_id), {"changes": ["make the dog black"]}))
    fidelity = result["results"][0]["fidelity"]
    assert fidelity["scope"] == "subject" and fidelity["moved"] is False


@pytest.mark.parametrize("scope, kept, still, moved", [
    ("detail", 99.5, True, False),      # the collar
    ("detail", 95.7, True, False),      # the label
    ("detail", 78.2, True, True),       # the ball, first try: the dog was shrunk and moved
    ("detail", 61.2, True, True),       # the ball, second try
    ("subject", 61.2, True, False),
    ("scene", 1.3, True, False),        # at night
    ("", 10.0, True, False),            # the rewriter did not say: no verdict
    ("detail", 40.0, False, False),     # a clip is generated anew, frame by frame
])
def test_the_frame_moved_only_when_a_detail_changed_a_lot(scope, kept, still, moved):
    assert framediff.moved(scope, kept, still) is moved
