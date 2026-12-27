from __future__ import annotations

import asyncio
import base64
import calendar
import hashlib
import io
import json
import os
import shutil
import tempfile
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

import httpx
from PIL import Image, ImageEnhance, ImageOps

HEADERS = {"User-Agent": "Clere/2.0 (+https://github.com/Jayk423/clere)"}


def compute_mini_calendar(settings: Dict[str, Any], tz_name: str = "America/New_York") -> Dict[str, Any]:
    tz = ZoneInfo(tz_name or "America/New_York")
    today = datetime.now(tz).date()
    start_monday = bool(settings.get("start_monday", False))
    first_weekday = 0 if start_monday else 6  # 0=Mon, 6=Sun
    cal = calendar.Calendar(firstweekday=first_weekday)
    weeks = cal.monthdayscalendar(today.year, today.month)
    day_headers = (
        ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]
        if start_monday
        else ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"]
    )
    return {
        "month_label": today.strftime("%B %Y"),
        "today_day": today.day,
        "headers": day_headers,
        "weeks": weeks,
        "show_week_num": bool(settings.get("show_week_num", False)),
    }


def compute_habits(settings: Dict[str, Any], tz_name: str = "America/New_York") -> Dict[str, Any]:
    tz = ZoneInfo(tz_name or "America/New_York")
    today = datetime.now(tz).date()
    days = [today - timedelta(days=offset) for offset in range(6, -1, -1)]
    day_keys = [d.isoformat() for d in days]
    day_labels = [d.strftime("%a")[0] for d in days]

    raw_habits = settings.get("habits") or []
    rows: List[Dict[str, Any]] = []
    for h in raw_habits:
        if not isinstance(h, dict):
            continue
        name = str(h.get("name", "")).strip()
        if not name:
            continue
        done_set = set(str(x) for x in (h.get("dates") or []))
        dots = [dk in done_set for dk in day_keys]
        # Compute consecutive streak ending today (or yesterday if not checked yet today)
        streak = 0
        cursor = today if today.isoformat() in done_set else today - timedelta(days=1)
        while cursor.isoformat() in done_set:
            streak += 1
            cursor -= timedelta(days=1)
        rows.append(
            {
                "name": name,
                "dots": dots,
                "done_today": today.isoformat() in done_set,
                "streak": streak,
            }
        )
    return {
        "day_labels": day_labels,
        "today_iso": today.isoformat(),
        "rows": rows,
        "empty_hint": "Add daily habits in Clere, then tap to check off.",
    }


def generate_qrcode_svg(settings: Dict[str, Any]) -> Dict[str, Any]:
    mode = str(settings.get("mode", "url")).lower()
    label = str(settings.get("label", "")).strip()
    if mode == "wifi":
        ssid = str(settings.get("wifi_ssid", "")).strip()
        pwd = str(settings.get("wifi_password", ""))
        sec = str(settings.get("wifi_security", "WPA")).upper()
        if not ssid:
            return {"svg": "", "label": label, "empty_hint": "Enter a Wi-Fi SSID in the Designer UI."}
        esc_s = ssid.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace(":", "\\:")
        esc_p = pwd.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace(":", "\\:")
        payload = f"WIFI:T:{sec};S:{esc_s};P:{esc_p};;"
        if not label:
            label = f"Wi-Fi: {ssid}"
    else:
        payload = str(settings.get("text", "")).strip()
        if not payload:
            return {"svg": "", "label": label, "empty_hint": "Enter a URL or text in the Designer UI."}
        if not label:
            label = payload.replace("https://", "").replace("http://", "")[:36]

    try:
        import segno

        qr = segno.make(payload, error="m")
        buf = io.BytesIO()
        qr.save(buf, kind="svg", xmldecl=False, omitsize=True, svgclass="qr-svg", dark="#000000", light=None, border=1)
        svg_str = buf.getvalue().decode("utf-8").replace('stroke="#000"', 'stroke="currentColor"').replace('stroke="#000000"', 'stroke="currentColor"').replace('fill="#000"', 'fill="currentColor"').replace('fill="#000000"', 'fill="currentColor"')
        return {"svg": svg_str, "label": label, "error": None}
    except Exception as exc:
        return {"svg": "", "label": label, "error": f"QR error: {exc}"}


async def fetch_on_this_day(settings: Dict[str, Any], tz_name: str = "America/New_York") -> Dict[str, Any]:
    tz = ZoneInfo(tz_name or "America/New_York")
    today = datetime.now(tz).date()
    max_items = max(1, min(6, int(settings.get("max_items", 3))))
    url = f"https://en.wikipedia.org/api/rest_v1/feed/onthisday/selected/{today.month:02d}/{today.day:02d}"
    try:
        async with httpx.AsyncClient(timeout=12.0, headers=HEADERS, follow_redirects=True) as client:
            r = await client.get(url)
            r.raise_for_status()
            data = r.json()
        selected = data.get("selected") or []
        if not selected:
            return {"date_label": today.strftime("%B %-d"), "items": [], "error": "No history events available."}
        # Pick deterministically for the day so it stays crisp
        seed = int(hashlib.md5(today.isoformat().encode()).hexdigest(), 16)
        start = seed % max(1, len(selected))
        picked = []
        for i in range(min(max_items, len(selected))):
            ev = selected[(start + i) % len(selected)]
            picked.append(
                {
                    "year": str(ev.get("year", "")),
                    "text": str(ev.get("text", "")).strip(),
                }
            )
        return {"date_label": today.strftime("%B %-d"), "items": picked, "error": None}
    except Exception as exc:
        return {"date_label": today.strftime("%B %-d"), "items": [], "error": f"History feed error: {exc}"}


_ESPN_LEAGUES: Dict[str, tuple[str, str]] = {
    "nfl": ("football", "nfl"),
    "nba": ("basketball", "nba"),
    "mlb": ("baseball", "mlb"),
    "nhl": ("hockey", "nhl"),
    "mls": ("soccer", "usa.1"),
    "epl": ("soccer", "eng.1"),
}


async def fetch_sports(settings: Dict[str, Any]) -> Dict[str, Any]:
    league = str(settings.get("league", "nfl")).lower()
    sport_path, league_path = _ESPN_LEAGUES.get(league, ("football", "nfl"))
    fav_raw = str(settings.get("teams", "")).strip()
    fav_teams = {t.strip().upper() for t in fav_raw.split(",") if t.strip()}
    max_games = max(1, min(10, int(settings.get("max_games", 5))))
    url = f"https://site.api.espn.com/apis/site/v2/sports/{sport_path}/{league_path}/scoreboard"
    espn_headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
        "Accept": "application/json, text/plain, */*",
    }
    try:
        async with httpx.AsyncClient(timeout=12.0, headers=espn_headers, follow_redirects=True) as client:
            r = await client.get(url)
            r.raise_for_status()
            data = r.json()
        games: List[Dict[str, Any]] = []
        for ev in data.get("events") or []:
            comps = (ev.get("competitions") or [{}])[0].get("competitors") or []
            if len(comps) < 2:
                continue
            away = next((c for c in comps if c.get("homeAway") == "away"), comps[1])
            home = next((c for c in comps if c.get("homeAway") == "home"), comps[0])
            a_abbr = str((away.get("team") or {}).get("abbreviation", "AWY")).upper()
            h_abbr = str((home.get("team") or {}).get("abbreviation", "HME")).upper()
            if fav_teams and (a_abbr not in fav_teams and h_abbr not in fav_teams):
                continue
            st_type = ((ev.get("status") or {}).get("type") or {})
            status_txt = str(st_type.get("shortDetail") or st_type.get("description") or "")
            is_pre = st_type.get("state") == "pre"
            games.append(
                {
                    "away": a_abbr,
                    "home": h_abbr,
                    "away_score": "" if is_pre else str(away.get("score", "0")),
                    "home_score": "" if is_pre else str(home.get("score", "0")),
                    "status": status_txt,
                    "is_pre": is_pre,
                }
            )
        return {
            "league": league.upper(),
            "games": games[:max_games],
            "empty_hint": "No matching games on the current scoreboard.",
            "error": None,
        }
    except httpx.HTTPStatusError as exc:
        return {
            "league": league.upper(),
            "games": [],
            "empty_hint": f"Scoreboard temporarily unavailable (HTTP {exc.response.status_code}).",
            "error": None,
        }
    except Exception:
        return {
            "league": league.upper(),
            "games": [],
            "empty_hint": "Scoreboard temporarily unavailable.",
            "error": None,
        }


HA_TOGGLEABLE_DOMAINS = {"light", "switch", "input_boolean", "fan", "scene", "script", "button", "input_button", "lock", "cover", "media_player"}
HA_ACTIVE_STATES = {"on", "playing", "open", "home", "heating", "cooling", "heat", "cool", "auto"}


def _format_ha_state(domain: str, val: str, attrs: Dict[str, Any]) -> str:
    if domain == "scene":
        return "Activate"
    if domain in ("button", "input_button"):
        return "Press"
    if domain == "script":
        return "Running" if val.lower() == "on" else "Run"
    if domain == "climate" and attrs.get("current_temperature") is not None:
        c_temp = attrs.get("current_temperature")
        t_temp = attrs.get("temperature")
        return f"{c_temp}° ({val})" if t_temp is None else f"{c_temp}° → {t_temp}°"
    if domain == "media_player" and val == "playing" and attrs.get("media_title"):
        return str(attrs.get("media_title"))[:26]
    unit = str(attrs.get("unit_of_measurement", "")).strip()
    if unit and val not in ("unknown", "unavailable"):
        if unit in ("%", "°", "°F", "°C"):
            return f"{val}{unit}"
        return f"{val} {unit}".strip()
    # Cleanly format ISO timestamps (e.g. 2026-12-12T22:15:03+00:00) instead of raw strings
    if len(val) >= 19 and val[4:5] == "-" and val[7:8] == "-" and val[10:11] in ("T", " "):
        try:
            dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
            return dt.strftime("%b %-d, %-I:%M %p")
        except Exception:
            pass
    return val.replace("_", " ").title() if val.islower() and len(val) <= 14 else val


def resolve_ha_credentials(settings: Dict[str, Any], global_ha: Optional[Any] = None) -> tuple[str, str]:
    w_url = str(settings.get("ha_url", "") or "").strip()
    w_tok = str(settings.get("ha_token", "") or "").strip()
    g_url = str(getattr(global_ha, "url", "") or "").strip() if global_ha is not None else ""
    g_tok = str(getattr(global_ha, "token", "") or "").strip() if global_ha is not None else ""
    default_ha = os.environ.get("HOME_ASSISTANT_URL", "http://homeassistant.local:8123").strip()
    ha_url = (w_url if (w_url and w_tok) else (g_url or w_url or default_ha)).rstrip("/")
    token = w_tok or g_tok
    return ha_url, token


def _build_ha_entity_dict(
    eid: str,
    domain: str,
    custom_lbl: str,
    st: Dict[str, Any],
) -> Dict[str, Any]:
    attrs = st.get("attributes") or {}
    val = str(st.get("state", "—"))
    low = val.lower()
    is_on = low in HA_ACTIVE_STATES
    unavail = low in ("unavailable", "unknown")
    disp = _format_ha_state(domain, val, attrs)

    supports_brightness = False
    supports_color = False
    supports_color_temp = False
    brightness_pct: Optional[int] = None
    rgb_color: Optional[List[int]] = None
    color_temp_kelvin: Optional[int] = None
    min_kelvin = 2000
    max_kelvin = 6500
    supports_percentage = False
    percentage: Optional[int] = None
    percentage_step = 10
    supports_position = False
    position: Optional[int] = None

    if domain == "light":
        modes = [str(m).lower() for m in (attrs.get("supported_color_modes") or [])]
        supports_brightness = any(
            m in ("brightness", "color_temp", "hs", "xy", "rgb", "rgbw", "rgbww") for m in modes
        ) or (attrs.get("brightness") is not None)
        supports_color = any(m in ("hs", "xy", "rgb", "rgbw", "rgbww") for m in modes)
        supports_color_temp = ("color_temp" in modes) or (attrs.get("color_temp_kelvin") is not None)
        if attrs.get("brightness") is not None:
            try:
                brightness_pct = max(0, min(100, int(round(float(attrs["brightness"]) * 100.0 / 255.0))))
            except Exception:
                brightness_pct = 100 if is_on else 0
        elif supports_brightness:
            brightness_pct = 100 if is_on else 0
        raw_rgb = attrs.get("rgb_color")
        if isinstance(raw_rgb, (list, tuple)) and len(raw_rgb) == 3:
            try:
                rgb_color = [max(0, min(255, int(c))) for c in raw_rgb]
            except Exception:
                rgb_color = None
        if attrs.get("color_temp_kelvin") is not None:
            try:
                color_temp_kelvin = int(round(float(attrs["color_temp_kelvin"])))
            except Exception:
                color_temp_kelvin = None
        if rgb_color is None and color_temp_kelvin is not None:
            from .hue import kelvin_to_rgb
            rgb_color = kelvin_to_rgb(color_temp_kelvin)
        elif rgb_color is None and is_on and (supports_brightness or supports_color or supports_color_temp):
            rgb_color = [255, 214, 153]
        try:
            min_kelvin = int(round(float(attrs.get("min_color_temp_kelvin") or 2000)))
            max_kelvin = int(round(float(attrs.get("max_color_temp_kelvin") or 6500)))
        except Exception:
            pass
        if is_on and supports_brightness and brightness_pct is not None and brightness_pct > 0:
            disp = f"{brightness_pct}%"
    elif domain == "fan":
        try:
            sf = int(attrs.get("supported_features") or 0)
        except Exception:
            sf = 0
        supports_percentage = (
            attrs.get("percentage") is not None
            or attrs.get("percentage_step") is not None
            or bool(sf & 1)
        )
        try:
            percentage_step = max(1, min(50, int(round(float(attrs.get("percentage_step") or 10)))))
        except Exception:
            percentage_step = 10
        if supports_percentage:
            try:
                raw_pct = int(round(float(attrs.get("percentage") or 0)))
            except Exception:
                raw_pct = 0
            percentage = raw_pct if is_on else 0
            if is_on and percentage > 0:
                disp = f"{percentage}%"
    elif domain == "cover":
        try:
            sf = int(attrs.get("supported_features") or 0)
        except Exception:
            sf = 0
        supports_position = (attrs.get("current_position") is not None) or bool(sf & 4)
        if supports_position:
            try:
                position = int(round(float(attrs["current_position"]))) if attrs.get("current_position") is not None else (100 if is_on else 0)
            except Exception:
                position = 100 if is_on else 0

    member_entity_ids = [
        str(m).strip()
        for m in (attrs.get("entity_id") or [])
        if isinstance(m, str) and "." in m
    ] if (domain == "light" and isinstance(attrs.get("entity_id"), list)) else []

    return {
        "entity_id": eid,
        "domain": domain,
        "label": custom_lbl or str(attrs.get("friendly_name") or eid),
        "value": disp,
        "raw_state": val,
        "is_on": is_on,
        "unavailable": unavail,
        "toggleable": (domain in HA_TOGGLEABLE_DOMAINS) and not unavail,
        "supports_brightness": supports_brightness,
        "supports_color": supports_color,
        "supports_color_temp": supports_color_temp,
        "brightness_pct": brightness_pct,
        "rgb_color": rgb_color,
        "gradient_colors": [],
        "color_temp_kelvin": color_temp_kelvin,
        "min_kelvin": min_kelvin,
        "max_kelvin": max_kelvin,
        "supports_percentage": supports_percentage,
        "percentage": percentage,
        "percentage_step": percentage_step,
        "supports_position": supports_position,
        "position": position,
        "icon": str(attrs.get("icon") or "").strip().lower(),
        "device_class": str(attrs.get("device_class") or "").strip().lower(),
        "member_entity_ids": member_entity_ids,
    }


async def _enrich_ha_light_group_gradient(
    client: httpx.AsyncClient,
    ha_url: str,
    ent: Dict[str, Any],
) -> None:
    """For an HA light group currently On, fetch member light states and build its deduplicated gradient."""
    members = ent.get("member_entity_ids") or []
    if not members or not ent.get("is_on"):
        return
    from .hue import build_gradient_colors

    async def _fetch_member(mid: str) -> Optional[List[int]]:
        if not mid.startswith("light."):
            return None
        try:
            mr = await client.get(f"{ha_url}/api/states/{mid}")
            if mr.status_code != 200:
                return None
            ment = _build_ha_entity_dict(mid, "light", "", mr.json())
            if ment.get("is_on") and isinstance(ment.get("rgb_color"), list):
                return ment["rgb_color"]
        except Exception:
            return None
        return None

    rgbs = [c for c in await asyncio.gather(*[_fetch_member(m) for m in members[:16]]) if c]
    if rgbs:
        primary_rgb, grad_stops = build_gradient_colors(rgbs)
        if primary_rgb is not None:
            ent["rgb_color"] = primary_rgb
        ent["gradient_colors"] = grad_stops


async def fetch_home_assistant(settings: Dict[str, Any], global_ha: Optional[Any] = None) -> Dict[str, Any]:
    ha_url, token = resolve_ha_credentials(settings, global_ha)
    raw_entities = settings.get("entities") or []
    if not token:
        return {"entities": [], "empty_hint": "Add your Home Assistant token in Kindle & Settings → Home Assistant."}
    if not raw_entities:
        return {"entities": [], "empty_hint": "Search & add entities in the Inspector."}

    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    results: List[Dict[str, Any]] = []
    try:
        async with httpx.AsyncClient(timeout=8.0, headers=headers) as client:
            for item in raw_entities[:12]:
                eid = str(item.get("entity_id", "") if isinstance(item, dict) else item).strip()
                custom_lbl = str(item.get("label", "") if isinstance(item, dict) else "").strip()
                if not eid:
                    continue
                domain = eid.split(".", 1)[0] if "." in eid else "sensor"
                try:
                    r = await client.get(f"{ha_url}/api/states/{eid}")
                    if r.status_code == 200:
                        ent = _build_ha_entity_dict(eid, domain, custom_lbl, r.json())
                        if ent.get("domain") == "light" and ent.get("is_on") and ent.get("member_entity_ids"):
                            await _enrich_ha_light_group_gradient(client, ha_url, ent)
                        results.append(ent)
                    else:
                        results.append({
                            "entity_id": eid,
                            "domain": domain,
                            "label": custom_lbl or eid,
                            "value": f"HTTP {r.status_code}",
                            "raw_state": "err",
                            "is_on": False,
                            "unavailable": True,
                            "toggleable": False,
                        })
                except Exception:
                    results.append({
                        "entity_id": eid,
                        "domain": domain,
                        "label": custom_lbl or eid,
                        "value": "Offline",
                        "raw_state": "err",
                        "is_on": False,
                        "unavailable": True,
                        "toggleable": False,
                    })
        return {"entities": results, "error": None}
    except Exception as exc:
        return {"entities": [], "error": f"HA error: {exc}"}


async def toggle_home_assistant_entity(
    settings: Dict[str, Any],
    entity_id: str,
    global_ha: Optional[Any] = None,
) -> bool:
    ha_url, token = resolve_ha_credentials(settings, global_ha)
    if not token or not entity_id or "." not in entity_id:
        return False
    domain = entity_id.split(".", 1)[0]
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=8.0, headers=headers) as client:
            if domain in ("light", "switch", "input_boolean", "fan", "cover"):
                service = f"{domain}/toggle"
            elif domain in ("scene", "script"):
                service = f"{domain}/turn_on"
            elif domain in ("button", "input_button"):
                service = f"{domain}/press"
            elif domain == "media_player":
                service = "media_player/media_play_pause"
            elif domain == "lock":
                st = await client.get(f"{ha_url}/api/states/{entity_id}")
                is_locked = st.status_code == 200 and str(st.json().get("state", "")).lower() == "locked"
                service = "lock/unlock" if is_locked else "lock/lock"
            else:
                return False
            r = await client.post(f"{ha_url}/api/services/{service}", json={"entity_id": entity_id})
            return r.status_code < 400
    except Exception:
        return False


async def control_home_assistant_entity(
    settings: Dict[str, Any],
    entity_id: str,
    payload: Dict[str, Any],
    global_ha: Optional[Any] = None,
) -> tuple[bool, Optional[Dict[str, Any]]]:
    """Send a rich control command (toggle, brightness, color, fan speed, cover position) and wait briefly for HA to settle."""
    ha_url, token = resolve_ha_credentials(settings, global_ha)
    if not token or not entity_id or "." not in entity_id:
        return False, None
    domain = entity_id.split(".", 1)[0]
    action = str(payload.get("action") or "toggle").strip().lower()
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=8.0, headers=headers) as client:
            service: Optional[str] = None
            svc_body: Dict[str, Any] = {"entity_id": entity_id}
            expected_on: Optional[bool] = None
            expected_pct: Optional[int] = None

            if action == "toggle":
                # Read pre-command state so we can tell when async devices actually finish transitioning
                prev_is_on: Optional[bool] = None
                try:
                    pre = await client.get(f"{ha_url}/api/states/{entity_id}")
                    if pre.status_code == 200:
                        prev_val = str(pre.json().get("state", "")).lower()
                        prev_is_on = prev_val in HA_ACTIVE_STATES
                except Exception:
                    pass
                if domain in ("light", "switch", "input_boolean", "fan", "cover"):
                    service = f"{domain}/toggle"
                    if prev_is_on is not None:
                        expected_on = not prev_is_on
                elif domain in ("scene", "script"):
                    service = f"{domain}/turn_on"
                elif domain in ("button", "input_button"):
                    service = f"{domain}/press"
                elif domain == "media_player":
                    service = "media_player/media_play_pause"
                elif domain == "lock":
                    is_locked = prev_is_on is False
                    try:
                        st = await client.get(f"{ha_url}/api/states/{entity_id}")
                        is_locked = st.status_code == 200 and str(st.json().get("state", "")).lower() == "locked"
                    except Exception:
                        pass
                    service = "lock/unlock" if is_locked else "lock/lock"
            elif action == "set_brightness" and domain == "light":
                pct = max(0, min(100, int(round(float(payload.get("brightness_pct", 0))))))
                expected_on = pct > 0
                expected_pct = pct
                if pct <= 0:
                    service = "light/turn_off"
                else:
                    service = "light/turn_on"
                    svc_body["brightness_pct"] = pct
            elif action == "set_color" and domain == "light":
                service = "light/turn_on"
                expected_on = True
                rgb = payload.get("rgb_color")
                kelvin = payload.get("color_temp_kelvin")
                if isinstance(rgb, list) and len(rgb) == 3:
                    svc_body["rgb_color"] = [max(0, min(255, int(c))) for c in rgb]
                elif kelvin is not None:
                    svc_body["color_temp_kelvin"] = max(1500, min(9000, int(round(float(kelvin)))))
                if payload.get("brightness_pct") is not None:
                    pct = max(1, min(100, int(round(float(payload["brightness_pct"])))))
                    svc_body["brightness_pct"] = pct
                    expected_pct = pct
            elif action == "set_percentage" and domain == "fan":
                pct = max(0, min(100, int(round(float(payload.get("percentage", 0))))))
                expected_on = pct > 0
                expected_pct = pct
                if pct <= 0:
                    service = "fan/turn_off"
                else:
                    service = "fan/set_percentage"
                    svc_body["percentage"] = pct
            elif action == "set_position" and domain == "cover":
                pos = max(0, min(100, int(round(float(payload.get("position", 0))))))
                expected_pct = pos
                service = "cover/set_cover_position"
                svc_body["position"] = pos

            if not service:
                return False, None
            r = await client.post(f"{ha_url}/api/services/{service}", json=svc_body)
            if r.status_code >= 400:
                return False, None

            # Poll HA briefly until the device reports its settled state (never return stale pre-command state!)
            for delay in (0.18, 0.25, 0.30, 0.35, 0.40):
                await asyncio.sleep(delay)
                st_r = await client.get(f"{ha_url}/api/states/{entity_id}")
                if st_r.status_code != 200:
                    continue
                ent = _build_ha_entity_dict(entity_id, domain, "", st_r.json())
                if expected_on is not None and bool(ent.get("is_on")) != expected_on:
                    continue
                if expected_pct is not None and expected_pct > 0:
                    actual_pct = (
                        ent.get("brightness_pct")
                        if domain == "light"
                        else (ent.get("percentage") if domain == "fan" else ent.get("position"))
                    )
                    if actual_pct is None or actual_pct <= 0:
                        continue
                if ent.get("domain") == "light" and ent.get("is_on") and ent.get("member_entity_ids"):
                    await _enrich_ha_light_group_gradient(client, ha_url, ent)
                return True, ent

            # Hardware is still transitioning asynchronously; return None so the UI keeps its optimistic state
            # until the follow-up reconciliation poll catches the settled state.
            return True, None
    except Exception:
        return False, None


async def fetch_ha_states_batch(
    entity_ids: List[str],
    global_ha: Optional[Any] = None,
) -> Dict[str, Dict[str, Any]]:
    """Lightweight batch state poll for live in-place tablet updates without reloading the page."""
    ha_url, token = resolve_ha_credentials({}, global_ha)
    if not token or not entity_ids:
        return {}
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    out: Dict[str, Dict[str, Any]] = {}
    try:
        async with httpx.AsyncClient(timeout=6.0, headers=headers) as client:
            for eid in entity_ids[:24]:
                eid_s = str(eid or "").strip()
                if not eid_s or "." not in eid_s:
                    continue
                domain = eid_s.split(".", 1)[0]
                try:
                    r = await client.get(f"{ha_url}/api/states/{eid_s}")
                    if r.status_code == 200:
                        ent = _build_ha_entity_dict(eid_s, domain, "", r.json())
                        if ent.get("domain") == "light" and ent.get("is_on") and ent.get("member_entity_ids"):
                            await _enrich_ha_light_group_gradient(client, ha_url, ent)
                        out[eid_s] = ent
                except Exception:
                    pass
    except Exception:
        pass
    return out


async def list_home_assistant_entities(ha_url: str, token: str, query: str = "") -> Dict[str, Any]:
    url = (ha_url or os.environ.get("HOME_ASSISTANT_URL", "http://homeassistant.local:8123")).rstrip("/")
    tok = (token or "").strip()
    if not tok:
        return {"ok": False, "error": "No Home Assistant token configured.", "entities": []}
    headers = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}
    try:
        async with httpx.AsyncClient(timeout=10.0, headers=headers) as client:
            r = await client.get(f"{url}/api/states")
            if r.status_code == 401:
                return {"ok": False, "error": "Unauthorized (check Long-Lived Access Token).", "entities": []}
            if r.status_code >= 400:
                return {"ok": False, "error": f"Home Assistant returned HTTP {r.status_code}.", "entities": []}
            raw = r.json()
    except Exception as exc:
        return {"ok": False, "error": f"Connection failed: {exc}", "entities": []}

    q = (query or "").strip().lower()
    priority = {
        "light": 0, "switch": 1, "scene": 2, "script": 3, "camera": 4, "climate": 5,
        "fan": 6, "lock": 7, "cover": 8, "media_player": 9,
        "sensor": 10, "binary_sensor": 11, "input_boolean": 12, "person": 13,
    }
    items: List[Dict[str, Any]] = []
    for st in raw:
        eid = str(st.get("entity_id", "")).strip()
        if not eid or "." not in eid:
            continue
        domain = eid.split(".", 1)[0]
        attrs = st.get("attributes") or {}
        name = str(attrs.get("friendly_name") or eid)
        if q and q not in eid.lower() and q not in name.lower() and q not in domain.lower():
            continue
        val = str(st.get("state", "—"))
        disp = _format_ha_state(domain, val, attrs)
        items.append({
            "entity_id": eid,
            "name": name,
            "domain": domain,
            "state": disp,
            "controllable": domain in HA_TOGGLEABLE_DOMAINS,
            "_pri": priority.get(domain, 50),
        })
    items.sort(key=lambda x: (x["_pri"], x["name"].lower()))
    trimmed = [{k: v for k, v in it.items() if k != "_pri"} for it in items[:1000]]
    return {"ok": True, "total": len(raw), "matched": len(items), "entities": trimmed}


_WEBRTC_LOCK = asyncio.Lock()
# entity_id -> (captured_monotonic_ts, raw_jpeg_bytes, captured_wall_str)
_WEBRTC_FRAME_CACHE: Dict[str, tuple[float, bytes, str]] = {}
_WEBRTC_BG_TASKS: Dict[str, asyncio.Task] = {}
_LAST_WEBRTC_CALL_TS: float = 0.0
_NEST_COOLDOWN_UNTIL: float = 0.0
_NEST_MIN_GAP_SEC: float = 15.0  # Max 4 calls/min across all Nest cameras (Google SDM cap is 5/min)
_NEST_COOLDOWN_SEC: float = 65.0


def _cam_disk_cache_path(entity_id: str) -> Path:
    from ..config_store import get_output_dir
    safe = "".join(ch if (ch.isalnum() or ch in ("-", "_")) else "_" for ch in (entity_id or "cam"))
    return get_output_dir() / "thumbs" / f"cam_{safe}.jpg"


def _load_cam_disk_cache(entity_id: str) -> Optional[tuple[bytes, str]]:
    p = _cam_disk_cache_path(entity_id)
    if not p.exists():
        return None
    try:
        raw = p.read_bytes()
        if not raw:
            return None
        mtime = datetime.fromtimestamp(p.stat().st_mtime)
        return raw, mtime.strftime("%-I:%M %p")
    except Exception:
        return None


def _save_cam_disk_cache(entity_id: str, jpg_bytes: bytes) -> None:
    try:
        p = _cam_disk_cache_path(entity_id)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".jpg.tmp")
        tmp.write_bytes(jpg_bytes)
        os.chmod(tmp, 0o644)
        os.replace(tmp, p)
    except Exception:
        pass


def clear_webrtc_cache(entity_id: Optional[str] = None) -> None:
    """Mark cached WebRTC frame(s) stale while preserving last-good image for instant stale-while-revalidate."""
    if entity_id:
        entry = _WEBRTC_FRAME_CACHE.get(entity_id)
        if entry:
            _WEBRTC_FRAME_CACHE[entity_id] = (0.0, entry[1], entry[2])
        return
    for eid, entry in list(_WEBRTC_FRAME_CACHE.items()):
        _WEBRTC_FRAME_CACHE[eid] = (0.0, entry[1], entry[2])


class _WarmWebRtcChromium:
    """Persistent headless Chromium for fast WebRTC camera captures without cold-booting per camera."""

    CDP_PORT = 9231
    MAX_CAPTURES = 80

    def __init__(self) -> None:
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._profile_dir: Optional[str] = None
        self._ws_url: Optional[str] = None
        self._captures: int = 0

    async def shutdown(self) -> None:
        if self._proc is not None:
            try:
                self._proc.terminate()
                await asyncio.wait_for(self._proc.wait(), timeout=3.0)
            except Exception:
                try:
                    self._proc.kill()
                    await self._proc.wait()
                except Exception:
                    pass
            self._proc = None
        if self._profile_dir:
            shutil.rmtree(self._profile_dir, ignore_errors=True)
            self._profile_dir = None
        self._ws_url = None
        self._captures = 0

    async def _ensure_started(self) -> str:
        if (
            self._proc is not None
            and self._proc.returncode is None
            and self._ws_url
            and self._captures < self.MAX_CAPTURES
        ):
            return self._ws_url

        await self.shutdown()
        chromium = (
            os.environ.get("CLERE_CHROMIUM_BIN")
            or shutil.which("chromium")
            or shutil.which("chromium-browser")
            or shutil.which("google-chrome")
        )
        if not chromium:
            raise RuntimeError("Chromium not available for WebRTC capture")

        self._profile_dir = tempfile.mkdtemp(prefix="clere-webrtc-")
        self._proc = await asyncio.create_subprocess_exec(
            chromium,
            "--headless=new",
            "--no-sandbox",
            "--disable-gpu",
            "--disable-dev-shm-usage",
            "--disable-extensions",
            "--autoplay-policy=no-user-gesture-required",
            f"--user-data-dir={self._profile_dir}",
            f"--remote-debugging-port={self.CDP_PORT}",
            "--remote-debugging-address=127.0.0.1",
            "about:blank",
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )
        ws_cdp: Optional[str] = None
        async with httpx.AsyncClient(timeout=2.0) as client:
            for _ in range(30):
                if self._proc.returncode is not None:
                    raise RuntimeError(f"WebRTC Chromium exited early ({self._proc.returncode})")
                try:
                    r = await client.get(f"http://127.0.0.1:{self.CDP_PORT}/json/list")
                    t = next(
                        (x for x in r.json() if x.get("type") == "page" and x.get("webSocketDebuggerUrl")),
                        None,
                    )
                    if t:
                        ws_cdp = t["webSocketDebuggerUrl"]
                        break
                except Exception:
                    pass
                await asyncio.sleep(0.15)
        if not ws_cdp:
            await self.shutdown()
            raise RuntimeError("Timed out starting WebRTC Chromium")
        self._ws_url = ws_cdp
        self._captures = 0
        return ws_cdp

    async def capture(self, ws_ha: str, token: str, entity_id: str) -> bytes:
        import websockets

        ws_cdp = await self._ensure_started()
        try:
            async with websockets.connect(ws_cdp, max_size=20 * 1024 * 1024, ping_interval=None) as ws:
                mid = 0

                async def cdp(method: str, params: Optional[dict] = None) -> dict:
                    nonlocal mid
                    mid += 1
                    req_id = mid
                    await ws.send(json.dumps({"id": req_id, "method": method, "params": params or {}}))
                    while True:
                        msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=18.0))
                        if msg.get("id") == req_id:
                            if "error" in msg:
                                raise RuntimeError(f"CDP {method} error: {msg['error']}")
                            return msg.get("result", {})

                await cdp("Page.enable")
                tree = await cdp("Page.getFrameTree")
                fid = tree["frameTree"]["frame"]["id"]
                await cdp("Page.setDocumentContent", {"frameId": fid, "html": _WEBRTC_CAPTURE_HTML})
                expr = f"window.__run({json.dumps(ws_ha)}, {json.dumps(token)}, {json.dumps(entity_id)})"
                res = await cdp("Runtime.evaluate", {"expression": expr, "awaitPromise": True, "returnByValue": True})
                exc = res.get("exceptionDetails")
                if exc:
                    desc = ((exc.get("exception") or {}).get("description") or exc.get("text") or "WebRTC failed").splitlines()[0]
                    raise RuntimeError(desc)
                val = (res.get("result") or {}).get("value") or {}
                data_url = str(val.get("dataUrl") or "")
                if "," not in data_url:
                    raise RuntimeError("WebRTC returned empty frame")
                self._captures += 1
                return base64.b64decode(data_url.split(",", 1)[1])
        except RuntimeError:
            raise
        except Exception:
            # Recycle Chromium if CDP socket broke
            await self.shutdown()
            raise


_warm_webrtc = _WarmWebRtcChromium()


async def shutdown_warm_webrtc() -> None:
    for task in list(_WEBRTC_BG_TASKS.values()):
        if not task.done():
            task.cancel()
    _WEBRTC_BG_TASKS.clear()
    await _warm_webrtc.shutdown()

_WEBRTC_CAPTURE_HTML = """<!doctype html><html><body><video id="v" autoplay muted playsinline></video><script>
window.__run = async (wsUrl, token, entityId) => {
  return await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('WebRTC stream timed out')), 14000);
    const ws = new WebSocket(wsUrl);
    let pc = null;
    let sessionId = null;
    let msgId = 1;
    const pendingCands = [];
    const done = (err, val) => {
      clearTimeout(timer);
      try { if (pc) pc.close(); } catch {}
      try { ws.close(); } catch {}
      if (err) reject(err); else resolve(val);
    };
    const video = document.getElementById('v');
    const captureFrame = () => {
      if (!video.videoWidth || !video.videoHeight) return false;
      const c = document.createElement('canvas');
      c.width = video.videoWidth;
      c.height = video.videoHeight;
      c.getContext('2d').drawImage(video, 0, 0);
      done(null, { w: c.width, h: c.height, dataUrl: c.toDataURL('image/jpeg', 0.88) });
      return true;
    };
    video.addEventListener('loadeddata', () => { setTimeout(captureFrame, 200); });
    video.addEventListener('playing', () => { setTimeout(captureFrame, 200); });
    ws.onerror = () => done(new Error('HA WebSocket error'));
    ws.onmessage = async (ev) => {
      const m = JSON.parse(ev.data);
      if (m.type === 'auth_required') {
        ws.send(JSON.stringify({ type: 'auth', access_token: token }));
      } else if (m.type === 'auth_ok') {
        ws.send(JSON.stringify({ id: ++msgId, type: 'camera/webrtc/get_client_config', entity_id: entityId }));
      } else if (m.type === 'auth_invalid') {
        done(new Error('HA auth invalid'));
      } else if (m.type === 'result' && m.id === 2) {
        const iceServers = (m.result && m.result.configuration && m.result.configuration.iceServers) || [{ urls: 'stun:stun.l.google.com:19302' }];
        pc = new RTCPeerConnection({ iceServers });
        pc.addTransceiver('audio', { direction: 'recvonly' });
        pc.addTransceiver('video', { direction: 'recvonly' });
        pc.createDataChannel('dataSendChannel');
        pc.ontrack = (e) => {
          if (e.track.kind === 'video') {
            video.srcObject = e.streams[0] || new MediaStream([e.track]);
            video.play().catch(() => {});
          }
        };
        pc.onicecandidate = (e) => {
          if (!e.candidate) return;
          const cObj = e.candidate.toJSON();
          if (sessionId) {
            ws.send(JSON.stringify({ id: ++msgId, type: 'camera/webrtc/candidate', entity_id: entityId, session_id: sessionId, candidate: cObj }));
          } else {
            pendingCands.push(cObj);
          }
        };
        const offer = await pc.createOffer();
        await pc.setLocalDescription(offer);
        ws.send(JSON.stringify({ id: ++msgId, type: 'camera/webrtc/offer', entity_id: entityId, offer: offer.sdp }));
      } else if (m.type === 'event' && m.event) {
        const e = m.event;
        if (e.type === 'session') {
          sessionId = e.session_id;
          while (pendingCands.length) {
            ws.send(JSON.stringify({ id: ++msgId, type: 'camera/webrtc/candidate', entity_id: entityId, session_id: sessionId, candidate: pendingCands.shift() }));
          }
        } else if (e.type === 'answer') {
          await pc.setRemoteDescription({ type: 'answer', sdp: e.answer });
        } else if (e.type === 'candidate' && e.candidate) {
          try { await pc.addIceCandidate(e.candidate); } catch {}
        } else if (e.type === 'error') {
          done(new Error(e.message || e.code || 'WebRTC error'));
        }
      } else if (m.type === 'result' && m.success === false) {
        done(new Error((m.error && m.error.message) || 'HA WebRTC command failed'));
      }
    };
  });
};
</script></body></html>"""


async def _do_webrtc_capture_locked(
    ha_url: str,
    token: str,
    entity_id: str,
    tz_name: str,
    *,
    respect_gap: bool = True,
) -> tuple[bytes, str]:
    global _LAST_WEBRTC_CALL_TS, _NEST_COOLDOWN_UNTIL

    ws_ha = ha_url.replace("http://", "ws://").replace("https://", "wss://") + "/api/websocket"
    async with _WEBRTC_LOCK:
        now_m = time.monotonic()
        if now_m < _NEST_COOLDOWN_UNTIL:
            raise RuntimeError("Nest API cooling down after rate limit")

        if respect_gap and _LAST_WEBRTC_CALL_TS > 0.0:
            wait_s = _NEST_MIN_GAP_SEC - (now_m - _LAST_WEBRTC_CALL_TS)
            if wait_s > 0.0:
                await asyncio.sleep(wait_s)

        _LAST_WEBRTC_CALL_TS = time.monotonic()
        try:
            jpg_bytes = await _warm_webrtc.capture(ws_ha, token, entity_id)
        except Exception as exc:
            msg = str(exc)
            if "RESOURCE_EXHAUSTED" in msg or "Too many requests" in msg or "rate limit" in msg.lower():
                _NEST_COOLDOWN_UNTIL = time.monotonic() + _NEST_COOLDOWN_SEC
            raise

        tz = ZoneInfo(tz_name or "America/New_York")
        cap_str = datetime.now(tz).strftime("%-I:%M %p")
        _WEBRTC_FRAME_CACHE[entity_id] = (time.monotonic(), jpg_bytes, cap_str)
        _save_cam_disk_cache(entity_id, jpg_bytes)
        return jpg_bytes, cap_str


def _schedule_bg_webrtc_refresh(ha_url: str, token: str, entity_id: str, tz_name: str) -> None:
    existing = _WEBRTC_BG_TASKS.get(entity_id)
    if existing is not None and not existing.done():
        return

    async def _runner() -> None:
        try:
            await _do_webrtc_capture_locked(ha_url, token, entity_id, tz_name, respect_gap=True)
        except Exception:
            pass
        finally:
            _WEBRTC_BG_TASKS.pop(entity_id, None)

    _WEBRTC_BG_TASKS[entity_id] = asyncio.create_task(_runner())


async def _capture_ha_webrtc_frame(
    ha_url: str,
    token: str,
    entity_id: str,
    cache_ttl: float = 120.0,
    tz_name: str = "America/New_York",
    force_live: bool = False,
) -> tuple[bytes, str]:
    now_m = time.monotonic()
    cached = _WEBRTC_FRAME_CACHE.get(entity_id)
    if cached is None:
        disk = _load_cam_disk_cache(entity_id)
        if disk is not None:
            cached = (0.0, disk[0], disk[1])
            _WEBRTC_FRAME_CACHE[entity_id] = cached

    # 1. Fresh cache hit -> instant return
    if cached is not None and not force_live and (now_m - cached[0]) < cache_ttl:
        return cached[1], cached[2]

    # 2. Stale-while-revalidate -> return last good frame immediately and refresh in background (paced for Nest SDM!)
    if cached is not None and not force_live:
        if now_m >= _NEST_COOLDOWN_UNTIL:
            _schedule_bg_webrtc_refresh(ha_url, token, entity_id, tz_name)
        return cached[1], cached[2]

    # 3. Synchronous live capture (first-ever load or explicit single-camera Refresh button)
    try:
        return await _do_webrtc_capture_locked(
            ha_url,
            token,
            entity_id,
            tz_name,
            respect_gap=(not force_live),
        )
    except Exception:
        # Never show an error box if we have a last-good snapshot
        if cached is not None:
            return cached[1], cached[2]
        raise


async def fetch_ha_camera(
    settings: Dict[str, Any],
    global_ha: Optional[Any] = None,
    tz_name: str = "America/New_York",
    cell_w: int = 8,
    cell_h: int = 6,
    force_live: bool = False,
) -> Dict[str, Any]:
    ha_url, token = resolve_ha_credentials(settings, global_ha)
    entity_id = str(settings.get("entity_id", "") or "").strip()
    fit = str(settings.get("fit", "cover") or "cover").lower()
    if fit not in ("cover", "contain"):
        fit = "cover"
    dither = bool(settings.get("dither", True))
    contrast = max(0.5, min(2.0, float(settings.get("contrast", 1.15) or 1.15)))
    brightness = max(0.5, min(1.8, float(settings.get("brightness", 1.0) or 1.0)))
    show_ts = bool(settings.get("show_timestamp", True))

    if not token:
        return {"data_uri": "", "empty_hint": "Add your Home Assistant token in Kindle & Settings → Home Assistant."}
    if not entity_id:
        return {"data_uri": "", "empty_hint": "Select a Home Assistant camera in the Inspector."}

    headers = {"Authorization": f"Bearer {token}"}
    use_webrtc = bool(settings.get("force_webrtc", False))
    captured_at: Optional[str] = None
    try:
        async with httpx.AsyncClient(timeout=12.0, headers=headers) as client:
            if not use_webrtc:
                st_r = await client.get(f"{ha_url}/api/states/{entity_id}")
                if st_r.status_code == 200:
                    attrs = (st_r.json().get("attributes") or {})
                    if str(attrs.get("brand", "")).lower() == "google nest":
                        use_webrtc = True
            if use_webrtc:
                ttl = max(90.0, float(settings.get("refresh_seconds", 120) or 120))
                raw, captured_at = await _capture_ha_webrtc_frame(
                    ha_url,
                    token,
                    entity_id,
                    cache_ttl=ttl,
                    tz_name=tz_name,
                    force_live=force_live,
                )
            else:
                r = await client.get(f"{ha_url}/api/camera_proxy/{entity_id}")
                if r.status_code == 401:
                    return {"data_uri": "", "error": "HA Unauthorized (check token)"}
                if r.status_code == 404:
                    return {"data_uri": "", "error": f"Camera not found: {entity_id}"}
                if r.status_code >= 400:
                    return {"data_uri": "", "error": f"Camera HTTP {r.status_code}"}
                raw = r.content
    except Exception as exc:
        return {"data_uri": "", "error": f"Camera error: {exc}"}

    color = bool(settings.get("_color", False))
    try:
        if color:
            target_w = min(1280, max(480, int(cell_w * 110)))
            target_h = min(960, max(320, int(cell_h * 90)))
        else:
            target_w = min(758, max(240, int(cell_w * 72)))
            target_h = min(1024, max(160, int(cell_h * 72)))
        with Image.open(io.BytesIO(raw)) as im:
            im = ImageOps.exif_transpose(im).convert("RGB" if color else "L")
            im.thumbnail((target_w, target_h), Image.Resampling.LANCZOS)
            if abs(brightness - 1.0) > 0.02:
                im = ImageEnhance.Brightness(im).enhance(brightness)
            if abs(contrast - 1.0) > 0.02:
                im = ImageEnhance.Contrast(im).enhance(contrast)
            if not color and dither:
                im = im.convert("1", dither=Image.Dither.FLOYDSTEINBERG).convert("L")
            buf = io.BytesIO()
            if color:
                im.save(buf, format="JPEG", quality=88, optimize=True)
                mime = "image/jpeg"
            else:
                im.save(buf, format="PNG", compress_level=1, optimize=False)
                mime = "image/png"
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    except Exception as exc:
        return {"data_uri": "", "error": f"Snapshot decode error: {exc}"}

    if not captured_at:
        tz = ZoneInfo(tz_name or "America/New_York")
        captured_at = datetime.now(tz).strftime("%-I:%M %p")
    return {
        "data_uri": f"data:{mime};base64,{b64}",
        "captured_at": captured_at,
        "entity_id": entity_id,
        "fit": fit,
        "show_timestamp": show_ts,
        "error": None,
    }


_TABLET_TELEM_CACHE: Dict[str, tuple[float, Dict[str, Any]]] = {}


async def fetch_tablet_kiosk_telemetry(
    global_ha: Optional[Any],
    *,
    battery_entity: str = "sensor.lenovo_tab_p11_plus_battery",
    plugged_entity: str = "binary_sensor.lenovo_tab_p11_plus_plugged_in",
    temp_entity: str = "sensor.lenovo_tab_p11_plus_battery_temperature",
    brightness_entity: str = "number.lenovo_tab_p11_plus_screen_brightness",
    max_age: float = 15.0,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """Fetch live Lenovo Tab P11 Plus telemetry from Home Assistant for the tablet status bar."""
    import time as _time

    cache_key = f"{battery_entity}|{plugged_entity}"
    now = _time.monotonic()
    if not force_refresh and cache_key in _TABLET_TELEM_CACHE:
        ts, cached = _TABLET_TELEM_CACHE[cache_key]
        if (now - ts) < max_age:
            return cached

    ha_url, token = resolve_ha_credentials({}, global_ha)
    if not token:
        return {
            "reachable": False,
            "battery_percent": None,
            "charging": False,
            "wifi_signal_dbm": None,
            "fl_intensity": None,
        }

    headers = {"Authorization": f"Bearer {token}"}
    entities = [battery_entity, plugged_entity, temp_entity, brightness_entity]
    states: Dict[str, Any] = {}
    try:
        async with httpx.AsyncClient(timeout=5.0, headers=headers) as client:
            for eid in entities:
                try:
                    r = await client.get(f"{ha_url}/api/states/{eid}")
                    if r.status_code == 200:
                        states[eid] = r.json().get("state")
                except Exception:
                    pass
    except Exception:
        pass

    raw_batt = states.get(battery_entity)
    reachable = raw_batt not in (None, "", "unavailable", "unknown")
    batt_pct: Optional[int] = None
    if reachable:
        try:
            batt_pct = int(round(float(raw_batt)))
        except (TypeError, ValueError):
            batt_pct = None

    charging = str(states.get(plugged_entity, "")).lower() == "on"
    temp_f: Optional[int] = None
    try:
        if states.get(temp_entity) not in (None, "", "unavailable", "unknown"):
            temp_f = int(round(float(states[temp_entity])))
    except (TypeError, ValueError):
        temp_f = None

    fl_int: Optional[int] = None
    try:
        raw_br = states.get(brightness_entity)
        if raw_br not in (None, "", "unavailable", "unknown"):
            br_val = float(raw_br)
            if br_val > 0:
                fl_int = max(1, min(24, int(round((br_val / 255.0) * 24.0))))
            else:
                fl_int = 0
    except (TypeError, ValueError):
        fl_int = None

    res = {
        "reachable": reachable,
        "battery_percent": batt_pct,
        "charging": charging,
        "battery_temp_f": temp_f,
        "wifi_signal_dbm": -50 if reachable else None,
        "fl_intensity": fl_int,
    }
    _TABLET_TELEM_CACHE[cache_key] = (now, res)
    return res
