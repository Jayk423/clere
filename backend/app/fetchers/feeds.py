from __future__ import annotations

import asyncio
import html
import re
from itertools import zip_longest
from typing import Any, Dict, List

import feedparser
import httpx

TAG_RE = re.compile(r"<[^>]+>")


def _clean_text(raw: str, max_len: int = 130) -> str:
    text = TAG_RE.sub("", html.unescape(raw or ""))
    text = " ".join(text.split())
    if len(text) > max_len:
        return text[: max_len - 1].rstrip() + "…"
    return text


async def _fetch_single_feed(
    client: httpx.AsyncClient,
    url: str,
    limit: int,
    show_summary: bool,
) -> tuple[List[Dict[str, Any]], str | None]:
    try:
        resp = await client.get(url, headers={"User-Agent": "KindleDashboard/1.0"})
        resp.raise_for_status()
        parsed = feedparser.parse(resp.text)
        source = _clean_text(parsed.feed.get("title", ""), 32)
        bucket: List[Dict[str, Any]] = []
        for entry in parsed.entries[:limit]:
            title = _clean_text(entry.get("title", "Untitled"), 110)
            summary = _clean_text(entry.get("summary", ""), 140) if show_summary else ""
            link = str(entry.get("link") or "").strip()
            bucket.append({"source": source, "title": title, "summary": summary, "link": link})
        return bucket, None
    except Exception as exc:
        return [], str(exc)


async def fetch_feeds(settings: Dict[str, Any]) -> Dict[str, Any]:
    urls = [u.strip() for u in (settings.get("feed_urls") or []) if isinstance(u, str) and u.strip()]
    max_items = max(1, min(20, int(settings.get("max_items", 8))))
    show_summary = bool(settings.get("show_summary", False))

    if not urls:
        return {
            "items": [],
            "empty_hint": "Add RSS or Atom feed URLs in the Designer UI.",
            "error": None,
        }

    buckets: List[List[Dict[str, Any]]] = []
    errors: List[str] = []

    async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
        results = await asyncio.gather(
            *(_fetch_single_feed(client, url, max_items, show_summary) for url in urls)
        )
    for bucket, err in results:
        if bucket:
            buckets.append(bucket)
        if err:
            errors.append(err)

    # Round-robin interleave across sources so every feed is evenly represented
    items: List[Dict[str, Any]] = []
    for row in zip_longest(*buckets):
        for it in row:
            if it is not None:
                items.append(it)
                if len(items) >= max_items:
                    break
        if len(items) >= max_items:
            break

    return {
        "items": items[:max_items],
        "empty_hint": "No feed items found." if not errors else None,
        "error": "; ".join(errors) if errors and not items else None,
    }
