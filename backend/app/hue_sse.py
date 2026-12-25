from __future__ import annotations

import asyncio
import json
import logging
from typing import Awaitable, Callable, Dict, Optional, Set, Tuple

import httpx

from .fetchers.hue import normalize_bridge_ip, parse_hue_item_id
from .schemas import DashboardConfig, PageConfig

logger = logging.getLogger("inkycal.hue_sse")

_RELEVANT_SSE_TYPES = frozenset(
    {
        "light",
        "grouped_light",
        "scene",
        "motion",
        "temperature",
        "light_level",
        "contact",
        "device_power",
    }
)


def extract_page_hue_resources(page: Optional[PageConfig]) -> Set[Tuple[str, str]]:
    """Return the set of (bridge_id, resource_id) pairs configured on an E-Ink page."""
    if page is None:
        return set()
    out: Set[Tuple[str, str]] = set()
    for w in page.widgets:
        if w.type == "philips_hue":
            for item in w.settings.get("items") or []:
                iid = str(item.get("item_id", "") if isinstance(item, dict) else item).strip()
                bid, _kind, rid = parse_hue_item_id(iid)
                if bid and rid:
                    out.add((bid, rid))
    return out


class HueSSEManager:
    """Manages persistent CLIP v2 SSE event streams for one or more Philips Hue Bridges."""

    def __init__(
        self,
        get_config: Callable[[], DashboardConfig],
        get_watched_resources: Callable[[], Set[Tuple[str, str]]],
        on_resources_changed: Callable[[Set[Tuple[str, str]]], Awaitable[None]],
        on_any_hue_event: Optional[Callable[[], None]] = None,
        *,
        debounce_seconds: float = 0.3,
    ) -> None:
        self._get_config = get_config
        self._get_watched_resources = get_watched_resources
        self._on_resources_changed = on_resources_changed
        self._on_any_hue_event = on_any_hue_event
        self._debounce_seconds = debounce_seconds

        self._stop_event = asyncio.Event()
        self._reload_event = asyncio.Event()
        self._supervisor_task: Optional[asyncio.Task] = None
        self._bridge_tasks: Dict[str, Tuple[str, str, asyncio.Task]] = {}
        self._connected_bridges: Set[str] = set()
        self._debounce_task: Optional[asyncio.Task] = None
        self._pending_resources: Set[Tuple[str, str]] = set()

    @property
    def connected_bridge_ids(self) -> Set[str]:
        return set(self._connected_bridges)

    def is_bridge_connected(self, bridge_id: str) -> bool:
        return bridge_id in self._connected_bridges

    def start(self) -> None:
        if self._supervisor_task is None or self._supervisor_task.done():
            self._stop_event.clear()
            self._supervisor_task = asyncio.create_task(self._supervise())

    async def stop(self) -> None:
        self._stop_event.set()
        self._reload_event.set()
        if self._debounce_task and not self._debounce_task.done():
            self._debounce_task.cancel()
        for _bid, (_ip, _key, task) in list(self._bridge_tasks.items()):
            task.cancel()
        if self._bridge_tasks:
            await asyncio.gather(*(t for _, _, t in self._bridge_tasks.values()), return_exceptions=True)
            self._bridge_tasks.clear()
        if self._supervisor_task:
            self._supervisor_task.cancel()
            try:
                await asyncio.wait_for(self._supervisor_task, timeout=3.0)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass
            self._supervisor_task = None
        self._connected_bridges.clear()

    def notify_config_changed(self) -> None:
        """Signal the supervisor to reconcile bridge SSE streams."""
        self._reload_event.set()

    def handle_sse_events(self, bridge_id: str, events: list) -> bool:
        """Process a parsed CLIP v2 SSE JSON array; returns True if a watched E-Ink resource matched."""
        if not isinstance(events, list):
            return False
        matched_any = False
        saw_relevant = False
        watched = self._get_watched_resources()

        for evt in events:
            if not isinstance(evt, dict):
                continue
            if evt.get("type") not in ("update", "add", "delete"):
                continue
            for item in evt.get("data") or []:
                if not isinstance(item, dict):
                    continue
                rtype = str(item.get("type") or "")
                rid = str(item.get("id") or "")
                if rtype not in _RELEVANT_SSE_TYPES or not rid:
                    continue
                saw_relevant = True
                pair = (bridge_id, rid)
                if pair in watched:
                    self._schedule_debounced_callback(pair)
                    matched_any = True

        if saw_relevant and self._on_any_hue_event is not None:
            try:
                self._on_any_hue_event()
            except Exception:
                pass

        return matched_any

    def _schedule_debounced_callback(self, pair: Tuple[str, str]) -> None:
        self._pending_resources.add(pair)
        if self._debounce_task and not self._debounce_task.done():
            self._debounce_task.cancel()
        self._debounce_task = asyncio.create_task(self._flush_debounced())

    async def _flush_debounced(self) -> None:
        try:
            await asyncio.sleep(self._debounce_seconds)
            batch = set(self._pending_resources)
            self._pending_resources.clear()
            if batch:
                await self._on_resources_changed(batch)
        except asyncio.CancelledError:
            return
        except Exception as exc:
            logger.warning("Hue SSE callback error: %s", exc)

    def _reconcile_bridges(self) -> None:
        cfg = self._get_config()
        desired: Dict[str, Tuple[str, str]] = {}
        for br in (getattr(cfg, "philips_hue", None).bridges if getattr(cfg, "philips_hue", None) else []):
            if not br.enabled:
                continue
            host = normalize_bridge_ip(br.ip)
            key = (br.app_key or "").strip()
            if br.id and host and key:
                desired[br.id] = (host, key)

        # Cancel removed or modified bridges
        for bid in list(self._bridge_tasks.keys()):
            cur_ip, cur_key, task = self._bridge_tasks[bid]
            if bid not in desired or desired[bid] != (cur_ip, cur_key) or task.done():
                task.cancel()
                self._bridge_tasks.pop(bid, None)
                self._connected_bridges.discard(bid)

        # Start new bridges
        for bid, (host, key) in desired.items():
            if bid not in self._bridge_tasks:
                task = asyncio.create_task(self._run_bridge_stream(bid, host, key))
                self._bridge_tasks[bid] = (host, key, task)

    async def _supervise(self) -> None:
        while not self._stop_event.is_set():
            self._reload_event.clear()
            try:
                self._reconcile_bridges()
            except Exception as exc:
                logger.warning("Hue SSE reconcile error: %s", exc)
            try:
                await asyncio.wait_for(self._reload_event.wait(), timeout=30.0)
            except asyncio.TimeoutError:
                pass
            except asyncio.CancelledError:
                break

    async def _run_bridge_stream(self, bridge_id: str, host: str, app_key: str) -> None:
        backoff = 2.0
        url = f"https://{host}/eventstream/clip/v2"
        headers = {
            "hue-application-key": app_key,
            "Accept": "text/event-stream",
        }
        while not self._stop_event.is_set():
            try:
                timeout = httpx.Timeout(connect=10.0, read=None, write=10.0, pool=10.0)
                async with httpx.AsyncClient(verify=False, timeout=timeout) as client:
                    async with client.stream("GET", url, headers=headers) as resp:
                        if resp.status_code != 200:
                            logger.warning("Hue SSE (%s @ %s) HTTP %s", bridge_id, host, resp.status_code)
                            raise RuntimeError(f"HTTP {resp.status_code}")
                        self._connected_bridges.add(bridge_id)
                        backoff = 2.0
                        logger.info("Connected to Hue Bridge SSE (%s @ %s)", bridge_id, host)

                        data_buf: list[str] = []
                        async for raw_line in resp.aiter_lines():
                            if self._stop_event.is_set():
                                break
                            line = raw_line.strip()
                            if not line:
                                if data_buf:
                                    payload_str = "\n".join(data_buf)
                                    data_buf.clear()
                                    try:
                                        events = json.loads(payload_str)
                                        self.handle_sse_events(bridge_id, events)
                                    except Exception:
                                        pass
                                continue
                            if line.startswith("data:"):
                                data_buf.append(line[5:].strip())
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.debug("Hue SSE (%s @ %s) disconnected: %s", bridge_id, host, exc)
            finally:
                self._connected_bridges.discard(bridge_id)

            if self._stop_event.is_set():
                break
            try:
                await asyncio.sleep(backoff)
            except asyncio.CancelledError:
                break
            backoff = min(30.0, backoff * 2.0)
