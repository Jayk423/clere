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


def _ordered_assigned_policies(
    device: DeviceProfile,
    config: DashboardConfig,
) -> List[MdmPolicy]:
    """Return policies assigned to `device`, sorted by global priority ascending (1 = highest)."""
    assigned_set = set(device.android_kiosk.policy_ids or [])
    if not assigned_set:
        return []
    indexed: List[tuple[int, int, MdmPolicy]] = []
    for idx, pol in enumerate(config.mdm_policies or []):
        if pol.id in assigned_set:
            indexed.append((int(pol.priority or 100), idx, pol))
    indexed.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in indexed]


def _resolve_sparse_fields(
    policies: List[MdmPolicy],
    field_specs: List[tuple[str, str]],
    defaults: Dict[str, Any],
) -> tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]:
    """Resolve scalar fields sparsely across priority-ordered policies (first non-None wins).

    `field_specs` is a list of `(policy_attr, output_key)`.
    Returns `(effective_values, field_provenance)`.
    """
    effective: Dict[str, Any] = dict(defaults)
    provenance: Dict[str, Dict[str, Any]] = {}
    for pol_attr, out_key in field_specs:
        winner: Optional[MdmPolicy] = None
        winner_val: Any = None
        overridden: List[Dict[str, Any]] = []
        for pol in policies:
            val = getattr(pol, pol_attr, None)
            if val is None:
                continue
            if winner is None:
                winner = pol
                winner_val = val
            else:
                overridden.append({
                    "policy_id": pol.id,
                    "policy_name": pol.name,
                    "priority": int(pol.priority or 100),
                    "value": val,
                })
        if winner is not None:
            effective[out_key] = winner_val
            provenance[pol_attr] = {
                "value": winner_val,
                "source_type": "policy",
                "policy_id": winner.id,
                "policy_name": winner.name,
                "priority": int(winner.priority or 100),
                "overridden": overridden,
            }
        else:
            provenance[pol_attr] = {
                "value": defaults.get(out_key),
                "source_type": "default",
                "policy_id": None,
                "policy_name": None,
                "priority": None,
                "overridden": [],
            }
    return effective, provenance


def _summarize_section_source(
    provenance: Dict[str, Dict[str, Any]],
    policy_fields: List[str],
) -> Optional[str]:
    """Return a concise section source label (winning policy name, or 'Multiple policies' if mixed)."""
    names: List[str] = []
    for f in policy_fields:
        info = provenance.get(f)
        if info and info.get("source_type") == "policy" and info.get("policy_name"):
            nm = str(info["policy_name"])
            if nm not in names:
                names.append(nm)
    if not names:
        return None
    if len(names) == 1:
        return names[0]
    return f"{names[0]} (+{len(names) - 1})"


_AK_SYSTEM_DEFAULTS = AndroidKioskConfig()


def _tablet_fallback_val(device_ak: AndroidKioskConfig, fleet_ak: AndroidKioskConfig, field: str) -> Any:
    """Return device-level legacy override if customized away from system default, else fleet tablet_defaults."""
    dev_val = getattr(device_ak, field)
    sys_val = getattr(_AK_SYSTEM_DEFAULTS, field)
    if dev_val != sys_val:
        return dev_val
    return getattr(fleet_ak, field)


def resolve_effective_android_kiosk(
    device: DeviceProfile,
    config: DashboardConfig,
) -> tuple[AndroidKioskConfig, Dict[str, str]]:
    """Sparsely merge assigned MDM policies in global priority order over fleet tablet_defaults / device.android_kiosk."""
    base = device.android_kiosk.model_copy(deep=True)
    fleet_def = config.tablet_defaults
    policies = _ordered_assigned_policies(device, config)
    sources: Dict[str, str] = {}

    scalar_specs = [
        ("quiet_mode", "quiet_mode"),
        ("quiet_use_custom_hours", "quiet_use_custom_hours"),
        ("quiet_start_hour", "quiet_start_hour"),
        ("quiet_end_hour", "quiet_end_hour"),
        ("quiet_brightness", "quiet_brightness"),
        ("day_brightness", "day_brightness"),
        ("auto_brightness", "auto_brightness"),
        ("auto_screen_off_enabled", "auto_screen_off_enabled"),
        ("auto_screen_off_seconds", "auto_screen_off_seconds"),
        ("motion_wake_enabled", "motion_wake_enabled"),
        ("motion_sensitivity", "motion_sensitivity"),
        ("motion_wake_in_quiet_hours", "motion_wake_in_quiet_hours"),
        ("motion_timeout_seconds", "motion_timeout_seconds"),
        ("kiosk_pin", "kiosk_pin"),
        ("lock_task_enabled", "lock_task_enabled"),
        ("disallow_volume_keys", "disallow_volume_keys"),
        ("disallow_usb_file_transfer", "disallow_usb_file_transfer"),
        ("disallow_factory_reset", "disallow_factory_reset"),
        ("disallow_mount_physical_media", "disallow_mount_physical_media"),
        ("orientation_lock", "orientation_lock"),
        ("reboot_schedule", "reboot_schedule"),
        ("reboot_hour", "reboot_hour"),
        ("reboot_weekday", "reboot_weekday"),
    ]
    defaults = {k: _tablet_fallback_val(base, fleet_def, k) for _, k in scalar_specs}
    # Quiet Hours window is governed globally unless a legacy device config explicitly set quiet_use_custom_hours
    if not defaults.get("quiet_use_custom_hours"):
        defaults["quiet_start_hour"] = config.schedule.quiet_hours.start_hour
        defaults["quiet_end_hour"] = config.schedule.quiet_hours.end_hour
    eff_vals, prov = _resolve_sparse_fields(policies, scalar_specs, defaults)
    for k, v in eff_vals.items():
        setattr(base, k, v)

    # Additive union for allowed_packages across all assigned policies (ordered by priority)
    pkg_union: List[str] = []
    pkg_seen: set[str] = set()
    pkg_policies: List[str] = []
    for pol in policies:
        if pol.allowed_packages:
            if pol.name not in pkg_policies:
                pkg_policies.append(pol.name)
            for pkg in pol.allowed_packages:
                p = str(pkg or "").strip()
                if p and p not in pkg_seen:
                    pkg_seen.add(p)
                    pkg_union.append(p)
    if pkg_policies:
        base.allowed_packages = pkg_union
        sources["allowed_apps"] = pkg_policies[0] if len(pkg_policies) == 1 else f"{pkg_policies[0]} (+{len(pkg_policies) - 1})"

    section_map = {
        "quiet_hours": ["quiet_mode", "quiet_use_custom_hours", "quiet_start_hour", "quiet_end_hour", "quiet_brightness", "day_brightness", "auto_brightness", "auto_screen_off_enabled", "auto_screen_off_seconds"],
        "motion_wake": ["motion_wake_enabled", "motion_sensitivity", "motion_wake_in_quiet_hours", "motion_timeout_seconds"],
        "guardrails": ["kiosk_pin", "lock_task_enabled", "disallow_volume_keys", "disallow_usb_file_transfer", "disallow_factory_reset", "disallow_mount_physical_media", "orientation_lock"],
        "scheduled_reboot": ["reboot_schedule", "reboot_hour", "reboot_weekday"],
    }
    for sec, flist in section_map.items():
        src = _summarize_section_source(prov, flist)
        if src:
            sources[sec] = src

    # Also surface location & tablet_display section summaries for status compatibility
    _, _, loc_src = resolve_effective_location_and_schedule(device, config)
    if "location" in loc_src:
        sources["location"] = loc_src["location"]
    _, td_src = resolve_effective_tablet_display(device, config)
    if td_src:
        sources["tablet_display"] = td_src

    return base, sources


def resolve_effective_tablet_display(
    device: DeviceProfile,
    config: DashboardConfig,
) -> tuple[Dict[str, Any], Optional[str]]:
    """Sparsely resolve Tablet Display & Layout overrides (hardware W/H & HiDPI Scale stay per-device)."""
    policies = _ordered_assigned_policies(device, config)
    specs = [
        ("tablet_orientation", "orientation"),
        ("tablet_theme", "theme"),
        ("tablet_idle_return_seconds", "idle_return_seconds"),
        ("tablet_padding_px", "padding_px"),
        ("tablet_gap_px", "gap_px"),
        ("tablet_is_eink_webview", "is_eink_webview"),
    ]
    defaults = {
        "orientation": device.orientation,
        "theme": device.theme,
        "idle_return_seconds": device.idle_return_seconds if device.idle_return_seconds is not None else config.tablet_display.idle_return_seconds,
        "padding_px": device.padding_px if device.padding_px is not None else config.tablet_display.padding_px,
        "gap_px": device.gap_px if device.gap_px is not None else config.tablet_display.gap_px,
        "is_eink_webview": bool(device.eink_webview),
    }
    eff_vals, prov = _resolve_sparse_fields(policies, specs, defaults)
    updates: Dict[str, Any] = {}
    for pol_attr, out_key in specs:
        if prov[pol_attr]["source_type"] == "policy":
            val = eff_vals[out_key]
            if out_key in ("idle_return_seconds", "padding_px", "gap_px"):
                updates[out_key] = int(val)
            elif out_key == "is_eink_webview":
                updates[out_key] = bool(val)
            else:
                updates[out_key] = val
    source = _summarize_section_source(prov, [p for p, _ in specs])
    return updates, source


def resolve_effective_eink_settings(
    device: DeviceProfile,
    config: DashboardConfig,
) -> tuple[Any, Any, Any, Dict[str, str]]:
    """Sparsely merge assigned E-Ink policy settings (display, power, touch) in priority order."""
    disp = config.display.model_copy(deep=True)
    gest = config.gestures.model_copy(deep=True)
    bs = config.battery_save.model_copy(deep=True)
    policies = _ordered_assigned_policies(device, config)
    sources: Dict[str, str] = {}

    disp_specs = [
        ("eink_orientation", "orientation"),
        ("eink_frontlight", "kindle_fl_intensity"),
        ("eink_theme", "theme"),
        ("eink_contrast", "contrast"),
        ("eink_padding_px", "padding_px"),
        ("eink_gap_px", "gap_px"),
        ("eink_dither", "dither"),
        ("eink_fast_page_flip", "fast_page_flip"),
        ("eink_clean_every_n_flips", "clean_every_n_flips"),
        ("eink_page_transition", "page_transition"),
        ("eink_standby_page_id", "standby_page_id"),
        ("eink_standby_wake_on_tap", "standby_wake_on_tap"),
        ("eink_fl_timeout_seconds", "fl_timeout_seconds"),
        ("eink_fl_always_on_usb", "fl_always_on_usb"),
    ]
    disp_defaults = {k: getattr(disp, k) for _, k in disp_specs}
    disp_vals, disp_prov = _resolve_sparse_fields(policies, disp_specs, disp_defaults)
    for k, v in disp_vals.items():
        setattr(disp, k, v)

    bs_specs = [
        ("eink_bs_enabled", "enabled"),
        ("eink_bs_low_pct", "low_threshold_percent"),
        ("eink_bs_hyst_pct", "hysteresis_percent"),
        ("eink_bs_interval_min", "interval_minutes"),
        ("eink_bs_pause_live", "pause_live_updates"),
        ("eink_bs_fl_override", "frontlight_override"),
        ("eink_bs_low_fl", "low_fl_intensity"),
        ("eink_bs_crit_enabled", "critical_enabled"),
        ("eink_bs_crit_pct", "critical_threshold_percent"),
        ("eink_bs_crit_wake_min", "critical_wake_minutes"),
    ]
    bs_defaults = {k: getattr(bs, k) for _, k in bs_specs}
    bs_vals, bs_prov = _resolve_sparse_fields(policies, bs_specs, bs_defaults)
    for k, v in bs_vals.items():
        setattr(bs, k, v)

    gest_specs = [
        ("eink_power_double_press", "power_double_press"),
        ("eink_power_triple_press", "power_triple_press"),
        ("eink_gest_enabled", "enabled"),
        ("eink_hot_corner_tl", "hot_corner_tl"),
        ("eink_hot_corner_tr", "hot_corner_tr"),
        ("eink_hot_corner_bl", "hot_corner_bl"),
        ("eink_hot_corner_br", "hot_corner_br"),
        ("eink_long_press", "long_press"),
        ("eink_manual_hold_minutes", "manual_hold_minutes"),
        ("eink_widget_scroll", "widget_scroll_enabled"),
        ("eink_interactive_widgets", "interactive_widgets"),
        ("eink_show_hc_indicators", "show_hot_corner_indicators"),
        ("eink_hc_icon_size", "hot_corner_icon_size_px"),
        ("eink_hc_inset", "hot_corner_inset_px"),
        ("eink_show_feedback", "show_gesture_feedback"),
    ]
    gest_defaults = {k: getattr(gest, k) for _, k in gest_specs}
    gest_vals, gest_prov = _resolve_sparse_fields(policies, gest_specs, gest_defaults)
    for k, v in gest_vals.items():
        setattr(gest, k, v)

    # Jump page targets: highest-priority policy setting a key wins
    merged_targets = dict(gest.jump_page_targets or {})
    seen_jkeys: set[str] = set()
    for pol in policies:
        for k, v in (pol.eink_jump_page_targets or {}).items():
            if k not in seen_jkeys and v:
                merged_targets[k] = v
                seen_jkeys.add(k)
    gest.jump_page_targets = merged_targets

    all_prov = {**disp_prov, **bs_prov, **gest_prov}
    eink_disp_src = _summarize_section_source(all_prov, [p for p, _ in disp_specs[:10]])
    if eink_disp_src:
        sources["eink_display"] = eink_disp_src
    eink_pow_src = _summarize_section_source(
        all_prov,
        [p for p, _ in disp_specs[10:]] + [p for p, _ in bs_specs] + ["eink_power_double_press", "eink_power_triple_press"],
    )
    if eink_pow_src:
        sources["eink_power"] = eink_pow_src
    eink_touch_src = _summarize_section_source(all_prov, [p for p, _ in gest_specs[2:]])
    if eink_touch_src:
        sources["eink_touch"] = eink_touch_src

    return disp, gest, bs, sources


def resolve_effective_location_and_schedule(
    device: DeviceProfile,
    config: DashboardConfig,
) -> tuple[Any, Any, Dict[str, str]]:
    """Sparsely merge assigned policy Location & Schedule fields over global config defaults."""
    loc = config.location.model_copy(deep=True)
    sched = config.schedule.model_copy(deep=True)
    policies = _ordered_assigned_policies(device, config)
    sources: Dict[str, str] = {}

    loc_specs = [
        ("location_name", "location_name"),
        ("latitude", "latitude"),
        ("longitude", "longitude"),
        ("units", "units"),
    ]
    loc_defaults = {k: getattr(loc, k) for _, k in loc_specs}
    loc_vals, loc_prov = _resolve_sparse_fields(policies, loc_specs, loc_defaults)
    for k, v in loc_vals.items():
        setattr(loc, k, v)

    tz_vals, tz_prov = _resolve_sparse_fields(policies, [("timezone", "timezone")], {"timezone": sched.timezone})
    sched.timezone = tz_vals["timezone"]

    sched_specs = [
        ("schedule_interval_minutes", "interval_minutes"),
        ("schedule_mode", "mode"),
    ]
    sched_defaults = {k: getattr(sched, k) for _, k in sched_specs}
    sched_vals, sched_prov = _resolve_sparse_fields(policies, sched_specs, sched_defaults)
    for k, v in sched_vals.items():
        setattr(sched, k, v)

    qh_specs = [
        ("quiet_hours_enabled", "enabled"),
        ("quiet_start_hour", "start_hour"),
        ("quiet_end_hour", "end_hour"),
        ("quiet_interval_minutes", "interval_minutes"),
        ("quiet_fl_intensity", "quiet_fl_intensity"),
        ("quiet_fl_override", "frontlight_override"),
    ]
    qh_defaults = {k: getattr(sched.quiet_hours, k) for _, k in qh_specs}
    qh_vals, qh_prov = _resolve_sparse_fields(policies, qh_specs, qh_defaults)
    for k, v in qh_vals.items():
        setattr(sched.quiet_hours, k, v)

    loc_src = _summarize_section_source({**loc_prov, **tz_prov}, ["location_name", "latitude", "longitude", "units", "timezone"])
    if loc_src:
        sources["location"] = loc_src
    qh_src = _summarize_section_source({**sched_prov, **qh_prov}, [p for p, _ in sched_specs] + [p for p, _ in qh_specs])
    if qh_src:
        sources["quiet_hours"] = qh_src

    return loc, sched, sources


def resolve_effective_page_ids(
    device: DeviceProfile,
    config: DashboardConfig,
) -> tuple[List[str], Dict[str, str]]:
    """Resolve effective ordered page_ids via additive union of direct device assignments + priority-ordered policies."""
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

    for pol in _ordered_assigned_policies(device, config):
        if not pol.page_ids:
            continue
        for pid in pol.page_ids:
            _add(pid, pol.name)

    return ordered, page_sources


def resolve_effective_policy_detail(
    device: DeviceProfile,
    config: DashboardConfig,
) -> Dict[str, Any]:
    """Return complete per-field effective values, winning policy provenance, conflicts, and additive unions."""
    policies = _ordered_assigned_policies(device, config)
    field_sources: Dict[str, Dict[str, Any]] = {}

    # Shared: Location & Timezone
    loc = config.location
    sched = config.schedule
    loc_specs = [
        ("location_name", "location_name"),
        ("latitude", "latitude"),
        ("longitude", "longitude"),
        ("units", "units"),
        ("timezone", "timezone"),
    ]
    _, loc_prov = _resolve_sparse_fields(
        policies,
        loc_specs,
        {
            "location_name": loc.location_name,
            "latitude": loc.latitude,
            "longitude": loc.longitude,
            "units": loc.units,
            "timezone": sched.timezone,
        },
    )
    field_sources.update(loc_prov)

    if device.kind == "tablet":
        ak = device.android_kiosk
        fleet_def = config.tablet_defaults
        td = config.tablet_display
        tab_specs = [
            ("quiet_mode", "quiet_mode"),
            ("quiet_use_custom_hours", "quiet_use_custom_hours"),
            ("quiet_start_hour", "quiet_start_hour"),
            ("quiet_end_hour", "quiet_end_hour"),
            ("quiet_brightness", "quiet_brightness"),
            ("day_brightness", "day_brightness"),
            ("auto_brightness", "auto_brightness"),
            ("tablet_orientation", "tablet_orientation"),
            ("tablet_theme", "tablet_theme"),
            ("tablet_idle_return_seconds", "tablet_idle_return_seconds"),
            ("tablet_padding_px", "tablet_padding_px"),
            ("tablet_gap_px", "tablet_gap_px"),
            ("tablet_is_eink_webview", "tablet_is_eink_webview"),
            ("motion_wake_enabled", "motion_wake_enabled"),
            ("motion_sensitivity", "motion_sensitivity"),
            ("motion_wake_in_quiet_hours", "motion_wake_in_quiet_hours"),
            ("motion_timeout_seconds", "motion_timeout_seconds"),
            ("kiosk_pin", "kiosk_pin"),
            ("lock_task_enabled", "lock_task_enabled"),
            ("disallow_volume_keys", "disallow_volume_keys"),
            ("disallow_usb_file_transfer", "disallow_usb_file_transfer"),
            ("disallow_factory_reset", "disallow_factory_reset"),
            ("disallow_mount_physical_media", "disallow_mount_physical_media"),
            ("orientation_lock", "orientation_lock"),
            ("reboot_schedule", "reboot_schedule"),
            ("reboot_hour", "reboot_hour"),
            ("reboot_weekday", "reboot_weekday"),
        ]
        tab_defaults = {
            "quiet_mode": _tablet_fallback_val(ak, fleet_def, "quiet_mode"),
            "quiet_use_custom_hours": False,
            "quiet_start_hour": config.schedule.quiet_hours.start_hour,
            "quiet_end_hour": config.schedule.quiet_hours.end_hour,
            "quiet_brightness": _tablet_fallback_val(ak, fleet_def, "quiet_brightness"),
            "day_brightness": _tablet_fallback_val(ak, fleet_def, "day_brightness"),
            "auto_brightness": _tablet_fallback_val(ak, fleet_def, "auto_brightness"),
            "tablet_orientation": td.orientation,
            "tablet_theme": td.theme,
            "tablet_idle_return_seconds": td.idle_return_seconds,
            "tablet_padding_px": td.padding_px,
            "tablet_gap_px": td.gap_px,
            "tablet_is_eink_webview": bool(td.is_eink_webview),
            "motion_wake_enabled": _tablet_fallback_val(ak, fleet_def, "motion_wake_enabled"),
            "motion_sensitivity": _tablet_fallback_val(ak, fleet_def, "motion_sensitivity"),
            "motion_wake_in_quiet_hours": _tablet_fallback_val(ak, fleet_def, "motion_wake_in_quiet_hours"),
            "motion_timeout_seconds": _tablet_fallback_val(ak, fleet_def, "motion_timeout_seconds"),
            "kiosk_pin": _tablet_fallback_val(ak, fleet_def, "kiosk_pin"),
            "lock_task_enabled": _tablet_fallback_val(ak, fleet_def, "lock_task_enabled"),
            "disallow_volume_keys": _tablet_fallback_val(ak, fleet_def, "disallow_volume_keys"),
            "disallow_usb_file_transfer": _tablet_fallback_val(ak, fleet_def, "disallow_usb_file_transfer"),
            "disallow_factory_reset": _tablet_fallback_val(ak, fleet_def, "disallow_factory_reset"),
            "disallow_mount_physical_media": _tablet_fallback_val(ak, fleet_def, "disallow_mount_physical_media"),
            "orientation_lock": _tablet_fallback_val(ak, fleet_def, "orientation_lock"),
            "reboot_schedule": _tablet_fallback_val(ak, fleet_def, "reboot_schedule"),
            "reboot_hour": _tablet_fallback_val(ak, fleet_def, "reboot_hour"),
            "reboot_weekday": _tablet_fallback_val(ak, fleet_def, "reboot_weekday"),
        }
        _, tab_prov = _resolve_sparse_fields(policies, tab_specs, tab_defaults)
        field_sources.update(tab_prov)
    else:
        disp = config.display
        gest = config.gestures
        bs = config.battery_save
        qh = sched.quiet_hours
        eink_specs = [
            ("schedule_interval_minutes", "schedule_interval_minutes"),
            ("schedule_mode", "schedule_mode"),
            ("quiet_hours_enabled", "quiet_hours_enabled"),
            ("quiet_start_hour", "quiet_start_hour"),
            ("quiet_end_hour", "quiet_end_hour"),
            ("quiet_interval_minutes", "quiet_interval_minutes"),
            ("quiet_fl_intensity", "quiet_fl_intensity"),
            ("quiet_fl_override", "quiet_fl_override"),
            ("eink_orientation", "eink_orientation"),
            ("eink_frontlight", "eink_frontlight"),
            ("eink_theme", "eink_theme"),
            ("eink_contrast", "eink_contrast"),
            ("eink_padding_px", "eink_padding_px"),
            ("eink_gap_px", "eink_gap_px"),
            ("eink_dither", "eink_dither"),
            ("eink_fast_page_flip", "eink_fast_page_flip"),
            ("eink_clean_every_n_flips", "eink_clean_every_n_flips"),
            ("eink_page_transition", "eink_page_transition"),
            ("eink_standby_page_id", "eink_standby_page_id"),
            ("eink_standby_wake_on_tap", "eink_standby_wake_on_tap"),
            ("eink_fl_timeout_seconds", "eink_fl_timeout_seconds"),
            ("eink_fl_always_on_usb", "eink_fl_always_on_usb"),
            ("eink_power_double_press", "eink_power_double_press"),
            ("eink_power_triple_press", "eink_power_triple_press"),
            ("eink_bs_enabled", "eink_bs_enabled"),
            ("eink_bs_low_pct", "eink_bs_low_pct"),
            ("eink_bs_hyst_pct", "eink_bs_hyst_pct"),
            ("eink_bs_interval_min", "eink_bs_interval_min"),
            ("eink_bs_pause_live", "eink_bs_pause_live"),
            ("eink_bs_fl_override", "eink_bs_fl_override"),
            ("eink_bs_low_fl", "eink_bs_low_fl"),
            ("eink_bs_crit_enabled", "eink_bs_crit_enabled"),
            ("eink_bs_crit_pct", "eink_bs_crit_pct"),
            ("eink_bs_crit_wake_min", "eink_bs_crit_wake_min"),
            ("eink_gest_enabled", "eink_gest_enabled"),
            ("eink_hot_corner_tl", "eink_hot_corner_tl"),
            ("eink_hot_corner_tr", "eink_hot_corner_tr"),
            ("eink_hot_corner_bl", "eink_hot_corner_bl"),
            ("eink_hot_corner_br", "eink_hot_corner_br"),
            ("eink_long_press", "eink_long_press"),
            ("eink_manual_hold_minutes", "eink_manual_hold_minutes"),
            ("eink_widget_scroll", "eink_widget_scroll"),
            ("eink_interactive_widgets", "eink_interactive_widgets"),
            ("eink_show_hc_indicators", "eink_show_hc_indicators"),
            ("eink_hc_icon_size", "eink_hc_icon_size"),
            ("eink_hc_inset", "eink_hc_inset"),
            ("eink_show_feedback", "eink_show_feedback"),
        ]
        eink_defaults = {
            "schedule_interval_minutes": sched.interval_minutes,
            "schedule_mode": sched.mode,
            "quiet_hours_enabled": qh.enabled,
            "quiet_start_hour": qh.start_hour,
            "quiet_end_hour": qh.end_hour,
            "quiet_interval_minutes": qh.interval_minutes,
            "quiet_fl_intensity": qh.quiet_fl_intensity,
            "quiet_fl_override": qh.frontlight_override,
            "eink_orientation": disp.orientation,
            "eink_frontlight": disp.kindle_fl_intensity,
            "eink_theme": disp.theme,
            "eink_contrast": disp.contrast,
            "eink_padding_px": disp.padding_px,
            "eink_gap_px": disp.gap_px,
            "eink_dither": disp.dither,
            "eink_fast_page_flip": disp.fast_page_flip,
            "eink_clean_every_n_flips": disp.clean_every_n_flips,
            "eink_page_transition": disp.page_transition,
            "eink_standby_page_id": disp.standby_page_id,
            "eink_standby_wake_on_tap": disp.standby_wake_on_tap,
            "eink_fl_timeout_seconds": disp.fl_timeout_seconds,
            "eink_fl_always_on_usb": disp.fl_always_on_usb,
            "eink_power_double_press": gest.power_double_press,
            "eink_power_triple_press": gest.power_triple_press,
            "eink_bs_enabled": bs.enabled,
            "eink_bs_low_pct": bs.low_threshold_percent,
            "eink_bs_hyst_pct": bs.hysteresis_percent,
            "eink_bs_interval_min": bs.interval_minutes,
            "eink_bs_pause_live": bs.pause_live_updates,
            "eink_bs_fl_override": bs.frontlight_override,
            "eink_bs_low_fl": bs.low_fl_intensity,
            "eink_bs_crit_enabled": bs.critical_enabled,
            "eink_bs_crit_pct": bs.critical_threshold_percent,
            "eink_bs_crit_wake_min": bs.critical_wake_minutes,
            "eink_gest_enabled": gest.enabled,
            "eink_hot_corner_tl": gest.hot_corner_tl,
            "eink_hot_corner_tr": gest.hot_corner_tr,
            "eink_hot_corner_bl": gest.hot_corner_bl,
            "eink_hot_corner_br": gest.hot_corner_br,
            "eink_long_press": gest.long_press,
            "eink_manual_hold_minutes": gest.manual_hold_minutes,
            "eink_widget_scroll": gest.widget_scroll_enabled,
            "eink_interactive_widgets": gest.interactive_widgets,
            "eink_show_hc_indicators": gest.show_hot_corner_indicators,
            "eink_hc_icon_size": gest.hot_corner_icon_size_px,
            "eink_hc_inset": gest.hot_corner_inset_px,
            "eink_show_feedback": gest.show_gesture_feedback,
        }
        _, eink_prov = _resolve_sparse_fields(policies, eink_specs, eink_defaults)
        field_sources.update(eink_prov)

    # Additive unions: allowed_packages & page_ids
    pkg_items: List[Dict[str, Any]] = []
    pkg_by_name: Dict[str, List[str]] = {}
    for pol in policies:
        for pkg in pol.allowed_packages or []:
            p = str(pkg or "").strip()
            if not p:
                continue
            pkg_by_name.setdefault(p, [])
            if pol.name not in pkg_by_name[p]:
                pkg_by_name[p].append(pol.name)
    if pkg_by_name:
        for p, pnames in pkg_by_name.items():
            pkg_items.append({"package": p, "policies": pnames})
    else:
        for p in device.android_kiosk.allowed_packages or []:
            pkg_items.append({"package": p, "policies": ["Device default"]})

    eff_page_ids, page_sources = resolve_effective_page_ids(device, config)
    page_pool = (config.tablet_pages or []) if device.kind == "tablet" else (config.pages or [])
    page_names = {p.id: p.name for p in page_pool}
    page_contributors: Dict[str, List[str]] = {}
    for pid in device.page_ids or []:
        if pid in page_names:
            page_contributors.setdefault(pid, []).append("Direct")
    for pol in policies:
        for pid in pol.page_ids or []:
            if pid in page_names:
                lst = page_contributors.setdefault(pid, [])
                if pol.name not in lst:
                    lst.append(pol.name)
    page_items = [
        {"id": pid, "name": page_names.get(pid, pid), "sources": page_contributors.get(pid, [page_sources.get(pid, "Direct")])}
        for pid in eff_page_ids
    ]

    conflicts = [
        {
            "field": fname,
            "winner_policy_id": info["policy_id"],
            "winner_policy_name": info["policy_name"],
            "winner_priority": info["priority"],
            "winner_value": info["value"],
            "overridden": info["overridden"],
        }
        for fname, info in field_sources.items()
        if info.get("overridden")
    ]

    return {
        "device_id": device.id,
        "device_name": device.name,
        "device_kind": device.kind,
        "assigned_policies": [
            {"id": p.id, "name": p.name, "priority": int(p.priority or 100), "target": p.target}
            for p in policies
        ],
        "field_sources": field_sources,
        "allowed_packages": pkg_items,
        "pages": page_items,
        "conflicts": conflicts,
    }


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
        "auto_screen_off_enabled": bool(ak.auto_screen_off_enabled),
        "auto_screen_off_seconds": int(ak.auto_screen_off_seconds),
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

    async def broadcast_push_event(
        self,
        event_type: str,
        payload: Optional[Dict[str, Any]] = None,
        *,
        device_id: Optional[str] = None,
    ) -> int:
        """Fire-and-forget push notification over connected native tablet WebSockets."""
        frame = {
            "type": "push",
            "event": event_type,
            "payload": payload or {},
            "ts": datetime.now(timezone.utc).isoformat(),
        }
        targets = (
            [self._sessions[device_id]]
            if device_id and device_id in self._sessions
            else list(self._sessions.values())
        )
        sent = 0
        for sess in targets:
            try:
                await sess.websocket.send_json(frame)
                sent += 1
            except Exception:
                continue
        return sent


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
