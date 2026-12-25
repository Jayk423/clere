from __future__ import annotations

import html
import math
from datetime import datetime
from typing import Any, Dict, List, Optional


def _esc(val: Any) -> str:
    return html.escape(str(val or ""), quote=True)


def render_clock_face(
    now: datetime,
    settings: Dict[str, Any],
    page_name: str,
    ai_data: Optional[Dict[str, Any]] = None,
    card_w: int = 420,
    card_h: int = 160,
    user_scale: float = 1.0,
) -> str:
    style = str(settings.get("style", "header")).lower()
    use_24h = bool(settings.get("use_24h", False))
    show_ampm = bool(settings.get("show_ampm", True))
    show_updated = bool(settings.get("show_updated", False))
    show_date = bool(settings.get("show_date", True))
    dial_theme = str(settings.get("dial_theme", "bauhaus")).lower()
    tz_label = str(settings.get("tz_label", "")).strip() if settings.get("override_timezone") else ""
    if settings.get("override_timezone") and not tz_label and settings.get("timezone"):
        tz_label = str(settings["timezone"]).split("/")[-1].replace("_", " ")

    if style == "ai_literary":
        html_out = _render_literary_clock(now, ai_data or {}, show_date, card_w=card_w, card_h=card_h, user_scale=user_scale)
    elif style == "analog":
        html_out = _render_analog(now, dial_theme, show_date)
    elif style == "swiss":
        html_out = _render_swiss_railway(now, show_date)
    elif style == "braun":
        html_out = _render_braun(now, show_date)
    elif style == "lcd":
        html_out = _render_lcd(now, use_24h, show_date, show_ampm)
    elif style == "dotmatrix":
        html_out = _render_dotmatrix(now, use_24h, show_date, show_ampm)
    elif style == "orbit":
        html_out = _render_orbit(now, use_24h, show_date, show_ampm)
    elif style == "newspaper":
        html_out = _render_newspaper(now, use_24h, show_date, show_ampm)
    elif style == "word":
        html_out = _render_word_clock(now, show_date)
    elif style == "flip":
        html_out = _render_flip_clock(now, use_24h, show_date, show_ampm)
    elif style == "editorial":
        html_out = _render_editorial(now, use_24h, show_date, show_ampm)
    elif style == "vertical":
        html_out = _render_vertical(now, use_24h, show_date, show_ampm)
    else:
        # Default: classic top header bar
        time_str = now.strftime("%H:%M") if use_24h else (now.strftime("%-I:%M %p") if show_ampm else now.strftime("%-I:%M"))
        date_str = now.strftime("%A, %B %-d, %Y")
        meta_parts = []
        if tz_label:
            meta_parts.append(tz_label)
        if show_updated:
            meta_parts.append(f"Updated {time_str}")
        meta = " · ".join(_esc(p) for p in meta_parts)
        date_html = f'<div class="clock-date">{_esc(date_str)}</div>' if show_date else ""
        meta_html = f'<div class="clock-meta">{meta}</div>' if meta else ""
        left_html = (
            f'  <div class="clock-left">'
            f'    {date_html}'
            f'    {meta_html}'
            f'  </div>'
        ) if (show_date or meta) else ""
        return (
            f'<div class="w-clock">'
            f'{left_html}'
            f'  <div class="clock-time">{_esc(time_str)}</div>'
            f'</div>'
        )

    if tz_label:
        badge = f'<div class="clock-tz-lbl">{_esc(tz_label)}</div>'
        return html_out.replace("</div>", f"{badge}</div>", 1) if html_out.endswith("</div>") else html_out + badge
    return html_out


def _render_literary_clock(
    now: datetime,
    ai_data: Dict[str, Any],
    show_date: bool = True,
    *,
    card_w: int = 420,
    card_h: int = 160,
    user_scale: float = 1.0,
) -> str:
    import re as _re

    if ai_data.get("unconfigured"):
        return (
            '<div class="clock-face clock-literary">'
            '  <div class="empty-msg">AI Literary Clock requires a Gemini API key in Kindle &amp; Settings → AI.</div>'
            '</div>'
        )
    passage_raw = str(ai_data.get("passage") or f"It was **{now.strftime('%-I:%M %p')}**, and all was quiet.").strip()
    plain = passage_raw.replace("**", "")
    attr = str(ai_data.get("attribution") or "").strip()
    show_sub_date = bool(show_date and card_h >= 125)
    avail_w = max(120.0, float(card_w) - 34.0)
    meta_h = (18.0 if attr else 0.0) + (18.0 if show_sub_date else 0.0)
    avail_h = max(32.0, float(card_h) - 24.0 - meta_h)

    lo, hi = 11.0, 42.0
    best = 12.0
    words = plain.split() or [""]
    for _ in range(12):
        mid = (lo + hi) / 2.0
        cpl = max(10, int(avail_w / (0.52 * mid)))
        lines = 1
        cur = 0
        for wd in words:
            wl = len(wd)
            if cur == 0:
                cur = wl
            elif cur + 1 + wl <= cpl:
                cur += 1 + wl
            else:
                lines += 1
                cur = wl
        if (lines * mid * 1.28) <= (avail_h * 0.92):
            best = mid
            lo = mid
        else:
            hi = mid

    q_px = max(11.0, min(46.0, best * user_scale))
    a_px = max(10.0, min(16.0, q_px * 0.62))
    escaped = _esc(passage_raw)
    formatted = _re.sub(r"\*\*(.+?)\*\*", r"<strong class=\"lit-time\">\1</strong>", escaped)
    date_html = f'<div class="clock-subdate" style="font-size:{a_px:.1f}px;">{_esc(now.strftime("%A, %B %-d"))}</div>' if show_sub_date else ""
    attr_html = f'<div class="lit-attr" style="font-size:{a_px:.1f}px;">— {_esc(attr)}</div>' if attr else ""
    return (
        '<div class="clock-face clock-literary">'
        f'  <div class="lit-quote" style="font-size:{q_px:.1f}px;">{formatted}</div>'
        f'  {attr_html}'
        f'  {date_html}'
        '</div>'
    )


def _render_analog(now: datetime, dial_theme: str = "bauhaus", show_date: bool = True) -> str:
    hour_angle = ((now.hour % 12) + now.minute / 60.0) * 30.0
    min_angle = now.minute * 6.0

    ticks = []
    roman = ["XII", "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI"]
    for i in range(60):
        ang = math.radians(i * 6 - 90)
        is_hour = i % 5 == 0
        r_outer = 90
        r_inner = 78 if is_hour else 85
        x1 = 100 + r_inner * math.cos(ang)
        y1 = 100 + r_inner * math.sin(ang)
        x2 = 100 + r_outer * math.cos(ang)
        y2 = 100 + r_outer * math.sin(ang)
        sw = 3.2 if (i % 15 == 0) else (2.0 if is_hour else 0.9)
        ticks.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="#000" stroke-width="{sw}"/>')

        if is_hour and dial_theme == "roman":
            idx = i // 5
            rx = 100 + 64 * math.cos(ang)
            ry = 100 + 64 * math.sin(ang) + 4.5
            ticks.append(
                f'<text x="{rx:.1f}" y="{ry:.1f}" text-anchor="middle" font-size="11" '
                f'font-weight="700" font-family="Georgia, serif">{roman[idx]}</text>'
            )
        elif is_hour and dial_theme == "bauhaus" and i % 15 == 0:
            num = 12 if i == 0 else i // 5
            rx = 100 + 64 * math.cos(ang)
            ry = 100 + 64 * math.sin(ang) + 5
            ticks.append(
                f'<text x="{rx:.1f}" y="{ry:.1f}" text-anchor="middle" font-size="14" '
                f'font-weight="800">{num}</text>'
            )

    date_str = now.strftime("%a, %b %-d")
    svg = (
        f'<svg class="analog-svg" viewBox="0 0 200 200" aria-label="Analog Clock">'
        f'  <circle cx="100" cy="100" r="95" fill="#fff" stroke="#000" stroke-width="3"/>'
        f'  {"".join(ticks)}'
        f'  <line class="hand-hour" x1="100" y1="100" x2="100" y2="48" stroke="#000" stroke-width="5.5" stroke-linecap="round" transform="rotate({hour_angle:.1f} 100 100)"/>'
        f'  <line class="hand-min" x1="100" y1="100" x2="100" y2="28" stroke="#000" stroke-width="3.2" stroke-linecap="round" transform="rotate({min_angle:.1f} 100 100)"/>'
        f'  <circle cx="100" cy="100" r="5" fill="#000"/>'
        f'  <circle cx="100" cy="100" r="2" fill="#fff"/>'
        f'</svg>'
    )
    subdate = f'  <div class="clock-subdate">{_esc(date_str)}</div>' if show_date else ""
    return (
        f'<div class="clock-face clock-analog">'
        f'  {svg}'
        f'{subdate}'
        f'</div>'
    )


def _render_word_clock(now: datetime, show_date: bool = True) -> str:
    # Round to nearest 5 minutes for crisp classic word clock
    total_min = now.hour * 60 + now.minute
    rounded = int(round(total_min / 5.0) * 5) % (24 * 60)
    h24 = rounded // 60
    m = rounded % 60
    display_h = (h24 + (1 if m > 30 else 0)) % 12
    if display_h == 0:
        display_h = 12

    active: Set[str] = {"IT", "IS"}
    if m == 0:
        active.add("OCLOCK")
    elif m == 5:
        active.update({"M_FIVE", "PAST"})
    elif m == 10:
        active.update({"M_TEN", "PAST"})
    elif m == 15:
        active.update({"A", "QUARTER", "PAST"})
    elif m == 20:
        active.update({"TWENTY", "PAST"})
    elif m == 25:
        active.update({"TWENTY", "M_FIVE", "PAST"})
    elif m == 30:
        active.update({"HALF", "PAST"})
    elif m == 35:
        active.update({"TWENTY", "M_FIVE", "TO"})
    elif m == 40:
        active.update({"TWENTY", "TO"})
    elif m == 45:
        active.update({"A", "QUARTER", "TO"})
    elif m == 50:
        active.update({"M_TEN", "TO"})
    elif m == 55:
        active.update({"M_FIVE", "TO"})

    hour_tokens = {
        1: "H_ONE", 2: "H_TWO", 3: "H_THREE", 4: "H_FOUR",
        5: "H_FIVE", 6: "H_SIX", 7: "H_SEVEN", 8: "H_EIGHT",
        9: "H_NINE", 10: "H_TEN", 11: "H_ELEVEN", 12: "H_TWELVE",
    }
    active.add(hour_tokens[display_h])

    rows = [
        [("IT", "IT"), ("IS", "IS"), ("A", "A"), ("HALF", "HALF"), ("M_TEN", "TEN")],
        [("QUARTER", "QUARTER"), ("TWENTY", "TWENTY")],
        [("M_FIVE", "FIVE"), ("PAST", "PAST"), ("TO", "TO"), ("H_ONE", "ONE")],
        [("H_TWO", "TWO"), ("H_THREE", "THREE"), ("H_FOUR", "FOUR")],
        [("H_FIVE", "FIVE"), ("H_SIX", "SIX"), ("H_SEVEN", "SEVEN")],
        [("H_EIGHT", "EIGHT"), ("H_NINE", "NINE"), ("H_TEN", "TEN")],
        [("H_ELEVEN", "ELEVEN"), ("H_TWELVE", "TWELVE"), ("OCLOCK", "O'CLOCK")],
    ]
    lines_html = []
    for row in rows:
        words = "".join(
            f'<span class="wc-word{" wc-on" if key in active else ""}">{text}</span>'
            for key, text in row
        )
        lines_html.append(f'<div class="wc-row">{words}</div>')

    subdate = f'  <div class="clock-subdate">{_esc(now.strftime("%A, %B %-d"))}</div>' if show_date else ""
    return (
        f'<div class="clock-face clock-word">'
        f'  <div class="wc-grid">{"".join(lines_html)}</div>'
        f'{subdate}'
        f'</div>'
    )


def _render_flip_clock(now: datetime, use_24h: bool, show_date: bool = True, show_ampm: bool = True) -> str:
    hh = now.strftime("%H") if use_24h else now.strftime("%I")
    mm = now.strftime("%M")
    ampm = "" if (use_24h or not show_ampm) else now.strftime("%p")
    ampm_html = f'<span class="flip-ampm">{ampm}</span>' if ampm else ""
    subdate = f'  <div class="clock-subdate">{_esc(now.strftime("%A, %B %-d, %Y"))}</div>' if show_date else ""
    return (
        f'<div class="clock-face clock-flip">'
        f'  <div class="flip-pair">'
        f'    <div class="flip-tile">{hh}{ampm_html}</div>'
        f'    <div class="flip-colon">:</div>'
        f'    <div class="flip-tile">{mm}</div>'
        f'  </div>'
        f'{subdate}'
        f'</div>'
    )


def _render_editorial(now: datetime, use_24h: bool, show_date: bool = True, show_ampm: bool = True) -> str:
    t_str = now.strftime("%H:%M") if use_24h else now.strftime("%-I:%M")
    ampm = "" if (use_24h or not show_ampm) else f'<span class="ed-ampm">{now.strftime("%p")}</span>'
    day_html = f'  <div class="ed-day">{_esc(now.strftime("%A").upper())}</div>' if show_date else ""
    date_html = f'  <div class="ed-date">{_esc(now.strftime("%B %-d, %Y"))}</div>' if show_date else ""
    return (
        f'<div class="clock-face clock-editorial">'
        f'{day_html}'
        f'  <div class="ed-time">{t_str}{ampm}</div>'
        f'{date_html}'
        f'</div>'
    )


def _render_vertical(now: datetime, use_24h: bool, show_date: bool = True, show_ampm: bool = True) -> str:
    hh = now.strftime("%H") if use_24h else now.strftime("%I")
    mm = now.strftime("%M")
    ampm = "" if (use_24h or not show_ampm) else now.strftime("%p")
    if show_date:
        sub_txt = _esc(now.strftime("%a %b %-d")) + (f" · {ampm}" if ampm else "")
    else:
        sub_txt = ampm
    sub_html = f'  <div class="clock-subdate">{sub_txt}</div>' if sub_txt else ""
    return (
        f'<div class="clock-face clock-vertical">'
        f'  <div class="vert-hh">{hh}</div>'
        f'  <div class="vert-mm">{mm}</div>'
        f'{sub_html}'
        f'</div>'
    )


def _render_swiss_railway(now: datetime, show_date: bool = True) -> str:
    """Iconic SBB / Mondaine Swiss Railway station dial."""
    hour_angle = ((now.hour % 12) + now.minute / 60.0) * 30.0
    min_angle = now.minute * 6.0
    sec_angle = now.second * 6.0
    bars = []
    for i in range(60):
        ang = i * 6
        if i % 5 == 0:
            bars.append(
                f'<rect x="96.8" y="10" width="6.4" height="22" fill="currentColor" transform="rotate({ang} 100 100)"/>'
            )
        else:
            bars.append(
                f'<rect x="99.0" y="10" width="2.0" height="8" fill="currentColor" transform="rotate({ang} 100 100)"/>'
            )
    svg = (
        f'<svg class="analog-svg clock-vec-svg" viewBox="0 0 200 200" aria-label="Swiss Railway Clock">'
        f'  <circle cx="100" cy="100" r="95" fill="none" stroke="currentColor" stroke-width="3.5"/>'
        f'  {"".join(bars)}'
        f'  <polygon class="hand-hour" points="95,118 96.5,42 103.5,42 105,118" fill="currentColor" transform="rotate({hour_angle:.1f} 100 100)"/>'
        f'  <polygon class="hand-min" points="96.5,120 97.8,20 102.2,20 103.5,120" fill="currentColor" transform="rotate({min_angle:.1f} 100 100)"/>'
        f'  <g class="hand-sec hand-sec-swiss" transform="rotate({sec_angle:.1f} 100 100)">'
        f'    <line x1="100" y1="126" x2="100" y2="36" stroke="currentColor" stroke-width="2.2"/>'
        f'    <circle cx="100" cy="36" r="6.5" fill="currentColor"/>'
        f'  </g>'
        f'  <circle cx="100" cy="100" r="4.5" fill="currentColor"/>'
        f'</svg>'
    )
    subdate = f'  <div class="clock-subdate">{_esc(now.strftime("%a, %b %-d"))}</div>' if show_date else ""
    return f'<div class="clock-face clock-swiss">{svg}{subdate}</div>'


def _render_braun(now: datetime, show_date: bool = True) -> str:
    """Dieter Rams / Braun minimalist industrial dial."""
    hour_angle = ((now.hour % 12) + now.minute / 60.0) * 30.0
    min_angle = now.minute * 6.0
    sec_angle = now.second * 6.0
    items = []
    for i in range(60):
        ang = math.radians(i * 6 - 90)
        is_hr = i % 5 == 0
        r1 = 82 if is_hr else 86
        r2 = 91
        x1, y1 = 100 + r1 * math.cos(ang), 100 + r1 * math.sin(ang)
        x2, y2 = 100 + r2 * math.cos(ang), 100 + r2 * math.sin(ang)
        items.append(
            f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" '
            f'stroke="currentColor" stroke-width="{2.2 if is_hr else 0.9}" opacity="{1.0 if is_hr else 0.55}"/>'
        )
        if is_hr:
            num = 12 if i == 0 else i // 5
            nx = 100 + 67 * math.cos(ang)
            ny = 100 + 67 * math.sin(ang) + 4.5
            items.append(
                f'<text x="{nx:.1f}" y="{ny:.1f}" text-anchor="middle" font-size="13" '
                f'font-weight="600" fill="currentColor">{num}</text>'
            )
    svg = (
        f'<svg class="analog-svg clock-vec-svg" viewBox="0 0 200 200" aria-label="Braun Minimal Clock">'
        f'  <circle cx="100" cy="100" r="95" fill="none" stroke="currentColor" stroke-width="2"/>'
        f'  {"".join(items)}'
        f'  <line class="hand-hour" x1="100" y1="108" x2="100" y2="52" stroke="currentColor" stroke-width="4.5" stroke-linecap="butt" transform="rotate({hour_angle:.1f} 100 100)"/>'
        f'  <line class="hand-min" x1="100" y1="112" x2="100" y2="27" stroke="currentColor" stroke-width="2.6" stroke-linecap="butt" transform="rotate({min_angle:.1f} 100 100)"/>'
        f'  <line class="hand-sec hand-sec-braun" x1="100" y1="116" x2="100" y2="22" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" transform="rotate({sec_angle:.1f} 100 100)"/>'
        f'  <circle class="braun-cap" cx="100" cy="100" r="4" fill="currentColor"/>'
        f'</svg>'
    )
    subdate = f'  <div class="clock-subdate">{_esc(now.strftime("%A, %b %-d"))}</div>' if show_date else ""
    return f'<div class="clock-face clock-braun">{svg}{subdate}</div>'


_SEG7_MAP: Dict[str, str] = {
    "0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc",
    "5": "afgcd", "6": "afgedc", "7": "abc", "8": "abcdefg", "9": "abcfgd",
    " ": "",
}


def _render_lcd(now: datetime, use_24h: bool, show_date: bool = True, show_ampm: bool = True) -> str:
    """Crisp SVG 7-segment retro LCD digital watch face."""
    hh = now.strftime("%H") if use_24h else now.strftime("%I")
    mm = now.strftime("%M")
    ampm = "" if (use_24h or not show_ampm) else now.strftime("%p")

    # Segment polygons inside a 46x80 digit cell
    seg_polys = {
        "a": "6,4 40,4 35,10 11,10",
        "b": "42,6 42,38 36,34 36,11",
        "c": "42,42 42,74 36,69 36,46",
        "d": "6,76 40,76 35,70 11,70",
        "e": "4,42 10,46 10,69 4,74",
        "f": "4,6 10,11 10,34 4,38",
        "g": "6,40 11,36 35,36 40,40 35,44 11,44",
    }

    def draw_digit(ch: str, ox: int) -> str:
        lit = _SEG7_MAP.get(ch, "")
        out = []
        for k, pts in seg_polys.items():
            op = "1" if k in lit else "0.10"
            out.append(f'<polygon points="{pts}" fill="currentColor" opacity="{op}"/>')
        return f'<g transform="translate({ox}, 10)">{"".join(out)}</g>'

    digits = (
        draw_digit(hh[0], 10)
        + draw_digit(hh[1], 64)
        + '<circle cx="122" cy="36" r="4.5" fill="currentColor"/>'
        + '<circle cx="122" cy="64" r="4.5" fill="currentColor"/>'
        + draw_digit(mm[0], 134)
        + draw_digit(mm[1], 188)
    )
    ampm_svg = (
        f'<text x="242" y="28" font-size="13" font-weight="800" fill="currentColor">{ampm}</text>'
        if ampm
        else ""
    )
    vw = 272 if ampm else 244
    svg = (
        f'<svg class="lcd-svg" viewBox="0 0 {vw} 100" aria-label="LCD Digital Clock">'
        f'  <rect x="2" y="2" width="{vw - 4}" height="96" rx="8" fill="none" stroke="currentColor" stroke-width="2" opacity="0.35"/>'
        f'  {digits}{ampm_svg}'
        f'</svg>'
    )
    subdate = f'  <div class="clock-subdate">{_esc(now.strftime("%a · %b %-d, %Y"))}</div>' if show_date else ""
    return f'<div class="clock-face clock-lcd">{svg}{subdate}</div>'


_DOT5X7: Dict[str, tuple[str, ...]] = {
    "0": ("01110", "10001", "10011", "10101", "11001", "10001", "01110"),
    "1": ("00100", "01100", "00100", "00100", "00100", "00100", "01110"),
    "2": ("01110", "10001", "00001", "00110", "01000", "10000", "11111"),
    "3": ("11110", "00001", "00001", "01110", "00001", "00001", "11110"),
    "4": ("00010", "00110", "01010", "10010", "11111", "00010", "00010"),
    "5": ("11111", "10000", "11110", "00001", "00001", "10001", "01110"),
    "6": ("01110", "10000", "11110", "10001", "10001", "10001", "01110"),
    "7": ("11111", "00001", "00010", "00100", "01000", "01000", "01000"),
    "8": ("01110", "10001", "10001", "01110", "10001", "10001", "01110"),
    "9": ("01110", "10001", "10001", "01111", "00001", "00010", "01100"),
    ":": ("00", "00", "10", "00", "10", "00", "00"),
}


def _render_dotmatrix(now: datetime, use_24h: bool, show_date: bool = True, show_ampm: bool = True) -> str:
    """Geometric 5x7 dot-matrix LED clock."""
    t_str = now.strftime("%H:%M") if use_24h else now.strftime("%I:%M")
    ampm = "" if (use_24h or not show_ampm) else now.strftime("%p")
    step = 10
    cx = 10
    dots = []
    for ch in t_str:
        grid = _DOT5X7.get(ch, _DOT5X7["0"])
        cols = len(grid[0])
        for r_idx, row in enumerate(grid):
            for c_idx, bit in enumerate(row):
                x = cx + c_idx * step
                y = 12 + r_idx * step
                if bit == "1":
                    dots.append(f'<circle cx="{x}" cy="{y}" r="3.8" fill="currentColor"/>')
                else:
                    dots.append(f'<circle cx="{x}" cy="{y}" r="1.3" fill="currentColor" opacity="0.16"/>')
        cx += (cols + 1) * step
    vw = cx + 4
    svg = f'<svg class="lcd-svg" viewBox="0 0 {vw} 86" aria-label="Dot Matrix Clock">{"".join(dots)}</svg>'
    sub_parts = []
    if show_date:
        sub_parts.append(now.strftime("%a, %b %-d"))
    if ampm:
        sub_parts.append(ampm)
    subdate = f'  <div class="clock-subdate">{_esc(" · ".join(sub_parts))}</div>' if sub_parts else ""
    return f'<div class="clock-face clock-dotmatrix">{svg}{subdate}</div>'


def _render_orbit(now: datetime, use_24h: bool, show_date: bool = True, show_ampm: bool = True) -> str:
    """Concentric hour & minute progress rings around centered digital time."""
    min_frac = now.minute / 60.0
    hr_frac = ((now.hour % 12) + min_frac) / 12.0
    r_out, r_in = 88.0, 72.0
    c_out, c_in = 2 * math.pi * r_out, 2 * math.pi * r_in
    off_out = c_out * (1.0 - max(0.02, min_frac))
    off_in = c_in * (1.0 - max(0.02, hr_frac))
    t_str = now.strftime("%H:%M") if use_24h else now.strftime("%-I:%M")
    ampm = "" if (use_24h or not show_ampm) else now.strftime("%p")
    svg = (
        f'<svg class="analog-svg clock-vec-svg" viewBox="0 0 200 200" aria-label="Orbit Ring Clock">'
        f'  <circle cx="100" cy="100" r="{r_out}" fill="none" stroke="currentColor" stroke-width="7" opacity="0.16"/>'
        f'  <circle cx="100" cy="100" r="{r_out}" fill="none" stroke="currentColor" stroke-width="7" stroke-linecap="round" '
        f'    stroke-dasharray="{c_out:.1f}" stroke-dashoffset="{off_out:.1f}" transform="rotate(-90 100 100)"/>'
        f'  <circle cx="100" cy="100" r="{r_in}" fill="none" stroke="currentColor" stroke-width="5" opacity="0.18"/>'
        f'  <circle cx="100" cy="100" r="{r_in}" fill="none" stroke="currentColor" stroke-width="5" stroke-linecap="round" '
        f'    stroke-dasharray="{c_in:.1f}" stroke-dashoffset="{off_in:.1f}" transform="rotate(-90 100 100)"/>'
        f'  <text x="100" y="{105 if not ampm else 102}" text-anchor="middle" font-size="36" font-weight="900" fill="currentColor">{_esc(t_str)}</text>'
        + (f'  <text x="100" y="124" text-anchor="middle" font-size="13" font-weight="800" fill="currentColor" opacity="0.72">{ampm}</text>' if ampm else "")
        + '</svg>'
    )
    subdate = f'  <div class="clock-subdate">{_esc(now.strftime("%A, %b %-d"))}</div>' if show_date else ""
    return f'<div class="clock-face clock-orbit">{svg}{subdate}</div>'


def _render_newspaper(now: datetime, use_24h: bool, show_date: bool = True, show_ampm: bool = True) -> str:
    """High-contrast serif newspaper/broadsheet typographic clock."""
    t_str = now.strftime("%H:%M") if use_24h else now.strftime("%-I:%M")
    ampm = "" if (use_24h or not show_ampm) else f'<span class="news-ampm">{now.strftime("%p").lower()}</span>'
    top_html = f'<div class="news-kicker">{_esc(now.strftime("%A · %B %-d, %Y").upper())}</div>' if show_date else ""
    return (
        f'<div class="clock-face clock-newspaper">'
        f'  {top_html}'
        f'  <div class="news-rule"></div>'
        f'  <div class="news-time">{_esc(t_str)}{ampm}</div>'
        f'  <div class="news-rule"></div>'
        f'</div>'
    )


def render_date_widget(now: datetime, settings: Dict[str, Any]) -> str:
    style = str(settings.get("style", "banner")).lower()
    show_year = bool(settings.get("show_year", True))
    show_week = bool(settings.get("show_week_num", False))

    wk_num = now.isocalendar().week
    doy = now.timetuple().tm_yday
    meta_txt = f"Week {wk_num} · Day {doy}" if show_week else ""

    if style == "calendar_page":
        month_str = now.strftime("%B").upper()
        day_num = now.strftime("%-d")
        sub = now.strftime("%A, %Y") if show_year else now.strftime("%A")
        if meta_txt:
            sub = f"{sub} · W{wk_num}"
        return (
            f'<div class="w-date date-leaf">'
            f'  <div class="date-leaf-hdr">{_esc(month_str)}</div>'
            f'  <div class="date-leaf-num">{_esc(day_num)}</div>'
            f'  <div class="date-leaf-sub">{_esc(sub)}</div>'
            f'</div>'
        )

    if style == "minimal":
        weekday = now.strftime("%A").upper()
        mon_day = now.strftime("%b %-d").upper()
        yr_parts = []
        if show_year:
            yr_parts.append(now.strftime("%Y"))
        if meta_txt:
            yr_parts.append(meta_txt)
        yr_html = f'<div class="date-min-yr">{_esc(" · ".join(yr_parts))}</div>' if yr_parts else ""
        return (
            f'<div class="w-date date-minimal">'
            f'  <div class="date-min-day">{_esc(weekday)}</div>'
            f'  <div class="date-min-main">{_esc(mon_day)}</div>'
            f'  {yr_html}'
            f'</div>'
        )

    # Default: banner
    fmt = "%A, %B %-d, %Y" if show_year else "%A, %B %-d"
    meta_html = f'<div class="date-banner-meta">{_esc(meta_txt)}</div>' if meta_txt else ""
    return (
        f'<div class="w-date date-banner">'
        f'  <div class="date-banner-main">{_esc(now.strftime(fmt))}</div>'
        f'  {meta_html}'
        f'</div>'
    )
