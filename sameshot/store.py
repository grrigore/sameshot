"""On-disk project store: one folder per project, under data/users/<owner>/<project_id>/.

There is one owner (see `owner`). The folder level dates from when there were accounts, and
stays so that projects made then still open.
"""
import hashlib
import json
import os
import re
import shutil
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

from . import config

ROOT = Path(__file__).resolve().parent.parent
# Ids are made here (a slug and hex), so anything else is somebody probing for a path.
_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}")
_LOCK = threading.Lock()
_EDIT_LOCKS: Dict[str, threading.Lock] = {}
# Everything a run writes - uploads, frames, renders - lives here.
DATA_DIR = Path(config.get("SAMESHOT_DATA_DIR") or ROOT / "data")
OWNER = "u_local"


def _slug(text: str, limit: int = 40) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:limit] or "clip"


def new_id(prefix: str) -> str:
    return "{0}_{1}".format(prefix, uuid.uuid4().hex[:10])


def now() -> float:
    return time.time()


class BadId(ValueError):
    """An owner or project id that this app could never have made."""


def user_dir(owner: str) -> Path:
    if not _ID_RE.fullmatch(owner):
        raise BadId("Bad owner id")
    return DATA_DIR / "users" / owner


def owner() -> str:
    """The folder under data/users that holds this install's projects.

    There is one person and no login. An install from when there were accounts keeps its
    projects under the id it had then, so a single existing folder is used as it is.
    """
    root = DATA_DIR / "users"
    found = [f.name for f in root.iterdir() if f.is_dir() and _ID_RE.fullmatch(f.name)] if root.is_dir() else []
    if len(found) == 1:
        return found[0]
    if not found:
        adopt_orphans(OWNER)
    return OWNER


def project_dir(owner: str, project_id: str) -> Path:
    if not _ID_RE.fullmatch(project_id):
        raise BadId("Bad project id")
    return user_dir(owner) / project_id


def _path(owner: str, project_id: str) -> Path:
    return project_dir(owner, project_id) / "project.json"


def hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_by_hash(owner: str, digest: str) -> Optional[Dict[str, Any]]:
    """The newest of this owner's projects holding byte-identical footage, if any.

    Projects created before hashing existed get theirs computed here, once.
    """
    if not digest:
        return None
    for project in list_all(owner):
        known = project.get("sha256")
        if not known:
            source = project_dir(owner, project["id"]) / project.get("source", "")
            if not source.is_file():
                continue
            known = hash_file(source)
            project["sha256"] = known
            save(project)
        if known == digest:
            return project
    return None


def unique_name(owner: str, name: str) -> str:
    """Two clips called the same thing are indistinguishable in the rail."""
    taken = {project.get("name") for project in list_all(owner)}
    if name not in taken:
        return name
    index = 2
    while "{0} ({1})".format(name, index) in taken:
        index += 1
    return "{0} ({1})".format(name, index)


def create(owner: str, name: str) -> Dict[str, Any]:
    project_id = "{0}-{1}".format(_slug(Path(name).stem), uuid.uuid4().hex[:6])
    folder = project_dir(owner, project_id)
    (folder / "frames").mkdir(parents=True, exist_ok=True)
    (folder / "renders").mkdir(parents=True, exist_ok=True)
    project: Dict[str, Any] = {
        "id": project_id,
        "owner": owner,
        "name": unique_name(owner, Path(name).stem),
        "sha256": "",
        "created_at": now(),
        "source": "",
        "poster": "",
        "duration": 0.0,
        "width": 0,
        "height": 0,
        "fps": 0.0,
        "frames": [],
        "analysis": None,
        "analysis_model": "",
        "analysis_source": "",
        "analysed_at": 0.0,
        "variants": [],
    }
    save(project)
    return project


def save(project: Dict[str, Any]) -> Dict[str, Any]:
    with _LOCK:
        path = _path(project["owner"], project["id"])
        path.parent.mkdir(parents=True, exist_ok=True)
        # Written aside and swapped in: loads take no lock, and must never see half a file.
        fresh = path.with_name("project.json.{0}.tmp".format(uuid.uuid4().hex[:8]))
        fresh.write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(str(fresh), str(path))
    return project


def load(owner: str, project_id: str) -> Optional[Dict[str, Any]]:
    try:
        path = _path(owner, project_id)
    except ValueError:
        return None
    if not path.is_file():
        return None
    project = json.loads(path.read_text(encoding="utf-8"))
    project.setdefault("owner", owner)
    return project


def load_or_raise(owner: str, project_id: str) -> Dict[str, Any]:
    project = load(owner, project_id)
    if project is None:
        raise KeyError("Unknown project: {0}".format(project_id))
    return project


def list_all(owner: str) -> List[Dict[str, Any]]:
    root = user_dir(owner)
    root.mkdir(parents=True, exist_ok=True)
    projects = []
    for folder in root.iterdir():
        if not folder.is_dir():
            continue
        project = load(owner, folder.name)
        if project:
            projects.append(project)
    projects.sort(key=lambda p: p.get("created_at", 0), reverse=True)
    return projects


def delete(owner: str, project_id: str) -> None:
    folder = project_dir(owner, project_id)
    if folder.is_dir():
        shutil.rmtree(folder)


def media_url(project_id: str, *parts: str) -> str:
    """The owner folder is never in the URL."""
    return "/media/{0}/{1}".format(project_id, "/".join(parts))


def _edit_lock(project_id: str) -> threading.Lock:
    with _LOCK:
        return _EDIT_LOCKS.setdefault(project_id, threading.Lock())


@contextmanager
def edit(owner: str, project_id: str) -> Iterator[Dict[str, Any]]:
    """Read-modify-write a project under a per-project lock.

    Jobs run concurrently and each one used to load the project at its start and
    write the whole document back at its end, so a long render would overwrite an
    analysis that finished while it was waiting. Do the slow work first, then apply
    the mutation inside this block: it re-reads the freshest copy under the lock.
    """
    lock = _edit_lock(owner + "/" + project_id)
    with lock:
        project = load_or_raise(owner, project_id)
        yield project
        save(project)


def find_variant(project: Dict[str, Any], variant_id: str) -> Optional[Dict[str, Any]]:
    for variant in project.get("variants", []):
        if variant["id"] == variant_id:
            return variant
    return None


def upsert_variant(project: Dict[str, Any], variant: Dict[str, Any]) -> Dict[str, Any]:
    existing = find_variant(project, variant["id"])
    if existing:
        existing.update(variant)
        return existing
    project.setdefault("variants", []).append(variant)
    return variant


def adopt_orphans(owner: str) -> List[str]:
    """Move projects from the first layout (data/<id>) under `owner`. Returns their ids."""
    moved = []
    if not DATA_DIR.is_dir():
        return moved
    for folder in DATA_DIR.iterdir():
        if folder.name == "users" or not folder.is_dir():
            continue
        if not (folder / "project.json").is_file():
            continue
        target = user_dir(owner) / folder.name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(folder), str(target))
        project = json.loads((target / "project.json").read_text(encoding="utf-8"))
        project["owner"] = owner
        (target / "project.json").write_text(json.dumps(project, ensure_ascii=False, indent=2), encoding="utf-8")
        moved.append(folder.name)
    return moved
