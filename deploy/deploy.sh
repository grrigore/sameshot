#!/usr/bin/env bash
# deploy/deploy.sh - build and (re)start SameShot with Docker Compose. Run from the repo on the box.
set -euo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR"

if [[ ! -f .env ]]; then
    echo "No .env next to docker-compose.yml. Copy deploy/.env.production.example to .env first." >&2
    exit 1
fi

if [[ "${1:-}" == "--restart-only" ]]; then
    docker compose restart app && docker compose ps
    exit 0
fi

echo "Running the offline test suite (no keys, no credits)..."
if ! docker run --rm -v "$REPO_DIR":/src -w /src python:3.12-slim \
    sh -c "pip install -q -r requirements-dev.txt >/dev/null && python -m pytest -q -p no:cacheprovider"; then
    echo "Tests failed - not deploying." >&2
    exit 1
fi

echo "Building..."
docker compose build app
echo "Starting..."
docker compose up -d --remove-orphans
sleep 5
docker compose ps
echo "Done. Login links (when no email provider is set): docker compose logs -f app"
