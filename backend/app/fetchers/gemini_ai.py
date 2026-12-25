from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import logging
import os
import re
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

import httpx
from PIL import Image, ImageEnhance, ImageOps

from ..config_store import get_output_dir

logger = logging.getLogger("inkycal.ai")

# Runtime AI health & quota tracking
_AI_CALLS_DATE: str = ""
_AI_CALLS_TODAY: int = 0
_AI_LAST_SUCCESS_AT: Optional[str] = None
_AI_LAST_ERROR: Optional[str] = None
_AI_LAST_ERROR_AT: Optional[str] = None
_AI_COOLDOWN_UNTIL: float = 0.0
_MODEL_COOLDOWN_UNTIL: Dict[str, float] = {}
_AI_MEM_CACHE: Dict[str, tuple[float, Dict[str, Any]]] = {}
_ART_JOBS: Dict[str, asyncio.Task] = {}
_ART_JOB_META: Dict[str, Dict[str, Any]] = {}
_ART_ERRORS: Dict[str, str] = {}

DEFAULT_TEXT_MODEL = "gemini-3.5-flash-lite"
DEFAULT_IMAGE_MODEL = "gemini-3.1-flash-lite-image"

TEXT_MODEL_FALLBACKS: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-4-hydrogen",
    "gemini-4-neon",
)
ANTHROPIC_TEXT_FALLBACKS: tuple[str, ...] = (
    "claude-sonnet-4-6",
    "claude-haiku-4-5",
)
OPENAI_TEXT_FALLBACKS: tuple[str, ...] = (
    "gpt-4.1-mini",
    "gpt-4o-mini",
)
IMAGE_MODEL_FALLBACKS: tuple[str, ...] = (
    "gemini-3.1-flash-lite-image",
    "gemini-nano-banana-2.1",
    "gemini-3-pro-image",
)
OPENAI_IMAGE_FALLBACKS: tuple[str, ...] = (
    "gpt-image-1",
)


def detect_ai_provider(
    model: Optional[str] = None,
    explicit: Optional[str] = None,
    base_url: Optional[str] = None,
) -> str:
    exp = str(explicit or "").strip().lower()
    if exp == "openai_compatible" or str(base_url or "").strip():
        return "openai_compatible"
    m = str(model or "").strip().lower()
    if m.startswith("claude"):
        return "anthropic"
    if m.startswith(("gpt-", "o1", "o3", "o4", "chatgpt-", "dall-e")):
        return "openai"
    if m.startswith(("gemini-", "imagen-")):
        return "gemini"
    if exp in ("gemini", "anthropic", "openai", "openai_compatible"):
        return exp
    return "gemini"


def _provider_label(provider: str) -> str:
    return {
        "gemini": "Gemini",
        "anthropic": "Claude",
        "openai": "OpenAI",
        "openai_compatible": "OpenAI-Compatible",
    }.get(provider, "AI")


def is_ai_configured(ai_cfg: Optional[Any]) -> bool:
    if ai_cfg is None:
        return False
    if not getattr(ai_cfg, "enabled", True):
        return False
    has_key = bool(str(getattr(ai_cfg, "api_key", "") or "").strip())
    has_base = bool(str(getattr(ai_cfg, "base_url", "") or "").strip())
    prov = str(getattr(ai_cfg, "provider", "") or "").strip().lower()
    return has_key or (prov == "openai_compatible" and has_base)


def _record_call() -> None:
    global _AI_CALLS_DATE, _AI_CALLS_TODAY
    today = date.today().isoformat()
    if _AI_CALLS_DATE != today:
        _AI_CALLS_DATE = today
        _AI_CALLS_TODAY = 0
    _AI_CALLS_TODAY += 1


def _record_success() -> None:
    global _AI_LAST_SUCCESS_AT, _AI_LAST_ERROR, _AI_LAST_ERROR_AT
    _AI_LAST_SUCCESS_AT = datetime.now(timezone.utc).isoformat()
    _AI_LAST_ERROR = None
    _AI_LAST_ERROR_AT = None


def classify_ai_error(exc: Exception) -> str:
    global _AI_LAST_ERROR, _AI_LAST_ERROR_AT, _AI_COOLDOWN_UNTIL
    raw = str(exc or "").strip()
    low = raw.lower()
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        msg = "Gemini API timed out. Try again in a moment."
    elif "api_key_invalid" in low or "api key not valid" in low or "401" in low or "unauthenticated" in low:
        msg = "Invalid Gemini API key. Check Kindle & Settings → AI."
    elif "limit: 0" in low or ("free tier" in low and ("429" in low or "rate limit" in low or "too_many_requests" in low)):
        msg = "This Gemini image model has 0 quota on the Free Tier. Enable Paid Tier billing in Google AI Studio to generate AI images."
    elif "429" in low or "resource_exhausted" in low or "quota" in low or "rate limit" in low or "too_many_requests" in low:
        _AI_COOLDOWN_UNTIL = time.monotonic() + 65.0
        msg = "Gemini rate limit or quota reached. Cooling down for 65s."
    elif "503" in low or "unavailable" in low or "overloaded" in low or "high demand" in low or "capacity" in low:
        msg = "Gemini is temporarily experiencing high demand across all fallback models. Try again shortly."
    elif "403" in low or "permission_denied" in low:
        msg = "API key lacks access to this Gemini model (check model or billing in Settings → AI)."
    elif "404" in low or "not_found" in low or "not found" in low:
        msg = "Selected Gemini model not found. Choose a supported model in Settings → AI."
    elif "timeout" in low or "timed out" in low or "connect" in low:
        msg = "Gemini API timed out or is unreachable. Will retry automatically."
    else:
        short = raw.splitlines()[0][:160] if raw else type(exc).__name__
        msg = f"Gemini error: {short}"
    _AI_LAST_ERROR = msg
    _AI_LAST_ERROR_AT = datetime.now(timezone.utc).isoformat()
    return msg


def get_ai_status(ai_cfg: Optional[Any]) -> Dict[str, Any]:
    now_m = time.monotonic()
    cd = max(0, int(round(_AI_COOLDOWN_UNTIL - now_m))) if now_m < _AI_COOLDOWN_UNTIL else 0
    today = date.today().isoformat()
    calls = _AI_CALLS_TODAY if _AI_CALLS_DATE == today else 0
    has_key = bool(ai_cfg and str(getattr(ai_cfg, "api_key", "") or "").strip())
    has_base = bool(ai_cfg and str(getattr(ai_cfg, "base_url", "") or "").strip())
    enabled = bool(ai_cfg and getattr(ai_cfg, "enabled", True))
    prov = detect_ai_provider(
        getattr(ai_cfg, "text_model", None) if ai_cfg else None,
        getattr(ai_cfg, "provider", None) if ai_cfg else None,
        getattr(ai_cfg, "base_url", None) if ai_cfg else None,
    )
    now_m = time.monotonic()
    active_jobs = []
    for k, t in list(_ART_JOBS.items()):
        if not t.done():
            m = _ART_JOB_META.get(k) or {}
            started = float(m.get("started_at") or now_m)
            active_jobs.append(
                {
                    "page_id": m.get("page_id") or "",
                    "widget_id": m.get("widget_id"),
                    "model": m.get("model") or DEFAULT_IMAGE_MODEL,
                    "stage": m.get("stage") or "Generating AI artwork…",
                    "elapsed_seconds": max(0, int(round(now_m - started))),
                }
            )
    return {
        "configured": bool(enabled and (has_key or (prov == "openai_compatible" and has_base))),
        "enabled": enabled,
        "has_key": has_key,
        "provider": prov,
        "base_url": (getattr(ai_cfg, "base_url", "") or "") if ai_cfg else "",
        "text_model": (getattr(ai_cfg, "text_model", None) or DEFAULT_TEXT_MODEL) if ai_cfg else DEFAULT_TEXT_MODEL,
        "image_model": (getattr(ai_cfg, "image_model", None) or DEFAULT_IMAGE_MODEL) if ai_cfg else DEFAULT_IMAGE_MODEL,
        "calls_today": calls,
        "last_success_at": _AI_LAST_SUCCESS_AT,
        "last_error": _AI_LAST_ERROR,
        "last_error_at": _AI_LAST_ERROR_AT,
        "cooldown_seconds": cd,
        "pending_art_jobs": len(active_jobs),
        "active_art_jobs": active_jobs,
    }


def _cache_dir() -> Path:
    d = get_output_dir() / "ai_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _cache_key(namespace: str, payload: Any) -> str:
    raw = json.dumps({"ns": namespace, "p": payload}, sort_keys=True, default=str)
    return f"{namespace}_{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]}"


def _load_json_cache(key: str, ttl_sec: float) -> tuple[Optional[Dict[str, Any]], bool]:
    """Return (data, is_fresh). Checks memory then disk so last-good survives restarts."""
    now_m = time.monotonic()
    mem = _AI_MEM_CACHE.get(key)
    if mem is not None:
        return dict(mem[1]), (now_m - mem[0]) < ttl_sec
    p = _cache_dir() / f"{key}.json"
    if p.exists():
        try:
            obj = json.loads(p.read_text(encoding="utf-8"))
            saved_ts = float(obj.get("_saved_epoch", 0.0))
            data = obj.get("data")
            if isinstance(data, dict):
                age = max(0.0, time.time() - saved_ts)
                is_fresh = age < ttl_sec
                _AI_MEM_CACHE[key] = (now_m - age, dict(data))
                return dict(data), is_fresh
        except Exception:
            pass
    return None, False


def _save_json_cache(key: str, data: Dict[str, Any]) -> None:
    _AI_MEM_CACHE[key] = (time.monotonic(), dict(data))
    try:
        p = _cache_dir() / f"{key}.json"
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps({"_saved_epoch": time.time(), "data": data}, ensure_ascii=False),
            encoding="utf-8",
        )
        os.chmod(tmp, 0o644)
        os.replace(tmp, p)
    except Exception:
        pass


def _make_client(api_key: str, timeout_ms: int = 45_000, api_version: Optional[str] = None):
    from google import genai

    http_opts: Dict[str, Any] = {
        "timeout": timeout_ms,
        # Fail fast on 429/5xx instead of hanging for 60+ seconds in SDK backoff loops
        "retry_options": {"attempts": 1},
    }
    if api_version:
        http_opts["api_version"] = api_version
    return genai.Client(api_key=api_key.strip(), http_options=http_opts)


def _is_fallback_retryable(exc: Exception) -> bool:
    """Return True when trying a fallback model is likely to succeed (503/high demand/429/timeout/404)."""
    if isinstance(exc, (TimeoutError, asyncio.TimeoutError)):
        return True
    low = str(exc or "").lower()
    if any(tok in low for tok in ("api_key_invalid", "api key not valid", "401", "unauthenticated", "400", "invalid_argument")):
        return False
    return any(
        tok in low
        for tok in (
            "503",
            "500",
            "502",
            "504",
            "429",
            "404",
            "unavailable",
            "overloaded",
            "high demand",
            "capacity",
            "resource_exhausted",
            "rate limit",
            "too_many_requests",
            "quota",
            "timeout",
            "timed out",
            "internal",
            "not_found",
            "not found",
        )
    )


def _model_candidates(primary: str, fallbacks: tuple[str, ...], allow_fallback: bool) -> List[str]:
    ordered: List[str] = []
    if primary:
        ordered.append(primary)
    if allow_fallback:
        for m in fallbacks:
            if m and m not in ordered:
                ordered.append(m)
    return ordered


def _order_by_cooldown(candidates: List[str]) -> List[str]:
    """Prefer models not currently in per-model cooldown, keeping cooled-down ones as last resort."""
    now_m = time.monotonic()
    ready = [m for m in candidates if _MODEL_COOLDOWN_UNTIL.get(m, 0.0) <= now_m]
    cooled = [m for m in candidates if _MODEL_COOLDOWN_UNTIL.get(m, 0.0) > now_m]
    return ready + cooled


async def _call_anthropic_text_once(
    api_key: str,
    model: str,
    prompt: str,
    *,
    system_instruction: Optional[str] = None,
    timeout_ms: int = 35_000,
) -> str:
    payload: Dict[str, Any] = {
        "model": model,
        "max_tokens": 1024,
        "messages": [{"role": "user", "content": prompt}],
    }
    if system_instruction:
        payload["system"] = system_instruction
    headers = {
        "x-api-key": api_key.strip(),
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    _record_call()
    async with httpx.AsyncClient(timeout=timeout_ms / 1000.0) as client:
        resp = await client.post("https://api.anthropic.com/v1/messages", headers=headers, json=payload)
    if resp.status_code >= 400:
        raise RuntimeError(f"Claude HTTP {resp.status_code}: {resp.text[:240]}")
    data = resp.json()
    parts = [b.get("text", "") for b in (data.get("content") or []) if isinstance(b, dict) and b.get("type") == "text"]
    out = "".join(parts).strip()
    if not out:
        raise RuntimeError("Claude returned an empty response.")
    return out


async def _call_openai_text_once(
    api_key: str,
    model: str,
    prompt: str,
    *,
    system_instruction: Optional[str] = None,
    timeout_ms: int = 35_000,
    base_url: str = "",
) -> str:
    messages: List[Dict[str, str]] = []
    if system_instruction:
        messages.append({"role": "system", "content": system_instruction})
    messages.append({"role": "user", "content": prompt})
    payload: Dict[str, Any] = {
        "model": model,
        "messages": messages,
    }
    headers: Dict[str, str] = {"Content-Type": "application/json"}
    if api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    endpoint = f"{base_url.strip().rstrip('/')}/chat/completions" if base_url.strip() else "https://api.openai.com/v1/chat/completions"
    _record_call()
    async with httpx.AsyncClient(timeout=timeout_ms / 1000.0) as client:
        resp = await client.post(endpoint, headers=headers, json=payload)
    if resp.status_code >= 400:
        raise RuntimeError(f"OpenAI HTTP {resp.status_code}: {resp.text[:240]}")
    data = resp.json()
    choices = data.get("choices") or []
    out = str(((choices[0].get("message") or {}).get("content") if choices else "") or "").strip()
    if not out:
        raise RuntimeError("OpenAI returned an empty response.")
    return out


async def _call_text_once(
    api_key: str,
    model: str,
    prompt: str,
    *,
    system_instruction: Optional[str] = None,
    timeout_ms: int = 35_000,
    provider: Optional[str] = None,
    base_url: str = "",
) -> str:
    resolved = detect_ai_provider(model, explicit=provider, base_url=base_url)
    if resolved == "anthropic":
        return await _call_anthropic_text_once(
            api_key, model, prompt, system_instruction=system_instruction, timeout_ms=timeout_ms
        )
    if resolved in ("openai", "openai_compatible"):
        return await _call_openai_text_once(
            api_key, model, prompt, system_instruction=system_instruction, timeout_ms=timeout_ms, base_url=base_url
        )

    def _run() -> str:
        client = _make_client(api_key, timeout_ms=timeout_ms)
        kwargs: Dict[str, Any] = {
            "model": model,
            "input": prompt,
            "store": False,
        }
        if system_instruction:
            kwargs["system_instruction"] = system_instruction
        interaction = client.interactions.create(timeout=timeout_ms / 1000.0, **kwargs)
        return (interaction.output_text or "").strip()

    _record_call()
    out = await asyncio.wait_for(asyncio.to_thread(_run), timeout=(timeout_ms / 1000.0) + 5.0)
    if not out:
        raise RuntimeError("Gemini returned an empty response.")
    return out


async def _call_text(
    api_key: str,
    model: str,
    prompt: str,
    *,
    system_instruction: Optional[str] = None,
    timeout_ms: int = 35_000,
    allow_fallback: bool = True,
    provider: Optional[str] = None,
    base_url: str = "",
) -> str:
    if time.monotonic() < _AI_COOLDOWN_UNTIL:
        raise RuntimeError("AI rate limit cooling down")

    primary = (model or DEFAULT_TEXT_MODEL).strip() or DEFAULT_TEXT_MODEL
    resolved = detect_ai_provider(primary, explicit=provider, base_url=base_url)
    fallbacks = (
        ()
        if resolved == "openai_compatible"
        else ANTHROPIC_TEXT_FALLBACKS
        if resolved == "anthropic"
        else OPENAI_TEXT_FALLBACKS
        if resolved == "openai"
        else TEXT_MODEL_FALLBACKS
    )
    candidates = _order_by_cooldown(_model_candidates(primary, fallbacks, allow_fallback))
    last_exc: Optional[Exception] = None
    extra_kw: Dict[str, Any] = {}
    if provider:
        extra_kw["provider"] = resolved
    if base_url:
        extra_kw["base_url"] = base_url
    for idx, cand in enumerate(candidates):
        try:
            out = await _call_text_once(
                api_key,
                cand,
                prompt,
                system_instruction=system_instruction,
                timeout_ms=timeout_ms,
                **extra_kw,
            )
            _MODEL_COOLDOWN_UNTIL.pop(cand, None)
            _record_success()
            return out
        except Exception as exc:
            last_exc = exc
            if idx + 1 < len(candidates) and _is_fallback_retryable(exc):
                _MODEL_COOLDOWN_UNTIL[cand] = time.monotonic() + 60.0
                logger.warning(
                    "%s text model %s failed (%s); falling back to %s",
                    _provider_label(resolved),
                    cand,
                    str(exc).splitlines()[0][:120],
                    candidates[idx + 1],
                )
                continue
            raise
    assert last_exc is not None
    raise last_exc


async def _call_openai_image_once(
    api_key: str,
    model: str,
    prompt: str,
    *,
    aspect_ratio: str = "3:4",
    timeout_ms: int = 60_000,
) -> bytes:
    ar = (aspect_ratio or "3:4").strip()
    if ar in ("4:3", "16:9", "3:2"):
        size = "1536x1024"
    elif ar == "1:1":
        size = "1024x1024"
    else:
        size = "1024x1536"
    payload = {
        "model": model,
        "prompt": prompt,
        "n": 1,
        "size": size,
    }
    headers = {
        "Authorization": f"Bearer {api_key.strip()}",
        "Content-Type": "application/json",
    }
    _record_call()
    async with httpx.AsyncClient(timeout=timeout_ms / 1000.0) as client:
        resp = await client.post("https://api.openai.com/v1/images/generations", headers=headers, json=payload)
    if resp.status_code >= 400:
        raise RuntimeError(f"OpenAI Image HTTP {resp.status_code}: {resp.text[:240]}")
    items = resp.json().get("data") or []
    b64 = items[0].get("b64_json") if items and isinstance(items[0], dict) else None
    if not b64:
        raise RuntimeError("OpenAI image model returned no image data.")
    return base64.b64decode(b64)


async def _call_image_once(
    api_key: str,
    model: str,
    prompt: str,
    *,
    aspect_ratio: str = "3:4",
    timeout_ms: int = 60_000,
) -> bytes:
    if detect_ai_provider(model) == "openai":
        return await _call_openai_image_once(
            api_key, model, prompt, aspect_ratio=aspect_ratio, timeout_ms=timeout_ms
        )

    def _run() -> bytes:
        client = _make_client(api_key, timeout_ms=timeout_ms)
        interaction = client.interactions.create(
            model=model,
            input=prompt,
            timeout=timeout_ms / 1000.0,
            response_format={"type": "image", "aspect_ratio": aspect_ratio},
            store=False,
        )
        img_obj = getattr(interaction, "output_image", None)
        if not img_obj or not getattr(img_obj, "data", None):
            raise RuntimeError("Gemini image model returned no image data.")
        data = img_obj.data
        return base64.b64decode(data) if isinstance(data, str) else bytes(data)

    _record_call()
    return await asyncio.wait_for(asyncio.to_thread(_run), timeout=(timeout_ms / 1000.0) + 5.0)


async def _call_image(
    api_key: str,
    model: str,
    prompt: str,
    *,
    aspect_ratio: str = "3:4",
    timeout_ms: int = 60_000,
    allow_fallback: bool = True,
) -> bytes:
    if time.monotonic() < _AI_COOLDOWN_UNTIL:
        raise RuntimeError("AI rate limit cooling down")

    primary = (model or DEFAULT_IMAGE_MODEL).strip() or DEFAULT_IMAGE_MODEL
    provider = detect_ai_provider(primary)
    fallbacks = OPENAI_IMAGE_FALLBACKS if provider == "openai" else IMAGE_MODEL_FALLBACKS
    candidates = _order_by_cooldown(_model_candidates(primary, fallbacks, allow_fallback))
    last_exc: Optional[Exception] = None
    for idx, cand in enumerate(candidates):
        try:
            raw = await _call_image_once(
                api_key,
                cand,
                prompt,
                aspect_ratio=aspect_ratio,
                timeout_ms=timeout_ms,
            )
            _MODEL_COOLDOWN_UNTIL.pop(cand, None)
            _record_success()
            return raw
        except Exception as exc:
            last_exc = exc
            # Don't burn fallback attempts if Free Tier has 0 image quota across raster models
            if "limit: 0" in str(exc or "").lower():
                raise
            if idx + 1 < len(candidates) and _is_fallback_retryable(exc):
                _MODEL_COOLDOWN_UNTIL[cand] = time.monotonic() + 60.0
                logger.warning(
                    "Gemini image model %s failed (%s); falling back to %s",
                    cand,
                    str(exc).splitlines()[0][:120],
                    candidates[idx + 1],
                )
                continue
            raise
    assert last_exc is not None
    raise last_exc


async def test_gemini_connection(
    api_key: str,
    text_model: str = DEFAULT_TEXT_MODEL,
    *,
    provider: Optional[str] = None,
    base_url: str = "",
) -> Dict[str, Any]:
    key = (api_key or "").strip()
    model = (text_model or DEFAULT_TEXT_MODEL).strip()
    resolved = detect_ai_provider(model, explicit=provider, base_url=base_url)
    if not key and not (resolved == "openai_compatible" and base_url.strip()):
        return {"ok": False, "provider": resolved, "error": f"Enter a {_provider_label(resolved)} API key first."}
    t0 = time.monotonic()
    try:
        out = await _call_text(
            key,
            model,
            "Reply with the single word OK.",
            allow_fallback=False,
            timeout_ms=20_000,
            provider=resolved,
            base_url=base_url,
        )
        ms = int(round((time.monotonic() - t0) * 1000))
        return {"ok": True, "provider": resolved, "model": model, "reply": out[:32], "latency_ms": ms, "error": None}
    except Exception as exc:
        return {"ok": False, "provider": resolved, "model": model, "error": classify_ai_error(exc)}


async def list_provider_models(
    provider: str,
    api_key: str = "",
    base_url: str = "",
    timeout_s: float = 15.0,
) -> Dict[str, Any]:
    """Query the live provider /models endpoint so users always see current models."""
    resolved = detect_ai_provider(explicit=provider, base_url=base_url)
    key = (api_key or "").strip()
    burl = (base_url or "").strip().rstrip("/")
    if not key and not (resolved == "openai_compatible" and burl):
        return {"ok": False, "provider": resolved, "models": [], "error": f"Enter a {_provider_label(resolved)} API key first."}
    try:
        if resolved == "anthropic":
            headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
            async with httpx.AsyncClient(timeout=timeout_s) as client:
                resp = await client.get("https://api.anthropic.com/v1/models", headers=headers)
            if resp.status_code >= 400:
                raise RuntimeError(f"Claude HTTP {resp.status_code}: {resp.text[:200]}")
            models = [
                str(m.get("id", "")).strip()
                for m in (resp.json().get("data") or [])
                if isinstance(m, dict) and m.get("id")
            ]
            return {"ok": True, "provider": resolved, "models": models, "error": None}

        if resolved in ("openai", "openai_compatible"):
            headers = {"Authorization": f"Bearer {key}"} if key else {}
            endpoint = f"{burl}/models" if burl else "https://api.openai.com/v1/models"
            async with httpx.AsyncClient(timeout=timeout_s) as client:
                resp = await client.get(endpoint, headers=headers)
            if resp.status_code >= 400:
                raise RuntimeError(f"OpenAI HTTP {resp.status_code}: {resp.text[:200]}")
            raw_ids = [
                str(m.get("id", "")).strip()
                for m in (resp.json().get("data") or [])
                if isinstance(m, dict) and m.get("id")
            ]
            if resolved == "openai":
                chat_prefixes = ("gpt-", "o1", "o3", "o4", "chatgpt-")
                models = sorted(
                    {mid for mid in raw_ids if mid.startswith(chat_prefixes) and "realtime" not in mid and "audio" not in mid},
                    reverse=True,
                )
            else:
                models = sorted(set(raw_ids))
            return {"ok": True, "provider": resolved, "models": models, "error": None}

        # Gemini live model list via google-genai SDK
        def _list_gemini() -> List[str]:
            client = _make_client(key, timeout_ms=int(timeout_s * 1000))
            out: List[str] = []
            for m in client.models.list():
                name = str(getattr(m, "name", "") or "").removeprefix("models/").strip()
                if name.startswith("gemini-") and "embedding" not in name:
                    out.append(name)
            return sorted(set(out), reverse=True)

        models = await asyncio.wait_for(asyncio.to_thread(_list_gemini), timeout=timeout_s + 2.0)
        return {"ok": True, "provider": resolved, "models": models, "error": None}
    except Exception as exc:
        return {"ok": False, "provider": resolved, "models": [], "error": classify_ai_error(exc)}


async def _gather_live_context(
    config: Any,
    tz_name: str,
    *,
    include_weather: bool = True,
    include_calendar: bool = True,
    include_todos: bool = True,
    include_feeds: bool = True,
    include_ha: bool = False,
) -> str:
    from .calendar import fetch_calendar
    from .extras import fetch_home_assistant
    from .feeds import fetch_feeds
    from .weather import fetch_weather

    tz = ZoneInfo(tz_name or "America/New_York")
    now_local = datetime.now(tz)
    lines = [f"Current local date/time: {now_local.strftime('%A, %B %-d, %Y at %-I:%M %p')}."]

    if include_weather and getattr(config, "location", None):
        loc = config.location
        try:
            wx = await fetch_weather(
                {
                    "provider": "open-meteo",
                    "location_name": loc.location_name,
                    "latitude": loc.latitude,
                    "longitude": loc.longitude,
                    "units": loc.units,
                    "forecast_days": 3,
                },
                tz_name=tz_name,
            )
            if not wx.get("error"):
                fc = wx.get("forecast") or []
                fc_str = ", ".join(
                    f"{d['day']} {d['high']}/{d['low']} ({d.get('precip', 0)}% precip)" for d in fc[:3]
                )
                lines.append(
                    f"Weather ({wx.get('location')}): {wx.get('temp')}{wx.get('unit_sym')} {wx.get('condition')}, "
                    f"feels {wx.get('feels_like')}{wx.get('unit_sym')}, wind {wx.get('wind')} {wx.get('wind_sym')}. "
                    f"Forecast: {fc_str}."
                )
        except Exception:
            pass

    all_widgets = [w for p in (getattr(config, "pages", None) or []) for w in (p.widgets or [])]

    if include_calendar:
        cal_w = next((w for w in all_widgets if w.type == "calendar" and (w.settings.get("ical_urls") or [])), None)
        if cal_w:
            try:
                cal = await fetch_calendar(cal_w.settings, tz_name=tz_name)
                evs = cal.get("events") or []
                if evs:
                    ev_str = "; ".join(f"{e['day']} {e['time']} {e['summary']}" for e in evs[:6])
                    lines.append(f"Upcoming calendar: {ev_str}.")
            except Exception:
                pass

    if include_todos:
        open_todos: List[str] = []
        for w in all_widgets:
            if w.type == "todos" and w.settings.get("source", "local") == "local":
                for it in (w.settings.get("items") or []):
                    if isinstance(it, dict) and not it.get("done") and it.get("text"):
                        open_todos.append(str(it["text"]).strip())
        if open_todos:
            lines.append(f"Open to-dos ({len(open_todos)}): {', '.join(open_todos[:6])}.")

    if include_feeds:
        feed_w = next((w for w in all_widgets if w.type == "feeds" and (w.settings.get("feed_urls") or [])), None)
        if feed_w:
            try:
                fd = await fetch_feeds(feed_w.settings)
                items = fd.get("items") or []
                if items:
                    hl = "; ".join(str(it.get("title", "")) for it in items[:4])
                    lines.append(f"Top news headlines: {hl}.")
            except Exception:
                pass

    if include_ha and getattr(config, "home_assistant", None) and config.home_assistant.token:
        ha_w = next((w for w in all_widgets if w.type == "home_assistant" and (w.settings.get("entities") or [])), None)
        if ha_w:
            try:
                ha = await fetch_home_assistant(ha_w.settings, global_ha=config.home_assistant)
                ents = ha.get("entities") or []
                if ents:
                    ha_str = ", ".join(f"{e['label']}={e['value']}" for e in ents[:8])
                    lines.append(f"Home Assistant: {ha_str}.")
            except Exception:
                pass

    return "\n".join(lines)


async def generate_daily_briefing(
    config: Any,
    settings: Dict[str, Any],
    tz_name: str = "America/New_York",
    *,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    ai_cfg = getattr(config, "ai", None)
    if not is_ai_configured(ai_cfg):
        return {"text": "", "unconfigured": True, "error": "Configure Gemini API key in Kindle & Settings → AI."}

    refresh_hrs = max(1, min(24, int(settings.get("refresh_hours", 4) or 4)))
    tone = str(settings.get("tone", "concise") or "concise").strip()
    inc_wx = bool(settings.get("include_weather", True))
    inc_cal = bool(settings.get("include_calendar", True))
    inc_todo = bool(settings.get("include_todos", True))
    inc_news = bool(settings.get("include_news", True))
    inc_ha = bool(settings.get("include_ha", False))

    key = _cache_key(
        "briefing",
        {
            "tone": tone,
            "m": ai_cfg.text_model,
            "inc": [inc_wx, inc_cal, inc_todo, inc_news, inc_ha],
            "day": date.today().isoformat(),
        },
    )
    cached, is_fresh = _load_json_cache(key, ttl_sec=refresh_hrs * 3600.0)
    if cached and is_fresh and not force_refresh:
        return cached

    try:
        ctx = await _gather_live_context(
            config,
            tz_name,
            include_weather=inc_wx,
            include_calendar=inc_cal,
            include_todos=inc_todo,
            include_feeds=inc_news,
            include_ha=inc_ha,
        )
        prompt = (
            f"Write a {tone} daily executive briefing for a black-and-white e-ink desk display.\n"
            "Rules: 3 to 4 crisp sentences max (under 75 words). No emojis. No markdown headings. "
            "Highlight only what matters right now (weather, schedule, tasks, headlines).\n\n"
            f"Live Dashboard Context:\n{ctx}"
        )
        out = await _call_text(ai_cfg.api_key, ai_cfg.text_model, prompt)
        tz = ZoneInfo(tz_name or "America/New_York")
        res = {
            "text": out,
            "updated_at": datetime.now(tz).strftime("%-I:%M %p"),
            "error": None,
            "stale": False,
        }
        _save_json_cache(key, res)
        return res
    except Exception as exc:
        err = classify_ai_error(exc)
        if cached:
            return {**cached, "stale": True, "stale_error": err}
        return {"text": "", "error": err}


async def generate_custom_prompt(
    config: Any,
    settings: Dict[str, Any],
    tz_name: str = "America/New_York",
    *,
    offset: int = 0,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    ai_cfg = getattr(config, "ai", None)
    if not is_ai_configured(ai_cfg):
        return {"text": "", "unconfigured": True, "error": "Configure Gemini API key in Kindle & Settings → AI."}

    user_prompt = str(settings.get("prompt", "") or "").strip()
    if not user_prompt:
        return {"text": "", "empty_hint": "Write a custom prompt in the Widget Inspector."}

    refresh_min = max(15, min(1440, int(settings.get("refresh_minutes", 180) or 180)))
    inc_wx = bool(settings.get("include_weather", False))
    inc_cal = bool(settings.get("include_calendar", False))
    inc_ha = bool(settings.get("include_ha", False))

    key = _cache_key(
        "prompt",
        {
            "p": user_prompt,
            "m": ai_cfg.text_model,
            "inc": [inc_wx, inc_cal, inc_ha],
            "off": int(offset or 0),
        },
    )
    cached, is_fresh = _load_json_cache(key, ttl_sec=refresh_min * 60.0)
    if cached and is_fresh and not force_refresh:
        return cached

    try:
        ctx = await _gather_live_context(
            config,
            tz_name,
            include_weather=inc_wx,
            include_calendar=inc_cal,
            include_todos=False,
            include_feeds=False,
            include_ha=inc_ha,
        )
        full_prompt = (
            "Respond concisely for a small black-and-white e-ink display card (under 85 words, no emojis). "
            "Plain text or short bullet points starting with '- '.\n\n"
            f"Context:\n{ctx}\n\n"
            f"User Request:\n{user_prompt}"
        )
        out = await _call_text(ai_cfg.api_key, ai_cfg.text_model, full_prompt)
        tz = ZoneInfo(tz_name or "America/New_York")
        res = {
            "text": out,
            "updated_at": datetime.now(tz).strftime("%-I:%M %p"),
            "error": None,
            "stale": False,
        }
        _save_json_cache(key, res)
        return res
    except Exception as exc:
        err = classify_ai_error(exc)
        if cached:
            return {**cached, "stale": True, "stale_error": err}
        return {"text": "", "error": err}


async def generate_literary_clock(
    ai_cfg: Optional[Any],
    now_local: datetime,
    interval_min: int = 15,
) -> Dict[str, Any]:
    if not is_ai_configured(ai_cfg):
        return {
            "passage": "",
            "attribution": "",
            "unconfigured": True,
            "error": "Configure Gemini API key in Kindle & Settings → AI.",
        }

    step = max(5, min(60, int(interval_min or 15)))
    bucket_min = (now_local.minute // step) * step
    bucket_dt = now_local.replace(minute=bucket_min, second=0, microsecond=0)
    time_label = bucket_dt.strftime("%-I:%M %p")
    key = _cache_key(
        "lit_clock",
        {"day": now_local.date().isoformat(), "t": time_label, "m": ai_cfg.text_model},
    )
    cached, is_fresh = _load_json_cache(key, ttl_sec=86400.0)
    if cached and is_fresh:
        return cached

    try:
        prompt = (
            f"Write a short, atmospheric 1-to-2 sentence literary passage (under 34 words) for an e-ink Author Clock "
            f"referencing the exact time {time_label}. Wrap ONLY the time phrase in **double asterisks** so it stands out. "
            "No emojis. Return valid JSON ONLY with keys: "
            '{"passage": "...", "attribution": "Book Title — Author (or Literary Clock)"}'
        )
        raw = await _call_text(ai_cfg.api_key, ai_cfg.text_model, prompt)
        parsed = _extract_json_obj(raw)
        passage = str(parsed.get("passage") or raw).strip()
        attr = str(parsed.get("attribution") or "").strip()
        res = {"passage": passage, "attribution": attr, "time_label": time_label, "error": None}
        _save_json_cache(key, res)
        return res
    except Exception as exc:
        err = classify_ai_error(exc)
        if cached:
            return {**cached, "stale": True, "stale_error": err}
        return {"passage": f"It was **{time_label}**, and the room stood quietly waiting.", "attribution": err, "error": err}


_CLICHE_RIDDLE_TERMS = (
    "lighter than a feather",
    "hold me for",
    "their breath",
    "your breath",
    "breath",
    "an echo",
    "echo",
    "a map",
    "a shadow",
    "a mirror",
    "a sponge",
    "a towel",
    "a candle",
    "footsteps",
    "a keyboard",
    "a piano",
    "a coin",
)


def _challenge_history_path(mode: str) -> Path:
    safe = re.sub(r"[^a-z0-9_]+", "_", (mode or "challenge").lower())
    return _cache_dir() / f"challenge_history_{safe}.json"


def _load_challenge_history(mode: str) -> List[Dict[str, str]]:
    p = _challenge_history_path(mode)
    if not p.exists():
        return []
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            return [
                {"q": str(it.get("q") or "").strip(), "a": str(it.get("a") or "").strip()}
                for it in raw
                if isinstance(it, dict) and str(it.get("q") or "").strip()
            ][-60:]
    except Exception:
        pass
    return []


def _record_challenge_history(mode: str, question: str, answer: str) -> None:
    q = (question or "").strip()
    a = (answer or "").strip()
    if not q:
        return
    hist = _load_challenge_history(mode)
    q_low = q.lower()
    if any(it["q"].lower() == q_low for it in hist):
        return
    hist.append({"q": q, "a": a})
    hist = hist[-60:]
    try:
        p = _challenge_history_path(mode)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(hist, ensure_ascii=False), encoding="utf-8")
        os.chmod(tmp, 0o644)
        os.replace(tmp, p)
    except Exception:
        pass


def _is_cliche_or_repeat(mode: str, question: str, answer: str, recent: List[Dict[str, str]]) -> bool:
    q_low = (question or "").strip().lower()
    a_low = (answer or "").strip().lower()
    if not q_low:
        return True
    if mode == "ai_riddle":
        for term in _CLICHE_RIDDLE_TERMS:
            if term in q_low or a_low == term or a_low == f"a {term}" or a_low == f"the {term}":
                return True
    for it in recent[-30:]:
        rq = it["q"].lower()
        ra = it["a"].lower()
        if q_low == rq or (ra and len(ra) >= 3 and a_low == ra):
            return True
    return False


async def generate_quote_challenge(
    ai_cfg: Optional[Any],
    mode: str,
    topic: str = "",
    tz_name: str = "America/New_York",
    offset: int = 0,
    avoid_questions: Optional[List[str]] = None,
) -> Dict[str, Any]:
    if not is_ai_configured(ai_cfg):
        return {"text": "", "unconfigured": True, "error": "Configure Gemini API key in Kindle & Settings → AI."}

    today_date = datetime.now(ZoneInfo(tz_name or "America/New_York")).date()
    today_str = today_date.isoformat()
    key = _cache_key(
        "challenge",
        {"mode": mode, "topic": topic.strip().lower(), "day": today_str, "off": int(offset or 0), "m": ai_cfg.text_model},
    )
    cached, is_fresh = _load_json_cache(key, ttl_sec=86400.0)
    if cached and is_fresh:
        return cached

    riddle_angles = [
        "a clever lateral-thinking mini-mystery",
        "a short number or sequence puzzle",
        "a logic deduction puzzle (truth-tellers, switches, or weighing)",
        "a wordplay, anagram, or double-meaning puzzle",
        "a spatial or geometry brainteaser",
        "a counterintuitive everyday physics puzzle",
        "a probability or game-theory brainteaser",
        "a calendar, clock-math, or scheduling puzzle",
        "a detective whodunit clue puzzle",
        "a pattern or letter-sequence puzzle",
        "an engineering or mechanical intuition puzzle",
        "a chess, cards, or board-game logic teaser",
        "a chemistry or kitchen-science puzzle",
        "a geography or navigation brainteaser",
        "a music, linguistics, or etymology puzzle",
        "an astronomy or time-zone brainteaser",
    ]
    general_angles = [
        "science or nature", "history or geography", "everyday objects", "language or wordplay",
        "space or astronomy", "mathematics or logic", "music, art, or literature", "inventions or technology",
        "architecture or engineering", "biology or medicine", "economics or game theory", "cinema or folklore",
    ]
    seed_idx = today_date.toordinal() + int(offset or 0) * 7
    pool = riddle_angles if mode == "ai_riddle" else general_angles
    angle_hint = f" Make it specifically {pool[seed_idx % len(pool)]}." if not topic.strip() else ""

    persisted_hist = _load_challenge_history(mode)
    avoid_entries: List[str] = []
    for it in persisted_hist[-20:]:
        entry = f"{it['q']} (ans: {it['a']})" if it.get("a") else it["q"]
        avoid_entries.append(entry)
    for q in (avoid_questions or [])[-6:]:
        qs = (q or "").strip()
        if qs and qs not in avoid_entries:
            avoid_entries.append(qs)
    avoid_clause = (
        " NEVER repeat or rephrase any of these previously used items or answers: "
        + " | ".join(avoid_entries[-20:])
        + "."
        if avoid_entries
        else ""
    )
    topic_clause = f" Focus on the topic: {topic.strip()}." if topic.strip() else angle_hint
    cliche_ban = (
        " Strictly avoid overused classic riddles whose answers are breath, echo, shadow, map, mirror, "
        "clock, coin, sponge, towel, candle, piano, keyboard, footsteps, tree, wind, river, silence, or fire."
    )
    if mode == "ai_trivia":
        ask = f"Generate 1 fresh, non-obvious general-knowledge trivia question for {today_str} (variant #{int(offset or 0) + 1}).{topic_clause}{avoid_clause}"
        schema_hint = '{"category": "Trivia", "question": "...", "answer": "...", "detail": "1 short sentence explaining why"}'
    elif mode == "ai_riddle":
        ask = f"Generate 1 fresh, genuinely clever brainteaser or logic puzzle for {today_str} (variant #{int(offset or 0) + 1}).{topic_clause}{cliche_ban}{avoid_clause}"
        schema_hint = '{"category": "Brainteaser", "question": "...", "answer": "...", "detail": "1 short explanation"}'
    elif mode == "ai_word":
        ask = f"Pick 1 fascinating, uncommon English word of the day for {today_str} (variant #{int(offset or 0) + 1}).{topic_clause}{avoid_clause}"
        schema_hint = '{"category": "Word of the Day", "question": "Word (part of speech · pronunciation)", "answer": "Concise definition", "detail": "Short example sentence"}'
    else:
        ask = f"Share 1 surprising, verifiable Did-You-Know fact for {today_str} (variant #{int(offset or 0) + 1}).{topic_clause}{avoid_clause}"
        schema_hint = '{"category": "Daily Fact", "question": "Short headline", "answer": "2 crisp sentences explaining the fact", "detail": ""}'

    try:
        res: Optional[Dict[str, Any]] = None
        for attempt in range(2):
            extra = (
                " Your previous draft was too common or repeated a recent answer — invent a completely different, original puzzle."
                if attempt == 1
                else ""
            )
            prompt = (
                f"{ask}{extra} Keep it concise for a small e-ink card. No emojis. "
                f"Return valid JSON ONLY matching: {schema_hint}"
            )
            raw = await _call_text(ai_cfg.api_key, ai_cfg.text_model, prompt)
            obj = _extract_json_obj(raw)
            cand = {
                "mode": mode,
                "category": str(obj.get("category") or mode.replace("ai_", "").title()).strip(),
                "question": str(obj.get("question") or raw).strip(),
                "answer": str(obj.get("answer") or "").strip(),
                "detail": str(obj.get("detail") or "").strip(),
                "error": None,
            }
            res = cand
            if not _is_cliche_or_repeat(mode, cand["question"], cand["answer"], persisted_hist):
                break
        assert res is not None
        _save_json_cache(key, res)
        _record_challenge_history(mode, res["question"], res["answer"])
        return res
    except Exception as exc:
        err = classify_ai_error(exc)
        if cached:
            return {**cached, "stale": True, "stale_error": err}
        return {"mode": mode, "question": "", "answer": "", "error": err}


def _eink_art_key(ai_cfg: Any, kind: str, prompt: str, aspect_ratio: str) -> str:
    """Stable on-demand key (not keyed by date) so cached art persists until user requests regeneration."""
    return _cache_key(
        "eink_art",
        {
            "kind": kind,
            "prompt": (prompt or "").strip(),
            "ar": aspect_ratio,
            "m": getattr(ai_cfg, "image_model", DEFAULT_IMAGE_MODEL) or DEFAULT_IMAGE_MODEL,
        },
    )


def _read_cached_art(key: str) -> tuple[str, str]:
    """Return (data_uri, caption) from the newest cached .svg or .png for key."""
    svg_path = _cache_dir() / f"{key}.svg"
    png_path = _cache_dir() / f"{key}.png"
    meta_path = _cache_dir() / f"{key}_meta.json"
    candidates = []
    if svg_path.exists():
        candidates.append((svg_path.stat().st_mtime, "image/svg+xml", svg_path))
    if png_path.exists():
        candidates.append((png_path.stat().st_mtime, "image/png", png_path))
    if not candidates:
        return "", ""
    candidates.sort(key=lambda x: x[0], reverse=True)
    _, mime, chosen = candidates[0]
    try:
        b64 = base64.b64encode(chosen.read_bytes()).decode("ascii")
        cap = ""
        if meta_path.exists():
            cap = str(json.loads(meta_path.read_text(encoding="utf-8")).get("caption", ""))
        return f"data:{mime};base64,{b64}", cap
    except Exception:
        return "", ""


def _sanitize_svg(raw: str, vw: int, vh: int) -> Optional[str]:
    txt = (raw or "").strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:svg|xml|html)?\s*", "", txt, flags=re.I)
        txt = re.sub(r"\s*```$", "", txt)
    m = re.search(r"<svg\b[^>]*>.*?</svg>", txt, flags=re.S | re.I)
    if not m:
        return None
    svg = m.group(0)
    # Strip any active or external content
    svg = re.sub(r"(?is)<script\b[^>]*>.*?</script>", "", svg)
    svg = re.sub(r"(?is)<foreignObject\b[^>]*>.*?</foreignObject>", "", svg)
    svg = re.sub(r'(?i)\son[a-z]+\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>]+)', "", svg)
    svg = re.sub(r'(?i)(?:xlink:)?href\s*=\s*(?:"\s*(?:javascript:|https?:|data:(?!image/))[^"]*"|\'\s*(?:javascript:|https?:|data:(?!image/))[^\']*\')', "", svg)
    # Ensure xmlns and viewBox on root <svg>
    def _fix_root(match: re.Match) -> str:
        tag = match.group(0)
        if "xmlns=" not in tag.lower():
            tag = tag[:-1] + ' xmlns="http://www.w3.org/2000/svg">'
        if "viewbox=" not in tag.lower():
            tag = tag[:-1] + f' viewBox="0 0 {vw} {vh}">'
        if "preserveaspectratio=" not in tag.lower():
            tag = tag[:-1] + ' preserveAspectRatio="xMidYMid slice">'
        return tag
    svg = re.sub(r"<svg\b[^>]*>", _fix_root, svg, count=1, flags=re.I)
    return svg


async def _generate_svg_eink_art(
    ai_cfg: Any,
    kind: str,
    subject: str,
    aspect_ratio: str,
    *,
    stage_cb: Optional[Any] = None,
) -> str:
    dims = {
        "16:9": (800, 450),
        "4:3": (800, 600),
        "1:1": (600, 600),
        "3:4": (600, 800),
    }
    vw, vh = dims.get(aspect_ratio, (600, 800))
    text_model = getattr(ai_cfg, "text_model", None) or DEFAULT_TEXT_MODEL
    if stage_cb:
        stage_cb(f"Drawing E-Ink vector art with {text_model}…")

    comic_extra = ""
    if kind == "ai_comic":
        comic_extra = (
            "Compose it as a classic single-panel New Yorker editorial ink cartoon with a crisp black outer frame "
            "(20px margin), expressive silhouette/line-art figures and props, and a short witty caption (<= 12 words) "
            "centered in clean Georgia serif typography at the bottom below the frame."
        )
    else:
        comic_extra = (
            "Do NOT include any text or words. Compose a rich multi-layered editorial woodcut / linocut / pen-and-ink "
            "illustration filling the entire canvas edge-to-edge."
        )

    svg_prompt = (
        f"You are an expert printmaker and SVG illustrator creating bespoke monochrome artwork for a high-resolution "
        f"e-ink display. Generate a single self-contained SVG with viewBox=\"0 0 {vw} {vh}\" depicting:\n"
        f"{subject}\n\n"
        f"{comic_extra}\n\n"
        "Artistic & technical requirements:\n"
        f"1. Start with a full-bleed paper background <rect width=\"{vw}\" height=\"{vh}\" fill=\"#f7f7f5\"/>.\n"
        "2. Define reusable <defs> with grayscale <linearGradient> sky/shading and at least two <pattern> fills "
        "(e.g., diagonal ink cross-hatching and fine stipple dots) for authentic engraving/woodcut texture.\n"
        "3. Build rich depth in 4 distinct <g> layers: background sky/atmosphere, midground architecture or terrain, "
        "detailed foreground focal subject, and fine ink accents/highlights.\n"
        "4. Use 40 to 90 expressive SVG elements (<path> with smooth cubic/quadratic curves, <polygon>, <circle>, "
        "<ellipse>, <line>) with varied stroke widths (1px to 5px) and pure monochrome grayscale tones ONLY "
        "(#000000, #1a1a1a, #3a3a3a, #666666, #999999, #cccccc, #e8e8e5, #ffffff).\n"
        "5. Output ONLY raw valid <svg ...>...</svg> markup. No markdown fences, no commentary, no scripts."
    )
    raw = await _call_text(ai_cfg.api_key, text_model, svg_prompt, timeout_ms=45_000)
    svg = _sanitize_svg(raw, vw, vh)
    if not svg:
        raise RuntimeError("Gemini did not return valid SVG artwork.")
    return svg


def get_eink_art_cached(
    ai_cfg: Optional[Any],
    kind: str,
    *,
    prompt: str = "",
    aspect_ratio: str = "3:4",
) -> Dict[str, Any]:
    """Instant, non-blocking read of cached AI art or job status (makes ZERO API calls)."""
    if not is_ai_configured(ai_cfg):
        return {"data_uri": "", "status": "unconfigured", "unconfigured": True, "error": "Configure Gemini API key in Kindle & Settings → AI."}

    key = _eink_art_key(ai_cfg, kind, prompt, aspect_ratio)
    cached_uri, cached_cap = _read_cached_art(key)

    job = _ART_JOBS.get(key)
    if job is not None and not job.done():
        return {
            "data_uri": cached_uri,
            "caption": "Generating AI E-Ink Artwork…",
            "status": "generating",
            "error": None,
        }

    if cached_uri:
        return {"data_uri": cached_uri, "caption": cached_cap, "status": "ready", "error": None}

    if key in _ART_ERRORS:
        return {"data_uri": "", "caption": "", "status": "error", "error": _ART_ERRORS[key]}

    return {
        "data_uri": "",
        "caption": "",
        "status": "idle",
        "empty_hint": "On-demand AI Art — click Generate AI Art in the Inspector (or tap on Kindle).",
        "error": None,
    }


def trigger_eink_art_job(
    ai_cfg: Optional[Any],
    kind: str,
    *,
    prompt: str = "",
    weather_ctx: str = "",
    headline_ctx: str = "",
    aspect_ratio: str = "3:4",
    width: int = 758,
    height: int = 1024,
    dither: bool = True,
    tz_name: str = "America/New_York",
    page_id: str = "",
    widget_id: Optional[str] = None,
    on_done: Optional[Any] = None,
) -> Dict[str, Any]:
    """Start a non-blocking background Gemini image generation job (deduplicated by key)."""
    if not is_ai_configured(ai_cfg):
        return {"started": False, "status": "unconfigured", "error": "Configure Gemini API key in Kindle & Settings → AI."}

    key = _eink_art_key(ai_cfg, kind, prompt, aspect_ratio)
    existing = _ART_JOBS.get(key)
    if existing is not None and not existing.done():
        return {"started": True, "status": "generating", "already_running": True}

    _ART_ERRORS.pop(key, None)
    model_name = getattr(ai_cfg, "image_model", None) or DEFAULT_IMAGE_MODEL
    _ART_JOB_META[key] = {
        "page_id": page_id,
        "widget_id": widget_id,
        "model": model_name,
        "stage": f"Generating with {model_name}…",
        "started_at": time.monotonic(),
    }

    async def _runner() -> None:
        try:
            res = await generate_eink_art(
                ai_cfg,
                kind,
                prompt=prompt,
                weather_ctx=weather_ctx,
                headline_ctx=headline_ctx,
                aspect_ratio=aspect_ratio,
                width=width,
                height=height,
                dither=dither,
                tz_name=tz_name,
                force_refresh=True,
                stage_cb=lambda s: _ART_JOB_META.get(key, {}).update({"stage": s}),
            )
            if res.get("error"):
                _ART_ERRORS[key] = str(res["error"])
        except Exception as exc:
            _ART_ERRORS[key] = classify_ai_error(exc)
        finally:
            _ART_JOBS.pop(key, None)
            _ART_JOB_META.pop(key, None)
            if on_done is not None:
                try:
                    maybe = on_done()
                    if asyncio.iscoroutine(maybe):
                        await maybe
                except Exception:
                    pass

    _ART_JOBS[key] = asyncio.create_task(_runner())
    return {"started": True, "status": "generating", "already_running": False}


async def generate_eink_art(
    ai_cfg: Optional[Any],
    kind: str,
    *,
    prompt: str = "",
    weather_ctx: str = "",
    headline_ctx: str = "",
    aspect_ratio: str = "3:4",
    width: int = 758,
    height: int = 1024,
    dither: bool = True,
    tz_name: str = "America/New_York",
    force_refresh: bool = False,
    stage_cb: Optional[Any] = None,
) -> Dict[str, Any]:
    if not is_ai_configured(ai_cfg):
        return {"data_uri": "", "unconfigured": True, "error": "Configure Gemini API key in Kindle & Settings → AI."}

    today_str = datetime.now(ZoneInfo(tz_name or "America/New_York")).date().isoformat()
    key = _eink_art_key(ai_cfg, kind, prompt, aspect_ratio)
    img_path = _cache_dir() / f"{key}.png"
    svg_path = _cache_dir() / f"{key}.svg"
    meta_path = _cache_dir() / f"{key}_meta.json"

    if not force_refresh:
        cached_uri, cached_cap = _read_cached_art(key)
        if cached_uri:
            return {"data_uri": cached_uri, "caption": cached_cap, "error": None}

    if kind == "ai_weather_art":
        wx_desc = weather_ctx or "calm seasonal landscape"
        art_prompt = (
            f"Create a serene, minimalist black-and-white Japanese woodblock / pen-and-ink landscape illustration "
            f"capturing today's weather: {wx_desc}. Clean white paper background, bold crisp ink lines, subtle stippling, "
            "generous quiet areas suitable as a dashboard wallpaper. No text or words."
        )
        svg_subject = f"Serene atmospheric monochrome landscape capturing today's weather: {wx_desc}."
        caption = f"AI Weather Art · {wx_desc[:60]}"
    elif kind == "ai_comic":
        inspo = headline_ctx or weather_ctx or f"everyday life on {today_str}"
        art_prompt = (
            "Draw a witty single-panel black-and-white New Yorker style editorial pen-and-ink sketch "
            f"inspired by: {inspo}. Clean white background, bold crisp linework, high contrast for e-ink display, no color."
        )
        svg_subject = f"Witty single-panel editorial cartoon inspired by: {inspo}."
        caption = "AI Daily Editorial Sketch"
    else:
        user_p = prompt.strip() or "minimalist mountain horizon at dawn, Japanese sumi-e ink illustration"
        art_prompt = (
            f"{user_p}. Render in crisp high-contrast black-and-white monochrome ink illustration style "
            "optimized for an e-ink display. No color."
        )
        svg_subject = user_p
        caption = user_p[:64]

    async def _save_and_return_svg(svg_str: str, cap: str) -> Dict[str, Any]:
        svg_bytes = svg_str.encode("utf-8")
        tmp = svg_path.with_suffix(".svg.tmp")
        tmp.write_bytes(svg_bytes)
        os.chmod(tmp, 0o644)
        os.replace(tmp, svg_path)
        if img_path.exists():
            try:
                img_path.unlink()
            except Exception:
                pass
        meta_path.write_text(json.dumps({"caption": cap}), encoding="utf-8")
        b64 = base64.b64encode(svg_bytes).decode("ascii")
        return {"data_uri": f"data:image/svg+xml;base64,{b64}", "caption": cap, "error": None}

    selected_img_model = (getattr(ai_cfg, "image_model", None) or DEFAULT_IMAGE_MODEL).strip()
    try:
        if selected_img_model == "svg-free-tier":
            svg_str = await _generate_svg_eink_art(ai_cfg, kind, svg_subject, aspect_ratio, stage_cb=stage_cb)
            return await _save_and_return_svg(svg_str, caption)

        if stage_cb:
            stage_cb(f"Generating with {selected_img_model}…")
        try:
            raw_bytes = await _call_image(
                ai_cfg.api_key,
                selected_img_model,
                art_prompt,
                aspect_ratio=aspect_ratio,
            )
        except Exception as img_exc:
            low_img = str(img_exc or "").lower()
            is_free_tier_zero = "limit: 0" in low_img or (
                "free tier" in low_img and ("429" in low_img or "rate limit" in low_img or "too_many_requests" in low_img)
            )
            if not is_free_tier_zero:
                raise
            # Automatically fall back to Free-Tier Vector SVG E-Ink Art using the configured text model
            if stage_cb:
                stage_cb("Free Tier image quota is 0 — drawing vector E-Ink art…")
            svg_str = await _generate_svg_eink_art(ai_cfg, kind, svg_subject, aspect_ratio, stage_cb=stage_cb)
            return await _save_and_return_svg(svg_str, caption)

        if stage_cb:
            stage_cb("Converting & dithering for E-Ink…")
        with Image.open(io.BytesIO(raw_bytes)) as im:
            im = ImageOps.exif_transpose(im).convert("L")
            im.thumbnail((width, height), Image.Resampling.LANCZOS)
            im = ImageEnhance.Contrast(im).enhance(1.18)
            if dither:
                im = im.convert("1", dither=Image.Dither.FLOYDSTEINBERG).convert("L")
            buf = io.BytesIO()
            im.save(buf, format="PNG", compress_level=3, optimize=True)
            png_bytes = buf.getvalue()
        tmp = img_path.with_suffix(".png.tmp")
        tmp.write_bytes(png_bytes)
        os.chmod(tmp, 0o644)
        os.replace(tmp, img_path)
        if svg_path.exists():
            try:
                svg_path.unlink()
            except Exception:
                pass
        meta_path.write_text(json.dumps({"caption": caption}), encoding="utf-8")
        b64 = base64.b64encode(png_bytes).decode("ascii")
        return {"data_uri": f"data:image/png;base64,{b64}", "caption": caption, "error": None}
    except Exception as exc:
        err = classify_ai_error(exc)
        cached_uri, _ = _read_cached_art(key)
        if cached_uri:
            return {"data_uri": cached_uri, "caption": f"(Cached) {err}", "error": None}
        return {"data_uri": "", "caption": "", "error": err}


async def summarize_news_article(
    ai_cfg: Optional[Any],
    title: str,
    url: str = "",
    fallback_summary: str = "",
) -> Dict[str, Any]:
    if not is_ai_configured(ai_cfg):
        return {"bullets": [], "error": "Configure Gemini API key in Kindle & Settings → AI."}

    key = _cache_key("tldr", {"t": title.strip(), "u": url.strip(), "m": ai_cfg.text_model})
    cached, is_fresh = _load_json_cache(key, ttl_sec=86400.0)
    if cached and is_fresh:
        return cached

    article_text = fallback_summary or ""
    if url.strip().startswith(("http://", "https://")):
        try:
            async with httpx.AsyncClient(timeout=8.0, follow_redirects=True) as client:
                r = await client.get(url.strip(), headers={"User-Agent": "KindleDashboard/1.0"})
                if r.status_code == 200 and "html" in r.headers.get("content-type", "").lower():
                    cleaned = re.sub(r"(?is)<(script|style|noscript|nav|header|footer)[^>]*>.*?</\1>", " ", r.text)
                    cleaned = re.sub(r"(?s)<[^>]+>", " ", cleaned)
                    cleaned = re.sub(r"\s+", " ", cleaned).strip()
                    if len(cleaned) > 200:
                        article_text = cleaned[:4500]
        except Exception:
            pass

    try:
        prompt = (
            "Summarize this news article into exactly 3 concise, factual bullet points for an e-ink reader "
            "(each bullet under 22 words, no emojis). Return valid JSON ONLY: "
            '{"bullets": ["...", "...", "..."]}\n\n'
            f"Headline: {title}\n\nArticle excerpt:\n{article_text[:4000]}"
        )
        raw = await _call_text(ai_cfg.api_key, ai_cfg.text_model, prompt)
        obj = _extract_json_obj(raw)
        bullets = [str(b).strip() for b in (obj.get("bullets") or []) if str(b).strip()][:3]
        if not bullets:
            bullets = [ln.lstrip("-•* ").strip() for ln in raw.splitlines() if ln.strip()][:3]
        res = {"bullets": bullets, "error": None}
        _save_json_cache(key, res)
        return res
    except Exception as exc:
        err = classify_ai_error(exc)
        return {"bullets": [], "error": err}


async def summarize_stock_brief(
    ai_cfg: Optional[Any],
    *,
    symbol: str,
    name: str,
    price: float,
    pct: float,
    delta: float = 0.0,
    prev_close: Any = None,
    day_low: Any = None,
    day_high: Any = None,
    low_52w: Any = None,
    high_52w: Any = None,
    volume: Any = None,
    news: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    if not is_ai_configured(ai_cfg):
        return {"bullets": [], "error": ""}

    key = _cache_key(
        "stock_day_move_v2",
        {"s": symbol.strip().upper(), "m": ai_cfg.text_model, "d": date.today().isoformat()},
    )
    cached, is_fresh = _load_json_cache(key, ttl_sec=900.0)
    if cached and is_fresh:
        return cached

    news_lines = []
    for item in (news or [])[:6]:
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        meta_parts = [p for p in (item.get("publisher"), item.get("age")) if p]
        meta_str = f" ({', '.join(meta_parts)})" if meta_parts else ""
        news_lines.append(f"- {title}{meta_str}")
    news_block = "\n".join(news_lines) if news_lines else "(No recent ticker-specific headlines returned.)"
    direction = "up" if pct > 0.05 else ("down" if pct < -0.05 else "roughly flat")

    try:
        prompt = (
            "Write exactly 2 concise, factual bullets explaining today's price change for an e-ink stock modal "
            "(each bullet under 22 words, no emojis, no financial advice, do not invent news not in the headlines). "
            'Return valid JSON ONLY: {"bullets": ["...", "..."]}\n\n'
            f"Ticker: {symbol} ({name})\n"
            f"Today's Move: {direction}, ${price:,.2f} ({delta:+,.2f} / {pct:+.2f}% vs prev close {prev_close})\n"
            f"Day Range: {day_low} - {day_high} | 52-Week Range: {low_52w} - {high_52w} | Volume: {volume}\n"
            f"Recent Headlines:\n{news_block}\n\n"
            "Bullet 1: Explain why the stock/asset is moving today based on the most relevant recent headline(s); "
            "if none directly explain today's move, clearly note no major ticker-specific catalyst is in today's headlines "
            "and summarize the intraday move.\n"
            "Bullet 2: Give brief intraday or market/sector context (such as where it sits in today's range or related headline context)."
        )
        raw = await _call_text(ai_cfg.api_key, ai_cfg.text_model, prompt)
        obj = _extract_json_obj(raw)
        bullets = [str(b).strip() for b in (obj.get("bullets") or []) if str(b).strip()][:3]
        if not bullets:
            bullets = [ln.lstrip("-•* ").strip() for ln in raw.splitlines() if ln.strip()][:2]
        res = {"bullets": bullets, "error": None}
        _save_json_cache(key, res)
        return res
    except Exception as exc:
        return {"bullets": [], "error": classify_ai_error(exc)}


def _extract_json_obj(raw: str) -> Dict[str, Any]:
    txt = (raw or "").strip()
    if txt.startswith("```"):
        txt = re.sub(r"^```(?:json)?\s*", "", txt)
        txt = re.sub(r"\s*```$", "", txt)
    try:
        val = json.loads(txt)
        if isinstance(val, dict):
            return val
    except Exception:
        pass
    m = re.search(r"\{.*\}", txt, flags=re.S)
    if m:
        try:
            val = json.loads(m.group(0))
            if isinstance(val, dict):
                return val
        except Exception:
            pass
    return {}
