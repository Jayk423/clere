from __future__ import annotations

import asyncio
import email.utils
import html
import json
import os
import re
import urllib.parse
from datetime import date, datetime, time, timedelta
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

import feedparser
import httpx
from icalendar import Calendar

_NEGATIVE_NEWS_RE = re.compile(
    r"\b(obituar\w*|passed away|funeral|arrest\w*|sentenc\w*|indict\w*|charged|homicide|"
    r"murder|fatal\w*|crash\w*|district court|magistrate|inmate|jail|prison|lawsuit|"
    r"warrant|robbery|assault|dui|dwi|overdose|shooting|stabbing|missing person|"
    r"wrestling|lbs cons\.|semi-final)\b",
    re.IGNORECASE,
)

_CATEGORY_TM_MAP = {
    "music": "Music",
    "sports": "Sports",
    "arts": "Arts & Theatre",
    "family": "Family",
}

_CATEGORY_NEWS_TERMS = {
    "all": '(events OR festival OR concert OR parade OR holiday OR "live music" OR market OR celebration OR "things to do" OR community)',
    "music": '(concert OR "live music" OR band OR symphony OR jazz OR acoustic)',
    "sports": '(game OR tournament OR 5k OR marathon OR race OR hockey OR baseball OR football)',
    "arts": '(theater OR theatre OR gallery OR art OR exhibit OR museum OR comedy OR film)',
    "family": '(family OR kids OR parade OR holiday OR fair OR festival OR library OR santa)',
    "community": '(community OR library OR fundraiser OR market OR "open house" OR volunteer OR town)',
}

_CATEGORY_MATCH_RE = {
    "music": re.compile(
        r"\b(music|concert|band|live|jazz|symphony|choir|sing|singer|acoustic|dj|karaoke|"
        r"orchestra|recital|open mic|folk|rock|country|blues|opera|song)\b",
        re.IGNORECASE,
    ),
    "sports": re.compile(
        r"\b(sport|game|match|tournament|5k|10k|marathon|run|race|hockey|basketball|"
        r"football|baseball|soccer|wrestling|volleyball|golf|ski|skate|skating|swim|athletic)\b",
        re.IGNORECASE,
    ),
    "arts": re.compile(
        r"\b(art|arts|theatre|theater|gallery|exhibit|museum|comedy|improv|film|movie|"
        r"cinema|dance|ballet|craft|poetry|book|author|lecture|stage|play|musical|paint)\b",
        re.IGNORECASE,
    ),
    "family": re.compile(
        r"\b(family|kids|child|children|youth|holiday|christmas|santa|parade|fair|"
        r"festival|storytime|library|easter|halloween|new year|winter|lights|candlelight|toddler)\b",
        re.IGNORECASE,
    ),
    "community": re.compile(
        r"\b(community|market|farmers|fundraiser|volunteer|town|borough|council|club|"
        r"meeting|library|church|charity|benefit|open house|workshop|class|networking|civic|food|dinner)\b",
        re.IGNORECASE,
    ),
}


def _strip_html(text: str) -> str:
    if not text:
        return ""
    clean = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", html.unescape(clean)).strip()


def _format_day_label(ev_date: date, today: date) -> str:
    if ev_date == today:
        return "Today"
    if ev_date == today + timedelta(days=1):
        return "Tomorrow"
    if ev_date.year == today.year:
        return ev_date.strftime("%a, %b %-d") if os.name != "nt" else ev_date.strftime("%a, %b %d").replace(" 0", " ")
    return ev_date.strftime("%b %-d, %Y") if os.name != "nt" else ev_date.strftime("%b %d, %Y").replace(" 0", " ")


def _format_time_12h(dt: datetime) -> str:
    hour = dt.hour % 12 or 12
    ampm = "AM" if dt.hour < 12 else "PM"
    if dt.minute == 0:
        return f"{hour} {ampm}"
    return f"{hour}:{dt.minute:02d} {ampm}"


def _parse_custom_events(
    raw_events: List[Dict[str, Any]],
    today: date,
    days_ahead: int,
) -> List[Dict[str, Any]]:
    cutoff = today + timedelta(days=max(days_ahead, 60))
    out: List[Dict[str, Any]] = []
    for item in raw_events or []:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        date_str = str(item.get("date") or "").strip()
        ev_date: Optional[date] = None
        if date_str:
            try:
                ev_date = date.fromisoformat(date_str[:10])
            except ValueError:
                ev_date = None
        if ev_date is not None and (ev_date < today or ev_date > cutoff):
            continue
        sort_key = (0, ev_date.isoformat() if ev_date else "9999-12-31", str(item.get("time") or ""))
        out.append(
            {
                "title": title,
                "date_label": _format_day_label(ev_date, today) if ev_date else str(item.get("date") or "Upcoming"),
                "time_label": str(item.get("time") or "").strip(),
                "venue": str(item.get("venue") or "").strip(),
                "full_venue": str(item.get("venue") or "").strip(),
                "description": str(item.get("description") or "").strip(),
                "category": str(item.get("category") or "Local").strip(),
                "source": "pinned",
                "url": str(item.get("url") or "").strip(),
                "is_today": ev_date == today if ev_date else False,
                "_sort": sort_key,
            }
        )
    return out


async def _fetch_ticketmaster(
    client: httpx.AsyncClient,
    api_key: str,
    lat: float,
    lon: float,
    radius_miles: int,
    days_ahead: int,
    category: str,
    max_items: int,
    tz: ZoneInfo,
    today: date,
) -> List[Dict[str, Any]]:
    now_utc = datetime.now(tz).astimezone(ZoneInfo("UTC"))
    end_utc = now_utc + timedelta(days=days_ahead)
    params: Dict[str, Any] = {
        "apikey": api_key,
        "latlong": f"{lat:.5f},{lon:.5f}",
        "radius": str(max(5, min(200, radius_miles))),
        "unit": "miles",
        "startDateTime": now_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "endDateTime": end_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "sort": "date,asc",
        "size": str(max(max_items * 2, 12)),
    }
    tm_cat = _CATEGORY_TM_MAP.get(category)
    if tm_cat:
        params["classificationName"] = tm_cat

    resp = await client.get(
        "https://app.ticketmaster.com/discovery/v2/events.json",
        params=params,
        timeout=10.0,
    )
    resp.raise_for_status()
    payload = resp.json()
    raw_evs = ((payload.get("_embedded") or {}).get("events") or [])
    out: List[Dict[str, Any]] = []
    for ev in raw_evs:
        name = str(ev.get("name") or "").strip()
        if not name:
            continue
        dates_start = (ev.get("dates") or {}).get("start") or {}
        local_date_str = dates_start.get("localDate") or ""
        local_time_str = dates_start.get("localTime") or ""
        ev_date: Optional[date] = None
        if local_date_str:
            try:
                ev_date = date.fromisoformat(local_date_str)
            except ValueError:
                ev_date = None
        time_label = ""
        if local_time_str:
            try:
                t_obj = datetime.strptime(local_time_str[:5], "%H:%M")
                time_label = _format_time_12h(t_obj)
            except ValueError:
                time_label = ""
        venues = ((ev.get("_embedded") or {}).get("venues") or [])
        venue_str = ""
        if venues and isinstance(venues[0], dict):
            v0 = venues[0]
            v_name = str(v0.get("name") or "").strip()
            v_city = str((v0.get("city") or {}).get("name") or "").strip()
            venue_str = f"{v_name}, {v_city}" if (v_name and v_city and v_city.lower() not in v_name.lower()) else (v_name or v_city)
        classifications = ev.get("classifications") or []
        cat_label = "Event"
        if classifications and isinstance(classifications[0], dict):
            seg = (classifications[0].get("segment") or {}).get("name")
            if seg and seg.lower() != "undefined":
                cat_label = str(seg)
        tm_desc = _strip_html(str(ev.get("info") or ev.get("pleaseNote") or ""))[:500]
        out.append(
            {
                "title": name,
                "date_label": _format_day_label(ev_date, today) if ev_date else "Upcoming",
                "time_label": time_label,
                "venue": venue_str,
                "full_venue": venue_str,
                "description": tm_desc,
                "category": cat_label,
                "source": "ticketmaster",
                "url": str(ev.get("url") or "").strip(),
                "is_today": ev_date == today if ev_date else False,
                "_sort": (1, ev_date.isoformat() if ev_date else "9999-12-31", local_time_str),
            }
        )
    return out


def _extract_jsonld_events(html_text: str, tz: ZoneInfo, today: date, days_ahead: int) -> List[Dict[str, Any]]:
    cutoff = today + timedelta(days=days_ahead)
    out: List[Dict[str, Any]] = []
    scripts = re.findall(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
        html_text,
        re.IGNORECASE | re.DOTALL,
    )
    nodes: List[Dict[str, Any]] = []
    for raw in scripts:
        try:
            obj = json.loads(raw.strip())
        except Exception:
            continue
        stack = [obj]
        while stack:
            cur = stack.pop()
            if isinstance(cur, list):
                stack.extend(cur)
            elif isinstance(cur, dict):
                if "@graph" in cur and isinstance(cur["@graph"], list):
                    stack.extend(cur["@graph"])
                t = cur.get("@type")
                types = [t] if isinstance(t, str) else (t if isinstance(t, list) else [])
                if any(isinstance(x, str) and x.lower().endswith("event") for x in types):
                    nodes.append(cur)

    for ev in nodes:
        title = _strip_html(str(ev.get("name") or ""))
        if not title:
            continue
        start_raw = str(ev.get("startDate") or "").strip()
        ev_date: Optional[date] = None
        time_label = ""
        if start_raw:
            try:
                iso = start_raw.replace("Z", "+00:00")
                if "T" in iso:
                    dt = datetime.fromisoformat(iso)
                    local_dt = dt.astimezone(tz) if dt.tzinfo else dt.replace(tzinfo=tz)
                    ev_date = local_dt.date()
                    time_label = _format_time_12h(local_dt)
                else:
                    ev_date = date.fromisoformat(iso[:10])
            except Exception:
                ev_date = None
        if ev_date is not None and (ev_date < today or ev_date > cutoff):
            continue
        loc_obj = ev.get("location")
        venue = ""
        if isinstance(loc_obj, dict):
            venue = _strip_html(str(loc_obj.get("name") or ""))
            if not venue and isinstance(loc_obj.get("address"), dict):
                venue = _strip_html(str(loc_obj["address"].get("addressLocality") or ""))
        elif isinstance(loc_obj, str):
            venue = _strip_html(loc_obj)
        ev_desc = _strip_html(str(ev.get("description") or ""))[:500]
        out.append(
            {
                "title": title,
                "date_label": _format_day_label(ev_date, today) if ev_date else "Upcoming",
                "time_label": time_label,
                "venue": venue,
                "full_venue": venue,
                "description": ev_desc,
                "category": "Event",
                "source": "rss",
                "url": str(ev.get("url") or "").strip(),
                "is_today": ev_date == today if ev_date else False,
                "_sort": (1, ev_date.isoformat() if ev_date else "9999-12-31", time_label),
            }
        )
    return out


def _discover_ical_urls_from_html(html_text: str, base_url: str) -> List[str]:
    base_host = urllib.parse.urlparse(base_url).netloc.lower()
    found: List[str] = []
    for m in re.finditer(r'href=["\']([^"\']+)["\']', html_text, re.IGNORECASE):
        raw = html.unescape(m.group(1).strip())
        low = raw.lower()
        if not ("ical=1" in low or low.endswith(".ics") or ".ics?" in low):
            continue
        if any(bad in low for bad in ("google.com/calendar", "outlook.office.com", "outlook.live.com", "calendar.yahoo.com")):
            continue
        if low.startswith("webcal://"):
            raw = "https://" + raw[len("webcal://"):]
        full = urllib.parse.urljoin(base_url, raw)
        if full not in found:
            # Prefer same-host iCal exports first
            if urllib.parse.urlparse(full).netloc.lower() == base_host:
                found.insert(0, full)
            else:
                found.append(full)
    return found


def _discover_feed_urls_from_html(html_text: str, base_url: str) -> List[str]:
    event_feeds: List[str] = []
    other_feeds: List[str] = []
    for tag in re.findall(r"<link\b[^>]+>", html_text, re.IGNORECASE):
        if not re.search(r'type=["\']application/(?:rss|atom)\+xml["\']', tag, re.IGNORECASE):
            continue
        m_href = re.search(r'href=["\']([^"\']+)["\']', tag, re.IGNORECASE)
        if not m_href:
            continue
        href = html.unescape(m_href.group(1).strip())
        if "/comments/feed" in href.lower():
            continue
        full = urllib.parse.urljoin(base_url, href)
        is_ev = bool(re.search(r"event|calendar", tag, re.IGNORECASE))
        target = event_feeds if is_ev else other_feeds
        if full not in target:
            target.append(full)
    return event_feeds + other_feeds


def _parse_ical_bytes(content: bytes, tz: ZoneInfo, today: date, days_ahead: int) -> List[Dict[str, Any]]:
    cutoff_date = today + timedelta(days=days_ahead)
    out: List[Dict[str, Any]] = []
    cal = Calendar.from_ical(content)
    for comp in cal.walk("VEVENT"):
        summary = _strip_html(str(comp.get("SUMMARY") or ""))
        if not summary:
            continue
        dtstart = comp.get("DTSTART")
        if not dtstart:
            continue
        raw_dt = dtstart.dt
        ev_date: date
        time_label = ""
        if isinstance(raw_dt, datetime):
            local_dt = raw_dt.astimezone(tz) if raw_dt.tzinfo else raw_dt.replace(tzinfo=tz)
            ev_date = local_dt.date()
            time_label = _format_time_12h(local_dt)
        elif isinstance(raw_dt, date):
            ev_date = raw_dt
            time_label = "All Day"
        else:
            continue
        if ev_date < today or ev_date > cutoff_date:
            continue
        raw_loc = _strip_html(str(comp.get("LOCATION") or ""))
        # Shorten verbose iCal street addresses to venue + city (drop trailing country/zip clutter)
        loc_parts = [p.strip() for p in raw_loc.split(",") if p.strip() and p.strip().lower() not in ("united states", "usa", "us")]
        if len(loc_parts) >= 3:
            location = f"{loc_parts[0]}, {loc_parts[2]}" if not re.match(r"^\d{5}", loc_parts[2]) else loc_parts[0]
        else:
            location = ", ".join(loc_parts[:2])
        ev_url = str(comp.get("URL") or "").strip()
        cat_label = "Event"
        cats = comp.get("CATEGORIES")
        if cats is not None:
            try:
                if isinstance(cats, list) and cats:
                    cats = cats[0]
                if hasattr(cats, "cats") and cats.cats:
                    cat_label = str(cats.cats[0]).strip() or "Event"
                else:
                    cat_label = str(cats).split(",")[0].strip() or "Event"
            except Exception:
                cat_label = "Event"
        ev_desc = _strip_html(str(comp.get("DESCRIPTION") or ""))[:500]
        out.append(
            {
                "title": summary,
                "date_label": _format_day_label(ev_date, today),
                "time_label": time_label,
                "venue": location,
                "full_venue": raw_loc or location,
                "description": ev_desc,
                "category": cat_label,
                "source": "ical",
                "url": ev_url,
                "is_today": ev_date == today,
                "_sort": (1, ev_date.isoformat(), time_label),
            }
        )
    return out


def _parse_rss_entries(text: str, today: date) -> List[Dict[str, Any]]:
    parsed = feedparser.parse(text)
    feed_title = _strip_html(str((parsed.feed or {}).get("title") or ""))[:40]
    out: List[Dict[str, Any]] = []
    for entry in (parsed.entries or [])[:15]:
        title = _strip_html(str(entry.get("title") or ""))
        if not title:
            continue
        ev_date_str = ""
        ev_date_obj: Optional[date] = None
        if entry.get("published_parsed"):
            try:
                pp = entry.published_parsed
                ev_date_obj = date(pp.tm_year, pp.tm_mon, pp.tm_mday)
                ev_date_str = _format_day_label(ev_date_obj, today)
            except Exception:
                ev_date_str = ""
        rss_desc = _strip_html(str(entry.get("summary") or entry.get("description") or ""))[:500]
        out.append(
            {
                "title": title,
                "date_label": ev_date_str or "Local",
                "time_label": "",
                "venue": feed_title,
                "full_venue": feed_title,
                "description": rss_desc,
                "category": "Community",
                "source": "rss",
                "url": str(entry.get("link") or "").strip(),
                "is_today": ev_date_obj == today if ev_date_obj else False,
                "_sort": (2, -(ev_date_obj.toordinal()) if ev_date_obj else 0, title),
            }
        )
    return out


async def _fetch_feed_url(
    client: httpx.AsyncClient,
    url: str,
    tz: ZoneInfo,
    today: date,
    days_ahead: int,
) -> List[Dict[str, Any]]:
    resp = await client.get(url, timeout=10.0, follow_redirects=True)
    resp.raise_for_status()
    text = resp.text

    if "BEGIN:VCALENDAR" in text[:1024]:
        return _parse_ical_bytes(resp.content, tz=tz, today=today, days_ahead=days_ahead)

    # Try parsing directly as RSS/Atom feed
    rss_items = _parse_rss_entries(text, today)
    if rss_items:
        return rss_items

    # If the user pasted a regular event webpage URL (e.g. https://www.statecollege.com/events/):
    # 1. Prefer same-host iCal export links (?ical=1 / .ics) for structured upcoming event dates & venues.
    for ical_href in _discover_ical_urls_from_html(text, str(resp.url))[:2]:
        try:
            r_ic = await client.get(ical_href, timeout=10.0, follow_redirects=True)
            r_ic.raise_for_status()
            if "BEGIN:VCALENDAR" in r_ic.text[:1024]:
                ic_items = _parse_ical_bytes(r_ic.content, tz=tz, today=today, days_ahead=days_ahead)
                if ic_items:
                    return ic_items
        except Exception:
            continue

    # 2. Check schema.org JSON-LD Event blocks embedded in the page.
    jsonld_items = _extract_jsonld_events(text, tz=tz, today=today, days_ahead=days_ahead)
    if jsonld_items:
        return jsonld_items

    # 3. Auto-discover <link rel="alternate"> RSS/Atom feeds (preferring event-specific feeds).
    discovered = _discover_feed_urls_from_html(text, str(resp.url))
    for feed_href in discovered[:2]:
        try:
            r2 = await client.get(feed_href, timeout=10.0, follow_redirects=True)
            r2.raise_for_status()
            items2 = _parse_rss_entries(r2.text, today)
            if items2:
                return items2
        except Exception:
            continue

    return []


async def _fetch_local_news_events(
    client: httpx.AsyncClient,
    location_name: str,
    category: str,
    max_items: int,
    tz: ZoneInfo,
    today: date,
) -> List[Dict[str, Any]]:
    loc = (location_name or "").strip()
    if not loc:
        return []

    cat_clause = _CATEGORY_NEWS_TERMS.get(category, _CATEGORY_NEWS_TERMS["all"])
    # Build a clean location clause (e.g. "Brockway, PA" -> '"Brockway" PA')
    parts = [p.strip() for p in loc.split(",") if p.strip()]
    if len(parts) >= 2:
        loc_clause = f'"{parts[0]}" "{parts[1]}"'
    else:
        loc_clause = f'"{loc}"'

    query = (
        f"{loc_clause} {cat_clause} "
        f"-obituary -arrest -sentenced -crash -charged -court -homicide -murder -fatal when:21d"
    )
    url = (
        "https://news.google.com/rss/search?"
        f"q={urllib.parse.quote(query)}&hl=en-US&gl=US&ceid=US:en"
    )
    resp = await client.get(url, timeout=10.0, follow_redirects=True)
    resp.raise_for_status()
    parsed = feedparser.parse(resp.text)
    out: List[Dict[str, Any]] = []
    for entry in (parsed.entries or [])[:25]:
        raw_title = _strip_html(str(entry.get("title") or ""))
        if not raw_title or _NEGATIVE_NEWS_RE.search(raw_title):
            continue
        # Google News titles end with " - Publisher Name"
        title = raw_title
        publisher = ""
        if " - " in raw_title:
            head, tail = raw_title.rsplit(" - ", 1)
            if len(head) >= 12 and len(tail) <= 45:
                title = head.strip()
                publisher = tail.strip()
        pub_date: Optional[date] = None
        if entry.get("published"):
            try:
                dt = email.utils.parsedate_to_datetime(entry["published"])
                pub_date = dt.astimezone(tz).date()
            except Exception:
                pub_date = None
        date_lbl = _format_day_label(pub_date, today) if pub_date else "Recent"
        out.append(
            {
                "title": title,
                "date_label": date_lbl,
                "time_label": "",
                "venue": publisher or loc,
                "category": "Local",
                "source": "local_news",
                "url": str(entry.get("link") or "").strip(),
                "is_today": pub_date == today if pub_date else False,
                "_sort": (3, -(pub_date.toordinal()) if pub_date else 0, title),
            }
        )
        if len(out) >= max_items:
            break
    return out


async def fetch_local_events(
    settings: Dict[str, Any],
    tz_name: str = "America/New_York",
) -> Dict[str, Any]:
    tz = ZoneInfo(tz_name)
    today = datetime.now(tz).date()

    location_name = str(settings.get("location_name") or "New York").strip()
    lat = float(settings.get("latitude", 40.7128) or 40.7128)
    lon = float(settings.get("longitude", -74.0060) or -74.0060)
    radius_miles = max(5, min(200, int(settings.get("radius_miles", 35) or 35)))
    days_ahead = max(1, min(60, int(settings.get("days_ahead", 14) or 14)))
    category = str(settings.get("category") or "all").strip().lower()
    source = str(settings.get("source") or "auto").strip().lower()
    max_items = max(1, min(15, int(settings.get("max_items", 6) or 6)))
    tm_key = (
        str(settings.get("ticketmaster_api_key") or "").strip()
        or os.environ.get("TICKETMASTER_API_KEY", "").strip()
    )
    feed_urls = [
        str(u).strip()
        for u in (settings.get("feed_urls") or [])
        if str(u).strip()
    ]
    custom_events = settings.get("custom_events") or []

    all_events: List[Dict[str, Any]] = []
    sources_used: List[str] = []
    errors: List[str] = []

    # 1. Pinned / custom local events (only in auto or custom mode)
    if source in ("auto", "custom"):
        pinned = _parse_custom_events(custom_events, today=today, days_ahead=days_ahead)
        if pinned:
            all_events.extend(pinned)
            sources_used.append("Pinned")

    headers = {"User-Agent": "DashboardStudio/2.0 (+local-events)"}
    async with httpx.AsyncClient(headers=headers) as client:
        tasks: List[tuple[str, Any]] = []

        if source in ("auto", "ticketmaster") and tm_key:
            tasks.append(
                (
                    "Ticketmaster",
                    _fetch_ticketmaster(
                        client,
                        api_key=tm_key,
                        lat=lat,
                        lon=lon,
                        radius_miles=radius_miles,
                        days_ahead=days_ahead,
                        category=category,
                        max_items=max_items,
                        tz=tz,
                        today=today,
                    ),
                )
            )

        if source in ("auto", "feeds") and feed_urls:
            for fu in feed_urls[:4]:
                tasks.append(
                    (
                        "Calendar/RSS",
                        _fetch_feed_url(client, fu, tz=tz, today=today, days_ahead=days_ahead),
                    )
                )

        if tasks:
            results = await asyncio.gather(*(coro for _, coro in tasks), return_exceptions=True)
            for (label, _), res in zip(tasks, results):
                if isinstance(res, Exception):
                    errors.append(f"{label}: {res}")
                elif res:
                    all_events.extend(res)
                    if label not in sources_used:
                        sources_used.append(label)

        # 4. Keyless local happenings fallback / explicit news mode
        need_fallback = source == "news" or (source == "auto" and len(all_events) < max_items)
        if need_fallback:
            try:
                news_evs = await _fetch_local_news_events(
                    client,
                    location_name=location_name,
                    category=category,
                    max_items=max_items,
                    tz=tz,
                    today=today,
                )
                if news_evs:
                    all_events.extend(news_evs)
                    sources_used.append("Local News")
            except Exception as exc:
                errors.append(f"Local News: {exc}")

    # Apply category filter across all sources when a specific category is chosen
    cat_re = _CATEGORY_MATCH_RE.get(category)
    if cat_re is not None:
        all_events = [
            ev for ev in all_events
            if cat_re.search(f"{ev.get('title', '')} {ev.get('category', '')} {ev.get('venue', '')}")
        ]

    # Deduplicate by normalized title
    seen: set[str] = set()
    deduped: List[Dict[str, Any]] = []
    # Sort so pinned + dated events come first chronologically
    all_events.sort(key=lambda e: e.get("_sort", (9, "", "")))
    for ev in all_events:
        norm = re.sub(r"[^a-z0-9]+", "", ev["title"].lower())[:60]
        if not norm or norm in seen:
            continue
        seen.add(norm)
        ev_clean = {k: v for k, v in ev.items() if not k.startswith("_")}
        deduped.append(ev_clean)
        if len(deduped) >= max_items:
            break

    if source == "ticketmaster" and not tm_key:
        empty_hint = "Add a free Ticketmaster Discovery API key in the Inspector to load nearby concerts & shows."
    elif source == "feeds" and not feed_urls:
        empty_hint = "Add a local calendar URL (.ics, RSS, or event page URL) in the Inspector."
    elif source == "custom" and not custom_events:
        empty_hint = "Add pinned local events in the Inspector (YYYY-MM-DD | Time | Title | Venue | Category)."
    elif category != "all":
        empty_hint = f"No {category} events matched for {location_name}. Try switching Category back to All Events."
    else:
        empty_hint = (
            f"No upcoming events found near {location_name}. "
            "Add a local calendar URL, Ticketmaster API key, or pinned events in the Inspector."
        )
    return {
        "location": location_name,
        "radius_miles": radius_miles,
        "events": deduped,
        "source_summary": " · ".join(sources_used) if sources_used else "",
        "empty_hint": empty_hint,
        "error": errors[0] if (not deduped and errors) else None,
    }
