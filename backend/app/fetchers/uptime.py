from __future__ import annotations

import asyncio
import time
from typing import Any, Dict, List

import httpx


async def _probe_target(target: Dict[str, Any]) -> Dict[str, Any]:
    label = str(target.get("label", "")).strip() or str(target.get("target", "")).strip()
    addr = str(target.get("target", "")).strip()
    if not addr:
        return {"label": label or "Unknown", "up": False, "ms": 0, "detail": "Empty"}

    t0 = time.perf_counter()
    if addr.startswith("http://") or addr.startswith("https://"):
        try:
            async with httpx.AsyncClient(timeout=3.5, verify=False, follow_redirects=False) as client:
                resp = await client.get(addr)
            ms = int((time.perf_counter() - t0) * 1000)
            up = resp.status_code < 500
            return {"label": label, "up": up, "ms": ms, "detail": str(resp.status_code)}
        except Exception:
            ms = int((time.perf_counter() - t0) * 1000)
            return {"label": label, "up": False, "ms": ms, "detail": "ERR"}

    # TCP host:port check
    if ":" in addr:
        host, port_s = addr.rsplit(":", 1)
        try:
            port = int(port_s)
            reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=3.0)
            writer.close()
            await writer.wait_closed()
            ms = int((time.perf_counter() - t0) * 1000)
            return {"label": label, "up": True, "ms": ms, "detail": "TCP"}
        except Exception:
            ms = int((time.perf_counter() - t0) * 1000)
            return {"label": label, "up": False, "ms": ms, "detail": "DOWN"}

    return {"label": label, "up": False, "ms": 0, "detail": "Invalid"}


async def fetch_uptime(settings: Dict[str, Any]) -> Dict[str, Any]:
    targets = [t for t in (settings.get("targets") or []) if isinstance(t, dict) and str(t.get("target", "")).strip()]
    if not targets:
        return {
            "results": [],
            "empty_hint": "Add HTTP URLs or host:port targets in the Designer UI.",
        }

    results: List[Dict[str, Any]] = list(await asyncio.gather(*(_probe_target(t) for t in targets[:8])))
    return {"results": results, "empty_hint": None}
