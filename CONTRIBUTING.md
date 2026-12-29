# Contributing

Thanks for looking. SameShot is small on purpose, and a good contribution keeps it that way.

## Run it

```bash
./run.sh                 # http://localhost:8000, Python 3.9+
```

## Test it

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/ruff check .
.venv/bin/python -m pytest
```

The test suite needs **no API keys and spends no credits**: model calls are stubbed. Keep it
that way. A test that needs a real key belongs in `eval/` as a script, not in `tests/`.

## What helps most

- **A render that went wrong.** Open a "Bad result" issue with the edit you typed, the prompt
  it produced (the *diff* view) and what came back. Most of the prompt rules started as one of
  these.
- **A prompt rule.** Rules live in `sameshot/edit.py` (the instructions) and
  `sameshot/promptcheck.py` (the checker). Add a case to `eval/cases.json` that trips the new
  check, then make it pass: `python eval/run.py --verbose`.
- **A model.** Video models come live from OpenRouter. If one needs special handling
  (durations, frame images, aspect ratios), say which and how in an issue first.

## Ground rules

- One change per pull request, with a line on *why*, not only what.
- No new runtime dependency without a reason in the PR. There is no build step for the UI
  (`web/` is plain JS) and that stays.
- Never commit keys, `.env`, `data/` or sample footage.
- SameShot is free for noncommercial use and licensed separately for commercial use. By
  contributing you confirm the work is yours, and you let the maintainer distribute it under the
  project's [license](LICENSE) and under commercial licenses. You keep your copyright.
