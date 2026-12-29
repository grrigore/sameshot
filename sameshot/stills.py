"""Photos: the same loop as clips - read it, change one thing, get it back - for a still.

A photo has no timeline, no cuts and no sound, so two of the video rules fall away
(echoing global changes per block, naming the ambient sound). The rest carry over, because
they are about how image models read words, not about time: contradictory labels, lighting
that no longer fits the edited subject, and reflections that have to follow it.

One edit produces three texts:
  prompt                  the edited photo described from scratch - what the diff view shows
                          against the original, and a text-to-image prompt in its own right
  image_edit_instruction  what an image-editing model is told while it looks at the photo
  video_prompt            how Veo animates the edited photo when it is used as a first frame
"""
import json
import re
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import openrouter

IMAGE_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}

SPEC_SHAPE = {
    "summary": "one sentence: what the photo shows",
    "subjects": [
        {
            "id": "short slug, e.g. dog",
            "what": "what it is (dog, person, bottle, car ...)",
            "appearance": "colour, type, size, material, markings, accessories - specific enough that "
                          "the same subject could be redrawn from this line alone",
            "action": "pose, or what it is doing",
        }
    ],
    "environment": "location, background, surfaces, props, weather, time of day",
    "lighting": "source, direction, hardness, colour temperature, how it falls on the subject",
    "style": "photo / illustration / 3D render, grade, grain, depth of field, aspect ratio",
    "camera": "shot size, angle, lens, and where each subject sits in the frame",
    "text": "any visible text, logo or label, exactly as written - empty if none",
    "reflections": "every reflection actually visible: what is mirrored in which surface (the dog in the wet "
                   "sand, the bottle in the table top) - empty if none is visible, even on glass or stone",
    "negative": "artefacts actually visible or worth excluding: watermark, deformed hands, stray text",
}

READ_SYSTEM = (
    "You are a photo editor and a director of photography. You describe a photo the way an image "
    "model needs it: concrete, visual, unambiguous. You describe only what is actually there - you "
    "never invent details the image does not support. You answer with valid JSON only."
)

EDIT_SYSTEM = (
    "You are a retoucher and a prompt engineer for image and video models. You receive the "
    "structured description of an existing photo plus an edit instruction, and you write the texts "
    "that produce that photo with ONLY the requested edit applied.\n"
    "\n"
    "1. `prompt`: the edited photo described from scratch, under 150 words, in this shape:\n"
    "   Subject: <every subject, described once, richly>\n"
    "   Scene: <setting and props>  Camera: <shot size, angle, lens, composition>\n"
    "   Light: <sources and direction>  Style: <medium, grade, depth of field>\n"
    "   Copy everything the edit does not touch, word for word where possible.\n"
    "2. `image_edit_instruction`: one or two sentences for an image-editing model that is looking at "
    "the original photo. Say exactly what to change, then what must stay identical - framing, pose, "
    "background, light, and any text or logo - unless the edit is about that thing.\n"
    "   Then `scope`, how much of the frame the edit should touch - one word:\n"
    "   `detail`: a small part changes, or a small thing is added or removed (a collar, a label, a "
    "ball, a sprig) - well under a tenth of the frame;\n"
    "   `subject`: a whole subject changes or is removed (the dog turns black, the dog is gone);\n"
    "   `scene`: ground, background, weather, light or time of day;\n"
    "   `camera`: the framing itself is what the user wants changed.\n"
    "3. `video_prompt`: a Veo prompt that animates the edited photo, used as the first frame, for the "
    "target duration. Shape: a `Subject:` line, then `[00:00-00:0N]` blocks that open with the camera "
    "(keep the photo's framing; at most a slow push-in or drift), one small natural motion each, and "
    "`SFX: <what is heard>`, then a `Style:` line. Nothing new enters the frame.\n"
    "\n"
    "Rules learned from failed edits:\n"
    "- CONTRADICTORY LABELS. If the edit conflicts with a label in the description (breed 'golden "
    "retriever' vs black fur), drop the label and describe the physical traits instead. 'Golden "
    "retriever with black fur' is two instructions fighting, and the model keeps the golden dog.\n"
    "- COMPENSATE THE LIGHTING. If the edit makes the subject much darker or brighter, the old light "
    "no longer works: backlight on black fur is a silhouette. Add fill or rim light and ask for "
    "visible texture in the new tone.\n"
    "- TEXT AND LOGOS ARE SACRED. Product names, labels and logos are kept exactly as written unless "
    "the edit is about them. An ad with a misspelt brand is unusable.\n"
    "- THE CAMERA IS NOT YOURS TO CHANGE unless the edit is about the camera.\n"
    "- REFLECTIONS AND SHADOWS FOLLOW THE SUBJECT. An image model repaints the subject and leaves "
    "its reflection alone: a black dog over a golden reflection in wet sand. When the description "
    "lists a visible reflection, the image_edit_instruction says that reflection changes with the "
    "subject. Shadows change shape and size with it too.\n"
    "- NO NEW REFLECTIONS. The reverse fails just as visibly: name a reflection the photo does not "
    "have and the model paints a mirror image onto a matte table. When the description lists no "
    "reflection, never mention one; say the surface keeps its finish instead. Only an edit that "
    "brings a reflective surface (a wet street, a glossy table) gets a new reflection.\n"
    "- PLACEMENT AND CONTACT. Something added gets a concrete place: which surface it rests on and "
    "where in the frame ('on the sand at the lower right, ahead of the front paws'), at a size that "
    "fits the scene, with a contact shadow. Never in the air, thrown or floating unless the user "
    "asks for that - 'in front of the dog' is a place on the ground, not a ball in flight; a thing "
    "in flight makes the image model compose a new scene around it. Something that now stands on new ground meets it: paw prints "
    "in snow, wet paws in water. Everything already in the frame keeps its exact size and place: "
    "say so by name ('the dog stays the same size, in the same spot').\n"
    "\n"
    "`negative_prompt` is a comma-separated list of plain nouns, never instructions ('text', not "
    "'no text'). You answer with valid JSON only."
)

OUTPUT_SHAPE = {
    "prompt": "the edited photo described from scratch, under 150 words",
    "image_edit_instruction": "one or two sentences for the image-editing model; empty when there is no edit",
    "scope": "detail | subject | scene | camera - how much of the frame the edit should touch",
    "video_prompt": "the Veo prompt that animates the edited photo as its first frame",
    "negative_prompt": "comma-separated things to exclude, plain nouns",
    "changed": ["short list: what changed compared to the original"],
    "preserved": ["short list: what was deliberately kept identical"],
}

NO_CHANGE = "No change. Describe the photo exactly as it is."


def mime_of(path: Path) -> str:
    return IMAGE_TYPES.get(path.suffix.lower(), "image/jpeg")


def analyze(client: Any, image: Path, hint: str = "", log: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    """Read a photo into the same kind of spec a clip gets, minus time and sound."""
    if log:
        log("Sending the photo to " + client.label)
    blocks = [
        "Describe this photo by filling in exactly this JSON structure (same keys):",
        json.dumps(SPEC_SHAPE, ensure_ascii=False, indent=2),
        "Be concrete and visual: colours, materials, textures, where things sit in the frame. Use the "
        "words a photographer would use for shot size, angle and lens.",
    ]
    if hint:
        blocks.append("Context from the user: " + hint)
    message = client.chat(
        [openrouter.text_message("system", READ_SYSTEM),
         openrouter.user_parts(openrouter.text_part("\n\n".join(blocks)),
                               openrouter.image_part(openrouter.file_data_uri(image, mime_of(image))))],
        json_mode=True, temperature=0.1, max_tokens=4000,
    )
    spec = openrouter.parse_json(message.get("content") or "")
    spec["_source"] = "image"
    return spec


# Words in a photo's description that mean something in it mirrors the subject. Whole
# words only: "ice" must not fire on "nice" or "device".
# A surface that can mirror something. Only decides whether an edit *brings* reflections
# ("on a wet street"); whether the photo *has* one is in its description (`has_reflection`).
REFLECTIVE = re.compile(
    r"\b(reflect\w*|mirror\w*|wet|water\w*|puddles?|glass|glossy|polished|chrome|lakes?|"
    r"pools?|ponds?|ice|icy|shiny|lacquer\w*|marble)\b")
REFLECTION_WORDS = ("reflection", "reflected", "reflects", "mirror image", "mirrored")


REFLECTION_SEEN = re.compile(r"\b(reflect(?:s|ed|ing|ion|ions)|mirror(?:s|ed|ing)?)\b")


SCOPES = ("detail", "subject", "scene", "camera")
ADDS = re.compile(r"^\s*(add|put|place|insert|drop)\b", re.IGNORECASE)
AIRBORNE = re.compile(r"\b(mid[- ]?air|in the air|airborne|in flight|floating|hovering|levitating)\b")
ASKED_FOR_AIR = re.compile(r"\b(air|fly\w*|flies|flight|throw\w*|toss\w*|jump\w*|float\w*|hover\w*|catch\w*|"
                           r"bounc\w*|sky|fall\w*)\b", re.IGNORECASE)


def scope_of(result: Dict[str, Any]) -> str:
    """The rewriter's own word for how much should change; anything else means 'not said'."""
    scope = str(result.get("scope") or "").strip().lower()
    return scope if scope in SCOPES else ""


def is_reflective(spec: Dict[str, Any]) -> bool:
    return bool(REFLECTIVE.search(json.dumps(spec, ensure_ascii=False).lower()))


def has_reflection(spec: Dict[str, Any]) -> bool:
    """The description says something is mirrored in the photo, not just that a surface could."""
    if "reflections" in spec:
        return bool(str(spec.get("reflections") or "").strip())
    return bool(REFLECTION_SEEN.search(json.dumps(spec, ensure_ascii=False).lower()))


def check(result: Dict[str, Any], spec: Dict[str, Any], change: str) -> List[str]:
    """Rule violations in a photo edit. Empty means clean."""
    problems: List[str] = []
    instruction = (result.get("image_edit_instruction") or "").lower()
    mentions = bool(REFLECTION_SEEN.search(instruction))
    if change.strip() and has_reflection(spec) and not any(word in instruction for word in REFLECTION_WORDS):
        problems.append(
            "the photo shows a reflection but the image_edit_instruction never says the reflection changes "
            "with the subject - the image model will repaint the subject and keep the old reflection")
    elif change.strip() and not has_reflection(spec) and mentions and not is_reflective({"change": change}):
        problems.append(
            "the photo shows no reflection but the image_edit_instruction mentions one - the image model "
            "will paint a new mirror image onto the surface; say the surface keeps its finish instead")
    if ADDS.search(change) and AIRBORNE.search(instruction) and not ASKED_FOR_AIR.search(change):
        problems.append(
            "the user did not ask for anything in the air, but the image_edit_instruction puts the added "
            "thing there - rest it on a surface that is in the photo and say where in the frame")
    negative = result.get("negative_prompt") or ""
    if re.search(r"\b(no|not|without|avoid|never)\b", negative, re.IGNORECASE):
        problems.append("negative prompt uses instructive words; list plain nouns instead")
    return problems


def compose(
    client: Any,
    spec: Dict[str, Any],
    change: str = "",
    duration: int = 8,
    log: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """With `change`, the texts for the edited photo; without it, for the photo as it is.

    The checkable rules are checked; one retry with the violations quoted back fixes nearly
    all of them, the same loop the clip rewriter runs.
    """
    instruction = change.strip() or NO_CHANGE
    user = "\n\n".join([
        "Description of the existing photo:",
        json.dumps(spec, ensure_ascii=False, indent=2),
        "Requested edit: " + instruction,
        "Target video duration: {0} seconds, so the video_prompt blocks span exactly 00:00 to 00:{0:02d}."
        .format(int(duration)),
        "Answer with JSON in exactly this shape:",
        json.dumps(OUTPUT_SHAPE, ensure_ascii=False, indent=2),
    ])
    messages = [openrouter.text_message("system", EDIT_SYSTEM), openrouter.text_message("user", user)]
    result = _ask(client, messages)
    problems = check(result, spec, change)
    if problems:
        if log:
            log("Edit broke {0} rule(s) - asking for a fix".format(len(problems)))
        messages.append(openrouter.text_message("assistant", json.dumps(result, ensure_ascii=False)))
        messages.append(openrouter.text_message("user", "\n".join([
            "That answer breaks rules you were given:",
            "\n".join("- " + problem for problem in problems),
            "Return the same JSON with those fixed and nothing else changed.",
        ])))
        retried = _ask(client, messages)
        still = check(retried, spec, change)
        if len(still) < len(problems):
            result, problems = retried, still
    if change.strip() and not (result.get("image_edit_instruction") or "").strip():
        # The edit model needs an instruction; the user's own words are a fair fallback.
        result["image_edit_instruction"] = change.strip()
    if log:
        log("Edit written: " + (result.get("image_edit_instruction") or "no change")[:120])
    result["violations"] = problems
    result["scope"] = scope_of(result) if change.strip() else ""
    return result


def _ask(client: Any, messages: List[Dict[str, Any]]) -> Dict[str, Any]:
    message = client.chat(messages, json_mode=True, temperature=0.3, max_tokens=3000)
    result = openrouter.parse_json(message.get("content") or "")
    if not result.get("prompt"):
        raise openrouter.OpenRouterError("Model returned no `prompt`.")
    return result
