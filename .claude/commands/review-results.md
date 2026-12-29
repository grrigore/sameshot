---
description: Look at SameShot's results the way a person would - did the change land, what else changed - and turn what is wrong into rules and test cases
argument-hint: "<project id or name> [render ids, comma-separated]"
---

Review the results of SameShot project `$ARGUMENTS` with your own eyes. The pixel diff says
*how much* of the frame changed; this review says *whether it is what was asked*. Rule 5
(reflections follow the subject) came from exactly this: the diff was fine, the picture was not.

**This review spends nothing.** It only looks at results that already exist. If generating new
results would help, say what and what it would cost, and ask - never run a render, an edit or a
batch on your own.

## 1. Export what is there

```bash
.venv/bin/python -m sameshot export --list
.venv/bin/python -m sameshot export <project> --out <scratchpad>/review/<project> [--renders <ids>]
```

Export into the scratchpad, not into `examples/` - a review is not a gallery. The export writes
`results.json` and, per result, `before.jpg`, `after.jpg`, `compare.jpg` and `diff.jpg`; clips
also get `compare.gif`. For a clip, look at frames, not the GIF: pull 4 evenly spaced frames of
the render and the source with ffmpeg (`python -c "from sameshot.frames import ffmpeg_bin;
print(ffmpeg_bin())"` gives the binary) and tile them into one contact sheet per clip.

## 2. Look at every result

Read the images (`compare.jpg` and `diff.jpg`, or the contact sheets). For each result, against
the change that was typed (`label` in `results.json`) and the instruction that was sent
(`prompt`):

| Check | Question |
|---|---|
| Applied | Did the change happen, fully? (`yes` / `partly` / `no`) |
| Collateral | What changed that was not asked for? Name it: framing, pose, background, light, colour of something else, text, logo. |
| Physics | Do reflections, shadows and light still agree with the edited subject? |
| Identity | Is it still the same subject (face, breed, product, markings)? |
| Text | Any visible text or logo kept exactly as written? |
| Score | Does the `kept %` match what you see? A score that says 100% on a visible change, or 1% on a small one, is a bug in `framediff`, not in the model. |
| Prompt | If something went wrong, did the instruction ask for the wrong thing, leave it out, or ask correctly and get ignored? |

Be concrete and visual ("the reflection in the wet sand stayed golden"), never vague ("looks a
bit off").

## 3. Write it down

Write `eval/reviews/<project>-<YYYY-MM-DD>.md`:

```markdown
# Review: <project> (<date>)

| Change | Applied | Collateral | Physics | Identity | Score | Verdict |
|---|---|---|---|---|---|---|
| make the dog black | yes | none | shadow follows; no reflection visible | same dog | 76.3% plausible | ✅ |

## Findings
- <one per problem: what was asked, what came back, which part of the pipeline is responsible>

## Proposed
- **Rule:** <wording for the rewriter, and where it goes: sameshot/stills.py or sameshot/edit.py>
- **Check:** <if it can be checked mechanically: what, in stills.check or promptcheck.check>
- **Eval case:** <for clips, a planted failure for eval/cases.json; for photos, a test in tests/test_stills.py>
```

Every ❌ or ⚠️ needs a finding, and every finding a proposal or an explicit "model limit, nothing
to change". Then show the user the table and the proposals, and ask before changing any rule.
