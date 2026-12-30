from __future__ import annotations

import asyncio
import base64
import calendar as pycal
import html
import json
import math
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from .clock_faces import render_clock_face, render_date_widget
from .media_store import VideoStore, image_bytes_to_eink_data_uri
from .fetchers.calendar import fetch_calendar
from .fetchers.countdown import compute_countdowns
from .fetchers.extras import (
    clear_webrtc_cache,
    compute_habits,
    compute_mini_calendar,
    fetch_ha_camera,
    fetch_home_assistant,
    fetch_on_this_day,
    fetch_sports,
    fetch_tablet_kiosk_telemetry,
    generate_qrcode_svg,
)
from .fetchers.feeds import fetch_feeds
from .fetchers.gemini_ai import (
    generate_custom_prompt,
    generate_daily_briefing,
    generate_eink_art,
    generate_literary_clock,
    generate_quote_challenge,
    get_eink_art_cached,
    is_ai_configured,
)
from .fetchers.hourly_weather import fetch_hourly_weather
from .fetchers.hue import fetch_philips_hue
from .fetchers.local_events import fetch_local_events
from .fetchers.photo import fetch_photo
from .fetchers.quotes import fetch_quote, get_quote
from .fetchers.stocks import fetch_stocks
from .fetchers.sun_moon_aqi import compute_moon_phase, fetch_sun_moon_aqi
from .fetchers.todos import fetch_todos
from .fetchers.uptime import fetch_uptime
from .fetchers.weather import fetch_weather, get_weather_svg
from .fetchers.workday import compute_workday_progress
from .fetchers.world_clock import compute_world_clocks
from .kindle_control import get_cached_kindle_status, wifi_signal_to_bars
from .tablet_hub import tablet_hub
from .schemas import DashboardConfig, PageBackground, PageConfig, WidgetConfig


def _esc(val: Any) -> str:
    return html.escape(str(val or ""), quote=True)


_DATA_CACHE: Dict[str, tuple[float, Dict[str, Any]]] = {}
_CACHE_TTL_SECONDS = 300.0


def widget_rect_pct(widget: WidgetConfig) -> tuple[float, float, float, float]:
    """Return normalized (x_pct, y_pct, w_pct, h_pct), seamlessly migrating legacy 12x16 grid coords."""
    xp = widget.x_pct if widget.x_pct is not None else (widget.x / 12.0) * 100.0
    yp = widget.y_pct if widget.y_pct is not None else (widget.y / 16.0) * 100.0
    wp = widget.w_pct if widget.w_pct is not None else (widget.w / 12.0) * 100.0
    hp = widget.h_pct if widget.h_pct is not None else (widget.h / 16.0) * 100.0
    wp = max(4.0, min(100.0, wp))
    hp = max(3.0, min(100.0, hp))
    xp = max(0.0, min(100.0 - wp, xp))
    yp = max(0.0, min(100.0 - hp, yp))
    return xp, yp, wp, hp


def invalidate_widget_cache(widget_types: Optional[set[str]] = None) -> None:
    """Drop cached fetcher entries for specific widget types, or all entries when widget_types is None."""
    if widget_types is None:
        clear_webrtc_cache()
        _DATA_CACHE.clear()
        return
    if "ha_camera" in widget_types:
        clear_webrtc_cache()
    for k in list(_DATA_CACHE.keys()):
        try:
            t = json.loads(k).get("t")
        except Exception:
            t = None
        if t in widget_types:
            _DATA_CACHE.pop(k, None)


def is_ticker_live(symbol: str, now_dt: Optional[datetime] = None) -> bool:
    """Return True if the ticker is actively trading (24/7 for crypto, 09:30-16:05 ET Mon-Fri for US equities)."""
    sym = (symbol or "").strip().upper()
    if not sym:
        return False
    if any(sym.endswith(sfx) for sfx in ("-USD", "-EUR", "-GBP", "-USDT", "-BTC")) or sym in ("BTC", "ETH", "SOL", "DOGE", "XRP"):
        return True
    now_et = (now_dt or datetime.now(timezone.utc)).astimezone(ZoneInfo("America/New_York"))
    if now_et.weekday() >= 5:
        return False
    mins = now_et.hour * 60 + now_et.minute
    return (9 * 60 + 30) <= mins <= (16 * 60 + 5)


def page_has_live_market(page: PageConfig, now_dt: Optional[datetime] = None) -> bool:
    for w in page.widgets:
        if w.type != "stocks":
            continue
        raw_syms = w.settings.get("symbols") or w.settings.get("symbol") or ""
        if isinstance(raw_syms, list):
            symbols = [str(s).strip() for s in raw_syms if str(s).strip()]
        else:
            symbols = [s.strip() for s in str(raw_syms).replace("\n", ",").split(",") if s.strip()]
        if any(is_ticker_live(sym, now_dt) for sym in symbols):
            return True
    return False


def resolve_ha_layout(widget: WidgetConfig, entity_count: int, card_w: int) -> str:
    mode = str(widget.settings.get("layout", "auto") or "auto").lower()
    if mode in ("hero", "tiles", "list"):
        return mode
    if entity_count == 1:
        return "hero"
    if 2 <= entity_count <= 6 and card_w >= 210:
        return "tiles"
    return "list"


_KIOSK_COLOR_PRESETS: Dict[str, str] = {
    "sky": "#38bdf8",
    "indigo": "#818cf8",
    "violet": "#a78bfa",
    "rose": "#fb7185",
    "coral": "#fb923c",
    "amber": "#fbbf24",
    "emerald": "#34d399",
    "teal": "#2dd4bf",
    "cyan": "#22d3ee",
    "slate": "#cbd5e1",
    "terracotta": "#d95d39",
    "mustard": "#dda137",
    "olive": "#606c38",
    "peacock": "#2a6f72",
    "braun": "#ea580c",
}


def _resolve_kiosk_hex(val: Any) -> str:
    s = str(val or "").strip().lower()
    if not s:
        return ""
    if s in _KIOSK_COLOR_PRESETS:
        return _KIOSK_COLOR_PRESETS[s]
    if re.fullmatch(r"#[0-9a-f]{6}", s):
        return s
    if re.fullmatch(r"#[0-9a-f]{3}", s):
        return "#" + "".join(c * 2 for c in s[1:])
    return ""


def _hex_to_rgb_csv(hex_color: str) -> str:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return "56, 189, 248"
    return f"{int(h[0:2], 16)}, {int(h[2:4], 16)}, {int(h[4:6], 16)}"


def _hex_to_rgb_tuple(hex_color: str) -> tuple[int, int, int]:
    h = hex_color.lstrip("#")
    if len(h) != 6:
        return (56, 189, 248)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


_BG_THUMB_CACHE: Dict[str, Any] = {}


def _get_bg_thumb(data_uri: str) -> Any:
    """Decode a data URI background once into a tiny 24x16 RGB Pillow thumbnail for fast per-card luminance sampling."""
    if not data_uri or not data_uri.startswith("data:image/"):
        return None
    key = str(hash(data_uri))
    if key in _BG_THUMB_CACHE:
        return _BG_THUMB_CACHE[key]
    try:
        import base64
        import io
        from PIL import Image

        _, b64 = data_uri.split(",", 1)
        raw = base64.b64decode(b64)
        img = Image.open(io.BytesIO(raw)).convert("RGB").resize((24, 16), Image.Resampling.BILINEAR)
        if len(_BG_THUMB_CACHE) > 24:
            _BG_THUMB_CACHE.clear()
        _BG_THUMB_CACHE[key] = img
        return img
    except Exception:
        return None


def _srgb_rel_luminance(r: float, g: float, b: float) -> float:
    def _lin(c: float) -> float:
        c = max(0.0, min(1.0, c / 255.0))
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def _compute_card_auto_contrast(
    *,
    bg_thumb: Any,
    xp: float,
    yp: float,
    wp: float,
    hp: float,
    is_dark: bool,
    is_mcm: bool,
    eff_backdrop: str,
    acc_hex: str,
    tint_mode: str,
    tint_a: float,
) -> tuple[str, str]:
    """Return (auto_contrast_css_class, effective_surface_rgb_csv) for per-card WCAG AA readability."""
    # 1. Sample underlying background RGB in this card's region
    if bg_thumb is not None:
        tw, th = bg_thumb.size
        x0 = max(0, min(tw - 1, int(xp / 100.0 * tw)))
        y0 = max(0, min(th - 1, int(yp / 100.0 * th)))
        x1 = max(x0 + 1, min(tw, int((xp + wp) / 100.0 * tw)))
        y1 = max(y0 + 1, min(th, int((yp + hp) / 100.0 * th)))
        crop = bg_thumb.crop((x0, y0, x1, y1))
        px = list(crop.getdata())
        n = max(1, len(px))
        bg_r = sum(c[0] for c in px) / n
        bg_g = sum(c[1] for c in px) / n
        bg_b = sum(c[2] for c in px) / n
    elif is_mcm:
        bg_r, bg_g, bg_b = (28.0, 25.0, 23.0) if is_dark else (244.0, 239.0, 230.0)
    else:
        bg_r, bg_g, bg_b = (15.0, 23.0, 42.0) if is_dark else (226.0, 232.0, 240.0)

    # 2. Alpha-composite the card surface over the sampled background
    eff_r, eff_g, eff_b = bg_r, bg_g, bg_b
    if eff_backdrop in ("glass", "solid"):
        if eff_backdrop == "solid":
            sr, sg, sb = ((22, 19, 17) if is_mcm else (9, 13, 24)) if is_dark else ((238, 230, 216) if is_mcm else (255, 255, 255))
            sa = 0.94
        else:
            sr, sg, sb = ((18, 15, 13) if is_mcm else (8, 13, 26)) if is_dark else ((242, 235, 222) if is_mcm else (250, 252, 255))
            sa = 0.72 if is_dark else 0.50
        eff_r = sr * sa + bg_r * (1.0 - sa)
        eff_g = sg * sa + bg_g * (1.0 - sa)
        eff_b = sb * sa + bg_b * (1.0 - sa)
        if acc_hex and tint_mode in ("tinted", "gradient"):
            ar, ag, ab = _hex_to_rgb_tuple(acc_hex)
            ta = max(0.05, min(1.0, tint_a)) * (0.85 if tint_mode == "tinted" else 0.65)
            eff_r = ar * ta + eff_r * (1.0 - ta)
            eff_g = ag * ta + eff_g * (1.0 - ta)
            eff_b = ab * ta + eff_b * (1.0 - ta)

    lum = _srgb_rel_luminance(eff_r, eff_g, eff_b)
    rgb_csv = f"{int(round(eff_r))}, {int(round(eff_g))}, {int(round(eff_b))}"
    # Flip text only when effective surface strongly opposes the active theme
    if is_dark and lum > 0.42:
        return " card-auto-dark", rgb_csv
    if (not is_dark) and lum < 0.24:
        return " card-auto-light", rgb_csv
    return "", rgb_csv


def _kiosk_launcher_svg(name: str) -> str:
    n = (name or "home").strip().lower()
    icons = {
        "clere": '<svg viewBox="0 0 32 32" fill="none"><path d="M26 10.5V9.5A4.5 4.5 0 0 0 21.5 5H10.5A4.5 4.5 0 0 0 6 9.5V22.5A4.5 4.5 0 0 0 10.5 27H21.5A4.5 4.5 0 0 0 26 22.5V21.5" stroke="currentColor" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"/><rect x="13.5" y="14.25" width="14" height="3.5" rx="1.75" fill="currentColor"/></svg>',
        "ha": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V20a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V9.5"/><path d="M12 21v-7"/><path d="M12 17l-3.5-3.5"/><path d="M12 16l3.5-3.5"/><circle cx="12" cy="11.5" r="1.4" fill="currentColor"/><circle cx="8" cy="13" r="1.2" fill="currentColor"/><circle cx="16" cy="12" r="1.2" fill="currentColor"/></svg>',
        "home": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 10.5 12 3l9 7.5"/><path d="M5 9.5V20a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V9.5"/><path d="M9 21v-6h6v6"/></svg>',
        "sofa": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 10V7a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v3"/><path d="M12 5v9"/><path d="M2 12a2 2 0 0 1 2-2h1a1 1 0 0 1 1 1v3h12v-3a1 1 0 0 1 1-1h1a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-4z"/><path d="M5 18v2M19 18v2"/></svg>',
        "bed": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 7v11M2 13h20v5M2 11h7a2 2 0 0 1 2 2M11 13V9a2 2 0 0 1 2-2h7a2 2 0 0 1 2 2v4"/></svg>',
        "light": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18h6M10 22h4"/><path d="M12 2a7 7 0 0 0-4 12.7V17h8v-2.3A7 7 0 0 0 12 2z"/></svg>',
        "thermostat": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 14.76V3.5a2 2 0 0 0-4 0v11.26a4.5 4.5 0 1 0 4 0z"/></svg>',
        "checklist": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 6h11M9 12h11M9 18h11"/><path d="m3 6 1.5 1.5L7 5M3 12l1.5 1.5L7 11M3 18l1.5 1.5L7 17"/></svg>',
        "grid": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg>',
        "tv": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="4" width="20" height="14" rx="2"/><path d="M8 21h8M12 18v3"/></svg>',
        "music": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18V5l12-2v13"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="16" r="3"/></svg>',
        "lock": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>',
        "camera": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/></svg>',
        "wrench": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14.7 6.3a1 1 0 0 0 0 1.4l1.6 1.6a1 1 0 0 0 1.4 0l3.77-3.77a6 6 0 0 1-7.94 7.94l-6.91 6.91a2.12 2.12 0 0 1-3-3l6.91-6.91a6 6 0 0 1 7.94-7.94l-3.76 3.76z"/></svg>',
        "link": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>',
    }
    return icons.get(n, icons["home"])


def _ha_domain_svg(domain: str) -> str:
    d = (domain or "").lower()
    if d == "light":
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 18h6"/><path d="M10 22h4"/><path d="M12 2a7 7 0 0 0-4 12.7c.6.5 1 1.3 1 2.3h6c0-1 .4-1.8 1-2.3A7 7 0 0 0 12 2z"/></svg>'
    if d in ("switch", "input_boolean"):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M18.36 6.64a9 9 0 1 1-12.73 0"/><line x1="12" y1="2" x2="12" y2="12"/></svg>'
    if d in ("scene", "script"):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>'
    if d == "climate":
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 14.76V3.5a2.5 2.5 0 0 0-5 0v11.26a4.5 4.5 0 1 0 5 0z"/></svg>'
    if d == "lock":
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>'
    if d == "media_player":
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="5 3 19 12 5 21 5 3"/></svg>'
    if d == "fan":
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="2.5"/><path d="M12 9.5V3a4 4 0 0 1 4 4"/><path d="M14.5 12H21a4 4 0 0 1-4 4"/><path d="M12 14.5V21a4 4 0 0 1-4-4"/><path d="M9.5 12H3a4 4 0 0 1 4-4"/></svg>'
    return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>'


def _smart_home_svg(
    kind_or_domain: str,
    *,
    archetype: str = "",
    icon: str = "",
    device_class: str = "",
) -> str:
    """Resolve rich inline SVG icon from Philips Hue archetype or Home Assistant MDI icon / device_class."""
    arch = (archetype or "").strip().lower()
    ico = (icon or "").strip().lower()
    if ico.startswith("mdi:"):
        ico = ico[4:]
    dcls = (device_class or "").strip().lower()
    key = arch or ico or dcls

    # Room / Zone / Space archetypes & MDI icons
    if key in ("bedroom", "bed", "bed-king", "bed-queen", "bed-double", "bed-empty", "nursery"):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 18v-7a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v7"/><path d="M2 14h20"/><path d="M6 9V6a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v3"/></svg>'
    if key in ("living_room", "lounge", "sofa", "sofa-outline", "sofa-single", "couch", "chair-rolling"):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 10V7a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v3"/><path d="M12 5v9"/><path d="M2 12a2 2 0 0 1 2-2h1a1 1 0 0 1 1 1v3h12v-3a1 1 0 0 1 1-1h1a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-4z"/><path d="M5 18v2M19 18v2"/></svg>'
    if key in ("dining", "dining_room", "kitchen", "silverware", "silverware-fork-knife", "silverware-variant", "stove"):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 2v7c0 1.1.9 2 2 2h4a2 2 0 0 0 2-2V2"/><path d="M7 2v20"/><path d="M21 15V2v0a5 5 0 0 0-5 5v6c0 1.1.9 2 2 2h3Zm0 0v7"/></svg>'
    if key in ("office", "computer", "study", "reading", "desk", "monitor", "laptop", "desktop-classic"):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8"/><path d="M12 16v4"/></svg>'
    if key in ("tv", "recreation", "entertainment", "media_room", "television", "television-classic", "movie", "speaker"):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="5" width="20" height="13" rx="2"/><path d="M8 21h8"/><path d="M12 18v3"/></svg>'
    if key in ("gym", "dojo", "dumbbell", "weight-lifter", "yoga", "meditation"):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6.5 6.5v11"/><path d="M17.5 6.5v11"/><path d="M3 9v6"/><path d="M21 9v6"/><path d="M6.5 12h11"/></svg>'
    if key in ("attic", "upstairs", "loft", "stairs", "stairs-up", "home-roof"):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 10.5L12 3l9 7.5"/><path d="M5 10v10h14V10"/><path d="M9 20v-4h3v-3h3"/></svg>'
    if key in ("downstairs", "basement", "stairs-down"):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 6h5v4h5v4h6"/><path d="M4 18h16"/></svg>'
    if key in ("bathroom", "toilet", "shower", "shower-head", "bathtub"):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 12h16v3a4 4 0 0 1-4 4H8a4 4 0 0 1-4-4v-3Z"/><path d="M6 12V6a2 2 0 0 1 2-2h1"/><path d="M7 19v2M17 19v2"/></svg>'
    if key in ("garage", "carport", "driveway", "garage-variant", "garage-open"):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 10l9-6 9 6v10H3V10z"/><path d="M7 20v-7h10v7"/><path d="M7 16h10"/></svg>'
    if key in ("terrace", "garden", "porch", "balcony", "front_door", "barbecue", "pool", "patio", "flower", "tree", "pine-tree"):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 22v-7"/><path d="M12 15a5 5 0 0 0 5-5c0-3-2.5-6-5-8-2.5 2-5 5-5 8a5 5 0 0 0 5 5z"/></svg>'
    if key in ("hallway", "staircase", "entry", "door", "door-open", "door-closed"):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 21V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v17"/><path d="M3 21h18"/><circle cx="13.5" cy="12" r="1"/></svg>'
    if key in ("home", "house", "other", "home-lightbulb"):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 10.5L12 3l9 7.5"/><path d="M5 9.5V20h14V9.5"/><circle cx="12" cy="14" r="2.2"/></svg>'

    # Light fixture archetypes & MDI light icons
    if any(t in key for t in ("ceiling", "pendant", "chandelier", "recessed")):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3v5"/><path d="M5 14a7 7 0 0 1 14 0H5Z"/><path d="M9.5 17.5a2.5 2.5 0 0 0 5 0"/></svg>'
    if any(t in key for t in ("floor_shade", "floor_lantern", "floor-lamp", "standing")):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 9l2-5h6l2 5H7z"/><path d="M12 9v12"/><path d="M8 21h8"/></svg>'
    if any(t in key for t in ("table_shade", "desk-lamp", "table_wash", "bedside", "lamp")):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 12l2-7h8l2 7H6z"/><path d="M12 12v7"/><path d="M8 19h8"/></svg>'
    if any(t in key for t in ("lightstrip", "led-strip", "strip", "tube", "hue_play", "play")):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="9" width="18" height="6" rx="3"/><path d="M7 12h10"/><path d="M8 5v1M12 4v2M16 5v1M8 18v1M12 18v2M16 18v1"/></svg>'
    if any(t in key for t in ("wall", "sconce", "lantern", "coach-lamp", "outdoor-lamp")):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 5v14"/><path d="M5 12h5"/><path d="M10 8h5a3 3 0 0 1 3 3v2a3 3 0 0 1-3 3h-5V8z"/></svg>'
    if any(t in key for t in ("spot", "flood", "track")):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 4h12l-3 9H9L6 4z"/><path d="M7 17l-2 3M12 17v4M17 17l2 3"/></svg>'
    if any(t in key for t in ("string", "fairy", "christmas")):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 7c4 4 16 4 20 0"/><circle cx="6" cy="12" r="2"/><circle cx="12" cy="14" r="2"/><circle cx="18" cy="12" r="2"/></svg>'
    if any(t in key for t in ("fan",)):
        return _ha_domain_svg("fan")
    if any(t in key for t in ("lock",)):
        return _ha_domain_svg("lock")
    if any(t in key for t in ("plug", "outlet", "power-socket")):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 22v-5"/><path d="M9 8V2"/><path d="M15 8V2"/><path d="M18 8v5a4 4 0 0 1-4 4h-4a4 4 0 0 1-4-4V8Z"/></svg>'
    if any(t in key for t in ("blind", "curtain", "shade", "shutter", "window")):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 8h18M3 13h18M12 13v8"/></svg>'
    if any(t in key for t in ("lightbulb", "bulb", "candle")):
        return _ha_domain_svg("light")

    # Fallback to Hue kind or HA domain icon
    kd = (kind_or_domain or "").lower()
    if kd == "master":
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 10.5L12 3l9 7.5"/><path d="M5 9.5V20h14V9.5"/><circle cx="12" cy="14" r="2.2"/></svg>'
    if kd in ("room", "zone"):
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 12h18"/><path d="M12 4v16"/></svg>'
    if kd == "plug":
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 22v-5"/><path d="M9 8V2"/><path d="M15 8V2"/><path d="M18 8v5a4 4 0 0 1-4 4h-4a4 4 0 0 1-4-4V8Z"/></svg>'
    if kd == "scene":
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l1.9 4.6L18.5 9.5l-4.6 1.9L12 16l-1.9-4.6L5.5 9.5l4.6-1.9L12 3z"/><path d="M5 19l.9 2.1L8 22l-2.1.9L5 25" transform="translate(0,-4)"/></svg>'
    if kd == "motion":
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="5" r="2"/><path d="M10 9l-3 5h4l-1 6"/><path d="M14 9l3 3.5"/><path d="M12 9v4l3 2.5"/></svg>'
    if kd == "temperature":
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 14.76V3.5a2.5 2.5 0 0 0-5 0v11.26a4.5 4.5 0 1 0 5 0z"/></svg>'
    if kd == "light_level":
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>'
    if kd == "contact":
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="3" width="10" height="18" rx="1.5"/><path d="M14 3l6 2v14l-6 2"/><circle cx="11" cy="12" r="1"/></svg>'
    if kd == "battery":
        return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="7" width="18" height="10" rx="2"/><path d="M22 11v2"/><path d="M6 11v2M10 11v2"/></svg>'
    return _ha_domain_svg(kd)


def _light_mode_safe_rgb(r: int, g: int, b: int) -> Tuple[int, int, int]:
    """Ensure a live light RGB color has crisp contrast on light-mode cards (never white-on-white)."""
    import colorsys

    rr = max(0, min(255, int(r)))
    gg = max(0, min(255, int(g)))
    bb = max(0, min(255, int(b)))
    lum = _srgb_rel_luminance(rr, gg, bb)
    chroma = max(rr, gg, bb) - min(rr, gg, bb)
    if chroma < 42 and lum > 0.48:
        if (bb - rr) >= 10:
            return (2, 132, 199)
        return (217, 119, 6)
    if lum > 0.42:
        h, l_val, s_val = colorsys.rgb_to_hls(rr / 255.0, gg / 255.0, bb / 255.0)
        new_l = min(l_val, 0.44)
        new_s = max(s_val, 0.68) if chroma >= 20 else s_val
        nr, ng, nb = colorsys.hls_to_rgb(h, new_l, new_s)
        return (int(round(nr * 255)), int(round(ng * 255)), int(round(nb * 255)))
    return (rr, gg, bb)


def _build_ha_color_css_vars(item: Dict[str, Any], default_rgb: str = "") -> Tuple[str, bool]:
    """Return (css_var_declarations, has_gradient) for a Hue or Home Assistant tablet control."""
    rgb = item.get("rgb_color")
    grads = item.get("gradient_colors") or []
    parts: List[str] = []
    if isinstance(rgb, list) and len(rgb) == 3:
        r0, g0, b0 = int(rgb[0]), int(rgb[1]), int(rgb[2])
        rl, gl, bl = _light_mode_safe_rgb(r0, g0, b0)
        parts.append(f"--ha-rgb-dark:{r0},{g0},{b0};--ha-rgb-light:{rl},{gl},{bl};")
    elif default_rgb:
        try:
            d_parts = [int(x.strip()) for x in default_rgb.split(",")[:3]]
            if len(d_parts) == 3:
                rl, gl, bl = _light_mode_safe_rgb(d_parts[0], d_parts[1], d_parts[2])
                parts.append(f"--ha-rgb-dark:{d_parts[0]},{d_parts[1]},{d_parts[2]};--ha-rgb-light:{rl},{gl},{bl};")
            else:
                parts.append(f"--ha-rgb-dark:{default_rgb};--ha-rgb-light:{default_rgb};")
        except Exception:
            parts.append(f"--ha-rgb-dark:{default_rgb};--ha-rgb-light:{default_rgb};")
    valid_grads = [c for c in grads if isinstance(c, list) and len(c) == 3]
    if len(valid_grads) >= 2:
        light_grads = [_light_mode_safe_rgb(int(c[0]), int(c[1]), int(c[2])) for c in valid_grads]
        solid_stops = ", ".join(f"rgb({int(c[0])},{int(c[1])},{int(c[2])})" for c in valid_grads)
        solid_light_stops = ", ".join(f"rgb({c[0]},{c[1]},{c[2]})" for c in light_grads)
        soft_dark_stops = ", ".join(f"rgba({int(c[0])},{int(c[1])},{int(c[2])},0.28)" for c in valid_grads)
        soft_light_stops = ", ".join(f"rgba({c[0]},{c[1]},{c[2]},0.30)" for c in light_grads)
        ico_stops = ", ".join(f"rgba({int(c[0])},{int(c[1])},{int(c[2])},0.46)" for c in valid_grads)
        ico_light_stops = ", ".join(f"rgba({c[0]},{c[1]},{c[2]},0.36)" for c in light_grads)
        parts.append(f"--ha-grad:linear-gradient(90deg,{solid_stops});")
        parts.append(f"--ha-grad-light:linear-gradient(90deg,{solid_light_stops});")
        parts.append(f"--ha-grad-soft:linear-gradient(145deg,{soft_dark_stops},rgba(8,12,20,0.72));")
        parts.append(f"--ha-grad-soft-light:linear-gradient(145deg,{soft_light_stops},rgba(255,255,255,0.62));")
        parts.append(f"--ha-grad-ico:linear-gradient(135deg,{ico_stops});")
        parts.append(f"--ha-grad-ico-light:linear-gradient(135deg,{ico_light_stops});")
        return ("".join(parts), True)
    return ("".join(parts), False)


async def _fetch_widget_data(
    widget: WidgetConfig,
    tz_name: str,
    offline_mock: bool = False,
    bypass_cache: bool = False,
    global_location: Optional[Any] = None,
    global_ha: Optional[Any] = None,
    kindle_ip: str = "",
    config: Optional[DashboardConfig] = None,
) -> Dict[str, Any]:
    if widget.type == "quote":
        q_mode = str(widget.settings.get("mode", "quotes") or "quotes")
        if q_mode in ("ai_trivia", "ai_riddle", "ai_word", "ai_fact"):
            if offline_mock:
                return {"mode": q_mode, "category": "AI Preview", "question": "Sample AI challenge question?", "answer": "Sample answer", "detail": "", "error": None}
            ai_cfg = getattr(config, "ai", None) if config else None
            return await generate_quote_challenge(
                ai_cfg,
                mode=q_mode,
                topic=str(widget.settings.get("ai_topic", "") or ""),
                tz_name=tz_name,
                offset=int(widget.settings.get("_quote_offset", 0) or 0),
                avoid_questions=widget.settings.get("_avoid_questions") or [],
            )
        return await fetch_quote(
            widget.settings,
            offset=int(widget.settings.get("_quote_offset", 0) or 0),
            tz_name=tz_name,
            offline_mock=offline_mock,
        )
    if widget.type == "countdown":
        return compute_countdowns(widget.settings, tz_name=tz_name)
    if widget.type == "workday":
        return compute_workday_progress(widget.settings, tz_name=tz_name)
    if widget.type == "world_clock":
        return compute_world_clocks(widget.settings, local_tz_name=tz_name)
    if widget.type == "mini_calendar":
        return compute_mini_calendar(widget.settings, tz_name=tz_name)
    if widget.type == "habits":
        return compute_habits(widget.settings, tz_name=tz_name)
    if widget.type == "qrcode":
        return generate_qrcode_svg(widget.settings)
    if widget.type == "clock":
        if str(widget.settings.get("style", "header")).lower() == "ai_literary":
            if offline_mock:
                return {"passage": "The chimes struck **4:15 PM** across the quiet courtyard.", "attribution": "Literary Clock", "error": None}
            ai_cfg = getattr(config, "ai", None) if config else None
            clock_tz = str(widget.settings.get("timezone") or tz_name) if widget.settings.get("override_timezone") else tz_name
            try:
                now_c = datetime.now(ZoneInfo(clock_tz))
            except Exception:
                now_c = datetime.now(ZoneInfo(tz_name or "America/New_York"))
            return await generate_literary_clock(
                ai_cfg,
                now_c,
                interval_min=int(widget.settings.get("ai_interval_min", 15) or 15),
            )
        return {}
    if widget.type == "date":
        return {}
    if widget.type == "photo" and str(widget.settings.get("source", "uploaded") or "uploaded") in ("ai_art", "ai_weather_art", "ai_comic"):
        if offline_mock:
            return {"data_uri": "", "status": "idle", "empty_hint": "On-demand AI Art preview.", "error": None}
        ai_cfg = getattr(config, "ai", None) if config else None
        _, _, wp, hp = widget_rect_pct(widget)
        eff_cw = max(1, round(wp / 100.0 * 12))
        eff_ch = max(1, round(hp / 100.0 * 16))
        ar = "16:9" if eff_cw > eff_ch * 1.25 else ("3:4" if eff_ch > eff_cw * 1.1 else "1:1")
        res = get_eink_art_cached(
            ai_cfg,
            str(widget.settings.get("source")),
            prompt=str(widget.settings.get("ai_prompt", "") or ""),
            aspect_ratio=ar,
        )
        res.setdefault("fit", widget.settings.get("fit", "cover"))
        res.setdefault("show_caption", bool(widget.settings.get("show_caption", True)))
        return res
    if widget.type == "ai_briefing":
        if offline_mock:
            return {"text": "45°F and partly cloudy with rain tomorrow. Two events on your calendar and 3 open to-dos.", "updated_at": "4:15 PM", "error": None}
        return await generate_daily_briefing(
            config,
            widget.settings,
            tz_name=tz_name,
            force_refresh=bool(bypass_cache or widget.settings.get("_ai_offset")),
        )
    if widget.type == "ai_prompt":
        if offline_mock:
            return {"text": "Custom AI output preview.", "updated_at": "4:15 PM", "error": None}
        return await generate_custom_prompt(
            config,
            widget.settings,
            tz_name=tz_name,
            offset=int(widget.settings.get("_ai_offset", 0) or 0),
            force_refresh=bool(bypass_cache),
        )
    if offline_mock:
        if widget.type == "sun_moon_aqi":
            return {"location": "Mock", "sunrise": "6:45 AM", "sunset": "5:15 PM", "uv_max": 3.0, "us_aqi": 28, "aqi_label": "Good", "moon": compute_moon_phase(), "error": None}
        if widget.type == "local_events":
            return {
                "location": "Brockway, PA",
                "events": [
                    {"title": "Community Holiday Concert", "date_label": "Tomorrow", "time_label": "7 PM", "venue": "Town Square", "category": "Music", "source": "pinned", "url": "", "is_today": False},
                    {"title": "Winter Farmers Market", "date_label": "Sat, Dec 26", "time_label": "9 AM", "venue": "Main St Pavilion", "category": "Community", "source": "pinned", "url": "", "is_today": False},
                ],
                "source_summary": "Preview",
                "error": None,
            }
        if widget.type == "uptime":
            return {"results": [], "empty_hint": "Add targets in Designer UI."}
        if widget.type in ("battery", "status_bar"):
            return {"reachable": True, "battery_percent": 84, "charging": False, "battery_current_ma": -95, "battery_temp_f": 72, "wifi_signal_dbm": -58, "fl_intensity": 12}
        if widget.type == "philips_hue":
            return {
                "items": [
                    {
                        "item_id": "mock:room:r1",
                        "kind": "room",
                        "label": "Living Room",
                        "is_on": True,
                        "value": "On · 78%",
                        "toggleable": True,
                        "unavailable": False,
                        "supports_brightness": True,
                        "brightness_pct": 78,
                        "supports_color": False,
                        "supports_color_temp": False,
                        "rgb_color": None,
                        "scenes": [
                            {"scene_id": "s1", "name": "Relax", "is_active": True},
                            {"scene_id": "s2", "name": "Concentrate", "is_active": False},
                        ],
                    },
                    {
                        "item_id": "mock:light:l1",
                        "kind": "light",
                        "label": "Desk Lamp",
                        "is_on": True,
                        "value": "On · 60%",
                        "toggleable": True,
                        "unavailable": False,
                        "supports_brightness": True,
                        "brightness_pct": 60,
                        "supports_color": True,
                        "supports_color_temp": True,
                        "min_kelvin": 2000,
                        "max_kelvin": 6500,
                        "rgb_color": [245, 158, 11],
                        "scenes": [],
                    },
                ]
            }
        return {}

    eff_settings = dict(widget.settings)
    override_loc = bool(eff_settings.get("override_location", False)) or (
        eff_settings.get("use_global_location") is False
    )
    if (
        global_location is not None
        and widget.type in ("weather", "hourly_weather", "sun_moon_aqi", "local_events")
        and not override_loc
    ):
        eff_settings["location_name"] = global_location.location_name
        eff_settings["latitude"] = global_location.latitude
        eff_settings["longitude"] = global_location.longitude
        eff_settings["units"] = global_location.units

    _, _, wp, hp = widget_rect_pct(widget)
    eff_cw = max(1, round(wp / 100.0 * 12))
    eff_ch = max(1, round(hp / 100.0 * 16))
    cache_key = json.dumps(
        {
            "t": widget.type,
            "s": eff_settings,
            "tz": tz_name,
            "ha": getattr(global_ha, "url", None) if widget.type in ("home_assistant", "ha_camera") else None,
            "hue": [(b.id, b.ip, b.enabled) for b in getattr(getattr(config, "philips_hue", None), "bridges", [])] if widget.type == "philips_hue" else None,
            "sz": (eff_cw, eff_ch) if widget.type in ("photo", "ha_camera") else None,
        },
        sort_keys=True,
        default=str,
    )
    now_mono = time.monotonic()
    if widget.type == "stocks":
        eff_ttl = 55.0
    elif widget.type in ("home_assistant", "philips_hue"):
        eff_ttl = 60.0
    elif widget.type == "ha_camera":
        eff_ttl = max(15.0, float(eff_settings.get("refresh_seconds", 120) or 120) - 2.0)
    else:
        eff_ttl = _CACHE_TTL_SECONDS
    if not bypass_cache and cache_key in _DATA_CACHE:
        ts, cached_val = _DATA_CACHE[cache_key]
        if (now_mono - ts) < eff_ttl:
            return cached_val

    if widget.type == "weather":
        res = await fetch_weather(eff_settings, tz_name=tz_name)
    elif widget.type == "hourly_weather":
        res = await fetch_hourly_weather(eff_settings, tz_name=tz_name)
    elif widget.type == "sun_moon_aqi":
        res = await fetch_sun_moon_aqi(eff_settings, tz_name=tz_name)
    elif widget.type == "calendar":
        res = await fetch_calendar(eff_settings, tz_name=tz_name)
    elif widget.type == "feeds":
        res = await fetch_feeds(eff_settings)
    elif widget.type == "todos":
        res = await fetch_todos(eff_settings)
    elif widget.type == "stocks":
        res = await fetch_stocks(eff_settings)
    elif widget.type == "uptime":
        res = await fetch_uptime(eff_settings)
    elif widget.type == "photo":
        res = await fetch_photo(eff_settings, cell_w=eff_cw, cell_h=eff_ch)
    elif widget.type == "on_this_day":
        res = await fetch_on_this_day(eff_settings, tz_name=tz_name)
    elif widget.type == "local_events":
        res = await fetch_local_events(eff_settings, tz_name=tz_name)
    elif widget.type == "sports":
        res = await fetch_sports(eff_settings)
    elif widget.type == "home_assistant":
        res = await fetch_home_assistant(eff_settings, global_ha=global_ha)
    elif widget.type == "philips_hue":
        res = await fetch_philips_hue(
            eff_settings,
            global_hue=getattr(config, "philips_hue", None),
            global_location=global_location,
        )
    elif widget.type == "ha_camera":
        res = await fetch_ha_camera(
            eff_settings,
            global_ha=global_ha,
            tz_name=tz_name,
            cell_w=eff_cw,
            cell_h=eff_ch,
        )
    elif widget.type in ("battery", "status_bar"):
        if widget.settings.get("_tablet_mode"):
            return await _fetch_tablet_device_telemetry(
                widget.settings.get("_device_id"),
                config,
                global_ha,
                force_refresh=bypass_cache,
            )
        return await get_cached_kindle_status(kindle_ip, force_refresh=bypass_cache)
    else:
        res = {}

    should_cache = not res.get("error")
    if should_cache and widget.type == "stocks":
        quotes = res.get("quotes") or []
        if quotes and all(q.get("error") for q in quotes):
            should_cache = False
    if should_cache:
        _DATA_CACHE[cache_key] = (now_mono, res)
    return res


async def _fetch_tablet_device_telemetry(
    device_id: Optional[str],
    config: Optional[DashboardConfig],
    global_ha: Optional[Any],
    *,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """Prefer live Clere Android Kiosk WebSocket telemetry; fall back to HA tablet entities."""
    dev: Optional[Any] = None
    if config is not None and config.devices:
        if device_id:
            dev = next((d for d in config.devices if d.id == device_id and d.kind == "tablet"), None)
        if dev is None:
            dev = next((d for d in config.devices if d.kind == "tablet" and d.android_kiosk.enabled), None)
    if dev is not None and dev.android_kiosk.enabled:
        st = tablet_hub.get_status(dev.id)
        if st.get("reachable") or st.get("battery_percent") is not None:
            return st
    return await fetch_tablet_kiosk_telemetry(global_ha, force_refresh=force_refresh)


def _hero_sparkline_svg(
    values: List[float],
    w: int = 240,
    h: int = 56,
    *,
    x_fracs: Optional[List[float]] = None,
    prev_close: Optional[float] = None,
) -> str:
    if len(values) < 2:
        return ""
    all_vals = list(values) + ([float(prev_close)] if prev_close is not None else [])
    lo, hi = min(all_vals), max(all_vals)
    span = (hi - lo) or 1.0
    use_fracs = bool(x_fracs and len(x_fracs) == len(values))
    pts = []
    for idx, v in enumerate(values):
        frac = max(0.0, min(1.0, float(x_fracs[idx]))) if use_fracs else (idx / (len(values) - 1))
        x = 4 + frac * (w - 8)
        y = (h - 6) - ((v - lo) / span) * (h - 12)
        pts.append((x, y))
    poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    fx = pts[0][0]
    lx, ly = pts[-1]
    area = f"{fx:.1f},{h - 2} {poly} {lx:.1f},{h - 2}"
    lx_pct = (lx / float(w)) * 100.0
    ly_pct = (ly / float(h)) * 100.0
    ref_line = ""
    if prev_close is not None:
        ry = (h - 6) - ((float(prev_close) - lo) / span) * (h - 12)
        ref_line = (
            f'  <line x1="4" y1="{ry:.1f}" x2="{w - 4}" y2="{ry:.1f}" '
            f'stroke="currentColor" stroke-width="1.1" vector-effect="non-scaling-stroke" stroke-dasharray="3 3" opacity="0.42"/>'
        )
    return (
        f'<svg class="stk-hero-svg" viewBox="0 0 {w} {h}" preserveAspectRatio="none" aria-hidden="true">'
        f'{ref_line}'
        f'  <polygon points="{area}" fill="currentColor" opacity="0.12"/>'
        f'  <polyline fill="none" stroke="currentColor" stroke-width="2.2" vector-effect="non-scaling-stroke" stroke-linejoin="round" stroke-linecap="round" points="{poly}"/>'
        f'</svg>'
        f'<span class="stk-hero-dot" style="left:{lx_pct:.2f}%;top:{ly_pct:.2f}%;" aria-hidden="true"></span>'
    )


def _mini_sparkline_svg(values: List[float], w: int = 58, h: int = 20) -> str:
    if len(values) < 2:
        return ""
    lo, hi = min(values), max(values)
    span = (hi - lo) or 1.0
    pts = []
    for idx, v in enumerate(values):
        x = 2 + (idx / (len(values) - 1)) * (w - 4)
        y = (h - 2) - ((v - lo) / span) * (h - 4)
        pts.append(f"{x:.1f},{y:.1f}")
    return f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" aria-hidden="true"><polyline fill="none" stroke="#000" stroke-width="1.8" points="{" ".join(pts)}"/></svg>'


def _render_hourly_svg(
    points: List[Dict[str, Any]],
    unit_sym: str,
    vw: int = 420,
    vh: int = 145,
    scale: float = 1.0,
) -> str:
    if len(points) < 2:
        return '<div class="empty-msg">Not enough hourly points.</div>'
    vw = max(180, int(vw))
    vh = max(90, int(vh))
    base_sz = max(13.0, min(26.0, min(vw / 20.0, vh / 6.2)))
    time_sz = max(12, min(30, round(base_sz * max(0.65, min(1.8, float(scale))))))
    temp_sz = max(13, min(34, round(time_sz * 1.12)))
    dot_r = max(3.2, min(6.0, time_sz * 0.24))
    stroke_w = max(2.4, min(4.2, time_sz * 0.16))
    pad_l = max(22, int(temp_sz * 1.75))
    pad_r = max(20, int(temp_sz * 1.55))
    pad_t = max(26, int(temp_sz * 1.65))
    pad_b = max(24, int(time_sz * 1.75))
    plot_w = max(60, vw - pad_l - pad_r)
    plot_h = max(32, vh - pad_t - pad_b)

    temps = [p["temp"] for p in points]
    raw_lo, raw_hi = min(temps), max(temps)
    pad_deg = max(1.5, (raw_hi - raw_lo) * 0.24)
    lo = raw_lo - pad_deg
    hi = raw_hi + pad_deg
    span = max(4.0, hi - lo)

    coords = []
    bars = []
    labels = []
    step_x = plot_w / max(1, len(points) - 1)
    bar_w = max(5, min(22, step_x * 0.55))

    # Choose label stride dynamically from actual plot width so larger labels never overlap
    min_label_px = max(time_sz * 3.4, temp_sz * 2.9)
    max_labels = max(2, int(plot_w / min_label_px))
    stride = max(1, (len(points) + max_labels - 1) // max_labels)

    for i, p in enumerate(points):
        x = pad_l + i * step_x
        y = pad_t + (1.0 - (p["temp"] - lo) / span) * plot_h
        coords.append((x, y, p))

        # Precipitation bar at bottom
        pr = max(0, min(100, int(p.get("precip", 0))))
        if pr > 0:
            bh = (pr / 100.0) * (plot_h * 0.42)
            bars.append(
                f'<rect x="{x - bar_w / 2:.1f}" y="{pad_t + plot_h - bh:.1f}" '
                f'width="{bar_w:.1f}" height="{bh:.1f}" rx="2" fill="#c8c8c8" stroke="#555" stroke-width="0.6"/>'
            )

        is_last = i == len(points) - 1
        too_close_to_last = (not is_last) and ((len(points) - 1 - i) * step_x < min_label_px * 0.78)
        if (i % stride == 0 and not too_close_to_last) or is_last:
            labels.append(
                f'<text x="{x:.1f}" y="{vh - 4}" text-anchor="middle" font-size="{time_sz}" font-weight="600">{_esc(p["label"])}</text>'
                f'<text x="{x:.1f}" y="{max(temp_sz + 1, y - dot_r - 6):.1f}" text-anchor="middle" font-size="{temp_sz}" font-weight="800">{p["temp"]}°</text>'
            )

    # Smooth cubic bezier curve through temperature points
    d_parts = [f"M {coords[0][0]:.1f},{coords[0][1]:.1f}"]
    for i in range(len(coords) - 1):
        x0, y0, _ = coords[i]
        x1, y1, _ = coords[i + 1]
        cx = (x0 + x1) * 0.5
        d_parts.append(f"C {cx:.1f},{y0:.1f} {cx:.1f},{y1:.1f} {x1:.1f},{y1:.1f}")
    curve_d = " ".join(d_parts)
    base_y = pad_t + plot_h
    area_d = f"{curve_d} L {coords[-1][0]:.1f},{base_y:.1f} L {coords[0][0]:.1f},{base_y:.1f} Z"
    dots = "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{dot_r:.1f}" fill="#000"/>' for x, y, _ in coords)
    return (
        f'<svg class="hourly-svg" viewBox="0 0 {vw} {vh}" preserveAspectRatio="xMidYMid meet">'
        f'  <line x1="{pad_l}" y1="{base_y:.1f}" x2="{vw - pad_r}" y2="{base_y:.1f}" stroke="#000" stroke-width="1.2"/>'
        f'  {"".join(bars)}'
        f'  <path class="hourly-area" d="{area_d}" fill="none" stroke="none"/>'
        f'  <path class="hourly-curve" fill="none" stroke="#000" stroke-width="{stroke_w:.1f}" stroke-linecap="round" stroke-linejoin="round" d="{curve_d}"/>'
        f'  {dots}'
        f'  {"".join(labels)}'
        f'</svg>'
    )


SCROLLABLE_WIDGET_TYPES = {"calendar", "feeds", "todos"}


def _feed_item_height_px(item: Dict[str, Any], card_w: int, font_scale: float) -> float:
    fs = max(0.5, float(font_scale or 1.0))
    usable_w = max(120, card_w - 30)
    # Liberation Sans at 0.95em * 15px averages ~6.8px per character (conservative wrap estimate)
    chars_per_line = max(16, int(usable_w / (6.9 * fs)))
    title_len = len(str(item.get("title") or "")) + (len(str(item.get("source") or "")) + 3 if item.get("source") else 0)
    lines = max(1, (title_len + chars_per_line - 1) // chars_per_line)
    h = (lines * 19.6 * fs) + 14.0
    if item.get("summary"):
        s_chars = max(18, int(usable_w / (6.1 * fs)))
        s_lines = max(1, min(3, (len(str(item["summary"])) + s_chars - 1) // s_chars))
        h += s_lines * 16.8 * fs + 4.0
    return h


def _paginate_feed_items(
    items: List[Dict[str, Any]],
    card_w: int,
    card_h: int,
    has_title: bool,
    scroll_offset: int,
    font_scale: float = 1.0,
) -> tuple[List[Dict[str, Any]], int, int]:
    """Greedily pack feed items into pages based on each headline's actual wrapped height."""
    if not items:
        return [], 1, 1
    fs = max(0.5, float(font_scale or 1.0))
    title_pad = int(round((46 if has_title else 22) * max(1.0, fs * 0.9)))
    usable_h = max(48.0, float(card_h - title_pad))
    pages: List[List[Dict[str, Any]]] = []
    cur_page: List[Dict[str, Any]] = []
    cur_h = 0.0
    for it in items:
        ih = _feed_item_height_px(it, card_w, font_scale)
        if cur_page and (cur_h + ih) > usable_h:
            pages.append(cur_page)
            cur_page = [it]
            cur_h = ih
        else:
            cur_page.append(it)
            cur_h += ih
    if cur_page:
        pages.append(cur_page)
    total_pages = max(1, len(pages))
    page_idx = scroll_offset % total_pages
    return pages[page_idx], page_idx + 1, total_pages


def _todo_layout_metrics(
    card_w: int,
    card_h: int,
    *,
    has_title: bool,
    scale: float,
    bordered: bool = True,
    compact: bool = False,
) -> tuple[float, float, float, float, float]:
    """Return (text_col_w, usable_h, font_px, line_h, gap_px) matching .w-todos CSS."""
    pad_x = (22.0 if compact else 28.0) if bordered else 4.0
    pad_y = (18.0 if compact else 24.0) if bordered else 4.0
    title_h = (22.0 if compact else 30.0) if has_title else 0.0
    usable_w = max(80.0, float(card_w) - pad_x)
    usable_h = max(36.0, float(card_h) - pad_y - title_h - 4.0)
    fs = max(0.5, float(scale or 1.0))
    font_px = 15.0 * fs * 0.94
    line_h = font_px * 1.28
    gap_px = max(6.0, 15.0 * fs * 0.28)
    box_w = font_px * 1.05 + 10.0
    text_col_w = max(48.0, usable_w - box_w)
    return text_col_w, usable_h, font_px, line_h, gap_px


def _todo_item_height_px(item: Dict[str, Any], text_col_w: float, font_px: float, line_h: float) -> float:
    text = str(item.get("text") or "").strip()
    due = str(item.get("due") or "").strip()
    due_w = (len(due) * font_px * 0.50 + 10.0) if due else 0.0
    avail_w = max(40.0, text_col_w - due_w)
    # Conservative Liberation Sans average glyph width (~0.55 * font_px)
    chars_per_line = max(8, int(avail_w / max(4.0, font_px * 0.55)))
    words = text.split()
    if not words:
        return line_h
    lines = 1
    cur = 0
    for wd in words:
        wl = len(wd)
        if cur == 0:
            if wl > chars_per_line:
                lines += (wl - 1) // chars_per_line
                cur = wl % chars_per_line or chars_per_line
            else:
                cur = wl
        elif cur + 1 + wl <= chars_per_line:
            cur += 1 + wl
        else:
            lines += 1
            if wl > chars_per_line:
                lines += (wl - 1) // chars_per_line
                cur = wl % chars_per_line or chars_per_line
            else:
                cur = wl
    return lines * line_h


def _todo_list_total_height(
    items: List[Dict[str, Any]],
    card_w: int,
    card_h: int,
    *,
    has_title: bool,
    scale: float,
    bordered: bool = True,
    compact: bool = False,
) -> tuple[float, float]:
    text_col_w, usable_h, font_px, line_h, gap_px = _todo_layout_metrics(
        card_w, card_h, has_title=has_title, scale=scale, bordered=bordered, compact=compact
    )
    if not items:
        return 0.0, usable_h
    total_h = sum(_todo_item_height_px(it, text_col_w, font_px, line_h) for it in items)
    total_h += max(0, len(items) - 1) * gap_px
    return total_h, usable_h


def _compute_todo_auto_scale(
    items: List[Dict[str, Any]],
    card_w: int,
    card_h: int,
    *,
    has_title: bool,
    bordered: bool = True,
    compact: bool = False,
    fallback_scale: float = 1.0,
) -> float:
    """Pick the largest font scale so all to-do items fill the card without scrolling when readable."""
    if not items:
        return fallback_scale
    min_s, max_s = 0.82, 3.20
    # Check if all items fit at the readable floor
    min_h, min_usable = _todo_list_total_height(
        items, card_w, card_h, has_title=has_title, scale=min_s, bordered=bordered, compact=compact
    )
    if min_h > min_usable:
        # Too many items for one page even at floor scale; use readable paginated scale
        return round(max(0.82, min(1.30, fallback_scale)), 2)
    lo, hi, best = min_s, max_s, min_s
    for _ in range(14):
        mid = (lo + hi) / 2.0
        tot_h, usable_h = _todo_list_total_height(
            items, card_w, card_h, has_title=has_title, scale=mid, bordered=bordered, compact=compact
        )
        if tot_h <= usable_h:
            best = mid
            lo = mid
        else:
            hi = mid
    return round(best, 2)


def _paginate_todo_items(
    items: List[Dict[str, Any]],
    card_w: int,
    card_h: int,
    *,
    has_title: bool,
    scroll_offset: int,
    eff_scale: float,
    bordered: bool = True,
    compact: bool = False,
) -> tuple[List[Dict[str, Any]], int, int]:
    """Pack to-do items into pages using actual rendered line heights (no unnecessary scrolling)."""
    if not items:
        return [], 1, 1
    tot_h, usable_h = _todo_list_total_height(
        items, card_w, card_h, has_title=has_title, scale=eff_scale, bordered=bordered, compact=compact
    )
    if tot_h <= usable_h:
        return items, 1, 1
    # Reserve space for the pagination pill header when paginating
    text_col_w, page_usable_h, font_px, line_h, gap_px = _todo_layout_metrics(
        card_w, card_h, has_title=True, scale=eff_scale, bordered=bordered, compact=compact
    )
    pages: List[List[Dict[str, Any]]] = []
    cur_page: List[Dict[str, Any]] = []
    cur_h = 0.0
    for it in items:
        ih = _todo_item_height_px(it, text_col_w, font_px, line_h)
        needed = ih if not cur_page else (gap_px + ih)
        if cur_page and (cur_h + needed) > page_usable_h:
            pages.append(cur_page)
            cur_page = [it]
            cur_h = ih
        else:
            cur_page.append(it)
            cur_h += needed
    if cur_page:
        pages.append(cur_page)
    total_pages = max(1, len(pages))
    page_idx = scroll_offset % total_pages
    return pages[page_idx], page_idx + 1, total_pages


def _paginate_items(
    items: List[Any],
    card_h: int,
    row_px: int,
    has_title: bool,
    scroll_offset: int,
    font_scale: float = 1.0,
    already_scaled: bool = False,
    cols: int = 1,
) -> tuple[List[Any], int, int]:
    if not items:
        return [], 1, 1
    fs = max(0.5, float(font_scale or 1.0))
    title_pad = int(round((46 if has_title else 20) * max(1.0, fs * 0.85)))
    usable_h = max(44, card_h - title_pad)
    eff_row = max(18, int(round(row_px if already_scaled else row_px * fs)))
    rows_per_page = max(1, int(usable_h // eff_row))
    page_size = max(1, rows_per_page * max(1, int(cols)))
    total_pages = max(1, (len(items) + page_size - 1) // page_size)
    page_idx = scroll_offset % total_pages
    start = page_idx * page_size
    return items[start : start + page_size], page_idx + 1, total_pages


def compute_scroll_zones(config: DashboardConfig, page: PageConfig) -> List[Dict[str, Any]]:
    """Compute physical 758x1024 touch bounding boxes for scrollable widgets."""
    phys_w = config.display.width
    phys_h = config.display.height
    orient = config.display.orientation
    if orient in ("landscape_cw", "landscape_ccw"):
        width, height = phys_h, phys_w
    else:
        width, height = phys_w, phys_h
    pad = config.display.padding_px
    inner_w = max(100, width - 2 * pad)
    inner_h = max(100, height - 2 * pad)

    zones: List[Dict[str, Any]] = []
    for w in page.widgets:
        if w.type not in SCROLLABLE_WIDGET_TYPES:
            continue
        xp, yp, wp, hp = widget_rect_pct(w)
        lx1 = pad + (xp / 100.0) * inner_w
        ly1 = pad + (yp / 100.0) * inner_h
        lx2 = lx1 + (wp / 100.0) * inner_w
        ly2 = ly1 + (hp / 100.0) * inner_h

        if orient == "landscape_cw":
            # Logical (lx, ly) rotated 90 deg CW -> physical (phys_w - ly, lx)
            px1, px2 = phys_w - ly2, phys_w - ly1
            py1, py2 = lx1, lx2
        elif orient == "landscape_ccw":
            # Logical (lx, ly) rotated 90 deg CCW -> physical (ly, phys_h - lx)
            px1, px2 = ly1, ly2
            py1, py2 = phys_h - lx2, phys_h - lx1
        else:
            px1, py1, px2, py2 = lx1, ly1, lx2, ly2

        zones.append(
            {
                "id": w.id,
                "x1": max(0, int(round(px1))),
                "y1": max(0, int(round(py1))),
                "x2": min(phys_w, int(round(px2))),
                "y2": min(phys_h, int(round(py2))),
            }
        )
    return zones


def compute_effective_scale(widget: WidgetConfig, card_w: int, card_h: int) -> float:
    """Compute aspect-aware auto-scale factor so widgets fit cleanly in both Portrait and Landscape."""
    if not widget.auto_scale:
        return max(0.5, min(2.5, float(widget.font_scale)))
    # Respect legacy configs where the user explicitly customized font_scale away from 1.0
    if abs(float(widget.font_scale) - 1.0) > 0.01:
        return max(0.5, min(2.5, float(widget.font_scale)))

    # Reference natural (width, height) at 1.0x scale per widget type
    ref_dims = {
        "clock": (340.0, 175.0),
        "date": (235.0, 155.0),
        "weather": (250.0, 210.0),
        "hourly_weather": (400.0, 175.0),
        "sun_moon_aqi": (250.0, 165.0),
        "workday": (260.0, 155.0),
        "countdown": (250.0, 150.0),
        "world_clock": (380.0, 105.0),
        "quote": (340.0, 115.0),
        "uptime": (360.0, 105.0),
        "stocks": (280.0, 155.0),
        "calendar": (380.0, 250.0),
        "feeds": (380.0, 260.0),
        "todos": (300.0, 210.0),
        "mini_calendar": (255.0, 220.0),
        "habits": (260.0, 165.0),
        "on_this_day": (350.0, 155.0),
        "local_events": (380.0, 250.0),
        "sports": (280.0, 185.0),
        "home_assistant": (260.0, 165.0),
        "philips_hue": (260.0, 165.0),
        "ha_camera": (360.0, 220.0),
        "battery": (160.0, 80.0),
        "status_bar": (520.0, 48.0),
        "qrcode": (220.0, 220.0),
        "photo": (360.0, 360.0),
    }
    rw, rh = ref_dims.get(widget.type, (300.0, 190.0))
    # Wide-and-short workday cards switch to a horizontal multi-column bar layout
    if widget.type == "workday" and card_h < 135 and card_w >= 420:
        rh = 82.0

    wr = card_w / rw
    hr = card_h / rh
    geom = (wr * hr) ** 0.5
    tight = min(wr, hr)
    # Stay anchored to the tighter dimension so rotating 758x1024 <-> 1024x758 never clips
    capped = min(geom, max(wr, hr) * 0.92, tight * 1.15)

    if widget.type == "date":
        return round(max(0.62, min(1.85, min(geom, tight * 1.05))), 2)
    if widget.type == "clock":
        return round(max(0.68, min(1.85, min(geom, tight * 1.10))), 2)
    if widget.type in ("feeds", "calendar", "todos"):
        return round(max(0.78, min(1.50, 0.88 + (capped - 0.85) * 0.40)), 2)
    if widget.type == "stocks":
        return round(max(0.75, min(1.65, 0.92 + (capped - 0.85) * 0.48)), 2)
    return round(max(0.68, min(1.95, capped)), 2)


def _render_widget_body(
    widget: WidgetConfig,
    data: Dict[str, Any],
    now: datetime,
    page_name: str,
    compact: bool,
    card_w: int = 420,
    card_h: int = 200,
    scroll_offset: int = 0,
    eff_scale: float = 1.0,
    ha_pulses: Optional[Dict[str, str]] = None,
    page_ctx: Optional[Dict[str, Any]] = None,
) -> tuple[str, str]:
    if widget.type == "clock":
        clock_now = now
        if widget.settings.get("override_timezone") and widget.settings.get("timezone"):
            try:
                clock_now = datetime.now(ZoneInfo(str(widget.settings["timezone"])))
            except Exception:
                pass
        u_scale = 1.0 if (widget.auto_scale and abs(float(widget.font_scale) - 1.0) <= 0.01) else float(widget.font_scale)
        return render_clock_face(clock_now, widget.settings, page_name, ai_data=data, card_w=card_w, card_h=card_h, user_scale=u_scale)

    if widget.type == "date":
        return render_date_widget(now, widget.settings)

    if widget.type == "weather":
        if data.get("error"):
            return f'<div class="empty-msg">{_esc(data["error"])}</div>'
        icon_svg = get_weather_svg(data.get("icon", "cloud"))
        unit = _esc(data.get("unit_sym", "°F"))
        if compact:
            fc = data.get("forecast") or []
            hilo = f'H:{fc[0]["high"]}° L:{fc[0]["low"]}°' if fc else _esc(data.get("condition", ""))
            return (
                f'<div class="comp-wx">'
                f'  <div class="comp-top"><span class="comp-icon">{icon_svg}</span><span class="comp-big">{data.get("temp", "--")}{unit}</span></div>'
                f'  <div class="comp-sub">{_esc(data.get("condition", ""))} · {hilo}</div>'
                f'</div>'
            )
        wind_sym = _esc(data.get("wind_sym", "mph"))
        cfg_days = max(1, min(7, int(widget.settings.get("forecast_days", 3))))
        is_wide_wx = card_w >= 520 and (card_w / max(1, card_h)) >= 2.5
        if is_wide_wx:
            # Fill wide banner with ~125px per forecast day (5-6 days on 1012px) without squishing
            avail_fc_w = card_w * 0.66
            max_days = max(cfg_days, min(7, int(avail_fc_w // 125)))
        else:
            max_days = min(cfg_days, 4)
        rows = []
        for day in data.get("forecast", [])[:max_days]:
            d_svg = get_weather_svg(day.get("icon", "cloud"))
            precip = f'{day["precip"]}%' if day.get("precip", 0) >= 15 else ""
            rows.append(
                f'<div class="wx-day">'
                f'  <span class="wx-day-name">{_esc(day["day"])}</span>'
                f'  <span class="wx-day-icon">{d_svg}</span>'
                f'  <span class="wx-day-precip">{_esc(precip)}</span>'
                f'  <span class="wx-day-temps"><strong>{day["high"]}°</strong> / {day["low"]}°</span>'
                f'</div>'
            )
        forecast_html = f'<div class="wx-forecast">{"".join(rows)}</div>' if rows else ""
        show_loc = bool(widget.settings.get("show_location", True))
        loc_html = f'    <div class="wx-loc">{_esc(data.get("location", ""))}</div>' if show_loc else ""
        return (
            f'<div class="w-weather">'
            f'  <div class="wx-current">'
            f'{loc_html}'
            f'    <div class="wx-main">'
            f'      <div class="wx-icon">{icon_svg}</div>'
            f'      <div class="wx-temp">{data.get("temp", "--")}{unit}</div>'
            f'    </div>'
            f'    <div class="wx-cond">{_esc(data.get("condition", ""))}</div>'
            f'    <div class="wx-sub">'
            f'<span class="wx-stat">Feels {data.get("feels_like", "--")}{unit}</span>'
            f'<span class="wx-dot" aria-hidden="true">·</span>'
            f'<span class="wx-stat">Hum {data.get("humidity", "--")}%</span>'
            f'<span class="wx-dot" aria-hidden="true">·</span>'
            f'<span class="wx-stat">Wind {data.get("wind", "--")} {wind_sym}</span>'
            f'</div>'
            f'  </div>'
            f'  {forecast_html}'
            f'</div>'
        )

    if widget.type == "hourly_weather":
        if data.get("error"):
            return f'<div class="empty-msg">{_esc(data["error"])}</div>'
        pts = data.get("points") or []
        max_pr = max((p.get("precip", 0) for p in pts), default=0)
        active_kinds = {
            p.get("precip_kind", "precip")
            for p in pts
            if int(p.get("precip", 0) or 0) >= 10 and p.get("precip_kind") in ("rain", "snow", "ice", "storm")
        }
        if max_pr == 0 or not active_kinds:
            pr_label = "Peak precip chance"
        elif "ice" in active_kinds:
            pr_label = "Peak ice/sleet chance"
        elif "snow" in active_kinds and "rain" in active_kinds:
            pr_label = "Peak wintry mix chance"
        elif "snow" in active_kinds:
            pr_label = "Peak snow chance"
        elif "storm" in active_kinds:
            pr_label = "Peak storm chance"
        elif active_kinds == {"rain"}:
            pr_label = "Peak rain chance"
        else:
            pr_label = "Peak precip chance"
        svg_w = max(180, card_w - 24)
        svg_h = max(90, card_h - (66 if widget.title.strip() else 42))
        user_mult = 1.0 if (widget.auto_scale and abs(float(widget.font_scale) - 1.0) <= 0.01) else float(widget.font_scale)
        show_loc = bool(widget.settings.get("show_location", True))
        loc_str = str(data.get("location", "") or "").strip()
        meta_parts = ([loc_str] if (show_loc and loc_str) else []) + [f"{pr_label} {max_pr}%"]
        meta_txt = " · ".join(meta_parts)
        return (
            f'<div class="w-hourly">'
            f'  <div class="hourly-meta">{_esc(meta_txt)}</div>'
            f'  {_render_hourly_svg(pts, data.get("unit_sym", "°F"), vw=svg_w, vh=svg_h, scale=user_mult)}'
            f'</div>'
        )

    if widget.type == "sun_moon_aqi":
        if data.get("error"):
            return f'<div class="empty-msg">{_esc(data["error"])}</div>'
        moon = data.get("moon") or compute_moon_phase()
        aqi = data.get("us_aqi")
        aqi_str = f'{aqi} ({data.get("aqi_label", "")})' if aqi is not None else "--"
        uv_str = f'{data["uv_max"]}' if data.get("uv_max") is not None else "--"
        if compact:
            return (
                f'<div class="comp-astro">'
                f'  <div class="comp-top"><span class="comp-moon">{moon["svg"]}</span>'
                f'    <div><div class="comp-big-sm">AQI {aqi if aqi is not None else "--"}</div>'
                f'    <div class="comp-sub">{_esc(moon["name"])} ({moon["illumination"]}%)</div></div>'
                f'  </div>'
                f'  <div class="comp-sub">Rise {_esc(data.get("sunrise", "--"))} · Set {_esc(data.get("sunset", "--"))}</div>'
                f'</div>'
            )
        return (
            f'<div class="w-astro">'
            f'  <div class="astro-moon-row">'
            f'    <div class="astro-moon-svg">{moon["svg"]}</div>'
            f'    <div>'
            f'      <div class="astro-moon-name">{_esc(moon["name"])}</div>'
            f'      <div class="astro-sub">{moon["illumination"]}% illuminated</div>'
            f'    </div>'
            f'  </div>'
            f'  <div class="astro-grid">'
            f'    <div><span class="k">Sunrise</span><strong>{_esc(data.get("sunrise", "--"))}</strong></div>'
            f'    <div><span class="k">Sunset</span><strong>{_esc(data.get("sunset", "--"))}</strong></div>'
            f'    <div><span class="k">US AQI</span><strong>{_esc(aqi_str)}</strong></div>'
            f'    <div><span class="k">Max UV</span><strong>{_esc(uv_str)}</strong></div>'
            f'  </div>'
            f'</div>'
        )

    if widget.type == "stocks":
        quotes = data.get("quotes") or []
        if not quotes:
            return f'<div class="empty-msg">{_esc(data.get("empty_hint", "Enter a ticker symbol in the Inspector."))}</div>', ""
        if len(quotes) > 1:
            rows = []
            for q in quotes[:10]:
                if q.get("error"):
                    rows.append(f'<div class="stk-row"><span class="stk-sym">{_esc(q["symbol"])}</span><span class="stk-price">N/A</span></div>')
                    continue
                is_up = float(q.get("pct", 0) or 0) >= 0
                sign = "+" if is_up else ""
                arrow = "▲" if is_up else "▼"
                dir_cls = "stk-up" if is_up else "stk-down"
                price_fmt = f'${q["price"]:,.2f}' if q["price"] < 10000 else f'${q["price"]:,.0f}'
                sp = _mini_sparkline_svg(q.get("history") or []) if data.get("show_sparkline", True) else ""
                sp_html = f'<span class="stk-sp">{sp}</span>' if sp else ""
                rows.append(
                    f'<div class="stk-row">'
                    f'  <span class="stk-sym">{_esc(q["symbol"])}</span>'
                    f'  {sp_html}'
                    f'  <span class="stk-price">{price_fmt}</span>'
                    f'  <span class="stk-pct {dir_cls}">{arrow} {sign}{q["pct"]:.2f}%</span>'
                    f'</div>'
                )
            return f'<div class="w-stocks">{"".join(rows)}</div>', ""
        q = quotes[0]
        if q.get("error"):
            return f'<div class="empty-msg">{_esc(q["symbol"])}: N/A</div>', ""
        is_up = float(q.get("pct", 0) or 0) >= 0
        sign = "+" if is_up else ""
        arrow = "▲" if is_up else "▼"
        dir_cls = "stk-up" if is_up else "stk-down"
        price_fmt = f'${q["price"]:,.2f}' if q["price"] < 10000 else f'${q["price"]:,.0f}'
        hist = q.get("history") or []
        hist_x = q.get("history_x")
        prev_c = q.get("prev_close")
        show_sp = bool(data.get("show_sparkline", True)) and len(hist) >= 2
        sp_html = (
            f'<div class="stk-hero-chart">{_hero_sparkline_svg(hist, x_fracs=hist_x, prev_close=prev_c)}</div>'
            if show_sp
            else ""
        )
        live_badge = '<span class="stk-live">LIVE</span>' if is_ticker_live(q["symbol"], now) else ""
        return (
            f'<div class="stk-hero">'
            f'  <div class="stk-hero-top">'
            f'    <span class="stk-hero-sym-wrap"><span class="stk-hero-sym">{_esc(q["symbol"])}</span>{live_badge}</span>'
            f'    <span class="stk-hero-pct {dir_cls}">{arrow} {sign}{q["pct"]:.2f}%</span>'
            f'  </div>'
            f'  <div class="stk-hero-price">{price_fmt}</div>'
            f'  {sp_html}'
            f'</div>'
        ), ""

    if widget.type == "countdown":
        items = data.get("items") or []
        if not items:
            return f'<div class="empty-msg">{_esc(data.get("empty_hint", "No countdowns configured."))}</div>'
        cd_style = str(widget.settings.get("display_style", "auto")).lower()
        use_hero = (cd_style == "hero") or (cd_style == "auto" and len(items) == 1)
        if use_hero:
            top = items[0]
            days = top["days"]
            d_txt = "TODAY" if days == 0 else (f"{days}d" if days > 0 else f"{abs(days)}d ago")
            return (
                f'<div class="comp-cd">'
                f'  <div class="comp-big">{d_txt}</div>'
                f'  <div class="comp-title">{_esc(top["label"])}</div>'
                f'  <div class="comp-sub">{_esc(top["date_str"])}</div>'
                f'</div>'
            )
        rows = []
        for item in items:
            days = item["days"]
            badge = "TODAY" if days == 0 else (f"{days}d" if days > 0 else f"+{abs(days)}d")
            rows.append(
                f'<div class="cd-row">'
                f'  <div class="cd-left">'
                f'    <div class="cd-label">{_esc(item["label"])}</div>'
                f'    <div class="cd-date">{_esc(item["date_str"])}</div>'
                f'  </div>'
                f'  <div class="cd-badge">{badge}</div>'
                f'</div>'
            )
        return f'<div class="w-countdown">{"".join(rows)}</div>'

    if widget.type == "workday":
        q = data.get("quarter") or {}
        day_pct = int(data.get("day_pct", 0))
        week_pct = int(data.get("week_pct", 0))
        q_pct = int(q.get("pct", 0))
        if compact:
            return (
                f'<div class="comp-wd">'
                f'  <div class="wd-bar-hdr"><span>Day</span><strong>{day_pct}%</strong></div>'
                f'  <div class="wd-track"><div class="wd-fill" style="width:{day_pct}%"></div></div>'
                f'  <div class="wd-bar-hdr" style="margin-top:5px;"><span>{_esc(q.get("label", "Q"))}</span><strong>{q_pct}%</strong></div>'
                f'  <div class="wd-track"><div class="wd-fill" style="width:{q_pct}%"></div></div>'
                f'</div>'
            )
        is_wide_wd = card_h < 155 and card_w >= 420
        if is_wide_wd:
            bars = [
                f'<div class="wd-block wd-metric">'
                f'  <div class="wd-kicker">Workday · {_esc(data.get("day_range", ""))}</div>'
                f'  <div class="wd-val-row"><strong class="wd-pct">{day_pct}%</strong><span class="wd-sub">{_esc(data.get("day_status", ""))}</span></div>'
                f'  <div class="wd-track"><div class="wd-fill" style="width:{day_pct}%"></div></div>'
                f'</div>'
            ]
            if data.get("show_week", True):
                bars.append(
                    f'<div class="wd-block wd-metric">'
                    f'  <div class="wd-kicker">Workweek</div>'
                    f'  <div class="wd-val-row"><strong class="wd-pct">{week_pct}%</strong><span class="wd-sub">Mon–Fri</span></div>'
                    f'  <div class="wd-track"><div class="wd-fill" style="width:{week_pct}%"></div></div>'
                    f'</div>'
                )
            if data.get("show_quarter", True) and q:
                bars.append(
                    f'<div class="wd-block wd-metric">'
                    f'  <div class="wd-kicker">{_esc(q.get("label", ""))}</div>'
                    f'  <div class="wd-val-row"><strong class="wd-pct">{q_pct}%</strong><span class="wd-sub">{q.get("days_left", 0)}d left</span></div>'
                    f'  <div class="wd-track"><div class="wd-fill" style="width:{q_pct}%"></div></div>'
                    f'</div>'
                )
            return f'<div class="w-workday w-workday-wide">{"".join(bars)}</div>'
        bars = [
            f'<div class="wd-block">'
            f'  <div class="wd-bar-hdr"><span>Workday ({_esc(data.get("day_range", ""))})</span><strong>{day_pct}% · {_esc(data.get("day_status", ""))}</strong></div>'
            f'  <div class="wd-track"><div class="wd-fill" style="width:{day_pct}%"></div></div>'
            f'</div>'
        ]
        if data.get("show_week", True):
            bars.append(
                f'<div class="wd-block">'
                f'  <div class="wd-bar-hdr"><span>Workweek</span><strong>{week_pct}%</strong></div>'
                f'  <div class="wd-track"><div class="wd-fill" style="width:{week_pct}%"></div></div>'
                f'</div>'
            )
        if data.get("show_quarter", True) and q:
            bars.append(
                f'<div class="wd-block">'
                f'  <div class="wd-bar-hdr"><span>{_esc(q.get("label", ""))}</span><strong>{q_pct}% · {q.get("days_left", 0)}d left</strong></div>'
                f'  <div class="wd-track"><div class="wd-fill" style="width:{q_pct}%"></div></div>'
                f'</div>'
            )
        return f'<div class="w-workday">{"".join(bars)}</div>'

    if widget.type == "world_clock":
        clocks = data.get("clocks") or []
        if not clocks:
            return '<div class="empty-msg">Add timezones in Designer UI.</div>'
        sun_svg = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6"><circle cx="8" cy="8" r="3"/><path d="M8 1v2m0 10v2M1 8h2m10 0h2"/></svg>'
        moon_svg = '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M11.5 10.5A5 5 0 0 1 5.5 4.5a5 5 0 1 0 6 6Z"/></svg>'
        tiles = []
        for c in clocks:
            ico = sun_svg if c.get("is_day") else moon_svg
            diff = f' <span class="wc-diff">{_esc(c["day_diff"])}</span>' if c.get("day_diff") else ""
            tiles.append(
                f'<div class="tz-chip">'
                f'  <div class="tz-top"><span class="tz-ico">{ico}</span><span class="tz-lbl">{_esc(c["label"])}</span>{diff}</div>'
                f'  <div class="tz-time">{_esc(c["time"])}</div>'
                f'</div>'
            )
        return f'<div class="w-worldclock">{"".join(tiles)}</div>'

    if widget.type == "uptime":
        results = data.get("results") or []
        if not results:
            return f'<div class="empty-msg">{_esc(data.get("empty_hint", "No endpoints configured."))}</div>'
        chips = []
        for r in results:
            ok = bool(r.get("up"))
            badge = (
                '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2.2"><circle cx="8" cy="8" r="6"/><path d="M5 8.2 7.1 10.3 11.2 6"/></svg>'
                if ok
                else '<svg viewBox="0 0 16 16" fill="#000" stroke="#000" stroke-width="1.5"><circle cx="8" cy="8" r="6"/><path d="M5.5 5.5 10.5 10.5M10.5 5.5 5.5 10.5" stroke="#fff" stroke-width="2"/></svg>'
            )
            ms_txt = f'{r["ms"]}ms' if ok else _esc(r.get("detail", "DOWN"))
            chips.append(
                f'<div class="up-chip{" up-down" if not ok else ""}">'
                f'  <span class="up-ico">{badge}</span>'
                f'  <span class="up-lbl">{_esc(r["label"])}</span>'
                f'  <span class="up-ms">{ms_txt}</span>'
                f'</div>'
            )
        return f'<div class="w-uptime">{"".join(chips)}</div>'

    if widget.type == "photo":
        if data.get("error"):
            return f'<div class="empty-msg">{_esc(data["error"])}</div>'
        uri = data.get("data_uri")
        if not uri:
            if data.get("status") == "generating":
                return '<div class="empty-msg"><strong>Generating AI E-Ink Artwork…</strong><br>Feel free to navigate away — it will appear automatically when ready.</div>'
            return f'<div class="empty-msg">{_esc(data.get("empty_hint", "No photo selected."))}</div>'
        fit = data.get("fit", "cover")
        opacity = max(0.1, min(1.0, float(widget.settings.get("opacity", 1.0))))
        brightness = max(0.4, min(1.8, float(widget.settings.get("brightness", 1.0))))
        cap = f'<div class="photo-cap">{_esc(data["caption"])}</div>' if data.get("caption") else ""
        img_style = f"object-fit:{_esc(fit)};opacity:{opacity:.2f};filter:brightness({brightness:.2f});"
        blur_bg = (
            f'<img class="photo-blur-bg" src="{uri}" alt="" aria-hidden="true">'
            if fit == "contain"
            else ""
        )
        return (
            f'<div class="w-photo{" w-photo-contain" if fit == "contain" else ""}">'
            f'  <div class="photo-frame">{blur_bg}<img class="photo-fg" src="{uri}" style="{img_style}" alt="Dashboard artwork"></div>'
            f'  {cap}'
            f'</div>'
        )

    if widget.type == "calendar":
        if data.get("error"):
            return f'<div class="empty-msg">{_esc(data["error"])}</div>', ""
        events = data.get("events") or []
        if not events:
            return f'<div class="empty-msg">{_esc(data.get("empty_hint", "No upcoming events."))}</div>', ""
        sliced, pg, tot = _paginate_items(
            events, card_h, 34, bool(widget.title.strip()), scroll_offset, eff_scale
        )
        pill = f"‹ {pg}/{tot} ›" if tot > 1 else ""
        items_html = []
        last_day = None
        for ev in sliced:
            day = ev["day"]
            if day != last_day:
                items_html.append(f'<div class="cal-day-hdr">{_esc(day)}</div>')
                last_day = day
            items_html.append(
                f'<div class="cal-row">'
                f'  <span class="cal-time">{_esc(ev["time"])}</span>'
                f'  <span class="cal-summary">{_esc(ev["summary"])}</span>'
                f'</div>'
            )
        return f'<div class="w-calendar">{"".join(items_html)}</div>', pill

    if widget.type == "feeds":
        if data.get("error"):
            return f'<div class="empty-msg">{_esc(data["error"])}</div>', ""
        items = data.get("items") or []
        if not items:
            return f'<div class="empty-msg">{_esc(data.get("empty_hint", "No headlines."))}</div>', ""
        sliced, pg, tot = _paginate_feed_items(
            items, card_w, card_h, bool(widget.title.strip()), scroll_offset, eff_scale
        )
        pill = f"‹ {pg}/{tot} ›" if tot > 1 else ""
        rows = []
        for item in sliced:
            src = f'<span class="feed-src">{_esc(item["source"])}</span> ' if item.get("source") else ""
            summ = f'<div class="feed-summ">{_esc(item["summary"])}</div>' if item.get("summary") else ""
            rows.append(
                f'<div class="feed-item">'
                f'  <div class="feed-title">{src}{_esc(item["title"])}</div>'
                f'  {summ}'
                f'</div>'
            )
        return f'<div class="w-feeds">{"".join(rows)}</div>', pill

    if widget.type == "todos":
        if data.get("error"):
            return f'<div class="empty-msg">{_esc(data["error"])}</div>', ""
        items = data.get("items") or []
        if not items:
            return f'<div class="empty-msg">{_esc(data.get("empty_hint", "No tasks."))}</div>', ""
        sliced, pg, tot = _paginate_todo_items(
            items,
            card_w,
            card_h,
            has_title=bool(widget.title.strip()),
            scroll_offset=scroll_offset,
            eff_scale=eff_scale,
            bordered=widget.show_border,
            compact=compact,
        )
        pill = f"‹ {pg}/{tot} ›" if tot > 1 else ""
        done_style = str(widget.settings.get("done_style", "strikethrough") or "strikethrough").lower()
        rows = []
        for idx_in_slice, item in enumerate(sliced):
            raw_idx = item.get("_raw_idx")
            idx_attr = f' data-todo-idx="{int(raw_idx)}"' if raw_idx is not None else f' data-todo-idx="{idx_in_slice}"'
            done_cls = " todo-done" if (item.get("done") and done_style != "check_only") else ""
            box = (
                '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8">'
                '<rect x="1.5" y="1.5" width="13" height="13" rx="2"/>'
                + ('<path d="M4 8.2 6.8 11 12 5"/>' if item.get("done") else "")
                + "</svg>"
            )
            due = f'<span class="todo-due">{_esc(item["due"])}</span>' if item.get("due") else ""
            rows.append(
                f'<div class="todo-row{done_cls}"{idx_attr}>'
                f'  <span class="todo-box">{box}</span>'
                f'  <span class="todo-text">{_esc(item["text"])}</span>'
                f'  {due}'
                f'</div>'
            )
        return f'<div class="w-todos">{"".join(rows)}</div>', pill

    if widget.type == "quote":
        q_mode = str(widget.settings.get("mode", "quotes") or "quotes")
        if q_mode in ("ai_trivia", "ai_riddle", "ai_word", "ai_fact"):
            if data.get("unconfigured") or (data.get("error") and not data.get("question")):
                return f'<div class="empty-msg">{_esc(data.get("error") or "Configure Gemini API key in Kindle & Settings → AI.")}</div>'
            cat = _esc(data.get("category") or q_mode.replace("ai_", "").title())
            q_raw = str(data.get("question") or "").strip()
            ans_raw = str(data.get("answer") or "").strip()
            det_raw = str(data.get("detail") or "").strip()
            needs_reveal = q_mode in ("ai_trivia", "ai_riddle")
            is_riddle = q_mode == "ai_riddle"
            is_revealed = bool((page_ctx or {}).get("challenge_revealed", {}).get(widget.id, False))

            if needs_reveal and not is_revealed:
                ans_block = "" if is_riddle else '<div class="ai-ch-hint">TAP TO REVEAL ANSWER</div>'
            else:
                det_html = f'<div class="ai-ch-det">{_esc(det_raw)}</div>' if det_raw else ""
                next_hint = "" if is_riddle else '<div class="ai-ch-hint">TAP FOR NEXT</div>'
                ans_block = f'<div class="ai-ch-ans">{_esc(ans_raw)}</div>{det_html}{next_hint}'
            cat_html = "" if is_riddle else f'  <div class="ai-ch-cat">{cat}</div>'
            return (
                '<div class="w-ai-ch">'
                f'{cat_html}'
                f'  <div class="ai-ch-q">{_esc(q_raw)}</div>'
                f'  {ans_block}'
                '</div>'
            )
        text = str(data.get("text", "") or "").strip()
        author = str(data.get("author", "") or "").strip()
        author_html = f'<div class="quote-author">— {_esc(author)}</div>' if author else ""
        return (
            f'<div class="w-quote">'
            f'  <div class="quote-text">{_esc(text)}</div>'
            f'  {author_html}'
            f'</div>'
        )

    if widget.type in ("ai_briefing", "ai_prompt"):
        if data.get("unconfigured") or (data.get("error") and not data.get("text")):
            return f'<div class="empty-msg">{_esc(data.get("error") or "Configure Gemini API key in Kindle & Settings → AI.")}</div>'
        if data.get("empty_hint"):
            return f'<div class="empty-msg">{_esc(data["empty_hint"])}</div>'
        raw_txt = str(data.get("text") or "").strip()
        lines = [ln.strip() for ln in raw_txt.splitlines() if ln.strip()]
        blocks = []
        for ln in lines:
            if ln.startswith(("- ", "• ", "* ")):
                blocks.append(f'<div class="ai-bullet">• {_esc(ln[2:].strip())}</div>')
            else:
                blocks.append(f'<p class="ai-para">{_esc(ln)}</p>')
        upd = _esc(data.get("updated_at") or "")
        stale_warn = f' · {_esc(data.get("stale_error"))}' if data.get("stale") and data.get("stale_error") else ""
        foot = f'<div class="ai-foot">Gemini{" · " + upd if upd else ""}{stale_warn} · Tap to refresh</div>'
        return f'<div class="w-ai-text">{"".join(blocks)}{foot}</div>'

    if widget.type == "mini_calendar":
        hdrs = "".join(f'<div class="mc-hdr">{_esc(h)}</div>' for h in data.get("headers") or [])
        today_d = int(data.get("today_day", -1))
        cells = []
        for wk in data.get("weeks") or []:
            for d in wk:
                if d == 0:
                    cells.append('<div class="mc-cell mc-empty"></div>')
                else:
                    cls = "mc-cell mc-today" if d == today_d else "mc-cell"
                    cells.append(f'<div class="{cls}">{d}</div>')
        return (
            f'<div class="w-minical">'
            f'  <div class="mc-month">{_esc(data.get("month_label", ""))}</div>'
            f'  <div class="mc-grid">{hdrs}{"".join(cells)}</div>'
            f'</div>'
        )

    if widget.type == "habits":
        rows = data.get("rows") or []
        if not rows:
            return f'<div class="empty-msg">{_esc(data.get("empty_hint", "No habits configured."))}</div>'
        day_hdrs = "".join(f'<span class="hab-col-lbl">{_esc(d)}</span>' for d in data.get("day_labels") or [])
        items_html = [f'<div class="hab-hdr"><span class="hab-col-title">Habit</span>{day_hdrs}<span class="hab-str">Strk</span></div>']
        for r in rows:
            dots_html = "".join(
                f'<span class="hab-cell"><span class="hab-dot{" hab-on" if ok else ""}"></span></span>'
                for ok in r.get("dots") or []
            )
            items_html.append(
                f'<div class="hab-row">'
                f'  <span class="hab-name">{_esc(r["name"])}</span>'
                f'  {dots_html}'
                f'  <span class="hab-str">{r["streak"]}d</span>'
                f'</div>'
            )
        return f'<div class="w-habits">{"".join(items_html)}</div>'

    if widget.type == "qrcode":
        if data.get("error"):
            return f'<div class="empty-msg">{_esc(data["error"])}</div>'
        if not data.get("svg"):
            return f'<div class="empty-msg">{_esc(data.get("empty_hint", "Configure QR code in Inspector."))}</div>'
        lbl = f'<div class="qr-lbl">{_esc(data["label"])}</div>' if data.get("label") else ""
        return f'<div class="w-qr"><div class="qr-box">{data["svg"]}</div>{lbl}</div>'

    if widget.type == "on_this_day":
        if data.get("error"):
            return f'<div class="empty-msg">{_esc(data["error"])}</div>'
        items = data.get("items") or []
        if not items:
            return '<div class="empty-msg">No history events found.</div>'
        rows = [
            f'<div class="otd-row"><span class="otd-yr">{_esc(it["year"])}</span><span class="otd-txt">{_esc(it["text"])}</span></div>'
            for it in items
        ]
        return f'<div class="w-otd">{"".join(rows)}</div>'

    if widget.type == "local_events":
        if data.get("error"):
            return f'<div class="empty-msg">{_esc(data["error"])}</div>'
        events = data.get("events") or []
        if not events:
            return f'<div class="empty-msg">{_esc(data.get("empty_hint", "No local events found."))}</div>'
        show_venue = widget.settings.get("show_venue", True)
        loc_lbl = str(data.get("location") or "").strip()
        src_lbl = str(data.get("source_summary") or "").strip()
        hdr_html = ""
        if loc_lbl or src_lbl:
            meta_right = f'<span class="ev-src">{_esc(src_lbl)}</span>' if src_lbl else ""
            hdr_html = f'<div class="ev-hdr"><span class="ev-loc">{_esc(loc_lbl)}</span>{meta_right}</div>'
        rows = []
        for ev in events:
            date_lbl = ev.get("date_label") or "Upcoming"
            time_lbl = ev.get("time_label") or ""
            venue = ev.get("venue") or ""
            cat = ev.get("category") or ""
            is_today = bool(ev.get("is_today"))
            url = str(ev.get("url") or "").strip()
            badge_cls = "ev-date ev-today" if is_today else "ev-date"
            time_html = f'<span class="ev-time">{_esc(time_lbl)}</span>' if time_lbl else ""
            meta_bits = []
            if show_venue and venue:
                meta_bits.append(f'<span class="ev-venue">{_esc(venue)}</span>')
            if cat:
                meta_bits.append(f'<span class="ev-cat">{_esc(cat)}</span>')
            meta_html = f'<div class="ev-meta">{" · ".join(meta_bits)}</div>' if meta_bits else ""
            link_attr = f' data-kiosk-url="{_esc(url)}"' if url else ""
            rows.append(
                f'<div class="ev-row"{link_attr}>'
                f'  <div class="ev-when"><span class="{badge_cls}">{_esc(date_lbl)}</span>{time_html}</div>'
                f'  <div class="ev-main"><div class="ev-title">{_esc(ev.get("title", ""))}</div>{meta_html}</div>'
                f'</div>'
            )
        return f'<div class="w-events">{hdr_html}<div class="ev-list">{"".join(rows)}</div></div>'

    if widget.type == "sports":
        if data.get("error"):
            return f'<div class="empty-msg">{_esc(data["error"])}</div>'
        games = data.get("games") or []
        if not games:
            return f'<div class="empty-msg">{_esc(data.get("empty_hint", "No games scheduled."))}</div>'
        rows = []
        for g in games:
            score = "vs" if g.get("is_pre") else f'{g["away_score"]} – {g["home_score"]}'
            rows.append(
                f'<div class="sp-row">'
                f'  <span class="sp-match"><strong>{_esc(g["away"])}</strong> @ <strong>{_esc(g["home"])}</strong></span>'
                f'  <span class="sp-score">{_esc(score)}</span>'
                f'  <span class="sp-st">{_esc(g["status"])}</span>'
                f'</div>'
            )
        return f'<div class="w-sports">{"".join(rows)}</div>'

    if widget.type == "home_assistant":
        if data.get("error"):
            return f'<div class="empty-msg">{_esc(data["error"])}</div>'
        ents = data.get("entities") or []
        if not ents:
            return f'<div class="empty-msg">{_esc(data.get("empty_hint", "Configure Home Assistant in Kindle & Settings."))}</div>'
        pulses = ha_pulses or {}
        is_tablet_ha = bool(page_ctx and page_ctx.get("is_tablet"))
        mode = resolve_ha_layout(widget, len(ents), card_w)

        def _ha_controls_html(ent: Dict[str, Any]) -> str:
            if not is_tablet_ha or ent.get("unavailable"):
                return ""
            eid_esc = _esc(ent["entity_id"])
            dom = str(ent.get("domain", ""))
            parts: List[str] = []
            # Color & color-temp swatches for color-capable lights
            if dom == "light" and (ent.get("supports_color") or ent.get("supports_color_temp")):
                swatches: List[str] = []
                if ent.get("supports_color_temp"):
                    min_k = int(ent.get("min_kelvin") or 2000)
                    max_k = int(ent.get("max_kelvin") or 6500)
                    for k_val, k_hex, k_lbl in (
                        (max(min_k, 2200), "#ffb35c", "Candle"),
                        (max(min_k, min(max_k, 2900)), "#ffd89b", "Warm"),
                        (min(max_k, 5500), "#eef6ff", "Daylight"),
                    ):
                        swatches.append(
                            f'<button type="button" class="ha-swatch" data-ha-swatch="1" '
                            f'data-ha-entity="{eid_esc}" data-ha-kelvin="{k_val}" '
                            f'title="{k_lbl}" aria-label="{k_lbl}" style="background:{k_hex};"></button>'
                        )
                if ent.get("supports_color"):
                    for rgb_str, c_hex, c_lbl in (
                        ("232,93,58", "#e85d3a", "Terracotta"),
                        ("245,158,11", "#f59e0b", "Amber"),
                        ("16,185,129", "#10b981", "Emerald"),
                        ("56,189,248", "#38bdf8", "Cyan"),
                        ("168,85,247", "#a855f7", "Violet"),
                    ):
                        swatches.append(
                            f'<button type="button" class="ha-swatch" data-ha-swatch="1" '
                            f'data-ha-entity="{eid_esc}" data-ha-rgb="{rgb_str}" '
                            f'title="{c_lbl}" aria-label="{c_lbl}" style="background:{c_hex};"></button>'
                        )
                if swatches:
                    parts.append(f'<div class="ha-swatches">{"".join(swatches)}</div>')

            # Tactile slider for dimmable lights, variable-speed fans, or positional covers
            slider_action = ""
            slider_val = 0
            slider_step = 1
            slider_ico = ""
            if dom == "light" and ent.get("supports_brightness"):
                slider_action = "set_brightness"
                slider_val = int(ent.get("brightness_pct") or 0) if ent.get("is_on") else 0
                slider_step = 1
                slider_ico = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>'
            elif dom == "fan" and ent.get("supports_percentage"):
                slider_action = "set_percentage"
                slider_val = int(ent.get("percentage") or 0) if ent.get("is_on") else 0
                slider_step = int(ent.get("percentage_step") or 10)
                slider_ico = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><path d="M10.827 16.379a6.082 6.082 0 0 1-8.618-7.002l5.412 1.45a6.082 6.082 0 0 1 7.002-8.618l-1.45 5.412a6.082 6.082 0 0 1 8.618 7.002l-5.412-1.45a6.082 6.082 0 0 1-7.002 8.618l1.45-5.412Z"/></svg>'
            elif dom == "cover" and ent.get("supports_position"):
                slider_action = "set_position"
                slider_val = int(ent.get("position") or 0)
                slider_step = 5
                slider_ico = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18M3 15h18"/></svg>'

            if slider_action:
                parts.append(
                    f'<div class="ha-slider-wrap" data-ha-slider-wrap="1" data-ha-entity="{eid_esc}" '
                    f'data-ha-action="{slider_action}" data-ha-step="{slider_step}" style="--ha-pct:{slider_val}%;">'
                    f'  <div class="ha-slider-fill">'
                    f'    <div class="ha-slider-thumb" aria-hidden="true"><span class="ha-slider-ico">{slider_ico}</span></div>'
                    f'  </div>'
                    f'  <input type="range" class="ha-slider-input" min="0" max="100" step="{slider_step}" '
                    f'value="{slider_val}" aria-label="{_esc(ent["label"])} level" '
                    f'data-ha-entity="{eid_esc}" data-ha-action="{slider_action}"/>'
                    f'  <span class="ha-slider-pct">{slider_val}%</span>'
                    f'</div>'
                )
            elif ent.get("toggleable"):
                act_lbl = "Active" if ent.get("is_on") else "Tap to turn on"
                parts.append(
                    f'<div class="ha-action-pill" data-ha-action-pill="1">'
                    f'  <span class="ha-led" aria-hidden="true"></span>'
                    f'  <span class="ha-action-txt" data-ha-action-txt="1">{act_lbl}</span>'
                    f'</div>'
                )
            if not parts:
                return ""
            return f'<div class="ha-ctrl-dock">{"".join(parts)}</div>'

        def _ha_switch_html(ent: Dict[str, Any], is_on: bool, val_txt: str) -> str:
            if not is_tablet_ha:
                return f'<span class="ha-tile-val" data-ha-val="1">{_esc(val_txt)}</span>'
            if ent.get("unavailable"):
                return f'<span class="ha-tile-val ha-tile-val-unavail" data-ha-val="1">{_esc(val_txt)}</span>'
            if ent.get("toggleable"):
                return (
                    f'<span class="ha-switch-wrap">'
                    f'  <span class="ha-tile-val" data-ha-val="1">{_esc(val_txt)}</span>'
                    f'  <span class="ha-switch{" on" if is_on else ""}" data-ha-switch="1" aria-hidden="true">'
                    f'    <span class="ha-switch-thumb"></span>'
                    f'  </span>'
                    f'</span>'
                )
            return f'<span class="ha-tile-val" data-ha-val="1">{_esc(val_txt)}</span>'

        def _ha_rgb_style(ent: Dict[str, Any]) -> Tuple[str, str]:
            if not is_tablet_ha:
                return ("", "")
            dom = str(ent.get("domain", ""))
            default_rgb = "245,158,11" if dom == "light" else ("56,189,248" if dom == "fan" else "")
            css_vars, has_grad = _build_ha_color_css_vars(ent, default_rgb)
            return (f' style="{css_vars}"' if css_vars else "", " ha-has-grad" if has_grad else "")

        if mode == "hero":
            e = ents[0]
            p_lbl = pulses.get(e["entity_id"])
            is_on = True if p_lbl else bool(e.get("is_on"))
            val_txt = p_lbl or e["value"]
            ha_style, ha_grad_cls = _ha_rgb_style(e)
            cls = ("ha-hero ha-hero-on" if is_on else "ha-hero") + ha_grad_cls
            if e.get("unavailable"):
                cls += " ha-unavail"
            ico = _smart_home_svg(
                str(e.get("domain", "sensor")),
                icon=str(e.get("icon", "")),
                device_class=str(e.get("device_class", "")),
            )
            tap_hint = '<span class="ha-hero-hint">· TAP TO TOGGLE</span>' if (e.get("toggleable") and not is_tablet_ha) else ""
            ctrl_html = _ha_controls_html(e)
            hero_sub_html = (
                ""
                if is_tablet_ha
                else f'<div class="ha-hero-sub"><span class="ha-hero-val" data-ha-val="1">{_esc(val_txt)}</span>{tap_hint}</div>'
            )
            return (
                f'<div class="{cls}" data-ha-entity="{_esc(e["entity_id"])}" data-ha-domain="{_esc(e.get("domain", ""))}" data-ha-toggleable="{"1" if e.get("toggleable") else "0"}"{ha_style}>'
                f'  <div class="ha-hero-top">'
                f'    <span class="ha-ico ha-ico-lg">{ico}</span>'
                f'    <span class="ha-hero-lbl">{_esc(e["label"])}</span>'
                f'    {_ha_switch_html(e, is_on, val_txt) if is_tablet_ha else ""}'
                f'  </div>'
                f'  {hero_sub_html}'
                f'  {ctrl_html}'
                f'</div>'
            )
        if mode == "tiles":
            tiles = []
            for e in ents:
                p_lbl = pulses.get(e["entity_id"])
                is_on = True if p_lbl else bool(e.get("is_on"))
                val_txt = p_lbl or e["value"]
                ha_style, ha_grad_cls = _ha_rgb_style(e)
                tcls = ("ha-tile ha-tile-on" if is_on else "ha-tile") + ha_grad_cls
                if e.get("unavailable"):
                    tcls += " ha-unavail"
                ico = _smart_home_svg(
                    str(e.get("domain", "sensor")),
                    icon=str(e.get("icon", "")),
                    device_class=str(e.get("device_class", "")),
                )
                ctrl_html = _ha_controls_html(e)
                if ctrl_html:
                    tcls += " ha-tile-has-ctrl"
                tiles.append(
                    f'<div class="{tcls}" data-ha-entity="{_esc(e["entity_id"])}" data-ha-domain="{_esc(e.get("domain", ""))}" data-ha-toggleable="{"1" if e.get("toggleable") else "0"}"{ha_style}>'
                    f'  <div class="ha-tile-top">'
                    f'    <span class="ha-ico">{ico}</span>'
                    f'    {_ha_switch_html(e, is_on, val_txt)}'
                    f'  </div>'
                    f'  <div class="ha-tile-mid">'
                    f'    <div class="ha-tile-lbl">{_esc(e["label"])}</div>'
                    f'  </div>'
                    f'  {ctrl_html}'
                    f'</div>'
                )
            grid_cls = "w-ha-tiles"
            if is_tablet_ha and card_w >= 720 and len(ents) >= 5:
                grid_cls += " w-ha-tiles-3col"
            return f'<div class="{grid_cls}">{"".join(tiles)}</div>'
        rows = []
        for e in ents:
            p_lbl = pulses.get(e["entity_id"])
            is_on = True if p_lbl else bool(e.get("is_on"))
            val_txt = p_lbl or e["value"]
            badge_cls = "ha-val ha-on" if is_on else "ha-val"
            ico = _smart_home_svg(
                str(e.get("domain", "sensor")),
                icon=str(e.get("icon", "")),
                device_class=str(e.get("device_class", "")),
            )
            rows.append(
                f'<div class="ha-row" data-ha-entity="{_esc(e["entity_id"])}" data-ha-domain="{_esc(e.get("domain", ""))}" data-ha-toggleable="{"1" if e.get("toggleable") else "0"}">'
                f'  <span class="ha-lbl-wrap"><span class="ha-ico">{ico}</span><span class="ha-lbl">{_esc(e["label"])}</span></span>'
                f'  <span class="{badge_cls}" data-ha-val="1">{_esc(val_txt)}</span>'
                f'</div>'
            )
        return f'<div class="w-ha">{"".join(rows)}</div>'

    if widget.type == "philips_hue":
        if data.get("error"):
            return f'<div class="empty-msg">{_esc(data["error"])}</div>'
        h_items = data.get("items") or []
        if not h_items:
            return f'<div class="empty-msg">{_esc(data.get("empty_hint", "Pair a Philips Hue Bridge in Settings → Philips Hue."))}</div>'
        pulses = ha_pulses or {}
        is_tablet_hue = bool(page_ctx and page_ctx.get("is_tablet"))
        hue_ui_scale = float((page_ctx or {}).get("ui_scale", 1.0) or 1.0) if is_tablet_hue else 1.0
        hue_card_w = float(card_w) * hue_ui_scale
        hue_card_h = float(card_h) * hue_ui_scale
        raw_hue_layout = str(widget.settings.get("layout", "auto") or "auto").lower()
        mode = resolve_ha_layout(widget, len(h_items), card_w)
        if raw_hue_layout == "auto" and is_tablet_hue and 2 <= len(h_items) <= 12 and hue_card_w >= 320 and hue_card_h >= 200:
            mode = "tiles"

        _hue_kind_labels = {
            "room": "Room",
            "zone": "Zone",
            "light": "Light",
            "scene": "Scene",
            "plug": "Plug",
            "master": "All Lights",
            "motion": "Motion",
            "temperature": "Temp",
            "light_level": "Lux",
            "contact": "Contact",
            "battery": "Battery",
        }

        def _hue_kind_text(it: Dict[str, Any]) -> str:
            return _hue_kind_labels.get(str(it.get("kind", "")).lower(), "")

        def _hue_svg(it: Dict[str, Any]) -> str:
            return _smart_home_svg(
                str(it.get("kind", "light")),
                archetype=str(it.get("archetype", "")),
            )

        def _hue_rgb_vars(it: Dict[str, Any]) -> Tuple[str, bool]:
            if not is_tablet_hue:
                return ("", False)
            k = str(it.get("kind", ""))
            default_rgb = (
                "245,158,11" if k in ("light", "room", "zone", "master")
                else ("168,85,247" if k == "scene" else ("16,185,129" if k == "plug" else ("56,189,248" if k in ("motion", "contact") else "")))
            )
            return _build_ha_color_css_vars(it, default_rgb)

        def _hue_rgb_style(it: Dict[str, Any]) -> Tuple[str, str]:
            css_vars, has_grad = _hue_rgb_vars(it)
            return (f' style="{css_vars}"' if css_vars else "", " ha-has-grad" if has_grad else "")

        def _hue_switch_html(it: Dict[str, Any], is_on: bool, val_txt: str) -> str:
            if not is_tablet_hue:
                return f'<span class="ha-tile-val" data-ha-val="1">{_esc(val_txt)}</span>'
            if it.get("unavailable"):
                return f'<span class="ha-tile-val ha-tile-val-unavail" data-ha-val="1">{_esc(val_txt)}</span>'
            if it.get("toggleable") and it.get("kind") != "scene":
                return (
                    f'<span class="ha-switch-wrap">'
                    f'  <span class="ha-tile-val" data-ha-val="1">{_esc(val_txt)}</span>'
                    f'  <span class="ha-switch{" on" if is_on else ""}" data-ha-switch="1" aria-hidden="true">'
                    f'    <span class="ha-switch-thumb"></span>'
                    f'  </span>'
                    f'</span>'
                )
            return f'<span class="ha-tile-val" data-ha-val="1">{_esc(val_txt)}</span>'

        def _hue_slider_html(it: Dict[str, Any], extra_cls: str = "") -> str:
            if not is_tablet_hue or it.get("unavailable") or not it.get("supports_brightness"):
                return ""
            iid_esc = _esc(it["item_id"])
            slider_val = int(it.get("brightness_pct") or 0) if it.get("is_on") else 0
            slider_ico = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>'
            cls_attr = f"ha-slider-wrap {extra_cls}".strip()
            return (
                f'<div class="{cls_attr}" data-ha-slider-wrap="1" data-ha-provider="hue" '
                f'data-ha-entity="{iid_esc}" data-ha-action="set_brightness" data-ha-step="1" style="--ha-pct:{slider_val}%;">'
                f'  <div class="ha-slider-fill">'
                f'    <div class="ha-slider-thumb" aria-hidden="true"><span class="ha-slider-ico">{slider_ico}</span></div>'
                f'  </div>'
                f'  <input type="range" class="ha-slider-input" min="0" max="100" step="1" '
                f'value="{slider_val}" aria-label="{_esc(it["label"])} brightness" '
                f'data-ha-entity="{iid_esc}" data-ha-provider="hue" data-ha-action="set_brightness"/>'
                f'  <span class="ha-slider-pct">{slider_val}%</span>'
                f'</div>'
            )

        def _hue_controls_html(it: Dict[str, Any]) -> str:
            if not is_tablet_hue or it.get("unavailable"):
                return ""
            iid_esc = _esc(it["item_id"])
            kind = str(it.get("kind", ""))
            parts: List[str] = []

            # Color & color-temp swatches for color-capable individual lights
            if kind == "light" and (it.get("supports_color") or it.get("supports_color_temp")):
                swatches: List[str] = []
                if it.get("supports_color_temp"):
                    min_k = int(it.get("min_kelvin") or 2000)
                    max_k = int(it.get("max_kelvin") or 6500)
                    for k_val, k_hex, k_lbl in (
                        (max(min_k, 2200), "#ffb35c", "Candle"),
                        (max(min_k, min(max_k, 2900)), "#ffd89b", "Warm"),
                        (min(max_k, 5500), "#eef6ff", "Daylight"),
                    ):
                        swatches.append(
                            f'<button type="button" class="ha-swatch" data-ha-swatch="1" data-ha-provider="hue" '
                            f'data-ha-entity="{iid_esc}" data-ha-kelvin="{k_val}" '
                            f'title="{k_lbl}" aria-label="{k_lbl}" style="background:{k_hex};"></button>'
                        )
                if it.get("supports_color"):
                    for rgb_str, c_hex, c_lbl in (
                        ("232,93,58", "#e85d3a", "Terracotta"),
                        ("245,158,11", "#f59e0b", "Amber"),
                        ("16,185,129", "#10b981", "Emerald"),
                        ("56,189,248", "#38bdf8", "Cyan"),
                        ("168,85,247", "#a855f7", "Violet"),
                    ):
                        swatches.append(
                            f'<button type="button" class="ha-swatch" data-ha-swatch="1" data-ha-provider="hue" '
                            f'data-ha-entity="{iid_esc}" data-ha-rgb="{rgb_str}" '
                            f'title="{c_lbl}" aria-label="{c_lbl}" style="background:{c_hex};"></button>'
                        )
                if swatches:
                    parts.append(f'<div class="ha-swatches">{"".join(swatches)}</div>')

            # Tactile brightness slider for lights, rooms, zones, master
            slider_html = _hue_slider_html(it)
            if slider_html:
                parts.append(slider_html)
            elif it.get("toggleable"):
                act_lbl = ("Active" if it.get("is_on") else "Tap to activate") if kind == "scene" else ("Active" if it.get("is_on") else "Tap to turn on")
                parts.append(
                    f'<div class="ha-action-pill" data-ha-action-pill="1">'
                    f'  <span class="ha-led" aria-hidden="true"></span>'
                    f'  <span class="ha-action-txt" data-ha-action-txt="1">{act_lbl}</span>'
                    f'</div>'
                )
            if not parts:
                return ""
            return f'<div class="ha-ctrl-dock">{"".join(parts)}</div>'

        if mode == "hero":
            it = h_items[0]
            p_lbl = pulses.get(it["item_id"])
            is_on = True if p_lbl else bool(it.get("is_on"))
            val_txt = p_lbl or it["value"]
            cls = "ha-hero ha-hero-on" if is_on else "ha-hero"
            if is_tablet_hue:
                cls += " hue-hero-tablet"
            if it.get("unavailable"):
                cls += " ha-unavail"
            ico = _hue_svg(it)
            lbl_esc = _esc(it["label"])
            kind_txt = _hue_kind_text(it)
            ctrl_html = _hue_controls_html(it)
            if is_tablet_hue:
                hero_w = max(160.0, hue_card_w - 36.0)
                hero_h = max(80.0, hue_card_h - (66.0 if widget.title.strip() else 28.0))
                pad_est = min(30.0, max(14.0, min(hue_card_w * 0.024, hue_card_h * 0.036)))
                inner_h = hero_h - 2.0 * pad_est
                if inner_h <= 175.0:
                    cls += " hue-compact"
                if inner_h <= 92.0:
                    cls += " hue-ultra-compact"
                if hero_w <= 235.0:
                    cls += " hue-narrow"
                rgb_css, has_grad = _hue_rgb_vars(it)
                if has_grad:
                    cls += " ha-has-grad"
                hero_style = f' style="{rgb_css}--hue-tw:{hero_w / 100.0:.3f}px;--hue-th:{hero_h / 100.0:.3f}px;"'
                kind_html = f'<div class="hue-hero-kind">{_esc(kind_txt)}</div>' if kind_txt else ""
                return (
                    f'<div class="{cls}" data-ha-provider="hue" data-ha-entity="{_esc(it["item_id"])}" '
                    f'data-ha-domain="{_esc(it.get("kind", ""))}" data-hue-label="{lbl_esc}" '
                    f'data-ha-toggleable="{"1" if it.get("toggleable") else "0"}"{hero_style}>'
                    f'  <div class="ha-hero-top hue-hero-top-inline">'
                    f'    <span class="ha-ico ha-ico-lg">{ico}</span>'
                    f'    <span class="hue-hero-inline-lbl">{lbl_esc}</span>'
                    f'    {_hue_switch_html(it, is_on, val_txt)}'
                    f'  </div>'
                    f'  <div class="hue-hero-mid">'
                    f'    <div class="ha-hero-lbl">{lbl_esc}</div>'
                    f'    {kind_html}'
                    f'  </div>'
                    f'  {ctrl_html}'
                    f'</div>'
                )
            tap_hint = (
                f'<span class="ha-hero-hint">· TAP TO {"ACTIVATE" if it.get("kind") == "scene" else "TOGGLE"}</span>'
                if it.get("toggleable")
                else ""
            )
            hero_sub_html = f'<div class="ha-hero-sub"><span class="ha-hero-val" data-ha-val="1">{_esc(val_txt)}</span>{tap_hint}</div>'
            return (
                f'<div class="{cls}" data-ha-provider="hue" data-ha-entity="{_esc(it["item_id"])}" '
                f'data-ha-domain="{_esc(it.get("kind", ""))}" data-hue-label="{lbl_esc}" '
                f'data-ha-toggleable="{"1" if it.get("toggleable") else "0"}">'
                f'  <div class="ha-hero-top">'
                f'    <span class="ha-ico ha-ico-lg">{ico}</span>'
                f'    <span class="ha-hero-lbl">{lbl_esc}</span>'
                f'  </div>'
                f'  {hero_sub_html}'
                f'</div>'
            )
        if mode == "tiles":
            n_items = len(h_items)
            hue_cols = 2
            tile_w_est = 300.0
            tile_h_est = 260.0
            grid_extra_cls = ""
            if is_tablet_hue:
                body_w = max(160.0, hue_card_w - 36.0)
                body_h = max(80.0, hue_card_h - (66.0 if widget.title.strip() else 28.0))
                gap_est = min(18.0, max(10.0, hue_card_w * 0.012))
                max_c = max(1, min(n_items, 6, int((body_w + gap_est) // 220.0)))
                best_c = 1
                best_score = -1e9
                for c in range(1, max_c + 1):
                    r = math.ceil(n_items / c)
                    tw = (body_w - (c - 1) * gap_est) / c
                    th = (body_h - (r - 1) * gap_est) / r
                    ar = max(tw, 1.0) / max(th, 1.0)
                    ar_err = abs(math.log(ar / 1.25))
                    empty_frac = (r * c - n_items) / float(r * c)
                    short_pen = max(0.0, 145.0 - th) * 2.4
                    narrow_pen = max(0.0, 210.0 - tw) * 1.5
                    sc = (
                        min(th, 420.0) * 1.15
                        + min(tw, 520.0) * 0.55
                        - ar_err * 155.0
                        - empty_frac * 190.0
                        - short_pen
                        - narrow_pen
                    )
                    if sc > best_score:
                        best_score = sc
                        best_c = c
                hue_cols = best_c
                best_r = math.ceil(n_items / hue_cols)
                tile_w_est = max(100.0, (body_w - (hue_cols - 1) * gap_est) / hue_cols)
                tile_h_est = max(60.0, (body_h - (best_r - 1) * gap_est) / best_r)
                pad_est = min(22.0, max(12.0, min(hue_card_w * 0.015, hue_card_h * 0.022)))
                inner_h = tile_h_est - 2.0 * pad_est
                if inner_h <= 175.0:
                    grid_extra_cls += " hue-compact"
                if inner_h <= 92.0:
                    grid_extra_cls += " hue-ultra-compact"
                if tile_w_est <= 235.0:
                    grid_extra_cls += " hue-narrow"

            tiles = []
            for it in h_items:
                p_lbl = pulses.get(it["item_id"])
                is_on = True if p_lbl else bool(it.get("is_on"))
                val_txt = p_lbl or it["value"]
                hue_style, hue_grad_cls = _hue_rgb_style(it)
                tcls = ("ha-tile ha-tile-on" if is_on else "ha-tile") + hue_grad_cls
                if it.get("unavailable"):
                    tcls += " ha-unavail"
                ico = _hue_svg(it)
                ctrl_html = _hue_controls_html(it)
                if ctrl_html:
                    tcls += " ha-tile-has-ctrl"
                lbl_esc = _esc(it["label"])
                kind_txt = _hue_kind_text(it)
                kind_html = f'<div class="hue-tile-kind">{_esc(kind_txt)}</div>' if (is_tablet_hue and kind_txt) else ""
                tiles.append(
                    f'<div class="{tcls}" data-ha-provider="hue" data-ha-entity="{_esc(it["item_id"])}" '
                    f'data-ha-domain="{_esc(it.get("kind", ""))}" data-hue-label="{lbl_esc}" '
                    f'data-ha-toggleable="{"1" if it.get("toggleable") else "0"}"{hue_style}>'
                    f'  <div class="ha-tile-top hue-tile-top-inline">'
                    f'    <span class="ha-ico">{ico}</span>'
                    f'    <span class="hue-tile-inline-lbl">{lbl_esc}</span>'
                    f'    {_hue_switch_html(it, is_on, val_txt)}'
                    f'  </div>'
                    f'  <div class="ha-tile-mid">'
                    f'    <div class="ha-tile-lbl">{lbl_esc}</div>'
                    f'    {kind_html}'
                    f'  </div>'
                    f'  {ctrl_html}'
                    f'</div>'
                )
            grid_cls = f"w-ha-tiles hue-tiles-adaptive{grid_extra_cls}" if is_tablet_hue else "w-ha-tiles"
            grid_style = (
                f' style="--hue-cols:{hue_cols};--hue-tw:{tile_w_est / 100.0:.3f}px;--hue-th:{tile_h_est / 100.0:.3f}px;"'
                if is_tablet_hue
                else ""
            )
            return f'<div class="{grid_cls}"{grid_style}>{"".join(tiles)}</div>'

        if is_tablet_hue:
            body_w = max(160.0, hue_card_w - 36.0)
            body_h = max(80.0, hue_card_h - (66.0 if widget.title.strip() else 28.0))
            list_cols = 2 if (body_w >= 680.0 and len(h_items) >= 5 and (body_h / max(1, len(h_items))) < 82.0) else 1
            list_rows = math.ceil(len(h_items) / list_cols)
            lgap = min(14.0, max(8.0, hue_card_w * 0.01))
            rw_est = max(120.0, (body_w - (list_cols - 1) * lgap) / list_cols)
            rh_est = max(44.0, (body_h - (list_rows - 1) * lgap) / list_rows)
            list_extra_cls = ""
            if rw_est < 380.0:
                list_extra_cls += " hue-list-no-slider"
            if rh_est < 68.0:
                list_extra_cls += " hue-list-compact-h"
            if rw_est < 250.0:
                list_extra_cls += " hue-list-narrow"
            rows = []
            for it in h_items:
                p_lbl = pulses.get(it["item_id"])
                is_on = True if p_lbl else bool(it.get("is_on"))
                val_txt = p_lbl or it["value"]
                hue_style, hue_grad_cls = _hue_rgb_style(it)
                rcls = ("ha-row hue-row-tablet ha-row-on" if is_on else "ha-row hue-row-tablet") + hue_grad_cls
                if it.get("unavailable"):
                    rcls += " ha-unavail"
                ico = _hue_svg(it)
                lbl_esc = _esc(it["label"])
                kind_txt = _hue_kind_text(it)
                kind_html = f'<span class="hue-row-kind">{_esc(kind_txt)}</span>' if kind_txt else ""
                row_slider = _hue_slider_html(it, extra_cls="hue-row-slider")
                rows.append(
                    f'<div class="{rcls}" data-ha-provider="hue" data-ha-entity="{_esc(it["item_id"])}" '
                    f'data-ha-domain="{_esc(it.get("kind", ""))}" data-hue-label="{lbl_esc}" '
                    f'data-ha-toggleable="{"1" if it.get("toggleable") else "0"}"{hue_style}>'
                    f'  <span class="ha-lbl-wrap">'
                    f'    <span class="ha-ico">{ico}</span>'
                    f'    <span class="hue-row-text"><span class="ha-lbl">{lbl_esc}</span>{kind_html}</span>'
                    f'  </span>'
                    f'  {row_slider}'
                    f'  {_hue_switch_html(it, is_on, val_txt)}'
                    f'</div>'
                )
            return (
                f'<div class="w-ha hue-list-tablet{list_extra_cls}" '
                f'style="--hue-list-cols:{list_cols};--hue-rw:{rw_est / 100.0:.3f}px;--hue-rh:{rh_est / 100.0:.3f}px;">'
                f'{"".join(rows)}</div>'
            )

        rows = []
        for it in h_items:
            p_lbl = pulses.get(it["item_id"])
            is_on = True if p_lbl else bool(it.get("is_on"))
            val_txt = p_lbl or it["value"]
            badge_cls = "ha-val ha-on" if is_on else "ha-val"
            ico = _hue_svg(it)
            rows.append(
                f'<div class="ha-row" data-ha-provider="hue" data-ha-entity="{_esc(it["item_id"])}" '
                f'data-ha-domain="{_esc(it.get("kind", ""))}" data-ha-toggleable="{"1" if it.get("toggleable") else "0"}">'
                f'  <span class="ha-lbl-wrap"><span class="ha-ico">{ico}</span><span class="ha-lbl">{_esc(it["label"])}</span></span>'
                f'  <span class="{badge_cls}" data-ha-val="1">{_esc(val_txt)}</span>'
                f'</div>'
            )
        return f'<div class="w-ha">{"".join(rows)}</div>'

    if widget.type == "ha_camera":
        if data.get("error"):
            return f'<div class="empty-msg">{_esc(data["error"])}</div>'
        uri = data.get("data_uri") or ""
        if not uri:
            return f'<div class="empty-msg">{_esc(data.get("empty_hint", "Select a camera in the Inspector."))}</div>'
        fit = "contain" if data.get("fit") == "contain" else "cover"
        cam_lbl = (
            widget.title.strip()
            or str(data.get("friendly_name") or "").strip()
            or str(widget.settings.get("entity_id", "")).split(".", 1)[-1].replace("_", " ").title()
        )
        lbl_html = f'<span class="hacam-name"><span class="hacam-dot" aria-hidden="true"></span>{_esc(cam_lbl)}</span>' if cam_lbl else ""
        ts_html = (
            f'<span class="hacam-ts">{_esc(data.get("captured_at", ""))}</span>'
            if data.get("show_timestamp") and data.get("captured_at")
            else ""
        )
        return (
            f'<div class="w-hacam">'
            f'  <img class="hacam-img" src="{uri}" alt="{_esc(cam_lbl or "Camera snapshot")}" style="object-fit:{fit};">'
            f'  {lbl_html}'
            f'  {ts_html}'
            f'</div>'
        )

    if widget.type == "battery":
        pct = data.get("battery_percent")
        charging = bool(data.get("charging"))
        ma = data.get("battery_current_ma")
        temp_f = data.get("battery_temp_f")
        reachable = data.get("reachable", pct is not None)
        b_style = str(widget.settings.get("style", "compact") or "compact").lower()
        show_pct = bool(widget.settings.get("show_percent", True))
        show_chg = bool(widget.settings.get("show_charging", True))
        show_det = bool(widget.settings.get("show_details", False))

        pct_num = max(0, min(100, int(pct))) if pct is not None else 0
        pct_str = f"{pct_num}%" if pct is not None else ("--" if reachable else "Off")
        fill_w = round((pct_num / 100.0) * 24.0, 1)
        bolt_svg = (
            '<path d="M16 5.5 L11.5 13 H15.2 L13.8 18.5 L19.2 11 H15.5 Z" fill="currentColor" stroke="none"/>'
            if (charging and show_chg)
            else ""
        )
        batt_svg = (
            '<svg class="batt-svg" viewBox="0 0 38 24" aria-hidden="true">'
            '  <rect x="2" y="4" width="30" height="16" rx="3" fill="none" stroke="currentColor" stroke-width="2.2"/>'
            '  <rect x="33" y="8.5" width="3" height="7" rx="1" fill="currentColor"/>'
            f'  <rect x="5" y="7" width="{fill_w}" height="10" rx="1.2" fill="currentColor" opacity="{"0.28" if (charging and show_chg) else "0.92"}"/>'
            f'  {bolt_svg}'
            '</svg>'
        )

        det_parts = []
        if show_chg and charging:
            det_parts.append("Charging")
        if show_det and ma is not None:
            det_parts.append(f"{'+' if ma > 0 else ''}{ma} mA")
        if show_det and temp_f is not None:
            det_parts.append(f"{temp_f}°F")
        det_html = f'<div class="batt-det">{_esc(" · ".join(det_parts))}</div>' if det_parts else ""

        if b_style == "card":
            return (
                f'<div class="w-batt w-batt-card">'
                f'  <div class="batt-card-top">{batt_svg}<span class="batt-big">{_esc(pct_str)}</span></div>'
                f'  <div class="batt-bar"><div class="batt-bar-fill" style="width:{pct_num}%;"></div></div>'
                f'  {det_html}'
                f'</div>'
            )
        if b_style == "icon_only":
            lbl_html = f'<span class="batt-pct">{_esc(pct_str)}</span>' if show_pct else ""
            return f'<div class="w-batt w-batt-icon">{batt_svg}{lbl_html}</div>'
        # compact (default)
        lbl_html = f'<span class="batt-pct">{_esc(pct_str)}</span>' if show_pct else ""
        return (
            f'<div class="w-batt w-batt-compact">'
            f'  <div class="batt-row">{batt_svg}{lbl_html}</div>'
            f'  {det_html}'
            f'</div>'
        )

    if widget.type == "status_bar":
        ctx = page_ctx or {}
        has_other_clock = bool(ctx.get("has_clock", False))
        page_idx = int(ctx.get("page_idx", 0))
        page_total = max(1, int(ctx.get("page_total", 1)))
        cfg_fl = ctx.get("fl_intensity")

        sb_style = str(widget.settings.get("style", "pill") or "pill").lower()
        show_batt = bool(widget.settings.get("show_battery", True))
        show_wifi = bool(widget.settings.get("show_wifi", True))
        show_page = bool(widget.settings.get("show_page", True))
        show_clk = bool(widget.settings.get("show_clock", True))
        show_fl = (not bool(ctx.get("is_tablet", False))) and bool(widget.settings.get("show_frontlight", True))
        show_upd = bool(widget.settings.get("show_updated", False))
        use_24h = bool(widget.settings.get("use_24h", False))

        left_items: List[str] = []
        right_items: List[str] = []

        # Smart Clock: shown ONLY on pages that do not already have a Clock widget
        if show_clk and not has_other_clock:
            t_str = now.strftime("%H:%M") if use_24h else now.strftime("%-I:%M %p")
            left_items.append(f'<span class="sb-item sb-time">{_esc(t_str)}</span>')

        # Page Name + subtle indicator dots
        if show_page:
            dots = ""
            if page_total > 1:
                max_dots = min(page_total, 8)
                dot_spans = "".join(
                    f'<span class="sb-dot{" sb-dot-on" if i == (page_idx % max_dots) else ""}"></span>'
                    for i in range(max_dots)
                )
                dots = f'<span class="sb-dots" aria-hidden="true">{dot_spans}</span>'
            left_items.append(f'<span class="sb-item sb-page"><span class="sb-pname">{_esc(page_name)}</span>{dots}</span>')

        # Last Updated timestamp
        if show_upd:
            u_str = now.strftime("%H:%M") if use_24h else now.strftime("%-I:%M")
            right_items.append(f'<span class="sb-item sb-upd">Upd {_esc(u_str)}</span>')

        # Frontlight %
        if show_fl:
            fl_raw = data.get("fl_intensity")
            if fl_raw is None:
                fl_raw = cfg_fl
            if fl_raw is not None:
                fl_pct = round(max(0, min(24, int(fl_raw))) / 24.0 * 100)
                fl_txt = "Off" if fl_pct == 0 else f"{fl_pct}%"
                bulb_svg = (
                    '<svg class="sb-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
                    '<path d="M9 18h6"/><path d="M10 22h4"/><path d="M12 2a7 7 0 0 0-4 12.7c.6.5 1 1.3 1 2.3h6c0-1 .4-1.8 1-2.3A7 7 0 0 0 12 2z"/></svg>'
                )
                right_items.append(f'<span class="sb-item">{bulb_svg}<span>{fl_txt}</span></span>')

        # Wi-Fi signal bars from live dBm
        if show_wifi:
            bars = wifi_signal_to_bars(data.get("wifi_signal_dbm"))
            wifi_svg = (
                '<svg class="sb-ico" viewBox="0 0 20 16" aria-hidden="true">'
                f'<rect x="1" y="11" width="3" height="4" rx="0.8" fill="currentColor" opacity="{"1" if bars >= 1 else "0.22"}"/>'
                f'<rect x="6" y="8" width="3" height="7" rx="0.8" fill="currentColor" opacity="{"1" if bars >= 2 else "0.22"}"/>'
                f'<rect x="11" y="5" width="3" height="10" rx="0.8" fill="currentColor" opacity="{"1" if bars >= 3 else "0.22"}"/>'
                f'<rect x="16" y="1" width="3" height="14" rx="0.8" fill="currentColor" opacity="{"1" if bars >= 4 else "0.22"}"/>'
                '</svg>'
            )
            right_items.append(f'<span class="sb-item" title="Wi-Fi">{wifi_svg}</span>')

        # Battery % + charging bolt
        if show_batt:
            pct = data.get("battery_percent")
            chg = bool(data.get("charging"))
            p_num = max(0, min(100, int(pct))) if pct is not None else 0
            p_str = f"{p_num}%" if pct is not None else "--"
            fw = round((p_num / 100.0) * 18.0, 1)
            bolt = '<path d="M13 3.5 L9.5 10 H12.5 L11.2 14.5 L15.5 8 H12.5 Z" fill="currentColor"/>' if chg else ""
            b_svg = (
                '<svg class="sb-batt-svg" viewBox="0 0 30 18" aria-hidden="true">'
                '<rect x="1.2" y="2.2" width="23.5" height="13.6" rx="2.4" fill="none" stroke="currentColor" stroke-width="1.9"/>'
                '<rect x="25.6" y="6" width="2.6" height="6" rx="0.9" fill="currentColor"/>'
                f'<rect x="3.8" y="4.8" width="{fw}" height="8.4" rx="1" fill="currentColor" opacity="{"0.28" if chg else "0.92"}"/>'
                f'{bolt}</svg>'
            )
            right_items.append(f'<span class="sb-item sb-batt">{b_svg}<span>{_esc(p_str)}</span></span>')
            if ctx.get("battery_save_stage") in ("low", "critical"):
                bs_lbl = "CRIT" if ctx.get("battery_save_stage") == "critical" else "ECO"
                right_items.append(f'<span class="sb-item sb-eco">{bs_lbl}</span>')

        cls = "w-sb w-sb-bar" if sb_style == "bar" else "w-sb w-sb-pill"
        sep = '<span class="sb-sep" aria-hidden="true">·</span>'
        pos = str(widget.settings.get("position", "top") or "top").lower()
        clear_l = int(ctx.get("hc_clear_bl" if pos == "bottom" else "hc_clear_tl", 0)) if sb_style == "bar" else 0
        clear_r = int(ctx.get("hc_clear_br" if pos == "bottom" else "hc_clear_tr", 0)) if sb_style == "bar" else 0
        pad_style = f' style="padding-left:{clear_l}px;padding-right:{clear_r}px;"' if (clear_l or clear_r) else ""
        if sb_style == "bar":
            return (
                f'<div class="{cls}"{pad_style}>'
                f'  <div class="sb-group">{sep.join(left_items)}</div>'
                f'  <div class="sb-group">{sep.join(right_items)}</div>'
                f'</div>'
            )
        all_items = left_items + right_items
        return f'<div class="{cls}"{pad_style}>{sep.join(all_items)}</div>'

    if widget.type == "kiosk_launcher":
        items = widget.settings.get("items") or []
        if not items:
            return '<div class="empty-msg">Add launcher buttons in the Inspector.</div>'
        layout = str(widget.settings.get("layout", "grid") or "grid").lower()
        cols = max(1, min(6, int(widget.settings.get("columns", 2) or 2)))
        btns = []
        for item in items:
            if not isinstance(item, dict):
                continue
            lbl = str(item.get("label") or "Open").strip()
            sub = str(item.get("subtitle") or "").strip()
            target_type = str(item.get("target_type") or "url").strip().lower()
            if target_type not in ("url", "android_app", "tablet_action"):
                target_type = "url"
            url = str(item.get("url") or "#").strip()
            pkg = str(item.get("package") or "").strip()
            t_action = str(item.get("tablet_action") or "").strip()
            icon = str(item.get("icon") or ("app_icon" if target_type == "android_app" else "home")).strip()
            accent_raw = str(item.get("accent") or "sky").strip().lower()
            accent_hex = _resolve_kiosk_hex(accent_raw) or "#38bdf8"
            accent_rgb = _hex_to_rgb_csv(accent_hex)
            app_icon_uri = ""
            if target_type == "android_app" and icon == "app_icon":
                raw_uri = str(item.get("icon_data_uri") or "").strip()
                if not raw_uri and pkg:
                    raw_uri = tablet_hub.get_app_icon(pkg)
                if raw_uri.startswith("data:image/png;base64,"):
                    app_icon_uri = raw_uri
            ico_inner = (
                f'<img class="kl-app-img" src="{_esc(app_icon_uri)}" alt="" style="width:100%;height:100%;object-fit:cover;border-radius:10px;display:block;">'
                if app_icon_uri
                else _kiosk_launcher_svg("grid" if icon == "app_icon" else icon)
            )
            ico_style = ' style="padding:0;overflow:hidden;background:transparent;border:none;"' if app_icon_uri else ""
            sub_html = f'<span class="kl-sub">{_esc(sub)}</span>' if sub else ""
            href_val = url if (target_type == "url" or (url and url != "#")) else "#"
            data_attrs = (
                f' data-kl-type="{_esc(target_type)}"'
                f' data-kl-url="{_esc(url)}"'
                + (f' data-kl-package="{_esc(pkg)}"' if pkg else "")
                + (f' data-kl-action="{_esc(t_action)}"' if t_action else "")
            )
            btns.append(
                f'<a class="kl-btn" href="{_esc(href_val)}"{data_attrs} style="--kl-acc:{accent_hex};--kl-acc-rgb:{accent_rgb};">'
                f'  <span class="kl-ico"{ico_style}>{ico_inner}</span>'
                f'  <span class="kl-text"><span class="kl-lbl">{_esc(lbl)}</span>{sub_html}</span>'
                f'  <span class="kl-chev" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 18 15 12 9 6"/></svg></span>'
                f'</a>'
            )
        style_attr = f' style="--kl-cols:{cols};"' if layout == "grid" else ""
        return f'<div class="w-kl w-kl-{_esc(layout)}"{style_attr}>{"".join(btns)}</div>'

    if widget.type == "kiosk_games":
        catalog = {
            "wordle": (
                "Daily Wordle",
                "5-letter word · AI hints",
                "#10b981",
                '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/><path d="M5.5 6.5h2M16.5 17.5h2"/></svg>',
            ),
            "connections": (
                "Connections",
                "4×4 groups · AI daily",
                "#8b5cf6",
                '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="7" cy="7" r="3"/><circle cx="17" cy="7" r="3"/><circle cx="7" cy="17" r="3"/><circle cx="17" cy="17" r="3"/><path d="M10 7h4M10 17h4M7 10v4M17 10v4"/></svg>',
            ),
            "2048": (
                "2048",
                "Slide & merge tiles",
                "#f59e0b",
                '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="3"/><path d="M12 3v18M3 12h18"/></svg>',
            ),
            "minesweeper": (
                "Minesweeper",
                "Logic grid · Flag mode",
                "#ef4444",
                '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="5"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M19.1 4.9 17 7M7 17l-2.1 2.1"/></svg>',
            ),
            "snake": (
                "Snake",
                "Classic arcade canvas",
                "#22c55e",
                '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 18h8a4 4 0 0 0 0-8H9a3 3 0 0 1 0-6h10"/><circle cx="19" cy="4" r="1.4" fill="currentColor"/></svg>',
            ),
            "brick_breaker": (
                "Brick Breaker",
                "Paddle & bricks arcade",
                "#38bdf8",
                '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="5" height="3" rx="1"/><rect x="9.5" y="4" width="5" height="3" rx="1"/><rect x="16" y="4" width="5" height="3" rx="1"/><circle cx="12" cy="13" r="2"/><path d="M7 19h10"/></svg>',
            ),
        }
        mode = str(widget.settings.get("mode", "hub") or "hub").lower()
        ai_flag = "1" if widget.settings.get("ai_enabled", True) is not False else "0"
        ai_diff = str(widget.settings.get("ai_difficulty", "standard") or "standard").lower()
        if ai_diff not in ("casual", "standard", "challenging"):
            ai_diff = "standard"
        kg_attrs = f'data-kg-ai="{ai_flag}" data-kg-diff="{ai_diff}"'
        if mode == "single":
            gid = str(widget.settings.get("game", "wordle") or "wordle").lower()
            if gid not in catalog:
                gid = "wordle"
            return (
                f'<div class="w-kl w-kg-single kg-inline-host" data-kg-inline="{gid}" {kg_attrs}></div>'
            )
        selected = widget.settings.get("games")
        if not isinstance(selected, list) or not selected:
            selected = list(catalog.keys())
        cols = max(1, min(6, int(widget.settings.get("columns", 3 if card_w >= 460 else 2) or 2)))
        large_cls = " kg-hub-large" if card_h >= 340 else ""
        tiles = []
        for gid in selected:
            gkey = str(gid or "").lower()
            if gkey not in catalog:
                continue
            lbl, sub, acc, ico = catalog[gkey]
            rgb = _hex_to_rgb_csv(acc)
            if large_cls:
                tiles.append(
                    f'<button type="button" class="kl-btn kg-tile kg-tile-lg" data-kg-game="{gkey}" {kg_attrs} style="--kl-acc:{acc};--kl-acc-rgb:{rgb};">'
                    f'  <span class="kl-ico kg-lg-ico">{ico}</span>'
                    f'  <span class="kl-text kg-lg-text"><span class="kl-lbl kg-lg-lbl">{_esc(lbl)}</span><span class="kl-sub kg-lg-sub kg-stat" data-kg-stat="{gkey}">{_esc(sub)}</span></span>'
                    f'  <span class="kg-play-pill kg-lg-pill">Play</span>'
                    f'</button>'
                )
            else:
                tiles.append(
                    f'<button type="button" class="kl-btn kg-tile" data-kg-game="{gkey}" {kg_attrs} style="--kl-acc:{acc};--kl-acc-rgb:{rgb};">'
                    f'  <span class="kl-ico">{ico}</span>'
                    f'  <span class="kl-text"><span class="kl-lbl">{_esc(lbl)}</span><span class="kl-sub kg-stat" data-kg-stat="{gkey}">{_esc(sub)}</span></span>'
                    f'  <span class="kl-chev" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 18 15 12 9 6"/></svg></span>'
                    f'</button>'
                )
        return f'<div class="w-kl w-kl-grid w-kg-hub{large_cls}" style="--kl-cols:{cols};">{"".join(tiles)}</div>'

    return ""


_PHOTO_BG_KINDS = {"uploaded", "bing", "nasa_apod", "artic", "met", "wikimedia", "xkcd", "rss_image"}
_PATTERN_BG_KINDS = {
    "mountain_layers",
    "bauhaus_geo",
    "wave_ribbons",
    "isometric_cubes",
    "sunburst_halftone",
    "circuit_minimal",
    "zen_ripples",
    "dots",
    "grid",
    "ruled",
    "hatch",
    "topo",
    "stars",
    "botanical",
    "mcm_bauhaus",
    "mcm_breezeblock",
    "mcm_walnut",
    "mcm_starburst",
}
_CURATED_BG_META: Dict[str, str] = {
    "great_wave": "Katsushika Hokusai — The Great Wave off Kanagawa (Wikimedia Commons, Public Domain)",
    "pine_ink": "Hasegawa Tōhaku — Pine Trees / Shōrin-zu byōbu (Wikimedia Commons, Public Domain)",
    "fuji_mist": "Katsushika Hokusai — Fine Wind, Clear Morning (Wikimedia Commons, Public Domain)",
    "tetons": "Ansel Adams — The Tetons and the Snake River, 1942 (Public Domain)",
    "yosemite": "Ansel Adams — National Archives Monochrome (Public Domain)",
    "celestial": "Planisphaerium Coeleste — Vintage Star Chart (Wikimedia Commons, Public Domain)",
    "haeckel_flora": "Ernst Haeckel — Filicinae Botanical Plate (Wikimedia Commons, Public Domain)",
}


def _render_pattern_bg_svg(kind: str, width: int, height: int) -> str:
    w, h = float(width), float(height)

    # --- 7 Full-Canvas Modern E-Ink Digital Art Backgrounds ---
    if kind == "mountain_layers":
        sun_x, sun_y, sun_r = w * 0.72, h * 0.24, min(w, h) * 0.13
        # 4 layered atmospheric ridge silhouettes + sun/moon disc + subtle rays
        layers = [
            (0.56, 0.10, [0.0, 0.14, 0.29, 0.44, 0.61, 0.78, 0.91, 1.0], [0.08, -0.05, 0.04, -0.09, 0.03, -0.06, 0.02, 0.06]),
            (0.66, 0.18, [0.0, 0.18, 0.35, 0.52, 0.68, 0.85, 1.0], [0.03, -0.07, 0.05, -0.06, 0.04, -0.08, 0.02]),
            (0.76, 0.28, [0.0, 0.15, 0.33, 0.49, 0.66, 0.82, 1.0], [-0.02, 0.04, -0.08, 0.03, -0.05, 0.05, -0.03]),
            (0.86, 0.42, [0.0, 0.22, 0.46, 0.71, 1.0], [0.04, -0.05, 0.03, -0.04, 0.05]),
        ]
        polys = []
        for base_y, op, xs, offs in layers:
            pts = " ".join(f"{x * w:.1f},{(base_y + dy) * h:.1f}" for x, dy in zip(xs, offs))
            polys.append(f'<polygon points="0,{h:.1f} {pts} {w:.1f},{h:.1f}" fill="currentColor" opacity="{op}"/>')
            polys.append(f'<polyline points="{pts}" fill="none" stroke="currentColor" stroke-width="1.2" opacity="{min(0.65, op + 0.18):.2f}"/>')
        return (
            f'<svg class="page-bg-svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" aria-hidden="true">'
            f'  <circle cx="{sun_x:.1f}" cy="{sun_y:.1f}" r="{sun_r * 1.45:.1f}" fill="none" stroke="currentColor" stroke-width="0.9" opacity="0.16"/>'
            f'  <circle cx="{sun_x:.1f}" cy="{sun_y:.1f}" r="{sun_r * 1.18:.1f}" fill="none" stroke="currentColor" stroke-width="1.1" opacity="0.24"/>'
            f'  <circle cx="{sun_x:.1f}" cy="{sun_y:.1f}" r="{sun_r:.1f}" fill="currentColor" opacity="0.14"/>'
            f'  {"".join(polys)}'
            f'</svg>'
        )

    if kind == "bauhaus_geo":
        u = min(w, h)
        return (
            f'<svg class="page-bg-svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" aria-hidden="true">'
            f'  <defs>'
            f'    <pattern id="bh-dots" width="12" height="12" patternUnits="userSpaceOnUse">'
            f'      <circle cx="6" cy="6" r="1.5" fill="currentColor" opacity="0.32"/>'
            f'    </pattern>'
            f'    <pattern id="bh-stripes" width="10" height="10" patternUnits="userSpaceOnUse" patternTransform="rotate(-45)">'
            f'      <line x1="0" y1="0" x2="0" y2="10" stroke="currentColor" stroke-width="2" opacity="0.22"/>'
            f'    </pattern>'
            f'  </defs>'
            f'  <line x1="{w * 0.28:.1f}" y1="0" x2="{w * 0.28:.1f}" y2="{h:.1f}" stroke="currentColor" stroke-width="1.4" opacity="0.24"/>'
            f'  <line x1="0" y1="{h * 0.64:.1f}" x2="{w:.1f}" y2="{h * 0.64:.1f}" stroke="currentColor" stroke-width="1.4" opacity="0.24"/>'
            f'  <circle cx="{w * 0.78:.1f}" cy="{h * 0.22:.1f}" r="{u * 0.28:.1f}" fill="url(#bh-dots)"/>'
            f'  <circle cx="{w * 0.78:.1f}" cy="{h * 0.22:.1f}" r="{u * 0.28:.1f}" fill="none" stroke="currentColor" stroke-width="2" opacity="0.32"/>'
            f'  <circle cx="{w * 0.28:.1f}" cy="{h * 0.64:.1f}" r="{u * 0.22:.1f}" fill="currentColor" opacity="0.12"/>'
            f'  <circle cx="{w * 0.28:.1f}" cy="{h * 0.64:.1f}" r="{u * 0.11:.1f}" fill="none" stroke="currentColor" stroke-width="2.5" opacity="0.38"/>'
            f'  <rect x="{w * 0.62:.1f}" y="{h * 0.64:.1f}" width="{w * 0.38:.1f}" height="{h * 0.36:.1f}" fill="url(#bh-stripes)"/>'
            f'  <path d="M 0,{h * 0.18:.1f} A {u * 0.26:.1f},{u * 0.26:.1f} 0 0 1 {u * 0.26:.1f},{h * 0.18 + u * 0.26:.1f} L 0,{h * 0.18 + u * 0.26:.1f} Z" fill="currentColor" opacity="0.14"/>'
            f'  <circle cx="{w * 0.56:.1f}" cy="{h * 0.48:.1f}" r="9" fill="currentColor" opacity="0.35"/>'
            f'</svg>'
        )

    if kind == "wave_ribbons":
        paths = []
        num_lines = 26
        steps = 28
        for i in range(num_lines):
            t = i / (num_lines - 1)
            base_y = h * (0.14 + t * 0.76)
            amp1 = h * (0.04 + 0.05 * math.sin(t * math.pi))
            amp2 = h * 0.025
            phase = t * 2.6
            pts = []
            for s in range(steps + 1):
                u = s / steps
                x = u * w
                y = base_y + amp1 * math.sin(u * math.pi * 2.2 + phase) + amp2 * math.cos(u * math.pi * 4.0 - phase)
                pts.append(f"{x:.1f},{y:.1f}")
            op = 0.14 + 0.28 * math.sin(t * math.pi)
            sw = 1.0 + 0.8 * math.sin(t * math.pi)
            paths.append(f'<polyline points="{" ".join(pts)}" fill="none" stroke="currentColor" stroke-width="{sw:.2f}" opacity="{op:.2f}"/>')
        return f'<svg class="page-bg-svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" aria-hidden="true">{"".join(paths)}</svg>'

    if kind == "isometric_cubes":
        defs = (
            '<pattern id="pbg" width="96" height="110.85" patternUnits="userSpaceOnUse">'
            '<g stroke="currentColor" stroke-width="1" stroke-linejoin="round">'
            '<polygon points="48,0 96,27.7 48,55.4 0,27.7" fill="currentColor" fill-opacity="0.06" stroke-opacity="0.28"/>'
            '<polygon points="0,27.7 48,55.4 48,110.85 0,83.1" fill="currentColor" fill-opacity="0.14" stroke-opacity="0.28"/>'
            '<polygon points="48,55.4 96,27.7 96,83.1 48,110.85" fill="currentColor" fill-opacity="0.24" stroke-opacity="0.28"/>'
            '</g></pattern>'
        )
        return (
            f'<svg class="page-bg-svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" aria-hidden="true">'
            f'<defs>{defs}</defs><rect width="{width}" height="{height}" fill="url(#pbg)"/></svg>'
        )

    if kind == "sunburst_halftone":
        cx, cy = w * 0.5, h * 0.44
        max_r = math.hypot(w, h) * 0.62
        dots = []
        spacing = 24
        y = spacing / 2
        while y < h:
            x = spacing / 2
            while x < w:
                dist = math.hypot(x - cx, y - cy)
                frac = max(0.0, 1.0 - dist / max_r)
                # Subtle wave modulation for risograph feel
                ang = math.atan2(y - cy, x - cx)
                ray = 0.75 + 0.25 * math.cos(ang * 12)
                r = 0.9 + (frac ** 1.4) * 5.2 * ray
                op = 0.10 + (frac ** 1.2) * 0.34
                dots.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.2f}" fill="currentColor" opacity="{op:.2f}"/>')
                x += spacing
            y += spacing
        return f'<svg class="page-bg-svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" aria-hidden="true">{"".join(dots)}</svg>'

    if kind == "circuit_minimal":
        defs = (
            '<pattern id="pbg" width="180" height="180" patternUnits="userSpaceOnUse">'
            '<g fill="none" stroke="currentColor" stroke-width="1.3" stroke-linecap="round" opacity="0.28">'
            '<path d="M0,36 L44,36 L68,60 L124,60"/>'
            '<path d="M0,120 L28,120 L52,96 L96,96 L120,120 L180,120"/>'
            '<path d="M68,0 L68,26 L92,50 L92,76"/>'
            '<path d="M144,0 L144,44 L164,64 L164,148 L144,168 L144,180"/>'
            '<path d="M24,180 L24,146 L46,124"/>'
            '<circle cx="124" cy="60" r="4" fill="currentColor"/>'
            '<circle cx="92" cy="76" r="3.5"/>'
            '<circle cx="46" cy="124" r="4" fill="currentColor"/>'
            '<circle cx="164" cy="96" r="3.5"/>'
            '<rect x="116" y="142" width="16" height="16" rx="2"/>'
            '</g></pattern>'
        )
        return (
            f'<svg class="page-bg-svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" aria-hidden="true">'
            f'<defs>{defs}</defs><rect width="{width}" height="{height}" fill="url(#pbg)"/></svg>'
        )

    if kind == "zen_ripples":
        rings = []
        centers = [(w * 0.26, h * 0.30, 14), (w * 0.78, h * 0.72, 16)]
        for cx, cy, count in centers:
            rings.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="14" fill="currentColor" opacity="0.22"/>')
            for i in range(1, count + 1):
                rad = 22 + i * 26
                op = max(0.08, 0.36 - i * 0.018)
                rings.append(
                    f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{rad}" fill="none" stroke="currentColor" stroke-width="1.15" opacity="{op:.2f}"/>'
                )
        return f'<svg class="page-bg-svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" aria-hidden="true">{"".join(rings)}</svg>'

    if kind == "dots":
        defs = (
            '<pattern id="pbg" width="24" height="24" patternUnits="userSpaceOnUse">'
            '<circle cx="12" cy="12" r="1.5" fill="currentColor" opacity="0.45"/>'
            '</pattern>'
        )
    elif kind == "grid":
        defs = (
            '<pattern id="pbg-sub" width="24" height="24" patternUnits="userSpaceOnUse">'
            '<path d="M 24 0 L 0 0 0 24" fill="none" stroke="currentColor" stroke-width="0.7" opacity="0.22"/>'
            '</pattern>'
            '<pattern id="pbg" width="96" height="96" patternUnits="userSpaceOnUse">'
            '<rect width="96" height="96" fill="url(#pbg-sub)"/>'
            '<path d="M 96 0 L 0 0 0 96" fill="none" stroke="currentColor" stroke-width="1.2" opacity="0.38"/>'
            '</pattern>'
        )
    elif kind == "ruled":
        defs = (
            '<pattern id="pbg" width="64" height="32" patternUnits="userSpaceOnUse">'
            '<line x1="0" y1="31.5" x2="64" y2="31.5" stroke="currentColor" stroke-width="0.9" opacity="0.32"/>'
            '</pattern>'
        )
    elif kind == "hatch":
        defs = (
            '<pattern id="pbg" width="16" height="16" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
            '<line x1="0" y1="0" x2="0" y2="16" stroke="currentColor" stroke-width="1" opacity="0.28"/>'
            '</pattern>'
        )
    elif kind == "topo":
        defs = (
            '<pattern id="pbg" width="240" height="240" patternUnits="userSpaceOnUse">'
            '<g fill="none" stroke="currentColor" stroke-width="1.1" opacity="0.32">'
            '<path d="M0,48 C60,18 120,78 180,48 C210,33 225,40 240,48"/>'
            '<path d="M0,96 C60,66 120,126 180,96 C210,81 225,88 240,96"/>'
            '<path d="M0,152 C60,122 120,182 180,152 C210,137 225,144 240,152"/>'
            '<path d="M0,204 C60,174 120,234 180,204 C210,189 225,196 240,204"/>'
            '<ellipse cx="76" cy="72" rx="30" ry="16" transform="rotate(-14 76 72)"/>'
            '<ellipse cx="76" cy="72" rx="14" ry="7" transform="rotate(-14 76 72)"/>'
            '<ellipse cx="176" cy="176" rx="32" ry="18" transform="rotate(16 176 176)"/>'
            '<ellipse cx="176" cy="176" rx="15" ry="8" transform="rotate(16 176 176)"/>'
            '</g></pattern>'
        )
    elif kind == "stars":
        defs = (
            '<pattern id="pbg" width="220" height="220" patternUnits="userSpaceOnUse">'
            '<g fill="currentColor" stroke="currentColor">'
            '<circle cx="28" cy="34" r="1.4" opacity="0.55" stroke="none"/>'
            '<circle cx="94" cy="22" r="1.1" opacity="0.45" stroke="none"/>'
            '<circle cx="168" cy="48" r="1.8" opacity="0.6" stroke="none"/>'
            '<circle cx="52" cy="112" r="1.2" opacity="0.5" stroke="none"/>'
            '<circle cx="136" cy="96" r="1.5" opacity="0.55" stroke="none"/>'
            '<circle cx="198" cy="134" r="1.1" opacity="0.45" stroke="none"/>'
            '<circle cx="34" cy="188" r="1.6" opacity="0.55" stroke="none"/>'
            '<circle cx="118" cy="176" r="1.2" opacity="0.5" stroke="none"/>'
            '<circle cx="182" cy="196" r="1.4" opacity="0.5" stroke="none"/>'
            '<path d="M74 62 L76 68 L82 70 L76 72 L74 78 L72 72 L66 70 L72 68 Z" opacity="0.55" stroke="none"/>'
            '<path d="M164 148 L165.5 152.5 L170 154 L165.5 155.5 L164 160 L162.5 155.5 L158 154 L162.5 152.5 Z" opacity="0.5" stroke="none"/>'
            '<line x1="28" y1="34" x2="74" y2="70" stroke-width="0.6" opacity="0.22"/>'
            '<line x1="74" y1="70" x2="136" y2="96" stroke-width="0.6" opacity="0.22"/>'
            '<line x1="136" y1="96" x2="168" y2="48" stroke-width="0.6" opacity="0.22"/>'
            '</g></pattern>'
        )
    elif kind == "botanical":
        defs = (
            '<pattern id="pbg" width="200" height="200" patternUnits="userSpaceOnUse">'
            '<g fill="none" stroke="currentColor" stroke-width="1.1" stroke-linecap="round" opacity="0.34">'
            '<path d="M40,180 C45,130 65,85 105,35"/>'
            '<path d="M52,148 C30,142 22,126 30,118 C42,122 50,134 52,148 Z"/>'
            '<path d="M62,124 C84,122 96,108 90,98 C76,100 66,110 62,124 Z"/>'
            '<path d="M74,96 C54,88 48,72 56,64 C68,70 74,82 74,96 Z"/>'
            '<path d="M88,70 C108,68 118,56 112,46 C98,48 90,58 88,70 Z"/>'
            '<path d="M160,185 C155,148 168,122 192,98"/>'
            '<path d="M162,155 C144,148 140,136 148,130 C158,135 162,144 162,155 Z"/>'
            '<path d="M172,132 C188,130 196,120 190,112 C180,114 174,122 172,132 Z"/>'
            '</g></pattern>'
        )
    elif kind == "mcm_bauhaus":
        w, h = width, height
        r_big = min(w, h) * 0.42
        return (
            f'<svg class="page-bg-svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" preserveAspectRatio="xMidYMid slice" aria-hidden="true">'
            f'  <g opacity="0.85">'
            f'    <path d="M0,{h} L0,{h - r_big:.0f} A{r_big:.0f},{r_big:.0f} 0 0 1 {r_big:.0f},{h} Z" fill="#D95D39" opacity="0.28"/>'
            f'    <circle cx="{w * 0.86:.0f}" cy="{h * 0.22:.0f}" r="{min(w, h) * 0.26:.0f}" fill="#DDA137" opacity="0.26"/>'
            f'    <path d="M{w * 0.68:.0f},{h} A{min(w, h) * 0.30:.0f},{min(w, h) * 0.30:.0f} 0 0 1 {w},{h * 0.56:.0f} L{w},{h} Z" fill="#2A6F72" opacity="0.25"/>'
            f'    <rect x="{w * 0.06:.0f}" y="{h * 0.08:.0f}" width="{w * 0.14:.0f}" height="{h * 0.025:.0f}" rx="2" fill="#606C38" opacity="0.34"/>'
            f'    <circle cx="{w * 0.23:.0f}" cy="{h * 0.092:.0f}" r="{min(w, h) * 0.024:.0f}" fill="#D95D39" opacity="0.40"/>'
            f'    <line x1="{w * 0.58:.0f}" y1="0" x2="{w * 0.58:.0f}" y2="{h}" stroke="currentColor" stroke-width="1.2" opacity="0.10"/>'
            f'    <line x1="0" y1="{h * 0.66:.0f}" x2="{w}" y2="{h * 0.66:.0f}" stroke="currentColor" stroke-width="1.2" opacity="0.10"/>'
            f'    <circle cx="{w * 0.58:.0f}" cy="{h * 0.66:.0f}" r="{min(w, h) * 0.09:.0f}" fill="none" stroke="#DDA137" stroke-width="2.5" opacity="0.32"/>'
            f'  </g>'
            f'</svg>'
        )
    elif kind == "mcm_breezeblock":
        defs = (
            '<pattern id="pbg" width="120" height="120" patternUnits="userSpaceOnUse">'
            '<g fill="none" stroke="currentColor" stroke-width="1.4" opacity="0.16">'
            '<rect x="4" y="4" width="112" height="112" rx="4"/>'
            '<path d="M60,12 L108,60 L60,108 L12,60 Z"/>'
            '<circle cx="60" cy="60" r="18" stroke="#D95D39" stroke-width="1.6" opacity="0.85"/>'
            '<line x1="60" y1="4" x2="60" y2="42"/>'
            '<line x1="60" y1="78" x2="60" y2="116"/>'
            '<line x1="4" y1="60" x2="42" y2="60"/>'
            '<line x1="78" y1="60" x2="116" y2="60"/>'
            '</g></pattern>'
        )
    elif kind == "mcm_walnut":
        defs = (
            '<pattern id="pbg" width="96" height="240" patternUnits="userSpaceOnUse">'
            '<rect x="0" y="0" width="22" height="240" fill="#5C3A21" opacity="0.22"/>'
            '<rect x="24" y="0" width="22" height="240" fill="#4A2E1A" opacity="0.28"/>'
            '<rect x="48" y="0" width="22" height="240" fill="#6B4423" opacity="0.20"/>'
            '<rect x="72" y="0" width="22" height="240" fill="#3E2514" opacity="0.26"/>'
            '<line x1="23" y1="0" x2="23" y2="240" stroke="#1C1917" stroke-width="2" opacity="0.30"/>'
            '<line x1="47" y1="0" x2="47" y2="240" stroke="#DDA137" stroke-width="1" opacity="0.24"/>'
            '<line x1="71" y1="0" x2="71" y2="240" stroke="#1C1917" stroke-width="2" opacity="0.30"/>'
            '<line x1="95" y1="0" x2="95" y2="240" stroke="#1C1917" stroke-width="2" opacity="0.30"/>'
            '</pattern>'
        )
    elif kind == "mcm_starburst":
        defs = (
            '<pattern id="pbg" width="260" height="260" patternUnits="userSpaceOnUse">'
            '<g transform="translate(70,70)" stroke="#DDA137" stroke-width="1.5" stroke-linecap="round" opacity="0.32">'
            '<line x1="0" y1="-34" x2="0" y2="34"/><line x1="-34" y1="0" x2="34" y2="0"/>'
            '<line x1="-22" y1="-22" x2="22" y2="22"/><line x1="-22" y1="22" x2="22" y2="-22"/>'
            '<circle cx="0" cy="0" r="4.5" fill="#D95D39" stroke="none"/>'
            '<circle cx="0" cy="-34" r="2.5" fill="#DDA137" stroke="none"/>'
            '<circle cx="0" cy="34" r="2.5" fill="#DDA137" stroke="none"/>'
            '<circle cx="-34" cy="0" r="2.5" fill="#DDA137" stroke="none"/>'
            '<circle cx="34" cy="0" r="2.5" fill="#DDA137" stroke="none"/>'
            '</g>'
            '<g transform="translate(195,185)" stroke="#2A6F72" stroke-width="1.4" stroke-linecap="round" opacity="0.30">'
            '<line x1="0" y1="-26" x2="0" y2="26"/><line x1="-26" y1="0" x2="26" y2="0"/>'
            '<line x1="-16" y1="-16" x2="16" y2="16"/><line x1="-16" y1="16" x2="16" y2="-16"/>'
            '<circle cx="0" cy="0" r="3.5" fill="#DDA137" stroke="none"/>'
            '</g>'
            '<path d="M185,48 Q208,60 222,42 Q204,70 218,92 Q196,74 185,48 Z" fill="#D95D39" opacity="0.22"/>'
            '<circle cx="56" cy="204" r="8" fill="none" stroke="#606C38" stroke-width="1.8" opacity="0.28"/>'
            '</pattern>'
        )
    else:
        return ""
    margin_rule = (
        f'<line x1="68" y1="0" x2="68" y2="{height}" stroke="currentColor" stroke-width="1.2" opacity="0.32"/>'
        if kind == "ruled"
        else ""
    )
    return (
        f'<svg class="page-bg-svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" aria-hidden="true">'
        f'<defs>{defs}</defs>'
        f'<rect width="{width}" height="{height}" fill="url(#pbg)"/>'
        f'{margin_rule}'
        f'</svg>'
    )


async def _fetch_page_background(
    bg: PageBackground,
    *,
    width: int,
    height: int,
    offline_mock: bool = False,
    bypass_cache: bool = False,
    config: Optional[DashboardConfig] = None,
    color: bool = False,
    page_id: str = "",
    page_index: int = 0,
    now_dt: Optional[datetime] = None,
) -> Dict[str, Any]:
    if bg.kind == "video":
        if not color or offline_mock:
            return {}
        vstore = VideoStore()
        vids = vstore.list_videos()
        if not vids:
            return {}
        chosen = None
        if bg.video_id:
            for v in vids:
                if v.get("id") == bg.video_id:
                    chosen = v
                    break
        if chosen is None:
            import random
            dt = now_dt or datetime.now()
            if bg.rotation == "refresh":
                chosen = random.choice(vids)
            else:
                rng = random.Random(f"clere-vid-{dt.year}-{dt.timetuple().tm_yday}")
                shuffled = list(vids)
                rng.shuffle(shuffled)
                slot = page_index if page_index >= 0 else abs(hash(page_id))
                chosen = shuffled[slot % len(shuffled)]
        vid_id = str(chosen["id"])
        poster_path = vstore.get_poster_path(vid_id)
        poster_data_uri = ""
        if poster_path is not None and poster_path.exists():
            try:
                poster_data_uri = "data:image/jpeg;base64," + base64.b64encode(poster_path.read_bytes()).decode("ascii")
            except Exception:
                poster_data_uri = ""
        return {
            "video_id": vid_id,
            "video_url": f"/dashboards/api/kiosk/video/{vid_id}",
            "poster_url": f"/dashboards/api/kiosk/video/{vid_id}/poster",
            "data_uri": poster_data_uri,
            "caption": str(chosen.get("name") or "") if bg.show_caption else "",
            "error": None,
        }
    if bg.kind in ("ai_art", "ai_weather_art", "ai_comic"):
        if offline_mock:
            return {}
        ai_cfg = getattr(config, "ai", None) if config else None
        ar = "4:3" if width > height else "3:4"
        # Strictly on-demand & non-blocking: reads cached art without firing API calls on page load
        return get_eink_art_cached(
            ai_cfg,
            bg.kind,
            prompt=bg.ai_prompt or "",
            aspect_ratio=ar,
        )
    if bg.kind in _CURATED_BG_META:
        img_path = Path(__file__).parent / "static_bgs" / f"{bg.kind}.jpg"
        if not img_path.exists():
            return {}
        cache_key = json.dumps(
            {"t": "__curated_bg__", "k": bg.kind, "fit": bg.fit, "d": bg.dither, "c": color, "sz": (width, height)},
            sort_keys=True,
        )
        now_mono = time.monotonic()
        if not bypass_cache and cache_key in _DATA_CACHE:
            ts, cached_val = _DATA_CACHE[cache_key]
            if (now_mono - ts) < _CACHE_TTL_SECONDS:
                return cached_val
        uri = image_bytes_to_eink_data_uri(
            img_path.read_bytes(),
            target_w=width,
            target_h=height,
            fit=bg.fit,
            dither=bg.dither,
            color=color,
        )
        res = {"data_uri": uri, "caption": _CURATED_BG_META[bg.kind] if bg.show_caption else "", "error": None}
        _DATA_CACHE[cache_key] = (now_mono, res)
        return res

    if bg.kind not in _PHOTO_BG_KINDS or offline_mock:
        return {}
    settings = {
        "source": bg.kind,
        "fit": bg.fit,
        "dither": bg.dither,
        "rotation": bg.rotation,
        "show_caption": bg.show_caption,
        "pinned_photo_id": bg.photo_id or "",
        "rss_feed_url": bg.rss_url or "",
        "_color": color,
    }
    cache_key = json.dumps(
        {"t": "__page_bg__", "s": settings, "sz": (width, height)},
        sort_keys=True,
        default=str,
    )
    now_mono = time.monotonic()
    if not bypass_cache and cache_key in _DATA_CACHE:
        ts, cached_val = _DATA_CACHE[cache_key]
        if (now_mono - ts) < _CACHE_TTL_SECONDS:
            return cached_val
    res = await fetch_photo(settings, target_w_px=width, target_h_px=height)
    if not res.get("error"):
        _DATA_CACHE[cache_key] = (now_mono, res)
    return res


def _render_page_bg_html(bg: PageBackground, bg_data: Dict[str, Any], width: int, height: int) -> str:
    if not bg or bg.kind == "none":
        return ""
    op = max(0.05, min(1.0, float(bg.opacity)))
    if bg.kind in _PATTERN_BG_KINDS:
        svg = _render_pattern_bg_svg(bg.kind, width, height)
        if not svg:
            return ""
        blur = max(0, min(8, int(bg.blur_px)))
        flt = f"filter:blur({blur}px);" if blur > 0 else ""
        return f'<div class="page-bg page-bg-pattern" data-bg-kind="{_esc(bg.kind)}" style="opacity:{op:.2f};{flt}">{svg}</div>'
    if bg.kind == "video":
        vurl = bg_data.get("video_url")
        if not vurl:
            return ""
        purl = bg_data.get("poster_url") or ""
        br = max(0.4, min(1.8, float(bg.brightness)))
        blur = max(0, min(8, int(bg.blur_px)))
        fit = bg.fit if bg.fit in ("cover", "contain") else "cover"
        flt = f"brightness({br:.2f})" + (f" blur({blur}px)" if blur > 0 else "")
        bleed = f"position:absolute;inset:-{blur * 2 + 4}px;width:calc(100% + {(blur * 2 + 4) * 2}px);height:calc(100% + {(blur * 2 + 4) * 2}px);" if blur > 0 else ""
        cap = (
            f'<div class="page-bg-cap">{_esc(bg_data["caption"])}</div>'
            if bg.show_caption and bg_data.get("caption")
            else ""
        )
        poster_attr = f' poster="{_esc(purl)}"' if purl else ""
        return (
            f'<div class="page-bg page-bg-video-wrap" data-bg-kind="video">'
            f'  <video class="page-bg-video" src="{_esc(vurl)}"{poster_attr} autoplay loop muted playsinline preload="metadata" style="{bleed}object-fit:{fit};opacity:{op:.2f};filter:{flt};"></video>'
            f'  {cap}'
            f'</div>'
        )
    if bg.kind in _PHOTO_BG_KINDS or bg.kind in _CURATED_BG_META or bg.kind in ("ai_art", "ai_weather_art", "ai_comic"):
        uri = bg_data.get("data_uri")
        if not uri:
            return ""
        br = max(0.4, min(1.8, float(bg.brightness)))
        blur = max(0, min(8, int(bg.blur_px)))
        fit = bg.fit if bg.fit in ("cover", "contain") else "cover"
        flt = f"brightness({br:.2f})" + (f" blur({blur}px)" if blur > 0 else "")
        bleed = f"position:absolute;inset:-{blur * 2 + 4}px;width:calc(100% + {(blur * 2 + 4) * 2}px);height:calc(100% + {(blur * 2 + 4) * 2}px);" if blur > 0 else ""
        cap = (
            f'<div class="page-bg-cap">{_esc(bg_data["caption"])}</div>'
            if bg.show_caption and bg_data.get("caption")
            else ""
        )
        return (
            f'<div class="page-bg page-bg-photo" data-bg-kind="{_esc(bg.kind)}">'
            f'  <img class="page-bg-img" src="{uri}" style="{bleed}object-fit:{fit};opacity:{op:.2f};filter:{flt};" alt="">'
            f'  {cap}'
            f'</div>'
        )
    return ""


def phys_to_logical(px: int, py: int, config: DashboardConfig) -> tuple[float, float]:
    """Convert physical 758x1024 Kindle touch coordinates into logical canvas (lx, ly)."""
    phys_w = config.display.width
    phys_h = config.display.height
    orient = config.display.orientation
    if orient == "landscape_cw":
        # Physical (phys_w - ly, lx) -> Logical (py, phys_w - px)
        return float(py), float(phys_w - px)
    if orient == "landscape_ccw":
        # Physical (ly, phys_h - lx) -> Logical (phys_h - py, px)
        return float(phys_h - py), float(px)
    return float(px), float(py)


def _render_overlay_html(overlay: Optional[Dict[str, Any]], width: int, height: int) -> str:
    if not overlay:
        return ""
    otype = overlay.get("type")
    if otype == "battery_critical":
        batt = overlay.get("battery_percent")
        batt_str = f"{int(batt)}%" if batt is not None else "Low"
        entered_at = _esc(overlay.get("entered_at") or "")
        ts_line = f'<div class="ko-foot">Paused at {entered_at} · Wi-Fi &amp; Frontlight Off</div>' if entered_at else '<div class="ko-foot">Wi-Fi &amp; Frontlight Off</div>'
        batt_svg = (
            '<svg width="72" height="44" viewBox="0 0 30 18" aria-hidden="true" style="margin:0 auto 12px;display:block;">'
            '<rect x="1.2" y="2.2" width="23.5" height="13.6" rx="2.4" fill="none" stroke="currentColor" stroke-width="1.8"/>'
            '<rect x="25.6" y="6" width="2.6" height="6" rx="0.9" fill="currentColor"/>'
            '<rect x="3.8" y="4.8" width="3.2" height="8.4" rx="0.8" fill="currentColor"/>'
            '</svg>'
        )
        return (
            '<div class="kindle-overlay">'
            '  <div class="ko-card" style="max-width:520px;text-align:center;padding:34px 28px;">'
            f'    {batt_svg}'
            '    <div class="ko-eyebrow" style="margin-bottom:6px;">CRITICAL BATTERY SAVE</div>'
            f'    <h1 class="ko-title" style="margin:0 0 10px;">Battery at {_esc(batt_str)}</h1>'
            '    <p class="ko-body" style="text-align:center;margin:0 0 18px;">'
            '      Updates are paused and Wi-Fi is turned off to preserve remaining charge. '
            '      Plug in USB power to resume the dashboard automatically.'
            '    </p>'
            f'    {ts_line}'
            '  </div>'
            '</div>'
        )
    if otype == "stock_detail":
        det = overlay.get("detail") or {}
        sym = _esc(det.get("symbol") or overlay.get("symbol") or "STOCK")
        name = _esc(det.get("name") or "")
        exch = _esc(det.get("exchange") or "")
        rk = str(overlay.get("range") or det.get("range") or "1d")
        r_lbl = _esc(det.get("range_label") or "Today")
        price = float(det.get("price") or 0.0)
        delta = float(det.get("delta") or 0.0)
        pct = float(det.get("pct") or 0.0)
        sign = "+" if pct >= 0 else ""
        arrow = "▲" if pct >= 0 else "▼"
        p_fmt = f"${price:,.2f}" if price < 10000 else f"${price:,.0f}"
        d_fmt = f"{sign}${abs(delta):,.2f}" if abs(delta) < 1000 else f"{sign}${abs(delta):,.0f}"

        def _fmt_num(v: Any) -> str:
            if v is None:
                return "—"
            fv = float(v)
            return f"${fv:,.2f}" if fv < 10000 else f"${fv:,.0f}"

        def _fmt_vol(v: Any) -> str:
            if v is None:
                return "—"
            fv = float(v)
            if fv >= 1_000_000_000:
                return f"{fv / 1_000_000_000:.2f}B"
            if fv >= 1_000_000:
                return f"{fv / 1_000_000:.2f}M"
            if fv >= 1_000:
                return f"{fv / 1_000:.1f}K"
            return f"{int(fv):,}"

        hist = det.get("history") or []
        hist_x = det.get("history_x")
        prev_c = det.get("prev_close") if rk == "1d" else None
        chart_svg = ""
        if len(hist) >= 2:
            cw, ch = 760, 185
            all_v = list(hist) + ([float(prev_c)] if prev_c is not None else [])
            lo, hi = min(all_v), max(all_v)
            span = (hi - lo) or 1.0
            use_fx = bool(hist_x and len(hist_x) == len(hist))
            pts = []
            for idx_p, v in enumerate(hist):
                fx = max(0.0, min(1.0, float(hist_x[idx_p]))) if use_fx else (idx_p / (len(hist) - 1))
                x = 10 + fx * (cw - 20)
                y = (ch - 30) - ((v - lo) / span) * (ch - 52)
                pts.append((x, y))
            poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in pts)
            fx0 = pts[0][0]
            lx, ly = pts[-1]
            area = f"{fx0:.1f},{ch - 26} {poly} {lx:.1f},{ch - 26}"
            ref_svg = ""
            if prev_c is not None:
                ry = (ch - 30) - ((float(prev_c) - lo) / span) * (ch - 52)
                ref_svg = f'<line x1="10" y1="{ry:.1f}" x2="{cw - 10}" y2="{ry:.1f}" stroke="currentColor" stroke-width="1.5" stroke-dasharray="5 4" opacity="0.45"/>'
            hi_lbl = _esc(_fmt_num(hi))
            lo_lbl = _esc(_fmt_num(lo))
            s_lbl = _esc(det.get("start_label") or "")
            e_lbl = _esc(det.get("end_label") or "")
            chart_svg = (
                f'<svg class="ko-stk-svg" viewBox="0 0 {cw} {ch}" aria-hidden="true">'
                f'  <line x1="10" y1="18" x2="{cw - 10}" y2="18" stroke="currentColor" stroke-width="0.9" opacity="0.18"/>'
                f'  <line x1="10" y1="{ch - 26}" x2="{cw - 10}" y2="{ch - 26}" stroke="currentColor" stroke-width="0.9" opacity="0.22"/>'
                f'  {ref_svg}'
                f'  <polygon points="{area}" fill="currentColor" opacity="0.12"/>'
                f'  <polyline fill="none" stroke="currentColor" stroke-width="3.0" stroke-linejoin="round" stroke-linecap="round" points="{poly}"/>'
                f'  <circle cx="{lx:.1f}" cy="{ly:.1f}" r="5.5" fill="currentColor"/>'
                f'  <text x="12" y="14" font-size="14" font-weight="700" fill="currentColor" opacity="0.78">{hi_lbl}</text>'
                f'  <text x="12" y="{ch - 30}" font-size="14" font-weight="700" fill="currentColor" opacity="0.78">{lo_lbl}</text>'
                f'  <text x="10" y="{ch - 6}" font-size="14" font-weight="700" fill="currentColor" opacity="0.72">{s_lbl}</text>'
                f'  <text x="{cw - 10}" y="{ch - 6}" text-anchor="end" font-size="14" font-weight="700" fill="currentColor" opacity="0.72">{e_lbl}</text>'
                f'</svg>'
            )
        else:
            err_msg = _esc(det.get("error") or "Chart unavailable.")
            chart_svg = f'<div class="empty-msg" style="padding:36px 0;text-align:center;">{err_msg}</div>'

        tf_btns = "".join(
            f'<div class="ko-seg{" ko-active" if rk == k else ""}">{lbl}</div>'
            for k, lbl in [("1d", "1D"), ("5d", "5D"), ("1mo", "1M"), ("6mo", "6M"), ("1y", "1Y")]
        )
        day_rng = f"{_fmt_num(det.get('day_low'))} – {_fmt_num(det.get('day_high'))}" if det.get("day_low") is not None else "—"
        w52_rng = f"{_fmt_num(det.get('low_52w'))} – {_fmt_num(det.get('high_52w'))}" if det.get("low_52w") is not None else "—"

        ai_ok = bool(overlay.get("ai_configured", False))
        ai_loading = bool(overlay.get("ai_loading", False))
        ai_bullets = overlay.get("ai_bullets") or []
        ai_err = overlay.get("ai_error") or ""
        ai_html = ""
        if ai_bullets:
            b_li = "".join(f"<li>{_esc(b)}</li>" for b in ai_bullets[:3])
            ai_html = f'<div class="ko-tldr-box ko-stk-ai"><div class="ko-tldr-lbl">Today\'s Move (AI)</div><ul class="ko-tldr-list">{b_li}</ul></div>'
        elif ai_loading:
            ai_html = '<div class="ko-tldr-box ko-stk-ai"><div class="ko-tldr-lbl">Analyzing Today\'s Move…</div></div>'
        elif ai_ok and ai_err:
            ai_html = f'<div class="ko-loc">{_esc(ai_err)}</div>'

        eyebrow = f"{sym} · {name}" if (name and name.upper() != sym) else sym
        if exch:
            eyebrow = f"{eyebrow} ({exch})"
        return (
            '<div class="kindle-overlay">'
            '  <div class="ko-card ko-stock">'
            '    <div class="ko-hdr">'
            f'      <span class="ko-eyebrow">{eyebrow}</span>'
            '      <span class="ko-close-btn">✕ Close</span>'
            '    </div>'
            '    <div class="ko-stk-hero">'
            f'      <span class="ko-stk-price">{p_fmt}</span>'
            f'      <span class="ko-stk-chg">{arrow} {d_fmt} ({sign}{pct:.2f}%)</span>'
            f'      <span class="ko-stk-rng">{r_lbl}</span>'
            '    </div>'
            f'    <div class="ko-stk-chart">{chart_svg}</div>'
            f'    <div class="ko-seg-row">{tf_btns}</div>'
            '    <div class="ko-stk-stats">'
            f'      <div><span class="k">Prev Close</span><strong>{_esc(_fmt_num(det.get("prev_close")))}</strong></div>'
            f'      <div><span class="k">Day Range</span><strong>{_esc(day_rng)}</strong></div>'
            f'      <div><span class="k">52W Range</span><strong>{_esc(w52_rng)}</strong></div>'
            f'      <div><span class="k">Volume</span><strong>{_esc(_fmt_vol(det.get("volume")))}</strong></div>'
            '    </div>'
            f'    {ai_html}'
            '  </div>'
            '</div>'
        )
    if otype == "article":
        src = _esc(overlay.get("source") or "Headline")
        title = _esc(overlay.get("title") or "")
        summary = _esc(overlay.get("summary") or "No summary text available in this RSS feed.")
        tldr = overlay.get("ai_bullets") or []
        tldr_err = overlay.get("ai_error") or ""
        ai_ok = bool(overlay.get("ai_configured", False))
        ai_loading = bool(overlay.get("ai_loading", False))
        tldr_btn = (
            '<span class="ko-close-btn">AI TL;DR</span>'
            if (ai_ok and not tldr and not ai_loading)
            else ""
        )
        if tldr:
            b_html = "".join(f'<li>{_esc(b)}</li>' for b in tldr[:3])
            body_html = f'<div class="ko-tldr-box"><div class="ko-tldr-lbl">AI TL;DR</div><ul class="ko-tldr-list">{b_html}</ul></div>'
        elif ai_loading:
            body_html = (
                f'<p class="ko-body">{summary}</p>'
                '<div class="ko-tldr-box"><div class="ko-tldr-lbl">Generating AI Summary…</div></div>'
            )
        elif tldr_err:
            body_html = f'<p class="ko-body">{summary}</p><div class="ko-loc">{_esc(tldr_err)}</div>'
        else:
            body_html = f'<p class="ko-body">{summary}</p>'
        art_url = str(overlay.get("url") or "").strip()
        qr_svg = ""
        if art_url:
            try:
                qr_svg = str(generate_qrcode_svg({"mode": "url", "text": art_url}).get("svg") or "")
            except Exception:
                qr_svg = ""
        qr_html = (
            '<div class="ko-qr-handoff">'
            f'  <div class="ko-qr-box">{qr_svg}</div>'
            '  <div class="ko-qr-meta">'
            '    <div class="ko-qr-title">Read full article on your phone</div>'
            '    <div class="ko-qr-sub">Scan with your camera to open the full story.</div>'
            '  </div>'
            '</div>'
            if qr_svg
            else ""
        )
        return (
            '<div class="kindle-overlay">'
            '  <div class="ko-card ko-article">'
            '    <div class="ko-hdr">'
            f'      <span class="ko-eyebrow">{src}</span>'
            '      <div class="cam-fs-acts">'
            f'        {tldr_btn}'
            '        <span class="ko-close-btn">✕ Close</span>'
            '      </div>'
            '    </div>'
            f'    <h1 class="ko-title">{title}</h1>'
            f'    {body_html}'
            f'    {qr_html}'
            '    <div class="ko-foot">Tap anywhere to close</div>'
            '  </div>'
            '</div>'
        )
    if otype == "settings":
        fl = int(overlay.get("fl_intensity", 0))
        fl_pct = round((fl / 24.0) * 100)
        theme = overlay.get("theme", "light")
        fl_levels = [(0, "0%"), (6, "25%"), (12, "50%"), (18, "75%"), (24, "100%")]
        fl_btns = "".join(
            f'<div class="ko-seg{" ko-active" if abs(fl - val) <= 2 else ""}">{lbl}</div>'
            for val, lbl in fl_levels
        )
        theme_btns = "".join(
            f'<div class="ko-seg{" ko-active" if theme == val else ""}">{lbl}</div>'
            for val, lbl in [("light", "Light"), ("dark", "Dark"), ("auto", "Auto")]
        )
        return (
            '<div class="kindle-overlay">'
            '  <div class="ko-card ko-settings">'
            '    <div class="ko-hdr">'
            '      <span class="ko-hdr-title">KINDLE QUICK SETTINGS</span>'
            '      <span class="ko-close-btn">✕ Close</span>'
            '    </div>'
            f'    <div class="ko-section-lbl">Frontlight ({fl_pct}% · {fl}/24)</div>'
            f'    <div class="ko-row ko-row-5">{fl_btns}</div>'
            '    <div class="ko-section-lbl">E-Ink Theme (Synced to Studio)</div>'
            f'    <div class="ko-row ko-row-3">{theme_btns}</div>'
            '    <div class="ko-section-lbl">Actions</div>'
            '    <div class="ko-row ko-row-2">'
            '      <div class="ko-act-btn">Refresh Now</div>'
            '      <div class="ko-act-btn">Deep Clean Screen</div>'
            '    </div>'
            '    <div class="ko-row ko-row-1">'
            '      <div class="ko-act-btn ko-danger">Exit to Kindle UI</div>'
            '    </div>'
            '  </div>'
            '</div>'
        )
    if otype == "page_picker":
        items = overlay.get("items") or []
        p_idx = int(overlay.get("picker_page", 0))
        p_tot = max(1, int(overlay.get("total_picker_pages", 1)))
        total_enabled = int(overlay.get("total_enabled", len(items)))
        sub_txt = (
            f"Page {p_idx + 1} of {p_tot} · {total_enabled} pages"
            if p_tot > 1
            else f"{total_enabled} page{'s' if total_enabled != 1 else ''}"
        )
        tiles_html = []
        for it in items[:4]:
            is_cur = bool(it.get("is_current"))
            thumb_uri = it.get("thumb_uri")
            name = _esc(it.get("name") or "Untitled")
            wc = int(it.get("widget_count", 0))
            if thumb_uri:
                thumb_inner = f'<img class="pp-thumb" src="{_esc(thumb_uri)}" alt="{name}">'
            else:
                thumb_inner = (
                    f'<div class="pp-placeholder">'
                    f'  <div class="pp-ph-name">{name}</div>'
                    f'  <div class="pp-ph-sub">{wc} widget{"s" if wc != 1 else ""}</div>'
                    f'</div>'
                )
            badge = '<span class="pp-badge">CURRENT</span>' if is_cur else ""
            tiles_html.append(
                f'<div class="pp-tile{" pp-current" if is_cur else ""}">'
                f'  <div class="pp-thumb-wrap">{thumb_inner}</div>'
                f'  <div class="pp-foot">'
                f'    <span class="pp-name">{name}</span>'
                f'    {badge}'
                f'  </div>'
                f'</div>'
            )
        # Pad empty slots so grid stays strictly 2x2 aligned
        while len(tiles_html) < 4:
            tiles_html.append('<div class="pp-tile pp-empty" aria-hidden="true"></div>')
        pager_html = ""
        if p_tot > 1:
            prev_cls = "pp-nav-btn pp-disabled" if p_idx <= 0 else "pp-nav-btn"
            next_cls = "pp-nav-btn pp-disabled" if p_idx >= (p_tot - 1) else "pp-nav-btn"
            dots = "".join(
                f'<span class="pp-dot{" pp-dot-on" if i == p_idx else ""}"></span>'
                for i in range(p_tot)
            )
            pager_html = (
                '<div class="pp-pager">'
                f'  <div class="{prev_cls}">&#9664; Previous</div>'
                f'  <div class="pp-dots" aria-hidden="true">{dots}</div>'
                f'  <div class="{next_cls}">Next &#9654;</div>'
                '</div>'
            )
        return (
            '<div class="pp-screen">'
            '  <div class="pp-hdr">'
            '    <div class="pp-hdr-left">'
            '      <div class="pp-title">Select Page</div>'
            f'      <div class="pp-sub">{_esc(sub_txt)}</div>'
            '    </div>'
            '    <div class="pp-close">✕ Close</div>'
            '  </div>'
            f'  <div class="pp-grid">{"".join(tiles_html)}</div>'
            f'  {pager_html}'
            '</div>'
        )
    if otype == "camera":
        title = _esc(overlay.get("title") or "Camera")
        ts = _esc(overlay.get("updated") or "")
        data_uri = overlay.get("data_uri") or ""
        img_html = (
            f'<img class="cam-fs-img" src="{_esc(data_uri)}" alt="{title}">'
            if data_uri
            else '<div class="empty-msg">Snapshot unavailable. Tap Refresh to retry.</div>'
        )
        return (
            '<div class="cam-fs-screen">'
            '  <div class="cam-fs-hdr">'
            '    <div class="pp-hdr-left">'
            f'      <div class="pp-title">{title}</div>'
            f'      {f"<div class=\'pp-sub\'>{ts}</div>" if ts else ""}'
            '    </div>'
            '    <div class="cam-fs-acts">'
            '      <div class="pp-close">&#8635; Refresh</div>'
            '      <div class="pp-close">✕ Close</div>'
            '    </div>'
            '  </div>'
            f'  <div class="cam-fs-body">{img_html}</div>'
            '</div>'
        )
    if otype == "calendar_event":
        day_lbl = _esc(overlay.get("day") or "Upcoming Event")
        t_start = _esc(overlay.get("time") or "")
        t_end = _esc(overlay.get("end_time") or "")
        when = f"{day_lbl} · {t_start}" + (f" – {t_end}" if t_end else "")
        title = _esc(overlay.get("summary") or "Untitled Event")
        loc = _esc(overlay.get("location") or "")
        desc = _esc(overlay.get("description") or "No additional notes for this event.")
        loc_html = f'<div class="ko-loc"><strong>Location:</strong> {loc}</div>' if loc else ""
        return (
            '<div class="kindle-overlay">'
            '  <div class="ko-card ko-article">'
            f'    <div class="ko-eyebrow">{when}</div>'
            f'    <h1 class="ko-title">{title}</h1>'
            f'    {loc_html}'
            f'    <p class="ko-body">{desc}</p>'
            '    <div class="ko-foot">Tap anywhere to close</div>'
            '  </div>'
            '</div>'
        )
    if otype == "weather_detail":
        loc = _esc(overlay.get("location") or "Weather")
        temp = _esc(overlay.get("temp", "--"))
        unit = _esc(overlay.get("unit_sym", "°F"))
        cond = _esc(overlay.get("condition") or "")
        feels = _esc(overlay.get("feels_like", "--"))
        hum = _esc(overlay.get("humidity", "--"))
        wind = _esc(overlay.get("wind", "--"))
        wind_sym = _esc(overlay.get("wind_sym", "mph"))
        icon_svg = get_weather_svg(str(overlay.get("icon") or "cloud"))
        rows = []
        for day in (overlay.get("forecast") or [])[:7]:
            d_svg = get_weather_svg(str(day.get("icon") or "cloud"))
            pr = f'{day["precip"]}%' if day.get("precip", 0) >= 10 else "—"
            rows.append(
                '<div class="ko-wx-row">'
                f'  <span class="ko-wx-day">{_esc(day.get("day", ""))}</span>'
                f'  <span class="ko-wx-ico">{d_svg}</span>'
                f'  <span class="ko-wx-pr">{_esc(pr)}</span>'
                f'  <span class="ko-wx-hi"><strong>{day.get("high", "--")}°</strong> / {day.get("low", "--")}°</span>'
                '</div>'
            )
        return (
            '<div class="kindle-overlay">'
            '  <div class="ko-card ko-weather">'
            '    <div class="ko-hdr">'
            f'      <span class="ko-hdr-title">{loc}</span>'
            '      <span class="ko-close-btn">✕ Close</span>'
            '    </div>'
            '    <div class="ko-wx-hero">'
            f'      <div class="ko-wx-hero-ico">{icon_svg}</div>'
            '      <div>'
            f'        <div class="ko-wx-hero-temp">{temp}{unit} <span class="ko-wx-hero-cond">{cond}</span></div>'
            f'        <div class="ko-wx-hero-meta">Feels {feels}{unit} · Humidity {hum}% · Wind {wind} {wind_sym}</div>'
            '      </div>'
            '    </div>'
            f'    <div class="ko-wx-list">{"".join(rows)}</div>'
            '    <div class="ko-foot">Tap anywhere to close</div>'
            '  </div>'
            '</div>'
        )
    if otype == "ai_art_confirm":
        has_cached = bool(overlay.get("has_cached", False))
        src_kind = str(overlay.get("source") or "ai_art")
        mode_labels = {
            "ai_art": "AI Custom E-Ink Art",
            "ai_weather_art": "AI Weather-Reactive Art",
            "ai_comic": "AI Daily Editorial Comic",
        }
        mode_label = mode_labels.get(src_kind, "AI Artwork")
        prompt_snip = str(overlay.get("prompt") or "").strip()
        if len(prompt_snip) > 96:
            prompt_snip = prompt_snip[:93].rstrip() + "…"
        heading = "Regenerate AI Artwork?" if has_cached else "Generate AI Artwork?"
        confirm_lbl = "Regenerate" if has_cached else "Generate"
        detail_html = f'<div class="ko-confirm-meta">{_esc(mode_label)}</div>'
        if prompt_snip:
            detail_html += f'<div class="ko-confirm-prompt">“{_esc(prompt_snip)}”</div>'
        return (
            '<div class="kindle-overlay">'
            '  <div class="ko-card ko-confirm">'
            '    <div class="ko-hdr">'
            '      <span class="ko-eyebrow">AI ARTWORK</span>'
            '      <span class="ko-close-btn">✕ Close</span>'
            '    </div>'
            '    <div class="ko-confirm-body">'
            f'      <div class="ko-confirm-title">{_esc(heading)}</div>'
            f'      {detail_html}'
            '      <div class="ko-confirm-note">Uses 1 Gemini image API call and runs in the background so you can navigate away.</div>'
            '    </div>'
            '    <div class="ko-confirm-acts">'
            '      <div class="ko-confirm-btn">Cancel</div>'
            f'      <div class="ko-confirm-btn ko-confirm-primary">{_esc(confirm_lbl)}</div>'
            '    </div>'
            '  </div>'
            '</div>'
        )
    if otype == "month_calendar":
        year = int(overlay.get("year") or datetime.now().year)
        month = max(1, min(12, int(overlay.get("month") or datetime.now().month)))
        today_iso = str(overlay.get("today_iso") or "")
        is_cur_month = bool(overlay.get("is_current_month", False))
        month_title = datetime(year, month, 1).strftime("%B %Y")
        weeks = pycal.Calendar(firstweekday=6).monthdatescalendar(year, month)
        dow_hdr = "".join(f'<div class="mc-dow">{d}</div>' for d in ("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"))
        cells = []
        for wk in weeks:
            for d in wk:
                in_m = d.month == month
                is_today = d.isoformat() == today_iso
                cls = "mc-cell"
                if not in_m:
                    cls += " mc-out"
                if is_today:
                    cls += " mc-today"
                cells.append(f'<div class="{cls}"><span class="mc-num">{d.day}</span></div>')
        today_btn = "" if is_cur_month else '<span class="ko-close-btn">Today</span>'
        return (
            '<div class="kindle-overlay">'
            '  <div class="ko-card ko-calendar">'
            '    <div class="ko-hdr">'
            f'      <span class="ko-hdr-title">{_esc(month_title)}</span>'
            '      <div class="cam-fs-acts">'
            f'        {today_btn}'
            '        <span class="ko-close-btn">✕ Close</span>'
            '      </div>'
            '    </div>'
            '    <div class="mc-wrap">'
            f'      <div class="mc-dow-row">{dow_hdr}</div>'
            f'      <div class="mc-grid" style="grid-template-rows:repeat({len(weeks)}, 1fr);">{"".join(cells)}</div>'
            '    </div>'
            '    <div class="pp-pager">'
            '      <div class="pp-nav-btn">&#9664; Prev Month</div>'
            f'      <div class="pp-sub">{_esc(month_title)}</div>'
            '      <div class="pp-nav-btn">Next Month &#9654;</div>'
            '    </div>'
            '  </div>'
            '</div>'
        )
    return ""


_HOT_CORNER_ICONS: Dict[str, str] = {
    "open_settings": '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.09a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.09a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
    "open_page_chooser": '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
    "next_page": '<polyline points="9 5 16 12 9 19"/>',
    "prev_page": '<polyline points="15 5 8 12 15 19"/>',
    "cycle_frontlight": '<path d="M9 18h6"/><path d="M10 22h4"/><path d="M12 2a7 7 0 0 0-4 12.7V17h8v-2.3A7 7 0 0 0 12 2z"/>',
    "refresh": '<polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/>',
    "toggle_theme": '<circle cx="12" cy="12" r="9"/><path d="M12 3a9 9 0 0 1 0 18z" fill="currentColor" stroke="none"/>',
    "cycle_orientation": '<rect x="5" y="3" width="14" height="18" rx="2"/><path d="M9 12a3 3 0 1 0 3-3"/><polyline points="12 6 12 9 15 9"/>',
    "jump_watchface": '<circle cx="12" cy="12" r="9"/><polyline points="12 7 12 12 15.5 14"/>',
    "exit_dashboard": '<path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"/><polyline points="16 17 21 12 16 7"/><line x1="21" y1="12" x2="9" y2="12"/>',
}


def _render_hot_corner_indicators_html(config: DashboardConfig, overlay: Optional[Dict[str, Any]]) -> str:
    g = config.gestures
    if not g.enabled or not g.show_hot_corner_indicators or overlay:
        return ""
    sz = max(10, min(32, int(g.hot_corner_icon_size_px)))
    inset = max(4, min(60, int(g.hot_corner_inset_px)))
    corners = [
        ("tl", f"top:{inset}px;left:{inset}px;", g.hot_corner_tl),
        ("tr", f"top:{inset}px;right:{inset}px;", g.hot_corner_tr),
        ("bl", f"bottom:{inset}px;left:{inset}px;", g.hot_corner_bl),
        ("br", f"bottom:{inset}px;right:{inset}px;", g.hot_corner_br),
    ]
    parts = []
    cur_theme = str(config.display.theme or "auto").lower()
    for pos, pos_style, act in corners:
        if not act or act == "disabled":
            continue
        if act == "toggle_theme":
            if cur_theme == "light":
                inner = '<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.93 4.93l1.41 1.41m11.32 11.32 1.41 1.41M2 12h2m16 0h2M4.93 19.07l1.41-1.41m11.32-11.32 1.41-1.41"/>'
            elif cur_theme == "dark":
                inner = '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>'
            else:
                inner = '<circle cx="12" cy="12" r="9"/><path d="M12 3a9 9 0 0 1 0 18z" fill="currentColor" stroke="none"/>'
        else:
            inner = _HOT_CORNER_ICONS.get(act, '<circle cx="12" cy="12" r="4"/>')
        svg = (
            f'<svg viewBox="0 0 24 24" width="{sz}" height="{sz}" fill="none" '
            f'stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
            f'{inner}</svg>'
        )
        parts.append(
            f'<div class="hc-dot hc-{pos}" style="width:{sz}px;height:{sz}px;{pos_style}" aria-hidden="true">{svg}</div>'
        )
    return "".join(parts)


def _ambient_gradient_for_hour(hour: int, is_dark: bool) -> str:
    if not is_dark:
        if 5 <= hour < 10:
            return "radial-gradient(ellipse at 18% 12%, #fde68a 0%, #bfdbfe 48%, #e2e8f0 100%)"
        if 10 <= hour < 17:
            return "radial-gradient(ellipse at 20% 10%, #bae6fd 0%, #e0f2fe 50%, #f1f5f9 100%)"
        return "radial-gradient(ellipse at 80% 15%, #fed7aa 0%, #ddd6fe 52%, #e2e8f0 100%)"
    if 5 <= hour < 9:
        return "radial-gradient(ellipse at 18% 14%, #4338ca 0%, #1e1b4b 45%, #0f172a 100%)"
    if 9 <= hour < 17:
        return "radial-gradient(ellipse at 22% 10%, #0369a1 0%, #0f172a 52%, #020617 100%)"
    if 17 <= hour < 21:
        return "radial-gradient(ellipse at 78% 18%, #7c2d12 0%, #1e1b4b 48%, #090d1a 100%)"
    return "radial-gradient(ellipse at 25% 15%, #1e293b 0%, #0f172a 55%, #020617 100%)"


async def build_dashboard_html(
    config: DashboardConfig,
    page: PageConfig,
    *,
    mode: str = "eink",
    offline_mock: bool = False,
    bypass_cache: bool = False,
    scroll_offsets: Optional[Dict[str, int]] = None,
    theme_override: Optional[str] = None,
    overlay: Optional[Dict[str, Any]] = None,
    photo_offsets: Optional[Dict[str, int]] = None,
    quote_offsets: Optional[Dict[str, int]] = None,
    ai_offsets: Optional[Dict[str, int]] = None,
    challenge_revealed: Optional[Dict[str, bool]] = None,
    ha_pulses: Optional[Dict[str, str]] = None,
    battery_save_stage: str = "off",
    viewport_width: Optional[int] = None,
    viewport_height: Optional[int] = None,
    dpr: float = 1.0,
    color_eink: bool = False,
    device_id: Optional[str] = None,
) -> str:
    is_tablet = mode == "tablet"
    offsets = scroll_offsets or {}
    p_offsets = photo_offsets or {}
    q_offsets = quote_offsets or {}
    a_offsets = ai_offsets or {}
    c_revealed = challenge_revealed or {}
    tz = ZoneInfo(config.schedule.timezone or "America/New_York")
    now = datetime.now(tz)

    ui_scale = 1.0
    eff_dpr = max(1.0, min(3.0, float(dpr or 1.0)))
    if is_tablet:
        ref_w = max(320, int(config.tablet_display.width))
        ref_h = max(320, int(config.tablet_display.height))
        if viewport_width and viewport_height:
            width = max(320, min(3840, int(viewport_width)))
            height = max(320, min(2160, int(viewport_height)))
            if (height > width) != (ref_h > ref_w):
                ref_w, ref_h = ref_h, ref_w
            ui_scale = max(0.42, min(1.5, min(width / float(ref_w), height / float(ref_h))))
        else:
            width = ref_w
            height = ref_h
    elif config.display.orientation in ("landscape_cw", "landscape_ccw"):
        width = config.display.height
        height = config.display.width
    else:
        width = config.display.width
        height = config.display.height

    bg_w = int(round(width * eff_dpr)) if is_tablet else width
    bg_h = int(round(height * eff_dpr)) if is_tablet else height
    eff_bg = page.background.model_copy(update={"dither": False}) if is_tablet else page.background
    src_pages_bg = (config.tablet_pages or config.pages) if is_tablet else config.pages
    enabled_pages_bg = [p for p in src_pages_bg if p.enabled] or src_pages_bg
    bg_page_idx = next((i for i, p in enumerate(enabled_pages_bg) if p.id == page.id), 0)
    bg_task = _fetch_page_background(
        eff_bg,
        width=bg_w,
        height=bg_h,
        offline_mock=offline_mock,
        bypass_cache=bypass_cache,
        config=config,
        color=is_tablet,
        page_id=page.id,
        page_index=bg_page_idx,
        now_dt=now,
    )
    widget_tasks = []
    for w in page.widgets:
        if (
            (w.type == "photo" and (p_offsets.get(w.id) or is_tablet))
            or (w.type == "ha_camera" and is_tablet)
            or (w.type in ("battery", "status_bar") and is_tablet)
            or (w.type == "quote" and q_offsets.get(w.id))
            or (w.type in ("ai_briefing", "ai_prompt") and a_offsets.get(w.id))
        ):
            w_copy = w.model_copy(deep=True)
            if w.type == "photo":
                if p_offsets.get(w.id):
                    w_copy.settings["_tap_offset"] = int(p_offsets[w.id])
                if is_tablet:
                    w_copy.settings["_color"] = True
            elif w.type == "ha_camera" and is_tablet:
                w_copy.settings["_color"] = True
            elif w.type in ("battery", "status_bar") and is_tablet:
                w_copy.settings["_tablet_mode"] = True
                if device_id:
                    w_copy.settings["_device_id"] = device_id
            elif w.type == "quote":
                w_copy.settings["_quote_offset"] = int(q_offsets[w.id])
            elif w.type in ("ai_briefing", "ai_prompt"):
                w_copy.settings["_ai_offset"] = int(a_offsets[w.id])
            widget_tasks.append(
                _fetch_widget_data(
                    w_copy,
                    config.schedule.timezone,
                    offline_mock=offline_mock,
                    bypass_cache=bypass_cache,
                    global_location=config.location,
                    global_ha=config.home_assistant,
                    kindle_ip=config.display.kindle_ip,
                    config=config,
                )
            )
        else:
            widget_tasks.append(
                _fetch_widget_data(
                    w,
                    config.schedule.timezone,
                    offline_mock=offline_mock,
                    bypass_cache=bypass_cache,
                    global_location=config.location,
                    global_ha=config.home_assistant,
                    kindle_ip=config.display.kindle_ip,
                    config=config,
                )
            )
    has_page_sb = bool(getattr(page, "status_bar", None) and page.status_bar.enabled)
    has_widget_sb = any(w.type == "status_bar" for w in page.widgets)
    page_sb_task = (
        (
            _fetch_tablet_device_telemetry(device_id, config, config.home_assistant, force_refresh=bypass_cache)
            if is_tablet
            else get_cached_kindle_status(config.display.kindle_ip, force_refresh=bypass_cache)
        )
        if (has_page_sb and not has_widget_sb and not offline_mock)
        else None
    )
    all_tasks = [bg_task, *widget_tasks]
    if page_sb_task is not None:
        all_tasks.append(page_sb_task)
    all_res = await asyncio.gather(*all_tasks)
    bg_data = all_res[0]
    results = all_res[1:1 + len(widget_tasks)]
    page_sb_data = (
        all_res[-1]
        if page_sb_task is not None
        else {"reachable": True, "battery_percent": 84, "charging": False, "wifi_signal_dbm": -58, "fl_intensity": config.display.kindle_fl_intensity}
    )
    page_bg_html = _render_page_bg_html(eff_bg, bg_data, width, height)
    bg_thumb = _get_bg_thumb(str(bg_data.get("data_uri") or "")) if is_tablet else None
    is_mcm = False
    is_antique = False
    is_orchard = False
    is_sys_theme = False
    if is_tablet:
        t_theme = page.theme or config.tablet_display.theme
        is_mcm = t_theme in ("mcm_light", "mcm_dark", "mcm_auto")
        is_antique = t_theme == "antique_os"
        is_orchard = t_theme == "orchard_os"
        if theme_override in ("light", "dark"):
            is_dark = theme_override == "dark"
        elif t_theme in ("light", "glass_light", "mcm_light", "antique_os", "orchard_os"):
            is_dark = False
        elif t_theme in ("dark", "ambient_dark", "mcm_dark"):
            is_dark = True
        elif t_theme in ("auto", "ambient_auto", "mcm_auto"):
            is_sys_theme = True
            is_dark = now.hour < 7 or now.hour >= 19
        else:
            is_dark = now.hour < 7 or now.hour >= 19
    else:
        is_dark = False
    overlay_html = "" if is_tablet else _render_overlay_html(overlay, width, height)
    hot_corners_html = "" if is_tablet else _render_hot_corner_indicators_html(config, overlay)
    pad = max(6, int(round(config.tablet_display.padding_px * ui_scale))) if is_tablet else config.display.padding_px
    gap = max(6, int(round(config.tablet_display.gap_px * ui_scale))) if is_tablet else config.display.gap_px
    sb_h_px = max(24, int(round(46 * ui_scale))) if is_tablet else 46
    base_font_px = round(15.0 * ui_scale, 2) if is_tablet else 15.0
    card_radius_px = max(10, int(round(22 * ui_scale)))
    card_pad_v = max(8, int(round(18 * ui_scale)))
    card_pad_h = max(10, int(round(22 * ui_scale)))
    has_sb_top = (has_page_sb and not has_widget_sb and page.status_bar.position != "bottom") or any(
        w.type == "status_bar" and str(w.settings.get("position", "top") or "top").lower() != "bottom"
        for w in page.widgets
    )
    has_sb_bot = (has_page_sb and not has_widget_sb and page.status_bar.position == "bottom") or any(
        w.type == "status_bar" and str(w.settings.get("position", "top") or "top").lower() == "bottom"
        for w in page.widgets
    )
    sb_reserve = sb_h_px + (gap / 2.0)  # + card half_gap = exact widget gap below/above status bar
    pad_top = max(float(pad), sb_reserve) if has_sb_top else float(pad)
    pad_bottom = max(float(pad), sb_reserve) if has_sb_bot else float(pad)
    inner_w = max(100, width - 2 * pad)
    inner_h = max(100, int(round(height - pad_top - pad_bottom)))
    half_gap = gap / 2.0

    g = config.gestures
    hc_on = bool(g.enabled and g.show_hot_corner_indicators and not overlay)
    hc_edge = max(4, min(60, int(g.hot_corner_inset_px))) + max(10, min(32, int(g.hot_corner_icon_size_px))) + 10
    card_outer_x = 12  # status bar is flush to outer canvas edge; only card horizontal padding applies
    hc_pad = max(0, int(round(hc_edge - card_outer_x)))

    src_pages = (config.tablet_pages or config.pages) if is_tablet else config.pages
    enabled_pages = [p for p in src_pages if p.enabled] or src_pages
    cur_p_idx = next((i for i, p in enumerate(enabled_pages) if p.id == page.id), 0)
    page_ctx = {
        "has_clock": any(w.type == "clock" for w in page.widgets),
        "challenge_revealed": c_revealed,
        "page_idx": cur_p_idx,
        "page_total": len(enabled_pages),
        "is_tablet": is_tablet,
        "ui_scale": ui_scale,
        "fl_intensity": None if is_tablet else config.display.kindle_fl_intensity,
        "battery_save_stage": battery_save_stage,
        "hc_clear_tl": hc_pad if (hc_on and g.hot_corner_tl != "disabled") else 0,
        "hc_clear_tr": hc_pad if (hc_on and g.hot_corner_tr != "disabled") else 0,
        "hc_clear_bl": hc_pad if (hc_on and g.hot_corner_bl != "disabled") else 0,
        "hc_clear_br": hc_pad if (hc_on and g.hot_corner_br != "disabled") else 0,
    }

    cards_html = []
    for widget, data in zip(page.widgets, results):
        xp, yp, wp, hp = widget_rect_pct(widget)
        card_w = max(40, int((wp / 100.0) * inner_w - gap))
        card_h = max(30, int((hp / 100.0) * inner_h - gap))
        compact = bool(widget.settings.get("compact")) or (
            wp <= 44.0 and hp <= 22.0 and widget.type != "clock"
        )
        border_cls = " card-bordered" if widget.show_border else " card-plain"
        eff_backdrop = widget.backdrop
        if eff_backdrop in ("solid", "glass") and widget.transparent_bg:
            eff_backdrop = "halo"
        backdrop_cls = f" card-bg-{eff_backdrop}"
        compact_cls = " card-compact" if compact else ""
        ah_cls = f" align-h-{widget.align_h}" if widget.align_h != "auto" else ""
        av_cls = f" align-v-{widget.align_v}" if widget.align_v != "auto" else ""
        is_auto = bool(widget.auto_scale) and abs(float(widget.font_scale) - 1.0) <= 0.01
        ref_cw = int(round(card_w / ui_scale)) if is_tablet else card_w
        ref_ch = int(round(card_h / ui_scale)) if is_tablet else card_h
        cb_w = max(40, ref_cw - (44 if is_tablet else 24))
        cb_h = max(30, ref_ch - (36 if is_tablet else 20) - (28 if widget.title.strip() else 0))
        cb_ar = cb_w / float(cb_h)
        resp_cls = ""
        if cb_h <= 155:
            resp_cls += " card-short"
        if cb_ar >= 1.65:
            resp_cls += " card-wide"
        if cb_ar >= 2.7 and cb_w >= 520:
            resp_cls += " card-ultrawide"
        if cb_ar >= 2.1 and cb_w >= 480:
            resp_cls += " card-wide-list"
        if cb_ar <= 0.9:
            resp_cls += " card-tall"
        eff_scale = compute_effective_scale(widget, ref_cw, ref_ch)
        if widget.type == "todos" and is_auto and data.get("items"):
            eff_scale = _compute_todo_auto_scale(
                data["items"],
                ref_cw,
                ref_ch,
                has_title=bool(widget.title.strip()),
                bordered=widget.show_border,
                compact=compact,
                fallback_scale=eff_scale,
            )
        rendered = _render_widget_body(
            widget,
            data,
            now,
            page.name,
            compact=compact,
            card_w=ref_cw,
            card_h=ref_ch,
            scroll_offset=int(offsets.get(widget.id, 0)),
            eff_scale=eff_scale,
            ha_pulses=ha_pulses,
            page_ctx=page_ctx,
        )
        if isinstance(rendered, tuple):
            body_html, scroll_pill = rendered
        else:
            body_html, scroll_pill = rendered, ""

        pill_html = f'<span class="scroll-pill">{_esc(scroll_pill)}</span>' if scroll_pill else ""
        if widget.title.strip():
            title_html = f'<div class="card-title card-title-row"><span>{_esc(widget.title)}</span>{pill_html}</div>'
        elif scroll_pill:
            title_html = f'<div class="card-title card-title-row"><span></span>{pill_html}</div>'
        else:
            title_html = ""
        sb_edge_cls = ""
        if widget.type == "status_bar":
            sb_pos = str(widget.settings.get("position", "top") or "top").lower()
            sb_layout = str(widget.settings.get("style", "bar") or "bar").lower()
            if sb_layout == "pill":
                sb_edge_cls = " card-sb-pill card-sb-pill-bottom" if sb_pos == "bottom" else " card-sb-pill card-sb-pill-top"
                pill_inset = 10 if is_tablet else 6
                pill_h = max(30, sb_h_px - (10 if is_tablet else 6))
                v_style = f"bottom: -{max(2, pad_bottom - pill_inset)}px;" if sb_pos == "bottom" else f"top: -{max(2, pad_top - pill_inset)}px;"
                style = (
                    f"left: 50%; transform: translateX(-50%); "
                    f"{v_style} "
                    f"width: max-content; max-width: calc(100% - 16px); "
                    f"height: {pill_h}px; "
                    f"z-index: {max(20, widget.z_index)}; "
                    f"--widget-scale: {eff_scale:.2f}; "
                    f"--card-cw: {card_w / 100.0:.3f}px; "
                    f"--card-ch: {card_h / 100.0:.3f}px; "
                    f"--card-cmin: {min(card_w, card_h) / 100.0:.3f}px; "
                    f"font-size: {eff_scale:.2f}em;"
                )
            else:
                sb_edge_cls = " card-sb-bottom" if sb_pos == "bottom" else " card-sb-top"
                v_style = f"bottom: -{pad_bottom}px;" if sb_pos == "bottom" else f"top: -{pad_top}px;"
                style = (
                    f"left: -{pad}px; "
                    f"{v_style} "
                    f"width: calc(100% + {2 * pad}px); "
                    f"height: {sb_h_px}px; "
                    f"z-index: {max(20, widget.z_index)}; "
                    f"--widget-scale: {eff_scale:.2f}; "
                    f"--card-cw: {card_w / 100.0:.3f}px; "
                    f"--card-ch: {card_h / 100.0:.3f}px; "
                    f"--card-cmin: {min(card_w, card_h) / 100.0:.3f}px; "
                    f"font-size: {eff_scale:.2f}em;"
                )
        else:
            style = (
                f"left: calc({xp:.4f}% + {half_gap:.1f}px); "
                f"top: calc({yp:.4f}% + {half_gap:.1f}px); "
                f"width: calc({wp:.4f}% - {gap}px); "
                f"height: calc({hp:.4f}% - {gap}px); "
                f"z-index: {widget.z_index}; "
                f"--widget-scale: {eff_scale:.2f}; "
                f"--card-cw: {card_w / 100.0:.3f}px; "
                f"--card-ch: {card_h / 100.0:.3f}px; "
                f"--card-cmin: {min(card_w, card_h) / 100.0:.3f}px; "
                f"font-size: {eff_scale:.2f}em;"
            )
        is_auto = bool(widget.auto_scale) and abs(float(widget.font_scale) - 1.0) <= 0.01
        color_cls = ""
        color_style = ""
        if is_tablet:
            acc_hex = _resolve_kiosk_hex(getattr(widget, "accent_color", ""))
            txt_hex = _resolve_kiosk_hex(getattr(widget, "text_color", ""))
            tint_mode = str(getattr(widget, "card_tint", "neutral") or "neutral")
            tint_a = max(0.05, min(1.0, float(getattr(widget, "tint_opacity", 0.42) or 0.42)))
            tint_a2 = round(tint_a * 0.55, 2)
            if acc_hex:
                color_cls += " card-has-accent"
                if tint_mode in ("tinted", "gradient"):
                    color_cls += f" card-tint-{tint_mode}"
                color_style += (
                    f" --w-accent: {acc_hex}; --w-accent-rgb: {_hex_to_rgb_csv(acc_hex)};"
                    f" --w-tint-a: {tint_a:.2f}; --w-tint-a2: {tint_a2:.2f};"
                )
            if txt_hex:
                color_cls += " card-custom-text"
                color_style += f" --w-text: {txt_hex}; color: {txt_hex};"
            else:
                auto_c_cls, surf_rgb = _compute_card_auto_contrast(
                    bg_thumb=bg_thumb,
                    xp=xp,
                    yp=yp,
                    wp=wp,
                    hp=hp,
                    is_dark=is_dark,
                    is_mcm=is_mcm,
                    eff_backdrop=eff_backdrop,
                    acc_hex=acc_hex,
                    tint_mode=tint_mode,
                    tint_a=tint_a,
                )
                color_cls += auto_c_cls
                color_style += f" --w-surface-rgb: {surf_rgb};"
        cards_html.append(
            f'<section class="card{border_cls}{backdrop_cls}{compact_cls}{ah_cls}{av_cls}{sb_edge_cls}{color_cls}{resp_cls}" data-widget-id="{_esc(widget.id)}" data-widget-type="{_esc(widget.type)}" data-auto-scale="{"1" if is_auto else "0"}" style="{style}{color_style}">'
            f'  {title_html}'
            f'  <div class="card-body">{body_html}</div>'
            f'</section>'
        )

    # Render page-level Status Bar if enabled (and no legacy status_bar widget is on this page)
    if has_page_sb and not has_widget_sb:
        sb = page.status_bar
        synth_w = WidgetConfig(
            id="__page_status_bar__",
            type="status_bar",
            title="",
            show_border=False,
            backdrop=sb.backdrop,
            settings=sb.model_dump(mode="json"),
        )
        sb_body = _render_widget_body(
            synth_w,
            page_sb_data,
            now,
            page.name,
            compact=False,
            card_w=width,
            card_h=sb_h_px,
            eff_scale=1.0,
            page_ctx=page_ctx,
        )
        if str(getattr(sb, "style", "bar") or "bar").lower() == "pill":
            sb_edge_cls = " card-sb-pill card-sb-pill-bottom" if sb.position == "bottom" else " card-sb-pill card-sb-pill-top"
            pill_inset = 10 if is_tablet else 6
            pill_h = max(30, sb_h_px - (10 if is_tablet else 6))
            v_style = f"bottom: -{max(2, pad_bottom - pill_inset)}px;" if sb.position == "bottom" else f"top: -{max(2, pad_top - pill_inset)}px;"
            sb_style = (
                f"left: 50%; transform: translateX(-50%); "
                f"{v_style} "
                f"width: max-content; max-width: calc(100% - 16px); "
                f"height: {pill_h}px; "
                f"z-index: 25; "
                f"--widget-scale: 1.00; "
                f"font-size: 1.00em;"
            )
        else:
            sb_edge_cls = " card-sb-bottom" if sb.position == "bottom" else " card-sb-top"
            v_style = f"bottom: -{pad_bottom}px;" if sb.position == "bottom" else f"top: -{pad_top}px;"
            sb_style = (
                f"left: -{pad}px; "
                f"{v_style} "
                f"width: calc(100% + {2 * pad}px); "
                f"height: {sb_h_px}px; "
                f"z-index: 25; "
                f"--widget-scale: 1.00; "
                f"font-size: 1.00em;"
            )
        sb_color_cls = ""
        sb_color_style = ""
        if is_tablet:
            sb_acc = _resolve_kiosk_hex(getattr(sb, "accent_color", ""))
            sb_tint = str(getattr(sb, "card_tint", "neutral") or "neutral")
            sb_tint_a = max(0.05, min(1.0, float(getattr(sb, "tint_opacity", 0.42) or 0.42)))
            sb_tint_a2 = round(sb_tint_a * 0.62, 2)
            if sb_acc and sb.backdrop not in ("transparent", "halo"):
                sb_color_cls += " card-has-accent"
                if sb_tint == "tinted":
                    sb_color_cls += " card-tint-tinted"
                sb_color_style += (
                    f" --w-accent: {sb_acc}; --w-accent-rgb: {_hex_to_rgb_csv(sb_acc)};"
                    f" --w-tint-a: {sb_tint_a:.2f}; --w-tint-a2: {sb_tint_a2:.2f};"
                )
            sb_txt = _resolve_kiosk_hex(getattr(sb, "text_color", ""))
            if sb_txt:
                sb_color_cls += " card-has-text-color"
                sb_color_style += f" --w-text-color: {sb_txt};"
        cards_html.append(
            f'<section class="card card-plain card-bg-{sb.backdrop}{sb_edge_cls}{sb_color_cls}" data-widget-id="__page_status_bar__" style="{sb_style}{sb_color_style}">'
            f'  <div class="card-body">{sb_body}</div>'
            f'</section>'
        )

    is_mcm = False
    is_antique = False
    is_orchard = False
    is_sys_theme = False
    if is_tablet:
        t_theme = page.theme or config.tablet_display.theme
        is_mcm = t_theme in ("mcm_light", "mcm_dark", "mcm_auto")
        is_antique = t_theme == "antique_os"
        is_orchard = t_theme == "orchard_os"
        if theme_override in ("light", "dark"):
            is_dark = theme_override == "dark"
        elif t_theme in ("light", "glass_light", "mcm_light", "antique_os", "orchard_os"):
            is_dark = False
        elif t_theme in ("dark", "ambient_dark", "mcm_dark"):
            is_dark = True
        elif t_theme in ("auto", "ambient_auto", "mcm_auto"):
            is_sys_theme = True
            is_dark = now.hour < 7 or now.hour >= 19
        else:
            is_dark = now.hour < 7 or now.hour >= 19
        ambient_dark_bg = _ambient_gradient_for_hour(now.hour, True)
        ambient_light_bg = _ambient_gradient_for_hour(now.hour, False)
        style_cls = (
            " style-mcm"
            if is_mcm
            else " style-antique"
            if is_antique
            else " style-orchard"
            if is_orchard
            else ""
        )
        sys_cls = " theme-system" if is_sys_theme else ""
        body_theme_cls = f"device-tablet {'theme-dark' if is_dark else 'theme-light'}{style_cls}{sys_cls}"
    else:
        eff_theme = page.theme or config.display.theme
        eink_style_cls = ""
        if eff_theme == "orchard_os":
            eink_style_cls = " eink-orchard"
        elif eff_theme == "antique_os":
            eink_style_cls = " eink-antique"
        elif eff_theme == "broadsheet":
            eink_style_cls = " eink-broadsheet"
        if theme_override in ("light", "dark"):
            is_dark = theme_override == "dark"
        else:
            is_dark = eff_theme == "dark"
            if eff_theme == "auto":
                qh = config.schedule.quiet_hours
                if qh.enabled:
                    hr = now.hour
                    if qh.start_hour < qh.end_hour:
                        is_dark = qh.start_hour <= hr < qh.end_hour
                    elif qh.start_hour > qh.end_hour:
                        is_dark = hr >= qh.start_hour or hr < qh.end_hour
        ambient_dark_bg = "#0f172a"
        ambient_light_bg = "#e2e8f0"
        color_cls = " eink-color" if color_eink else ""
        body_theme_cls = f"{'theme-dark' if is_dark else 'theme-light'}{eink_style_cls}{color_cls}"

    mcm_font_link = (
        '<link rel="preconnect" href="https://fonts.googleapis.com">\n'
        '<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
        '<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@500;600;700&family=Jost:wght@400;500;600;700;800&display=swap" rel="stylesheet">\n'
        if is_mcm
        else ""
    )
    mcm_radius_px = max(6, int(round(12 * ui_scale)))

    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width={width}, initial-scale=1">
<title>{_esc(page.name)}</title>
{mcm_font_link}<style>
  *, *::before, *::after {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: {width}px;
    height: {height}px;
    overflow: hidden;
    background: #ffffff;
    color: #000000;
    font-family: "Liberation Sans", "Helvetica Neue", Arial, "DejaVu Sans", sans-serif;
    font-size: {base_font_px}px;
    line-height: 1.32;
    -webkit-font-smoothing: antialiased;
  }}
  .canvas {{
    width: {width}px;
    height: {height}px;
    padding: {pad_top}px {pad}px {pad_bottom}px {pad}px;
    position: relative;
  }}
  .canvas-stage {{
    position: relative;
    width: 100%;
    height: 100%;
    z-index: 1;
  }}
  .page-bg {{
    position: absolute;
    inset: 0;
    z-index: 0;
    pointer-events: none;
    overflow: hidden;
  }}
  .page-bg-svg {{
    width: 100%;
    height: 100%;
    display: block;
  }}
  .page-bg-img,
  .page-bg-video {{
    width: 100%;
    height: 100%;
    display: block;
  }}
  .page-bg-cap {{
    position: absolute;
    right: 8px;
    bottom: 6px;
    max-width: 75%;
    padding: 2px 7px;
    font-size: 10px;
    font-weight: 700;
    background: rgba(255, 255, 255, 0.82);
    color: #000000;
    border-radius: 3px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  body.theme-dark .page-bg-cap {{
    background: rgba(0, 0, 0, 0.78);
    color: #ffffff;
  }}
  .card {{
    position: absolute;
    display: flex;
    flex-direction: column;
    overflow: hidden;
    min-height: 0;
    min-width: 0;
  }}
  .card-bordered {{
    border: 2px solid #000000;
    border-radius: 6px;
    padding: 10px 12px;
    background: #ffffff;
  }}
  .card-plain {{
    padding: 2px 4px;
    background: #ffffff;
  }}
  .card-bg-solid {{
    background: #ffffff;
    color: #000000;
  }}
  .card-bg-scrim {{
    background: rgba(255, 255, 255, 0.72) !important;
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    border-radius: 14px;
    box-shadow: 0 0 18px 8px rgba(255, 255, 255, 0.65);
  }}
  .card-bg-glass {{
    background: linear-gradient(155deg, rgba(255, 255, 255, 0.84) 0%, rgba(238, 238, 238, 0.66) 100%) !important;
    backdrop-filter: blur(10px);
    -webkit-backdrop-filter: blur(10px);
    border-radius: 14px;
    padding: 10px 12px;
    box-shadow:
      inset 0 2px 0 rgba(255, 255, 255, 0.98),
      inset 0 -1px 0 rgba(0, 0, 0, 0.16),
      0 6px 16px rgba(0, 0, 0, 0.22);
  }}
  .card-bordered.card-bg-glass {{
    border: 1.5px solid rgba(0, 0, 0, 0.45) !important;
  }}
  .card-plain.card-bg-glass {{
    border: none !important;
  }}
  .card-bg-transparent {{
    background: transparent !important;
  }}
  .card-bg-halo {{
    background: transparent !important;
    text-shadow:
      -0.8px -0.8px 0 #fff,  0.8px -0.8px 0 #fff,
      -0.8px  0.8px 0 #fff,  0.8px  0.8px 0 #fff,
       0px   -1.1px 0 #fff,  0px    1.1px 0 #fff,
      -1.1px  0px   0 #fff,  1.1px  0px   0 #fff;
  }}
  .card-bg-halo svg {{
    filter: drop-shadow(0 0 1px #fff);
  }}
  .card-bg-inverted {{
    background: #000000 !important;
    color: #ffffff !important;
    border-color: #ffffff !important;
  }}
  .card-bg-inverted .card-title,
  .card-bg-inverted .w-clock,
  .card-bg-inverted .ed-date,
  .card-bg-inverted .wd-track,
  .card-bg-inverted .tz-chip,
  .card-bg-inverted .up-chip,
  .card-bg-inverted .cd-badge {{ border-color: #ffffff; }}
  .card-bg-inverted .wd-track {{ background: #000000; }}
  .card-bg-inverted .wd-fill {{ background: #ffffff; }}
  .card-bg-inverted .clock-meta,
  .card-bg-inverted .clock-subdate,
  .card-bg-inverted .wx-loc,
  .card-bg-inverted .wx-sub,
  .card-bg-inverted .comp-sub,
  .card-bg-inverted .empty-msg {{ color: #e2e2e2; }}
  .card-bg-inverted svg line,
  .card-bg-inverted svg path,
  .card-bg-inverted svg circle,
  .card-bg-inverted svg rect,
  .card-bg-inverted svg polyline {{ stroke: currentColor; }}

  /* E-Ink Dark Mode (white ink on black paper; photos remain un-inverted) */
  body.theme-dark {{
    background: #000000;
    color: #ffffff;
  }}
  body.theme-dark .card-bg-solid {{
    background: #000000;
    color: #ffffff;
  }}
  body.theme-dark .card-bordered,
  body.theme-dark .card-plain {{
    background: #000000;
    color: #ffffff;
    border-color: #ffffff;
  }}
  body.theme-dark .card-title,
  body.theme-dark .w-clock,
  body.theme-dark .ed-date,
  body.theme-dark .scroll-pill,
  body.theme-dark .feed-src,
  body.theme-dark .cd-badge,
  body.theme-dark .tz-chip,
  body.theme-dark .tz-diff,
  body.theme-dark .up-chip,
  body.theme-dark .wd-track {{ border-color: #ffffff; }}
  body.theme-dark .clock-meta,
  body.theme-dark .clock-subdate,
  body.theme-dark .vert-mm,
  body.theme-dark .wx-loc,
  body.theme-dark .wx-sub,
  body.theme-dark .wx-day-precip,
  body.theme-dark .comp-sub,
  body.theme-dark .hourly-meta,
  body.theme-dark .astro-sub,
  body.theme-dark .astro-grid .k,
  body.theme-dark .cd-date,
  body.theme-dark .up-ms,
  body.theme-dark .photo-cap,
  body.theme-dark .feed-summ,
  body.theme-dark .todo-done .todo-text,
  body.theme-dark .date-banner-meta,
  body.theme-dark .date-leaf-sub,
  body.theme-dark .date-min-day,
  body.theme-dark .date-min-yr,
  body.theme-dark .empty-msg {{ color: #d4d4d4; }}
  body.theme-dark .stk-err {{ color: #bbbbbb; }}
  body.theme-dark .cal-day-hdr {{ background: #262626; color: #ffffff; }}
  body.theme-dark .up-down {{ background: #262626; }}
  body.theme-dark .photo-frame {{ background: #000000; }}
  body.theme-dark .wc-word {{ color: #4a4a4a; }}
  body.theme-dark .wc-on {{ color: #ffffff; }}
  body.theme-dark .flip-tile {{ background: #141414; color: #ffffff; border: 2px solid #ffffff; }}
  body.theme-dark .flip-tile::after {{ background: #4a4a4a; }}
  body.theme-dark .date-leaf-hdr {{ background: #ffffff; color: #000000; }}
  body.theme-dark .wd-track {{ background: #000000; border-color: #ffffff; }}
  body.theme-dark .wd-fill {{ background: #ffffff; }}
  body.theme-dark .analog-svg circle[fill="#fff"] {{ fill: #000000; stroke: #ffffff; }}
  body.theme-dark .analog-svg line {{ stroke: #ffffff; }}
  body.theme-dark .analog-svg text {{ fill: #ffffff; }}
  body.theme-dark .analog-svg circle[fill="#000"] {{ fill: #ffffff; }}
  body.theme-dark .hourly-svg polyline,
  body.theme-dark .hourly-svg line {{ stroke: #ffffff; }}
  body.theme-dark .hourly-svg circle,
  body.theme-dark .hourly-svg text {{ fill: #ffffff; }}
  body.theme-dark .hourly-svg rect {{ fill: #444444; stroke: #cccccc; }}
  body.theme-dark .stk-sp polyline {{ stroke: #ffffff; }}
  body.theme-dark .card-bg-scrim {{
    background: rgba(0, 0, 0, 0.72) !important;
    box-shadow: 0 0 18px 8px rgba(0, 0, 0, 0.65);
  }}
  body.theme-dark .card-bg-glass {{
    background: linear-gradient(155deg, rgba(42, 42, 42, 0.82) 0%, rgba(10, 10, 10, 0.72) 100%) !important;
    box-shadow:
      inset 0 2px 0 rgba(255, 255, 255, 0.52),
      inset 0 -1px 0 rgba(0, 0, 0, 0.85),
      0 6px 16px rgba(0, 0, 0, 0.55);
  }}
  body.theme-dark .card-bordered.card-bg-glass {{
    border: 1.5px solid rgba(255, 255, 255, 0.62) !important;
  }}
  body.theme-dark .card-plain.card-bg-glass {{
    border: none !important;
  }}
  body.theme-dark .card-bg-halo {{
    background: transparent !important;
    text-shadow:
      -0.8px -0.8px 0 #000,  0.8px -0.8px 0 #000,
      -0.8px  0.8px 0 #000,  0.8px  0.8px 0 #000,
       0px   -1.1px 0 #000,  0px    1.1px 0 #000,
      -1.1px  0px   0 #000,  1.1px  0px   0 #000;
  }}
  body.theme-dark .card-bg-halo svg {{
    filter: drop-shadow(0 0 1px #000);
  }}
  body.theme-dark .card-bg-inverted {{
    background: #ffffff !important;
    color: #000000 !important;
    border-color: #000000 !important;
  }}
  body.theme-dark .card-bg-inverted .card-title,
  body.theme-dark .card-bg-inverted .w-clock,
  body.theme-dark .card-bg-inverted .wd-track,
  body.theme-dark .card-bg-inverted .tz-chip,
  body.theme-dark .card-bg-inverted .up-chip,
  body.theme-dark .card-bg-inverted .cd-badge {{ border-color: #000000; }}
  body.theme-dark .card-bg-inverted .wd-track {{ background: #ffffff; }}
  body.theme-dark .card-bg-inverted .wd-fill {{ background: #000000; }}
  body.theme-dark .card-bg-inverted .clock-meta,
  body.theme-dark .card-bg-inverted .clock-subdate,
  body.theme-dark .card-bg-inverted .comp-sub {{ color: #222222; }}
  .card-compact.card-bordered {{
    padding: 7px 9px;
  }}
  .card-title {{
    font-size: 12.5px;
    font-weight: 800;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    border-bottom: 1.5px solid #000000;
    padding-bottom: 4px;
    margin-bottom: 7px;
    flex-shrink: 0;
  }}
  .card-compact .card-title {{
    font-size: 11px;
    padding-bottom: 2px;
    margin-bottom: 4px;
  }}
  .card-body {{
    flex: 1;
    overflow: hidden;
    min-height: 0;
    container-type: size;
    display: flex;
    flex-direction: column;
  }}
  .card-body > * {{ width: 100%; }}
  /* Container-Query Responsive Reflow across Portrait, Landscape & HiDPI Cards */
  @container (max-width: 240px) {{
    .w-clock {{ flex-direction: column; justify-content: center; text-align: center; gap: 2px; }}
    .wx-top {{ flex-direction: column; align-items: flex-start; gap: 2px; }}
    .wx-days {{ gap: 4px; }}
    .stock-row {{ flex-wrap: wrap; gap: 4px; }}
    .cal-time {{ font-size: 0.82em; }}
  }}
  @container (max-height: 135px) {{
    .wx-days {{ display: none; }}
    .wx-top {{ align-items: center; }}
    .w-quote .quote-author {{ display: none; }}
    .feed-sub, .feed-summary {{ display: none; }}
  }}
  .empty-msg {{
    color: #333333;
    font-style: italic;
    font-size: 0.9em;
    padding-top: 4px;
  }}

  /* Date / Time Bar & Watchfaces (fill card cleanly without artificial small caps) */
  .w-clock {{
    display: flex;
    justify-content: space-between;
    align-items: center;
    height: 100%;
    gap: 10px;
    font-size: 15px;
    overflow: hidden;
  }}
  .clock-left {{ min-width: 0; flex: 1; overflow: hidden; }}
  .clock-date {{ font-size: clamp(13px, min(calc(min(4.6cqw, 44cqh) * var(--widget-scale, 1)), 6.8cqw, 68cqh), 52px); font-weight: 800; letter-spacing: -0.02em; line-height: 1.22; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
  .clock-meta {{ font-size: clamp(10px, min(calc(min(2.1cqw, 16cqh) * var(--widget-scale, 1)), 3.6cqw, 24cqh), 22px); color: #333; margin-top: 2px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
  .clock-time {{ font-size: clamp(18px, min(calc(min(6.2cqw, 48cqh) * var(--widget-scale, 1)), 11cqw, 80cqh), 96px); font-weight: 800; letter-spacing: -0.03em; white-space: nowrap; line-height: 1.06; flex-shrink: 0; }}
  .clock-time:only-child {{ font-size: clamp(18px, min(calc(min(10cqw, 48cqh) * var(--widget-scale, 1)), 22cqw, 88cqh), 240px); }}
  @container (max-aspect-ratio: 3 / 1) {{
    .w-clock {{
      flex-direction: column-reverse;
      justify-content: center;
      align-items: flex-start;
      gap: 6px;
    }}
    .clock-left {{
      flex: 0 0 auto;
      width: 100%;
    }}
    .clock-date {{
      font-size: clamp(13px, 4.4cqi, 28px) !important;
      white-space: normal;
      overflow: visible;
      text-overflow: clip;
    }}
    .clock-time {{
      font-size: clamp(28px, 13.5cqi, 84px) !important;
    }}
  }}
  @container (max-width: 560px) {{
    .w-clock {{
      flex-direction: column-reverse;
      justify-content: center;
      align-items: flex-start;
      gap: 6px;
    }}
    .clock-left {{
      flex: 0 0 auto;
      width: 100%;
    }}
    .clock-date {{
      font-size: clamp(13px, 4.4cqi, 24px) !important;
      white-space: normal;
      overflow: visible;
      text-overflow: clip;
    }}
    .clock-time {{
      font-size: clamp(28px, 13.5cqi, 72px) !important;
    }}
  }}

  .clock-face {{
    height: 100%;
    width: 100%;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    text-align: center;
    gap: 4px;
    font-size: 15px;
    overflow: hidden;
  }}
  .clock-subdate {{ font-size: clamp(11px, min(calc(min(4.2cqw, 8cqh) * var(--widget-scale, 1)), 9cqw, 18cqh), 32px); font-weight: 700; letter-spacing: 0.04em; color: #222; max-width: 100%; flex-shrink: 0; }}
  .clock-tz-lbl {{ font-size: clamp(10px, min(calc(min(3.6cqw, 7cqh) * var(--widget-scale, 1)), 7cqw, 14cqh), 24px); font-weight: 800; letter-spacing: 0.12em; text-transform: uppercase; opacity: 0.72; flex-shrink: 0; }}
  .analog-svg {{ width: auto; height: 100%; max-width: 100%; max-height: 92%; aspect-ratio: 1 / 1; flex: 1 1 0; min-height: 0; display: block; }}

  .wc-grid {{ display: flex; flex-direction: column; justify-content: center; gap: 1.6cqh; width: 100%; height: 100%; padding: 4px 10px; }}
  .wc-row {{ display: flex; justify-content: space-between; gap: 4px; }}
  .wc-word {{ font-size: clamp(10px, min(calc(min(4.8cqw, 8.5cqh) * var(--widget-scale, 1)), 7.2cqw, 11.5cqh), 46px); font-weight: 700; letter-spacing: 0.06em; color: #c4c4c4; }}
  .wc-on {{ color: #000000; font-weight: 900; }}
  .clock-word .clock-subdate {{ margin-top: 6px; }}

  .flip-pair {{ display: flex; align-items: center; justify-content: center; gap: 2.2cqw; width: 100%; height: 100%; max-width: 100%; padding: 4px; box-sizing: border-box; overflow: hidden; }}
  .flip-tile {{
    position: relative;
    display: flex;
    align-items: center;
    justify-content: center;
    flex: 1 1 0;
    max-width: 44%;
    min-width: 0;
    background: #111111;
    color: #ffffff;
    font-size: clamp(20px, min(calc(min(18cqw, 44cqh) * var(--widget-scale, 1)), 22cqw, 60cqh), 180px);
    font-weight: 800;
    font-variant-numeric: tabular-nums;
    padding: 0.16em 0.12em;
    border-radius: 12px;
    line-height: 1.04;
    letter-spacing: -0.03em;
    text-align: center;
    box-sizing: border-box;
    overflow: hidden;
  }}
  .flip-tile::after {{
    content: "";
    position: absolute;
    left: 0; right: 0; top: 50%;
    height: 2px;
    background: #ffffff;
  }}
  .flip-ampm {{ position: absolute; bottom: 7px; left: 9px; font-size: 0.17em; letter-spacing: 0.05em; opacity: 0.85; }}
  .flip-colon {{ font-size: clamp(14px, min(calc(min(13cqw, 30cqh) * var(--widget-scale, 1)), 17cqw, 44cqh), 120px); font-weight: 800; opacity: 0.72; flex-shrink: 0; }}

  .ed-day {{ font-size: clamp(11px, min(calc(min(4.5cqw, 9cqh) * var(--widget-scale, 1)), 9cqw, 18cqh), 32px); font-weight: 800; letter-spacing: 0.2em; }}
  .ed-time {{ font-size: clamp(24px, min(calc(min(30cqw, 62cqh) * var(--widget-scale, 1)), 44cqw, 90cqh), 260px); font-weight: 900; line-height: 0.94; letter-spacing: -0.04em; max-width: 100%; }}
  .ed-ampm {{ font-size: 0.26em; font-weight: 800; margin-left: 4px; vertical-align: super; }}
  .ed-date {{ font-size: clamp(12px, min(calc(min(4.5cqw, 9cqh) * var(--widget-scale, 1)), 9cqw, 18cqh), 34px); font-weight: 600; border-top: 2px solid #000; padding-top: 5px; }}

  .vert-hh, .vert-mm {{ font-size: clamp(26px, min(calc(min(44cqw, 42cqh) * var(--widget-scale, 1)), 68cqw, 49cqh), 260px); font-weight: 900; line-height: 0.84; letter-spacing: -0.04em; }}
  .vert-mm {{ color: #222222; }}

  .lcd-svg {{ width: min(calc(96cqw * var(--widget-scale, 1)), 100cqw); max-height: 94cqh; height: auto; }}
  .clock-newspaper {{ gap: 5px; padding: 0 4px; }}
  .news-kicker {{ font-family: Georgia, "Liberation Serif", serif; font-size: clamp(10px, min(calc(min(3.8cqw, 10cqh) * var(--widget-scale, 1)), 7cqw, 18cqh), 26px); font-weight: 700; letter-spacing: 0.16em; }}
  .news-rule {{ width: 94%; height: 2px; border-top: 2px solid currentColor; border-bottom: 1px solid currentColor; padding-top: 2px; }}
  .news-time {{ font-family: Georgia, "Liberation Serif", serif; font-size: clamp(28px, min(calc(min(28cqw, 56cqh) * var(--widget-scale, 1)), 38cqw, 86cqh), 250px); font-weight: 700; line-height: 0.94; letter-spacing: -0.02em; }}
  .news-ampm {{ font-size: 0.28em; font-style: italic; margin-left: 4px; }}

  /* Mini Calendar */
  .w-minical {{ display: flex; flex-direction: column; height: 100%; gap: 0.32em; min-height: 0; padding: 0.04em 0 0.18em; }}
  .mc-month {{ font-size: 1.18em; font-weight: 800; text-align: center; letter-spacing: 0.05em; line-height: 1.2; flex-shrink: 0; margin-bottom: 0.15em; }}
  .mc-grid {{ flex: 1; min-height: 0; display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); grid-auto-rows: minmax(0, 1fr); gap: 0.14em 0.16em; align-items: stretch; text-align: center; }}
  .mc-hdr {{ display: flex; align-items: center; justify-content: center; font-size: 0.86em; font-weight: 800; opacity: 0.78; text-transform: uppercase; line-height: 1.1; }}
  .mc-cell {{ display: flex; align-items: center; justify-content: center; font-size: 0.96em; font-weight: 600; padding: 0.08em 0; border-radius: 0.35em; line-height: 1.1; font-variant-numeric: tabular-nums; min-width: 0; min-height: 0; }}
  .mc-today {{ background: #000000; color: #ffffff; font-weight: 900; }}
  body.theme-dark .mc-today {{ background: #ffffff; color: #000000; }}

  /* Habit Tracker (unified 9-column grid so day letters & dots align pixel-for-pixel) */
  .w-habits {{ display: flex; flex-direction: column; gap: 5px; font-size: 0.88em; }}
  .hab-hdr, .hab-row {{
    display: grid;
    grid-template-columns: minmax(0, 1fr) repeat(7, 1.15em) minmax(2.2em, auto);
    align-items: center;
    gap: 4px;
  }}
  .hab-hdr {{ font-weight: 800; text-transform: uppercase; opacity: 0.72; border-bottom: 1px solid currentColor; padding-bottom: 2px; }}
  .hab-col-title, .hab-col-lbl {{ font-size: 0.78em; }}
  .hab-col-lbl, .hab-cell {{ display: flex; align-items: center; justify-content: center; }}
  .hab-row {{ padding: 2px 0; border-bottom: 1px dotted #999; }}
  .hab-row:last-child {{ border-bottom: none; }}
  .hab-name {{ font-weight: 700; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
  .hab-dot {{ display: inline-block; width: 0.78em; height: 0.78em; border-radius: 50%; border: 1.5px solid currentColor; }}
  .hab-dot.hab-on {{ background: currentColor; }}
  .hab-hdr .hab-col-lbl:nth-child(8) {{ opacity: 1; font-weight: 900; text-decoration: underline; text-underline-offset: 2px; }}
  .hab-row .hab-cell:nth-child(8) .hab-dot {{ transform: scale(1.12); }}
  .hab-str {{ font-size: 0.82em; font-weight: 800; text-align: right; }}

  /* QR Code */
  .w-qr {{ display: flex; flex-direction: column; align-items: center; justify-content: center; height: 100%; gap: 6px; }}
  .qr-box {{ flex: 1; min-height: 0; width: 100%; display: flex; align-items: center; justify-content: center; }}
  .qr-svg {{ max-width: 100%; max-height: 100%; width: auto; height: 100%; }}
  .qr-lbl {{ font-size: 0.8em; font-weight: 800; text-align: center; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 100%; }}

  /* On This Day */
  .w-otd {{ display: flex; flex-direction: column; gap: 6px; }}
  .otd-row {{ display: grid; grid-template-columns: minmax(3.4em, auto) 1fr; gap: 8px; font-size: 0.88em; padding-bottom: 5px; border-bottom: 1px dotted #999; }}
  .otd-row:last-child {{ border-bottom: none; }}
  .otd-yr {{ font-weight: 900; white-space: nowrap; }}
  .otd-txt {{ line-height: 1.28; }}

  /* Local Events */
  .w-events {{ display: flex; flex-direction: column; gap: 6px; height: 100%; }}
  .ev-hdr {{ display: flex; justify-content: space-between; align-items: baseline; gap: 8px; font-size: 0.76em; opacity: 0.75; border-bottom: 1px solid color-mix(in srgb, currentColor 18%, transparent); padding-bottom: 4px; }}
  .ev-loc {{ font-weight: 800; letter-spacing: 0.02em; text-transform: uppercase; }}
  .ev-src {{ font-size: 0.92em; opacity: 0.85; white-space: nowrap; }}
  .ev-list {{ display: flex; flex-direction: column; gap: 7px; }}
  .ev-row {{ display: grid; grid-template-columns: minmax(5.4em, auto) 1fr; gap: 10px; align-items: start; padding-bottom: 6px; border-bottom: 1px dotted color-mix(in srgb, currentColor 25%, transparent); }}
  .ev-row:last-child {{ border-bottom: none; padding-bottom: 0; }}
  .ev-when {{ display: flex; flex-direction: column; align-items: flex-start; gap: 2px; }}
  .ev-date {{ font-size: 0.78em; font-weight: 800; padding: 2px 6px; border-radius: 5px; border: 1px solid color-mix(in srgb, currentColor 30%, transparent); background: color-mix(in srgb, currentColor 8%, transparent); white-space: nowrap; }}
  .ev-date.ev-today {{ background: currentColor; }}
  .ev-date.ev-today {{ filter: invert(0); }}
  body:not(.theme-dark) .ev-date.ev-today {{ background: #111; color: #fff; border-color: #111; }}
  body.theme-dark .ev-date.ev-today {{ background: #f5f5f5; color: #111; border-color: #f5f5f5; }}
  .ev-time {{ font-size: 0.72em; opacity: 0.78; padding-left: 2px; white-space: nowrap; }}
  .ev-main {{ min-width: 0; display: flex; flex-direction: column; gap: 2px; }}
  .ev-title {{ font-size: 0.9em; font-weight: 700; line-height: 1.24; }}
  .ev-meta {{ font-size: 0.76em; opacity: 0.76; line-height: 1.2; }}
  .ev-cat {{ font-weight: 700; text-transform: uppercase; font-size: 0.88em; letter-spacing: 0.03em; }}

  /* Sports Scores */
  .w-sports {{ display: flex; flex-direction: column; gap: 5px; }}
  .sp-row {{ display: grid; grid-template-columns: minmax(6.2em, auto) auto 1fr; align-items: center; gap: 8px; font-size: 0.88em; padding-bottom: 4px; border-bottom: 1px dotted #999; }}
  .sp-row:last-child {{ border-bottom: none; }}
  .sp-score {{ font-weight: 900; white-space: nowrap; }}
  .sp-st {{ font-size: 0.82em; text-align: right; opacity: 0.82; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}

  /* Home Assistant Entities (List, Tile Grid & Single-Entity Hero) */
  .w-ha {{ display: flex; flex-direction: column; gap: 5px; }}
  .ha-ico {{ display: inline-flex; align-items: center; justify-content: center; width: 1.05em; height: 1.05em; flex-shrink: 0; }}
  .ha-ico svg {{ width: 100%; height: 100%; }}
  .ha-ico-lg {{ width: 1.35em; height: 1.35em; }}
  .ha-row {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; font-size: 0.9em; padding: 3px 0; border-bottom: 1px dotted #999; }}
  .ha-row:last-child {{ border-bottom: none; }}
  .ha-lbl-wrap {{ display: inline-flex; align-items: center; gap: 6px; min-width: 0; flex: 1; }}
  .ha-lbl {{ font-weight: 700; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
  .ha-val {{ font-weight: 800; border: 1.5px solid currentColor; border-radius: 5px; padding: 1px 7px; white-space: nowrap; font-size: 0.88em; }}
  .ha-val.ha-on {{ background: #000000; color: #ffffff; }}
  body.theme-dark .ha-val.ha-on {{ background: #ffffff; color: #000000; }}

  .w-ha-tiles {{
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 7px;
    height: 100%;
    align-content: stretch;
  }}
  .ha-tile {{
    border: 1.8px solid currentColor;
    border-radius: 9px;
    padding: 7px 9px;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    gap: 4px;
    min-width: 0;
  }}
  .ha-tile.ha-tile-on {{
    background: #000000;
    color: #ffffff;
    border-color: #000000;
  }}
  body.theme-dark .ha-tile.ha-tile-on {{
    background: #ffffff;
    color: #000000;
    border-color: #ffffff;
  }}
  .ha-tile-top {{ display: flex; align-items: center; justify-content: space-between; gap: 5px; }}
  .ha-tile-val {{ font-size: 0.82em; font-weight: 800; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .ha-tile-lbl {{ font-size: 0.86em; font-weight: 700; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}

  .ha-hero {{
    height: 100%;
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 6px;
    padding: 4px 6px;
    border-radius: 10px;
  }}
  .ha-hero.ha-hero-on {{
    background: #000000;
    color: #ffffff;
    padding: 10px 12px;
  }}
  body.theme-dark .ha-hero.ha-hero-on {{
    background: #ffffff;
    color: #000000;
  }}
  .ha-hero-top {{ display: flex; align-items: center; gap: 9px; min-width: 0; }}
  .ha-hero-lbl {{
    font-size: clamp(18px, min(calc(min(9.5cqw, 34cqh) * var(--widget-scale, 1)), 13cqw, 46cqh), 52px);
    font-weight: 900;
    line-height: 1.08;
    letter-spacing: -0.02em;
    overflow: hidden;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
  }}
  .ha-hero-sub {{ display: flex; align-items: baseline; flex-wrap: wrap; gap: 6px; min-width: 0; }}
  .ha-hero-val {{
    font-size: clamp(12px, min(calc(5.2cqw * var(--widget-scale, 1)), 20cqh), 24px);
    font-weight: 700;
    line-height: 1.15;
    opacity: 0.84;
  }}
  .ha-hero-hint {{ font-size: 10px; font-weight: 700; letter-spacing: 0.07em; opacity: 0.62; }}

  /* Home Assistant Camera Snapshot */
  .w-hacam {{
    position: relative;
    width: 100%;
    height: 100%;
    min-height: 0;
    overflow: hidden;
    border-radius: 6px;
    background: #111111;
    display: flex;
    align-items: center;
    justify-content: center;
  }}
  .hacam-img {{
    width: 100%;
    height: 100%;
    display: block;
    object-fit: cover;
  }}
  .hacam-name {{
    position: absolute;
    left: 10px;
    top: 10px;
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 4px 10px;
    border-radius: 999px;
    background: rgba(15, 23, 42, 0.72);
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    color: #f8fafc;
    font-size: 12px;
    font-weight: 700;
    letter-spacing: 0.02em;
    border: 1px solid rgba(255, 255, 255, 0.18);
    line-height: 1.2;
    max-width: calc(100% - 20px);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .hacam-dot {{
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: #34d399;
    flex: 0 0 auto;
  }}
  .hacam-ts {{
    position: absolute;
    right: 6px;
    bottom: 6px;
    font-size: 10.5px;
    font-weight: 800;
    padding: 2px 6px;
    border-radius: 4px;
    background: rgba(255, 255, 255, 0.88);
    color: #000000;
    border: 1px solid #000000;
    line-height: 1.15;
  }}
  body.theme-dark .hacam-ts {{
    background: rgba(0, 0, 0, 0.84);
    color: #ffffff;
    border-color: #ffffff;
  }}

  /* Kindle Battery Widget */
  .w-batt {{
    width: 100%;
    height: 100%;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 5px;
  }}
  .batt-row, .batt-card-top, .w-batt-icon {{
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 8px;
  }}
  .batt-svg {{
    width: clamp(24px, min(calc(22cqw * var(--widget-scale, 1)), 42cqh), 72px);
    height: auto;
    flex-shrink: 0;
  }}
  .batt-pct {{
    font-size: clamp(14px, min(calc(min(18cqw, 36cqh) * var(--widget-scale, 1)), 28cqw, 52cqh), 64px);
    font-weight: 900;
    line-height: 1;
    letter-spacing: -0.02em;
  }}
  .batt-big {{
    font-size: clamp(20px, min(calc(min(22cqw, 40cqh) * var(--widget-scale, 1)), 32cqw, 56cqh), 74px);
    font-weight: 900;
    line-height: 1;
    letter-spacing: -0.03em;
  }}
  .batt-bar {{
    width: 100%;
    height: 10px;
    border: 1.8px solid currentColor;
    border-radius: 5px;
    padding: 1.5px;
    box-sizing: border-box;
  }}
  .batt-bar-fill {{
    height: 100%;
    background: currentColor;
    border-radius: 2.5px;
  }}
  .batt-det {{
    font-size: clamp(10px, min(calc(6cqw * var(--widget-scale, 1)), 14cqh), 18px);
    font-weight: 700;
    opacity: 0.82;
    white-space: nowrap;
  }}

  /* Hovering Status Bar Widget (separate rules so WebViews without :has() don't drop the selector list) */
  .card:has(.w-sb) {{
    padding: 4px 16px !important;
  }}
  .card.card-sb-top,
  .card.card-sb-bottom {{
    padding: 4px 20px !important;
  }}
  .card.card-sb-pill {{
    padding: 4px 18px !important;
    border-radius: 999px !important;
  }}
  .card.card-sb-pill.card-bg-solid {{
    border: 1.5px solid #111111 !important;
  }}
  body.theme-dark .card.card-sb-pill.card-bg-solid {{
    border-color: #ffffff !important;
  }}
  .card.card-sb-pill .card-body {{
    container-type: normal !important;
    overflow: visible;
    width: auto;
    flex-direction: row;
    align-items: center;
  }}
  .card.card-sb-pill .w-sb {{
    width: auto;
    font-size: 15px !important;
  }}
  body.device-tablet .card.card-sb-top,
  body.device-tablet .card.card-sb-bottom {{
    padding: 4px 24px !important;
  }}
  body.device-tablet .card.card-sb-pill {{
    padding: 6px 24px !important;
    border-radius: 999px !important;
  }}
  body.device-tablet .card.card-sb-pill.card-bg-solid {{
    border: 1px solid rgba(255, 255, 255, 0.16) !important;
  }}
  body.device-tablet.theme-light .card.card-sb-pill.card-bg-solid {{
    border: 1px solid rgba(15, 23, 42, 0.14) !important;
  }}
  body.device-tablet .card.card-sb-pill .w-sb {{
    font-size: 19px !important;
  }}
  body.device-tablet .card.card-sb-top.card-bg-solid,
  body.device-tablet .card.card-sb-bottom.card-bg-solid {{
    border-radius: 0 !important;
  }}
  body.device-tablet .card.card-sb-top.card-bg-glass {{
    border-radius: 0 0 18px 18px !important;
  }}
  body.device-tablet .card.card-sb-bottom.card-bg-glass {{
    border-radius: 18px 18px 0 0 !important;
  }}
  body.device-tablet .w-sb {{
    font-size: 19px !important;
    line-height: 1.38 !important;
  }}
  .card.card-sb-top {{
    border-top-left-radius: 0 !important;
    border-top-right-radius: 0 !important;
    border-top: none !important;
    border-left: none !important;
    border-right: none !important;
  }}
  .card.card-sb-bottom {{
    border-bottom-left-radius: 0 !important;
    border-bottom-right-radius: 0 !important;
    border-bottom: none !important;
    border-left: none !important;
    border-right: none !important;
  }}
  .card.card-sb-top.card-bg-glass {{
    box-shadow:
      inset 0 -1px 0 rgba(0, 0, 0, 0.14),
      0 4px 12px rgba(0, 0, 0, 0.16) !important;
  }}
  .card.card-sb-bottom.card-bg-glass {{
    box-shadow:
      inset 0 1px 0 rgba(0, 0, 0, 0.14),
      0 -4px 12px rgba(0, 0, 0, 0.16) !important;
  }}
  body.theme-dark .card.card-sb-top.card-bg-glass {{
    box-shadow:
      inset 0 -1px 0 rgba(255, 255, 255, 0.18),
      0 4px 12px rgba(0, 0, 0, 0.45) !important;
  }}
  body.theme-dark .card.card-sb-bottom.card-bg-glass {{
    box-shadow:
      inset 0 1px 0 rgba(255, 255, 255, 0.18),
      0 -4px 12px rgba(0, 0, 0, 0.45) !important;
  }}
  .w-sb {{
    width: 100%;
    height: 100%;
    display: flex;
    align-items: center;
    gap: 0.5em;
    font-size: clamp(12px, min(calc(2.7cqw * var(--widget-scale, 1)), calc(52cqh * var(--widget-scale, 1)), 74cqh), 24px);
    font-weight: 700;
    font-variant-numeric: tabular-nums;
    line-height: 1.35;
    white-space: nowrap;
    overflow: hidden;
  }}
  .w-sb-pill {{
    justify-content: center;
    padding: 0 0.45em;
  }}
  .w-sb-bar {{
    justify-content: space-between;
    padding: 0 0.25em;
  }}
  .sb-group {{
    display: inline-flex;
    align-items: center;
    gap: 0.5em;
    min-width: 0;
  }}
  .sb-item {{
    display: inline-flex;
    align-items: center;
    gap: 0.3em;
    flex-shrink: 0;
  }}
  .sb-page {{
    min-width: 0;
    flex-shrink: 1;
  }}
  .sb-pname {{
    overflow: hidden;
    text-overflow: ellipsis;
    max-width: 16em;
    padding: 2px 0;
    line-height: 1.35;
  }}
  .sb-time {{ font-weight: 900; letter-spacing: -0.01em; }}
  .sb-upd {{ opacity: 0.72; font-size: 0.88em; }}
  .sb-sep {{ opacity: 0.38; font-weight: 400; }}
  .sb-dots {{ display: inline-flex; align-items: center; gap: 0.25em; margin-left: 0.25em; }}
  .sb-dot {{ width: 0.38em; height: 0.38em; border-radius: 50%; border: 1.4px solid currentColor; opacity: 0.45; }}
  .sb-dot.sb-dot-on {{ background: currentColor; opacity: 1; }}
  .sb-ico {{ width: 1.18em; height: 1.18em; flex-shrink: 0; }}
  .sb-batt-svg {{ width: 1.88em; height: auto; flex-shrink: 0; }}
  .sb-eco {{ font-size: 0.72em; font-weight: 800; letter-spacing: 0.06em; padding: 1px 5px; border: 1.5px solid currentColor; border-radius: 4px; line-height: 1.15; }}

  /* Standalone Date Widget (auto-scales to card size) */
  .w-date {{
    height: 100%;
    width: 100%;
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 4px;
    font-size: 15px;
    overflow: hidden;
  }}
  .date-banner-main {{ font-size: clamp(14px, calc(min(5.2cqw, 44cqh) * var(--widget-scale, 1)), 76px); font-weight: 800; letter-spacing: -0.02em; line-height: 1.1; }}
  .date-banner-meta {{ font-size: clamp(10px, calc(min(2.8cqw, 22cqh) * var(--widget-scale, 1)), 30px); color: #333; font-weight: 600; }}
  .date-leaf {{ align-items: center; text-align: center; gap: 4px; }}
  .date-leaf-hdr {{
    width: 100%;
    background: #111111;
    color: #ffffff;
    padding: 4px 8px;
    border-radius: 4px;
    font-size: clamp(10px, calc(min(7cqw, 14cqh) * var(--widget-scale, 1)), 34px);
    font-weight: 800;
    letter-spacing: 0.14em;
  }}
  .date-leaf-num {{ font-size: clamp(24px, calc(min(46cqw, 52cqh) * var(--widget-scale, 1)), 180px); font-weight: 900; line-height: 0.95; letter-spacing: -0.04em; }}
  .date-leaf-sub {{ font-size: clamp(10px, calc(min(6cqw, 12cqh) * var(--widget-scale, 1)), 30px); font-weight: 700; color: #222; }}
  .date-minimal {{ align-items: center; text-align: center; gap: 4px; }}
  .date-min-day {{ font-size: clamp(10px, calc(min(5cqw, 16cqh) * var(--widget-scale, 1)), 32px); font-weight: 800; letter-spacing: 0.2em; color: #222; }}
  .date-min-main {{ font-size: clamp(18px, calc(min(14cqw, 40cqh) * var(--widget-scale, 1)), 120px); font-weight: 900; line-height: 1; letter-spacing: -0.03em; }}
  .date-min-yr {{ font-size: clamp(10px, calc(min(4.5cqw, 15cqh) * var(--widget-scale, 1)), 30px); font-weight: 600; color: #333; }}

  /* Compact Complication Helpers */
  .comp-wx, .comp-astro, .comp-cd, .comp-wd {{
    height: 100%;
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 3px;
  }}
  .comp-top {{ display: flex; align-items: center; gap: 8px; }}
  .comp-icon {{ width: calc(32px * var(--widget-scale, 1)); height: calc(32px * var(--widget-scale, 1)); display: inline-flex; flex-shrink: 0; }}
  .comp-icon svg, .comp-moon svg {{ width: 100%; height: 100%; }}
  .comp-moon {{ width: calc(34px * var(--widget-scale, 1)); height: calc(34px * var(--widget-scale, 1)); display: inline-flex; flex-shrink: 0; }}
  .comp-big {{ font-size: 1.85em; font-weight: 900; line-height: 1; }}
  .comp-big-sm {{ font-size: 1.2em; font-weight: 800; line-height: 1.1; }}
  .comp-title {{ font-size: 0.92em; font-weight: 700; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .comp-sub {{ font-size: 0.78em; color: #222; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}

  /* Weather */
  .w-weather {{ display: flex; flex-direction: column; height: 100%; gap: 5px; }}
  .wx-current {{ display: flex; flex-direction: column; gap: 3px; min-width: 0; }}
  .wx-loc {{ font-size: 0.9em; font-weight: 700; color: #222; }}
  .wx-main {{ display: flex; align-items: center; gap: 10px; }}
  .wx-icon {{ width: clamp(28px, calc(18cqmin * var(--widget-scale, 1)), 112px); height: clamp(28px, calc(18cqmin * var(--widget-scale, 1)), 112px); flex-shrink: 0; }}
  .wx-icon svg {{ width: 100%; height: 100%; }}
  .wx-temp {{ font-size: clamp(22px, calc(15cqmin * var(--widget-scale, 1)), 96px); font-weight: 800; line-height: 1; }}
  .wx-cond {{ font-size: 1.05em; font-weight: 700; }}
  .wx-sub {{ font-size: 0.8em; color: #222; padding-bottom: 5px; border-bottom: 1px solid #888; display: flex; flex-wrap: wrap; align-items: center; gap: 2px 10px; }}
  .wx-stat {{ white-space: nowrap; }}
  .wx-dot {{ display: none; }}
  .wx-forecast {{ display: flex; flex-direction: column; gap: 0.28em; margin-top: 2px; }}
  .wx-day {{ display: grid; grid-template-columns: minmax(3.1em, auto) 1.3em minmax(2.2em, auto) 1fr; gap: 0.45em; align-items: center; font-size: 0.86em; }}
  .wx-day-name {{ font-weight: 700; white-space: nowrap; }}
  .wx-day-icon {{ width: 1.25em; height: 1.25em; display: inline-flex; flex-shrink: 0; }}
  .wx-day-icon svg {{ width: 100%; height: 100%; }}
  .wx-day-precip {{ font-size: 0.85em; color: #333; white-space: nowrap; }}
  .wx-day-temps {{ text-align: right; white-space: nowrap; }}

  /* Hourly Weather */
  .w-hourly {{ display: flex; flex-direction: column; height: 100%; gap: 4px; }}
  .hourly-meta {{ font-size: clamp(13px, min(calc(min(2.8cqw, 15cqh) * var(--widget-scale, 1)), 4.4cqw, 21cqh), 24px); font-weight: 700; color: #222; line-height: 1.15; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .hourly-svg {{ width: 100%; flex: 1; min-height: 0; }}

  /* Sun / Moon / AQI */
  .w-astro {{ display: flex; flex-direction: column; justify-content: space-between; height: 100%; gap: 0.45em; padding: 0.06em 0 0.22em; }}
  .astro-moon-row {{ display: flex; align-items: center; gap: 0.65em; }}
  .astro-moon-svg {{ width: 3.1em; height: 3.1em; flex-shrink: 0; }}
  .astro-moon-svg svg {{ width: 100%; height: 100%; }}
  .astro-moon-name {{ font-weight: 800; font-size: 1.08em; line-height: 1.15; }}
  .astro-sub {{ font-size: 0.82em; color: #333; line-height: 1.25; }}
  .astro-grid {{ container-type: inline-size; display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 0.4em 0.85em; font-size: 0.9em; border-top: 1px solid #aaa; padding-top: 0.45em; min-width: 0; }}
  .astro-grid > div {{ min-width: 0; }}
  .astro-grid strong {{ white-space: nowrap; font-size: clamp(11px, 5.8cqi, 16px); display: block; line-height: 1.25; overflow: hidden; text-overflow: ellipsis; }}
  .astro-grid .k {{ display: block; font-size: 0.72em; text-transform: uppercase; letter-spacing: 0.06em; color: #444; }}

  /* Stocks */
  .w-stocks {{ display: flex; flex-direction: column; gap: 6px; }}
  .stk-hero {{ display: flex; flex-direction: column; justify-content: space-between; height: 100%; gap: 6px; }}
  .stk-hero-top {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; }}
  .stk-hero-sym-wrap {{ display: inline-flex; align-items: center; gap: 6px; min-width: 0; }}
  .stk-hero-sym {{ font-size: clamp(14px, min(calc(8cqw * var(--widget-scale, 1)), 18cqh), 36px); font-weight: 900; letter-spacing: 0.04em; }}
  .stk-live {{ font-size: 10px; font-weight: 800; letter-spacing: 0.06em; border: 1.5px solid currentColor; border-radius: 4px; padding: 1px 4px; line-height: 1.1; }}
  .stk-hero-pct {{ font-size: clamp(12px, min(calc(6cqw * var(--widget-scale, 1)), 14cqh), 24px); font-weight: 800; border: 1.5px solid currentColor; border-radius: 6px; padding: 2px 7px; white-space: nowrap; }}
  .stk-hero-price {{ font-size: clamp(24px, min(calc(min(18cqw, 34cqh) * var(--widget-scale, 1)), 24cqw, 46cqh), 96px); font-weight: 900; line-height: 1; letter-spacing: -0.03em; }}
  .stk-hero-chart {{ position: relative; flex: 1; min-height: 24px; width: 100%; display: flex; align-items: flex-end; }}
  .stk-hero-svg {{ width: 100%; height: 100%; display: block; }}
  .stk-hero-dot {{ position: absolute; width: 7px; height: 7px; border-radius: 50%; background: currentColor; transform: translate(-50%, -50%); pointer-events: none; }}
  .stk-row {{ display: flex; align-items: center; justify-content: space-between; gap: 6px; padding-bottom: 4px; border-bottom: 1px dotted #aaa; font-size: 0.9em; }}
  .stk-row:last-child {{ border-bottom: none; }}
  .stk-sym {{ font-weight: 800; min-width: 4.2em; white-space: nowrap; flex-shrink: 0; }}
  .stk-sp {{ display: inline-flex; flex-shrink: 0; }}
  .stk-price {{ font-weight: 700; margin-left: auto; white-space: nowrap; }}
  .stk-pct {{ font-weight: 800; min-width: 4.6em; text-align: right; font-size: 0.88em; white-space: nowrap; flex-shrink: 0; }}
  .stk-err {{ color: #555; font-style: italic; }}

  /* Countdown */
  .w-countdown {{ display: flex; flex-direction: column; gap: 7px; }}
  .cd-row {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; border-bottom: 1px dotted #aaa; padding-bottom: 5px; }}
  .cd-row:last-child {{ border-bottom: none; }}
  .cd-label {{ font-weight: 700; font-size: 0.94em; }}
  .cd-date {{ font-size: 0.78em; color: #333; }}
  .cd-badge {{ font-weight: 900; font-size: 1.15em; border: 2px solid #000; border-radius: 5px; padding: 2px 7px; white-space: nowrap; }}

  /* Workday Progress */
  .w-workday {{ display: flex; flex-direction: column; justify-content: center; height: 100%; gap: 9px; }}
  .w-workday.w-workday-wide {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); align-items: stretch; gap: 10px 22px; }}
  .wd-block {{ display: flex; flex-direction: column; justify-content: flex-end; gap: 5px; min-width: 0; }}
  .w-workday-wide .wd-block {{ height: 100%; justify-content: space-between; gap: 6px; padding: 2px 0; }}
  .wd-kicker {{ font-size: 0.78em; font-weight: 800; text-transform: uppercase; letter-spacing: 0.05em; opacity: 0.78; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
  .wd-val-row {{ display: flex; align-items: baseline; justify-content: space-between; gap: 8px; min-width: 0; }}
  .wd-pct {{ font-size: 1.55em; font-weight: 900; line-height: 1; letter-spacing: -0.02em; }}
  .wd-sub {{ font-size: 0.84em; font-weight: 700; opacity: 0.85; white-space: nowrap; }}
  .wd-bar-hdr {{ display: flex; justify-content: space-between; align-items: flex-end; font-size: 0.82em; line-height: 1.2; gap: 8px; }}
  .wd-track {{ height: 14px; border: 2px solid #000; border-radius: 3px; background: #fff; overflow: hidden; flex-shrink: 0; }}
  .wd-fill {{ height: 100%; background: #000; }}

  /* World Clock Strip */
  .w-worldclock {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(min(108px, 100%), 1fr)); align-content: center; gap: 8px; height: 100%; }}
  .tz-chip {{ border: 1.5px solid #000; border-radius: 6px; padding: 6px 8px; text-align: center; min-width: 0; overflow: hidden; }}
  .tz-top {{ display: flex; align-items: center; justify-content: center; gap: 4px; font-size: 0.76em; font-weight: 800; text-transform: uppercase; white-space: nowrap; }}
  .tz-ico {{ width: 0.95em; height: 0.95em; display: inline-flex; flex-shrink: 0; }}
  .tz-ico svg {{ width: 100%; height: 100%; }}
  .tz-diff {{ font-size: 0.85em; border: 1px solid #000; padding: 0 3px; border-radius: 2px; }}
  .tz-time {{ font-size: clamp(13px, 4.2cqi, 20px); font-weight: 800; margin-top: 2px; white-space: nowrap; }}

  /* Uptime Strip */
  .w-uptime {{ display: flex; flex-wrap: wrap; gap: 6px; align-content: flex-start; }}
  .up-chip {{ display: inline-flex; align-items: center; gap: 5px; border: 1.5px solid #000; border-radius: 5px; padding: 3px 8px; font-size: 0.84em; }}
  .up-down {{ background: #e8e8e8; border-width: 2px; }}
  .up-ico {{ width: 1.05em; height: 1.05em; display: inline-flex; flex-shrink: 0; }}
  .up-ico svg {{ width: 100%; height: 100%; }}
  .up-lbl {{ font-weight: 800; }}
  .up-ms {{ font-size: 0.85em; color: #333; }}

  /* Photo / Artwork */
  .w-photo {{ position: relative; display: flex; flex-direction: column; height: 100%; gap: 4px; }}
  .photo-frame {{ position: relative; flex: 1; min-height: 0; overflow: hidden; display: flex; align-items: center; justify-content: center; background: #fff; border-radius: 8px; }}
  .photo-frame img {{ width: 100%; height: 100%; display: block; }}
  .photo-blur-bg {{ display: none; }}
  .photo-cap {{ font-size: 0.78em; font-weight: 600; text-align: center; color: #222; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}

  /* Calendar */
  .w-calendar {{ display: flex; flex-direction: column; gap: 4px; }}
  .cal-day-hdr {{ font-size: 0.82em; font-weight: 800; text-transform: uppercase; letter-spacing: 0.06em; background: #eaeaea; padding: 2px 6px; border-radius: 3px; margin-top: 4px; }}
  .cal-day-hdr:first-child {{ margin-top: 0; }}
  .cal-row {{ display: grid; grid-template-columns: minmax(5.2em, auto) 1fr; gap: 0.55em; padding: 0.2em 2px; border-bottom: 1px dotted #aaa; font-size: 0.94em; }}
  .cal-time {{ font-weight: 700; white-space: nowrap; }}
  .cal-summary {{ overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}

  /* Feeds */
  .w-feeds {{ display: flex; flex-direction: column; justify-content: space-between; height: 100%; min-height: 0; gap: 0.45em; padding: 0.08em 0 0.28em; }}
  .feed-item {{ padding-bottom: 0.4em; border-bottom: 1px solid #ccc; }}
  .feed-item:last-child {{ border-bottom: none; padding-bottom: 0; }}
  .feed-title {{ font-weight: 700; font-size: 0.95em; line-height: 1.24; }}
  .feed-src {{ display: inline-block; font-size: 0.75em; font-weight: 800; text-transform: uppercase; border: 1px solid #000; padding: 0 4px; border-radius: 2px; margin-right: 4px; vertical-align: 1px; }}
  .feed-summ {{ font-size: 0.84em; color: #222; margin-top: 2px; line-height: 1.30; }}

  /* Todos */
  .w-todos {{ display: flex; flex-direction: column; gap: max(6px, 0.28em); }}
  .todo-row {{ display: flex; align-items: flex-start; gap: 8px; font-size: 0.94em; line-height: 1.28; }}
  .todo-box {{ width: 1.05em; height: 1.05em; flex-shrink: 0; margin-top: 0.12em; }}
  .todo-box svg {{ width: 100%; height: 100%; }}
  .todo-text {{ flex: 1; }}
  .todo-done .todo-text {{ text-decoration: line-through; color: #555; }}
  .todo-due {{ font-size: 0.8em; font-weight: 700; white-space: nowrap; }}

  /* Quote */
  .w-quote {{ display: flex; flex-direction: column; justify-content: flex-start; height: 100%; gap: 4px; }}
  .quote-text {{ font-size: 1.05em; font-style: italic; line-height: 1.26; width: 100%; }}
  .quote-author {{ font-size: 0.72em; font-weight: 700; text-align: left; width: 100%; margin-top: auto; padding-top: 4px; opacity: 0.85; }}
  /* Responsive Aspect-Ratio Auto-Formatting (Server-stamped classes for 100% WebView + Chromium parity) */
  .card-short .wx-sub {{ display: none; }}
  .card-short .wx-day:nth-child(n+4) {{ display: none; }}

  .card-wide .w-weather {{
    display: grid;
    grid-template-columns: minmax(7.5em, 0.9fr) 1.1fr;
    align-items: center;
    gap: 0.65em;
  }}
  .card-wide .wx-sub {{
    border-bottom: none;
    padding-bottom: 0;
  }}
  .card-wide .wx-forecast {{
    border-left: 1.5px solid currentColor;
    padding-left: 0.7em;
    margin-top: 0;
    min-width: 0;
  }}
  .card-wide .wx-day {{
    font-size: 0.78em;
    gap: 0.3em;
  }}
  .card-wide .w-astro {{
    display: grid;
    grid-template-columns: auto 1fr;
    align-items: center;
    gap: 0.9em;
  }}
  .card-wide .astro-grid {{
    border-top: none;
    border-left: 1.5px solid #999;
    padding-top: 0;
    padding-left: 0.8em;
  }}
  @container (max-width: 420px) {{
    .card-wide .w-astro {{
      display: flex;
      flex-direction: column;
      align-items: stretch;
      justify-content: space-between;
      gap: 0.45em;
    }}
    .card-wide .astro-grid {{
      border-left: none;
      border-top: 1px solid #aaa;
      padding-left: 0;
      padding-top: 0.45em;
    }}
  }}

  .card-ultrawide .w-weather {{
    grid-template-columns: minmax(8.5em, 0.34fr) 1fr;
    gap: 0.8em;
  }}
  .card-ultrawide .wx-sub {{
    gap: 0.15em 0.65em;
    line-height: 1.25;
    font-size: 0.76em;
  }}
  .card-ultrawide .wx-sub .wx-dot {{ display: none; }}
  .card-ultrawide .wx-forecast {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(3.5em, 1fr));
    gap: 0.45em;
    align-items: center;
    padding-left: 0.85em;
  }}
  .card-ultrawide .wx-day {{
    display: flex;
    flex-direction: column;
    align-items: center;
    text-align: center;
    gap: 0.22em;
    font-size: 0.86em;
  }}
  .card-ultrawide .wx-day-icon {{ width: 1.55em; height: 1.55em; }}
  .card-ultrawide .wx-day-temps {{ text-align: center; font-size: 0.96em; }}
  .card-ultrawide .astro-grid {{
    grid-template-columns: repeat(auto-fit, minmax(96px, 1fr));
  }}

  .card-wide-list .w-countdown {{
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(10em, 1fr));
    gap: 0.4em 0.9em;
    align-content: center;
  }}
  .card-wide-list .cd-row {{ border-bottom: none; padding-bottom: 0; }}
  .card-wide-list .w-stocks,
  .card-wide-list .w-ha,
  .card-wide-list .w-sports {{
    display: grid;
    grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
    gap: 0.55em 1.25em;
    align-content: center;
    height: 100%;
  }}
  .card-wide-list .w-stocks .stk-sp {{ display: none; }}
  .card-wide-list .w-stocks .stk-row {{ font-size: 0.95em; gap: 0.4em; padding-bottom: 0.35em; }}
  .card-wide-list .w-stocks .stk-sym {{ min-width: 3.4em; }}
  .card-wide-list .w-stocks .stk-pct {{ min-width: 4.1em; }}

  .card-tall .w-worldclock {{
    flex-direction: column;
    align-items: stretch;
    justify-content: center;
  }}

  /* Explicit Horizontal & Vertical Alignment Overrides (placed last to win cascade) */
  .align-h-left .card-title {{ text-align: left; }}
  .align-h-center .card-title {{ text-align: center; }}
  .align-h-right .card-title {{ text-align: right; }}

  .align-h-left .card-body,
  .align-h-left .clock-face,
  .align-h-left .w-weather,
  .align-h-left .w-quote,
  .align-h-left .w-date,
  .align-h-left .w-astro,
  .align-h-left .comp-wx,
  .align-h-left .comp-astro,
  .align-h-left .comp-cd,
  .align-h-left .comp-wd {{ align-items: flex-start; text-align: left; }}

  .align-h-center .card-body,
  .align-h-center .clock-face,
  .align-h-center .w-weather,
  .align-h-center .w-quote,
  .align-h-center .w-date,
  .align-h-center .w-astro,
  .align-h-center .comp-wx,
  .align-h-center .comp-astro,
  .align-h-center .comp-cd,
  .align-h-center .comp-wd {{ align-items: center; text-align: center; }}

  .align-h-right .card-body,
  .align-h-right .clock-face,
  .align-h-right .w-weather,
  .align-h-right .w-quote,
  .align-h-right .w-date,
  .align-h-right .w-astro,
  .align-h-right .comp-wx,
  .align-h-right .comp-astro,
  .align-h-right .comp-cd,
  .align-h-right .comp-wd {{ align-items: flex-end; text-align: right; }}

  .align-h-left .flip-pair,
  .align-h-left .wx-main,
  .align-h-left .comp-top,
  .align-h-left .astro-moon-row,
  .align-h-left .todo-row {{ justify-content: flex-start; }}

  .align-h-center .flip-pair,
  .align-h-center .wx-main,
  .align-h-center .comp-top,
  .align-h-center .astro-moon-row,
  .align-h-center .todo-row {{ justify-content: center; }}

  .align-h-right .flip-pair,
  .align-h-right .wx-main,
  .align-h-right .comp-top,
  .align-h-right .astro-moon-row,
  .align-h-right .todo-row {{ justify-content: flex-end; }}

  .align-h-right .astro-grid,
  .align-h-right .astro-grid > div,
  .align-h-right .quote-author {{ text-align: right; }}
  .align-h-center .astro-grid,
  .align-h-center .astro-grid > div,
  .align-h-center .quote-author {{ text-align: center; }}
  .align-h-left .astro-grid,
  .align-h-left .astro-grid > div,
  .align-h-left .quote-author {{ text-align: left; }}

  .align-v-top .card-body,
  .align-v-top .clock-face,
  .align-v-top .w-quote,
  .align-v-top .w-date,
  .align-v-top .w-astro,
  .align-v-top .comp-wx,
  .align-v-top .comp-astro,
  .align-v-top .comp-cd,
  .align-v-top .comp-wd {{ justify-content: flex-start; }}

  .align-v-center .card-body,
  .align-v-center .clock-face,
  .align-v-center .w-quote,
  .align-v-center .w-date,
  .align-v-center .w-astro,
  .align-v-center .comp-wx,
  .align-v-center .comp-astro,
  .align-v-center .comp-cd,
  .align-v-center .comp-wd {{ justify-content: center; }}

  .align-v-bottom .card-body,
  .align-v-bottom .clock-face,
  .align-v-bottom .w-quote,
  .align-v-bottom .w-date,
  .align-v-bottom .w-astro,
  .align-v-bottom .comp-wx,
  .align-v-bottom .comp-astro,
  .align-v-bottom .comp-cd,
  .align-v-bottom .comp-wd {{ justify-content: flex-end; }}

  .align-v-top .quote-author,
  .align-v-center .quote-author,
  .align-v-bottom .quote-author {{ margin-top: 2px; }}

  .align-v-top .w-clock {{ align-items: flex-start; }}
  .align-v-center .w-clock {{ align-items: center; }}
  .align-v-bottom .w-clock {{ align-items: flex-end; }}
  .card-title-row {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 6px;
  }}
  .scroll-pill {{
    font-size: 11px;
    font-weight: 800;
    border: 1.5px solid #000000;
    border-radius: 999px;
    padding: 0 7px;
    letter-spacing: 0.04em;
    white-space: nowrap;
  }}

  /* Subtle Action-Specific Hot-Corner Icons (configurable size & edge inset) */
  .hc-dot {{
    position: absolute;
    display: flex;
    align-items: center;
    justify-content: center;
    z-index: 150;
    pointer-events: none;
    color: #000000;
    opacity: 0.55;
    filter: drop-shadow(0 0 2px #ffffff) drop-shadow(0 0 1.5px #ffffff);
  }}
  body.theme-dark .hc-dot {{
    color: #ffffff;
    opacity: 0.60;
    filter: drop-shadow(0 0 2px #000000) drop-shadow(0 0 1.5px #000000);
  }}

  /* On-Kindle Interactive Overlays (Quick Settings & Article Reader) */
  .kindle-overlay {{
    position: absolute;
    inset: 0;
    z-index: 200;
    background: rgba(255, 255, 255, 0.82);
    backdrop-filter: blur(6px);
    -webkit-backdrop-filter: blur(6px);
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 28px;
  }}
  body.theme-dark .kindle-overlay {{
    background: rgba(0, 0, 0, 0.82);
  }}
  .ko-card {{
    width: 100%;
    max-width: 560px;
    background: #ffffff;
    color: #000000;
    border: 3px solid #000000;
    border-radius: 14px;
    padding: 18px 22px;
    box-shadow: 0 10px 28px rgba(0, 0, 0, 0.35);
    display: flex;
    flex-direction: column;
    gap: 10px;
  }}
  .ko-settings {{
    height: 448px;
    justify-content: space-between;
  }}
  .ko-confirm {{
    height: 310px;
    justify-content: space-between;
  }}
  .ko-confirm-body {{
    flex: 1 1 auto;
    display: flex;
    flex-direction: column;
    justify-content: center;
    gap: 8px;
  }}
  .ko-confirm-title {{
    font-size: 24px;
    font-weight: 800;
    line-height: 1.2;
  }}
  .ko-confirm-meta {{
    font-size: 14px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    opacity: 0.78;
  }}
  .ko-confirm-prompt {{
    font-size: 16px;
    font-style: italic;
    line-height: 1.3;
    opacity: 0.9;
  }}
  .ko-confirm-note {{
    font-size: 14px;
    line-height: 1.35;
    opacity: 0.78;
  }}
  .ko-confirm-acts {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 14px;
    padding-top: 8px;
    border-top: 1px solid rgba(0, 0, 0, 0.18);
  }}
  body.theme-dark .ko-confirm-acts {{
    border-top-color: rgba(255, 255, 255, 0.28);
  }}
  .ko-confirm-btn {{
    height: 54px;
    display: flex;
    align-items: center;
    justify-content: center;
    border: 2px solid currentColor;
    border-radius: 10px;
    font-size: 18px;
    font-weight: 700;
  }}
  .ko-confirm-primary {{
    background: #000000;
    color: #ffffff;
    border-color: #000000;
  }}
  body.theme-dark .ko-confirm-primary {{
    background: #ffffff;
    color: #000000;
    border-color: #ffffff;
  }}
  body.theme-dark .ko-card {{
    background: #000000;
    color: #ffffff;
    border-color: #ffffff;
  }}
  .ko-hdr {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    border-bottom: 2px solid currentColor;
    padding-bottom: 10px;
  }}
  .ko-hdr-title {{ font-size: 18px; font-weight: 900; letter-spacing: 0.08em; }}
  .ko-close-btn {{
    font-size: 16px;
    font-weight: 800;
    border: 2px solid currentColor;
    border-radius: 8px;
    padding: 5px 14px;
  }}
  .ko-section-lbl {{
    font-size: 13px;
    font-weight: 800;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    margin-top: 2px;
  }}
  .ko-row {{ display: grid; gap: 10px; }}
  .ko-row-5 {{ grid-template-columns: repeat(5, 1fr); }}
  .ko-row-3 {{ grid-template-columns: repeat(3, 1fr); }}
  .ko-row-2 {{ grid-template-columns: repeat(2, 1fr); }}
  .ko-row-1 {{ grid-template-columns: 1fr; }}
  .ko-seg, .ko-act-btn {{
    border: 2px solid currentColor;
    border-radius: 8px;
    padding: 13px 6px;
    text-align: center;
    font-size: 16px;
    font-weight: 800;
  }}
  .ko-seg.ko-active {{
    background: #000000;
    color: #ffffff;
  }}
  body.theme-dark .ko-seg.ko-active {{
    background: #ffffff;
    color: #000000;
  }}
  .ko-danger {{ border-style: dashed; }}
  .ko-eyebrow {{ font-size: 13px; font-weight: 800; text-transform: uppercase; letter-spacing: 0.1em; opacity: 0.75; }}
  .ko-title {{ font-size: 24px; font-weight: 900; line-height: 1.22; }}
  .ko-body {{ font-size: 18px; line-height: 1.48; }}
  .ko-foot {{
    border-top: 1.5px solid currentColor;
    padding-top: 10px;
    text-align: center;
    font-size: 14px;
    font-weight: 700;
    opacity: 0.8;
  }}

  /* Full-Screen 2x2 Page Selector */
  .pp-screen {{
    position: absolute;
    inset: 0;
    z-index: 210;
    background: #ffffff;
    color: #000000;
    display: flex;
    flex-direction: column;
    padding: 16px 20px;
    gap: 14px;
  }}
  body.theme-dark .pp-screen {{
    background: #000000;
    color: #ffffff;
  }}
  .pp-hdr {{
    height: 52px;
    flex-shrink: 0;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    border-bottom: 2px solid currentColor;
    padding-bottom: 10px;
  }}
  .pp-hdr-left {{
    display: flex;
    align-items: baseline;
    gap: 12px;
    min-width: 0;
  }}
  .pp-title {{
    font-size: 24px;
    font-weight: 900;
    letter-spacing: -0.02em;
  }}
  .pp-sub {{
    font-size: 14px;
    font-weight: 700;
    opacity: 0.72;
  }}
  .pp-close {{
    border: 2px solid currentColor;
    border-radius: 10px;
    padding: 7px 18px;
    font-size: 15px;
    font-weight: 800;
    white-space: nowrap;
  }}
  .pp-grid {{
    flex: 1;
    min-height: 0;
    display: grid;
    grid-template-columns: 1fr 1fr;
    grid-template-rows: 1fr 1fr;
    gap: 16px;
  }}
  .pp-tile {{
    border: 2px solid currentColor;
    border-radius: 12px;
    padding: 10px;
    display: flex;
    flex-direction: column;
    gap: 8px;
    min-width: 0;
    min-height: 0;
    overflow: hidden;
  }}
  .pp-tile.pp-current {{
    border-width: 4px;
    box-shadow: 0 0 0 2px currentColor;
  }}
  .pp-tile.pp-empty {{
    border: 1.5px dashed rgba(128, 128, 128, 0.35);
    opacity: 0.35;
  }}
  .pp-thumb-wrap {{
    flex: 1;
    min-height: 0;
    display: flex;
    align-items: center;
    justify-content: center;
    border-radius: 7px;
    overflow: hidden;
    background: #f0f0f0;
    border: 1px solid rgba(128, 128, 128, 0.45);
  }}
  body.theme-dark .pp-thumb-wrap {{
    background: #161616;
  }}
  .pp-thumb {{
    width: 100%;
    height: 100%;
    object-fit: contain;
    display: block;
  }}
  .pp-placeholder {{
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    text-align: center;
    padding: 12px;
    gap: 6px;
  }}
  .pp-ph-name {{ font-size: 18px; font-weight: 800; }}
  .pp-ph-sub {{ font-size: 13px; font-weight: 600; opacity: 0.7; }}
  .pp-foot {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    flex-shrink: 0;
  }}
  .pp-name {{
    font-size: 16px;
    font-weight: 800;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    min-width: 0;
  }}
  .pp-badge {{
    font-size: 10px;
    font-weight: 900;
    letter-spacing: 0.08em;
    padding: 3px 7px;
    border-radius: 5px;
    background: #000000;
    color: #ffffff;
    flex-shrink: 0;
  }}
  body.theme-dark .pp-badge {{
    background: #ffffff;
    color: #000000;
  }}
  .pp-pager {{
    height: 52px;
    flex-shrink: 0;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    border-top: 2px solid currentColor;
    padding-top: 10px;
  }}
  .pp-nav-btn {{
    border: 2px solid currentColor;
    border-radius: 10px;
    padding: 8px 20px;
    font-size: 15px;
    font-weight: 800;
    min-width: 140px;
    text-align: center;
  }}
  .pp-nav-btn.pp-disabled {{
    opacity: 0.28;
    border-style: dashed;
  }}
  .pp-dots {{
    display: inline-flex;
    align-items: center;
    gap: 8px;
  }}
  .pp-dot {{
    width: 10px;
    height: 10px;
    border-radius: 50%;
    border: 2px solid currentColor;
  }}
  .pp-dot.pp-dot-on {{
    background: currentColor;
  }}

  /* Full-Screen HA Camera Viewer & Calendar / Weather Overlays */
  .cam-fs-screen {{
    position: absolute;
    inset: 0;
    z-index: 215;
    background: #000000;
    color: #ffffff;
    display: flex;
    flex-direction: column;
    padding: 14px 18px;
    gap: 12px;
  }}
  .cam-fs-hdr {{
    height: 50px;
    flex-shrink: 0;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    border-bottom: 1.5px solid rgba(255, 255, 255, 0.35);
    padding-bottom: 8px;
  }}
  .cam-fs-acts {{
    display: inline-flex;
    align-items: center;
    gap: 10px;
    flex-shrink: 0;
  }}
  .cam-fs-body {{
    flex: 1;
    min-height: 0;
    display: flex;
    align-items: center;
    justify-content: center;
    background: #0d0d0d;
    border-radius: 10px;
    overflow: hidden;
  }}
  .cam-fs-img {{
    width: 100%;
    height: 100%;
    object-fit: contain;
    display: block;
  }}
  .ko-loc {{
    font-size: 15px;
    padding: 6px 10px;
    border: 1.5px solid currentColor;
    border-radius: 7px;
  }}
  .ko-wx-hero {{
    display: flex;
    align-items: center;
    gap: 14px;
    padding-bottom: 10px;
    border-bottom: 1.5px solid currentColor;
  }}
  .ko-wx-hero-ico {{ width: 54px; height: 54px; flex-shrink: 0; }}
  .ko-wx-hero-ico svg {{ width: 100%; height: 100%; }}
  .ko-wx-hero-temp {{ font-size: 32px; font-weight: 900; line-height: 1.05; }}
  .ko-wx-hero-cond {{ font-size: 18px; font-weight: 700; opacity: 0.85; margin-left: 6px; }}
  .ko-wx-hero-meta {{ font-size: 14px; font-weight: 600; opacity: 0.78; margin-top: 3px; }}
  .ko-wx-list {{ display: flex; flex-direction: column; gap: 7px; }}
  .ko-wx-row {{
    display: grid;
    grid-template-columns: 84px 32px 54px 1fr;
    align-items: center;
    gap: 8px;
    font-size: 16px;
    padding-bottom: 5px;
    border-bottom: 1px dotted rgba(128, 128, 128, 0.55);
  }}
  .ko-wx-row:last-child {{ border-bottom: none; padding-bottom: 0; }}
  .ko-wx-day {{ font-weight: 800; }}
  .ko-wx-ico {{ width: 26px; height: 26px; display: inline-flex; }}
  .ko-wx-ico svg {{ width: 100%; height: 100%; }}
  .ko-wx-pr {{ font-size: 14px; opacity: 0.78; text-align: right; }}
  .ko-wx-hi {{ text-align: right; }}

  /* Floating Month Calendar Modal */
  .ko-card.ko-calendar {{
    max-width: 700px;
    width: 100%;
    height: min(780px, 84%);
  }}
  .ko-calendar .mc-wrap {{
    flex: 1;
    min-height: 0;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }}
  .ko-calendar .mc-dow-row {{
    display: grid;
    grid-template-columns: repeat(7, 1fr);
    gap: 6px;
    text-align: center;
    flex-shrink: 0;
  }}
  .ko-calendar .mc-dow {{
    font-size: 13px;
    font-weight: 900;
    letter-spacing: 0.08em;
    opacity: 0.72;
    padding: 4px 0;
  }}
  .ko-calendar .mc-grid {{
    flex: 1;
    min-height: 0;
    display: grid;
    grid-template-columns: repeat(7, 1fr);
    gap: 6px;
  }}
  .ko-calendar .mc-cell {{
    border: 1.5px solid rgba(128, 128, 128, 0.5);
    border-radius: 9px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 24px;
    font-weight: 800;
    font-variant-numeric: tabular-nums;
  }}
  .ko-calendar .mc-cell.mc-out {{
    opacity: 0.25;
    border-style: dashed;
  }}
  .ko-calendar .mc-cell.mc-today {{
    background: #000000;
    color: #ffffff;
    border-color: #000000;
    border-width: 2.5px;
    font-weight: 900;
  }}
  body.theme-dark .ko-calendar .mc-cell.mc-today {{
    background: #ffffff;
    color: #000000;
    border-color: #ffffff;
  }}

  /* AI Widgets: Literary Clock, Daily Briefing, Custom Prompt, Challenges & TL;DR */
  .clock-literary {{
    font-family: Georgia, "Times New Roman", serif;
    justify-content: center;
    padding: 6px 10px;
    gap: 8px;
  }}
  .lit-quote {{
    font-size: clamp(14px, min(calc(min(5.2cqw, 16cqh) * var(--widget-scale, 1)), 8cqw, 22cqh), 36px);
    line-height: 1.32;
    font-weight: 400;
  }}
  .lit-time {{
    font-weight: 900;
    text-decoration: underline;
    text-underline-offset: 3px;
  }}
  .lit-attr {{
    font-size: clamp(11px, 3cqw, 16px);
    font-style: italic;
    opacity: 0.78;
  }}
  .w-ai-text {{
    display: flex;
    flex-direction: column;
    justify-content: flex-start;
    height: 100%;
    gap: 0.42em;
    padding: 0.06em 0 0.24em;
    font-size: 1em;
    line-height: 1.36;
  }}
  .ai-para {{ margin: 0; }}
  .ai-bullet {{ padding-left: 0.25em; }}
  .ai-foot {{
    margin-top: auto;
    padding-top: 0.35em;
    font-size: max(11px, 0.54em);
    font-weight: 700;
    opacity: 0.65;
    border-top: 1px dotted rgba(128, 128, 128, 0.5);
  }}
  .w-ai-ch {{
    display: flex;
    flex-direction: column;
    justify-content: center;
    height: 100%;
    gap: 6px;
  }}
  .ai-ch-cat {{
    font-size: 11px;
    font-weight: 900;
    text-transform: uppercase;
    letter-spacing: 0.1em;
    opacity: 0.7;
  }}
  .ai-ch-q {{
    font-size: 1.08em;
    font-weight: 800;
    line-height: 1.24;
  }}
  .ai-ch-ans {{
    font-size: 0.94em;
    font-weight: 700;
    padding: 0.3em 0.5em;
    border-left: 3px solid currentColor;
  }}
  .ai-ch-det {{
    font-size: 0.78em;
    opacity: 0.84;
    line-height: 1.28;
  }}
  .ai-ch-hint {{
    margin-top: auto;
    font-size: 10px;
    font-weight: 800;
    letter-spacing: 0.08em;
    opacity: 0.65;
  }}
  .ko-tldr-box {{
    border: 1.5px solid currentColor;
    border-radius: 9px;
    padding: 12px 14px;
    display: flex;
    flex-direction: column;
    gap: 8px;
  }}
  .ko-qr-handoff {{
    margin-top: auto;
    display: flex;
    align-items: center;
    gap: 14px;
    padding: 10px 12px;
    border: 1.5px solid currentColor;
    border-radius: 9px;
  }}
  .ko-qr-box {{
    width: 96px;
    height: 96px;
    flex: 0 0 auto;
    background: #ffffff;
    color: #000000;
    padding: 6px;
    border-radius: 6px;
    border: 1px solid #000000;
    display: flex;
    align-items: center;
    justify-content: center;
  }}
  .ko-qr-box svg {{ width: 100%; height: 100%; display: block; }}
  .ko-qr-meta {{ display: flex; flex-direction: column; gap: 4px; min-width: 0; }}
  .ko-qr-title {{ font-size: 16px; font-weight: 800; line-height: 1.2; }}
  .ko-qr-sub {{ font-size: 13px; opacity: 0.78; line-height: 1.3; }}
  .ko-tldr-lbl {{
    font-size: 11px;
    font-weight: 900;
    letter-spacing: 0.1em;
    text-transform: uppercase;
    opacity: 0.72;
  }}
  .ko-card.ko-article {{
    max-width: 680px;
    width: 100%;
    padding: 24px 28px;
    gap: 14px;
  }}
  .ko-article .ko-title {{ font-size: 28px; line-height: 1.24; }}
  .ko-article .ko-body {{ font-size: 21px; line-height: 1.52; }}
  .ko-tldr-list {{
    margin: 0;
    padding-left: 22px;
    display: flex;
    flex-direction: column;
    gap: 10px;
    font-size: 20px;
    line-height: 1.46;
  }}
  .ko-card.ko-stock {{
    max-width: 860px;
    width: 100%;
    padding: 20px 26px;
    gap: 12px;
  }}
  .ko-stock .ko-eyebrow {{ font-size: 16px; }}
  .ko-stock .ko-close-btn {{ font-size: 15px; padding: 6px 14px; }}
  .ko-stk-hero {{
    display: flex;
    align-items: baseline;
    gap: 12px;
    flex-wrap: wrap;
  }}
  .ko-stk-price {{ font-size: 46px; font-weight: 900; letter-spacing: -0.03em; line-height: 1; }}
  .ko-stk-chg {{ font-size: 20px; font-weight: 800; border: 1.5px solid currentColor; border-radius: 7px; padding: 4px 12px; }}
  .ko-stk-rng {{ font-size: 16px; font-weight: 700; opacity: 0.72; margin-left: auto; text-transform: uppercase; letter-spacing: 0.06em; }}
  .ko-stk-chart {{ width: 100%; height: 185px; }}
  .ko-stk-svg {{ width: 100%; height: 100%; display: block; }}
  .ko-stock .ko-seg-row {{ display: grid; grid-template-columns: repeat(5, 1fr); gap: 8px; width: 100%; }}
  .ko-stock .ko-seg {{ padding: 8px 6px; font-size: 16px; border-radius: 7px; text-align: center; }}
  .ko-stk-stats {{
    display: grid;
    grid-template-columns: repeat(4, 1fr);
    gap: 8px 14px;
    border-top: 1.5px solid currentColor;
    padding-top: 10px;
    font-size: 15px;
  }}
  .ko-stk-stats .k {{ display: block; font-size: 13px; font-weight: 800; text-transform: uppercase; letter-spacing: 0.06em; opacity: 0.72; margin-bottom: 2px; }}
  .ko-stk-stats strong {{ font-size: 18px; font-weight: 800; }}
  .ko-stk-ai {{ padding: 12px 16px; gap: 8px; }}
  .ko-stk-ai .ko-tldr-lbl {{ font-size: 14px; }}
  .ko-stk-ai .ko-tldr-list {{ font-size: 19px; line-height: 1.42; gap: 7px; padding-left: 22px; }}

  /* --- Kiosk Launcher Widget --- */
  .w-kl {{ width: 100%; height: 100%; display: flex; flex-direction: column; gap: 10px; min-height: 0; }}
  .w-kl-grid {{ display: grid; grid-template-columns: repeat(var(--kl-cols, 2), minmax(0, 1fr)); grid-auto-rows: minmax(0, 1fr); gap: 12px; }}
  .w-kl-row {{ flex-direction: row; flex-wrap: wrap; align-items: stretch; gap: 10px; }}
  .w-kl-row .kl-btn {{ flex: 1 1 180px; }}
  .w-kl-pills {{ flex-direction: row; flex-wrap: wrap; align-content: center; gap: 10px; }}
  .w-kl-pills .kl-btn {{ flex: 0 1 auto; padding: 10px 18px; border-radius: 999px; }}
  .kl-btn {{
    display: flex; align-items: center; gap: 0.75em; padding: 0.75em 0.95em;
    border-radius: 1em; text-decoration: none; color: inherit;
    background: rgba(148, 163, 184, 0.14); border: 1.5px solid rgba(148, 163, 184, 0.28);
    transition: transform 0.14s ease, background 0.14s ease, border-color 0.14s ease;
    cursor: pointer; min-width: 0; min-height: 0;
  }}
  .kl-btn:active {{ transform: scale(0.97); }}
  .kl-ico {{
    width: 2.35em; height: 2.35em; border-radius: 0.7em; flex: 0 0 auto;
    display: inline-flex; align-items: center; justify-content: center;
    background: rgba(var(--kl-acc-rgb, 56, 189, 248), 0.22); color: var(--kl-acc, #38bdf8);
  }}
  .kl-ico svg {{ width: 1.3em; height: 1.3em; }}
  .kl-text {{ display: flex; flex-direction: column; gap: 0.14em; min-width: 0; flex: 1 1 auto; }}
  .kl-lbl {{ font-size: 0.98em; font-weight: 700; letter-spacing: -0.01em; line-height: 1.2; white-space: normal; overflow-wrap: break-word; }}
  .kl-sub {{ font-size: 0.74em; opacity: 0.74; line-height: 1.22; white-space: normal; overflow-wrap: break-word; }}
  .kl-chev {{ width: 1.05em; height: 1.05em; opacity: 0.45; flex: 0 0 auto; }}
  .kl-chev svg {{ width: 1.05em; height: 1.05em; }}
  .w-kg-single {{ height: 100%; }}
  .kg-tile, .kg-hero {{ width: 100%; text-align: left; font-family: inherit; }}
  .kg-hero {{ height: 100%; padding: 1em 1.25em; gap: 1em; }}
  .kg-hero-ico {{ width: 3.1em; height: 3.1em; border-radius: 0.9em; }}
  .kg-hero-ico svg {{ width: 1.7em; height: 1.7em; }}
  .kg-hero-lbl {{ font-size: 1.25em; font-weight: 800; }}
  .kg-play-pill {{
    flex: 0 0 auto;
    padding: 0.42em 1.05em;
    border-radius: 999px;
    font-size: 0.9em;
    font-weight: 800;
    letter-spacing: 0.03em;
    background: var(--kl-acc, #38bdf8);
    color: #0b1120;
  }}
  .w-kg-hub.kg-hub-large {{ gap: 18px; }}
  .kg-tile-lg {{
    flex-direction: column;
    align-items: center;
    justify-content: center;
    text-align: center;
    gap: 14px;
    padding: 24px 18px;
  }}
  .kg-lg-ico {{
    width: 72px;
    height: 72px;
    border-radius: 20px;
  }}
  .kg-lg-ico svg {{ width: 38px; height: 38px; }}
  .kg-lg-text {{ align-items: center; flex: 0 0 auto; gap: 5px; }}
  .kg-lg-lbl {{ font-size: 24px; font-weight: 800; letter-spacing: -0.02em; }}
  .kg-lg-sub {{ font-size: 14.5px; opacity: 0.78; }}
  .kg-lg-pill {{ margin-top: 4px; padding: 7px 22px; font-size: 14px; }}
  /* Inline Single-Game Widget Host (immediately playable inside card) */
  .kg-inline-host {{
    --kg-bg: transparent;
    --kg-surface: rgba(243, 236, 225, 0.08);
    --kg-surface-hi: rgba(243, 236, 225, 0.16);
    --kg-border: rgba(243, 236, 225, 0.20);
    --kg-fg: #f3ece1;
    --kg-muted: rgba(243, 236, 225, 0.72);
    --kg-accent: #d95d39;
    width: 100%;
    height: 100%;
    display: flex;
    flex-direction: column;
    gap: 8px;
    min-height: 0;
    color: var(--kg-fg);
    touch-action: none;
    overflow: hidden;
  }}
  body.device-tablet.theme-light .kg-inline-host {{
    --kg-surface: rgba(28, 25, 23, 0.06);
    --kg-surface-hi: rgba(28, 25, 23, 0.12);
    --kg-border: rgba(28, 25, 23, 0.18);
    --kg-fg: #1c1917;
    --kg-muted: rgba(28, 25, 23, 0.68);
    --kg-accent: #c9522e;
  }}
  .kg-inline-host .kg-subbar {{ display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; flex-shrink: 0; }}
  .kg-inline-host .kg-meta {{ display: flex; align-items: center; gap: 10px; font-size: 13px; font-weight: 700; color: var(--kg-muted); }}
  .kg-inline-host .kg-meta strong {{ color: var(--kg-fg); font-variant-numeric: tabular-nums; }}
  .kg-inline-host .kg-actions {{ display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }}
  .kg-inline-host .kg-btn {{ display: inline-flex; align-items: center; justify-content: center; gap: 5px; padding: 7px 12px; min-height: 36px; border-radius: 9px; border: 1.5px solid var(--kg-border); background: var(--kg-surface); color: var(--kg-fg); font-size: 12.5px; font-weight: 700; cursor: pointer; font-family: inherit; }}
  .kg-inline-host .kg-btn.primary {{ background: var(--kg-accent); border-color: var(--kg-accent); color: #ffffff; }}
  .kg-inline-host .kg-btn.active {{ background: #ef4444; border-color: #ef4444; color: #ffffff; }}
  .kg-inline-host .kg-btn:disabled {{ opacity: 0.45; cursor: default; }}
  .kg-inline-host .kg-banner {{ padding: 6px 10px; border-radius: 9px; background: var(--kg-surface-hi); border: 1px solid var(--kg-border); font-size: 12.5px; font-weight: 600; text-align: center; flex-shrink: 0; }}
  .kg-inline-host .kg-banner:empty {{ display: none; }}
  .kg-inline-host .kg-playarea {{ flex: 1; min-height: 0; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 8px; overflow: hidden; touch-action: none; }}
  .kg-inline-host .wd-grid {{ display: grid; grid-template-rows: repeat(6, var(--wd-cell, 38px)); gap: var(--wd-gap, 5px); width: calc(5 * var(--wd-cell, 38px) + 4 * var(--wd-gap, 5px)); flex-shrink: 0; }}
  .kg-inline-host .wd-row {{ display: grid; grid-template-columns: repeat(5, var(--wd-cell, 38px)); gap: var(--wd-gap, 5px); }}
  .kg-inline-host .wd-cell {{ width: var(--wd-cell, 38px); height: var(--wd-cell, 38px); border-radius: 7px; border: 1.5px solid var(--kg-border); display: flex; align-items: center; justify-content: center; font-size: var(--wd-fz, 19px); font-weight: 900; background: var(--kg-surface); color: var(--kg-fg); }}
  .kg-inline-host .wd-cell.correct {{ background: #16a34a; border-color: #16a34a; color: #ffffff; }}
  .kg-inline-host .wd-cell.present {{ background: #ca8a04; border-color: #ca8a04; color: #ffffff; }}
  .kg-inline-host .wd-cell.absent {{ background: #52525b; border-color: #52525b; color: #ffffff; }}
  .kg-inline-host .wd-kb {{ display: flex; flex-direction: column; gap: var(--wd-kb-gap, 5px); width: min(620px, 100%); flex-shrink: 0; }}
  .kg-inline-host .wd-kb-row {{ display: flex; justify-content: center; gap: var(--wd-kb-gap, 4px); }}
  .kg-inline-host .wd-key {{ flex: 1 1 0; max-width: 58px; height: var(--wd-key-h, 42px); border-radius: 8px; border: 1px solid var(--kg-border); background: var(--kg-surface-hi); color: var(--kg-fg); font-size: var(--wd-key-fz, 14px); font-weight: 800; cursor: pointer; font-family: inherit; }}
  .kg-inline-host .wd-key.wide {{ flex: 1.55 1 0; max-width: 90px; font-size: calc(var(--wd-key-fz, 14px) * 0.8); }}
  .kg-inline-host .wd-key.correct {{ background: #16a34a; border-color: #16a34a; color: #ffffff; }}
  .kg-inline-host .wd-key.present {{ background: #ca8a04; border-color: #ca8a04; color: #ffffff; }}
  .kg-inline-host .wd-key.absent {{ opacity: 0.42; }}
  .kg-inline-host .cn-wrap {{ width: 100%; height: 100%; display: flex; flex-direction: column; gap: 7px; }}
  .kg-inline-host .cn-solved {{ padding: 8px 12px; border-radius: 10px; text-align: center; color: #111827; flex-shrink: 0; }}
  .kg-inline-host .cn-solved.d1 {{ background: #facc15; }}
  .kg-inline-host .cn-solved.d2 {{ background: #86efac; }}
  .kg-inline-host .cn-solved.d3 {{ background: #93c5fd; }}
  .kg-inline-host .cn-solved.d4 {{ background: #d8b4fe; }}
  .kg-inline-host .cn-solved-title {{ font-size: 12.5px; font-weight: 900; }}
  .kg-inline-host .cn-solved-words {{ font-size: 12px; font-weight: 700; opacity: 0.88; }}
  .kg-inline-host .cn-grid {{ flex: 1; min-height: 0; display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); grid-auto-rows: 1fr; gap: 7px; }}
  .kg-inline-host .cn-tile {{ height: 100%; min-height: 0; padding: 6px; border-radius: 10px; border: 1.5px solid var(--kg-border); background: var(--kg-surface); color: var(--kg-fg); font-size: clamp(11px, 1.9vh, 16px); font-weight: 800; text-align: center; cursor: pointer; font-family: inherit; word-break: break-word; display: flex; align-items: center; justify-content: center; }}
  .kg-inline-host .cn-tile.sel {{ background: var(--kg-fg); color: var(--kg-bg); border-color: var(--kg-fg); }}
  .kg-inline-host .cn-dots {{ display: inline-flex; gap: 5px; align-items: center; }}
  .kg-inline-host .cn-dot {{ width: 9px; height: 9px; border-radius: 50%; background: var(--kg-accent); }}
  .kg-inline-host .cn-dot.used {{ opacity: 0.2; }}
  .kg-inline-host .arc-wrap {{ display: flex; align-items: center; justify-content: center; gap: 14px; width: 100%; height: 100%; min-height: 0; }}
  .kg-inline-host .g2048-board {{ --g2-pad: 8px; --g2-gap: 8px; position: relative; height: min(100%, 340px); max-width: 100%; aspect-ratio: 1 / 1; background: var(--kg-surface-hi); border: 1.5px solid var(--kg-border); border-radius: 14px; padding: var(--g2-pad); touch-action: none; }}
  .kg-inline-host .g2048-bg {{ width: 100%; height: 100%; display: grid; grid-template-columns: repeat(4, 1fr); grid-template-rows: repeat(4, 1fr); gap: var(--g2-gap); }}
  .kg-inline-host .g2048-slot {{ border-radius: 8px; background: var(--kg-surface); }}
  .kg-inline-host .g2048-tiles {{ position: absolute; inset: var(--g2-pad); pointer-events: none; }}
  .kg-inline-host .g2048-tile {{ position: absolute; top: 0; left: 0; width: calc((100% - 3 * var(--g2-gap)) / 4); height: calc((100% - 3 * var(--g2-gap)) / 4); transform: translate3d(calc(var(--c, 0) * (100% + var(--g2-gap))), calc(var(--r, 0) * (100% + var(--g2-gap))), 0); transition: transform 0.14s cubic-bezier(0.22, 1, 0.36, 1); will-change: transform; }}
  .kg-inline-host .g2048-tile-in {{ width: 100%; height: 100%; border-radius: 8px; display: flex; align-items: center; justify-content: center; font-weight: 900; font-variant-numeric: tabular-nums; }}
  .kg-inline-host .g2048-tile-in.g2048-new {{ animation: kgSpawn 0.20s cubic-bezier(0.34, 1.56, 0.64, 1) both; }}
  .kg-inline-host .g2048-tile-in.g2048-merge {{ animation: kgMerge 0.24s cubic-bezier(0.34, 1.56, 0.64, 1) both; }}
  .kg-inline-host .ms-grid {{ display: grid; gap: var(--ms-gap, 3px); padding: var(--ms-pad, 6px); border-radius: 12px; background: var(--kg-surface); border: 1.5px solid var(--kg-border); }}
  .kg-inline-host .ms-cell {{ width: var(--ms-cell, 30px); height: var(--ms-cell, 30px); border-radius: calc(var(--ms-cell, 30px) * 0.16); border: 1.5px solid var(--kg-border); background: var(--kg-surface-hi); color: var(--kg-fg); font-size: var(--ms-fz, 14px); font-weight: 900; display: flex; align-items: center; justify-content: center; cursor: pointer; font-family: inherit; padding: 0; }}
  .kg-inline-host .ms-cell svg {{ width: var(--ms-ico, 14px); height: var(--ms-ico, 14px); }}
  .kg-inline-host .ms-cell.open {{ background: transparent; border-color: rgba(128,128,128,0.22); }}
  .kg-inline-host .ms-cell.mine {{ background: #ef4444; color: #ffffff; }}
  .kg-inline-host .ms-cell.flag {{ background: rgba(245,158,11,0.25); border-color: #f59e0b; color: #f59e0b; }}
  .kg-inline-host .ms-cell.hint {{ box-shadow: 0 0 0 2.5px #10b981; }}
  .kg-inline-host .arc-canvas {{ border-radius: 12px; border: 1.5px solid var(--kg-border); background: #101318; touch-action: none; display: block; }}
  .kg-inline-host .arc-dpad {{ display: grid; grid-template-columns: repeat(3, var(--dpad-btn, 52px)); grid-template-rows: repeat(3, var(--dpad-btn, 52px)); gap: 6px; flex-shrink: 0; }}
  .kg-inline-host .arc-dpad button {{ border-radius: 12px; border: 1.5px solid var(--kg-border); background: var(--kg-surface-hi); color: var(--kg-fg); display: flex; align-items: center; justify-content: center; cursor: pointer; }}
  .kg-inline-host .bb-touch-track {{ width: min(640px, 100%); height: 46px; border-radius: 12px; border: 1.5px solid var(--kg-border); background: var(--kg-surface-hi); display: flex; align-items: center; justify-content: center; font-size: 12px; font-weight: 700; color: var(--kg-muted); text-transform: uppercase; touch-action: none; flex-shrink: 0; }}
  .kg-inline-host .wd-cell.filled {{ border-color: var(--kg-fg); }}
  .kg-inline-host .wd-cell.wd-pop {{ animation: kgPop 0.16s cubic-bezier(0.34, 1.56, 0.64, 1); }}
  .kg-inline-host .wd-cell.wd-flip {{ animation: kgFlip 0.46s ease both; animation-delay: var(--wd-d, 0ms); }}
  .kg-inline-host .wd-cell.wd-win {{ animation: kgBounce 0.52s cubic-bezier(0.34, 1.56, 0.64, 1) both; animation-delay: var(--wd-d, 0ms); }}
  .kg-inline-host .wd-row.wd-shake {{ animation: kgShake 0.36s ease; }}
  .kg-inline-host .cn-tile {{ transition: transform 0.15s cubic-bezier(0.34, 1.56, 0.64, 1), background 0.16s ease; }}
  .kg-inline-host .cn-tile.cn-shake {{ animation: kgShake 0.38s ease; }}
  .kg-inline-host .cn-tile.cn-shuffle {{ animation: kgFadePop 0.22s ease both; animation-delay: var(--cn-d, 0ms); }}
  .kg-inline-host .cn-solved.cn-banner-in {{ animation: kgBannerPop 0.36s cubic-bezier(0.34, 1.56, 0.64, 1) both; }}
  .kg-inline-host .g2048-cell.g2048-new {{ animation: kgSpawn 0.20s cubic-bezier(0.34, 1.56, 0.64, 1) both; }}
  .kg-inline-host .g2048-cell.g2048-merge {{ animation: kgMerge 0.24s cubic-bezier(0.34, 1.56, 0.64, 1) both; }}
  .kg-inline-host .g2048-board.nudge-left {{ animation: kgNudgeL 0.16s ease; }}
  .kg-inline-host .g2048-board.nudge-right {{ animation: kgNudgeR 0.16s ease; }}
  .kg-inline-host .g2048-board.nudge-up {{ animation: kgNudgeU 0.16s ease; }}
  .kg-inline-host .g2048-board.nudge-down {{ animation: kgNudgeD 0.16s ease; }}
  .kg-inline-host .ms-cell.ms-reveal {{ animation: kgReveal 0.22s cubic-bezier(0.34, 1.56, 0.64, 1) both; animation-delay: var(--ms-d, 0ms); }}
  .kg-inline-host .ms-cell.ms-flag-pop {{ animation: kgPop 0.20s cubic-bezier(0.34, 1.56, 0.64, 1); }}
  .kg-inline-host .ms-cell.hint {{ animation: kgHintPulse 1.1s ease-in-out infinite; }}
  .kg-inline-host .ms-grid.ms-boom {{ animation: kgShake 0.42s ease; }}
  @keyframes kgPop {{ 0% {{ transform: scale(0.84); }} 55% {{ transform: scale(1.13); }} 100% {{ transform: scale(1); }} }}
  @keyframes kgFlip {{ 0% {{ transform: rotateX(0deg); }} 48% {{ transform: rotateX(90deg); }} 100% {{ transform: rotateX(0deg); }} }}
  @keyframes kgBounce {{ 0%, 100% {{ transform: translateY(0); }} 45% {{ transform: translateY(-12px); }} 70% {{ transform: translateY(2px); }} }}
  @keyframes kgShake {{ 0%, 100% {{ transform: translateX(0); }} 20% {{ transform: translateX(-7px); }} 40% {{ transform: translateX(7px); }} 60% {{ transform: translateX(-5px); }} 80% {{ transform: translateX(5px); }} }}
  @keyframes kgFadePop {{ 0% {{ opacity: 0.35; transform: scale(0.92); }} 100% {{ opacity: 1; transform: scale(1); }} }}
  @keyframes kgBannerPop {{ 0% {{ opacity: 0; transform: scale(0.9) translateY(-8px); }} 100% {{ opacity: 1; transform: scale(1) translateY(0); }} }}
  @keyframes kgSpawn {{ 0% {{ opacity: 0; transform: scale(0.25); }} 100% {{ opacity: 1; transform: scale(1); }} }}
  @keyframes kgMerge {{ 0% {{ transform: scale(1); }} 45% {{ transform: scale(1.20); box-shadow: 0 0 16px rgba(245, 158, 11, 0.45); }} 100% {{ transform: scale(1); }} }}
  @keyframes kgNudgeL {{ 0%, 100% {{ transform: translateX(0); }} 40% {{ transform: translateX(-5px); }} }}
  @keyframes kgNudgeR {{ 0%, 100% {{ transform: translateX(0); }} 40% {{ transform: translateX(5px); }} }}
  @keyframes kgNudgeU {{ 0%, 100% {{ transform: translateY(0); }} 40% {{ transform: translateY(-5px); }} }}
  @keyframes kgNudgeD {{ 0%, 100% {{ transform: translateY(0); }} 40% {{ transform: translateY(5px); }} }}
  @keyframes kgReveal {{ 0% {{ opacity: 0.25; transform: scale(0.72); }} 100% {{ opacity: 1; transform: scale(1); }} }}
  @keyframes kgHintPulse {{ 0%, 100% {{ box-shadow: 0 0 0 2px #10b981; }} 50% {{ box-shadow: 0 0 0 5px rgba(16, 185, 129, 0.45); }} }}

  /* --- Full-Color Ambient / Glassmorphic Tablet Mode --- */
  body.device-tablet,
  body.device-tablet * {{
    -webkit-tap-highlight-color: transparent;
    -webkit-touch-callout: none;
    user-select: none;
    -webkit-user-select: none;
    outline: none;
  }}
  body.device-tablet {{
    font-family: "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: {ambient_dark_bg};
    color: #f8fafc;
  }}
  body.device-tablet.theme-light {{
    background: {ambient_light_bg};
    color: #0f172a;
  }}
  body.device-tablet .card {{
    border-radius: {card_radius_px}px;
    padding: {card_pad_v}px {card_pad_h}px;
    transition: background 0.2s ease, border-color 0.2s ease;
  }}
  body.device-tablet .card-bg-solid {{
    background: rgba(5, 8, 15, 0.96) !important;
    backdrop-filter: none !important;
    -webkit-backdrop-filter: none !important;
    box-shadow: 0 10px 28px rgba(0, 0, 0, 0.56);
  }}
  body.device-tablet.theme-light .card-bg-solid {{
    background: rgba(255, 255, 255, 0.92) !important;
    backdrop-filter: none !important;
    -webkit-backdrop-filter: none !important;
    box-shadow: 0 8px 24px rgba(15, 23, 42, 0.10);
  }}
  body.device-tablet .card-bg-glass {{
    background: linear-gradient(148deg, rgba(255, 255, 255, 0.14) 0%, rgba(15, 23, 42, 0.56) 42%, rgba(7, 11, 22, 0.68) 100%) !important;
    backdrop-filter: blur(24px) saturate(175%) brightness(0.92) !important;
    -webkit-backdrop-filter: blur(24px) saturate(175%) brightness(0.92) !important;
    border: 1px solid rgba(255, 255, 255, 0.22) !important;
    box-shadow:
      inset 0 1.5px 0 rgba(255, 255, 255, 0.36),
      inset 0 -1px 0 rgba(0, 0, 0, 0.55),
      inset 1px 0 0 rgba(255, 255, 255, 0.12),
      0 14px 36px rgba(0, 0, 0, 0.52) !important;
  }}
  body.device-tablet.theme-light .card-bg-glass {{
    background: linear-gradient(148deg, rgba(255, 255, 255, 0.78) 0%, rgba(255, 255, 255, 0.44) 52%, rgba(241, 245, 249, 0.54) 100%) !important;
    backdrop-filter: blur(24px) saturate(185%) brightness(1.06) !important;
    -webkit-backdrop-filter: blur(24px) saturate(185%) brightness(1.06) !important;
    border: 1px solid rgba(255, 255, 255, 0.72) !important;
    box-shadow:
      inset 0 2px 0 rgba(255, 255, 255, 0.96),
      inset 0 -1px 0 rgba(15, 23, 42, 0.12),
      inset 1px 0 0 rgba(255, 255, 255, 0.65),
      0 12px 30px rgba(15, 23, 42, 0.14) !important;
  }}
  body.device-tablet .card-bg-scrim {{
    background: rgba(6, 10, 18, 0.28) !important;
    backdrop-filter: blur(4px) !important;
    -webkit-backdrop-filter: blur(4px) !important;
    border: 1px solid transparent !important;
    box-shadow: 0 0 28px 10px rgba(6, 10, 18, 0.24) !important;
  }}
  body.device-tablet.theme-light .card-bg-scrim {{
    background: rgba(255, 255, 255, 0.34) !important;
    backdrop-filter: blur(4px) !important;
    -webkit-backdrop-filter: blur(4px) !important;
    border: 1px solid transparent !important;
    box-shadow: 0 0 26px 10px rgba(255, 255, 255, 0.30) !important;
  }}
  body.device-tablet .card-bg-transparent,
  body.device-tablet .card-bg-halo {{
    background: transparent !important;
    border-color: transparent !important;
    box-shadow: none !important;
  }}
  body.device-tablet .card-title {{
    color: rgba(226, 232, 240, 0.80);
    border-bottom-color: rgba(255, 255, 255, 0.12);
    letter-spacing: 0.08em;
  }}
  body.device-tablet.theme-light .card-title {{
    color: rgba(30, 41, 59, 0.72);
    border-bottom-color: rgba(15, 23, 42, 0.10);
  }}
  /* Tablet Weather layout: fluid container sizing so temp never crosses vertical divider */
  body.device-tablet .w-weather {{
    gap: 14px;
  }}
  body.device-tablet .wx-current {{
    flex: 0 1 auto;
    min-width: 0;
    padding-right: 12px;
  }}
  body.device-tablet .wx-temp {{
    font-size: clamp(26px, 8.5cqi, 64px) !important;
    white-space: nowrap;
    line-height: 1.02;
  }}
  body.device-tablet .wx-icon {{
    width: clamp(32px, 8.5cqi, 68px) !important;
    height: clamp(32px, 8.5cqi, 68px) !important;
  }}
  body.device-tablet .wx-loc,
  body.device-tablet .wx-sub {{
    font-size: 0.72em;
    color: rgba(226, 232, 240, 0.78);
  }}
  body.device-tablet.theme-light .wx-loc,
  body.device-tablet.theme-light .wx-sub {{
    color: rgba(30, 41, 59, 0.72);
  }}
  body.device-tablet .wx-forecast {{
    border-left-color: rgba(255, 255, 255, 0.14) !important;
    border-top-color: rgba(255, 255, 255, 0.14) !important;
    padding-left: 20px !important;
    justify-content: space-around;
  }}
  body.device-tablet.theme-light .wx-forecast {{
    border-left-color: rgba(15, 23, 42, 0.12) !important;
    border-top-color: rgba(15, 23, 42, 0.12) !important;
  }}
  body.device-tablet .wx-icon svg,
  body.device-tablet .wx-day-icon svg,
  body.device-tablet .comp-icon svg {{
    color: #fbbf24;
    filter: drop-shadow(0 2px 8px rgba(251, 191, 36, 0.25));
  }}
  body.device-tablet .wx-day-precip {{
    color: #38bdf8;
    font-weight: 700;
  }}
  /* Tablet Hourly Forecast SVG: high contrast on dark glass (halo only when card backdrop is halo) */
  body.device-tablet .w-hourly svg line {{
    stroke: rgba(255, 255, 255, 0.22) !important;
  }}
  body.device-tablet.theme-light .w-hourly svg line {{
    stroke: rgba(15, 23, 42, 0.18) !important;
  }}
  body.device-tablet .w-hourly svg path,
  body.device-tablet .w-hourly svg polyline {{
    stroke: #38bdf8 !important;
    stroke-width: 3.5px !important;
  }}
  body.device-tablet .w-hourly svg circle {{
    fill: #fbbf24 !important;
    stroke: #0f172a !important;
  }}
  body.device-tablet .w-hourly svg rect {{
    fill: rgba(56, 189, 248, 0.42) !important;
    stroke: #38bdf8 !important;
  }}
  body.device-tablet .w-hourly svg text {{
    fill: #f8fafc !important;
    stroke: none;
  }}
  body.device-tablet.theme-light .w-hourly svg text {{
    fill: #0f172a !important;
    stroke: none;
  }}
  body.device-tablet .card-bg-halo .w-hourly svg text {{
    paint-order: stroke;
    stroke: rgba(15, 23, 42, 0.90);
    stroke-width: 5px;
    stroke-linejoin: round;
  }}
  body.device-tablet.theme-light .card-bg-halo .w-hourly svg text {{
    stroke: rgba(255, 255, 255, 0.92);
  }}
  /* Tablet Sun/Moon/AQI: prevent awkward line breaks on times & AQI */
  body.device-tablet .card[data-widget-type="sun_moon_aqi"] .w-astro {{
    font-size: 1em;
    gap: 0.55em;
  }}
  body.device-tablet .astro-grid {{
    gap: 0.5em 0.9em;
    border-color: rgba(255, 255, 255, 0.14) !important;
  }}
  body.device-tablet .astro-grid > div,
  body.device-tablet .astro-grid strong {{
    white-space: nowrap;
  }}
  body.device-tablet .astro-sub,
  body.device-tablet .astro-grid .k {{
    color: rgba(203, 213, 225, 0.76);
  }}
  body.device-tablet.theme-light .astro-sub,
  body.device-tablet.theme-light .astro-grid .k {{
    color: rgba(51, 65, 85, 0.76);
  }}
  /* Tablet Clock: clean breathing room & WebView-safe scaling (no cqw/cqh dependency) */
  body.device-tablet .card[data-widget-type="clock"] .clock-header {{
    gap: 18px;
  }}
  body.device-tablet .clock-time {{
    font-size: clamp(24px, min(calc(min(calc(8.5 * var(--card-cw, 7px)), calc(48 * var(--card-ch, 3px))) * var(--widget-scale, 1)), calc(22 * var(--card-cw, 7px)), calc(88 * var(--card-ch, 3px))), 240px);
  }}
  body.device-tablet .clock-time:only-child {{
    font-size: clamp(24px, min(calc(min(calc(10 * var(--card-cw, 7px)), calc(52 * var(--card-ch, 3px))) * var(--widget-scale, 1)), calc(24 * var(--card-cw, 7px)), calc(90 * var(--card-ch, 3px))), 260px);
  }}
  body.device-tablet .clock-date {{
    font-size: clamp(16px, min(calc(min(calc(5.5 * var(--card-cw, 7px)), calc(46 * var(--card-ch, 3px))) * var(--widget-scale, 1)), calc(11 * var(--card-cw, 7px)), calc(72 * var(--card-ch, 3px))), 84px);
  }}
  /* Tablet Home Assistant & Philips Hue Controls: tactile hardware tiles, physical switches, thumb sliders & swatches */
  body.device-tablet .card[data-widget-type="home_assistant"] .card-body,
  body.device-tablet .card[data-widget-type="philips_hue"] .card-body {{
    font-size: 16px;
  }}
  body.device-tablet .hue-scene-row {{
    display: flex;
    flex-wrap: nowrap;
    overflow-x: auto;
    scrollbar-width: none;
    -webkit-overflow-scrolling: touch;
    gap: 6px;
    padding: 1px 0;
    flex-shrink: 0;
  }}
  body.device-tablet .hue-scene-row::-webkit-scrollbar {{
    display: none;
  }}
  body.device-tablet .hue-scene-pill {{
    appearance: none;
    border: 1px solid rgba(255, 255, 255, 0.18);
    background: rgba(255, 255, 255, 0.08);
    color: inherit;
    border-radius: 999px;
    padding: 5px 11px;
    font-size: clamp(11px, 1.15cqw, 13.5px);
    font-weight: 700;
    line-height: 1.1;
    cursor: pointer;
    flex-shrink: 0;
    transition: background 0.16s ease, border-color 0.16s ease, transform 0.1s ease;
    white-space: nowrap;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-slider-wrap,
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-action-pill {{
    flex-shrink: 0;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-slider-pct {{
    display: none;
  }}
  body.device-tablet .w-ha-tiles.hue-tiles-adaptive {{
    grid-template-columns: repeat(var(--hue-cols, 2), minmax(0, 1fr));
    grid-auto-rows: minmax(0, 1fr);
    gap: clamp(10px, 1.2cqw, 18px);
  }}
  /* Philips Hue Tile: self-contained sizing via --hue-tw/--hue-th (works on Chrome 96+ Android WebView & modern browsers) */
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-tile {{
    overflow: hidden;
    padding: clamp(12px, min(1.5cqw, 2.2cqh), 22px);
    gap: clamp(8px, 1.2cqh, 16px);
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-tile .ha-ico {{
    width: clamp(34px, min(calc(16 * var(--hue-tw, 3px)), calc(20 * var(--hue-th, 3px))), 68px);
    height: clamp(34px, min(calc(16 * var(--hue-tw, 3px)), calc(20 * var(--hue-th, 3px))), 68px);
    border-radius: clamp(10px, calc(4 * var(--hue-tw, 3px)), 20px);
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-tile .ha-switch,
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-hero.hue-hero-tablet .ha-switch {{
    --sw-w: clamp(46px, min(calc(18 * var(--hue-tw, 3px)), calc(22 * var(--hue-th, 3px))), 66px);
    --sw-h: clamp(26px, min(calc(10.5 * var(--hue-tw, 3px)), calc(13 * var(--hue-th, 3px))), 38px);
    --sw-t: clamp(18px, min(calc(7.6 * var(--hue-tw, 3px)), calc(9.5 * var(--hue-th, 3px))), 28px);
    width: var(--sw-w);
    height: var(--sw-h);
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-row.hue-row-tablet .ha-switch {{
    --sw-w: clamp(46px, min(calc(14 * var(--hue-rw, 4px)), calc(52 * var(--hue-rh, 1px))), 62px);
    --sw-h: clamp(26px, min(calc(8.2 * var(--hue-rw, 4px)), calc(32 * var(--hue-rh, 1px))), 36px);
    --sw-t: clamp(18px, min(calc(6 * var(--hue-rw, 4px)), calc(24 * var(--hue-rh, 1px))), 26px);
    width: var(--sw-w);
    height: var(--sw-h);
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-tile .ha-switch-thumb,
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-hero.hue-hero-tablet .ha-switch-thumb,
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-row.hue-row-tablet .ha-switch-thumb {{
    width: var(--sw-t);
    height: var(--sw-t);
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-tile .ha-switch.on .ha-switch-thumb,
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-hero.hue-hero-tablet .ha-switch.on .ha-switch-thumb,
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-row.hue-row-tablet .ha-switch.on .ha-switch-thumb {{
    transform: translateX(calc(var(--sw-w) - var(--sw-t) - 9px));
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-tile .ha-tile-val {{
    font-size: clamp(12px, min(calc(5.2 * var(--hue-tw, 3px)), calc(7.5 * var(--hue-th, 3px))), 20px);
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-tile .ha-tile-lbl {{
    font-size: clamp(17px, min(calc(8.6 * var(--hue-tw, 3px)), calc(13 * var(--hue-th, 3px))), 36px);
    line-height: 1.14;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .hue-tile-kind {{
    font-size: clamp(10px, min(calc(4 * var(--hue-tw, 3px)), calc(5.5 * var(--hue-th, 3px))), 14px);
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    opacity: 0.56;
    margin-top: 3px;
    line-height: 1.1;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-tile .ha-swatch {{
    width: clamp(20px, min(calc(8 * var(--hue-tw, 3px)), calc(9.5 * var(--hue-th, 3px))), 34px);
    height: clamp(20px, min(calc(8 * var(--hue-tw, 3px)), calc(9.5 * var(--hue-th, 3px))), 34px);
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-tile .ha-slider-wrap,
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-tile .ha-action-pill {{
    --hue-sh: clamp(34px, calc(15 * var(--hue-th, 3px)), 54px);
    height: var(--hue-sh);
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-tile .ha-slider-fill,
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-hero.hue-hero-tablet .ha-slider-fill,
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-row.hue-row-tablet .ha-slider-fill {{
    min-width: var(--hue-sh, 42px);
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-tile .ha-slider-thumb,
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-hero.hue-hero-tablet .ha-slider-thumb,
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-row.hue-row-tablet .ha-slider-thumb {{
    width: calc(var(--hue-sh, 42px) - 10px);
    height: calc(var(--hue-sh, 42px) - 10px);
  }}
  body.device-tablet .ha-tile-top.hue-tile-top-inline,
  body.device-tablet .ha-hero-top.hue-hero-top-inline {{
    gap: 12px;
    align-items: center;
  }}
  body.device-tablet .hue-tile-inline-lbl,
  body.device-tablet .hue-hero-inline-lbl {{
    display: none;
    flex: 1 1 auto;
    min-width: 0;
    font-size: clamp(19px, min(calc(6.6 * var(--hue-tw, 3px)), calc(20 * var(--hue-th, 1.5px))), 32px);
    font-weight: 800;
    letter-spacing: -0.02em;
    line-height: 1.12;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }}
  /* Step 1 compact: pull heading LARGE into the top row with icon & switch; keep brightness slider */
  body.device-tablet .card[data-widget-type="philips_hue"] .hue-compact .ha-tile-mid,
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-hero.hue-compact .hue-hero-mid {{
    display: none;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .hue-compact .hue-tile-inline-lbl,
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-hero.hue-compact .hue-hero-inline-lbl {{
    display: block;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .hue-compact .ha-swatches {{
    display: none;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .hue-compact .ha-ico {{
    width: clamp(32px, calc(22 * var(--hue-th, 1.6px)), 44px);
    height: clamp(32px, calc(22 * var(--hue-th, 1.6px)), 44px);
    flex-shrink: 0;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .hue-compact .ha-slider-wrap,
  body.device-tablet .card[data-widget-type="philips_hue"] .hue-compact .ha-action-pill {{
    --hue-sh: clamp(32px, calc(22 * var(--hue-th, 1.6px)), 44px);
    height: var(--hue-sh);
  }}
  /* Step 2 ultra-compact: only hide brightness slider when there is truly no vertical room left */
  body.device-tablet .card[data-widget-type="philips_hue"] .hue-ultra-compact .ha-ctrl-dock {{
    display: none;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .hue-ultra-compact .ha-tile-top,
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-hero.hue-ultra-compact .ha-hero-top {{
    margin: auto 0;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .hue-ultra-compact .hue-tile-inline-lbl,
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-hero.hue-ultra-compact .hue-hero-inline-lbl {{
    font-size: clamp(18px, min(calc(7.2 * var(--hue-tw, 3px)), calc(32 * var(--hue-th, 1px))), 34px);
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .hue-narrow .ha-tile-val {{
    display: none;
  }}

  /* Philips Hue Single-Control Hero: uses 100% of widget height & width with progressive compacting */
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-hero.hue-hero-tablet {{
    height: 100%;
    width: 100%;
    justify-content: space-between;
    padding: clamp(14px, min(2.4cqw, 3.6cqh), 30px);
    gap: clamp(10px, 2cqh, 20px);
    overflow: hidden;
  }}
  body.device-tablet.theme-light .card[data-widget-type="philips_hue"] .ha-hero.hue-hero-tablet {{
    border-color: rgba(15, 23, 42, 0.15);
    background: linear-gradient(165deg, rgba(255, 255, 255, 0.64) 0%, rgba(241, 245, 249, 0.42) 100%);
    backdrop-filter: blur(10px);
    -webkit-backdrop-filter: blur(10px);
    box-shadow:
      inset 0 1.5px 0 rgba(255, 255, 255, 0.85),
      inset 0 -2px 0 rgba(15, 23, 42, 0.08),
      0 6px 18px rgba(15, 23, 42, 0.10);
    color: #0f172a;
  }}
  body.device-tablet.style-mcm.theme-light .card[data-widget-type="philips_hue"] .ha-hero.hue-hero-tablet {{
    border-color: rgba(120, 104, 86, 0.30);
    background: linear-gradient(165deg, rgba(252, 248, 240, 0.62) 0%, rgba(235, 226, 210, 0.44) 100%);
    color: #1c1917;
  }}
  body.device-tablet.style-mcm.theme-dark .card[data-widget-type="philips_hue"] .ha-hero.hue-hero-tablet {{
    border-color: rgba(243, 236, 225, 0.16);
    background: linear-gradient(165deg, rgba(255, 248, 235, 0.06) 0%, rgba(16, 13, 11, 0.72) 50%, rgba(8, 7, 6, 0.84) 100%);
    color: #f3ece1;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-hero.hue-hero-tablet .ha-ico {{
    width: clamp(38px, min(calc(14 * var(--hue-tw, 5px)), calc(20 * var(--hue-th, 4px))), 78px);
    height: clamp(38px, min(calc(14 * var(--hue-tw, 5px)), calc(20 * var(--hue-th, 4px))), 78px);
    border-radius: clamp(12px, calc(3.6 * var(--hue-tw, 5px)), 22px);
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .hue-hero-mid {{
    flex: 1 1 auto;
    display: flex;
    flex-direction: column;
    justify-content: center;
    min-height: 0;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-hero.hue-hero-tablet .ha-hero-lbl {{
    font-size: clamp(22px, min(calc(10.5 * var(--hue-tw, 5px)), calc(17 * var(--hue-th, 4px))), 54px);
    font-weight: 800;
    line-height: 1.08;
    letter-spacing: -0.025em;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .hue-hero-kind {{
    font-size: clamp(11px, min(calc(3.4 * var(--hue-tw, 5px)), calc(5.2 * var(--hue-th, 4px))), 16px);
    font-weight: 700;
    letter-spacing: 0.1em;
    text-transform: uppercase;
    opacity: 0.58;
    margin-top: 6px;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-hero.hue-hero-tablet .ha-swatch {{
    width: clamp(24px, min(calc(7.5 * var(--hue-tw, 5px)), calc(9.5 * var(--hue-th, 4px))), 40px);
    height: clamp(24px, min(calc(7.5 * var(--hue-tw, 5px)), calc(9.5 * var(--hue-th, 4px))), 40px);
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-hero.hue-hero-tablet .ha-slider-wrap,
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-hero.hue-hero-tablet .ha-action-pill {{
    --hue-sh: clamp(38px, calc(15 * var(--hue-th, 4px)), 60px);
    height: var(--hue-sh);
  }}

  /* Philips Hue Tactile List: stretches rows across 100% of widget space with inline brightness sliders */
  body.device-tablet .card[data-widget-type="philips_hue"] .w-ha.hue-list-tablet {{
    display: grid;
    grid-template-columns: repeat(var(--hue-list-cols, 1), minmax(0, 1fr));
    grid-auto-rows: minmax(0, 1fr);
    gap: clamp(8px, 1.0cqw, 14px);
    height: 100%;
    width: 100%;
    min-height: 0;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-row.hue-row-tablet {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: clamp(10px, calc(2.2 * var(--hue-rw, 5px)), 18px);
    padding: clamp(8px, 1.2cqh, 16px) clamp(12px, 1.8cqw, 22px);
    border: 1.5px solid rgba(255, 255, 255, 0.14);
    border-radius: clamp(12px, 1.6cqw, 20px);
    background: linear-gradient(165deg, rgba(255, 255, 255, 0.06) 0%, rgba(10, 13, 20, 0.60) 55%, rgba(5, 7, 12, 0.76) 100%);
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.15), 0 4px 14px rgba(0, 0, 0, 0.28);
    min-width: 0;
    min-height: 0;
    font-size: 16px;
    transition: background 0.18s ease, border-color 0.18s ease, box-shadow 0.18s ease, transform 0.10s ease;
  }}
  body.device-tablet.theme-light .card[data-widget-type="philips_hue"] .ha-row.hue-row-tablet {{
    border-color: rgba(15, 23, 42, 0.14);
    background: linear-gradient(165deg, rgba(255, 255, 255, 0.66) 0%, rgba(241, 245, 249, 0.44) 100%);
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.85), 0 4px 12px rgba(15, 23, 42, 0.08);
    color: #0f172a;
  }}
  body.device-tablet.style-mcm.theme-light .card[data-widget-type="philips_hue"] .ha-row.hue-row-tablet {{
    border-color: rgba(120, 104, 86, 0.28);
    background: linear-gradient(165deg, rgba(252, 248, 240, 0.64) 0%, rgba(235, 226, 210, 0.44) 100%);
    color: #1c1917;
  }}
  body.device-tablet.style-mcm.theme-dark .card[data-widget-type="philips_hue"] .ha-row.hue-row-tablet {{
    border-color: rgba(243, 236, 225, 0.16);
    background: linear-gradient(165deg, rgba(255, 248, 235, 0.06) 0%, rgba(16, 13, 11, 0.72) 55%, rgba(8, 7, 6, 0.84) 100%);
    color: #f3ece1;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-row.hue-row-tablet.ha-row-on {{
    background: linear-gradient(155deg, rgba(var(--ha-rgb, 245, 158, 11), 0.24) 0%, rgba(var(--ha-rgb, 245, 158, 11), 0.09) 60%, rgba(8, 12, 20, 0.70) 100%) !important;
    border-color: rgba(var(--ha-rgb, 245, 158, 11), 0.65) !important;
    box-shadow: 0 6px 18px rgba(var(--ha-rgb, 245, 158, 11), 0.16), inset 0 1px 0 rgba(var(--ha-rgb, 245, 158, 11), 0.38) !important;
    color: #f8fafc !important;
  }}
  body.device-tablet.theme-light .card[data-widget-type="philips_hue"] .ha-row.hue-row-tablet.ha-row-on {{
    background: linear-gradient(155deg, rgba(var(--ha-rgb, 245, 158, 11), 0.28) 0%, rgba(255, 255, 255, 0.64) 100%) !important;
    border-color: rgba(var(--ha-rgb, 245, 158, 11), 0.68) !important;
    color: #0f172a !important;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-row.hue-row-tablet.ha-unavail {{
    opacity: 0.50;
    cursor: default;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-row.hue-row-tablet .ha-ico {{
    width: clamp(32px, min(calc(9 * var(--hue-rw, 5px)), calc(54 * var(--hue-rh, 1px))), 50px);
    height: clamp(32px, min(calc(9 * var(--hue-rw, 5px)), calc(54 * var(--hue-rh, 1px))), 50px);
    border-radius: clamp(9px, calc(2 * var(--hue-rw, 5px)), 14px);
    background: linear-gradient(155deg, rgba(255, 255, 255, 0.14), rgba(255, 255, 255, 0.04));
    border: 1.5px solid rgba(255, 255, 255, 0.16);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-row.hue-row-tablet .ha-ico svg {{
    width: 54%;
    height: 54%;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-row.hue-row-tablet.ha-row-on .ha-ico {{
    background: radial-gradient(circle at 30% 25%, rgba(var(--ha-rgb, 245, 158, 11), 0.46), rgba(var(--ha-rgb, 245, 158, 11), 0.18));
    border-color: rgba(var(--ha-rgb, 245, 158, 11), 0.78);
    color: rgb(var(--ha-rgb, 245, 158, 11));
    box-shadow: 0 0 16px rgba(var(--ha-rgb, 245, 158, 11), 0.36);
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-row.hue-row-tablet .ha-lbl-wrap {{
    gap: clamp(10px, calc(2 * var(--hue-rw, 5px)), 16px);
    flex: 1 1 auto;
    min-width: 0;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .hue-row-text {{
    display: flex;
    flex-direction: column;
    min-width: 0;
    gap: 2px;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-row.hue-row-tablet .ha-lbl {{
    font-size: clamp(16px, min(calc(4.2 * var(--hue-rw, 5px)), calc(30 * var(--hue-rh, 1px))), 26px);
    font-weight: 800;
    letter-spacing: -0.015em;
    line-height: 1.15;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .hue-row-kind {{
    font-size: clamp(10px, min(calc(2.2 * var(--hue-rw, 5px)), calc(15 * var(--hue-rh, 1px))), 12.5px);
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    opacity: 0.56;
    line-height: 1.05;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-row.hue-row-tablet .hue-row-slider {{
    --hue-sh: clamp(30px, calc(48 * var(--hue-rh, 1px)), 44px);
    height: var(--hue-sh);
    flex: 0 1 clamp(120px, calc(34 * var(--hue-rw, 5px)), 280px);
    min-width: 110px;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-row.hue-row-tablet .ha-tile-val {{
    font-size: clamp(12px, min(calc(3.2 * var(--hue-rw, 5px)), calc(22 * var(--hue-rh, 1px))), 18px);
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .ha-row.hue-row-tablet.ha-row-on .ha-tile-val {{
    opacity: 1;
    color: rgb(var(--ha-rgb, 245, 158, 11));
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .hue-list-no-slider .hue-row-slider {{
    display: none;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .hue-list-compact-h .hue-row-kind {{
    display: none;
  }}
  body.device-tablet .card[data-widget-type="philips_hue"] .hue-list-narrow .ha-tile-val {{
    display: none;
  }}
  body.device-tablet .hue-scene-pill:active {{
    transform: scale(0.96);
  }}
  body.device-tablet .hue-scene-pill.active {{
    background: rgba(var(--ha-rgb, 245, 158, 11), 0.34);
    border-color: rgba(var(--ha-rgb, 245, 158, 11), 0.78);
    box-shadow: 0 0 10px rgba(var(--ha-rgb, 245, 158, 11), 0.25);
  }}
  body.device-tablet.theme-light .hue-scene-pill {{
    background: rgba(15, 23, 42, 0.06);
    border-color: rgba(15, 23, 42, 0.16);
  }}
  body.device-tablet.theme-light .hue-scene-pill.active {{
    background: rgba(var(--ha-rgb, 245, 158, 11), 0.24);
    border-color: rgba(var(--ha-rgb, 245, 158, 11), 0.65);
  }}
  body.device-tablet .w-ha-tiles {{
    grid-template-columns: repeat(2, minmax(0, 1fr));
    grid-auto-rows: 1fr;
    gap: clamp(12px, 1.5cqw, 22px);
    height: 100%;
    width: 100%;
  }}
  body.device-tablet .w-ha-tiles.w-ha-tiles-3col {{
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }}
  body.device-tablet .ha-tile {{
    border: 1.5px solid rgba(255, 255, 255, 0.16);
    background: linear-gradient(165deg, rgba(255, 255, 255, 0.06) 0%, rgba(10, 13, 20, 0.62) 48%, rgba(5, 7, 12, 0.78) 100%);
    border-radius: clamp(16px, 2cqw, 26px);
    padding: clamp(16px, min(2.2cqw, 3.2cqh), 28px);
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    gap: clamp(10px, 1.8cqh, 20px);
    min-width: 0;
    min-height: 0;
    box-shadow:
      inset 0 1.5px 0 rgba(255, 255, 255, 0.18),
      inset 0 -2px 0 rgba(0, 0, 0, 0.45),
      0 8px 22px rgba(0, 0, 0, 0.34);
    transition: background 0.18s ease, border-color 0.18s ease, box-shadow 0.18s ease, transform 0.10s ease;
  }}
  body.device-tablet.theme-light .ha-tile {{
    border-color: rgba(15, 23, 42, 0.15);
    background: linear-gradient(165deg, rgba(255, 255, 255, 0.64) 0%, rgba(241, 245, 249, 0.42) 100%);
    backdrop-filter: blur(10px);
    -webkit-backdrop-filter: blur(10px);
    box-shadow:
      inset 0 1.5px 0 rgba(255, 255, 255, 0.85),
      inset 0 -2px 0 rgba(15, 23, 42, 0.08),
      0 6px 18px rgba(15, 23, 42, 0.10);
    color: #0f172a;
  }}
  body.device-tablet.style-mcm.theme-light .ha-tile {{
    border-color: rgba(120, 104, 86, 0.30);
    background: linear-gradient(165deg, rgba(252, 248, 240, 0.62) 0%, rgba(235, 226, 210, 0.44) 100%);
    color: #1c1917;
  }}
  body.device-tablet.style-mcm.theme-dark .ha-tile {{
    border-color: rgba(243, 236, 225, 0.16);
    background: linear-gradient(165deg, rgba(255, 248, 235, 0.06) 0%, rgba(16, 13, 11, 0.72) 50%, rgba(8, 7, 6, 0.84) 100%);
    color: #f3ece1;
  }}
  body.device-tablet .ha-tile.ha-unavail,
  body.device-tablet .ha-hero.ha-unavail {{
    opacity: 0.50;
    cursor: default;
  }}
  body.device-tablet .ha-tile-top {{
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
  }}
  body.device-tablet .ha-tile .ha-ico,
  body.device-tablet .ha-hero .ha-ico {{
    width: clamp(48px, min(5.8cqw, 12.5cqh), 80px);
    height: clamp(48px, min(5.8cqw, 12.5cqh), 80px);
    border-radius: clamp(14px, 1.6cqw, 22px);
    background: linear-gradient(155deg, rgba(255, 255, 255, 0.14), rgba(255, 255, 255, 0.04));
    border: 1.5px solid rgba(255, 255, 255, 0.16);
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.22), 0 4px 12px rgba(0, 0, 0, 0.28);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
    transition: background 0.18s ease, color 0.18s ease, box-shadow 0.18s ease, border-color 0.18s ease;
  }}
  body.device-tablet.theme-light .ha-tile .ha-ico,
  body.device-tablet.theme-light .ha-hero .ha-ico {{
    background: linear-gradient(155deg, rgba(255, 255, 255, 0.72), rgba(15, 23, 42, 0.06));
    border-color: rgba(15, 23, 42, 0.14);
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.9), 0 3px 8px rgba(15, 23, 42, 0.08);
  }}
  body.device-tablet .ha-tile .ha-ico svg,
  body.device-tablet .ha-hero .ha-ico svg {{
    width: 52%;
    height: 52%;
  }}
  body.device-tablet .ha-tile-on .ha-ico,
  body.device-tablet .ha-hero-on .ha-ico {{
    background: radial-gradient(circle at 30% 25%, rgba(var(--ha-rgb, 56, 189, 248), 0.48), rgba(var(--ha-rgb, 56, 189, 248), 0.20));
    border-color: rgba(var(--ha-rgb, 56, 189, 248), 0.78);
    color: rgb(var(--ha-rgb, 56, 189, 248));
    box-shadow: 0 0 24px rgba(var(--ha-rgb, 56, 189, 248), 0.42), inset 0 1px 0 rgba(255, 255, 255, 0.35);
  }}
  /* Tactile Physical Pill Toggle Switch */
  body.device-tablet .ha-switch-wrap {{
    display: inline-flex;
    align-items: center;
    gap: clamp(8px, 1cqw, 14px);
    flex-shrink: 0;
  }}
  body.device-tablet .ha-switch {{
    position: relative;
    width: clamp(50px, min(5.2cqw, 9.5cqh), 68px);
    height: clamp(28px, min(3.0cqw, 5.4cqh), 38px);
    border-radius: 999px;
    background: rgba(0, 0, 0, 0.42);
    border: 1.5px solid rgba(255, 255, 255, 0.18);
    box-shadow: inset 0 2px 6px rgba(0, 0, 0, 0.55);
    display: inline-flex;
    align-items: center;
    padding: 3px;
    transition: background 0.2s ease, border-color 0.2s ease, box-shadow 0.2s ease;
  }}
  body.device-tablet.theme-light .ha-switch {{
    background: rgba(15, 23, 42, 0.16);
    border-color: rgba(15, 23, 42, 0.18);
    box-shadow: inset 0 2px 5px rgba(15, 23, 42, 0.18);
  }}
  body.device-tablet .ha-switch-thumb {{
    width: clamp(20px, min(2.2cqw, 4.0cqh), 29px);
    height: clamp(20px, min(2.2cqw, 4.0cqh), 29px);
    border-radius: 50%;
    background: linear-gradient(180deg, #ffffff 0%, #dbe2ea 100%);
    box-shadow: 0 2px 6px rgba(0, 0, 0, 0.42), inset 0 1px 0 #ffffff;
    transform: translateX(0);
    transition: transform 0.2s cubic-bezier(0.22, 1, 0.36, 1), background 0.2s ease;
  }}
  body.device-tablet .ha-switch.on {{
    background: rgba(var(--ha-rgb, 56, 189, 248), 0.78);
    border-color: rgba(var(--ha-rgb, 56, 189, 248), 0.95);
    box-shadow: inset 0 1px 4px rgba(0, 0, 0, 0.25), 0 0 14px rgba(var(--ha-rgb, 56, 189, 248), 0.45);
  }}
  body.device-tablet .ha-switch.on .ha-switch-thumb {{
    transform: translateX(calc(clamp(50px, min(5.2cqw, 9.5cqh), 68px) - clamp(20px, min(2.2cqw, 4.0cqh), 29px) - 9px));
  }}
  body.device-tablet .ha-tile-val {{
    font-size: clamp(13px, min(1.5cqw, 3.4cqh), 21px);
    font-weight: 800;
    letter-spacing: 0.02em;
    opacity: 0.82;
    font-variant-numeric: tabular-nums;
  }}
  body.device-tablet .ha-tile-val-unavail {{
    padding: 5px 12px;
    border-radius: 999px;
    background: rgba(255, 255, 255, 0.07);
    border: 1px solid rgba(255, 255, 255, 0.12);
    opacity: 0.72;
  }}
  body.device-tablet .ha-tile-on .ha-tile-val {{
    opacity: 1;
    color: rgb(var(--ha-rgb, 56, 189, 248));
  }}
  body.device-tablet .ha-tile-mid {{
    flex: 1 1 auto;
    display: flex;
    flex-direction: column;
    justify-content: center;
    min-height: 0;
  }}
  body.device-tablet .ha-tile-lbl {{
    font-size: clamp(19px, min(2.55cqw, 5.8cqh), 34px);
    font-weight: 800;
    line-height: 1.15;
    letter-spacing: -0.02em;
    white-space: normal;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
    overflow: hidden;
  }}
  body.device-tablet .ha-ctrl-dock {{
    display: flex;
    flex-direction: column;
    gap: 10px;
    width: 100%;
    flex-shrink: 0;
  }}
  body.device-tablet .ha-swatches {{
    display: flex;
    align-items: center;
    gap: clamp(7px, 0.9cqw, 12px);
    flex-wrap: wrap;
  }}
  body.device-tablet .ha-swatch {{
    width: clamp(24px, min(2.6cqw, 5.0cqh), 36px);
    height: clamp(24px, min(2.6cqw, 5.0cqh), 36px);
    border-radius: 50%;
    border: 2px solid rgba(255, 255, 255, 0.55);
    box-shadow: 0 3px 8px rgba(0, 0, 0, 0.35), inset 0 1px 2px rgba(255, 255, 255, 0.5);
    cursor: pointer;
    padding: 0;
    flex-shrink: 0;
    transition: transform 0.12s ease, box-shadow 0.12s ease;
  }}
  body.device-tablet .ha-swatch:active {{
    transform: scale(0.86);
  }}
  /* Tactile Recessed Slider Groove + Physical Thumb Knob */
  body.device-tablet .ha-slider-wrap {{
    position: relative;
    height: clamp(42px, 7.0cqh, 56px);
    border-radius: 999px;
    background: rgba(0, 0, 0, 0.42);
    border: 1.5px solid rgba(255, 255, 255, 0.16);
    box-shadow: inset 0 2px 6px rgba(0, 0, 0, 0.55), 0 1px 0 rgba(255, 255, 255, 0.10);
    overflow: hidden;
    display: flex;
    align-items: center;
    justify-content: flex-end;
    padding: 0 16px;
    touch-action: none;
    user-select: none;
  }}
  body.device-tablet.theme-light .ha-slider-wrap {{
    background: rgba(15, 23, 42, 0.12);
    border-color: rgba(15, 23, 42, 0.16);
    box-shadow: inset 0 2px 5px rgba(15, 23, 42, 0.16), 0 1px 0 rgba(255, 255, 255, 0.75);
  }}
  body.device-tablet .ha-slider-fill {{
    position: absolute;
    inset: 0 auto 0 0;
    min-width: clamp(42px, 7.0cqh, 56px);
    width: var(--ha-pct, 0%);
    background: linear-gradient(90deg, rgba(var(--ha-rgb, 56, 189, 248), 0.45), rgba(var(--ha-rgb, 56, 189, 248), 0.88));
    border-radius: 999px;
    pointer-events: none;
    z-index: 2;
    overflow: hidden;
    transition: width 0.08s cubic-bezier(0.22, 1, 0.36, 1);
  }}
  body.device-tablet .ha-slider-wrap.is-dragging .ha-slider-fill {{
    transition: none;
  }}
  body.device-tablet .ha-slider-wrap[style*="--ha-pct:0%"] .ha-slider-fill,
  body.device-tablet .ha-slider-wrap[style*="--ha-pct: 0%"] .ha-slider-fill {{
    background: transparent;
  }}
  /* Wordless processing feedback: luminous sheen sweep + breathing thumb ring */
  body.device-tablet .ha-slider-wrap.is-pending .ha-slider-fill::after {{
    content: "";
    position: absolute;
    inset: 0;
    background: linear-gradient(110deg, transparent 20%, rgba(255, 255, 255, 0.42) 50%, transparent 80%);
    transform: translateX(-100%);
    animation: haSliderSheen 1.05s ease-in-out infinite;
  }}
  body.device-tablet .ha-slider-wrap.is-pending .ha-slider-thumb {{
    animation: haThumbPulse 0.95s ease-in-out infinite;
  }}
  body.device-tablet .ha-slider-wrap.is-settled .ha-slider-thumb {{
    animation: haThumbSettle 0.28s cubic-bezier(0.34, 1.56, 0.64, 1);
  }}
  body.device-tablet .ha-tile.is-pending .ha-switch,
  body.device-tablet .ha-hero.is-pending .ha-switch,
  body.device-tablet .ha-tile.is-pending .ha-led,
  body.device-tablet .ha-hero.is-pending .ha-led {{
    animation: haSwitchPulse 0.9s ease-in-out infinite;
  }}
  @keyframes haSliderSheen {{
    0% {{ transform: translateX(-100%); }}
    100% {{ transform: translateX(120%); }}
  }}
  @keyframes haThumbPulse {{
    0%, 100% {{ box-shadow: 0 2px 8px rgba(0, 0, 0, 0.40), 0 0 0 0 rgba(var(--ha-rgb, 56, 189, 248), 0.75); }}
    50% {{ box-shadow: 0 2px 10px rgba(0, 0, 0, 0.40), 0 0 0 6px rgba(var(--ha-rgb, 56, 189, 248), 0.15); }}
  }}
  @keyframes haThumbSettle {{
    0% {{ transform: translateY(-50%) scale(1); }}
    45% {{ transform: translateY(-50%) scale(1.12); }}
    100% {{ transform: translateY(-50%) scale(1); }}
  }}
  @keyframes haSwitchPulse {{
    0%, 100% {{ opacity: 1; }}
    50% {{ opacity: 0.58; }}
  }}
  body.device-tablet .ha-slider-thumb {{
    position: absolute;
    top: 50%;
    right: 4px;
    width: calc(clamp(42px, 7.0cqh, 56px) - 10px);
    height: calc(clamp(42px, 7.0cqh, 56px) - 10px);
    transform: translateY(-50%);
    border-radius: 50%;
    background: linear-gradient(180deg, #ffffff 0%, #dce3eb 100%);
    border: 1.5px solid rgba(0, 0, 0, 0.18);
    box-shadow: 0 2px 8px rgba(0, 0, 0, 0.40), inset 0 1.5px 0 #ffffff;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    color: #1e293b;
    pointer-events: none;
  }}
  body.device-tablet .ha-slider-ico {{
    width: 54%;
    height: 54%;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    pointer-events: none;
  }}
  body.device-tablet .ha-slider-ico svg {{ width: 100%; height: 100%; }}
  body.device-tablet .ha-slider-pct {{
    position: relative;
    z-index: 2;
    font-size: clamp(13px, 1.5cqw, 18px);
    font-weight: 800;
    font-variant-numeric: tabular-nums;
    pointer-events: none;
    text-shadow: 0 1px 2px rgba(0, 0, 0, 0.35);
  }}
  body.device-tablet .ha-slider-input {{
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    margin: 0;
    opacity: 0;
    pointer-events: none;
  }}
  /* Tactile Action / Status Button Bar for Switch-Only Tiles */
  body.device-tablet .ha-action-pill {{
    height: clamp(42px, 7.0cqh, 56px);
    border-radius: 999px;
    background: linear-gradient(180deg, rgba(255, 255, 255, 0.10) 0%, rgba(255, 255, 255, 0.04) 100%);
    border: 1.5px solid rgba(255, 255, 255, 0.16);
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.18), 0 3px 8px rgba(0, 0, 0, 0.28);
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 10px;
    padding: 0 16px;
    font-size: clamp(13px, 1.5cqw, 18px);
    font-weight: 800;
    letter-spacing: 0.02em;
    transition: background 0.18s ease, border-color 0.18s ease, box-shadow 0.18s ease;
  }}
  body.device-tablet.theme-light .ha-action-pill {{
    background: linear-gradient(180deg, rgba(255, 255, 255, 0.72) 0%, rgba(241, 245, 249, 0.45) 100%);
    border-color: rgba(15, 23, 42, 0.15);
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.9), 0 2px 6px rgba(15, 23, 42, 0.08);
  }}
  body.device-tablet .ha-tile-on .ha-action-pill,
  body.device-tablet .ha-hero-on .ha-action-pill {{
    background: linear-gradient(180deg, rgba(var(--ha-rgb, 56, 189, 248), 0.34) 0%, rgba(var(--ha-rgb, 56, 189, 248), 0.18) 100%);
    border-color: rgba(var(--ha-rgb, 56, 189, 248), 0.65);
  }}
  body.device-tablet .ha-led {{
    width: 10px;
    height: 10px;
    border-radius: 50%;
    background: rgba(255, 255, 255, 0.28);
    border: 1px solid rgba(255, 255, 255, 0.25);
    transition: background 0.18s ease, box-shadow 0.18s ease;
  }}
  body.device-tablet.theme-light .ha-led {{
    background: rgba(15, 23, 42, 0.22);
    border-color: rgba(15, 23, 42, 0.20);
  }}
  body.device-tablet .ha-tile-on .ha-led,
  body.device-tablet .ha-hero-on .ha-led {{
    background: rgb(var(--ha-rgb, 56, 189, 248));
    box-shadow: 0 0 10px rgba(var(--ha-rgb, 56, 189, 248), 0.9);
  }}
  /* Adaptive light/dark RGB channel selection so bright/daylight-white Hue lights stay crisp in Light Mode */
  body.device-tablet [data-ha-entity] {{
    --ha-rgb: var(--ha-rgb-dark, 56, 189, 248);
  }}
  body.device-tablet.theme-light [data-ha-entity] {{
    --ha-rgb: var(--ha-rgb-light, var(--ha-rgb-dark, 217, 119, 6));
  }}
  body.device-tablet .ha-tile-on,
  body.device-tablet .ha-hero-on {{
    background: linear-gradient(155deg, rgba(var(--ha-rgb, 56, 189, 248), 0.26) 0%, rgba(var(--ha-rgb, 56, 189, 248), 0.10) 58%, rgba(8, 12, 20, 0.70) 100%) !important;
    border-color: rgba(var(--ha-rgb, 56, 189, 248), 0.68) !important;
    box-shadow:
      0 10px 26px rgba(var(--ha-rgb, 56, 189, 248), 0.18),
      inset 0 1.5px 0 rgba(var(--ha-rgb, 56, 189, 248), 0.42),
      inset 0 -2px 0 rgba(0, 0, 0, 0.45) !important;
    color: #f8fafc !important;
  }}
  body.device-tablet.theme-light .ha-tile-on,
  body.device-tablet.theme-light .ha-hero-on {{
    background: linear-gradient(155deg, rgba(var(--ha-rgb, 56, 189, 248), 0.30) 0%, rgba(255, 255, 255, 0.60) 100%) !important;
    border-color: rgba(var(--ha-rgb, 56, 189, 248), 0.72) !important;
    color: #0f172a !important;
  }}
  /* Multi-light Room/Zone/Group Live Gradient Mix (Philips Hue & Home Assistant) */
  body.device-tablet .ha-has-grad .ha-slider-fill {{
    background: var(--ha-grad);
  }}
  body.device-tablet.theme-light .ha-has-grad .ha-slider-fill {{
    background: var(--ha-grad-light, var(--ha-grad));
  }}
  body.device-tablet .ha-has-grad .ha-switch.on {{
    background: var(--ha-grad);
    border-color: rgba(255, 255, 255, 0.42);
  }}
  body.device-tablet.theme-light .ha-has-grad .ha-switch.on {{
    background: var(--ha-grad-light, var(--ha-grad));
    border-color: rgba(15, 23, 42, 0.22);
  }}
  body.device-tablet .ha-tile-on.ha-has-grad,
  body.device-tablet .ha-hero-on.ha-has-grad,
  body.device-tablet .ha-row-on.ha-has-grad {{
    background: var(--ha-grad-soft) !important;
  }}
  body.device-tablet.theme-light .ha-tile-on.ha-has-grad,
  body.device-tablet.theme-light .ha-hero-on.ha-has-grad,
  body.device-tablet.theme-light .ha-row-on.ha-has-grad {{
    background: var(--ha-grad-soft-light) !important;
  }}
  body.device-tablet .ha-tile-on.ha-has-grad .ha-ico,
  body.device-tablet .ha-hero-on.ha-has-grad .ha-ico,
  body.device-tablet .ha-row-on.ha-has-grad .ha-ico {{
    background: var(--ha-grad-ico);
  }}
  body.device-tablet.theme-light .ha-tile-on.ha-has-grad .ha-ico,
  body.device-tablet.theme-light .ha-hero-on.ha-has-grad .ha-ico,
  body.device-tablet.theme-light .ha-row-on.ha-has-grad .ha-ico {{
    background: var(--ha-grad-ico-light, var(--ha-grad-ico));
  }}
  body.device-tablet .ha-hero {{
    padding: clamp(18px, 2.4cqw, 30px);
    gap: 14px;
    border: 1.5px solid rgba(255, 255, 255, 0.16);
    background: linear-gradient(165deg, rgba(255, 255, 255, 0.06) 0%, rgba(8, 11, 18, 0.64) 100%);
    border-radius: clamp(16px, 2.2cqw, 26px);
    box-shadow: inset 0 1.5px 0 rgba(255, 255, 255, 0.18), 0 8px 22px rgba(0, 0, 0, 0.32);
  }}
  body.device-tablet .ha-hero-top {{
    justify-content: space-between;
  }}
  body.device-tablet [data-ha-toggleable="1"] {{
    cursor: pointer;
    transition: transform 0.10s ease, opacity 0.12s ease, background 0.18s ease, border-color 0.18s ease, box-shadow 0.18s ease;
  }}
  body.device-tablet [data-ha-toggleable="1"]:active {{
    transform: translateY(1px) scale(0.982);
  }}
  body.device-tablet .kl-btn {{
    background: rgba(2, 6, 15, 0.46);
    border-color: rgba(var(--kl-acc-rgb, 255, 255, 255), 0.28);
  }}
  body.device-tablet .kl-btn:hover {{
    background: rgba(var(--kl-acc-rgb, 255, 255, 255), 0.18);
    border-color: rgba(var(--kl-acc-rgb, 255, 255, 255), 0.52);
  }}
  body.device-tablet.theme-light .kl-btn {{
    background: rgba(255, 255, 255, 0.38);
    border-color: rgba(15, 23, 42, 0.14);
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.65);
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    color: #0f172a !important;
  }}
  body.device-tablet.theme-light .card-bg-glass .kl-btn {{
    background: rgba(255, 255, 255, 0.30);
  }}
  body.device-tablet.theme-light .kl-btn .kl-sub {{
    color: rgba(15, 23, 42, 0.74) !important;
  }}
  /* --- Per-Widget Accent Colors, Glass Tints & Custom Text Color --- */
  body.device-tablet .card-has-accent.card-bg-glass,
  body.device-tablet .card-has-accent.card-bg-solid {{
    border-color: rgba(var(--w-accent-rgb), 0.46) !important;
  }}
  body.device-tablet .card-has-accent.card-tint-tinted.card-bg-glass,
  body.device-tablet .card-has-accent.card-tint-tinted.card-bg-solid {{
    background: linear-gradient(160deg, rgba(var(--w-accent-rgb), var(--w-tint-a, 0.42)) 0%, rgba(var(--w-accent-rgb), var(--w-tint-a2, 0.22)) 55%, rgba(15, 23, 42, 0.64) 100%) !important;
    border-color: rgba(var(--w-accent-rgb), 0.68) !important;
    box-shadow: 0 12px 34px rgba(2, 6, 23, 0.36), inset 0 1px 0 rgba(var(--w-accent-rgb), 0.35) !important;
  }}
  body.device-tablet.theme-light .card-has-accent.card-tint-tinted.card-bg-glass,
  body.device-tablet.theme-light .card-has-accent.card-tint-tinted.card-bg-solid {{
    background: linear-gradient(160deg, rgba(var(--w-accent-rgb), var(--w-tint-a, 0.36)) 0%, rgba(var(--w-accent-rgb), var(--w-tint-a2, 0.18)) 58%, rgba(255, 255, 255, 0.80) 100%) !important;
    border-color: rgba(var(--w-accent-rgb), 0.62) !important;
  }}
  body.device-tablet .card-has-accent.card-tint-gradient.card-bg-glass,
  body.device-tablet .card-has-accent.card-tint-gradient.card-bg-solid {{
    background: radial-gradient(ellipse at 15% 0%, rgba(var(--w-accent-rgb), var(--w-tint-a, 0.58)) 0%, rgba(var(--w-accent-rgb), var(--w-tint-a2, 0.24)) 50%, rgba(15, 23, 42, 0.72) 100%) !important;
    border-color: rgba(var(--w-accent-rgb), 0.76) !important;
    box-shadow: 0 12px 38px rgba(var(--w-accent-rgb), 0.22), 0 10px 28px rgba(2, 6, 23, 0.40) !important;
  }}
  body.device-tablet.theme-light .card-has-accent.card-tint-gradient.card-bg-glass,
  body.device-tablet.theme-light .card-has-accent.card-tint-gradient.card-bg-solid {{
    background: radial-gradient(ellipse at 15% 0%, rgba(var(--w-accent-rgb), var(--w-tint-a, 0.46)) 0%, rgba(var(--w-accent-rgb), var(--w-tint-a2, 0.20)) 52%, rgba(255, 255, 255, 0.84) 100%) !important;
    border-color: rgba(var(--w-accent-rgb), 0.65) !important;
  }}
  body.device-tablet .card.card-sb-top.card-tint-tinted,
  body.device-tablet .card.card-sb-bottom.card-tint-tinted,
  body.device-tablet .card.card-sb-pill.card-tint-tinted {{
    background: linear-gradient(90deg, rgba(var(--w-accent-rgb), var(--w-tint-a, 0.46)) 0%, rgba(var(--w-accent-rgb), var(--w-tint-a2, 0.28)) 50%, rgba(var(--w-accent-rgb), var(--w-tint-a, 0.46)) 100%) !important;
    border-color: rgba(var(--w-accent-rgb), 0.68) !important;
  }}
  body.device-tablet .card-has-accent:not(.card-tint-tinted):not(.card-tint-gradient) .card-title {{
    color: var(--w-accent) !important;
    border-bottom-color: rgba(var(--w-accent-rgb), 0.28) !important;
  }}
  body.device-tablet .card-has-accent.card-tint-tinted .card-title,
  body.device-tablet .card-has-accent.card-tint-gradient .card-title {{
    color: inherit !important;
    opacity: 0.92;
    border-bottom-color: rgba(255, 255, 255, 0.24) !important;
  }}
  body.device-tablet.theme-light .card-has-accent.card-tint-tinted .card-title,
  body.device-tablet.theme-light .card-has-accent.card-tint-gradient .card-title {{
    border-bottom-color: rgba(15, 23, 42, 0.20) !important;
  }}
  body.device-tablet .card-has-accent .wx-icon svg,
  body.device-tablet .card-has-accent .wx-day-icon svg,
  body.device-tablet .card-has-accent .comp-icon svg,
  body.device-tablet .card-has-accent .ha-ico,
  body.device-tablet .card-has-accent .sb-icon {{
    color: var(--w-accent) !important;
    filter: drop-shadow(0 2px 8px rgba(var(--w-accent-rgb), 0.32));
  }}
  body.device-tablet .card-has-accent .wx-day-precip {{
    color: var(--w-accent) !important;
  }}
  body.device-tablet .card-has-accent .w-hourly svg path,
  body.device-tablet .card-has-accent .w-hourly svg polyline {{
    stroke: var(--w-accent) !important;
  }}
  body.device-tablet .card-has-accent .w-hourly svg rect {{
    fill: rgba(var(--w-accent-rgb), 0.40) !important;
    stroke: var(--w-accent) !important;
  }}
  body.device-tablet .card-has-accent .w-hourly svg circle {{
    fill: var(--w-accent) !important;
  }}
  body.device-tablet .card-has-accent .ha-tile-on,
  body.device-tablet .card-has-accent .ha-hero-on {{
    background: rgba(var(--w-accent-rgb), 0.26) !important;
    border-color: rgba(var(--w-accent-rgb), 0.60) !important;
  }}
  body.device-tablet .card-custom-text,
  body.device-tablet .card-custom-text .clock-time,
  body.device-tablet .card-custom-text .clock-date,
  body.device-tablet .card-custom-text .wx-temp,
  body.device-tablet .card-custom-text .wx-cond,
  body.device-tablet .card-custom-text .feed-title,
  body.device-tablet .card-custom-text .quote-text {{
    color: var(--w-text) !important;
  }}
  body.device-tablet .card[data-widget-type="weather"],
  body.device-tablet .card[data-widget-type="hourly_weather"],
  body.device-tablet .card[data-widget-type="sun_moon_aqi"],
  body.device-tablet .card[data-widget-type="feeds"],
  body.device-tablet .card[data-widget-type="calendar"],
  body.device-tablet .card[data-widget-type="stocks"],
  body.device-tablet .card[data-widget-type="ha_camera"],
  body.device-tablet .card[data-widget-type="todos"],
  body.device-tablet .card[data-widget-type="quote"],
  body.device-tablet .card[data-widget-type="ai_briefing"],
  body.device-tablet .card[data-widget-type="ai_prompt"] {{
    cursor: pointer;
  }}
  body.device-tablet .feed-item,
  body.device-tablet .ev-row,
  body.device-tablet .todo-item {{
    cursor: pointer;
  }}
  body.device-tablet .page-bg-img {{
    filter: none !important;
    transform: scale(1.03);
  }}
  /* Phase 1 Tablet Polish: Ambient blurred photo framing, clock accents, semantic stocks, HA dark glow, habits, QR */
  body.device-tablet .w-photo-contain .photo-frame {{
    background: #0f172a;
    position: relative;
  }}
  body.device-tablet .w-photo-contain .photo-blur-bg {{
    display: block;
    position: absolute;
    inset: -12%;
    width: 124%;
    height: 124%;
    object-fit: cover;
    filter: blur(26px) saturate(135%) brightness(0.72);
    transform: scale(1.06);
    z-index: 0;
    pointer-events: none;
  }}
  body.device-tablet .w-photo-contain .photo-fg {{
    position: relative;
    z-index: 1;
  }}
  body.device-tablet .w-photo .photo-cap {{
    position: absolute;
    left: 0; right: 0; bottom: 0;
    padding: 18px 14px 8px;
    background: linear-gradient(to top, rgba(2, 6, 23, 0.82) 0%, rgba(2, 6, 23, 0.0) 100%);
    color: #f8fafc !important;
    text-shadow: 0 1px 4px rgba(0, 0, 0, 0.65);
    z-index: 2;
    border-radius: 0 0 8px 8px;
  }}
  body.device-tablet .hand-sec-swiss {{
    color: #ef4444;
    opacity: 1 !important;
  }}
  body.device-tablet .hand-sec-braun {{
    color: #f59e0b;
    stroke: #f59e0b;
  }}
  body.device-tablet .braun-cap {{
    fill: #f59e0b;
  }}
  body.device-tablet .w-hourly .hourly-area {{
    fill: rgba(56, 189, 248, 0.16) !important;
  }}
  body.device-tablet.style-mcm .w-hourly .hourly-area {{
    fill: rgba(217, 93, 57, 0.16) !important;
  }}
  body.device-tablet .wx-current {{
    min-width: 0;
    overflow: hidden;
  }}
  body.device-tablet .wx-sub {{
    display: flex;
    flex-wrap: wrap;
    row-gap: 2px;
    column-gap: 6px;
  }}
  body.device-tablet .stk-up {{
    color: #34d399 !important;
    border-color: rgba(52, 211, 153, 0.55) !important;
  }}
  body.device-tablet.theme-light .stk-up {{
    color: #059669 !important;
    border-color: rgba(5, 150, 105, 0.50) !important;
  }}
  body.device-tablet .stk-down {{
    color: #fb7185 !important;
    border-color: rgba(251, 113, 133, 0.55) !important;
  }}
  body.device-tablet.theme-light .stk-down {{
    color: #e11d48 !important;
    border-color: rgba(225, 29, 72, 0.50) !important;
  }}
  body.device-tablet.style-mcm.theme-light .stk-hero-svg polyline {{
    stroke: #D98A1A;
    stroke-width: 2.6;
  }}
  body.device-tablet.style-mcm.theme-light .stk-hero-svg polygon {{
    fill: #D98A1A;
    opacity: 0.16;
  }}
  body.device-tablet.style-mcm.theme-light .stk-hero-dot {{
    background: #D98A1A;
  }}
  body.device-tablet.style-mcm.theme-dark .stk-hero-svg polyline {{
    stroke: #f59e0b;
    stroke-width: 2.6;
  }}
  body.device-tablet.style-mcm.theme-dark .stk-hero-svg polygon {{
    fill: #f59e0b;
    opacity: 0.16;
  }}
  body.device-tablet.style-mcm.theme-dark .stk-hero-dot {{
    background: #f59e0b;
  }}
  body.device-tablet.style-mcm.theme-dark .ha-tile-on,
  body.device-tablet.style-mcm.theme-dark .ha-hero-on,
  body.device-tablet.style-mcm.theme-dark .ha-row-on {{
    background: linear-gradient(155deg, rgba(var(--ha-rgb, 217, 93, 57), 0.28) 0%, rgba(var(--ha-rgb, 217, 93, 57), 0.11) 58%, rgba(16, 13, 11, 0.72) 100%) !important;
    border-color: rgba(var(--ha-rgb, 224, 112, 76), 0.72) !important;
    box-shadow: 0 10px 26px rgba(var(--ha-rgb, 217, 93, 57), 0.18), inset 0 1.5px 0 rgba(var(--ha-rgb, 245, 158, 11), 0.38) !important;
    color: #f8fafc !important;
  }}
  body.device-tablet.style-mcm.theme-dark .ha-tile-on.ha-has-grad,
  body.device-tablet.style-mcm.theme-dark .ha-hero-on.ha-has-grad,
  body.device-tablet.style-mcm.theme-dark .ha-row-on.ha-has-grad {{
    background: var(--ha-grad-soft) !important;
  }}
  body.device-tablet.theme-dark .wc-word {{
    color: rgba(243, 236, 225, 0.26);
  }}
  body.device-tablet.theme-dark .empty-msg {{
    color: rgba(243, 236, 225, 0.72);
  }}
  body.device-tablet.theme-dark .qr-svg {{
    background: #e8e2d5;
    padding: 8px;
    border-radius: 10px;
  }}
  body.device-tablet.style-mcm .hab-hdr .hab-col-lbl:nth-child(8) {{
    color: #d95d39;
  }}
  body.device-tablet.style-mcm .hab-row .hab-cell:nth-child(8) .hab-dot.hab-on {{
    background: #d95d39;
    border-color: #d95d39;
  }}
  body.device-tablet .card[data-widget-type="photo"] {{
    cursor: pointer;
  }}
  @media (prefers-reduced-motion: no-preference) {{
    body.device-tablet .card[data-widget-type="weather"]:active,
    body.device-tablet .card[data-widget-type="hourly_weather"]:active,
    body.device-tablet .card[data-widget-type="sun_moon_aqi"]:active,
    body.device-tablet .card[data-widget-type="feeds"]:active,
    body.device-tablet .card[data-widget-type="calendar"]:active,
    body.device-tablet .card[data-widget-type="stocks"]:active,
    body.device-tablet .card[data-widget-type="ha_camera"]:active,
    body.device-tablet .card[data-widget-type="photo"]:active,
    body.device-tablet .card[data-widget-type="quote"]:active,
    body.device-tablet .card[data-widget-type="ai_briefing"]:active,
    body.device-tablet .card[data-widget-type="ai_prompt"]:active {{
      transform: scale(0.985);
    }}
  }}
  @keyframes flipDigit {{
    0% {{ transform: perspective(520px) rotateX(-86deg); opacity: 0.35; }}
    60% {{ transform: perspective(520px) rotateX(10deg); opacity: 1; }}
    100% {{ transform: perspective(520px) rotateX(0deg); opacity: 1; }}
  }}
  body.device-tablet .flip-tile.flip-anim {{
    animation: flipDigit 0.42s cubic-bezier(0.22, 1, 0.36, 1);
    transform-origin: center center;
  }}

  /* --- Mid-Century Modern Theme Preset (Warm Parchment Light & Walnut Lounge Dark) --- */
  body.device-tablet.style-mcm {{
    font-family: "Jost", "Futura", "Avenir Next", "Century Gothic", -apple-system, sans-serif;
    letter-spacing: 0.01em;
  }}
  body.device-tablet.style-mcm.theme-light {{
    background: radial-gradient(circle at 14% 12%, #FAF6EE 0%, #F4EFE6 52%, #EAE2D3 100%);
    color: #231F1C;
  }}
  body.device-tablet.style-mcm.theme-dark {{
    background: radial-gradient(circle at 18% 14%, #26211D 0%, #1C1917 58%, #151210 100%);
    color: #F3ECE1;
  }}
  body.device-tablet.style-mcm .card {{
    border-radius: {mcm_radius_px}px;
  }}
  body.device-tablet.style-mcm.theme-light .card-bg-solid {{
    background: rgba(238, 230, 216, 0.94) !important;
    backdrop-filter: none !important;
    -webkit-backdrop-filter: none !important;
    box-shadow: 0 3px 0 rgba(35, 31, 28, 0.07), 0 8px 20px rgba(35, 31, 28, 0.05) !important;
  }}
  body.device-tablet.style-mcm.theme-dark .card-bg-solid {{
    background: rgba(12, 10, 9, 0.97) !important;
    backdrop-filter: none !important;
    -webkit-backdrop-filter: none !important;
    box-shadow: 0 3px 0 rgba(0, 0, 0, 0.46), 0 10px 26px rgba(0, 0, 0, 0.44) !important;
  }}
  body.device-tablet.style-mcm.theme-light .card-bg-glass {{
    background: linear-gradient(148deg, rgba(255, 252, 245, 0.66) 0%, rgba(238, 230, 216, 0.38) 52%, rgba(234, 224, 206, 0.48) 100%) !important;
    backdrop-filter: blur(18px) saturate(145%) brightness(1.03) !important;
    -webkit-backdrop-filter: blur(18px) saturate(145%) brightness(1.03) !important;
    box-shadow:
      inset 0 2px 0 rgba(255, 253, 248, 0.92),
      inset 0 -1px 0 rgba(35, 31, 28, 0.14),
      inset 1px 0 0 rgba(255, 253, 248, 0.50),
      0 10px 26px rgba(35, 31, 28, 0.12) !important;
  }}
  body.device-tablet.style-mcm.theme-dark .card-bg-glass {{
    background: linear-gradient(148deg, rgba(255, 248, 235, 0.04) 0%, rgba(11, 9, 8, 0.82) 38%, rgba(7, 6, 5, 0.91) 100%) !important;
    backdrop-filter: blur(18px) saturate(135%) brightness(0.76) !important;
    -webkit-backdrop-filter: blur(18px) saturate(135%) brightness(0.76) !important;
    box-shadow:
      inset 0 1.5px 0 rgba(255, 248, 235, 0.22),
      inset 0 -1px 0 rgba(0, 0, 0, 0.68),
      inset 1px 0 0 rgba(255, 248, 235, 0.07),
      0 12px 32px rgba(0, 0, 0, 0.58) !important;
  }}
  body.device-tablet.style-mcm .card-sb-top,
  body.device-tablet.style-mcm .card-sb-bottom {{
    border-left: none !important;
    border-right: none !important;
  }}
  body.device-tablet.style-mcm .card-sb-top.card-bg-solid,
  body.device-tablet.style-mcm .card-sb-bottom.card-bg-solid {{
    border-radius: 0 !important;
  }}
  body.device-tablet.style-mcm .card-sb-top.card-bg-glass {{
    border-radius: 0 0 18px 18px !important;
  }}
  body.device-tablet.style-mcm .card-sb-bottom.card-bg-glass {{
    border-radius: 18px 18px 0 0 !important;
  }}
  body.device-tablet.style-mcm.theme-light .card-sb-top.card-bg-solid {{
    background: #EAE2D3 !important;
    box-shadow: none !important;
    border-bottom: 1.5px solid #C8BCAA !important;
  }}
  body.device-tablet.style-mcm.theme-light .card-sb-bottom.card-bg-solid {{
    background: #EAE2D3 !important;
    box-shadow: none !important;
    border-top: 1.5px solid #C8BCAA !important;
  }}
  body.device-tablet.style-mcm.theme-dark .card-sb-top.card-bg-solid {{
    background: #231F1B !important;
    box-shadow: none !important;
    border-bottom: 1.5px solid rgba(243, 236, 225, 0.14) !important;
  }}
  body.device-tablet.style-mcm.theme-dark .card-sb-bottom.card-bg-solid {{
    background: #231F1B !important;
    box-shadow: none !important;
    border-top: 1.5px solid rgba(243, 236, 225, 0.14) !important;
  }}
  body.device-tablet.style-mcm.theme-light .card-sb-top.card-bg-glass {{
    border-bottom: 1px solid rgba(35, 31, 28, 0.14) !important;
  }}
  body.device-tablet.style-mcm.theme-light .card-sb-bottom.card-bg-glass {{
    border-top: 1px solid rgba(35, 31, 28, 0.14) !important;
  }}
  body.device-tablet.style-mcm.theme-dark .card-sb-top.card-bg-glass {{
    border-bottom: 1px solid rgba(255, 248, 235, 0.16) !important;
  }}
  body.device-tablet.style-mcm.theme-dark .card-sb-bottom.card-bg-glass {{
    border-top: 1px solid rgba(255, 248, 235, 0.16) !important;
  }}
  /* Unified Tablet Status Bar surface overrides (Scrim, Transparent, and Accent Tints across all themes incl. MCM) */
  body.device-tablet .card.card-sb-top.card-bg-scrim {{
    background: linear-gradient(180deg, rgba(6, 10, 18, 0.52) 0%, rgba(6, 10, 18, 0.14) 100%) !important;
    backdrop-filter: blur(4px) !important;
    -webkit-backdrop-filter: blur(4px) !important;
    border-color: transparent !important;
    box-shadow: none !important;
  }}
  body.device-tablet .card.card-sb-bottom.card-bg-scrim {{
    background: linear-gradient(0deg, rgba(6, 10, 18, 0.52) 0%, rgba(6, 10, 18, 0.14) 100%) !important;
    backdrop-filter: blur(4px) !important;
    -webkit-backdrop-filter: blur(4px) !important;
    border-color: transparent !important;
    box-shadow: none !important;
  }}
  body.device-tablet .card.card-sb-pill.card-bg-scrim {{
    background: rgba(6, 10, 18, 0.28) !important;
    backdrop-filter: blur(4px) !important;
    -webkit-backdrop-filter: blur(4px) !important;
    border-color: transparent !important;
    box-shadow: 0 0 22px 6px rgba(6, 10, 18, 0.22) !important;
  }}
  body.device-tablet.theme-light .card.card-sb-top.card-bg-scrim {{
    background: linear-gradient(180deg, rgba(255, 255, 255, 0.56) 0%, rgba(255, 255, 255, 0.14) 100%) !important;
  }}
  body.device-tablet.theme-light .card.card-sb-bottom.card-bg-scrim {{
    background: linear-gradient(0deg, rgba(255, 255, 255, 0.56) 0%, rgba(255, 255, 255, 0.14) 100%) !important;
  }}
  body.device-tablet.theme-light .card.card-sb-pill.card-bg-scrim {{
    background: rgba(255, 255, 255, 0.34) !important;
    box-shadow: 0 0 20px 6px rgba(255, 255, 255, 0.28) !important;
  }}
  body.device-tablet .card.card-sb-top.card-bg-transparent,
  body.device-tablet .card.card-sb-bottom.card-bg-transparent,
  body.device-tablet .card.card-sb-pill.card-bg-transparent {{
    background: transparent !important;
    backdrop-filter: none !important;
    -webkit-backdrop-filter: none !important;
    border-color: transparent !important;
    box-shadow: none !important;
  }}
  body.device-tablet .card.card-sb-top.card-tint-tinted:not(.card-bg-transparent),
  body.device-tablet .card.card-sb-bottom.card-tint-tinted:not(.card-bg-transparent),
  body.device-tablet .card.card-sb-pill.card-tint-tinted:not(.card-bg-transparent),
  body.device-tablet.style-mcm .card.card-sb-top.card-tint-tinted:not(.card-bg-transparent),
  body.device-tablet.style-mcm .card.card-sb-bottom.card-tint-tinted:not(.card-bg-transparent),
  body.device-tablet.style-mcm .card.card-sb-pill.card-tint-tinted:not(.card-bg-transparent) {{
    background: linear-gradient(90deg, rgba(var(--w-accent-rgb), var(--w-tint-a, 0.46)) 0%, rgba(var(--w-accent-rgb), var(--w-tint-a2, 0.28)) 50%, rgba(var(--w-accent-rgb), var(--w-tint-a, 0.46)) 100%) !important;
    border-color: rgba(var(--w-accent-rgb), 0.68) !important;
  }}
  body.device-tablet .card.card-sb-top.card-has-text-color .w-sb,
  body.device-tablet .card.card-sb-bottom.card-has-text-color .w-sb,
  body.device-tablet .card.card-sb-pill.card-has-text-color .w-sb {{
    color: var(--w-text-color) !important;
  }}
  body.device-tablet.style-mcm .card-title {{
    font-weight: 700;
    letter-spacing: 0.15em;
    text-transform: uppercase;
    font-size: 0.72em;
    padding-bottom: 0.35em;
    margin-bottom: 0.55em;
  }}
  body.device-tablet.style-mcm.theme-light .card-title {{
    color: #6E5D4F;
    border-bottom: 1.5px solid rgba(35, 31, 28, 0.14);
  }}
  body.device-tablet.style-mcm.theme-dark .card-title {{
    color: #DDA137;
    border-bottom: 1.5px solid rgba(243, 236, 225, 0.14);
  }}
  body.device-tablet.style-mcm .clock-time,
  body.device-tablet.style-mcm .wx-temp,
  body.device-tablet.style-mcm .stk-price,
  body.device-tablet.style-mcm .stk-hero-price {{
    font-family: "Jost", "Futura", sans-serif;
    font-variant-numeric: tabular-nums;
    letter-spacing: -0.025em;
  }}
  body.device-tablet.style-mcm .cal-time,
  body.device-tablet.style-mcm .stk-pct,
  body.device-tablet.style-mcm .sb-item {{
    font-family: "IBM Plex Mono", ui-monospace, monospace;
  }}
  body.device-tablet.style-mcm .wx-icon svg,
  body.device-tablet.style-mcm .wx-day-icon svg,
  body.device-tablet.style-mcm .comp-icon svg {{
    color: #D98A1A;
    filter: none !important;
  }}
  body.device-tablet.style-mcm.theme-dark .wx-icon svg,
  body.device-tablet.style-mcm.theme-dark .wx-day-icon svg,
  body.device-tablet.style-mcm.theme-dark .comp-icon svg {{
    color: #E5A93B;
  }}
  body.device-tablet.style-mcm .wx-day-precip {{
    color: #2A6F72;
  }}
  body.device-tablet.style-mcm.theme-dark .wx-day-precip {{
    color: #5BB5B8;
  }}
  body.device-tablet.style-mcm .w-hourly svg path,
  body.device-tablet.style-mcm .w-hourly svg polyline {{
    stroke: #D95D39 !important;
    stroke-width: 3.5px !important;
  }}
  body.device-tablet.style-mcm .w-hourly svg circle {{
    fill: #DDA137 !important;
    stroke: #231F1C !important;
  }}
  body.device-tablet.style-mcm .w-hourly svg rect {{
    fill: rgba(42, 111, 114, 0.32) !important;
    stroke: #2A6F72 !important;
  }}
  body.device-tablet.style-mcm.theme-light .w-hourly svg text {{
    fill: #231F1C !important;
    stroke: none;
  }}
  body.device-tablet.style-mcm.theme-dark .w-hourly svg text {{
    fill: #F3ECE1 !important;
    stroke: none;
  }}
  body.device-tablet.style-mcm.theme-light .card-bg-halo .w-hourly svg text {{
    stroke: rgba(244, 239, 230, 0.94);
  }}
  body.device-tablet.style-mcm.theme-dark .card-bg-halo .w-hourly svg text {{
    stroke: rgba(28, 25, 23, 0.94);
  }}
  body.device-tablet.style-mcm.theme-light .ha-tile-on,
  body.device-tablet.style-mcm.theme-light .ha-hero-on,
  body.device-tablet.style-mcm.theme-light .ha-row-on {{
    background: linear-gradient(155deg, rgba(var(--ha-rgb, 217, 93, 57), 0.24) 0%, rgba(252, 248, 240, 0.62) 100%) !important;
    border-color: rgba(var(--ha-rgb, 217, 93, 57), 0.70) !important;
    color: #231F1C !important;
  }}
  body.device-tablet.style-mcm.theme-light .ha-tile-on.ha-has-grad,
  body.device-tablet.style-mcm.theme-light .ha-hero-on.ha-has-grad,
  body.device-tablet.style-mcm.theme-light .ha-row-on.ha-has-grad {{
    background: var(--ha-grad-soft-light) !important;
  }}
  body.device-tablet.style-mcm.theme-light .kl-btn {{
    background: rgba(244, 239, 230, 0.42);
    border: 1.5px solid rgba(120, 104, 86, 0.28);
    border-radius: {mcm_radius_px}px;
    box-shadow: inset 0 1px 0 rgba(255, 253, 248, 0.62);
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    color: #1C1917 !important;
  }}
  body.device-tablet.style-mcm.theme-light .card-bg-glass .kl-btn {{
    background: rgba(244, 239, 230, 0.30);
  }}
  body.device-tablet.style-mcm.theme-light .kl-btn .kl-sub {{
    color: rgba(28, 25, 23, 0.74) !important;
  }}
  body.device-tablet.style-mcm.theme-dark .kl-btn {{
    background: rgba(8, 7, 6, 0.56);
    border: 1.5px solid rgba(243, 236, 225, 0.16);
    border-radius: {mcm_radius_px}px;
    color: #F3ECE1 !important;
  }}
  body.device-tablet.style-mcm.theme-dark .kl-btn .kl-sub {{
    color: rgba(243, 236, 225, 0.74) !important;
  }}
  body.device-tablet.style-mcm.theme-light .card-has-accent.card-bg-glass,
  body.device-tablet.style-mcm.theme-light .card-has-accent.card-bg-solid {{
    border-color: rgba(var(--w-accent-rgb), 0.78) !important;
    box-shadow: 0 3px 0 rgba(var(--w-accent-rgb), 0.22) !important;
  }}
  body.device-tablet.style-mcm.theme-light .card-has-accent.card-tint-tinted {{
    background: rgba(var(--w-accent-rgb), var(--w-tint-a, 0.24)) !important;
  }}
  body.device-tablet.style-mcm.theme-light .card-has-accent.card-tint-gradient {{
    background: linear-gradient(155deg, rgba(var(--w-accent-rgb), var(--w-tint-a, 0.36)) 0%, rgba(238, 230, 216, 0.96) 100%) !important;
  }}
  body.device-tablet.style-mcm.theme-dark .card-has-accent.card-tint-tinted {{
    background: rgba(var(--w-accent-rgb), var(--w-tint-a, 0.28)) !important;
    border-color: rgba(var(--w-accent-rgb), 0.65) !important;
  }}
  body.device-tablet.style-mcm.theme-dark .card-has-accent.card-tint-gradient {{
    background: linear-gradient(155deg, rgba(var(--w-accent-rgb), var(--w-tint-a, 0.42)) 0%, rgba(38, 34, 30, 0.96) 100%) !important;
    border-color: rgba(var(--w-accent-rgb), 0.72) !important;
  }}
  body.device-tablet.style-mcm.theme-light .feed-src {{
    background: #231F1C;
    color: #F4EFE6;
    border-color: #231F1C;
  }}
  body.device-tablet.style-mcm .mc-today {{
    background: #D95D39 !important;
    color: #F3ECE1 !important;
  }}
  body.device-tablet .card-has-accent .mc-today {{
    background: var(--w-accent) !important;
    color: #ffffff !important;
  }}
  body.device-tablet.style-mcm.theme-dark .feed-src {{
    background: #D95D39;
    color: #F3ECE1;
    border-color: #D95D39;
  }}
  /* Explicit Show/Hide Card Border Toggle (always wins over backdrop defaults in tablet mode) */
  body.device-tablet .card.card-plain:not(.card-sb-top):not(.card-sb-bottom) {{
    border: 1px solid transparent !important;
  }}
  body.device-tablet .card.card-bordered {{
    border: 2px solid rgba(255, 255, 255, 0.34) !important;
  }}
  body.device-tablet.theme-light .card.card-bordered {{
    border: 2px solid rgba(15, 23, 42, 0.28) !important;
  }}
  body.device-tablet.style-mcm.theme-light .card.card-bordered {{
    border: 2px solid #2A2420 !important;
  }}
  body.device-tablet.style-mcm.theme-dark .card.card-bordered {{
    border: 2px solid rgba(243, 236, 225, 0.36) !important;
  }}
  body.device-tablet .card.card-bordered.card-has-accent {{
    border: 2px solid rgba(var(--w-accent-rgb), 0.82) !important;
  }}
  /* Per-card WCAG AA Auto-Contrast (for bright/dark photo regions & strong tints when Text Color is Auto) */
  body.device-tablet .card-auto-dark,
  body.device-tablet .card-auto-dark .clock-time,
  body.device-tablet .card-auto-dark .clock-date,
  body.device-tablet .card-auto-dark .wx-temp,
  body.device-tablet .card-auto-dark .wx-cond,
  body.device-tablet .card-auto-dark .feed-title,
  body.device-tablet .card-auto-dark .quote-text,
  body.device-tablet .card-auto-dark .card-title {{
    color: #1c1917 !important;
  }}
  body.device-tablet .card-auto-dark .wx-loc,
  body.device-tablet .card-auto-dark .wx-sub,
  body.device-tablet .card-auto-dark .feed-summ,
  body.device-tablet .card-auto-dark .astro-sub,
  body.device-tablet .card-auto-dark .astro-grid .k,
  body.device-tablet .card-auto-dark .clock-subdate {{
    color: rgba(28, 25, 23, 0.78) !important;
  }}
  body.device-tablet .card-auto-light,
  body.device-tablet .card-auto-light .clock-time,
  body.device-tablet .card-auto-light .clock-date,
  body.device-tablet .card-auto-light .wx-temp,
  body.device-tablet .card-auto-light .wx-cond,
  body.device-tablet .card-auto-light .feed-title,
  body.device-tablet .card-auto-light .quote-text,
  body.device-tablet .card-auto-light .card-title {{
    color: #f8fafc !important;
  }}
  body.device-tablet .card-auto-light .wx-loc,
  body.device-tablet .card-auto-light .wx-sub,
  body.device-tablet .card-auto-light .feed-summ,
  body.device-tablet .card-auto-light .astro-sub,
  body.device-tablet .card-auto-light .astro-grid .k,
  body.device-tablet .card-auto-light .clock-subdate {{
    color: rgba(248, 250, 252, 0.80) !important;
  }}
  @supports (color: contrast-color(red)) {{
    body.device-tablet .card-has-accent.card-tint-tinted:not(.card-custom-text) {{
      color: contrast-color(rgb(var(--w-surface-rgb, 15, 23, 42)));
    }}
  }}

  /* --- Antique OS Theme Preset (4 Surface Eras: 98 Solid, Aero Glass, Win10 Acrylic, Desktop Gadget) --- */
  /* Placed last in stylesheet so Antique OS cleanly overrides default glass/tint/auto-light rules */
  body.device-tablet.style-antique {{
    background: #008080 !important;
    color: #000000 !important;
    font-family: "Tahoma", "MS Sans Serif", "Segoe UI", Geneva, sans-serif;
    letter-spacing: 0;
  }}

  /* ===== 1. 98 SOLID (.card-bg-solid) — Classic 1998 Beveled Windows ===== */
  body.device-tablet.style-antique .card.card-bg-solid,
  body.device-tablet.style-antique .card.card-bg-solid.card-has-accent,
  body.device-tablet.style-antique .card.card-bg-solid.card-tint-tinted,
  body.device-tablet.style-antique .card.card-bg-solid.card-auto-light {{
    border-radius: 0 !important;
    color: #000000 !important;
    background: #c0c0c0 !important;
    backdrop-filter: none !important;
    -webkit-backdrop-filter: none !important;
    border: 2px solid !important;
    border-color: #ffffff #404040 #404040 #ffffff !important;
    box-shadow:
      inset 1px 1px 0 #dfdfdf,
      inset -1px -1px 0 #808080,
      3px 3px 0 rgba(0, 0, 0, 0.35) !important;
  }}
  body.device-tablet.style-antique .card.card-bg-solid .card-title {{
    background: linear-gradient(90deg, #000080 0%, #1084d0 100%) !important;
    color: #ffffff !important;
    font-weight: 700 !important;
    font-size: 0.84em !important;
    letter-spacing: 0.02em !important;
    text-transform: none !important;
    padding: 4px 8px !important;
    margin: -10px -12px 10px -12px !important;
    border-bottom: none !important;
    display: flex !important;
    align-items: center;
    justify-content: space-between;
  }}
  body.device-tablet.style-antique .card.card-bg-solid.card-has-accent .card-title {{
    background: linear-gradient(90deg, color-mix(in srgb, var(--w-accent) 42%, #000000) 0%, color-mix(in srgb, var(--w-accent) 62%, #000000) 100%) !important;
  }}
  body.device-tablet.style-antique .card.card-bg-solid .card-title::after {{
    content: "";
    display: inline-block;
    width: 52px;
    height: 15px;
    flex-shrink: 0;
    background-repeat: no-repeat;
    background-size: 52px 15px;
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='52' height='15' viewBox='0 0 52 15'%3E%3Cg%3E%3Crect x='0' y='0' width='16' height='15' fill='%23c0c0c0'/%3E%3Cpath d='M0 14V0h15' fill='none' stroke='%23ffffff' stroke-width='1.2'/%3E%3Cpath d='M15.5 0v14.5H0' fill='none' stroke='%23404040' stroke-width='1.2'/%3E%3Crect x='4' y='10' width='7' height='2' fill='%23000000'/%3E%3C/g%3E%3Cg transform='translate(18,0)'%3E%3Crect x='0' y='0' width='16' height='15' fill='%23c0c0c0'/%3E%3Cpath d='M0 14V0h15' fill='none' stroke='%23ffffff' stroke-width='1.2'/%3E%3Cpath d='M15.5 0v14.5H0' fill='none' stroke='%23404040' stroke-width='1.2'/%3E%3Crect x='3.5' y='3' width='9' height='8.5' fill='none' stroke='%23000000' stroke-width='1.2'/%3E%3Crect x='3' y='2.5' width='10' height='2.2' fill='%23000000'/%3E%3C/g%3E%3Cg transform='translate(36,0)'%3E%3Crect x='0' y='0' width='16' height='15' fill='%23c0c0c0'/%3E%3Cpath d='M0 14V0h15' fill='none' stroke='%23ffffff' stroke-width='1.2'/%3E%3Cpath d='M15.5 0v14.5H0' fill='none' stroke='%23404040' stroke-width='1.2'/%3E%3Cpath d='M4.5 3.5l7 8M11.5 3.5l-7 8' stroke='%23000000' stroke-width='1.8' stroke-linecap='square'/%3E%3C/g%3E%3C/svg%3E");
  }}

  /* ===== 2. AERO GLASS (.card-bg-glass) — Vista / Windows 7 Glossy Aero ===== */
  body.device-tablet.style-antique .card.card-bg-glass,
  body.device-tablet.style-antique .card.card-bg-glass.card-has-accent,
  body.device-tablet.style-antique .card.card-bg-glass.card-tint-tinted,
  body.device-tablet.style-antique .card.card-bg-glass.card-auto-light {{
    font-family: "Segoe UI", "Tahoma", -apple-system, sans-serif;
    border-radius: 9px !important;
    color: #0f172a !important;
    background:
      linear-gradient(135deg, rgba(255, 255, 255, 0.52) 0%, rgba(255, 255, 255, 0.14) 36%, rgba(186, 224, 252, 0.36) 52%, rgba(255, 255, 255, 0.30) 100%),
      rgba(224, 240, 254, 0.72) !important;
    backdrop-filter: blur(18px) saturate(165%) brightness(1.06) !important;
    -webkit-backdrop-filter: blur(18px) saturate(165%) brightness(1.06) !important;
    border: 1px solid rgba(15, 23, 42, 0.48) !important;
    box-shadow:
      inset 0 1px 0 rgba(255, 255, 255, 0.92),
      inset 0 0 0 2px rgba(255, 255, 255, 0.42),
      0 10px 28px rgba(0, 0, 0, 0.38) !important;
  }}
  body.device-tablet.style-antique .card.card-bg-glass.card-has-accent {{
    background:
      linear-gradient(135deg, rgba(255, 255, 255, 0.56) 0%, rgba(255, 255, 255, 0.16) 36%, rgba(var(--w-accent-rgb, 56, 189, 248), 0.26) 55%, rgba(255, 255, 255, 0.34) 100%),
      rgba(232, 242, 252, 0.76) !important;
  }}
  body.device-tablet.style-antique .card.card-bg-glass .card-title {{
    background: linear-gradient(180deg, rgba(255, 255, 255, 0.62) 0%, rgba(186, 224, 252, 0.34) 50%, rgba(125, 190, 242, 0.38) 51%, rgba(210, 236, 255, 0.45) 100%) !important;
    color: #0b1628 !important;
    text-shadow: 0 0 8px rgba(255, 255, 255, 0.95), 0 0 3px rgba(255, 255, 255, 0.95);
    font-weight: 700 !important;
    font-size: 0.85em !important;
    text-transform: none !important;
    letter-spacing: 0.01em !important;
    padding: 5px 10px !important;
    margin: -10px -12px 10px -12px !important;
    border-bottom: 1px solid rgba(15, 23, 42, 0.22) !important;
    border-radius: 7px 7px 0 0;
    display: flex !important;
    align-items: center;
    justify-content: space-between;
  }}
  body.device-tablet.style-antique .card.card-bg-glass.card-has-accent .card-title {{
    background: linear-gradient(180deg, rgba(255, 255, 255, 0.66) 0%, rgba(var(--w-accent-rgb, 56, 189, 248), 0.30) 50%, rgba(var(--w-accent-rgb, 56, 189, 248), 0.44) 51%, rgba(255, 255, 255, 0.42) 100%) !important;
  }}
  body.device-tablet.style-antique .card.card-bg-glass .card-title::after {{
    content: "";
    display: inline-block;
    width: 82px;
    height: 18px;
    flex-shrink: 0;
    background-repeat: no-repeat;
    background-size: 82px 18px;
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='82' height='18' viewBox='0 0 82 18'%3E%3Cdefs%3E%3ClinearGradient id='g' x1='0' y1='0' x2='0' y2='1'%3E%3Cstop offset='0' stop-color='%23ffffff' stop-opacity='0.78'/%3E%3Cstop offset='0.48' stop-color='%23dbeafe' stop-opacity='0.45'/%3E%3Cstop offset='0.52' stop-color='%2393c5fd' stop-opacity='0.48'/%3E%3Cstop offset='1' stop-color='%23eff6ff' stop-opacity='0.65'/%3E%3C/linearGradient%3E%3ClinearGradient id='r' x1='0' y1='0' x2='0' y2='1'%3E%3Cstop offset='0' stop-color='%23f49c91'/%3E%3Cstop offset='0.48' stop-color='%23dc4c3e'/%3E%3Cstop offset='0.52' stop-color='%23b52317'/%3E%3Cstop offset='1' stop-color='%23d85546'/%3E%3C/linearGradient%3E%3C/defs%3E%3Crect x='0.5' y='0.5' width='22' height='17' rx='2' fill='url(%23g)' stroke='%231e293b' stroke-opacity='0.45'/%3E%3Crect x='7' y='11.5' width='9' height='2' rx='0.5' fill='%230f172a'/%3E%3Crect x='23.5' y='0.5' width='22' height='17' rx='2' fill='url(%23g)' stroke='%231e293b' stroke-opacity='0.45'/%3E%3Crect x='29.5' y='4.5' width='10' height='8.5' rx='0.5' fill='none' stroke='%230f172a' stroke-width='1.5'/%3E%3Crect x='29.5' y='4.5' width='10' height='2.2' fill='%230f172a'/%3E%3Crect x='46.5' y='0.5' width='35' height='17' rx='3' fill='url(%23r)' stroke='%235a0f0a' stroke-opacity='0.78'/%3E%3Cpath d='M60 5l8 8M68 5l-8 8' stroke='%23ffffff' stroke-width='2' stroke-linecap='round'/%3E%3C/svg%3E");
  }}

  /* ===== 3. WIN 10 ACRYLIC (.card-bg-scrim) — Flat Dark Frosted Fluent ===== */
  body.device-tablet.style-antique .card.card-bg-scrim,
  body.device-tablet.style-antique .card.card-bg-scrim.card-has-accent,
  body.device-tablet.style-antique .card.card-bg-scrim.card-tint-tinted,
  body.device-tablet.style-antique .card.card-bg-scrim.card-auto-light {{
    font-family: "Segoe UI", -apple-system, sans-serif;
    border-radius: 0 !important;
    color: #f8fafc !important;
    background: rgba(18, 22, 30, 0.80) !important;
    backdrop-filter: blur(24px) saturate(140%) !important;
    -webkit-backdrop-filter: blur(24px) saturate(140%) !important;
    border: 1px solid rgba(255, 255, 255, 0.18) !important;
    box-shadow: 0 8px 28px rgba(0, 0, 0, 0.45) !important;
  }}
  body.device-tablet.style-antique .card.card-bg-scrim.card-has-accent {{
    border-color: rgba(var(--w-accent-rgb, 56, 189, 248), 0.78) !important;
  }}
  body.device-tablet.style-antique .card.card-bg-scrim .card-title {{
    background: rgba(255, 255, 255, 0.04) !important;
    color: #f8fafc !important;
    font-weight: 600 !important;
    font-size: 0.82em !important;
    text-transform: uppercase !important;
    letter-spacing: 0.08em !important;
    padding: 5px 10px !important;
    margin: -10px -12px 10px -12px !important;
    border-bottom: 1px solid rgba(255, 255, 255, 0.12) !important;
    display: flex !important;
    align-items: center;
    justify-content: space-between;
  }}
  body.device-tablet.style-antique .card.card-bg-scrim.card-has-accent .card-title {{
    border-bottom-color: rgba(var(--w-accent-rgb, 56, 189, 248), 0.65) !important;
    color: #ffffff !important;
  }}
  body.device-tablet.style-antique .card.card-bg-scrim .card-title::after {{
    content: "";
    display: inline-block;
    width: 64px;
    height: 14px;
    flex-shrink: 0;
    opacity: 0.82;
    background-repeat: no-repeat;
    background-size: 64px 14px;
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='64' height='14' viewBox='0 0 64 14' fill='none' stroke='%23f8fafc' stroke-width='1.3'%3E%3Cline x1='2' y1='7.5' x2='12' y2='7.5'/%3E%3Crect x='26' y='2.5' width='9' height='9'/%3E%3Cpath d='M51 2.5l9 9M60 2.5l-9 9'/%3E%3C/svg%3E");
  }}

  /* ===== 4. DESKTOP GADGET (.card-bg-transparent) — Floating Chrome-Free ===== */
  body.device-tablet.style-antique .card.card-bg-transparent,
  body.device-tablet.style-antique .card.card-bg-transparent.card-has-accent,
  body.device-tablet.style-antique .card.card-bg-transparent.card-tint-tinted {{
    background: transparent !important;
    border: none !important;
    box-shadow: none !important;
    backdrop-filter: none !important;
    -webkit-backdrop-filter: none !important;
    color: #ffffff !important;
    text-shadow: 0 1px 4px rgba(0, 0, 0, 0.75);
  }}
  body.device-tablet.style-antique .card.card-bg-transparent .card-title {{
    background: transparent !important;
    color: rgba(255, 255, 255, 0.90) !important;
    border-bottom: 1px solid rgba(255, 255, 255, 0.28) !important;
    padding: 0 0 4px 0 !important;
    margin: 0 0 8px 0 !important;
  }}

  /* ===== TASKBAR STATUS BAR (Adapts to its Surface Era) ===== */
  /* 98 Solid Taskbar */
  body.device-tablet.style-antique .card.card-sb-top.card-bg-solid,
  body.device-tablet.style-antique .card.card-sb-bottom.card-bg-solid,
  body.device-tablet.style-antique .card.card-sb-pill.card-bg-solid {{
    background: #c0c0c0 !important;
    border-radius: 0 !important;
    border: 2px solid !important;
    border-color: #ffffff #404040 #404040 #ffffff !important;
    box-shadow: inset 1px 1px 0 #dfdfdf, inset -1px -1px 0 #808080 !important;
    padding: 3px 10px !important;
  }}
  body.device-tablet.style-antique .card.card-bg-solid .w-sb {{
    color: #000000 !important;
    font-size: 14px !important;
    font-weight: 700;
  }}
  body.device-tablet.style-antique .card.card-bg-solid .sb-page {{
    background: #c0c0c0;
    padding: 2px 10px;
    border: 2px solid;
    border-color: #ffffff #404040 #404040 #ffffff;
    box-shadow: inset 1px 1px 0 #dfdfdf;
  }}
  body.device-tablet.style-antique .card.card-bg-solid .sb-upd,
  body.device-tablet.style-antique .card.card-bg-solid .sb-time {{
    background: #c0c0c0;
    color: #000000 !important;
    opacity: 1 !important;
    padding: 2px 8px;
    border: 1.5px solid;
    border-color: #808080 #ffffff #ffffff #808080;
  }}
  /* Aero Glass Taskbar */
  body.device-tablet.style-antique .card.card-sb-top.card-bg-glass,
  body.device-tablet.style-antique .card.card-sb-bottom.card-bg-glass,
  body.device-tablet.style-antique .card.card-sb-pill.card-bg-glass {{
    background: linear-gradient(180deg, rgba(40, 78, 118, 0.72) 0%, rgba(16, 36, 60, 0.82) 50%, rgba(10, 24, 42, 0.88) 51%, rgba(28, 60, 96, 0.78) 100%) !important;
    border-radius: 999px !important;
    border: 1px solid rgba(255, 255, 255, 0.45) !important;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.55), 0 6px 20px rgba(0, 0, 0, 0.45) !important;
    padding: 5px 18px !important;
  }}
  body.device-tablet.style-antique .card.card-bg-glass .w-sb {{
    color: #ffffff !important;
    text-shadow: 0 1px 3px rgba(0, 0, 0, 0.8);
    font-size: 16px !important;
  }}
  body.device-tablet.style-antique .card.card-bg-glass .w-sb svg {{
    color: #ffffff !important;
    opacity: 0.92;
  }}
  /* Win 10 Acrylic Taskbar */
  body.device-tablet.style-antique .card.card-sb-top.card-bg-scrim,
  body.device-tablet.style-antique .card.card-sb-bottom.card-bg-scrim,
  body.device-tablet.style-antique .card.card-sb-pill.card-bg-scrim {{
    background: rgba(14, 18, 26, 0.88) !important;
    border-radius: 0 !important;
    border: 1px solid rgba(255, 255, 255, 0.16) !important;
    box-shadow: 0 4px 16px rgba(0, 0, 0, 0.45) !important;
    padding: 4px 16px !important;
  }}
  body.device-tablet.style-antique .card.card-bg-scrim .w-sb {{
    color: #f8fafc !important;
    font-size: 15px !important;
  }}

  /* ===== INNER WIDGETS FOR LIGHT ANTIQUE ERAS (98 Solid & Aero Glass) ===== */
  body.device-tablet.style-antique .card.card-bg-solid .tz-chip,
  body.device-tablet.style-antique .card.card-bg-solid .up-chip,
  body.device-tablet.style-antique .card.card-bg-solid .cd-badge {{
    background: #ffffff !important;
    color: #000000 !important;
    border-radius: 0 !important;
    border: 2px solid !important;
    border-color: #808080 #ffffff #ffffff #808080 !important;
    box-shadow: inset 1px 1px 0 #404040 !important;
  }}
  body.device-tablet.style-antique .card.card-bg-glass .tz-chip,
  body.device-tablet.style-antique .card.card-bg-glass .up-chip,
  body.device-tablet.style-antique .card.card-bg-glass .cd-badge {{
    background: rgba(255, 255, 255, 0.78) !important;
    color: #0f172a !important;
    border-radius: 6px !important;
    border: 1px solid rgba(15, 23, 42, 0.22) !important;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.9) !important;
  }}
  body.device-tablet.style-antique .card.card-bg-solid .up-ms,
  body.device-tablet.style-antique .card.card-bg-glass .up-ms {{
    color: #006400 !important;
    font-weight: 700;
  }}
  body.device-tablet.style-antique .card.card-bg-solid .wd-track {{
    background: #ffffff !important;
    border-radius: 0 !important;
    border: 2px solid !important;
    border-color: #808080 #ffffff #ffffff #808080 !important;
  }}
  body.device-tablet.style-antique .card.card-bg-solid .wd-fill {{
    background: repeating-linear-gradient(90deg, #000080 0 10px, #ffffff 10px 12px) !important;
  }}
  body.device-tablet.style-antique .card.card-bg-glass .wd-track {{
    background: rgba(255, 255, 255, 0.72) !important;
    border: 1px solid rgba(15, 23, 42, 0.28) !important;
    border-radius: 4px !important;
  }}
  body.device-tablet.style-antique .card.card-bg-glass .wd-fill {{
    background: linear-gradient(180deg, #6ae36a 0%, #2eb82e 50%, #1c991c 51%, #38cc38 100%) !important;
  }}
  /* Raised 98 Buttons & Glossy Aero Tiles */
  body.device-tablet.style-antique .card.card-bg-solid .kl-btn,
  body.device-tablet.style-antique .card.card-bg-solid .kg-tile,
  body.device-tablet.style-antique .card.card-bg-solid .ha-tile {{
    background: #c0c0c0 !important;
    color: #000000 !important;
    border-radius: 0 !important;
    border: 2px solid !important;
    border-color: #ffffff #404040 #404040 #ffffff !important;
    box-shadow: inset 1px 1px 0 #dfdfdf, inset -1px -1px 0 #808080 !important;
  }}
  body.device-tablet.style-antique .card.card-bg-solid .kl-btn:active,
  body.device-tablet.style-antique .card.card-bg-solid .kg-tile:active,
  body.device-tablet.style-antique .card.card-bg-solid .ha-tile:active {{
    border-color: #404040 #ffffff #ffffff #404040 !important;
    box-shadow: inset 1px 1px 0 #808080 !important;
    transform: none !important;
  }}
  body.device-tablet.style-antique .card.card-bg-solid .kl-ico {{
    background: #000080 !important;
    color: #ffffff !important;
    border-radius: 0 !important;
    border: 1.5px solid;
    border-color: #808080 #ffffff #ffffff #808080;
  }}
  body.device-tablet.style-antique .card.card-bg-solid .kg-play-pill {{
    background: #c0c0c0 !important;
    color: #000000 !important;
    border-radius: 0 !important;
    border: 2px solid !important;
    border-color: #ffffff #404040 #404040 #ffffff !important;
    font-weight: 700 !important;
  }}
  body.device-tablet.style-antique .card.card-bg-glass .kl-btn,
  body.device-tablet.style-antique .card.card-bg-glass .kg-tile,
  body.device-tablet.style-antique .card.card-bg-glass .ha-tile {{
    background: linear-gradient(180deg, rgba(255, 255, 255, 0.88) 0%, rgba(235, 244, 252, 0.78) 50%, rgba(215, 232, 248, 0.82) 51%, rgba(240, 248, 255, 0.88) 100%) !important;
    color: #0f172a !important;
    border-radius: 6px !important;
    border: 1px solid rgba(15, 23, 42, 0.24) !important;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.95), 0 2px 6px rgba(0, 0, 0, 0.10) !important;
  }}
  body.device-tablet.style-antique .card.card-bg-glass .kl-ico {{
    background: linear-gradient(180deg, #60a5fa 0%, #2563eb 50%, #1d4ed8 51%, #3b82f6 100%) !important;
    color: #ffffff !important;
    border-radius: 5px !important;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.55);
  }}
  body.device-tablet.style-antique .card.card-bg-glass .kg-play-pill {{
    background: linear-gradient(180deg, #eff6ff 0%, #dbeafe 50%, #bfdbfe 51%, #eff6ff 100%) !important;
    color: #0f172a !important;
    border: 1px solid rgba(29, 78, 216, 0.45) !important;
    border-radius: 4px !important;
    font-weight: 700 !important;
  }}
  /* Win 10 Acrylic Flat Dark Tiles */
  body.device-tablet.style-antique .card.card-bg-scrim .kl-btn,
  body.device-tablet.style-antique .card.card-bg-scrim .kg-tile,
  body.device-tablet.style-antique .card.card-bg-scrim .ha-tile {{
    background: rgba(255, 255, 255, 0.07) !important;
    color: #f8fafc !important;
    border-radius: 0 !important;
    border: 1px solid rgba(255, 255, 255, 0.14) !important;
    box-shadow: none !important;
  }}
  body.device-tablet.style-antique .card.card-bg-scrim .kl-ico {{
    border-radius: 0 !important;
  }}
  body.device-tablet.style-antique .card.card-bg-scrim .tz-chip,
  body.device-tablet.style-antique .card.card-bg-scrim .up-chip,
  body.device-tablet.style-antique .card.card-bg-scrim .cd-badge {{
    background: rgba(255, 255, 255, 0.06) !important;
    color: #f8fafc !important;
    border-radius: 0 !important;
    border: 1px solid rgba(255, 255, 255, 0.16) !important;
  }}
  body.device-tablet.style-antique .card.card-bg-scrim .kl-sub,
  body.device-tablet.style-antique .card.card-bg-scrim .wx-loc,
  body.device-tablet.style-antique .card.card-bg-scrim .wx-sub,
  body.device-tablet.style-antique .card.card-bg-scrim .astro-sub,
  body.device-tablet.style-antique .card.card-bg-scrim .astro-grid .k,
  body.device-tablet.style-antique .card.card-bg-scrim .cd-date {{
    color: rgba(226, 232, 240, 0.78) !important;
  }}
  /* Dark Eras (Win 10 Acrylic & Desktop Gadget): Crisp Light Charts & Floating Tiles */
  body.device-tablet.style-antique .card.card-bg-scrim .hourly-meta,
  body.device-tablet.style-antique .card.card-bg-transparent .hourly-meta {{
    color: #f8fafc !important;
  }}
  body.device-tablet.style-antique .card.card-bg-scrim .w-hourly svg text,
  body.device-tablet.style-antique .card.card-bg-transparent .w-hourly svg text {{
    fill: #f8fafc !important;
  }}
  body.device-tablet.style-antique .card.card-bg-scrim .w-hourly svg line,
  body.device-tablet.style-antique .card.card-bg-transparent .w-hourly svg line {{
    stroke: rgba(255, 255, 255, 0.24) !important;
  }}
  body.device-tablet.style-antique .card.card-bg-scrim .w-hourly svg path,
  body.device-tablet.style-antique .card.card-bg-scrim .w-hourly svg polyline,
  body.device-tablet.style-antique .card.card-bg-transparent .w-hourly svg path,
  body.device-tablet.style-antique .card.card-bg-transparent .w-hourly svg polyline {{
    stroke: #38bdf8 !important;
  }}
  body.device-tablet.style-antique .card.card-bg-transparent .kl-btn,
  body.device-tablet.style-antique .card.card-bg-transparent .kg-tile,
  body.device-tablet.style-antique .card.card-bg-transparent .ha-tile {{
    background: rgba(15, 23, 42, 0.48) !important;
    color: #ffffff !important;
    border: 1px solid rgba(255, 255, 255, 0.22) !important;
  }}
  body.device-tablet.style-antique .card.card-bg-transparent .kl-lbl,
  body.device-tablet.style-antique .card.card-bg-transparent .kl-chev {{
    color: #ffffff !important;
  }}
  body.device-tablet.style-antique .card.card-bg-transparent .kl-sub {{
    color: rgba(226, 232, 240, 0.88) !important;
  }}
  /* Shared High-Contrast Typography & Charts for Light Eras (Solid + Aero Glass) */
  body.device-tablet.style-antique .card.card-bg-solid .kl-lbl,
  body.device-tablet.style-antique .card.card-bg-solid .kl-chev,
  body.device-tablet.style-antique .card.card-bg-glass .kl-lbl,
  body.device-tablet.style-antique .card.card-bg-glass .kl-chev {{
    color: #000000 !important;
  }}
  body.device-tablet.style-antique .card.card-bg-solid .ha-tile-on,
  body.device-tablet.style-antique .card.card-bg-glass .ha-tile-on {{
    background: #000080 !important;
    color: #ffffff !important;
  }}
  body.device-tablet.style-antique .card.card-bg-solid .mc-today,
  body.device-tablet.style-antique .card.card-bg-glass .mc-today {{
    background: #000080 !important;
    color: #ffffff !important;
    border-radius: 0 !important;
    font-weight: 800 !important;
  }}
  body.device-tablet.style-antique .card.card-bg-solid .stk-up,
  body.device-tablet.style-antique .card.card-bg-glass .stk-up {{
    color: #006400 !important;
    font-weight: 800 !important;
  }}
  body.device-tablet.style-antique .card.card-bg-solid .stk-down,
  body.device-tablet.style-antique .card.card-bg-glass .stk-down {{
    color: #a80000 !important;
    font-weight: 800 !important;
  }}
  body.device-tablet.style-antique .card.card-bg-solid .wx-loc,
  body.device-tablet.style-antique .card.card-bg-solid .wx-sub,
  body.device-tablet.style-antique .card.card-bg-solid .astro-sub,
  body.device-tablet.style-antique .card.card-bg-solid .astro-grid .k,
  body.device-tablet.style-antique .card.card-bg-solid .hourly-meta,
  body.device-tablet.style-antique .card.card-bg-solid .clock-meta,
  body.device-tablet.style-antique .card.card-bg-solid .clock-subdate,
  body.device-tablet.style-antique .card.card-bg-solid .cd-date,
  body.device-tablet.style-antique .card.card-bg-solid .kl-sub,
  body.device-tablet.style-antique .card.card-bg-solid .feed-summ,
  body.device-tablet.style-antique .card.card-bg-glass .wx-loc,
  body.device-tablet.style-antique .card.card-bg-glass .wx-sub,
  body.device-tablet.style-antique .card.card-bg-glass .astro-sub,
  body.device-tablet.style-antique .card.card-bg-glass .astro-grid .k,
  body.device-tablet.style-antique .card.card-bg-glass .hourly-meta,
  body.device-tablet.style-antique .card.card-bg-glass .clock-meta,
  body.device-tablet.style-antique .card.card-bg-glass .clock-subdate,
  body.device-tablet.style-antique .card.card-bg-glass .cd-date,
  body.device-tablet.style-antique .card.card-bg-glass .kl-sub,
  body.device-tablet.style-antique .card.card-bg-glass .feed-summ {{
    color: #1e293b !important;
  }}
  body.device-tablet.style-antique .card.card-bg-solid .astro-moon-name,
  body.device-tablet.style-antique .card.card-bg-solid .astro-grid strong,
  body.device-tablet.style-antique .card.card-bg-solid .clock-date,
  body.device-tablet.style-antique .card.card-bg-solid .clock-time,
  body.device-tablet.style-antique .card.card-bg-solid .quote-text,
  body.device-tablet.style-antique .card.card-bg-solid .quote-author,
  body.device-tablet.style-antique .card.card-bg-glass .astro-moon-name,
  body.device-tablet.style-antique .card.card-bg-glass .astro-grid strong,
  body.device-tablet.style-antique .card.card-bg-glass .clock-date,
  body.device-tablet.style-antique .card.card-bg-glass .clock-time,
  body.device-tablet.style-antique .card.card-bg-glass .quote-text,
  body.device-tablet.style-antique .card.card-bg-glass .quote-author {{
    color: #000000 !important;
  }}
  body.device-tablet.style-antique .card.card-bg-solid .wx-forecast,
  body.device-tablet.style-antique .card.card-bg-solid .astro-grid,
  body.device-tablet.style-antique .card.card-bg-glass .wx-forecast,
  body.device-tablet.style-antique .card.card-bg-glass .astro-grid {{
    border-color: rgba(15, 23, 42, 0.28) !important;
  }}
  body.device-tablet.style-antique .card.card-bg-solid .w-hourly svg path,
  body.device-tablet.style-antique .card.card-bg-solid .w-hourly svg polyline,
  body.device-tablet.style-antique .card.card-bg-glass .w-hourly svg path,
  body.device-tablet.style-antique .card.card-bg-glass .w-hourly svg polyline {{
    stroke: #000080 !important;
  }}
  body.device-tablet.style-antique .card.card-bg-solid .w-hourly svg circle,
  body.device-tablet.style-antique .card.card-bg-glass .w-hourly svg circle {{
    fill: #008080 !important;
    stroke: #000000 !important;
  }}
  body.device-tablet.style-antique .card.card-bg-solid .w-hourly svg text,
  body.device-tablet.style-antique .card.card-bg-glass .w-hourly svg text {{
    fill: #000000 !important;
  }}
  body.device-tablet.style-antique .card.card-bg-solid .wx-day-precip,
  body.device-tablet.style-antique .card.card-bg-glass .wx-day-precip {{
    color: #000080 !important;
  }}
  body.device-tablet.style-antique .card.card-bg-solid .wx-icon svg,
  body.device-tablet.style-antique .card.card-bg-solid .wx-day-icon svg,
  body.device-tablet.style-antique .card.card-bg-glass .wx-icon svg,
  body.device-tablet.style-antique .card.card-bg-glass .wx-day-icon svg {{
    color: #000080 !important;
    filter: none !important;
  }}

  /* --- Orchard OS Theme Preset (4 Surface Eras: Platinum Solid, Aqua Glass, Vibrancy Dark, Tiger Widget) --- */
  body.device-tablet.style-orchard {{
    background: linear-gradient(155deg, #5c7fa8 0%, #3a5c88 52%, #243b5a 100%) !important;
    color: #111827 !important;
    font-family: "Lucida Grande", "Geneva", -apple-system, BlinkMacSystemFont, "Helvetica Neue", sans-serif;
  }}
  body.device-tablet.style-orchard .card.card-bg-solid,
  body.device-tablet.style-orchard .card.card-bg-solid.card-has-accent,
  body.device-tablet.style-orchard .card.card-bg-solid.card-tint-tinted,
  body.device-tablet.style-orchard .card.card-bg-solid.card-auto-light {{
    border-radius: 2px !important;
    background: #ededed !important;
    color: #000000 !important;
    backdrop-filter: none !important;
    -webkit-backdrop-filter: none !important;
    border: 1.5px solid #000000 !important;
    box-shadow: inset 1px 1px 0 #ffffff, inset -1px -1px 0 #9e9e9e, 3px 3px 0 #000000 !important;
  }}
  body.device-tablet.style-orchard .card.card-bg-solid .card-title {{
    background: repeating-linear-gradient(180deg, #b8b8b8 0 1px, #efefef 1px 3px) !important;
    color: #000000 !important;
    font-weight: 800 !important;
    font-size: 0.82em !important;
    text-transform: none !important;
    letter-spacing: 0.01em !important;
    padding: 4px 10px !important;
    margin: -10px -12px 10px -12px !important;
    border-bottom: 1.5px solid #000000 !important;
    display: flex !important;
    align-items: center;
    gap: 8px;
  }}
  body.device-tablet.style-orchard .card.card-bg-solid .card-title::before {{
    content: "";
    display: inline-block;
    width: 13px;
    height: 13px;
    flex-shrink: 0;
    background-repeat: no-repeat;
    background-size: 13px 13px;
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='13' height='13' viewBox='0 0 13 13'%3E%3Crect x='0.75' y='0.75' width='11.5' height='11.5' fill='%23ffffff' stroke='%23000000' stroke-width='1.5'/%3E%3Crect x='2.5' y='2.5' width='8' height='8' fill='%23dcdcdc' stroke='%23777777' stroke-width='0.8'/%3E%3C/svg%3E");
  }}
  body.device-tablet.style-orchard .card.card-bg-glass,
  body.device-tablet.style-orchard .card.card-bg-glass.card-has-accent,
  body.device-tablet.style-orchard .card.card-bg-glass.card-tint-tinted,
  body.device-tablet.style-orchard .card.card-bg-glass.card-auto-light {{
    border-radius: 10px !important;
    color: #0f172a !important;
    background:
      repeating-linear-gradient(180deg, rgba(255, 255, 255, 0.24) 0 1px, rgba(236, 242, 250, 0.12) 1px 3px),
      rgba(244, 248, 254, 0.84) !important;
    backdrop-filter: blur(18px) saturate(160%) !important;
    -webkit-backdrop-filter: blur(18px) saturate(160%) !important;
    border: 1px solid rgba(15, 23, 42, 0.24) !important;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.96), 0 14px 34px rgba(0, 0, 0, 0.34) !important;
  }}
  body.device-tablet.style-orchard .card.card-bg-glass .card-title {{
    background: linear-gradient(180deg, #f3f5f8 0%, #dcdde2 50%, #cccfd6 51%, #e3e5ea 100%) !important;
    color: #1f2937 !important;
    text-shadow: 0 1px 0 rgba(255, 255, 255, 0.85);
    font-weight: 700 !important;
    font-size: 0.84em !important;
    text-transform: none !important;
    letter-spacing: 0.01em !important;
    padding: 5px 12px !important;
    margin: -10px -12px 10px -12px !important;
    border-bottom: 1px solid rgba(15, 23, 42, 0.18) !important;
    border-radius: 9px 9px 0 0;
    display: flex !important;
    align-items: center;
    gap: 10px;
  }}
  body.device-tablet.style-orchard .card.card-bg-glass .card-title::before {{
    content: "";
    display: inline-block;
    width: 48px;
    height: 13px;
    flex-shrink: 0;
    background-repeat: no-repeat;
    background-size: 48px 13px;
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='48' height='13' viewBox='0 0 48 13'%3E%3Cdefs%3E%3CradialGradient id='a' cx='50%25' cy='30%25' r='65%25'%3E%3Cstop offset='0' stop-color='%23ff9c97'/%3E%3Cstop offset='1' stop-color='%23e0443e'/%3E%3C/radialGradient%3E%3CradialGradient id='b' cx='50%25' cy='30%25' r='65%25'%3E%3Cstop offset='0' stop-color='%23ffe08a'/%3E%3Cstop offset='1' stop-color='%23dea123'/%3E%3C/radialGradient%3E%3CradialGradient id='c' cx='50%25' cy='30%25' r='65%25'%3E%3Cstop offset='0' stop-color='%238ef09b'/%3E%3Cstop offset='1' stop-color='%231aab29'/%3E%3C/radialGradient%3E%3C/defs%3E%3Ccircle cx='6.5' cy='6.5' r='5.8' fill='url(%23a)' stroke='%23a62823' stroke-width='0.9'/%3E%3Ccircle cx='24' cy='6.5' r='5.8' fill='url(%23b)' stroke='%23a87412' stroke-width='0.9'/%3E%3Ccircle cx='41.5' cy='6.5' r='5.8' fill='url(%23c)' stroke='%23117a1d' stroke-width='0.9'/%3E%3C/svg%3E");
  }}
  body.device-tablet.style-orchard .card.card-bg-scrim,
  body.device-tablet.style-orchard .card.card-bg-scrim.card-has-accent,
  body.device-tablet.style-orchard .card.card-bg-scrim.card-tint-tinted,
  body.device-tablet.style-orchard .card.card-bg-scrim.card-auto-light {{
    border-radius: 12px !important;
    color: #f8fafc !important;
    background: rgba(28, 30, 36, 0.78) !important;
    backdrop-filter: blur(26px) saturate(165%) !important;
    -webkit-backdrop-filter: blur(26px) saturate(165%) !important;
    border: 1px solid rgba(255, 255, 255, 0.16) !important;
    box-shadow: inset 0 1px 0 rgba(255, 255, 255, 0.14), 0 14px 36px rgba(0, 0, 0, 0.5) !important;
  }}
  body.device-tablet.style-orchard .card.card-bg-scrim .card-title {{
    background: rgba(255, 255, 255, 0.05) !important;
    color: #f1f5f9 !important;
    font-weight: 600 !important;
    font-size: 0.83em !important;
    text-transform: none !important;
    padding: 5px 12px !important;
    margin: -10px -12px 10px -12px !important;
    border-bottom: 1px solid rgba(255, 255, 255, 0.10) !important;
    border-radius: 11px 11px 0 0;
    display: flex !important;
    align-items: center;
    gap: 10px;
  }}
  body.device-tablet.style-orchard .card.card-bg-scrim .card-title::before {{
    content: "";
    display: inline-block;
    width: 44px;
    height: 11px;
    flex-shrink: 0;
    background-repeat: no-repeat;
    background-size: 44px 11px;
    background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='44' height='11' viewBox='0 0 44 11'%3E%3Ccircle cx='5.5' cy='5.5' r='5' fill='%23ff5f57'/%3E%3Ccircle cx='22' cy='5.5' r='5' fill='%23febc2e'/%3E%3Ccircle cx='38.5' cy='5.5' r='5' fill='%2328c840'/%3E%3C/svg%3E");
  }}
  body.device-tablet.style-orchard .card.card-bg-transparent,
  body.device-tablet.style-orchard .card.card-bg-transparent.card-has-accent,
  body.device-tablet.style-orchard .card.card-bg-transparent.card-tint-tinted {{
    background: transparent !important;
    border: none !important;
    box-shadow: none !important;
    backdrop-filter: none !important;
    -webkit-backdrop-filter: none !important;
    color: #ffffff !important;
    text-shadow: 0 1px 4px rgba(0, 0, 0, 0.72);
  }}
  body.device-tablet.style-orchard .card.card-sb-top.card-bg-solid,
  body.device-tablet.style-orchard .card.card-sb-bottom.card-bg-solid,
  body.device-tablet.style-orchard .card.card-sb-pill.card-bg-solid,
  body.device-tablet.style-orchard .card.card-sb-top.card-bg-glass,
  body.device-tablet.style-orchard .card.card-sb-bottom.card-bg-glass,
  body.device-tablet.style-orchard .card.card-sb-pill.card-bg-glass {{
    background: linear-gradient(180deg, #ffffff 0%, #e8ebf0 100%) !important;
    border: 1px solid rgba(0, 0, 0, 0.35) !important;
    border-radius: 999px !important;
    box-shadow: 0 4px 16px rgba(0, 0, 0, 0.25) !important;
    padding: 4px 18px !important;
  }}
  body.device-tablet.style-orchard .card.card-bg-solid .w-sb,
  body.device-tablet.style-orchard .card.card-bg-glass .w-sb {{
    color: #000000 !important;
    font-size: 15px !important;
    font-weight: 700;
  }}
  body.device-tablet.style-orchard .card.card-sb-top.card-bg-scrim,
  body.device-tablet.style-orchard .card.card-sb-bottom.card-bg-scrim,
  body.device-tablet.style-orchard .card.card-sb-pill.card-bg-scrim {{
    background: rgba(24, 26, 32, 0.84) !important;
    border: 1px solid rgba(255, 255, 255, 0.16) !important;
    border-radius: 999px !important;
    padding: 4px 18px !important;
  }}
  body.device-tablet.style-orchard .card.card-bg-scrim .w-sb {{ color: #f8fafc !important; }}
  body.device-tablet.style-orchard .card.card-bg-solid .kl-btn,
  body.device-tablet.style-orchard .card.card-bg-solid .kg-tile,
  body.device-tablet.style-orchard .card.card-bg-solid .ha-tile,
  body.device-tablet.style-orchard .card.card-bg-glass .kl-btn,
  body.device-tablet.style-orchard .card.card-bg-glass .kg-tile,
  body.device-tablet.style-orchard .card.card-bg-glass .ha-tile {{
    background: linear-gradient(180deg, #ffffff 0%, #eef2f7 50%, #dfe6f0 51%, #f5f8fc 100%) !important;
    color: #0f172a !important;
    border: 1px solid rgba(15, 23, 42, 0.22) !important;
    border-radius: 8px !important;
    box-shadow: inset 0 1px 0 #ffffff, 0 1px 3px rgba(0, 0, 0, 0.08) !important;
  }}
  body.device-tablet.style-orchard .card.card-bg-solid .kl-lbl,
  body.device-tablet.style-orchard .card.card-bg-solid .kl-chev,
  body.device-tablet.style-orchard .card.card-bg-glass .kl-lbl,
  body.device-tablet.style-orchard .card.card-bg-glass .kl-chev,
  body.device-tablet.style-orchard .card.card-bg-solid .clock-date,
  body.device-tablet.style-orchard .card.card-bg-solid .clock-time,
  body.device-tablet.style-orchard .card.card-bg-glass .clock-date,
  body.device-tablet.style-orchard .card.card-bg-glass .clock-time,
  body.device-tablet.style-orchard .card.card-bg-solid .astro-moon-name,
  body.device-tablet.style-orchard .card.card-bg-solid .astro-grid strong,
  body.device-tablet.style-orchard .card.card-bg-glass .astro-moon-name,
  body.device-tablet.style-orchard .card.card-bg-glass .astro-grid strong {{ color: #0f172a !important; }}
  body.device-tablet.style-orchard .card.card-bg-solid .kl-sub,
  body.device-tablet.style-orchard .card.card-bg-solid .wx-loc,
  body.device-tablet.style-orchard .card.card-bg-solid .wx-sub,
  body.device-tablet.style-orchard .card.card-bg-solid .astro-sub,
  body.device-tablet.style-orchard .card.card-bg-solid .astro-grid .k,
  body.device-tablet.style-orchard .card.card-bg-solid .hourly-meta,
  body.device-tablet.style-orchard .card.card-bg-glass .kl-sub,
  body.device-tablet.style-orchard .card.card-bg-glass .wx-loc,
  body.device-tablet.style-orchard .card.card-bg-glass .wx-sub,
  body.device-tablet.style-orchard .card.card-bg-glass .astro-sub,
  body.device-tablet.style-orchard .card.card-bg-glass .astro-grid .k,
  body.device-tablet.style-orchard .card.card-bg-glass .hourly-meta {{ color: #334155 !important; }}
  body.device-tablet.style-orchard .card.card-bg-solid .stk-up,
  body.device-tablet.style-orchard .card.card-bg-glass .stk-up {{ color: #047857 !important; font-weight: 800 !important; }}
  body.device-tablet.style-orchard .card.card-bg-solid .stk-down,
  body.device-tablet.style-orchard .card.card-bg-glass .stk-down {{ color: #b91c1c !important; font-weight: 800 !important; }}
  body.device-tablet.style-orchard .card.card-bg-solid .mc-today,
  body.device-tablet.style-orchard .card.card-bg-glass .mc-today {{ background: #2563eb !important; color: #ffffff !important; border-radius: 999px !important; }}
  body.device-tablet.style-orchard .card.card-bg-solid .wd-fill,
  body.device-tablet.style-orchard .card.card-bg-glass .wd-fill {{
    background: linear-gradient(180deg, #7dd3fc 0%, #2563eb 50%, #1d4ed8 51%, #3b82f6 100%) !important;
  }}
  body.device-tablet.style-orchard .card.card-bg-solid .w-hourly svg text,
  body.device-tablet.style-orchard .card.card-bg-glass .w-hourly svg text {{ fill: #0f172a !important; }}
  body.device-tablet.style-orchard .card.card-bg-solid .w-hourly svg path,
  body.device-tablet.style-orchard .card.card-bg-solid .w-hourly svg polyline,
  body.device-tablet.style-orchard .card.card-bg-glass .w-hourly svg path,
  body.device-tablet.style-orchard .card.card-bg-glass .w-hourly svg polyline {{ stroke: #2563eb !important; }}
  body.device-tablet.style-orchard .card.card-bg-scrim .hourly-meta,
  body.device-tablet.style-orchard .card.card-bg-transparent .hourly-meta {{ color: #f8fafc !important; }}
  body.device-tablet.style-orchard .card.card-bg-scrim .w-hourly svg text,
  body.device-tablet.style-orchard .card.card-bg-transparent .w-hourly svg text {{ fill: #f8fafc !important; }}
  body.device-tablet.style-orchard .card.card-bg-transparent .kl-btn,
  body.device-tablet.style-orchard .card.card-bg-transparent .kg-tile {{
    background: rgba(15, 23, 42, 0.48) !important;
    color: #ffffff !important;
    border: 1px solid rgba(255, 255, 255, 0.22) !important;
  }}
  body.device-tablet.style-orchard .card.card-bg-transparent .kl-lbl,
  body.device-tablet.style-orchard .card.card-bg-transparent .kl-chev {{ color: #ffffff !important; }}
  body.device-tablet.style-orchard .card.card-bg-transparent .kl-sub {{ color: rgba(226, 232, 240, 0.88) !important; }}

  /* --- Dedicated E-Ink Style Themes (Orchard OS, Antique OS, Broadsheet) & Kaleido 3 Color E-Ink --- */
  /* Orchard OS (Classic System 7 / Platinum pinstripes & crisp offset shadows) */
  body.eink-orchard .card:not(.card-bg-transparent):not(.card-bg-halo):not(.card-sb-top):not(.card-sb-bottom) {{
    border: 2px solid #000000 !important;
    border-radius: 2px !important;
    padding: 10px 12px !important;
    box-shadow: 3px 3px 0 #000000 !important;
  }}
  body.eink-orchard .card:not(.card-bg-transparent):not(.card-bg-halo):not(.card-bg-inverted):not(.card-sb-top):not(.card-sb-bottom) {{
    background: #ffffff !important;
    backdrop-filter: none !important;
    -webkit-backdrop-filter: none !important;
  }}
  body.eink-orchard .card-title {{
    background: repeating-linear-gradient(180deg, #000000 0 1px, #ffffff 1px 3px) !important;
    color: #000000 !important;
    border-bottom: 2px solid #000000 !important;
    padding: 3px 8px !important;
    margin: -10px -12px 8px -12px !important;
    font-weight: 900 !important;
    text-transform: none !important;
    letter-spacing: 0.02em !important;
    text-shadow: 0 0 3px #ffffff, 0 0 3px #ffffff, 0 0 3px #ffffff;
  }}
  body.theme-dark.eink-orchard .card:not(.card-bg-transparent):not(.card-bg-halo):not(.card-sb-top):not(.card-sb-bottom) {{
    border-color: #ffffff !important;
    box-shadow: 3px 3px 0 #888888 !important;
  }}
  body.theme-dark.eink-orchard .card:not(.card-bg-transparent):not(.card-bg-halo):not(.card-bg-inverted):not(.card-sb-top):not(.card-sb-bottom) {{
    background: #000000 !important;
    color: #ffffff !important;
  }}
  body.theme-dark.eink-orchard .card-title {{
    background: repeating-linear-gradient(180deg, #ffffff 0 1px, #000000 1px 3px) !important;
    color: #ffffff !important;
    border-bottom-color: #ffffff !important;
    text-shadow: 0 0 3px #000000, 0 0 3px #000000, 0 0 3px #000000;
  }}

  /* Antique OS (Classic 1998 square beveled windows & solid title bars) */
  body.eink-antique .card:not(.card-bg-transparent):not(.card-bg-halo):not(.card-sb-top):not(.card-sb-bottom) {{
    border: 2px solid #000000 !important;
    border-radius: 0 !important;
    padding: 10px 12px !important;
    box-shadow: inset 1.5px 1.5px 0 #ffffff, inset -2px -2px 0 #888888, 2px 2px 0 #000000 !important;
  }}
  body.eink-antique .card:not(.card-bg-transparent):not(.card-bg-halo):not(.card-bg-inverted):not(.card-sb-top):not(.card-sb-bottom) {{
    background: #f2f2f2 !important;
    backdrop-filter: none !important;
    -webkit-backdrop-filter: none !important;
  }}
  body.eink-antique .card-title {{
    background: #000000 !important;
    color: #ffffff !important;
    padding: 3px 8px !important;
    margin: -10px -12px 8px -12px !important;
    border-bottom: none !important;
    font-weight: 800 !important;
    text-transform: none !important;
  }}
  body.theme-dark.eink-antique .card:not(.card-bg-transparent):not(.card-bg-halo):not(.card-sb-top):not(.card-sb-bottom) {{
    border-color: #ffffff !important;
    box-shadow: inset 1.5px 1.5px 0 #555555, inset -2px -2px 0 #bbbbbb, 2px 2px 0 #888888 !important;
  }}
  body.theme-dark.eink-antique .card:not(.card-bg-transparent):not(.card-bg-halo):not(.card-bg-inverted):not(.card-sb-top):not(.card-sb-bottom) {{
    background: #000000 !important;
    color: #ffffff !important;
  }}
  body.theme-dark.eink-antique .card-title {{
    background: #ffffff !important;
    color: #000000 !important;
  }}

  /* Broadsheet (Editorial newspaper serif & classic double-rule dividers) */
  body.eink-broadsheet,
  body.eink-broadsheet .clock-time,
  body.eink-broadsheet .clock-date,
  body.eink-broadsheet .wx-temp,
  body.eink-broadsheet .stk-hero-price {{
    font-family: "Georgia", "Liberation Serif", "Times New Roman", serif !important;
  }}
  body.eink-broadsheet .card:not(.card-bg-transparent):not(.card-bg-halo):not(.card-sb-top):not(.card-sb-bottom) {{
    border: none !important;
    border-top: 3px double #000000 !important;
    border-bottom: 1.5px solid #000000 !important;
    border-radius: 0 !important;
    padding: 8px 10px !important;
    box-shadow: none !important;
  }}
  body.eink-broadsheet .card:not(.card-bg-transparent):not(.card-bg-halo):not(.card-bg-inverted):not(.card-sb-top):not(.card-sb-bottom) {{
    background: #ffffff !important;
    backdrop-filter: none !important;
    -webkit-backdrop-filter: none !important;
  }}
  body.eink-broadsheet .card-title {{
    font-family: "Georgia", "Liberation Serif", serif !important;
    font-size: 0.92em !important;
    font-weight: 900 !important;
    letter-spacing: 0.09em !important;
    border-bottom: 1px solid #000000 !important;
  }}
  body.theme-dark.eink-broadsheet .card:not(.card-bg-transparent):not(.card-bg-halo):not(.card-sb-top):not(.card-sb-bottom) {{
    border-top-color: #ffffff !important;
    border-bottom-color: #ffffff !important;
  }}
  body.theme-dark.eink-broadsheet .card:not(.card-bg-transparent):not(.card-bg-halo):not(.card-bg-inverted):not(.card-sb-top):not(.card-sb-bottom) {{
    background: #000000 !important;
    color: #ffffff !important;
  }}
  body.theme-dark.eink-broadsheet .card-title {{
    border-bottom-color: #ffffff !important;
  }}
  body.eink-color .wx-icon svg,
  body.eink-color .wx-day-icon svg {{ color: #d97706 !important; }}
  body.eink-color .wx-day-precip {{ color: #1d4ed8 !important; font-weight: 800; }}
  body.eink-color .w-hourly svg path,
  body.eink-color .w-hourly svg polyline {{ stroke: #1d4ed8 !important; }}
  body.eink-color .w-hourly svg circle {{ fill: #d97706 !important; }}
  body.eink-color .stk-up {{ color: #15803d !important; }}
  body.eink-color .stk-down {{ color: #b91c1c !important; }}
  body.eink-color.eink-antique .card-title {{ background: #000080 !important; color: #ffffff !important; }}

  /* E-Ink Interactive Modals (.ko-card) aligned to Orchard OS, Antique OS, and Broadsheet */
  body.eink-orchard .ko-card {{
    border: 2.5px solid #000000 !important;
    border-radius: 2px !important;
    box-shadow: 5px 5px 0 #000000 !important;
  }}
  body.eink-orchard .ko-title {{
    background: repeating-linear-gradient(180deg, #000000 0 1px, #ffffff 1px 3px) !important;
    color: #000000 !important;
    padding: 4px 10px !important;
    border-bottom: 2px solid #000000 !important;
    text-shadow: 0 0 4px #ffffff, 0 0 4px #ffffff, 0 0 4px #ffffff;
  }}
  body.eink-orchard .ko-close-btn {{
    border-radius: 2px !important;
    border: 2px solid #000000 !important;
    box-shadow: 2px 2px 0 #000000 !important;
  }}
  body.eink-antique .ko-card {{
    border: 2.5px solid #000000 !important;
    border-radius: 0 !important;
    box-shadow: inset 2px 2px 0 #ffffff, inset -2px -2px 0 #888888, 4px 4px 0 #000000 !important;
  }}
  body.eink-antique .ko-title {{
    background: #000000 !important;
    color: #ffffff !important;
    padding: 5px 10px !important;
  }}
  body.eink-color.eink-antique .ko-title {{
    background: #000080 !important;
    color: #ffffff !important;
  }}
  body.eink-antique .ko-close-btn {{
    border-radius: 0 !important;
    border: 2px solid #000000 !important;
    box-shadow: inset 1px 1px 0 #ffffff, inset -1px -1px 0 #888888 !important;
  }}
  body.eink-broadsheet .ko-card {{
    font-family: "Georgia", "Liberation Serif", "Times New Roman", serif !important;
    border: 1.5px solid #000000 !important;
    border-top: 5px double #000000 !important;
    border-radius: 0 !important;
    box-shadow: none !important;
  }}
  body.eink-broadsheet .ko-title {{
    font-family: "Georgia", "Liberation Serif", serif !important;
    border-bottom: 2px double #000000 !important;
    padding-bottom: 6px !important;
  }}
  body.eink-broadsheet .ko-close-btn {{
    border-radius: 0 !important;
    font-family: "Georgia", "Liberation Serif", serif !important;
  }}
</style>
</head>
<body class="{body_theme_cls}"{f' data-page-id="{_esc(page.id)}" data-refresh-seconds="{int(config.tablet_display.refresh_seconds or 60)}"' if is_tablet else ""}>
{"<script>(function(){var mq=window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)');if(!mq)return;function a(e){var d=!!(e&&typeof e.matches==='boolean'?e.matches:mq.matches);document.body.classList.toggle('theme-dark',d);document.body.classList.toggle('theme-light',!d);}a(mq);if(mq.addEventListener)mq.addEventListener('change',a);else if(mq.addListener)mq.addListener(a);})();</script>" if is_sys_theme else ""}
  <main class="canvas">
    {page_bg_html}
    <div class="canvas-stage" data-gap="{gap}">
      {"".join(cards_html)}
    </div>
    {hot_corners_html}
    {overlay_html}
  </main>
  {_AUTO_FIT_SCRIPT}
  {_TABLET_LIVE_SCRIPT if is_tablet else ""}
  {'<script src="../kiosk-games.js?v=16" defer></script>' if (is_tablet and any(w.type == "kiosk_games" and str(w.settings.get("mode", "hub")).lower() == "single" for w in page.widgets)) else ""}
</body>
</html>
"""
    if is_tablet:
        # Translate CSS container query units (cqw/cqh/cqmin) to standard calc(N * var(--card-*))
        # so older Android System WebViews on kiosk tablets render every clock face & widget at full size.
        html_doc = re.sub(r"(\d+(?:\.\d+)?)cqw\b", r"calc(\1 * var(--card-cw, 7px))", html_doc)
        html_doc = re.sub(r"(\d+(?:\.\d+)?)cqh\b", r"calc(\1 * var(--card-ch, 4px))", html_doc)
        html_doc = re.sub(r"(\d+(?:\.\d+)?)cqmin\b", r"calc(\1 * var(--card-cmin, 4px))", html_doc)
    return html_doc


_TABLET_SKIP_LIVE_REFRESH_TYPES = {
    "home_assistant",
    "philips_hue",
    "kiosk_games",
    "kiosk_launcher",
    "qrcode",
}


def _widget_needs_tablet_live_refresh(widget: WidgetConfig) -> bool:
    if widget.type in _TABLET_SKIP_LIVE_REFRESH_TYPES:
        return False
    if widget.type == "clock":
        return str(widget.settings.get("style", "header") or "header").lower() == "ai_literary"
    return True


def _translate_tablet_cq_units(markup: str) -> str:
    markup = re.sub(r"(\d+(?:\.\d+)?)cqw\b", r"calc(\1 * var(--card-cw, 7px))", markup)
    markup = re.sub(r"(\d+(?:\.\d+)?)cqh\b", r"calc(\1 * var(--card-ch, 4px))", markup)
    markup = re.sub(r"(\d+(?:\.\d+)?)cqmin\b", r"calc(\1 * var(--card-cmin, 4px))", markup)
    return markup


async def build_tablet_widget_updates(
    config: DashboardConfig,
    page: PageConfig,
    *,
    offline_mock: bool = False,
    bypass_cache: bool = False,
    viewport_width: Optional[int] = None,
    viewport_height: Optional[int] = None,
    dpr: float = 1.0,
    device_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Render fresh inner HTML for live data widgets on a tablet page without reloading the iframe."""
    tz = ZoneInfo(config.schedule.timezone or "America/New_York")
    now = datetime.now(tz)

    ui_scale = 1.0
    ref_w = max(320, int(config.tablet_display.width))
    ref_h = max(320, int(config.tablet_display.height))
    if viewport_width and viewport_height:
        width = max(320, min(3840, int(viewport_width)))
        height = max(320, min(2160, int(viewport_height)))
        if (height > width) != (ref_h > ref_w):
            ref_w, ref_h = ref_h, ref_w
        ui_scale = max(0.42, min(1.5, min(width / float(ref_w), height / float(ref_h))))
    else:
        width = ref_w
        height = ref_h

    pad = max(6, int(round(config.tablet_display.padding_px * ui_scale)))
    gap = max(6, int(round(config.tablet_display.gap_px * ui_scale)))
    sb_h_px = max(24, int(round(46 * ui_scale)))
    has_page_sb = bool(getattr(page, "status_bar", None) and page.status_bar.enabled)
    has_widget_sb = any(w.type == "status_bar" for w in page.widgets)
    has_sb_top = (has_page_sb and not has_widget_sb and page.status_bar.position != "bottom") or any(
        w.type == "status_bar" and str(w.settings.get("position", "top") or "top").lower() != "bottom"
        for w in page.widgets
    )
    has_sb_bot = (has_page_sb and not has_widget_sb and page.status_bar.position == "bottom") or any(
        w.type == "status_bar" and str(w.settings.get("position", "top") or "top").lower() == "bottom"
        for w in page.widgets
    )
    sb_reserve = sb_h_px + (gap / 2.0)
    pad_top = max(float(pad), sb_reserve) if has_sb_top else float(pad)
    pad_bottom = max(float(pad), sb_reserve) if has_sb_bot else float(pad)
    inner_w = max(100, width - 2 * pad)
    inner_h = max(100, int(round(height - pad_top - pad_bottom)))

    src_pages = config.tablet_pages or config.pages
    enabled_pages = [p for p in src_pages if p.enabled] or src_pages
    cur_p_idx = next((i for i, p in enumerate(enabled_pages) if p.id == page.id), 0)
    page_ctx = {
        "has_clock": any(w.type == "clock" for w in page.widgets),
        "challenge_revealed": {},
        "page_idx": cur_p_idx,
        "page_total": len(enabled_pages),
        "is_tablet": True,
        "ui_scale": ui_scale,
        "fl_intensity": None,
        "battery_save_stage": "off",
        "hc_clear_tl": 0,
        "hc_clear_tr": 0,
        "hc_clear_bl": 0,
        "hc_clear_br": 0,
    }

    target_widgets = [w for w in page.widgets if _widget_needs_tablet_live_refresh(w)]
    tasks = []
    for w in target_widgets:
        if w.type in ("photo", "ha_camera", "battery", "status_bar"):
            w_copy = w.model_copy(deep=True)
            if w.type in ("photo", "ha_camera"):
                w_copy.settings["_color"] = True
            else:
                w_copy.settings["_tablet_mode"] = True
                if device_id:
                    w_copy.settings["_device_id"] = device_id
            target_w = w_copy
        else:
            target_w = w
        tasks.append(
            _fetch_widget_data(
                target_w,
                config.schedule.timezone,
                offline_mock=offline_mock,
                bypass_cache=bypass_cache,
                global_location=config.location,
                global_ha=config.home_assistant,
                kindle_ip=config.display.kindle_ip,
                config=config,
            )
        )

    page_sb_task = (
        _fetch_tablet_device_telemetry(device_id, config, config.home_assistant, force_refresh=bypass_cache)
        if (has_page_sb and not has_widget_sb and not offline_mock)
        else None
    )
    if page_sb_task is not None:
        tasks.append(page_sb_task)

    all_res = await asyncio.gather(*tasks) if tasks else []
    results = all_res[: len(target_widgets)]
    page_sb_data = (
        all_res[-1]
        if page_sb_task is not None
        else {"reachable": True, "battery_percent": 84, "charging": False, "wifi_signal_dbm": -58, "fl_intensity": config.display.kindle_fl_intensity}
    )

    widgets_out: Dict[str, Dict[str, Any]] = {}
    for widget, data in zip(target_widgets, results):
        xp, yp, wp, hp = widget_rect_pct(widget)
        card_w = max(40, int((wp / 100.0) * inner_w - gap))
        card_h = max(30, int((hp / 100.0) * inner_h - gap))
        compact = bool(widget.settings.get("compact")) or (
            wp <= 44.0 and hp <= 22.0 and widget.type != "clock"
        )
        is_auto = bool(widget.auto_scale) and abs(float(widget.font_scale) - 1.0) <= 0.01
        ref_cw = int(round(card_w / ui_scale))
        ref_ch = int(round(card_h / ui_scale))
        eff_scale = compute_effective_scale(widget, ref_cw, ref_ch)
        if widget.type == "todos" and is_auto and data.get("items"):
            eff_scale = _compute_todo_auto_scale(
                data["items"],
                ref_cw,
                ref_ch,
                has_title=bool(widget.title.strip()),
                bordered=widget.show_border,
                compact=compact,
                fallback_scale=eff_scale,
            )
        rendered = _render_widget_body(
            widget,
            data,
            now,
            page.name,
            compact=compact,
            card_w=ref_cw,
            card_h=ref_ch,
            scroll_offset=0,
            eff_scale=eff_scale,
            ha_pulses=None,
            page_ctx=page_ctx,
        )
        if isinstance(rendered, tuple):
            body_html, scroll_pill = rendered
        else:
            body_html, scroll_pill = rendered, ""
        widgets_out[widget.id] = {
            "type": widget.type,
            "html": _translate_tablet_cq_units(body_html),
            "scroll_pill": scroll_pill,
        }

    if has_page_sb and not has_widget_sb:
        sb = page.status_bar
        synth_w = WidgetConfig(
            id="__page_status_bar__",
            type="status_bar",
            title="",
            show_border=False,
            backdrop=sb.backdrop,
            settings=sb.model_dump(mode="json"),
        )
        sb_body = _render_widget_body(
            synth_w,
            page_sb_data,
            now,
            page.name,
            compact=False,
            card_w=width,
            card_h=sb_h_px,
            eff_scale=1.0,
            page_ctx=page_ctx,
        )
        if isinstance(sb_body, tuple):
            sb_body = sb_body[0]
        widgets_out["__page_status_bar__"] = {
            "type": "status_bar",
            "html": _translate_tablet_cq_units(sb_body),
            "scroll_pill": "",
        }

    return {
        "page_id": page.id,
        "updated_at": now.isoformat(),
        "widgets": widgets_out,
    }


_TABLET_LIVE_SCRIPT = """<script>
(function() {
  // 1. Real-time 1-second clock engine (Digital, Split-Flap 3D flip, Status Bar, Analog/Swiss/Braun hands)
  var _lastMin = -1;
  function tickClocks() {
    var now = new Date();
    var h = now.getHours();
    var m = now.getMinutes();
    var s = now.getSeconds();
    var mmStr = String(m).padStart(2, '0');
    var h12 = h % 12 || 12;
    var ampm = h >= 12 ? 'PM' : 'AM';

    // Smooth analog hands every second
    var secDeg = s * 6;
    var minDeg = m * 6 + s * 0.1;
    var hrDeg = (h % 12) * 30 + m * 0.5;
    var hEls = document.querySelectorAll('.hand-hour');
    for (var i = 0; i < hEls.length; i++) hEls[i].setAttribute('transform', 'rotate(' + hrDeg.toFixed(1) + ' 100 100)');
    var mEls = document.querySelectorAll('.hand-min');
    for (var j = 0; j < mEls.length; j++) mEls[j].setAttribute('transform', 'rotate(' + minDeg.toFixed(1) + ' 100 100)');
    var sEls = document.querySelectorAll('.hand-sec');
    for (var k = 0; k < sEls.length; k++) sEls[k].setAttribute('transform', 'rotate(' + secDeg.toFixed(1) + ' 100 100)');

    if (m === _lastMin) return;
    _lastMin = m;

    // Digital & status bar clocks
    var els = document.querySelectorAll('.clock-time, .cd-time, .sb-clock');
    for (var d = 0; d < els.length; d++) {
      var el = els[d];
      if (el.dataset.liveInit !== '1') {
        el.dataset.liveInit = '1';
        el.dataset.use24 = /[ap]m/i.test(el.textContent || '') ? '0' : '1';
      }
      if (el.dataset.use24 === '1') {
        el.textContent = String(h).padStart(2, '0') + ':' + mmStr;
      } else {
        var ampmEl = el.querySelector('.clock-ampm, .ampm');
        if (ampmEl && el.childNodes.length) {
          el.childNodes[0].nodeValue = h12 + ':' + mmStr;
          ampmEl.textContent = ampm;
        } else {
          el.textContent = h12 + ':' + mmStr + ' ' + ampm;
        }
      }
    }

    // Split-Flap / Flip clocks with 3D flip animation on digit change
    var flips = document.querySelectorAll('.clock-flip');
    for (var f = 0; f < flips.length; f++) {
      var tiles = flips[f].querySelectorAll('.flip-tile');
      if (tiles.length < 2) continue;
      var ampmSpan = tiles[0].querySelector('.flip-ampm');
      var use24 = !ampmSpan;
      var newH = use24 ? String(h).padStart(2, '0') : String(h12);
      var oldH = (tiles[0].childNodes[0] && tiles[0].childNodes[0].nodeValue || '').trim();
      var oldM = (tiles[1].textContent || '').trim();
      if (oldH && oldH !== newH) {
        if (tiles[0].childNodes[0]) tiles[0].childNodes[0].nodeValue = newH;
        if (ampmSpan) ampmSpan.textContent = ampm;
        tiles[0].classList.remove('flip-anim');
        void tiles[0].offsetWidth;
        tiles[0].classList.add('flip-anim');
      }
      if (oldM && oldM !== mmStr) {
        tiles[1].textContent = mmStr;
        tiles[1].classList.remove('flip-anim');
        void tiles[1].offsetWidth;
        tiles[1].classList.add('flip-anim');
      }
    }
  }
  tickClocks();
  setInterval(tickClocks, 1000);

  var _KIOSK_API = (function() {
    var p = window.location.pathname || '';
    var idx = p.indexOf('/api/kiosk/');
    return idx >= 0 ? (p.slice(0, idx) + '/api/kiosk') : '/dashboards/api/kiosk';
  })();
  function _postToKioskHost(payload) {
    if (window.parent && window.parent !== window) {
      window.parent.postMessage(payload, '*');
    } else if (window.__clereNativeBridgeLoaded) {
      window.postMessage(payload, '*');
    }
  }

  // 2. Real-time 1:1 finger-tracking carousel drag + interactive widget taps (live kiosk only)
  if (window.self === window.top || window.location.search.indexOf('live=1') !== -1) {
    var _dragActive = false, _dragLocked = false, _dragIsHoriz = false;
    var _startX = 0, _startY = 0, _lastX = 0, _lastT = 0, _vx = 0, _swipeHandledAt = 0;

    document.addEventListener('touchstart', function(ev) {
      if (!ev.touches || ev.touches.length !== 1) return;
      _dragActive = true;
      _dragLocked = false;
      _dragIsHoriz = false;
      _startX = _lastX = ev.touches[0].screenX;
      _startY = ev.touches[0].screenY;
      _lastT = performance.now();
      _vx = 0;
    }, { passive: true });

    document.addEventListener('touchmove', function(ev) {
      if (!_dragActive || !ev.touches || ev.touches.length !== 1) return;
      var sx = ev.touches[0].screenX;
      var sy = ev.touches[0].screenY;
      var dx = sx - _startX;
      var dy = sy - _startY;
      if (!_dragLocked) {
        if (Math.abs(dx) < 8 && Math.abs(dy) < 8) return;
        _dragLocked = true;
        _dragIsHoriz = Math.abs(dx) > Math.abs(dy) * 1.15;
        if (_dragIsHoriz && window.parent && window.parent !== window) {
          window.parent.postMessage({ type: 'kiosk-drag-start' }, '*');
        }
      }
      if (!_dragIsHoriz) return;
      if (ev.cancelable) ev.preventDefault();
      var nowT = performance.now();
      var dt = nowT - _lastT;
      if (dt >= 4) {
        var instVx = (sx - _lastX) / dt;
        _vx = _vx * 0.45 + instVx * 0.55;
        _lastX = sx;
        _lastT = nowT;
      }
      if (window.parent && window.parent !== window) {
        window.parent.postMessage({ type: 'kiosk-drag-move', dx: dx, unit: 'screen' }, '*');
      }
    }, { passive: false });

    function finishDrag() {
      if (!_dragActive) return;
      _dragActive = false;
      if (_dragIsHoriz) {
        _swipeHandledAt = Date.now();
        var dx = _lastX - _startX;
        var vx = (performance.now() - _lastT > 90) ? 0 : _vx;
        if (window.parent && window.parent !== window) {
          window.parent.postMessage({ type: 'kiosk-drag-end', dx: dx, vx: vx, unit: 'screen' }, '*');
        }
      }
      _dragLocked = false;
      _dragIsHoriz = false;
    }
    document.addEventListener('touchend', finishDrag, { passive: true });
    document.addEventListener('touchcancel', finishDrag, { passive: true });

    document.addEventListener('keydown', function(ev) {
      if (ev.key === 'ArrowLeft' || ev.key === 'ArrowRight') {
        if (window.parent && window.parent !== window) {
          window.parent.postMessage({ type: 'kiosk-key', key: ev.key }, '*');
        }
      }
    });

    var _haHoldUntil = {};
    var _haSeq = {};
    var _haDebounce = {};
    var _lastSliderInteractAt = 0;

    function nextHaSeq(entityId) {
      var n = (_haSeq[entityId] || 0) + 1;
      _haSeq[entityId] = n;
      return n;
    }

    function setHaPending(entityId, pending) {
      if (!entityId) return;
      var nodes = document.querySelectorAll('[data-ha-entity="' + entityId.replace(/"/g, '\\"') + '"]');
      for (var i = 0; i < nodes.length; i++) {
        nodes[i].classList.toggle('is-pending', !!pending);
      }
    }

    function pulseHaSettled(entityId) {
      if (!entityId) return;
      var wraps = document.querySelectorAll('[data-ha-slider-wrap="1"][data-ha-entity="' + entityId.replace(/"/g, '\\"') + '"]');
      for (var i = 0; i < wraps.length; i++) {
        var w = wraps[i];
        w.classList.remove('is-settled');
        void w.offsetWidth;
        w.classList.add('is-settled');
      }
    }

    function scheduleHaReconcile(entityId, seq, delayMs, provider) {
      if (!entityId) return;
      var isHue = provider === 'hue';
      var url = isHue
        ? (_KIOSK_API + '/hue/states?ids=' + encodeURIComponent(entityId))
        : (_KIOSK_API + '/ha/states?ids=' + encodeURIComponent(entityId));
      setTimeout(function() {
        if (document.hidden || _haSeq[entityId] !== seq) return;
        fetch(url, { cache: 'no-store' })
          .then(function(r) { return r.ok ? r.json() : null; })
          .then(function(d) {
            if (_haSeq[entityId] !== seq) return;
            setHaPending(entityId, false);
            var map = d && (isHue ? d.items : d.entities);
            if (map && map[entityId]) {
              applyHaEntityDom(entityId, map[entityId], true);
              pulseHaSettled(entityId);
            }
          })
          .catch(function() {
            if (_haSeq[entityId] === seq) setHaPending(entityId, false);
          });
      }, delayMs || 2200);
    }

    function _lightSafeRgb(r, g, b) {
      var rr = Math.max(0, Math.min(255, Math.round(Number(r) || 0)));
      var gg = Math.max(0, Math.min(255, Math.round(Number(g) || 0)));
      var bb = Math.max(0, Math.min(255, Math.round(Number(b) || 0)));
      function lin(c) { c /= 255; return c <= 0.03928 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); }
      var lum = 0.2126 * lin(rr) + 0.7152 * lin(gg) + 0.0722 * lin(bb);
      var mx = Math.max(rr, gg, bb), mn = Math.min(rr, gg, bb), chroma = mx - mn;
      if (chroma < 42 && lum > 0.48) {
        return (bb - rr) >= 10 ? [2, 132, 199] : [217, 119, 6];
      }
      if (lum > 0.42) {
        var r1 = rr / 255, g1 = gg / 255, b1 = bb / 255;
        var max1 = Math.max(r1, g1, b1), min1 = Math.min(r1, g1, b1), d = max1 - min1;
        var h = 0, l = (max1 + min1) / 2, s = 0;
        if (d > 0) {
          s = l > 0.5 ? d / (2 - max1 - min1) : d / (max1 + min1);
          if (max1 === r1) h = ((g1 - b1) / d + (g1 < b1 ? 6 : 0)) / 6;
          else if (max1 === g1) h = ((b1 - r1) / d + 2) / 6;
          else h = ((r1 - g1) / d + 4) / 6;
        }
        var nl = Math.min(l, 0.44);
        var ns = chroma >= 20 ? Math.max(s, 0.68) : s;
        function hue2rgb(p, q, t) {
          if (t < 0) t += 1; if (t > 1) t -= 1;
          if (t < 1/6) return p + (q - p) * 6 * t;
          if (t < 1/2) return q;
          if (t < 2/3) return p + (q - p) * (2/3 - t) * 6;
          return p;
        }
        var q = nl < 0.5 ? nl * (1 + ns) : nl + ns - nl * ns;
        var p = 2 * nl - q;
        return [
          Math.round(hue2rgb(p, q, h + 1/3) * 255),
          Math.round(hue2rgb(p, q, h) * 255),
          Math.round(hue2rgb(p, q, h - 1/3) * 255)
        ];
      }
      return [rr, gg, bb];
    }

    function _setHaRgbVars(el, r, g, b) {
      if (!el) return;
      var lrgb = _lightSafeRgb(r, g, b);
      el.style.removeProperty('--ha-rgb');
      el.style.setProperty('--ha-rgb-dark', r + ',' + g + ',' + b);
      el.style.setProperty('--ha-rgb-light', lrgb[0] + ',' + lrgb[1] + ',' + lrgb[2]);
    }

    function applyHaEntityDom(entityId, ent, force) {
      if (!entityId || !ent) return;
      if (!force && _haHoldUntil[entityId] && Date.now() < _haHoldUntil[entityId]) return;
      var nodes = document.querySelectorAll('[data-ha-entity="' + entityId.replace(/"/g, '\\"') + '"]');
      for (var i = 0; i < nodes.length; i++) {
        var el = nodes[i];
        if (el.hasAttribute('data-ha-slider-wrap') || el.classList.contains('ha-slider-input') || el.hasAttribute('data-ha-swatch') || el.hasAttribute('data-hue-scene-pill')) continue;
        var isOn = !!ent.is_on;
        var isUnavail = !!ent.unavailable;
        if (el.classList.contains('ha-tile')) {
          el.classList.toggle('ha-tile-on', isOn);
          el.classList.toggle('ha-unavail', isUnavail);
        } else if (el.classList.contains('ha-hero')) {
          el.classList.toggle('ha-hero-on', isOn);
          el.classList.toggle('ha-unavail', isUnavail);
        } else if (el.classList.contains('ha-row')) {
          el.classList.toggle('ha-row-on', isOn);
          el.classList.toggle('ha-unavail', isUnavail);
        }
        el.setAttribute('data-ha-toggleable', ent.toggleable ? '1' : '0');
        el.style.opacity = '';
        if (Array.isArray(ent.rgb_color) && ent.rgb_color.length === 3) {
          _setHaRgbVars(el, ent.rgb_color[0], ent.rgb_color[1], ent.rgb_color[2]);
        }
        var grads = Array.isArray(ent.gradient_colors) ? ent.gradient_colors.filter(function(c) { return Array.isArray(c) && c.length === 3; }) : [];
        if (isOn && grads.length >= 2) {
          var lGrads = grads.map(function(c) { return _lightSafeRgb(c[0], c[1], c[2]); });
          var gSolid = grads.map(function(c) { return 'rgb(' + c[0] + ',' + c[1] + ',' + c[2] + ')'; }).join(',');
          var gSolidL = lGrads.map(function(c) { return 'rgb(' + c[0] + ',' + c[1] + ',' + c[2] + ')'; }).join(',');
          var gDark = grads.map(function(c) { return 'rgba(' + c[0] + ',' + c[1] + ',' + c[2] + ',0.28)'; }).join(',');
          var gLight = lGrads.map(function(c) { return 'rgba(' + c[0] + ',' + c[1] + ',' + c[2] + ',0.30)'; }).join(',');
          var gIco = grads.map(function(c) { return 'rgba(' + c[0] + ',' + c[1] + ',' + c[2] + ',0.46)'; }).join(',');
          var gIcoL = lGrads.map(function(c) { return 'rgba(' + c[0] + ',' + c[1] + ',' + c[2] + ',0.36)'; }).join(',');
          el.style.setProperty('--ha-grad', 'linear-gradient(90deg,' + gSolid + ')');
          el.style.setProperty('--ha-grad-light', 'linear-gradient(90deg,' + gSolidL + ')');
          el.style.setProperty('--ha-grad-soft', 'linear-gradient(145deg,' + gDark + ',rgba(8,12,20,0.72))');
          el.style.setProperty('--ha-grad-soft-light', 'linear-gradient(145deg,' + gLight + ',rgba(255,255,255,0.62))');
          el.style.setProperty('--ha-grad-ico', 'linear-gradient(135deg,' + gIco + ')');
          el.style.setProperty('--ha-grad-ico-light', 'linear-gradient(135deg,' + gIcoL + ')');
          el.classList.add('ha-has-grad');
        } else {
          el.classList.remove('ha-has-grad');
        }
        var valEl = el.querySelector('[data-ha-val="1"]');
        if (valEl) {
          if (ent.value !== undefined) valEl.textContent = String(ent.value);
          if (valEl.classList.contains('ha-val')) valEl.classList.toggle('ha-on', isOn);
        }
        var swEl = el.querySelector('[data-ha-switch="1"]');
        if (swEl) swEl.classList.toggle('on', isOn);
        var actTxt = el.querySelector('[data-ha-action-txt="1"]');
        if (actTxt) {
          var isScene = (el.getAttribute('data-ha-domain') === 'scene');
          actTxt.textContent = isOn ? 'Active' : (isScene ? 'Tap to activate' : 'Tap to turn on');
        }
        if (Array.isArray(ent.scenes)) {
          var activeMap = {};
          for (var scI = 0; scI < ent.scenes.length; scI++) {
            activeMap[ent.scenes[scI].scene_id] = !!ent.scenes[scI].is_active;
          }
          var pillNodes = el.querySelectorAll('[data-hue-scene-pill="1"]');
          for (var pI = 0; pI < pillNodes.length; pI++) {
            var psid = pillNodes[pI].getAttribute('data-hue-scene-id');
            if (psid && Object.prototype.hasOwnProperty.call(activeMap, psid)) {
              pillNodes[pI].classList.toggle('active', activeMap[psid]);
            }
          }
        }
        var sWrap = el.querySelector('[data-ha-slider-wrap="1"]');
        if (sWrap && sWrap.dataset.dragging !== '1') {
          var sAct = sWrap.getAttribute('data-ha-action') || '';
          var pct = null;
          if (sAct === 'set_brightness' && ent.brightness_pct !== null && ent.brightness_pct !== undefined) {
            pct = isOn ? Number(ent.brightness_pct) : 0;
          } else if (sAct === 'set_percentage' && ent.percentage !== null && ent.percentage !== undefined) {
            pct = isOn ? Number(ent.percentage) : 0;
          } else if (sAct === 'set_position' && ent.position !== null && ent.position !== undefined) {
            pct = Number(ent.position);
          }
          if (pct !== null && !isNaN(pct)) {
            pct = Math.max(0, Math.min(100, Math.round(pct)));
            sWrap.style.setProperty('--ha-pct', pct + '%');
            var inp = sWrap.querySelector('.ha-slider-input');
            if (inp) inp.value = String(pct);
            var pctEl = sWrap.querySelector('.ha-slider-pct');
            if (pctEl) pctEl.textContent = pct + '%';
          }
        }
      }
    }

    // Wire tablet HA sliders with direct Pointer Events (zero native range-input release jumps!)
    var haSliderWraps = document.querySelectorAll('[data-ha-slider-wrap="1"]');
    for (var si = 0; si < haSliderWraps.length; si++) {
      (function(wrap) {
        var inp = wrap.querySelector('.ha-slider-input');
        var eid = wrap.getAttribute('data-ha-entity');
        var provider = wrap.getAttribute('data-ha-provider') || 'ha';
        var isHue = provider === 'hue';
        var act = wrap.getAttribute('data-ha-action') || 'set_brightness';
        var step = Math.max(1, Number(wrap.getAttribute('data-ha-step')) || 1);
        var activePid = null;
        var lastVal = Number(inp ? inp.value : 0) || 0;

        function calcPct(clientX) {
          var rect = wrap.getBoundingClientRect();
          if (rect.width <= 1) return lastVal;
          var h = rect.height || 44;
          var minX = rect.left + h * 0.5;
          var maxX = rect.right - h * 0.5;
          var ratio = maxX > minX ? (clientX - minX) / (maxX - minX) : (clientX - rect.left) / rect.width;
          var raw = Math.max(0, Math.min(100, ratio * 100));
          var snapped = Math.round(raw / step) * step;
          return Math.max(0, Math.min(100, snapped));
        }

        function renderDragVal(v) {
          lastVal = v;
          wrap.style.setProperty('--ha-pct', v + '%');
          if (inp) inp.value = String(v);
          var pctEl = wrap.querySelector('.ha-slider-pct');
          if (pctEl) pctEl.textContent = v + '%';
          var tile = wrap.closest('.ha-tile, .ha-hero, .ha-row');
          if (tile) {
            var isOnNow = v > 0;
            if (tile.classList.contains('ha-tile')) tile.classList.toggle('ha-tile-on', isOnNow);
            if (tile.classList.contains('ha-hero')) tile.classList.toggle('ha-hero-on', isOnNow);
            if (tile.classList.contains('ha-row')) tile.classList.toggle('ha-row-on', isOnNow);
            var valEl = tile.querySelector('[data-ha-val="1"]');
            if (valEl) valEl.textContent = isOnNow ? (v + '%') : 'Off';
            var swEl = tile.querySelector('[data-ha-switch="1"]');
            if (swEl) swEl.classList.toggle('on', isOnNow);
          }
        }

        function commitSlider(v) {
          if (!eid) return;
          if (_haDebounce[eid]) clearTimeout(_haDebounce[eid]);
          var seq = nextHaSeq(eid);
          _haHoldUntil[eid] = Date.now() + 6000;
          setHaPending(eid, true);
          _haDebounce[eid] = setTimeout(function() {
            if (_haSeq[eid] !== seq) return;
            var body = isHue ? { item_id: eid, action: act } : { entity_id: eid, action: act };
            if (act === 'set_brightness') body.brightness_pct = v;
            else if (act === 'set_percentage') body.percentage = v;
            else if (act === 'set_position') body.position = v;
            fetch(isHue ? (_KIOSK_API + '/hue/control') : (_KIOSK_API + '/ha/control'), {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify(body)
            }).then(function(r) { return r.ok ? r.json() : null; }).then(function(d) {
              if (_haSeq[eid] !== seq) return;
              var updatedObj = d && (isHue ? d.item : d.entity);
              if (updatedObj) {
                _haHoldUntil[eid] = 0;
                setHaPending(eid, false);
                applyHaEntityDom(eid, updatedObj, true);
                pulseHaSettled(eid);
              } else {
                scheduleHaReconcile(eid, seq, 2200, provider);
              }
            }).catch(function() {
              if (_haSeq[eid] === seq) setHaPending(eid, false);
            });
          }, 140);
        }

        wrap.addEventListener('click', function(e) { e.stopPropagation(); });
        wrap.addEventListener('touchstart', function(e) { e.stopPropagation(); }, { passive: true });
        wrap.addEventListener('touchmove', function(e) { e.stopPropagation(); }, { passive: true });
        wrap.addEventListener('touchend', function(e) { e.stopPropagation(); }, { passive: true });
        wrap.addEventListener('pointerdown', function(e) {
          e.stopPropagation();
          e.preventDefault();
          activePid = e.pointerId;
          _lastSliderInteractAt = Date.now();
          if (eid) {
            nextHaSeq(eid); // cancel any older in-flight response from stomping this drag
            _haHoldUntil[eid] = Date.now() + 6000;
            setHaPending(eid, false);
          }
          wrap.dataset.dragging = '1';
          wrap.classList.add('is-dragging');
          wrap.classList.remove('is-settled');
          try { wrap.setPointerCapture(e.pointerId); } catch (err) {}
          renderDragVal(calcPct(e.clientX));
        });
        wrap.addEventListener('pointermove', function(e) {
          if (activePid === null || e.pointerId !== activePid) return;
          e.stopPropagation();
          _lastSliderInteractAt = Date.now();
          if (eid) _haHoldUntil[eid] = Date.now() + 6000;
          renderDragVal(calcPct(e.clientX));
        });
        function finishDrag(e) {
          if (activePid === null || (e && e.pointerId !== undefined && e.pointerId !== activePid)) return;
          if (e) e.stopPropagation();
          activePid = null;
          _lastSliderInteractAt = Date.now();
          wrap.dataset.dragging = '0';
          wrap.classList.remove('is-dragging');
          try { if (e && e.pointerId !== undefined) wrap.releasePointerCapture(e.pointerId); } catch (err) {}
          commitSlider(lastVal);
        }
        wrap.addEventListener('pointerup', finishDrag);
        wrap.addEventListener('pointercancel', finishDrag);
      })(haSliderWraps[si]);
    }

    // Lightweight live HA & Hue state poller (updates tiles in place every 15s with zero page reload)
    (function startHaLivePoll() {
      var seenHa = {}, idsHa = [];
      var seenHue = {}, idsHue = [];
      var els = document.querySelectorAll('.ha-tile[data-ha-entity], .ha-hero[data-ha-entity], .ha-row[data-ha-entity]');
      for (var i = 0; i < els.length; i++) {
        var id = els[i].getAttribute('data-ha-entity');
        var prov = els[i].getAttribute('data-ha-provider') || 'ha';
        if (!id) continue;
        if (prov === 'hue') {
          if (!seenHue[id]) { seenHue[id] = 1; idsHue.push(id); }
        } else {
          if (!seenHa[id]) { seenHa[id] = 1; idsHa.push(id); }
        }
      }
      if (!idsHa.length && !idsHue.length) return;
      setInterval(function() {
        if (document.hidden) return;
        if (idsHa.length) {
          fetch(_KIOSK_API + '/ha/states?ids=' + encodeURIComponent(idsHa.join(',')), { cache: 'no-store' })
            .then(function(r) { return r.ok ? r.json() : null; })
            .then(function(d) {
              if (!d || !d.entities) return;
              for (var k in d.entities) {
                if (Object.prototype.hasOwnProperty.call(d.entities, k)) applyHaEntityDom(k, d.entities[k]);
              }
            })
            .catch(function() {});
        }
        if (idsHue.length) {
          fetch(_KIOSK_API + '/hue/states?ids=' + encodeURIComponent(idsHue.join(',')), { cache: 'no-store' })
            .then(function(r) { return r.ok ? r.json() : null; })
            .then(function(d) {
              if (!d || !d.items) return;
              for (var k in d.items) {
                if (Object.prototype.hasOwnProperty.call(d.items, k)) applyHaEntityDom(k, d.items[k]);
              }
            })
            .catch(function() {});
        }
      }, 15000);
    })();

    // Listen for live sync messages from the parent Kiosk Hue Detail Modal
    window.addEventListener('message', function(ev) {
      if (!ev.data || ev.data.type !== 'kiosk-hue-sync') return;
      if (ev.data.item_id && ev.data.item) {
        _haHoldUntil[ev.data.item_id] = 0;
        applyHaEntityDom(ev.data.item_id, ev.data.item, true);
      }
    });

    var INTERACTIVE_TYPES = {
      weather: 1, hourly_weather: 1, sun_moon_aqi: 1, feeds: 1, local_events: 1,
      calendar: 1, mini_calendar: 1, stocks: 1, ha_camera: 1,
      photo: 1, todos: 1, quote: 1, ai_briefing: 1, ai_prompt: 1
    };
    document.addEventListener('click', function(ev) {
      if (Date.now() - _swipeHandledAt < 450) {
        ev.preventDefault();
        ev.stopPropagation();
        return;
      }
      if (!ev.target || !ev.target.closest) return;
      // 1. Launcher links navigate directly
      if (ev.target.closest('a[data-kl-url]')) return;
      // 1b. Games widget tiles open the nearly full-screen Games modal directly
      var kgBtn = ev.target.closest('[data-kg-game]');
      if (kgBtn) {
        var gId = kgBtn.getAttribute('data-kg-game') || 'wordle';
        var kgAi = kgBtn.getAttribute('data-kg-ai') !== '0';
        var kgDiff = kgBtn.getAttribute('data-kg-diff') || 'standard';
        _postToKioskHost({ type: 'kiosk-games-open', game: gId, aiEnabled: kgAi, difficulty: kgDiff });
        return;
      }
      // 2a. Inline Hue room/zone scene pill clicks
      var scenePillEl = ev.target.closest('[data-hue-scene-pill="1"]');
      if (scenePillEl) {
        ev.stopPropagation();
        var spItemId = scenePillEl.getAttribute('data-ha-entity');
        var spSceneId = scenePillEl.getAttribute('data-hue-scene-id');
        if (!spItemId || !spSceneId) return;
        var spSeq = nextHaSeq(spItemId);
        _haHoldUntil[spItemId] = Date.now() + 5500;
        setHaPending(spItemId, true);
        var spTile = scenePillEl.closest('.ha-tile, .ha-hero');
        if (spTile) {
          var allPills = spTile.querySelectorAll('[data-hue-scene-pill="1"]');
          for (var pIdx = 0; pIdx < allPills.length; pIdx++) {
            allPills[pIdx].classList.toggle('active', allPills[pIdx] === scenePillEl);
          }
          if (spTile.classList.contains('ha-tile')) spTile.classList.add('ha-tile-on');
          if (spTile.classList.contains('ha-hero')) spTile.classList.add('ha-hero-on');
          var spSw = spTile.querySelector('[data-ha-switch="1"]');
          if (spSw) spSw.classList.add('on');
        }
        fetch(_KIOSK_API + '/hue/control', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ item_id: spItemId, action: 'activate_scene', scene_id: spSceneId })
        }).then(function(r) { return r.ok ? r.json() : null; }).then(function(d) {
          if (_haSeq[spItemId] !== spSeq) return;
          if (d && d.item) {
            _haHoldUntil[spItemId] = 0;
            setHaPending(spItemId, false);
            applyHaEntityDom(spItemId, d.item, true);
          } else {
            scheduleHaReconcile(spItemId, spSeq, 2200, 'hue');
          }
        }).catch(function() {
          if (_haSeq[spItemId] === spSeq) setHaPending(spItemId, false);
        });
        return;
      }
      // 2. Color / warmth swatch clicks
      var swatchEl = ev.target.closest('[data-ha-swatch="1"]');
      if (swatchEl) {
        ev.stopPropagation();
        var swEid = swatchEl.getAttribute('data-ha-entity');
        var swProv = swatchEl.getAttribute('data-ha-provider') || 'ha';
        var swIsHue = swProv === 'hue';
        var swRgb = swatchEl.getAttribute('data-ha-rgb');
        var swKelv = swatchEl.getAttribute('data-ha-kelvin');
        var swBody = swIsHue ? { item_id: swEid, action: swRgb ? 'set_rgb' : 'set_color_temp' } : { entity_id: swEid, action: 'set_color' };
        var tileEl = swatchEl.closest('.ha-tile, .ha-hero');
        if (swRgb) {
          var parts = swRgb.split(',').map(function(n) { return Number(n) || 0; });
          if (parts.length === 3) {
            swBody.rgb_color = parts;
            if (tileEl) _setHaRgbVars(tileEl, parts[0], parts[1], parts[2]);
          }
        } else if (swKelv) {
          swBody.color_temp_kelvin = Number(swKelv) || 2700;
          if (tileEl) {
            if (Number(swKelv) >= 4500) _setHaRgbVars(tileEl, 186, 230, 253);
            else _setHaRgbVars(tileEl, 253, 186, 116);
          }
        }
        var swSeq = swEid ? nextHaSeq(swEid) : 0;
        if (swEid) {
          _haHoldUntil[swEid] = Date.now() + 5500;
          setHaPending(swEid, true);
        }
        if (tileEl) {
          if (tileEl.classList.contains('ha-tile')) tileEl.classList.add('ha-tile-on');
          if (tileEl.classList.contains('ha-hero')) tileEl.classList.add('ha-hero-on');
          var swTog = tileEl.querySelector('[data-ha-switch="1"]');
          if (swTog) swTog.classList.add('on');
        }
        fetch(swIsHue ? (_KIOSK_API + '/hue/control') : (_KIOSK_API + '/ha/control'), {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(swBody)
        }).then(function(r) { return r.ok ? r.json() : null; }).then(function(d) {
          if (_haSeq[swEid] !== swSeq) return;
          var swUpdated = d && (swIsHue ? d.item : d.entity);
          if (swUpdated) {
            _haHoldUntil[swEid] = 0;
            setHaPending(swEid, false);
            applyHaEntityDom(swEid, swUpdated, true);
          } else {
            scheduleHaReconcile(swEid, swSeq, 2200, swProv);
          }
        }).catch(function() {
          if (_haSeq[swEid] === swSeq) setHaPending(swEid, false);
        });
        return;
      }

        // Ignore clicks inside slider, swatch, or scene pill controls, or right after a slider drag
        if (ev.target.closest('.ha-slider-wrap, .ha-swatches, .hue-scene-row')) return;
        if (Date.now() - _lastSliderInteractAt < 400) return;

      // Toggleable Home Assistant & Philips Hue entities
      var haTarget = ev.target.closest('[data-ha-toggleable="1"]');
      if (haTarget) {
        var entityId = haTarget.getAttribute('data-ha-entity');
        var togProv = haTarget.getAttribute('data-ha-provider') || 'ha';
        var togIsHue = togProv === 'hue';
        var togDomain = haTarget.getAttribute('data-ha-domain') || '';
        if (!entityId) return;
        // On Tablet Kiosk, Hue rooms/zones/lights/plugs/master use split taps:
        // pill switch or action-pill toggles directly; tapping tile body opens the full Hue Detail Modal
        var clickedSwitch = !!ev.target.closest('[data-ha-switch="1"], .ha-switch-wrap, [data-ha-action-pill="1"]');
        if (togIsHue && togDomain !== 'scene' && !clickedSwitch && ((window.parent && window.parent !== window) || window.__clereNativeBridgeLoaded)) {
          _postToKioskHost({
            type: 'kiosk-hue-detail',
            item_id: entityId,
            label: haTarget.getAttribute('data-hue-label') || '',
            kind: togDomain
          });
          return;
        }
        var togSeq = nextHaSeq(entityId);
        _haHoldUntil[entityId] = Date.now() + 5500;
        setHaPending(entityId, true);
        // Optimistic immediate toggle feedback
        var wasOn = haTarget.classList.contains('ha-tile-on') || haTarget.classList.contains('ha-hero-on') || haTarget.classList.contains('ha-row-on');
        var nextOn = (togDomain === 'scene') ? true : !wasOn;
        if (haTarget.classList.contains('ha-tile')) haTarget.classList.toggle('ha-tile-on', nextOn);
        if (haTarget.classList.contains('ha-hero')) haTarget.classList.toggle('ha-hero-on', nextOn);
        if (haTarget.classList.contains('ha-row')) haTarget.classList.toggle('ha-row-on', nextOn);
        var swOpt = haTarget.querySelector('[data-ha-switch="1"]');
        if (swOpt) swOpt.classList.toggle('on', nextOn);
        var actOpt = haTarget.querySelector('[data-ha-action-txt="1"]');
        if (actOpt) actOpt.textContent = nextOn ? 'Active' : (togDomain === 'scene' ? 'Tap to activate' : 'Tap to turn on');
        var optVal = haTarget.querySelector('[data-ha-val="1"]');
        if (optVal && (optVal.textContent === 'On' || optVal.textContent === 'Off' || optVal.textContent === 'Activate' || /%$/.test(optVal.textContent || ''))) {
          optVal.textContent = (togDomain === 'scene') ? 'Active' : (nextOn ? 'On' : 'Off');
        }
        if (!nextOn) {
          var sWrapOff = haTarget.querySelector('[data-ha-slider-wrap="1"]');
          if (sWrapOff) {
            sWrapOff.style.setProperty('--ha-pct', '0%');
            var sInpOff = sWrapOff.querySelector('.ha-slider-input');
            if (sInpOff) sInpOff.value = '0';
            var sPctOff = sWrapOff.querySelector('.ha-slider-pct');
            if (sPctOff) sPctOff.textContent = '0%';
          }
        }
        fetch(togIsHue ? (_KIOSK_API + '/hue/toggle') : (_KIOSK_API + '/ha/toggle'), {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(togIsHue ? { item_id: entityId } : { entity_id: entityId })
        }).then(function(r) { return r.ok ? r.json() : null; }).then(function(d) {
          if (_haSeq[entityId] !== togSeq) return;
          var togUpdated = d && (togIsHue ? d.item : d.entity);
          if (togUpdated) {
            _haHoldUntil[entityId] = 0;
            setHaPending(entityId, false);
            applyHaEntityDom(entityId, togUpdated, true);
          } else {
            scheduleHaReconcile(entityId, togSeq, 2200, togProv);
          }
        }).catch(function() {
          if (_haSeq[entityId] !== togSeq) return;
          _haHoldUntil[entityId] = 0;
          setHaPending(entityId, false);
          if (haTarget.classList.contains('ha-tile')) haTarget.classList.toggle('ha-tile-on', wasOn);
          if (haTarget.classList.contains('ha-hero')) haTarget.classList.toggle('ha-hero-on', wasOn);
          if (haTarget.classList.contains('ha-row')) haTarget.classList.toggle('ha-row-on', wasOn);
          if (swOpt) swOpt.classList.toggle('on', wasOn);
          if (actOpt) actOpt.textContent = wasOn ? 'Active' : (togDomain === 'scene' ? 'Tap to activate' : 'Tap to turn on');
        });
        return;
      }
      // 3. Interactive widget cards open glassmorphic detail modals / toggle todos
      var card = ev.target.closest('.card[data-widget-id]');
      if (!card) return;
      var wtype = card.getAttribute('data-widget-type') || '';
      if (!INTERACTIVE_TYPES[wtype]) return;
      var wid = card.getAttribute('data-widget-id') || '';
      var itemIdx = 0;
      var rowSel = wtype === 'feeds' ? '.feed-item' : (wtype === 'local_events' ? '.ev-row' : (wtype === 'todos' ? '.todo-item' : (wtype === 'stocks' ? '.stk-row' : null)));
      if (rowSel) {
        var clickedRow = ev.target.closest(rowSel);
        if (clickedRow) {
          var allRows = card.querySelectorAll(rowSel);
          for (var r = 0; r < allRows.length; r++) {
            if (allRows[r] === clickedRow) { itemIdx = r; break; }
          }
        }
      }
      _postToKioskHost({
        type: 'kiosk-interact',
        widgetId: wid,
        widgetType: wtype,
        itemIndex: itemIdx
      });
    });
  }

  // 3. Shared active-slide state + ambient video wallpaper controller + live data widget poller
  var _slideActive = (window.self === window.top || window.location.search.indexOf('live=1') === -1);
  var _bgVid = document.querySelector('.page-bg-video');
  var _syncBgVideo = null;
  if (_bgVid) {
    var _reducedMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    _syncBgVideo = function() {
      if (_reducedMotion || document.hidden || !_slideActive) {
        try { _bgVid.pause(); } catch (e) {}
      } else {
        try {
          var p = _bgVid.play();
          if (p && p.catch) p.catch(function() {});
        } catch (e) {}
      }
    };
    _bgVid.addEventListener('ended', function() {
      if (!_reducedMotion && _slideActive && !document.hidden) {
        try { _bgVid.currentTime = 0; var p = _bgVid.play(); if (p && p.catch) p.catch(function() {}); } catch (e) {}
      }
    });
    document.addEventListener('visibilitychange', _syncBgVideo);
    _syncBgVideo();
  }

  // 3b. In-place live widget data poller (stocks, weather, calendar, feeds, cameras, status bar, etc.)
  var _onSlideActivated = null;
  if (window.self === window.top || window.location.search.indexOf('live=1') !== -1) {
    (function startLiveWidgetPoll() {
      var pageId = document.body && document.body.getAttribute('data-page-id');
      if (!pageId) return;
      var skipTypes = { home_assistant: 1, philips_hue: 1, kiosk_games: 1, kiosk_launcher: 1, qrcode: 1 };
      var cards = document.querySelectorAll('.card[data-widget-id]');
      var hasRefreshable = false;
      for (var i = 0; i < cards.length; i++) {
        var wid = cards[i].getAttribute('data-widget-id') || '';
        var wt = cards[i].getAttribute('data-widget-type') || '';
        if (wid === '__page_status_bar__') { hasRefreshable = true; break; }
        if (skipTypes[wt]) continue;
        if (wt === 'clock' && !cards[i].querySelector('.clock-literary')) continue;
        hasRefreshable = true;
        break;
      }
      if (!hasRefreshable) return;

      var refSec = parseInt((document.body && document.body.getAttribute('data-refresh-seconds')) || '60', 10);
      if (!refSec || isNaN(refSec)) refSec = 60;
      var pollMs = Math.max(15000, Math.min(3600000, refSec * 1000));
      var lastPollAt = Date.now();
      var inFlight = false;

      function pollWidgets() {
        if (inFlight || document.hidden || !_slideActive) return;
        inFlight = true;
        lastPollAt = Date.now();
        var qs = new URLSearchParams(window.location.search || '');
        var vw = qs.get('vw') || String(Math.max(320, Math.round(window.innerWidth || 1000)));
        var vh = qs.get('vh') || String(Math.max(320, Math.round(window.innerHeight || 600)));
        var dpr = qs.get('dpr') || String(Math.min(3, Math.max(1, Number(window.devicePixelRatio) || 1)));
        var dev = qs.get('device') || '';
        var url = _KIOSK_API + '/widgets/' + encodeURIComponent(pageId)
          + '?vw=' + encodeURIComponent(vw)
          + '&vh=' + encodeURIComponent(vh)
          + '&dpr=' + encodeURIComponent(dpr)
          + (dev ? ('&device=' + encodeURIComponent(dev)) : '')
          + '&t=' + Date.now();
        fetch(url, { cache: 'no-store' })
          .then(function(r) { return r.ok ? r.json() : null; })
          .then(function(d) {
            if (!d || !d.widgets) return;
            var clockNeedsSync = false;
            var allCards = document.querySelectorAll('.card[data-widget-id]');
            for (var c = 0; c < allCards.length; c++) {
              var card = allCards[c];
              var id = card.getAttribute('data-widget-id');
              if (!id || !Object.prototype.hasOwnProperty.call(d.widgets, id)) continue;
              var entry = d.widgets[id];
              if (!entry || typeof entry.html !== 'string') continue;
              var bodyEl = card.querySelector('.card-body');
              if (!bodyEl) continue;
              if (card._lastLiveHtml === entry.html) continue;
              card._lastLiveHtml = entry.html;
              bodyEl.innerHTML = entry.html;
              var pillEl = card.querySelector('.scroll-pill');
              if (pillEl && typeof entry.scroll_pill === 'string') {
                pillEl.textContent = entry.scroll_pill;
              }
              if (window.__clereFitCard && card.dataset.autoScale === '1') {
                window.__clereFitCard(card);
              }
              if (entry.type === 'status_bar' || card.querySelector('.sb-clock, .clock-time, .cd-time')) {
                clockNeedsSync = true;
              }
            }
            if (clockNeedsSync) {
              _lastMin = -1;
              tickClocks();
            }
          })
          .catch(function() {})
          .finally(function() { inFlight = false; });
      }

      setInterval(pollWidgets, pollMs);
      _onSlideActivated = function() {
        if ((Date.now() - lastPollAt) >= pollMs) pollWidgets();
      };
      document.addEventListener('visibilitychange', function() {
        if (!document.hidden && _slideActive && (Date.now() - lastPollAt) >= pollMs) {
          pollWidgets();
        }
      });
    })();
  }

  window.addEventListener('message', function(ev) {
    if (ev.data && ev.data.type === 'kiosk-active') {
      _slideActive = Boolean(ev.data.active);
      if (_syncBgVideo) _syncBgVideo();
      if (_slideActive && _onSlideActivated) _onSlideActivated();
    }
  });

  // 4. Hydrate Games widget local stats (streaks, daily checkmarks, best scores)
  function _hydrateGameStats() {
    var els = document.querySelectorAll('[data-kg-stat]');
    if (!els.length) return;
    try {
      var raw = window.localStorage.getItem('kiosk_games_stats_v1');
      if (!raw) return;
      var st = JSON.parse(raw) || {};
      var today = new Date().toISOString().slice(0, 10);
      for (var i = 0; i < els.length; i++) {
        var el = els[i];
        var g = el.getAttribute('data-kg-stat');
        if (g === 'wordle' && st.wordle) {
          var done = st.wordle.lastDate === today && st.wordle.solvedToday;
          var stk = st.wordle.streak || 0;
          if (done) el.textContent = stk > 1 ? ('Solved today · ' + stk + 'd streak') : 'Solved today';
          else if (stk > 0) el.textContent = 'Streak: ' + stk + 'd · Play today';
        } else if (g === 'connections' && st.connections) {
          var cdone = st.connections.lastDate === today && st.connections.solvedToday;
          var cstk = st.connections.streak || 0;
          if (cdone) el.textContent = cstk > 1 ? ('Solved today · ' + cstk + 'd streak') : 'Solved today';
          else if (cstk > 0) el.textContent = 'Streak: ' + cstk + 'd · Play today';
        } else if (g === '2048' && st['2048'] && st['2048'].best) {
          el.textContent = 'Best: ' + Number(st['2048'].best).toLocaleString();
        } else if (g === 'minesweeper' && st.minesweeper && st.minesweeper.wins) {
          var bt = st.minesweeper.bestSec ? (' · Best ' + st.minesweeper.bestSec + 's') : '';
          el.textContent = st.minesweeper.wins + ' wins' + bt;
        } else if (g === 'snake' && st.snake && st.snake.best) {
          el.textContent = 'Best: ' + st.snake.best;
        } else if (g === 'brick_breaker' && st.brick_breaker && st.brick_breaker.best) {
          el.textContent = 'Best: ' + Number(st.brick_breaker.best).toLocaleString();
        }
      }
    } catch (e) {}
  }
  _hydrateGameStats();
  window.addEventListener('message', function(ev) {
    if (ev.data && ev.data.type === 'kiosk-games-stats-refresh') _hydrateGameStats();
  });
})();
</script>"""


_AUTO_FIT_SCRIPT = """<script>
(function() {
  var SKIP_TYPES = {
    status_bar: 1, photo: 1, ha_camera: 1, qrcode: 1, hourly_weather: 1, kiosk_launcher: 1, kiosk_games: 1
  };
  var BOUNDS = {
    date: [0.55, 3.60],
    clock: [0.55, 4.50],
    battery: [0.60, 2.80],
    weather: [0.60, 2.45],
    sun_moon_aqi: [0.60, 3.60],
    workday: [0.60, 1.95],
    countdown: [0.60, 2.55],
    world_clock: [0.58, 2.45],
    uptime: [0.60, 2.40],
    stocks: [0.65, 2.45],
    home_assistant: [0.62, 2.30],
    philips_hue: [0.62, 2.30],
    habits: [0.62, 2.30],
    sports: [0.62, 2.25],
    mini_calendar: [0.58, 3.60],
    on_this_day: [0.65, 2.25],
    local_events: [0.68, 2.80],
    quote: [0.55, 3.60],
    ai_briefing: [0.68, 3.80],
    ai_prompt: [0.68, 3.80],
    feeds: [0.72, 3.60],
    calendar: [0.72, 3.20],
    todos: [0.72, 3.60]
  };

  var NO_TRUNC_SEL = ".hab-name, .hab-col-title, .clock-time, .clock-date, .clock-meta, .comp-sub, .comp-title, .wx-cond, .wx-loc, .mc-cell, .mc-hdr";

  function fitsCard(body) {
    var bw = body.clientWidth;
    var bh = body.clientHeight;
    if (bw < 10 || bh < 10) return true;
    if (body.scrollHeight > bh + 1 || body.scrollWidth > bw + 1) return false;
    var inner = body.firstElementChild;
    if (inner) {
      var cs = window.getComputedStyle(inner);
      if (
        (cs.overflowY === "hidden" || cs.overflowY === "clip") &&
        inner.scrollHeight > inner.clientHeight + 1
      ) {
        return false;
      }
      if (
        (cs.overflowX === "hidden" || cs.overflowX === "clip") &&
        inner.scrollWidth > inner.clientWidth + 1
      ) {
        return false;
      }
      var bRect = body.getBoundingClientRect();
      var kids = inner.children;
      for (var i = 0; i < kids.length; i++) {
        var kr = kids[i].getBoundingClientRect();
        if (kr.width === 0 && kr.height === 0) continue;
        if (kr.top < bRect.top - 1.5 || kr.bottom > bRect.bottom + 1.5) return false;
        if (kr.left < bRect.left - 1.5 || kr.right > bRect.right + 1.5) return false;
      }
    }
    var labels = body.querySelectorAll(NO_TRUNC_SEL);
    for (var j = 0; j < labels.length; j++) {
      var el = labels[j];
      if (el.clientWidth > 0 && el.scrollWidth > el.clientWidth + 2) return false;
      var lcs = window.getComputedStyle(el);
      if (lcs.whiteSpace !== "nowrap" && el.clientHeight > 0 && el.scrollHeight > el.clientHeight + 2) return false;
    }
    return true;
  }

  function fitCard(card) {
    if (!card || card.dataset.autoScale !== "1") return;
    var wtype = card.dataset.widgetType || "";
    if (SKIP_TYPES[wtype]) return;
    if ((wtype === "home_assistant" || wtype === "philips_hue") && document.body.classList.contains("device-tablet")) return;
    var body = card.querySelector(".card-body");
    if (!body || body.clientHeight < 12 || body.clientWidth < 12) return;
    if (wtype === "clock" && body.querySelector(".clock-analog, .clock-swiss, .clock-braun, .clock-literary")) {
      return;
    }
    var b = BOUNDS[wtype] || [0.62, 2.25];
    var lo = b[0], hi = b[1], best = lo;
    for (var iter = 0; iter < 10; iter++) {
      var mid = (lo + hi) * 0.5;
      card.style.setProperty("--widget-scale", mid.toFixed(3));
      card.style.fontSize = mid.toFixed(3) + "em";
      if (fitsCard(body)) {
        best = mid;
        lo = mid;
      } else {
        hi = mid;
      }
    }
    var finalS = Math.max(b[0], best * 0.975);
    card.style.setProperty("--widget-scale", finalS.toFixed(2));
    card.style.fontSize = finalS.toFixed(2) + "em";
    card.dataset.fittedScale = finalS.toFixed(2);
  }

  function fitAll() {
    var cards = document.querySelectorAll('.card[data-auto-scale="1"]');
    for (var i = 0; i < cards.length; i++) fitCard(cards[i]);
  }

  window.__dashFitCard = fitCard;
  window.__dashFitAll = fitAll;
  window.__clereFitCard = fitCard;
  window.__clereFitAll = fitAll;
  fitAll();
  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(fitAll);
  }
})();
</script>"""
