"""Video probing and keyframe extraction, powered by ffmpeg."""
import base64
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d\d):(\d\d(?:\.\d+)?)")
_SIZE_RE = re.compile(r"Video:.*?,\s*(\d{2,5})x(\d{2,5})")
_FPS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*fps")


# What may be uploaded, and the only containers ffmpeg may open it as. ffmpeg goes by content,
# not by name, and a playlist (HLS, concat) is a text file that points at other files on this
# machine: opened as a clip, it would hand its sender frames of somebody else's.
VIDEO_TYPES = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi", ".mpg", ".mpeg", ".ts", ".mts",
               ".m2ts", ".3gp", ".ogv", ".wmv", ".flv"}
_CONTAINERS = ("mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,mpeg,mpegts,ogg,asf,flv,"
               "image2,jpeg_pipe,png_pipe,webp_pipe")
SAFE_INPUT = ["-format_whitelist", _CONTAINERS]


def ffmpeg_bin() -> str:
    """System ffmpeg if present, otherwise the binary shipped with imageio-ffmpeg."""
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg
    except ImportError:
        raise RuntimeError("ffmpeg not found. Install it or `pip install imageio-ffmpeg`.")
    return imageio_ffmpeg.get_ffmpeg_exe()


def _run(args: List[str]) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True)


def probe(video: Path) -> Dict[str, float]:
    """Duration, pixel size and fps, parsed from ffmpeg's own stderr (no ffprobe needed)."""
    proc = _run([ffmpeg_bin(), "-hide_banner", *SAFE_INPUT, "-i", str(video)])
    err = proc.stderr or ""
    duration_match = _DURATION_RE.search(err)
    if not duration_match:
        raise RuntimeError("Cannot read duration from {0}. Is it a valid video?".format(video.name))
    hours, minutes, seconds = duration_match.groups()
    info: Dict[str, float] = {
        "duration": int(hours) * 3600 + int(minutes) * 60 + float(seconds),
        "width": 0,
        "height": 0,
        "fps": 0.0,
    }
    size_match = _SIZE_RE.search(err)
    if size_match:
        info["width"], info["height"] = int(size_match.group(1)), int(size_match.group(2))
    fps_match = _FPS_RE.search(err)
    if fps_match:
        info["fps"] = float(fps_match.group(1))
    return info


def probe_duration(video: Path) -> float:
    return float(probe(video)["duration"])


@dataclass
class Frame:
    index: int
    timestamp: float
    path: Path

    def data_uri(self) -> str:
        payload = base64.b64encode(self.path.read_bytes()).decode("ascii")
        return "data:image/jpeg;base64," + payload


def extract_frames(
    video: Path,
    out_dir: Path,
    count: int = 12,
    width: int = 640,
    duration: Optional[float] = None,
) -> List[Frame]:
    """Sample `count` keyframes spread evenly across the clip.

    Frame-by-frame would be both expensive (every image costs tokens) and pointless:
    in a few seconds of footage neighbouring frames are near identical. Evenly spaced
    keyframes carry the same information about subject, action and camera.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    total = duration if duration is not None else probe_duration(video)
    binary = ffmpeg_bin()
    scale = "scale={0}:-2:flags=lanczos".format(width)

    frames: List[Frame] = []
    for i in range(count):
        timestamp = total * (i + 0.5) / count
        path = out_dir / "frame_{0:02d}.jpg".format(i)
        proc = _run([
            binary, "-hide_banner", "-loglevel", "error", "-y",
            "-ss", "{0:.3f}".format(timestamp),
            *SAFE_INPUT, "-i", str(video),
            "-frames:v", "1", "-vf", scale, "-q:v", "3",
            str(path),
        ])
        if proc.returncode != 0 or not path.exists():
            continue
        frames.append(Frame(index=i, timestamp=timestamp, path=path))

    if not frames:
        raise RuntimeError("Could not extract any frame from {0}.".format(video.name))
    return frames


def seek_args(timestamp: float) -> List[str]:
    """`-ss` for a position in a clip, nothing for the start.

    Not cosmetic: with `-ss 0` in front of a JPEG, ffmpeg exits 0 and writes no frame at
    all, so a photo has to be read without a seek.
    """
    return ["-ss", "{0:.3f}".format(timestamp)] if timestamp > 0 else []


def extract_at(video: Path, timestamp: float, dest: Path, width: int = 1280) -> Path:
    """Grab a single frame at `timestamp` - used to seed image-to-video renders."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists():
        dest.unlink()
    proc = _run([
        ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y",
        *seek_args(timestamp),
        *SAFE_INPUT, "-i", str(video),
        "-frames:v", "1", "-vf", "scale={0}:-2:flags=lanczos".format(width), "-q:v", "2",
        str(dest),
    ])
    if proc.returncode != 0 or not dest.exists():
        raise RuntimeError("Could not extract frame at {0:.2f}s.".format(timestamp))
    return dest


def make_poster(video: Path, dest: Path, width: int = 480, still: bool = False) -> Optional[Path]:
    """Small still used as the library thumbnail. Never fatal.

    A photo has no half-second mark to seek to, so `still` takes its only frame.
    """
    try:
        return extract_at(video, 0.0 if still else 0.5, dest, width=width)
    except RuntimeError:
        return None


def image_size(image: Path) -> Dict[str, int]:
    """Width and height of a photo; raises when ffmpeg cannot read it as an image."""
    proc = _run([ffmpeg_bin(), "-hide_banner", *SAFE_INPUT, "-i", str(image)])
    match = _SIZE_RE.search(proc.stderr or "")
    if not match or "Video:" not in (proc.stderr or ""):
        raise RuntimeError("Cannot read {0}. Is it a valid image?".format(image.name))
    return {"width": int(match.group(1)), "height": int(match.group(2))}
