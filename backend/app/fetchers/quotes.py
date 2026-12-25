from __future__ import annotations

import json
import os
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

import httpx

from ..config_store import get_output_dir

QUOTES = [
    ("Simplicity is prerequisite for reliability.", "Edsger W. Dijkstra"),
    ("Well done is better than well said.", "Benjamin Franklin"),
    ("The best time to plant a tree was 20 years ago. The second best time is now.", "Chinese Proverb"),
    ("Focus on being productive instead of busy.", "Tim Ferriss"),
    ("Small daily improvements over time lead to stunning results.", "Robin Sharma"),
    ("Action is the foundational key to all success.", "Pablo Picasso"),
    ("What gets measured gets managed.", "Peter Drucker"),
    ("Make it work, make it right, make it fast.", "Kent Beck"),
    ("Do one thing every day that scares you.", "Eleanor Roosevelt"),
    ("An ounce of prevention is worth a pound of cure.", "Benjamin Franklin"),
    ("Stay hungry, stay foolish.", "Stewart Brand"),
    ("Perfection is achieved not when there is nothing more to add, but when there is nothing left to take away.", "Antoine de Saint-Exupéry"),
]

JOKES = [
    ("Why do programmers prefer dark mode?", "Because light attracts bugs."),
    ("There are only 10 kinds of people in this world.", "Those who understand binary and those who don't."),
    ("A SQL query walks into a bar, walks up to two tables and asks:", "May I join you?"),
    ("Why did the developer go broke?", "Because they used up all their cache."),
    ("How many programmers does it take to change a light bulb?", "None — that's a hardware problem."),
    ("What is a programmer's favorite hangout place?", "Foo Bar."),
    ("Why don't scientists trust atoms?", "Because they make up everything."),
    ("I told my wife she was drawing her eyebrows too high.", "She looked surprised."),
    ("Why did the scarecrow win an award?", "Because he was outstanding in his field."),
    ("What do you call a fake noodle?", "An impasta."),
    ("Why couldn't the bicycle stand up by itself?", "It was two-tired."),
    ("I used to hate facial hair,", "but then it grew on me."),
    ("What do you call cheese that isn't yours?", "Nacho cheese."),
    ("Why don't skeletons fight each other?", "They don't have the guts."),
    ("I'm reading a book on anti-gravity.", "It's impossible to put down."),
    ("Did you hear about the mathematician who's afraid of negative numbers?", "He'll stop at nothing to avoid them."),
    ("Why did the coffee file a police report?", "It got mugged."),
    ("What do you call a bear with no teeth?", "A gummy bear."),
    ("How does a penguin build its house?", "Igloos it together."),
    ("Why don't eggs tell jokes?", "They'd crack each other up."),
    ("What did the ocean say to the beach?", "Nothing, it just waved."),
    ("Why did the math book look so sad?", "Because it had too many problems."),
    ("What do you call a factory that makes okay products?", "A satisfactory."),
    ("I only know 25 letters of the alphabet.", "I don't know y."),
    ("Why did the golfer bring two pairs of pants?", "In case he got a hole in one."),
    ("What do you call a boomerang that doesn't come back?", "A stick."),
    ("Why did the invisible man turn down the job offer?", "He couldn't see himself doing it."),
    ("What's the best thing about Switzerland?", "I don't know, but the flag is a big plus."),
    ("Why did the stadium get hot after the game?", "All the fans left."),
    ("I used to play piano by ear,", "now I use my hands."),
    ("What did the janitor say when he jumped out of the closet?", "Supplies!"),
    ("Why can't you hear a pterodactyl go to the bathroom?", "Because the P is silent."),
    ("What do you call a belt made of watches?", "A waist of time."),
    ("Why did the tomato turn red?", "Because it saw the salad dressing."),
    ("How do you organize a space party?", "You planet."),
    ("Why don't oysters donate to charity?", "Because they are shellfish."),
    ("What do you call a snowman with a six-pack?", "An abdominal snowman."),
    ("Why did the picture go to jail?", "Because it was framed."),
    ("What did one wall say to the other wall?", "I'll meet you at the corner."),
    ("Why did the cookie go to the doctor?", "Because it felt crummy."),
    ("What do you call a sleeping dinosaur?", "A dino-snore."),
    ("I asked my dog what's two minus two.", "He said nothing."),
    ("Why don't seagulls fly over the bay?", "Because then they'd be bagels."),
    ("What do you call a fish wearing a bowtie?", "Sofishticated."),
]

_JOKE_MEM_CACHE: Dict[str, str] = {}


def _joke_store_dir() -> Path:
    d = get_output_dir() / "ai_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _load_joke_cache() -> Dict[str, str]:
    p = _joke_store_dir() / "daily_jokes_cache.json"
    if not p.exists():
        return {}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return {str(k): str(v) for k, v in raw.items() if isinstance(v, str) and v.strip()}
    except Exception:
        pass
    return {}


def _save_joke_cache(cache: Dict[str, str]) -> None:
    try:
        # Keep only the most recent 60 day/offset entries
        items = list(cache.items())[-60:]
        p = _joke_store_dir() / "daily_jokes_cache.json"
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(dict(items), ensure_ascii=False), encoding="utf-8")
        os.chmod(tmp, 0o644)
        os.replace(tmp, p)
    except Exception:
        pass


def _load_joke_history() -> List[str]:
    p = _joke_store_dir() / "daily_jokes_history.json"
    if not p.exists():
        return []
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            return [str(x).strip() for x in raw if isinstance(x, str) and x.strip()][-150:]
    except Exception:
        pass
    return []


def _record_joke_history(text: str) -> None:
    norm = " ".join((text or "").split()).strip().lower()
    if not norm:
        return
    hist = _load_joke_history()
    if norm in hist:
        return
    hist.append(norm)
    hist = hist[-150:]
    try:
        p = _joke_store_dir() / "daily_jokes_history.json"
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(hist, ensure_ascii=False), encoding="utf-8")
        os.chmod(tmp, 0o644)
        os.replace(tmp, p)
    except Exception:
        pass


async def _fetch_live_joke(seen: set[str]) -> Optional[str]:
    headers = {
        "Accept": "application/json",
        "User-Agent": "Clere/2.0 (+https://github.com/Jayk423/clere)",
    }
    try:
        async with httpx.AsyncClient(timeout=6.0, follow_redirects=True) as client:
            # Primary: icanhazdadjoke.com (thousands of clean, crisp e-ink-friendly jokes)
            for _ in range(4):
                resp = await client.get("https://icanhazdadjoke.com/", headers=headers)
                if resp.status_code == 200:
                    joke = " ".join(str(resp.json().get("joke") or "").split()).strip()
                    if joke and len(joke) <= 220 and joke.lower() not in seen:
                        return joke
            # Secondary: JokeAPI safe-mode
            resp = await client.get(
                "https://v2.jokeapi.dev/joke/Misc,Pun,Programming",
                params={
                    "safe-mode": "",
                    "blacklistFlags": "nsfw,religious,political,racist,sexist,explicit",
                },
                headers={"User-Agent": headers["User-Agent"]},
            )
            if resp.status_code == 200:
                payload = resp.json()
                if not payload.get("error"):
                    if payload.get("type") == "single":
                        joke = " ".join(str(payload.get("joke") or "").split()).strip()
                    else:
                        setup = " ".join(str(payload.get("setup") or "").split()).strip()
                        delivery = " ".join(str(payload.get("delivery") or "").split()).strip()
                        joke = f"{setup} {delivery}".strip()
                    if joke and len(joke) <= 240 and joke.lower() not in seen:
                        return joke
    except Exception:
        return None
    return None


def get_quote(settings: Dict[str, Any], offset: int = 0) -> Dict[str, Any]:
    mode = settings.get("mode", "quotes")
    custom = str(settings.get("custom_text", "")).strip()
    if mode == "custom" and custom:
        return {"text": custom, "author": str(settings.get("author", "")).strip()}

    idx = date.today().toordinal() + int(offset or 0)
    if mode == "jokes":
        setup, punchline = JOKES[idx % len(JOKES)]
        return {"text": f"{setup} {punchline}", "author": ""}

    quote, author = QUOTES[idx % len(QUOTES)]
    return {"text": f"“{quote}”", "author": author}


async def fetch_quote(
    settings: Dict[str, Any],
    offset: int = 0,
    *,
    tz_name: str = "America/New_York",
    offline_mock: bool = False,
) -> Dict[str, Any]:
    mode = str(settings.get("mode", "quotes") or "quotes")
    if mode != "jokes" or offline_mock:
        return get_quote(settings, offset=offset)

    today_str = datetime.now(ZoneInfo(tz_name or "America/New_York")).date().isoformat()
    cache_key = f"{today_str}:{int(offset or 0)}"

    if cache_key in _JOKE_MEM_CACHE:
        return {"text": _JOKE_MEM_CACHE[cache_key], "author": ""}

    disk_cache = _load_joke_cache()
    if cache_key in disk_cache:
        _JOKE_MEM_CACHE[cache_key] = disk_cache[cache_key]
        return {"text": disk_cache[cache_key], "author": ""}

    seen = set(_load_joke_history())
    live_joke = await _fetch_live_joke(seen)
    if live_joke:
        _JOKE_MEM_CACHE[cache_key] = live_joke
        disk_cache[cache_key] = live_joke
        _save_joke_cache(disk_cache)
        _record_joke_history(live_joke)
        return {"text": live_joke, "author": ""}

    return get_quote(settings, offset=offset)
