"""Thin OpenRouter client: chat completions, image generation, video generation."""
import base64
import json
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import requests

BASE = "https://openrouter.ai/api/v1"
CHAT_URL = BASE + "/chat/completions"
VIDEO_URL = BASE + "/videos"
VIDEO_MODELS_URL = BASE + "/videos/models"


class OpenRouterError(RuntimeError):
    pass


def _headers(api_key: str) -> Dict[str, str]:
    return {
        "Authorization": "Bearer {0}".format(api_key),
        "Content-Type": "application/json",
        "X-Title": "SameShot",
    }


# --------------------------------------------------------------------------- chat

def chat(
    api_key: str,
    model: str,
    messages: List[Dict[str, Any]],
    json_mode: bool = False,
    temperature: float = 0.2,
    max_tokens: int = 8000,
    timeout: int = 600,
    retries: int = 2,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Returns the raw assistant message dict (content, plus `images` when present)."""
    payload: Dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    if extra:
        payload.update(extra)

    last_error = ""
    for attempt in range(retries + 1):
        try:
            response = requests.post(CHAT_URL, headers=_headers(api_key), json=payload, timeout=timeout)
        except requests.RequestException as exc:
            last_error = str(exc)
        else:
            if response.status_code == 200:
                body = response.json()
                if not body.get("choices"):
                    raise OpenRouterError(json.dumps(body.get("error") or body)[:800])
                message = body["choices"][0]["message"]
                # What the call cost, when OpenRouter reports it; callers that bill read it.
                if body.get("usage"):
                    message["_usage"] = body["usage"]
                return message
            last_error = "HTTP {0}: {1}".format(response.status_code, response.text[:600])
            if response.status_code < 500 and response.status_code != 429:
                break
        if attempt < retries:
            time.sleep(2 ** attempt)
    raise OpenRouterError("OpenRouter call failed: {0}".format(last_error))


def parse_json(text: str) -> Dict[str, Any]:
    """Forgiving JSON parse: tolerates ```json fences and surrounding prose."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("```")[1]
        if cleaned.lstrip().lower().startswith("json"):
            cleaned = cleaned.lstrip()[4:]
    cleaned = cleaned.strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(cleaned[start:end + 1])
        except json.JSONDecodeError:
            pass
    raise OpenRouterError("Model did not return valid JSON:\n{0}".format(text[:800]))


def text_message(role: str, content: str) -> Dict[str, Any]:
    return {"role": role, "content": content}


def user_parts(*parts: Dict[str, Any]) -> Dict[str, Any]:
    return {"role": "user", "content": list(parts)}


def text_part(text: str) -> Dict[str, Any]:
    return {"type": "text", "text": text}


def image_part(url: str) -> Dict[str, Any]:
    return {"type": "image_url", "image_url": {"url": url}}


def video_part(url: str) -> Dict[str, Any]:
    return {"type": "video_url", "video_url": {"url": url}}


def file_data_uri(path: Path, mime: str) -> str:
    return "data:{0};base64,{1}".format(mime, base64.b64encode(path.read_bytes()).decode("ascii"))


# -------------------------------------------------------------------- image editing

def edit_image(api_key: str, model: str, instruction: str, image_uris: List[str]) -> str:
    """Image-in / image-out call. Returns the produced image as a data URI."""
    return edit_image_billed(api_key, model, instruction, image_uris)["uri"]


def edit_image_billed(api_key: str, model: str, instruction: str, image_uris: List[str]) -> Dict[str, Any]:
    """Same call, plus what it cost: {"uri": data URI, "cost": dollars or None}."""
    message = chat(
        api_key,
        model,
        [user_parts(text_part(instruction), *[image_part(uri) for uri in image_uris])],
        extra={"modalities": ["image", "text"], "usage": {"include": True}},
        temperature=0.4,
    )
    cost = (message.get("_usage") or {}).get("cost")
    for image in message.get("images") or []:
        url = (image.get("image_url") or {}).get("url")
        if url:
            return {"uri": url, "cost": cost}
    content = message.get("content")
    if isinstance(content, list):
        for part in content:
            if part.get("type") == "image_url":
                url = (part.get("image_url") or {}).get("url")
                if url:
                    return {"uri": url, "cost": cost}
    raise OpenRouterError("Image model returned no image.")


# Tokens one generated image is billed as. Gemini's image models bill a standard image at
# 1120-1290 output tokens; the estimate uses the upper end so it errs on the side of more.
IMAGE_OUTPUT_TOKENS = 1290


def list_image_models(timeout: int = 30) -> List[Dict[str, Any]]:
    """Models that can return an image, with an estimated price per edit in dollars."""
    response = requests.get(BASE + "/models", timeout=timeout)
    response.raise_for_status()
    out = []
    for model in response.json().get("data", []):
        if "image" not in ((model.get("architecture") or {}).get("output_modalities") or []):
            continue
        pricing = model.get("pricing") or {}
        per_token = float(pricing.get("image_output") or pricing.get("completion") or 0)
        out.append({
            "id": model["id"],
            "name": model.get("name", model["id"]),
            "estimate": round(per_token * IMAGE_OUTPUT_TOKENS, 3) if per_token else None,
        })
    return out


# -------------------------------------------------------------------- video generation

def list_video_models(timeout: int = 30) -> List[Dict[str, Any]]:
    response = requests.get(VIDEO_MODELS_URL, timeout=timeout)
    response.raise_for_status()
    return response.json().get("data", [])


def create_video(
    api_key: str,
    model: str,
    prompt: str,
    duration: Optional[int] = None,
    resolution: Optional[str] = None,
    aspect_ratio: Optional[str] = None,
    seed: Optional[int] = None,
    generate_audio: Optional[bool] = None,
    negative_prompt: str = "",
    first_frame: Optional[str] = None,
    last_frame: Optional[str] = None,
) -> Dict[str, Any]:
    body: Dict[str, Any] = {"model": model, "prompt": prompt}
    if duration:
        body["duration"] = int(duration)
    if resolution:
        body["resolution"] = resolution
    if aspect_ratio:
        body["aspect_ratio"] = aspect_ratio
    if seed is not None:
        body["seed"] = int(seed)
    if generate_audio is not None:
        body["generate_audio"] = bool(generate_audio)

    frames: List[Dict[str, Any]] = []
    if first_frame:
        frames.append({"type": "image_url", "image_url": {"url": first_frame}, "frame_type": "first_frame"})
    if last_frame:
        frames.append({"type": "image_url", "image_url": {"url": last_frame}, "frame_type": "last_frame"})
    if frames:
        body["frame_images"] = frames

    if negative_prompt:
        # Passthrough parameter; OpenRouter forwards only the matched provider's block
        # and silently drops the rest, so sending both Google routes is safe.
        options = {"negativePrompt": negative_prompt}
        body["provider"] = {"options": {"google-vertex": dict(options), "google-ai-studio": dict(options)}}

    response = requests.post(VIDEO_URL, headers=_headers(api_key), json=body, timeout=120)
    if response.status_code >= 400:
        raise OpenRouterError("Video request rejected ({0}): {1}".format(response.status_code, response.text[:600]))
    return response.json()


def wait_for_video(
    api_key: str,
    job_id: str,
    on_status: Optional[Callable[[str], None]] = None,
    timeout: int = 1800,
    interval: int = 5,
) -> Dict[str, Any]:
    deadline = time.time() + timeout
    last_status = ""
    while time.time() < deadline:
        response = requests.get(
            "{0}/{1}".format(VIDEO_URL, job_id), headers=_headers(api_key), timeout=60
        )
        if response.status_code >= 400:
            raise OpenRouterError("Polling failed ({0}): {1}".format(response.status_code, response.text[:400]))
        body = response.json()
        status = body.get("status", "")
        if status != last_status:
            last_status = status
            if on_status:
                on_status(status)
        if status == "completed":
            return body
        if status in {"failed", "cancelled", "expired"}:
            raise OpenRouterError("Video generation {0}: {1}".format(status, body.get("error") or ""))
        time.sleep(interval)
    raise OpenRouterError("Video generation timed out after {0}s.".format(timeout))


def download_video(api_key: str, url: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(url, headers={"Authorization": "Bearer {0}".format(api_key)}, stream=True, timeout=600) as response:
        response.raise_for_status()
        with dest.open("wb") as handle:
            for chunk in response.iter_content(chunk_size=1 << 16):
                handle.write(chunk)
    return dest
