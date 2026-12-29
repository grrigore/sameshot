"""Tiny in-process job registry so the UI can show live progress for slow calls."""
import threading
import time
import traceback
import uuid
from typing import Any, Callable, Dict, Optional

_JOBS: Dict[str, Dict[str, Any]] = {}
_LOCK = threading.Lock()


def _touch(job: Dict[str, Any]) -> None:
    job["updated_at"] = time.time()


def create(kind: str, project_id: str = "", title: str = "", owner: str = "") -> Dict[str, Any]:
    job = {
        "id": "job_" + uuid.uuid4().hex[:10],
        "kind": kind,
        "title": title or kind,
        "project_id": project_id,
        "owner": owner or None,
        "status": "queued",
        "log": [],
        "result": None,
        "error": "",
        "created_at": time.time(),
        "updated_at": time.time(),
    }
    with _LOCK:
        _JOBS[job["id"]] = job
    return job


def get(job_id: str) -> Optional[Dict[str, Any]]:
    with _LOCK:
        job = _JOBS.get(job_id)
        return dict(job) if job else None


def run(job: Dict[str, Any], work: Callable[[Callable[[str], None]], Any]) -> Dict[str, Any]:
    """Run `work` on a background thread. It receives a `log(message)` callback."""

    def log(message: str) -> None:
        with _LOCK:
            job["log"].append({"t": time.time(), "message": message})
            _touch(job)

    def target() -> None:
        with _LOCK:
            job["status"] = "running"
            _touch(job)
        try:
            result = work(log)
            with _LOCK:
                job["result"] = result
                job["status"] = "done"
                _touch(job)
        except Exception as exc:  # surfaced verbatim in the UI log
            with _LOCK:
                job["error"] = "{0}: {1}".format(type(exc).__name__, exc)
                job["log"].append({"t": time.time(), "message": "ERROR " + job["error"]})
                job["status"] = "error"
                _touch(job)
            traceback.print_exc()

    threading.Thread(target=target, daemon=True).start()
    return job
