#!/usr/bin/env bash
# Start SameShot on http://localhost:8000 - the first run sets everything up.
set -e
cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"
if ! "$PYTHON" -c 'import sys; sys.exit(sys.version_info < (3, 9))' 2>/dev/null; then
    echo "SameShot needs Python 3.9 or newer (found: $("$PYTHON" --version 2>&1 || echo none))." >&2
    echo "Install one, or point PYTHON at it: PYTHON=python3.12 ./run.sh" >&2
    exit 1
fi

if [ ! -d .venv ]; then
    echo "First run: creating .venv and installing dependencies (ffmpeg included)..."
    "$PYTHON" -m venv .venv
fi
.venv/bin/pip install -q --disable-pip-version-check -r requirements.txt

PORT="${PORT:-8000}"
echo
echo "  SameShot is starting on http://localhost:${PORT}"
echo "  Add your OpenRouter or Google AI Studio key in Settings (top right), or in .env."
echo

# No --reload: a stray restart would drop the in-memory job registry, and a render
# in flight would lose its progress mid-demo.
exec .venv/bin/python -m uvicorn app:app --host 127.0.0.1 --port "$PORT"
