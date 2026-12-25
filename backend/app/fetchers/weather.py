from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List
import httpx

WMO_CONDITIONS: Dict[int, tuple[str, str]] = {
    0: ("Clear", "sun"),
    1: ("Mostly Clear", "sun"),
    2: ("Partly Cloudy", "partly"),
    3: ("Overcast", "cloud"),
    45: ("Fog", "fog"),
    48: ("Rime Fog", "fog"),
    51: ("Light Drizzle", "rain"),
    53: ("Drizzle", "rain"),
    55: ("Heavy Drizzle", "rain"),
    61: ("Light Rain", "rain"),
    63: ("Rain", "rain"),
    65: ("Heavy Rain", "rain"),
    66: ("Freezing Rain", "rain"),
    67: ("Heavy Freezing Rain", "rain"),
    71: ("Light Snow", "snow"),
    73: ("Snow", "snow"),
    75: ("Heavy Snow", "snow"),
    77: ("Snow Grains", "snow"),
    80: ("Showers", "rain"),
    81: ("Rain Showers", "rain"),
    82: ("Heavy Showers", "rain"),
    85: ("Snow Showers", "snow"),
    86: ("Heavy Snow Showers", "snow"),
    95: ("Thunderstorm", "storm"),
    96: ("Thunderstorm + Hail", "storm"),
    99: ("Severe Storm", "storm"),
}

WEATHER_SVGS: Dict[str, str] = {
    "sun": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.93 4.93l1.41 1.41m11.32 11.32l1.41 1.41M2 12h2m16 0h2M4.93 19.07l1.41-1.41m11.32-11.32l1.41-1.41"/></svg>',
    "partly": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2v2m-7.07.93 1.41 1.41M20 12h2M17.66 6.34l1.41-1.41"/><path d="M9 12a4 4 0 0 1 6.7-2.9"/><path d="M7 19h10a4 4 0 0 0 .5-7.97A5 5 0 0 0 7.2 12.5 3.5 3.5 0 0 0 7 19Z"/></svg>',
    "cloud": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6.5 19h11a4.5 4.5 0 0 0 .9-8.9A6 6 0 0 0 6.7 8.4 4.5 4.5 0 0 0 6.5 19Z"/></svg>',
    "rain": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6.5 15h11a4 4 0 0 0 .8-7.9A5.5 5.5 0 0 0 7 6a4 4 0 0 0-.5 9Z"/><path d="M8 18v3m4-3v3m4-3v3"/></svg>',
    "snow": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6.5 14h11a4 4 0 0 0 .8-7.9A5.5 5.5 0 0 0 7 5a4 4 0 0 0-.5 9Z"/><circle cx="8" cy="18" r="1"/><circle cx="12" cy="20" r="1"/><circle cx="16" cy="18" r="1"/></svg>',
    "fog": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M4 10h16M3 14h18M5 18h14"/></svg>',
    "storm": '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6.5 14h11a4 4 0 0 0 .8-7.9A5.5 5.5 0 0 0 7 5a4 4 0 0 0-.5 9Z"/><path d="m13 14-3 5h3l-1 4"/></svg>',
}


def get_weather_svg(icon_key: str) -> str:
    return WEATHER_SVGS.get(icon_key, WEATHER_SVGS["cloud"])


async def geocode_city(query: str) -> List[Dict[str, Any]]:
    if not query.strip():
        return []
    url = "https://geocoding-api.open-meteo.com/v1/search"
    params = {"name": query.strip(), "count": 5, "language": "en", "format": "json"}
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()
    results = []
    for item in data.get("results", []):
        parts = [item.get("name", ""), item.get("admin1", ""), item.get("country_code", "")]
        label = ", ".join(p for p in parts if p)
        results.append(
            {
                "name": label,
                "latitude": item.get("latitude"),
                "longitude": item.get("longitude"),
                "timezone": item.get("timezone", ""),
            }
        )
    return results


async def reverse_geocode(lat: float, lon: float) -> str:
    """Resolve (lat, lon) to a concise city/region label without requiring an API key."""
    url = "https://api.bigdatacloud.net/data/reverse-geocode-client"
    params = {"latitude": lat, "longitude": lon, "localityLanguage": "en"}
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.get(url, params=params)
            resp.raise_for_status()
            data = resp.json()
        city = data.get("city") or data.get("locality") or ""
        region = data.get("principalSubdivision") or ""
        country = data.get("countryCode") or ""
        parts = [p for p in (city, region, country) if p]
        if parts:
            return ", ".join(parts)
    except Exception:
        pass
    return f"{lat:.2f}, {lon:.2f}"


async def fetch_weather(settings: Dict[str, Any], tz_name: str = "America/New_York") -> Dict[str, Any]:
    provider = settings.get("provider", "open-meteo")
    units = settings.get("units", "imperial")
    unit_sym = "°F" if units == "imperial" else "°C"
    wind_sym = "mph" if units == "imperial" else "km/h"
    lat = float(settings.get("latitude", 40.7128))
    lon = float(settings.get("longitude", -74.0060))
    location = settings.get("location_name") or f"{lat:.2f}, {lon:.2f}"
    forecast_days = max(1, min(7, int(settings.get("forecast_days", 3))))
    # Always fetch 7 days from Open-Meteo so wide banner weather cards can fill horizontal space cleanly
    fetch_days = max(forecast_days, 7)

    try:
        if provider == "openweathermap" and settings.get("owm_api_key"):
            return await _fetch_owm(
                lat=lat,
                lon=lon,
                api_key=settings["owm_api_key"],
                units=units,
                unit_sym=unit_sym,
                wind_sym=wind_sym,
                location=location,
                forecast_days=fetch_days,
            )
        return await _fetch_open_meteo(
            lat=lat,
            lon=lon,
            units=units,
            unit_sym=unit_sym,
            wind_sym=wind_sym,
            location=location,
            forecast_days=fetch_days,
            tz_name=tz_name,
        )
    except Exception as exc:
        return {
            "error": f"Weather unavailable: {exc}",
            "location": location,
            "unit_sym": unit_sym,
            "forecast": [],
        }


async def _fetch_open_meteo(
    *,
    lat: float,
    lon: float,
    units: str,
    unit_sym: str,
    wind_sym: str,
    location: str,
    forecast_days: int,
    tz_name: str,
) -> Dict[str, Any]:
    temp_unit = "fahrenheit" if units == "imperial" else "celsius"
    wind_unit = "mph" if units == "imperial" else "kmh"
    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "temperature_unit": temp_unit,
        "wind_speed_unit": wind_unit,
        "timezone": tz_name or "auto",
        "forecast_days": forecast_days + 1,
    }
    async with httpx.AsyncClient(timeout=12.0) as client:
        resp = await client.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()

    cur = data.get("current", {})
    code = int(cur.get("weather_code", 0))
    cond_text, icon_key = WMO_CONDITIONS.get(code, ("Cloudy", "cloud"))

    daily = data.get("daily", {})
    dates = daily.get("time", [])
    codes = daily.get("weather_code", [])
    highs = daily.get("temperature_2m_max", [])
    lows = daily.get("temperature_2m_min", [])
    precips = daily.get("precipitation_probability_max", [])

    forecast = []
    for idx in range(min(forecast_days, len(dates))):
        d_code = int(codes[idx]) if idx < len(codes) else 0
        _, d_icon = WMO_CONDITIONS.get(d_code, ("Cloudy", "cloud"))
        day_label = "Today" if idx == 0 else datetime.strptime(dates[idx], "%Y-%m-%d").strftime("%a")
        forecast.append(
            {
                "day": day_label,
                "icon": d_icon,
                "high": round(highs[idx]) if idx < len(highs) else 0,
                "low": round(lows[idx]) if idx < len(lows) else 0,
                "precip": int(precips[idx] or 0) if idx < len(precips) else 0,
            }
        )

    return {
        "location": location,
        "temp": round(cur.get("temperature_2m", 0)),
        "feels_like": round(cur.get("apparent_temperature", cur.get("temperature_2m", 0))),
        "humidity": int(cur.get("relative_humidity_2m", 0)),
        "wind": round(cur.get("wind_speed_10m", 0)),
        "condition": cond_text,
        "icon": icon_key,
        "unit_sym": unit_sym,
        "wind_sym": wind_sym,
        "forecast": forecast,
        "error": None,
    }


async def _fetch_owm(
    *,
    lat: float,
    lon: float,
    api_key: str,
    units: str,
    unit_sym: str,
    wind_sym: str,
    location: str,
    forecast_days: int,
) -> Dict[str, Any]:
    owm_units = "imperial" if units == "imperial" else "metric"
    url = "https://api.openweathermap.org/data/2.5/weather"
    params = {"lat": lat, "lon": lon, "appid": api_key, "units": owm_units}
    async with httpx.AsyncClient(timeout=12.0) as client:
        resp = await client.get(url, params=params)
        resp.raise_for_status()
        data = resp.json()

    weather_info = (data.get("weather") or [{}])[0]
    main_cat = (weather_info.get("main") or "").lower()
    icon_map = {
        "clear": "sun",
        "clouds": "cloud",
        "rain": "rain",
        "drizzle": "rain",
        "snow": "snow",
        "thunderstorm": "storm",
        "mist": "fog",
        "fog": "fog",
    }
    icon_key = icon_map.get(main_cat, "cloud")
    main = data.get("main", {})
    wind_val = data.get("wind", {}).get("speed", 0)
    if units != "imperial":
        wind_val = wind_val * 3.6
    return {
        "location": location,
        "temp": round(main.get("temp", 0)),
        "feels_like": round(main.get("feels_like", main.get("temp", 0))),
        "humidity": int(main.get("humidity", 0)),
        "wind": round(wind_val),
        "condition": (weather_info.get("description") or "Unknown").title(),
        "icon": icon_key,
        "unit_sym": unit_sym,
        "wind_sym": wind_sym,
        "forecast": [],
        "error": None,
    }
