# Review: dog-on-the-beach (2026-11-19)

One photo (a frame of the dog clip), six changes, one batch on `gemini-3-pro-image`, $0.83.
Reviewed from `compare.jpg` and `diff.jpg` of each result.

| Change | Applied | Collateral | Physics | Identity | Score | Verdict |
|---|---|---|---|---|---|---|
| make the dog black | yes | none | shadow turned black with the dog; no reflection in this frame | same pose, collar kept | 76.3% plausible | ✅ |
| make the collar blue | yes | none | — | same dog | 99.5% (collar ≈ 0.4% of the frame) | ✅ |
| at night | yes | none beyond the relight | moon reflected in the wet sand, the dog's reflection darkened with it | dog relit blue-grey, same pose | 1.3% correct for a global change | ✅ |
| in the snow | yes | the sea became a snow field too (the instruction asked for it) | shadow kept; paws sit *on* the snow, no prints, no snow on the fur | same dog | 69.9% plausible | ⚠️ |
| golden hour light | yes | none | shadows lengthened and warmed consistently | dog warmed, same pose | 16.3% correct for a relight | ✅ |
| on a grassy meadow | yes | none | the wet-sand reflection was removed, shadow cast on the grass | same dog, collar kept | 38.1% plausible | ✅ |

## Findings
- **in the snow:** the ground changed but the dog does not touch it - no paw prints, no snow
  kicked up, dry fur. The instruction said "flat, snow-covered field" and nothing about contact.
  Prompt left it out; the model did what it was told.

## Proposed
- **Rule (photos and clips), optional:** *contact follows the ground.* When an edit changes what
  the subject stands on or moves through (snow, grass, water, mud), say how the subject meets it:
  prints, splashes, wet or snowy fur. Goes in `sameshot/stills.py` (EDIT_SYSTEM) and
  `sameshot/edit.py` (SYSTEM). Not mechanically checkable without a vocabulary list; leave
  unchecked.
- **Eval case:** a test in `tests/test_stills.py` only if the rule gets a check. Nothing now.
