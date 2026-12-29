from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import io
import json
import logging
import os
import secrets
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Deque, Dict, List, Optional, Protocol

import segno

from .kindle_control import wifi_signal_to_bars
from .schemas import AndroidKioskConfig, DashboardConfig, DeviceProfile, MdmPolicy

logger = logging.getLogger("clere.tablet_hub")

PROTOCOL_VERSION = 1

# Namespaced command registry (dot-namespaced for forward extensibility)
COMMAND_ALIASES: Dict[str, str] = {
    "screen_on": "screen.on",
    "screen_off": "screen.off",
    "brightness": "display.brightness",
    "set_brightness": "display.brightness",
    "auto_brightness": "display.auto_brightness",
    "blackout": "display.blackout",
    "blackout_on": "display.blackout",
    "blackout_off": "display.blackout",
    "launch_app": "app.launch",
    "list_apps": "app.list",
    "refresh_apps": "app.list",
    "to_foreground": "app.foreground",
    "reload": "browser.reload",
    "screenshot": "device.screenshot",
    "get_screenshot": "device.screenshot",
    "reboot": "system.reboot",
    "ota_update": "system.ota",
    "sync_policy": "policy.sync",
    "set_volume": "audio.volume",
    "volume": "audio.volume",
    "mute": "audio.mute",
    "logs": "device.logs",
}

KNOWN_COMMANDS = frozenset({
    "screen.on",
    "screen.off",
    "display.brightness",
    "display.auto_brightness",
    "display.blackout",
    "audio.volume",
    "audio.mute",
    "media.control",
    "app.launch",
    "app.list",
    "app.foreground",
    "app.install",
    "browser.reload",
    "device.screenshot",
    "device.logs",
    "system.reboot",
    "system.ota",
    "system.wipe",
    "policy.sync",
    "input.tap",
    "input.swipe",
    "input.key",
    "input.text",
    "stream.start",
    "stream.stop",
})

ANDROID_PACKAGE_NAME = "com.clere.kiosk"
ANDROID_ADMIN_RECEIVER = f"{ANDROID_PACKAGE_NAME}/.ClereDeviceAdminReceiver"
ANDROID_ACCESSIBILITY_SERVICE = f"{ANDROID_PACKAGE_NAME}/{ANDROID_PACKAGE_NAME}.ClereAccessibilityService"
ADB_ACCESSIBILITY_CMD = (
    f"adb shell settings put secure enabled_accessibility_services {ANDROID_ACCESSIBILITY_SERVICE}"
    " && adb shell settings put secure accessibility_enabled 1"
)
ADB_PROJECT_MEDIA_CMD = f"adb shell appops set {ANDROID_PACKAGE_NAME} PROJECT_MEDIA allow"


def get_server_cert_sha256() -> str:
    """Return optional opt-in LAN TLS SHA-256 pin from CLERE_TLS_CERT_SHA256 (empty if unset)."""
    raw = os.environ.get("CLERE_TLS_CERT_SHA256", "").strip()
    if not raw:
        return ""
    cleaned = "".join(ch for ch in raw.lower() if ch in "0123456789abcdef")
    return cleaned if len(cleaned) == 64 else ""

EventCallback = Callable[[str, str, Dict[str, Any]], Awaitable[None]]


class TabletDriver(Protocol):
    """Pluggable tablet control driver interface (AndroidAgentHub, future ADB/Fully drivers)."""

    def get_status(self, device_id: str) -> Dict[str, Any]: ...
    async def list_apps(self, device_id: str, *, refresh: bool = False) -> List[Dict[str, str]]: ...
    async def run_action(
        self,
        device_id: str,
        command: str,
        params: Optional[Dict[str, Any]] = None,
        *,
        timeout: float = 10.0,
    ) -> Dict[str, Any]: ...
    async def get_screenshot(self, device_id: str, *, timeout: float = 12.0) -> bytes: ...
    async def sync_policy(self, device_id: str, policy: Dict[str, Any]) -> Dict[str, Any]: ...


def generate_agent_token() -> str:
    return secrets.token_urlsafe(32)


def verify_agent_token(expected: str, provided: str) -> bool:
    exp = (expected or "").strip()
    prov = (provided or "").strip()
    if not exp or not prov:
        return False
    return hmac.compare_digest(exp, prov)


def normalize_command(raw_cmd: str, params: Optional[Dict[str, Any]] = None) -> tuple[str, Dict[str, Any]]:
    """Normalize legacy/friendly action names into dot-namespaced protocol commands."""
    cmd_clean = (raw_cmd or "").strip().lower()
    out_params = dict(params or {})
    if cmd_clean == "blackout_on":
        out_params.setdefault("enabled", True)
    elif cmd_clean == "blackout_off":
        out_params.setdefault("enabled", False)
    canonical = COMMAND_ALIASES.get(cmd_clean, cmd_clean)
    return canonical, out_params


def resolve_effective_android_kiosk(
    device: DeviceProfile,
    config: DashboardConfig,
) -> tuple[AndroidKioskConfig, Dict[str, str]]:
    """Merge assigned Hybrid MDM policies over device.android_kiosk, returning (effective, section_sources)."""
    base = device.android_kiosk.model_copy(deep=True)
    sources: Dict[str, str] = {}
    policies_by_id: Dict[str, MdmPolicy] = {p.id: p for p in (config.mdm_policies or [])}
    for pid in base.policy_ids:
        pol = policies_by_id.get(pid)
        if pol is None:
            continue
        sections = set(pol.managed_sections or [])
        if "location" in sections:
            sources["location"] = pol.name
        if "quiet_hours" in sections:
            base.quiet_mode = pol.quiet_mode
            base.quiet_use_custom_hours = pol.quiet_use_custom_hours
            base.quiet_start_hour = pol.quiet_start_hour
            base.quiet_end_hour = pol.quiet_end_hour
            base.quiet_brightness = pol.quiet_brightness
            base.day_brightness = pol.day_brightness
            base.auto_brightness = pol.auto_brightness
            sources["quiet_hours"] = pol.name
        if "motion_wake" in sections:
            base.motion_wake_enabled = pol.motion_wake_enabled
            base.motion_sensitivity = pol.motion_sensitivity
            base.motion_wake_in_quiet_hours = pol.motion_wake_in_quiet_hours
            base.motion_timeout_seconds = pol.motion_timeout_seconds
            sources["motion_wake"] = pol.name
        if "guardrails" in sections:
            base.kiosk_pin = pol.kiosk_pin
            base.lock_task_enabled = pol.lock_task_enabled
            base.disallow_volume_keys = pol.disallow_volume_keys
            base.disallow_usb_file_transfer = pol.disallow_usb_file_transfer
            base.disallow_factory_reset = pol.disallow_factory_reset
            base.disallow_mount_physical_media = pol.disallow_mount_physical_media
            base.orientation_lock = pol.orientation_lock
            sources["guardrails"] = pol.name
        if "scheduled_reboot" in sections:
            base.reboot_schedule = pol.reboot_schedule
            base.reboot_hour = pol.reboot_hour
            base.reboot_weekday = pol.reboot_weekday
            sources["scheduled_reboot"] = pol.name
        if "allowed_apps" in sections:
            base.allowed_packages = list(pol.allowed_packages)
            sources["allowed_apps"] = pol.name
        if "tablet_display" in sections:
            sources["tablet_display"] = pol.name
    return base, sources


def resolve_effective_tablet_display(
    device: DeviceProfile,
    config: DashboardConfig,
) -> tuple[Dict[str, Any], Optional[str]]:
    """Resolve Tablet Display & Layout overrides from assigned policies (hardware W/H & HiDPI Scale stay per-device)."""
    policies_by_id: Dict[str, MdmPolicy] = {p.id: p for p in (config.mdm_policies or [])}
    updates: Dict[str, Any] = {}
    source: Optional[str] = None
    for pid in device.android_kiosk.policy_ids or []:
        pol = policies_by_id.get(pid)
        if pol is None or "tablet_display" not in (pol.managed_sections or []):
            continue
        updates["orientation"] = pol.tablet_orientation
        updates["theme"] = pol.tablet_theme
        updates["idle_return_seconds"] = int(pol.tablet_idle_return_seconds)
        updates["padding_px"] = int(pol.tablet_padding_px)
        updates["gap_px"] = int(pol.tablet_gap_px)
        updates["is_eink_webview"] = bool(pol.tablet_is_eink_webview)
        source = pol.name
    return updates, source


def resolve_effective_eink_settings(
    device: DeviceProfile,
    config: DashboardConfig,
) -> tuple[Any, Any, Any, Dict[str, str]]:
    """Merge assigned E-Ink policy sections (display, power, touch) over global E-Ink config."""
    disp = config.display.model_copy(deep=True)
    gest = config.gestures.model_copy(deep=True)
    bs = config.battery_save.model_copy(deep=True)
    sources: Dict[str, str] = {}
    policies_by_id: Dict[str, MdmPolicy] = {p.id: p for p in (config.mdm_policies or [])}
    for pid in device.android_kiosk.policy_ids or []:
        pol = policies_by_id.get(pid)
        if pol is None:
            continue
        sections = set(pol.managed_sections or [])
        if "eink_display" in sections:
            disp.orientation = pol.eink_orientation
            disp.kindle_fl_intensity = int(pol.eink_frontlight)
            disp.theme = pol.eink_theme
            disp.contrast = float(pol.eink_contrast)
            disp.padding_px = int(pol.eink_padding_px)
            disp.gap_px = int(pol.eink_gap_px)
            disp.dither = bool(pol.eink_dither)
            disp.fast_page_flip = bool(pol.eink_fast_page_flip)
            disp.clean_every_n_flips = int(pol.eink_clean_every_n_flips)
            disp.page_transition = pol.eink_page_transition
            sources["eink_display"] = pol.name
        if "eink_power" in sections:
            disp.standby_page_id = pol.eink_standby_page_id
            disp.standby_wake_on_tap = bool(pol.eink_standby_wake_on_tap)
            disp.fl_timeout_seconds = int(pol.eink_fl_timeout_seconds)
            disp.fl_always_on_usb = bool(pol.eink_fl_always_on_usb)
            gest.power_double_press = pol.eink_power_double_press
            gest.power_triple_press = pol.eink_power_triple_press
            bs.enabled = bool(pol.eink_bs_enabled)
            bs.low_threshold_percent = int(pol.eink_bs_low_pct)
            bs.hysteresis_percent = int(pol.eink_bs_hyst_pct)
            bs.interval_minutes = int(pol.eink_bs_interval_min)
            bs.pause_live_updates = bool(pol.eink_bs_pause_live)
            bs.frontlight_override = bool(pol.eink_bs_fl_override)
            bs.low_fl_intensity = int(pol.eink_bs_low_fl)
            bs.critical_enabled = bool(pol.eink_bs_crit_enabled)
            bs.critical_threshold_percent = int(pol.eink_bs_crit_pct)
            bs.critical_wake_minutes = int(pol.eink_bs_crit_wake_min)
            if pol.eink_jump_page_targets:
                merged_t = dict(gest.jump_page_targets or {})
                for k in ("power_double_press", "power_triple_press"):
                    if k in pol.eink_jump_page_targets:
                        merged_t[k] = pol.eink_jump_page_targets[k]
                gest.jump_page_targets = merged_t
            sources["eink_power"] = pol.name
        if "eink_touch" in sections:
            gest.enabled = bool(pol.eink_gest_enabled)
            gest.hot_corner_tl = pol.eink_hot_corner_tl
            gest.hot_corner_tr = pol.eink_hot_corner_tr
            gest.hot_corner_bl = pol.eink_hot_corner_bl
            gest.hot_corner_br = pol.eink_hot_corner_br
            gest.long_press = pol.eink_long_press
            gest.manual_hold_minutes = int(pol.eink_manual_hold_minutes)
            gest.widget_scroll_enabled = bool(pol.eink_widget_scroll)
            gest.interactive_widgets = bool(pol.eink_interactive_widgets)
            gest.show_hot_corner_indicators = bool(pol.eink_show_hc_indicators)
            gest.hot_corner_icon_size_px = int(pol.eink_hc_icon_size)
            gest.hot_corner_inset_px = int(pol.eink_hc_inset)
            gest.show_gesture_feedback = bool(pol.eink_show_feedback)
            if pol.eink_jump_page_targets:
                merged_t = dict(gest.jump_page_targets or {})
                for k in ("hot_corner_tl", "hot_corner_tr", "hot_corner_bl", "hot_corner_br", "long_press"):
                    if k in pol.eink_jump_page_targets:
                        merged_t[k] = pol.eink_jump_page_targets[k]
                gest.jump_page_targets = merged_t
            sources["eink_touch"] = pol.name
    return disp, gest, bs, sources


def resolve_effective_location_and_schedule(
    device: DeviceProfile,
    config: DashboardConfig,
) -> tuple[Any, Any, Dict[str, str]]:
    """Merge assigned policy Location & Schedule sections over global config defaults."""
    loc = config.location.model_copy(deep=True)
    sched = config.schedule.model_copy(deep=True)
    sources: Dict[str, str] = {}
    policies_by_id: Dict[str, MdmPolicy] = {p.id: p for p in (config.mdm_policies or [])}
    for pid in device.android_kiosk.policy_ids or []:
        pol = policies_by_id.get(pid)
        if pol is None:
            continue
        sections = set(pol.managed_sections or [])
        if "location" in sections:
            loc.location_name = pol.location_name
            loc.latitude = pol.latitude
            loc.longitude = pol.longitude
            loc.units = pol.units
            sched.timezone = pol.timezone
            sources["location"] = pol.name
        if "quiet_hours" in sections:
            sched.interval_minutes = pol.schedule_interval_minutes
            sched.mode = pol.schedule_mode
            sched.quiet_hours.enabled = bool(pol.quiet_hours_enabled)
            sched.quiet_hours.start_hour = pol.quiet_start_hour
            sched.quiet_hours.end_hour = pol.quiet_end_hour
            sched.quiet_hours.interval_minutes = pol.quiet_interval_minutes
            sched.quiet_hours.quiet_fl_intensity = pol.quiet_fl_intensity
            sched.quiet_hours.frontlight_override = bool(pol.quiet_fl_override)
            sources["quiet_hours"] = pol.name
    return loc, sched, sources


def resolve_effective_page_ids(
    device: DeviceProfile,
    config: DashboardConfig,
) -> tuple[List[str], Dict[str, str]]:
    """Resolve effective ordered page_ids from direct device assignments + assigned policies (Tablet or E-Ink)."""
    pool = (config.tablet_pages or []) if device.kind == "tablet" else (config.pages or [])
    valid_ids = {p.id for p in pool}
    page_sources: Dict[str, str] = {}
    ordered: List[str] = []

    def _add(pid: str, src: str) -> None:
        if pid not in valid_ids:
            return
        if pid not in page_sources:
            ordered.append(pid)
            page_sources[pid] = src

    for pid in device.page_ids or []:
        _add(pid, "direct")

    policies_by_id: Dict[str, MdmPolicy] = {p.id: p for p in (config.mdm_policies or [])}
    for pol_id in device.android_kiosk.policy_ids or []:
        pol = policies_by_id.get(pol_id)
        if pol is None or "pages" not in (pol.managed_sections or []):
            continue
        for pid in pol.page_ids or []:
            _add(pid, pol.name)

    return ordered, page_sources


def build_tablet_policy(device: DeviceProfile, config: DashboardConfig) -> Dict[str, Any]:
    """Build declarative, idempotent MDM policy document pushed to the tablet."""
    ak, _ = resolve_effective_android_kiosk(device, config)
    idle_sec = (
        device.idle_return_seconds
        if device.idle_return_seconds is not None
        else config.tablet_display.idle_return_seconds
    )
    kiosk_path = f"/{device.url_slug}/" if device.url_slug else f"/kiosk/?device={device.id}"
    return {
        "policy_version": 1,
        "device_id": device.id,
        "device_name": device.name,
        "kiosk_pin": ak.kiosk_pin,
        "lock_task_enabled": bool(ak.lock_task_enabled),
        "allowed_packages": list(ak.allowed_packages),
        "idle_return_seconds": int(idle_sec or 0),
        "kiosk_url_path": kiosk_path,
        "quiet_mode": ak.quiet_mode,
        "quiet_use_custom_hours": bool(ak.quiet_use_custom_hours),
        "quiet_start_hour": int(ak.quiet_start_hour),
        "quiet_end_hour": int(ak.quiet_end_hour),
        "quiet_brightness": int(ak.quiet_brightness),
        "day_brightness": int(ak.day_brightness),
        "auto_brightness": bool(ak.auto_brightness),
        "motion_wake_enabled": bool(ak.motion_wake_enabled),
        "motion_sensitivity": ak.motion_sensitivity,
        "motion_wake_in_quiet_hours": bool(ak.motion_wake_in_quiet_hours),
        "motion_timeout_seconds": int(ak.motion_timeout_seconds),
        "disallow_volume_keys": bool(ak.disallow_volume_keys),
        "disallow_usb_file_transfer": bool(ak.disallow_usb_file_transfer),
        "disallow_factory_reset": bool(ak.disallow_factory_reset),
        "disallow_mount_physical_media": bool(ak.disallow_mount_physical_media),
        "orientation_lock": ak.orientation_lock,
    }


def normalize_telemetry(raw: Dict[str, Any], *, connected: bool = True, meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Normalize raw Android agent telemetry into Clere's unified status_bar / Studio schema."""
    m = meta or {}

    def _int_or_none(val: Any) -> Optional[int]:
        if val is None or val == "":
            return None
        try:
            return int(round(float(val)))
        except (TypeError, ValueError):
            return None

    def _float_or_none(val: Any) -> Optional[float]:
        if val is None or val == "":
            return None
        try:
            return round(float(val), 1)
        except (TypeError, ValueError):
            return None

    batt = _int_or_none(raw.get("battery_percent"))
    if batt is not None:
        batt = max(0, min(100, batt))

    br = _int_or_none(raw.get("screen_brightness"))
    fl_intensity: Optional[int] = None
    if br is not None:
        br = max(0, min(255, br))
        fl_intensity = max(1, min(24, int(round((br / 255.0) * 24.0)))) if br > 0 else 0

    rssi = _int_or_none(raw.get("wifi_signal_dbm"))
    temp_c = _float_or_none(raw.get("battery_temp_c"))
    temp_f = int(round(temp_c * 9.0 / 5.0 + 32.0)) if temp_c is not None else None

    is_do = bool(raw.get("is_device_owner", m.get("is_device_owner", False)))
    a11y_enabled = bool(raw.get("accessibility_enabled", False))
    caps = list(raw.get("capabilities") or m.get("capabilities") or [])
    do_caps = ("device_owner", "lock_task", "home_launcher", "hard_screen_off", "reboot", "ota_install", "wipe")
    if is_do:
        for c in do_caps:
            if c not in caps:
                caps.append(c)
    else:
        caps = [c for c in caps if c not in do_caps]
    if a11y_enabled and "remote_control" not in caps:
        caps.append("remote_control")
    elif not a11y_enabled and "accessibility_enabled" in raw:
        caps = [c for c in caps if c != "remote_control"]

    return {
        "reachable": connected,
        "driver": "android_kiosk",
        "protocol_version": m.get("protocol_version", PROTOCOL_VERSION),
        "capabilities": caps,
        "is_device_owner": is_do,
        "accessibility_enabled": a11y_enabled,
        "stream_active": bool(raw.get("stream_active", False)),
        "lock_task_active": bool(raw.get("lock_task_active", False)),
        "device_model": str(m.get("device_model") or raw.get("device_model") or ""),
        "android_version": str(m.get("android_version") or raw.get("android_version") or ""),
        "app_version": str(m.get("app_version") or raw.get("app_version") or ""),
        "app_version_code": _int_or_none(m.get("app_version_code") or raw.get("app_version_code")),
        "battery_percent": batt,
        "charging": bool(raw.get("charging", False)),
        "battery_temp_c": temp_c,
        "battery_temp_f": temp_f,
        "wifi_ssid": str(raw.get("wifi_ssid") or ""),
        "wifi_signal_dbm": rssi,
        "wifi_bars": wifi_signal_to_bars(rssi),
        "screen_on": raw.get("screen_on"),
        "screen_brightness": br,
        "auto_brightness": bool(raw.get("auto_brightness", False)),
        "media_volume_pct": (
            max(0, min(100, _int_or_none(raw.get("media_volume_pct"))))
            if _int_or_none(raw.get("media_volume_pct")) is not None
            else None
        ),
        "media_muted": bool(raw.get("media_muted", False)),
        "fl_intensity": fl_intensity,
        "blackout_active": bool(raw.get("blackout_active", False)),
        "ram_free_mb": _int_or_none(raw.get("ram_free_mb")),
        "ram_total_mb": _int_or_none(raw.get("ram_total_mb")),
        "storage_free_mb": _int_or_none(raw.get("storage_free_mb")),
        "storage_total_mb": _int_or_none(raw.get("storage_total_mb")),
        "current_url": str(raw.get("current_url") or ""),
        "foreground_package": str(raw.get("foreground_package") or ""),
        "last_seen_at": raw.get("last_seen_at") or datetime.now(timezone.utc).isoformat(),
    }


@dataclass
class TabletSession:
    device_id: str
    websocket: Any
    connected_at: float = field(default_factory=time.monotonic)
    last_seen: float = field(default_factory=time.monotonic)
    meta: Dict[str, Any] = field(default_factory=dict)
    pending_rpcs: Dict[str, asyncio.Future] = field(default_factory=dict)


class AndroidAgentHub:
    """Outbound WebSocket hub & RPC/Event/Policy bus for Clere Android Kiosk tablets."""

    def __init__(self) -> None:
        self._sessions: Dict[str, TabletSession] = {}
        self._telemetry: Dict[str, Dict[str, Any]] = {}
        self._apps: Dict[str, List[Dict[str, str]]] = {}
        self._events: Dict[str, Deque[Dict[str, Any]]] = {}
        self._event_listeners: List[EventCallback] = []
        self._remote_viewers: Dict[str, Any] = {}
        self._remote_sending: set[str] = set()
        self._lock = asyncio.Lock()

    def on_event(self, callback: EventCallback) -> None:
        """Register an async listener for device events (motion, screen, battery, etc.)."""
        self._event_listeners.append(callback)

    def is_connected(self, device_id: str) -> bool:
        return device_id in self._sessions

    def connected_device_ids(self) -> List[str]:
        return list(self._sessions.keys())

    async def register(self, device_id: str, websocket: Any) -> TabletSession:
        async with self._lock:
            old = self._sessions.get(device_id)
            if old is not None:
                for fut in old.pending_rpcs.values():
                    if not fut.done():
                        fut.set_exception(ConnectionError("Replaced by newer tablet connection"))
                old.pending_rpcs.clear()
            sess = TabletSession(device_id=device_id, websocket=websocket)
            self._sessions[device_id] = sess
            return sess

    async def unregister(self, device_id: str, session: TabletSession) -> None:
        viewer_to_close = None
        async with self._lock:
            cur = self._sessions.get(device_id)
            if cur is session:
                del self._sessions[device_id]
                for fut in session.pending_rpcs.values():
                    if not fut.done():
                        fut.set_exception(ConnectionError("Tablet disconnected"))
                session.pending_rpcs.clear()
                if device_id in self._telemetry:
                    self._telemetry[device_id]["reachable"] = False
                    self._telemetry[device_id]["stream_active"] = False
                viewer_to_close = self._remote_viewers.pop(device_id, None)
                self._remote_sending.discard(device_id)
        if viewer_to_close is not None:
            try:
                await viewer_to_close.close(code=1011, reason="Tablet disconnected")
            except Exception:
                pass

    async def attach_remote_viewer(self, device_id: str, viewer_ws: Any) -> None:
        """Attach a single active Studio remote viewer for a tablet, superseding any stale one."""
        old_viewer = None
        async with self._lock:
            old_viewer = self._remote_viewers.get(device_id)
            self._remote_viewers[device_id] = viewer_ws
            self._remote_sending.discard(device_id)
        if old_viewer is not None and old_viewer is not viewer_ws:
            try:
                await old_viewer.close(code=4409, reason="Superseded by new remote viewer")
            except Exception:
                pass

    async def detach_remote_viewer(self, device_id: str, viewer_ws: Any) -> bool:
        """Detach viewer if still active. Returns True if this viewer was the active one."""
        async with self._lock:
            if self._remote_viewers.get(device_id) is viewer_ws:
                del self._remote_viewers[device_id]
                self._remote_sending.discard(device_id)
                if device_id in self._telemetry:
                    self._telemetry[device_id]["stream_active"] = False
                return True
            return False

    def has_remote_viewer(self, device_id: str) -> bool:
        return device_id in self._remote_viewers

    async def handle_stream_frame(self, device_id: str, frame_bytes: bytes) -> None:
        """Relay binary video/JPEG frame from tablet to the active Studio viewer, dropping if congested."""
        if not frame_bytes:
            return
        viewer = self._remote_viewers.get(device_id)
        if viewer is None or device_id in self._remote_sending:
            return
        self._remote_sending.add(device_id)
        try:
            await viewer.send_bytes(frame_bytes)
        except Exception:
            await self.detach_remote_viewer(device_id, viewer)
        finally:
            self._remote_sending.discard(device_id)

    async def handle_message(self, session: TabletSession, msg: Dict[str, Any]) -> None:
        session.last_seen = time.monotonic()
        mtype = str(msg.get("type") or "").strip().lower()
        dev_id = session.device_id
        if self._sessions.get(dev_id) is None:
            self._sessions[dev_id] = session

        if mtype == "hello":
            session.meta = {
                "protocol_version": int(msg.get("protocol_version") or PROTOCOL_VERSION),
                "capabilities": [str(c) for c in (msg.get("capabilities") or [])],
                "is_device_owner": bool(msg.get("is_device_owner", False)),
                "device_model": str(msg.get("device_model") or ""),
                "android_version": str(msg.get("android_version") or ""),
                "app_version": str(msg.get("app_version") or ""),
                "app_version_code": msg.get("app_version_code"),
            }
            if isinstance(msg.get("telemetry"), dict):
                self._telemetry[dev_id] = normalize_telemetry(msg["telemetry"], connected=True, meta=session.meta)
            else:
                prev = self._telemetry.get(dev_id, {})
                self._telemetry[dev_id] = normalize_telemetry(prev, connected=True, meta=session.meta)
            if isinstance(msg.get("apps"), list):
                self._apps[dev_id] = self._sanitize_apps(msg["apps"])

        elif mtype == "telemetry":
            payload = msg.get("data") if isinstance(msg.get("data"), dict) else msg
            self._telemetry[dev_id] = normalize_telemetry(payload, connected=True, meta=session.meta)

        elif mtype == "apps":
            raw_apps = msg.get("apps") if isinstance(msg.get("apps"), list) else []
            self._apps[dev_id] = self._sanitize_apps(raw_apps)

        elif mtype == "rpc_result":
            req_id = str(msg.get("id") or "")
            fut = session.pending_rpcs.pop(req_id, None)
            if fut is not None and not fut.done():
                fut.set_result({
                    "ok": bool(msg.get("ok", False)),
                    "result": msg.get("result"),
                    "error": msg.get("error"),
                })

        elif mtype == "event":
            ev_name = str(msg.get("event") or "unknown").strip()
            ev_data = msg.get("data") if isinstance(msg.get("data"), dict) else {}
            ev_record = {
                "event": ev_name,
                "data": ev_data,
                "at": datetime.now(timezone.utc).isoformat(),
            }
            buf = self._events.setdefault(dev_id, deque(maxlen=50))
            buf.append(ev_record)
            for cb in list(self._event_listeners):
                try:
                    await cb(dev_id, ev_name, ev_data)
                except Exception as exc:
                    logger.warning("Tablet event listener failed for %s/%s: %s", dev_id, ev_name, exc)

        elif mtype == "pong":
            pass

    @staticmethod
    def _sanitize_apps(raw_apps: List[Any]) -> List[Dict[str, str]]:
        cleaned: List[Dict[str, str]] = []
        seen = set()
        for item in raw_apps:
            if not isinstance(item, dict):
                continue
            pkg = str(item.get("package") or "").strip()
            lbl = str(item.get("label") or pkg).strip()
            if not pkg or pkg in seen:
                continue
            seen.add(pkg)
            entry: Dict[str, str] = {"package": pkg, "label": lbl}
            icon_uri = str(item.get("icon_data_uri") or "").strip()
            if icon_uri.startswith("data:image/png;base64,") and len(icon_uri) <= 48000:
                entry["icon_data_uri"] = icon_uri
            cleaned.append(entry)
        cleaned.sort(key=lambda a: (a["label"].lower(), a["package"].lower()))
        return cleaned

    def get_app_icon(self, package: str, *, device_id: Optional[str] = None) -> str:
        pkg = (package or "").strip()
        if not pkg:
            return ""
        if device_id and device_id in self._apps:
            for a in self._apps[device_id]:
                if a.get("package") == pkg and a.get("icon_data_uri"):
                    return str(a["icon_data_uri"])
        for apps in self._apps.values():
            for a in apps:
                if a.get("package") == pkg and a.get("icon_data_uri"):
                    return str(a["icon_data_uri"])
        return ""

    def get_status(self, device_id: str) -> Dict[str, Any]:
        sess = self._sessions.get(device_id)
        cached = self._telemetry.get(device_id)
        if cached is not None:
            out = dict(cached)
            out["reachable"] = sess is not None
            out["recent_events"] = list(self._events.get(device_id, ()))[-10:]
            out["installed_apps_count"] = len(self._apps.get(device_id, []))
            return out
        return {
            "reachable": sess is not None,
            "driver": "android_kiosk",
            "protocol_version": sess.meta.get("protocol_version", PROTOCOL_VERSION) if sess else PROTOCOL_VERSION,
            "capabilities": list(sess.meta.get("capabilities") or []) if sess else [],
            "is_device_owner": bool(sess.meta.get("is_device_owner", False)) if sess else False,
            "battery_percent": None,
            "charging": False,
            "wifi_ssid": "",
            "wifi_signal_dbm": None,
            "wifi_bars": 0,
            "screen_on": None,
            "screen_brightness": None,
            "fl_intensity": None,
            "installed_apps_count": len(self._apps.get(device_id, [])),
            "recent_events": list(self._events.get(device_id, ()))[-10:],
        }

    async def run_action(
        self,
        device_id: str,
        command: str,
        params: Optional[Dict[str, Any]] = None,
        *,
        timeout: float = 10.0,
    ) -> Dict[str, Any]:
        sess = self._sessions.get(device_id)
        if sess is None:
            raise RuntimeError(f"Tablet '{device_id}' is not connected to Clere.")

        canonical, norm_params = normalize_command(command, params)
        req_id = secrets.token_hex(8)
        loop = asyncio.get_running_loop()
        fut: asyncio.Future = loop.create_future()
        sess.pending_rpcs[req_id] = fut

        frame = {
            "type": "rpc",
            "id": req_id,
            "cmd": canonical,
            "params": norm_params,
        }
        try:
            await sess.websocket.send_json(frame)
            res = await asyncio.wait_for(fut, timeout=timeout)
        except asyncio.TimeoutError as exc:
            sess.pending_rpcs.pop(req_id, None)
            raise RuntimeError(f"Tablet '{device_id}' timed out executing '{canonical}'.") from exc
        except Exception:
            sess.pending_rpcs.pop(req_id, None)
            raise

        if not res.get("ok"):
            raise RuntimeError(str(res.get("error") or f"Command '{canonical}' failed on tablet."))

        # Optimistic cache updates for responsive UI
        if canonical == "display.brightness" and "value" in norm_params and device_id in self._telemetry:
            try:
                br = max(0, min(255, int(norm_params["value"])))
                self._telemetry[device_id]["screen_brightness"] = br
                self._telemetry[device_id]["auto_brightness"] = False
                self._telemetry[device_id]["fl_intensity"] = (
                    max(1, min(24, int(round((br / 255.0) * 24.0)))) if br > 0 else 0
                )
            except (TypeError, ValueError):
                pass
        elif canonical == "display.auto_brightness" and device_id in self._telemetry:
            self._telemetry[device_id]["auto_brightness"] = bool(norm_params.get("enabled", True))
        elif canonical == "audio.volume" and "percent" in norm_params and device_id in self._telemetry:
            try:
                pct = max(0, min(100, int(norm_params["percent"])))
                self._telemetry[device_id]["media_volume_pct"] = pct
                self._telemetry[device_id]["media_muted"] = pct == 0
            except (TypeError, ValueError):
                pass
        elif canonical == "audio.mute" and device_id in self._telemetry:
            self._telemetry[device_id]["media_muted"] = bool(norm_params.get("muted", True))
        elif canonical == "app.list" and isinstance(res.get("result"), list):
            self._apps[device_id] = self._sanitize_apps(res["result"])

        return {"command": canonical, "result": res.get("result")}

    async def list_apps(self, device_id: str, *, refresh: bool = False) -> List[Dict[str, str]]:
        if refresh and self.is_connected(device_id):
            try:
                res = await self.run_action(device_id, "app.list", {}, timeout=10.0)
                if isinstance(res.get("result"), list):
                    self._apps[device_id] = self._sanitize_apps(res["result"])
            except Exception as exc:
                logger.warning("Failed to refresh installed apps from %s: %s", device_id, exc)
        return list(self._apps.get(device_id, []))

    async def list_fleet_apps(
        self,
        device_ids: List[str],
        *,
        refresh: bool = False,
    ) -> List[Dict[str, Any]]:
        """Aggregate deduplicated discovered apps (with icons) across all tablets in the fleet."""
        if refresh:
            for dev_id in device_ids:
                if self.is_connected(dev_id):
                    await self.list_apps(dev_id, refresh=True)
        merged: Dict[str, Dict[str, Any]] = {}
        for dev_id in device_ids:
            for app in self._apps.get(dev_id, []):
                pkg = app.get("package", "")
                if not pkg:
                    continue
                if pkg not in merged:
                    merged[pkg] = {
                        "package": pkg,
                        "label": app.get("label") or pkg,
                        "icon_data_uri": app.get("icon_data_uri") or "",
                        "device_ids": [dev_id],
                    }
                else:
                    if dev_id not in merged[pkg]["device_ids"]:
                        merged[pkg]["device_ids"].append(dev_id)
                    if not merged[pkg]["icon_data_uri"] and app.get("icon_data_uri"):
                        merged[pkg]["icon_data_uri"] = app["icon_data_uri"]
        out = list(merged.values())
        out.sort(key=lambda a: (str(a["label"]).lower(), str(a["package"]).lower()))
        return out

    async def get_screenshot(self, device_id: str, *, timeout: float = 12.0) -> bytes:
        res = await self.run_action(device_id, "device.screenshot", {}, timeout=timeout)
        payload = res.get("result")
        b64 = payload.get("png_base64") if isinstance(payload, dict) else payload
        if not isinstance(b64, str) or not b64:
            raise RuntimeError("Tablet returned empty screenshot data.")
        return base64.b64decode(b64)

    async def sync_policy(self, device_id: str, policy: Dict[str, Any]) -> Dict[str, Any]:
        return await self.run_action(device_id, "policy.sync", policy, timeout=8.0)


# --- Short-Lived Auto-Enrollment Token Store ---


@dataclass
class EnrollmentToken:
    token: str
    expires_at: float
    remaining_uses: int = 5


class EnrollmentTokenStore:
    def __init__(self) -> None:
        self._tokens: Dict[str, EnrollmentToken] = {}

    def _prune(self) -> None:
        now = time.monotonic()
        expired = [k for k, v in self._tokens.items() if v.expires_at <= now or v.remaining_uses <= 0]
        for k in expired:
            del self._tokens[k]

    def create(self, *, ttl_seconds: int = 900, max_uses: int = 5) -> Dict[str, Any]:
        self._prune()
        tok = secrets.token_urlsafe(24)
        exp_mono = time.monotonic() + max(60, int(ttl_seconds))
        self._tokens[tok] = EnrollmentToken(token=tok, expires_at=exp_mono, remaining_uses=max(1, int(max_uses)))
        exp_iso = datetime.fromtimestamp(time.time() + max(60, int(ttl_seconds)), tz=timezone.utc).isoformat()
        return {"token": tok, "expires_in_seconds": max(60, int(ttl_seconds)), "expires_at": exp_iso, "max_uses": max(1, int(max_uses))}

    def consume(self, provided: str) -> bool:
        self._prune()
        cand = (provided or "").strip()
        if not cand:
            return False
        for key, rec in list(self._tokens.items()):
            if hmac.compare_digest(key, cand):
                rec.remaining_uses -= 1
                if rec.remaining_uses <= 0:
                    self._tokens.pop(key, None)
                return True
        return False


def slugify_device_id(raw_name: str, existing_ids: set[str]) -> str:
    import re as _re

    base = _re.sub(r"[^a-z0-9]+", "-", (raw_name or "android-tablet").strip().lower()).strip("-")[:36] or "android-tablet"
    if base not in existing_ids:
        return base
    i = 2
    while f"{base}-{i}" in existing_ids:
        i += 1
    return f"{base}-{i}"


def build_enrollment_qr_payload(
    server_url: str,
    enroll_token: str,
    *,
    cert_sha256: Optional[str] = None,
) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "clere_enroll": 1,
        "protocol_version": PROTOCOL_VERSION,
        "server_url": server_url.rstrip("/"),
        "enroll_token": enroll_token,
    }
    pin = get_server_cert_sha256() if cert_sha256 is None else cert_sha256.strip().lower()
    if pin:
        payload["cert_sha256"] = pin
    return payload


# --- APK Storage & Provisioning QR Helpers ---


def get_apk_storage_dir() -> Path:
    media_dir = Path(
        os.environ.get("DASHBOARDS_MEDIA_DIR")
        or os.environ.get("CLERE_MEDIA_DIR")
        or "/var/lib/dashboards/media"
    )
    return media_dir / "apk"


def resolve_apk_path() -> Optional[Path]:
    """Locate clere-kiosk.apk in media storage first, then repo android-client/dist."""
    candidates = [
        get_apk_storage_dir() / "clere-kiosk.apk",
        Path(__file__).resolve().parents[2] / "android-client" / "dist" / "clere-kiosk.apk",
    ]
    for p in candidates:
        if p.is_file():
            return p
    return None


def get_apk_info() -> Dict[str, Any]:
    apk_path = resolve_apk_path()
    if apk_path is None:
        return {"available": False}

    raw = apk_path.read_bytes()
    sha256_hex = hashlib.sha256(raw).hexdigest()
    meta_path = apk_path.with_suffix(".apk.meta.json")
    meta: Dict[str, Any] = {}
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            meta = {}

    return {
        "available": True,
        "path": str(apk_path),
        "size_bytes": len(raw),
        "apk_sha256": sha256_hex,
        "version_name": str(meta.get("version_name") or "1.0.0"),
        "version_code": int(meta.get("version_code") or 1),
        "cert_signature_checksum": str(meta.get("cert_signature_checksum") or ""),
        "updated_at": datetime.fromtimestamp(apk_path.stat().st_mtime, tz=timezone.utc).isoformat(),
    }


def render_qr_svg(payload: str, *, scale: int = 4) -> str:
    qr = segno.make(payload, error="m")
    buf = io.BytesIO()
    qr.save(buf, kind="svg", scale=scale, omitsize=True, xmldecl=False, nl=False, dark="#0f172a", light="#ffffff")
    return buf.getvalue().decode("utf-8")


def build_pairing_qr_payload(
    server_url: str,
    device: DeviceProfile,
    *,
    cert_sha256: Optional[str] = None,
) -> Dict[str, Any]:
    base = server_url.rstrip("/")
    kiosk_path = f"/{device.url_slug}/" if device.url_slug else f"/kiosk/?device={device.id}"
    payload: Dict[str, Any] = {
        "clere_pair": 1,
        "protocol_version": PROTOCOL_VERSION,
        "server_url": base,
        "device_id": device.id,
        "device_name": device.name,
        "token": device.android_kiosk.agent_token,
        "kiosk_url": f"{base}{kiosk_path}",
    }
    pin = get_server_cert_sha256() if cert_sha256 is None else cert_sha256.strip().lower()
    if pin:
        payload["cert_sha256"] = pin
    return payload


def build_zero_touch_qr_payload(
    server_url: str,
    device: DeviceProfile,
    *,
    apk_info: Dict[str, Any],
    wifi_ssid: str = "",
    wifi_password: str = "",
    wifi_security: str = "WPA",
    cert_sha256: Optional[str] = None,
) -> Dict[str, Any]:
    """Build standard Android Device Owner Zero-Touch Provisioning QR JSON."""
    base = server_url.rstrip("/")
    kiosk_path = f"/{device.url_slug}/" if device.url_slug else f"/kiosk/?device={device.id}"
    extras: Dict[str, Any] = {
        "server_url": base,
        "device_id": device.id,
        "token": device.android_kiosk.agent_token,
        "kiosk_url": f"{base}{kiosk_path}",
    }
    pin = get_server_cert_sha256() if cert_sha256 is None else cert_sha256.strip().lower()
    if pin:
        extras["cert_sha256"] = pin
    payload: Dict[str, Any] = {
        "android.app.extra.PROVISIONING_DEVICE_ADMIN_COMPONENT_NAME": ANDROID_ADMIN_RECEIVER,
        "android.app.extra.PROVISIONING_DEVICE_ADMIN_PACKAGE_DOWNLOAD_LOCATION": f"{base}/api/tablet/apk",
        "android.app.extra.PROVISIONING_SKIP_ENCRYPTION": True,
        "android.app.extra.PROVISIONING_LEAVE_ALL_SYSTEM_APPS_ENABLED": True,
        "android.app.extra.PROVISIONING_ADMIN_EXTRAS_BUNDLE": extras,
    }
    sig = str(apk_info.get("cert_signature_checksum") or "").strip()
    if sig:
        payload["android.app.extra.PROVISIONING_DEVICE_ADMIN_SIGNATURE_CHECKSUM"] = sig
    if wifi_ssid.strip():
        payload["android.app.extra.PROVISIONING_WIFI_SSID"] = wifi_ssid.strip()
        if wifi_password:
            payload["android.app.extra.PROVISIONING_WIFI_PASSWORD"] = wifi_password
            payload["android.app.extra.PROVISIONING_WIFI_SECURITY_TYPE"] = wifi_security or "WPA"
    return payload


# Singleton instances used by main.py, scheduler.py, and html_builder.py
tablet_hub = AndroidAgentHub()
enrollment_tokens = EnrollmentTokenStore()
