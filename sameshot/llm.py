"""Which backend answers a text or vision call.

The app has two of them now: OpenRouter (everything, including video) and Google direct
(reading and prompt writing only). A visitor may hold either key, or both. Rendering
asks for OpenRouter explicitly elsewhere; this only routes the language work.
"""
from typing import Any, Dict, List, Optional

from . import google, openrouter


class Client:
    """One `chat` for both backends, so callers stay backend-agnostic."""

    def __init__(self, backend: str, api_key: str, model: str) -> None:
        self.backend = backend
        self.api_key = api_key
        self.model = model

    @property
    def label(self) -> str:
        return "{0} via {1}".format(self.model.split("/")[-1], self.backend)

    def chat(self, messages: List[Dict[str, Any]], **kwargs: Any) -> Dict[str, Any]:
        if self.backend == "google":
            kwargs.pop("retries", None)
            return google.chat(self.api_key, self.model, messages, **kwargs)
        return openrouter.chat(self.api_key, self.model, messages, **kwargs)


def pick(
    model: str,
    openrouter_key: str = "",
    google_key: str = "",
    prefer: Optional[str] = None,
) -> Client:
    """Prefer what the caller asked for, else whichever key is present.

    Google only serves its own models, so a non-Gemini model always goes to OpenRouter.
    """
    is_gemini = "gemini" in model.lower()
    wants_google = prefer == "google" or (prefer is None and not openrouter_key)

    if google_key and is_gemini and wants_google:
        return Client("google", google_key, model)
    if openrouter_key:
        return Client("openrouter", openrouter_key, model)
    if google_key and is_gemini:
        return Client("google", google_key, model)
    raise RuntimeError("No key that can run {0}".format(model))
