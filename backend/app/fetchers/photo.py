from __future__ import annotations

import hashlib
import re
from datetime import date, datetime
from typing import Any, Dict, List

import feedparser
import httpx

from ..media_store import MediaStore, image_bytes_to_eink_data_uri

HEADERS = {"User-Agent": "Clere/2.0 (+https://github.com/Jayk423/clere)"}
IMG_SRC_RE = re.compile(r'<img[^>]+src=["\']([^"\']+)["\']', re.IGNORECASE)


def _pick_index(count: int, rotation: str, salt: str = "", offset: int = 0) -> int:
    if count <= 1:
        return 0
    if rotation == "refresh":
        seed = int(datetime.now().timestamp() // 60)
    else:
        seed = date.today().toordinal()
    return (int(hashlib.md5(f"{seed}:{salt}".encode()).hexdigest(), 16) + int(offset)) % count


def _extract_rss_image(entry: Any) -> str | None:
    for mc in entry.get("media_content") or []:
        url = mc.get("url")
        if url and (mc.get("medium") == "image" or re.search(r"\.(jpe?g|png|webp)(\?|$)", url, re.I)):
            return url
    for mt in entry.get("media_thumbnail") or []:
        if mt.get("url"):
            return mt["url"]
    for enc in entry.get("enclosures") or []:
        url = enc.get("href") or enc.get("url")
        if url and (str(enc.get("type", "")).startswith("image/") or re.search(r"\.(jpe?g|png|webp)(\?|$)", url, re.I)):
            return url
    for field in ("summary", "description"):
        m = IMG_SRC_RE.search(str(entry.get(field) or ""))
        if m:
            return m.group(1)
    for c in entry.get("content") or []:
        m = IMG_SRC_RE.search(str(c.get("value") or ""))
        if m:
            return m.group(1)
    return None


async def fetch_photo(
    settings: Dict[str, Any],
    *,
    cell_w: int = 6,
    cell_h: int = 8,
    target_w_px: int | None = None,
    target_h_px: int | None = None,
    media_store: MediaStore | None = None,
) -> Dict[str, Any]:
    source = settings.get("source", "uploaded")
    fit = settings.get("fit", "cover")
    dither = bool(settings.get("dither", True))
    rotation = settings.get("rotation", "daily")  # daily | refresh
    show_caption = bool(settings.get("show_caption", True))
    tap_offset = int(settings.get("_tap_offset", 0) or 0)

    color = bool(settings.get("_color", False))
    target_w = max(120, int(target_w_px)) if target_w_px else max(120, int(758 * (cell_w / 12.0)))
    target_h = max(120, int(target_h_px)) if target_h_px else max(120, int(1024 * (cell_h / 16.0)))

    try:
        if source == "bing":
            async with httpx.AsyncClient(timeout=15.0, headers=HEADERS, follow_redirects=True) as client:
                r = await client.get(
                    "https://www.bing.com/HPImageArchive.aspx",
                    params={"format": "js", "idx": 0, "n": 8, "mkt": "en-US"},
                )
                r.raise_for_status()
                imgs = r.json().get("images") or []
                if not imgs:
                    return {"data_uri": None, "caption": "", "error": "Bing Photo of the Day unavailable."}
                chosen = imgs[_pick_index(len(imgs), rotation, "bing", tap_offset)] if (rotation == "refresh" or tap_offset) else imgs[0]
                img_url = f"https://www.bing.com{chosen['url']}"
                img_resp = await client.get(img_url)
                img_resp.raise_for_status()
            uri = image_bytes_to_eink_data_uri(
                img_resp.content, target_w=target_w, target_h=target_h, fit=fit, dither=dither, color=color
            )
            title = chosen.get("title") or chosen.get("copyright", "").split("(")[0].strip()
            caption = title[:72] if show_caption else ""
            return {"data_uri": uri, "caption": caption, "fit": fit, "error": None}

        if source == "nasa_apod":
            import calendar
            import time as _time

            async with httpx.AsyncClient(timeout=15.0, headers=HEADERS, follow_redirects=True) as client:
                r = await client.get("https://www.nasa.gov/feeds/iotd-feed/")
                r.raise_for_status()
                parsed = feedparser.parse(r.text)
                candidates = []
                latest_fresh = False
                now_ts = _time.time()
                for idx_e, entry in enumerate(parsed.entries[:15]):
                    u = _extract_rss_image(entry)
                    if u:
                        if "nasa.gov/wp-content/uploads/" in u and "?" not in u:
                            u = f"{u}?w=1024"
                        if idx_e == 0 and entry.get("published_parsed"):
                            try:
                                pub_ts = calendar.timegm(entry.published_parsed)
                                latest_fresh = (now_ts - pub_ts) <= 30 * 3600
                            except Exception:
                                pass
                        candidates.append((u, str(entry.get("title", "NASA Image of the Day")).strip()))
                if not candidates:
                    return {"data_uri": None, "caption": "", "error": "NASA Image of the Day unavailable."}
                if rotation == "refresh" or tap_offset or not latest_fresh:
                    img_url, title = candidates[_pick_index(len(candidates), rotation, "nasa", tap_offset)]
                else:
                    img_url, title = candidates[0]
                img_resp = await client.get(img_url)
                img_resp.raise_for_status()
            uri = image_bytes_to_eink_data_uri(
                img_resp.content, target_w=target_w, target_h=target_h, fit=fit, dither=dither, color=color
            )
            caption = title[:72] if show_caption else ""
            return {"data_uri": uri, "caption": caption, "fit": fit, "error": None}

        if source == "artic":
            query = str(settings.get("art_query", "")).strip() or "woodblock print OR etching OR landscape"
            async with httpx.AsyncClient(timeout=15.0, headers=HEADERS, follow_redirects=True) as client:
                r = await client.get(
                    "https://api.artic.edu/api/v1/artworks/search",
                    params={
                        "q": query,
                        "query[term][is_public_domain]": "true",
                        "fields": "id,title,artist_title,image_id",
                        "limit": 24,
                    },
                )
                r.raise_for_status()
                payload = r.json()
                iiif = (payload.get("config") or {}).get("iiif_url", "https://www.artic.edu/iiif/2")
                candidates = [a for a in (payload.get("data") or []) if a.get("image_id")]
                if not candidates:
                    return {"data_uri": None, "caption": "", "error": "No public domain Art Institute works matched."}
                chosen = candidates[_pick_index(len(candidates), rotation, f"artic:{query}")]
                img_url = f"{iiif}/{chosen['image_id']}/full/843,/0/default.jpg"
                img_resp = await client.get(img_url)
                img_resp.raise_for_status()
            uri = image_bytes_to_eink_data_uri(
                img_resp.content, target_w=target_w, target_h=target_h, fit=fit, dither=dither, color=color
            )
            parts = [chosen.get("title", ""), chosen.get("artist_title", "")]
            caption = " — ".join(p for p in parts if p)[:72] if show_caption else ""
            return {"data_uri": uri, "caption": caption, "fit": fit, "error": None}

        if source == "met":
            query = str(settings.get("art_query", "")).strip() or "landscape"
            async with httpx.AsyncClient(timeout=15.0, headers=HEADERS, follow_redirects=True) as client:
                r = await client.get(
                    "https://collectionapi.metmuseum.org/public/collection/v1.1/search",
                    params={"hasImages": "true", "isPublicDomain": "true", "q": query, "limit": 50},
                )
                r.raise_for_status()
                obj_ids: List[int] = (r.json().get("objectIDs") or [])[:50]
                if not obj_ids:
                    return {"data_uri": None, "caption": "", "error": "No Met Museum artworks matched."}
                start_idx = _pick_index(len(obj_ids), rotation, f"met:{query}")
                chosen = None
                for offset in range(min(5, len(obj_ids))):
                    oid = obj_ids[(start_idx + offset) % len(obj_ids)]
                    obj_r = await client.get(f"https://collectionapi.metmuseum.org/public/collection/v1/objects/{oid}")
                    if obj_r.status_code != 200:
                        continue
                    obj = obj_r.json()
                    if obj.get("primaryImageSmall") or obj.get("primaryImage"):
                        chosen = obj
                        break
                if not chosen:
                    return {"data_uri": None, "caption": "", "error": "Met Museum image unavailable."}
                img_url = chosen.get("primaryImageSmall") or chosen.get("primaryImage")
                img_resp = await client.get(img_url)
                img_resp.raise_for_status()
            uri = image_bytes_to_eink_data_uri(
                img_resp.content, target_w=target_w, target_h=target_h, fit=fit, dither=dither, color=color
            )
            parts = [chosen.get("title", ""), chosen.get("artistDisplayName", "")]
            caption = " — ".join(p for p in parts if p)[:72] if show_caption else ""
            return {"data_uri": uri, "caption": caption, "fit": fit, "error": None}

        if source == "rss_image":
            feed_url = str(settings.get("rss_feed_url", "")).strip()
            if not feed_url:
                return {
                    "data_uri": None,
                    "caption": "",
                    "empty_hint": "Enter an image RSS / Atom feed URL in the Photo widget inspector.",
                    "error": None,
                }
            async with httpx.AsyncClient(timeout=15.0, headers=HEADERS, follow_redirects=True) as client:
                r = await client.get(feed_url)
                r.raise_for_status()
                parsed = feedparser.parse(r.text)
                candidates = []
                for entry in parsed.entries[:25]:
                    u = _extract_rss_image(entry)
                    if u:
                        candidates.append((u, str(entry.get("title", "")).strip()))
                if not candidates:
                    return {"data_uri": None, "caption": "", "error": "No images found in RSS feed."}
                img_url, title = candidates[_pick_index(len(candidates), rotation, f"rss:{feed_url}", tap_offset)]
                img_resp = await client.get(img_url)
                img_resp.raise_for_status()
            uri = image_bytes_to_eink_data_uri(
                img_resp.content, target_w=target_w, target_h=target_h, fit=fit, dither=dither, color=color
            )
            caption = title[:72] if show_caption else ""
            return {"data_uri": uri, "caption": caption, "fit": fit, "error": None}

        if source == "xkcd":
            async with httpx.AsyncClient(timeout=12.0, headers=HEADERS) as client:
                latest = (await client.get("https://xkcd.com/info.0.json")).json()
                latest_num = max(1, int(latest.get("num", 1)))
                today = date.today()
                is_new_today = (
                    str(latest.get("year")) == str(today.year)
                    and str(latest.get("month")) == str(today.month)
                    and str(latest.get("day")) == str(today.day)
                )
                if is_new_today and rotation != "refresh" and not tap_offset:
                    meta = latest
                else:
                    pick_num = _pick_index(latest_num, rotation, "xkcd", tap_offset) + 1
                    if pick_num == 404:
                        pick_num = 405
                    if pick_num == latest_num:
                        meta = latest
                    else:
                        meta = (await client.get(f"https://xkcd.com/{pick_num}/info.0.json")).json()
                img_resp = await client.get(meta["img"])
                img_resp.raise_for_status()
            uri = image_bytes_to_eink_data_uri(
                img_resp.content,
                target_w=target_w,
                target_h=target_h,
                fit="contain",
                dither=dither, color=color,
            )
            caption = f"xkcd #{meta.get('num', '')}: {meta.get('title', '')}" if show_caption else ""
            return {"data_uri": uri, "caption": caption, "fit": "contain", "error": None}

        if source == "wikimedia":
            today_str = date.today().isoformat()
            async with httpx.AsyncClient(timeout=15.0, headers=HEADERS) as client:
                api_url = "https://commons.wikimedia.org/w/api.php"
                r1 = await client.get(
                    api_url,
                    params={
                        "action": "query",
                        "format": "json",
                        "prop": "images",
                        "titles": f"Template:Potd/{today_str}",
                    },
                )
                r1.raise_for_status()
                pages = r1.json().get("query", {}).get("pages", {})
                img_title = None
                for p in pages.values():
                    for im in p.get("images", []):
                        t = im.get("title", "")
                        if t.lower().endswith((".jpg", ".jpeg", ".png")):
                            img_title = t
                            break
                if not img_title:
                    return {"data_uri": None, "caption": "", "error": "Wikimedia POTD unavailable today."}
                r2 = await client.get(
                    api_url,
                    params={
                        "action": "query",
                        "format": "json",
                        "prop": "imageinfo",
                        "iiprop": "url",
                        "iiurlwidth": target_w,
                        "titles": img_title,
                    },
                )
                r2.raise_for_status()
                info_pages = r2.json().get("query", {}).get("pages", {})
                img_url = None
                for p in info_pages.values():
                    ii = (p.get("imageinfo") or [{}])[0]
                    img_url = ii.get("thumburl") or ii.get("url")
                if not img_url:
                    return {"data_uri": None, "caption": "", "error": "Wikimedia image URL missing."}
                img_resp = await client.get(img_url)
                img_resp.raise_for_status()
            uri = image_bytes_to_eink_data_uri(
                img_resp.content,
                target_w=target_w,
                target_h=target_h,
                fit=fit,
                dither=dither, color=color,
            )
            clean_name = img_title.replace("File:", "").rsplit(".", 1)[0]
            caption = clean_name[:70] if show_caption else ""
            return {"data_uri": uri, "caption": caption, "fit": fit, "error": None}

        # Default: uploaded photos in MediaStore
        store = media_store or MediaStore()
        photos = store.list_photos()
        if not photos:
            return {
                "data_uri": None,
                "caption": "",
                "empty_hint": "Upload photos in the Designer UI, or choose Bing / NASA APOD / Art Institute / Met / XKCD / Wikimedia.",
                "error": None,
            }

        pinned_id = str(settings.get("pinned_photo_id", "")).strip()
        chosen = next((p for p in photos if p["id"] == pinned_id), None) if (pinned_id and not tap_offset) else None
        if chosen is None:
            chosen = photos[_pick_index(len(photos), rotation, "uploaded", tap_offset)]

        path = store.get_photo_path(chosen["id"])
        if not path:
            return {"data_uri": None, "caption": "", "error": "Selected photo missing."}
        uri = image_bytes_to_eink_data_uri(
            path.read_bytes(),
            target_w=target_w,
            target_h=target_h,
            fit=fit,
            dither=dither, color=color,
        )
        caption = chosen.get("name", "").rsplit(".", 1)[0] if show_caption else ""
        return {"data_uri": uri, "caption": caption, "fit": fit, "error": None}
    except Exception as exc:
        return {"data_uri": None, "caption": "", "error": f"Photo error: {exc}"}
