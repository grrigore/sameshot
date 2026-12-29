"""The prompt rules and the retry loop, against stubbed models - no credits involved."""
import importlib.util
import json

import pytest

from conftest import ROOT
from sameshot import edit as edit_mod
from sameshot import generate, google, openrouter


def test_eval_catches_every_planted_failure_and_passes_clean_prompts():
    spec = importlib.util.spec_from_file_location("eval_run", ROOT / "eval" / "run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.main() == 0


BASE = "\n".join([
    "Subject: Golden Retriever, light golden fur, red collar.",
    "[00:00-00:04] Wide shot, low angle, tracking alongside. The golden retriever runs along the shoreline. Sunlit sand. SFX: Panting, waves.",
    "[00:04-00:08] Medium shot, eye level, dolly out. The golden retriever runs towards the lens. Sunlit sand. SFX: Panting, waves.",
    "Style: Live action, naturalistic grade, warm sunlight, 16:9, 24 fps.",
])
# Breaks two rules: the night never reaches the second block, and the negative prompt is
# written as an instruction.
BAD = {
    "prompt": "\n".join([
        "Subject: Golden Retriever, light golden fur, red collar.",
        "[00:00-00:04] Wide shot, low angle, tracking alongside. The golden retriever runs along the shoreline. Moonlit sand. SFX: Panting, waves.",
        "[00:04-00:08] Medium shot, eye level, dolly out. The golden retriever runs towards the lens. Sunlit sand. SFX: Panting, waves.",
        "Style: Live action, cool night grade, moonlight, 16:9, 24 fps.",
    ]),
    "negative_prompt": "no daylight, without sun",
    "changed": ["night"], "preserved": ["camera"],
}
GOOD = dict(BAD, prompt=BAD["prompt"].replace("Sunlit sand", "Moonlit sand"),
            negative_prompt="daylight, sun, watermark, subtitles, captions")


class ScriptedModel:
    """Answers with the given replies in order and records what it was asked."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = []

    def chat(self, messages, **kwargs):
        self.calls.append(list(messages))
        return {"content": json.dumps(self.replies[len(self.calls) - 1])}


def test_broken_rules_are_quoted_back_and_fixed():
    model = ScriptedModel(BAD, GOOD)
    result = edit_mod.compose(model, {"summary": "dog"}, "at night", duration=8, base_prompt=BASE)
    assert len(model.calls) == 2
    assert result["violations"] == []
    assert "Sunlit" not in result["prompt"]
    feedback = model.calls[1][-1]["content"]
    assert "breaks rules" in feedback


def test_clean_answer_needs_no_retry():
    model = ScriptedModel(GOOD)
    result = edit_mod.compose(model, {"summary": "dog"}, "at night", duration=8, base_prompt=BASE)
    assert len(model.calls) == 1
    assert result["violations"] == []


def test_frame_edit_prefers_openrouter(monkeypatch):
    seen = []
    monkeypatch.setattr(openrouter, "edit_image_billed",
                        lambda key, *a: seen.append(("openrouter", key)) or {"uri": "data:x", "cost": 0.1})
    monkeypatch.setattr(google, "edit_image", lambda key, *a: seen.append(("google", key)) or "data:x")
    generate.edit_frame({"openrouter": "or", "google": "g"}, "google/gemini-3-pro-image", "x", [])
    generate.edit_frame({"google": "g"}, "google/gemini-3-pro-image", "x", [])
    assert seen == [("openrouter", "or"), ("google", "g")]


def test_frame_edit_without_a_usable_key_says_so():
    with pytest.raises(RuntimeError, match="OpenRouter"):
        generate.edit_frame({"google": "g"}, "black-forest-labs/flux-kontext", "x", [])
