"""Apply a text edit to a clip's spec and write the prompt that regenerates it.

The prompt format follows Google's Veo 3.1 prompting guide: a five-part structure
(cinematography + subject + action + context + style) and, for a clip with cuts,
one bracketed `[00:00-00:02]` block per shot. Prose like "at 3s the camera cuts"
is paraphrase; the bracketed form is what the model actually follows, which is why
camera angles used to drift between the original and the render.
"""
import json
from typing import Any, Callable, Dict, List, Optional

from . import openrouter, promptcheck

SYSTEM = (
    "You are a prompt engineer for Google Veo. You receive the structured description of an "
    "existing clip plus an edit instruction, and you write the prompt that regenerates that clip "
    "with ONLY the requested edit applied.\n"
    "\n"
    "PROMPT FORMAT (this is the shape Veo is trained on - follow it exactly):\n"
    "  Subject: <every subject, described once, richly: type, build, colour, markings, wardrobe>\n"
    "  [00:00-00:03] <composition>, <angle>, <camera move>, <lens and depth of field>. "
    "<short subject tag> <one action, with its direction>. <ambience in 2-5 words>. SFX: <sound>.\n"
    "  ... one block per shot, in order, covering the full duration with no gaps ...\n"
    "  Style: <live action or animation, grade, grain, frame rate, aspect ratio, key light>\n"
    "\n"
    "LENGTH. The whole prompt stays under 220 words, and each block is ONE sentence of action "
    "plus its camera clause and SFX. Veo handles one clear idea per shot; an overstuffed block "
    "makes it drop details, and the details it drops are not the ones you would choose.\n"
    "\n"
    "THE SUBJECT LINE IS A CHARACTER SHEET. Describe each subject there in full, then refer to it "
    "in the blocks by a SHORT tag of two to four words, identical in every block - 'the golden "
    "retriever', 'the black-coated retriever'. Identical wording is what holds a subject together "
    "across shots; restating the whole description in every block only burns the word budget.\n"
    "\n"
    "CAMERA IS NOT YOURS TO CHANGE. Copy the composition, angle, lens and movement of every shot "
    "from the spec, one block per shot, using film vocabulary: wide shot, medium close-up, low "
    "angle, dolly in, tracking alongside, rack focus, shallow depth of field. Reframing the "
    "original is the most common way one of these renders goes wrong - unless the edit is itself "
    "about the camera. Keep the camera clause separate from the action clause.\n"
    "\n"
    "APPLY ONLY THE REQUESTED EDIT, plus what necessarily follows from it. Five rules learned the "
    "hard way:\n"
    "1. CONTRADICTORY LABELS. If the edit conflicts with a label in the spec (breed 'golden "
    "retriever' vs black fur), drop the label and describe the physical traits, or use a label "
    "that fits ('flat-coated retriever'). 'Golden retriever with black fur' is two instructions "
    "fighting each other and returns a golden dog.\n"
    "2. COMPENSATE THE LIGHTING. If the edit changes how bright or dark the subject is, the old "
    "lighting no longer works. Backlight on golden fur reads as glow; on black fur it reads as a "
    "silhouette with no detail. Add fill or rim light and ask for visible texture in the new tone.\n"
    "3. ECHO GLOBAL CHANGES PER BLOCK, BRIEFLY. Time of day, weather, season and grade must appear "
    "in every block, because Veo weighs each block on its own - but as a 2-5 word clause "
    "('moonlit wet sand', 'in heavy rain'), never as a sentence repeated verbatim six times.\n"
    "4. NAME THE AMBIENT SOUND. Veo generates audio and invents a sound bed when none is given - "
    "studio laughter, crowds, music. Every block gets an SFX clause naming what is actually heard.\n"
    "5. REFLECTIONS AND SHADOWS FOLLOW THE SUBJECT. Where the spec has wet ground, water, glass or a "
    "mirror, say the subject's reflection matches its new look in the blocks where it is visible; "
    "an edited subject over its old reflection is the first thing a viewer notices.\n"
    "\n"
    "NEGATIVE PROMPT: a comma-separated list of things to exclude, as plain nouns. Never "
    "instructive language - not 'no walls' or 'without text' but 'walls, text'. Always include "
    "subtitles, captions and on-screen text, plus any watermark the read found.\n"
    "\n"
    "You answer with valid JSON only."
)

OUTPUT_SHAPE = {
    "prompt": (
        "the finished Veo prompt, under 220 words: the Subject line, one [MM:SS-MM:SS] block per "
        "shot covering the whole duration, then the Style line. Plain text, newline between blocks."
    ),
    "negative_prompt": "comma-separated things to exclude, descriptive nouns only",
    "image_edit_instruction": (
        "one short sentence telling an image model how to edit the clip's first frame so it matches "
        "the change, keeping the same framing, pose, background and lighting"
    ),
    "changed": ["short list: what changed compared to the original"],
    "preserved": ["short list: what was deliberately kept identical"],
}

NO_CHANGE = "No change. Reproduce the clip as faithfully as possible."


def compose(
    client: Any,
    spec: Dict[str, Any],
    change: str = "",
    duration: int = 8,
    base_prompt: str = "",
    log: Optional[Callable[[str], None]] = None,
) -> Dict[str, Any]:
    """With `change`, apply the edit. Without it, just write the prompt for the clip as it is.

    `duration` is the length the render will actually be, so the shot blocks are re-timed to
    fit it: a 10 s source asked for an 8 s render needs its cuts compressed, not truncated.
    """
    instruction = change.strip() or NO_CHANGE
    source_duration = spec.get("duration_seconds") or duration
    user = "\n\n".join([
        "Spec of the existing clip:",
        json.dumps(spec, ensure_ascii=False, indent=2),
        "Requested edit: " + instruction,
        "Target duration: {0} seconds (the source is {1} seconds). Re-time the shots proportionally "
        "so the blocks span exactly 00:00 to {2}, keeping the same order and the same relative "
        "weight - never leave a gap and never run past the end.".format(
            duration, source_duration, "00:{0:02d}".format(int(duration))),
        "Answer with JSON in exactly this shape:",
        json.dumps(OUTPUT_SHAPE, ensure_ascii=False, indent=2),
    ])
    messages = [openrouter.text_message("system", SYSTEM), openrouter.text_message("user", user)]
    result = _ask(client, messages)

    # The rules are checkable, so check them instead of hoping. One retry with the
    # violations quoted back fixes almost everything: a block left in daylight, a
    # camera clause quietly rewritten, a negative prompt written as instructions.
    problems = _inspect(result, change, duration, base_prompt)
    if problems:
        if log:
            log("Prompt broke {0} rule(s) - asking for a fix".format(len(problems)))
        messages.append(openrouter.text_message("assistant", json.dumps(result, ensure_ascii=False)))
        messages.append(openrouter.text_message("user", "\n".join([
            "That prompt breaks rules you were given:",
            "\n".join("- " + problem for problem in problems),
            "Return the same JSON with those fixed and nothing else changed.",
        ])))
        retried = _ask(client, messages)
        still = _inspect(retried, change, duration, base_prompt)
        if log:
            log("After the fix: {0}".format("clean" if not still else "; ".join(still)))
        if len(still) < len(problems):
            retried["violations"] = still
            return retried
    result["violations"] = problems
    return result


def _ask(client: Any, messages: List[Dict[str, Any]]) -> Dict[str, Any]:
    message = client.chat(messages, json_mode=True, temperature=0.3, max_tokens=4000)
    result = openrouter.parse_json(message.get("content") or "")
    if not result.get("prompt"):
        raise openrouter.OpenRouterError("Model returned no `prompt`.")
    return result


def _inspect(result: Dict[str, Any], change: str, duration: int, base_prompt: str) -> List[str]:
    return promptcheck.check(
        result.get("prompt", ""),
        (result.get("negative_prompt") or ""),
        base_prompt=base_prompt,
        change=change,
        duration=duration,
    )
