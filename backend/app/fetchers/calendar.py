from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any, Dict, List
from zoneinfo import ZoneInfo

import httpx
import icalendar
import recurring_ical_events


async def fetch_calendar(settings: Dict[str, Any], tz_name: str = "America/New_York") -> Dict[str, Any]:
    urls = [u.strip() for u in (settings.get("ical_urls") or []) if isinstance(u, str) and u.strip()]
    days_ahead = max(1, min(30, int(settings.get("days_ahead", 7))))
    max_events = max(1, min(30, int(settings.get("max_events", 9))))

    if not urls:
        return {
            "events": [],
            "empty_hint": "Add an iCal (.ics) URL in the Designer UI to show your schedule.",
            "error": None,
        }

    tz = ZoneInfo(tz_name or "America/New_York")
    now = datetime.now(tz)
    start_dt = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end_dt = start_dt + timedelta(days=days_ahead)

    collected: List[Dict[str, Any]] = []
    errors: List[str] = []

    async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
        for url in urls:
            try:
                resp = await client.get(url, headers={"User-Agent": "KindleDashboard/1.0"})
                resp.raise_for_status()
                cal = icalendar.Calendar.from_ical(resp.content)
                events = recurring_ical_events.of(cal).between(start_dt, end_dt)
                for ev in events:
                    summary = str(ev.get("SUMMARY", "Untitled Event")).strip()
                    raw_start = ev.get("DTSTART").dt if ev.get("DTSTART") else None
                    if raw_start is None:
                        continue
                    is_all_day = isinstance(raw_start, date) and not isinstance(raw_start, datetime)
                    if is_all_day:
                        sort_dt = datetime.combine(raw_start, time.min, tzinfo=tz)
                        time_label = "All day"
                    else:
                        if raw_start.tzinfo is None:
                            sort_dt = raw_start.replace(tzinfo=tz)
                        else:
                            sort_dt = raw_start.astimezone(tz)
                        if sort_dt < now - timedelta(hours=1):
                            continue
                        time_label = sort_dt.strftime("%-I:%M %p")

                    day_diff = (sort_dt.date() - now.date()).days
                    if day_diff == 0:
                        day_label = "Today"
                    elif day_diff == 1:
                        day_label = "Tomorrow"
                    else:
                        day_label = sort_dt.strftime("%a %b %-d")

                    end_label = ""
                    raw_end = ev.get("DTEND").dt if ev.get("DTEND") else None
                    if not is_all_day and isinstance(raw_end, datetime):
                        end_dt = raw_end.replace(tzinfo=tz) if raw_end.tzinfo is None else raw_end.astimezone(tz)
                        end_label = end_dt.strftime("%-I:%M %p")

                    location_str = str(ev.get("LOCATION", "") or "").strip()
                    desc_raw = str(ev.get("DESCRIPTION", "") or "").strip()
                    desc_clean = " ".join(desc_raw.split())[:600]

                    collected.append(
                        {
                            "sort_key": sort_dt.isoformat(),
                            "day": day_label,
                            "time": time_label,
                            "end_time": end_label,
                            "summary": summary,
                            "location": location_str,
                            "description": desc_clean,
                            "all_day": is_all_day,
                        }
                    )
            except Exception as exc:
                errors.append(str(exc))

    collected.sort(key=lambda item: item["sort_key"])
    return {
        "events": collected[:max_events],
        "empty_hint": "No upcoming events in the next few days." if not errors else None,
        "error": "; ".join(errors) if errors and not collected else None,
    }
