from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Dict, List
from zoneinfo import ZoneInfo


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """Return nth (1-based) weekday (Mon=0..Sun=6) of given month/year."""
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + (n - 1) * 7)


def _last_weekday(year: int, month: int, weekday: int) -> date:
    """Return last weekday (Mon=0..Sun=6) of given month/year."""
    next_month = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
    last = next_month - timedelta(days=1)
    offset = (last.weekday() - weekday) % 7
    return last - timedelta(days=offset)


US_HOLIDAY_CATALOG: Dict[str, tuple[str, Any]] = {
    "new_years": ("New Year's Day", lambda y: date(y, 1, 1)),
    "mlk_day": ("MLK Jr. Day", lambda y: _nth_weekday(y, 1, 0, 3)),
    "presidents_day": ("Presidents' Day", lambda y: _nth_weekday(y, 2, 0, 3)),
    "memorial_day": ("Memorial Day", lambda y: _last_weekday(y, 5, 0)),
    "juneteenth": ("Juneteenth", lambda y: date(y, 6, 19)),
    "independence_day": ("Independence Day", lambda y: date(y, 7, 4)),
    "labor_day": ("Labor Day", lambda y: _nth_weekday(y, 9, 0, 1)),
    "indigenous_peoples": ("Columbus / Indigenous Peoples' Day", lambda y: _nth_weekday(y, 10, 0, 2)),
    "veterans_day": ("Veterans Day", lambda y: date(y, 11, 11)),
    "thanksgiving": ("Thanksgiving", lambda y: _nth_weekday(y, 11, 3, 4)),
    "christmas": ("Christmas Day", lambda y: date(y, 12, 25)),
}


def next_occurrence(holiday_key: str, today: date) -> tuple[str, date]:
    label, fn = US_HOLIDAY_CATALOG[holiday_key]
    target = fn(today.year)
    if target < today:
        target = fn(today.year + 1)
    return label, target


def next_us_holiday(today: date) -> tuple[str, date]:
    candidates = [next_occurrence(k, today) for k in US_HOLIDAY_CATALOG]
    candidates.sort(key=lambda pair: pair[1])
    return candidates[0]


def compute_countdowns(
    settings: Dict[str, Any],
    tz_name: str = "America/New_York",
    today_override: date | None = None,
) -> Dict[str, Any]:
    tz = ZoneInfo(tz_name or "America/New_York")
    today = today_override or datetime.now(tz).date()

    items: List[Dict[str, Any]] = []

    if settings.get("include_next_us_holiday", True):
        label, target = next_us_holiday(today)
        items.append(
            {
                "label": label,
                "date_str": target.strftime("%b %-d, %Y"),
                "days": (target - today).days,
                "kind": "holiday",
            }
        )

    for key in settings.get("us_holidays") or []:
        if key in US_HOLIDAY_CATALOG:
            label, target = next_occurrence(key, today)
            if not any(i["label"] == label and i["days"] == (target - today).days for i in items):
                items.append(
                    {
                        "label": label,
                        "date_str": target.strftime("%b %-d, %Y"),
                        "days": (target - today).days,
                        "kind": "holiday",
                    }
                )

    for custom in settings.get("custom_dates") or []:
        if not isinstance(custom, dict):
            continue
        label = str(custom.get("label", "")).strip()
        raw_date = str(custom.get("date", "")).strip()
        if not label or not raw_date:
            continue
        try:
            target = date.fromisoformat(raw_date)
        except ValueError:
            continue
        items.append(
            {
                "label": label,
                "date_str": target.strftime("%b %-d, %Y"),
                "days": (target - today).days,
                "kind": "custom",
            }
        )

    # Sort upcoming first, then past
    upcoming = sorted([i for i in items if i["days"] >= 0], key=lambda x: x["days"])
    past = sorted([i for i in items if i["days"] < 0], key=lambda x: x["days"], reverse=True)
    max_items = max(1, min(8, int(settings.get("max_items", 4))))
    return {
        "items": (upcoming + past)[:max_items],
        "empty_hint": "Add custom dates or enable US Holiday presets in the Designer UI.",
    }
