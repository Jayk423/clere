from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import datetime, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from .config_store import ConfigStore
from .fetchers.extras import clear_webrtc_cache, fetch_ha_camera, toggle_home_assistant_entity
from .fetchers.hue import control_hue_resource, parse_hue_item_id
from .fetchers.gemini_ai import (
    is_ai_configured,
    summarize_news_article,
    summarize_stock_brief,
    trigger_eink_art_job,
)
from .fetchers.stocks import fetch_stock_detail, fetch_stock_news
from .fetchers.weather import fetch_weather
from .html_builder import (
    SCROLLABLE_WIDGET_TYPES,
    _compute_todo_auto_scale,
    _feed_item_height_px,
    _fetch_widget_data,
    _paginate_feed_items,
    _paginate_items,
    _paginate_todo_items,
    _todo_item_height_px,
    _todo_layout_metrics,
    compute_effective_scale,
    invalidate_widget_cache,
    page_has_live_market,
    phys_to_logical,
    resolve_ha_layout,
    widget_rect_pct,
)
from .ha_ws import HAWebSocketClient, extract_page_ha_entities
from .hue_sse import HueSSEManager, extract_page_hue_resources
from .kindle_control import (
    get_cached_kindle_status,
    override_cached_frontlight,
    run_kindle_action,
    wifi_signal_to_bars,
)
from .push_hub import PushHub
from .tablet_hub import resolve_effective_android_kiosk, tablet_hub
from .renderer import (
    get_page_thumb_data_uri,
    get_page_thumb_path,
    render_page_thumbnail,
    render_page_to_png,
)
from .schemas import (
    BatterySaveConfig,
    BatterySaveStage,
    DashboardConfig,
    GestureAction,
    PageConfig,
    RenderStatus,
)

logger = logging.getLogger("clere.scheduler")


def _hour_in_window(hour: int, start_hour: int, end_hour: int) -> bool:
    if start_hour < end_hour:
        return start_hour <= hour < end_hour
    if start_hour > end_hour:
        return hour >= start_hour or hour < end_hour
    return False


def is_in_quiet_hours(config: DashboardConfig, now_local: datetime) -> bool:
    qh = config.schedule.quiet_hours
    if not qh.enabled:
        return False
    return _hour_in_window(now_local.hour, qh.start_hour, qh.end_hour)


def is_tablet_in_quiet_hours(config: DashboardConfig, device: DeviceProfile, now_local: datetime) -> bool:
    ak, _ = resolve_effective_android_kiosk(device, config)
    if ak.quiet_use_custom_hours:
        return _hour_in_window(now_local.hour, ak.quiet_start_hour, ak.quiet_end_hour)
    return is_in_quiet_hours(config, now_local)


def evaluate_battery_save_stage(
    cfg: BatterySaveConfig,
    battery_percent: Optional[int],
    charging: bool,
    current_stage: BatterySaveStage = "off",
    manual_override: bool = False,
) -> BatterySaveStage:
    """Two-stage battery save state machine with hysteresis and charging auto-exit."""
    # Stage 2 (Critical) takes precedence when unplugged and below critical threshold
    if cfg.enabled and cfg.critical_enabled and not charging and battery_percent is not None:
        if battery_percent <= cfg.critical_threshold_percent:
            return "critical"
        if current_stage == "critical" and battery_percent < (
            cfg.critical_threshold_percent + cfg.hysteresis_percent
        ):
            return "critical"

    if manual_override:
        return "low"

    if not cfg.enabled or charging:
        return "off"

    if battery_percent is None:
        return current_stage

    if battery_percent <= cfg.low_threshold_percent:
        return "low"
    if current_stage in ("low", "critical") and battery_percent < (
        cfg.low_threshold_percent + cfg.hysteresis_percent
    ):
        return "low"
    return "off"


def effective_frontlight(
    config: DashboardConfig,
    now_local: datetime,
    battery_save_stage: BatterySaveStage = "off",
) -> int:
    if battery_save_stage == "critical":
        return 0
    if is_in_quiet_hours(config, now_local) and config.schedule.quiet_hours.frontlight_override:
        base_fl = config.schedule.quiet_hours.quiet_fl_intensity
    else:
        base_fl = config.display.kindle_fl_intensity
    if battery_save_stage == "low" and config.battery_save.frontlight_override:
        return min(base_fl, config.battery_save.low_fl_intensity)
    return base_fl


def select_active_page(
    config: DashboardConfig,
    now_local: datetime,
    rotation_index: int = 0,
) -> Optional[PageConfig]:
    enabled = [p for p in config.pages if p.enabled]
    if not enabled:
        return config.pages[0] if config.pages else None

    if config.schedule.mode == "rotate":
        return enabled[rotation_index % len(enabled)]

    hour = now_local.hour
    matching: list[PageConfig] = []
    for page in enabled:
        start = page.schedule.start_hour
        end = page.schedule.end_hour
        if (
            (start < end and start <= hour < end)
            or (start > end and (hour >= start or hour < end))
            or (start == 0 and end == 24)
        ):
            matching.append(page)
    if matching:
        return matching[rotation_index % len(matching)]
    return enabled[rotation_index % len(enabled)]


class RenderScheduler:
    def __init__(self, store: ConfigStore) -> None:
        self.store = store
        self._lock = asyncio.Lock()
        self._task: Optional[asyncio.Task] = None
        self._stop_event = asyncio.Event()
        self._last_render_ts: float = 0.0
        self._last_data_render_ts: float = 0.0
        self._last_clock_minute: Optional[tuple[int, int]] = None
        self._last_market_tick_ts: float = 0.0
        self._last_weather_check_ts: float = 0.0
        self._last_ha_check_ts: float = 0.0
        self._last_hue_check_ts: float = 0.0
        self._last_cam_tick_ts: float = 0.0
        self._last_status_bar_check_ts: float = 0.0
        self._last_page_temps: dict[str, tuple] = {}
        self._last_ha_states: dict[str, tuple] = {}
        self._last_status_bar_snap: dict[str, tuple] = {}
        self._partial_flip_count: int = 0
        self._rotation_index: int = 0
        self._manual_page_id: Optional[str] = None
        self._manual_hold_until: Optional[float] = None
        self._scroll_offsets: dict[str, int] = {}
        self._photo_offsets: dict[str, int] = {}
        self._quote_offsets: dict[str, int] = {}
        self._ai_offsets: dict[str, int] = {}
        self._challenge_revealed: dict[str, bool] = {}
        self._overlay_data: Optional[dict] = None
        self._overlay_opened_ts: float = 0.0
        self._standby_active: bool = False
        self._standby_frozen_page_id: Optional[str] = None
        self._ha_pulses: dict[str, tuple[str, float]] = {}
        self._rendered_todo_hitboxes: dict[str, list[dict]] = {}
        self._suppress_png_render: bool = False
        self._preview_target_page_id: Optional[str] = None
        self._battery_save_stage: BatterySaveStage = "off"
        self._battery_save_manual: bool = False
        self._last_battery_check_ts: float = 0.0
        self._last_battery_percent: Optional[int] = None
        self._tablet_quiet_state: dict[str, bool] = {}
        self._tablet_reboot_date: dict[str, str] = {}
        self._last_charging: bool = False
        self.status = RenderStatus()
        self.push_hub = PushHub()
        self._ha_ws = HAWebSocketClient(
            get_config=self.store.load,
            get_watched_entities=self._get_active_ha_entities,
            on_entities_changed=self._on_ha_ws_entities_changed,
        )
        self._hue_sse = HueSSEManager(
            get_config=self.store.load,
            get_watched_resources=self._get_active_hue_resources,
            on_resources_changed=self._on_hue_sse_resources_changed,
            on_any_hue_event=lambda: invalidate_widget_cache({"philips_hue"}),
        )

    def _get_active_hue_resources(self) -> set[tuple[str, str]]:
        if self._standby_active or self._battery_save_stage == "critical":
            return set()
        config = self.store.load()
        if self._battery_save_stage == "low" and config.battery_save.pause_live_updates:
            return set()
        cur_id = self.current_target_page_id()
        page = next((p for p in config.pages if p.id == cur_id), None)
        return extract_page_hue_resources(page)

    async def _on_hue_sse_resources_changed(self, pairs: set[tuple[str, str]]) -> None:
        if self._active_overlay is not None or self._standby_active or self._battery_save_stage == "critical":
            return
        cur_id = self.current_target_page_id()
        if not cur_id:
            return
        logger.info("Hue SSE update for %s -> partial render", sorted(pairs))
        invalidate_widget_cache({"philips_hue"})
        await self.render_now(
            page_id=cur_id,
            advance_rotation=False,
            fresh=False,
            partial_refresh=True,
        )

    def notify_hue_config_changed(self) -> None:
        self._hue_sse.notify_config_changed()

    def _get_active_ha_entities(self) -> set[str]:
        if self._standby_active or self._battery_save_stage == "critical":
            return set()
        config = self.store.load()
        if self._battery_save_stage == "low" and config.battery_save.pause_live_updates:
            return set()
        cur_id = self.current_target_page_id()
        page = next((p for p in config.pages if p.id == cur_id), None)
        return extract_page_ha_entities(page)

    async def _on_ha_ws_entities_changed(self, entity_ids: set[str]) -> None:
        if self._active_overlay is not None or self._standby_active or self._battery_save_stage == "critical":
            return
        cur_id = self.current_target_page_id()
        if not cur_id:
            return
        logger.info("HA WebSocket state_changed for %s -> partial render", sorted(entity_ids))
        invalidate_widget_cache({"home_assistant"})
        await self.render_now(
            page_id=cur_id,
            advance_rotation=False,
            fresh=False,
            partial_refresh=True,
        )

    def notify_ha_config_changed(self) -> None:
        self._ha_ws.notify_config_changed()

    def notify_meta_updated(self, meta: dict) -> None:
        self.push_hub.publish_meta(meta)

    def get_battery_save_stage(self) -> BatterySaveStage:
        return self._battery_save_stage

    def is_battery_save_manual(self) -> bool:
        return self._battery_save_manual

    def get_active_ha_pulses(self) -> dict[str, str]:
        now_mono = asyncio.get_running_loop().time()
        expired = [k for k, (_, exp) in self._ha_pulses.items() if now_mono >= exp]
        for k in expired:
            self._ha_pulses.pop(k, None)
        return {k: lbl for k, (lbl, _) in self._ha_pulses.items()}

    @property
    def _active_overlay(self) -> Optional[dict]:
        return self._overlay_data

    @_active_overlay.setter
    def _active_overlay(self, value: Optional[dict]) -> None:
        self._overlay_data = value
        if value is None:
            self._overlay_opened_ts = 0.0
        else:
            try:
                self._overlay_opened_ts = asyncio.get_running_loop().time()
            except RuntimeError:
                self._overlay_opened_ts = time.monotonic()

    def get_active_overlay(self) -> Optional[dict]:
        return self._active_overlay

    def clear_overlay(self) -> None:
        self._active_overlay = None

    def get_photo_offsets(self, page_id: str) -> dict[str, int]:
        prefix = f"{page_id}:"
        return {
            k[len(prefix):]: v
            for k, v in self._photo_offsets.items()
            if k.startswith(prefix) and v > 0
        }

    def get_quote_offsets(self, page_id: str) -> dict[str, int]:
        prefix = f"{page_id}:"
        return {
            k[len(prefix):]: v
            for k, v in self._quote_offsets.items()
            if k.startswith(prefix) and v > 0
        }

    def get_ai_offsets(self, page_id: str) -> dict[str, int]:
        prefix = f"{page_id}:"
        return {
            k[len(prefix):]: v
            for k, v in self._ai_offsets.items()
            if k.startswith(prefix) and v > 0
        }

    def get_challenge_revealed(self, page_id: str) -> dict[str, bool]:
        prefix = f"{page_id}:"
        return {
            k[len(prefix):]: v
            for k, v in self._challenge_revealed.items()
            if k.startswith(prefix) and v
        }

    def get_scroll_offsets(self, page_id: str) -> dict[str, int]:
        prefix = f"{page_id}:"
        return {
            k[len(prefix):]: v
            for k, v in self._scroll_offsets.items()
            if k.startswith(prefix) and v > 0
        }

    def reset_scroll_offsets(self, page_id: Optional[str] = None) -> None:
        if page_id is None:
            self._scroll_offsets.clear()
        else:
            prefix = f"{page_id}:"
            for k in [k for k in self._scroll_offsets if k.startswith(prefix)]:
                del self._scroll_offsets[k]

    def set_manual_hold(self, page_id: str, hold_minutes: int, now_mono: Optional[float] = None) -> None:
        self._manual_page_id = page_id
        if hold_minutes < 0:
            self._manual_hold_until = float("inf")
        elif hold_minutes == 0:
            self._manual_hold_until = 0.0
        else:
            base = now_mono if now_mono is not None else asyncio.get_running_loop().time()
            self._manual_hold_until = base + (hold_minutes * 60.0)

    def clear_manual_hold(self) -> None:
        self._manual_page_id = None
        self._manual_hold_until = None

    def get_held_page_id(self, now_mono: Optional[float] = None) -> Optional[str]:
        if not self._manual_page_id or self._manual_hold_until is None:
            return None
        if self._manual_hold_until == float("inf"):
            return self._manual_page_id
        if self._manual_hold_until <= 0.0:
            return None
        cur = now_mono if now_mono is not None else asyncio.get_running_loop().time()
        if cur < self._manual_hold_until:
            return self._manual_page_id
        return None

    def current_target_page_id(self) -> Optional[str]:
        return self.get_held_page_id() or self.status.active_page_id

    def _base_url(self) -> str:
        host = os.environ.get("CLERE_HOST", "127.0.0.1")
        port = os.environ.get("CLERE_PORT", "8087")
        return f"http://{host}:{port}"

    async def render_now(
        self,
        page_id: Optional[str] = None,
        advance_rotation: bool = False,
        fresh: bool = True,
        clock_tick: bool = False,
        partial_refresh: bool = False,
    ) -> RenderStatus:
        async with self._lock:
            config = self.store.load()
            tz = ZoneInfo(config.schedule.timezone or "America/New_York")
            now_local = datetime.now(tz)
            self.status.is_quiet_hours = is_in_quiet_hours(config, now_local)

            page: Optional[PageConfig] = None
            if page_id:
                page = next((p for p in config.pages if p.id == page_id), None)
            if page is None and advance_rotation:
                held_id = self.get_held_page_id()
                if held_id:
                    page = next((p for p in config.pages if p.id == held_id and p.enabled), None)
                elif self._manual_page_id and self._manual_hold_until is not None and self._manual_hold_until <= 0.0:
                    self.clear_manual_hold()
            if page is None:
                page = select_active_page(config, now_local, self._rotation_index)
                if advance_rotation:
                    self._rotation_index += 1

            if page is None:
                self.status.last_error = "No dashboard pages configured."
                return self.status

            if advance_rotation:
                self._active_overlay = None

            if self._suppress_png_render:
                self._preview_target_page_id = page.id
                return self.status

            fresh_q = "1" if fresh else "0"
            render_url = f"{self._base_url()}/api/render-html/{page.id}?fresh={fresh_q}&overlay=1"
            try:
                eff_fl = effective_frontlight(config, now_local, battery_save_stage=self._battery_save_stage)
                cur_theme = self._resolve_theme(config, now_local)
                result = await render_page_to_png(
                    config,
                    page,
                    render_url=render_url,
                    effective_fl_intensity=eff_fl,
                    battery_save_stage=self._battery_save_stage,
                    clock_tick=clock_tick,
                    partial_refresh=partial_refresh,
                    save_thumb=(self._active_overlay is None),
                    thumb_theme=cur_theme,
                )
                now_mono = asyncio.get_running_loop().time()
                raw_gray = result.pop("raw_gray", None)
                if self._active_overlay is None and isinstance(result.get("todo_hitboxes"), list):
                    self._rendered_todo_hitboxes[page.id] = result["todo_hitboxes"]
                self._last_render_ts = now_mono
                self._last_clock_minute = (now_local.hour, now_local.minute)
                if fresh or advance_rotation or (not clock_tick and not partial_refresh):
                    self._last_data_render_ts = now_mono
                    self._last_market_tick_ts = now_mono
                    self._last_weather_check_ts = now_mono
                    self._last_ha_check_ts = now_mono
                    self._last_cam_tick_ts = now_mono
                    self._last_status_bar_check_ts = now_mono
                self.status = RenderStatus(
                    last_render_at=result["updated_at"],
                    active_page_id=page.id,
                    active_page_name=page.name,
                    image_hash=result["hash"],
                    image_bytes=result["image_bytes"],
                    last_error=None,
                    next_render_in_seconds=self._effective_interval_seconds(config, now_local),
                    is_quiet_hours=is_in_quiet_hours(config, now_local),
                    battery_save_stage=self._battery_save_stage,
                    battery_save_manual=self._battery_save_manual,
                    orientation=config.display.orientation,
                    theme=config.display.theme,
                )
                if isinstance(raw_gray, (bytes, bytearray)):
                    meta_push = {
                        k: v for k, v in result.items() if k not in ("image_bytes", "todo_hitboxes")
                    }
                    self.push_hub.publish_frame(
                        bytes(raw_gray),
                        config.display.width,
                        config.display.height,
                        meta_push,
                        partial_refresh=bool(partial_refresh or clock_tick),
                        force_full=not bool(partial_refresh or clock_tick),
                    )
            except Exception as exc:
                logger.exception("Render failed")
                self.status.last_error = str(exc)
            return self.status

    async def step_page(self, delta: int, *, partial_refresh: Optional[bool] = None) -> RenderStatus:
        config = self.store.load()
        enabled = [p for p in config.pages if p.enabled] or config.pages
        if not enabled:
            self.status.last_error = "No dashboard pages configured."
            return self.status
        cur_id = self.current_target_page_id()
        cur_idx = next((i for i, p in enumerate(enabled) if p.id == cur_id), 0)
        target = enabled[(cur_idx + delta) % len(enabled)]
        self._active_overlay = None
        self.reset_scroll_offsets()
        self.clear_manual_hold()
        use_partial = (
            partial_refresh
            if partial_refresh is not None
            else (self._next_flip_redraw(config) == "fast")
        )
        return await self.render_now(
            page_id=target.id,
            advance_rotation=False,
            fresh=False,
            partial_refresh=use_partial,
        )

    async def jump_watchface(
        self,
        target_page_id: Optional[str] = None,
        *,
        partial_refresh: Optional[bool] = None,
    ) -> RenderStatus:
        config = self.store.load()
        enabled = [p for p in config.pages if p.enabled] or config.pages
        if not enabled:
            self.status.last_error = "No dashboard pages configured."
            return self.status

        target: Optional[PageConfig] = None
        if target_page_id:
            target = next((p for p in config.pages if p.id == target_page_id), None)

        if target is None:
            def _is_watchface(p: PageConfig) -> bool:
                if "watchface" in p.name.lower() or "clock" in p.name.lower():
                    return True
                for w in p.widgets:
                    if w.type == "clock" and str(w.settings.get("style", "header")).lower() != "header":
                        return True
                return False

            target = next((p for p in enabled if _is_watchface(p)), enabled[0])

        self._active_overlay = None
        self.reset_scroll_offsets()
        self.clear_manual_hold()
        use_partial = (
            partial_refresh
            if partial_refresh is not None
            else (self._next_flip_redraw(config) == "fast")
        )
        return await self.render_now(
            page_id=target.id,
            advance_rotation=False,
            fresh=False,
            partial_refresh=use_partial,
        )

    async def scroll_widget(self, widget_id: str, direction: str = "next") -> RenderStatus:
        config = self.store.load()
        enabled = [p for p in config.pages if p.enabled] or config.pages
        if not enabled:
            self.status.last_error = "No dashboard pages configured."
            return self.status
        cur_id = self.current_target_page_id()
        page = next((p for p in enabled if p.id == cur_id), enabled[0])
        key = f"{page.id}:{widget_id}"
        cur = self._scroll_offsets.get(key, 0)
        if direction == "prev":
            self._scroll_offsets[key] = max(0, cur - 1)
        else:
            self._scroll_offsets[key] = cur + 1
        return await self.render_now(page_id=page.id, advance_rotation=False, fresh=False)

    @staticmethod
    def _resolve_theme(config: DashboardConfig, now_local: Optional[datetime] = None) -> str:
        t = str(config.display.theme or "light").lower()
        if t == "dark":
            return "dark"
        if t == "auto":
            dt = now_local or datetime.now(ZoneInfo(config.schedule.timezone or "America/New_York"))
            return "dark" if is_in_quiet_hours(config, dt) else "light"
        return "light"

    async def _build_page_picker_overlay(
        self,
        config: DashboardConfig,
        enabled: list[PageConfig],
        current_page_id: str,
        picker_page: int = 0,
    ) -> dict:
        cur_theme = self._resolve_theme(config)
        total_picker_pages = max(1, (len(enabled) + 3) // 4)
        p_idx = max(0, min(total_picker_pages - 1, int(picker_page)))
        slice_pages = enabled[p_idx * 4 : p_idx * 4 + 4]
        items: list[dict] = []
        for p in slice_pages:
            if not get_page_thumb_path(p.id, theme=cur_theme).exists():
                thumb_url = f"{self._base_url()}/api/render-html/{p.id}?fresh=0&overlay=0&theme={cur_theme}"
                await render_page_thumbnail(config, p, render_url=thumb_url, theme=cur_theme)
            items.append(
                {
                    "id": p.id,
                    "name": p.name,
                    "thumb_uri": get_page_thumb_data_uri(p.id, theme=cur_theme),
                    "is_current": p.id == current_page_id,
                    "widget_count": len(p.widgets),
                }
            )
        return {
            "type": "page_picker",
            "picker_page": p_idx,
            "total_picker_pages": total_picker_pages,
            "total_enabled": len(enabled),
            "current_page_id": current_page_id,
            "items": items,
        }

    def _next_flip_redraw(self, config: DashboardConfig) -> str:
        if not config.display.fast_page_flip:
            self._partial_flip_count = 0
            return "full"
        self._partial_flip_count += 1
        clean_n = int(config.display.clean_every_n_flips or 0)
        if clean_n > 0 and self._partial_flip_count >= clean_n:
            self._partial_flip_count = 0
            return "full"
        return "fast"

    async def _run_hot_action(
        self,
        action: GestureAction,
        config: DashboardConfig,
        page: PageConfig,
        *,
        slot: Optional[str] = None,
    ) -> dict:
        if action == "disabled":
            return {"handled": False, "redraw": "none"}
        if action == "open_settings":
            tz = ZoneInfo(config.schedule.timezone or "America/New_York")
            eff_fl = effective_frontlight(config, datetime.now(tz))
            self._active_overlay = {
                "type": "settings",
                "fl_intensity": eff_fl,
                "theme": config.display.theme,
            }
            await self.render_now(page_id=page.id, advance_rotation=False, fresh=False, partial_refresh=True)
            return {"handled": True, "redraw": "fast"}
        if action == "open_page_chooser":
            enabled = [p for p in config.pages if p.enabled] or config.pages
            cur_idx = next((i for i, p in enumerate(enabled) if p.id == page.id), 0)
            self._active_overlay = await self._build_page_picker_overlay(
                config, enabled, page.id, picker_page=(cur_idx // 4)
            )
            await self.render_now(
                page_id=page.id,
                advance_rotation=False,
                fresh=False,
                partial_refresh=True,
            )
            return {"handled": True, "redraw": "fast"}
        if action == "next_page":
            redraw = self._next_flip_redraw(config)
            await self.step_page(1, partial_refresh=(redraw == "fast"))
            return {"handled": True, "redraw": redraw}
        if action == "prev_page":
            redraw = self._next_flip_redraw(config)
            await self.step_page(-1, partial_refresh=(redraw == "fast"))
            return {"handled": True, "redraw": redraw}
        if action == "refresh":
            self._active_overlay = None
            self._partial_flip_count = 0
            await self.render_now(page_id=page.id, advance_rotation=False, fresh=True)
            return {"handled": True, "redraw": "full"}
        if action == "jump_watchface":
            redraw = self._next_flip_redraw(config)
            target_pid = (config.gestures.jump_page_targets or {}).get(slot or "") if slot else None
            await self.jump_watchface(target_page_id=target_pid or None, partial_refresh=(redraw == "fast"))
            return {"handled": True, "redraw": redraw}
        if action == "toggle_theme":
            order = ["auto", "light", "dark"]
            cur_t = config.display.theme
            nxt = order[(order.index(cur_t) + 1) % len(order)] if cur_t in order else "dark"
            config.display.theme = nxt
            for p in config.pages:
                p.theme = None
            self.store.save(config)
            await self.render_now(page_id=page.id, advance_rotation=False, fresh=False)
            return {"handled": True, "redraw": "full"}
        if action == "cycle_orientation":
            order = ["portrait", "landscape_cw", "landscape_ccw"]
            cur_o = config.display.orientation
            nxt = order[(order.index(cur_o) + 1) % len(order)] if cur_o in order else "landscape_cw"
            config.display.orientation = nxt
            self.store.save(config)
            self._partial_flip_count = 0
            await self.render_now(page_id=page.id, advance_rotation=False, fresh=False)
            return {"handled": True, "redraw": "full", "orientation": nxt}
        if action == "cycle_frontlight":
            steps = [0, 6, 12, 18, 24]
            cur = config.display.kindle_fl_intensity
            nxt = next((s for s in steps if s > cur), 0)
            config.display.kindle_fl_intensity = nxt
            self.store.save(config)
            override_cached_frontlight(config.display.kindle_ip, nxt)
            if self._page_shows_frontlight(page):
                await self.render_now(
                    page_id=page.id,
                    advance_rotation=False,
                    fresh=False,
                    partial_refresh=True,
                )
                return {"handled": True, "redraw": "fast", "fl_intensity": nxt}
            return {"handled": True, "redraw": "none", "fl_intensity": nxt}
        if action == "exit_dashboard":
            self._active_overlay = None
            return {"handled": True, "redraw": "none", "local_action": "exit"}
        return {"handled": False, "redraw": "none"}

    async def run_gesture_action(self, action: GestureAction, slot: Optional[str] = None) -> dict:
        config = self.store.load()
        enabled = [p for p in config.pages if p.enabled] or config.pages
        if not enabled:
            return {"handled": False, "redraw": "none"}
        cur_id = self.current_target_page_id()
        page = next((p for p in enabled if p.id == cur_id), enabled[0])
        return await self._run_hot_action(action, config, page, slot=slot)

    async def handle_tap(
        self,
        px: int,
        py: int,
        *,
        logical: bool = False,
        page_id: Optional[str] = None,
    ) -> dict:
        config = self.store.load()
        enabled = [p for p in config.pages if p.enabled] or config.pages
        if not enabled:
            return {"handled": False, "redraw": "none"}
        if page_id:
            page = next((p for p in config.pages if p.id == page_id), None) or enabled[0]
        else:
            cur_id = self.current_target_page_id()
            page = next((p for p in enabled if p.id == cur_id), enabled[0])

        if logical:
            lx, ly = float(px), float(py)
        else:
            lx, ly = phys_to_logical(px, py, config)
        if config.display.orientation in ("landscape_cw", "landscape_ccw"):
            width, height = config.display.height, config.display.width
        else:
            width, height = config.display.width, config.display.height

        # 1. Handle taps while an overlay is open
        if self._active_overlay:
            otype = self._active_overlay.get("type")
            if otype == "page_picker":
                p_idx = int(self._active_overlay.get("picker_page", 0))
                p_tot = max(1, int(self._active_overlay.get("total_picker_pages", 1)))
                has_pager = p_tot > 1
                # Top header bar (Close button on right, or tapping header closes picker)
                if ly <= 76:
                    self._active_overlay = None
                    await self.render_now(
                        page_id=page.id,
                        advance_rotation=False,
                        fresh=False,
                        partial_refresh=True,
                    )
                    logger.info("Tap (%d,%d) page_picker -> closed", px, py)
                    return {"handled": True, "redraw": "fast"}
                # Bottom pagination bar (Prev / Next when > 4 pages)
                if has_pager and ly >= height - 76:
                    next_idx = p_idx - 1 if lx < (width / 2.0) else p_idx + 1
                    if 0 <= next_idx < p_tot and next_idx != p_idx:
                        self._active_overlay = await self._build_page_picker_overlay(
                            config, enabled, page.id, picker_page=next_idx
                        )
                        await self.render_now(
                            page_id=page.id,
                            advance_rotation=False,
                            fresh=False,
                            partial_refresh=True,
                        )
                        logger.info("Tap (%d,%d) page_picker -> page %d/%d", px, py, next_idx + 1, p_tot)
                        return {"handled": True, "redraw": "fast"}
                    return {"handled": True, "redraw": "none"}
                # 2x2 Thumbnail Grid
                grid_top = 82.0
                grid_bot = (height - 82.0) if has_pager else (height - 16.0)
                col = 0 if lx < (width / 2.0) else 1
                row = 0 if ly < ((grid_top + grid_bot) / 2.0) else 1
                target_idx = p_idx * 4 + (row * 2 + col)
                if 0 <= target_idx < len(enabled):
                    target = enabled[target_idx]
                    self._active_overlay = None
                    self.reset_scroll_offsets()
                    self.set_manual_hold(target.id, config.gestures.manual_hold_minutes)
                    redraw = self._next_flip_redraw(config)
                    await self.render_now(
                        page_id=target.id,
                        advance_rotation=False,
                        fresh=False,
                        partial_refresh=(redraw == "fast"),
                    )
                    logger.info("Tap (%d,%d) page_picker -> selected page=%s", px, py, target.id)
                    return {"handled": True, "redraw": redraw}
                return {"handled": True, "redraw": "none"}
            if otype == "camera":
                # Refresh button sits just left of Close in the top-right header
                if ly <= 76 and (width - 285) <= lx <= (width - 130):
                    cam_wid = self._active_overlay.get("widget_id")
                    cam_w = next((w for w in page.widgets if w.id == cam_wid), None)
                    if cam_w is not None:
                        eid = str(cam_w.settings.get("entity_id", "") or "").strip()
                        clear_webrtc_cache(eid or None)
                        fresh_cam = await fetch_ha_camera(
                            cam_w.settings,
                            global_ha=config.home_assistant,
                            tz_name=config.schedule.timezone,
                            cell_w=12,
                            cell_h=12,
                            force_live=True,
                        )
                        if fresh_cam.get("data_uri"):
                            self._active_overlay["data_uri"] = fresh_cam["data_uri"]
                        if fresh_cam.get("captured_at"):
                            self._active_overlay["updated"] = fresh_cam["captured_at"]
                        await self.render_now(
                            page_id=page.id,
                            advance_rotation=False,
                            fresh=False,
                            partial_refresh=True,
                        )
                        logger.info("Tap (%d,%d) camera overlay -> refreshed live frame", px, py)
                        return {"handled": True, "redraw": "fast"}
                self._active_overlay = None
                await self.render_now(
                    page_id=page.id,
                    advance_rotation=False,
                    fresh=False,
                    partial_refresh=True,
                )
                logger.info("Tap (%d,%d) closed camera overlay", px, py)
                return {"handled": True, "redraw": "fast"}
            if otype == "ai_art_confirm":
                card_w = min(560.0, width - 56.0)
                card_h = 310.0
                cx1 = (width - card_w) / 2.0
                cy1 = (height - card_h) / 2.0
                cx2 = cx1 + card_w
                cy2 = cy1 + card_h
                rel_y = ly - cy1
                confirmed = (
                    cx1 <= lx <= cx2
                    and cy1 <= ly <= cy2
                    and rel_y >= card_h - 92
                    and lx >= (width / 2.0)
                )
                ov = dict(self._active_overlay)
                self._active_overlay = None
                if confirmed:
                    wid = str(ov.get("widget_id") or "")
                    target_w = next((w for w in page.widgets if w.id == wid), None)
                    if target_w is not None:
                        src_kind = str(target_w.settings.get("source", "ai_art") or "ai_art")
                        _, _, wp, hp = widget_rect_pct(target_w)
                        eff_cw = max(1, round(wp / 100.0 * 12))
                        eff_ch = max(1, round(hp / 100.0 * 16))
                        ar = "16:9" if eff_cw > eff_ch * 1.25 else ("3:4" if eff_ch > eff_cw * 1.1 else "1:1")
                        wx_ctx = ""
                        if src_kind == "ai_weather_art" and config.location is not None:
                            try:
                                wx = await fetch_weather(
                                    {
                                        "provider": "open-meteo",
                                        "location_name": config.location.location_name,
                                        "latitude": config.location.latitude,
                                        "longitude": config.location.longitude,
                                        "units": config.location.units,
                                        "forecast_days": 1,
                                    },
                                    tz_name=config.schedule.timezone,
                                )
                                if not wx.get("error"):
                                    wx_ctx = f"{wx.get('temp')}{wx.get('unit_sym')} {wx.get('condition')} in {wx.get('location')}"
                            except Exception:
                                pass

                        async def _on_art_done() -> None:
                            invalidate_widget_cache({"photo"})
                            if self.current_target_page_id() == page.id:
                                await self.render_now(page_id=page.id, advance_rotation=False, fresh=False, partial_refresh=True)

                        trigger_eink_art_job(
                            config.ai,
                            src_kind,
                            prompt=str(target_w.settings.get("ai_prompt", "") or ""),
                            weather_ctx=wx_ctx,
                            aspect_ratio=ar,
                            width=min(758, max(240, int(eff_cw * 72))),
                            height=min(1024, max(200, int(eff_ch * 72))),
                            dither=bool(target_w.settings.get("dither", True)),
                            tz_name=config.schedule.timezone,
                            page_id=page.id,
                            widget_id=target_w.id,
                            on_done=_on_art_done,
                        )
                        invalidate_widget_cache({"photo"})
                await self.render_now(page_id=page.id, advance_rotation=False, fresh=False, partial_refresh=True)
                logger.info("Tap (%d,%d) ai_art_confirm -> %s", px, py, "confirmed" if confirmed else "cancelled")
                return {"handled": True, "redraw": "fast"}
            if otype == "month_calendar":
                tz = ZoneInfo(config.schedule.timezone or "America/New_York")
                today = datetime.now(tz).date()
                yr = int(self._active_overlay.get("year") or today.year)
                mo = int(self._active_overlay.get("month") or today.month)
                card_w = min(700.0, width - 56.0)
                card_h = min(780.0, height * 0.84)
                cx1 = (width - card_w) / 2.0
                cy1 = (height - card_h) / 2.0
                cx2 = cx1 + card_w
                cy2 = cy1 + card_h
                # Tap outside modal -> dismiss
                if not (cx1 <= lx <= cx2 and cy1 <= ly <= cy2):
                    self._active_overlay = None
                    await self.render_now(page_id=page.id, advance_rotation=False, fresh=False, partial_refresh=True)
                    logger.info("Tap (%d,%d) outside month_calendar -> closed", px, py)
                    return {"handled": True, "redraw": "fast"}
                rel_y = ly - cy1
                # Modal header: Today button (left of Close when on another month) or Close
                if rel_y <= 68:
                    is_cur = (yr == today.year and mo == today.month)
                    if not is_cur and (cx2 - 220) <= lx <= (cx2 - 115):
                        self._active_overlay = {
                            "type": "month_calendar",
                            "year": today.year,
                            "month": today.month,
                            "today_iso": today.isoformat(),
                            "is_current_month": True,
                        }
                        await self.render_now(page_id=page.id, advance_rotation=False, fresh=False, partial_refresh=True)
                        return {"handled": True, "redraw": "fast"}
                    self._active_overlay = None
                    await self.render_now(page_id=page.id, advance_rotation=False, fresh=False, partial_refresh=True)
                    logger.info("Tap (%d,%d) closed month_calendar overlay", px, py)
                    return {"handled": True, "redraw": "fast"}
                # Bottom pager inside modal: Prev Month (left half) / Next Month (right half)
                if rel_y >= card_h - 78:
                    if lx < (width / 2.0):
                        mo -= 1
                        if mo < 1:
                            mo = 12
                            yr -= 1
                    else:
                        mo += 1
                        if mo > 12:
                            mo = 1
                            yr += 1
                    self._active_overlay = {
                        "type": "month_calendar",
                        "year": yr,
                        "month": mo,
                        "today_iso": today.isoformat(),
                        "is_current_month": (yr == today.year and mo == today.month),
                    }
                    await self.render_now(page_id=page.id, advance_rotation=False, fresh=False, partial_refresh=True)
                    logger.info("Tap (%d,%d) month_calendar -> %04d-%02d", px, py, yr, mo)
                    return {"handled": True, "redraw": "fast"}
                return {"handled": True, "redraw": "none"}
            if otype == "stock_detail":
                card_w = min(860.0, width - 48.0)
                ai_ok = bool(self._active_overlay.get("ai_configured", False))
                card_h = 620.0 if ai_ok else 460.0
                cx1 = (width - card_w) / 2.0
                cy1 = (height - card_h) / 2.0
                cx2 = cx1 + card_w
                cy2 = cy1 + card_h
                # Tap outside modal or top header -> close
                if not (cx1 <= lx <= cx2 and cy1 <= ly <= cy2) or (ly - cy1) <= 64:
                    self._active_overlay = None
                    await self.render_now(
                        page_id=page.id,
                        advance_rotation=False,
                        fresh=False,
                        partial_refresh=True,
                    )
                    logger.info("Tap (%d,%d) closed stock_detail overlay", px, py)
                    return {"handled": True, "redraw": "fast"}
                rel_x = max(0.0, min(0.999, (lx - cx1) / card_w))
                rel_y = ly - cy1
                # Timeframe tabs row (1D / 5D / 1M / 6M / 1Y) sits right below the 185px chart
                if 295 <= rel_y <= 385:
                    ranges = ["1d", "5d", "1mo", "6mo", "1y"]
                    new_rk = ranges[max(0, min(4, int(rel_x * 5)))]
                    sym = str(self._active_overlay.get("symbol") or "")
                    if sym and new_rk != self._active_overlay.get("range"):
                        det = await fetch_stock_detail(sym, range_key=new_rk, tz_name=config.schedule.timezone)
                        self._active_overlay["range"] = new_rk
                        self._active_overlay["detail"] = det
                        await self.render_now(
                            page_id=page.id,
                            advance_rotation=False,
                            fresh=False,
                            partial_refresh=True,
                        )
                        logger.info("Tap (%d,%d) stock_detail %s -> %s", px, py, sym, new_rk)
                        return {"handled": True, "redraw": "fast"}
                return {"handled": True, "redraw": "none"}
            if otype == "article":
                # Tap AI TL;DR button in modal header (top-right, left of Close)
                card_w = min(680.0, width - 56.0)
                cx2 = (width + card_w) / 2.0
                if (
                    self._active_overlay.get("ai_configured")
                    and not self._active_overlay.get("ai_bullets")
                    and (cx2 - 235) <= lx <= (cx2 - 105)
                    and ly <= (height * 0.42)
                ):
                    res = await summarize_news_article(
                        config.ai,
                        title=str(self._active_overlay.get("title") or ""),
                        url=str(self._active_overlay.get("url") or ""),
                        fallback_summary=str(self._active_overlay.get("summary") or ""),
                    )
                    if res.get("bullets"):
                        self._active_overlay["ai_bullets"] = res["bullets"]
                    if res.get("error"):
                        self._active_overlay["ai_error"] = res["error"]
                    await self.render_now(page_id=page.id, advance_rotation=False, fresh=False, partial_refresh=True)
                    logger.info("Tap (%d,%d) article -> AI TL;DR", px, py)
                    return {"handled": True, "redraw": "fast"}
                self._active_overlay = None
                await self.render_now(
                    page_id=page.id,
                    advance_rotation=False,
                    fresh=False,
                    partial_refresh=True,
                )
                logger.info("Tap (%d,%d) closed article overlay", px, py)
                return {"handled": True, "redraw": "fast"}
            if otype in ("calendar_event", "weather_detail"):
                self._active_overlay = None
                await self.render_now(
                    page_id=page.id,
                    advance_rotation=False,
                    fresh=False,
                    partial_refresh=True,
                )
                logger.info("Tap (%d,%d) closed %s overlay", px, py, otype)
                return {"handled": True, "redraw": "fast"}
            if otype == "settings":
                card_w = min(560.0, width - 56.0)
                card_h = 448.0
                cx1 = (width - card_w) / 2.0
                cy1 = (height - card_h) / 2.0
                cx2 = cx1 + card_w
                cy2 = cy1 + card_h
                # Tap outside modal -> dismiss
                if not (cx1 <= lx <= cx2 and cy1 <= ly <= cy2):
                    self._active_overlay = None
                    await self.render_now(page_id=page.id, advance_rotation=False, fresh=False)
                    logger.info("Tap (%d,%d) outside settings -> closed", px, py)
                    return {"handled": True, "redraw": "fast"}
                rel_x = max(0.0, min(0.999, (lx - cx1) / card_w))
                rel_y = ly - cy1
                # Header / Close button
                if rel_y < 68:
                    self._active_overlay = None
                    await self.render_now(page_id=page.id, advance_rotation=False, fresh=False)
                    logger.info("Tap (%d,%d) settings header -> closed", px, py)
                    return {"handled": True, "redraw": "fast"}
                # Row 1: Frontlight 0 / 25 / 50 / 75 / 100%
                if rel_y < 164:
                    idx = max(0, min(4, int(rel_x * 5)))
                    val = [0, 6, 12, 18, 24][idx]
                    config.display.kindle_fl_intensity = val
                    self.store.save(config)
                    override_cached_frontlight(config.display.kindle_ip, val)
                    self._active_overlay["fl_intensity"] = val
                    await self.render_now(
                        page_id=page.id,
                        advance_rotation=False,
                        fresh=False,
                        partial_refresh=True,
                    )
                    logger.info("Tap (%d,%d) settings frontlight=%d", px, py, val)
                    return {"handled": True, "redraw": "fast", "fl_intensity": val}
                # Row 2: Theme Light / Dark / Auto (global)
                if rel_y < 260:
                    idx = max(0, min(2, int(rel_x * 3)))
                    theme_val = ["light", "dark", "auto"][idx]
                    config.display.theme = theme_val
                    for p in config.pages:
                        p.theme = None
                    self.store.save(config)
                    self._active_overlay["theme"] = theme_val
                    await self.render_now(page_id=page.id, advance_rotation=False, fresh=False)
                    logger.info("Tap (%d,%d) settings global theme=%s", px, py, theme_val)
                    return {"handled": True, "redraw": "full"}
                # Row 3: Refresh Now | Deep Clean
                if rel_y < 354:
                    self._active_overlay = None
                    if rel_x < 0.5:
                        await self.render_now(page_id=page.id, advance_rotation=False, fresh=True)
                        logger.info("Tap (%d,%d) settings refresh", px, py)
                        return {"handled": True, "redraw": "full"}
                    await self.render_now(page_id=page.id, advance_rotation=False, fresh=False)
                    logger.info("Tap (%d,%d) settings deep_clean", px, py)
                    return {"handled": True, "redraw": "full", "local_action": "deep_clean"}
                # Row 4: Exit to Kindle UI
                self._active_overlay = None
                logger.info("Tap (%d,%d) settings exit", px, py)
                return {"handled": True, "redraw": "none", "local_action": "exit"}

        # 2. Configurable invisible hot-corners (92x92 logical px)
        corner = 92.0
        if lx <= corner and ly <= corner and config.gestures.hot_corner_tl != "disabled":
            return await self._run_hot_action(config.gestures.hot_corner_tl, config, page, slot="hot_corner_tl")
        if lx >= width - corner and ly <= corner and config.gestures.hot_corner_tr != "disabled":
            return await self._run_hot_action(config.gestures.hot_corner_tr, config, page, slot="hot_corner_tr")
        if lx <= corner and ly >= height - corner and config.gestures.hot_corner_bl != "disabled":
            return await self._run_hot_action(config.gestures.hot_corner_bl, config, page, slot="hot_corner_bl")
        if lx >= width - corner and ly >= height - corner and config.gestures.hot_corner_br != "disabled":
            return await self._run_hot_action(config.gestures.hot_corner_br, config, page, slot="hot_corner_br")

        # 2.5 Status Bar tap on page name / dots -> Open 2x2 Page Selector
        has_page_sb = bool(getattr(page, "status_bar", None) and page.status_bar.enabled)
        has_widget_sb = any(w.type == "status_bar" for w in page.widgets)
        has_sb_top = (has_page_sb and not has_widget_sb and page.status_bar.position != "bottom") or any(
            w.type == "status_bar" and str(w.settings.get("position", "top") or "top").lower() != "bottom"
            for w in page.widgets
        )
        has_sb_bot = (has_page_sb and not has_widget_sb and page.status_bar.position == "bottom") or any(
            w.type == "status_bar" and str(w.settings.get("position", "top") or "top").lower() == "bottom"
            for w in page.widgets
        )
        sb_style = (
            page.status_bar.style
            if (has_page_sb and not has_widget_sb)
            else next(
                (str(w.settings.get("style", "bar") or "bar") for w in page.widgets if w.type == "status_bar"),
                "bar",
            )
        )
        in_sb_y = (has_sb_top and ly <= 54.0) or (has_sb_bot and ly >= height - 54.0)
        in_sb_left = True if sb_style == "pill" else (lx <= width * 0.62)
        if in_sb_y and in_sb_left:
            cur_idx = next((i for i, p in enumerate(enabled) if p.id == page.id), 0)
            self._active_overlay = await self._build_page_picker_overlay(
                config, enabled, page.id, picker_page=(cur_idx // 4)
            )
            await self.render_now(
                page_id=page.id,
                advance_rotation=False,
                fresh=False,
                partial_refresh=True,
            )
            logger.info("Tap (%d,%d) status bar -> opened page_picker", px, py)
            return {"handled": True, "redraw": "fast"}
        if in_sb_y and not in_sb_left:
            logger.info("Tap (%d,%d) status bar right -> cycle frontlight", px, py)
            return await self._run_hot_action("cycle_frontlight", config, page)

        # 3. Interactive Widgets
        if not config.gestures.interactive_widgets:
            return {"handled": False, "redraw": "none"}

        pad = config.display.padding_px
        gap = config.display.gap_px
        sb_reserve = 46.0 + (gap / 2.0)
        pad_top = max(float(pad), sb_reserve) if has_sb_top else float(pad)
        pad_bottom = max(float(pad), sb_reserve) if has_sb_bot else float(pad)
        inner_w = max(100, width - 2 * pad)
        inner_h = max(100.0, height - pad_top - pad_bottom)

        # Check widgets from highest z_index down
        hit_widget = None
        hit_rect = None
        for w in sorted(page.widgets, key=lambda item: item.z_index, reverse=True):
            if w.type == "status_bar":
                continue
            xp, yp, wp, hp = widget_rect_pct(w)
            x1 = pad + (xp / 100.0) * inner_w
            y1 = pad_top + (yp / 100.0) * inner_h
            x2 = x1 + (wp / 100.0) * inner_w
            y2 = y1 + (hp / 100.0) * inner_h
            if x1 <= lx <= x2 and y1 <= ly <= y2:
                hit_widget = w
                hit_rect = (x1, y1, x2 - x1, y2 - y1)
                break

        if not hit_widget or not hit_rect:
            return {"handled": False, "redraw": "none"}

        wx, wy, ww, wh = hit_rect
        rel_x = lx - wx
        rel_y = ly - wy
        card_h = max(30, int(wh - gap))

        # Tappable pagination pill (‹ 1/3 ›) in top-right header of scrollable widgets
        if hit_widget.type in SCROLLABLE_WIDGET_TYPES and rel_y <= 42 and rel_x >= ww - 120:
            direction = "prev" if rel_x < ww - 60 else "next"
            await self.scroll_widget(hit_widget.id, direction=direction)
            return {"handled": True, "redraw": "fast"}

        # Tap Stocks / Crypto card -> open Stock Detail Modal (1D..1Y chart + stats + optional AI brief)
        if hit_widget.type == "stocks":
            raw_syms = hit_widget.settings.get("symbols") or ["SPY"]
            if isinstance(raw_syms, str):
                syms = [s.strip().upper() for s in raw_syms.replace("\n", ",").split(",") if s.strip()]
            else:
                syms = [str(s).strip().upper() for s in raw_syms if str(s).strip()]
            if syms:
                sym = syms[0]
                det = await fetch_stock_detail(sym, range_key="1d", tz_name=config.schedule.timezone)
                ai_ready = is_ai_configured(config.ai) and not det.get("error")
                job_id = f"stk-{asyncio.get_running_loop().time():.6f}"
                self._active_overlay = {
                    "type": "stock_detail",
                    "job_id": job_id,
                    "symbol": sym,
                    "range": "1d",
                    "detail": det,
                    "ai_configured": ai_ready,
                    "ai_loading": ai_ready,
                }
                await self.render_now(
                    page_id=page.id,
                    advance_rotation=False,
                    fresh=False,
                    partial_refresh=True,
                )
                if ai_ready:
                    async def _auto_stock_brief(
                        _cfg=config,
                        _pid=page.id,
                        _jid=job_id,
                        _det=dict(det),
                        _push=(not self._suppress_png_render),
                    ) -> None:
                        try:
                            sym_s = str(_det.get("symbol") or "")
                            name_s = str(_det.get("name") or "")
                            news_items = await fetch_stock_news(sym_s, name_s)
                            res = await summarize_stock_brief(
                                _cfg.ai,
                                symbol=sym_s,
                                name=name_s,
                                price=float(_det.get("price") or 0.0),
                                pct=float(_det.get("pct") or 0.0),
                                delta=float(_det.get("delta") or 0.0),
                                prev_close=_det.get("prev_close"),
                                day_low=_det.get("day_low"),
                                day_high=_det.get("day_high"),
                                low_52w=_det.get("low_52w"),
                                high_52w=_det.get("high_52w"),
                                volume=_det.get("volume"),
                                news=news_items,
                            )
                        except Exception as exc:
                            res = {"error": str(exc)}
                        ov = self._active_overlay
                        if not ov or ov.get("type") != "stock_detail" or ov.get("job_id") != _jid:
                            return
                        ov["ai_loading"] = False
                        if res.get("bullets"):
                            ov["ai_bullets"] = res["bullets"]
                        if res.get("error"):
                            ov["ai_error"] = res["error"]
                        if _push:
                            await self.render_now(
                                page_id=_pid,
                                advance_rotation=False,
                                fresh=False,
                                partial_refresh=True,
                            )
                            try:
                                await run_kindle_action(_cfg.display.kindle_ip, "fast_refresh")
                            except Exception:
                                logger.debug("Best-effort Kindle fast_refresh after stock AI brief skipped")

                    asyncio.create_task(_auto_stock_brief())
                logger.info("Tap (%d,%d) opened stock_detail for %s", px, py, sym)
                return {"handled": True, "redraw": "fast", "ai_loading": ai_ready}

        # Tap Headline in News/RSS -> open Article Summary Reader overlay
        if hit_widget.type == "feeds":
            data = await _fetch_widget_data(hit_widget, config.schedule.timezone, bypass_cache=False)
            items = data.get("items") or []
            if items:
                has_title = bool(hit_widget.title.strip())
                card_w = max(40, int(ww - gap))
                eff_scale = compute_effective_scale(hit_widget, card_w, card_h)
                cur_off = self._scroll_offsets.get(f"{page.id}:{hit_widget.id}", 0)
                sliced, _, _ = _paginate_feed_items(
                    items, card_w, card_h, has_title, cur_off, eff_scale
                )
                body_top = 36 if has_title else 12
                if sliced and rel_y >= body_top:
                    y_acc = float(body_top)
                    chosen = sliced[-1]
                    for it in sliced:
                        y_acc += _feed_item_height_px(it, card_w, eff_scale)
                        if rel_y <= y_acc:
                            chosen = it
                            break
                    ai_ready = is_ai_configured(config.ai)
                    job_id = f"art-{asyncio.get_running_loop().time():.6f}"
                    art_title = chosen.get("title") or ""
                    art_url = chosen.get("link") or ""
                    art_summary = chosen.get("summary") or "No article summary included in this RSS feed."
                    self._active_overlay = {
                        "type": "article",
                        "job_id": job_id,
                        "source": chosen.get("source") or hit_widget.title or "Headline",
                        "title": art_title,
                        "summary": art_summary,
                        "url": art_url,
                        "ai_configured": ai_ready,
                        "ai_loading": ai_ready,
                    }
                    await self.render_now(
                        page_id=page.id,
                        advance_rotation=False,
                        fresh=False,
                        partial_refresh=True,
                    )
                    if ai_ready:
                        async def _auto_tldr(
                            _cfg=config,
                            _pid=page.id,
                            _jid=job_id,
                            _t=art_title,
                            _u=art_url,
                            _s=art_summary,
                            _push=(not self._suppress_png_render),
                        ) -> None:
                            try:
                                res = await summarize_news_article(
                                    _cfg.ai,
                                    title=_t,
                                    url=_u,
                                    fallback_summary=_s,
                                )
                            except Exception as exc:
                                res = {"error": str(exc)}
                            ov = self._active_overlay
                            if not ov or ov.get("type") != "article" or ov.get("job_id") != _jid:
                                return
                            ov["ai_loading"] = False
                            if res.get("bullets"):
                                ov["ai_bullets"] = res["bullets"]
                            if res.get("error"):
                                ov["ai_error"] = res["error"]
                            if _push:
                                await self.render_now(
                                    page_id=_pid,
                                    advance_rotation=False,
                                    fresh=False,
                                    partial_refresh=True,
                                )
                                try:
                                    await run_kindle_action(_cfg.display.kindle_ip, "fast_refresh")
                                except Exception:
                                    logger.debug("Best-effort Kindle fast_refresh after AI TL;DR skipped")

                        asyncio.create_task(_auto_tldr())
                    return {"handled": True, "redraw": "fast", "ai_loading": ai_ready}

        # Tap Local To-Do -> toggle checked/unchecked and persist to config.json
        if hit_widget.type == "todos":
            items_list = hit_widget.settings.get("items")
            if isinstance(items_list, list) and items_list and hit_widget.settings.get("source", "local") == "local":
                abs_idx: Optional[int] = None
                # 1. Prefer exact DOM bounding boxes captured from Chromium (accounts for auto-scaling, wrapping, align_v)
                cached_boxes = [
                    b for b in (self._rendered_todo_hitboxes.get(page.id) or [])
                    if b.get("wid") == hit_widget.id and isinstance(b.get("idx"), int)
                ]
                if cached_boxes:
                    best_dist = 1e9
                    for b in cached_boxes:
                        top = float(b.get("top", 0.0))
                        bot = float(b.get("bottom", 0.0))
                        if top <= ly <= bot:
                            abs_idx = int(b["idx"])
                            break
                        dist = min(abs(ly - top), abs(ly - bot))
                        if dist < best_dist and dist <= 24.0:
                            best_dist = dist
                            abs_idx = int(b["idx"])
                else:
                    # 2. Fallback analytical layout matching html_builder.py (_compute_todo_auto_scale + _paginate_todo_items)
                    has_title = bool(hit_widget.title.strip())
                    cur_off = self._scroll_offsets.get(f"{page.id}:{hit_widget.id}", 0)
                    card_w = max(40, int(ww - gap))
                    compact = card_h < 130 or card_w < 190
                    norm_items = [
                        {
                            "text": str(it.get("text", "") if isinstance(it, dict) else it).strip(),
                            "done": bool(it.get("done", False)) if isinstance(it, dict) else False,
                            "due": str(it.get("due", "")).strip() if isinstance(it, dict) else "",
                            "_raw_idx": i,
                        }
                        for i, it in enumerate(items_list)
                        if (isinstance(it, str) and it.strip())
                        or (isinstance(it, dict) and str(it.get("text", "")).strip())
                    ]
                    eff_scale = compute_effective_scale(hit_widget, card_w, card_h)
                    is_auto = bool(hit_widget.auto_scale) and abs(float(hit_widget.font_scale) - 1.0) <= 0.01
                    if is_auto and norm_items:
                        eff_scale = _compute_todo_auto_scale(
                            norm_items,
                            card_w,
                            card_h,
                            has_title=has_title,
                            bordered=hit_widget.show_border,
                            compact=compact,
                            fallback_scale=eff_scale,
                        )
                    page_items, _, tot_pg = _paginate_todo_items(
                        norm_items,
                        card_w,
                        card_h,
                        has_title=has_title,
                        scroll_offset=cur_off,
                        eff_scale=eff_scale,
                        bordered=hit_widget.show_border,
                        compact=compact,
                    )
                    if page_items:
                        eff_has_title = has_title or tot_pg > 1
                        text_col_w, usable_h, font_px, line_h, gap_px = _todo_layout_metrics(
                            card_w,
                            card_h,
                            has_title=eff_has_title,
                            scale=eff_scale,
                            bordered=hit_widget.show_border,
                            compact=compact,
                        )
                        pad_top_card = (9.0 if compact else 12.0) if hit_widget.show_border else 2.0
                        title_h = (22.0 if compact else 30.0) if eff_has_title else 0.0
                        row_heights = [
                            _todo_item_height_px(it, text_col_w, font_px, line_h) for it in page_items
                        ]
                        total_rows_h = sum(row_heights) + max(0, len(row_heights) - 1) * gap_px
                        body_top = pad_top_card + title_h
                        if hit_widget.align_v == "center" and usable_h > total_rows_h:
                            body_top += (usable_h - total_rows_h) * 0.5
                        elif hit_widget.align_v == "bottom" and usable_h > total_rows_h:
                            body_top += (usable_h - total_rows_h)
                        if rel_y >= body_top - 8.0:
                            y_acc = body_top
                            chosen = page_items[-1]
                            for it, rh in zip(page_items, row_heights):
                                if rel_y <= y_acc + rh + (gap_px * 0.5):
                                    chosen = it
                                    break
                                y_acc += rh + gap_px
                            abs_idx = int(chosen["_raw_idx"])

                if abs_idx is not None and 0 <= abs_idx < len(items_list):
                    if isinstance(items_list[abs_idx], dict):
                        items_list[abs_idx]["done"] = not bool(items_list[abs_idx].get("done", False))
                    elif isinstance(items_list[abs_idx], str):
                        items_list[abs_idx] = {"text": items_list[abs_idx], "done": True, "due": ""}
                    self.store.save(config)
                    await self.render_now(page_id=page.id, advance_rotation=False, fresh=False)
                    return {"handled": True, "redraw": "fast"}

        # Tap Date card -> open full-screen interactive Month Calendar
        if hit_widget.type == "date":
            tz = ZoneInfo(config.schedule.timezone or "America/New_York")
            today = datetime.now(tz).date()
            self._active_overlay = {
                "type": "month_calendar",
                "year": today.year,
                "month": today.month,
                "today_iso": today.isoformat(),
                "is_current_month": True,
            }
            await self.render_now(page_id=page.id, advance_rotation=False, fresh=False, partial_refresh=True)
            return {"handled": True, "redraw": "fast"}

        # Tap Photo / Artwork widget -> cycle to next photo (or open confirmation modal for AI art)
        if hit_widget.type == "photo":
            src_kind = str(hit_widget.settings.get("source", "uploaded") or "uploaded")
            if src_kind in ("ai_art", "ai_weather_art", "ai_comic"):
                from .fetchers.gemini_ai import get_eink_art_cached
                _, _, wp, hp = widget_rect_pct(hit_widget)
                eff_cw = max(1, round(wp / 100.0 * 12))
                eff_ch = max(1, round(hp / 100.0 * 16))
                ar = "16:9" if eff_cw > eff_ch * 1.25 else ("3:4" if eff_ch > eff_cw * 1.1 else "1:1")
                cached = get_eink_art_cached(
                    config.ai,
                    src_kind,
                    prompt=str(hit_widget.settings.get("ai_prompt", "") or ""),
                    aspect_ratio=ar,
                )
                self._active_overlay = {
                    "type": "ai_art_confirm",
                    "page_id": page.id,
                    "widget_id": hit_widget.id,
                    "source": src_kind,
                    "prompt": str(hit_widget.settings.get("ai_prompt", "") or ""),
                    "has_cached": bool(cached.get("data_uri")),
                }
                await self.render_now(page_id=page.id, advance_rotation=False, fresh=False, partial_refresh=True)
                return {"handled": True, "redraw": "fast"}
            key = f"{page.id}:{hit_widget.id}"
            self._photo_offsets[key] = self._photo_offsets.get(key, 0) + 1
            await self.render_now(page_id=page.id, advance_rotation=False, fresh=False, partial_refresh=True)
            return {"handled": True, "redraw": "fast"}

        # Tap Quote / Joke / AI Challenge widget
        if hit_widget.type == "quote" and str(hit_widget.settings.get("mode", "quotes")) != "custom":
            key = f"{page.id}:{hit_widget.id}"
            q_mode = str(hit_widget.settings.get("mode", "quotes") or "quotes")
            if q_mode in ("ai_trivia", "ai_riddle"):
                if not self._challenge_revealed.get(key, False):
                    self._challenge_revealed[key] = True
                else:
                    self._challenge_revealed[key] = False
                    self._quote_offsets[key] = self._quote_offsets.get(key, 0) + 1
            else:
                self._quote_offsets[key] = self._quote_offsets.get(key, 0) + 1
            await self.render_now(page_id=page.id, advance_rotation=False, fresh=False, partial_refresh=True)
            return {"handled": True, "redraw": "fast"}

        # Tap AI Briefing / AI Custom Prompt -> generate a fresh response
        if hit_widget.type in ("ai_briefing", "ai_prompt"):
            key = f"{page.id}:{hit_widget.id}"
            self._ai_offsets[key] = self._ai_offsets.get(key, 0) + 1
            await self.render_now(page_id=page.id, advance_rotation=False, fresh=False, partial_refresh=True)
            return {"handled": True, "redraw": "fast"}

        # Tap HA Camera -> open full-screen viewer with current snapshot + Refresh button
        if hit_widget.type == "ha_camera":
            cam_data = await _fetch_widget_data(
                hit_widget,
                config.schedule.timezone,
                offline_mock=False,
                bypass_cache=False,
                global_location=config.location,
                global_ha=config.home_assistant,
                kindle_ip=config.display.kindle_ip,
            )
            self._active_overlay = {
                "type": "camera",
                "widget_id": hit_widget.id,
                "title": hit_widget.title.strip() or cam_data.get("entity_id") or "Camera",
                "updated": cam_data.get("captured_at") or "",
                "data_uri": cam_data.get("data_uri") or "",
            }
            await self.render_now(page_id=page.id, advance_rotation=False, fresh=False, partial_refresh=True)
            return {"handled": True, "redraw": "fast"}

        # Tap Calendar event -> open Event Details reader popup
        if hit_widget.type == "calendar":
            cal_data = await _fetch_widget_data(
                hit_widget,
                config.schedule.timezone,
                offline_mock=False,
                bypass_cache=False,
                global_location=config.location,
            )
            events = cal_data.get("events") or []
            if events:
                has_title = bool(hit_widget.title.strip())
                cur_off = self._scroll_offsets.get(f"{page.id}:{hit_widget.id}", 0)
                page_events, _, _ = _paginate_items(
                    events, card_h, 30, has_title, cur_off, hit_widget.font_scale
                )
                body_top = 42.0 if has_title else 12.0
                if page_events and rel_y >= body_top:
                    row_h = max(24.0, (card_h - body_top) / max(1, len(page_events)))
                    ev_idx = max(0, min(len(page_events) - 1, int((rel_y - body_top) // row_h)))
                    ev = page_events[ev_idx]
                    self._active_overlay = {
                        "type": "calendar_event",
                        "day": ev.get("day") or "",
                        "time": ev.get("time") or "",
                        "end_time": ev.get("end_time") or "",
                        "summary": ev.get("summary") or "Untitled Event",
                        "location": ev.get("location") or "",
                        "description": ev.get("description") or "",
                    }
                    await self.render_now(page_id=page.id, advance_rotation=False, fresh=False, partial_refresh=True)
                    return {"handled": True, "redraw": "fast"}

        # Tap Weather / Hourly Weather -> open expanded 7-Day Weather popup
        if hit_widget.type in ("weather", "hourly_weather"):
            wx_settings = dict(hit_widget.settings)
            override_loc = bool(wx_settings.get("override_location", False)) or (
                wx_settings.get("use_global_location") is False
            )
            if not override_loc and config.location is not None:
                wx_settings["location_name"] = config.location.location_name
                wx_settings["latitude"] = config.location.latitude
                wx_settings["longitude"] = config.location.longitude
                wx_settings["units"] = config.location.units
            wx_settings["forecast_days"] = 7
            wx_data = await fetch_weather(wx_settings, tz_name=config.schedule.timezone)
            if not wx_data.get("error"):
                self._active_overlay = {
                    "type": "weather_detail",
                    **wx_data,
                }
                await self.render_now(page_id=page.id, advance_rotation=False, fresh=False, partial_refresh=True)
                return {"handled": True, "redraw": "fast"}

        # Tap Habit row -> toggle today's completion in config.json
        if hit_widget.type == "habits":
            habits = hit_widget.settings.get("habits")
            if isinstance(habits, list) and habits:
                has_title = bool(hit_widget.title.strip())
                body_top = int(round((66 if has_title else 32) * max(1.0, hit_widget.font_scale * 0.85)))
                row_h = max(22, int(round(28 * hit_widget.font_scale)))
                if rel_y >= body_top:
                    idx = max(0, min(len(habits) - 1, int((rel_y - body_top) // row_h)))
                    if isinstance(habits[idx], dict):
                        tz = ZoneInfo(config.schedule.timezone or "America/New_York")
                        today_iso = datetime.now(tz).date().isoformat()
                        dates = [str(x) for x in (habits[idx].get("dates") or [])]
                        if today_iso in dates:
                            dates = [d for d in dates if d != today_iso]
                        else:
                            dates.append(today_iso)
                        habits[idx]["dates"] = dates[-60:]
                        self.store.save(config)
                        await self.render_now(page_id=page.id, advance_rotation=False, fresh=False)
                        return {"handled": True, "redraw": "fast"}

        # Tap Home Assistant entity (hero / 2-col tiles / list) -> toggle light/switch/scene/lock/media
        if hit_widget.type == "home_assistant":
            ents = hit_widget.settings.get("entities")
            if isinstance(ents, list) and ents:
                has_title = bool(hit_widget.title.strip())
                body_top = 38.0 if has_title else 10.0
                card_w_px = max(80.0, hit_rect[2] - hit_rect[0])
                card_h_px = max(60.0, hit_rect[3] - hit_rect[1])
                ha_mode = resolve_ha_layout(hit_widget, len(ents), int(card_w_px))
                idx: Optional[int] = None
                if ha_mode == "hero":
                    idx = 0
                elif ha_mode == "tiles":
                    if rel_y >= body_top:
                        num_rows = max(1, (len(ents) + 1) // 2)
                        tile_h = max(24.0, (card_h_px - body_top - 10.0) / num_rows)
                        row_i = max(0, min(num_rows - 1, int((rel_y - body_top) // tile_h)))
                        col_i = 0 if rel_x < (card_w_px / 2.0) else 1
                        cand = row_i * 2 + col_i
                        if cand < len(ents):
                            idx = cand
                else:
                    row_h = max(24.0, 30.0 * max(0.85, hit_widget.font_scale))
                    if rel_y >= body_top:
                        idx = max(0, min(len(ents) - 1, int((rel_y - body_top) // row_h)))
                if idx is not None:
                    item = ents[idx]
                    eid = str(item.get("entity_id", "") if isinstance(item, dict) else item).strip()
                    if eid and await toggle_home_assistant_entity(
                        hit_widget.settings,
                        eid,
                        global_ha=config.home_assistant,
                    ):
                        domain = eid.split(".", 1)[0] if "." in eid else ""
                        if domain in ("scene", "script", "button", "input_button"):
                            pulse_lbl = {"scene": "Activated", "script": "Triggered", "button": "Pressed", "input_button": "Pressed"}[domain]
                            now_m = asyncio.get_running_loop().time()
                            self._ha_pulses[eid] = (pulse_lbl, now_m + 3.0)
                            await self.render_now(page_id=page.id, advance_rotation=False, fresh=False, partial_refresh=True)

                            async def _release_pulse(pid: str, target_eid: str) -> None:
                                await asyncio.sleep(1.1)
                                self._ha_pulses.pop(target_eid, None)
                                invalidate_widget_cache({"home_assistant"})
                                await self.render_now(page_id=pid, advance_rotation=False, fresh=False, partial_refresh=True)

                            asyncio.create_task(_release_pulse(page.id, eid))
                            return {"handled": True, "redraw": "fast", "settle_sec": 2}
                        await asyncio.sleep(0.25)
                        invalidate_widget_cache({"home_assistant"})
                        await self.render_now(page_id=page.id, advance_rotation=False, fresh=False, partial_refresh=True)
                        return {"handled": True, "redraw": "fast"}

        # Tap Philips Hue item (hero / 2-col tiles / list) -> toggle light/room/zone/plug/master or recall scene
        if hit_widget.type == "philips_hue":
            h_items = hit_widget.settings.get("items")
            if isinstance(h_items, list) and h_items:
                has_title = bool(hit_widget.title.strip())
                body_top = 38.0 if has_title else 10.0
                card_w_px = max(80.0, hit_rect[2] - hit_rect[0])
                card_h_px = max(60.0, hit_rect[3] - hit_rect[1])
                hue_mode = resolve_ha_layout(hit_widget, len(h_items), int(card_w_px))
                idx = None
                if hue_mode == "hero":
                    idx = 0
                elif hue_mode == "tiles":
                    if rel_y >= body_top:
                        num_rows = max(1, (len(h_items) + 1) // 2)
                        tile_h = max(24.0, (card_h_px - body_top - 10.0) / num_rows)
                        row_i = max(0, min(num_rows - 1, int((rel_y - body_top) // tile_h)))
                        col_i = 0 if rel_x < (card_w_px / 2.0) else 1
                        cand = row_i * 2 + col_i
                        if cand < len(h_items):
                            idx = cand
                else:
                    row_h = max(24.0, 30.0 * max(0.85, hit_widget.font_scale))
                    if rel_y >= body_top:
                        idx = max(0, min(len(h_items) - 1, int((rel_y - body_top) // row_h)))
                if idx is not None:
                    item = h_items[idx]
                    iid = str(item.get("item_id", "") if isinstance(item, dict) else item).strip()
                    _bid, kind, _rid = parse_hue_item_id(iid)
                    if iid and kind not in ("motion", "temperature", "light_level", "contact", "battery"):
                        ok, _updated = await control_hue_resource(
                            iid,
                            {"action": "activate_scene" if kind == "scene" else "toggle"},
                            global_hue=config.philips_hue,
                            global_location=config.location,
                        )
                        if ok:
                            if kind == "scene":
                                now_m = asyncio.get_running_loop().time()
                                self._ha_pulses[iid] = ("Activated", now_m + 3.0)
                                await self.render_now(page_id=page.id, advance_rotation=False, fresh=False, partial_refresh=True)

                                async def _release_hue_pulse(pid: str, target_iid: str) -> None:
                                    await asyncio.sleep(1.1)
                                    self._ha_pulses.pop(target_iid, None)
                                    invalidate_widget_cache({"philips_hue"})
                                    await self.render_now(page_id=pid, advance_rotation=False, fresh=False, partial_refresh=True)

                                asyncio.create_task(_release_hue_pulse(page.id, iid))
                                return {"handled": True, "redraw": "fast", "settle_sec": 2}
                            await asyncio.sleep(0.2)
                            invalidate_widget_cache({"philips_hue"})
                            await self.render_now(page_id=page.id, advance_rotation=False, fresh=False, partial_refresh=True)
                            return {"handled": True, "redraw": "fast"}

        return {"handled": False, "redraw": "none"}

    async def handle_preview_tap(
        self,
        lx: int,
        ly: int,
        page_id: Optional[str] = None,
        todo_hitboxes: Optional[list[dict]] = None,
    ) -> dict:
        """Emulate a Kindle tap in the Studio Designer without overwriting clere.png."""
        prev_manual_id = self._manual_page_id
        prev_manual_until = self._manual_hold_until
        self._preview_target_page_id = page_id
        self._suppress_png_render = True
        try:
            if page_id:
                self._manual_page_id = page_id
                self._manual_hold_until = float("inf")
            if isinstance(todo_hitboxes, list) and todo_hitboxes:
                target_pid = page_id or self.current_target_page_id()
                if target_pid:
                    self._rendered_todo_hitboxes[target_pid] = todo_hitboxes
            res = await self.handle_tap(lx, ly, logical=True, page_id=page_id)
            target_id = self._preview_target_page_id or page_id or self.current_target_page_id()
            ov = self._active_overlay
            return {
                **res,
                "active_page_id": target_id,
                "has_overlay": ov is not None,
                "overlay_type": ov.get("type") if isinstance(ov, dict) else None,
            }
        finally:
            self._suppress_png_render = False
            self._preview_target_page_id = None
            self._manual_page_id = prev_manual_id
            self._manual_hold_until = prev_manual_until

    async def set_standby(self, enabled: bool, fl_intensity: Optional[int] = None) -> dict:
        config = self.store.load()
        cur_id = self.current_target_page_id()
        cur_page = next((p for p in config.pages if p.id == cur_id), None)
        if enabled:
            self._standby_active = True
            self._active_overlay = None
            override_cached_frontlight(config.display.kindle_ip, 0)
            target = (config.display.standby_page_id or "").strip()
            if target == "__frontlight_only__":
                self._standby_active = False
                self._standby_frozen_page_id = None
                sb_refresh = False
                if cur_page and self._page_shows_frontlight(cur_page):
                    await self.render_now(
                        page_id=cur_page.id,
                        advance_rotation=False,
                        fresh=False,
                        partial_refresh=True,
                    )
                    sb_refresh = True
                return {"standby": True, "mode": "fl_only", "redraw": "fl_only", "sb_refresh": sb_refresh}
            if target == "__blank_white__":
                self._standby_frozen_page_id = None
                return {"standby": True, "mode": "blank_white", "redraw": "blank_white"}
            if target and any(p.id == target for p in config.pages):
                self._standby_frozen_page_id = target
                await self.render_now(page_id=target, advance_rotation=False, fresh=False)
                return {"standby": True, "mode": "page", "page_id": target, "redraw": "full"}
            self._standby_frozen_page_id = cur_id
            sb_refresh = False
            if cur_page and self._page_shows_frontlight(cur_page):
                await self.render_now(
                    page_id=cur_page.id,
                    advance_rotation=False,
                    fresh=False,
                    partial_refresh=True,
                )
                sb_refresh = True
            return {"standby": True, "mode": "keep", "redraw": "none", "sb_refresh": sb_refresh}
        self._standby_active = False
        self._standby_frozen_page_id = None
        if fl_intensity is not None:
            restored_fl = max(0, min(24, int(fl_intensity)))
        else:
            tz = ZoneInfo(config.schedule.timezone or "America/New_York")
            restored_fl = effective_frontlight(config, datetime.now(tz))
        override_cached_frontlight(config.display.kindle_ip, restored_fl)
        sb_refresh = bool(cur_page and self._page_shows_frontlight(cur_page))
        await self.render_now(
            page_id=cur_id,
            advance_rotation=False,
            fresh=False,
            partial_refresh=True,
        )
        return {"standby": False, "mode": "active", "redraw": "fast", "sb_refresh": sb_refresh}

    def _effective_interval_seconds(self, config: DashboardConfig, now_local: datetime) -> int:
        if is_in_quiet_hours(config, now_local):
            base = max(60, config.schedule.quiet_hours.interval_minutes * 60)
        else:
            base = max(60, config.schedule.interval_minutes * 60)
        if self._battery_save_stage == "low":
            return max(base, config.battery_save.interval_minutes * 60)
        return base

    def get_status(self) -> RenderStatus:
        config = self.store.load()
        tz = ZoneInfo(config.schedule.timezone or "America/New_York")
        now_local = datetime.now(tz)
        interval = self._effective_interval_seconds(config, now_local)
        self.status.is_quiet_hours = is_in_quiet_hours(config, now_local)
        self.status.battery_save_stage = self._battery_save_stage
        self.status.battery_save_manual = self._battery_save_manual
        self.status.orientation = config.display.orientation
        self.status.theme = config.display.theme
        if self._last_render_ts > 0:
            elapsed = asyncio.get_running_loop().time() - self._last_render_ts
            self.status.next_render_in_seconds = max(0, int(interval - elapsed))
        else:
            self.status.next_render_in_seconds = 0
        return self.status

    async def _apply_battery_save_transition(
        self,
        config: DashboardConfig,
        now_local: datetime,
        new_stage: BatterySaveStage,
    ) -> bool:
        prev_stage = self._battery_save_stage
        if new_stage == prev_stage:
            return False
        self._battery_save_stage = new_stage
        self.status.battery_save_stage = new_stage
        self.status.battery_save_manual = self._battery_save_manual
        logger.info(
            "Battery save stage changed: %s -> %s (batt=%s%%, charging=%s, manual=%s)",
            prev_stage,
            new_stage,
            self._last_battery_percent,
            self._last_charging,
            self._battery_save_manual,
        )
        if new_stage == "critical":
            self._active_overlay = {
                "type": "battery_critical",
                "battery_percent": self._last_battery_percent,
                "entered_at": now_local.strftime("%-I:%M %p"),
            }
        elif self._active_overlay and self._active_overlay.get("type") == "battery_critical":
            self._active_overlay = None

        eff_fl = effective_frontlight(config, now_local, battery_save_stage=new_stage)
        override_cached_frontlight(config.display.kindle_ip, eff_fl)
        try:
            await run_kindle_action(config.display.kindle_ip, "frontlight", value=eff_fl)
        except Exception:
            logger.debug("Best-effort frontlight update during battery save transition skipped")
        return True

    async def _check_battery_save(
        self,
        config: DashboardConfig,
        now_local: datetime,
        *,
        force_refresh: bool = False,
        ignore_hysteresis: bool = False,
    ) -> bool:
        try:
            data = await get_cached_kindle_status(config.display.kindle_ip, force_refresh=force_refresh)
        except Exception:
            logger.debug("Battery save telemetry check skipped")
            return False
        if not data.get("reachable"):
            return False
        return await self._process_battery_telemetry(
            config,
            now_local,
            data,
            ignore_hysteresis=ignore_hysteresis,
        )

    async def _process_battery_telemetry(
        self,
        config: DashboardConfig,
        now_local: datetime,
        data: dict,
        *,
        ignore_hysteresis: bool = False,
    ) -> bool:
        if not data.get("reachable"):
            return False
        prev_charging = self._last_charging
        self._last_battery_percent = data.get("battery_percent")
        self._last_charging = bool(data.get("charging"))
        # Plugging in USB power immediately clears manual eco override as well
        if self._last_charging and not prev_charging and self._battery_save_manual:
            self._battery_save_manual = False
        eval_stage: BatterySaveStage = "off" if ignore_hysteresis else self._battery_save_stage
        new_stage = evaluate_battery_save_stage(
            config.battery_save,
            self._last_battery_percent,
            self._last_charging,
            current_stage=eval_stage,
            manual_override=self._battery_save_manual,
        )
        return await self._apply_battery_save_transition(config, now_local, new_stage)

    async def ingest_kindle_telemetry(self, data: dict) -> bool:
        """Feed live telemetry (e.g. from /api/device/status) into battery save immediately."""
        if not data or not data.get("reachable"):
            return False
        config = self.store.load()
        tz = ZoneInfo(config.schedule.timezone or "America/New_York")
        now_local = datetime.now(tz)
        changed = await self._process_battery_telemetry(config, now_local, data)
        if changed:
            cur_id = self.current_target_page_id()
            await self.render_now(
                page_id=cur_id,
                advance_rotation=False,
                fresh=False,
                partial_refresh=(self._battery_save_stage != "critical"),
            )
            try:
                await run_kindle_action(
                    config.display.kindle_ip,
                    "refresh" if self._battery_save_stage == "critical" else "fast_refresh",
                )
            except Exception:
                logger.debug("Best-effort Kindle refresh after telemetry ingest skipped")
        return changed

    async def reevaluate_battery_save_from_config(self, config: Optional[DashboardConfig] = None) -> dict:
        """Re-evaluate battery save stage immediately after user edits battery_save thresholds."""
        cfg = config or self.store.load()
        tz = ZoneInfo(cfg.schedule.timezone or "America/New_York")
        now_local = datetime.now(tz)
        changed = await self._check_battery_save(
            cfg,
            now_local,
            force_refresh=False,
            ignore_hysteresis=True,
        )
        if changed:
            cur_id = self.current_target_page_id()
            await self.render_now(
                page_id=cur_id,
                advance_rotation=False,
                fresh=False,
                partial_refresh=(self._battery_save_stage != "critical"),
            )
            try:
                await run_kindle_action(
                    cfg.display.kindle_ip,
                    "refresh" if self._battery_save_stage == "critical" else "fast_refresh",
                )
            except Exception:
                logger.debug("Best-effort Kindle refresh after config battery save re-eval skipped")
        return {
            "battery_save_stage": self._battery_save_stage,
            "battery_save_manual": self._battery_save_manual,
            "changed": changed,
        }

    async def set_battery_save_manual(self, enabled: bool) -> dict:
        config = self.store.load()
        tz = ZoneInfo(config.schedule.timezone or "America/New_York")
        now_local = datetime.now(tz)
        self._battery_save_manual = bool(enabled)
        new_stage = evaluate_battery_save_stage(
            config.battery_save,
            self._last_battery_percent,
            self._last_charging,
            current_stage=self._battery_save_stage,
            manual_override=self._battery_save_manual,
        )
        changed = await self._apply_battery_save_transition(config, now_local, new_stage)
        cur_id = self.current_target_page_id()
        if changed or True:
            await self.render_now(
                page_id=cur_id,
                advance_rotation=False,
                fresh=False,
                partial_refresh=(new_stage != "critical"),
            )
            try:
                await run_kindle_action(
                    config.display.kindle_ip,
                    "fast_refresh" if new_stage != "critical" else "refresh",
                )
            except Exception:
                logger.debug("Best-effort Kindle refresh after manual battery save toggle skipped")
        return {
            "battery_save_stage": self._battery_save_stage,
            "battery_save_manual": self._battery_save_manual,
        }

    async def handle_battery_resume(self) -> dict:
        config = self.store.load()
        tz = ZoneInfo(config.schedule.timezone or "America/New_York")
        now_local = datetime.now(tz)
        # Explicit USB plug-in resume always exits eco mode immediately (including manual override)
        self._battery_save_manual = False
        changed = await self._check_battery_save(config, now_local, force_refresh=True, ignore_hysteresis=True)
        if not changed and self._battery_save_stage != "off":
            # Kindle explicitly signaled USB plug-in even if SSH probe raced
            self._last_charging = True
            new_stage = evaluate_battery_save_stage(
                config.battery_save,
                self._last_battery_percent,
                True,
                current_stage="off",
                manual_override=False,
            )
            changed = await self._apply_battery_save_transition(config, now_local, new_stage)
        cur_id = self.current_target_page_id()
        await self.render_now(page_id=cur_id, advance_rotation=False, fresh=True)
        return {
            "battery_save_stage": self._battery_save_stage,
            "battery_save_manual": self._battery_save_manual,
            "changed": changed,
        }

    async def _check_weather_temp_changed(
        self,
        config: DashboardConfig,
        page: PageConfig,
        tz_name: str,
    ) -> bool:
        weather_widgets = [w for w in page.widgets if w.type in ("weather", "hourly_weather")]
        if not weather_widgets:
            return False
        temps: list[Optional[int]] = []
        for w in weather_widgets:
            try:
                data = await _fetch_widget_data(
                    w,
                    tz_name=tz_name,
                    offline_mock=False,
                    bypass_cache=True,
                    global_location=config.location,
                )
                if w.type == "weather" and data.get("temp_now") is not None:
                    temps.append(round(float(data["temp_now"])))
                elif w.type == "hourly_weather":
                    pts = data.get("points") or []
                    if pts and pts[0].get("temp") is not None:
                        temps.append(round(float(pts[0]["temp"])))
            except Exception:
                logger.debug("Weather temp check skipped for widget %s", w.id)
        if not temps:
            return False
        snap = tuple(temps)
        prev = self._last_page_temps.get(page.id)
        self._last_page_temps[page.id] = snap
        return prev is not None and snap != prev

    async def _check_ha_states_changed(
        self,
        config: DashboardConfig,
        page: PageConfig,
        tz_name: str,
    ) -> bool:
        ha_widgets = [w for w in page.widgets if w.type == "home_assistant"]
        if not ha_widgets:
            return False
        states: list[tuple[str, str]] = []
        for w in ha_widgets:
            try:
                data = await _fetch_widget_data(
                    w,
                    tz_name=tz_name,
                    offline_mock=False,
                    bypass_cache=True,
                    global_location=config.location,
                    global_ha=config.home_assistant,
                )
                for e in data.get("entities") or []:
                    states.append((str(e.get("entity_id", "")), str(e.get("raw_state", ""))))
            except Exception:
                logger.debug("HA state check skipped for widget %s", w.id)
        if not states:
            return False
        snap = tuple(states)
        prev = self._last_ha_states.get(page.id)
        self._last_ha_states[page.id] = snap
        return prev is not None and snap != prev

    @staticmethod
    def _page_has_status_bar(page: PageConfig) -> bool:
        sb = getattr(page, "status_bar", None)
        if sb and sb.enabled:
            return True
        return any(w.type in ("status_bar", "battery") for w in page.widgets)

    @staticmethod
    def _page_shows_frontlight(page: PageConfig) -> bool:
        sb = getattr(page, "status_bar", None)
        if sb and sb.enabled and sb.show_frontlight:
            return True
        return any(
            w.type == "status_bar" and bool(w.settings.get("show_frontlight", True))
            for w in page.widgets
        )

    @staticmethod
    def _status_bar_fingerprint(
        config: DashboardConfig,
        page: PageConfig,
        data: dict,
    ) -> tuple:
        show_batt = False
        show_wifi = False
        show_fl = False
        sb = getattr(page, "status_bar", None)
        if sb and sb.enabled:
            show_batt = show_batt or bool(sb.show_battery)
            show_wifi = show_wifi or bool(sb.show_wifi)
            show_fl = show_fl or bool(sb.show_frontlight)
        for w in page.widgets:
            if w.type == "status_bar":
                show_batt = show_batt or bool(w.settings.get("show_battery", True))
                show_wifi = show_wifi or bool(w.settings.get("show_wifi", True))
                show_fl = show_fl or bool(w.settings.get("show_frontlight", True))
            elif w.type == "battery":
                show_batt = True
        parts: list = []
        if show_batt:
            parts.append(("batt", data.get("battery_percent"), bool(data.get("charging"))))
        if show_wifi:
            parts.append(("wifi", wifi_signal_to_bars(data.get("wifi_signal_dbm"))))
        if show_fl:
            fl_raw = data.get("fl_intensity")
            if fl_raw is None:
                fl_raw = config.display.kindle_fl_intensity
            fl_pct = round(max(0, min(24, int(fl_raw))) / 24.0 * 100)
            parts.append(("fl", fl_pct))
        return tuple(parts)

    async def _check_status_bar_changed(
        self,
        config: DashboardConfig,
        page: PageConfig,
    ) -> bool:
        if not self._page_has_status_bar(page):
            return False
        try:
            data = await get_cached_kindle_status(config.display.kindle_ip, force_refresh=True)
        except Exception:
            logger.debug("Status bar telemetry check skipped")
            return False
        if not data.get("reachable"):
            return False
        snap = self._status_bar_fingerprint(config, page, data)
        if not snap:
            return False
        prev = self._last_status_bar_snap.get(page.id)
        self._last_status_bar_snap[page.id] = snap
        return prev is not None and snap != prev

    async def sync_tablet_quiet_hours(self, config: DashboardConfig, now_local: datetime) -> None:
        """Apply per-tablet quiet-hours dimming/sleep/blackout transitions via TabletHub."""
        for dev in config.devices:
            if dev.kind != "tablet" or not dev.enabled or not dev.android_kiosk.enabled:
                continue
            ak, _ = resolve_effective_android_kiosk(dev, config)
            qmode = ak.quiet_mode
            if qmode == "off":
                self._tablet_quiet_state.pop(dev.id, None)
                continue
            if not tablet_hub.is_connected(dev.id):
                continue
            in_quiet = is_tablet_in_quiet_hours(config, dev, now_local)
            prev_quiet = self._tablet_quiet_state.get(dev.id)
            if prev_quiet is in_quiet:
                continue
            try:
                if in_quiet:
                    if qmode == "dim":
                        await tablet_hub.run_action(
                            dev.id,
                            "display.brightness",
                            {"value": dev.android_kiosk.quiet_brightness},
                        )
                    elif qmode == "screen_off":
                        await tablet_hub.run_action(dev.id, "screen.off", {})
                    elif qmode == "blackout":
                        await tablet_hub.run_action(
                            dev.id,
                            "display.brightness",
                            {"value": dev.android_kiosk.quiet_brightness},
                        )
                        await tablet_hub.run_action(dev.id, "display.blackout", {"enabled": True})
                else:
                    if qmode == "blackout":
                        await tablet_hub.run_action(dev.id, "display.blackout", {"enabled": False})
                    if dev.android_kiosk.auto_brightness:
                        await tablet_hub.run_action(
                            dev.id,
                            "display.auto_brightness",
                            {"enabled": True},
                        )
                    else:
                        await tablet_hub.run_action(
                            dev.id,
                            "display.brightness",
                            {"value": dev.android_kiosk.day_brightness},
                        )
                    await tablet_hub.run_action(dev.id, "screen.on", {})
                self._tablet_quiet_state[dev.id] = in_quiet
                logger.info("Tablet '%s' quiet hours -> %s (mode=%s)", dev.id, in_quiet, qmode)
            except Exception as exc:
                logger.warning("Tablet '%s' quiet hours transition failed: %s", dev.id, exc)

    async def sync_tablet_scheduled_reboots(self, config: DashboardConfig, now_local: datetime) -> None:
        """Trigger opt-in scheduled Device Owner reboots at most once per calendar date."""
        today_key = now_local.strftime("%Y-%m-%d")
        for dev in config.devices:
            if dev.kind != "tablet" or not dev.enabled or not dev.android_kiosk.enabled:
                continue
            ak, _ = resolve_effective_android_kiosk(dev, config)
            if ak.reboot_schedule == "off":
                continue
            if now_local.hour != int(ak.reboot_hour):
                continue
            if ak.reboot_schedule == "weekly" and now_local.weekday() != int(ak.reboot_weekday):
                continue
            if self._tablet_reboot_date.get(dev.id) == today_key:
                continue
            if not tablet_hub.is_connected(dev.id):
                continue
            st = tablet_hub.get_status(dev.id)
            if not st.get("is_device_owner"):
                continue
            try:
                self._tablet_reboot_date[dev.id] = today_key
                await tablet_hub.run_action(dev.id, "system.reboot", {}, timeout=8.0)
                logger.info("Triggered scheduled %s reboot for tablet %s", ak.reboot_schedule, dev.id)
            except Exception as exc:
                logger.warning("Scheduled reboot failed for tablet %s: %s", dev.id, exc)

    async def _loop(self) -> None:
        # Small startup delay so uvicorn is accepting connections before first screenshot
        await asyncio.sleep(3.0)
        while not self._stop_event.is_set():
            try:
                config = self.store.load()
                tz_name = config.schedule.timezone or "America/New_York"
                tz = ZoneInfo(tz_name)
                now_local = datetime.now(tz)
                interval = self._effective_interval_seconds(config, now_local)
                now_mono = asyncio.get_running_loop().time()
                cur_hm = (now_local.hour, now_local.minute)

                await self.sync_tablet_quiet_hours(config, now_local)
                await self.sync_tablet_scheduled_reboots(config, now_local)

                # Auto-dismiss idle Kindle overlays (Page Switcher, Settings, Modals) after 150s
                if (
                    self._active_overlay is not None
                    and self._overlay_opened_ts > 0.0
                    and (now_mono - self._overlay_opened_ts) >= 150.0
                ):
                    logger.info(
                        "Auto-dismissing idle Kindle overlay (%s) after 150s",
                        self._active_overlay.get("type"),
                    )
                    self._active_overlay = None
                    cur_id = self.current_target_page_id()
                    if cur_id:
                        await self.render_now(
                            page_id=cur_id,
                            advance_rotation=False,
                            fresh=False,
                            partial_refresh=True,
                        )

                # Periodic Battery Save telemetry check (every 30s while in Stage 1, 120s otherwise)
                batt_check_every = 30.0 if self._battery_save_stage == "low" else 120.0
                if (
                    (config.battery_save.enabled or self._battery_save_stage != "off")
                    and (now_mono - self._last_battery_check_ts) >= batt_check_every
                ):
                    self._last_battery_check_ts = now_mono
                    if await self._check_battery_save(config, now_local, force_refresh=True):
                        cur_id = self.current_target_page_id()
                        await self.render_now(
                            page_id=cur_id,
                            advance_rotation=False,
                            fresh=False,
                            partial_refresh=(self._battery_save_stage != "critical"),
                        )
                        try:
                            await run_kindle_action(
                                config.display.kindle_ip,
                                "refresh" if self._battery_save_stage == "critical" else "fast_refresh",
                            )
                        except Exception:
                            logger.debug("Kindle push after battery save transition skipped")

                if self._battery_save_stage == "critical":
                    # Stage 2: Kindle Wi-Fi is off; wait for USB plug-in or periodic wake check
                    pass
                elif self._standby_active:
                    # Keep clocks accurate every minute even during soft standby (Keep Current Page or Standby Page)
                    if self._standby_frozen_page_id:
                        st_page = next((p for p in config.pages if p.id == self._standby_frozen_page_id), None)
                        if st_page:
                            if cur_hm != self._last_clock_minute and (
                                (getattr(st_page, "status_bar", None) and st_page.status_bar.enabled and st_page.status_bar.show_clock)
                                or any(
                                    w.type == "clock" or (w.type == "status_bar" and w.settings.get("show_clock", True))
                                    for w in st_page.widgets
                                )
                            ):
                                if self._page_has_status_bar(st_page):
                                    self._last_status_bar_check_ts = now_mono
                                    await self._check_status_bar_changed(config, st_page)
                                await self.render_now(
                                    page_id=st_page.id,
                                    advance_rotation=False,
                                    fresh=False,
                                    clock_tick=True,
                                    partial_refresh=True,
                                )
                            elif (now_mono - self._last_status_bar_check_ts) >= 60.0 and self._page_has_status_bar(st_page):
                                self._last_status_bar_check_ts = now_mono
                                if await self._check_status_bar_changed(config, st_page):
                                    await self.render_now(
                                        page_id=st_page.id,
                                        advance_rotation=False,
                                        fresh=False,
                                        partial_refresh=True,
                                    )
                            elif (now_mono - self._last_weather_check_ts) >= 300.0 and any(
                                w.type in ("weather", "hourly_weather") for w in st_page.widgets
                            ):
                                self._last_weather_check_ts = now_mono
                                if await self._check_weather_temp_changed(config, st_page, tz_name):
                                    await self.render_now(
                                        page_id=st_page.id,
                                        advance_rotation=False,
                                        fresh=False,
                                        partial_refresh=True,
                                    )
                elif self._active_overlay is None:
                    cur_id = self.current_target_page_id()
                    cur_page = next((p for p in config.pages if p.id == cur_id), None)

                    if self._last_data_render_ts == 0.0 or (now_mono - self._last_data_render_ts) >= interval:
                        # Scheduled full data refresh (use fast partial flip on rotation if enabled)
                        is_rotate = (
                            self._last_data_render_ts > 0.0
                            and config.display.fast_page_flip
                        )
                        use_partial = is_rotate and (self._next_flip_redraw(config) == "fast")
                        await self.render_now(
                            advance_rotation=True,
                            fresh=True,
                            clock_tick=False,
                            partial_refresh=use_partial,
                        )
                    elif cur_page is not None and not (
                        self._battery_save_stage == "low" and config.battery_save.pause_live_updates
                    ):
                        did_partial = False
                        # 1. Live-aware Stocks ticker (every 2 min during US market hours or 24/7 crypto)
                        if (now_mono - self._last_market_tick_ts) >= 120.0 and page_has_live_market(cur_page, now_local):
                            self._last_market_tick_ts = now_mono
                            invalidate_widget_cache({"stocks"})
                            await self.render_now(
                                page_id=cur_page.id,
                                advance_rotation=False,
                                fresh=False,
                                partial_refresh=True,
                            )
                            did_partial = True
                        # 2. Live Home Assistant state-change check (fallback polling only when HA WS is disconnected)
                        ha_sec = int(config.home_assistant.live_refresh_seconds or 0)
                        if (
                            not did_partial
                            and not self._ha_ws.is_connected
                            and ha_sec > 0
                            and (now_mono - self._last_ha_check_ts) >= ha_sec
                            and any(w.type == "home_assistant" for w in cur_page.widgets)
                        ):
                            self._last_ha_check_ts = now_mono
                            if await self._check_ha_states_changed(config, cur_page, tz_name):
                                await self.render_now(
                                    page_id=cur_page.id,
                                    advance_rotation=False,
                                    fresh=False,
                                    partial_refresh=True,
                                )
                                did_partial = True
                        # 2a. Live Philips Hue fallback polling (only when a referenced bridge's SSE is disconnected)
                        hue_sec = int(config.philips_hue.live_refresh_seconds or 0)
                        if (
                            not did_partial
                            and hue_sec > 0
                            and (now_mono - self._last_hue_check_ts) >= hue_sec
                            and any(w.type == "philips_hue" for w in cur_page.widgets)
                        ):
                            watched_hue = extract_page_hue_resources(cur_page)
                            needed_bids = {bid for bid, _ in watched_hue}
                            if any(not self._hue_sse.is_bridge_connected(b) for b in needed_bids):
                                self._last_hue_check_ts = now_mono
                                invalidate_widget_cache({"philips_hue"})
                                await self.render_now(
                                    page_id=cur_page.id,
                                    advance_rotation=False,
                                    fresh=False,
                                    partial_refresh=True,
                                )
                                did_partial = True
                        # 2b. Periodic HA Camera snapshot refresh (smooth partial update)
                        cam_secs = [
                            int(w.settings.get("refresh_seconds", 120) or 0)
                            for w in cur_page.widgets
                            if w.type == "ha_camera" and int(w.settings.get("refresh_seconds", 120) or 0) > 0
                        ]
                        if not did_partial and cam_secs and (now_mono - self._last_cam_tick_ts) >= min(cam_secs):
                            self._last_cam_tick_ts = now_mono
                            invalidate_widget_cache({"ha_camera"})
                            await self.render_now(
                                page_id=cur_page.id,
                                advance_rotation=False,
                                fresh=False,
                                partial_refresh=True,
                            )
                            did_partial = True
                        # 3. Weather temperature-change check (every 5 min; only renders if temp actually changed)
                        if not did_partial and (now_mono - self._last_weather_check_ts) >= 300.0 and any(
                            w.type in ("weather", "hourly_weather") for w in cur_page.widgets
                        ):
                            self._last_weather_check_ts = now_mono
                            if await self._check_weather_temp_changed(config, cur_page, tz_name):
                                await self.render_now(
                                    page_id=cur_page.id,
                                    advance_rotation=False,
                                    fresh=False,
                                    partial_refresh=True,
                                )
                                did_partial = True
                        # 4. 1-minute clock tick (also piggybacks fresh status bar telemetry)
                        if not did_partial and cur_hm != self._last_clock_minute and (
                            (getattr(cur_page, "status_bar", None) and cur_page.status_bar.enabled and cur_page.status_bar.show_clock)
                            or any(
                                w.type == "clock" or (w.type == "status_bar" and w.settings.get("show_clock", True))
                                for w in cur_page.widgets
                            )
                        ):
                            if self._page_has_status_bar(cur_page):
                                self._last_status_bar_check_ts = now_mono
                                await self._check_status_bar_changed(config, cur_page)
                            await self.render_now(
                                page_id=cur_page.id,
                                advance_rotation=False,
                                fresh=False,
                                clock_tick=True,
                                partial_refresh=True,
                            )
                            did_partial = True
                        # 5. Live Status Bar telemetry check (battery %, charging, Wi-Fi bars, frontlight %)
                        if not did_partial and (now_mono - self._last_status_bar_check_ts) >= 60.0 and self._page_has_status_bar(cur_page):
                            self._last_status_bar_check_ts = now_mono
                            if await self._check_status_bar_changed(config, cur_page):
                                await self.render_now(
                                    page_id=cur_page.id,
                                    advance_rotation=False,
                                    fresh=False,
                                    partial_refresh=True,
                                )
                                did_partial = True
            except Exception:
                logger.exception("Scheduler loop iteration error")
            wait_sec = 5.0
            try:
                cfg_w = self.store.load()
                if not (
                    self._battery_save_stage == "critical"
                    or (self._battery_save_stage == "low" and cfg_w.battery_save.pause_live_updates)
                ):
                    target_pid = (
                        self._standby_frozen_page_id
                        if self._standby_active
                        else self.current_target_page_id()
                    )
                    target_pg = next((p for p in cfg_w.pages if p.id == target_pid), None)
                    if target_pg is not None and (
                        (
                            getattr(target_pg, "status_bar", None)
                            and target_pg.status_bar.enabled
                            and target_pg.status_bar.show_clock
                        )
                        or any(
                            w.type == "clock" or (w.type == "status_bar" and w.settings.get("show_clock", True))
                            for w in target_pg.widgets
                        )
                    ):
                        tz_w = ZoneInfo(cfg_w.schedule.timezone or "America/New_York")
                        now_w = datetime.now(tz_w)
                        secs_to_min = 60.0 - (now_w.second + now_w.microsecond / 1_000_000.0) + 0.05
                        wait_sec = max(0.05, min(5.0, secs_to_min))
            except Exception:
                wait_sec = 5.0
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=wait_sec)
            except asyncio.TimeoutError:
                pass

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop_event.clear()
            self._task = asyncio.create_task(self._loop())
        self._ha_ws.start()
        self._hue_sse.start()

    async def stop(self) -> None:
        self._stop_event.set()
        self.push_hub.close_all()
        await self._ha_ws.stop()
        await self._hue_sse.stop()
        if self._task:
            try:
                await asyncio.wait_for(self._task, timeout=5.0)
            except asyncio.TimeoutError:
                self._task.cancel()
