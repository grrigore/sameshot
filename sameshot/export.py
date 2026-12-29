"""Turn finished work into gallery material: before, after, diff and a table, ready to commit.

    python -m sameshot export --list
    python -m sameshot export <project> --out examples/dog-black

Per result it writes a folder with:
  before.jpg     the original (the photo, or the clip's matching frame)
  after.jpg      the result (the edited photo, or the clip's poster)
  after.mp4      the clip itself, only with --with-video (renders are 2-30 MB each)
  compare.jpg    before | after, side by side
  compare.gif    clips only: both playing side by side, the source time-stretched to the
                 render's length so the two stay on the same moment - the README hero
  diff.jpg       the red/green diff at a typical position (the median one, for a clip)
and one README.md with a row per result: the change, mode, model, cost and the score.

The diff is recomputed here with local ffmpeg, so nothing billable runs and the numbers in
the table are the ones in the images. The app's data folder is only read.
"""
import json
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import framediff, store
from .frames import SAFE_INPUT, ffmpeg_bin, probe, seek_args

# README-sized: an 8s side-by-side stays around 2-3 MB.
GIF_HEIGHT = 240
GIF_FPS = 8
GIF_COLOURS = 128


def _run(args: List[str]) -> bool:
    return framediff._run([ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y", *args]).returncode == 0


def find_projects(project_id: str = "") -> List[Dict[str, Any]]:
    """Every project in the data folder, or the ones whose id or name matches."""
    out = []
    users = store.DATA_DIR / "users"
    if not users.is_dir():
        return out
    for path in sorted(users.glob("*/*/project.json")):
        project = json.loads(path.read_text(encoding="utf-8"))
        project.setdefault("owner", path.parent.parent.name)
        if not project_id or project_id in (project.get("id"), project.get("name")):
            out.append(project)
    return out


def results_of(project: Dict[str, Any]) -> List[Dict[str, Any]]:
    """(variant, render) pairs, oldest first: the order they were made in."""
    pairs = [{"variant": variant, "render": render}
             for variant in project.get("variants", []) for render in variant.get("renders", [])]
    return sorted(pairs, key=lambda pair: pair["render"].get("created_at", 0))


def describe(project: Dict[str, Any]) -> str:
    lines = ["{0}  ({1}, {2}, owner {3})".format(
        project["id"], project.get("name", ""), project.get("kind", "video"), project.get("owner", ""))]
    for pair in results_of(project):
        render, variant = pair["render"], pair["variant"]
        kept = (render.get("fidelity") or {}).get("kept")
        lines.append("  {0}  {1:<12} {2:<32} {3}{4}".format(
            render["id"], render.get("mode", ""), (variant.get("label") or "Original")[:32],
            "${0:.2f}".format(float(render["cost"])) if render.get("cost") else "",
            "  kept {0}%".format(kept) if kept is not None else ""))
    return "\n".join(lines)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "original"


def _gif(source: Path, render: Path, dest: Path, still_source: bool, source_len: float, render_len: float) -> bool:
    """Both sides playing at once. The source is stretched to the render's length - the same
    normalised playhead the app's locked scrubbers use - so a 10s original and an 8s render
    show the same moment side by side."""
    length = max(render_len, 1.0)
    if still_source:
        inputs = ["-loop", "1", "-t", "{0:.2f}".format(length), *SAFE_INPUT, "-i", str(source)]
        left = "[0:v]scale=-2:{0},fps={1}[a]".format(GIF_HEIGHT, GIF_FPS)
    else:
        factor = length / max(source_len, 0.1)
        inputs = [*SAFE_INPUT, "-i", str(source)]
        left = "[0:v]setpts={0:.4f}*PTS,scale=-2:{1},fps={2}[a]".format(factor, GIF_HEIGHT, GIF_FPS)
    graph = ";".join([
        left,
        "[1:v]scale=-2:{0},fps={1}[b]".format(GIF_HEIGHT, GIF_FPS),
        "[a][b]hstack=inputs=2,split[s0][s1]",
        "[s0]palettegen=max_colors={0}:stats_mode=diff[p]".format(GIF_COLOURS),
        "[s1][p]paletteuse=dither=bayer:bayer_scale=4",
    ])
    return _run([*inputs, *SAFE_INPUT, "-i", str(render), "-filter_complex", graph, "-t", "{0:.2f}".format(length), str(dest)])


def _side_by_side(left: Path, right: Path, dest: Path) -> bool:
    return _run(["-i", str(left), "-i", str(right), "-filter_complex",
                 "[0:v]scale=-2:540[a];[1:v]scale=-2:540[b];[a][b]hstack=inputs=2",
                 "-frames:v", "1", "-q:v", "2", str(dest)])


def _still(source: Path, at: float, dest: Path) -> bool:
    return _run([*seek_args(at), *SAFE_INPUT, "-i", str(source), "-frames:v", "1", "-q:v", "2", str(dest)])


def export(project: Dict[str, Any], out: Path, render_ids: Optional[List[str]] = None,
           log: Any = print, with_video: bool = False) -> Path:
    """Write the gallery folder for `project` into `out`; returns the README it wrote."""
    folder = store.project_dir(project["owner"], project["id"])
    source = folder / project["source"]
    still_source = project.get("kind") == "image"
    source_len = 0.0 if still_source else float(project.get("duration") or probe(source)["duration"])
    pairs = [p for p in results_of(project) if not render_ids or p["render"]["id"] in render_ids]
    if not pairs:
        raise SystemExit("Nothing to export: {0} has no results{1}.".format(
            project["id"], " with those ids" if render_ids else ""))
    out.mkdir(parents=True, exist_ok=True)

    rows = []
    for index, pair in enumerate(pairs, 1):
        render, variant = pair["render"], pair["variant"]
        label = variant.get("label") or "Original"
        target = out / "{0:02d}-{1}".format(index, _slug(label))
        target.mkdir(exist_ok=True)
        result = folder / "renders" / Path(render["url"]).name
        clip = render.get("kind") != "image"
        render_len = float(render.get("duration") or 0) if not clip else float(probe(result)["duration"])
        log("{0}: {1}".format(target.name, label))

        _still(source, 0.0, target / "before.jpg")
        if clip:
            if with_video:
                shutil.copyfile(result, target / "after.mp4")
            _still(result, min(0.5, render_len / 2), target / "after.jpg")
            _gif(source, result, target / "compare.gif", still_source, source_len, render_len)
        else:
            _still(result, 0.0, target / "after.jpg")
        _side_by_side(target / "before.jpg", target / "after.jpg", target / "compare.jpg")

        with tempfile.TemporaryDirectory() as scratch:
            diff_rows = framediff.build(source, result, Path(scratch), source_len, render_len if clip else 0.0,
                                        count=8 if clip else 1, source_is_still=still_source,
                                        render_is_still=not clip)
            summary = framediff.summarize(diff_rows) if diff_rows else None
            if diff_rows:
                # The typical moment, not the worst: one position where a clip cuts at a
                # different time than the original would misrepresent the whole render.
                ranked = sorted(diff_rows, key=lambda row: row.get("area", 0))
                typical = ranked[len(ranked) // 2]
                _side_by_side(Path(scratch) / typical["a_marked"], Path(scratch) / typical["b_marked"],
                              target / "diff.jpg")
        rows.append({"folder": target.name, "label": label, "mode": render.get("mode", ""),
                     "model": render.get("model", ""), "cost": render.get("cost"),
                     "kept": summary["kept"] if summary else None, "clip": clip,
                     "prompt": render.get("prompt", "")})

    readme = out / "README.md"
    readme.write_text(_table(project, rows), encoding="utf-8")
    (out / "results.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    log("Wrote {0}".format(readme))
    return readme


def _table(project: Dict[str, Any], rows: List[Dict[str, Any]]) -> str:
    kind = "photo" if project.get("kind") == "image" else "clip"
    lines = [
        "# {0}".format(project.get("name", project["id"])),
        "",
        "One {0}, {1} change{2}. Each row: the change as typed, how it was made, what it cost, and how much of "
        "the frame was kept (from the red/green diff, recomputed for this page).".format(
            kind, len(rows), "" if len(rows) == 1 else "s"),
        "",
        "| Change | Mode | Model | Cost | Kept | Before / after | Diff |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        visual = "{0}/compare.gif".format(row["folder"]) if row["clip"] else "{0}/compare.jpg".format(row["folder"])
        lines.append("| {0} | {1} | `{2}` | {3} | {4} | ![]({5}) | ![]({6}/diff.jpg) |".format(
            row["label"].replace("|", "/"), row["mode"], row["model"].split("/")[-1],
            "${0:.2f}".format(float(row["cost"])) if row["cost"] else "-",
            "{0}%".format(row["kept"]) if row["kept"] is not None else "-",
            visual, row["folder"]))
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ examples, the other way

EXAMPLES_DIR = Path(__file__).resolve().parent.parent / "examples"


def examples() -> List[Dict[str, Any]]:
    """Gallery folders that can be opened as a project: photo edits with their results.json.

    Clip results are left out - the gallery keeps their GIFs, not the clips themselves.
    """
    out = []
    if not EXAMPLES_DIR.is_dir():
        return out
    for folder in sorted(EXAMPLES_DIR.iterdir()):
        results = folder / "results.json"
        if not results.is_file():
            continue
        rows = [row for row in json.loads(results.read_text(encoding="utf-8")) if not row.get("clip")]
        if rows and (folder / rows[0]["folder"] / "before.jpg").is_file():
            out.append({"name": folder.name, "title": folder.name.replace("-", " "), "results": len(rows)})
    return out


def import_example(owner: str, name: str) -> Dict[str, Any]:
    """Open a gallery folder as a photo project of `owner`: the original and every edit,
    with the cost and score they were made at. Nothing is called, nothing is spent."""
    from .frames import image_size, make_poster

    if name not in {example["name"] for example in examples()}:
        raise KeyError("No example {0}".format(name))
    folder = EXAMPLES_DIR / name
    rows = [row for row in json.loads((folder / "results.json").read_text(encoding="utf-8")) if not row.get("clip")]
    project = store.create(owner, name + ".jpg")
    target = store.project_dir(owner, project["id"])
    source = target / "source.jpg"
    shutil.copyfile(folder / rows[0]["folder"] / "before.jpg", source)
    size = image_size(source)
    poster = make_poster(source, target / "poster.jpg", still=True)

    variants = []
    for row in rows:
        render_id = store.new_id("r")
        variant_id = store.new_id("v")
        result = target / "renders" / "{0}.jpg".format(render_id)
        shutil.copyfile(folder / row["folder"] / "after.jpg", result)
        thumb = make_poster(result, target / "renders" / "{0}_thumb.jpg".format(render_id), still=True)
        kept = row.get("kept")
        variants.append({
            "id": variant_id, "label": row["label"], "change": row["label"],
            "prompt": row.get("prompt", ""), "negative_prompt": "",
            "image_edit_instruction": row.get("prompt", ""), "video_prompt": "",
            "changed": [], "preserved": [], "spec": {}, "violations": [],
            "model": "", "created_at": store.now(),
            "renders": [{
                "id": render_id, "variant_id": variant_id, "kind": "image", "mode": "image",
                "url": store.media_url(project["id"], "renders", result.name),
                "poster": store.media_url(project["id"], "renders", thumb.name) if thumb else "",
                "model": row.get("model", ""), "prompt": row.get("prompt", ""), "negative_prompt": "",
                "cost": row.get("cost"), "backend": "example", "created_at": store.now(),
                "fidelity": {"kept": kept, "area": round(100 - kept, 1), "samples": 1} if kept is not None else None,
            }],
        })
    project.update({
        "kind": "image", "example": True, "name": store.unique_name(owner, "example: " + name.replace("-", " ")),
        "source": source.name, "source_url": store.media_url(project["id"], source.name),
        "width": size["width"], "height": size["height"], "duration": 0.0, "fps": 0.0,
        "poster": store.media_url(project["id"], poster.name) if poster else "",
        "variants": variants,
    })
    return store.save(project)
