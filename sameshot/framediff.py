"""Frame-level diff between the source and a render.

Reads like `git diff`, but for pixels: for a set of positions in the clip, the same
moment is pulled from both sides, laid side by side, and subtracted. Black means
nothing moved; the bright areas are what the edit actually changed.

Two numbers per position:
  score - mean of the raw difference (the largest of the R, G and B differences at each
          pixel), as a percentage of full scale. Two generations differ in every grain, so
          this is never zero.
  area  - how much of the frame the edit structurally changed: the share of the
          frame covered by the red/green mask. "Kept 88% of the frame" is 100 - area.

The source may be a still (a photo project): it is then compared against every
sampled position of the render, which shows how far a clip drifted from its photo.

Everything here is local ffmpeg - no API calls, nothing billable.
"""
import re
import subprocess
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .frames import SAFE_INPUT, ffmpeg_bin, seek_args

_YAVG_RE = re.compile(r"lavfi\.signalstats\.YAVG=([0-9.]+)")
_SIZE_RE = re.compile(r",\s*(\d{2,5})x(\d{2,5})")
MASK_LEVEL = 165.0   # the value the mask is painted at, so its mean / MASK_LEVEL is coverage

# How the residual becomes a mask, per kind of comparison:
#   clip  - a re-rendered clip differs in every wave and grain of sand, so the residual is
#           collapsed to 64px, thresholded high and blurred: only structural change survives.
#   still - an edited photo keeps its untouched pixels, so the mask can be fine. Calibrated
#           on real Gemini edits: a re-encode measures 0%, a collar recoloured measures its
#           real 0.4% of the frame. The clip mask erased it entirely ("kept 100%").
MASKS = {
    "clip": "scale=64:-2:flags=area,lut=y='if(gt(val,62),255,0)',boxblur=1:1,"
            "scale={size}:flags=bilinear,lut=y='if(gt(val,150),{level:.0f},0)'",
    "still": "scale=240:-2:flags=area,lut=y='if(gt(val,40),255,0)',"
             "scale={size}:flags=neighbor,lut=y='if(gt(val,0),{level:.0f},0)'",
}


def _run(args: List[str], cwd: Optional[Path] = None) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, cwd=str(cwd) if cwd else None)


def _grab(source: Path, timestamp: float, dest: Path, width: int, height: Optional[int] = None) -> bool:
    """One frame, scaled to a fixed size so two sides can be subtracted.

    With `height`, the frame is forced to exactly width x height: an image model may
    hand back a different aspect than it was given, and blend needs equal sizes.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    scale = "scale={0}:{1}:flags=lanczos".format(width, height if height else -2)
    if dest.exists():
        dest.unlink()
    proc = _run([
        ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y",
        *seek_args(timestamp), *SAFE_INPUT, "-i", str(source),
        "-frames:v", "1", "-vf", scale, "-q:v", "3",
        str(dest),
    ])
    return proc.returncode == 0 and dest.exists()


def _mark(left: Path, right: Path, dest_left: Path, dest_right: Path, size: str,
          mask: str = "clip") -> Optional[Tuple[float, float]]:
    """Mark the same changed region on both frames, in the two colours of a diff.

    Red on the original is what the edit took away; green on the render is what it put
    there. One mask, two colours, each painted on its own frame - so a viewer can see
    which side a change belongs to instead of guessing from a grey smear.

    Returns (score, area): the mean luma of the raw residual (0-255) and the mean of the
    mask (0-MASK_LEVEL) - or None when ffmpeg could not compare the two, which must never
    read as "nothing changed".
    """
    stats = dest_left.with_suffix(".area.txt")
    if stats.exists():
        stats.unlink()
    proc = _run([
        ffmpeg_bin(), "-hide_banner", "-y",
        "-i", str(left), "-i", str(right),
        "-filter_complex", ";".join([
            # The difference per colour channel, then the largest of the three. Luma alone
            # cannot see a colour change at equal brightness - "make the collar red" would
            # score as nothing changed, and that is the most common edit an ad gets.
            "[0:v]format=gbrp[ca];[1:v]format=gbrp[cb]",
            "[ca][cb]blend=all_mode=difference,extractplanes=r+g+b[dr][dg][db]",
            "[dr][dg]blend=all_mode=lighten[drg]",
            "[drg][db]blend=all_mode=lighten,format=gray,split[raw][shown]",
            "[raw]signalstats,metadata=print:key=lavfi.signalstats.YAVG,nullsink",
            # Noise is thrown away and the structural change kept - how hard depends on
            # whether both sides are generated (a clip) or one is the edited original (MASKS).
            "[shown]" + MASKS[mask].format(size=size, level=MASK_LEVEL) + ",split=3[m1][m2][m3]",
            # The mask's own mean is the changed area. It goes to a file (relative, since the
            # process runs in the output folder) so it cannot be confused with the score above.
            "[m3]signalstats,metadata=print:key=lavfi.signalstats.YAVG:file={0},nullsink".format(stats.name),
            "color=c=0xFF4D4D:s={0},format=rgba[before]".format(size),
            "color=c=0x2BD69A:s={0},format=rgba[after]".format(size),
            "[before][m1]alphamerge[patch_a]",
            "[after][m2]alphamerge[patch_b]",
            "[0:v]format=rgba[base_a]",
            "[1:v]format=rgba[base_b]",
            "[base_a][patch_a]overlay,format=yuv420p[out_a]",
            "[base_b][patch_b]overlay,format=yuv420p[out_b]",
        ]),
        "-map", "[out_a]", "-frames:v", "1", dest_left.name,
        "-map", "[out_b]", "-frames:v", "1", dest_right.name,
    ], cwd=dest_left.parent)
    score = _YAVG_RE.search(proc.stderr or "")
    area = _YAVG_RE.search(stats.read_text(encoding="utf-8")) if stats.exists() else None
    if stats.exists():
        stats.unlink()
    if proc.returncode != 0 or not score or not area:
        return None
    return float(score.group(1)), float(area.group(1))


def _size_of(image: Path) -> Tuple[int, int]:
    """Width and height of a still, read from ffmpeg's own report."""
    proc = _run([ffmpeg_bin(), "-hide_banner", "-i", str(image)])
    match = _SIZE_RE.search(proc.stderr or "")
    return (int(match.group(1)), int(match.group(2))) if match else (480, 270)


def build(
    source: Path,
    render: Path,
    out_dir: Path,
    source_duration: float,
    render_duration: float,
    count: int = 8,
    width: int = 480,
    log: Optional[Callable[[str], None]] = None,
    source_is_still: bool = False,
    render_is_still: bool = False,
) -> List[Dict[str, Any]]:
    """Sample `count` matching positions and return one row per position.

    A still render (a photo edit) has one position: pass count=1, render_duration=0 and
    render_is_still=True, which also switches to the fine mask.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    rows: List[Dict[str, Any]] = []

    for index in range(count):
        if log and count > 8 and index and index % 8 == 0:
            log("{0}/{1} positions compared".format(index, count))
        position = (index + 0.5) / count          # same fraction of each clip
        source_time = 0.0 if source_is_still else position * source_duration
        render_time = position * render_duration
        left = out_dir / "{0:02d}_a.jpg".format(index)
        right = out_dir / "{0:02d}_b.jpg".format(index)
        if not _grab(source, source_time, left, width):
            continue
        left_w, left_h = _size_of(left)
        if not _grab(render, render_time, right, left_w, left_h):
            continue
        marked_left = out_dir / "{0:02d}_a_marked.jpg".format(index)
        marked_right = out_dir / "{0:02d}_b_marked.jpg".format(index)
        measured = _mark(left, right, marked_left, marked_right, "{0}x{1}".format(left_w, left_h),
                         mask="still" if render_is_still else "clip")
        if measured is None:
            if log:
                log("Could not compare position {0}".format(index + 1))
            continue
        score, area = measured
        rows.append({
            "index": index,
            "position": round(position, 4),
            "source_time": round(source_time, 2),
            "render_time": round(render_time, 2),
            "a": left.name,
            "b": right.name,
            "a_marked": marked_left.name if marked_left.exists() else left.name,
            "b_marked": marked_right.name if marked_right.exists() else right.name,
            "score": round(score / 255.0 * 100, 1),          # percent of full-scale change
            "area": round(min(area / MASK_LEVEL, 1.0) * 100, 1),   # percent of the frame changed
        })
    return rows


def summarize(rows: List[Dict[str, Any]]) -> Dict[str, float]:
    """The per-render numbers: how much changed, and how much of the frame was kept.

    No rows means nothing was compared - not that nothing changed - so it is an error.
    """
    if not rows:
        raise ValueError("Nothing could be compared, so there is no fidelity score.")
    scores = [row["score"] for row in rows]
    areas = [row.get("area", 0.0) for row in rows]
    area = round(sum(areas) / len(areas), 1)
    return {
        "min": round(min(scores), 1),
        "max": round(max(scores), 1),
        "avg": round(sum(scores) / len(scores), 1),
        "area": area,
        "area_max": round(max(areas), 1),
        "kept": round(100.0 - area, 1),
    }


# A detail edit (a collar, a label, a ball) that leaves less than this share of the frame
# untouched did more than it was asked. Measured on real edits: details that worked kept
# 95.7-99.5%; the two where the model re-composed the shot kept 78.2% and 61.2%.
DETAIL_KEPT_MIN = 90.0


def moved(scope: str, kept: float, still: bool = True) -> bool:
    """True when a small edit changed a large part of the frame: the shot itself moved.

    Only photo edits whose rewriter called them a `detail`. A whole-subject or scene edit has
    no number to hold it to, and a clip is generated anew frame by frame.
    """
    return bool(still and scope == "detail" and kept < DETAIL_KEPT_MIN)

