"""SameShot - local web app: a clip or a photo in, one change described, the same shot back.

Run:  ./run.sh      (or: .venv/bin/python -m uvicorn app:app --port 8000)
"""
import hashlib
import json
import shutil
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from sameshot import analyze as analyze_mod
from sameshot import auth, config, db, framediff, generate, jobs, llm, openrouter, secrets, stills, store
from sameshot import edit as edit_mod
from sameshot import export as export_mod
from sameshot.frames import VIDEO_TYPES, Frame, extract_frames, image_size, make_poster, probe

ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"

config.load_dotenv(ROOT)

DEFAULTS = {
    # Gemini 3.1 Pro reads the video itself - motion and audio, not just stills.
    "analysis_model": config.get("SAMESHOT_ANALYSIS_MODEL", "google/gemini-3.1-pro-preview"),
    "edit_model": config.get("SAMESHOT_EDIT_MODEL", "google/gemini-3.1-pro-preview"),
    "image_model": config.get("SAMESHOT_IMAGE_MODEL", "google/gemini-3-pro-image"),
    "video_model": config.get("SAMESHOT_VIDEO_MODEL", "google/veo-3.1"),
}

class NoCacheStatic(StaticFiles):
    """The UI is edited live during a demo; a stale cached app.js is never what we want."""

    def is_not_modified(self, *_args: Any, **_kwargs: Any) -> bool:
        return False

    async def get_response(self, path: str, scope: Any) -> Any:
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-store"
        return response


app = FastAPI(title="SameShot")


@app.middleware("http")
async def same_origin_writes(request: Request, call_next: Any) -> Response:
    """Refuse changes asked for by another website.

    A page anywhere can make this browser POST to localhost, where no login is asked and the
    .env key pays. Browsers name the page in `Origin`, so it has to be this app's own.
    """
    origin = request.headers.get("origin")
    if request.method not in SAFE_METHODS and origin is not None:
        if urlsplit(origin).netloc != request.headers.get("host"):
            return JSONResponse({"detail": "Cross-site request refused."}, status_code=403)
    return await call_next(request)


store.DATA_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", NoCacheStatic(directory=str(WEB_DIR)), name="static")
db.engine()   # creates the tables on first run

_VIDEO_MODEL_CACHE: List[Dict[str, Any]] = []
_IMAGE_MODEL_CACHE: List[Dict[str, Any]] = []


# ------------------------------------------------------------------- auth

LOOPBACK = {"127.0.0.1", "::1", "localhost", "testclient"}
PROXY_HEADERS = ("forwarded", "x-forwarded-for", "x-real-ip")
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")
# The names a person at this machine types. `testserver` is the test client's: a single label,
# which nobody on the internet can point anywhere.
LOCAL_HOSTNAMES = {"localhost", "127.0.0.1", "::1", "testserver"}


def is_local_caller(request: Optional[Request]) -> bool:
    """A person at this machine: a loopback address and no proxy in between.

    A reverse proxy on the same box also connects from 127.0.0.1, on behalf of strangers.
    It announces itself with forwarding headers, so a request carrying one is never local.
    The address bar has to say localhost too: a website can point its own domain at 127.0.0.1
    (DNS rebinding), and its requests then arrive from loopback under that domain.
    """
    if request is None or request.client is None:
        return False
    if any(request.headers.get(name) for name in PROXY_HEADERS):
        return False
    hostname = urlsplit("//" + request.headers.get("host", "")).hostname or ""
    if hostname not in LOCAL_HOSTNAMES and not hostname.endswith(".localhost"):
        return False
    return request.client.host.lower() in LOOPBACK


def _adopt_if_first(user_id: str) -> None:
    """Anything created before there were accounts belongs to whoever arrives first."""
    users_dir = store.DATA_DIR / "users"
    if not users_dir.is_dir() or not any(users_dir.iterdir()):
        store.adopt_orphans(user_id)


def session_user(request: Request) -> Optional[Dict[str, Any]]:
    """The caller's account: their session, or the install's owner when they sit at it."""
    user = auth.user_from_cookie(request.cookies.get(auth.COOKIE))
    if user:
        return user
    if auth.local_login_enabled() and is_local_caller(request):
        user = auth.local_user()
        if user:
            _adopt_if_first(user["id"])
        return user
    return None


def current_user(request: Request) -> Dict[str, Any]:
    user = session_user(request)
    if not user:
        raise HTTPException(401, "Log in first")
    return user


def local_only(request: Request) -> None:
    """For endpoints that touch this machine itself (its keychain), not a visitor's data."""
    if not is_local_caller(request):
        raise HTTPException(403, "Only available on the machine running SameShot.")


class LoginBody(BaseModel):
    email: str


@app.post("/auth/request")
def auth_request(body: LoginBody) -> Dict[str, Any]:
    try:
        result = auth.request_link(body.email)
    except auth.AuthError as exc:
        raise HTTPException(400, str(exc))
    # "none" (not on the list) reads the same as "email" on purpose.
    return {"ok": True, "delivered": "console" if result["delivered"] == "console" else "email"}


@app.get("/auth/verify")
def auth_verify(token: str = "") -> Response:
    try:
        session = auth.redeem(token)
    except auth.AuthError as exc:
        return RedirectResponse("/?login_error=" + str(exc).replace(" ", "+"), status_code=303)
    _adopt_if_first(session["user_id"])
    response = RedirectResponse("/", status_code=303)
    response.set_cookie(
        auth.COOKIE, auth.cookie_value(session["session_id"]),
        max_age=int(auth.SESSION_TTL.total_seconds()), httponly=True, samesite="lax",
        secure=auth.app_url().startswith("https://"),
    )
    return response


@app.post("/auth/logout")
def auth_logout(request: Request) -> Response:
    auth.revoke(request.cookies.get(auth.COOKIE))
    response = JSONResponse({"ok": True})
    response.delete_cookie(auth.COOKIE)
    return response


@app.get("/api/me")
def me(request: Request) -> Dict[str, Any]:
    user = session_user(request)
    return {"user": user, "signup": "allowlist" if auth.allowed_emails() is not None else "open"}


@app.get("/media/{project_id}/{path:path}")
def media(project_id: str, path: str, user: Dict[str, Any] = Depends(current_user)) -> FileResponse:
    """Clips, frames and renders - only ever the caller's own."""
    try:
        folder = store.project_dir(user["id"], project_id)
    except ValueError:
        raise HTTPException(404, "Not found")
    target = (folder / path).resolve()
    if folder.resolve() not in target.parents or not target.is_file():
        raise HTTPException(404, "Not found")
    return FileResponse(str(target))


def server_key_allowed(request: Optional[Request]) -> bool:
    """Whether this caller may fall back to the machine's own key.

    Only for whoever is sitting at the machine. A hosted deployment serves strangers,
    and the operator's .env is not theirs to spend - they bring their own key or they
    get told to. `SAMESHOT_SERVER_KEY` overrides: `never` locks it off even locally,
    `always` shares it with everyone (only sane behind your own auth).
    """
    policy = config.get("SAMESHOT_SERVER_KEY", "local").lower()
    if policy == "never":
        return False
    if policy == "always":
        return True
    return is_local_caller(request)


HEADERS = {"openrouter": "x-openrouter-key", "google": "x-google-key"}
ENV_NAMES = {"openrouter": "OPENROUTER_API_KEY", "google": "GOOGLE_API_KEY"}


def request_keys(request: Optional[Request] = None) -> Dict[str, str]:
    """Every key this caller can spend: their own first, the machine's only if allowed."""
    keys: Dict[str, str] = {}
    for provider, header in HEADERS.items():
        value = (request.headers.get(header) or "").strip() if request else ""
        if not value and server_key_allowed(request):
            value = secrets.resolve(ENV_NAMES[provider])
        if value:
            keys[provider] = value
    return keys


def need_keys(request: Optional[Request] = None) -> Dict[str, str]:
    keys = request_keys(request)
    if not keys:
        raise HTTPException(
            400,
            "This app runs on your own key. Open Settings and paste an OpenRouter or "
            "Google AI Studio key — it stays in your browser.",
        )
    return keys


def api_key(request: Optional[Request] = None) -> str:
    """OpenRouter specifically, for the paths that only it can serve."""
    keys = request_keys(request)
    if not keys.get("openrouter"):
        raise HTTPException(400, "This step needs an OpenRouter key. Add one in Settings.")
    return keys["openrouter"]


def frames_of(project: Dict[str, Any]) -> List[Frame]:
    folder = store.project_dir(project["owner"], project["id"])
    return [
        Frame(index=f["index"], timestamp=f["t"], path=folder / "frames" / f["file"])
        for f in project.get("frames", [])
    ]


@app.get("/")
def index() -> FileResponse:
    return FileResponse(str(WEB_DIR / "index.html"), headers={"Cache-Control": "no-store"})


@app.get("/favicon.ico")
def favicon() -> Response:
    """Chrome asks for this whatever the <link> says; answer instead of logging a 404."""
    svg = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'>"
           "<rect width='32' height='32' rx='8' fill='#3ddc97'/></svg>")
    return Response(svg, media_type="image/svg+xml")


@app.get("/api/config")
def get_config(request: Request) -> Dict[str, Any]:
    global _VIDEO_MODEL_CACHE, _IMAGE_MODEL_CACHE
    if not _VIDEO_MODEL_CACHE:
        try:
            _VIDEO_MODEL_CACHE = openrouter.list_video_models()
        except Exception:
            _VIDEO_MODEL_CACHE = []
    if not _IMAGE_MODEL_CACHE:
        try:
            _IMAGE_MODEL_CACHE = openrouter.list_image_models()
        except Exception:
            _IMAGE_MODEL_CACHE = []
    slim = [
        {
            "id": m["id"],
            "name": m.get("name", m["id"]),
            "durations": m.get("supported_durations") or [],
            "resolutions": m.get("supported_resolutions") or [],
            "aspect_ratios": m.get("supported_aspect_ratios") or [],
            "frame_images": m.get("supported_frame_images") or [],
            "audio": bool(m.get("generate_audio")),
            "pricing": m.get("pricing_skus") or {},
        }
        for m in _VIDEO_MODEL_CACHE
    ]
    slim.sort(key=lambda m: (not m["id"].startswith("google/veo"), m["id"]))
    # Image models that edit well enough for this: Google's and OpenAI's. The full list has
    # dozens of text-to-image-only models that would just be ways to fail.
    images = [m for m in _IMAGE_MODEL_CACHE if m["id"].startswith(("google/gemini", "openai/"))]
    images.sort(key=lambda m: (m["id"] != DEFAULTS["image_model"], m["id"]))
    return {
        "defaults": DEFAULTS,
        # Only advertise the machine's keys to a caller that is actually allowed to use them.
        "server_key": bool(request_keys(request)),
        "server_keys": sorted(request_keys(request).keys()),
        "video_models": slim,
        "image_models": images,
        "max_batch": MAX_BATCH,
    }


class KeyBody(BaseModel):
    value: str


@app.get("/api/settings/keys", dependencies=[Depends(local_only)])
def list_keys() -> Dict[str, Any]:
    """Which providers are configured and where the key came from. Never the key itself."""
    return {
        "keychain": secrets.keychain_available(),
        "fallback_path": str(secrets.FALLBACK),
        "providers": secrets.status(),
    }


@app.put("/api/settings/keys/{name}", dependencies=[Depends(local_only)])
def put_key(name: str, body: KeyBody) -> Dict[str, Any]:
    if name not in {provider["name"] for provider in secrets.PROVIDERS}:
        raise HTTPException(404, "Unknown provider")
    try:
        where = secrets.save(name, body.value)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True, "stored_in": where, "providers": secrets.status()}


@app.delete("/api/settings/keys/{name}", dependencies=[Depends(local_only)])
def delete_key(name: str) -> Dict[str, Any]:
    if name not in {provider["name"] for provider in secrets.PROVIDERS}:
        raise HTTPException(404, "Unknown provider")
    secrets.forget(name)
    return {"ok": True, "providers": secrets.status()}


@app.get("/api/projects")
def list_projects(user: Dict[str, Any] = Depends(current_user)) -> List[Dict[str, Any]]:
    return store.list_all(user["id"])


@app.get("/api/projects/{project_id}")
def get_project(project_id: str, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    project = store.load(user["id"], project_id)
    if not project:
        raise HTTPException(404, "No such project")
    return project


@app.delete("/api/projects/{project_id}")
def delete_project(project_id: str, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, bool]:
    store.delete(user["id"], project_id)
    return {"ok": True}


MAX_UPLOAD_MB = int(config.get("SAMESHOT_MAX_UPLOAD_MB", "300"))


def _is_photo(file: UploadFile) -> bool:
    suffix = Path(file.filename or "").suffix.lower()
    return suffix in stills.IMAGE_TYPES or (file.content_type or "").startswith("image/")


@app.post("/api/projects")
async def upload_project(file: UploadFile = File(...), user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    if not file.filename:
        raise HTTPException(400, "No file")
    photo = _is_photo(file)
    suffix = Path(file.filename).suffix.lower()
    if photo and suffix not in stills.IMAGE_TYPES:
        raise HTTPException(400, "Photos must be JPEG, PNG or WebP.")
    if not photo and suffix and suffix not in VIDEO_TYPES:
        raise HTTPException(400, "That is not a clip format SameShot opens. Use MP4, MOV or WebM.")
    owner = user["id"]
    project = store.create(owner, file.filename)
    folder = store.project_dir(owner, project["id"])
    source = folder / ("source" + (suffix or ".mp4"))
    digest = hashlib.sha256()
    written = 0
    with source.open("wb") as handle:
        while True:
            chunk = file.file.read(1 << 20)
            if not chunk:
                break
            written += len(chunk)
            if written > MAX_UPLOAD_MB * 1024 * 1024:
                handle.close()
                store.delete(owner, project["id"])
                raise HTTPException(413, "Uploads are limited to {0} MB here.".format(MAX_UPLOAD_MB))
            digest.update(chunk)
            handle.write(chunk)
    project["sha256"] = digest.hexdigest()

    try:
        info = image_size(source) if photo else probe(source)
    except RuntimeError as exc:
        store.delete(owner, project["id"])
        raise HTTPException(400, str(exc))

    project.update({
        "kind": "image" if photo else "video",
        "source": source.name,
        "duration": 0.0 if photo else round(float(info["duration"]), 2),
        "width": int(info["width"]),
        "height": int(info["height"]),
        "fps": 0.0 if photo else round(float(info["fps"]), 2),
        "source_url": store.media_url(project["id"], source.name),
        "size_mb": round(source.stat().st_size / (1024 * 1024), 2),
    })

    if not photo:
        extracted = extract_frames(source, folder / "frames", count=12, width=640,
                                   duration=float(info["duration"]))
        project["frames"] = [
            {"index": f.index, "t": round(f.timestamp, 2), "file": f.path.name,
             "url": store.media_url(project["id"], "frames", f.path.name)}
            for f in extracted
        ]
    poster = make_poster(source, folder / "poster.jpg", still=photo)
    project["poster"] = store.media_url(project["id"], poster.name) if poster else ""

    # Same footage as a clip already in the library: carry over the read and the
    # prompts so the copy is usable straight away, instead of an empty twin that
    # has to be paid for again. Renders stay with the clip that produced them.
    twin = store.find_by_hash(owner, project["sha256"])
    if twin and twin["id"] != project["id"] and twin.get("analysis"):
        project["analysis"] = twin["analysis"]
        project["analysis_model"] = twin.get("analysis_model", "")
        project["analysis_source"] = twin.get("analysis_source", "")
        project["analysed_at"] = twin.get("analysed_at", 0.0)
        project["variants"] = [dict(variant, renders=[]) for variant in twin.get("variants", [])]
        project["copied_from"] = twin["name"]

    return store.save(project)


def is_photo_project(project: Dict[str, Any]) -> bool:
    return project.get("kind") == "image"


def _variant_from(change: str, composed: Dict[str, Any], model: str, variant_id: str = "") -> Dict[str, Any]:
    """A prompt variant as stored, from what the rewriter returned. Same shape for clips and photos."""
    change = change.strip()
    return {
        "id": variant_id or store.new_id("v"),
        "label": change or "Original",
        "change": change,
        "prompt": composed["prompt"].strip(),
        "negative_prompt": (composed.get("negative_prompt") or "").strip(),
        "image_edit_instruction": (composed.get("image_edit_instruction") or "").strip() if change else "",
        "scope": (composed.get("scope") or "") if change else "",
        "video_prompt": (composed.get("video_prompt") or "").strip(),
        "changed": composed.get("changed") or [],
        "preserved": composed.get("preserved") or [],
        "spec": {},
        "violations": composed.get("violations") or [],
        "model": model,
        "created_at": store.now(),
        "renders": [],
    }


class AnalyzeBody(BaseModel):
    model: Optional[str] = None
    edit_model: Optional[str] = None
    hint: str = ""
    mode: str = "auto"
    duration: int = 8


@app.post("/api/projects/{project_id}/analyze")
def start_analysis(project_id: str, request: Request, body: AnalyzeBody,
                   user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    owner = user["id"]
    project = store.load(owner, project_id)
    if not project:
        raise HTTPException(404, "No such project")
    _require_original(project)
    keys = need_keys(request)
    model = body.model or DEFAULTS["analysis_model"]
    edit_model = body.edit_model or DEFAULTS["edit_model"]
    reader = llm.pick(model, keys.get("openrouter", ""), keys.get("google", ""))
    writer = llm.pick(edit_model, keys.get("openrouter", ""), keys.get("google", ""))
    job = jobs.create("analyze", project_id, "Analysing " + project["name"], owner=owner)

    def work(log: Any) -> Dict[str, Any]:
        snapshot = store.load_or_raise(owner, project_id)
        folder = store.project_dir(owner, project_id)
        if is_photo_project(snapshot):
            spec = stills.analyze(reader, folder / snapshot["source"], hint=body.hint, log=log)
            log("Writing the base prompt with " + writer.label)
            composed = stills.compose(writer, spec, "", duration=body.duration, log=log)
        else:
            spec = analyze_mod.analyze(
                reader, folder / snapshot["source"], frames_of(snapshot),
                float(snapshot["duration"]), hint=body.hint, mode=body.mode, log=log,
            )
            log("Writing the base prompt with " + writer.label)
            composed = edit_mod.compose(writer, spec, "", duration=body.duration, log=log)

        with store.edit(owner, project_id) as current:
            current["analysis"] = spec
            current["analysis_model"] = model
            current["analysis_source"] = spec.get("_source", "")
            current["analysed_at"] = store.now()
            existing = store.find_variant(current, "base")
            base = _variant_from("", composed, edit_model, variant_id="base")
            base.update({"spec": spec, "violations": [],
                         "renders": existing.get("renders", []) if existing else []})
            store.upsert_variant(current, base)
        log("Analysis complete")
        return {"project_id": project_id}

    return jobs.run(job, work)


class EditBody(BaseModel):
    change: str
    model: Optional[str] = None
    duration: int = 8


@app.post("/api/projects/{project_id}/edit")
def start_edit(project_id: str, request: Request, body: EditBody,
               user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    owner = user["id"]
    project = store.load(owner, project_id)
    if not project:
        raise HTTPException(404, "No such project")
    _require_original(project)
    if not project.get("analysis"):
        raise HTTPException(400, "Read it first")
    if not body.change.strip():
        raise HTTPException(400, "Describe the change you want")
    keys = need_keys(request)
    model = body.model or DEFAULTS["edit_model"]
    writer = llm.pick(model, keys.get("openrouter", ""), keys.get("google", ""))
    job = jobs.create("edit", project_id, body.change.strip(), owner=owner)

    def work(log: Any) -> Dict[str, Any]:
        snapshot = store.load_or_raise(owner, project_id)
        log("Applying the edit with " + writer.label)
        if is_photo_project(snapshot):
            composed = stills.compose(writer, snapshot["analysis"], body.change, duration=body.duration, log=log)
        else:
            base = store.find_variant(snapshot, "base")
            composed = edit_mod.compose(
                writer, snapshot["analysis"], body.change, duration=body.duration,
                base_prompt=(base or {}).get("prompt", ""), log=log,
            )
        variant = _variant_from(body.change, composed, model)
        with store.edit(owner, project_id) as current:
            store.upsert_variant(current, variant)
        log("New prompt ready")
        return {"project_id": project_id, "variant_id": variant["id"]}

    return jobs.run(job, work)


class VariantPatch(BaseModel):
    prompt: Optional[str] = None
    negative_prompt: Optional[str] = None


@app.patch("/api/projects/{project_id}/variants/{variant_id}")
def patch_variant(project_id: str, variant_id: str, body: VariantPatch,
                  user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    """Hand-edit a prompt before rendering it - the model's draft is a starting point."""
    with store.edit(user["id"], project_id) as current:
        variant = store.find_variant(current, variant_id)
        if not variant:
            raise HTTPException(404, "No such prompt variant")
        if body.prompt is not None:
            if not body.prompt.strip():
                raise HTTPException(400, "The prompt cannot be empty")
            variant["prompt"] = body.prompt.strip()
        if body.negative_prompt is not None:
            variant["negative_prompt"] = body.negative_prompt.strip()
        variant["edited_at"] = store.now()
        return dict(variant)


RENDER_MODES = {"video": {"text", "frame_locked"}, "image": {"image", "animate"}}


class RenderBody(BaseModel):
    variant_id: str
    model: Optional[str] = None
    image_model: Optional[str] = None
    mode: str = "text"
    duration: int = 8
    resolution: str = "1080p"
    aspect_ratio: Optional[str] = None
    generate_audio: bool = False
    seed: Optional[int] = None
    frame_time: float = 0.05
    from_render: Optional[str] = None


@app.post("/api/projects/{project_id}/render")
def start_render(project_id: str, request: Request, body: RenderBody,
                 user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    owner = user["id"]
    project = store.load(owner, project_id)
    if not project:
        raise HTTPException(404, "No such project")
    _require_original(project)
    variant = store.find_variant(project, body.variant_id)
    if not variant:
        raise HTTPException(404, "No such prompt variant")
    kind = project.get("kind", "video")
    if body.mode not in RENDER_MODES[kind]:
        raise HTTPException(400, "A {0} cannot be rendered as `{1}`.".format(
            "photo" if kind == "image" else "clip", body.mode))
    if body.mode == "image" and not (variant.get("image_edit_instruction") or variant.get("change")):
        raise HTTPException(400, "The original needs no edit - animate it instead.")
    keys = need_keys(request)
    options = {
        "model": body.model or DEFAULTS["video_model"],
        "image_model": body.image_model or DEFAULTS["image_model"],
        "mode": body.mode,
        "duration": body.duration,
        "resolution": body.resolution,
        "aspect_ratio": body.aspect_ratio or generate.aspect_for(project["width"], project["height"]),
        "generate_audio": body.generate_audio,
        "seed": body.seed,
        "frame_time": body.frame_time,
        "from_render": body.from_render,
    }
    verb = {"image": "Editing", "animate": "Animating"}.get(body.mode, "Rendering")
    job = jobs.create("render", project_id, verb + ": " + (variant.get("label") or "prompt"), owner=owner)

    def work(log: Any) -> Dict[str, Any]:
        snapshot = store.load_or_raise(owner, project_id)
        snapshot_variant = store.find_variant(snapshot, body.variant_id)
        if snapshot_variant is None:
            raise KeyError("Prompt variant {0} is gone".format(body.variant_id))
        started = time.time()
        entry = generate.render(keys, snapshot, snapshot_variant, options, log)
        entry["seconds"] = round(time.time() - started, 1)
        with store.edit(owner, project_id) as current:
            target = store.find_variant(current, body.variant_id) or store.upsert_variant(current, snapshot_variant)
            target.setdefault("renders", []).append(entry)
        entry["fidelity"] = _auto_diff(owner, project_id, entry, log)
        return {"project_id": project_id, "render": entry}

    return jobs.run(job, work)


MAX_BATCH = 12


class BatchBody(BaseModel):
    changes: List[str]
    model: Optional[str] = None
    image_model: Optional[str] = None
    duration: int = 8


@app.post("/api/projects/{project_id}/batch")
def start_batch(project_id: str, request: Request, body: BatchBody,
                user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    """One photo, several changes: a prompt and an edited photo for each, side by side.

    Photos only. An edit costs cents and takes seconds, so trying ten ideas is cheap; the one
    that works is then animated. The same on clips would be ten video renders.
    """
    owner = user["id"]
    project = store.load(owner, project_id)
    if not project:
        raise HTTPException(404, "No such project")
    _require_original(project)
    if not is_photo_project(project):
        raise HTTPException(400, "Batches work on photos. For a clip, write the prompts one at a time.")
    if not project.get("analysis"):
        raise HTTPException(400, "Read it first")
    changes: List[str] = []
    for change in body.changes:
        change = change.strip()
        if change and change.lower() not in {c.lower() for c in changes}:
            changes.append(change)
    if not changes:
        raise HTTPException(400, "List at least one change")
    if len(changes) > MAX_BATCH:
        raise HTTPException(400, "At most {0} changes at a time.".format(MAX_BATCH))
    keys = need_keys(request)
    model = body.model or DEFAULTS["edit_model"]
    image_model = body.image_model or DEFAULTS["image_model"]
    writer = llm.pick(model, keys.get("openrouter", ""), keys.get("google", ""))
    job = jobs.create("batch", project_id, "{0} variants of {1}".format(len(changes), project["name"]), owner=owner)

    def work(log: Any) -> Dict[str, Any]:
        snapshot = store.load_or_raise(owner, project_id)

        def one(change: str) -> Dict[str, Any]:
            started = time.time()       # the whole change: writing the prompt, then the edit
            composed = stills.compose(writer, snapshot["analysis"], change, duration=body.duration)
            variant = _variant_from(change, composed, model)
            with store.edit(owner, project_id) as current:
                store.upsert_variant(current, variant)
            entry = generate.render_image(keys, snapshot, variant, {"image_model": image_model}, lambda _m: None)
            entry["seconds"] = round(time.time() - started, 1)
            with store.edit(owner, project_id) as current:
                store.find_variant(current, variant["id"]).setdefault("renders", []).append(entry)
            fidelity = _auto_diff(owner, project_id, entry, lambda _m: None)
            log("done: {0}".format(change))
            return {"change": change, "variant_id": variant["id"], "render_id": entry["id"],
                    "cost": entry.get("cost"), "fidelity": fidelity}

        log("Writing and editing {0} variants with {1}".format(len(changes), image_model))
        results: List[Dict[str, Any]] = []
        failures: List[Dict[str, str]] = []
        with ThreadPoolExecutor(max_workers=BATCH_WORKERS) as pool:
            futures = {pool.submit(one, change): change for change in changes}
            for future in as_completed(futures):
                try:
                    results.append(future.result())
                except Exception as exc:  # one bad variant must not sink the other nine
                    failures.append({"change": futures[future], "error": str(exc)})
                    log("failed: {0} - {1}".format(futures[future], exc))
        if not results:
            raise RuntimeError("Every variant failed. First error: " + failures[0]["error"])
        order = {change: index for index, change in enumerate(changes)}
        results.sort(key=lambda r: order[r["change"]])
        cost = sum(float(r["cost"]) for r in results if r.get("cost"))
        log("{0} of {1} variants ready".format(len(results), len(changes)))
        return {"project_id": project_id, "results": results, "failures": failures, "cost": round(cost, 4)}

    return jobs.run(job, work)


BATCH_WORKERS = 4


def _render_entry(project: Dict[str, Any], render_id: str) -> Optional[Dict[str, Any]]:
    return generate.find_render(project, render_id)


def _diff_cache(owner: str, project_id: str, render_id: str, count: int) -> Path:
    return store.project_dir(owner, project_id) / "diffs" / render_id / "rows_{0}.json".format(count)


def diff_count(entry: Dict[str, Any], wanted: int) -> int:
    """A photo edit has one position to compare; a clip has as many as were asked for."""
    return 1 if entry.get("kind") == "image" else max(4, min(48, wanted))


def compute_diff(owner: str, project_id: str, render_id: str, count: int, log: Any) -> Dict[str, Any]:
    """Compare the source with a render, cache the rows, and keep the summary on the render."""
    project = store.load_or_raise(owner, project_id)
    entry = _render_entry(project, render_id)
    if not entry:
        raise KeyError("No such render {0}".format(render_id))
    count = diff_count(entry, count)
    folder = store.project_dir(owner, project_id)
    render_path = folder / "renders" / Path(entry["url"]).name
    if not render_path.is_file():
        raise FileNotFoundError("The render file is gone")
    still_render = entry.get("kind") == "image"
    cache = _diff_cache(owner, project_id, render_id, count)
    log("Sampling {0} position{1} from both sides".format(count, "" if count == 1 else "s"))
    rows = framediff.build(
        folder / project["source"], render_path, cache.parent,
        float(project.get("duration") or 0), 0.0 if still_render else float(probe(render_path)["duration"]),
        count=count, log=log, source_is_still=is_photo_project(project), render_is_still=still_render,
    )
    for row in rows:
        for key in ("a", "b", "a_marked", "b_marked"):
            row[key] = store.media_url(project_id, "diffs", render_id, row[key]) if row[key] else ""
    if not rows:
        raise RuntimeError("Could not compare the render with the source.")
    summary = framediff.summarize(rows)
    # How much the edit was meant to touch, in the rewriter's own word; a small edit that
    # changed a large part of the frame is flagged, because then the shot itself moved.
    scope = (store.find_variant(project, entry.get("variant_id") or "") or {}).get("scope") or ""
    fidelity = {"kept": summary["kept"], "area": summary["area"], "change": summary["avg"], "samples": count,
                "scope": scope, "moved": framediff.moved(scope, float(summary["kept"]), still_render)}
    payload = {"count": count, "render_id": render_id, "rows": rows, "summary": summary, "fidelity": fidelity}
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    with store.edit(owner, project_id) as current:
        target = _render_entry(current, render_id)
        if target is not None:
            target["fidelity"] = fidelity
    log("Done - kept {0}% of the frame".format(fidelity["kept"]))
    return payload


def _auto_diff(owner: str, project_id: str, entry: Dict[str, Any], log: Any) -> Optional[Dict[str, Any]]:
    """Every render gets its fidelity numbers straight away. Local ffmpeg, never fatal."""
    try:
        payload = compute_diff(owner, project_id, entry["id"], 8, log)
    except Exception as exc:
        log("Fidelity check skipped: {0}".format(exc))
        return None
    return payload["fidelity"]


@app.get("/api/projects/{project_id}/framediff/{render_id}")
def frame_diff(project_id: str, render_id: str, count: int = 8,
               user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    """Cached frame-by-frame comparison, or 404 if it has not been built yet."""
    project = store.load(user["id"], project_id)
    entry = _render_entry(project, render_id) if project else None
    if not entry:
        raise HTTPException(404, "No such render")
    cache = _diff_cache(user["id"], project_id, render_id, diff_count(entry, count))
    if not cache.is_file():
        raise HTTPException(404, "Not computed yet")
    return json.loads(cache.read_text(encoding="utf-8"))


class DiffBody(BaseModel):
    render_id: str
    count: int = 16


@app.post("/api/projects/{project_id}/framediff")
def start_frame_diff(project_id: str, body: DiffBody,
                     user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    """Compare the source and a render frame by frame. Local ffmpeg only, nothing billable."""
    owner = user["id"]
    project = store.load(owner, project_id)
    if not project:
        raise HTTPException(404, "No such project")
    entry = _render_entry(project, body.render_id)
    if not entry:
        raise HTTPException(404, "No such render")
    count = diff_count(entry, body.count)
    cache = _diff_cache(owner, project_id, body.render_id, count)
    if cache.is_file():
        job = jobs.create("diff", project_id, "Diff (cached)", owner=owner)
        return jobs.run(job, lambda log: json.loads(cache.read_text(encoding="utf-8")))
    if not (store.project_dir(owner, project_id) / "renders" / Path(entry["url"]).name).is_file():
        raise HTTPException(404, "The render file is gone")
    job = jobs.create("diff", project_id, "Diff · {0} frame{1}".format(count, "" if count == 1 else "s"), owner=owner)
    return jobs.run(job, lambda log: compute_diff(owner, project_id, body.render_id, count, log))


# ----------------------------------------------------------- start from a prompt

MAX_PROMPT_OPTIONS = 4
PROMPT_INSTRUCTION = (
    "Create a photorealistic photograph of this scene, landscape 16:9, natural light, "
    "no text, no watermark, no borders: {0}"
)


class FromPromptBody(BaseModel):
    prompt: str
    count: int = 4
    image_model: Optional[str] = None


def _clean_prompt(text: str) -> str:
    text = " ".join((text or "").split())
    if not text:
        raise HTTPException(400, "Describe the shot first")
    if len(text) > 1000:
        raise HTTPException(400, "Keep the description under 1000 characters")
    return text


def _generate_candidates(owner: str, project_id: str, prompt: str, count: int, image_model: str,
                         keys: Dict[str, str], title: str) -> Dict[str, Any]:
    """Make `count` stills from a description, saved to the draft as each one lands.

    Run in parallel, like a batch; one failure does not sink the others.
    """
    job = jobs.create("generate", project_id, title, owner=owner)
    folder = store.project_dir(owner, project_id)

    def work(log: Any) -> Dict[str, Any]:
        def one(_index: int) -> Dict[str, Any]:
            started = time.time()
            result = generate.edit_still(keys, image_model, PROMPT_INSTRUCTION.format(prompt), [])
            candidate_id = store.new_id("c")
            path = generate._save_data_uri(result["uri"], folder / "candidates" / candidate_id)
            size = image_size(path)
            entry = {
                "id": candidate_id, "file": path.name, "prompt": prompt, "model": image_model,
                "url": store.media_url(project_id, "candidates", path.name),
                "width": size["width"], "height": size["height"],
                "cost": result.get("cost"), "seconds": round(time.time() - started, 1),
                "created_at": store.now(),
            }
            with store.edit(owner, project_id) as current:
                current.setdefault("candidates", []).append(entry)
                if not current.get("poster"):
                    current["poster"] = entry["url"]
            log("option ready")
            return entry

        log("Generating {0} option{1} with {2}".format(count, "" if count == 1 else "s", image_model))
        made: List[Dict[str, Any]] = []
        failures: List[str] = []
        with ThreadPoolExecutor(max_workers=MAX_PROMPT_OPTIONS) as pool:
            for future in as_completed([pool.submit(one, i) for i in range(count)]):
                try:
                    made.append(future.result())
                except Exception as exc:
                    failures.append(str(exc))
                    log("failed: {0}".format(exc))
        if not made:
            raise RuntimeError("No option could be generated. First error: " + failures[0])
        cost = sum(float(c["cost"]) for c in made if c.get("cost"))
        return {"project_id": project_id, "made": len(made), "failures": failures, "cost": round(cost, 4)}

    return jobs.run(job, work)


@app.post("/api/projects/from-prompt")
def start_from_prompt(request: Request, body: FromPromptBody,
                      user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    """No photo yet: describe the shot, get a few options, pick one as the original.

    The project starts as a draft holding the options; it becomes an ordinary photo project
    the moment one is picked, and from there the loop is the same as for an upload.
    """
    prompt = _clean_prompt(body.prompt)
    count = max(1, min(MAX_PROMPT_OPTIONS, body.count))
    keys = need_keys(request)
    owner = user["id"]
    project = store.create(owner, prompt[:40] + ".png")
    project.update({"kind": "image", "draft": True, "prompt": prompt, "candidates": []})
    store.save(project)
    return _generate_candidates(owner, project["id"], prompt, count,
                                body.image_model or DEFAULTS["image_model"], keys,
                                "{0} option{1}: {2}".format(count, "" if count == 1 else "s", prompt[:40]))


@app.post("/api/projects/{project_id}/regenerate")
def regenerate_options(project_id: str, request: Request, body: FromPromptBody,
                       user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    """More options for a draft, from the same or an edited description."""
    owner = user["id"]
    project = store.load(owner, project_id)
    if not project:
        raise HTTPException(404, "No such project")
    if not project.get("draft"):
        raise HTTPException(400, "The original is already chosen")
    prompt = _clean_prompt(body.prompt)
    count = max(1, min(MAX_PROMPT_OPTIONS, body.count))
    keys = need_keys(request)
    with store.edit(owner, project_id) as current:
        current["prompt"] = prompt
    return _generate_candidates(owner, project_id, prompt, count,
                                body.image_model or DEFAULTS["image_model"], keys, "More options: " + prompt[:40])


class PickBody(BaseModel):
    candidate_id: str


@app.post("/api/projects/{project_id}/pick")
def pick_original(project_id: str, body: PickBody, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    """The chosen option becomes the original. After this the project is a photo like any other."""
    owner = user["id"]
    folder = store.project_dir(owner, project_id)
    with store.edit(owner, project_id) as current:
        if not current.get("draft"):
            raise HTTPException(400, "The original is already chosen")
        candidate = next((c for c in current.get("candidates", []) if c["id"] == body.candidate_id), None)
        if not candidate:
            raise HTTPException(404, "No such option")
        chosen = folder / "candidates" / candidate["file"]
        source = folder / ("source" + chosen.suffix)
        shutil.copyfile(chosen, source)
        poster = make_poster(source, folder / "poster.jpg", still=True)
        current.update({
            "draft": False, "source": source.name, "source_url": store.media_url(project_id, source.name),
            "width": candidate["width"], "height": candidate["height"], "duration": 0.0, "fps": 0.0,
            "poster": store.media_url(project_id, poster.name) if poster else candidate["url"],
            "sha256": store.hash_file(source), "picked": candidate["id"],
            "size_mb": round(source.stat().st_size / (1024 * 1024), 2),
        })
        return dict(current)


def _require_original(project: Dict[str, Any]) -> None:
    if project.get("draft"):
        raise HTTPException(400, "Pick the original first")


@app.get("/api/examples")
def list_examples(user: Dict[str, Any] = Depends(current_user)) -> List[Dict[str, Any]]:
    """Gallery folders shipped in the repo that can be opened as a project."""
    return export_mod.examples()


@app.post("/api/examples/{name}")
def open_example(name: str, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    """The gallery as a project: something to look at before there is a key or a photo."""
    return export_mod.import_example(user["id"], name)


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str, user: Dict[str, Any] = Depends(current_user)) -> Dict[str, Any]:
    job = jobs.get(job_id)
    if not job or job.get("owner") not in (None, user["id"]):
        raise HTTPException(404, "No such job")
    return job


@app.exception_handler(store.BadId)
def bad_id_handler(_request: Any, _exc: store.BadId) -> JSONResponse:
    return JSONResponse({"detail": "Not found"}, status_code=404)


@app.exception_handler(KeyError)
def key_error_handler(_request: Any, exc: KeyError) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=404)
