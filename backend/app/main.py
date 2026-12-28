from __future__ import annotations

import asyncio
import base64
import io
import os
import secrets
import zipfile
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from .backup_manager import (
    BackupError,
    BackupPassphraseError,
    create_backup,
    get_backup_inventory,
    get_local_snapshot_path,
    inspect_backup,
    list_local_snapshots,
    restore_backup,
    restore_local_snapshot,
)
from .config_store import ConfigStore, get_output_dir
from .device_catalog import HARDWARE_CATALOG, get_hardware_profile
from .fetchers.extras import (
    control_home_assistant_entity,
    fetch_ha_states_batch,
    list_home_assistant_entities,
    shutdown_warm_webrtc,
    toggle_home_assistant_entity,
)
from .fetchers.hue import (
    control_hue_resource,
    fetch_hue_item_detail,
    fetch_hue_states_batch,
    list_hue_resources,
    pair_hue_bridge,
    parse_hue_item_id,
    test_hue_bridge,
)
from .fetchers.games_ai import (
    generate_game_hint,
    get_brick_breaker_level,
    get_daily_connections,
    get_daily_wordle,
    is_valid_wordle_guess,
)
from .fetchers.gemini_ai import (
    get_ai_status,
    is_ai_configured,
    list_provider_models,
    summarize_news_article,
    summarize_stock_brief,
    test_gemini_connection,
    trigger_eink_art_job,
)
from .fetchers.stocks import fetch_stock_detail, fetch_stock_news
from .fetchers.sun_moon_aqi import fetch_sky_detail
from .fetchers.weather import fetch_weather, geocode_city, reverse_geocode
from .html_builder import (
    _fetch_widget_data,
    build_dashboard_html,
    build_tablet_widget_updates,
    invalidate_widget_cache,
    widget_rect_pct,
)
from .kindle_control import (
    DeviceAction,
    get_kindle_logs,
    get_kindle_status,
    override_cached_frontlight,
    run_kindle_action,
)
from .media_store import MediaStore, VideoStore
from .renderer import shutdown_warm_chromium, sync_meta_from_config
from .schemas import AndroidKioskConfig, DashboardConfig, DeviceProfile, RenderStatus
from .scheduler import RenderScheduler, effective_frontlight
from .tablet_hub import (
    ADB_ACCESSIBILITY_CMD,
    ADB_PROJECT_MEDIA_CMD,
    ANDROID_ADMIN_RECEIVER,
    build_enrollment_qr_payload,
    build_pairing_qr_payload,
    build_tablet_policy,
    build_zero_touch_qr_payload,
    get_server_cert_sha256,
    enrollment_tokens,
    generate_agent_token,
    get_apk_info,
    get_apk_storage_dir,
    render_qr_svg,
    resolve_apk_path,
    slugify_device_id,
    tablet_hub,
    verify_agent_token,
)

store = ConfigStore()
media_store = MediaStore()
video_store = VideoStore()
scheduler = RenderScheduler(store)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if (
        os.environ.get("DASHBOARDS_DISABLE_SCHEDULER") != "1"
        and os.environ.get("CLERE_DISABLE_SCHEDULER") != "1"
    ):
        scheduler.start()
    yield
    await scheduler.stop()
    await shutdown_warm_chromium()
    await shutdown_warm_webrtc()


app = FastAPI(title="Clere", version="2.0.0", lifespan=lifespan)

# In-memory store for zero-SSH pull-only E-Ink telemetry headers
_PULL_TELEMETRY: Dict[str, Dict[str, Any]] = {}


def _record_pull_telemetry(device_id: str, request: Request) -> None:
    """Capture optional battery/Wi-Fi/frontlight headers sent by pull-only E-Ink clients."""
    hdrs = request.headers
    batt_raw = hdrs.get("x-device-battery")
    chg_raw = hdrs.get("x-device-charging")
    rssi_raw = hdrs.get("x-device-wifi-rssi")
    fl_raw = hdrs.get("x-device-frontlight")
    if not any(v is not None for v in (batt_raw, chg_raw, rssi_raw, fl_raw)):
        return
    entry = dict(_PULL_TELEMETRY.get(device_id, {}))
    if batt_raw is not None:
        try:
            entry["battery_percent"] = max(0, min(100, int(float(batt_raw))))
        except ValueError:
            pass
    if chg_raw is not None:
        entry["charging"] = str(chg_raw).strip().lower() in ("1", "true", "yes")
    if rssi_raw is not None:
        try:
            entry["wifi_rssi_dbm"] = int(float(rssi_raw))
        except ValueError:
            pass
    if fl_raw is not None:
        try:
            entry["frontlight"] = max(0, min(24, int(float(fl_raw))))
        except ValueError:
            pass
    entry["seen_at"] = datetime.now().isoformat(timespec="seconds")
    entry["source"] = "http_pull"
    _PULL_TELEMETRY[device_id] = entry


@app.middleware("http")
async def strip_dashboards_prefix(request: Request, call_next):
    """Allow /dashboards/... and /clere/... URLs (used by Kiosk & Caddy deployments) to work directly on uvicorn."""
    path = request.scope.get("path", "")
    for pref in ("/dashboards", "/clere"):
        if path == pref:
            request.scope["clere_mount_prefix"] = pref
            request.scope["path"] = "/"
            break
        if path.startswith(pref + "/"):
            request.scope["clere_mount_prefix"] = pref
            request.scope["path"] = path[len(pref):] or "/"
            break
    return await call_next(request)


def _check_studio_basic_auth(headers: Any) -> bool:
    """Verify optional STUDIO_PASSWORD Basic Auth header (returns True when auth is disabled)."""
    studio_pw = os.environ.get("STUDIO_PASSWORD", "").strip()
    if not studio_pw:
        return True
    auth = headers.get("authorization", "")
    if auth.lower().startswith("basic "):
        try:
            decoded = base64.b64decode(auth.split(" ", 1)[1]).decode("utf-8")
            _, _, pw = decoded.partition(":")
            return secrets.compare_digest(pw, studio_pw)
        except Exception:
            return False
    return False


def _is_same_origin_request(headers: Any) -> bool:
    """Validate browser Origin/Referer/Sec-Fetch-Site against Host or X-Forwarded-Host."""
    from urllib.parse import urlparse

    sec_fetch_site = (headers.get("sec-fetch-site") or "").strip().lower()
    if sec_fetch_site == "cross-site":
        return False

    origin = (headers.get("origin") or "").strip()
    referer = (headers.get("referer") or "").strip()
    candidate = origin if (origin and origin.lower() != "null") else referer
    if origin.lower() == "null":
        return False
    if not candidate:
        return True

    parsed = urlparse(candidate)
    cand_host = (parsed.netloc or "").strip().lower()
    if not cand_host:
        return False

    xf_host = (headers.get("x-forwarded-host") or "").split(",")[0].strip().lower()
    req_host = (headers.get("host") or "").strip().lower()
    allowed_hosts = {h for h in (xf_host, req_host) if h}
    if not allowed_hosts:
        return True
    if cand_host in allowed_hosts:
        return True
    # Also allow default-port normalization (e.g. host.lan vs host.lan:443 / :80)
    cand_bare = cand_host.split(":")[0]
    for h in allowed_hosts:
        if h.split(":")[0] == cand_bare and (
            cand_host.endswith(":443") or cand_host.endswith(":80") or ":" not in cand_host
        ) and (
            h.endswith(":443") or h.endswith(":80") or ":" not in h
        ):
            return True
    return False


@app.middleware("http")
async def tablet_origin_guard(request: Request, call_next):
    """Block cross-origin browser CSRF/DNS-rebinding mutations on /api/tablet/*."""
    path = request.url.path
    if (
        path.startswith("/api/tablet/")
        and request.method in ("POST", "PUT", "PATCH", "DELETE")
        and path != "/api/tablet/enroll"
    ):
        if not _is_same_origin_request(request.headers):
            return JSONResponse(
                status_code=403,
                content={"detail": "Cross-origin request blocked on tablet control endpoint."},
            )
    return await call_next(request)


@app.middleware("http")
async def optional_studio_auth(request: Request, call_next):
    """Optional Basic Auth gate when STUDIO_PASSWORD is set (disabled by default)."""
    studio_pw = os.environ.get("STUDIO_PASSWORD", "").strip()
    if not studio_pw:
        return await call_next(request)
    path = request.url.path
    # Keep display client endpoints, kiosk, and health checks open
    open_prefixes = (
        "/api/health",
        "/api/kiosk/",
        "/kiosk",
        "/kindle",
        "/clere.png",
        "/meta.json",
    )
    if path.startswith(open_prefixes) or (
        (path == "/api/tablet/apk" or path.startswith("/api/tablet/app-apk/")) and request.method == "GET"
    ) or (
        path == "/api/tablet/enroll" and request.method == "POST"
    ) or (
        path.startswith("/api/devices/")
        and (path.endswith("/meta.json") or path.endswith("/render.png"))
    ):
        return await call_next(request)
    if not _check_studio_basic_auth(request.headers):
        return Response(
            content="Authentication required",
            status_code=401,
            headers={"WWW-Authenticate": 'Basic realm="Clere"'},
        )
    return await call_next(request)


class RenderRequest(BaseModel):
    page_id: Optional[str] = None


class DeviceActionRequest(BaseModel):
    action: DeviceAction
    value: Optional[int] = None
    page_id: Optional[str] = None


class BackupExportRequest(BaseModel):
    format: str = "zip"
    include_photos: bool = True
    include_videos: bool = True
    scrub_secrets: bool = False
    passphrase: Optional[str] = None


async def _after_config_replaced(saved: DashboardConfig) -> None:
    """Refresh live integrations, meta.json, and trigger a background render after restore."""
    scheduler.notify_ha_config_changed()
    invalidate_widget_cache()
    scheduler.notify_hue_config_changed()
    try:
        tz = ZoneInfo(saved.schedule.timezone or "America/New_York")
        eff_fl = effective_frontlight(
            saved,
            datetime.now(tz),
            battery_save_stage=scheduler._battery_save_stage,
        )
        sync_meta_from_config(saved, get_output_dir(), effective_fl_intensity=eff_fl)
        import json as _json

        meta_path = get_output_dir() / "meta.json"
        if meta_path.exists():
            scheduler.notify_meta_updated(_json.loads(meta_path.read_text(encoding="utf-8")))
    except Exception:
        pass
    if (
        os.environ.get("DASHBOARDS_DISABLE_SCHEDULER") != "1"
        and os.environ.get("CLERE_DISABLE_SCHEDULER") != "1"
    ):
        asyncio.create_task(scheduler.render_once())


@app.get("/api/backup/inventory")
async def api_backup_inventory():
    return await asyncio.to_thread(get_backup_inventory, store, media_store, video_store)


@app.get("/api/backup/export")
async def api_backup_export_get(
    format: str = Query("zip"),
    include_photos: bool = Query(True),
    include_videos: bool = Query(True),
    scrub_secrets: bool = Query(False),
):
    try:
        data, filename, media_type = await asyncio.to_thread(
            create_backup,
            store,
            media_store,
            video_store,
            fmt=format,
            include_photos=include_photos,
            include_videos=include_videos,
            scrub_secrets=scrub_secrets,
            passphrase=None,
        )
    except BackupError as exc:
        raise HTTPException(status_code=400, detail={"code": exc.code, "message": str(exc)})
    return Response(
        content=data,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/backup/export")
async def api_backup_export_post(req: BackupExportRequest):
    try:
        data, filename, media_type = await asyncio.to_thread(
            create_backup,
            store,
            media_store,
            video_store,
            fmt=req.format,
            include_photos=req.include_photos,
            include_videos=req.include_videos,
            scrub_secrets=req.scrub_secrets,
            passphrase=req.passphrase,
        )
    except BackupError as exc:
        raise HTTPException(status_code=400, detail={"code": exc.code, "message": str(exc)})
    return Response(
        content=data,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/api/backup/inspect")
async def api_backup_inspect(
    file: UploadFile = File(...),
    passphrase: str = Form(""),
):
    raw = await file.read()
    try:
        return await asyncio.to_thread(inspect_backup, raw, passphrase=passphrase or None)
    except BackupPassphraseError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "message": str(exc)})
    except BackupError as exc:
        raise HTTPException(status_code=400, detail={"code": exc.code, "message": str(exc)})


@app.post("/api/backup/restore")
async def api_backup_restore(
    file: UploadFile = File(...),
    passphrase: str = Form(""),
    restore_config: bool = Form(True),
    restore_photos: bool = Form(True),
    restore_videos: bool = Form(True),
    replace_media: bool = Form(False),
):
    raw = await file.read()
    try:
        result = await asyncio.to_thread(
            restore_backup,
            store,
            media_store,
            video_store,
            raw,
            passphrase=passphrase or None,
            restore_config=restore_config,
            restore_photos=restore_photos,
            restore_videos=restore_videos,
            replace_media=replace_media,
        )
    except BackupPassphraseError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "message": str(exc)})
    except BackupError as exc:
        raise HTTPException(status_code=400, detail={"code": exc.code, "message": str(exc)})
    if restore_config:
        await _after_config_replaced(store.load())
    return result


@app.get("/api/backup/snapshots")
async def api_backup_snapshots():
    return {"snapshots": await asyncio.to_thread(list_local_snapshots, store)}


@app.get("/api/backup/snapshots/{name}")
async def api_backup_snapshot_download(name: str):
    try:
        path = get_local_snapshot_path(store, name)
    except BackupError as exc:
        status = 404 if exc.code == "not_found" else 400
        raise HTTPException(status_code=status, detail={"code": exc.code, "message": str(exc)})
    return FileResponse(
        path,
        media_type="application/json",
        filename=path.name,
    )


@app.post("/api/backup/snapshots/{name}/restore")
async def api_backup_snapshot_restore(name: str):
    try:
        result = await asyncio.to_thread(restore_local_snapshot, store, name)
    except BackupError as exc:
        status = 404 if exc.code == "not_found" else 400
        raise HTTPException(status_code=status, detail={"code": exc.code, "message": str(exc)})
    await _after_config_replaced(store.load())
    return result


@app.get("/api/health")
async def health():
    return {"status": "ok"}


@app.get("/api/config", response_model=DashboardConfig)
async def get_config():
    return store.load()


@app.put("/api/config", response_model=DashboardConfig)
async def put_config(config: DashboardConfig):
    if not config.pages:
        raise HTTPException(status_code=400, detail="At least one page is required.")
    # Auto-provision agent_token whenever Android Kiosk is enabled on a tablet
    for dev in config.devices:
        if dev.kind == "tablet" and dev.android_kiosk.enabled and not dev.android_kiosk.agent_token.strip():
            dev.android_kiosk.agent_token = generate_agent_token()
    prev = store.load()
    saved = store.save(config)
    # Push declarative policy updates to connected Android tablets when their settings change
    prev_by_id = {d.id: d for d in prev.devices}
    for dev in saved.devices:
        if dev.kind != "tablet" or not dev.android_kiosk.enabled or not tablet_hub.is_connected(dev.id):
            continue
        old_dev = prev_by_id.get(dev.id)
        if (
            old_dev is None
            or old_dev.android_kiosk != dev.android_kiosk
            or old_dev.url_slug != dev.url_slug
            or old_dev.idle_return_seconds != dev.idle_return_seconds
            or old_dev.name != dev.name
        ):
            try:
                await tablet_hub.sync_policy(dev.id, build_tablet_policy(dev, saved))
            except Exception:
                pass
    if prev.battery_save != saved.battery_save:
        await scheduler.reevaluate_battery_save_from_config(saved)
    meta_fields_changed = (
        prev.display.fl_timeout_seconds != saved.display.fl_timeout_seconds
        or prev.display.fl_always_on_usb != saved.display.fl_always_on_usb
        or prev.display.kindle_fl_intensity != saved.display.kindle_fl_intensity
        or prev.display.standby_page_id != saved.display.standby_page_id
        or prev.display.standby_wake_on_tap != saved.display.standby_wake_on_tap
        or prev.display.fast_page_flip != saved.display.fast_page_flip
        or prev.display.clean_every_n_flips != saved.display.clean_every_n_flips
        or prev.gestures != saved.gestures
        or prev.schedule.quiet_hours != saved.schedule.quiet_hours
    )
    if prev.home_assistant.url != saved.home_assistant.url or prev.home_assistant.token != saved.home_assistant.token:
        scheduler.notify_ha_config_changed()
    if prev.philips_hue != saved.philips_hue:
        invalidate_widget_cache({"philips_hue"})
        scheduler.notify_hue_config_changed()
    if meta_fields_changed:
        tz = ZoneInfo(saved.schedule.timezone or "America/New_York")
        eff_fl = effective_frontlight(
            saved,
            datetime.now(tz),
            battery_save_stage=scheduler._battery_save_stage,
        )
        sync_meta_from_config(saved, get_output_dir(), effective_fl_intensity=eff_fl)
        try:
            import json as _json

            meta_path = get_output_dir() / "meta.json"
            if meta_path.exists():
                scheduler.notify_meta_updated(_json.loads(meta_path.read_text(encoding="utf-8")))
        except Exception:
            pass
        if (
            os.environ.get("CLERE_DISABLE_SCHEDULER") != "1"
            and saved.display.kindle_ip
            and scheduler.push_hub.kindle_client_count == 0
            and (
                prev.display.fl_timeout_seconds != saved.display.fl_timeout_seconds
                or prev.display.fl_always_on_usb != saved.display.fl_always_on_usb
                or prev.display.kindle_fl_intensity != saved.display.kindle_fl_intensity
                or prev.display.standby_wake_on_tap != saved.display.standby_wake_on_tap
            )
        ):
            async def _push_meta():
                try:
                    await run_kindle_action(saved.display.kindle_ip, "sync_meta")
                except Exception:
                    pass

            asyncio.create_task(_push_meta())
    return saved


@app.get("/api/status", response_model=RenderStatus)
async def get_status():
    return scheduler.get_status()


@app.post("/api/render", response_model=RenderStatus)
async def trigger_render(body: RenderRequest = RenderRequest()):
    scheduler.clear_manual_hold()
    scheduler.clear_overlay()
    return await scheduler.render_now(page_id=body.page_id, advance_rotation=False)


@app.get("/api/kindle/stream")
async def kindle_push_stream(
    since: Optional[str] = Query(default=None, max_length=128),
):
    return StreamingResponse(
        scheduler.push_hub.kindle_stream(since_hash=since),
        media_type="application/octet-stream",
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/live/events")
async def live_view_events():
    return StreamingResponse(
        scheduler.push_hub.sse_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store, no-cache, must-revalidate",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/kindle/next", response_model=RenderStatus)
async def kindle_next_page():
    return await scheduler.step_page(1)


@app.get("/api/kindle/prev", response_model=RenderStatus)
async def kindle_prev_page():
    return await scheduler.step_page(-1)


@app.get("/api/kindle/refresh", response_model=RenderStatus)
async def kindle_refresh():
    scheduler.clear_overlay()
    return await scheduler.render_now(
        page_id=scheduler.current_target_page_id(),
        advance_rotation=False,
    )


@app.get("/api/kindle/watchface", response_model=RenderStatus)
async def kindle_jump_watchface(
    slot: Optional[str] = Query(default=None, max_length=40),
):
    cfg = store.load()
    target_pid = (cfg.gestures.jump_page_targets or {}).get(slot or "") if slot else None
    return await scheduler.jump_watchface(target_page_id=target_pid or None)


@app.get("/api/kindle/scroll", response_model=RenderStatus)
async def kindle_scroll_widget(
    widget_id: str = Query(min_length=1, max_length=64),
    dir: str = Query(default="next", pattern="^(next|prev)$"),
):
    return await scheduler.scroll_widget(widget_id=widget_id, direction=dir)


class PreviewTapRequest(BaseModel):
    lx: int
    ly: int
    page_id: Optional[str] = None
    todo_hitboxes: Optional[list[dict]] = None


@app.get("/api/kindle/tap")
async def kindle_tap(
    x: int = Query(ge=0, le=2000),
    y: int = Query(ge=0, le=2000),
):
    return await scheduler.handle_tap(x, y)


@app.post("/api/preview/tap")
async def preview_tap(body: PreviewTapRequest):
    return await scheduler.handle_preview_tap(
        body.lx,
        body.ly,
        page_id=body.page_id,
        todo_hitboxes=body.todo_hitboxes,
    )


@app.post("/api/preview/clear-overlay")
async def preview_clear_overlay():
    scheduler.clear_overlay()
    return {"ok": True}


@app.get("/api/kindle/standby")
async def kindle_standby(
    state: str = Query(default="on", pattern="^(on|off)$"),
    fl: Optional[int] = Query(default=None, ge=0, le=24),
):
    return await scheduler.set_standby(state == "on", fl_intensity=fl)


@app.get("/api/kindle/battery-resume")
async def kindle_battery_resume():
    return await scheduler.handle_battery_resume()


@app.get("/api/kindle/gesture")
async def kindle_gesture_action(
    act: str = Query(min_length=1, max_length=40),
    slot: Optional[str] = Query(default=None, max_length=40),
):
    valid = {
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
    }
    if act not in valid:
        raise HTTPException(status_code=400, detail=f"Unsupported gesture action: {act}")
    return await scheduler.run_gesture_action(act, slot=slot)


class BatterySaveToggleRequest(BaseModel):
    enabled: bool


@app.post("/api/device/battery-save")
async def device_battery_save_toggle(body: BatterySaveToggleRequest):
    return await scheduler.set_battery_save_manual(body.enabled)


@app.get("/api/render-html/{page_id}", response_class=HTMLResponse)
async def render_html(
    page_id: str,
    device: str = Query(default="kindle", pattern="^(kindle|tablet)$"),
    device_id: Optional[str] = Query(default=None),
    vw: Optional[int] = Query(default=None, ge=320, le=3840),
    vh: Optional[int] = Query(default=None, ge=320, le=2160),
    mock: bool = Query(default=False),
    fresh: bool = Query(default=False),
    overlay: bool = Query(default=False),
    theme: Optional[str] = Query(default=None, pattern="^(light|dark)$"),
    orientation: Optional[str] = Query(default=None, pattern="^(portrait|landscape_cw|landscape_ccw)$"),
    color_eink: bool = Query(default=False),
):
    config = store.load()
    if device == "tablet":
        eff_cfg = _apply_tablet_device_overrides(config, device_id)
        eff_vw, eff_vh = _resolve_tablet_viewport(config, device_id, vw, vh)
        page = next((p for p in eff_cfg.tablet_pages if p.id == page_id), None)
        if page is None:
            raise HTTPException(status_code=404, detail=f"Tablet page '{page_id}' not found.")
        doc = await build_dashboard_html(
            eff_cfg,
            page,
            mode="tablet",
            offline_mock=mock,
            bypass_cache=fresh,
            theme_override=theme,
            viewport_width=eff_vw,
            viewport_height=eff_vh,
        )
        return HTMLResponse(content=doc)
    disp_updates: Dict[str, Any] = {}
    eff_color_eink = color_eink
    if device_id:
        eink_dev = next((d for d in config.devices if d.id == device_id and d.kind == "eink"), None)
        if eink_dev is not None:
            disp_updates["width"] = eink_dev.width
            disp_updates["height"] = eink_dev.height
            if not orientation:
                disp_updates["orientation"] = eink_dev.orientation
            if eink_dev.color_eink:
                eff_color_eink = True
    if orientation in ("portrait", "landscape_cw", "landscape_ccw"):
        disp_updates["orientation"] = orientation
    if disp_updates:
        config = config.model_copy(
            update={"display": config.display.model_copy(update=disp_updates)}
        )
    page = next((p for p in config.pages if p.id == page_id), None)
    if page is None:
        raise HTTPException(status_code=404, detail=f"Page '{page_id}' not found.")
    doc = await build_dashboard_html(
        config,
        page,
        mode="eink",
        offline_mock=mock,
        bypass_cache=fresh,
        scroll_offsets=scheduler.get_scroll_offsets(page.id),
        theme_override=theme,
        overlay=scheduler.get_active_overlay() if overlay else None,
        photo_offsets=scheduler.get_photo_offsets(page.id),
        quote_offsets=scheduler.get_quote_offsets(page.id),
        ai_offsets=scheduler.get_ai_offsets(page.id),
        challenge_revealed=scheduler.get_challenge_revealed(page.id),
        ha_pulses=scheduler.get_active_ha_pulses() if overlay else None,
        battery_save_stage=scheduler.get_battery_save_stage(),
        color_eink=eff_color_eink,
    )
    return HTMLResponse(content=doc)


class KioskHaToggleRequest(BaseModel):
    entity_id: str


class KioskInteractRequest(BaseModel):
    page_id: str
    widget_id: str
    item_index: int = 0
    fresh: bool = False


class KioskViewportReport(BaseModel):
    device_id: str
    vw: int = Field(ge=320, le=4096)
    vh: int = Field(ge=320, le=4096)
    dpr: float = Field(ge=0.5, le=4.0, default=1.0)
    orientation: Optional[str] = None


_DETECTED_VIEWPORTS: Dict[str, Dict[str, Any]] = {}


def _apply_tablet_device_overrides(config: DashboardConfig, device_id: Optional[str]) -> DashboardConfig:
    """Return a config view with tablet_display style/spacing overridden by the matched DeviceProfile.

    Preserves tablet_display.width/height as the canonical reference canvas so smaller/larger
    tablets (e.g. 1340x800 Lenovo Tab One vs 2000x1200 P11 Plus) scale proportionally via ui_scale.
    """
    if not device_id:
        return config
    dev = next((d for d in config.devices if d.id == device_id and d.kind == "tablet"), None)
    if dev is None:
        return config
    updates: Dict[str, Any] = {}
    if dev.theme and dev.theme != "auto":
        updates["theme"] = dev.theme
    if dev.padding_px is not None:
        updates["padding_px"] = dev.padding_px
    if dev.gap_px is not None:
        updates["gap_px"] = dev.gap_px
    if dev.idle_return_seconds is not None:
        updates["idle_return_seconds"] = dev.idle_return_seconds
    if not updates:
        return config
    return config.model_copy(update={"tablet_display": config.tablet_display.model_copy(update=updates)})


def _resolve_tablet_viewport(
    config: DashboardConfig,
    device_id: Optional[str],
    vw: Optional[int],
    vh: Optional[int],
) -> tuple[Optional[int], Optional[int]]:
    if vw and vh:
        return vw, vh
    if not device_id:
        return vw, vh
    dev = next((d for d in config.devices if d.id == device_id and d.kind == "tablet"), None)
    if dev is None:
        return vw, vh
    is_port = dev.orientation == "portrait"
    eff_w = min(dev.width, dev.height) if is_port else max(dev.width, dev.height)
    eff_h = max(dev.width, dev.height) if is_port else min(dev.width, dev.height)
    return eff_w, eff_h


@app.get("/api/devices/catalog")
async def get_device_catalog():
    return {"catalog": HARDWARE_CATALOG}


@app.get("/api/devices")
async def list_devices():
    config = store.load()
    out = []
    for d in config.devices:
        hw = get_hardware_profile(d.hardware_id)
        item = d.model_dump(mode="json")
        item["verified"] = bool(hw.get("verified", False))
        item["generic"] = bool(hw.get("generic", False))
        item["protocol"] = hw.get("protocol", "http_png")
        item["hardware_name"] = hw.get("name", d.hardware_id)
        item["kiosk_url"] = f"/{d.url_slug}/" if d.url_slug else f"/kiosk/?device={d.id}"
        item["custom_url"] = f"/{d.url_slug}/" if d.url_slug else ""
        item["render_png_url"] = f"/{d.url_slug}/render.png" if d.url_slug else f"/api/devices/{d.id}/render.png"
        item["meta_url"] = f"/{d.url_slug}/meta.json" if d.url_slug else f"/api/devices/{d.id}/meta.json"
        item["client_bundle_url"] = f"/api/devices/{d.id}/client-bundle.zip"
        item["ppi"] = hw.get("ppi", 212)
        if d.id in _PULL_TELEMETRY:
            item["telemetry"] = _PULL_TELEMETRY[d.id]
        if d.id in _DETECTED_VIEWPORTS:
            item["detected_viewport"] = _DETECTED_VIEWPORTS[d.id]
        out.append(item)
    return {"devices": out, "catalog": HARDWARE_CATALOG}


@app.get("/api/devices/{device_id}/meta.json")
async def device_meta(device_id: str, request: Request):
    _record_pull_telemetry(device_id, request)
    config = store.load()
    dev = next((d for d in config.devices if d.id == device_id), None)
    if dev is None:
        raise HTTPException(status_code=404, detail=f"Device '{device_id}' not found.")
    hw = get_hardware_profile(dev.hardware_id)
    src_pages = config.tablet_pages if dev.kind == "tablet" else config.pages
    assigned = [p for p in src_pages if p.enabled and (not dev.page_ids or p.id in dev.page_ids)] or [p for p in src_pages if p.enabled] or src_pages
    sf = float(getattr(dev, "scale_factor", None) or hw.get("scale_factor", 1.0) or 1.0)
    return {
        "device_id": dev.id,
        "name": dev.name,
        "kind": dev.kind,
        "hardware_id": dev.hardware_id,
        "verified": bool(hw.get("verified", False)),
        "width": dev.width,
        "height": dev.height,
        "ppi": hw.get("ppi", 212),
        "scale_factor": sf,
        "orientation": dev.orientation,
        "color_eink": dev.color_eink,
        "eink_webview": dev.eink_webview,
        "page_transition": dev.page_transition,
        "page_count": len(assigned),
        "pages": [{"id": p.id, "name": p.name} for p in assigned],
        "telemetry": _PULL_TELEMETRY.get(dev.id),
    }


@app.get("/api/devices/{device_id}/render.png")
async def device_render_png(device_id: str, request: Request, page_id: Optional[str] = Query(None)):
    """Render a device-specific E-Ink PNG (monochrome or Kaleido 3 color) at the device's native resolution."""
    from io import BytesIO
    from .renderer import _render_url_to_pil

    _record_pull_telemetry(device_id, request)
    config = store.load()
    dev = next((d for d in config.devices if d.id == device_id), None)
    if dev is None:
        raise HTTPException(status_code=404, detail=f"Device '{device_id}' not found.")
    hw = get_hardware_profile(dev.hardware_id)
    sf = max(0.5, min(3.0, float(getattr(dev, "scale_factor", None) or hw.get("scale_factor", 1.0) or 1.0)))
    src_pages = config.tablet_pages if dev.kind == "tablet" else config.pages
    pool = [p for p in src_pages if p.enabled and (not dev.page_ids or p.id in dev.page_ids)] or src_pages
    if not pool:
        raise HTTPException(status_code=404, detail="No pages configured for this device.")
    target = next((p for p in pool if p.id == page_id), None) if page_id else pool[0]
    if target is None:
        target = pool[0]
    if dev.kind == "eink" and dev.id == "default-eink" and not page_id:
        png_path = get_output_dir() / "clere.png"
        if png_path.exists():
            return FileResponse(png_path, media_type="image/png", headers={"Cache-Control": "no-store"})
    # Live warm-CDP render using logical HiDPI viewport + deviceScaleFactor
    log_w = max(320, int(round(dev.width / sf)))
    log_h = max(320, int(round(dev.height / sf)))
    color_q = "&color_eink=1" if (dev.kind == "eink" and dev.color_eink) else ""
    url = f"http://127.0.0.1:8087/api/render-html/{target.id}?fresh=0&overlay=0&vw={log_w}&vh={log_h}{color_q}"
    if dev.kind == "tablet":
        url = f"http://127.0.0.1:8087/api/kiosk/render/{target.id}?vw={log_w}&vh={log_h}"
    img = await _render_url_to_pil(url, dev.width, dev.height, scale_factor=sf)
    if dev.kind == "eink" and not dev.color_eink:
        img = img.convert("L")
    elif dev.kind == "eink" and dev.color_eink:
        from PIL import ImageEnhance
        img = img.convert("RGB")
        # Kaleido 3 / Spectra 6 panels mute pastel saturation; boost 1.35x for crisp color legibility
        img = ImageEnhance.Color(img).enhance(1.35)
        img = ImageEnhance.Contrast(img).enhance(1.12)
    else:
        img = img.convert("RGB")
    buf = BytesIO()
    img.save(buf, format="PNG", optimize=True)
    buf.seek(0)
    return StreamingResponse(buf, media_type="image/png", headers={"Cache-Control": "no-store"})


@app.get("/api/devices/{device_id}/client-bundle.zip")
async def device_client_bundle(device_id: str, request: Request):
    """Download a pre-configured E-Ink client bundle (.zip) with config.env ready to unzip."""
    config = store.load()
    dev = next((d for d in config.devices if d.id == device_id), None)
    if dev is None:
        raise HTTPException(status_code=404, detail=f"Device '{device_id}' not found.")
    repo_root = Path(__file__).resolve().parents[2]
    is_kobo = "kobo" in (dev.hardware_id or "").lower()
    src_dir = repo_root / ("clients/kobo" if is_kobo else "kindle-client")
    server_url = str(request.base_url).rstrip("/")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if src_dir.exists():
            for fp in sorted(src_dir.rglob("*")):
                if fp.is_file() and ".DS_Store" not in fp.name and not fp.name.endswith(".o"):
                    rel = fp.relative_to(src_dir)
                    zf.write(fp, arcname=f"dashboard-client/{rel}")
        cfg_env = (
            f"# Auto-generated by Clere for {dev.name} ({dev.id})\n"
            f"SERVER_URL=\"{server_url}\"\n"
            f"DEVICE_ID=\"{dev.id}\"\n"
            f"IMAGE_URL=\"{server_url}/api/devices/{dev.id}/render.png\"\n"
            f"META_URL=\"{server_url}/api/devices/{dev.id}/meta.json\"\n"
        )
        zf.writestr("dashboard-client/config.env", cfg_env)
    buf.seek(0)
    safe_id = "".join(c if c.isalnum() or c in "-_" else "_" for c in dev.id)
    return StreamingResponse(
        buf,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="dashboard-client-{safe_id}.zip"',
            "Cache-Control": "no-store",
        },
    )


@app.get("/api/kiosk/pages")
async def kiosk_pages(device: Optional[str] = Query(None)):
    import hashlib
    import json

    config = store.load()
    tz = ZoneInfo(config.schedule.timezone or "America/New_York")
    hr = datetime.now(tz).hour
    dev = next((d for d in config.devices if d.id == device), None) if device else None
    all_enabled = [p for p in config.tablet_pages if p.enabled] or config.tablet_pages
    if dev is not None and dev.page_ids:
        enabled = [p for p in all_enabled if p.id in dev.page_ids] or all_enabled
    else:
        enabled = all_enabled
    active_id = enabled[0].id if enabled else None
    for p in enabled:
        s, e = p.schedule.start_hour, p.schedule.end_hour
        if (s < e and s <= hr < e) or (s > e and (hr >= s or hr < e)) or (s == 0 and e == 24):
            active_id = p.id
            break
    td_dump = config.tablet_display.model_dump(mode="json")
    if dev is not None:
        is_port = dev.orientation == "portrait"
        eff_w = min(dev.width, dev.height) if is_port else max(dev.width, dev.height)
        eff_h = max(dev.width, dev.height) if is_port else min(dev.width, dev.height)
        td_dump["width"] = eff_w
        td_dump["height"] = eff_h
        td_dump["orientation"] = dev.orientation
        td_dump["scale_factor"] = float(dev.scale_factor or 1.0)
        if dev.theme and dev.theme != "auto":
            td_dump["theme"] = dev.theme
        if dev.padding_px is not None:
            td_dump["padding_px"] = dev.padding_px
        if dev.gap_px is not None:
            td_dump["gap_px"] = dev.gap_px
        if dev.idle_return_seconds is not None:
            td_dump["idle_return_seconds"] = dev.idle_return_seconds
        td_dump["eink_webview"] = bool(dev.eink_webview)
        td_dump["device_id"] = dev.id
        td_dump["device_name"] = dev.name
    shared_ctx = {
        "display": td_dump,
        "location": config.location.model_dump(mode="json"),
        "tz": config.schedule.timezone,
    }
    pages_out = []
    for p in enabled:
        p_dump = p.model_dump(mode="json")
        p_hash = hashlib.sha1(
            json.dumps({"shared": shared_ctx, "page": p_dump}, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()[:16]
        pages_out.append(
            {
                "id": p.id,
                "name": p.name,
                "theme": p.theme,
                "schedule": p.schedule.model_dump(mode="json"),
                "hash": p_hash,
            }
        )
    config_ver = hashlib.sha1(
        "|".join(f"{x['id']}:{x['hash']}" for x in pages_out).encode("utf-8")
    ).hexdigest()[:16]
    return {
        "config_ver": config_ver,
        "active_page_id": active_id,
        "display": td_dump,
        "pages": pages_out,
    }


@app.post("/api/kiosk/report-viewport")
async def kiosk_report_viewport(body: KioskViewportReport):
    dev_id = (body.device_id or "").strip() or "default-tablet"
    orient = body.orientation or ("portrait" if body.vh > body.vw else "landscape_cw")
    _DETECTED_VIEWPORTS[dev_id] = {
        "width": int(body.vw),
        "height": int(body.vh),
        "dpr": round(float(body.dpr or 1.0), 2),
        "orientation": orient,
        "reported_at": datetime.now(ZoneInfo("UTC")).isoformat(),
    }
    return {"ok": True, "device_id": dev_id, "detected_viewport": _DETECTED_VIEWPORTS[dev_id]}


@app.get("/api/kiosk/render/{page_id}", response_class=HTMLResponse)
async def kiosk_render(
    page_id: str,
    device: Optional[str] = Query(default=None),
    fresh: bool = Query(default=False),
    mock: bool = Query(default=False),
    vw: Optional[int] = Query(default=None, ge=320, le=3840),
    vh: Optional[int] = Query(default=None, ge=320, le=2160),
    dpr: float = Query(default=1.0, ge=1.0, le=3.0),
):
    raw_cfg = store.load()
    config = _apply_tablet_device_overrides(raw_cfg, device)
    eff_vw, eff_vh = _resolve_tablet_viewport(raw_cfg, device, vw, vh)
    page = next((p for p in config.tablet_pages if p.id == page_id), None)
    if page is None:
        raise HTTPException(status_code=404, detail=f"Tablet page '{page_id}' not found.")
    doc = await build_dashboard_html(
        config,
        page,
        mode="tablet",
        offline_mock=mock,
        bypass_cache=fresh,
        viewport_width=eff_vw,
        viewport_height=eff_vh,
        dpr=dpr,
        device_id=device,
    )
    return HTMLResponse(
        content=doc,
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@app.get("/api/kiosk/widgets/{page_id}")
async def kiosk_widget_updates(
    page_id: str,
    device: Optional[str] = Query(default=None),
    fresh: bool = Query(default=False),
    mock: bool = Query(default=False),
    vw: Optional[int] = Query(default=None, ge=320, le=3840),
    vh: Optional[int] = Query(default=None, ge=320, le=2160),
    dpr: float = Query(default=1.0, ge=1.0, le=3.0),
):
    raw_cfg = store.load()
    config = _apply_tablet_device_overrides(raw_cfg, device)
    eff_vw, eff_vh = _resolve_tablet_viewport(raw_cfg, device, vw, vh)
    page = next((p for p in config.tablet_pages if p.id == page_id), None)
    if page is None:
        raise HTTPException(status_code=404, detail=f"Tablet page '{page_id}' not found.")
    payload = await build_tablet_widget_updates(
        config,
        page,
        offline_mock=mock,
        bypass_cache=fresh,
        viewport_width=eff_vw,
        viewport_height=eff_vh,
        dpr=dpr,
        device_id=device,
    )
    return JSONResponse(
        content=payload,
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@app.get("/api/kiosk/video/{video_id}")
async def kiosk_video_stream(video_id: str):
    path = video_store.get_video_path(video_id)
    if path is None:
        raise HTTPException(status_code=404, detail="Video wallpaper not found.")
    media_type = "video/webm" if path.suffix.lower() == ".webm" else "video/mp4"
    return FileResponse(
        path,
        media_type=media_type,
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/api/kiosk/video/{video_id}/poster")
async def kiosk_video_poster(video_id: str):
    path = video_store.get_poster_path(video_id)
    if path is None:
        raise HTTPException(status_code=404, detail="Video poster not found.")
    media_type = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    return FileResponse(
        path,
        media_type=media_type,
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/api/media/videos")
async def list_media_videos():
    return {"videos": video_store.list_videos()}


@app.post("/api/media/videos")
async def upload_media_video(file: UploadFile = File(...)):
    raw = await file.read()
    if len(raw) > 200 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Video exceeds 200 MB limit.")
    entry = await asyncio.to_thread(video_store.save_video, raw, file.filename or "wallpaper.mp4")
    return {"video": entry}


@app.delete("/api/media/videos/{video_id}")
async def delete_media_video(video_id: str):
    if not video_store.delete_video(video_id):
        raise HTTPException(status_code=404, detail="Video not found.")
    return {"ok": True}


class KioskHaControlRequest(BaseModel):
    entity_id: str
    action: str = "toggle"
    brightness_pct: Optional[int] = None
    rgb_color: Optional[list[int]] = None
    color_temp_kelvin: Optional[int] = None
    percentage: Optional[int] = None
    position: Optional[int] = None


def _find_tablet_ha_widget(config, eid: str):
    for pg in config.tablet_pages:
        for w in pg.widgets:
            if w.type != "home_assistant":
                continue
            for ent in (w.settings.get("entities") or []):
                ent_id = ent.get("entity_id") if isinstance(ent, dict) else str(ent)
                if ent_id == eid:
                    return w
    return None


@app.post("/api/kiosk/ha/toggle")
async def kiosk_ha_toggle(body: KioskHaToggleRequest):
    config = store.load()
    eid = (body.entity_id or "").strip()
    allowed_widget = _find_tablet_ha_widget(config, eid)
    if allowed_widget is None:
        raise HTTPException(status_code=403, detail=f"Entity '{eid}' is not configured on any tablet page.")
    ok, updated = await control_home_assistant_entity(
        allowed_widget.settings, eid, {"action": "toggle"}, global_ha=config.home_assistant
    )
    if ok:
        invalidate_widget_cache({"home_assistant"})
    return {"ok": ok, "entity_id": eid, "entity": updated}


@app.post("/api/kiosk/ha/control")
async def kiosk_ha_control(body: KioskHaControlRequest):
    config = store.load()
    eid = (body.entity_id or "").strip()
    allowed_widget = _find_tablet_ha_widget(config, eid)
    if allowed_widget is None:
        raise HTTPException(status_code=403, detail=f"Entity '{eid}' is not configured on any tablet page.")
    ok, updated = await control_home_assistant_entity(
        allowed_widget.settings,
        eid,
        body.model_dump(exclude_none=True),
        global_ha=config.home_assistant,
    )
    if ok:
        invalidate_widget_cache({"home_assistant"})
    return {"ok": ok, "entity_id": eid, "entity": updated}


@app.get("/api/kiosk/ha/states")
async def kiosk_ha_states(ids: str = Query("")):
    config = store.load()
    allowed: set[str] = set()
    for pg in config.tablet_pages:
        for w in pg.widgets:
            if w.type != "home_assistant":
                continue
            for ent in (w.settings.get("entities") or []):
                ent_id = ent.get("entity_id") if isinstance(ent, dict) else str(ent)
                if ent_id:
                    allowed.add(ent_id)
    req_ids = [s.strip() for s in ids.split(",") if s.strip() and s.strip() in allowed]
    if not req_ids:
        return {"ok": True, "entities": {}}
    states = await fetch_ha_states_batch(req_ids, global_ha=config.home_assistant)
    return {"ok": True, "entities": states}


class HuePairRequest(BaseModel):
    ip: str
    device_name: str = "dashboard_studio#server"


class HueTestRequest(BaseModel):
    ip: str
    app_key: str


class KioskHueToggleRequest(BaseModel):
    item_id: str


class KioskHueControlRequest(BaseModel):
    item_id: str
    action: str = "toggle"
    brightness_pct: Optional[int] = None
    rgb_color: Optional[list[int]] = None
    color_temp_kelvin: Optional[int] = None
    scene_id: Optional[str] = None
    on: Optional[bool] = None


def _find_tablet_hue_widget(config, item_id: str):
    bid, kind, _rid = parse_hue_item_id(item_id)
    bridge_widget = None
    for pg in config.tablet_pages:
        for w in pg.widgets:
            if w.type != "philips_hue":
                continue
            for it in (w.settings.get("items") or []):
                iid = it.get("item_id") if isinstance(it, dict) else str(it)
                if iid == item_id:
                    return w
                # Also allow controlling individual lights/plugs on a bridge that has a configured room/zone/master
                if kind in ("light", "plug") and bid:
                    it_bid, it_kind, _ = parse_hue_item_id(iid)
                    if it_bid == bid and it_kind in ("room", "zone", "master"):
                        bridge_widget = w
    return bridge_widget


@app.get("/api/kiosk/hue/detail")
async def kiosk_hue_detail(item_id: str = Query("")):
    config = store.load()
    iid = (item_id or "").strip()
    if _find_tablet_hue_widget(config, iid) is None:
        raise HTTPException(status_code=403, detail=f"Hue item '{iid}' is not configured on any tablet page.")
    detail = await fetch_hue_item_detail(
        iid,
        global_hue=config.philips_hue,
        global_location=config.location,
    )
    if detail is None:
        raise HTTPException(status_code=404, detail="Hue control not found.")
    return {"ok": True, "item": detail}


@app.post("/api/hue/pair")
async def api_hue_pair(body: HuePairRequest):
    return await pair_hue_bridge(body.ip, device_name=body.device_name)


@app.post("/api/hue/test")
async def api_hue_test(body: HueTestRequest):
    return await test_hue_bridge(body.ip, body.app_key)


@app.get("/api/hue/resources")
async def api_hue_resources(q: str = Query(""), bridge_id: str = Query("")):
    config = store.load()
    return await list_hue_resources(
        config.philips_hue.bridges,
        query=q,
        bridge_id=bridge_id,
        units=config.location.units,
    )


@app.post("/api/kiosk/hue/toggle")
async def kiosk_hue_toggle(body: KioskHueToggleRequest):
    config = store.load()
    iid = (body.item_id or "").strip()
    if _find_tablet_hue_widget(config, iid) is None:
        raise HTTPException(status_code=403, detail=f"Hue item '{iid}' is not configured on any tablet page.")
    ok, updated = await control_hue_resource(
        iid,
        {"action": "toggle"},
        global_hue=config.philips_hue,
        global_location=config.location,
    )
    if ok:
        invalidate_widget_cache({"philips_hue"})
    return {"ok": ok, "item_id": iid, "item": updated}


@app.post("/api/kiosk/hue/control")
async def kiosk_hue_control(body: KioskHueControlRequest):
    config = store.load()
    iid = (body.item_id or "").strip()
    if _find_tablet_hue_widget(config, iid) is None:
        raise HTTPException(status_code=403, detail=f"Hue item '{iid}' is not configured on any tablet page.")
    ok, updated = await control_hue_resource(
        iid,
        body.model_dump(exclude_none=True),
        global_hue=config.philips_hue,
        global_location=config.location,
    )
    if ok:
        invalidate_widget_cache({"philips_hue"})
    return {"ok": ok, "item_id": iid, "item": updated}


@app.get("/api/kiosk/hue/states")
async def kiosk_hue_states(ids: str = Query("")):
    config = store.load()
    allowed: set[str] = set()
    for pg in config.tablet_pages:
        for w in pg.widgets:
            if w.type != "philips_hue":
                continue
            for it in (w.settings.get("items") or []):
                iid = it.get("item_id") if isinstance(it, dict) else str(it)
                if iid:
                    allowed.add(iid)
    req_ids = [s.strip() for s in ids.split(",") if s.strip() and s.strip() in allowed]
    if not req_ids:
        return {"ok": True, "items": {}}
    states = await fetch_hue_states_batch(
        req_ids,
        global_hue=config.philips_hue,
        global_location=config.location,
    )
    return {"ok": True, "items": states}


@app.post("/api/kiosk/interact")
async def kiosk_interact(body: KioskInteractRequest):
    config = store.load()
    page = next((p for p in config.tablet_pages if p.id == body.page_id), None)
    widget = next((w for w in page.widgets if w.id == body.widget_id), None) if page is not None else None
    if widget is None:
        for tp in config.tablet_pages:
            hit = next((w for w in tp.widgets if w.id == body.widget_id), None)
            if hit is not None:
                page = tp
                widget = hit
                break
    if page is None:
        raise HTTPException(status_code=404, detail=f"Tablet page '{body.page_id}' not found.")
    if widget is None:
        raise HTTPException(status_code=404, detail=f"Widget '{body.widget_id}' not found.")

    tz_name = config.schedule.timezone or "America/New_York"
    wtype = widget.type

    # 1. Local To-Do toggle in place
    if wtype == "todos" and str(widget.settings.get("source", "local")).lower() == "local":
        items = widget.settings.get("items") or []
        idx = max(0, int(body.item_index))
        if idx < len(items) and isinstance(items[idx], dict):
            items[idx]["done"] = not bool(items[idx].get("done"))
            store.save(config)
            invalidate_widget_cache({"todos"})
            return {"type": "refresh", "ok": True}

    # 2a. Sun / Moon / AQI -> dedicated Sky, Solar Arc, Lunar Cycle & Air Quality modal
    if wtype == "sun_moon_aqi":
        eff_settings = dict(widget.settings)
        if eff_settings.get("use_global_location", True) and config.location:
            eff_settings["location_name"] = config.location.location_name
            eff_settings["latitude"] = config.location.latitude
            eff_settings["longitude"] = config.location.longitude
        return await fetch_sky_detail(eff_settings, tz_name=tz_name)

    # 2b. Weather / Hourly Weather -> rich 7-day + hourly detail modal
    if wtype in ("weather", "hourly_weather"):
        w_wx = widget.model_copy(deep=True)
        w_wx.type = "weather"
        w_wx.settings["forecast_days"] = 7
        w_hr = widget.model_copy(deep=True)
        w_hr.type = "hourly_weather"
        w_hr.settings["hours"] = 24
        wx_data, hr_data = await asyncio.gather(
            _fetch_widget_data(
                w_wx, tz_name, bypass_cache=body.fresh,
                global_location=config.location, global_ha=config.home_assistant, config=config,
            ),
            _fetch_widget_data(
                w_hr, tz_name, bypass_cache=body.fresh,
                global_location=config.location, global_ha=config.home_assistant, config=config,
            ),
        )
        raw_loc = str(wx_data.get("location") or config.location.location_name or "").strip()
        if not raw_loc or raw_loc.upper() in ("US", "USA"):
            raw_loc = "Weather Forecast"
        return {
            "type": "weather_detail",
            "title": raw_loc,
            "current": {
                "temp": wx_data.get("temp"),
                "feels_like": wx_data.get("feels_like"),
                "condition": wx_data.get("condition"),
                "icon": wx_data.get("icon", "cloud"),
                "humidity": wx_data.get("humidity"),
                "wind": wx_data.get("wind"),
                "wind_sym": wx_data.get("wind_sym", "mph"),
                "unit_sym": wx_data.get("unit_sym", "°F"),
            },
            "daily": wx_data.get("forecast") or [],
            "hourly": (hr_data.get("points") or hr_data.get("hours") or [])[:16],
        }

    # 3. News / RSS -> Article reader modal
    if wtype == "feeds":
        w_feed = widget.model_copy(deep=True)
        w_feed.settings["show_summary"] = True
        data = await _fetch_widget_data(
            w_feed, tz_name, bypass_cache=body.fresh,
            global_location=config.location, global_ha=config.home_assistant, config=config,
        )
        items = data.get("items") or []
        if not items:
            return {"type": "none"}
        idx = max(0, min(len(items) - 1, int(body.item_index)))
        it = items[idx]
        from .fetchers.extras import generate_qrcode_svg

        def _qr_for(u: str) -> str:
            if not u:
                return ""
            try:
                return str(generate_qrcode_svg({"mode": "url", "text": u}).get("svg") or "")
            except Exception:
                return ""

        return {
            "type": "article",
            "title": it.get("title") or "Headline",
            "source": it.get("source") or "",
            "published": it.get("published") or it.get("age") or "",
            "summary": it.get("summary") or it.get("description") or "",
            "url": it.get("link") or it.get("url") or "",
            "qr_svg": _qr_for(it.get("link") or it.get("url") or ""),
            "ai_enabled": is_ai_configured(config.ai),
            "all_items": [
                {
                    "title": x.get("title") or "",
                    "source": x.get("source") or "",
                    "summary": x.get("summary") or x.get("description") or "",
                    "url": x.get("link") or x.get("url") or "",
                    "qr_svg": _qr_for(x.get("link") or x.get("url") or ""),
                }
                for x in items[:12]
            ],
            "active_index": idx,
        }

    # 3b. Local Events -> Event detail modal with QR handoff
    if wtype == "local_events":
        data = await _fetch_widget_data(
            widget, tz_name, bypass_cache=body.fresh,
            global_location=config.location, global_ha=config.home_assistant, config=config,
        )
        events = data.get("events") or []
        if not events:
            return {"type": "none"}
        idx = max(0, min(len(events) - 1, int(body.item_index)))
        from .fetchers.extras import generate_qrcode_svg

        def _ev_qr(u: str) -> str:
            if not u:
                return ""
            try:
                return str(generate_qrcode_svg({"mode": "url", "text": u}).get("svg") or "")
            except Exception:
                return ""

        return {
            "type": "local_event",
            "location": data.get("location") or "",
            "source_summary": data.get("source_summary") or "",
            "all_events": [
                {
                    "title": x.get("title") or "Event",
                    "date_label": x.get("date_label") or "Upcoming",
                    "time_label": x.get("time_label") or "",
                    "venue": x.get("full_venue") or x.get("venue") or "",
                    "category": x.get("category") or "",
                    "description": x.get("description") or "",
                    "url": x.get("url") or "",
                    "qr_svg": _ev_qr(x.get("url") or ""),
                }
                for x in events[:15]
            ],
            "active_index": idx,
        }

    # 4. Calendar -> Upcoming events detail modal
    if wtype in ("calendar", "mini_calendar"):
        data = await _fetch_widget_data(
            widget, tz_name, bypass_cache=body.fresh,
            global_location=config.location, global_ha=config.home_assistant, config=config,
        )
        return {
            "type": "calendar_detail",
            "title": widget.title or "Upcoming Schedule",
            "events": (data.get("events") or [])[:20],
        }

    # 5. Stocks -> Market quote detail modal
    if wtype == "stocks":
        data = await _fetch_widget_data(
            widget, tz_name, bypass_cache=body.fresh,
            global_location=config.location, global_ha=config.home_assistant, config=config,
        )
        quotes = data.get("quotes") or data.get("items") or []
        return {
            "type": "stock_detail",
            "title": widget.title or "Markets",
            "quotes": quotes,
            "ai_enabled": is_ai_configured(config.ai),
            "active_index": max(0, min(max(0, len(quotes) - 1), int(body.item_index))),
        }

    # 6. HA Camera -> Full-screen camera modal
    if wtype == "ha_camera":
        w_cam = widget.model_copy(deep=True)
        w_cam.settings["_color"] = True
        data = await _fetch_widget_data(
            w_cam, tz_name, bypass_cache=True,
            global_location=config.location, global_ha=config.home_assistant, config=config,
        )
        return {
            "type": "camera",
            "title": widget.title or data.get("friendly_name") or widget.settings.get("entity_id") or "Camera",
            "data_uri": data.get("data_uri") or "",
            "captured_at": data.get("captured_at") or "",
            "error": data.get("error"),
        }

    # 6b. Photo / Art -> Full-screen Lightbox modal
    if wtype == "photo":
        w_ph = widget.model_copy(deep=True)
        w_ph.settings["_color"] = True
        data = await _fetch_widget_data(
            w_ph, tz_name, bypass_cache=body.fresh,
            global_location=config.location, global_ha=config.home_assistant, config=config,
        )
        return {
            "type": "photo",
            "title": widget.title or "Artwork",
            "caption": data.get("caption") or "",
            "source": str(widget.settings.get("source") or "photo").replace("_", " ").title(),
            "data_uri": data.get("data_uri") or "",
            "error": data.get("error"),
        }

    # 7. Quote / AI Trivia / Riddle / Briefing -> Full text / Answer reveal modal
    if wtype in ("quote", "ai_briefing", "ai_prompt"):
        data = await _fetch_widget_data(
            widget, tz_name, bypass_cache=body.fresh,
            global_location=config.location, global_ha=config.home_assistant, config=config,
        )
        return {
            "type": "text_detail",
            "title": widget.title or ("Daily Briefing" if wtype == "ai_briefing" else "Details"),
            "subtitle": data.get("author") or data.get("category") or "",
            "body": data.get("text") or data.get("question") or data.get("briefing") or data.get("response") or "",
            "answer": data.get("answer") or "",
            "detail": data.get("detail") or "",
        }

    # 8. Kiosk Games -> Open nearly full-screen game modal
    if wtype == "kiosk_games":
        mode = str(widget.settings.get("mode", "hub") or "hub").lower()
        pinned = str(widget.settings.get("game", "wordle") or "wordle").lower()
        return {
            "type": "kiosk_games",
            "mode": mode,
            "game": pinned,
            "ai_enabled": is_ai_configured(config.ai),
        }

    return {"type": "none"}


class KioskGameHintRequest(BaseModel):
    game: str = "wordle"
    context: dict = {}
    use_ai: bool = True


@app.get("/api/kiosk/games/daily")
async def kiosk_games_daily(ai: bool = True, difficulty: str = "standard"):
    config = store.load()
    tz_name = config.schedule.timezone or "America/New_York"
    use_ai = bool(ai and is_ai_configured(config.ai))
    wordle, conn = await asyncio.gather(
        get_daily_wordle(config.ai, tz_name=tz_name, use_ai=use_ai),
        get_daily_connections(config.ai, tz_name=tz_name, fresh=False, use_ai=use_ai, difficulty=difficulty),
    )
    return {
        "ai_enabled": use_ai,
        "difficulty": difficulty,
        "wordle": wordle,
        "connections": conn,
    }


@app.get("/api/kiosk/games/connections")
async def kiosk_games_connections(fresh: bool = False, ai: bool = True, difficulty: str = "standard"):
    config = store.load()
    tz_name = config.schedule.timezone or "America/New_York"
    use_ai = bool(ai and is_ai_configured(config.ai))
    puzzle = await get_daily_connections(config.ai, tz_name=tz_name, fresh=fresh, use_ai=use_ai, difficulty=difficulty)
    return {
        "ai_enabled": use_ai,
        "difficulty": difficulty,
        "connections": puzzle,
    }


@app.post("/api/kiosk/games/hint")
async def kiosk_games_hint(body: KioskGameHintRequest):
    config = store.load()
    return await generate_game_hint(
        config.ai,
        game=body.game,
        context=body.context or {},
        use_ai=bool(body.use_ai),
    )


@app.get("/api/kiosk/games/brick-level")
async def kiosk_games_brick_level(level: int = 1, ai: bool = True):
    config = store.load()
    use_ai = bool(ai and is_ai_configured(config.ai))
    return await get_brick_breaker_level(config.ai, level=level, use_ai=use_ai)


@app.get("/api/kiosk/games/wordle-check")
async def kiosk_games_wordle_check(word: str = ""):
    return {"valid": is_valid_wordle_guess(word)}


class KioskAiTldrRequest(BaseModel):
    kind: str = "article"
    title: str = ""
    url: str = ""
    summary: str = ""
    symbol: str = ""


@app.post("/api/kiosk/ai-tldr")
async def kiosk_ai_tldr(body: KioskAiTldrRequest):
    config = store.load()
    if not is_ai_configured(config.ai):
        return {"bullets": [], "error": ""}
    if body.kind == "stock" and body.symbol.strip():
        sym = body.symbol.strip().upper()
        tz_name = config.schedule.timezone or "America/New_York"
        det, news = await asyncio.gather(
            fetch_stock_detail(sym, range_key="1d", tz_name=tz_name),
            fetch_stock_news(sym, limit=5),
        )
        return await summarize_stock_brief(
            config.ai,
            symbol=sym,
            name=str(det.get("name") or sym),
            price=float(det.get("price") or 0.0),
            pct=float(det.get("pct") or 0.0),
            delta=float(det.get("delta") or 0.0),
            prev_close=det.get("prev_close"),
            day_low=det.get("day_low"),
            day_high=det.get("day_high"),
            low_52w=det.get("low_52w"),
            high_52w=det.get("high_52w"),
            volume=det.get("volume"),
            news=news,
        )
    return await summarize_news_article(
        config.ai,
        title=body.title or "Article",
        url=body.url or "",
        fallback_summary=body.summary or "",
    )


@app.get("/api/preview.png")
async def preview_png():
    png_path = get_output_dir() / "clere.png"
    if not png_path.exists():
        raise HTTPException(status_code=404, detail="No rendered image yet. Click Render Now.")
    return FileResponse(
        png_path,
        media_type="image/png",
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@app.get("/api/geocode")
async def api_geocode(q: str = Query(min_length=2, max_length=100)):
    try:
        return {"results": await geocode_city(q)}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Geocoding failed: {exc}")


@app.get("/api/reverse-geocode")
async def api_reverse_geocode(
    lat: float = Query(ge=-90.0, le=90.0),
    lon: float = Query(ge=-180.0, le=180.0),
):
    name = await reverse_geocode(lat, lon)
    return {"name": name, "latitude": lat, "longitude": lon}


class HaTestRequest(BaseModel):
    url: Optional[str] = None
    token: Optional[str] = None


@app.get("/api/ha/entities")
async def api_ha_entities(q: str = Query(default="", max_length=100)):
    config = store.load()
    return await list_home_assistant_entities(config.home_assistant.url, config.home_assistant.token, query=q)


class AiTestRequest(BaseModel):
    provider: Optional[str] = None
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    text_model: Optional[str] = None


class AiModelsRequest(BaseModel):
    provider: Optional[str] = None
    api_key: Optional[str] = None
    base_url: Optional[str] = None


@app.get("/api/ai/status")
async def api_ai_status():
    config = store.load()
    return get_ai_status(config.ai)


@app.post("/api/ai/models")
async def api_ai_models(body: AiModelsRequest):
    config = store.load()
    prov = (body.provider or config.ai.provider or "gemini").strip()
    key = (body.api_key if body.api_key is not None else (config.ai.api_key or "")).strip()
    burl = (body.base_url if body.base_url is not None else (config.ai.base_url or "")).strip()
    return await list_provider_models(prov, key, burl)


@app.post("/api/ai/test")
async def api_ai_test(body: AiTestRequest):
    config = store.load()
    prov = (body.provider or config.ai.provider or "gemini").strip()
    key = (body.api_key if body.api_key is not None else (config.ai.api_key or "")).strip()
    burl = (body.base_url if body.base_url is not None else (config.ai.base_url or "")).strip()
    model = (body.text_model or config.ai.text_model or "gemini-3.5-flash-lite").strip()
    return await test_gemini_connection(key, model, provider=prov, base_url=burl)


class AiArtRequest(BaseModel):
    page_id: str
    widget_id: Optional[str] = None


@app.post("/api/ai/generate-art")
async def api_ai_generate_art(body: AiArtRequest):
    config = store.load()
    page = next((p for p in config.pages if p.id == body.page_id), None)
    if page is None:
        raise HTTPException(status_code=404, detail="Page not found.")
    tz_name = config.schedule.timezone or "America/New_York"
    is_land = config.display.orientation in ("landscape_cw", "landscape_ccw")
    full_w = config.display.height if is_land else config.display.width
    full_h = config.display.width if is_land else config.display.height

    async def _wx_summary() -> str:
        loc = config.location
        try:
            wx = await fetch_weather(
                {
                    "provider": "open-meteo",
                    "location_name": loc.location_name,
                    "latitude": loc.latitude,
                    "longitude": loc.longitude,
                    "units": loc.units,
                    "forecast_days": 1,
                },
                tz_name=tz_name,
            )
            if not wx.get("error"):
                return f"{wx.get('temp')}{wx.get('unit_sym')} {wx.get('condition')} in {wx.get('location')}"
        except Exception:
            pass
        return ""

    if body.widget_id:
        w = next((item for item in page.widgets if item.id == body.widget_id), None)
        if w is None:
            raise HTTPException(status_code=404, detail="Widget not found.")
        kind = str(w.settings.get("source", "ai_art") or "ai_art")
        prompt = str(w.settings.get("ai_prompt", "") or "")
        _, _, wp, hp = widget_rect_pct(w)
        eff_cw = max(1, round(wp / 100.0 * 12))
        eff_ch = max(1, round(hp / 100.0 * 16))
        ar = "16:9" if eff_cw > eff_ch * 1.25 else ("3:4" if eff_ch > eff_cw * 1.1 else "1:1")
        w_px = min(758, max(240, int(eff_cw * 72)))
        h_px = min(1024, max(200, int(eff_ch * 72)))
        dither = bool(w.settings.get("dither", True))
    else:
        kind = str(page.background.kind)
        prompt = str(page.background.ai_prompt or "")
        ar = "4:3" if full_w > full_h else "3:4"
        w_px, h_px = full_w, full_h
        dither = bool(page.background.dither)

    wx_ctx = await _wx_summary() if kind == "ai_weather_art" else ""

    async def _on_done() -> None:
        invalidate_widget_cache({"photo"})
        if scheduler.current_target_page_id() == page.id:
            await scheduler.render_now(page_id=page.id, advance_rotation=False, fresh=False, partial_refresh=True)

    return trigger_eink_art_job(
        config.ai,
        kind,
        prompt=prompt,
        weather_ctx=wx_ctx,
        aspect_ratio=ar,
        width=w_px,
        height=h_px,
        dither=dither,
        tz_name=tz_name,
        page_id=page.id,
        widget_id=body.widget_id,
        on_done=_on_done,
    )


@app.post("/api/ha/test")
async def api_ha_test(body: HaTestRequest):
    config = store.load()
    url = (body.url or config.home_assistant.url or os.environ.get("HOME_ASSISTANT_URL", "http://homeassistant.local:8123")).strip()
    token = (body.token if body.token is not None else config.home_assistant.token or "").strip()
    res = await list_home_assistant_entities(url, token, query="")
    return {"ok": res.get("ok", False), "total": res.get("total", 0), "error": res.get("error")}


@app.get("/api/media")
async def list_media():
    items = media_store.list_photos()
    return {
        "photos": [
            {**item, "url": f"./api/media/{item['id']}"}
            for item in items
        ]
    }


@app.post("/api/media/upload")
async def upload_media(files: list[UploadFile] = File(...)):
    saved = []
    for f in files:
        raw = await f.read()
        if not raw or len(raw) > 15 * 1024 * 1024:
            raise HTTPException(status_code=400, detail=f"File '{f.filename}' is empty or exceeds 15 MB.")
        try:
            entry = media_store.save_photo(raw, original_name=f.filename or "photo.png")
            saved.append({**entry, "url": f"./api/media/{entry['id']}"})
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Invalid image '{f.filename}': {exc}")
    return {"uploaded": saved}


@app.get("/api/media/{photo_id}")
async def get_media_file(photo_id: str):
    path = media_store.get_photo_path(photo_id)
    if not path:
        raise HTTPException(status_code=404, detail="Photo not found.")
    return FileResponse(path, media_type="image/png")


@app.delete("/api/media/{photo_id}")
async def delete_media_file(photo_id: str):
    if not media_store.delete_photo(photo_id):
        raise HTTPException(status_code=404, detail="Photo not found.")
    return {"deleted": photo_id}


@app.get("/api/device/status")
async def device_status():
    config = store.load()
    st = scheduler.get_status()
    res = await get_kindle_status(config.display.kindle_ip, server_hash=st.image_hash)
    await scheduler.ingest_kindle_telemetry(res)
    st = scheduler.get_status()
    res["battery_save_stage"] = st.battery_save_stage
    res["battery_save_manual"] = st.battery_save_manual
    return res


@app.get("/api/device/logs")
async def device_logs(lines: int = Query(default=30, ge=5, le=100)):
    config = store.load()
    try:
        return await get_kindle_logs(config.display.kindle_ip, lines=lines)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@app.post("/api/device/action")
async def device_action(body: DeviceActionRequest):
    config = store.load()
    try:
        if body.action == "refresh":
            await scheduler.render_now(page_id=body.page_id, advance_rotation=False)
        elif body.action == "frontlight" and body.value is not None:
            fl_val = max(0, min(24, int(body.value)))
            config.display.kindle_fl_intensity = fl_val
            store.save(config)
            override_cached_frontlight(config.display.kindle_ip, fl_val)
        result = await run_kindle_action(config.display.kindle_ip, body.action, value=body.value)
        if body.action == "frontlight" and body.value is not None:
            cur_id = scheduler.current_target_page_id()
            cur_page = next((p for p in config.pages if p.id == cur_id), None)
            if cur_page and scheduler._page_shows_frontlight(cur_page):
                await scheduler.render_now(
                    page_id=cur_page.id,
                    advance_rotation=False,
                    fresh=False,
                    partial_refresh=True,
                )
                await run_kindle_action(config.display.kindle_ip, "fast_refresh")
        st = scheduler.get_status()
        status = (
            await get_kindle_status(config.display.kindle_ip, server_hash=st.image_hash)
            if body.action != "reboot"
            else {"reachable": False, "ip": config.display.kindle_ip}
        )
        return {"result": result, "status": status}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


class TabletActionRequest(BaseModel):
    action: str
    params: Dict[str, Any] = Field(default_factory=dict)


class KioskTabletActionRequest(BaseModel):
    device_id: str = ""
    action: str
    package: str = ""


class TabletEnrollRequest(BaseModel):
    enroll_token: str
    device_name: str = ""
    device_model: str = ""
    screen_width: int = Field(default=1920, ge=320, le=4096)
    screen_height: int = Field(default=1200, ge=320, le=4096)
    orientation: str = "landscape_cw"
    is_device_owner: bool = False


@app.post("/api/tablet/enrollment-qr")
async def create_tablet_enrollment_qr(
    request: Request,
    server_url: str = Query(default=""),
    ttl_seconds: int = Query(default=900, ge=60, le=3600),
):
    import json as _json

    base_url = server_url.strip().rstrip("/") or str(request.base_url).rstrip("/")
    tok_info = enrollment_tokens.create(ttl_seconds=ttl_seconds, max_uses=5)
    payload = build_enrollment_qr_payload(base_url, tok_info["token"])
    qr_svg = render_qr_svg(_json.dumps(payload, separators=(",", ":")), scale=4)
    return {
        "server_url": base_url,
        "expires_in_seconds": tok_info["expires_in_seconds"],
        "expires_at": tok_info["expires_at"],
        "payload": payload,
        "qr_svg": qr_svg,
    }


@app.post("/api/tablet/enroll")
async def enroll_android_tablet(body: TabletEnrollRequest, request: Request):
    if not enrollment_tokens.consume(body.enroll_token):
        raise HTTPException(status_code=401, detail="Invalid or expired enrollment token.")

    config = store.load()
    raw_label = (body.device_name or body.device_model or "Android Tablet").strip()
    # Deduplicate repeated manufacturer prefix like "LENOVO Lenovo TB-J616F"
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


def _find_tablet_device(config: DashboardConfig, device_id: str):
    dev = next((d for d in config.devices if d.id == device_id and d.kind == "tablet"), None)
    if dev is None:
        raise HTTPException(status_code=404, detail=f"Tablet device '{device_id}' not found.")
    return dev


@app.websocket("/api/tablet/ws")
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
        # Push server hello + current declarative policy right after connect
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
                import json as _json
                try:
                    msg = _json.loads(raw_text)
                except Exception:
                    continue
                if isinstance(msg, dict):
                    await tablet_hub.handle_message(session, msg)
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        import logging as _logging
        _logging.getLogger("clere.tablet_hub").warning("Tablet WS error for %s: %s", dev.id, exc)
    finally:
        await tablet_hub.unregister(dev.id, session)


@app.websocket("/api/tablet/{device_id}/remote-ws")
async def tablet_remote_control_ws(
    websocket: WebSocket,
    device_id: str,
    fps: int = Query(default=12, ge=2, le=24),
    max_width: int = Query(default=960, ge=360, le=1600),
    quality: int = Query(default=70, ge=30, le=95),
):
    """Studio-to-Tablet live screen stream & interactive remote control WebSocket relay."""
    if not _check_studio_basic_auth(websocket.headers):
        await websocket.close(code=4401, reason="Authentication required")
        return
    if not _is_same_origin_request(websocket.headers):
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

    await websocket.accept()
    await tablet_hub.attach_remote_viewer(dev.id, websocket)
    stream_started = False
    try:
        st = tablet_hub.get_status(dev.id)
        await websocket.send_json({
            "type": "remote_ready",
            "device_id": dev.id,
            "accessibility_enabled": bool(st.get("accessibility_enabled", False)),
            "adb_accessibility_cmd": ADB_ACCESSIBILITY_CMD,
            "adb_project_media_cmd": ADB_PROJECT_MEDIA_CMD,
        })
        try:
            start_res = await tablet_hub.run_action(
                dev.id,
                "stream.start",
                {"fps": fps, "max_width": max_width, "quality": quality},
                timeout=15.0,
            )
            stream_started = True
            await websocket.send_json({"type": "stream_started", "result": start_res.get("result") or {}})
        except Exception as exc:
            await websocket.send_json({"type": "stream_error", "error": str(exc)})
            await websocket.close(code=1011, reason=str(exc)[:120])
            return

        while True:
            msg = await websocket.receive_json()
            if not isinstance(msg, dict):
                continue
            mtype = str(msg.get("type") or "").strip().lower()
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
            if mtype == "ping":
                await websocket.send_json({"type": "pong", "ts": msg.get("ts")})
                continue
            if mtype not in cmd_map:
                continue
            cmd, params = cmd_map[mtype]
            try:
                await tablet_hub.run_action(dev.id, cmd, params, timeout=5.0)
            except Exception as exc:
                await websocket.send_json({"type": "input_error", "cmd": cmd, "error": str(exc)})
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        import logging as _logging
        _logging.getLogger("clere.tablet_hub").warning("Remote viewer WS error for %s: %s", dev.id, exc)
    finally:
        was_active = await tablet_hub.detach_remote_viewer(dev.id, websocket)
        if (was_active or stream_started) and tablet_hub.is_connected(dev.id) and not tablet_hub.has_remote_viewer(dev.id):
            try:
                await tablet_hub.run_action(dev.id, "stream.stop", {}, timeout=5.0)
            except Exception:
                pass


@app.get("/api/tablet/{device_id}/status")
async def tablet_status(device_id: str):
    config = store.load()
    dev = _find_tablet_device(config, device_id)
    st = tablet_hub.get_status(dev.id)
    st["enabled"] = bool(dev.android_kiosk.enabled)
    st["has_token"] = bool(dev.android_kiosk.agent_token.strip())
    st["apk"] = get_apk_info()
    st["studio_auth_enabled"] = bool(os.environ.get("STUDIO_PASSWORD", "").strip())
    st["tls_pin_configured"] = bool(get_server_cert_sha256())
    st["adb_accessibility_cmd"] = ADB_ACCESSIBILITY_CMD
    st["adb_project_media_cmd"] = ADB_PROJECT_MEDIA_CMD
    return st


@app.get("/api/tablet/{device_id}/apps")
async def tablet_installed_apps(device_id: str, refresh: bool = Query(default=False)):
    config = store.load()
    dev = _find_tablet_device(config, device_id)
    apps = await tablet_hub.list_apps(dev.id, refresh=refresh)
    return {"device_id": dev.id, "connected": tablet_hub.is_connected(dev.id), "apps": apps}


@app.post("/api/tablet/{device_id}/action")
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


@app.get("/api/tablet/{device_id}/screenshot")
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


@app.post("/api/tablet/{device_id}/rotate-token")
async def tablet_rotate_token(device_id: str):
    config = store.load()
    dev = _find_tablet_device(config, device_id)
    dev.android_kiosk.enabled = True
    dev.android_kiosk.agent_token = generate_agent_token()
    store.save(config)
    return {"device_id": dev.id, "agent_token": dev.android_kiosk.agent_token}


@app.get("/api/tablet/{device_id}/provisioning")
async def tablet_provisioning(
    device_id: str,
    request: Request,
    server_url: str = Query(default=""),
    wifi_ssid: str = Query(default=""),
    wifi_password: str = Query(default=""),
    wifi_security: str = Query(default="WPA"),
):
    import json as _json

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
    pair_json = _json.dumps(pair_payload, separators=(",", ":"))
    zt_payload = build_zero_touch_qr_payload(
        base_url,
        dev,
        apk_info=apk_info,
        wifi_ssid=wifi_ssid,
        wifi_password=wifi_password,
        wifi_security=wifi_security,
    )
    zt_json = _json.dumps(zt_payload, separators=(",", ":"))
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


@app.get("/api/tablet/apk/info")
async def tablet_apk_info():
    return get_apk_info()


@app.get("/api/tablet/apk")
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


@app.post("/api/tablet/apk")
async def upload_tablet_apk(
    file: UploadFile = File(...),
    version_name: str = Form(default="1.0.0"),
    version_code: int = Form(default=1),
    cert_signature_checksum: str = Form(default=""),
):
    import json as _json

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
    apk_path.with_suffix(".apk.meta.json").write_text(_json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return get_apk_info()


@app.get("/api/tablet/app-apk/{apk_id}")
async def download_third_party_apk(apk_id: str):
    import re as _re

    clean_id = (apk_id or "").strip()
    if not _re.match(r"^[a-zA-Z0-9_-]{8,64}$", clean_id):
        raise HTTPException(status_code=400, detail="Invalid APK ID.")
    apk_path = get_apk_storage_dir() / "apps" / f"{clean_id}.apk"
    if not apk_path.is_file():
        raise HTTPException(status_code=404, detail="Uploaded app APK not found.")
    return FileResponse(
        apk_path,
        media_type="application/vnd.android.package-archive",
        filename=f"{clean_id}.apk",
    )


@app.post("/api/tablet/{device_id}/install-apk")
async def install_third_party_apk_on_tablet(
    device_id: str,
    file: UploadFile = File(...),
):
    import hashlib as _hashlib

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
    # Keep only the 5 most recent staged app APKs to avoid filling disk
    old_apks = sorted(apps_dir.glob("*.apk"), key=lambda p: p.stat().st_mtime)
    for old in old_apks[:-4]:
        old.unlink(missing_ok=True)

    apk_id = secrets.token_urlsafe(12)
    apk_path = apps_dir / f"{apk_id}.apk"
    apk_path.write_bytes(data)
    sha256_hex = _hashlib.sha256(data).hexdigest()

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


@app.post("/api/kiosk/tablet-action")
async def kiosk_tablet_action(body: KioskTabletActionRequest):
    """Safe kiosk-scoped action proxy for kiosk_launcher buttons when window.clereAndroid is absent."""
    config = store.load()
    dev = (
        next((d for d in config.devices if d.id == body.device_id and d.kind == "tablet"), None)
        if body.device_id
        else next((d for d in config.devices if d.kind == "tablet" and d.android_kiosk.enabled), None)
    )
    if dev is None or not dev.android_kiosk.enabled or not tablet_hub.is_connected(dev.id):
        raise HTTPException(status_code=404, detail="Android Kiosk agent not connected for this tablet.")

    act = (body.action or "").strip().lower()
    if act == "launch_app":
        pkg = (body.package or "").strip()
        if not pkg:
            raise HTTPException(status_code=400, detail="Missing Android package name.")
        # Restrict to packages configured in a kiosk_launcher widget or allowed_packages
        allowed = set(dev.android_kiosk.allowed_packages)
        for p in config.tablet_pages:
            for w in p.widgets:
                if w.type == "kiosk_launcher":
                    for it in (w.settings.get("items") or []):
                        if isinstance(it, dict) and it.get("package"):
                            allowed.add(str(it["package"]).strip())
        if pkg not in allowed:
            raise HTTPException(status_code=403, detail=f"Package '{pkg}' is not configured in any launcher or allowlist.")
        res = await tablet_hub.run_action(dev.id, "app.launch", {"package": pkg})
        return {"ok": True, "result": res}
    if act in ("screen_off", "screen.off"):
        res = await tablet_hub.run_action(dev.id, "screen.off", {})
        return {"ok": True, "result": res}
    if act in ("blackout", "blackout_on", "display.blackout"):
        res = await tablet_hub.run_action(dev.id, "display.blackout", {"enabled": True})
        return {"ok": True, "result": res}
    if act in ("reload", "browser.reload"):
        res = await tablet_hub.run_action(dev.id, "browser.reload", {})
        return {"ok": True, "result": res}
    raise HTTPException(status_code=400, detail=f"Unsupported kiosk tablet action: '{act}'.")


def _resolve_frontend_dir() -> Optional[Path]:
    raw = os.environ.get("DASHBOARD_FRONTEND_DIR", "").strip()
    if raw:
        p = Path(raw).resolve()
        if p.is_dir():
            return p
    return None


@app.get("/", include_in_schema=False)
async def serve_studio_index():
    fdir = _resolve_frontend_dir()
    if fdir and (fdir / "index.html").is_file():
        return FileResponse(fdir / "index.html")
    raise HTTPException(status_code=404, detail="Not Found")


@app.get("/kiosk", include_in_schema=False)
@app.get("/kiosk/", include_in_schema=False)
async def serve_kiosk_index():
    fdir = _resolve_frontend_dir()
    if fdir and (fdir / "kiosk.html").is_file():
        return FileResponse(fdir / "kiosk.html")
    raise HTTPException(status_code=404, detail="Not Found")


@app.get("/eink", include_in_schema=False)
@app.get("/eink/", include_in_schema=False)
async def serve_eink_index():
    fdir = _resolve_frontend_dir()
    if fdir and (fdir / "eink.html").is_file():
        return FileResponse(fdir / "eink.html")
    raise HTTPException(status_code=404, detail="Not Found")


@app.get("/kindle", include_in_schema=False)
@app.get("/kindle/", include_in_schema=False)
async def redirect_legacy_kindle_index():
    return RedirectResponse(url="/eink/", status_code=307)


def _serve_device_html(fdir: Path, filename: str, device_id: str) -> HTMLResponse:
    import json as _json

    target = fdir / filename
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Not Found")
    html_text = target.read_text(encoding="utf-8")
    inject = f"<script>window.__CLERE_DEVICE_ID__ = {_json.dumps(device_id)};</script>\n"
    if "</head>" in html_text:
        html_text = html_text.replace("</head>", f"  {inject}</head>", 1)
    else:
        html_text = inject + html_text
    return HTMLResponse(content=html_text)


@app.get("/{asset_path:path}", include_in_schema=False)
async def serve_frontend_asset(asset_path: str, request: Request):
    if asset_path.startswith("api/"):
        raise HTTPException(status_code=404, detail="Not Found")
    fdir = _resolve_frontend_dir()
    if not fdir:
        raise HTTPException(status_code=404, detail="Not Found")

    raw_clean = asset_path.lstrip("/")
    if raw_clean:
        seg, _, rest = raw_clean.partition("/")
        cfg = store.load()
        matched_dev = next((d for d in cfg.devices if d.enabled and d.url_slug and d.url_slug == seg.lower()), None)
        if matched_dev is not None:
            if not rest:
                if not asset_path.endswith("/"):
                    mount_pref = request.scope.get("clere_mount_prefix", "")
                    return RedirectResponse(url=f"{mount_pref}/{matched_dev.url_slug}/", status_code=307)
                use_kiosk = matched_dev.kind == "tablet" or bool(matched_dev.eink_webview)
                return _serve_device_html(fdir, "kiosk.html" if use_kiosk else "eink.html", matched_dev.id)
            if rest == "render.png":
                return await device_render_png(matched_dev.id, request)
            if rest == "meta.json":
                return await device_meta(matched_dev.id, request)
            raw_clean = rest

    # Support assets requested under /kiosk/<file>, /eink/<file>, or /kindle/<file> as well as /<file>
    clean = raw_clean
    for prefix in ("kiosk/", "eink/", "kindle/"):
        if clean.startswith(prefix):
            clean = clean[len(prefix):]
            break
    target = (fdir / clean).resolve()
    try:
        target.relative_to(fdir)
    except ValueError:
        raise HTTPException(status_code=404, detail="Not Found")
    if target.is_file():
        return FileResponse(target)
    raise HTTPException(status_code=404, detail="Not Found")
