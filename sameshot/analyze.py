"""Turn a video into a structured, model-readable description of what is on screen."""
import json
from pathlib import Path
from typing import Any, Dict, List

from . import openrouter
from .frames import Frame

# Above this, the base64 payload gets unwieldy, so we fall back to keyframes.
MAX_INLINE_VIDEO_MB = 25

SPEC_SHAPE = {
    "summary": "one sentence: what happens in the clip",
    "subjects": [
        {
            "id": "short slug, e.g. dog",
            "what": "what it is (dog, person, car ...)",
            "appearance": "colour, breed/type, size, fur/material, markings, accessories - be specific "
                          "enough that the same subject could be redrawn from this line alone",
            "action": "what it does, including the pace of the motion",
        }
    ],
    "environment": "location, background, weather, time of day, set dressing",
    "lighting": "source, direction, hardness, colour temperature, how it falls on the subject",
    "style": "overall look: live action / animation / 3D, grading, grain, aspect ratio, apparent fps",
    # One entry per CUT, using film vocabulary - this is what the render is rebuilt from.
    "shots": [
        {
            "start": "start second, number",
            "end": "end second, number",
            "shot_size": "extreme wide / wide / medium wide / medium / medium close-up / close-up / extreme close-up",
            "angle": "eye level / low angle / high angle / overhead / dutch angle",
            "camera_move": "static / slow pan left / tracking alongside / dolly in / crane up / handheld follow / POV",
            "lens": "wide-angle / normal / telephoto, plus depth of field",
            "subject_action": "what the subject does in this shot",
            "framing": "where the subject sits in frame and which way it travels (left to right, towards camera ...)",
            "sfx": "what is heard in this shot",
        }
    ],
    "audio": "overall sound bed",
    "negative": "artefacts actually visible or worth excluding: watermark, on-screen text, deformed limbs",
}

SYSTEM = (
    "You are a video supervisor and a director of photography. You describe a clip the way a "
    "text-to-video model: concrete, visual, unambiguous. You describe only what is actually "
    "there - you never invent details the footage does not support. You answer with valid JSON only."
)


def _instructions(duration: float, hint: str, extra: str) -> str:
    blocks = [
        "Clip length: {0:.1f} seconds.".format(duration),
        extra,
        "Describe it by filling in exactly this JSON structure (same keys):",
        json.dumps(SPEC_SHAPE, ensure_ascii=False, indent=2),
        "Be concrete and visual: colours, materials, speed and direction of motion. "
        "`shots` is the important part: one entry per CUT, in order, covering the whole clip with no "
        "gaps. Use standard film vocabulary for shot_size, angle and camera_move - the words a DP "
        "would use - because a video model is trained on exactly those terms. If the camera changes "
        "mid-shot, say so in camera_move.",
    ]
    if hint:
        blocks.append("Context from the user (the prompt the video came from): " + hint)
    return "\n\n".join(b for b in blocks if b)


def analyze(
    client: Any,
    video: Path,
    frames: List[Frame],
    duration: float,
    hint: str = "",
    mode: str = "auto",
    log: Any = None,
) -> Dict[str, Any]:
    """Analyse the clip.

    `video` mode sends the whole file, so the model sees real motion, timing and audio.
    `frames` mode sends sampled stills - cheaper, and the fallback for large files.
    """
    size_mb = video.stat().st_size / (1024 * 1024)
    use_video = mode == "video" or (mode == "auto" and size_mb <= MAX_INLINE_VIDEO_MB)

    return _call(client, video, duration, hint, use_video, frames, log)


def _call(
    client: Any,
    video: Path,
    duration: float,
    hint: str,
    use_video: bool,
    frames: List[Frame],
    log: Any,
) -> Dict[str, Any]:
    size_mb = video.stat().st_size / (1024 * 1024)
    if use_video:
        if log:
            log("Sending the full clip ({0:.1f} MB) to {1}".format(size_mb, client.label))
        prompt = _instructions(
            duration, hint,
            "You are given the complete video file. Watch the motion, not just single frames.",
        )
        parts = [
            openrouter.text_part(prompt),
            openrouter.video_part(openrouter.file_data_uri(video, "video/mp4")),
        ]
    else:
        if log:
            log("Clip is {0:.1f} MB - sending {1} keyframes to {2}".format(size_mb, len(frames), client.label))
        prompt = _instructions(
            duration, hint,
            "You are given {0} keyframes in chronological order, taken from ONE continuous clip. "
            "Describe the clip, not the individual images.".format(len(frames)),
        )
        parts = [openrouter.text_part(prompt)]
        for frame in frames:
            parts.append(openrouter.text_part("frame {0} @ {1:.2f}s".format(frame.index + 1, frame.timestamp)))
            parts.append(openrouter.image_part(frame.data_uri()))

    message = client.chat(
        [openrouter.text_message("system", SYSTEM), openrouter.user_parts(*parts)],
        json_mode=True,
        temperature=0.1,
        max_tokens=6000,
    )
    spec = openrouter.parse_json(message.get("content") or "")
    spec["duration_seconds"] = round(duration, 2)
    spec["_source"] = "video" if use_video else "frames"
    return spec
