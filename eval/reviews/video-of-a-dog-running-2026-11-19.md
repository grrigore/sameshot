# Review: video-of-a-dog-running (2026-11-19)

Two frame-locked renders of the 10s dog clip. Reviewed from contact sheets: four evenly spaced
frames of the source over the matching frames of each render.

| Change | Applied | Collateral | Physics | Identity | Score | Verdict |
|---|---|---|---|---|---|---|
| make the dog black (v1) · veo-3.1-lite, 4 s | yes, in every frame | none seen | dark reflection in the wet sand, splashes on the paws | breed reads as flat-coated retriever (rule 2, intended); red collar kept | 57.1% plausible for a re-render | ✅ |
| add a second dog next to the existing one · veo-3.1, 8 s | yes, two dogs throughout | the third shot gained a strong backlit sun flare the source does not have; the second dog has a blue collar (not asked, harmless) | reflections of both dogs in the sand | the original dog drifts to a redder coat in the last shot | 61.1% plausible | ⚠️ |

## Findings
- **Light drifts between shots.** Frame-locked fixes the first frame only; from the second cut
  on, Veo relights freely. Shot 3 turned into a sun-in-frame backlight. The prompt names the light
  once, in the `Style:` line, so later blocks do not carry it.
- **Identity drifts late.** By the last shot the original golden retriever reads redder. Same
  cause: nothing anchors it after the first frame except the Subject line.

## Proposed
- **Rule (clips):** *echo the key light per block*, like rule 4 does for global changes: a 2-4
  word light clause in every block ("low sun from the left"). Goes in `sameshot/edit.py` (SYSTEM).
- **Check:** in `promptcheck.check`, when the base prompt's blocks share a light clause, every
  block of the edited prompt must keep one. Mechanically checkable.
- **Eval case:** a planted failure in `eval/cases.json`: an edit whose later blocks drop the light
  clause.
- Identity drift after the first frame is a **model limit** for now; the long-form plan (chaining
  each segment from the previous segment's last frame) is the real fix.
