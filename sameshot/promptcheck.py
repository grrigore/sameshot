"""Rule checks for a generated Veo prompt.

Every rule here exists because a real render went wrong: camera drift, a subject
that changed halfway through, an edit that only reached the Style line, a negative
prompt written as instructions. The checker is used twice - offline over the eval
set, and at generation time, where a failed check triggers one retry with the
violations handed back to the model.
"""
import re
from typing import Any, Dict, List, Optional

BLOCK_RE = re.compile(r"^\[(\d{2}):(\d{2})-(\d{2}):(\d{2})\]\s*(.+)$", re.MULTILINE)
INSTRUCTIVE = re.compile(r"\b(no|not|don'?t|without|avoid|never|exclude)\b", re.IGNORECASE)

# Edits that change the whole frame rather than one object in it, with the words a
# writer legitimately uses instead of repeating the instruction verbatim.
GLOBAL_EDITS = {
    "night": ("night", "moon", "moonlit", "moonlight", "starry", "dark", "nocturnal"),
    "dusk": ("dusk", "twilight", "sunset", "golden hour", "dimming", "darkening", "evening",
             "last light", "fading light", "gloaming"),
    "dawn": ("dawn", "sunrise", "first light", "early light"),
    "rain": ("rain", "raindrop", "downpour", "wet", "drizzle", "storm", "puddle"),
    "snow": ("snow", "snowfall", "flurries", "frost", "icy", "white"),
    "fog": ("fog", "mist", "haze", "foggy"),
    "storm": ("storm", "thunder", "lightning", "gale", "squall"),
    "winter": ("winter", "snow", "frost", "cold", "bare"),
    "underwater": ("underwater", "submerged", "bubbles", "caustics"),
    "monochrome": ("monochrome", "black and white", "greyscale", "grayscale", "desaturated"),
    "sepia": ("sepia", "amber", "aged", "faded"),
    "slow motion": ("slow motion", "slow-motion", "high frame rate", "120 fps", "240 fps"),
    "overcast": ("overcast", "cloudy", "diffused", "grey sky", "flat light"),
    "sunny": ("sunny", "sunlight", "bright sun", "hard sun"),
}
# An edit that is itself about the camera is allowed to move the camera. The list has
# to cover how people actually phrase it - "handheld documentary feel" is a camera note.
CAMERA_HINTS = (
    "camera", "shot", "angle", "zoom", "pan", "tilt", "dolly", "crane", "jib", "lens",
    "framing", "frame", "close-up", "closeup", "wide", "telephoto", "macro", "handheld",
    "steadicam", "gimbal", "tracking", "static", "locked", "drone", "aerial", "orbit",
    "pov", "point of view", "over the shoulder", "push in", "pull out", "cinematograph",
    "focal", "focus",
    # A format change is an optics change: a camcorder look brings its own depth of field.
    "camcorder", "vhs", "hi8", "8mm", "16mm", "35mm", "film stock", "footage", "anamorphic",
)


def blocks_of(prompt: str) -> List[Dict[str, Any]]:
    out = []
    for match in BLOCK_RE.finditer(prompt):
        start = int(match.group(1)) * 60 + int(match.group(2))
        end = int(match.group(3)) * 60 + int(match.group(4))
        body = match.group(5).strip()
        camera = body.split(".")[0].strip()
        out.append({"start": start, "end": end, "body": body, "camera": camera})
    return out


def _terms(camera_clause: str) -> List[str]:
    """The camera facts of a block, as comparable phrases."""
    cleaned = re.sub(r"[^a-z0-9 -]", " ", camera_clause.lower())
    cleaned = cleaned.replace(" and ", ", ")
    return [part.strip() for part in re.split(r",|  +", cleaned) if part.strip()]


def check(
    prompt: str,
    negative: str = "",
    base_prompt: str = "",
    change: str = "",
    duration: Optional[int] = None,
    word_budget: int = 220,
) -> List[str]:
    """Return a list of human-readable violations. Empty means the prompt is clean."""
    problems: List[str] = []
    blocks = blocks_of(prompt)
    lowered = change.lower()
    global_keys = [key for key in GLOBAL_EDITS if key in lowered]
    is_camera_edit = any(hint in lowered for hint in CAMERA_HINTS)

    # --- shape ------------------------------------------------------------
    if not prompt.strip().lower().startswith("subject:"):
        problems.append("missing the `Subject:` line at the top")
    if "style:" not in prompt.lower():
        problems.append("missing the closing `Style:` line")
    if not blocks:
        return problems + ["no [MM:SS-MM:SS] shot blocks at all"]

    subject_line = prompt.strip().splitlines()[0] if prompt.strip() else ""
    if subject_line.lower().startswith("subject:") and len(subject_line.split()) > 50:
        problems.append("the Subject line runs {0} words; it is a description, not a second script".format(
            len(subject_line.split())))

    words = len(prompt.split())
    if words > word_budget:
        problems.append("prompt is {0} words, over the {1}-word budget".format(words, word_budget))
    for block in blocks:
        if len(block["body"].split()) > 45:
            problems.append("block [{0}] runs {1} words; keep one idea per shot".format(
                block["start"], len(block["body"].split())))

    # --- timing -----------------------------------------------------------
    if blocks[0]["start"] != 0:
        problems.append("first block starts at {0}s, not 00:00".format(blocks[0]["start"]))
    for earlier, later in zip(blocks, blocks[1:]):
        if later["start"] != earlier["end"]:
            problems.append("gap or overlap between {0}s and {1}s".format(earlier["end"], later["start"]))
    if duration and blocks[-1]["end"] != duration:
        problems.append("blocks end at {0}s but the render is {1}s".format(blocks[-1]["end"], duration))

    # --- sound ------------------------------------------------------------
    silent = [b["start"] for b in blocks if "sfx:" not in b["body"].lower()]
    if silent:
        problems.append("no SFX clause in block(s) at {0}s - Veo will invent a sound bed".format(
            ", ".join(str(s) for s in silent)))

    # --- camera fidelity --------------------------------------------------
    # Extra detail (adding "normal lens") is fine; dropping or swapping the shot
    # size, angle or move is the drift that ruins the comparison.
    if base_prompt and not is_camera_edit:
        base_blocks = blocks_of(base_prompt)
        if len(base_blocks) != len(blocks):
            problems.append("{0} shot blocks against {1} in the original".format(len(blocks), len(base_blocks)))
        else:
            drifted = []
            for block, original in zip(blocks, base_blocks):
                kept = _terms(block["camera"])
                for term in _terms(original["camera"]):
                    if not any(term in candidate for candidate in kept):
                        drifted.append((block["start"], term))
                        break
            if drifted:
                problems.append("camera changed at {0}".format(
                    ", ".join("{0}s (lost '{1}')".format(t, term) for t, term in drifted)))

    # --- global edits reach every block -----------------------------------
    if global_keys:
        words = tuple(word for key in global_keys for word in GLOBAL_EDITS[key])
        missing = [b["start"] for b in blocks if not any(word in b["body"].lower() for word in words)]
        if missing:
            problems.append("the edit is absent from block(s) at {0}s; Veo weighs each block alone".format(
                ", ".join(str(m) for m in missing)))

    # --- negative prompt --------------------------------------------------
    if negative:
        if INSTRUCTIVE.search(negative):
            problems.append("negative prompt uses instructive words; list plain nouns instead")
        if "subtitle" not in negative.lower() and "caption" not in negative.lower():
            problems.append("negative prompt does not exclude subtitles/captions")

    return problems
