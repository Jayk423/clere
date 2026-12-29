from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from .config_store import ConfigStore
from .schemas import AndroidKioskConfig, DashboardConfig, DeviceProfile, MdmLibraryApp, MdmPolicy
from .tablet_hub import (
    ADB_ACCESSIBILITY_CMD,
    ADB_PROJECT_MEDIA_CMD,
    ANDROID_ADMIN_RECEIVER,
    build_enrollment_qr_payload,
    build_pairing_qr_payload,
    build_tablet_policy,
    build_zero_touch_qr_payload,
    enrollment_tokens,
    generate_agent_token,
    get_apk_info,
    get_apk_storage_dir,
    get_server_cert_sha256,
    render_qr_svg,
    resolve_apk_path,
    resolve_effective_android_kiosk,
    resolve_effective_page_ids,
    slugify_device_id,
    tablet_hub,
    verify_agent_token,
)

logger = logging.getLogger("clere.mdm_router")


class TabletActionRequest(BaseModel):
    action: str
    params: Dict[str, Any] = Field(default_factory=dict)


class FleetActionRequest(BaseModel):
    action: str
    device_ids: List[str] = Field(default_factory=list)
    params: Dict[str, Any] = Field(default_factory=dict)


class PolicyAssignRequest(BaseModel):
    device_ids: List[str] = Field(default_factory=list)


class DevicePagesRequest(BaseModel):
    page_ids: List[str] = Field(default_factory=list)
    reload: bool = True


class PageAssignRequest(BaseModel):
    device_ids: List[str] = Field(default_factory=list)
    policy_ids: List[str] = Field(default_factory=list)
    reload: bool = True


class LibraryDeployRequest(BaseModel):
    device_ids: List[str] = Field(default_factory=list)


class TabletEnrollRequest(BaseModel):
    enroll_token: str
    device_name: str = ""
    device_model: str = ""
    screen_width: int = Field(default=1920, ge=320, le=4096)
    screen_height: int = Field(default=1200, ge=320, le=4096)
    orientation: str = "landscape_cw"
    is_device_owner: bool = False


def _find_tablet_device(config: DashboardConfig, device_id: str) -> DeviceProfile:
    dev = next((d for d in config.devices if d.id == device_id and d.kind == "tablet"), None)
    if dev is None:
        raise HTTPException(status_code=404, detail=f"Tablet device '{device_id}' not found.")
    return dev


def create_mdm_router(
    *,
    store: ConfigStore,
    check_studio_auth: Callable[[Any], bool],
    is_same_origin: Callable[[Any], bool],
) -> APIRouter:
    router = APIRouter()

    @router.post("/api/tablet/enrollment-qr")
    async def create_tablet_enrollment_qr(
        request: Request,
        server_url: str = Query(default=""),
        ttl_seconds: int = Query(default=900, ge=60, le=3600),
    ):
        base_url = server_url.strip().rstrip("/") or str(request.base_url).rstrip("/")
        tok_info = enrollment_tokens.create(ttl_seconds=ttl_seconds, max_uses=5)
        payload = build_enrollment_qr_payload(base_url, tok_info["token"])
        qr_svg = render_qr_svg(json.dumps(payload, separators=(",", ":")), scale=4)
        return {
            "server_url": base_url,
            "expires_in_seconds": tok_info["expires_in_seconds"],
            "expires_at": tok_info["expires_at"],
            "payload": payload,
            "qr_svg": qr_svg,
        }

    @router.post("/api/tablet/enroll")
    async def enroll_android_tablet(body: TabletEnrollRequest, request: Request):
        if not enrollment_tokens.consume(body.enroll_token):
            raise HTTPException(status_code=401, detail="Invalid or expired enrollment token.")

        config = store.load()
        raw_label = (body.device_name or body.device_model or "Android Tablet").strip()
        parts = raw_label.split()
        if len(parts) >= 2 and parts[0].lower() == parts[1].lower():
            raw_label = " ".join(parts[1:])

        existing_ids = {d.id for d in config.devices}
        dev_id = slugify_device_id(raw_label, existing_ids)
        w = max(320, min(4096, int(body.screen_width)))
        h = max(320, min(4096, int(body.screen_height)))
        orient = body.orientation if body.orientation in ("portrait", "landscape_cw", "landscape_ccw") else (
            "portrait" if h > w else "landscape_cw"
        )
        tok = generate_agent_token()

        new_dev = DeviceProfile(
            id=dev_id,
            name=raw_label[:48] or "Android Tablet",
            kind="tablet",
            hardware_id="generic_tablet",
            width=max(w, h) if orient != "portrait" else min(w, h),
            height=min(w, h) if orient != "portrait" else max(w, h),
            orientation=orient,
            theme=config.tablet_display.theme,
            page_transition="instant",
            enabled=True,
            android_kiosk=AndroidKioskConfig(enabled=True, agent_token=tok),
        )
        config.devices.append(new_dev)
        store.save(config)

        kiosk_path = f"/kiosk/?device={new_dev.id}"
        return {
            "device_id": new_dev.id,
            "device_name": new_dev.name,
            "token": tok,
            "kiosk_path": kiosk_path,
        }

    @router.websocket("/api/tablet/ws")
    async def tablet_agent_ws(
        websocket: WebSocket,
        device: str = Query(...),
        token: str = Query(default=""),
    ):
        auth_hdr = websocket.headers.get("authorization", "")
        provided_token = token.strip()
        if not provided_token and auth_hdr.lower().startswith("bearer "):
            provided_token = auth_hdr.split(" ", 1)[1].strip()

        config = store.load()
        dev = next((d for d in config.devices if d.id == device and d.kind == "tablet"), None)
        if (
            dev is None
            or not dev.android_kiosk.enabled
            or not verify_agent_token(dev.android_kiosk.agent_token, provided_token)
        ):
            await websocket.close(code=4401, reason="Unauthorized tablet agent")
            return

        await websocket.accept()
        session = await tablet_hub.register(dev.id, websocket)
        try:
            await websocket.send_json({
                "type": "welcome",
                "protocol_version": 1,
                "device_id": dev.id,
                "policy": build_tablet_policy(dev, config),
            })
            while True:
                raw_ev = await websocket.receive()
                if raw_ev.get("type") == "websocket.disconnect":
                    break
                raw_bytes = raw_ev.get("bytes")
                if raw_bytes is not None:
                    await tablet_hub.handle_stream_frame(dev.id, raw_bytes)
                    continue
                raw_text = raw_ev.get("text")
                if raw_text:
                    try:
                        msg = json.loads(raw_text)
                    except Exception:
                        continue
                    if isinstance(msg, dict):
                        await tablet_hub.handle_message(session, msg)
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            logger.warning("Tablet WS error for %s: %s", dev.id, exc)
        finally:
            await tablet_hub.unregister(dev.id, session)

    @router.websocket("/api/tablet/{device_id}/remote-ws")
    async def tablet_remote_control_ws(
        websocket: WebSocket,
        device_id: str,
        fps: int = Query(default=12, ge=2, le=24),
        max_width: int = Query(default=960, ge=360, le=1600),
        quality: int = Query(default=70, ge=30, le=95),
        mode: str = Query(default="auto"),
    ):
        """Studio-to-Tablet live screen stream & interactive remote control WebSocket relay."""
        if not check_studio_auth(websocket.headers):
            await websocket.close(code=4401, reason="Authentication required")
            return
        if not is_same_origin(websocket.headers):
            await websocket.close(code=4403, reason="Cross-origin WebSocket blocked")
            return

        config = store.load()
        dev = next((d for d in config.devices if d.id == device_id and d.kind == "tablet"), None)
        if dev is None:
            await websocket.close(code=4404, reason="Tablet device not found")
            return
        if not tablet_hub.is_connected(dev.id):
            await websocket.close(code=4409, reason="Tablet is not connected")
            return

        clean_mode = mode.strip().lower()
        if clean_mode not in ("auto", "kiosk_window", "media_projection"):
            clean_mode = "auto"

        await websocket.accept()
        await tablet_hub.attach_remote_viewer(dev.id, websocket)
        stream_started = False
        try:
            st = tablet_hub.get_status(dev.id)
            await websocket.send_json({
                "type": "remote_ready",
                "device_id": dev.id,
                "accessibility_enabled": bool(st.get("accessibility_enabled", False)),
                "lock_task_active": bool(st.get("lock_task_active", False)),
                "adb_accessibility_cmd": ADB_ACCESSIBILITY_CMD,
                "adb_project_media_cmd": ADB_PROJECT_MEDIA_CMD,
            })
            try:
                start_res = await tablet_hub.run_action(
                    dev.id,
                    "stream.start",
                    {"fps": fps, "max_width": max_width, "quality": quality, "mode": clean_mode},
                    timeout=15.0,
                )
                stream_started = True
                await websocket.send_json({"type": "stream_started", "result": start_res.get("result") or {}})
            except Exception as exc:
                await websocket.send_json({"type": "stream_error", "error": str(exc)})
                await websocket.close(code=1011, reason=str(exc)[:120])
                return

            allowed_remote_actions = {"screen.on", "screen.off", "browser.reload", "app.foreground"}
            while True:
                msg = await websocket.receive_json()
                if not isinstance(msg, dict):
                    continue
                mtype = str(msg.get("type") or "").strip().lower()
                if mtype == "ping":
                    await websocket.send_json({"type": "pong", "ts": msg.get("ts")})
                    continue
                if mtype == "stream_mode":
                    new_mode = str(msg.get("mode") or "auto").strip().lower()
                    if new_mode not in ("auto", "kiosk_window", "media_projection"):
                        continue
                    try:
                        start_res = await tablet_hub.run_action(
                            dev.id,
                            "stream.start",
                            {"fps": fps, "max_width": max_width, "quality": quality, "mode": new_mode},
                            timeout=15.0,
                        )
                        await websocket.send_json({"type": "stream_started", "result": start_res.get("result") or {}})
                    except Exception as exc:
                        await websocket.send_json({"type": "input_error", "cmd": "stream.start", "error": str(exc)})
                    continue
                if mtype == "action":
                    act = str(msg.get("action") or "").strip().lower()
                    if act not in allowed_remote_actions:
                        continue
                    try:
                        res = await tablet_hub.run_action(dev.id, act, {}, timeout=6.0)
                        await websocket.send_json({"type": "input_ok", "cmd": act, "result": res.get("result") or {}})
                    except Exception as exc:
                        await websocket.send_json({"type": "input_error", "cmd": act, "error": str(exc)})
                    continue

                cmd_map = {
                    "tap": ("input.tap", {"x_norm": msg.get("x_norm"), "y_norm": msg.get("y_norm")}),
                    "swipe": (
                        "input.swipe",
                        {
                            "x1": msg.get("x1"),
                            "y1": msg.get("y1"),
                            "x2": msg.get("x2"),
                            "y2": msg.get("y2"),
                            "duration_ms": msg.get("duration_ms", 220),
                        },
                    ),
                    "key": ("input.key", {"key": str(msg.get("key") or "").strip().lower()}),
                    "text": ("input.text", {"text": str(msg.get("text") or "")}),
                }
                if mtype not in cmd_map:
                    continue
                cmd, params = cmd_map[mtype]
                try:
                    res = await tablet_hub.run_action(dev.id, cmd, params, timeout=5.0)
                    if mtype in ("key", "text"):
                        await websocket.send_json({"type": "input_ok", "cmd": cmd, "result": res.get("result") or {}})
                except Exception as exc:
                    await websocket.send_json({"type": "input_error", "cmd": cmd, "error": str(exc)})
        except WebSocketDisconnect:
            pass
        except Exception as exc:
            logger.warning("Remote viewer WS error for %s: %s", dev.id, exc)
        finally:
            was_active = await tablet_hub.detach_remote_viewer(dev.id, websocket)
            if (was_active or stream_started) and tablet_hub.is_connected(dev.id) and not tablet_hub.has_remote_viewer(dev.id):
                try:
                    await tablet_hub.run_action(dev.id, "stream.stop", {}, timeout=5.0)
                except Exception:
                    pass

    # --- Policies CRUD & Assignment ---

    async def _fanout_policy_sync(config: DashboardConfig, device_ids: set[str]) -> Dict[str, bool]:
        synced: Dict[str, bool] = {}
        for dev in config.devices:
            if dev.id not in device_ids or dev.kind != "tablet" or not tablet_hub.is_connected(dev.id):
                continue
            try:
                await tablet_hub.sync_policy(dev.id, build_tablet_policy(dev, config))
                synced[dev.id] = True
            except Exception as exc:
                logger.warning("Policy fan-out failed for %s: %s", dev.id, exc)
                synced[dev.id] = False
        return synced

    @router.get("/api/tablet/policies")
    async def list_mdm_policies():
        config = store.load()
        assignments: Dict[str, List[str]] = {p.id: [] for p in config.mdm_policies}
        for dev in config.devices:
            for pid in dev.android_kiosk.policy_ids or []:
                if pid in assignments:
                    assignments[pid].append(dev.id)
        return {
            "policies": [p.model_dump(mode="json") for p in config.mdm_policies],
            "assignments": assignments,
        }

    @router.post("/api/tablet/policies")
    async def create_mdm_policy(policy: MdmPolicy):
        config = store.load()
        existing = {p.id for p in config.mdm_policies}
        clean_id = slugify_device_id(policy.id or policy.name or "policy", existing)
        pol = policy.model_copy(update={"id": clean_id})
        config.mdm_policies.append(pol)
        store.save(config)
        return {"policy": pol.model_dump(mode="json")}

    @router.put("/api/tablet/policies/{policy_id}")
    async def update_mdm_policy(policy_id: str, policy: MdmPolicy):
        config = store.load()
        idx = next((i for i, p in enumerate(config.mdm_policies) if p.id == policy_id), None)
        if idx is None:
            raise HTTPException(status_code=404, detail=f"Policy '{policy_id}' not found.")
        updated = policy.model_copy(update={"id": policy_id})
        config.mdm_policies[idx] = updated
        affected = {d.id for d in config.devices if policy_id in (d.android_kiosk.policy_ids or [])}
        # Sync primary E-Ink device's effective policies to global config for the E-Ink scheduler
        primary_eink = next((d for d in config.devices if d.kind == "eink"), None)
        if primary_eink and primary_eink.id in affected:
            from .tablet_hub import resolve_effective_eink_settings, resolve_effective_location_and_schedule
            eff_loc, eff_sched, _ = resolve_effective_location_and_schedule(primary_eink, config)
            eff_disp, eff_gest, eff_bs, eink_src = resolve_effective_eink_settings(primary_eink, config)
            config.location = eff_loc
            config.schedule = eff_sched
            if "eink_display" in eink_src or "eink_power" in eink_src:
                config.display = eff_disp
            if "eink_power" in eink_src or "eink_touch" in eink_src:
                config.gestures = eff_gest
            if "eink_power" in eink_src:
                config.battery_save = eff_bs
        store.save(config)
        tablet_affected = {d.id for d in config.devices if d.kind == "tablet" and d.id in affected}
        synced = await _fanout_policy_sync(config, tablet_affected)
        if any(s in (updated.managed_sections or []) for s in ("pages", "location", "quiet_hours", "tablet_display")):
            for dev_id in tablet_affected:
                if tablet_hub.is_connected(dev_id):
                    try:
                        await tablet_hub.run_action(dev_id, "browser.reload", {}, timeout=5.0)
                    except Exception:
                        pass
        return {"policy": updated.model_dump(mode="json"), "synced": synced}

    @router.delete("/api/tablet/policies/{policy_id}")
    async def delete_mdm_policy(policy_id: str):
        config = store.load()
        before = len(config.mdm_policies)
        config.mdm_policies = [p for p in config.mdm_policies if p.id != policy_id]
        if len(config.mdm_policies) == before:
            raise HTTPException(status_code=404, detail=f"Policy '{policy_id}' not found.")
        affected = set()
        for dev in config.devices:
            if policy_id in (dev.android_kiosk.policy_ids or []):
                dev.android_kiosk.policy_ids = [pid for pid in dev.android_kiosk.policy_ids if pid != policy_id]
                if dev.kind == "tablet":
                    affected.add(dev.id)
        store.save(config)
        synced = await _fanout_policy_sync(config, affected)
        return {"deleted": policy_id, "synced": synced}

    @router.post("/api/tablet/policies/{policy_id}/assign")
    async def assign_mdm_policy(policy_id: str, body: PolicyAssignRequest):
        config = store.load()
        pol = next((p for p in config.mdm_policies if p.id == policy_id), None)
        if pol is None:
            raise HTTPException(status_code=404, detail=f"Policy '{policy_id}' not found.")
        target_ids = set(body.device_ids or [])
        affected = set()
        eink_touched = False
        for dev in config.devices:
            cur = list(dev.android_kiosk.policy_ids or [])
            has_it = policy_id in cur
            want_it = dev.id in target_ids
            if want_it and not has_it:
                cur.append(policy_id)
                dev.android_kiosk.policy_ids = cur
                if dev.kind == "tablet":
                    affected.add(dev.id)
                else:
                    eink_touched = True
            elif not want_it and has_it:
                dev.android_kiosk.policy_ids = [pid for pid in cur if pid != policy_id]
                if dev.kind == "tablet":
                    affected.add(dev.id)
                else:
                    eink_touched = True
        if eink_touched:
            primary_eink = next((d for d in config.devices if d.kind == "eink"), None)
            if primary_eink:
                from .tablet_hub import resolve_effective_eink_settings, resolve_effective_location_and_schedule
                eff_loc, eff_sched, _ = resolve_effective_location_and_schedule(primary_eink, config)
                eff_disp, eff_gest, eff_bs, eink_src = resolve_effective_eink_settings(primary_eink, config)
                config.location = eff_loc
                config.schedule = eff_sched
                if "eink_display" in eink_src or "eink_power" in eink_src:
                    config.display = eff_disp
                if "eink_power" in eink_src or "eink_touch" in eink_src:
                    config.gestures = eff_gest
                if "eink_power" in eink_src:
                    config.battery_save = eff_bs
        store.save(config)
        synced = await _fanout_policy_sync(config, affected)
        if any(s in (pol.managed_sections or []) for s in ("pages", "location", "quiet_hours", "tablet_display")):
            for dev_id in affected:
                if tablet_hub.is_connected(dev_id):
                    try:
                        await tablet_hub.run_action(dev_id, "browser.reload", {}, timeout=5.0)
                    except Exception:
                        pass
        return {"policy_id": policy_id, "device_ids": sorted(target_ids), "synced": synced}

    # --- Pages Overview & Assignment ---

    @router.get("/api/tablet/pages-overview")
    async def tablet_pages_overview():
        config = store.load()
        pages = [
            {
                "id": p.id,
                "name": p.name,
                "kind": "tablet",
                "enabled": bool(p.enabled),
                "theme": p.theme,
                "widget_count": len(p.widgets or []),
            }
            for p in (config.tablet_pages or [])
        ]
        eink_pages = [
            {
                "id": p.id,
                "name": p.name,
                "kind": "eink",
                "enabled": bool(p.enabled),
                "theme": p.theme,
                "widget_count": len(p.widgets or []),
            }
            for p in (config.pages or [])
        ]
        tablets = []
        eink_devices = []
        all_eink_ids = [p.id for p in (config.pages or [])]
        for dev in config.devices:
            if dev.kind == "tablet":
                eff_ids, page_sources = resolve_effective_page_ids(dev, config)
                tablets.append({
                    "id": dev.id,
                    "name": dev.name,
                    "kind": "tablet",
                    "reachable": tablet_hub.is_connected(dev.id),
                    "direct_page_ids": list(dev.page_ids or []),
                    "effective_page_ids": eff_ids,
                    "page_sources": page_sources,
                })
            else:
                eff_ids, page_sources = resolve_effective_page_ids(dev, config)
                eink_devices.append({
                    "id": dev.id,
                    "name": dev.name,
                    "kind": "eink",
                    "reachable": False,
                    "direct_page_ids": list(dev.page_ids or []),
                    "effective_page_ids": eff_ids,
                    "page_sources": page_sources,
                })
        page_policies = [
            {"id": p.id, "name": p.name, "page_ids": list(p.page_ids or [])}
            for p in config.mdm_policies
            if "pages" in (p.managed_sections or [])
        ]
        return {
            "pages": pages,
            "eink_pages": eink_pages,
            "tablets": tablets,
            "eink_devices": eink_devices,
            "page_policies": page_policies,
        }

    @router.put("/api/tablet/pages/{page_id}/assign")
    async def assign_page_to_devices_and_policies(page_id: str, body: PageAssignRequest):
        config = store.load()
        page = next((p for p in (config.tablet_pages or []) if p.id == page_id), None)
        page_kind = "tablet"
        if page is None:
            page = next((p for p in (config.pages or []) if p.id == page_id), None)
            page_kind = "eink"
        if page is None:
            raise HTTPException(status_code=404, detail=f"Page '{page_id}' not found.")

        target_devs = set(body.device_ids or [])
        target_pols = set(body.policy_ids or [])
        affected_devs: set[str] = set()

        for dev in config.devices:
            if dev.kind != page_kind:
                continue
            cur = list(dev.page_ids or [])
            has_pg = page_id in cur
            want_pg = dev.id in target_devs
            if want_pg and not has_pg:
                cur.append(page_id)
                dev.page_ids = cur
                affected_devs.add(dev.id)
            elif not want_pg and has_pg:
                dev.page_ids = [pid for pid in cur if pid != page_id]
                affected_devs.add(dev.id)

        pol_affected_devs: set[str] = set()
        for pol in config.mdm_policies:
            pol_target = getattr(pol, "target", "tablet")
            if pol_target != page_kind:
                continue
            cur = list(pol.page_ids or [])
            has_pg = page_id in cur
            want_pg = pol.id in target_pols
            if want_pg and not has_pg:
                cur.append(page_id)
                pol.page_ids = cur
                if "pages" not in (pol.managed_sections or []):
                    pol.managed_sections = list(pol.managed_sections or []) + ["pages"]
                for dev in config.devices:
                    if dev.kind == page_kind and pol.id in (dev.android_kiosk.policy_ids or []):
                        pol_affected_devs.add(dev.id)
            elif not want_pg and has_pg:
                pol.page_ids = [pid for pid in cur if pid != page_id]
                for dev in config.devices:
                    if dev.kind == page_kind and pol.id in (dev.android_kiosk.policy_ids or []):
                        pol_affected_devs.add(dev.id)

        store.save(config)
        synced = await _fanout_policy_sync(config, pol_affected_devs) if page_kind == "tablet" else {}
        all_affected = affected_devs | pol_affected_devs
        reloaded: Dict[str, bool] = {}
        if body.reload and page_kind == "tablet":
            for dev_id in all_affected:
                if tablet_hub.is_connected(dev_id):
                    try:
                        await tablet_hub.run_action(dev_id, "browser.reload", {}, timeout=5.0)
                        reloaded[dev_id] = True
                    except Exception:
                        reloaded[dev_id] = False
        return {
            "page_id": page_id,
            "kind": page_kind,
            "device_ids": sorted(target_devs),
            "policy_ids": sorted(target_pols),
            "synced": synced,
            "reloaded": reloaded,
        }

    @router.put("/api/tablet/{device_id}/pages")
    async def set_tablet_direct_pages(device_id: str, body: DevicePagesRequest):
        config = store.load()
        dev = _find_tablet_device(config, device_id)
        valid_ids = {p.id for p in (config.tablet_pages or [])}
        dev.page_ids = [pid for pid in body.page_ids if pid in valid_ids]
        store.save(config)
        reloaded = False
        if body.reload and tablet_hub.is_connected(dev.id):
            try:
                await tablet_hub.run_action(dev.id, "browser.reload", {}, timeout=5.0)
                reloaded = True
            except Exception:
                pass
        eff_ids, page_sources = resolve_effective_page_ids(dev, config)
        return {
            "device_id": dev.id,
            "direct_page_ids": dev.page_ids,
            "effective_page_ids": eff_ids,
            "page_sources": page_sources,
            "reloaded": reloaded,
        }

    # --- App Library v1 & Fleet Deploy ---

    @router.get("/api/tablet/library/apps")
    async def list_mdm_app_library():
        config = store.load()
        return {
            "clere_kiosk": get_apk_info(),
            "apps": [a.model_dump(mode="json") for a in config.mdm_app_library],
        }

    @router.post("/api/tablet/library/apps")
    async def upload_mdm_library_app(
        file: UploadFile = File(...),
        name: str = Form(default=""),
        package_name: str = Form(default=""),
        version_name: str = Form(default=""),
        notes: str = Form(default=""),
    ):
        data = await file.read()
        if len(data) < 1024 or not data[:2] == b"PK":
            raise HTTPException(status_code=400, detail="Uploaded file is not a valid Android APK archive.")
        if len(data) > 250 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="APK exceeds 250 MB limit.")

        config = store.load()
        existing_ids = {a.id for a in config.mdm_app_library}
        raw_name = name.strip() or (file.filename or "Android App").rsplit(".", 1)[0]
        app_id = slugify_device_id(raw_name, existing_ids)
        lib_dir = get_apk_storage_dir() / "library"
        lib_dir.mkdir(parents=True, exist_ok=True)
        (lib_dir / f"{app_id}.apk").write_bytes(data)

        entry = MdmLibraryApp(
            id=app_id,
            name=raw_name[:64],
            package_name=package_name.strip(),
            version_name=version_name.strip(),
            filename=file.filename or f"{app_id}.apk",
            size_bytes=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            uploaded_at=datetime.now(timezone.utc).isoformat(),
            notes=notes.strip()[:240],
        )
        config.mdm_app_library.append(entry)
        store.save(config)
        return {"app": entry.model_dump(mode="json")}

    @router.get("/api/tablet/library/apps/{app_id}/apk")
    async def download_mdm_library_apk(app_id: str):
        clean_id = (app_id or "").strip()
        if not re.match(r"^[a-zA-Z0-9_-]{1,64}$", clean_id):
            raise HTTPException(status_code=400, detail="Invalid app ID.")
        apk_path = get_apk_storage_dir() / "library" / f"{clean_id}.apk"
        if not apk_path.is_file():
            raise HTTPException(status_code=404, detail="Library APK not found.")
        return FileResponse(
            apk_path,
            media_type="application/vnd.android.package-archive",
            filename=f"{clean_id}.apk",
        )

    @router.delete("/api/tablet/library/apps/{app_id}")
    async def delete_mdm_library_app(app_id: str):
        config = store.load()
        before = len(config.mdm_app_library)
        config.mdm_app_library = [a for a in config.mdm_app_library if a.id != app_id]
        if len(config.mdm_app_library) == before:
            raise HTTPException(status_code=404, detail=f"Library app '{app_id}' not found.")
        store.save(config)
        apk_path = get_apk_storage_dir() / "library" / f"{app_id}.apk"
        apk_path.unlink(missing_ok=True)
        return {"deleted": app_id}

    @router.post("/api/tablet/library/apps/{app_id}/deploy")
    async def deploy_mdm_library_app(app_id: str, body: LibraryDeployRequest):
        config = store.load()
        targets = [
            d for d in config.devices
            if d.kind == "tablet" and (not body.device_ids or d.id in body.device_ids)
        ]
        if not targets:
            raise HTTPException(status_code=400, detail="No target tablet devices selected.")

        if app_id == "clere-kiosk":
            apk_info = get_apk_info()
            if not apk_info.get("available"):
                raise HTTPException(status_code=400, detail="No clere-kiosk.apk available on server.")
            cmd = "system.ota"
            params = {
                "apk_path": "/api/tablet/apk",
                "apk_sha256": apk_info["apk_sha256"],
                "version_code": apk_info["version_code"],
            }
        else:
            app_entry = next((a for a in config.mdm_app_library if a.id == app_id), None)
            if app_entry is None:
                raise HTTPException(status_code=404, detail=f"Library app '{app_id}' not found.")
            cmd = "app.install"
            params = {
                "apk_path": f"/api/tablet/library/apps/{app_entry.id}/apk",
                "apk_sha256": app_entry.sha256,
                "filename": app_entry.filename,
            }

        results: Dict[str, Dict[str, Any]] = {}
        for dev in targets:
            if not tablet_hub.is_connected(dev.id):
                results[dev.id] = {"ok": False, "error": "Tablet is offline"}
                continue
            try:
                await tablet_hub.run_action(dev.id, cmd, params, timeout=60.0)
                results[dev.id] = {"ok": True}
            except Exception as exc:
                results[dev.id] = {"ok": False, "error": str(exc)}
        return {"app_id": app_id, "results": results}

    # --- Fleet Bulk Actions & App Discovery ---

    @router.get("/api/tablet/fleet/apps")
    async def list_fleet_discovered_apps(refresh: bool = Query(default=False)):
        config = store.load()
        dev_ids = [d.id for d in config.devices if d.kind == "tablet"]
        apps = await tablet_hub.list_fleet_apps(dev_ids, refresh=refresh)
        seen = {a["package"] for a in apps}
        for lib_app in config.mdm_app_library:
            pkg = (lib_app.package_name or "").strip()
            if pkg and pkg not in seen:
                seen.add(pkg)
                apps.append({
                    "package": pkg,
                    "label": lib_app.name or pkg,
                    "icon_data_uri": "",
                    "device_ids": [],
                })
        apps.sort(key=lambda a: (str(a["label"]).lower(), str(a["package"]).lower()))
        return {"apps": apps}

    @router.post("/api/tablet/fleet/action")
    async def fleet_bulk_action(body: FleetActionRequest):
        allowed = {"screen.on", "screen.off", "browser.reload", "system.reboot", "system.ota"}
        act = (body.action or "").strip().lower()
        if act not in allowed:
            raise HTTPException(status_code=400, detail=f"Unsupported fleet action: '{act}'.")
        config = store.load()
        targets = [
            d for d in config.devices
            if d.kind == "tablet" and (not body.device_ids or d.id in body.device_ids)
        ]
        params = dict(body.params or {})
        if act == "system.ota":
            apk_info = get_apk_info()
            if not apk_info.get("available"):
                raise HTTPException(status_code=400, detail="No clere-kiosk.apk available on server.")
            params["apk_path"] = "/api/tablet/apk"
            params["apk_sha256"] = apk_info["apk_sha256"]
            params["version_code"] = apk_info["version_code"]

        results: Dict[str, Dict[str, Any]] = {}
        for dev in targets:
            if not tablet_hub.is_connected(dev.id):
                results[dev.id] = {"ok": False, "error": "Tablet is offline"}
                continue
            try:
                await tablet_hub.run_action(dev.id, act, params, timeout=15.0)
                results[dev.id] = {"ok": True}
            except Exception as exc:
                results[dev.id] = {"ok": False, "error": str(exc)}
        return {"action": act, "results": results}


    @router.get("/api/tablet/{device_id}/status")
    async def tablet_status(device_id: str):
        config = store.load()
        dev = _find_tablet_device(config, device_id)
        st = tablet_hub.get_status(dev.id)
        eff_ak, sec_sources = resolve_effective_android_kiosk(dev, config)
        eff_pages, page_sources = resolve_effective_page_ids(dev, config)
        st["enabled"] = bool(dev.android_kiosk.enabled)
        st["has_token"] = bool(dev.android_kiosk.agent_token.strip())
        st["policy_ids"] = list(dev.android_kiosk.policy_ids or [])
        st["section_sources"] = sec_sources
        st["effective_page_ids"] = eff_pages
        st["page_sources"] = page_sources
        st["effective_policy"] = {
            "quiet_mode": eff_ak.quiet_mode,
            "motion_wake_enabled": eff_ak.motion_wake_enabled,
            "lock_task_enabled": eff_ak.lock_task_enabled,
            "orientation_lock": eff_ak.orientation_lock,
            "reboot_schedule": eff_ak.reboot_schedule,
            "allowed_packages_count": len(eff_ak.allowed_packages),
        }
        st["apk"] = get_apk_info()
        st["studio_auth_enabled"] = bool(os.environ.get("STUDIO_PASSWORD", "").strip())
        st["tls_pin_configured"] = bool(get_server_cert_sha256())
        st["adb_accessibility_cmd"] = ADB_ACCESSIBILITY_CMD
        st["adb_project_media_cmd"] = ADB_PROJECT_MEDIA_CMD
        return st

    @router.get("/api/tablet/{device_id}/apps")
    async def tablet_installed_apps(device_id: str, refresh: bool = Query(default=False)):
        config = store.load()
        dev = _find_tablet_device(config, device_id)
        apps = await tablet_hub.list_apps(dev.id, refresh=refresh)
        return {"device_id": dev.id, "connected": tablet_hub.is_connected(dev.id), "apps": apps}

    @router.get("/api/tablet/{device_id}/logs")
    async def tablet_logs(device_id: str, lines: int = Query(default=200, ge=20, le=500)):
        config = store.load()
        dev = _find_tablet_device(config, device_id)
        try:
            res = await tablet_hub.run_action(dev.id, "device.logs", {"lines": lines}, timeout=10.0)
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=str(exc))
        payload = res.get("result")
        log_lines = payload.get("lines", []) if isinstance(payload, dict) else []
        return {"device_id": dev.id, "lines": log_lines}

    @router.post("/api/tablet/{device_id}/action")
    async def tablet_action(device_id: str, body: TabletActionRequest):
        config = store.load()
        dev = _find_tablet_device(config, device_id)
        params = dict(body.params or {})
        if body.action in ("wipe", "system.wipe"):
            if str(params.get("confirm") or "").strip() != "WIPE":
                raise HTTPException(status_code=400, detail="Remote wipe requires explicit confirm='WIPE'.")
        if body.action in ("ota_update", "system.ota") and not params.get("apk_url"):
            apk_info = get_apk_info()
            if not apk_info.get("available"):
                raise HTTPException(status_code=400, detail="No clere-kiosk.apk available on server for OTA update.")
            params["apk_sha256"] = apk_info["apk_sha256"]
            params["version_code"] = apk_info["version_code"]
            params["apk_path"] = "/api/tablet/apk"
        try:
            res = await tablet_hub.run_action(dev.id, body.action, params)
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=str(exc))
        return {"result": res, "status": tablet_hub.get_status(dev.id)}

    @router.get("/api/tablet/{device_id}/screenshot")
    async def tablet_screenshot(device_id: str):
        config = store.load()
        dev = _find_tablet_device(config, device_id)
        try:
            png = await tablet_hub.get_screenshot(dev.id)
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=str(exc))
        return Response(
            content=png,
            media_type="image/png",
            headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
        )

    @router.post("/api/tablet/{device_id}/rotate-token")
    async def tablet_rotate_token(device_id: str):
        config = store.load()
        dev = _find_tablet_device(config, device_id)
        dev.android_kiosk.enabled = True
        dev.android_kiosk.agent_token = generate_agent_token()
        store.save(config)
        return {"device_id": dev.id, "agent_token": dev.android_kiosk.agent_token}

    @router.get("/api/tablet/{device_id}/provisioning")
    async def tablet_provisioning(
        device_id: str,
        request: Request,
        server_url: str = Query(default=""),
        wifi_ssid: str = Query(default=""),
        wifi_password: str = Query(default=""),
        wifi_security: str = Query(default="WPA"),
    ):
        config = store.load()
        dev = _find_tablet_device(config, device_id)
        changed = False
        if not dev.android_kiosk.agent_token.strip():
            dev.android_kiosk.agent_token = generate_agent_token()
            changed = True
        if not dev.android_kiosk.enabled:
            dev.android_kiosk.enabled = True
            changed = True
        if changed:
            store.save(config)

        base_url = server_url.strip().rstrip("/") or str(request.base_url).rstrip("/")
        apk_info = get_apk_info()
        pair_payload = build_pairing_qr_payload(base_url, dev)
        pair_json = json.dumps(pair_payload, separators=(",", ":"))
        zt_payload = build_zero_touch_qr_payload(
            base_url,
            dev,
            apk_info=apk_info,
            wifi_ssid=wifi_ssid,
            wifi_password=wifi_password,
            wifi_security=wifi_security,
        )
        zt_json = json.dumps(zt_payload, separators=(",", ":"))
        return {
            "device_id": dev.id,
            "server_url": base_url,
            "apk": apk_info,
            "adb_device_owner_cmd": f"adb shell dpm set-device-owner {ANDROID_ADMIN_RECEIVER}",
            "adb_accessibility_cmd": ADB_ACCESSIBILITY_CMD,
            "adb_project_media_cmd": ADB_PROJECT_MEDIA_CMD,
            "pairing": {
                "payload": pair_payload,
                "qr_svg": render_qr_svg(pair_json, scale=4),
            },
            "zero_touch": {
                "payload": zt_payload,
                "qr_svg": render_qr_svg(zt_json, scale=3),
                "ready": bool(apk_info.get("available") and apk_info.get("cert_signature_checksum")),
            },
        }

    @router.get("/api/tablet/apk/info")
    async def tablet_apk_info():
        return get_apk_info()

    @router.get("/api/tablet/apk")
    async def download_tablet_apk():
        apk_path = resolve_apk_path()
        if apk_path is None:
            raise HTTPException(
                status_code=404,
                detail="clere-kiosk.apk not built or uploaded yet. Run scripts/build_android_client.sh or upload via Studio.",
            )
        return FileResponse(
            apk_path,
            media_type="application/vnd.android.package-archive",
            filename="clere-kiosk.apk",
        )

    @router.post("/api/tablet/apk")
    async def upload_tablet_apk(
        file: UploadFile = File(...),
        version_name: str = Form(default="1.0.0"),
        version_code: int = Form(default=1),
        cert_signature_checksum: str = Form(default=""),
    ):
        data = await file.read()
        if len(data) < 1024 or not data[:2] == b"PK":
            raise HTTPException(status_code=400, detail="Uploaded file is not a valid Android APK archive.")
        if len(data) > 64 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="APK exceeds 64 MB limit.")
        out_dir = get_apk_storage_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        apk_path = out_dir / "clere-kiosk.apk"
        apk_path.write_bytes(data)
        meta = {
            "version_name": version_name.strip() or "1.0.0",
            "version_code": int(version_code or 1),
            "cert_signature_checksum": cert_signature_checksum.strip(),
        }
        apk_path.with_suffix(".apk.meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        return get_apk_info()

    @router.get("/api/tablet/app-apk/{apk_id}")
    async def download_third_party_apk(apk_id: str):
        clean_id = (apk_id or "").strip()
        if not re.match(r"^[a-zA-Z0-9_-]{8,64}$", clean_id):
            raise HTTPException(status_code=400, detail="Invalid APK ID.")
        apk_path = get_apk_storage_dir() / "apps" / f"{clean_id}.apk"
        if not apk_path.is_file():
            raise HTTPException(status_code=404, detail="Uploaded app APK not found.")
        return FileResponse(
            apk_path,
            media_type="application/vnd.android.package-archive",
            filename=f"{clean_id}.apk",
        )

    @router.post("/api/tablet/{device_id}/install-apk")
    async def install_third_party_apk_on_tablet(
        device_id: str,
        file: UploadFile = File(...),
    ):
        config = store.load()
        dev = _find_tablet_device(config, device_id)
        if not tablet_hub.is_connected(dev.id):
            raise HTTPException(status_code=502, detail=f"Tablet '{dev.id}' is not connected.")

        data = await file.read()
        if len(data) < 1024 or not data[:2] == b"PK":
            raise HTTPException(status_code=400, detail="Uploaded file is not a valid Android APK archive.")
        if len(data) > 250 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="APK exceeds 250 MB limit.")

        apps_dir = get_apk_storage_dir() / "apps"
        apps_dir.mkdir(parents=True, exist_ok=True)
        old_apks = sorted(apps_dir.glob("*.apk"), key=lambda p: p.stat().st_mtime)
        for old in old_apks[:-4]:
            old.unlink(missing_ok=True)

        apk_id = secrets.token_urlsafe(12)
        apk_path = apps_dir / f"{apk_id}.apk"
        apk_path.write_bytes(data)
        sha256_hex = hashlib.sha256(data).hexdigest()

        try:
            res = await tablet_hub.run_action(
                dev.id,
                "app.install",
                {
                    "apk_path": f"/api/tablet/app-apk/{apk_id}",
                    "apk_sha256": sha256_hex,
                    "filename": file.filename or "app.apk",
                },
                timeout=60.0,
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=502, detail=str(exc))

        return {
            "ok": True,
            "apk_id": apk_id,
            "filename": file.filename or "app.apk",
            "size_bytes": len(data),
            "apk_sha256": sha256_hex,
            "result": res,
        }

    return router
