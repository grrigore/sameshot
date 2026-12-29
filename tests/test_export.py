"""The gallery export and the CLI around it - local ffmpeg only, nothing billable."""
import json
import subprocess

import pytest

from sameshot import cli, export, store
from sameshot.frames import ffmpeg_bin


def ffmpeg(*args):
    subprocess.run([ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture
def photo_project():
    """A photo with one edit (a white box, 8.3% of the frame) and one clip made from it."""
    project = store.create("u_ana", "beach.jpg")
    folder = store.project_dir("u_ana", project["id"])
    ffmpeg("-f", "lavfi", "-i", "color=c=0x884422:s=320x240", "-frames:v", "1", str(folder / "source.png"))
    ffmpeg("-i", str(folder / "source.png"), "-vf", "drawbox=x=100:y=80:w=80:h=80:color=white:t=fill",
           str(folder / "renders" / "r_edit.png"))
    ffmpeg("-loop", "1", "-i", str(folder / "renders" / "r_edit.png"), "-t", "2", "-r", "10",
           "-pix_fmt", "yuv420p", str(folder / "renders" / "r_clip.mp4"))
    url = lambda name: store.media_url(project["id"], "renders", name)  # noqa: E731
    project.update({"kind": "image", "source": "source.png", "variants": [{
        "id": "v1", "label": "add a white box", "renders": [
            {"id": "r_edit", "kind": "image", "mode": "image", "url": url("r_edit.png"),
             "model": "google/gemini-3-pro-image", "cost": 0.134, "created_at": 1},
            {"id": "r_clip", "kind": "video", "mode": "animate", "url": url("r_clip.mp4"),
             "model": "google/veo-3.1", "cost": 0.8, "duration": 2, "created_at": 2},
        ]}]})
    return store.save(project)


def test_export_writes_a_gallery_folder_per_result(photo_project, tmp_path):
    readme = export.export(photo_project, tmp_path / "gallery", log=lambda _m: None, with_video=True)
    edit, clip = sorted(p.name for p in (tmp_path / "gallery").iterdir() if p.is_dir())
    assert {p.name for p in (tmp_path / "gallery" / edit).iterdir()} == {
        "before.jpg", "after.jpg", "compare.jpg", "diff.jpg"}
    assert {"after.mp4", "compare.gif"} <= {p.name for p in (tmp_path / "gallery" / clip).iterdir()}

    rows = json.loads((tmp_path / "gallery" / "results.json").read_text())
    assert 88 <= rows[0]["kept"] <= 96 and rows[1]["clip"] is True
    table = readme.read_text()
    assert "| add a white box | image | `gemini-3-pro-image` | $0.13 |" in table
    assert "compare.gif" in table


def test_export_refuses_an_empty_selection(photo_project, tmp_path):
    with pytest.raises(SystemExit):
        export.export(photo_project, tmp_path / "x", render_ids=["r_missing"], log=lambda _m: None)


def test_cli_lists_and_exports(photo_project, tmp_path, capsys):
    assert cli.main(["export", "--list", "--data", str(store.DATA_DIR)]) == 0
    assert "r_edit" in capsys.readouterr().out
    assert cli.main(["export", photo_project["id"], "--renders", "r_edit", "--out", str(tmp_path / "one"),
                     "--data", str(store.DATA_DIR)]) == 0
    assert (tmp_path / "one" / "01-add-a-white-box" / "diff.jpg").is_file()


def test_cli_prompt_runs_on_a_stubbed_model(tmp_path, monkeypatch, capsys):
    """The CLI called analyze/compose with a signature they no longer had; this keeps it honest."""
    from tests.test_pipeline import GOOD

    class Model:
        label = "stub"

        def chat(self, messages, **kwargs):
            return {"content": json.dumps(GOOD)}

    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-v1-test")
    monkeypatch.setattr(cli.llm, "pick", lambda *a, **k: Model())
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"not read: the spec is reused")
    work = tmp_path / "work"
    work.mkdir()
    (work / "spec.json").write_text(json.dumps({"summary": "dog"}))
    assert cli.main(["edit", str(clip), "--change", "at night", "--reuse-spec", "--out", str(work)]) == 0
    assert "NEW PROMPT" in capsys.readouterr().out
    assert (work / "prompt_at_night.txt").is_file()


def test_an_exported_gallery_opens_as_a_project(photo_project, tmp_path, monkeypatch, client):
    """The gallery round trip: export, then open it as a project over HTTP - no key, no cost."""
    monkeypatch.setattr(export, "EXAMPLES_DIR", tmp_path / "examples")
    export.export(photo_project, tmp_path / "examples" / "beach", log=lambda _m: None)
    listed = client.get("/api/examples").json()
    assert listed == [{"name": "beach", "title": "beach", "results": 1}]   # the clip is left out

    project = client.post("/api/examples/beach").json()
    assert project["kind"] == "image" and project["example"] is True
    [variant] = project["variants"]
    [render] = variant["renders"]
    assert variant["label"] == "add a white box"
    assert render["cost"] == 0.134 and 88 <= render["fidelity"]["kept"] <= 96
    assert client.get(render["url"]).status_code == 200
    assert client.get(project["source_url"]).status_code == 200


def test_only_listed_examples_can_be_opened(client, monkeypatch, tmp_path):
    monkeypatch.setattr(export, "EXAMPLES_DIR", tmp_path / "examples")
    assert client.post("/api/examples/..%2F..%2Fdata").status_code == 404
    assert client.post("/api/examples/missing").status_code == 404
