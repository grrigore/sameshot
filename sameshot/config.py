"""Configuration from the environment plus a .env file (no external deps)."""
import os
from pathlib import Path


def load_dotenv(start: Path = None) -> None:
    """Load the first .env found walking up from `start`. Never overrides real env vars."""
    here = (start or Path.cwd()).resolve()
    for folder in [here, *here.parents]:
        env = folder / ".env"
        if not env.is_file():
            continue
        for raw in env.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, value = line.partition("=")
            os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))
        return


def require(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise SystemExit(
            "{0} is not set. Add it to .env (see .env.example) or export it.".format(name)
        )
    return value


# The project was called VidPrompt before its launch; an install configured then keeps working.
LEGACY_PREFIX = "VIDPROMPT_"
PREFIX = "SAMESHOT_"


def get(name: str, default: str = "") -> str:
    """An environment setting, falling back to its pre-rename VIDPROMPT_ spelling."""
    value = os.environ.get(name, "").strip()
    if not value and name.startswith(PREFIX):
        value = os.environ.get(LEGACY_PREFIX + name[len(PREFIX):], "").strip()
    return value or default


ANALYSIS_MODEL_DEFAULT = "google/gemini-3.1-pro-preview"
EDIT_MODEL_DEFAULT = "google/gemini-3.1-pro-preview"
