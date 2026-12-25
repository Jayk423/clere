from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Dict

import httpx


def compute_moon_phase(now_utc: datetime | None = None) -> Dict[str, Any]:
    """Compute moon phase (0..1), illumination %, name, and crisp inline monochrome SVG."""
    dt = now_utc or datetime.now(timezone.utc)
    # Known new moon reference: 2000-01-06 18:14 UTC
    ref = datetime(2000, 1, 6, 18, 14, tzinfo=timezone.utc)
    synodic_month = 29.53058867
    days_since = (dt - ref).total_seconds() / 86400.0
    phase = (days_since % synodic_month) / synodic_month
    illum = round((1.0 - math.cos(2.0 * math.pi * phase)) * 50.0)

    if phase < 0.03 or phase >= 0.97:
        name = "New Moon"
    elif phase < 0.22:
        name = "Waxing Crescent"
    elif phase < 0.28:
        name = "First Quarter"
    elif phase < 0.47:
        name = "Waxing Gibbous"
    elif phase < 0.53:
        name = "Full Moon"
    elif phase < 0.72:
        name = "Waning Gibbous"
    elif phase < 0.78:
        name = "Last Quarter"
    else:
        name = "Waning Crescent"

    svg = _moon_svg(phase)
    return {"phase": phase, "illumination": illum, "name": name, "svg": svg}


def _moon_svg(phase: float) -> str:
    # Draw dark disk with lit white portion using two elliptical arcs
    r = 16
    cx, cy = 20, 20
    # Lit fraction width factor (-1..1)
    k = math.cos(2.0 * math.pi * phase)
    rx = abs(k) * r
    waxing = phase < 0.5

    if phase < 0.02 or phase > 0.98:
        lit = ""
    elif 0.48 < phase < 0.52:
        lit = f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="#ffffff"/>'
    else:
        # Right half lit when waxing, left half lit when waning
        outer_sweep = 1 if waxing else 0
        # Inner terminator curves left or right depending on gibbous vs crescent
        gibbous = 0.25 < phase < 0.75
        if waxing:
            inner_sweep = 1 if gibbous else 0
        else:
            inner_sweep = 0 if gibbous else 1
        lit = (
            f'<path d="M {cx} {cy - r} '
            f'A {r} {r} 0 0 {outer_sweep} {cx} {cy + r} '
            f'A {rx:.2f} {r} 0 0 {inner_sweep} {cx} {cy - r} Z" '
            f'fill="#ffffff"/>'
        )

    return (
        f'<svg viewBox="0 0 40 40" aria-hidden="true">'
        f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="#111111" stroke="#000000" stroke-width="2"/>'
        f"{lit}"
        f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="#000000" stroke-width="2"/>'
        f"</svg>"
    )


def aqi_label(us_aqi: int) -> str:
    if us_aqi <= 50:
        return "Good"
    if us_aqi <= 100:
        return "Moderate"
    if us_aqi <= 150:
        return "Sensitive"
    if us_aqi <= 200:
        return "Unhealthy"
    if us_aqi <= 300:
        return "Very Unhealthy"
    return "Hazardous"


async def fetch_sun_moon_aqi(
    settings: Dict[str, Any],
    tz_name: str = "America/New_York",
) -> Dict[str, Any]:
    lat = float(settings.get("latitude", 40.7128))
    lon = float(settings.get("longitude", -74.0060))
    location = settings.get("location_name") or f"{lat:.2f}, {lon:.2f}"
    moon = compute_moon_phase()

    sunrise_str = "--"
    sunset_str = "--"
    uv_max = None
    us_aqi = None
    aqi_cat = "--"
    err = None

    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            wx_resp = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "daily": "sunrise,sunset,uv_index_max",
                    "timezone": tz_name or "auto",
                    "forecast_days": 1,
                },
            )
            wx_resp.raise_for_status()
            daily = wx_resp.json().get("daily", {})
            if daily.get("sunrise"):
                sunrise_str = datetime.fromisoformat(daily["sunrise"][0]).strftime("%-I:%M %p")
            if daily.get("sunset"):
                sunset_str = datetime.fromisoformat(daily["sunset"][0]).strftime("%-I:%M %p")
            if daily.get("uv_index_max"):
                uv_max = round(float(daily["uv_index_max"][0]), 1)

            aq_resp = await client.get(
                "https://air-quality-api.open-meteo.com/v1/air-quality",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": "us_aqi",
                    "timezone": tz_name or "auto",
                },
            )
            aq_resp.raise_for_status()
            cur_aq = aq_resp.json().get("current", {})
            if cur_aq.get("us_aqi") is not None:
                us_aqi = int(round(float(cur_aq["us_aqi"])))
                aqi_cat = aqi_label(us_aqi)
    except Exception as exc:
        err = f"Partial data: {exc}"

    return {
        "location": location,
        "sunrise": sunrise_str,
        "sunset": sunset_str,
        "uv_max": uv_max,
        "us_aqi": us_aqi,
        "aqi_label": aqi_cat,
        "moon": moon,
        "error": err if us_aqi is None and sunrise_str == "--" else None,
    }


async def fetch_sky_detail(
    settings: Dict[str, Any],
    tz_name: str = "America/New_York",
) -> Dict[str, Any]:
    """Rich Sun/Daylight arc, Lunar cycle, and Air Quality/UV breakdown for the Tablet Kiosk modal."""
    from zoneinfo import ZoneInfo

    lat = float(settings.get("latitude", 40.7128))
    lon = float(settings.get("longitude", -74.0060))
    location = settings.get("location_name") or f"{lat:.2f}, {lon:.2f}"
    tz = ZoneInfo(tz_name or "America/New_York")
    now_local = datetime.now(tz)

    moon = compute_moon_phase()
    synodic = 29.53058867
    phase = float(moon["phase"])
    lunar_age_days = round(phase * synodic, 1)
    days_to_full = round(((0.5 - phase) % 1.0) * synodic, 1)
    days_to_new = round(((1.0 - phase) % 1.0) * synodic, 1)

    sunrise_str = "--"
    sunset_str = "--"
    solar_noon_str = "--"
    golden_hour_str = "--"
    daylight_str = "--"
    sun_progress = None  # 0..1 while up, <0 before sunrise, >1 after sunset
    is_daylight = False
    uv_max = None
    uv_now = None
    us_aqi = None
    aqi_cat = "--"
    pm25 = None
    pm10 = None
    ozone = None

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            wx_resp = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "daily": "sunrise,sunset,uv_index_max,daylight_duration",
                    "timezone": tz_name or "auto",
                    "forecast_days": 1,
                },
            )
            wx_resp.raise_for_status()
            daily = wx_resp.json().get("daily", {})
            if daily.get("sunrise") and daily.get("sunset"):
                sr_dt = datetime.fromisoformat(daily["sunrise"][0]).replace(tzinfo=tz)
                ss_dt = datetime.fromisoformat(daily["sunset"][0]).replace(tzinfo=tz)
                sunrise_str = sr_dt.strftime("%-I:%M %p")
                sunset_str = ss_dt.strftime("%-I:%M %p")
                total_sec = max(1.0, (ss_dt - sr_dt).total_seconds())
                noon_dt = sr_dt + (ss_dt - sr_dt) / 2
                solar_noon_str = noon_dt.strftime("%-I:%M %p")
                gh_dt = datetime.fromtimestamp(ss_dt.timestamp() - 45 * 60, tz=tz)
                golden_hour_str = f"{gh_dt.strftime('%-I:%M')} – {ss_dt.strftime('%-I:%M %p')}"
                hrs = int(total_sec // 3600)
                mins = int((total_sec % 3600) // 60)
                daylight_str = f"{hrs}h {mins:02d}m"
                elapsed = (now_local - sr_dt).total_seconds()
                sun_progress = round(elapsed / total_sec, 4)
                is_daylight = 0.0 <= sun_progress <= 1.0
            if daily.get("uv_index_max"):
                uv_max = round(float(daily["uv_index_max"][0]), 1)

            aq_resp = await client.get(
                "https://air-quality-api.open-meteo.com/v1/air-quality",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": "us_aqi,pm2_5,pm10,ozone,uv_index",
                    "timezone": tz_name or "auto",
                },
            )
            aq_resp.raise_for_status()
            cur_aq = aq_resp.json().get("current", {})
            if cur_aq.get("us_aqi") is not None:
                us_aqi = int(round(float(cur_aq["us_aqi"])))
                aqi_cat = aqi_label(us_aqi)
            if cur_aq.get("pm2_5") is not None:
                pm25 = round(float(cur_aq["pm2_5"]), 1)
            if cur_aq.get("pm10") is not None:
                pm10 = round(float(cur_aq["pm10"]), 1)
            if cur_aq.get("ozone") is not None:
                ozone = round(float(cur_aq["ozone"]), 1)
            if cur_aq.get("uv_index") is not None:
                uv_now = round(float(cur_aq["uv_index"]), 1)
    except Exception:
        pass

    return {
        "type": "sky_detail",
        "title": f"Sky & Air · {location}",
        "sun": {
            "sunrise": sunrise_str,
            "sunset": sunset_str,
            "solar_noon": solar_noon_str,
            "golden_hour": golden_hour_str,
            "daylight": daylight_str,
            "progress": sun_progress,
            "is_daylight": is_daylight,
        },
        "moon": {
            **moon,
            "age_days": lunar_age_days,
            "days_to_full": days_to_full,
            "days_to_new": days_to_new,
        },
        "air": {
            "us_aqi": us_aqi,
            "aqi_label": aqi_cat,
            "pm25": pm25,
            "pm10": pm10,
            "ozone": ozone,
            "uv_now": uv_now,
            "uv_max": uv_max,
        },
    }
