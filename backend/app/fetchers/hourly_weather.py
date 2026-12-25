from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List
from zoneinfo import ZoneInfo

import httpx


async def fetch_hourly_weather(
    settings: Dict[str, Any],
    tz_name: str = "America/New_York",
) -> Dict[str, Any]:
    lat = float(settings.get("latitude", 40.7128))
    lon = float(settings.get("longitude", -74.0060))
    units = settings.get("units", "imperial")
    hours = max(6, min(24, int(settings.get("hours", 12))))
    unit_sym = "°F" if units == "imperial" else "°C"
    temp_unit = "fahrenheit" if units == "imperial" else "celsius"
    location = settings.get("location_name") or f"{lat:.2f}, {lon:.2f}"

    try:
        url = "https://api.open-meteo.com/v1/forecast"
        params = {
            "latitude": lat,
            "longitude": lon,
            "hourly": "temperature_2m,precipitation_probability,weather_code,rain,snowfall",
            "temperature_unit": temp_unit,
            "timezone": tz_name or "auto",
            "forecast_days": 2,
        }
        async with httpx.AsyncClient(timeout=12.0) as client:
            resp = await client.get(url, params=params)
            resp.raise_for_status()
            data = resp.json()

        hourly = data.get("hourly", {})
        times: List[str] = hourly.get("time", [])
        temps: List[float] = hourly.get("temperature_2m", [])
        precips: List[int] = hourly.get("precipitation_probability", [])
        codes: List[int] = hourly.get("weather_code", [])
        rains: List[float] = hourly.get("rain", [])
        snows: List[float] = hourly.get("snowfall", [])

        tz = ZoneInfo(tz_name or "America/New_York")
        now_local = datetime.now(tz).replace(tzinfo=None, minute=0, second=0, microsecond=0)

        start_idx = 0
        for idx, t_str in enumerate(times):
            try:
                dt = datetime.fromisoformat(t_str)
                if dt >= now_local:
                    start_idx = idx
                    break
            except ValueError:
                continue

        points: List[Dict[str, Any]] = []
        for idx in range(start_idx, min(len(times), start_idx + hours)):
            dt = datetime.fromisoformat(times[idx])
            code = int(codes[idx] or 0) if idx < len(codes) else 0
            rain_mm = float(rains[idx] or 0.0) if idx < len(rains) else 0.0
            snow_cm = float(snows[idx] or 0.0) if idx < len(snows) else 0.0
            if code in (56, 57, 66, 67):
                p_kind = "ice"
            elif code in (71, 73, 75, 77, 85, 86) or snow_cm > 0:
                p_kind = "snow"
            elif code in (95, 96, 99):
                p_kind = "storm"
            elif code in (51, 53, 55, 61, 63, 65, 80, 81, 82) or rain_mm > 0:
                p_kind = "rain"
            else:
                p_kind = "precip"
            points.append(
                {
                    "label": dt.strftime("%-I%p").lower().replace("m", ""),
                    "temp": round(float(temps[idx])) if idx < len(temps) and temps[idx] is not None else 0,
                    "precip": int(precips[idx] or 0) if idx < len(precips) else 0,
                    "precip_kind": p_kind,
                }
            )

        return {
            "location": location,
            "unit_sym": unit_sym,
            "points": points,
            "error": None,
        }
    except Exception as exc:
        return {
            "location": location,
            "unit_sym": unit_sym,
            "points": [],
            "error": f"Hourly weather unavailable: {exc}",
        }
