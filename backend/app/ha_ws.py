from __future__ import annotations

import asyncio
import json
import logging
from typing import Awaitable, Callable, Optional, Set

import websockets

from .schemas import DashboardConfig, PageConfig

logger = logging.getLogger("inkycal.ha_ws")


def extract_page_ha_entities(page: Optional[PageConfig]) -> Set[str]:
    """Return the set of Home Assistant entity IDs configured on a Kindle page."""
    if page is None:
        return set()
    out: Set[str] = set()
    for w in page.widgets:
        if w.type == "home_assistant":
            for item in w.settings.get("entities") or []:
                eid = str(item.get("entity_id", "") if isinstance(item, dict) else item).strip()
                if eid:
                    out.add(eid)
    return out


def ha_http_to_ws_url(base_url: str) -> str:
    clean = (base_url or "").strip().rstrip("/")
    if clean.startswith("https://"):
        return "wss://" + clean[len("https://") :] + "/api/websocket"
    if clean.startswith("http://"):
        return "ws://" + clean[len("http://") :] + "/api/websocket"
    if clean.startswith(("ws://", "wss://")):
        return clean if clean.endswith("/api/websocket") else clean + "/api/websocket"
    return f"ws://{clean}/api/websocket"


class HAWebSocketClient:
    """Subscribes to Home Assistant state_changed events for instant Kindle updates."""

    def __init__(
        self,
        get_config: Callable[[], DashboardConfig],
        get_watched_entities: Callable[[], Set[str]],
        on_entities_changed: Callable[[Set[str]], Awaitable[None]],
        *,
        debounce_seconds: float = 0.3,
    ) -> None:
        self._get_config = get_config
        self._get_watched_entities = get_watched_entities
        self._on_entities_changed = on_entities_changed
        self._debounce_seconds = debounce_seconds

        self._stop_event = asyncio.Event()
        self._reconnect_event = asyncio.Event()
        self._task: Optional[asyncio.Task] = None
        self._debounce_task: Optional[asyncio.Task] = None
        self._pending_entities: Set[str] = set()
        self._connected: bool = False

    @property
    def is_connected(self) -> bool:
        return self._connected

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop_event.clear()
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        self._stop_event.set()
        self._reconnect_event.set()
        if self._debounce_task and not self._debounce_task.done():
            self._debounce_task.cancel()
        if self._task:
            self._task.cancel()
            try:
                await asyncio.wait_for(self._task, timeout=3.0)
            except (asyncio.CancelledError, asyncio.TimeoutError):
                pass
            self._task = None
        self._connected = False

    def notify_config_changed(self) -> None:
        """Signal the loop to reconnect if HA URL/token changed."""
        self._reconnect_event.set()

    def handle_state_changed_payload(self, msg: dict) -> bool:
        """Process a parsed HA WS event message; returns True if it matched a watched entity."""
        if msg.get("type") != "event":
            return False
        event = msg.get("event") or {}
        if event.get("event_type") != "state_changed":
            return False
        data = event.get("data") or {}
        eid = str(data.get("entity_id") or "").strip()
        if not eid:
            return False
        old_s = (data.get("old_state") or {}).get("state")
        new_s = (data.get("new_state") or {}).get("state")
        if old_s == new_s:
            return False
        watched = self._get_watched_entities()
        if eid not in watched:
            return False
        self._schedule_debounced_callback(eid)
        return True

    def _schedule_debounced_callback(self, eid: str) -> None:
        self._pending_entities.add(eid)
        if self._debounce_task and not self._debounce_task.done():
            self._debounce_task.cancel()
        self._debounce_task = asyncio.create_task(self._flush_debounced())

    async def _flush_debounced(self) -> None:
        try:
            await asyncio.sleep(self._debounce_seconds)
            batch = set(self._pending_entities)
            self._pending_entities.clear()
            if batch and not self._stop_event.is_set():
                await self._on_entities_changed(batch)
        except asyncio.CancelledError:
            pass
        except Exception:
            logger.exception("HA WebSocket change callback failed")

    async def _run(self) -> None:
        backoff = 2.0
        while not self._stop_event.is_set():
            self._reconnect_event.clear()
            cfg = self._get_config()
            ha_url = str(getattr(cfg.home_assistant, "url", "") or "").strip()
            ha_token = str(getattr(cfg.home_assistant, "token", "") or "").strip()
            if not ha_url or not ha_token:
                self._connected = False
                try:
                    await asyncio.wait_for(self._reconnect_event.wait(), timeout=30.0)
                except asyncio.TimeoutError:
                    pass
                continue

            ws_url = ha_http_to_ws_url(ha_url)
            try:
                async with websockets.connect(
                    ws_url,
                    ping_interval=20.0,
                    ping_timeout=10.0,
                    close_timeout=5.0,
                    max_size=4 * 1024 * 1024,
                ) as ws:
                    # 1. Receive auth_required
                    raw = await asyncio.wait_for(ws.recv(), timeout=10.0)
                    hello = json.loads(raw)
                    if hello.get("type") != "auth_required":
                        raise RuntimeError(f"Unexpected HA WS hello: {hello.get('type')}")

                    # 2. Authenticate
                    await ws.send(json.dumps({"type": "auth", "access_token": ha_token}))
                    auth_raw = await asyncio.wait_for(ws.recv(), timeout=10.0)
                    auth_resp = json.loads(auth_raw)
                    if auth_resp.get("type") != "auth_ok":
                        logger.warning("HA WebSocket auth failed: %s", auth_resp.get("message"))
                        self._connected = False
                        await asyncio.sleep(30.0)
                        continue

                    # 3. Subscribe to state_changed
                    await ws.send(json.dumps({"id": 1, "type": "subscribe_events", "event_type": "state_changed"}))
                    sub_raw = await asyncio.wait_for(ws.recv(), timeout=10.0)
                    sub_resp = json.loads(sub_raw)
                    if not sub_resp.get("success", False):
                        raise RuntimeError(f"HA WS subscribe_events failed: {sub_resp}")

                    self._connected = True
                    backoff = 2.0
                    logger.info("Connected to Home Assistant WebSocket (%s)", ws_url)

                    # 4. Event loop
                    while not self._stop_event.is_set() and not self._reconnect_event.is_set():
                        recv_task = asyncio.create_task(ws.recv())
                        reconn_task = asyncio.create_task(self._reconnect_event.wait())
                        stop_task = asyncio.create_task(self._stop_event.wait())
                        done, pending = await asyncio.wait(
                            {recv_task, reconn_task, stop_task},
                            return_when=asyncio.FIRST_COMPLETED,
                        )
                        for p in pending:
                            p.cancel()
                        if stop_task in done or reconn_task in done:
                            break
                        raw_msg = recv_task.result()
                        if isinstance(raw_msg, (str, bytes)):
                            try:
                                self.handle_state_changed_payload(json.loads(raw_msg))
                            except Exception:
                                logger.debug("Ignoring malformed HA WS message")
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._connected = False
                if not self._stop_event.is_set():
                    logger.warning("HA WebSocket disconnected (%s); retrying in %.0fs", exc, backoff)
                    try:
                        await asyncio.wait_for(self._reconnect_event.wait(), timeout=backoff)
                    except asyncio.TimeoutError:
                        pass
                    backoff = min(30.0, backoff * 1.8)
            finally:
                self._connected = False
