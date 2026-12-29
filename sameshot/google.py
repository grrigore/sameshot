"""Direct client for Google's Generative Language API.

A key from AI Studio covers the whole pipeline here: reading the clip and writing the
prompt through `generateContent`, editing a frame through the image model, and
rendering through Veo's `predictLongRunning` plus its operation poll.

Message parts use the same shape as the OpenRouter client (text / image_url /
video_url), so `analyze` and `edit` do not care which backend they were handed.
"""
import base64
import json
import re
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import requests

BASE = "https://generativelanguage.googleapis.com/v1beta"
DATA_URI = re.compile(r"^data:([^;]+);base64,(.*)$", re.DOTALL)

# The app speaks OpenRouter ids; Google has its own names for the same models.
VIDEO_MODELS = {
    "google/veo-3.1": "veo-3.1-generate-preview",
    "google/veo-3.1-fast": "veo-3.1-fast-generate-preview",
    "google/veo-3.1-lite": "veo-3.1-lite-generate-preview",
}
IMAGE_MODELS = {
    "google/gemini-3-pro-image": "gemini-3-pro-image-preview",
    "google/gemini-3-pro-image-preview": "gemini-3-pro-image-preview",
}


def supports_video(model: str) -> bool:
    return model in VIDEO_MODELS


def _headers(api_key: str) -> Dict[str, str]:
    return {"x-goog-api-key": api_key, "Content-Type": "application/json"}


def _inline(data_uri: str) -> Dict[str, Any]:
    match = DATA_URI.match(data_uri or "")
    if not match:
        raise GoogleError("Expected inline base64 data.")
    return {"inlineData": {"mimeType": match.group(1), "data": match.group(2)}}


class GoogleError(RuntimeError):
    pass


def _model_path(model: str) -> str:
    """Accepts `google/gemini-2.5-pro` or `gemini-2.5-pro`; sends what Google expects."""
    name = model.split("/", 1)[-1]
    return name if name.startswith("models/") else "models/" + name


def list_models(api_key: str, timeout: int = 30) -> List[Dict[str, Any]]:
    """Also the cheapest way to check a key is real: it fails loudly if it is not."""
    response = requests.get(BASE + "/models", params={"key": api_key}, timeout=timeout)
    if response.status_code >= 400:
        raise GoogleError("Google rejected the key ({0}): {1}".format(
            response.status_code, response.text[:200]))
    models = response.json().get("models", [])
    return [
        {
            "id": model.get("name", "").replace("models/", ""),
            "label": model.get("displayName", ""),
            "input": model.get("inputTokenLimit"),
        }
        for model in models
        if "generateContent" in (model.get("supportedGenerationMethods") or [])
    ]


def _to_parts(content: Any) -> List[Dict[str, Any]]:
    """Translate our message parts into Google's `parts`."""
    if isinstance(content, str):
        return [{"text": content}]
    parts: List[Dict[str, Any]] = []
    for item in content:
        kind = item.get("type")
        if kind == "text":
            parts.append({"text": item["text"]})
            continue
        url = ((item.get("image_url") or item.get("video_url")) or {}).get("url", "")
        match = DATA_URI.match(url)
        if not match:
            raise GoogleError("Google needs inline data; got a plain URL instead.")
        parts.append({"inline_data": {"mime_type": match.group(1), "data": match.group(2)}})
    return parts


def chat(
    api_key: str,
    model: str,
    messages: List[Dict[str, Any]],
    json_mode: bool = False,
    temperature: float = 0.2,
    max_tokens: int = 6000,
    timeout: int = 600,
) -> Dict[str, Any]:
    """Same contract as openrouter.chat: returns a message dict with `content`."""
    system = [m for m in messages if m.get("role") == "system"]
    turns = [m for m in messages if m.get("role") != "system"]

    payload: Dict[str, Any] = {
        "contents": [
            {"role": "user" if m.get("role") != "assistant" else "model",
             "parts": _to_parts(m.get("content"))}
            for m in turns
        ],
        "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
    }
    if system:
        payload["systemInstruction"] = {"parts": _to_parts(system[0].get("content"))}
    if json_mode:
        payload["generationConfig"]["responseMimeType"] = "application/json"

    response = requests.post(
        "{0}/{1}:generateContent".format(BASE, _model_path(model)),
        params={"key": api_key}, json=payload, timeout=timeout,
    )
    if response.status_code >= 400:
        raise GoogleError("Google call failed ({0}): {1}".format(
            response.status_code, response.text[:400]))

    body = response.json()
    candidates = body.get("candidates") or []
    if not candidates:
        raise GoogleError("Google returned no candidates: " + json.dumps(body)[:300])
    text = "".join(part.get("text", "") for part in candidates[0].get("content", {}).get("parts", []))
    return {"content": text}


def file_data_uri(path, mime: str) -> str:
    return "data:{0};base64,{1}".format(mime, base64.b64encode(path.read_bytes()).decode("ascii"))


# ------------------------------------------------------------------ image editing

def edit_image(api_key: str, model: str, instruction: str, image_uris: List[str]) -> str:
    """Image in, image out. Returns a data URI, same as the OpenRouter client does."""
    name = IMAGE_MODELS.get(model, model.split("/")[-1])
    parts: List[Dict[str, Any]] = [{"text": instruction}]
    for uri in image_uris:
        parts.append(_inline(uri))
    response = requests.post(
        "{0}/models/{1}:generateContent".format(BASE, name),
        headers=_headers(api_key),
        json={"contents": [{"role": "user", "parts": parts}],
              "generationConfig": {"responseModalities": ["IMAGE"]}},
        timeout=300,
    )
    if response.status_code >= 400:
        raise GoogleError("Image edit failed ({0}): {1}".format(response.status_code, response.text[:300]))
    for candidate in response.json().get("candidates", []):
        for part in candidate.get("content", {}).get("parts", []):
            blob = part.get("inlineData") or part.get("inline_data")
            if blob:
                return "data:{0};base64,{1}".format(
                    blob.get("mimeType") or blob.get("mime_type"), blob["data"])
    raise GoogleError("Google returned no image.")


# ---------------------------------------------------------------- video generation

def create_video(
    api_key: str,
    model: str,
    prompt: str,
    duration: Optional[int] = None,
    resolution: Optional[str] = None,
    aspect_ratio: Optional[str] = None,
    generate_audio: Optional[bool] = None,
    negative_prompt: str = "",
    first_frame: Optional[str] = None,
    last_frame: Optional[str] = None,
) -> str:
    """Start a Veo render. Returns the operation name to poll."""
    name = VIDEO_MODELS.get(model, model.split("/")[-1])
    instance: Dict[str, Any] = {"prompt": prompt}
    if first_frame:
        instance["image"] = _inline(first_frame)
    if last_frame:
        instance["lastFrame"] = _inline(last_frame)

    parameters: Dict[str, Any] = {}
    if aspect_ratio:
        parameters["aspectRatio"] = aspect_ratio
    if resolution:
        parameters["resolution"] = resolution.lower() if resolution.upper() == "4K" else resolution
    if duration:
        parameters["durationSeconds"] = str(int(duration))
    if generate_audio is not None:
        parameters["generateAudio"] = bool(generate_audio)
    if negative_prompt:
        parameters["negativePrompt"] = negative_prompt

    response = requests.post(
        "{0}/models/{1}:predictLongRunning".format(BASE, name),
        headers=_headers(api_key),
        json={"instances": [instance], "parameters": parameters},
        timeout=120,
    )
    if response.status_code >= 400:
        raise GoogleError("Veo rejected the request ({0}): {1}".format(
            response.status_code, response.text[:400]))
    operation = response.json().get("name")
    if not operation:
        raise GoogleError("No operation name in the response.")
    return operation


def wait_for_video(
    api_key: str,
    operation: str,
    on_status: Optional[Callable[[str], None]] = None,
    timeout: int = 1800,
) -> str:
    """Poll until the render lands; returns the download URI."""
    deadline = time.time() + timeout
    delay = 3
    announced = False
    while time.time() < deadline:
        response = requests.get("{0}/{1}".format(BASE, operation), headers=_headers(api_key), timeout=60)
        if response.status_code >= 400:
            raise GoogleError("Polling failed ({0}): {1}".format(response.status_code, response.text[:300]))
        body = response.json()
        if body.get("error"):
            raise GoogleError("Veo failed: " + json.dumps(body["error"])[:300])
        if body.get("done"):
            samples = (body.get("response", {}).get("generateVideoResponse", {})
                       .get("generatedSamples") or [])
            uri = (samples[0].get("video", {}) or {}).get("uri") if samples else ""
            if not uri:
                raise GoogleError("Finished with no video: " + json.dumps(body)[:300])
            return uri
        if on_status and not announced:
            on_status("rendering")
            announced = True
        time.sleep(delay)
        delay = min(10, delay + 2)     # gentle backoff, per Google's guidance
    raise GoogleError("Veo timed out after {0}s.".format(timeout))


def download_video(api_key: str, uri: str, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(uri, headers={"x-goog-api-key": api_key}, stream=True, timeout=600) as response:
        response.raise_for_status()
        with dest.open("wb") as handle:
            for chunk in response.iter_content(chunk_size=1 << 16):
                handle.write(chunk)
    return dest
