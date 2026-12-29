<h1 align="center">SameShot</h1>

<h3 align="center">Change one thing in a photo. Keep the shot. See the proof.</h3>

<p align="center">
  <a href="https://github.com/grrigore/sameshot/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/grrigore/sameshot/actions/workflows/ci.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="License: free for noncommercial use" src="https://img.shields.io/badge/license-free%20for%20noncommercial%20use-blue"></a>
  <img alt="Python 3.9+" src="https://img.shields.io/badge/python-3.9%2B-informational">
  <img alt="Runs locally, on your own key" src="https://img.shields.io/badge/runs%20locally-your%20own%20key-3ddc97">
</p>

<p align="center">
  <img src="docs/hero.gif" alt="One photo of a golden retriever on a beach, then five real edits of it: the dog made black, in the snow, at night, in golden hour light, on a grassy meadow" width="960">
</p>

<p align="center"><b>One photo. Five sentences. Same dog, same pose, same camera.</b><br>
<sub>Real outputs from Gemini 3 Pro Image, about $0.14 each. "Kept" is the share of the frame that did <i>not</i> change, measured pixel by pixel.</sub></p>

<p align="center">
  <a href="#see-it-work"><b>See it work</b></a> ·
  <a href="#try-it-in-a-minute">Try it</a> ·
  <a href="#the-proof">The proof</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#made-by">Made by</a>
</p>

---

Ask an AI for *"the same photo, but with a black dog"* and you often get a different dog on a
different beach. SameShot starts from what you already have: it reads your shot, rewrites that
description in exactly one place, and then **measures** what the model really changed.

## See it work

<p align="center">
  <img src="docs/tour.gif" alt="A tour of the app: type one change, get the result with its score, see the red and green diff, drag the before and after slider, compare every edit in a grid, present it full screen" width="960">
</p>

## What you can do

<table>
  <tr>
    <td width="50%" valign="top"><img src="docs/screens/diff.jpg" alt="Diff view: the dog marked red on the original and green on the result"><br>
      <b>See exactly what changed.</b> Red is what was there, green is what is there now. If the model
      had quietly repainted the background, you would see it.</td>
    <td width="50%" valign="top"><img src="docs/screens/wipe.jpg" alt="Slider dragged across the photo: beach on one side, snow on the other"><br>
      <b>Drag to compare.</b> A slider across the two, original on one side, result on the other.</td>
  </tr>
  <tr>
    <td valign="top"><img src="docs/screens/grid.jpg" alt="Grid of the original and every edit, each with the share of the frame it kept"><br>
      <b>Try many ideas at once.</b> Batch runs up to 12 changes on one photo. Each lands with its
      score and its price; pick one and animate it.</td>
    <td valign="top"><img src="docs/screens/present.jpg" alt="Full screen presentation of one result with its score ring"><br>
      <b>Show it to someone.</b> Full screen, a curtain reveals each result, the score fills a ring.
      One click copies a before/after card.</td>
  </tr>
</table>

## Try it in a minute

```bash
git clone https://github.com/grrigore/sameshot && cd sameshot && ./run.sh
```

Open <http://localhost:8000> and click **Open the example**: the whole gallery above, as a
project you can click through. **No key, no account, no cost.**

To edit your own photos, paste an [OpenRouter key](https://openrouter.ai/settings/keys) in
**Settings**. All you need is Python 3.9+; ffmpeg installs itself.

## The proof

<table>
  <tr>
    <td><img src="examples/dog-on-the-beach/01-make-the-collar-blue/compare.jpg" alt="collar recoloured, before and after"></td>
    <td><img src="examples/dog-on-the-beach/01-make-the-collar-blue/diff.jpg" alt="diff outlining only the collar"></td>
  </tr>
  <tr>
    <td align="center"><i>"make the collar blue"</i></td>
    <td align="center">only the collar changed · <b>kept 99.5%</b></td>
  </tr>
</table>

For *"make the dog black"* the dog and its shadow changed; the beach, sea and sky did not:
**kept 76.3%**.

> **The bug that became a rule.** The image model painted the dog black and left its *golden*
> reflection in the wet sand. Now the app checks that a change reaches reflections and shadows,
> and there are six more rules like it, each learned from a result that went wrong.

## One photo, every idea

<img src="docs/screens/proof.jpg" alt="Proof view: every edit with a kept/changed bar, and the selected one against the original with kept, changed, cost and time">

**Batch** runs up to 12 changes at once. Each lands with its score and its price. When a small
change comes back with a large part of the frame different, it is marked **frame moved**: the
model re-composed the shot instead of editing it.

## It moves, too

<p align="center">
  <img src="examples/dog-on-the-beach-clip/02-add-a-second-dog-next-to-the-existing-on/compare.gif" alt="original clip and render with a second dog, playing side by side" width="820"><br>
  <sub><i>"add a second dog next to the existing one"</i> on Veo 3.1: same beach, same light, same camera. $1.60.</sub>
</p>

## Everything it does, and what it costs

| You want to… | In SameShot | Cost and time (measured) |
|---|---|---|
| Start without a photo | **Describe a shot…**: up to 4 options, pick one as the original | ~$0.14 per option |
| Change something in a photo | **Edit photo** | ~$0.14, ~20 s |
| Try many ideas on one photo | **Batch…**: up to 12 changes, run in parallel | ~$0.14 each; 6 changes took 64 s |
| Turn a photo, or an edit of it, into a clip | **Animate** | from $0.12 (Veo 3.1 Lite, 4 s) to $1.60 (Veo 3.1, 8 s) |
| Change something in a clip and keep the subject | **Frame-locked**: the first frame is edited, then animated | image edit + video |
| Regenerate a clip from its description | **Text only** | video only |
| Prove nothing else changed | **Diff** and the *kept %* on every result | free, runs locally |
| Know the price before clicking | estimate on the button, real cost after | — |
| Use another video model | Veo, Sora, Kling, Runway, Seedance via OpenRouter | live prices in the picker |
| Show it to someone | **Present** (or P): full screen, a curtain reveals each result, its score fills a ring; **share** copies a before/after card for Slack | free |
| Look before you have a key | **Open the example** on the empty screen: the gallery below, as a project | free |

All six photo edits, with their prompts, costs and diffs: [examples/dog-on-the-beach](examples/dog-on-the-beach/README.md).

## How it works

```mermaid
flowchart LR
    A["Your photo or clip"] --> B["<b>Read</b><br/>Gemini describes subject,<br/>light, camera, every cut"]
    B --> C["<b>Rewrite</b><br/>your change applied,<br/>seven rules checked"]
    C --> D{"photo<br/>or clip?"}
    D -- photo --> E["<b>Edit</b><br/>the original repainted<br/>(Gemini 3 Pro Image)"]
    D -- clip --> F["<b>Render</b><br/>from the edited first frame<br/>(Veo 3.1)"]
    E --> G["<b>Diff</b><br/>kept X% of the frame"]
    F --> G
```

<details>
<summary><b>The seven rules, and the failures behind them</b></summary>

The rewrite is where most tools lose the shot, so it is checked against seven rules, each learned
from a render that went wrong:

1. **The camera is copied, not reinterpreted.** Same shot size, angle, lens and move for every
   cut, unless the change is about the camera.
2. **No contradictory labels.** "Golden retriever with black fur" is two instructions fighting,
   and the model keeps the golden dog. The breed goes; the physical traits stay.
3. **The lighting is compensated.** Backlight that made golden fur glow turns black fur into a
   silhouette, so fill or rim light is added.
4. **Global changes reach every shot.** "At night" in the last line of a clip prompt renders a
   daytime clip; Veo reads each shot on its own.
5. **Reflections and shadows follow the subject.** The image model painted the dog black and
   left its golden reflection in the wet sand. Now the instruction says the reflection changes
   too.
6. **No new reflections.** The reverse of rule 5: told to "update the reflection" on a matte
   marble table, the model painted a mirror image of the bottle, label upside down, into it. A
   reflection is mentioned only when the photo has one, or the change brings a glossy surface.
7. **Added things touch the ground.** A sprig of lavender rests on the table and casts a shadow;
   a dog in snow leaves paw prints. Nothing is put in the air unless you ask: a ball "in front of
   the dog" written as a ball in flight made the model compose a new scene around it.

Whatever the rewrite says, every photo edit is sent inside one fixed sentence: *same crop, same
camera distance, every subject at the same size and in the same position; change only this.*

When a rewrite breaks a rule that can be checked mechanically, it is sent back once with the
violation quoted.

New rules come from looking at results. In Claude Code, `/review-results <project>` exports a
project's results, looks at every before/after and diff, and writes what went wrong and which
rule or check would catch it to [`eval/reviews/`](eval/reviews/). It spends nothing.
</details>

## Design

Every screen, including the ones still on the way (compare modes, A–B, the check before a
paid video), is drawn in [docs/mockups](docs/mockups/README.md).

<details>
<summary><b>Keys and privacy</b></summary>

| Key | Covers |
|---|---|
| [OpenRouter](https://openrouter.ai/settings/keys) | every step and every video model, with the real cost of each call |
| [Google AI Studio](https://aistudio.google.com/apikey) | Gemini and Veo directly. Less tested: newer keys that start with `AQ.` can be refused by the API |

The key stays in your browser (or your `.env`) and goes only to the provider; the server keeps
nothing. Details in [SECURITY.md](SECURITY.md).

Links open straight onto a view, e.g. `http://localhost:8000/?project=dog_on_the_beach&view=grid`
(`view` = split, wipe, single, diff, grid; `tab` = read, prompts, renders; `render` = a result id).
</details>

<details>
<summary><b>The modes in detail</b></summary>

| On a | Mode | What you get |
|---|---|---|
| photo | **Edit photo** | The photo itself, edited. Seconds and cents. |
| photo | **Animate** | The photo, or one of its edits, as the first frame of a clip. |
| clip | **Frame-locked** | The clip's first frame edited, then animated: same framing, same subject, changed. |
| clip | **Text only** | The prompt alone. Same kind of scene, but not the same subject: a prompt cannot carry identity. |

The cheap path for an ad: try ten changes on a still with **Batch…**, look at the grid, animate
the one that works.

| Step | Default model | What happens |
|---|---|---|
| Read | `google/gemini-3.1-pro-preview` | A clip is sent whole (motion and audio; keyframes above 25 MB), a photo as a still. Out comes subjects, appearance, scene, light, camera, style, visible text, and for clips every cut and the sound. |
| Rewrite | `google/gemini-3.1-pro-preview` | Read + change → new prompt, negative prompt, instruction for the image model, and what changed vs what was kept. |
| Edit | `google/gemini-3-pro-image` | Photos, and the first frame of frame-locked clips. |
| Render | `google/veo-3.1` | Rendered, polled, downloaded next to the original. |
| Diff | local ffmpeg | Free. |

Every model can be changed in `.env` or in the UI; the video models, their durations,
resolutions and prices come live from OpenRouter.
</details>

<details>
<summary><b>How to read the score</b></summary>

The diff takes the same moment from the original and the result (one position for a photo, up
to 48 for a clip), subtracts them colour channel by colour channel, and keeps only structural
change. The red/green mask is that change; its share of the frame is the score. *Kept 76%* means
24% of the frame changed.

Read it against what you asked for. "Make the dog black" should change the dog and keep the
rest. "At night" changes everything, and *kept 1%* is the right answer.

Clips score lower than photo edits even when subject and camera are kept: Veo generates every
frame anew, frame-locked or not, so motion never lines up pixel for pixel. Compare clips with
clips. For clips the mask also ignores the fine grain that differs between any two generations.
</details>

<details>
<summary><b>The clip prompt format</b></summary>

Google's Veo guide is explicit: the model follows bracketed timestamp blocks, each opening with
its camera. Prose like "at 3s the camera cuts to a close-up" is paraphrase, and angles drift.

```
Subject: <who, in enough detail to be redrawn>
[00:00-00:03] Wide shot, low angle, tracking alongside, normal lens, deep depth of field.
              <subject> <action, direction of travel>. SFX: <sound>.
[00:03-00:04] Extreme close-up, low angle, static, telephoto lens, shallow depth of field. ...
Style: <look, grade, grain, fps, aspect ratio, light>
```

Blocks are re-timed to the render length, so a 10s source rendered at 8s has its cuts
compressed in proportion rather than cut off.
</details>

<details>
<summary><b>Running it for other people</b></summary>

Set `SAMESHOT_AUTH=login` and the first screen asks for an email and sends a one-time login
link. Everyone gets their own space under `data/users/<id>/`; nobody sees anyone else's work.
`SAMESHOT_ALLOWED_EMAILS` restricts who may log in; `RESEND_API_KEY` with `MAIL_FROM` delivers
the links by email (otherwise they are printed in the server log). Docker Compose with Postgres
and nginx: [deploy/DEPLOY.md](deploy/DEPLOY.md).
</details>

<details>
<summary><b>Command line</b></summary>

```bash
.venv/bin/python -m sameshot prompt clip.mp4                                  # the prompt that regenerates a clip
.venv/bin/python -m sameshot edit clip.mp4 --change "make the dog black" --reuse-spec
.venv/bin/python -m sameshot export --list                                     # projects and results
.venv/bin/python -m sameshot export <project> --out examples/<name>            # before / after / diff for a gallery
```
</details>

<details>
<summary><b>Develop</b></summary>

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/ruff check . && .venv/bin/python -m pytest
```

No keys and no credits: every model call in the tests is stubbed. See
[CONTRIBUTING.md](CONTRIBUTING.md).

```
app.py              FastAPI: upload, start from a prompt, read, rewrite, render, batch, diff, jobs
sameshot/
  analyze.py        clip -> description
  stills.py         photo -> description, and the photo rewriter with its checks
  edit.py           clip description + change -> Veo prompt, with the retry loop
  promptcheck.py    the mechanical rules for clip prompts
  generate.py       edit a photo, render or animate a clip
  framediff.py      the red/green diff and the score
  openrouter.py     chat, image and video endpoints
  google.py         the same, straight to Gemini and Veo
  auth.py, db.py    login links, sessions, local single-user mode
  store.py          one folder per project under data/users/<id>/
  export.py, cli.py the gallery export and the command line
web/                single-page UI, no build step
eval/               offline cases for the prompt checker
examples/           the gallery
```
</details>

<details>
<summary><b>Limits</b></summary>

- Veo makes 4, 6 or 8 second clips at 16:9 or 9:16, so a longer original comes back shorter.
- Text-only mode does not keep the subject's identity. Use frame-locked when it matters.
- Photos: JPEG, PNG or WebP. A batch is at most 12 changes.
- A described shot: up to 1000 characters, up to 4 options per round, landscape photos.
- Clips are sent inline; over 25 MB the read switches to keyframes.
- Jobs live in memory: a server restart clears the queue, not the files on disk.
- OpenRouter refuses video work when the account balance is under $1.00.
- Models sometimes reframe a small edit. The app flags it (**frame moved**) but cannot yet prevent it.
- Every Veo frame carries Google's invisible SynthID watermark.
</details>

## Contributing

A result that came out wrong is the most useful thing you can send:
[open a "bad result" issue](https://github.com/grrigore/sameshot/issues/new/choose) with the
photo, the sentence you typed and what you got. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Made by

**Cristian-Andrei Grigore** · [@grrigore on GitHub](https://github.com/grrigore)

If SameShot is useful to you, a star helps other people find it.

## License

**Free for noncommercial use**, under the [PolyForm Noncommercial License 1.0.0](LICENSE): run it,
study it, change it and share it for personal projects, learning, research, schools and
nonprofits.

**Using it to make money needs a commercial license.** That includes client work, use inside a
company, and offering it as a paid service. [Get in touch](https://github.com/grrigore) and we
will sort it out.

The code is public, but this is not an open-source license in the OSI sense.
