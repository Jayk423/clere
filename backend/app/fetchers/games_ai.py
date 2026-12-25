from __future__ import annotations

import hashlib
import json
import random
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

from .gemini_ai import DEFAULT_TEXT_MODEL, _call_text, is_ai_configured

# Curated 5-letter everyday words for Daily Wordle (zero obscure plurals or archaic words)
WORDLE_WORDS: tuple[str, ...] = (
    "AMBER", "CEDAR", "FLINT", "PRISM", "HAVEN", "QUART", "MAPLE", "CRISP",
    "OLIVE", "SOLAR", "BRICK", "CLOUD", "DELTA", "EMBER", "FROST", "GROVE",
    "IVORY", "JEWEL", "KNACK", "LEMON", "MIRTH", "NOBLE", "ORBIT", "PEARL",
    "QUILL", "RIDGE", "SLATE", "THYME", "UMBRA", "VIVID", "WALNUT"[:5], "YACHT",
    "ZESTY", "ACORN", "BASIL", "CHALK", "DRIFT", "EAGLE", "FABLE", "GLEAM",
    "HAZEL", "INLET", "JOLLY", "KAYAK", "LILAC", "MOCHA", "NEXUS", "OTTER",
    "PLUMB", "QUILT", "ROBIN", "SAUNA", "TAPER", "UNIFY", "VAPOR", "WHISK",
    "XYLEM", "YIELD", "ZEBRA", "ALOFT", "BLOOM", "CORAL", "DUNE" + "S", "EPOCH",
    "FJORD", "GLINT", "HERON", "IGLOO", "JAUNT", "KOALA", "LUNAR", "MANGO",
    "NYMPH", "OCHRE", "PIXEL", "QUOTA", "RIVET", "SHALE", "TEMPO", "USHER",
    "VELDT", "WOVEN", "YEARN", "ADOBE", "BIRCH", "CAMEO", "DOWEL", "ELATE",
    "FERNS", "GABLE", "HUMID", "INDEX", "JOUST", "KNEAD", "LOFTY", "MURAL",
    "NICHE", "OPINE", "PLAZA", "QUIRK", "RELIC", "SABLE", "TONIC", "ULTRA",
    "VERGE", "WALTZ", "ABIDE", "BEVEL", "CIDER", "DECOR", "ETUDE", "FLORA",
    "GAUZE", "HOVER", "IONIC", "JAZZY", "KNELT", "LATCH", "MINCE", "NOVEL",
)
WORDLE_WORDS = tuple(w for w in WORDLE_WORDS if len(w) == 5 and w.isalpha())

# Curated Connections puzzles (4 difficulty tiers: 1=yellow/easiest -> 4=purple/trickiest)
CURATED_CONNECTIONS: tuple[List[Dict[str, Any]], ...] = (
    [
        {"title": "MID-CENTURY MATERIALS", "difficulty": 1, "words": ["TEAK", "WALNUT", "BRASS", "TERRAZZO"]},
        {"title": "COFFEE DRINKS", "difficulty": 2, "words": ["CORTADO", "ESPRESSO", "MACCHIATO", "AMERICANO"]},
        {"title": "WEATHER PHENOMENA", "difficulty": 3, "words": ["SQUALL", "DRIZZLE", "GRAUPEL", "MONSOON"]},
        {"title": "___ HOUSE", "difficulty": 4, "words": ["GREEN", "LIGHT", "POWER", "OPERA"]},
    ],
    [
        {"title": "KITCHEN APPLIANCES", "difficulty": 1, "words": ["TOASTER", "BLENDER", "KETTLE", "MIXER"]},
        {"title": "CARD GAMES", "difficulty": 2, "words": ["BRIDGE", "HEARTS", "EUCHRE", "SPADES"]},
        {"title": "UNITS OF LENGTH", "difficulty": 3, "words": ["FATHOM", "FURLONG", "LEAGUE", "CUBIT"]},
        {"title": "WORDS BEFORE 'BOARD'", "difficulty": 4, "words": ["DASH", "KEY", "SNOW", "CHALK"]},
    ],
    [
        {"title": "CITRUS FRUITS", "difficulty": 1, "words": ["YUZU", "POMELO", "KUMQUAT", "LIME"]},
        {"title": "SHADES OF BLUE", "difficulty": 2, "words": ["COBALT", "CERULEAN", "INDIGO", "NAVY"]},
        {"title": "TYPES OF CLOUDS", "difficulty": 3, "words": ["CIRRUS", "STRATUS", "CUMULUS", "NIMBUS"]},
        {"title": "___ CLOCK", "difficulty": 4, "words": ["ALARM", "SAND", "WALL", "STOP"]},
    ],
    [
        {"title": "HERBS & SPICES", "difficulty": 1, "words": ["THYME", "SAGE", "CARDAMOM", "SAFFRON"]},
        {"title": "ARCHITECTURAL FEATURES", "difficulty": 2, "words": ["ARCH", "CORNICE", "LINTEL", "PILASTER"]},
        {"title": "BOARD GAME PIECES", "difficulty": 3, "words": ["PAWN", "ROOK", "BISHOP", "KNIGHT"]},
        {"title": "THINGS THAT CAN BE 'PUNCHED'", "difficulty": 4, "words": ["TICKET", "CLOCK", "CARD", "HOLE"]},
    ],
    [
        {"title": "PASTA SHAPES", "difficulty": 1, "words": ["PENNE", "FUSILLI", "ORZO", "RIGATONI"]},
        {"title": "MOUNTAIN RANGES", "difficulty": 2, "words": ["ANDES", "ALPS", "URALS", "ROCKIES"]},
        {"title": "TYPES OF KNOTS", "difficulty": 3, "words": ["BOWLINE", "CLOVE", "REEF", "WINDSOR"]},
        {"title": "WORDS AFTER 'SUN'", "difficulty": 4, "words": ["DIAL", "BURN", "FLOWER", "GLASS"]},
    ],
    [
        {"title": "MUSICAL INSTRUMENTS", "difficulty": 1, "words": ["CELLO", "OBOE", "MARIMBA", "HARP"]},
        {"title": "PLANETS", "difficulty": 2, "words": ["VENUS", "SATURN", "MARS", "NEPTUNE"]},
        {"title": "FONTS / TYPEFACES", "difficulty": 3, "words": ["FUTURA", "GARAMOND", "HELVETICA", "BODONI"]},
        {"title": "___ PAPER", "difficulty": 4, "words": ["SAND", "NEWS", "WALL", "TISSUE"]},
    ],
    [
        {"title": "TREES", "difficulty": 1, "words": ["BIRCH", "CYPRESS", "SEQUOIA", "WILLOW"]},
        {"title": "FABRIC WEAVES", "difficulty": 2, "words": ["TWILL", "LINEN", "VELVET", "CORDUROY"]},
        {"title": "HIKING GEAR", "difficulty": 3, "words": ["COMPASS", "CANTEEN", "GAITER", "CRAMPON"]},
        {"title": "THINGS WITH KEYS", "difficulty": 4, "words": ["PIANO", "MAP", "FLORIDA", "LOCK"]},
    ],
    [
        {"title": "CHEESES", "difficulty": 1, "words": ["GRUYERE", "BRIE", "MANCHEGO", "GOUDA"]},
        {"title": "GEOMETRIC SOLIDS", "difficulty": 2, "words": ["PRISM", "CONE", "TORUS", "CUBE"]},
        {"title": "CAMERA PARTS", "difficulty": 3, "words": ["SHUTTER", "APERTURE", "LENS", "VIEWFINDER"]},
        {"title": "___ LIGHT", "difficulty": 4, "words": ["FLASH", "MOON", "SPOT", "HIGH"]},
    ],
)

_DAILY_WORDLE_CACHE: Dict[str, Dict[str, Any]] = {}
_DAILY_CONN_CACHE: Dict[str, Dict[str, Any]] = {}
_VALID_WORDLE_SET: Optional[frozenset[str]] = None


def is_valid_wordle_guess(word: str) -> bool:
    global _VALID_WORDLE_SET
    w = (word or "").strip().upper()
    if len(w) != 5 or not w.isalpha():
        return False
    if _VALID_WORDLE_SET is None:
        words = set(WORDLE_WORDS)
        dict_path = Path(__file__).parent / "wordle_dict.txt"
        if dict_path.is_file():
            try:
                for line in dict_path.read_text(encoding="utf-8").splitlines():
                    lw = line.strip().upper()
                    if len(lw) == 5 and lw.isalpha():
                        words.add(lw)
            except Exception:
                pass
        _VALID_WORDLE_SET = frozenset(words)
    return w in _VALID_WORDLE_SET


def _today_str(tz_name: str = "America/New_York") -> str:
    try:
        return datetime.now(ZoneInfo(tz_name)).strftime("%Y-%m-%d")
    except Exception:
        return datetime.now().strftime("%Y-%m-%d")


def _extract_json_obj(raw: str) -> Optional[Dict[str, Any]]:
    text = (raw or "").strip()
    if not text:
        return None
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if m:
        text = m.group(1)
    else:
        i = text.find("{")
        j = text.rfind("}")
        if i != -1 and j != -1 and j > i:
            text = text[i : j + 1]
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _validate_connections_groups(groups: Any) -> Optional[List[Dict[str, Any]]]:
    if not isinstance(groups, list) or len(groups) != 4:
        return None
    seen_words = set()
    cleaned: List[Dict[str, Any]] = []
    for idx, g in enumerate(groups):
        if not isinstance(g, dict):
            return None
        title = str(g.get("title") or "").strip().upper()[:48]
        words = g.get("words")
        if not title or not isinstance(words, list) or len(words) != 4:
            return None
        c_words: List[str] = []
        for w in words:
            cw = str(w or "").strip().upper()[:22]
            if not cw or cw in seen_words:
                return None
            seen_words.add(cw)
            c_words.append(cw)
        diff = int(g.get("difficulty") or (idx + 1))
        diff = max(1, min(4, diff))
        cleaned.append({"title": title, "difficulty": diff, "words": c_words})
    # Ensure difficulties 1..4 are distinct
    cleaned.sort(key=lambda x: x["difficulty"])
    for idx, g in enumerate(cleaned, start=1):
        g["difficulty"] = idx
    return cleaned


async def get_daily_wordle(
    ai_cfg: Optional[Any],
    tz_name: str = "America/New_York",
    *,
    use_ai: bool = True,
) -> Dict[str, Any]:
    day = _today_str(tz_name)
    cache_key = f"{day}:{'ai' if use_ai else 'off'}"
    if cache_key in _DAILY_WORDLE_CACHE:
        return _DAILY_WORDLE_CACHE[cache_key]

    digest = int(hashlib.sha256(f"wordle:{day}".encode("utf-8")).hexdigest()[:8], 16)
    word = WORDLE_WORDS[digest % len(WORDLE_WORDS)]
    fact = f"A classic 5-letter English word selected for {day}."
    ai_source = False

    if use_ai and is_ai_configured(ai_cfg):
        try:
            prompt = (
                f'Write a concise, interesting 1-sentence fun fact or etymology for the 5-letter word "{word}" '
                f'(suitable to display AFTER someone solves a Wordle puzzle). '
                f'Return ONLY JSON: {{"fact": "..."}}'
            )
            raw = await _call_text(
                str(getattr(ai_cfg, "api_key", "")),
                str(getattr(ai_cfg, "text_model", DEFAULT_TEXT_MODEL) or DEFAULT_TEXT_MODEL),
                prompt,
                timeout_ms=12_000,
            )
            obj = _extract_json_obj(raw)
            if obj and str(obj.get("fact") or "").strip():
                fact = str(obj["fact"]).strip()[:220]
                ai_source = True
        except Exception:
            pass

    res = {
        "date": day,
        "word": word,
        "fact": fact,
        "ai_generated": ai_source,
    }
    _DAILY_WORDLE_CACHE[cache_key] = res
    return res


async def get_daily_connections(
    ai_cfg: Optional[Any],
    tz_name: str = "America/New_York",
    *,
    fresh: bool = False,
    use_ai: bool = True,
    difficulty: str = "standard",
) -> Dict[str, Any]:
    day = _today_str(tz_name)
    diff_norm = difficulty if difficulty in ("casual", "standard", "challenging") else "standard"
    cache_key = f"{day}:{diff_norm}:{'ai' if use_ai else 'off'}"
    if not fresh and cache_key in _DAILY_CONN_CACHE:
        return _DAILY_CONN_CACHE[cache_key]

    groups: Optional[List[Dict[str, Any]]] = None
    ai_source = False

    if use_ai and is_ai_configured(ai_cfg):
        try:
            nonce = random.randint(1000, 9999) if fresh else 0
            diff_guide = {
                "casual": "Keep all 4 categories approachable, everyday, and family-friendly with clear themes.",
                "standard": "Order from difficulty 1 (straightforward) to 4 (clever wordplay or fill-in-the-blank).",
                "challenging": "Make the connections extra clever, with subtle red herrings and tricky wordplay in tiers 3 and 4.",
            }[diff_norm]
            prompt = (
                f"Create a clever, fair NYT Connections-style 4x4 word grouping puzzle for {day} (seed {nonce}).\n"
                "Rules:\n"
                f"- Exactly 4 groups. {diff_guide}\n"
                "- Each group has a short uppercase title and exactly 4 single-word (or short 2-word) UPPERCASE entries.\n"
                "- All 16 words must be strictly unique with zero ambiguity between categories.\n"
                'Return ONLY valid JSON: {"groups": [{"title": "...", "difficulty": 1, "words": ["A","B","C","D"]}, ...]}'
            )
            raw = await _call_text(
                str(getattr(ai_cfg, "api_key", "")),
                str(getattr(ai_cfg, "text_model", DEFAULT_TEXT_MODEL) or DEFAULT_TEXT_MODEL),
                prompt,
                timeout_ms=16_000,
            )
            obj = _extract_json_obj(raw)
            if obj:
                groups = _validate_connections_groups(obj.get("groups"))
                if groups:
                    ai_source = True
        except Exception:
            groups = None

    if not groups:
        digest = int(hashlib.sha256(f"conn:{day}".encode("utf-8")).hexdigest()[:8], 16)
        idx = (digest + (random.randint(1, len(CURATED_CONNECTIONS) - 1) if fresh else 0)) % len(CURATED_CONNECTIONS)
        groups = [dict(g, words=list(g["words"])) for g in CURATED_CONNECTIONS[idx]]

    puzzle_id = hashlib.sha1(json.dumps(groups, sort_keys=True).encode("utf-8")).hexdigest()[:10]
    res = {
        "date": day,
        "puzzle_id": puzzle_id,
        "groups": groups,
        "ai_generated": ai_source,
    }
    if not fresh:
        _DAILY_CONN_CACHE[cache_key] = res
    return res


async def generate_game_hint(
    ai_cfg: Optional[Any],
    *,
    game: str,
    context: Dict[str, Any],
    use_ai: bool = True,
) -> Dict[str, Any]:
    g = (game or "").strip().lower()
    if g == "wordle":
        target = str(context.get("word") or "").strip().upper()
        guesses = [str(x).upper() for x in (context.get("guesses") or []) if x]
        if not target or len(target) != 5:
            return {"hint": "Try common vowels and consonants like R, S, T, L, N.", "ai": False}
        if use_ai and is_ai_configured(ai_cfg):
            try:
                prompt = (
                    f'Give a clever, subtle 1-sentence semantic hint for the 5-letter Wordle answer "{target}". '
                    f'Previous player guesses: {", ".join(guesses) if guesses else "none"}. '
                    "NEVER include the answer word itself, its letters spelled out, or rhymes that make it trivial. "
                    "Return plain text (1 short sentence, max 120 chars)."
                )
                txt = await _call_text(
                    str(getattr(ai_cfg, "api_key", "")),
                    str(getattr(ai_cfg, "text_model", DEFAULT_TEXT_MODEL) or DEFAULT_TEXT_MODEL),
                    prompt,
                    timeout_ms=10_000,
                )
                clean = re.sub(r"[*_`]+", "", (txt or "").strip()).strip('"').strip("'")
                if clean and target not in clean.upper():
                    return {"hint": clean[:180], "ai": True}
            except Exception:
                pass
        vowels = sum(1 for c in target if c in "AEIOU")
        return {
            "hint": f'Starts with "{target[0]}" and contains {vowels} vowel{"s" if vowels != 1 else ""}.',
            "ai": False,
        }

    if g == "connections":
        remaining = context.get("remaining_groups") or []
        if not isinstance(remaining, list) or not remaining:
            return {"hint": "Look for four words that share a hidden category or wordplay pattern.", "ai": False}
        easiest = remaining[0]
        title = str(easiest.get("title") or "")
        words = [str(w) for w in (easiest.get("words") or [])]
        if use_ai and is_ai_configured(ai_cfg) and title and len(words) == 4:
            try:
                prompt = (
                    f'A player is stuck on a Connections group titled "{title}" with words {words}. '
                    "Give a playful 1-sentence nudge toward this category WITHOUT naming the exact title or listing more than one word. "
                    "Return plain text (max 120 chars)."
                )
                txt = await _call_text(
                    str(getattr(ai_cfg, "api_key", "")),
                    str(getattr(ai_cfg, "text_model", DEFAULT_TEXT_MODEL) or DEFAULT_TEXT_MODEL),
                    prompt,
                    timeout_ms=10_000,
                )
                clean = re.sub(r"[*_`]+", "", (txt or "").strip()).strip('"').strip("'")
                if clean:
                    return {"hint": clean[:180], "ai": True}
            except Exception:
                pass
        if len(words) >= 2:
            return {"hint": f'Try pairing "{words[0]}" and "{words[1]}" together.', "ai": False}
        return {"hint": f'Think about the theme: {title.lower()}.', "ai": False}

    return {"hint": "Keep going — you've got this!", "ai": False}


_PROCEDURAL_BB_LEVELS: tuple[tuple[str, List[str]], ...] = (
    (
        "Classic Arcade",
        [
            "1111111111",
            "1111111111",
            "1111111111",
            "1111111111",
            ".11111111.",
            "..........",
        ],
    ),
    (
        "Twin Towers",
        [
            "222....222",
            "212.11.212",
            "111.22.111",
            "111.11.111",
            ".11....11.",
            "..........",
        ],
    ),
    (
        "Diamond Vault",
        [
            "....33....",
            "...2222...",
            "..211112..",
            ".11X11X11.",
            "..111111..",
            "...1..1...",
        ],
    ),
    (
        "Fortress Arch",
        [
            "3222222223",
            "2111..1112",
            "21X2222X12",
            "1111..1111",
            "11.2112.11",
            "..........",
        ],
    ),
    (
        "Citadel Core",
        [
            "3322332233",
            "22X2222X22",
            "2113333112",
            "1122..2211",
            ".11122111.",
            "..11..11..",
        ],
    ),
)

_BB_LEVEL_CACHE: Dict[str, Dict[str, Any]] = {}


def _validate_bb_grid(grid: Any, level: int) -> Optional[List[str]]:
    if not isinstance(grid, list) or len(grid) != 6:
        return None
    allowed = {".", "1", "2", "3", "X"} if level >= 3 else {".", "1", "2", "3"}
    cleaned: List[str] = []
    breakable = 0
    bumpers = 0
    for r_idx, row in enumerate(grid):
        s = str(row or "").strip().upper()
        if len(s) != 10:
            return None
        chars = []
        for ch in s:
            if ch not in allowed:
                ch = "1" if ch.isdigit() else "."
            if ch == "X":
                if r_idx >= 4 or bumpers >= 4:
                    ch = "2"
                else:
                    bumpers += 1
            if ch in ("1", "2", "3"):
                breakable += 1
            chars.append(ch)
        cleaned.append("".join(chars))
    if breakable < 12:
        return None
    return cleaned


async def get_brick_breaker_level(
    ai_cfg: Optional[Any],
    level: int = 1,
    *,
    use_ai: bool = True,
) -> Dict[str, Any]:
    lvl = max(1, min(99, int(level or 1)))
    day = _today_str()
    cache_key = f"{day}:{lvl}:{'ai' if use_ai else 'off'}"
    if cache_key in _BB_LEVEL_CACHE:
        return _BB_LEVEL_CACHE[cache_key]

    name = ""
    grid: Optional[List[str]] = None
    ai_source = False

    if use_ai and lvl >= 2 and is_ai_configured(ai_cfg):
        try:
            armored_hint = (
                "Mix mostly '1' with ~25% '2' (2-hit armored bricks)."
                if lvl == 2
                else (
                    "Include '2' (2-hit), some '3' (3-hit), and up to 2 'X' indestructible bumpers in rows 1-3."
                    if lvl <= 4
                    else "Create a challenging, symmetrical boss-style fortress with '2', '3' armored bricks and 2-4 'X' bumpers in rows 1-3."
                )
            )
            prompt = (
                f"Design a creative, symmetrical Brick Breaker arcade layout for Level {lvl}.\n"
                "Rules:\n"
                "- Exactly 6 rows of 10 characters each.\n"
                "- Allowed chars: '.' (empty), '1' (1-hit brick), '2' (2-hit armored), '3' (3-hit heavy), 'X' (steel bumper, rows 0-3 only, max 4).\n"
                f"- Difficulty guidance: {armored_hint}\n"
                "- Include at least 16 breakable bricks and fun negative space so the ball can bounce behind walls.\n"
                'Return ONLY valid JSON: {"name": "Short 2-3 Word Title", "grid": ["..........", ...]}'
            )
            raw = await _call_text(
                str(getattr(ai_cfg, "api_key", "")),
                str(getattr(ai_cfg, "text_model", DEFAULT_TEXT_MODEL) or DEFAULT_TEXT_MODEL),
                prompt,
                timeout_ms=12_000,
            )
            obj = _extract_json_obj(raw)
            if obj:
                valid = _validate_bb_grid(obj.get("grid"), lvl)
                if valid:
                    grid = valid
                    name = re.sub(r"[*_`]+", "", str(obj.get("name") or "")).strip()[:32] or f"AI Stage {lvl}"
                    ai_source = True
        except Exception:
            grid = None

    if not grid:
        base_name, base_grid = _PROCEDURAL_BB_LEVELS[(lvl - 1) % len(_PROCEDURAL_BB_LEVELS)]
        name = base_name if lvl <= len(_PROCEDURAL_BB_LEVELS) else f"{base_name} +{lvl - len(_PROCEDURAL_BB_LEVELS)}"
        # Escalate procedural bricks on higher loops
        if lvl > len(_PROCEDURAL_BB_LEVELS):
            grid = [row.replace("1", "2", 3) for row in base_grid]
        else:
            grid = list(base_grid)

    res = {
        "level": lvl,
        "name": name,
        "grid": grid,
        "ai_generated": ai_source,
    }
    _BB_LEVEL_CACHE[cache_key] = res
    return res

