"""Turn a prompt variant into a new file: an edited photo, or a rendered clip.

Four modes:
  text          clip project - prompt only. The model reinvents the scene; identity is not preserved.
  frame_locked  clip project - the clip's first frame is edited by an image model, then handed to
                the video model as first_frame. Same framing and same subject, actually changed.
  image         photo project - the photo itself is edited. Seconds and cents, not minutes and dollars:
                the cheap way to try a change before paying for video.
  animate       photo project - a photo (the original, or one of its edits) becomes the first frame
                of a clip.
"""
import base64
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import google, openrouter, stills, store
from .frames import extract_at, make_poster

Log = Callable[[str], None]

_DATA_URI_RE = re.compile(r"^data:([^;]+);base64,(.*)$", re.DOTALL)
KEEP = " Keep the exact same framing, pose, background and camera position."

# What every photo edit is wrapped in. The rewriter's sentence says what to change; whether it
# also remembers to say "keep the framing" varies from one call to the next, and when it forgot,
# the image model re-composed the shot (a dog shrunk and moved back to make a scene with a ball).
# So the part that never changes is said here, in the same words every time.
PHOTO_FRAME = ("Edit this photo in place and return the same photo: same crop, same camera distance and "
               "angle, every subject at the same size and in the same position. Change only this: ")


def frame_instruction(instruction: str, scope: str = "") -> str:
    """The text the image model receives. An edit about the camera itself is sent as written."""
    return instruction if scope == "camera" else PHOTO_FRAME + instruction


def _save_data_uri(uri: str, dest_stem: Path) -> Path:
    match = _DATA_URI_RE.match(uri)
    if not match:
        raise ValueError("Expected a data URI from the image model.")
    mime, payload = match.group(1), match.group(2)
    ext = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}.get(mime, ".png")
    dest = dest_stem.with_suffix(ext)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(base64.b64decode(payload))
    return dest


def aspect_for(width: int, height: int) -> str:
    """Veo only takes 16:9 or 9:16, so pick whichever matches the source orientation."""
    return "9:16" if height > width else "16:9"


def edit_still(keys: Dict[str, str], model: str, instruction: str, image_uris: List[str]) -> Dict[str, Any]:
    """Edit a still with whichever key the caller holds: {"uri", "cost", "backend"}."""
    if keys.get("openrouter"):
        result = openrouter.edit_image_billed(keys["openrouter"], model, instruction, image_uris)
        return {"uri": result["uri"], "cost": result.get("cost"), "backend": "openrouter"}
    if keys.get("google") and "gemini" in model.lower():
        return {"uri": google.edit_image(keys["google"], model, instruction, image_uris),
                "cost": None, "backend": "google"}
    raise RuntimeError("Editing an image with {0} needs an OpenRouter key.".format(model))


def edit_frame(keys: Dict[str, str], model: str, instruction: str, image_uris: List[str]) -> str:
    """Edit a still with whichever key the caller holds; same preference as rendering."""
    return edit_still(keys, model, instruction, image_uris)["uri"]


def _uri_of(path: Path) -> str:
    return openrouter.file_data_uri(path, stills.mime_of(path))


def render(
    keys: Dict[str, str],
    project: Dict[str, Any],
    variant: Dict[str, Any],
    options: Dict[str, Any],
    log: Log,
) -> Dict[str, Any]:
    """Render `variant` and return the entry describing it; the caller persists it."""
    if options.get("mode") == "image":
        return render_image(keys, project, variant, options, log)
    return _render_video(keys, project, variant, options, log)


def render_image(
    keys: Dict[str, str],
    project: Dict[str, Any],
    variant: Dict[str, Any],
    options: Dict[str, Any],
    log: Log,
) -> Dict[str, Any]:
    """Edit the project's photo with the variant's instruction."""
    folder = store.project_dir(project["owner"], project["id"])
    instruction = (variant.get("image_edit_instruction") or variant.get("change") or "").strip()
    if not instruction:
        raise ValueError("The original needs no edit - animate it instead.")
    render_id = store.new_id("r")
    model = options["image_model"]
    log("Editing the photo with {0}".format(model))
    instruction = frame_instruction(instruction, variant.get("scope") or "")
    result = edit_still(keys, model, instruction, [_uri_of(folder / project["source"])])
    dest = _save_data_uri(result["uri"], folder / "renders" / render_id)
    poster = make_poster(dest, folder / "renders" / "{0}_thumb.jpg".format(render_id), still=True)
    log("Done - {0}".format(dest.name))
    return {
        "id": render_id,
        "variant_id": variant["id"],
        "kind": "image",
        "url": store.media_url(project["id"], "renders", dest.name),
        "poster": store.media_url(project["id"], "renders", poster.name) if poster else "",
        "model": model,
        "mode": "image",
        "prompt": instruction,
        "negative_prompt": "",
        "cost": result.get("cost"),
        "backend": result["backend"],
        "created_at": store.now(),
    }


def find_render(project: Dict[str, Any], render_id: str) -> Optional[Dict[str, Any]]:
    for candidate in project.get("variants", []):
        for entry in candidate.get("renders", []):
            if entry["id"] == render_id:
                return entry
    return None


def _first_frame_for_photo(
    keys: Dict[str, str],
    project: Dict[str, Any],
    variant: Dict[str, Any],
    options: Dict[str, Any],
    render_id: str,
    log: Log,
) -> Path:
    """Which still a photo project animates: a named edit, the variant's newest edit, or the photo."""
    folder = store.project_dir(project["owner"], project["id"])
    wanted = options.get("from_render")
    if wanted:
        entry = find_render(project, wanted)
        if not entry or entry.get("kind") != "image":
            raise KeyError("No edited photo {0} to animate".format(wanted))
        return folder / "renders" / Path(entry["url"]).name
    edits = [r for r in variant.get("renders", []) if r.get("kind") == "image"]
    if edits:
        newest = max(edits, key=lambda r: r.get("created_at", 0))
        log("Animating the newest edit of this prompt")
        return folder / "renders" / Path(newest["url"]).name
    instruction = (variant.get("image_edit_instruction") or "").strip()
    if not instruction:
        return folder / project["source"]
    log("No edited photo yet - editing it first with {0}".format(options["image_model"]))
    result = edit_still(keys, options["image_model"], instruction, [_uri_of(folder / project["source"])])
    return _save_data_uri(result["uri"], folder / "renders" / "{0}_first".format(render_id))


def _render_video(
    keys: Dict[str, str],
    project: Dict[str, Any],
    variant: Dict[str, Any],
    options: Dict[str, Any],
    log: Log,
) -> Dict[str, Any]:
    folder = store.project_dir(project["owner"], project["id"])
    render_id = store.new_id("r")
    mode = options.get("mode", "text")
    model = options["model"]
    # One rule everywhere: OpenRouter when the visitor has it, because it also serves
    # every non-Google model and reports what the render cost. Google direct is for the
    # visitor who only holds a Gemini key.
    backend = ("google" if keys.get("google") and google.supports_video(model)
               and not keys.get("openrouter") else "openrouter")
    if not keys.get("openrouter") and backend != "google":
        raise RuntimeError("{0} needs an OpenRouter key.".format(model))
    log("Rendering through {0}".format(backend))
    prompt = variant["prompt"]
    negative = (variant.get("negative_prompt") or "").strip()

    first_frame_uri: Optional[str] = None
    first_frame_url = ""
    source_frame_url = ""

    if mode == "animate":
        still = _first_frame_for_photo(keys, project, variant, options, render_id, log)
        prompt = (variant.get("video_prompt") or variant["prompt"]).strip()
        first_frame_uri = _uri_of(still)
        first_frame_url = store.media_url(project["id"], *still.relative_to(folder).parts)
        source_frame_url = project.get("source_url", "")
    elif mode == "frame_locked":
        source = folder / project["source"]
        still = extract_at(source, float(options.get("frame_time", 0.05)),
                           folder / "renders" / "{0}_source.jpg".format(render_id))
        source_frame_url = store.media_url(project["id"], "renders", still.name)
        instruction = (variant.get("image_edit_instruction") or "").strip()
        if instruction:
            log("Editing the first frame with {0}".format(options.get("image_model")))
            edited_uri = edit_frame(keys, options["image_model"], instruction + KEEP,
                                    [openrouter.file_data_uri(still, "image/jpeg")])
            edited = _save_data_uri(edited_uri, folder / "renders" / "{0}_first".format(render_id))
            first_frame_uri = _uri_of(edited)
            first_frame_url = store.media_url(project["id"], "renders", edited.name)
            log("First frame ready: {0}".format(edited.name))
        else:
            first_frame_uri = openrouter.file_data_uri(still, "image/jpeg")
            first_frame_url = source_frame_url

    log("Submitting to {0} ({1}s, {2})".format(model, options.get("duration"), options.get("resolution")))
    dest = folder / "renders" / "{0}.mp4".format(render_id)
    cost = None

    if backend == "google":
        operation = google.create_video(
            keys["google"], model=model, prompt=prompt,
            duration=options.get("duration"), resolution=options.get("resolution"),
            aspect_ratio=options.get("aspect_ratio"), generate_audio=options.get("generate_audio"),
            negative_prompt=negative, first_frame=first_frame_uri, last_frame=None,
        )
        log("Operation accepted, waiting for the render")
        uri = google.wait_for_video(keys["google"], operation, on_status=lambda s: log("Status: " + s))
        log("Downloading the clip")
        google.download_video(keys["google"], uri, dest)
    else:
        job = openrouter.create_video(
            keys["openrouter"], model=model, prompt=prompt,
            duration=options.get("duration"), resolution=options.get("resolution"),
            aspect_ratio=options.get("aspect_ratio"), seed=options.get("seed"),
            generate_audio=options.get("generate_audio"), negative_prompt=negative,
            first_frame=first_frame_uri, last_frame=None,
        )
        job_id = job.get("id")
        if not job_id:
            raise openrouter.OpenRouterError("No job id returned: {0}".format(job))
        log("Job {0} accepted, waiting for the render".format(job_id))
        final = openrouter.wait_for_video(keys["openrouter"], job_id, on_status=lambda s: log("Status: " + s))
        urls = final.get("unsigned_urls") or []
        if not urls:
            raise openrouter.OpenRouterError("Completed job returned no video URL.")
        log("Downloading the clip")
        openrouter.download_video(keys["openrouter"], urls[0], dest)
        cost = (final.get("usage") or {}).get("cost")
    poster = make_poster(dest, folder / "renders" / "{0}.jpg".format(render_id))

    entry = {
        "id": render_id,
        "variant_id": variant["id"],
        "kind": "video",
        "url": store.media_url(project["id"], "renders", dest.name),
        "poster": store.media_url(project["id"], "renders", poster.name) if poster else "",
        "first_frame": first_frame_url,
        "source_frame": source_frame_url,
        "from_render": options.get("from_render") or "",
        "model": model,
        "mode": mode,
        "prompt": prompt,
        "negative_prompt": negative,
        "duration": options.get("duration"),
        "resolution": options.get("resolution"),
        "aspect_ratio": options.get("aspect_ratio"),
        "generate_audio": options.get("generate_audio"),
        "seed": options.get("seed"),
        "cost": cost,
        "backend": backend,
        "created_at": store.now(),
    }
    # The caller stores this under the project lock; appending here would write
    # through a copy of the project that may be a minute stale.
    log("Done - {0}".format(dest.name))
    return entry
