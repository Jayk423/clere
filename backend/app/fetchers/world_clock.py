from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List
from zoneinfo import ZoneInfo


DEFAULT_ZONES = [
    {"label": "NYC", "timezone": "America/New_York"},
    {"label": "SF", "timezone": "America/Los_Angeles"},
    {"label": "UTC", "timezone": "UTC"},
    {"label": "LON", "timezone": "Europe/London"},
]


def compute_world_clocks(
    settings: Dict[str, Any],
    local_tz_name: str = "America/New_York",
    now_override: datetime | None = None,
) -> Dict[str, Any]:
    local_tz = ZoneInfo(local_tz_name or "America/New_York")
    now_local = now_override or datetime.now(local_tz)
    use_24h = bool(settings.get("use_24h", False))
    zones = settings.get("zones") or DEFAULT_ZONES

    entries: List[Dict[str, Any]] = []
    for item in zones[:6]:
        if not isinstance(item, dict):
            continue
        tz_str = str(item.get("timezone", "")).strip()
        label = str(item.get("label", "")).strip() or tz_str.split("/")[-1].replace("_", " ")
        if not tz_str:
            continue
        try:
            tz = ZoneInfo(tz_str)
        except Exception:
            continue
        dt = now_local.astimezone(tz)
        day_diff = (dt.date() - now_local.date()).days
        diff_badge = f"+{day_diff}d" if day_diff > 0 else (f"{day_diff}d" if day_diff < 0 else "")
        is_day = 6 <= dt.hour < 19
        entries.append(
            {
                "label": label,
                "time": dt.strftime("%H:%M") if use_24h else dt.strftime("%-I:%M %p"),
                "day_diff": diff_badge,
                "is_day": is_day,
            }
        )

    return {"clocks": entries}
