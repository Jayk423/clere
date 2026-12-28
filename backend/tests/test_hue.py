from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.config_store import ConfigStore
from app.fetchers.hue import (
    control_hue_resource,
    index_bridge_resources,
    kelvin_to_mirek,
    mirek_to_kelvin,
    normalize_bridge_ip,
    pair_hue_bridge,
    rgb_to_xy,
    xy_to_rgb,
)
from app.html_builder import build_dashboard_html
from app.hue_sse import HueSSEManager, extract_page_hue_resources
from app.schemas import (
    HueBridgeConfig,
    LocationConfig,
    PageConfig,
    PhilipsHueConfig,
    WidgetConfig,
    build_default_config,
)


def _sample_clip_v2_snapshot() -> List[Dict[str, Any]]:
    return [
        {
            "id": "br-res-1",
            "type": "bridge",
            "bridge_id": "001788fffe123456",
            "owner": {"rid": "dev-bridge", "rtype": "device"},
        },
        {
            "id": "dev-bridge",
            "type": "device",
            "metadata": {"name": "Main Hue Bridge"},
        },
        {
            "id": "bh-1",
            "type": "bridge_home",
            "services": [{"rid": "gl-home", "rtype": "grouped_light"}],
        },
        {
            "id": "gl-home",
            "type": "grouped_light",
            "on": {"on": True},
            "dimming": {"brightness": 65.4},
        },
        {
            "id": "room-1",
            "type": "room",
            "metadata": {"name": "Living Room"},
            "services": [{"rid": "gl-room-1", "rtype": "grouped_light"}],
        },
        {
            "id": "gl-room-1",
            "type": "grouped_light",
            "on": {"on": True},
            "dimming": {"brightness": 80.0},
        },
        {
            "id": "zone-1",
            "type": "zone",
            "metadata": {"name": "Downstairs"},
            "services": [{"rid": "gl-zone-1", "rtype": "grouped_light"}],
        },
        {
            "id": "gl-zone-1",
            "type": "grouped_light",
            "on": {"on": False},
            "dimming": {"brightness": 40.0},
        },
        {
            "id": "scene-1",
            "type": "scene",
            "metadata": {"name": "Relax"},
            "group": {"rid": "room-1", "rtype": "room"},
            "status": {"active": "static"},
        },
        {
            "id": "scene-2",
            "type": "scene",
            "metadata": {"name": "Concentrate"},
            "group": {"rid": "room-1", "rtype": "room"},
            "status": {"active": "inactive"},
        },
        {
            "id": "dev-lamp",
            "type": "device",
            "metadata": {"name": "Desk Lamp"},
            "product_data": {"product_archetype": "table_shade"},
        },
        {
            "id": "light-1",
            "type": "light",
            "owner": {"rid": "dev-lamp", "rtype": "device"},
            "metadata": {"name": "Desk Lamp", "archetype": "table_shade"},
            "on": {"on": True},
            "dimming": {"brightness": 55.0},
            "color_temperature": {
                "mirek": 345,
                "mirek_valid": True,
                "mirek_schema": {"mirek_minimum": 153, "mirek_maximum": 500},
            },
            "color": {"xy": {"x": 0.4573, "y": 0.41}},
        },
        {
            "id": "dev-plug",
            "type": "device",
            "metadata": {"name": "Coffee Maker"},
            "product_data": {"product_archetype": "plug"},
        },
        {
            "id": "light-plug-1",
            "type": "light",
            "owner": {"rid": "dev-plug", "rtype": "device"},
            "metadata": {"name": "Coffee Maker", "archetype": "plug"},
            "on": {"on": False},
        },
        {
            "id": "dev-motion",
            "type": "device",
            "metadata": {"name": "Hallway"},
        },
        {
            "id": "mot-1",
            "type": "motion",
            "owner": {"rid": "dev-motion", "rtype": "device"},
            "enabled": True,
            "motion": {"motion": True, "motion_report": {"motion": True}},
        },
        {
            "id": "temp-1",
            "type": "temperature",
            "owner": {"rid": "dev-motion", "rtype": "device"},
            "enabled": True,
            "temperature": {"temperature": 21.5},
        },
        {
            "id": "lux-1",
            "type": "light_level",
            "owner": {"rid": "dev-motion", "rtype": "device"},
            "enabled": True,
            "light": {"light_level": 20001},
        },
        {
            "id": "dev-door",
            "type": "device",
            "metadata": {"name": "Front Door"},
        },
        {
            "id": "cnt-1",
            "type": "contact",
            "owner": {"rid": "dev-door", "rtype": "device"},
            "enabled": True,
            "contact_report": {"state": "contact"},
        },
        {
            "id": "pow-1",
            "type": "device_power",
            "owner": {"rid": "dev-motion", "rtype": "device"},
            "power_state": {"battery_level": 88, "battery_state": "normal"},
        },
    ]


def test_hue_schema_and_config_roundtrip(tmp_path: Path):
    store = ConfigStore(tmp_path / "config.json")
    cfg = store.load()
    cfg.philips_hue = PhilipsHueConfig(
        bridges=[
            HueBridgeConfig(id="hue-1", name="Main Bridge", ip="192.168.1.50", app_key="secret-1", bridge_id="001788fffe123456"),
            HueBridgeConfig(id="hue-2", name="Garage Bridge", ip="192.168.1.51", app_key="secret-2", enabled=False),
        ],
        live_refresh_seconds=45,
    )
    cfg.pages[0].widgets.append(
        WidgetConfig(
            id="w-hue-1",
            type="philips_hue",
            title="Hue Lights",
            x=0,
            y=0,
            w=6,
            h=4,
            settings={"layout": "tiles", "show_inline_scenes": True, "items": [{"item_id": "hue-1:room:gl-room-1", "label": "Living Room"}]},
        )
    )
    store.save(cfg)
    reloaded = store.load()
    assert len(reloaded.philips_hue.bridges) == 2
    assert reloaded.philips_hue.bridges[0].name == "Main Bridge"
    assert reloaded.philips_hue.bridges[1].enabled is False
    assert reloaded.philips_hue.live_refresh_seconds == 45
    assert any(w.type == "philips_hue" for w in reloaded.pages[0].widgets)


def test_hue_color_and_ip_utilities():
    assert normalize_bridge_ip("https://192.168.1.50/") == "192.168.1.50"
    assert normalize_bridge_ip("  http://10.0.0.12/clip/v2  ") == "10.0.0.12"

    x, y = rgb_to_xy(245, 158, 11)
    assert 0.4 < x < 0.7 and 0.3 < y < 0.6
    rgb = xy_to_rgb(x, y, 1.0)
    assert len(rgb) == 3 and rgb[0] > rgb[2]

    assert kelvin_to_mirek(2000) == 500
    assert kelvin_to_mirek(6500) == 154
    assert kelvin_to_mirek(10000) == 153  # clamped
    assert 2850 <= mirek_to_kelvin(345) <= 2950


def test_index_bridge_resources_all_types():
    br = HueBridgeConfig(id="hue-1", name="Main Bridge", ip="192.168.1.50", app_key="k1")
    snap = _sample_clip_v2_snapshot()
    items = index_bridge_resources(br, snap, units="imperial", multi_bridge=False)

    # Master control
    master = items["hue-1:master:gl-home"]
    assert master["label"] == "All Lights"
    assert master["is_on"] is True and master["brightness_pct"] == 65
    assert master["supports_brightness"] is True

    # Room with inline scenes
    room = items["hue-1:room:gl-room-1"]
    assert room["label"] == "Living Room"
    assert room["value"] == "On · 80%"
    assert [s["name"] for s in room["scenes"]] == ["Concentrate", "Relax"]
    assert next(s for s in room["scenes"] if s["name"] == "Relax")["is_active"] is True

    # Zone
    zone = items["hue-1:zone:gl-zone-1"]
    assert zone["is_on"] is False and zone["value"] == "Off"

    # Color light
    light = items["hue-1:light:light-1"]
    assert light["supports_brightness"] is True
    assert light["supports_color"] is True
    assert light["supports_color_temp"] is True
    assert light["brightness_pct"] == 55

    # Smart plug (non-dimmable)
    plug = items["hue-1:plug:light-plug-1"]
    assert plug["kind"] == "plug"
    assert plug["supports_brightness"] is False
    assert plug["toggleable"] is True
    assert plug["value"] == "Off"

    # Standalone scene
    scene = items["hue-1:scene:scene-1"]
    assert scene["is_on"] is True and scene["value"] == "Active"
    assert "Living Room" in scene["label"]

    # Sensors
    assert items["hue-1:motion:mot-1"]["value"] == "Motion"
    assert items["hue-1:motion:mot-1"]["toggleable"] is False
    assert items["hue-1:temperature:temp-1"]["value"] == "70.7°F"
    assert items["hue-1:light_level:lux-1"]["value"] == "100 lx"
    assert items["hue-1:contact:cnt-1"]["value"] == "Closed"
    assert items["hue-1:battery:pow-1"]["value"] == "88%"

    # Metric temperature check
    items_metric = index_bridge_resources(br, snap, units="metric", multi_bridge=True)
    assert items_metric["hue-1:temperature:temp-1"]["value"] == "21.5°C"
    assert items_metric["hue-1:master:gl-home"]["label"] == "All Lights (Main Bridge)"


def test_pair_hue_bridge_waiting_and_success():
    class _FakeResp:
        def __init__(self, status_code: int, data: Any):
            self.status_code = status_code
            self._data = data

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

        def json(self) -> Any:
            return self._data

    # 1. Link button not pressed (error 101)
    client_wait = MagicMock()
    client_wait.__aenter__ = AsyncMock(return_value=client_wait)
    client_wait.__aexit__ = AsyncMock(return_value=None)
    client_wait.post = AsyncMock(return_value=_FakeResp(200, [{"error": {"type": 101, "description": "link button not pressed"}}]))

    with patch("app.fetchers.hue.httpx.AsyncClient", return_value=client_wait):
        res_wait = asyncio.run(pair_hue_bridge("192.168.1.50"))
    assert res_wait["status"] == "waiting_for_button"
    assert res_wait["ok"] is False

    # 2. Link button pressed -> success + identity lookup
    client_ok = MagicMock()
    client_ok.__aenter__ = AsyncMock(return_value=client_ok)
    client_ok.__aexit__ = AsyncMock(return_value=None)
    client_ok.post = AsyncMock(return_value=_FakeResp(200, [{"success": {"username": "appkey-xyz", "clientkey": "ck-123"}}]))
    client_ok.get = AsyncMock(
        side_effect=[
            _FakeResp(200, {"data": [{"bridge_id": "001788fffe999999", "owner": {"rid": "dev-b"}}]}),
            _FakeResp(200, {"data": [{"metadata": {"name": "Upstairs Hue"}}]}),
        ]
    )

    with patch("app.fetchers.hue.httpx.AsyncClient", return_value=client_ok):
        res_ok = asyncio.run(pair_hue_bridge("192.168.1.50"))
    assert res_ok["ok"] is True
    assert res_ok["status"] == "paired"
    assert res_ok["app_key"] == "appkey-xyz"
    assert res_ok["bridge_id"] == "001788fffe999999"
    assert res_ok["name"] == "Upstairs Hue"


def test_control_hue_resource_payloads():
    hue_cfg = PhilipsHueConfig(bridges=[HueBridgeConfig(id="hue-1", name="Main", ip="192.168.1.50", app_key="k1")])
    loc = LocationConfig()
    put_calls: List[tuple[str, Dict[str, Any]]] = []

    class _FakeResp:
        def __init__(self, status_code: int, data: Any):
            self.status_code = status_code
            self._data = data

        def json(self) -> Any:
            return self._data

    client = MagicMock()
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    client.get = AsyncMock(return_value=_FakeResp(200, {"data": [{"on": {"on": True}}]}))

    async def _fake_put(url: str, headers: Any = None, json: Any = None):
        put_calls.append((url, json))
        return _FakeResp(200, {"data": []})

    client.put = AsyncMock(side_effect=_fake_put)

    with (
        patch("app.fetchers.hue.httpx.AsyncClient", return_value=client),
        patch("app.fetchers.hue.fetch_hue_states_batch", new=AsyncMock(return_value={})),
    ):
        # Toggle light (currently on -> turns off)
        ok, _ = asyncio.run(control_hue_resource("hue-1:light:light-1", {"action": "toggle"}, global_hue=hue_cfg, global_location=loc))
        assert ok is True
        assert put_calls[-1] == ("https://192.168.1.50/clip/v2/resource/light/light-1", {"on": {"on": False}})

        # Brightness 0 -> turns off without dimming
        ok, _ = asyncio.run(control_hue_resource("hue-1:room:gl-room-1", {"action": "set_brightness", "brightness_pct": 0}, global_hue=hue_cfg, global_location=loc))
        assert ok is True
        assert put_calls[-1] == ("https://192.168.1.50/clip/v2/resource/grouped_light/gl-room-1", {"on": {"on": False}})

        # Brightness 75 -> on + dimming
        ok, _ = asyncio.run(control_hue_resource("hue-1:room:gl-room-1", {"action": "set_brightness", "brightness_pct": 75}, global_hue=hue_cfg, global_location=loc))
        assert ok is True
        assert put_calls[-1] == ("https://192.168.1.50/clip/v2/resource/grouped_light/gl-room-1", {"on": {"on": True}, "dimming": {"brightness": 75.0}})

        # Inline scene activation on room
        ok, _ = asyncio.run(control_hue_resource("hue-1:room:gl-room-1", {"action": "activate_scene", "scene_id": "scene-1"}, global_hue=hue_cfg, global_location=loc))
        assert ok is True
        assert put_calls[-1] == ("https://192.168.1.50/clip/v2/resource/scene/scene-1", {"recall": {"action": "active"}})

        # Read-only sensor cannot be controlled
        ok_sensor, _ = asyncio.run(control_hue_resource("hue-1:motion:mot-1", {"action": "toggle"}, global_hue=hue_cfg, global_location=loc))
        assert ok_sensor is False


def test_hue_sse_event_matching():
    page = PageConfig(
        id="p1",
        name="Home",
        widgets=[
            WidgetConfig(
                id="w1",
                type="philips_hue",
                settings={"items": [{"item_id": "hue-1:room:gl-room-1"}, {"item_id": "hue-1:light:light-1"}]},
            )
        ],
    )
    watched = extract_page_hue_resources(page)
    assert ("hue-1", "gl-room-1") in watched
    assert ("hue-1", "light-1") in watched

    invalidated: list[bool] = []
    changed_batches: list[set] = []

    async def _run():
        async def _on_changed(batch):
            changed_batches.append(batch)

        mgr = HueSSEManager(
            get_config=build_default_config,
            get_watched_resources=lambda: watched,
            on_resources_changed=_on_changed,
            on_any_hue_event=lambda: invalidated.append(True),
            debounce_seconds=0.05,
        )
        # Unrelated resource still invalidates cache but does not trigger E-Ink refresh
        assert mgr.handle_sse_events("hue-1", [{"type": "update", "data": [{"type": "light", "id": "other-light"}]}]) is False
        assert len(invalidated) == 1
        # Watched resource triggers debounced callback
        assert mgr.handle_sse_events("hue-1", [{"type": "update", "data": [{"type": "light", "id": "light-1"}]}]) is True
        await asyncio.sleep(0.1)
        assert changed_batches == [{("hue-1", "light-1")}]

    asyncio.run(_run())


def test_html_builder_renders_philips_hue_eink_and_tablet():
    cfg = build_default_config()
    hue_widget = WidgetConfig(
        id="w-hue-test",
        type="philips_hue",
        title="Philips Hue",
        x=0,
        y=0,
        w=12,
        h=8,
        settings={"layout": "tiles", "show_inline_scenes": True, "items": [{"item_id": "mock:room:r1", "label": "Living Room"}]},
    )
    cfg.pages[0].widgets = [hue_widget]
    cfg.tablet_pages[0].widgets = [hue_widget]

    eink_html = asyncio.run(build_dashboard_html(cfg, cfg.pages[0], offline_mock=True))
    assert 'data-ha-provider="hue"' in eink_html
    assert "Living Room" in eink_html
    assert "Desk Lamp" in eink_html

    tablet_html = asyncio.run(build_dashboard_html(cfg, cfg.tablet_pages[0], mode="tablet", offline_mock=True))
    assert 'data-hue-label="Living Room"' in tablet_html
    assert 'hue-tiles-adaptive' in tablet_html
    assert "/dashboards/api/kiosk/hue/control" in tablet_html
    assert "/dashboards/api/kiosk/hue/states" in tablet_html


def test_hue_tablet_adaptive_grid_hero_and_list_layouts():
    from datetime import datetime
    from app.html_builder import _render_widget_body

    eight_rooms = [
        {
            "item_id": f"hue-1:room:r{i}",
            "kind": "zone" if i == 6 else "room",
            "label": f"Room {i}",
            "value": "Off",
            "is_on": False,
            "toggleable": True,
            "supports_brightness": True,
            "brightness_pct": 0,
        }
        for i in range(8)
    ]
    ctx = {"is_tablet": True}
    now = datetime(2026, 12, 27, 12, 0)

    # 8 rooms on a full-screen 1280x800 and 2000x1200 tablet card should choose 4x2 (--hue-cols:4), not 2x4
    w_tiles = WidgetConfig(id="w-hue-8", type="philips_hue", title="", settings={"layout": "tiles"})
    html_1280 = _render_widget_body(w_tiles, {"items": eight_rooms}, now, "Lights", False, card_w=1232, card_h=735, page_ctx=ctx)
    assert "--hue-cols:4;" in html_1280
    assert "--hue-tw:" in html_1280 and "--hue-th:" in html_1280
    assert "hue-compact" not in html_1280
    assert "hue-tile-kind" in html_1280
    assert "hue-tile-inline-lbl" in html_1280
    assert "ha-slider-wrap" in html_1280

    html_2000 = _render_widget_body(w_tiles, {"items": eight_rooms}, now, "Lights", False, card_w=1926, card_h=1099, page_ctx=ctx)
    assert "--hue-cols:4;" in html_2000

    # Short height should trigger Step 1 (hue-compact: large inline heading + slider kept), ultra-short triggers Step 2 (hue-ultra-compact)
    html_short = _render_widget_body(w_tiles, {"items": eight_rooms}, now, "Lights", False, card_w=1286, card_h=380, page_ctx=ctx)
    assert "hue-compact" in html_short
    assert "hue-ultra-compact" not in html_short
    html_ultrashort = _render_widget_body(w_tiles, {"items": eight_rooms}, now, "Lights", False, card_w=1286, card_h=220, page_ctx=ctx)
    assert "hue-compact" in html_ultrashort
    assert "hue-ultra-compact" in html_ultrashort

    # Auto layout with 8 items on a spacious tablet card should also use adaptive tiles
    w_auto = WidgetConfig(id="w-hue-auto", type="philips_hue", title="", settings={"layout": "auto"})
    html_auto = _render_widget_body(w_auto, {"items": eight_rooms}, now, "Lights", False, card_w=1232, card_h=735, page_ctx=ctx)
    assert "hue-tiles-adaptive" in html_auto
    assert "--hue-cols:4;" in html_auto

    # Hero layout should use full-space hue-hero-tablet with inline compact heading + mid stage + slider
    w_hero = WidgetConfig(id="w-hue-hero", type="philips_hue", title="", settings={"layout": "hero"})
    html_hero = _render_widget_body(w_hero, {"items": [eight_rooms[0]]}, now, "Lights", False, card_w=600, card_h=400, page_ctx=ctx)
    assert "hue-hero-tablet" in html_hero
    assert "hue-hero-mid" in html_hero
    assert "hue-hero-inline-lbl" in html_hero
    assert 'data-hue-label="Room 0"' in html_hero
    assert "ha-slider-wrap" in html_hero

    # List layout on tablet should stretch tactile rows with inline sliders and 2 columns when wide & dense
    w_list = WidgetConfig(id="w-hue-list", type="philips_hue", title="", settings={"layout": "list"})
    html_list = _render_widget_body(w_list, {"items": eight_rooms}, now, "Lights", False, card_w=1200, card_h=500, page_ctx=ctx)
    assert "hue-list-tablet" in html_list
    assert "--hue-list-cols:2;" in html_list
    assert "hue-row-tablet" in html_list
    assert "hue-row-slider" in html_list


def test_hue_and_ha_live_colors_gradients_and_icons():
    from datetime import datetime
    from app.fetchers.hue import build_gradient_colors, kelvin_to_rgb
    from app.fetchers.extras import _build_ha_entity_dict
    from app.html_builder import _render_widget_body, _smart_home_svg

    # 1. Kelvin-to-RGB warm vs cool ramp
    warm = kelvin_to_rgb(2000)
    cool = kelvin_to_rgb(6500)
    assert warm[0] > warm[2]  # warm amber
    assert cool[2] > cool[0]  # cool ice-blue

    # 2. Deduplication & multi-stop gradient ordering
    p1, g1 = build_gradient_colors([[255, 100, 0], [250, 105, 5]])
    assert p1 == [255, 100, 0] and g1 == []  # near-identical deduplicated to solid color
    p2, g2 = build_gradient_colors([[56, 189, 248], [168, 85, 247], [245, 158, 11]])
    assert p2 is not None and len(g2) == 3

    # 3. Room gradient aggregation from On member lights only
    snap = [
        {"id": "room-1", "type": "room", "metadata": {"name": "Living Room", "archetype": "living_room"},
         "services": [{"rid": "gl-1", "rtype": "grouped_light"}],
         "children": [{"rid": "l1", "rtype": "light"}, {"rid": "l2", "rtype": "light"}, {"rid": "l3", "rtype": "light"}]},
        {"id": "gl-1", "type": "grouped_light", "on": {"on": True}, "dimming": {"brightness": 75.0}},
        {"id": "l1", "type": "light", "metadata": {"name": "Lamp A", "archetype": "table_shade"},
         "on": {"on": True}, "dimming": {"brightness": 40.0}, "color": {"xy": {"x": 0.15, "y": 0.06}}},
        {"id": "l2", "type": "light", "metadata": {"name": "Lamp B", "archetype": "hue_lightstrip"},
         "on": {"on": True}, "dimming": {"brightness": 80.0}, "color": {"xy": {"x": 0.67, "y": 0.32}}},
        {"id": "l3", "type": "light", "metadata": {"name": "Lamp Off"},
         "on": {"on": False}, "dimming": {"brightness": 100.0}, "color": {"xy": {"x": 0.17, "y": 0.70}}},
    ]
    br = HueBridgeConfig(id="hue-1", name="Bridge", ip="192.168.1.50", app_key="k1")
    indexed = index_bridge_resources(br, snap)
    room = indexed["hue-1:room:gl-1"]
    assert room["archetype"] == "living_room"
    assert len(room["gradient_colors"]) == 2  # only l1 and l2 (l3 is Off)
    assert room["rgb_color"] is not None

    # 4. Rendered Hue & HA tiles include --ha-grad, ha-has-grad, and archetype/MDI SVG icons
    now = datetime(2026, 12, 27, 12, 0)
    ctx = {"is_tablet": True}
    w_hue = WidgetConfig(id="w-hue-g", type="philips_hue", title="", settings={"layout": "tiles"})
    hue_html = _render_widget_body(w_hue, {"items": [room]}, now, "Lights", False, card_w=600, card_h=400, page_ctx=ctx)
    assert "ha-has-grad" in hue_html
    assert "--ha-grad:linear-gradient(90deg," in hue_html
    assert "--ha-grad-light:linear-gradient(90deg," in hue_html
    assert "--ha-rgb-dark:" in hue_html
    assert "--ha-rgb-light:" in hue_html

    # 4b. Daylight-white Hue lights get a warm high-contrast light-mode RGB instead of white-on-white
    from app.html_builder import _light_mode_safe_rgb
    assert _light_mode_safe_rgb(245, 245, 241) == (217, 119, 6)
    assert _light_mode_safe_rgb(230, 242, 255) == (2, 132, 199)
    assert _light_mode_safe_rgb(220, 38, 38) == (220, 38, 38)

    ha_ent = _build_ha_entity_dict(
        "light.patio_lights",
        "light",
        "Patio Lights",
        {
            "state": "on",
            "attributes": {
                "friendly_name": "Patio Lights",
                "icon": "mdi:string-lights",
                "supported_color_modes": ["color_temp"],
                "color_temp_kelvin": 2700,
                "brightness": 180,
            },
        },
    )
    assert ha_ent["icon"] == "mdi:string-lights"
    assert ha_ent["rgb_color"] == kelvin_to_rgb(2700)
    ha_ent["gradient_colors"] = [[255, 196, 118], [56, 189, 248]]
    w_ha = WidgetConfig(id="w-ha-g", type="home_assistant", title="", settings={"layout": "tiles"})
    ha_html = _render_widget_body(w_ha, {"entities": [ha_ent]}, now, "Patio", False, card_w=600, card_h=400, page_ctx=ctx)
    assert "ha-has-grad" in ha_html
    assert "--ha-grad:linear-gradient(90deg," in ha_html
    assert _smart_home_svg("room", archetype="bedroom") != _smart_home_svg("room", archetype="dining")
    assert _smart_home_svg("light", icon="mdi:ceiling-light") != _smart_home_svg("light", icon="mdi:wall-sconce")


def test_hue_api_endpoints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DASHBOARDS_CONFIG_PATH", str(tmp_path / "config.json"))
    monkeypatch.setenv("CLERE_DISABLE_SCHEDULER", "1")
    from app import main as app_main

    store = ConfigStore(tmp_path / "config.json")
    cfg = store.load()
    cfg.philips_hue = PhilipsHueConfig(
        bridges=[HueBridgeConfig(id="hue-1", name="Main", ip="192.168.1.50", app_key="k1")]
    )
    cfg.tablet_pages[0].widgets.append(
        WidgetConfig(
            id="tw-hue-1",
            type="philips_hue",
            title="Hue",
            settings={"items": [{"item_id": "hue-1:light:light-1", "label": "Desk Lamp"}]},
        )
    )
    store.save(cfg)
    monkeypatch.setattr(app_main, "store", store)

    with TestClient(app_main.app) as client:
        # Unconfigured item_id must be rejected with 403
        r_forbid = client.post("/api/kiosk/hue/toggle", json={"item_id": "hue-1:light:unconfigured"})
        assert r_forbid.status_code == 403

        # Configured item_id succeeds
        with patch.object(app_main, "control_hue_resource", new=AsyncMock(return_value=(True, {"item_id": "hue-1:light:light-1", "is_on": False, "value": "Off"}))):
            r_ok = client.post("/api/kiosk/hue/toggle", json={"item_id": "hue-1:light:light-1"})
            assert r_ok.status_code == 200
            assert r_ok.json()["ok"] is True

        # Pair endpoint delegates cleanly
        with patch.object(app_main, "pair_hue_bridge", new=AsyncMock(return_value={"ok": False, "status": "waiting_for_button"})):
            r_pair = client.post("/api/hue/pair", json={"ip": "192.168.1.50"})
            assert r_pair.status_code == 200
            assert r_pair.json()["status"] == "waiting_for_button"
