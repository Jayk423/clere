from __future__ import annotations

from typing import Any, Dict, List
import httpx


async def fetch_todos(settings: Dict[str, Any]) -> Dict[str, Any]:
    source = settings.get("source", "local")
    max_items = max(1, min(50, int(settings.get("max_items", 20))))

    if source == "todoist" and settings.get("todoist_token"):
        token = str(settings["todoist_token"]).strip()
        try:
            async with httpx.AsyncClient(timeout=12.0) as client:
                resp = await client.get(
                    "https://api.todoist.com/rest/v2/tasks",
                    headers={"Authorization": f"Bearer {token}"},
                )
                resp.raise_for_status()
                tasks = resp.json()
            items: List[Dict[str, Any]] = []
            for t in tasks[:max_items]:
                due = (t.get("due") or {}).get("string", "")
                items.append(
                    {
                        "text": str(t.get("content", "")).strip(),
                        "done": bool(t.get("is_completed", False)),
                        "due": due,
                    }
                )
            return {
                "items": items,
                "empty_hint": "All caught up!" if not items else None,
                "error": None,
            }
        except Exception as exc:
            return {"items": [], "empty_hint": None, "error": f"Todoist error: {exc}"}

    raw_items = settings.get("items") or []
    normalized = []
    for idx, item in enumerate(raw_items):
        if isinstance(item, str):
            normalized.append({"text": item, "done": False, "due": "", "_raw_idx": idx})
        elif isinstance(item, dict) and str(item.get("text", "")).strip():
            normalized.append(
                {
                    "text": str(item.get("text", "")).strip(),
                    "done": bool(item.get("done", False)),
                    "due": str(item.get("due", "")).strip(),
                    "_raw_idx": idx,
                }
            )
    return {
        "items": normalized,
        "empty_hint": "Add checklist items in the Designer UI." if not normalized else None,
        "error": None,
    }
