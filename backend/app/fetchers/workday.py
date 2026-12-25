from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Dict, List
from zoneinfo import ZoneInfo


def _add_months(y: int, m: int, delta: int) -> date:
    total = (y * 12 + (m - 1)) + delta
    ny = total // 12
    nm = (total % 12) + 1
    return date(ny, nm, 1)


def compute_fiscal_quarter(today: date, fy_start_month: int = 1) -> Dict[str, Any]:
    """Compute fiscal quarter (Q1..Q4), fiscal year label, % complete, and days remaining."""
    start_m = max(1, min(12, int(fy_start_month)))
    # Determine fiscal year start date containing `today`
    if today.month >= start_m:
        fy_start = date(today.year, start_m, 1)
        fy_label_year = today.year if start_m == 1 else today.year + 1
    else:
        fy_start = date(today.year - 1, start_m, 1)
        fy_label_year = today.year

    months_elapsed = (today.year - fy_start.year) * 12 + (today.month - fy_start.month)
    q_idx = min(3, max(0, months_elapsed // 3))  # 0..3
    q_start = _add_months(fy_start.year, fy_start.month, q_idx * 3)
    q_end_excl = _add_months(fy_start.year, fy_start.month, (q_idx + 1) * 3)
    q_end = q_end_excl - timedelta(days=1)

    total_days = max(1, (q_end_excl - q_start).days)
    elapsed_days = max(0, min(total_days, (today - q_start).days + 1))
    days_left = max(0, (q_end - today).days)
    pct = round(elapsed_days / total_days * 100.0)

    return {
        "label": f"FY{str(fy_label_year)[-2:]} Q{q_idx + 1}",
        "quarter_num": q_idx + 1,
        "start": q_start.isoformat(),
        "end": q_end.isoformat(),
        "pct": pct,
        "days_left": days_left,
    }


def compute_workday_progress(
    settings: Dict[str, Any],
    tz_name: str = "America/New_York",
    now_override: datetime | None = None,
) -> Dict[str, Any]:
    tz = ZoneInfo(tz_name or "America/New_York")
    now = now_override or datetime.now(tz)
    today = now.date()

    start_hour = max(0, min(23, int(settings.get("start_hour", 9))))
    end_hour = max(start_hour + 1, min(24, int(settings.get("end_hour", 17))))
    workdays: List[int] = settings.get("workdays") or [0, 1, 2, 3, 4]  # Mon=0..Sun=6
    fy_start_month = max(1, min(12, int(settings.get("fiscal_year_start_month", 1))))

    is_workday = now.weekday() in workdays
    cur_min = now.hour * 60 + now.minute
    start_min = start_hour * 60
    end_min = end_hour * 60
    span_min = max(1, end_min - start_min)

    if not is_workday:
        day_pct = 0
        day_status = "Weekend / Off"
    elif cur_min < start_min:
        day_pct = 0
        rem = start_min - cur_min
        day_status = f"Starts in {rem // 60}h {rem % 60}m"
    elif cur_min >= end_min:
        day_pct = 100
        day_status = "Workday Complete"
    else:
        day_pct = round((cur_min - start_min) / span_min * 100.0)
        rem = end_min - cur_min
        day_status = f"{rem // 60}h {rem % 60}m left"

    # Week progress across configured workdays
    sorted_wd = sorted(set(d for d in workdays if 0 <= d <= 6)) or [0, 1, 2, 3, 4]
    completed_days = sum(1 for d in sorted_wd if d < now.weekday())
    if now.weekday() in sorted_wd:
        week_frac = (completed_days + day_pct / 100.0) / len(sorted_wd)
    else:
        week_frac = completed_days / len(sorted_wd)
    week_pct = round(max(0.0, min(100.0, week_frac * 100.0)))

    quarter = compute_fiscal_quarter(today, fy_start_month=fy_start_month)

    return {
        "day_pct": day_pct,
        "day_status": day_status,
        "day_range": f"{start_hour}:00–{end_hour}:00",
        "week_pct": week_pct,
        "quarter": quarter,
        "show_week": bool(settings.get("show_week", True)),
        "show_quarter": bool(settings.get("show_quarter", True)),
    }
