"""Command line entry point - the same pipeline the web app uses, without the browser."""
import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict

from . import analyze as analyze_mod
from . import config, llm
from . import edit as edit_mod
from .frames import extract_frames, probe


def _keys(args: argparse.Namespace) -> Dict[str, Any]:
    """The two model clients the pipeline needs, on whichever key .env holds."""
    config.load_dotenv(Path(__file__).resolve().parent.parent)
    openrouter_key, google_key = config.get("OPENROUTER_API_KEY"), config.get("GOOGLE_API_KEY")
    if not openrouter_key and not google_key:
        raise SystemExit("Set OPENROUTER_API_KEY or GOOGLE_API_KEY in .env (see .env.example).")
    analysis = args.analysis_model or config.get("SAMESHOT_ANALYSIS_MODEL", config.ANALYSIS_MODEL_DEFAULT)
    edit = args.edit_model or config.get("SAMESHOT_EDIT_MODEL", config.EDIT_MODEL_DEFAULT)
    return {
        "reader": llm.pick(analysis, openrouter_key, google_key),
        "writer": llm.pick(edit, openrouter_key, google_key),
        "edit": edit,
    }


def _workdir(video: Path, out: str) -> Path:
    path = Path(out) if out else Path("out") / video.stem
    path.mkdir(parents=True, exist_ok=True)
    return path


def _slug(text: str, limit: int = 40) -> str:
    kept = "".join(ch.lower() if ch.isalnum() else "_" for ch in text.strip())
    while "__" in kept:
        kept = kept.replace("__", "_")
    return kept.strip("_")[:limit] or "edit"


def _spec(args: argparse.Namespace, keys: Dict[str, str], video: Path, work: Path) -> Dict[str, Any]:
    spec_path = work / "spec.json"
    if args.reuse_spec and spec_path.is_file():
        print("- reusing {0}".format(spec_path))
        return json.loads(spec_path.read_text(encoding="utf-8"))

    info = probe(video)
    duration = float(info["duration"])
    print("- video: {0} ({1:.1f}s, {2}x{3})".format(video.name, duration, info["width"], info["height"]))
    frames = extract_frames(video, work / "frames", count=args.frames, width=args.width, duration=duration)
    print("- {0} keyframes -> {1}".format(len(frames), work / "frames"))
    spec = analyze_mod.analyze(
        keys["reader"], video, frames, duration,
        hint=args.hint, mode=args.mode, log=lambda m: print("- " + m),
    )
    spec_path.write_text(json.dumps(spec, ensure_ascii=False, indent=2), encoding="utf-8")
    print("- spec -> {0}".format(spec_path))
    return spec


def cmd_describe(args: argparse.Namespace) -> int:
    keys = _keys(args)
    video = Path(args.video).expanduser().resolve()
    if not video.is_file():
        raise SystemExit("No such file: {0}".format(video))
    spec = _spec(args, keys, video, _workdir(video, args.out))
    print()
    print(json.dumps(spec, ensure_ascii=False, indent=2))
    return 0


def cmd_prompt(args: argparse.Namespace) -> int:
    keys = _keys(args)
    video = Path(args.video).expanduser().resolve()
    if not video.is_file():
        raise SystemExit("No such file: {0}".format(video))
    work = _workdir(video, args.out)
    spec = _spec(args, keys, video, work)

    change = (getattr(args, "change", "") or "").strip()
    print("- composing the prompt with {0} ...".format(keys["edit"]))
    result = edit_mod.compose(keys["writer"], spec, change, log=lambda m: print("- " + m))

    slug = _slug(change) if change else "base"
    (work / "spec_{0}.json".format(slug)).write_text(
        json.dumps(result.get("spec", {}), ensure_ascii=False, indent=2), encoding="utf-8")
    prompt_path = work / "prompt_{0}.txt".format(slug)
    prompt_path.write_text(result["prompt"].strip() + "\n", encoding="utf-8")

    print()
    print(("NEW PROMPT" if change else "PROMPT") + "\n" + "-" * 60)
    print(result["prompt"].strip())
    if result.get("negative_prompt"):
        print("\nNEGATIVE\n" + "-" * 60)
        print(result["negative_prompt"].strip())
    for label, key in (("CHANGED", "changed"), ("PRESERVED", "preserved")):
        items = result.get(key) or []
        if items:
            print("\n{0}: {1}".format(label, "; ".join(str(i) for i in items)))
    print("\n- prompt -> {0}".format(prompt_path))
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    from . import export as export_mod
    from . import store
    if args.data:
        store.DATA_DIR = Path(args.data).expanduser().resolve()
    projects = export_mod.find_projects(args.project or "")
    if args.list or not args.project:
        if not projects:
            print("No projects under {0}".format(store.DATA_DIR))
        for project in projects:
            print(export_mod.describe(project))
            print()
        return 0
    if not projects:
        raise SystemExit("No project {0!r} under {1}. Try --list.".format(args.project, store.DATA_DIR))
    if len(projects) > 1:
        raise SystemExit("{0!r} matches several projects - pass the id:\n{1}".format(
            args.project, "\n".join(p["id"] for p in projects)))
    project = projects[0]
    out = Path(args.out) if args.out else Path("examples") / _slug(project.get("name") or project["id"])
    render_ids = [r.strip() for r in args.renders.split(",") if r.strip()] if args.renders else None
    export_mod.export(project, out, render_ids, with_video=args.with_video)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="sameshot", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("video", help="input video file")
        p.add_argument("--frames", type=int, default=12, help="keyframes to extract (default 12)")
        p.add_argument("--width", type=int, default=640, help="keyframe width (default 640)")
        p.add_argument("--hint", default="", help="the prompt the clip came from, as context")
        p.add_argument("--mode", default="auto", choices=["auto", "video", "frames"],
                       help="send the whole video or just keyframes (default auto)")
        p.add_argument("--out", default="", help="work directory (default out/<video-name>)")
        p.add_argument("--reuse-spec", action="store_true", help="reuse spec.json if present")
        p.add_argument("--analysis-model", default="", help="OpenRouter model that reads the clip")
        p.add_argument("--edit-model", default="", help="OpenRouter model that writes the prompt")

    p_describe = sub.add_parser("describe", help="structured description of the clip")
    add_common(p_describe)
    p_describe.set_defaults(func=cmd_describe)

    p_prompt = sub.add_parser("prompt", help="clip -> the prompt that would regenerate it")
    add_common(p_prompt)
    p_prompt.set_defaults(func=cmd_prompt, change="")

    p_edit = sub.add_parser("edit", help="clip + change -> new prompt")
    add_common(p_edit)
    p_edit.add_argument("--change", default="", help='e.g. "make the dog black"')
    p_edit.set_defaults(func=cmd_prompt)

    p_export = sub.add_parser("export", help="results -> before / after / diff images and a table, for a gallery")
    p_export.add_argument("project", nargs="?", default="", help="project id or name (omit to list them)")
    p_export.add_argument("--list", action="store_true", help="list projects and their results")
    p_export.add_argument("--out", default="", help="output folder (default examples/<project-name>)")
    p_export.add_argument("--renders", default="", help="comma-separated render ids (default: all)")
    p_export.add_argument("--data", default="", help="data folder to read (default: SAMESHOT_DATA_DIR or ./data)")
    p_export.add_argument("--with-video", action="store_true", help="also copy each clip as after.mp4 (large)")
    p_export.set_defaults(func=cmd_export)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
