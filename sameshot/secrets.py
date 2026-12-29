"""Where API keys live.

Three places, in this order of precedence:

  1. the macOS keychain, when the `security` tool is there - encrypted at rest and
     unlocked with the login session, which is the best a local app can honestly do;
  2. a 0600 file under ~/.sameshot, for machines without a keychain;
  3. the environment, which is what `.env` fills - the original mechanism, untouched.

A stored value is never handed back out. The UI only ever sees a masked preview, so a
key cannot be read back through the browser once it has been saved.
"""
import json
import os
import shutil
import stat
import subprocess
from pathlib import Path
from typing import Dict, List, Optional

SERVICE = "sameshot"
FALLBACK = Path.home() / ".sameshot" / "keys.json"
# Where keys saved before the rename live. Read as a fallback, never written.
LEGACY_SERVICE = "vidprompt"
LEGACY_FALLBACK = Path.home() / ".vidprompt" / "keys.json"

# Everything the app knows how to use. Adding a provider is one entry here.
PROVIDERS = [
    {
        "name": "OPENROUTER_API_KEY",
        "label": "OpenRouter",
        "used_for": "reading clips, writing prompts, editing frames, rendering video",
        "hint": "sk-or-v1-…",
        "required": True,
    },
    {
        "name": "GOOGLE_API_KEY",
        "label": "Google AI Studio",
        "used_for": "reserved - direct Gemini and Veo access, not used by the app yet",
        "hint": "AIza…",
        "required": False,
    },
    {
        "name": "FAL_KEY",
        "label": "fal.ai",
        "used_for": "reserved - alternative video backend",
        "hint": "…:…",
        "required": False,
    },
]


def _security() -> Optional[str]:
    return shutil.which("security")


def keychain_available() -> bool:
    return bool(_security())


def _keychain_get(name: str) -> Optional[str]:
    binary = _security()
    if not binary:
        return None
    for service in (SERVICE, LEGACY_SERVICE):
        proc = subprocess.run(
            [binary, "find-generic-password", "-a", service, "-s", name, "-w"],
            capture_output=True, text=True,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()
    return None


def _keychain_set(name: str, value: str) -> bool:
    binary = _security()
    if not binary:
        return False
    proc = subprocess.run(
        [binary, "add-generic-password", "-a", SERVICE, "-s", name, "-w", value,
         "-D", "application password", "-U"],
        capture_output=True, text=True,
    )
    return proc.returncode == 0


def _keychain_delete(name: str) -> None:
    binary = _security()
    if binary:
        for service in (SERVICE, LEGACY_SERVICE):
            subprocess.run([binary, "delete-generic-password", "-a", service, "-s", name],
                           capture_output=True, text=True)


def _file_read() -> Dict[str, str]:
    values: Dict[str, str] = {}
    for path in (LEGACY_FALLBACK, FALLBACK):     # the current file wins on a clash
        if path.is_file():
            try:
                values.update(json.loads(path.read_text(encoding="utf-8")))
            except (ValueError, OSError):
                pass
    return values


def _file_write(values: Dict[str, str]) -> None:
    FALLBACK.parent.mkdir(parents=True, exist_ok=True)
    FALLBACK.write_text(json.dumps(values), encoding="utf-8")
    os.chmod(FALLBACK, stat.S_IRUSR | stat.S_IWUSR)   # 0600: owner only


def resolve(name: str) -> str:
    """The key the app should use, whichever place it came from."""
    stored = _keychain_get(name) if keychain_available() else _file_read().get(name)
    return (stored or os.environ.get(name, "")).strip()


def source_of(name: str) -> str:
    if (_keychain_get(name) if keychain_available() else _file_read().get(name)):
        return "keychain" if keychain_available() else "file"
    if os.environ.get(name, "").strip():
        return "env"
    return ""


def save(name: str, value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("Empty key")
    if keychain_available() and _keychain_set(name, value):
        return "keychain"
    values = _file_read()
    values[name] = value
    _file_write(values)
    return "file"


def forget(name: str) -> None:
    _keychain_delete(name)
    values = _file_read()
    if name in values:
        values.pop(name)
        _file_write(values)
    if LEGACY_FALLBACK.is_file():
        try:
            legacy = json.loads(LEGACY_FALLBACK.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            legacy = {}
        if legacy.pop(name, None) is not None:
            LEGACY_FALLBACK.write_text(json.dumps(legacy), encoding="utf-8")


def mask(value: str) -> str:
    """Enough to recognise a key, never enough to use it."""
    if not value:
        return ""
    if len(value) <= 12:
        return value[:2] + "…"
    return value[:7] + "…" + value[-4:]


def status() -> List[Dict[str, object]]:
    """What the settings screen shows: which keys exist, where, masked."""
    out = []
    for provider in PROVIDERS:
        name = provider["name"]
        value = resolve(name)
        out.append({
            **provider,
            "configured": bool(value),
            "masked": mask(value),
            "source": source_of(name),
        })
    return out
