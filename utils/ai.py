"""Ranked Claude, Gemini, and Groq models; returns validated JSON or raises AIUnavailable."""
from __future__ import annotations

import base64
import json
import os
import re
from typing import Any, Callable

from pydantic import TypeAdapter, ValidationError

from utils import net
from utils.retry import retry

VALID_AI_MODES = frozenset({"claude", "gemini", "groq", "auto", "heuristic"})
NON_RETRYABLE_STATUS = frozenset({400, 401, 403, 404, 422, "model_not_found"})


class AIUnavailable(Exception):
    """Raised when no configured AI provider can satisfy the request."""


def _has_anthropic_key() -> bool:
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def _has_gemini_key() -> bool:
    return bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))


def _has_groq_key() -> bool:
    return bool(os.environ.get("GROQ_API_KEY"))


def _claude(prompt: str, max_tokens: int, model: str) -> str:
    import anthropic

    client = anthropic.Anthropic(timeout=180, max_retries=0, **net.anthropic_kwargs())
    msg = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        messages=[{"role": "user", "content": prompt}],
    )
    return "".join(getattr(block, "text", "") for block in msg.content)


def _gemini(prompt: str, max_tokens: int, model: str) -> str:
    from google import genai
    from google.genai import types

    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    client = genai.Client(api_key=key, **net.genai_kwargs())
    resp = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.4,
            max_output_tokens=max_tokens * 2,
        ),
    )
    return resp.text or ""


def _claude_with_images(prompt: str, max_tokens: int, model: str, images: list[tuple[str, bytes]]) -> str:
    import anthropic

    content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for label, image in images:
        content.extend([
            {"type": "text", "text": label},
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": "image/jpeg",
                    "data": base64.b64encode(image).decode("ascii"),
                },
            },
        ])
    client = anthropic.Anthropic(timeout=180, max_retries=0, **net.anthropic_kwargs())
    msg = client.messages.create(
        model=model,
        max_tokens=max_tokens,
        messages=[{"role": "user", "content": content}],
    )
    return "".join(getattr(block, "text", "") for block in msg.content)


def _gemini_with_images(prompt: str, max_tokens: int, model: str, images: list[tuple[str, bytes]]) -> str:
    from google import genai
    from google.genai import types

    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    client = genai.Client(api_key=key, **net.genai_kwargs())
    contents: list[Any] = [types.Part.from_text(text=prompt)]
    for label, image in images:
        contents.extend([
            types.Part.from_text(text=label),
            types.Part.from_bytes(data=image, mime_type="image/jpeg"),
        ])
    resp = client.models.generate_content(
        model=model,
        contents=contents,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.4,
            max_output_tokens=max_tokens * 2,
        ),
    )
    return resp.text or ""


def _groq(prompt: str, max_tokens: int, model: str) -> str:
    from groq import Groq

    with Groq(timeout=180, max_retries=0, **net.groq_kwargs()) as client:
        resp = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": prompt}],
            max_completion_tokens=max_tokens,
        )
    return resp.choices[0].message.content or ""


PROVIDERS: dict[str, tuple[Callable[..., str], Callable[[], bool]]] = {
    "claude": (_claude, _has_anthropic_key),
    "gemini": (_gemini, _has_gemini_key),
    "groq": (_groq, _has_groq_key),
}


def _vision_providers() -> dict[str, tuple[Callable[..., str], Callable[[], bool]]]:
    """Resolve vision providers dynamically so monkeypatching module helpers works in tests."""
    return {
        "claude": (_claude_with_images, _has_anthropic_key),
        "gemini": (_gemini_with_images, _has_gemini_key),
    }


def model_chain(s: Any) -> list[tuple[str, str]]:
    """Return deduplicated (provider, model) pairs permitted by `s.ai`."""
    allowed = {"claude", "gemini", "groq"} if s.ai == "auto" else {s.ai}
    models: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for entry in s.ai_model_hierarchy:
        provider, separator, model = entry.partition(":")
        if not separator or provider not in PROVIDERS or not model:
            raise ValueError(f"invalid AI model hierarchy entry: {entry!r}")
        candidate = (provider, model)
        if provider in allowed and candidate not in seen:
            models.append(candidate)
            seen.add(candidate)
    return models


def extract_json(text: str) -> Any:
    """Pull the first JSON array/object out of a model reply (handles ```json fences and prose)."""
    cleaned = re.sub(r"```(?:json)?", "", text)
    starts = [i for i in (cleaned.find("["), cleaned.find("{")) if i != -1]
    if not starts:
        raise ValueError("no JSON found in reply")
    obj, _ = json.JSONDecoder().raw_decode(cleaned[min(starts):])
    return obj


def _is_retryable(error: Exception) -> bool:
    if isinstance(error, (ImportError, ValidationError, ValueError)):
        return False
    status = getattr(error, "status_code", getattr(error, "code", None))
    return status not in NON_RETRYABLE_STATUS


def _run_provider_chain(
    providers: dict[str, tuple[Callable[..., str], Callable[[], bool]]],
    schema: Any,
    s: Any,
    log: Any,
    what: str,
    invoke: Callable[[Callable[..., str], str], str],
    vision: bool = False,
) -> tuple[Any, str]:
    """Iterate configured providers in ranked order until one returns schema-valid JSON."""
    adapter = TypeAdapter(schema)
    if s.ai not in VALID_AI_MODES:
        raise AIUnavailable(f"unsupported AI mode: {s.ai!r}")
    try:
        models = model_chain(s)
    except ValueError as exc:
        raise AIUnavailable(f"invalid AI model hierarchy: {exc}") from exc

    eligible = [(name, model) for name, model in models if name in providers]
    if vision and not eligible:
        raise AIUnavailable(f"no vision-capable provider is configured ({what}); use Claude or Gemini")

    missing_keys: set[str] = set()
    for index, (name, model) in enumerate(eligible):
        fn, has_key = providers[name]
        if not has_key():
            if name not in missing_keys:
                suffix = "its vision models" if vision else "its models"
                log.debug(f"{name}: no API key set, skipping {suffix}")
                missing_keys.add(name)
            continue

        label = f"{name}:{model}"
        kind = "vision " if vision else ""
        log.info(f"{what}: trying {kind}{label} ({index + 1}/{len(eligible)})")

        def call(provider_fn: Callable[..., str] = fn, model_name: str = model, tag: str = label) -> Any:
            text = invoke(provider_fn, model_name)
            log.debug(f"{tag} raw reply ({len(text)} chars): {text[:1500]}")
            return adapter.validate_python(extract_json(text))

        try:
            result = retry(call, attempts=3, log=log, what=f"{what} via {label}", retry_if=_is_retryable)
            log.info(f"{what}: answered by {label}")
            return result, label
        except ImportError as exc:
            log.warning(f"{what}: {label} skipped (library not installed)")
            log.debug(f"{label} import error: {exc}")
        except (ValidationError, ValueError) as exc:
            log.warning(f"{what}: {label} failed (invalid JSON)")
            log.debug(f"{label} JSON error: {exc}")
        except Exception as exc:  # noqa: BLE001
            log.warning(f"{what}: {label} failed ({_short_error(exc)})")
            log.debug(f"{label} full error: {exc}")

    kind_err = "vision-capable " if vision else ""
    raise AIUnavailable(f"no {kind_err}AI provider could answer ({what})")


def _short_error(exc: Exception) -> str:
    """Return a concise 1-line reason for an AI provider error."""
    msg = str(exc)
    low = msg.lower()
    if "429" in msg or "resource_exhausted" in low or "quota" in low:
        return "429 quota/rate limit"
    if "404" in msg or "not_found" in low or "model_not_found" in low:
        return "404 model not found"
    if "503" in msg or "unavailable" in low:
        return "503 service unavailable"
    if "timeout" in low or "timed out" in low:
        return "timeout"
    first_line = msg.splitlines()[0] if msg else type(exc).__name__
    return first_line[:80]


def ask_json(
    prompt: str,
    schema: Any,
    s: Any,
    log: Any,
    what: str = "AI request",
    max_tokens: int = 4096,
) -> tuple[Any, str]:
    """Try configured models in ranked order. Returns (parsed, provider:model)."""
    return _run_provider_chain(
        PROVIDERS,
        schema,
        s,
        log,
        what,
        lambda fn, model: fn(prompt, max_tokens, model),
    )


def ask_json_with_images(
    prompt: str,
    images: list[tuple[str, bytes]],
    schema: Any,
    s: Any,
    log: Any,
    what: str = "AI request",
    max_tokens: int = 4096,
) -> tuple[Any, str]:
    """Ask configured vision-capable providers in rank order; Groq is skipped."""
    return _run_provider_chain(
        _vision_providers(),
        schema,
        s,
        log,
        what,
        lambda fn, model: fn(prompt, max_tokens, model, images),
        vision=True,
    )
