"""The photo rewriter's checkable rules and its one retry - stubbed model, no credits."""
import json

import pytest

from sameshot import stills

WET = {"summary": "a golden dog on wet sand", "environment": "beach, wet sand reflecting the dog, waves"}
# Glass and stone, but nothing mirrored: the case where naming a reflection invents one.
MATTE = {"summary": "a frosted glass bottle on a white marble table", "environment": "honed marble, linen curtain",
         "reflections": ""}
DRY = {"summary": "a golden dog on a lawn", "environment": "garden, short grass"}

FORGETS = {"prompt": "Subject: a black dog.", "image_edit_instruction": "Make the dog's fur black.",
           "video_prompt": "x", "negative_prompt": "text", "changed": ["fur"], "preserved": ["pose"]}
REMEMBERS = dict(FORGETS, image_edit_instruction="Make the dog's fur black, and its reflection in the wet sand too.")


class Scripted:
    label = "stub"

    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def chat(self, messages, **kwargs):
        self.calls.append(list(messages))
        return {"content": json.dumps(self.replies[min(len(self.calls), len(self.replies)) - 1])}


def test_forgotten_reflection_is_quoted_back_and_fixed():
    model = Scripted(FORGETS, REMEMBERS)
    result = stills.compose(model, WET, "make the dog black")
    assert len(model.calls) == 2
    assert "shows a reflection" in model.calls[1][-1]["content"]
    assert "reflection" in result["image_edit_instruction"] and result["violations"] == []


def test_no_retry_when_nothing_reflects():
    model = Scripted(FORGETS)
    assert stills.compose(model, DRY, "make the dog black")["violations"] == []
    assert len(model.calls) == 1


def test_no_retry_for_the_original():
    model = Scripted(dict(FORGETS, image_edit_instruction=""))
    stills.compose(model, WET, "")
    assert len(model.calls) == 1


def test_a_model_that_never_fixes_it_is_reported_not_hidden():
    model = Scripted(FORGETS, FORGETS)
    result = stills.compose(model, WET, "make the dog black")
    assert len(model.calls) == 2 and len(result["violations"]) == 1


@pytest.mark.parametrize("text, reflective", [
    ("wet sand at low tide", True),
    ("a lake at dawn", True),
    ("a glass storefront", True),
    ("icy road", True),
    ("a nice device on a desk", False),
    ("price tag on a sweater", False),
    ("short grass, clear sky", False),
])
def test_reflective_words_match_whole_words_only(text, reflective):
    assert stills.is_reflective({"environment": text}) is reflective


INVENTS = dict(FORGETS, image_edit_instruction="Make the label black and update its reflection on the marble.")
KEEPS_FINISH = dict(FORGETS, image_edit_instruction="Make the label black; the marble keeps its matte finish.")


def test_a_reflection_the_photo_does_not_have_is_sent_back():
    model = Scripted(INVENTS, KEEPS_FINISH)
    result = stills.compose(model, MATTE, "make the label black")
    assert len(model.calls) == 2
    assert "shows no reflection" in model.calls[1][-1]["content"]
    assert result["violations"] == [] and "reflection" not in result["image_edit_instruction"]


def test_an_edit_that_brings_a_reflective_surface_may_name_its_reflection():
    model = Scripted(dict(FORGETS, image_edit_instruction="Put it on a glossy black table, with its reflection."))
    assert stills.compose(model, MATTE, "on a glossy black table")["violations"] == []
    assert len(model.calls) == 1


@pytest.mark.parametrize("spec, seen", [
    ({"environment": "flat wet sand reflecting the sky and the dog"}, True),
    ({"environment": "wet sand, waves"}, False),
    ({"environment": "polished marble", "reflections": ""}, False),
    ({"environment": "dry grass", "reflections": "the bottle in the table top"}, True),
])
def test_a_reflection_counts_only_when_one_is_described(spec, seen):
    assert stills.has_reflection(spec) is seen


BALL = "add a red ball in front of the dog"
IN_FLIGHT = dict(FORGETS, image_edit_instruction="Add a red ball mid-air in front of the dog, and its reflection.")
ON_SAND = dict(FORGETS, scope="detail",
               image_edit_instruction="Add a red ball on the sand at the lower right, with its reflection.")


def test_an_added_thing_nobody_asked_to_fly_is_put_back_on_the_ground():
    model = Scripted(IN_FLIGHT, ON_SAND)
    result = stills.compose(model, WET, BALL)
    assert len(model.calls) == 2 and "in the air" in model.calls[1][-1]["content"]
    assert result["violations"] == [] and "on the sand" in result["image_edit_instruction"]


def test_a_thing_asked_to_be_in_the_air_may_be():
    model = Scripted(IN_FLIGHT)
    assert stills.compose(model, WET, "add a red ball thrown in the air")["violations"] == []
    assert len(model.calls) == 1


@pytest.mark.parametrize("said, kept", [("detail", "detail"), (" Subject ", "subject"), ("tiny", ""), (None, "")])
def test_scope_is_one_of_four_words_or_nothing(said, kept):
    model = Scripted(dict(REMEMBERS, scope=said))
    assert stills.compose(model, WET, "make the dog black")["scope"] == kept


def test_the_original_has_no_scope():
    model = Scripted(dict(FORGETS, image_edit_instruction="", scope="detail"))
    assert stills.compose(model, WET, "")["scope"] == ""
