"""Backend JSON ViewModel builder for the native Android Jetpack Compose kiosk renderer.

Reuses Clere's existing config store, policy resolver, 19 async data fetchers,
and background resolver so the backend remains the single source of truth for
all secrets, API keys, Home Assistant / Philips Hue credentials, and layout geometry.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import datetime
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from .html_builder import (
    _fetch_page_background,
    _fetch_widget_data,
    build_dashboard_html,
    widget_rect_pct,
)
from .schemas import DashboardConfig, PageConfig, WidgetConfig
from .tablet_hub import resolve_effective_page_ids

# Settings keys that may contain credentials/secrets and must never be sent to tablets.
_SECRET_SETTING_KEYS = frozenset(
    {
        "token",
        "access_token",
        "api_key",
        "password",
        "secret",
        "auth_header",
        "ical_url",
        "ical_urls",
        "ha_token",
        "app_key",
        "client_key",
    }
)


def _sanitize_widget_settings(settings: Dict[str, Any]) -> Dict[str, Any]:
    """Return a tablet-safe subset of widget settings with secrets stripped."""
    clean: Dict[str, Any] = {}
    for k, v in (settings or {}).items():
        if k.startswith("_") or k.lower() in _SECRET_SETTING_KEYS:
            continue
        clean[k] = v
    return clean


def _extract_widget_style(w: WidgetConfig) -> Dict[str, Any]:
    """Normalize visual styling metadata from WidgetConfig + widget.settings."""
    s = w.settings or {}
    eff_backdrop = "transparent" if w.transparent_bg else (w.backdrop or s.get("card_style") or "glass")
    return {
        "card_style": str(eff_backdrop),
        "accent_color": str(w.accent_color or s.get("accent_color") or ""),
        "text_color": str(w.text_color or s.get("text_color") or ""),
        "card_tint": str(w.card_tint or s.get("card_tint") or "neutral"),
        "tint_opacity": float(w.tint_opacity if w.tint_opacity is not None else (s.get("tint_opacity") or 0.42)),
        "font_scale": float(w.font_scale if w.font_scale is not None else (s.get("font_scale") or 1.0)),
        "hide_header": bool(s.get("hide_header", False)),
        "borderless": bool((not w.show_border) or s.get("borderless", False)),
    }


async def _resolve_page_bundle(
    config: DashboardConfig,
    page: PageConfig,
    *,
    page_index: int,
    tz_name: str,
    width: int,
    height: int,
    device_id: Optional[str],
    offline_mock: bool,
    bypass_cache: bool,
    now_dt: datetime,
) -> Dict[str, Any]:
    bg_task = _fetch_page_background(
        page.background,
        width=width,
        height=height,
        offline_mock=offline_mock,
        bypass_cache=bypass_cache,
        config=config,
        color=True,
        page_id=page.id,
        page_index=page_index,
        now_dt=now_dt,
    )

    async def _fetch_one(w: WidgetConfig) -> Dict[str, Any]:
        # Inject tablet color & telemetry context flags without mutating persisted config
        w_copy = w.model_copy(deep=True)
        w_copy.settings["_tablet_mode"] = True
        w_copy.settings["_device_id"] = device_id
        w_copy.settings["_color"] = True
        if w_copy.type in ("photo", "ha_camera"):
            w_copy.settings["dither"] = False
        try:
            data = await _fetch_widget_data(
                w_copy,
                tz_name=tz_name,
                offline_mock=offline_mock,
                bypass_cache=bypass_cache,
                global_location=config.location,
                global_ha=config.home_assistant,
                kindle_ip=config.display.kindle_ip,
                config=config,
            )
        except Exception as exc:
            data = {"error": str(exc)}
        x_pct, y_pct, w_pct, h_pct = widget_rect_pct(w)
        return {
            "id": w.id,
            "type": w.type,
            "title": w.title or "",
            "z_index": int(getattr(w, "z_index", 0) or 0),
            "rect_pct": {
                "x": round(float(x_pct), 4),
                "y": round(float(y_pct), 4),
                "w": round(float(w_pct), 4),
                "h": round(float(h_pct), 4),
            },
            "style": _extract_widget_style(w),
            "settings": _sanitize_widget_settings(w.settings),
            "data": data if isinstance(data, dict) else {},
        }

    bg_data, widgets_out = await asyncio.gather(
        bg_task,
        asyncio.gather(*[_fetch_one(w) for w in page.widgets]),
    )

    bg_out: Dict[str, Any] = {
        "kind": page.background.kind,
        "opacity": float(page.background.opacity),
        "brightness": float(page.background.brightness),
        "blur_px": int(page.background.blur_px),
        "fit": page.background.fit,
        "caption": str((bg_data or {}).get("caption") or "") if page.background.show_caption else "",
        "video_id": str((bg_data or {}).get("video_id") or ""),
        "video_path": f"/api/kiosk/video/{bg_data['video_id']}" if (bg_data or {}).get("video_id") else "",
        "poster_path": f"/api/kiosk/video/{bg_data['video_id']}/poster" if (bg_data or {}).get("video_id") else "",
        "image_data_uri": str((bg_data or {}).get("data_uri") or "") if page.background.kind != "video" else "",
    }

    return {
        "id": page.id,
        "name": page.name,
        "theme": page.theme or "",
        "schedule": page.schedule.model_dump(mode="json"),
        "status_bar": page.status_bar.model_dump(mode="json"),
        "background": bg_out,
        "widgets": list(widgets_out),
    }


async def build_native_kiosk_bundle(
    config: DashboardConfig,
    *,
    device_id: Optional[str] = None,
    offline_mock: bool = False,
    bypass_cache: bool = False,
    viewport_width: Optional[int] = None,
    viewport_height: Optional[int] = None,
) -> Dict[str, Any]:
    """Build the complete typed JSON bundle for the native Android Compose kiosk."""
    tz_name = config.schedule.timezone or "America/New_York"
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz_name = "America/New_York"
        tz = ZoneInfo(tz_name)
    now_dt = datetime.now(tz)
    hr = now_dt.hour

    dev = next((d for d in config.devices if d.id == device_id), None) if device_id else None
    all_enabled = [p for p in config.tablet_pages if p.enabled] or config.tablet_pages
    eff_page_ids = resolve_effective_page_ids(dev, config)[0] if dev is not None else []
    if dev is not None and eff_page_ids:
        by_id = {p.id: p for p in all_enabled}
        enabled = [by_id[pid] for pid in eff_page_ids if pid in by_id] or all_enabled
    else:
        enabled = all_enabled

    active_id = enabled[0].id if enabled else ""
    for p in enabled:
        s, e = p.schedule.start_hour, p.schedule.end_hour
        if (s < e and s <= hr < e) or (s > e and (hr >= s or hr < e)) or (s == 0 and e == 24):
            active_id = p.id
            break

    td = config.tablet_display.model_dump(mode="json")
    if dev is not None:
        is_port = dev.orientation == "portrait"
        eff_w = min(dev.width, dev.height) if is_port else max(dev.width, dev.height)
        eff_h = max(dev.width, dev.height) if is_port else min(dev.width, dev.height)
        td["width"] = eff_w
        td["height"] = eff_h
        td["orientation"] = dev.orientation
        td["scale_factor"] = float(dev.scale_factor or 1.0)
        if dev.theme and dev.theme != "auto":
            td["theme"] = dev.theme
        if dev.padding_px is not None:
            td["padding_px"] = dev.padding_px
        if dev.gap_px is not None:
            td["gap_px"] = dev.gap_px
        if dev.idle_return_seconds is not None:
            td["idle_return_seconds"] = dev.idle_return_seconds
        td["device_id"] = dev.id
        td["device_name"] = dev.name

    req_w = int(viewport_width or td.get("width") or 2000)
    req_h = int(viewport_height or td.get("height") or 1200)

    pages_resolved = await asyncio.gather(
        *[
            _resolve_page_bundle(
                config,
                p,
                page_index=idx,
                tz_name=tz_name,
                width=req_w,
                height=req_h,
                device_id=device_id,
                offline_mock=offline_mock,
                bypass_cache=bypass_cache,
                now_dt=now_dt,
            )
            for idx, p in enumerate(enabled)
        ]
    )

    config_ver = hashlib.sha1(
        json.dumps(
            {
                "display": td,
                "pages": [p.model_dump(mode="json") for p in enabled],
                "tz": tz_name,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()[:16]

    return {
        "schema_version": 2,
        "config_ver": config_ver,
        "generated_at": now_dt.isoformat(),
        "timezone": tz_name,
        "active_page_id": active_id,
        "location": {
            "name": config.location.location_name,
            "units": config.location.units,
        },
        "display": td,
        "pages": list(pages_resolved),
    }


async def build_single_widget_fallback_html(
    config: DashboardConfig,
    page: PageConfig,
    widget_id: str,
    *,
    device_id: Optional[str] = None,
    offline_mock: bool = False,
    bypass_cache: bool = False,
    viewport_width: int = 800,
    viewport_height: int = 600,
    dpr: float = 1.0,
) -> Optional[str]:
    """Render a single widget as a full-bleed HTML document for WebWidgetSlot fallback (e.g. kiosk_games)."""
    target = next((w for w in page.widgets if w.id == widget_id), None)
    if target is None:
        return None
    solo_widget = target.model_copy(deep=True)
    solo_widget.x = 0
    solo_widget.y = 0
    solo_widget.w = 12
    solo_widget.h = 16
    solo_widget.x_pct = 0.0
    solo_widget.y_pct = 0.0
    solo_widget.w_pct = 100.0
    solo_widget.h_pct = 100.0

    solo_page = page.model_copy(deep=True)
    solo_page.widgets = [solo_widget]
    solo_page.status_bar.enabled = False
    solo_page.background.kind = "none"

    solo_cfg = config.model_copy(deep=True)
    solo_cfg.tablet_display.padding_px = 0
    solo_cfg.tablet_display.gap_px = 0

    return await build_dashboard_html(
        solo_cfg,
        solo_page,
        mode="tablet",
        offline_mock=offline_mock,
        bypass_cache=bypass_cache,
        viewport_width=viewport_width,
        viewport_height=viewport_height,
        dpr=dpr,
        device_id=device_id,
    )
