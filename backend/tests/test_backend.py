from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image

from app.config_store import ConfigStore
from app.html_builder import build_dashboard_html
from app.renderer import postprocess_for_kindle
from app.schemas import build_default_config
from app.scheduler import effective_frontlight, is_in_quiet_hours, select_active_page


def test_landscape_rotation_and_quiet_frontlight(tmp_path: Path):
    cfg = build_default_config()
    cfg.display.orientation = "landscape_cw"
    html_out = asyncio.run(build_dashboard_html(cfg, cfg.pages[0], offline_mock=True))
    assert "width: 1024px;" in html_out
    assert "height: 758px;" in html_out

    src = tmp_path / "raw_land.png"
    dst = tmp_path / "clere_land.png"
    Image.new("RGB", (1024, 758), (240, 240, 240)).save(src, format="PNG")
    postprocess_for_kindle(src, dst, width=758, height=1024, orientation="landscape_cw")
    with Image.open(dst) as out:
        assert out.size == (758, 1024)
        assert out.mode == "L"

    tz = ZoneInfo("America/New_York")
    cfg.display.kindle_fl_intensity = 12
    cfg.schedule.quiet_hours.enabled = True
    cfg.schedule.quiet_hours.frontlight_override = True
    cfg.schedule.quiet_hours.quiet_fl_intensity = 1
    assert effective_frontlight(cfg, datetime(2026, 12, 12, 2, 0, tzinfo=tz)) == 1
    assert effective_frontlight(cfg, datetime(2026, 12, 12, 10, 0, tzinfo=tz)) == 12


def test_config_store_roundtrip(tmp_path: Path):
    cfg_file = tmp_path / "config.json"
    store = ConfigStore(cfg_file)
    loaded = store.load()
    assert len(loaded.pages) == 2
    assert cfg_file.exists()

    loaded.schedule.interval_minutes = 30
    store.save(loaded)
    reloaded = store.load()
    assert reloaded.schedule.interval_minutes == 30
    assert (tmp_path / "backups").exists()


def test_quiet_hours_and_page_selection():
    cfg = build_default_config()
    tz = ZoneInfo("America/New_York")

    # Quiet hours 23 -> 6
    assert is_in_quiet_hours(cfg, datetime(2026, 12, 12, 23, 30, tzinfo=tz)) is True
    assert is_in_quiet_hours(cfg, datetime(2026, 12, 12, 3, 0, tzinfo=tz)) is True
    assert is_in_quiet_hours(cfg, datetime(2026, 12, 12, 9, 0, tzinfo=tz)) is False

    # Schedule mode: Morning 5-17, Evening 17-24
    p_morn = select_active_page(cfg, datetime(2026, 12, 12, 9, 0, tzinfo=tz))
    p_eve = select_active_page(cfg, datetime(2026, 12, 12, 19, 0, tzinfo=tz))
    assert p_morn is not None and p_morn.id == "morning"
    assert p_eve is not None and p_eve.id == "evening"

    # Rotate mode
    cfg.schedule.mode = "rotate"
    p0 = select_active_page(cfg, datetime(2026, 12, 12, 9, 0, tzinfo=tz), rotation_index=0)
    p1 = select_active_page(cfg, datetime(2026, 12, 12, 9, 0, tzinfo=tz), rotation_index=1)
    assert p0.id == "morning"
    assert p1.id == "evening"

    # Overlapping schedule windows rotate among all eligible pages for the current hour
    cfg.schedule.mode = "schedule"
    cfg.pages[1].schedule.start_hour = 0
    cfg.pages[1].schedule.end_hour = 24
    s0 = select_active_page(cfg, datetime(2026, 12, 12, 9, 0, tzinfo=tz), rotation_index=0)
    s1 = select_active_page(cfg, datetime(2026, 12, 12, 9, 0, tzinfo=tz), rotation_index=1)
    assert s0.id == "morning"
    assert s1.id == "evening"


def test_html_builder_offline():
    cfg = build_default_config()
    html_out = asyncio.run(build_dashboard_html(cfg, cfg.pages[0], offline_mock=True))
    assert "width: 758px;" in html_out
    assert "height: 1024px;" in html_out
    assert "w-clock" in html_out
    assert "w-quote" in html_out


def test_postprocess_for_kindle_produces_exact_8bit_grayscale_png(tmp_path: Path):
    src = tmp_path / "raw_rgba.png"
    dst = tmp_path / "clere.png"
    Image.new("RGBA", (800, 1100), (200, 220, 255, 255)).save(src, format="PNG")

    sha, size_bytes = postprocess_for_kindle(src, dst, width=758, height=1024, contrast=1.15, dither=False)
    assert len(sha) == 64
    assert size_bytes > 0

    with Image.open(dst) as out:
        assert out.format == "PNG"
        assert out.size == (758, 1024)
        assert out.mode == "L"
        assert out.info.get("interlace", 0) == 0


def test_postprocess_dither_keeps_mode_L(tmp_path: Path):
    src = tmp_path / "raw_rgb.png"
    dst = tmp_path / "clere_dither.png"
    Image.new("RGB", (758, 1024), (128, 128, 128)).save(src, format="PNG")

    postprocess_for_kindle(src, dst, width=758, height=1024, dither=True)
    with Image.open(dst) as out:
        assert out.mode == "L"
        assert out.size == (758, 1024)


def test_countdown_us_holidays_and_rollover():
    from datetime import date
    from app.fetchers.countdown import compute_countdowns, next_occurrence

    # Dec 26 should roll Christmas to next year
    lbl, dt = next_occurrence("christmas", date(2026, 12, 26))
    assert lbl == "Christmas Day"
    assert dt == date(2027, 12, 25)

    res = compute_countdowns(
        {
            "include_next_us_holiday": True,
            "us_holidays": ["independence_day"],
            "custom_dates": [{"label": "Launch", "date": "2026-12-20"}],
            "max_items": 4,
        },
        today_override=date(2026, 12, 12),
    )
    labels = [i["label"] for i in res["items"]]
    assert "Launch" in labels
    assert "Christmas Day" in labels
    assert res["items"][0]["label"] == "Launch"
    assert res["items"][0]["days"] == 8


def test_workday_and_shifted_fiscal_quarters():
    from datetime import date
    from app.fetchers.workday import compute_fiscal_quarter, compute_workday_progress

    # Company FY starts February 1 -> Feb is Q1, May is Q2, Dec is Q4 (FY27)
    q_feb = compute_fiscal_quarter(date(2026, 2, 15), fy_start_month=2)
    assert q_feb["label"] == "FY27 Q1"
    q_dec = compute_fiscal_quarter(date(2026, 12, 12), fy_start_month=2)
    assert q_dec["label"] == "FY27 Q4"

    # Company FY starts October 1 -> Dec 2026 is FY27 Q1
    q_oct = compute_fiscal_quarter(date(2026, 12, 12), fy_start_month=10)
    assert q_oct["label"] == "FY27 Q1"

    tz = ZoneInfo("America/New_York")
    # Wednesday 1:00 PM in a 9-17 workday -> 50%
    wd = compute_workday_progress(
        {"start_hour": 9, "end_hour": 17, "fiscal_year_start_month": 2},
        now_override=datetime(2026, 12, 16, 13, 0, tzinfo=tz),
    )
    assert wd["day_pct"] == 50
    assert wd["quarter"]["label"] == "FY27 Q4"


def test_moon_phase_and_world_clock():
    from app.fetchers.sun_moon_aqi import compute_moon_phase
    from app.fetchers.world_clock import compute_world_clocks

    moon = compute_moon_phase()
    assert 0 <= moon["illumination"] <= 100
    assert "<svg" in moon["svg"]

    wc = compute_world_clocks(
        {"use_24h": True, "zones": [{"label": "NYC", "timezone": "America/New_York"}, {"label": "UTC", "timezone": "UTC"}]},
        local_tz_name="America/New_York",
    )
    assert len(wc["clocks"]) == 2
    assert wc["clocks"][0]["label"] == "NYC"


def test_all_clock_faces_and_compact_complications():
    from app.clock_faces import render_clock_face
    from app.schemas import PageConfig, WidgetConfig

    tz = ZoneInfo("America/New_York")
    now = datetime(2026, 12, 12, 10, 20, tzinfo=tz)
    for style in ("header", "analog", "word", "flip", "editorial", "vertical"):
        html_part = render_clock_face(now, {"style": style, "dial_theme": "roman"}, "Test")
        assert len(html_part) > 40
    assert "TWENTY" in render_clock_face(now, {"style": "word"}, "Test")

    cfg = build_default_config()
    watchface = PageConfig(
        id="wf",
        name="Watchface",
        widgets=[
            WidgetConfig(id="c1", type="clock", x=1, y=3, w=10, h=10, settings={"style": "analog"}),
            WidgetConfig(id="c2", type="countdown", x=7, y=13, w=5, h=3, title="Next Up", settings={"include_next_us_holiday": True}),
            WidgetConfig(id="c3", type="workday", x=0, y=13, w=5, h=3, title="Work", settings={"fiscal_year_start_month": 2}),
            WidgetConfig(id="c4", type="sun_moon_aqi", x=7, y=0, w=5, h=3, title="Sky"),
        ],
    )
    doc = asyncio.run(build_dashboard_html(cfg, watchface, offline_mock=True))
    assert "card-compact" in doc
    assert "analog-svg" in doc
    assert "comp-cd" in doc
    assert "comp-wd" in doc


def test_media_store_upload_dither_and_delete(tmp_path: Path):
    import io
    from app.media_store import MediaStore, image_bytes_to_eink_data_uri

    store = MediaStore(tmp_path / "photos")
    buf = io.BytesIO()
    Image.new("RGB", (600, 400), (120, 180, 90)).save(buf, format="JPEG")
    entry = store.save_photo(buf.getvalue(), "desk_photo.jpg")
    assert entry["id"]
    assert len(store.list_photos()) == 1

    path = store.get_photo_path(entry["id"])
    assert path is not None and path.exists()
    uri = image_bytes_to_eink_data_uri(path.read_bytes(), target_w=300, target_h=300, fit="cover", dither=True)
    assert uri.startswith("data:image/png;base64,")

    assert store.delete_photo(entry["id"]) is True
    assert len(store.list_photos()) == 0


def test_gestures_config_and_manual_hold_override(tmp_path: Path):
    from app.scheduler import RenderScheduler

    cfg = build_default_config()
    assert cfg.gestures.enabled is True
    assert cfg.gestures.swipe_left == "next_page"
    assert cfg.gestures.swipe_right == "prev_page"
    assert cfg.gestures.swipe_down == "disabled"
    assert cfg.gestures.swipe_up == "disabled"
    assert cfg.gestures.hot_corner_tr == "open_settings"
    assert cfg.gestures.hot_corner_bl == "prev_page"
    assert cfg.gestures.hot_corner_br == "next_page"
    assert cfg.gestures.long_press == "exit_dashboard"
    assert cfg.gestures.manual_hold_minutes == 60
    assert cfg.gestures.show_gesture_feedback is True

    store = ConfigStore(tmp_path / "cfg.json")
    store.save(cfg)
    sched = RenderScheduler(store)

    # 60-minute hold active before expiry, inactive after
    sched.set_manual_hold("evening", 60, now_mono=1000.0)
    assert sched.get_held_page_id(now_mono=2000.0) == "evening"
    assert sched.get_held_page_id(now_mono=4601.0) is None

    # Indefinite hold (-1)
    sched.set_manual_hold("morning", -1, now_mono=1000.0)
    assert sched.get_held_page_id(now_mono=9999999.0) == "morning"

    # Zero hold (until next scheduled tick)
    sched.set_manual_hold("evening", 0, now_mono=1000.0)
    assert sched.get_held_page_id(now_mono=1000.0) is None

    sched.clear_manual_hold()
    assert sched.get_held_page_id(now_mono=1000.0) is None


def test_freeform_percentage_layout_and_scroll_zones():
    from app.html_builder import compute_scroll_zones
    from app.schemas import PageConfig, WidgetConfig

    cfg = build_default_config()
    page = PageConfig(
        id="ff",
        name="Freeform",
        widgets=[
            WidgetConfig(
                id="cal-ff",
                type="calendar",
                x_pct=10.0,
                y_pct=20.0,
                w_pct=50.0,
                h_pct=40.0,
                z_index=5,
                transparent_bg=True,
            )
        ],
    )
    html_out = asyncio.run(build_dashboard_html(cfg, page, offline_mock=True))
    assert 'data-widget-id="cal-ff"' in html_out
    assert "z-index: 5;" in html_out
    assert "card-bg-halo" in html_out

    zones = compute_scroll_zones(cfg, page)
    assert len(zones) == 1
    assert zones[0]["id"] == "cal-ff"
    assert zones[0]["x2"] > zones[0]["x1"] and zones[0]["y2"] > zones[0]["y1"]


def test_page_backgrounds_and_theme_override():
    from app.schemas import PageBackground, PageConfig

    cfg = build_default_config()
    cfg.display.theme = "light"

    for kind in ("dots", "grid", "ruled", "hatch", "topo", "stars", "botanical"):
        page = PageConfig(
            id=f"bg-{kind}",
            name=f"BG {kind}",
            background=PageBackground(kind=kind, opacity=0.65),
            widgets=[],
        )
        out = asyncio.run(build_dashboard_html(cfg, page, offline_mock=True, theme_override="dark"))
        assert f'data-bg-kind="{kind}"' in out
        assert "opacity:0.65" in out
        assert '<body class="theme-dark">' in out
        assert "body.theme-dark .wd-track { background: #000000; border-color: #ffffff; }" in out

    # Explicit light override wins over dark config
    cfg.display.theme = "dark"
    plain_page = PageConfig(id="bg-none", name="Plain", background=PageBackground(kind="none"), widgets=[])
    out_light = asyncio.run(build_dashboard_html(cfg, plain_page, offline_mock=True, theme_override="light"))
    assert '<body class="theme-light">' in out_light
    assert "page-bg-pattern" not in out_light


def test_molten_silica_and_overlays():
    from app.schemas import PageConfig, WidgetConfig

    cfg = build_default_config()
    page = PageConfig(
        id="glass-p",
        name="Glass Test",
        widgets=[
            WidgetConfig(id="g1", type="clock", backdrop="glass", font_scale=2.0, settings={"style": "flip"}),
        ],
    )
    out = asyncio.run(
        build_dashboard_html(
            cfg,
            page,
            offline_mock=True,
            overlay={"type": "settings", "fl_intensity": 12, "theme": "dark"},
        )
    )
    assert "card-bg-glass" in out
    assert "KINDLE QUICK SETTINGS" in out
    assert "Frontlight (50%" in out

    art = asyncio.run(
        build_dashboard_html(
            cfg,
            page,
            offline_mock=True,
            overlay={"type": "article", "source": "NPR", "title": "Test Headline", "summary": "Full summary text."},
        )
    )
    assert "Test Headline" in art
    assert "Full summary text." in art


def test_new_clock_faces_and_extra_widgets():
    from app.schemas import PageConfig, WidgetConfig

    cfg = build_default_config()
    for style in ("swiss", "braun", "lcd", "dotmatrix", "orbit", "newspaper"):
        page = PageConfig(
            id=f"clk-{style}",
            name=f"Clock {style}",
            widgets=[WidgetConfig(id="c1", type="clock", settings={"style": style})],
        )
        out = asyncio.run(build_dashboard_html(cfg, page, offline_mock=True))
        assert f"clock-{style}" in out

    extra_page = PageConfig(
        id="extras",
        name="Extras",
        widgets=[
            WidgetConfig(id="mc", type="mini_calendar", settings={"start_monday": True}),
            WidgetConfig(id="hb", type="habits", settings={"habits": [{"name": "Run", "dates": []}]}),
            WidgetConfig(id="qr", type="qrcode", settings={"mode": "url", "text": "https://example.local"}),
        ],
    )
    out2 = asyncio.run(build_dashboard_html(cfg, extra_page, offline_mock=True))
    assert "w-minical" in out2
    assert "w-habits" in out2
    assert "qr-svg" in out2


def test_page_picker_overlay_and_thumbnail_cache(tmp_path: Path):
    import io
    from app.renderer import get_page_thumb_data_uri, save_page_thumbnail

    buf = io.BytesIO()
    Image.new("RGB", (758, 1024), (240, 240, 240)).save(buf, format="PNG")
    thumb_path = save_page_thumbnail(buf.getvalue(), "morning", output_dir=tmp_path)
    assert thumb_path.exists()
    with Image.open(thumb_path) as im:
        assert im.mode == "L"
        assert im.size[0] == 320
    uri = get_page_thumb_data_uri("morning", output_dir=tmp_path)
    assert uri and uri.startswith("data:image/png;base64,")

    cfg = build_default_config()
    overlay = {
        "type": "page_picker",
        "picker_page": 0,
        "total_picker_pages": 2,
        "total_enabled": 6,
        "current_page_id": "morning",
        "items": [
            {"id": "morning", "name": "Morning Briefing", "thumb_uri": uri, "is_current": True, "widget_count": 4},
            {"id": "evening", "name": "News & Headlines", "thumb_uri": None, "is_current": False, "widget_count": 3},
        ],
    }
    html_out = asyncio.run(build_dashboard_html(cfg, cfg.pages[0], offline_mock=True, overlay=overlay))
    assert "pp-screen" in html_out
    assert "pp-current" in html_out
    assert "CURRENT" in html_out
    assert "pp-pager" in html_out
    assert "Morning Briefing" in html_out
    assert "News &amp; Headlines" in html_out


def test_gemini_ai_optional_unconfigured_and_error_classification():
    from app.fetchers.gemini_ai import classify_ai_error, get_ai_status, is_ai_configured
    from app.schemas import AIConfig, PageConfig, WidgetConfig

    cfg = build_default_config()
    assert not is_ai_configured(cfg.ai)
    st = get_ai_status(cfg.ai)
    assert st["configured"] is False
    assert st["has_key"] is False

    # Error classification produces crisp user-facing messages
    assert "Invalid Gemini API key" in classify_ai_error(RuntimeError("401 API_KEY_INVALID"))
    assert "rate limit" in classify_ai_error(RuntimeError("429 RESOURCE_EXHAUSTED")).lower()
    assert "lacks access" in classify_ai_error(RuntimeError("403 PERMISSION_DENIED"))

    # Rendering AI widgets & AI-enriched modes when unconfigured never crashes
    ai_page = PageConfig(
        id="ai-test",
        name="AI Test",
        widgets=[
            WidgetConfig(id="b1", type="ai_briefing", title="Briefing"),
            WidgetConfig(id="p1", type="ai_prompt", title="Tip", settings={"prompt": "Linux tip"}),
            WidgetConfig(id="c1", type="clock", settings={"style": "ai_literary"}),
            WidgetConfig(id="q1", type="quote", settings={"mode": "ai_trivia"}),
        ],
    )
    out = asyncio.run(build_dashboard_html(cfg, ai_page, offline_mock=False))
    assert "Configure Gemini API key" in out

    # Offline mock renders Trivia reveal state + Article Reader AI TL;DR cleanly
    out_hidden = asyncio.run(build_dashboard_html(cfg, ai_page, offline_mock=True, challenge_revealed={}))
    assert "TAP TO REVEAL ANSWER" in out_hidden
    out_shown = asyncio.run(build_dashboard_html(cfg, ai_page, offline_mock=True, challenge_revealed={"q1": True}))
    assert "Sample answer" in out_shown
    assert "TAP FOR NEXT" in out_shown

    tldr_overlay = {
        "type": "article",
        "source": "NPR",
        "title": "Test Headline",
        "summary": "Short summary",
        "ai_configured": True,
        "ai_bullets": ["Point one", "Point two", "Point three"],
    }
    out_art = asyncio.run(build_dashboard_html(cfg, ai_page, offline_mock=True, overlay=tldr_overlay))
    assert "ko-tldr-box" in out_art
    assert "Point one" in out_art

    cfg.ai = AIConfig(enabled=True, api_key="test-key-123")
    assert is_ai_configured(cfg.ai)


def test_battery_save_state_machine_and_frontlight_cap():
    from app.scheduler import evaluate_battery_save_stage
    from app.schemas import BatterySaveConfig

    bs = BatterySaveConfig(
        enabled=True,
        low_threshold_percent=20,
        hysteresis_percent=5,
        critical_enabled=True,
        critical_threshold_percent=10,
    )

    # Normal when above threshold
    assert evaluate_battery_save_stage(bs, 50, charging=False, current_stage="off") == "off"
    # Enter Stage 1 at <= 20%
    assert evaluate_battery_save_stage(bs, 20, charging=False, current_stage="off") == "low"
    # Stay in Stage 1 inside hysteresis band (20 < 23 < 25)
    assert evaluate_battery_save_stage(bs, 23, charging=False, current_stage="low") == "low"
    # Exit Stage 1 at >= 25%
    assert evaluate_battery_save_stage(bs, 25, charging=False, current_stage="low") == "off"
    # Enter Stage 2 at <= 10%
    assert evaluate_battery_save_stage(bs, 10, charging=False, current_stage="low") == "critical"
    # Stay in Stage 2 inside critical hysteresis (10 < 13 < 15)
    assert evaluate_battery_save_stage(bs, 13, charging=False, current_stage="critical") == "critical"
    # Drop from Stage 2 to Stage 1 at 16% (above critical+hyst, below low+hyst)
    assert evaluate_battery_save_stage(bs, 16, charging=False, current_stage="critical") == "low"
    # Charging immediately exits both stages
    assert evaluate_battery_save_stage(bs, 8, charging=True, current_stage="critical") == "off"
    assert evaluate_battery_save_stage(bs, 15, charging=True, current_stage="low") == "off"
    # Manual override forces Stage 1 even at 80% or charging, unless auto critical triggers
    assert evaluate_battery_save_stage(bs, 80, charging=False, current_stage="off", manual_override=True) == "low"
    assert evaluate_battery_save_stage(bs, 80, charging=True, current_stage="off", manual_override=True) == "low"
    assert evaluate_battery_save_stage(bs, 8, charging=False, current_stage="low", manual_override=True) == "critical"

    # Effective frontlight capping
    tz = ZoneInfo("America/New_York")
    daytime = datetime(2026, 12, 12, 12, 0, tzinfo=tz)
    cfg = build_default_config()
    cfg.display.kindle_fl_intensity = 12
    cfg.battery_save.frontlight_override = False
    cfg.battery_save.low_fl_intensity = 4
    # Override disabled -> leaves brightness untouched in Stage 1
    assert effective_frontlight(cfg, daytime, battery_save_stage="low") == 12
    # Override enabled -> caps brightness to 4 (never raises if already lower)
    cfg.battery_save.frontlight_override = True
    assert effective_frontlight(cfg, daytime, battery_save_stage="low") == 4
    cfg.display.kindle_fl_intensity = 2
    assert effective_frontlight(cfg, daytime, battery_save_stage="low") == 2
    # Stage 2 (critical) always forces true 0
    cfg.display.kindle_fl_intensity = 18
    assert effective_frontlight(cfg, daytime, battery_save_stage="critical") == 0


def test_battery_save_html_eco_badge_and_critical_overlay(tmp_path: Path):
    from app.schemas import PageStatusBar

    cfg = build_default_config()
    cfg.pages[0].status_bar = PageStatusBar(enabled=True, show_battery=True)

    # Stage 1 renders ECO pill in status bar
    html_eco = asyncio.run(
        build_dashboard_html(cfg, cfg.pages[0], offline_mock=True, battery_save_stage="low")
    )
    assert "sb-eco" in html_eco
    assert ">ECO<" in html_eco

    # Stage 2 renders Critical Battery overlay
    crit_overlay = {"type": "battery_critical", "battery_percent": 9, "entered_at": "11:15 PM"}
    html_crit = asyncio.run(
        build_dashboard_html(
            cfg,
            cfg.pages[0],
            offline_mock=True,
            overlay=crit_overlay,
            battery_save_stage="critical",
        )
    )
    assert "CRITICAL BATTERY SAVE" in html_crit
    assert "Battery at 9%" in html_crit
    assert "Plug in USB power to resume" in html_crit

    # ConfigStore roundtrip preserves battery_save settings
    store = ConfigStore(tmp_path / "cfg.json")
    loaded = store.load()
    loaded.battery_save.low_threshold_percent = 25
    loaded.battery_save.frontlight_override = True
    loaded.battery_save.low_fl_intensity = 3
    store.save(loaded)
    reloaded = store.load()
    assert reloaded.battery_save.low_threshold_percent == 25
    assert reloaded.battery_save.frontlight_override is True
    assert reloaded.battery_save.low_fl_intensity == 3


def test_aspect_aware_widget_auto_scale():
    from app.html_builder import compute_effective_scale
    from app.schemas import WidgetConfig

    # Short landscape Date card (325x119) scales down cleanly below 1.0 instead of hardcoded 1.35
    w_date = WidgetConfig(id="d1", type="date")
    assert compute_effective_scale(w_date, 325, 119) < 0.90
    assert compute_effective_scale(w_date, 494, 181) < 1.30

    # Short landscape Clock card (491x167) scales to ~1.05 instead of hardcoded 1.35
    w_clock = WidgetConfig(id="c1", type="clock")
    assert compute_effective_scale(w_clock, 491, 167) <= 1.10

    # Wide-and-short Workday banner (1000x119) renders with w-workday-wide horizontal grid
    cfg = build_default_config()
    cfg.display.orientation = "landscape_cw"
    cfg.pages[0].widgets = [
        WidgetConfig(id="wd1", type="workday", x=0, y=0, w=12, h=2, x_pct=0, y_pct=0, w_pct=100, h_pct=17)
    ]
    html_wd = asyncio.run(build_dashboard_html(cfg, cfg.pages[0], offline_mock=True))
    assert "w-workday-wide" in html_wd

    # Stock Detail modal overlay renders chart, timeframe tabs, stats, and AI Market Brief
    stk_ov = {
        "type": "stock_detail",
        "symbol": "PANW",
        "range": "1d",
        "detail": {
            "symbol": "PANW",
            "name": "Palo Alto Networks",
            "exchange": "NMS",
            "range": "1d",
            "range_label": "Today",
            "price": 195.40,
            "prev_close": 192.10,
            "delta": 3.30,
            "pct": 1.72,
            "day_low": 191.50,
            "day_high": 196.20,
            "low_52w": 144.15,
            "high_52w": 208.39,
            "volume": 4250000,
            "history": [192.5, 193.8, 194.2, 195.4],
            "history_x": [0.0, 0.25, 0.5, 0.72],
            "start_label": "9:30 AM",
            "end_label": "4:00 PM",
        },
        "ai_configured": True,
        "ai_loading": False,
        "ai_bullets": ["Cybersecurity leader trading near upper 52-week range.", "Up 1.72% today on steady volume."],
    }
    html_stk = asyncio.run(build_dashboard_html(cfg, cfg.pages[0], offline_mock=True, overlay=stk_ov))
    assert "ko-stock" in html_stk
    assert "Palo Alto Networks" in html_stk
    assert "$195.40" in html_stk
    assert "Today's Move (AI)" in html_stk
    assert "4.25M" in html_stk


def test_sync_meta_from_config_updates_fl_timeout_immediately(tmp_path):
    import json
    from app.renderer import sync_meta_from_config

    meta_path = tmp_path / "meta.json"
    meta_path.write_text(
        json.dumps({"hash": "abc", "fl_timeout_seconds": 45, "standby_wake_on_tap": False}),
        encoding="utf-8",
    )
    cfg = build_default_config()
    cfg.display.fl_timeout_seconds = 0
    cfg.display.standby_wake_on_tap = True
    cfg.display.kindle_fl_intensity = 14

    assert sync_meta_from_config(cfg, tmp_path, effective_fl_intensity=14) is True
    updated = json.loads(meta_path.read_text(encoding="utf-8"))
    assert updated["hash"] == "abc"
    assert updated["fl_timeout_seconds"] == 0
    assert updated["standby_wake_on_tap"] is True
    assert updated["fl_intensity"] == 14


def test_brainteaser_cliche_and_history_dedup(tmp_path, monkeypatch):
    from app.fetchers import gemini_ai

    monkeypatch.setenv("CLERE_OUTPUT_DIR", str(tmp_path))
    assert gemini_ai._is_cliche_or_repeat(
        "ai_riddle",
        "I am lighter than a feather, yet even the strongest human cannot hold me for long.",
        "Your breath",
        [],
    )
    assert not gemini_ai._is_cliche_or_repeat(
        "ai_riddle",
        "Three switches downstairs control three bulbs upstairs. You may go upstairs once. How?",
        "Turn switch 1 on for 5 minutes, turn it off, turn switch 2 on, then check heat and light.",
        [],
    )
    gemini_ai._record_challenge_history("ai_riddle", "Puzzle A", "The lighthouse keeper")
    hist = gemini_ai._load_challenge_history("ai_riddle")
    assert len(hist) == 1
    assert gemini_ai._is_cliche_or_repeat("ai_riddle", "Different wording", "The lighthouse keeper", hist)


def test_todo_tap_uses_rendered_hitboxes_accurately(tmp_path):
    from app.scheduler import RenderScheduler
    from app.schemas import WidgetConfig

    store = ConfigStore(tmp_path / "config.json")
    cfg = build_default_config()
    cfg.pages[0].widgets = [
        WidgetConfig(
            id="t1",
            type="todos",
            title="Tasks",
            x=0,
            y=0,
            w=12,
            h=16,
            x_pct=0.0,
            y_pct=0.0,
            w_pct=100.0,
            h_pct=100.0,
            settings={
                "source": "local",
                "items": [
                    {"text": "First task", "done": False},
                    {"text": "Second task", "done": False},
                    {"text": "Third task", "done": False},
                ],
            },
        )
    ]
    store.save(cfg)
    sched = RenderScheduler(store)
    sched._suppress_png_render = True
    # Simulate Chromium auto-scaled row boxes (tall rows ~70px each)
    sched._rendered_todo_hitboxes[cfg.pages[0].id] = [
        {"wid": "t1", "idx": 0, "top": 60.0, "bottom": 125.0, "left": 20.0, "right": 700.0},
        {"wid": "t1", "idx": 1, "top": 140.0, "bottom": 205.0, "left": 20.0, "right": 700.0},
        {"wid": "t1", "idx": 2, "top": 220.0, "bottom": 285.0, "left": 20.0, "right": 700.0},
    ]

    # Tap inside row 0 at y=100 (previously the 26px heuristic would have toggled row 2!)
    res = asyncio.run(sched.handle_tap(100, 100))
    assert res["handled"] is True
    reloaded = store.load()
    items = reloaded.pages[0].widgets[0].settings["items"]
    assert items[0]["done"] is True
    assert items[1]["done"] is False
    assert items[2]["done"] is False


def test_gemini_text_model_fallback_on_high_demand(monkeypatch):
    from app.fetchers import gemini_ai

    gemini_ai._MODEL_COOLDOWN_UNTIL.clear()
    gemini_ai._AI_COOLDOWN_UNTIL = 0.0
    tried = []

    async def fake_once(api_key, model, prompt, *, system_instruction=None, timeout_ms=35_000):
        tried.append(model)
        if model == "gemini-3.5-flash-lite":
            raise RuntimeError("503 UNAVAILABLE: This model is currently experiencing high demand.")
        return f"ok from {model}"

    monkeypatch.setattr(gemini_ai, "_call_text_once", fake_once)
    out = asyncio.run(gemini_ai._call_text("test-key", "gemini-3.5-flash-lite", "hello"))
    assert out == "ok from gemini-4-hydrogen"
    assert tried == ["gemini-3.5-flash-lite", "gemini-4-hydrogen"]

    # Next call should skip the cooled-down primary model and hit the healthy fallback first
    tried.clear()
    out2 = asyncio.run(gemini_ai._call_text("test-key", "gemini-3.5-flash-lite", "hello again"))
    assert out2 == "ok from gemini-4-hydrogen"
    assert tried == ["gemini-4-hydrogen"]

    # Non-retryable 401 invalid key should NOT try fallback models
    gemini_ai._MODEL_COOLDOWN_UNTIL.clear()
    tried.clear()

    async def fake_auth_fail(api_key, model, prompt, *, system_instruction=None, timeout_ms=35_000):
        tried.append(model)
        raise RuntimeError("401 API_KEY_INVALID")

    monkeypatch.setattr(gemini_ai, "_call_text_once", fake_auth_fail)
    try:
        asyncio.run(gemini_ai._call_text("bad-key", "gemini-3.5-flash-lite", "hello"))
        assert False, "Expected RuntimeError"
    except RuntimeError as exc:
        assert "401" in str(exc)
    assert tried == ["gemini-3.5-flash-lite"]


def test_daily_jokes_live_fetch_and_cache(tmp_path, monkeypatch):
    from app.fetchers import quotes

    monkeypatch.setenv("CLERE_OUTPUT_DIR", str(tmp_path))
    quotes._JOKE_MEM_CACHE.clear()
    calls = []

    async def fake_live(seen):
        calls.append(set(seen))
        return "I used to hate facial hair, but then it grew on me." if len(calls) == 1 else "Why did the scarecrow win an award? Because he was outstanding in his field."

    monkeypatch.setattr(quotes, "_fetch_live_joke", fake_live)

    j1 = asyncio.run(quotes.fetch_quote({"mode": "jokes"}, offset=0))
    assert "facial hair" in j1["text"]
    # Same day + offset hits cache without calling API again
    j1_again = asyncio.run(quotes.fetch_quote({"mode": "jokes"}, offset=0))
    assert j1_again["text"] == j1["text"]
    assert len(calls) == 1

    # Tapping for next joke (offset=1) fetches a fresh joke and passes previous joke in `seen`
    j2 = asyncio.run(quotes.fetch_quote({"mode": "jokes"}, offset=1))
    assert "scarecrow" in j2["text"]
    assert len(calls) == 2
    assert "i used to hate facial hair, but then it grew on me." in calls[1]
    assert len(quotes.JOKES) >= 40


def test_tablet_kiosk_mode_and_launcher_widget():
    from fastapi.testclient import TestClient
    from app.main import app, store

    cfg = build_default_config()
    assert len(cfg.tablet_pages) >= 1
    tpage = cfg.tablet_pages[0]
    assert any(w.type == "kiosk_launcher" for w in tpage.widgets)

    out = asyncio.run(build_dashboard_html(cfg, tpage, mode="tablet", offline_mock=True))
    assert "device-tablet" in out
    assert "w-kl" in out
    assert "Home Controls" in out
    assert "http://homeassistant.local:8123/" in out
    assert "width: 2000px" in out
    assert "height: 1200px" in out

    # Test Kiosk API endpoints + allowlisted HA toggle rejection
    orig_path = store.path
    try:
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            store.path = Path(td) / "config.json"
            store.save(cfg)
            client = TestClient(app)
            r_pages = client.get("/api/kiosk/pages")
            assert r_pages.status_code == 200
            body = r_pages.json()
            assert body["active_page_id"] == "tablet-home"
            assert body["display"]["width"] == 2000

            r_html = client.get("/api/kiosk/render/tablet-home?mock=1")
            assert r_html.status_code == 200
            assert "device-tablet" in r_html.text

            r_studio = client.get("/api/render-html/tablet-home?device=tablet&mock=1")
            assert r_studio.status_code == 200
            assert "device-tablet" in r_studio.text

            r_forbid = client.post("/api/kiosk/ha/toggle", json={"entity_id": "light.unconfigured"})
            assert r_forbid.status_code == 403
    finally:
        store.path = orig_path


def test_kiosk_games_widget_and_ai_fallbacks():
    from app.fetchers.games_ai import generate_game_hint, get_daily_connections, get_daily_wordle, is_valid_wordle_guess
    from app.schemas import PageConfig, WidgetConfig

    cfg = build_default_config()
    hub_page = PageConfig(
        id="games-hub",
        name="Games Hub",
        widgets=[
            WidgetConfig(id="g1", type="kiosk_games", settings={"mode": "hub", "columns": 3}),
            WidgetConfig(id="g2", type="kiosk_games", settings={"mode": "single", "game": "2048"}),
        ],
    )
    out = asyncio.run(build_dashboard_html(cfg, hub_page, mode="tablet", offline_mock=True))
    assert "w-kg-hub" in out
    assert "w-kg-single" in out
    assert 'data-kg-inline="2048"' in out
    assert "kiosk-games.js" in out
    assert 'data-kg-game="wordle"' in out
    assert 'data-kg-game="connections"' in out
    assert 'data-kg-game="minesweeper"' in out
    assert 'data-kg-game="snake"' in out
    assert 'data-kg-game="brick_breaker"' in out

    # Offline fallbacks (ai_cfg=None) return valid deterministic daily Wordle, 4x4 Connections, and hints
    w = asyncio.run(get_daily_wordle(None))
    assert len(w["word"]) == 5 and w["word"].isalpha()
    c = asyncio.run(get_daily_connections(None))
    assert len(c["groups"]) == 4
    all_words = [wd for grp in c["groups"] for wd in grp["words"]]
    assert len(all_words) == 16 and len(set(all_words)) == 16
    h = asyncio.run(generate_game_hint(None, game="wordle", context={"word": w["word"], "guesses": []}))
    assert h["hint"]
    assert is_valid_wordle_guess("CRANE")
    assert is_valid_wordle_guess("STARS")
    assert not is_valid_wordle_guess("QWRTY")
    assert not is_valid_wordle_guess("ZZZZZ")


def test_push_hub_dirty_rect_and_auto_waveform():
    import zlib
    from app.push_hub import (
        FLAG_FULL_FLASH,
        FLAG_ZLIB,
        HEADER_SIZE,
        MSG_FRAME,
        MSG_META,
        PushHub,
        WAVEFORM_DU,
        WAVEFORM_GC16,
        WAVEFORM_GL16,
        compute_dirty_rect,
        unpack_header,
    )

    w, h = 100, 100
    base = bytearray([255] * (w * h))

    # 1. Identical frames -> None (no dirty rect)
    assert compute_dirty_rect(bytes(base), bytes(base), w, h, partial_refresh=True) is None

    # 2. Small crisp B&W clock/toggle change -> DU waveform
    cur_bw = bytearray(base)
    for y in range(10, 22):
        for x in range(10, 30):
            cur_bw[y * w + x] = 0
    diff_bw = compute_dirty_rect(bytes(base), bytes(cur_bw), w, h, partial_refresh=True)
    assert diff_bw is not None
    assert diff_bw.waveform == WAVEFORM_DU
    assert not diff_bw.full_flash
    assert diff_bw.x % 4 == 0 and diff_bw.y % 4 == 0
    assert diff_bw.w >= 20 and diff_bw.h >= 12
    assert len(diff_bw.raw_bytes) == diff_bw.w * diff_bw.h

    # 3. Small grayscale/photo change -> GL16 waveform
    cur_gray = bytearray(base)
    for y in range(10, 26):
        for x in range(10, 30):
            cur_gray[y * w + x] = 128
    diff_gray = compute_dirty_rect(bytes(base), bytes(cur_gray), w, h, partial_refresh=True)
    assert diff_gray is not None
    assert diff_gray.waveform == WAVEFORM_GL16
    assert not diff_gray.full_flash

    # 4. Full redraw -> GC16 + full_flash
    diff_full = compute_dirty_rect(bytes(base), bytes(cur_bw), w, h, partial_refresh=False)
    assert diff_full is not None
    assert diff_full.waveform == WAVEFORM_GC16
    assert diff_full.full_flash
    assert (diff_full.x, diff_full.y, diff_full.w, diff_full.h) == (0, 0, w, h)

    # 5. End-to-end PushHub broadcast & catch-up stream
    async def _run_stream():
        hub = PushHub()
        meta = {"hash": "abc12345", "page_id": "p1", "page_name": "Main", "orientation": "portrait", "updated_at": "now"}
        hub.publish_frame(bytes(base), w, h, meta, partial_refresh=False, force_full=True)

        gen = hub.kindle_stream(since_hash="oldhash", keepalive_seconds=1.0)
        pkt_meta = await anext(gen)
        hdr_m = unpack_header(pkt_meta)
        assert hdr_m["msg_type"] == MSG_META
        assert b"abc12345" in pkt_meta[HEADER_SIZE:]

        pkt_frame = await anext(gen)
        hdr_f = unpack_header(pkt_frame)
        assert hdr_f["msg_type"] == MSG_FRAME
        assert hdr_f["flags"] & FLAG_ZLIB
        raw = zlib.decompress(pkt_frame[HEADER_SIZE:])
        assert raw == bytes(base)

        # Publish a small B&W partial update while connected
        meta2 = {**meta, "hash": "def67890"}
        hub.publish_frame(bytes(cur_bw), w, h, meta2, partial_refresh=True, force_full=False)
        pkt_m2 = await anext(gen)
        assert unpack_header(pkt_m2)["msg_type"] == MSG_META
        pkt_f2 = await anext(gen)
        hdr_f2 = unpack_header(pkt_f2)
        assert hdr_f2["msg_type"] == MSG_FRAME
        assert hdr_f2["waveform"] == WAVEFORM_DU
        assert not (hdr_f2["flags"] & FLAG_FULL_FLASH)
        assert len(zlib.decompress(pkt_f2[HEADER_SIZE:])) == hdr_f2["w"] * hdr_f2["h"]
        await gen.aclose()

        # Verify SSE Live View stream emits render event
        sse = hub.sse_stream(keepalive_seconds=1.0)
        ev_str = await anext(sse)
        assert "event: render" in ev_str
        assert "def67890" in ev_str
        await sse.aclose()

    asyncio.run(_run_stream())


def test_ha_websocket_filtering_and_debounce():
    from app.ha_ws import HAWebSocketClient, extract_page_ha_entities, ha_http_to_ws_url
    from app.schemas import PageConfig, WidgetConfig

    assert ha_http_to_ws_url("http://homeassistant.local:8123/") == "ws://homeassistant.local:8123/api/websocket"
    assert ha_http_to_ws_url("https://ha.example.com") == "wss://ha.example.com/api/websocket"

    page = PageConfig(
        id="home",
        name="Home",
        widgets=[
            WidgetConfig(
                id="ha1",
                type="home_assistant",
                settings={"entities": [{"entity_id": "light.kitchen"}, "switch.porch"]},
            )
        ],
    )
    watched = extract_page_ha_entities(page)
    assert watched == {"light.kitchen", "switch.porch"}

    triggered: list[set[str]] = []

    async def on_changed(batch: set[str]):
        triggered.append(batch)

    async def _run():
        cfg = build_default_config()
        ws = HAWebSocketClient(
            get_config=lambda: cfg,
            get_watched_entities=lambda: watched,
            on_entities_changed=on_changed,
            debounce_seconds=0.05,
        )
        # Unwatched entity -> ignored
        assert not ws.handle_state_changed_payload(
            {
                "type": "event",
                "event": {
                    "event_type": "state_changed",
                    "data": {
                        "entity_id": "sensor.unrelated",
                        "old_state": {"state": "1"},
                        "new_state": {"state": "2"},
                    },
                },
            }
        )
        # Same state (attribute-only change) -> ignored
        assert not ws.handle_state_changed_payload(
            {
                "type": "event",
                "event": {
                    "event_type": "state_changed",
                    "data": {
                        "entity_id": "light.kitchen",
                        "old_state": {"state": "on"},
                        "new_state": {"state": "on"},
                    },
                },
            }
        )
        # Rapid burst of two watched entities -> coalesced into one debounced callback
        assert ws.handle_state_changed_payload(
            {
                "type": "event",
                "event": {
                    "event_type": "state_changed",
                    "data": {
                        "entity_id": "light.kitchen",
                        "old_state": {"state": "off"},
                        "new_state": {"state": "on"},
                    },
                },
            }
        )
        assert ws.handle_state_changed_payload(
            {
                "type": "event",
                "event": {
                    "event_type": "state_changed",
                    "data": {
                        "entity_id": "switch.porch",
                        "old_state": {"state": "off"},
                        "new_state": {"state": "on"},
                    },
                },
            }
        )
        await asyncio.sleep(0.12)
        assert len(triggered) == 1
        assert triggered[0] == {"light.kitchen", "switch.porch"}

    asyncio.run(_run())


def test_ha_tablet_sliders_and_kindle_gating():
    from app.fetchers.extras import _build_ha_entity_dict
    from app.html_builder import _render_widget_body
    from app.schemas import WidgetConfig

    dim_light = _build_ha_entity_dict(
        "light.patioswitch",
        "light",
        "Patio Lights",
        {"state": "on", "attributes": {"supported_color_modes": ["brightness"], "brightness": 191}},
    )
    assert dim_light["supports_brightness"] is True
    assert dim_light["brightness_pct"] == 75
    assert dim_light["value"] == "75%"

    hue_light = _build_ha_entity_dict(
        "light.hue_color_lamp_1",
        "light",
        "Light Post",
        {"state": "on", "attributes": {"supported_color_modes": ["color_temp", "xy"], "brightness": 255, "rgb_color": [245, 158, 11]}},
    )
    assert hue_light["supports_color"] is True
    assert hue_light["supports_color_temp"] is True

    fan = _build_ha_entity_dict(
        "fan.ceiling_fan",
        "fan",
        "Ceiling Fan",
        {"state": "on", "attributes": {"percentage": 60, "percentage_step": 10.0, "supported_features": 49}},
    )
    assert fan["supports_percentage"] is True
    assert fan["percentage"] == 60

    sw = _build_ha_entity_dict("switch.walllights", "switch", "WallLights", {"state": "off", "attributes": {}})
    ents = [dim_light, hue_light, fan, sw, sw, sw]
    w = WidgetConfig(id="ha1", type="home_assistant", settings={"layout": "tiles"})
    now = datetime.now()

    tablet_html = _render_widget_body(
        w, {"entities": ents}, now, "Patio", compact=False, card_w=1200, card_h=700, page_ctx={"is_tablet": True}
    )
    assert "w-ha-tiles-3col" in tablet_html
    assert "ha-slider-input" in tablet_html
    assert 'data-ha-action="set_brightness"' in tablet_html
    assert 'data-ha-action="set_percentage"' in tablet_html
    assert "ha-swatches" in tablet_html

    kindle_html = _render_widget_body(
        w, {"entities": ents}, now, "Patio", compact=False, card_w=700, card_h=400, page_ctx={"is_tablet": False}
    )
    assert "ha-slider-input" not in kindle_html
    assert "ha-swatches" not in kindle_html
    assert "w-ha-tiles-3col" not in kindle_html


def test_multi_device_catalog_and_profiles():
    from app.device_catalog import HARDWARE_CATALOG, get_hardware_profile
    from app.schemas import DeviceProfile, build_default_config, ensure_default_devices

    ids = {item["id"] for item in HARDWARE_CATALOG}
    assert "kindle_pw1" in ids
    assert "lenovo_tab_p11_plus" in ids
    assert "pocketbook_inkpad_color_3" in ids
    assert "kobo_clara_libra" in ids
    assert "android_eink_boox" in ids

    assert get_hardware_profile("kindle_pw1")["verified"] is True
    assert get_hardware_profile("lenovo_tab_p11_plus")["verified"] is True
    assert get_hardware_profile("pocketbook_inkpad_color_3")["verified"] is False
    assert get_hardware_profile("pocketbook_inkpad_color_3")["color_eink"] is True
    assert get_hardware_profile("android_eink_boox")["eink_webview"] is True

    cfg = ensure_default_devices(build_default_config())
    assert len(cfg.devices) == 2
    assert cfg.devices[0].id == "default-eink"
    assert cfg.devices[1].id == "default-tablet"

    cfg.devices.append(
        DeviceProfile(
            id="study-pb",
            name="Study InkPad Color 3",
            kind="eink",
            hardware_id="pocketbook_inkpad_color_3",
            width=1404,
            height=1872,
            color_eink=True,
        )
    )
    assert len(cfg.devices) == 3


def test_hidpi_scale_pull_telemetry_client_zip_and_optional_auth(tmp_path, monkeypatch):
    import base64
    import io
    import zipfile
    from fastapi.testclient import TestClient
    from app.main import _PULL_TELEMETRY, app, store
    from app.schemas import DeviceProfile

    orig_path = store.path
    _PULL_TELEMETRY.clear()
    try:
        cfg = build_default_config()
        cfg.devices.append(
            DeviceProfile(
                id="kobo-study",
                name="Study Kobo",
                kind="eink",
                hardware_id="kobo_clara_libra",
                width=1264,
                height=1680,
                scale_factor=1.5,
            )
        )
        store.path = tmp_path / "config.json"
        store.save(cfg)
        client = TestClient(app)

        # 1. Pull-only telemetry headers & HiDPI scale_factor on meta.json
        r_meta = client.get(
            "/api/devices/kobo-study/meta.json",
            headers={
                "X-Device-Battery": "84",
                "X-Device-Charging": "1",
                "X-Device-Wifi-Rssi": "-58",
                "X-Device-Frontlight": "6",
            },
        )
        assert r_meta.status_code == 200
        meta = r_meta.json()
        assert meta["scale_factor"] == 1.5
        assert meta["ppi"] == 300
        assert meta["telemetry"]["battery_percent"] == 84
        assert meta["telemetry"]["charging"] is True
        assert meta["telemetry"]["wifi_rssi_dbm"] == -58
        assert meta["telemetry"]["frontlight"] == 6

        # 2. Pre-configured client-bundle.zip download
        r_zip = client.get("/api/devices/kobo-study/client-bundle.zip")
        assert r_zip.status_code == 200
        assert r_zip.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(r_zip.content)) as zf:
            names = zf.namelist()
            assert "dashboard-client/config.env" in names
            assert "dashboard-client/kobo_dashboard.sh" in names
            env_txt = zf.read("dashboard-client/config.env").decode("utf-8")
            assert 'DEVICE_ID="kobo-study"' in env_txt
            assert "/api/devices/kobo-study/render.png" in env_txt

        # 3. Optional STUDIO_PASSWORD enforcement (keeps display/health open)
        monkeypatch.setenv("STUDIO_PASSWORD", "s3cret-pass")
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/devices/kobo-study/meta.json").status_code == 200
        assert client.get("/api/config").status_code == 401
        creds = base64.b64encode(b"admin:s3cret-pass").decode("ascii")
        assert client.get("/api/config", headers={"Authorization": f"Basic {creds}"}).status_code == 200
    finally:
        monkeypatch.delenv("STUDIO_PASSWORD", raising=False)
        store.path = orig_path
        _PULL_TELEMETRY.clear()


def test_kiosk_pages_per_device_orientation_and_geometry(tmp_path):
    from fastapi.testclient import TestClient
    from app.main import app, store
    from app.schemas import DeviceProfile

    orig_path = store.path
    try:
        cfg = build_default_config()
        cfg.devices.append(
            DeviceProfile(
                id="hallway-ipad",
                name="Hallway iPad",
                kind="tablet",
                hardware_id="ipad_landscape",
                width=2360,
                height=1640,
                scale_factor=1.25,
                orientation="portrait",
                theme="glass_light",
                padding_px=20,
                gap_px=12,
                idle_return_seconds=90,
            )
        )
        store.path = tmp_path / "config.json"
        store.save(cfg)
        client = TestClient(app)

        r = client.get("/api/kiosk/pages?device=hallway-ipad")
        assert r.status_code == 200
        disp = r.json()["display"]
        assert disp["orientation"] == "portrait"
        assert disp["width"] == 1640
        assert disp["height"] == 2360
        assert disp["scale_factor"] == 1.25
        assert disp["theme"] == "glass_light"
        assert disp["padding_px"] == 20
        assert disp["gap_px"] == 12
        assert disp["idle_return_seconds"] == 90
    finally:
        store.path = orig_path


def test_custom_device_url_slugs_validation_and_routing(tmp_path):
    import os
    import pytest
    from fastapi.testclient import TestClient
    from pydantic import ValidationError
    from app.main import app, store
    from app.schemas import DeviceProfile, ensure_default_devices, normalize_url_slug

    # Normalization & reserved/invalid checks
    assert normalize_url_slug("  /Kitchen Display/ ") == "kitchen-display"
    assert normalize_url_slug("") == ""
    with pytest.raises(ValueError, match="reserved"):
        normalize_url_slug("kiosk")
    with pytest.raises(ValueError, match="reserved"):
        normalize_url_slug("api")
    with pytest.raises(ValueError):
        normalize_url_slug("bad/nested/path")

    # Duplicate slug validation across devices
    cfg = ensure_default_devices(build_default_config())
    cfg.devices[0].url_slug = "office-eink"
    cfg.devices[1].url_slug = "kitchen"
    with pytest.raises(ValidationError, match="Duplicate custom URL path"):
        cfg_dup = cfg.model_copy(deep=True)
        cfg_dup.devices.append(DeviceProfile(id="tab2", name="Tab 2", kind="tablet", url_slug="kitchen"))
        type(cfg).model_validate(cfg_dup.model_dump())

    # FastAPI dynamic routing for custom slugs
    orig_path = store.path
    orig_fdir = os.environ.get("DASHBOARD_FRONTEND_DIR")
    try:
        store.path = tmp_path / "config.json"
        store.save(cfg)
        os.environ["DASHBOARD_FRONTEND_DIR"] = str(Path(__file__).resolve().parents[2] / "frontend")
        client = TestClient(app)

        # Bare slug redirects to trailing slash
        r_redir = client.get("/kitchen", follow_redirects=False)
        assert r_redir.status_code == 307
        assert r_redir.headers["location"] == "/kitchen/"

        # Tablet slug serves kiosk.html with injected device ID
        r_tab = client.get("/kitchen/")
        assert r_tab.status_code == 200
        assert 'window.__CLERE_DEVICE_ID__ = "default-tablet"' in r_tab.text
        assert "Clere Kiosk" in r_tab.text

        # Asset under custom slug resolves cleanly
        r_js = client.get("/kitchen/kiosk.js")
        assert r_js.status_code == 200
        assert "__CLERE_DEVICE_ID__" in r_js.text

        # E-Ink slug serves eink.html with injected device ID + meta.json alias
        r_eink = client.get("/office-eink/")
        assert r_eink.status_code == 200
        assert 'window.__CLERE_DEVICE_ID__ = "default-eink"' in r_eink.text
        r_meta = client.get("/office-eink/meta.json")
        assert r_meta.status_code == 200
        assert r_meta.json()["device_id"] == "default-eink"
    finally:
        store.path = orig_path
        if orig_fdir is None:
            os.environ.pop("DASHBOARD_FRONTEND_DIR", None)
        else:
            os.environ["DASHBOARD_FRONTEND_DIR"] = orig_fdir


def test_multi_provider_ai_routing_and_model_discovery(monkeypatch):
    import asyncio
    from app.fetchers import gemini_ai
    from app.schemas import AIConfig

    assert gemini_ai.detect_ai_provider("claude-sonnet-4-6") == "anthropic"
    assert gemini_ai.detect_ai_provider("gpt-4.1-mini") == "openai"
    assert gemini_ai.detect_ai_provider("gemini-3.5-flash-lite") == "gemini"
    assert gemini_ai.detect_ai_provider("llama3.2", explicit="openai_compatible", base_url="http://localhost:11434/v1") == "openai_compatible"

    # Keyless local Ollama is valid when base_url is configured
    assert gemini_ai.is_ai_configured(AIConfig(enabled=True, provider="openai_compatible", api_key="", base_url="http://localhost:11434/v1"))
    assert not gemini_ai.is_ai_configured(AIConfig(enabled=True, provider="anthropic", api_key=""))

    calls = []

    class _DummyResp:
        def __init__(self, payload, status_code=200):
            self._payload = payload
            self.status_code = status_code
            self.text = str(payload)

        def json(self):
            return self._payload

    class _DummyAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            calls.append(("POST", url, headers, json))
            if "anthropic.com" in url:
                return _DummyResp({"content": [{"type": "text", "text": "Claude OK"}]})
            return _DummyResp({"choices": [{"message": {"content": "OpenAI OK"}}]})

        async def get(self, url, headers=None):
            calls.append(("GET", url, headers, None))
            if "anthropic.com" in url:
                return _DummyResp({"data": [{"id": "claude-sonnet-4-6"}, {"id": "claude-haiku-4-5"}]})
            return _DummyResp({"data": [{"id": "gpt-4.1-mini"}, {"id": "gpt-4o-realtime"}, {"id": "text-embedding-3-small"}]})

    monkeypatch.setattr(gemini_ai.httpx, "AsyncClient", _DummyAsyncClient)

    async def _run():
        r_claude = await gemini_ai._call_text("sk-ant-test", "claude-sonnet-4-6", "Hi", allow_fallback=False)
        assert r_claude == "Claude OK"
        r_openai = await gemini_ai._call_text("sk-test", "gpt-4.1-mini", "Hi", allow_fallback=False)
        assert r_openai == "OpenAI OK"
        r_ollama = await gemini_ai._call_text("", "llama3.2", "Hi", allow_fallback=False, provider="openai_compatible", base_url="http://localhost:11434/v1")
        assert r_ollama == "OpenAI OK"

        m_claude = await gemini_ai.list_provider_models("anthropic", "sk-ant-test")
        assert m_claude["ok"] and "claude-sonnet-4-6" in m_claude["models"]

        m_openai = await gemini_ai.list_provider_models("openai", "sk-test")
        assert m_openai["ok"] and m_openai["models"] == ["gpt-4.1-mini"]

    asyncio.run(_run())
    assert any("anthropic.com/v1/messages" in c[1] for c in calls)
    assert any("openai.com/v1/chat/completions" in c[1] for c in calls)
    assert any("localhost:11434/v1/chat/completions" in c[1] for c in calls)


def test_antique_os_theme_renders_classic_98_classes():
    import asyncio
    cfg = build_default_config()
    cfg.tablet_display.theme = "antique_os"
    page = cfg.tablet_pages[0]
    page.theme = "antique_os"
    html_out = asyncio.run(
        build_dashboard_html(
            cfg,
            page,
            mode="tablet",
            offline_mock=True,
        )
    )
    assert "style-antique" in html_out
    assert "#008080" in html_out
    assert "#1084d0" in html_out


def test_orchard_os_eink_themes_and_color_eink():
    import asyncio
    cfg = build_default_config()
    # Tablet Orchard OS
    tpage = cfg.tablet_pages[0]
    tpage.theme = "orchard_os"
    t_html = asyncio.run(build_dashboard_html(cfg, tpage, mode="tablet", offline_mock=True))
    assert "style-orchard" in t_html
    assert "#5c7fa8" in t_html

    # E-Ink Orchard OS + Color E-Ink
    epage = cfg.pages[0]
    epage.theme = "orchard_os"
    e_html = asyncio.run(build_dashboard_html(cfg, epage, mode="eink", offline_mock=True, color_eink=True))
    assert "eink-orchard" in e_html
    assert "eink-color" in e_html

    # E-Ink Broadsheet
    epage.theme = "broadsheet"
    b_html = asyncio.run(build_dashboard_html(cfg, epage, mode="eink", offline_mock=True))
    assert "eink-broadsheet" in b_html
    assert "body.eink-orchard .card:not(.card-bg-transparent)" in b_html
    assert "body.theme-dark.eink-orchard" in b_html
    assert "body.theme-dark.eink-antique" in b_html
    assert "body.theme-dark.eink-broadsheet" in b_html


def test_tablet_live_widget_updates_and_stocks_refresh(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app import html_builder
    from app.main import app, store
    from app.schemas import PageConfig, WidgetConfig

    html_builder.invalidate_widget_cache()
    cfg = build_default_config()
    cfg.tablet_display.refresh_seconds = 45
    tpage = PageConfig(
        id="tablet-markets",
        name="Markets",
        widgets=[
            WidgetConfig(id="w-clk", type="clock", title="", x=0, y=0, w=4, h=4, settings={"style": "minimal"}),
            WidgetConfig(id="w-stk", type="stocks", title="Markets", x=4, y=0, w=8, h=6, settings={"symbols": ["SPY", "BTC-USD"], "show_sparkline": True}),
            WidgetConfig(id="w-ha", type="home_assistant", title="Home", x=0, y=6, w=6, h=4, settings={"entities": []}),
            WidgetConfig(id="w-games", type="kiosk_games", title="Games", x=6, y=6, w=6, h=4, settings={"mode": "hub"}),
        ],
    )
    cfg.tablet_pages = [tpage]

    # Verify page_has_live_market handles list-valued symbols (BTC-USD is 24/7 even when SPY is closed)
    assert html_builder.is_ticker_live("BTC-USD") is True
    assert html_builder.page_has_live_market(tpage) is True

    prices = iter([501.25, 512.80])

    async def _fake_fetch_stocks(settings):
        p = next(prices)
        return {
            "quotes": [
                {"symbol": "SPY", "price": p, "prev_close": 500.0, "delta": p - 500.0, "pct": (p - 500.0) / 5.0, "history": [500.0, p], "history_x": [0.0, 1.0], "error": None},
                {"symbol": "BTC-USD", "price": 95000.0, "prev_close": 94000.0, "delta": 1000.0, "pct": 1.06, "history": [94000.0, 95000.0], "history_x": [0.0, 1.0], "error": None},
            ],
            "show_sparkline": True,
            "empty_hint": None,
            "error": None,
        }

    monkeypatch.setattr(html_builder, "fetch_stocks", _fake_fetch_stocks)

    orig_path = store.path
    try:
        store.path = tmp_path / "config.json"
        store.save(cfg)
        client = TestClient(app)

        # Initial render includes page id, refresh_seconds, live widget poller, and initial stock price
        r_html = client.get("/api/kiosk/render/tablet-markets?live=1&vw=1280&vh=800&dpr=1")
        assert r_html.status_code == 200
        assert 'data-page-id="tablet-markets"' in r_html.text
        assert 'data-refresh-seconds="45"' in r_html.text
        assert "/dashboards/api/kiosk/widgets/" in r_html.text
        assert "$501.25" in r_html.text

        # Live widget update endpoint returns refreshed stock HTML and skips clock / HA / games
        r_upd = client.get("/api/kiosk/widgets/tablet-markets?fresh=1&vw=1280&vh=800&dpr=1")
        assert r_upd.status_code == 200
        payload = r_upd.json()
        assert payload["page_id"] == "tablet-markets"
        widgets = payload["widgets"]
        assert "w-stk" in widgets
        assert "$512.80" in widgets["w-stk"]["html"]
        assert "w-clk" not in widgets
        assert "w-ha" not in widgets
        assert "w-games" not in widgets
    finally:
        store.path = orig_path
        html_builder.invalidate_widget_cache()


def test_generic_devices_viewport_reporting_and_per_device_kiosk_render(tmp_path):
    from fastapi.testclient import TestClient
    from app.device_catalog import HARDWARE_BY_ID
    from app.main import _DETECTED_VIEWPORTS, app, store
    from app.schemas import DeviceProfile, ensure_default_devices

    for gid in ("generic_tablet", "generic_eink", "generic_color_eink", "generic_android_eink"):
        assert gid in HARDWARE_BY_ID
        assert HARDWARE_BY_ID[gid].get("generic") is True
    assert "lenovo_tab_one" in HARDWARE_BY_ID
    assert HARDWARE_BY_ID["lenovo_tab_one"]["width"] == 1340
    assert HARDWARE_BY_ID["lenovo_tab_one"]["height"] == 800

    cfg = ensure_default_devices(build_default_config())
    cfg.tablet_display.theme = "ambient_dark"
    cfg.tablet_pages[0].theme = None
    cfg.devices.append(
        DeviceProfile(
            id="tab-one",
            name="Lenovo Tab One",
            kind="tablet",
            hardware_id="generic_tablet",
            width=1920,
            height=1200,
            orientation="landscape_cw",
            theme="mcm_light",
            padding_px=16,
            gap_px=10,
            url_slug="tab-one",
        )
    )

    orig_path = store.path
    _DETECTED_VIEWPORTS.clear()
    try:
        store.path = tmp_path / "config.json"
        store.save(cfg)
        client = TestClient(app)

        # Report live viewport from the tablet
        r_rep = client.post(
            "/api/kiosk/report-viewport",
            json={"device_id": "tab-one", "vw": 1340, "vh": 800, "dpr": 1.5, "orientation": "landscape_cw"},
        )
        assert r_rep.status_code == 200
        assert r_rep.json()["detected_viewport"]["width"] == 1340

        # GET /api/devices exposes generic flag and detected_viewport without mutating saved config
        r_devs = client.get("/api/devices")
        assert r_devs.status_code == 200
        dev_map = {d["id"]: d for d in r_devs.json()["devices"]}
        assert dev_map["tab-one"]["generic"] is True
        assert dev_map["tab-one"]["width"] == 1920
        assert dev_map["tab-one"]["detected_viewport"]["width"] == 1340
        assert dev_map["tab-one"]["detected_viewport"]["height"] == 800

        # Per-device kiosk render applies tab-one's theme (mcm_light -> style-mcm theme-light)
        page_id = cfg.tablet_pages[0].id
        r_kiosk = client.get(f"/api/kiosk/render/{page_id}?device=tab-one&mock=1")
        assert r_kiosk.status_code == 200
        assert "style-mcm" in r_kiosk.text
        assert "theme-light" in r_kiosk.text

        # Studio render-html with device_id + vw/vh renders at the target tablet's exact dimensions
        r_studio = client.get(f"/api/render-html/{page_id}?device=tablet&device_id=tab-one&vw=1340&vh=800&mock=1")
        assert r_studio.status_code == 200
        assert "width: 1340px;" in r_studio.text
        assert "height: 800px;" in r_studio.text
        assert "style-mcm" in r_studio.text
    finally:
        store.path = orig_path
        _DETECTED_VIEWPORTS.clear()


def test_unpinned_video_backgrounds_distribute_distinct_videos_across_pages(monkeypatch):
    import asyncio
    from datetime import datetime
    from app import html_builder
    from app.schemas import PageBackground

    fake_vids = [{"id": f"vid-{i}", "name": f"Clip {i}"} for i in range(4)]

    class _FakeVideoStore:
        def list_videos(self):
            return fake_vids

        def get_poster_path(self, vid_id):
            return None

    monkeypatch.setattr(html_builder, "VideoStore", _FakeVideoStore)
    bg = PageBackground(kind="video", video_id="", rotation="daily")
    dt = datetime(2026, 12, 28, 12, 0)

    picked = [
        asyncio.run(
            html_builder._fetch_page_background(
                bg, width=1340, height=800, color=True, page_id=f"p-{idx}", page_index=idx, now_dt=dt
            )
        )["video_id"]
        for idx in range(4)
    ]
    assert len(set(picked)) == 4










