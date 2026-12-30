from __future__ import annotations

import re
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field, field_validator, model_validator

RESERVED_URL_SLUGS = frozenset({
    "api",
    "kiosk",
    "eink",
    "kindle",
    "mdm",
    "docs",
    "redoc",
    "openapi.json",
    "static",
    "assets",
    "favicon.svg",
    "logo.svg",
    "style.css",
    "app.js",
    "kiosk.js",
    "kiosk-games.js",
    "eink.js",
    "kiosk.webmanifest",
    "index.html",
    "kiosk.html",
    "eink.html",
})

_URL_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")


def normalize_url_slug(raw: Any) -> str:
    s = str(raw or "").strip().strip("/").lower()
    if not s:
        return ""
    s = re.sub(r"[\s_]+", "-", s)
    s = re.sub(r"-{2,}", "-", s).strip("-")
    if not _URL_SLUG_RE.match(s):
        raise ValueError(
            "Custom URL path must contain only lowercase letters, numbers, and hyphens (max 48 chars)."
        )
    if s in RESERVED_URL_SLUGS:
        raise ValueError(f"Custom URL path '/{s}/' is reserved.")
    return s


WidgetType = Literal[
    "clock",
    "date",
    "weather",
    "hourly_weather",
    "sun_moon_aqi",
    "calendar",
    "feeds",
    "todos",
    "quote",
    "stocks",
    "countdown",
    "workday",
    "world_clock",
    "uptime",
    "photo",
    "mini_calendar",
    "habits",
    "qrcode",
    "on_this_day",
    "local_events",
    "sports",
    "home_assistant",
    "ha_camera",
    "philips_hue",
    "battery",
    "status_bar",
    "ai_briefing",
    "ai_prompt",
    "kiosk_launcher",
    "kiosk_games",
]


class WidgetConfig(BaseModel):
    id: str
    type: WidgetType
    title: str = ""
    x: int = Field(ge=0, le=11, default=0)
    y: int = Field(ge=0, le=15, default=0)
    w: int = Field(ge=1, le=12, default=6)
    h: int = Field(ge=1, le=16, default=4)
    x_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    y_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    w_pct: Optional[float] = Field(default=None, ge=2.0, le=100.0)
    h_pct: Optional[float] = Field(default=None, ge=2.0, le=100.0)
    z_index: int = Field(default=1, ge=0, le=100)
    transparent_bg: bool = False
    backdrop: Literal["solid", "scrim", "glass", "transparent", "halo", "inverted"] = "glass"
    show_border: bool = True
    auto_scale: bool = True
    font_scale: float = Field(ge=0.5, le=4.0, default=1.0)
    align_h: Literal["auto", "left", "center", "right"] = "auto"
    align_v: Literal["auto", "top", "center", "bottom"] = "auto"
    accent_color: str = ""
    card_tint: Literal["neutral", "tinted", "gradient"] = "neutral"
    tint_opacity: float = Field(default=0.42, ge=0.05, le=1.0)
    text_color: str = ""
    settings: Dict[str, Any] = Field(default_factory=dict)


BackgroundKind = Literal[
    "none",
    "mountain_layers",
    "bauhaus_geo",
    "wave_ribbons",
    "isometric_cubes",
    "sunburst_halftone",
    "circuit_minimal",
    "zen_ripples",
    "dots",
    "grid",
    "ruled",
    "hatch",
    "topo",
    "stars",
    "botanical",
    "mcm_bauhaus",
    "mcm_breezeblock",
    "mcm_walnut",
    "mcm_starburst",
    "great_wave",
    "pine_ink",
    "fuji_mist",
    "tetons",
    "yosemite",
    "celestial",
    "haeckel_flora",
    "uploaded",
    "bing",
    "nasa_apod",
    "artic",
    "met",
    "wikimedia",
    "xkcd",
    "rss_image",
    "ai_art",
    "ai_weather_art",
    "ai_comic",
    "video",
]


class PageBackground(BaseModel):
    kind: BackgroundKind = "none"
    opacity: float = Field(default=1.0, ge=0.05, le=1.0)
    brightness: float = Field(default=1.0, ge=0.4, le=1.8)
    blur_px: int = Field(default=0, ge=0, le=8)
    fit: Literal["cover", "contain"] = "cover"
    rotation: Literal["daily", "refresh"] = "daily"
    dither: bool = True
    show_caption: bool = False
    photo_id: Optional[str] = None
    video_id: Optional[str] = None
    rss_url: str = ""
    ai_prompt: str = ""


class PageSchedule(BaseModel):
    start_hour: int = Field(ge=0, le=23, default=0)
    end_hour: int = Field(ge=0, le=24, default=24)


class PageStatusBar(BaseModel):
    enabled: bool = False
    position: Literal["top", "bottom"] = "top"
    style: Literal["bar", "pill"] = "bar"
    backdrop: Literal["solid", "scrim", "glass", "transparent", "halo", "inverted"] = "glass"
    show_battery: bool = True
    show_wifi: bool = True
    show_page: bool = True
    show_clock: bool = True
    show_frontlight: bool = True
    show_updated: bool = False
    use_24h: bool = False
    accent_color: str = ""
    card_tint: Literal["neutral", "tinted"] = "neutral"
    tint_opacity: float = Field(default=0.42, ge=0.05, le=1.0)
    text_color: str = ""


class PageConfig(BaseModel):
    id: str
    name: str
    enabled: bool = True
    theme: Optional[
        Literal[
            "light",
            "dark",
            "auto",
            "ambient_dark",
            "glass_light",
            "ambient_auto",
            "mcm_light",
            "mcm_dark",
            "mcm_auto",
            "antique_os",
            "orchard_os",
            "broadsheet",
        ]
    ] = None
    schedule: PageSchedule = Field(default_factory=PageSchedule)
    background: PageBackground = Field(default_factory=PageBackground)
    status_bar: PageStatusBar = Field(default_factory=PageStatusBar)
    widgets: List[WidgetConfig] = Field(default_factory=list)


class QuietHoursConfig(BaseModel):
    enabled: bool = True
    start_hour: int = Field(ge=0, le=23, default=23)
    end_hour: int = Field(ge=0, le=23, default=6)
    interval_minutes: int = Field(ge=15, le=360, default=60)
    frontlight_override: bool = True
    quiet_fl_intensity: int = Field(ge=0, le=24, default=0)


class ScheduleConfig(BaseModel):
    interval_minutes: int = Field(ge=1, le=360, default=15)
    mode: Literal["rotate", "schedule"] = "schedule"
    quiet_hours: QuietHoursConfig = Field(default_factory=QuietHoursConfig)
    timezone: str = "America/New_York"


OrientationMode = Literal["portrait", "landscape_cw", "landscape_ccw"]
ThemeMode = Literal["light", "dark", "auto", "antique_os", "orchard_os", "broadsheet"]
PageTransitionMode = Literal[
    "instant",
    "sweep_lr",
    "sweep_tb",
    "diagonal",
    "mosaic",
    "checkerboard",
    "ripple",
    "spiral",
    "curtain",
    "random",
]


class DisplayConfig(BaseModel):
    width: int = 758
    height: int = 1024
    orientation: OrientationMode = "portrait"
    theme: ThemeMode = "light"
    dither: bool = False
    contrast: float = Field(ge=0.5, le=2.0, default=1.15)
    kindle_ip: str = ""
    kindle_fl_intensity: int = Field(ge=0, le=24, default=0)
    fl_timeout_seconds: int = Field(ge=0, le=3600, default=0)
    fl_always_on_usb: bool = True
    padding_px: int = Field(ge=0, le=32, default=14)
    gap_px: int = Field(ge=0, le=24, default=10)
    standby_page_id: str = ""
    standby_wake_on_tap: bool = True
    fast_page_flip: bool = True
    clean_every_n_flips: int = Field(ge=0, le=50, default=6)
    page_transition: PageTransitionMode = "sweep_lr"


GestureAction = Literal[
    "open_settings",
    "open_page_chooser",
    "next_page",
    "prev_page",
    "refresh",
    "cycle_frontlight",
    "toggle_theme",
    "cycle_orientation",
    "jump_watchface",
    "exit_dashboard",
    "disabled",
]


class GesturesConfig(BaseModel):
    enabled: bool = True
    swipe_left: GestureAction = "next_page"
    swipe_right: GestureAction = "prev_page"
    swipe_down: GestureAction = "disabled"
    swipe_up: GestureAction = "disabled"
    long_press: GestureAction = "exit_dashboard"
    power_double_press: GestureAction = "disabled"
    power_triple_press: GestureAction = "disabled"
    hot_corner_tl: GestureAction = "disabled"
    hot_corner_tr: GestureAction = "open_settings"
    hot_corner_bl: GestureAction = "prev_page"
    hot_corner_br: GestureAction = "next_page"
    jump_page_targets: Dict[str, str] = Field(default_factory=dict)
    manual_hold_minutes: int = Field(ge=-1, le=1440, default=60)
    show_gesture_feedback: bool = True
    show_hot_corner_indicators: bool = True
    hot_corner_icon_size_px: int = Field(ge=10, le=32, default=16)
    hot_corner_inset_px: int = Field(ge=4, le=60, default=22)
    widget_scroll_enabled: bool = True
    interactive_widgets: bool = True


class LocationConfig(BaseModel):
    location_name: str = "New York"
    latitude: float = 40.7128
    longitude: float = -74.0060
    units: Literal["imperial", "metric"] = "imperial"


class HomeAssistantConfig(BaseModel):
    url: str = "http://homeassistant.local:8123"
    token: str = ""
    live_refresh_seconds: int = Field(ge=0, le=3600, default=60)


class HueBridgeConfig(BaseModel):
    id: str
    name: str = "Hue Bridge"
    ip: str = ""
    app_key: str = ""
    bridge_id: str = ""
    enabled: bool = True


class PhilipsHueConfig(BaseModel):
    bridges: List[HueBridgeConfig] = Field(default_factory=list)
    live_refresh_seconds: int = Field(ge=0, le=3600, default=60)


AIProvider = Literal["gemini", "anthropic", "openai", "openai_compatible"]


class AIConfig(BaseModel):
    enabled: bool = True
    provider: AIProvider = "gemini"
    api_key: str = ""
    base_url: str = ""
    text_model: str = "gemini-3.5-flash-lite"
    image_model: str = "gemini-3.1-flash-lite-image"


BatterySaveStage = Literal["off", "low", "critical"]


class BatterySaveConfig(BaseModel):
    enabled: bool = True
    low_threshold_percent: int = Field(ge=5, le=80, default=20)
    hysteresis_percent: int = Field(ge=1, le=20, default=5)
    interval_minutes: int = Field(ge=15, le=360, default=60)
    pause_live_updates: bool = True
    frontlight_override: bool = False
    low_fl_intensity: int = Field(ge=0, le=24, default=4)
    critical_enabled: bool = True
    critical_threshold_percent: int = Field(ge=3, le=50, default=10)
    critical_wake_minutes: int = Field(ge=15, le=360, default=60)


class TabletDisplayConfig(BaseModel):
    width: int = Field(ge=640, le=3840, default=2000)
    height: int = Field(ge=480, le=2160, default=1200)
    orientation: Literal["landscape_cw", "portrait"] = "landscape_cw"
    theme: Literal["ambient_dark", "ambient_auto", "glass_light", "mcm_light", "mcm_dark", "mcm_auto", "antique_os", "orchard_os"] = "ambient_dark"
    refresh_seconds: int = Field(ge=15, le=3600, default=60)
    idle_return_seconds: int = Field(ge=0, le=3600, default=180)
    padding_px: int = Field(ge=0, le=64, default=28)
    gap_px: int = Field(ge=0, le=40, default=18)
    is_eink_webview: bool = False


TabletQuietMode = Literal["off", "dim", "screen_off", "blackout"]
MotionSensitivity = Literal["low", "medium", "high"]


class AndroidKioskConfig(BaseModel):
    enabled: bool = False
    agent_token: str = ""
    kiosk_pin: str = "0000"
    lock_task_enabled: bool = True
    allowed_packages: List[str] = Field(default_factory=list)
    quiet_mode: TabletQuietMode = "off"
    quiet_use_custom_hours: bool = False
    quiet_start_hour: int = Field(ge=0, le=23, default=23)
    quiet_end_hour: int = Field(ge=0, le=23, default=6)
    quiet_brightness: int = Field(ge=0, le=255, default=15)
    day_brightness: int = Field(ge=1, le=255, default=180)
    auto_brightness: bool = False
    auto_screen_off_enabled: bool = False
    auto_screen_off_seconds: int = Field(ge=15, le=7200, default=300)
    motion_wake_enabled: bool = False
    motion_sensitivity: MotionSensitivity = "medium"
    motion_wake_in_quiet_hours: bool = False
    motion_timeout_seconds: int = Field(ge=0, le=3600, default=120)
    disallow_volume_keys: bool = False
    disallow_usb_file_transfer: bool = False
    disallow_factory_reset: bool = False
    disallow_mount_physical_media: bool = False
    orientation_lock: Literal["auto", "landscape", "portrait"] = "auto"
    reboot_schedule: Literal["off", "daily", "weekly"] = "off"
    reboot_hour: int = Field(ge=0, le=23, default=4)
    reboot_weekday: int = Field(ge=0, le=6, default=6)
    policy_ids: List[str] = Field(default_factory=list)

    @field_validator("kiosk_pin", mode="before")
    @classmethod
    def _validate_kiosk_pin(cls, v: Any) -> str:
        s = re.sub(r"\D+", "", str(v or "").strip())
        if not s:
            return "0000"
        if len(s) < 4 or len(s) > 8:
            raise ValueError("Kiosk PIN must be 4 to 8 digits.")
        return s


class DeviceProfile(BaseModel):
    id: str
    name: str
    kind: Literal["eink", "tablet"] = "eink"
    hardware_id: str = "kindle_pw1"
    width: int = Field(ge=320, le=4096, default=758)
    height: int = Field(ge=320, le=4096, default=1024)
    scale_factor: float = Field(ge=0.5, le=3.0, default=1.0)
    orientation: OrientationMode = "portrait"
    color_eink: bool = False
    eink_webview: bool = False
    ip_address: str = ""
    theme: str = "auto"
    padding_px: Optional[int] = Field(default=None, ge=0, le=64)
    gap_px: Optional[int] = Field(default=None, ge=0, le=40)
    idle_return_seconds: Optional[int] = Field(default=None, ge=0, le=3600)
    page_transition: PageTransitionMode = "sweep_lr"
    page_ids: List[str] = Field(default_factory=list)
    url_slug: str = ""
    enabled: bool = True
    android_kiosk: AndroidKioskConfig = Field(default_factory=AndroidKioskConfig)

    @field_validator("url_slug", mode="before")
    @classmethod
    def _validate_url_slug(cls, v: Any) -> str:
        return normalize_url_slug(v)


MdmPolicyTarget = Literal["all", "tablet", "eink"]

MdmPolicySection = Literal[
    "location",
    "quiet_hours",
    "tablet_display",
    "motion_wake",
    "guardrails",
    "scheduled_reboot",
    "allowed_apps",
    "eink_display",
    "eink_power",
    "eink_touch",
    "pages",
]


POLICY_SECTION_FIELDS: Dict[str, List[str]] = {
    "location": [
        "location_name",
        "latitude",
        "longitude",
        "units",
        "timezone",
    ],
    "quiet_hours": [
        "schedule_interval_minutes",
        "schedule_mode",
        "quiet_hours_enabled",
        "quiet_interval_minutes",
        "quiet_fl_intensity",
        "quiet_fl_override",
        "quiet_mode",
        "quiet_use_custom_hours",
        "quiet_start_hour",
        "quiet_end_hour",
        "quiet_brightness",
        "day_brightness",
        "auto_brightness",
        "auto_screen_off_enabled",
        "auto_screen_off_seconds",
    ],
    "tablet_display": [
        "tablet_orientation",
        "tablet_theme",
        "tablet_idle_return_seconds",
        "tablet_padding_px",
        "tablet_gap_px",
        "tablet_is_eink_webview",
    ],
    "motion_wake": [
        "motion_wake_enabled",
        "motion_sensitivity",
        "motion_wake_in_quiet_hours",
        "motion_timeout_seconds",
    ],
    "guardrails": [
        "kiosk_pin",
        "lock_task_enabled",
        "disallow_volume_keys",
        "disallow_usb_file_transfer",
        "disallow_factory_reset",
        "disallow_mount_physical_media",
        "orientation_lock",
    ],
    "scheduled_reboot": [
        "reboot_schedule",
        "reboot_hour",
        "reboot_weekday",
    ],
    "allowed_apps": [
        "allowed_packages",
    ],
    "eink_display": [
        "eink_orientation",
        "eink_frontlight",
        "eink_theme",
        "eink_contrast",
        "eink_padding_px",
        "eink_gap_px",
        "eink_dither",
        "eink_fast_page_flip",
        "eink_clean_every_n_flips",
        "eink_page_transition",
    ],
    "eink_power": [
        "eink_standby_page_id",
        "eink_standby_wake_on_tap",
        "eink_fl_timeout_seconds",
        "eink_fl_always_on_usb",
        "eink_power_double_press",
        "eink_power_triple_press",
        "eink_bs_enabled",
        "eink_bs_low_pct",
        "eink_bs_hyst_pct",
        "eink_bs_interval_min",
        "eink_bs_pause_live",
        "eink_bs_fl_override",
        "eink_bs_low_fl",
        "eink_bs_crit_enabled",
        "eink_bs_crit_pct",
        "eink_bs_crit_wake_min",
    ],
    "eink_touch": [
        "eink_gest_enabled",
        "eink_hot_corner_tl",
        "eink_hot_corner_tr",
        "eink_hot_corner_bl",
        "eink_hot_corner_br",
        "eink_long_press",
        "eink_manual_hold_minutes",
        "eink_widget_scroll",
        "eink_interactive_widgets",
        "eink_show_hc_indicators",
        "eink_hc_icon_size",
        "eink_hc_inset",
        "eink_show_feedback",
    ],
    "pages": [
        "page_ids",
    ],
}

_EINK_POWER_JUMP_KEYS = ("power_double_press", "power_triple_press")
_EINK_TOUCH_JUMP_KEYS = ("hot_corner_tl", "hot_corner_tr", "hot_corner_bl", "hot_corner_br", "long_press")


class MdmPolicy(BaseModel):
    """Sparse tri-state MDM policy: each setting can be None (Not configured), False/Off, or True/value."""

    id: str
    name: str
    description: str = ""
    target: MdmPolicyTarget = "tablet"
    priority: int = Field(default=100, ge=1, le=10000)
    sparse_migrated: bool = False
    managed_sections: List[MdmPolicySection] = Field(default_factory=list)
    # Location & Timezone (Shared / Tablet / E-Ink)
    location_name: Optional[str] = None
    latitude: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    units: Optional[Literal["imperial", "metric"]] = None
    timezone: Optional[str] = None
    # Schedule & Quiet Hours (Tablet & E-Ink)
    schedule_interval_minutes: Optional[int] = Field(default=None, ge=1, le=360)
    schedule_mode: Optional[Literal["schedule", "rotate"]] = None
    quiet_hours_enabled: Optional[bool] = None
    quiet_interval_minutes: Optional[int] = Field(default=None, ge=15, le=360)
    quiet_fl_intensity: Optional[int] = Field(default=None, ge=0, le=24)
    quiet_fl_override: Optional[bool] = None
    quiet_mode: Optional[TabletQuietMode] = None
    quiet_use_custom_hours: Optional[bool] = None
    quiet_start_hour: Optional[int] = Field(default=None, ge=0, le=23)
    quiet_end_hour: Optional[int] = Field(default=None, ge=0, le=23)
    quiet_brightness: Optional[int] = Field(default=None, ge=0, le=255)
    day_brightness: Optional[int] = Field(default=None, ge=1, le=255)
    auto_brightness: Optional[bool] = None
    auto_screen_off_enabled: Optional[bool] = None
    auto_screen_off_seconds: Optional[int] = Field(default=None, ge=15, le=7200)
    # Tablet Display & Layout (Hardware W/H & HiDPI Scale stay per-device)
    tablet_orientation: Optional[Literal["landscape_cw", "portrait"]] = None
    tablet_theme: Optional[str] = None
    tablet_idle_return_seconds: Optional[int] = Field(default=None, ge=0, le=3600)
    tablet_padding_px: Optional[int] = Field(default=None, ge=0, le=64)
    tablet_gap_px: Optional[int] = Field(default=None, ge=0, le=40)
    tablet_is_eink_webview: Optional[bool] = None
    # Motion Wake (Tablet)
    motion_wake_enabled: Optional[bool] = None
    motion_sensitivity: Optional[MotionSensitivity] = None
    motion_wake_in_quiet_hours: Optional[bool] = None
    motion_timeout_seconds: Optional[int] = Field(default=None, ge=0, le=3600)
    # Guardrails & PIN (Tablet)
    kiosk_pin: Optional[str] = None
    lock_task_enabled: Optional[bool] = None
    disallow_volume_keys: Optional[bool] = None
    disallow_usb_file_transfer: Optional[bool] = None
    disallow_factory_reset: Optional[bool] = None
    disallow_mount_physical_media: Optional[bool] = None
    orientation_lock: Optional[Literal["auto", "landscape", "portrait"]] = None
    # Scheduled Reboot (Tablet)
    reboot_schedule: Optional[Literal["off", "daily", "weekly"]] = None
    reboot_hour: Optional[int] = Field(default=None, ge=0, le=23)
    reboot_weekday: Optional[int] = Field(default=None, ge=0, le=6)
    # E-Ink Display & Orientation (Hardware W/H, HiDPI Scale & Color E-Ink stay per-device)
    eink_orientation: Optional[Literal["portrait", "landscape_cw", "landscape_ccw"]] = None
    eink_frontlight: Optional[int] = Field(default=None, ge=0, le=24)
    eink_theme: Optional[str] = None
    eink_contrast: Optional[float] = Field(default=None, ge=0.7, le=1.8)
    eink_padding_px: Optional[int] = Field(default=None, ge=0, le=32)
    eink_gap_px: Optional[int] = Field(default=None, ge=0, le=24)
    eink_dither: Optional[bool] = None
    eink_fast_page_flip: Optional[bool] = None
    eink_clean_every_n_flips: Optional[int] = Field(default=None, ge=0, le=50)
    eink_page_transition: Optional[str] = None
    # E-Ink Power, Standby & Battery Save
    eink_standby_page_id: Optional[str] = None
    eink_standby_wake_on_tap: Optional[bool] = None
    eink_fl_timeout_seconds: Optional[int] = Field(default=None, ge=0, le=3600)
    eink_fl_always_on_usb: Optional[bool] = None
    eink_power_double_press: Optional[str] = None
    eink_power_triple_press: Optional[str] = None
    eink_bs_enabled: Optional[bool] = None
    eink_bs_low_pct: Optional[int] = Field(default=None, ge=5, le=80)
    eink_bs_hyst_pct: Optional[int] = Field(default=None, ge=1, le=20)
    eink_bs_interval_min: Optional[int] = Field(default=None, ge=15, le=360)
    eink_bs_pause_live: Optional[bool] = None
    eink_bs_fl_override: Optional[bool] = None
    eink_bs_low_fl: Optional[int] = Field(default=None, ge=0, le=24)
    eink_bs_crit_enabled: Optional[bool] = None
    eink_bs_crit_pct: Optional[int] = Field(default=None, ge=3, le=50)
    eink_bs_crit_wake_min: Optional[int] = Field(default=None, ge=15, le=360)
    # E-Ink Touch & Hot-Corners
    eink_gest_enabled: Optional[bool] = None
    eink_hot_corner_tl: Optional[str] = None
    eink_hot_corner_tr: Optional[str] = None
    eink_hot_corner_bl: Optional[str] = None
    eink_hot_corner_br: Optional[str] = None
    eink_long_press: Optional[str] = None
    eink_manual_hold_minutes: Optional[int] = Field(default=None, ge=-1, le=1440)
    eink_widget_scroll: Optional[bool] = None
    eink_interactive_widgets: Optional[bool] = None
    eink_show_hc_indicators: Optional[bool] = None
    eink_hc_icon_size: Optional[int] = Field(default=None, ge=10, le=32)
    eink_hc_inset: Optional[int] = Field(default=None, ge=4, le=60)
    eink_show_feedback: Optional[bool] = None
    eink_jump_page_targets: Dict[str, str] = Field(default_factory=dict)
    # Allowed Apps (Tablet) & Pages (Tablet or E-Ink) — additive union across policies
    allowed_packages: List[str] = Field(default_factory=list)
    page_ids: List[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _migrate_legacy_sections(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        out = dict(data)
        # Treat empty strings on optional scalar fields as None (Not configured)
        for fields in POLICY_SECTION_FIELDS.values():
            for fname in fields:
                if fname in ("allowed_packages", "page_ids"):
                    continue
                if fname in out and out[fname] == "":
                    out[fname] = None
        if not out.get("sparse_migrated") and "managed_sections" in out:
            raw_secs = out.get("managed_sections") or []
            if isinstance(raw_secs, list) and (len(raw_secs) > 0 or len(out) > 15):
                managed = set(raw_secs)
                for sec, fields in POLICY_SECTION_FIELDS.items():
                    if sec in managed:
                        continue
                    for fname in fields:
                        if fname in ("allowed_packages", "page_ids"):
                            out[fname] = []
                        else:
                            out[fname] = None
                if isinstance(out.get("eink_jump_page_targets"), dict):
                    jt = dict(out["eink_jump_page_targets"])
                    if "eink_power" not in managed:
                        for k in _EINK_POWER_JUMP_KEYS:
                            jt.pop(k, None)
                    if "eink_touch" not in managed:
                        for k in _EINK_TOUCH_JUMP_KEYS:
                            jt.pop(k, None)
                    out["eink_jump_page_targets"] = jt
        out["sparse_migrated"] = True
        return out

    @field_validator("kiosk_pin", mode="before")
    @classmethod
    def _validate_policy_pin(cls, v: Any) -> Optional[str]:
        if v is None:
            return None
        s = re.sub(r"\D+", "", str(v).strip())
        if not s:
            return None
        if len(s) < 4 or len(s) > 8:
            raise ValueError("Kiosk PIN must be 4 to 8 digits.")
        return s

    @model_validator(mode="after")
    def _derive_managed_sections(self) -> "MdmPolicy":
        derived: List[MdmPolicySection] = []
        for sec, fields in POLICY_SECTION_FIELDS.items():
            has_val = False
            for fname in fields:
                val = getattr(self, fname, None)
                if fname in ("allowed_packages", "page_ids"):
                    if val:
                        has_val = True
                        break
                elif val is not None:
                    has_val = True
                    break
            if not has_val and sec == "eink_power":
                has_val = any(k in (self.eink_jump_page_targets or {}) for k in _EINK_POWER_JUMP_KEYS)
            elif not has_val and sec == "eink_touch":
                has_val = any(k in (self.eink_jump_page_targets or {}) for k in _EINK_TOUCH_JUMP_KEYS)
            if has_val:
                derived.append(sec)  # type: ignore[arg-type]
        self.managed_sections = derived
        return self


class MdmLibraryApp(BaseModel):
    """Reusable third-party Android APK stored in Clere's MDM App Library."""

    id: str
    name: str
    package_name: str = ""
    version_name: str = ""
    filename: str
    size_bytes: int = 0
    sha256: str = ""
    uploaded_at: str = ""
    notes: str = ""


class DashboardConfig(BaseModel):
    version: int = 1
    display: DisplayConfig = Field(default_factory=DisplayConfig)
    tablet_display: TabletDisplayConfig = Field(default_factory=TabletDisplayConfig)
    tablet_defaults: AndroidKioskConfig = Field(default_factory=AndroidKioskConfig)
    devices: List[DeviceProfile] = Field(default_factory=list)
    mdm_policies: List[MdmPolicy] = Field(default_factory=list)
    mdm_app_library: List[MdmLibraryApp] = Field(default_factory=list)
    location: LocationConfig = Field(default_factory=LocationConfig)
    home_assistant: HomeAssistantConfig = Field(default_factory=HomeAssistantConfig)
    philips_hue: PhilipsHueConfig = Field(default_factory=PhilipsHueConfig)
    ai: AIConfig = Field(default_factory=AIConfig)
    schedule: ScheduleConfig = Field(default_factory=ScheduleConfig)
    battery_save: BatterySaveConfig = Field(default_factory=BatterySaveConfig)
    gestures: GesturesConfig = Field(default_factory=GesturesConfig)
    pages: List[PageConfig] = Field(default_factory=list)
    tablet_pages: List[PageConfig] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_unique_device_slugs(self) -> "DashboardConfig":
        seen: Dict[str, str] = {}
        for dev in self.devices:
            if not dev.url_slug:
                continue
            if dev.url_slug in seen:
                raise ValueError(
                    f"Duplicate custom URL path '/{dev.url_slug}/' on devices '{seen[dev.url_slug]}' and '{dev.name}'."
                )
            seen[dev.url_slug] = dev.name
        return self


def ensure_default_devices(cfg: DashboardConfig) -> DashboardConfig:
    if not cfg.devices:
        cfg.devices = [
            DeviceProfile(
                id="default-eink",
                name="Primary E-Ink Display",
                kind="eink",
                hardware_id="kindle_pw1",
                width=cfg.display.width,
                height=cfg.display.height,
                orientation=cfg.display.orientation,
                color_eink=False,
                eink_webview=False,
                ip_address=cfg.display.kindle_ip,
                theme=cfg.display.theme,
                page_transition=cfg.display.page_transition,
                page_ids=[],
                enabled=True,
            ),
            DeviceProfile(
                id="default-tablet",
                name="Primary Tablet Kiosk",
                kind="tablet",
                hardware_id="lenovo_tab_p11_plus",
                width=cfg.tablet_display.width,
                height=cfg.tablet_display.height,
                orientation="landscape_cw",
                color_eink=False,
                eink_webview=False,
                ip_address="",
                theme=cfg.tablet_display.theme,
                page_transition="instant",
                page_ids=[],
                enabled=True,
            ),
        ]
    return cfg


class RenderStatus(BaseModel):
    last_render_at: Optional[str] = None
    active_page_id: Optional[str] = None
    active_page_name: Optional[str] = None
    image_hash: Optional[str] = None
    image_bytes: int = 0
    last_error: Optional[str] = None
    next_render_in_seconds: Optional[int] = None
    is_quiet_hours: bool = False
    battery_save_stage: BatterySaveStage = "off"
    battery_save_manual: bool = False
    orientation: OrientationMode = "portrait"
    theme: ThemeMode = "light"


def build_default_tablet_pages(
    location: Optional[LocationConfig] = None,
) -> List[PageConfig]:
    """Starter full-color landscape landing page tailored for Lenovo Tab P11 Plus (2000x1200)."""
    loc = location or LocationConfig()
    return [
        PageConfig(
            id="tablet-home",
            name="Home Hub",
            enabled=True,
            theme="dark",
            schedule=PageSchedule(start_hour=0, end_hour=24),
            background=PageBackground(kind="none", opacity=1.0, dither=False),
            widgets=[
                WidgetConfig(
                    id="tw-clock-1",
                    type="clock",
                    title="",
                    x=0,
                    y=0,
                    w=5,
                    h=5,
                    x_pct=0.0,
                    y_pct=0.0,
                    w_pct=42.0,
                    h_pct=34.0,
                    backdrop="transparent",
                    show_border=False,
                    font_scale=1.15,
                    align_h="left",
                    align_v="center",
                    settings={"show_updated": False, "use_24h": False, "show_seconds": False},
                ),
                WidgetConfig(
                    id="tw-weather-1",
                    type="weather",
                    title="Current Weather",
                    x=5,
                    y=0,
                    w=7,
                    h=5,
                    x_pct=42.0,
                    y_pct=0.0,
                    w_pct=58.0,
                    h_pct=34.0,
                    backdrop="glass",
                    show_border=True,
                    settings={
                        "provider": "open-meteo",
                        "location_name": loc.location_name,
                        "latitude": loc.latitude,
                        "longitude": loc.longitude,
                        "units": loc.units,
                        "forecast_days": 5,
                        "owm_api_key": "",
                    },
                ),
                WidgetConfig(
                    id="tw-hourly-1",
                    type="hourly_weather",
                    title="Hourly Forecast",
                    x=0,
                    y=5,
                    w=12,
                    h=5,
                    x_pct=0.0,
                    y_pct=34.0,
                    w_pct=100.0,
                    h_pct=34.0,
                    backdrop="glass",
                    show_border=True,
                    settings={
                        "hours": 12,
                        "show_precip": True,
                        "show_feels_like": False,
                    },
                ),
                WidgetConfig(
                    id="tw-sun-1",
                    type="sun_moon_aqi",
                    title="Sun & Air Quality",
                    x=0,
                    y=10,
                    w=4,
                    h=6,
                    x_pct=0.0,
                    y_pct=68.0,
                    w_pct=34.0,
                    h_pct=32.0,
                    backdrop="glass",
                    show_border=True,
                    settings={},
                ),
                WidgetConfig(
                    id="tw-launcher-1",
                    type="kiosk_launcher",
                    title="Quick Controls",
                    x=4,
                    y=10,
                    w=8,
                    h=6,
                    x_pct=34.0,
                    y_pct=68.0,
                    w_pct=66.0,
                    h_pct=32.0,
                    backdrop="glass",
                    show_border=True,
                    settings={
                        "layout": "grid",
                        "columns": 2,
                        "items": [
                            {
                                "label": "Home Controls",
                                "subtitle": "Lights, Climate & Rooms",
                                "url": "http://homeassistant.local:8123/",
                                "icon": "home",
                                "accent": "sky",
                            },
                            {
                                "label": "Living Room",
                                "subtitle": "Lights & Media",
                                "url": "http://homeassistant.local:8123/lovelace/0",
                                "icon": "sofa",
                                "accent": "amber",
                            },
                            {
                                "label": "Weather Radar",
                                "subtitle": "Live Forecast Map",
                                "url": "https://www.windy.com/",
                                "icon": "sun",
                                "accent": "emerald",
                            },
                            {
                                "label": "Clere",
                                "subtitle": "Layout Designer",
                                "url": "/dashboards/",
                                "icon": "grid",
                                "accent": "violet",
                            },
                        ],
                    },
                ),
            ],
        )
    ]


def build_default_config() -> DashboardConfig:
    """Starter 2-page layout tailored for 758x1024 portrait Kindle PW1."""
    return DashboardConfig(
        version=1,
        display=DisplayConfig(
            width=758,
            height=1024,
            dither=False,
            contrast=1.15,
            kindle_fl_intensity=0,
            padding_px=14,
            gap_px=10,
        ),
        schedule=ScheduleConfig(
            interval_minutes=15,
            mode="schedule",
            quiet_hours=QuietHoursConfig(
                enabled=True,
                start_hour=23,
                end_hour=6,
                interval_minutes=60,
            ),
            timezone="America/New_York",
        ),
        pages=[
            PageConfig(
                id="morning",
                name="Morning Briefing",
                enabled=True,
                schedule=PageSchedule(start_hour=5, end_hour=17),
                widgets=[
                    WidgetConfig(
                        id="w-clock-1",
                        type="clock",
                        title="",
                        x=0,
                        y=0,
                        w=12,
                        h=2,
                        show_border=False,
                        font_scale=1.0,
                        settings={"show_updated": False, "use_24h": False},
                    ),
                    WidgetConfig(
                        id="w-weather-1",
                        type="weather",
                        title="Weather",
                        x=0,
                        y=2,
                        w=5,
                        h=5,
                        show_border=True,
                        settings={
                            "provider": "open-meteo",
                            "location_name": "New York",
                            "latitude": 40.7128,
                            "longitude": -74.0060,
                            "units": "imperial",
                            "forecast_days": 3,
                            "owm_api_key": "",
                        },
                    ),
                    WidgetConfig(
                        id="w-todos-1",
                        type="todos",
                        title="To-Do",
                        x=5,
                        y=2,
                        w=7,
                        h=5,
                        show_border=True,
                        settings={
                            "source": "local",
                            "todoist_token": "",
                            "max_items": 7,
                            "items": [
                                {"text": "Configure iCal URL in Designer UI", "done": False},
                                {"text": "Set your home city in Weather", "done": False},
                                {"text": "Jailbreak Kindle PW1 when home", "done": False},
                            ],
                        },
                    ),
                    WidgetConfig(
                        id="w-calendar-1",
                        type="calendar",
                        title="Upcoming Schedule",
                        x=0,
                        y=7,
                        w=12,
                        h=7,
                        show_border=True,
                        settings={
                            "ical_urls": [],
                            "days_ahead": 7,
                            "max_events": 9,
                        },
                    ),
                    WidgetConfig(
                        id="w-quote-1",
                        type="quote",
                        title="",
                        x=0,
                        y=14,
                        w=12,
                        h=2,
                        show_border=True,
                        settings={
                            "mode": "quotes",
                            "custom_text": "",
                        },
                    ),
                ],
            ),
            PageConfig(
                id="evening",
                name="News & Headlines",
                enabled=True,
                schedule=PageSchedule(start_hour=17, end_hour=24),
                widgets=[
                    WidgetConfig(
                        id="w-clock-2",
                        type="clock",
                        title="",
                        x=0,
                        y=0,
                        w=12,
                        h=2,
                        show_border=False,
                        settings={"show_updated": False, "use_24h": False},
                    ),
                    WidgetConfig(
                        id="w-feeds-2",
                        type="feeds",
                        title="Headlines",
                        x=0,
                        y=2,
                        w=12,
                        h=10,
                        show_border=True,
                        settings={
                            "feed_urls": [
                                "https://feeds.npr.org/1001/rss.xml",
                                "https://hnrss.org/frontpage",
                            ],
                            "max_items": 10,
                            "show_summary": True,
                        },
                    ),
                    WidgetConfig(
                        id="w-weather-2",
                        type="weather",
                        title="Tomorrow",
                        x=0,
                        y=12,
                        w=6,
                        h=4,
                        show_border=True,
                        settings={
                            "provider": "open-meteo",
                            "location_name": "New York",
                            "latitude": 40.7128,
                            "longitude": -74.0060,
                            "units": "imperial",
                            "forecast_days": 3,
                            "owm_api_key": "",
                        },
                    ),
                    WidgetConfig(
                        id="w-quote-2",
                        type="quote",
                        title="Daily Note",
                        x=6,
                        y=12,
                        w=6,
                        h=4,
                        show_border=True,
                        settings={
                            "mode": "quotes",
                            "custom_text": "",
                        },
                    ),
                ],
            ),
        ],
        tablet_pages=build_default_tablet_pages(),
    )
