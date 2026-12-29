from __future__ import annotations

import asyncio
import base64
import os
import stat
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.config_store import ConfigStore
from app.html_builder import build_dashboard_html
from app.main import app, store as main_store
from app.scheduler import RenderScheduler
from app.schemas import AndroidKioskConfig, DashboardConfig, PageConfig, WidgetConfig, build_default_config, ensure_default_devices
from app.tablet_hub import (
    AndroidAgentHub,
    build_pairing_qr_payload,
    build_tablet_policy,
    build_zero_touch_qr_payload,
    generate_agent_token,
    normalize_command,
    normalize_telemetry,
    render_qr_svg,
    tablet_hub,
    verify_agent_token,
)


def test_android_kiosk_config_defaults_and_pin_validation():
    ak = AndroidKioskConfig()
    assert ak.enabled is False
    assert ak.kiosk_pin == "0000"
    assert ak.quiet_mode == "off"

    ak2 = AndroidKioskConfig(kiosk_pin="123456", quiet_mode="blackout", quiet_brightness=10)
    assert ak2.kiosk_pin == "123456"

    with pytest.raises(ValueError):
        AndroidKioskConfig(kiosk_pin="12")


def test_config_store_enforces_0600_permissions(tmp_path: Path):
    cfg_path = tmp_path / "config.json"
    cs = ConfigStore(cfg_path)
    cfg = ensure_default_devices(build_default_config())
    cs.save(cfg)
    mode = stat.S_IMODE(cfg_path.stat().st_mode)
    assert mode == 0o600

    # Save a second time to verify backup file also gets 0o600
    cs.save(cfg)
    backups = list((tmp_path / "backups").glob("config-*.json"))
    assert len(backups) == 1
    assert stat.S_IMODE(backups[0].stat().st_mode) == 0o600


def test_command_aliases_and_telemetry_normalization():
    cmd, params = normalize_command("blackout_on", {})
    assert cmd == "display.blackout"
    assert params == {"enabled": True}

    cmd2, _ = normalize_command("brightness", {"value": 128})
    assert cmd2 == "display.brightness"

    norm = normalize_telemetry(
        {
            "battery_percent": 82,
            "charging": True,
            "battery_temp_c": 30.0,
            "wifi_ssid": "ClereLAN",
            "wifi_signal_dbm": -52,
            "screen_on": True,
            "screen_brightness": 255,
            "is_device_owner": True,
        },
        connected=True,
        meta={"protocol_version": 1, "capabilities": ["device_owner", "lock_task"], "app_version": "1.0.0"},
    )
    assert norm["reachable"] is True
    assert norm["battery_percent"] == 82
    assert norm["battery_temp_f"] == 86
    assert norm["wifi_bars"] == 4
    assert norm["fl_intensity"] == 24
    assert norm["is_device_owner"] is True
    assert "lock_task" in norm["capabilities"]


def test_qr_payloads_and_svg_rendering():
    cfg = ensure_default_devices(build_default_config())
    tab = next(d for d in cfg.devices if d.kind == "tablet")
    tab.android_kiosk.enabled = True
    tab.android_kiosk.agent_token = generate_agent_token()

    pair = build_pairing_qr_payload("http://192.168.1.10:8087", tab)
    assert pair["clere_pair"] == 1
    assert pair["device_id"] == tab.id
    assert pair["token"] == tab.android_kiosk.agent_token

    zt = build_zero_touch_qr_payload(
        "http://192.168.1.10:8087",
        tab,
        apk_info={"available": True, "cert_signature_checksum": "abc123checksum"},
        wifi_ssid="HomeNet",
        wifi_password="secret",
    )
    assert zt["android.app.extra.PROVISIONING_DEVICE_ADMIN_SIGNATURE_CHECKSUM"] == "abc123checksum"
    assert zt["android.app.extra.PROVISIONING_WIFI_SSID"] == "HomeNet"
    assert zt["android.app.extra.PROVISIONING_ADMIN_EXTRAS_BUNDLE"]["device_id"] == tab.id

    svg = render_qr_svg('{"clere_pair":1}')
    assert "<svg" in svg and "</svg>" in svg


def test_hub_event_bus_and_rpc_roundtrip():
    async def _run():
        hub = AndroidAgentHub()
        received_events = []

        async def listener(dev_id: str, ev_name: str, data: dict):
            received_events.append((dev_id, ev_name, data))

        hub.on_event(listener)

        class FakeWS:
            def __init__(self):
                self.sent = []

            async def send_json(self, obj):
                self.sent.append(obj)
                if obj.get("type") == "rpc":
                    await hub.handle_message(
                        sess,
                        {"type": "rpc_result", "id": obj["id"], "ok": True, "result": {"screen_brightness": 120}},
                    )

        ws = FakeWS()
        sess = await hub.register("tab-1", ws)
        await hub.handle_message(
            sess,
            {
                "type": "hello",
                "protocol_version": 1,
                "capabilities": ["brightness", "app_launch"],
                "is_device_owner": False,
                "telemetry": {"battery_percent": 75, "charging": False, "screen_brightness": 200},
                "apps": [{"package": "com.spotify.music", "label": "Spotify"}],
            },
        )
        await hub.handle_message(sess, {"type": "event", "event": "screen.changed", "data": {"screen_on": True}})

        assert len(received_events) == 1
        assert received_events[0] == ("tab-1", "screen.changed", {"screen_on": True})

        res = await hub.run_action("tab-1", "brightness", {"value": 120})
        assert res["command"] == "display.brightness"
        assert hub.get_status("tab-1")["screen_brightness"] == 120

        apps = await hub.list_apps("tab-1")
        assert apps == [{"package": "com.spotify.music", "label": "Spotify"}]
        await hub.unregister("tab-1", sess)
        assert hub.is_connected("tab-1") is False

    asyncio.run(_run())


def test_scheduler_tablet_quiet_hours_transitions(tmp_path: Path, monkeypatch):
    async def _run():
        cs = ConfigStore(tmp_path / "config.json")
        cfg = ensure_default_devices(build_default_config())
        cfg.schedule.quiet_hours.enabled = True
        cfg.schedule.quiet_hours.start_hour = 23
        cfg.schedule.quiet_hours.end_hour = 6
        tab = next(d for d in cfg.devices if d.kind == "tablet")
        tab.android_kiosk.enabled = True
        tab.android_kiosk.quiet_mode = "blackout"
        tab.android_kiosk.quiet_brightness = 12
        tab.android_kiosk.day_brightness = 195
        cs.save(cfg)

        calls = []
        monkeypatch.setattr(tablet_hub, "is_connected", lambda dev_id: dev_id == tab.id)

        async def fake_run(dev_id, cmd, params=None, **kw):
            calls.append((dev_id, cmd, params))
            return {"command": cmd, "result": {}}

        monkeypatch.setattr(tablet_hub, "run_action", fake_run)

        sched = RenderScheduler(cs)
        tz = ZoneInfo("America/New_York")
        await sched.sync_tablet_quiet_hours(cfg, datetime(2026, 12, 28, 23, 30, tzinfo=tz))
        assert calls == [
            (tab.id, "display.brightness", {"value": 12}),
            (tab.id, "display.blackout", {"enabled": True}),
        ]
        calls.clear()
        await sched.sync_tablet_quiet_hours(cfg, datetime(2026, 12, 28, 23, 45, tzinfo=tz))
        assert calls == []

        await sched.sync_tablet_quiet_hours(cfg, datetime(2026, 12, 29, 7, 0, tzinfo=tz))
        assert calls == [
            (tab.id, "display.blackout", {"enabled": False}),
            (tab.id, "display.brightness", {"value": 195}),
            (tab.id, "screen.on", {}),
        ]

    asyncio.run(_run())


def test_kiosk_launcher_renders_android_app_and_tablet_action():
    cfg = ensure_default_devices(build_default_config())
    page = PageConfig(
        id="p-kl",
        name="Launcher Test",
        widgets=[
            WidgetConfig(
                id="w-kl",
                type="kiosk_launcher",
                x=0,
                y=0,
                w=12,
                h=6,
                settings={
                    "layout": "grid",
                    "columns": 2,
                    "items": [
                        {
                            "label": "Spotify",
                            "target_type": "android_app",
                            "package": "com.spotify.music",
                            "url": "https://open.spotify.com/",
                            "icon": "music",
                            "accent": "emerald",
                        },
                        {
                            "label": "Sleep",
                            "target_type": "tablet_action",
                            "tablet_action": "screen_off",
                            "url": "#",
                            "icon": "bed",
                            "accent": "slate",
                        },
                    ],
                },
            )
        ],
    )
    html = asyncio.run(build_dashboard_html(cfg, page, mode="tablet", offline_mock=True))
    assert 'data-kl-type="android_app"' in html
    assert 'data-kl-package="com.spotify.music"' in html
    assert 'data-kl-type="tablet_action"' in html
    assert 'data-kl-action="screen_off"' in html


def test_tablet_api_ws_provisioning_apk_and_security(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DASHBOARDS_DISABLE_SCHEDULER", "1")
    monkeypatch.setenv("DASHBOARDS_MEDIA_DIR", str(tmp_path / "media"))
    main_store.path = tmp_path / "config.json"

    cfg = ensure_default_devices(build_default_config())
    tab = next(d for d in cfg.devices if d.kind == "tablet")
    tab.android_kiosk.enabled = True
    tab.android_kiosk.agent_token = generate_agent_token()
    tab.android_kiosk.kiosk_pin = "4321"
    main_store.save(cfg)

    client = TestClient(app)

    # /api/kiosk/pages must never leak agent_token or kiosk_pin
    kp = client.get(f"/api/kiosk/pages?device={tab.id}")
    assert kp.status_code == 200
    assert tab.android_kiosk.agent_token not in kp.text
    assert "4321" not in kp.text

    # Provisioning endpoint returns Pairing & Zero-Touch SVGs
    prov = client.get(f"/api/tablet/{tab.id}/provisioning?server_url=http://192.168.1.5:8087")
    assert prov.status_code == 200
    pdata = prov.json()
    assert "<svg" in pdata["pairing"]["qr_svg"]
    assert "<svg" in pdata["zero_touch"]["qr_svg"]
    assert "dpm set-device-owner" in pdata["adb_device_owner_cmd"]

    # Upload & download APK
    fake_apk = b"PK\x03\x04" + b"\x00" * 2048
    up = client.post(
        "/api/tablet/apk",
        files={"file": ("clere-kiosk.apk", fake_apk, "application/vnd.android.package-archive")},
        data={"version_name": "1.2.3", "version_code": "12", "cert_signature_checksum": "sigXYZ"},
    )
    assert up.status_code == 200
    assert up.json()["available"] is True
    assert up.json()["version_name"] == "1.2.3"
    dl = client.get("/api/tablet/apk")
    assert dl.status_code == 200
    assert dl.content == fake_apk

    # WebSocket rejects bad token
    with pytest.raises(Exception):
        with client.websocket_connect(f"/api/tablet/ws?device={tab.id}&token=wrong"):
            pass

    # WebSocket accepts valid token, sends welcome+policy, and updates live status & apps
    with client.websocket_connect(
        f"/api/tablet/ws?device={tab.id}",
        headers={"Authorization": f"Bearer {tab.android_kiosk.agent_token}"},
    ) as ws:
        welcome = ws.receive_json()
        assert welcome["type"] == "welcome"
        assert welcome["policy"]["kiosk_pin"] == "4321"

        ws.send_json(
            {
                "type": "hello",
                "protocol_version": 1,
                "capabilities": ["brightness", "app_launch", "device_owner"],
                "is_device_owner": True,
                "device_model": "Lenovo Tab P11 Plus",
                "android_version": "12",
                "app_version": "1.0.0",
                "telemetry": {"battery_percent": 91, "charging": True, "screen_brightness": 180},
                "apps": [{"package": "com.spotify.music", "label": "Spotify"}],
            }
        )
        # Allow message processing
        st = client.get(f"/api/tablet/{tab.id}/status")
        assert st.status_code == 200
        sdata = st.json()
        assert sdata["reachable"] is True
        assert sdata["battery_percent"] == 91
        assert sdata["is_device_owner"] is True

        apps_resp = client.get(f"/api/tablet/{tab.id}/apps")
        assert apps_resp.status_code == 200
        assert apps_resp.json()["apps"] == [{"package": "com.spotify.music", "label": "Spotify"}]

        # Kiosk proxy blocks unlisted package
        denied = client.post(
            "/api/kiosk/tablet-action",
            json={"device_id": tab.id, "action": "launch_app", "package": "com.evil.unlisted"},
        )
        assert denied.status_code == 403


def test_tablet_auto_enrollment_qr_and_registration(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DASHBOARDS_DISABLE_SCHEDULER", "1")
    main_store.path = tmp_path / "config.json"
    cfg = ensure_default_devices(build_default_config())
    main_store.save(cfg)

    client = TestClient(app)

    # 1. Generate short-lived enrollment QR
    qr_resp = client.post("/api/tablet/enrollment-qr?server_url=https://apps.home.lan/dashboards")
    assert qr_resp.status_code == 200
    qr_data = qr_resp.json()
    assert qr_data["payload"]["clere_enroll"] == 1
    assert "viewBox=" in qr_data["qr_svg"]
    enroll_token = qr_data["payload"]["enroll_token"]

    # 2. Invalid token is rejected
    bad = client.post("/api/tablet/enroll", json={"enroll_token": "bogus", "device_model": "Fake Tab"})
    assert bad.status_code == 401

    # 3. Valid token auto-creates a new tablet DeviceProfile with deduplicated name & real dimensions
    ok = client.post(
        "/api/tablet/enroll",
        json={
            "enroll_token": enroll_token,
            "device_model": "LENOVO Lenovo Tab M11",
            "screen_width": 1920,
            "screen_height": 1200,
            "orientation": "landscape_cw",
            "is_device_owner": True,
        },
    )
    assert ok.status_code == 200
    res = ok.json()
    assert res["device_id"] == "lenovo-tab-m11"
    assert res["device_name"] == "Lenovo Tab M11"
    assert res["token"]
    assert res["kiosk_path"] == "/kiosk/?device=lenovo-tab-m11"

    # 4. Newly enrolled device is persisted in config and can connect immediately via WS
    reloaded = main_store.load()
    created = next((d for d in reloaded.devices if d.id == "lenovo-tab-m11"), None)
    assert created is not None
    assert created.width == 1920
    assert created.height == 1200
    assert created.android_kiosk.enabled is True

    with client.websocket_connect(
        f"/api/tablet/ws?device={created.id}",
        headers={"Authorization": f"Bearer {res['token']}"},
    ) as ws:
        welcome = ws.receive_json()
        assert welcome["type"] == "welcome"
        assert welcome["device_id"] == "lenovo-tab-m11"


def test_remote_wipe_requires_explicit_confirmation(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DASHBOARDS_DISABLE_SCHEDULER", "1")
    main_store.path = tmp_path / "config.json"
    cfg = ensure_default_devices(build_default_config())
    tab = next(d for d in cfg.devices if d.kind == "tablet")
    tab.android_kiosk.enabled = True
    main_store.save(cfg)

    client = TestClient(app)
    r1 = client.post(f"/api/tablet/{tab.id}/action", json={"action": "system.wipe", "params": {}})
    assert r1.status_code == 400
    r2 = client.post(f"/api/tablet/{tab.id}/action", json={"action": "system.wipe", "params": {"confirm": "nope"}})
    assert r2.status_code == 400


def test_tablet_per_device_quiet_hours_and_global_fallback():
    from datetime import datetime
    from app.scheduler import is_tablet_in_quiet_hours

    cfg = ensure_default_devices(build_default_config())
    tab = next(d for d in cfg.devices if d.kind == "tablet")

    # 1. Default (quiet_use_custom_hours=False) follows global quiet_hours
    cfg.schedule.quiet_hours.enabled = True
    cfg.schedule.quiet_hours.start_hour = 23
    cfg.schedule.quiet_hours.end_hour = 6
    tab.android_kiosk.quiet_use_custom_hours = False
    assert is_tablet_in_quiet_hours(cfg, tab, datetime(2026, 1, 1, 23, 30)) is True
    assert is_tablet_in_quiet_hours(cfg, tab, datetime(2026, 1, 1, 14, 0)) is False

    cfg.schedule.quiet_hours.enabled = False
    assert is_tablet_in_quiet_hours(cfg, tab, datetime(2026, 1, 1, 23, 30)) is False

    # 2. Custom per-tablet hours override global schedule (even when global is off)
    tab.android_kiosk.quiet_use_custom_hours = True
    tab.android_kiosk.quiet_start_hour = 21
    tab.android_kiosk.quiet_end_hour = 7
    assert is_tablet_in_quiet_hours(cfg, tab, datetime(2026, 1, 1, 21, 15)) is True
    assert is_tablet_in_quiet_hours(cfg, tab, datetime(2026, 1, 1, 6, 45)) is True
    assert is_tablet_in_quiet_hours(cfg, tab, datetime(2026, 1, 1, 12, 0)) is False

    # 3. Same-day custom window
    tab.android_kiosk.quiet_start_hour = 13
    tab.android_kiosk.quiet_end_hour = 15
    assert is_tablet_in_quiet_hours(cfg, tab, datetime(2026, 1, 1, 14, 0)) is True
    assert is_tablet_in_quiet_hours(cfg, tab, datetime(2026, 1, 1, 16, 0)) is False


def test_auto_brightness_policy_and_telemetry():
    from app.tablet_hub import build_tablet_policy, normalize_command, normalize_telemetry

    cfg = ensure_default_devices(build_default_config())
    tab = next(d for d in cfg.devices if d.kind == "tablet")
    tab.android_kiosk.auto_brightness = True
    pol = build_tablet_policy(tab, cfg)
    assert pol["auto_brightness"] is True

    cmd, params = normalize_command("auto_brightness", {"enabled": True})
    assert cmd == "display.auto_brightness"
    assert params == {"enabled": True}

    tel = normalize_telemetry({"screen_brightness": 140, "auto_brightness": True}, connected=True)
    assert tel["auto_brightness"] is True
    assert tel["screen_brightness"] == 140


def test_tablet_origin_guard_and_studio_auth_status(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DASHBOARDS_DISABLE_SCHEDULER", "1")
    monkeypatch.delenv("STUDIO_PASSWORD", raising=False)
    main_store.path = tmp_path / "config.json"
    cfg = ensure_default_devices(build_default_config())
    tab = next(d for d in cfg.devices if d.kind == "tablet")
    tab.android_kiosk.enabled = True
    tab.android_kiosk.agent_token = generate_agent_token()
    main_store.save(cfg)

    client = TestClient(app)

    # Cross-origin POST to mutating tablet endpoint is blocked
    r_evil = client.post(
        f"/api/tablet/{tab.id}/rotate-token",
        headers={"Origin": "https://evil.example"},
    )
    assert r_evil.status_code == 403

    # Sec-Fetch-Site: cross-site is also blocked
    r_sfs = client.post(
        f"/api/tablet/{tab.id}/rotate-token",
        headers={"Sec-Fetch-Site": "cross-site"},
    )
    assert r_sfs.status_code == 403

    # Same-origin via X-Forwarded-Host (HA Ingress / Caddy) succeeds
    r_ok = client.post(
        f"/api/tablet/{tab.id}/rotate-token",
        headers={
            "Origin": "https://apps.home.lan",
            "X-Forwarded-Host": "apps.home.lan",
        },
    )
    assert r_ok.status_code == 200
    assert r_ok.json()["agent_token"]

    # Status reports studio_auth_enabled=False when STUDIO_PASSWORD is unset
    st_open = client.get(f"/api/tablet/{tab.id}/status")
    assert st_open.status_code == 200
    assert st_open.json()["studio_auth_enabled"] is False
    assert "adb shell appops set" in st_open.json()["adb_project_media_cmd"]

    # When STUDIO_PASSWORD is set, status requires Basic Auth and reports studio_auth_enabled=True
    monkeypatch.setenv("STUDIO_PASSWORD", "supersecret")
    assert client.get(f"/api/tablet/{tab.id}/status").status_code == 401
    b64 = base64.b64encode(b"admin:supersecret").decode("ascii")
    st_auth = client.get(
        f"/api/tablet/{tab.id}/status",
        headers={"Authorization": f"Basic {b64}"},
    )
    assert st_auth.status_code == 200
    assert st_auth.json()["studio_auth_enabled"] is True


def test_opt_in_tls_cert_pinning_in_qr_payloads(monkeypatch):
    from app.tablet_hub import build_enrollment_qr_payload

    cfg = ensure_default_devices(build_default_config())
    tab = next(d for d in cfg.devices if d.kind == "tablet")
    tab.android_kiosk.enabled = True
    tab.android_kiosk.agent_token = generate_agent_token()

    monkeypatch.delenv("CLERE_TLS_CERT_SHA256", raising=False)
    assert "cert_sha256" not in build_pairing_qr_payload("https://apps.home.lan", tab)
    assert "cert_sha256" not in build_enrollment_qr_payload("https://apps.home.lan", "tok123")

    pin = "AB:CD:" + "01" * 30
    expected = "abcd" + "01" * 30
    monkeypatch.setenv("CLERE_TLS_CERT_SHA256", pin)

    pair = build_pairing_qr_payload("https://apps.home.lan", tab)
    enroll = build_enrollment_qr_payload("https://apps.home.lan", "tok123")
    zt = build_zero_touch_qr_payload("https://apps.home.lan", tab, apk_info={})
    assert pair["cert_sha256"] == expected
    assert enroll["cert_sha256"] == expected
    assert zt["android.app.extra.PROVISIONING_ADMIN_EXTRAS_BUNDLE"]["cert_sha256"] == expected


def test_remote_control_ws_relay_and_guaranteed_stop(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DASHBOARDS_DISABLE_SCHEDULER", "1")
    monkeypatch.delenv("STUDIO_PASSWORD", raising=False)
    main_store.path = tmp_path / "config.json"

    cfg = ensure_default_devices(build_default_config())
    tab = next(d for d in cfg.devices if d.kind == "tablet")
    tab.android_kiosk.enabled = True
    tab.android_kiosk.agent_token = generate_agent_token()
    main_store.save(cfg)

    # Telemetry reports accessibility_enabled + remote_control capability
    tel = normalize_telemetry({"accessibility_enabled": True, "stream_active": True}, connected=True)
    assert tel["accessibility_enabled"] is True
    assert tel["stream_active"] is True
    assert "remote_control" in tel["capabilities"]

    with TestClient(app) as client:
        # Cross-origin remote-ws is rejected
        with pytest.raises(Exception):
            with client.websocket_connect(
                f"/api/tablet/{tab.id}/remote-ws",
                headers={"Origin": "https://evil.example"},
            ):
                pass

        # Full end-to-end relay test: tablet WS <-> remote viewer WS
        received_rpcs = []
        with client.websocket_connect(
            f"/api/tablet/ws?device={tab.id}",
            headers={"Authorization": f"Bearer {tab.android_kiosk.agent_token}"},
        ) as tab_ws:
            assert tab_ws.receive_json()["type"] == "welcome"
            tab_ws.send_json({
                "type": "hello",
                "protocol_version": 1,
                "capabilities": ["screen_stream", "remote_control"],
                "telemetry": {"accessibility_enabled": True},
            })

            import threading

            def tablet_rpc_responder():
                # Respond to stream.start, tap, key, and stream.stop
                for _ in range(4):
                    msg = tab_ws.receive_json()
                    if msg.get("type") == "rpc":
                        received_rpcs.append((msg["cmd"], msg.get("params")))
                        tab_ws.send_json({"type": "rpc_result", "id": msg["id"], "ok": True, "result": {"ok": True}})
                        if msg["cmd"] == "stream.start":
                            tab_ws.send_bytes(b"\xff\xd8\xff\xe0FAKEJPEG")
                        if msg["cmd"] == "stream.stop":
                            break

            t = threading.Thread(target=tablet_rpc_responder, daemon=True)
            t.start()

            with client.websocket_connect(f"/api/tablet/{tab.id}/remote-ws") as viewer_ws:
                ready = viewer_ws.receive_json()
                assert ready["type"] == "remote_ready"
                assert ready["accessibility_enabled"] is True

                started = viewer_ws.receive_json()
                assert started["type"] == "stream_started"

                frame = viewer_ws.receive_bytes()
                assert frame == b"\xff\xd8\xff\xe0FAKEJPEG"

                viewer_ws.send_json({"type": "tap", "x_norm": 0.5, "y_norm": 0.25})
                viewer_ws.send_json({"type": "key", "key": "home"})
                key_ack = viewer_ws.receive_json()
                assert key_ack["type"] == "input_ok"
                assert key_ack["cmd"] == "input.key"
                viewer_ws.send_json({"type": "ping", "ts": 123})
                pong = viewer_ws.receive_json()
                assert pong["type"] == "pong"

            t.join(timeout=5.0)

    cmds = [c for c, _ in received_rpcs]
    assert cmds[0] == "stream.start"
    assert "input.tap" in cmds
    assert "input.key" in cmds
    assert cmds[-1] == "stream.stop"


def test_mdm_v2_guardrails_audio_logs_and_page_route(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DASHBOARDS_DISABLE_SCHEDULER", "1")
    monkeypatch.delenv("STUDIO_PASSWORD", raising=False)
    main_store.path = tmp_path / "config.json"

    cfg = ensure_default_devices(build_default_config())
    tab = next(d for d in cfg.devices if d.kind == "tablet")
    tab.android_kiosk.enabled = True
    tab.android_kiosk.disallow_volume_keys = True
    tab.android_kiosk.disallow_usb_file_transfer = True
    tab.android_kiosk.orientation_lock = "landscape"
    tab.android_kiosk.reboot_schedule = "weekly"
    tab.android_kiosk.reboot_hour = 3
    tab.android_kiosk.reboot_weekday = 6
    main_store.save(cfg)

    pol = build_tablet_policy(tab, cfg)
    assert pol["disallow_volume_keys"] is True
    assert pol["disallow_usb_file_transfer"] is True
    assert pol["disallow_factory_reset"] is False
    assert pol["orientation_lock"] == "landscape"

    assert normalize_command("set_volume", {"percent": 40}) == ("audio.volume", {"percent": 40})
    assert normalize_command("mute", {"muted": True}) == ("audio.mute", {"muted": True})
    assert normalize_command("logs", {"lines": 100}) == ("device.logs", {"lines": 100})

    tel = normalize_telemetry({"media_volume_pct": 65, "media_muted": False}, connected=True)
    assert tel["media_volume_pct"] == 65
    assert tel["media_muted"] is False

    # /devices/ serves unified SPA index.html (with <base href="../">); /devices & /mdm* redirect to /devices/; respects STUDIO_PASSWORD
    monkeypatch.setenv("DASHBOARD_FRONTEND_DIR", str(Path(__file__).resolve().parents[2] / "frontend"))
    client = TestClient(app)
    r_redir = client.get("/devices", follow_redirects=False)
    assert r_redir.status_code == 307
    assert r_redir.headers["location"].endswith("/devices/")

    r_mdm_redir = client.get("/mdm?section=policies", follow_redirects=False)
    assert r_mdm_redir.status_code == 307
    assert r_mdm_redir.headers["location"].endswith("/devices/?section=policies")

    r_mdm_slash_redir = client.get("/mdm/", follow_redirects=False)
    assert r_mdm_slash_redir.status_code == 307
    assert r_mdm_slash_redir.headers["location"].endswith("/devices/")

    r_dev = client.get("/devices/")
    assert r_dev.status_code == 200
    assert '<base href="../">' in r_dev.text
    assert 'id="view-devices"' in r_dev.text
    assert "Device Management" in r_dev.text

    monkeypatch.setenv("STUDIO_PASSWORD", "topsecret")
    assert client.get("/devices/").status_code == 401
    monkeypatch.delenv("STUDIO_PASSWORD", raising=False)

    # /api/tablet/{id}/logs calls device.logs RPC
    async def fake_run(dev_id, cmd, params=None, **kw):
        assert dev_id == tab.id and cmd == "device.logs"
        return {"command": cmd, "result": {"lines": ["line 1", "line 2"]}}

    monkeypatch.setattr(tablet_hub, "run_action", fake_run)
    r_logs = client.get(f"/api/tablet/{tab.id}/logs?lines=50")
    assert r_logs.status_code == 200
    assert r_logs.json()["lines"] == ["line 1", "line 2"]


def test_scheduler_tablet_scheduled_reboots(tmp_path: Path, monkeypatch):
    async def _run():
        cs = ConfigStore(tmp_path / "config.json")
        cfg = ensure_default_devices(build_default_config())
        tab = next(d for d in cfg.devices if d.kind == "tablet")
        tab.android_kiosk.enabled = True
        tab.android_kiosk.reboot_schedule = "weekly"
        tab.android_kiosk.reboot_hour = 4
        tab.android_kiosk.reboot_weekday = 6  # Sunday
        cs.save(cfg)

        calls = []
        monkeypatch.setattr(tablet_hub, "is_connected", lambda dev_id: dev_id == tab.id)
        monkeypatch.setattr(tablet_hub, "get_status", lambda dev_id: {"is_device_owner": True})

        async def fake_run(dev_id, cmd, params=None, **kw):
            calls.append((dev_id, cmd))
            return {"command": cmd, "result": {}}

        monkeypatch.setattr(tablet_hub, "run_action", fake_run)
        sched = RenderScheduler(cs)
        tz = ZoneInfo("America/New_York")

        # Monday 4am -> wrong weekday (weekly=Sunday)
        await sched.sync_tablet_scheduled_reboots(cfg, datetime(2026, 12, 28, 4, 10, tzinfo=tz))
        assert calls == []

        # Sunday 4am -> triggers once
        await sched.sync_tablet_scheduled_reboots(cfg, datetime(2026, 12, 27, 4, 5, tzinfo=tz))
        assert calls == [(tab.id, "system.reboot")]

        # Same Sunday 4:30am -> deduplicated
        await sched.sync_tablet_scheduled_reboots(cfg, datetime(2026, 12, 27, 4, 30, tzinfo=tz))
        assert calls == [(tab.id, "system.reboot")]

    asyncio.run(_run())


def test_mdm_hybrid_policies_pages_app_library_and_fleet(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DASHBOARDS_DISABLE_SCHEDULER", "1")
    monkeypatch.setenv("DASHBOARDS_MEDIA_DIR", str(tmp_path / "media"))
    monkeypatch.delenv("STUDIO_PASSWORD", raising=False)
    main_store.path = tmp_path / "config.json"

    cfg = ensure_default_devices(build_default_config())
    tab = next(d for d in cfg.devices if d.kind == "tablet")
    tab.android_kiosk.enabled = True
    # Ensure 2 tablet pages exist
    cfg.tablet_pages = [
        PageConfig(id="tp-home", name="Home", widgets=[]),
        PageConfig(id="tp-kitchen", name="Kitchen", widgets=[]),
    ]
    main_store.save(cfg)

    client = TestClient(app)

    # 1. Create two focused policies: Quiet Hours + Guardrails/Pages
    p1 = client.post(
        "/api/tablet/policies",
        json={
            "id": "bedtime",
            "name": "Bedtime Quiet",
            "managed_sections": ["quiet_hours"],
            "quiet_mode": "blackout",
            "quiet_brightness": 10,
        },
    )
    assert p1.status_code == 200
    p2 = client.post(
        "/api/tablet/policies",
        json={
            "id": "wall-guard",
            "name": "Wall Guardrails",
            "managed_sections": ["guardrails", "pages"],
            "disallow_volume_keys": True,
            "orientation_lock": "landscape",
            "page_ids": ["tp-kitchen"],
        },
    )
    assert p2.status_code == 200

    # Assign both policies to the tablet
    assert client.post("/api/tablet/policies/bedtime/assign", json={"device_ids": [tab.id]}).status_code == 200
    assert client.post("/api/tablet/policies/wall-guard/assign", json={"device_ids": [tab.id]}).status_code == 200

    # Effective status reflects merged sections & sources
    st = client.get(f"/api/tablet/{tab.id}/status").json()
    assert st["section_sources"]["quiet_hours"] == "Bedtime Quiet"
    assert st["section_sources"]["guardrails"] == "Wall Guardrails"
    assert st["effective_policy"]["quiet_mode"] == "blackout"
    assert st["effective_policy"]["orientation_lock"] == "landscape"
    assert st["effective_page_ids"] == ["tp-kitchen"]
    assert st["page_sources"]["tp-kitchen"] == "Wall Guardrails"

    # /api/kiosk/pages honors policy-assigned pages
    kp = client.get(f"/api/kiosk/pages?device={tab.id}").json()
    assert [p["id"] for p in kp["pages"]] == ["tp-kitchen"]

    # Direct page assignment merges with policy pages
    dp = client.put(f"/api/tablet/{tab.id}/pages", json={"page_ids": ["tp-home"], "reload": False})
    assert dp.status_code == 200
    assert dp.json()["effective_page_ids"] == ["tp-home", "tp-kitchen"]

    ov = client.get("/api/tablet/pages-overview").json()
    assert len(ov["pages"]) == 2
    assert ov["tablets"][0]["effective_page_ids"] == ["tp-home", "tp-kitchen"]

    # 2. App Library v1: upload, list, download, deploy, delete
    fake_apk = b"PK\x03\x04" + b"\x00" * 2048
    up = client.post(
        "/api/tablet/library/apps",
        files={"file": ("spotify.apk", fake_apk, "application/vnd.android.package-archive")},
        data={"name": "Spotify", "package_name": "com.spotify.music", "version_name": "8.9"},
    )
    assert up.status_code == 200
    app_id = up.json()["app"]["id"]
    assert app_id == "spotify"

    lib = client.get("/api/tablet/library/apps").json()
    assert any(a["id"] == "spotify" for a in lib["apps"])

    dl = client.get(f"/api/tablet/library/apps/{app_id}/apk")
    assert dl.status_code == 200 and dl.content == fake_apk

    # Deploy to offline tablet reports clean per-device offline error
    dep = client.post(f"/api/tablet/library/apps/{app_id}/deploy", json={"device_ids": [tab.id]})
    assert dep.status_code == 200
    assert dep.json()["results"][tab.id]["ok"] is False

    # Fleet bulk action & fleet app discovery & atomic page assign endpoints work cleanly
    fl = client.post("/api/tablet/fleet/action", json={"action": "screen.on", "device_ids": [tab.id]})
    assert fl.status_code == 200
    assert tab.id in fl.json()["results"]

    fa = client.get("/api/tablet/fleet/apps")
    assert fa.status_code == 200
    assert any(a["package"] == "com.spotify.music" for a in fa.json()["apps"])

    pa = client.put(
        "/api/tablet/pages/tp-home/assign",
        json={"device_ids": [tab.id], "policy_ids": ["bedtime"], "reload": False},
    )
    assert pa.status_code == 200
    assert pa.json()["policy_ids"] == ["bedtime"]

    # Unified Pages overview also includes E-Ink pages and supports E-Ink assignment
    ov2 = client.get("/api/tablet/pages-overview").json()
    assert len(ov2["eink_pages"]) >= 1
    assert len(ov2["eink_devices"]) >= 1
    eink_pg_id = ov2["eink_pages"][0]["id"]
    eink_dev_id = ov2["eink_devices"][0]["id"]
    pa_eink = client.put(
        f"/api/tablet/pages/{eink_pg_id}/assign",
        json={"device_ids": [eink_dev_id], "policy_ids": [], "reload": False},
    )
    assert pa_eink.status_code == 200
    assert pa_eink.json()["kind"] == "eink"
    assert pa_eink.json()["device_ids"] == [eink_dev_id]

    # Location & Schedule policy can be assigned to both Tablets and E-Ink displays
    loc_pol = client.post(
        "/api/tablet/policies",
        json={
            "id": "cabin-loc",
            "name": "Cabin Location",
            "managed_sections": ["location", "quiet_hours"],
            "location_name": "Denver",
            "latitude": 39.7392,
            "longitude": -104.9903,
            "units": "imperial",
            "timezone": "America/Denver",
            "schedule_interval_minutes": 30,
            "quiet_start_hour": 22,
            "quiet_end_hour": 7,
        },
    )
    assert loc_pol.status_code == 200
    asgn_both = client.post(
        "/api/tablet/policies/cabin-loc/assign",
        json={"device_ids": [tab.id, eink_dev_id]},
    )
    assert asgn_both.status_code == 200
    cfg_after = main_store.load()
    assert cfg_after.location.location_name == "Denver"
    assert cfg_after.schedule.timezone == "America/Denver"
    assert cfg_after.schedule.interval_minutes == 30
    assert client.delete("/api/tablet/policies/cabin-loc").status_code == 200

    # Delete library app and policy cleanly
    assert client.delete(f"/api/tablet/library/apps/{app_id}").status_code == 200
    assert client.delete("/api/tablet/policies/bedtime").status_code == 200
    assert client.delete("/api/tablet/policies/wall-guard").status_code == 200


def test_sparse_tri_state_policies_priority_reorder_and_migration(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("DASHBOARDS_DISABLE_SCHEDULER", "1")
    monkeypatch.setenv("DASHBOARDS_MEDIA_DIR", str(tmp_path / "media"))
    monkeypatch.delenv("STUDIO_PASSWORD", raising=False)
    main_store.path = tmp_path / "config.json"

    cfg = ensure_default_devices(build_default_config())
    tab = next(d for d in cfg.devices if d.kind == "tablet")
    tab.android_kiosk.enabled = True
    cfg.tablet_pages = [
        PageConfig(id="tp-a", name="Page A", widgets=[]),
        PageConfig(id="tp-b", name="Page B", widgets=[]),
    ]
    main_store.save(cfg)

    # 1. Legacy auto-migration: unmanaged fields become None, managed section keeps values
    from app.schemas import MdmPolicy
    legacy_pol = MdmPolicy.model_validate({
        "id": "legacy-motion",
        "name": "Legacy Motion",
        "managed_sections": ["motion_wake"],
        "motion_wake_enabled": True,
        "motion_sensitivity": "high",
        "lock_task_enabled": True,
        "disallow_volume_keys": True,
        "quiet_mode": "blackout",
    })
    assert legacy_pol.sparse_migrated is True
    assert legacy_pol.motion_wake_enabled is True
    assert legacy_pol.motion_sensitivity == "high"
    assert legacy_pol.lock_task_enabled is None
    assert legacy_pol.disallow_volume_keys is None
    assert legacy_pol.quiet_mode is None
    assert legacy_pol.managed_sections == ["motion_wake"]

    client = TestClient(app)

    # 2. Sparse independent settings within the same category + conflict on one field + additive unions
    r1 = client.post("/api/tablet/policies", json={
        "id": "strict-lock",
        "name": "Strict Lock",
        "target": "tablet",
        "lock_task_enabled": True,
        "disallow_volume_keys": True,
        "allowed_packages": ["com.app.one"],
        "page_ids": ["tp-a"],
    })
    assert r1.status_code == 200
    assert r1.json()["policy"]["priority"] == 1

    r2 = client.post("/api/tablet/policies", json={
        "id": "relaxed-vol",
        "name": "Relaxed Volume",
        "target": "tablet",
        "disallow_volume_keys": False,
        "disallow_usb_file_transfer": True,
        "allowed_packages": ["com.app.two"],
        "page_ids": ["tp-b"],
    })
    assert r2.status_code == 200
    assert r2.json()["policy"]["priority"] == 2

    assert client.post("/api/tablet/policies/strict-lock/assign", json={"device_ids": [tab.id]}).status_code == 200
    assert client.post("/api/tablet/policies/relaxed-vol/assign", json={"device_ids": [tab.id]}).status_code == 200

    # Priority #1 (strict-lock) wins disallow_volume_keys=True, while relaxed-vol contributes disallow_usb_file_transfer=True
    eff1 = client.get(f"/api/tablet/{tab.id}/effective-policy").json()
    fs1 = eff1["field_sources"]
    assert fs1["lock_task_enabled"]["value"] is True
    assert fs1["lock_task_enabled"]["policy_id"] == "strict-lock"
    assert fs1["disallow_volume_keys"]["value"] is True
    assert fs1["disallow_volume_keys"]["policy_id"] == "strict-lock"
    assert len(fs1["disallow_volume_keys"]["overridden"]) == 1
    assert fs1["disallow_volume_keys"]["overridden"][0]["policy_id"] == "relaxed-vol"
    assert fs1["disallow_volume_keys"]["overridden"][0]["value"] is False
    assert fs1["disallow_usb_file_transfer"]["value"] is True
    assert fs1["disallow_usb_file_transfer"]["policy_id"] == "relaxed-vol"
    # Additive unions
    assert [p["package"] for p in eff1["allowed_packages"]] == ["com.app.one", "com.app.two"]
    assert [p["id"] for p in eff1["pages"]] == ["tp-a", "tp-b"]
    assert len(eff1["conflicts"]) == 1

    # 3. Reorder via POST /api/tablet/policies/reorder -> relaxed-vol becomes #1 and wins disallow_volume_keys=False
    reord = client.post("/api/tablet/policies/reorder", json={"policy_ids": ["relaxed-vol", "strict-lock"]})
    assert reord.status_code == 200
    pols = reord.json()["policies"]
    assert [(p["id"], p["priority"]) for p in pols] == [("relaxed-vol", 1), ("strict-lock", 2)]

    eff2 = client.get(f"/api/tablet/{tab.id}/effective-policy").json()
    fs2 = eff2["field_sources"]
    assert fs2["disallow_volume_keys"]["value"] is False
    assert fs2["disallow_volume_keys"]["policy_id"] == "relaxed-vol"
    assert fs2["disallow_volume_keys"]["overridden"][0]["policy_id"] == "strict-lock"
    assert fs2["lock_task_enabled"]["value"] is True
    assert fs2["lock_task_enabled"]["policy_id"] == "strict-lock"
    assert [p["package"] for p in eff2["allowed_packages"]] == ["com.app.two", "com.app.one"]

    # 4. Fleet Policy Defaults API (GET + PUT) feeds fallback values when no policy sets a field
    d_get = client.get("/api/tablet/policy-defaults")
    assert d_get.status_code == 200
    assert "global" in d_get.json() and "tablet" in d_get.json() and "eink" in d_get.json()

    d_put = client.put("/api/tablet/policy-defaults", json={
        "global": {"location_name": "Austin", "timezone": "America/Chicago"},
        "tablet": {"day_brightness": 210, "tablet_theme": "mcm_dark"},
        "eink": {"eink_frontlight": 8},
    })
    assert d_put.status_code == 200
    eff3 = client.get(f"/api/tablet/{tab.id}/effective-policy").json()
    assert eff3["field_sources"]["location_name"]["value"] == "Austin"
    assert eff3["field_sources"]["location_name"]["source_type"] == "default"
    assert eff3["field_sources"]["day_brightness"]["value"] == 210
    assert eff3["field_sources"]["tablet_theme"]["value"] == "mcm_dark"
    # Policy override still wins over fleet default
    assert eff3["field_sources"]["disallow_volume_keys"]["policy_id"] == "relaxed-vol"


