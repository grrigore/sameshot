import threading

import pytest

from sameshot import store


def test_owners_never_see_each_other():
    project = store.create("u_ana", "beach.mp4")
    assert [p["id"] for p in store.list_all("u_ana")] == [project["id"]]
    assert store.list_all("u_bob") == []
    assert store.load("u_bob", project["id"]) is None


@pytest.mark.parametrize("owner, project_id", [
    ("u_ana", "../u_bob"),
    ("u_ana", "a/b"),
    ("u_ana", ".hidden"),
    ("../etc", "x"),
    ("", "x"),
])
def test_paths_cannot_escape_the_owner(owner, project_id):
    with pytest.raises(ValueError):
        store.project_dir(owner, project_id)
    assert store.load(owner, project_id) is None


def test_same_name_gets_a_suffix():
    store.create("u_ana", "beach.mp4")
    assert store.create("u_ana", "beach.mp4")["name"] == "beach (2)"


def test_orphans_go_to_the_first_owner():
    orphan = store.DATA_DIR / "old-clip"
    orphan.mkdir()
    (orphan / "project.json").write_text('{"id": "old-clip", "name": "old"}', encoding="utf-8")
    assert store.adopt_orphans("u_ana") == ["old-clip"]
    assert store.load("u_ana", "old-clip")["owner"] == "u_ana"


def test_reading_while_another_job_saves_never_sees_half_a_file():
    """A batch saves and reads the same project from several threads. A reader that caught the
    file mid-write lost that result its score."""
    project = store.create("u_1", "beach.png")
    project["analysis"] = {"notes": "x" * 2_000_000}      # big enough for the write to take a moment
    store.save(project)
    writer = threading.Thread(target=lambda: [store.save(project) for _ in range(40)])
    writer.start()
    while writer.is_alive():
        assert store.load("u_1", project["id"])["id"] == project["id"]
    writer.join()
    assert [p.name for p in store.project_dir("u_1", project["id"]).glob("project*")] == ["project.json"]


def test_projects_from_when_there_were_accounts_are_still_found():
    assert store.owner() == "u_local"
    project = store.create("u_a4fed4cdf3b2f784", "beach.png")
    assert store.owner() == "u_a4fed4cdf3b2f784"
    assert [p["id"] for p in store.list_all(store.owner())] == [project["id"]]
