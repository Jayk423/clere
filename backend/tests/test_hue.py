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


def test_hue_api_endpoints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("DASHBOARDS_CONFIG_PATH", str(tmp_path / "config.json"))
    monkeypatch.setenv("INKYCAL_DISABLE_SCHEDULER", "1")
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
