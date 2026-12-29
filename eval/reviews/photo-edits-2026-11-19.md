# Review: photo edits, dog and perfume bottle (2026-11-19)

Two photos and nine paid edits on `gemini-3-pro-image`, in two rounds. The first round found
the problems, the rules were changed, and the second round re-ran four of the edits. About $1.87,
including a real run of "start from a prompt" (2 options for the bottle, $0.28).

- **dog-on-the-beach:** a frame of the dog clip, already read.
- **perfume bottle:** made with "start from a prompt" (*a frosted glass perfume bottle with a
  white label that reads NORA…*). Both options were usable and the label was spelt right in both.

## Round 1: the rules as they were

| Change | Applied | Collateral | Physics | Identity | Score | Verdict |
|---|---|---|---|---|---|---|
| remove the dog | yes | none | shadow removed with the dog; beach filled in cleanly | — | 77.0% plausible | ✅ |
| add a red ball in front of the dog | partly: the ball floats in the air | **the dog is smaller and further back: the framing changed** | a large dog reflection appears that the original did not have | same dog | 78.2% (too low for a ball, which shows the reframing) | ❌ |
| make the dog a dalmatian | yes | tail and legs redrawn for the breed | a small paw reflection was added | collar kept | 80.8% plausible | ✅ |
| make the label black (bottle) | yes, NORA kept and spelt right | **a mirror image of the bottle, NORA upside down, painted into a matte table** | invented reflection | same bottle | 95.7% | ❌ |
| add a sprig of lavender | yes | **the same invented mirror image** | lavender rests on the table | same bottle | 96.4% | ❌ |
| on a dark walnut table | yes | **the same invented mirror image** (plausible on polished wood, but not asked for) | shadows kept | same bottle | 71.9% | ⚠️ |

## Findings

- **Rule 5 overfired.** The check required the word "reflection" whenever the description
  contained a *reflective surface word*. "Glass" (the bottle) and "marble" were enough. So every
  instruction for the bottle said "update the reflection", and the model painted one. The
  description never said anything was mirrored. Cause: `stills.check`.
- **Added objects float, and the framing drifts.** "In front of the dog" became "mid-air" in the
  instruction. The model then shrank the dog and moved it back to make room. The instruction
  said "keep the framing", which was too vague. Cause: the rewriter (placement), then the model
  (framing).
- **Contact (from the previous review):** "in the snow" had no paw prints.

## Changed (in `sameshot/stills.py`)

- **Read:** the description has a new `reflections` field, *what is actually mirrored, or empty*.
- **Check:** a reflection is required only when the description lists one (`has_reflection`).
  Naming a reflection the photo does not have is now a violation that is sent back, unless the
  change itself brings a glossy or wet surface.
- **Rules for the rewriter:** *No new reflections*, and *Placement and contact* (added things rest
  on something, new ground is touched: prints, wet paws; everything else keeps its size and
  place, by name).
- **Tests:** an invented reflection is sent back, a glossy-table change may name its reflection,
  and a reflection counts only when one is described. There are now 88 tests.

## Round 2: the new rules

| Change | Applied | Collateral | Physics | Score | Verdict |
|---|---|---|---|---|---|
| make the label black | yes, NORA white on black | none | **no invented reflection** | 97.3% | ✅ fixed |
| add a sprig of lavender | yes, resting on the table | none | **no invented reflection**, shadow cast | 96.8% | ✅ fixed |
| in the snow | yes | the sea became snow (asked) | **paw prints and kicked-up snow**, shadow on the snow | 73.4% | ✅ fixed |
| add a red ball in front of the dog | partly: still in the air | **the dog is still reframed, smaller and further back** | a new reflection, a large shadow | 61.2% | ❌ two strikes |

## Open: the red ball (two strikes, not fixed)

The rewriter still wrote "in the air" and did not name the dog's size and place, even with the
rule. The model then reframed the shot. Proposals, each unverified, roughly $0.14–0.28 to test:

- **Check:** for a change that starts with "add", require the instruction to name the existing
  subject's size and place ("same size", "same spot" or "same position"), and send it back if it
  doesn't. This is mechanical, so it can be tested with stubs.
- **Product:** a framing-drift warning. When a small addition comes back with a low kept %, say
  "the frame moved" next to the score. This is free, but the threshold needs real data.
- **Model limit, possibly:** adding something *in front of* a subject that fills the frame may
  push the model to make room. It is worth one try with "at the dog's feet, on the sand".

## After the review: the app reads its own score (not yet verified with the real model)

Built the same day, tested with stubbed models only:

- **A fixed frame around every photo edit** (`generate.PHOTO_FRAME`): same crop, same camera
  distance, every subject at the same size and place, "change only this". The rewriter no longer
  has to remember it. An edit about the camera itself is sent as written.
- **Scope.** The rewriter says how much should change: `detail`, `subject`, `scene` or `camera`.
- **No flight unless asked.** "add …" written as mid-air, floating or in flight is sent back,
  unless the user's own words ask for the air.
- **Frame moved.** A `detail` edit that keeps under 90% of the frame is flagged (`framediff.moved`).
  On this review's numbers: details that worked kept 95.7–99.5%, the two balls 78.2% and 61.2%.
  Proof shows the warning and a *Try again* button.

Still open: whether the fixed frame and the ground placement fix the red ball. That needs one
paid run (~$0.14). The stronger fix, editing only a region and pasting it back, is not built.

## Round 3: the red ball with the fixed frame (real model, ~$0.17)

The dog photo was read again first, so its description now has a `reflections` field: "a soft,
blurred reflection of the dog's legs and underbelly … on the wet sand directly below it".

Sent: *Edit this photo in place and return the same photo: same crop, same camera distance and
angle, every subject at the same size and in the same position. Change only this: Add a bright
red rubber ball resting on the wet sand in the lower right of the frame, ahead of the dog's path
…* Scope: `detail`, with no violations.

| Change | Applied | Collateral | Physics | Score | Verdict |
|---|---|---|---|---|---|
| add a red ball in front of the dog | **yes: on the sand, lower right, ahead of the dog** | the dog is redrawn about 15% smaller and slightly to the right; the framing of the beach is unchanged | contact shadow and a reflection under the ball | 76.5%, **flagged "frame moved"** | ⚠️ |

- **Fixed:** the placement. The ball rests on the ground instead of flying, with a shadow and a
  reflection. The rewrite followed the new rule without being sent back.
- **Better, not fixed:** the framing. The drift is smaller than in rounds 1 and 2, where the dog
  was much smaller and further back, but the model still redraws the dog instead of leaving it
  alone. The fixed sentence is not enough to stop it.
- **Works:** the frame-moved flag. At 76.5% on a `detail`, the result was marked on its own.
- **Next:** this is a model limit at the instruction level. The fix that guarantees it is editing
  only the region where the ball goes and pasting that region back over the original (layer 2,
  not built).
