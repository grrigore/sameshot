"""What a stranger may send: a clip is a clip, an id is an id, an email is short."""
import subprocess
import time

import pytest

from sameshot import auth, store
from sameshot.frames import ffmpeg_bin, image_size, probe

PLAYLIST = "#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:2\n#EXTINF:2.0,\n{0}\n#EXT-X-ENDLIST\n"


def make_clip(path, *options):
    subprocess.run([ffmpeg_bin(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=d=1:s=160x90:r=10",
                    *options, str(path)], check=True)
    return path


def upload(client, name, data, kind="video/mp4"):
    return client.post("/api/projects", files={"file": (name, data, kind)})


@pytest.mark.parametrize("name", ["a.m3u8", "a.mp4", "a.ts", "a.ffconcat", "a"])
def test_a_playlist_cannot_pull_frames_from_another_file(client, tmp_path, name):
    victim = make_clip(tmp_path / "victim.ts", "-c:v", "mpeg2video", "-f", "mpegts")
    for text in (PLAYLIST.format(victim), "ffconcat version 1.0\nfile '{0}'\n".format(victim)):
        assert upload(client, name, text.encode()).status_code == 400
    assert store.list_all("u_local") == []      # nothing half-made is left behind


@pytest.mark.parametrize("reader, name", [(probe, "a.m3u8"), (image_size, "a.m3u8")])
def test_ffmpeg_itself_refuses_a_playlist(tmp_path, reader, name):
    """The name check could be bypassed one day; the reader must hold on its own."""
    victim = make_clip(tmp_path / "victim.ts", "-c:v", "mpeg2video", "-f", "mpegts")
    playlist = tmp_path / name
    playlist.write_text(PLAYLIST.format(victim))
    with pytest.raises(RuntimeError):
        reader(playlist)


@pytest.mark.parametrize("suffix, options", [
    (".mp4", ()), (".MOV", ()), (".mkv", ()), (".avi", ()), (".webm", ("-c:v", "libvpx")),
    (".ts", ("-c:v", "mpeg2video", "-f", "mpegts")), (".mpg", ("-c:v", "mpeg2video", "-r", "25")),
])
def test_real_clips_still_open(client, tmp_path, suffix, options):
    response = upload(client, "clip" + suffix, make_clip(tmp_path / ("clip" + suffix), *options).read_bytes())
    assert response.status_code == 200, response.text
    assert response.json()["width"] == 160 and response.json()["frames"]


@pytest.mark.parametrize("name", ["clip." + "b" * 300, "clip.%03d", "clip.exe"])
def test_odd_file_types_are_refused(client, name):
    assert upload(client, name, b"x").status_code == 400


@pytest.mark.parametrize("bad", [".hidden", "x%00y", "a" * 300, "..%5cother", "a.b"])
def test_an_impossible_id_is_not_found(client, bad):
    assert client.get("/api/projects/" + bad).status_code == 404
    assert client.delete("/api/projects/" + bad).status_code == 404
    assert client.get("/media/" + bad + "/project.json").status_code == 404


def test_a_huge_bad_email_is_refused_at_once(client):
    started = time.time()
    response = client.post("/auth/request", json={"email": "!@" + "!." * 40000 + "@"})
    assert response.status_code == 400 and time.time() - started < 2
    started = time.time()
    assert not auth.EMAIL_RE.match("!@" + "!." * 40000 + "@") and time.time() - started < 2


@pytest.mark.parametrize("email, fine", [
    ("ana@example.com", True), ("a.b+c@mail.example.co.uk", True), ("ana@example", False),
    ("ana@example..com", False), ("a@b@example.com", False), ("a" * 250 + "@example.com", False),
])
def test_ordinary_emails_still_work(links, email, fine):
    if fine:
        auth.request_link(email)
        assert len(links) == 1
    else:
        with pytest.raises(auth.AuthError):
            auth.request_link(email)
