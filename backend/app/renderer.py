from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import logging
import os
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, Union

import httpx
from PIL import Image, ImageEnhance

from .config_store import get_output_dir
from .html_builder import compute_scroll_zones, page_has_live_market
from .schemas import DashboardConfig, PageConfig

logger = logging.getLogger("inkycal.renderer")


def postprocess_for_kindle_with_gray(
    src: Union[Path, bytes],
    dst_path: Path,
    *,
    width: int = 758,
    height: int = 1024,
    orientation: str = "portrait",
    contrast: float = 1.15,
    dither: bool = False,
) -> tuple[str, int, bytes]:
    """Convert raw screenshot into exact 758x1024 8-bit grayscale non-interlaced PNG + raw L bytes."""
    src_obj = io.BytesIO(src) if isinstance(src, (bytes, bytearray)) else src
    with Image.open(src_obj) as raw:
        # Flatten alpha onto pure white before grayscale conversion
        if raw.mode in ("RGBA", "LA") or (raw.mode == "P" and "transparency" in raw.info):
            bg = Image.new("RGBA", raw.size, (255, 255, 255, 255))
            bg.paste(raw.convert("RGBA"), mask=raw.convert("RGBA").split()[3])
            img = bg.convert("L")
        else:
            img = raw.convert("L")

        # Rotate landscape renders back to physical portrait 758x1024 for Kindle eips
        if orientation == "landscape_cw":
            img = img.transpose(Image.Transpose.ROTATE_270)
        elif orientation == "landscape_ccw":
            img = img.transpose(Image.Transpose.ROTATE_90)

        if img.size != (width, height):
            img = img.resize((width, height), Image.Resampling.LANCZOS)

        if abs(contrast - 1.0) > 0.01:
            img = ImageEnhance.Contrast(img).enhance(contrast)

        if dither:
            # Floyd-Steinberg 1-bit dither then back to 8-bit grayscale (L) so eips -g accepts it
            img = img.convert("1", dither=Image.Dither.FLOYDSTEINBERG).convert("L")

        raw_gray = img.tobytes()

        dst_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = dst_path.with_suffix(".png.tmp")
        img.save(tmp_path, format="PNG", compress_level=1, optimize=False)
        os.chmod(tmp_path, 0o644)
        os.replace(tmp_path, dst_path)

    data = dst_path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()
    return sha, len(data), raw_gray


def postprocess_for_kindle(
    src: Union[Path, bytes],
    dst_path: Path,
    *,
    width: int = 758,
    height: int = 1024,
    orientation: str = "portrait",
    contrast: float = 1.15,
    dither: bool = False,
) -> tuple[str, int]:
    """Convert raw screenshot into exact 758x1024 8-bit grayscale non-interlaced PNG for Kindle eips."""
    sha, size_bytes, _ = postprocess_for_kindle_with_gray(
        src,
        dst_path,
        width=width,
        height=height,
        orientation=orientation,
        contrast=contrast,
        dither=dither,
    )
    return sha, size_bytes


def get_page_thumb_path(
    page_id: str,
    *,
    theme: str = "light",
    output_dir: Optional[Path] = None,
) -> Path:
    safe_id = "".join(ch if (ch.isalnum() or ch in ("-", "_")) else "_" for ch in (page_id or "page"))
    t_key = "dark" if str(theme).lower() == "dark" else "light"
    out_dir = output_dir or get_output_dir()
    return out_dir / "thumbs" / f"{safe_id}_{t_key}.png"


def save_page_thumbnail(
    raw_bytes: bytes,
    page_id: str,
    *,
    theme: str = "light",
    output_dir: Optional[Path] = None,
    max_width: int = 320,
) -> Path:
    """Save a crisp grayscale logical-orientation thumbnail for the Kindle Page Selector."""
    dst = get_page_thumb_path(page_id, theme=theme, output_dir=output_dir)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(io.BytesIO(raw_bytes)) as raw:
        if raw.mode in ("RGBA", "LA") or (raw.mode == "P" and "transparency" in raw.info):
            bg = Image.new("RGBA", raw.size, (255, 255, 255, 255))
            bg.paste(raw.convert("RGBA"), mask=raw.convert("RGBA").split()[3])
            img = bg.convert("L")
        else:
            img = raw.convert("L")
        w, h = img.size
        if w > max_width:
            new_h = max(1, int(round(h * (max_width / float(w)))))
            img = img.resize((max_width, new_h), Image.Resampling.LANCZOS)
        tmp = dst.with_suffix(".png.tmp")
        img.save(tmp, format="PNG", compress_level=6, optimize=True)
        os.chmod(tmp, 0o644)
        os.replace(tmp, dst)
    return dst


def get_page_thumb_data_uri(
    page_id: str,
    *,
    theme: str = "light",
    output_dir: Optional[Path] = None,
) -> Optional[str]:
    p = get_page_thumb_path(page_id, theme=theme, output_dir=output_dir)
    if not p.exists():
        return None
    try:
        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        return f"data:image/png;base64,{b64}"
    except Exception:
        return None


async def render_page_thumbnail(
    config: DashboardConfig,
    page: PageConfig,
    *,
    render_url: str,
    theme: str = "light",
    output_dir: Optional[Path] = None,
) -> Optional[Path]:
    """Capture a page's thumbnail on-demand without touching inkycal.png or meta.json."""
    chromium = find_chromium_binary()
    if not chromium:
        return None
    phys_w = config.display.width
    phys_h = config.display.height
    if config.display.orientation in ("landscape_cw", "landscape_ccw"):
        win_w, win_h = phys_h, phys_w
    else:
        win_w, win_h = phys_w, phys_h
    try:
        raw_bytes = await _warm_cdp.capture(chromium, render_url, win_w, win_h)
        return save_page_thumbnail(raw_bytes, page.id, theme=theme, output_dir=output_dir)
    except Exception as exc:
        logger.warning("On-demand thumbnail capture failed for %s: %s", page.id, exc)
        return None


def find_chromium_binary() -> Optional[str]:
    override = os.environ.get("INKYCAL_CHROMIUM_BIN")
    if override and shutil.which(override):
        return override
    for candidate in ("chromium", "chromium-browser", "google-chrome"):
        found = shutil.which(candidate)
        if found:
            return found
    return None


class _WarmChromiumCDP:
    """Persistent headless Chromium controlled over local CDP WebSocket for ~150ms screenshots."""

    MAX_RENDERS_BEFORE_RECYCLE = 200
    CDP_PORT = 9229

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._proc: Optional[asyncio.subprocess.Process] = None
        self._profile_dir: Optional[str] = None
        self._ws: Any = None
        self._msg_id: int = 0
        self._render_count: int = 0
        self._last_dims: Optional[tuple[int, int]] = None
        self.last_todo_hitboxes: list[dict] = []

    async def shutdown(self) -> None:
        async with self._lock:
            await self._teardown_unlocked()

    async def _teardown_unlocked(self) -> None:
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None
        if self._proc is not None:
            try:
                self._proc.terminate()
                await asyncio.wait_for(self._proc.wait(), timeout=3.0)
            except Exception:
                try:
                    self._proc.kill()
                    await self._proc.wait()
                except Exception:
                    pass
            self._proc = None
        if self._profile_dir:
            shutil.rmtree(self._profile_dir, ignore_errors=True)
            self._profile_dir = None
        self._last_dims = None
        self._render_count = 0

    async def _send(self, method: str, params: Optional[dict] = None, wait_event: Optional[str] = None) -> dict:
        self._msg_id += 1
        req_id = self._msg_id
        payload = {"id": req_id, "method": method}
        if params:
            payload["params"] = params
        await self._ws.send(json.dumps(payload))

        got_resp: Optional[dict] = None
        got_event = wait_event is None
        while got_resp is None or not got_event:
            raw = await asyncio.wait_for(self._ws.recv(), timeout=15.0)
            msg = json.loads(raw)
            if msg.get("id") == req_id:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method} error: {msg['error']}")
                got_resp = msg.get("result", {})
            elif wait_event and msg.get("method") == wait_event:
                got_event = True
        return got_resp

    async def _ensure_started_unlocked(self, chromium: str) -> None:
        import websockets

        if (
            self._proc is not None
            and self._proc.returncode is None
            and self._ws is not None
            and self._render_count < self.MAX_RENDERS_BEFORE_RECYCLE
        ):
            return

        await self._teardown_unlocked()
        self._profile_dir = tempfile.mkdtemp(prefix="inkycal-warm-cdp-")
        cmd = [
            chromium,
            "--headless=new",
            "--no-sandbox",
            "--disable-gpu",
            "--disable-dev-shm-usage",
            "--disable-extensions",
            "--disable-background-networking",
            "--hide-scrollbars",
            f"--user-data-dir={self._profile_dir}",
            f"--remote-debugging-port={self.CDP_PORT}",
            "--remote-debugging-address=127.0.0.1",
            "--force-device-scale-factor=1",
            "about:blank",
        ]
        self._proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )

        ws_url: Optional[str] = None
        async with httpx.AsyncClient(timeout=2.0) as client:
            for _ in range(40):
                if self._proc.returncode is not None:
                    raise RuntimeError(f"Warm Chromium exited early with code {self._proc.returncode}")
                try:
                    r = await client.get(f"http://127.0.0.1:{self.CDP_PORT}/json/list")
                    if r.status_code == 200:
                        targets = r.json()
                        page_t = next((t for t in targets if t.get("type") == "page" and t.get("webSocketDebuggerUrl")), None)
                        if page_t:
                            ws_url = page_t["webSocketDebuggerUrl"]
                            break
                except Exception:
                    pass
                await asyncio.sleep(0.15)

        if not ws_url:
            await self._teardown_unlocked()
            raise RuntimeError("Timed out waiting for warm Chromium CDP endpoint")

        self._ws = await websockets.connect(ws_url, max_size=20 * 1024 * 1024, ping_interval=None)
        await self._send("Page.enable")
        logger.info("Warm Chromium CDP started (pid=%s)", self._proc.pid)

    async def capture(self, chromium: str, render_url: str, win_w: int, win_h: int, scale_factor: float = 1.0) -> bytes:
        sf = max(0.5, min(3.0, float(scale_factor or 1.0)))
        async with self._lock:
            for attempt in range(2):
                try:
                    await self._ensure_started_unlocked(chromium)
                    if self._last_dims != (win_w, win_h, sf):
                        await self._send(
                            "Emulation.setDeviceMetricsOverride",
                            {
                                "width": win_w,
                                "height": win_h,
                                "deviceScaleFactor": sf,
                                "mobile": False,
                            },
                        )
                        self._last_dims = (win_w, win_h, sf)
                    nav = await self._send("Page.navigate", {"url": render_url}, wait_event="Page.loadEventFired")
                    if nav.get("errorText"):
                        raise RuntimeError(f"Chromium navigation failed: {nav['errorText']}")
                    # Brief paint settle for fonts/SVG
                    await asyncio.sleep(0.03)
                    # Guard against screenshotting Chrome error pages (e.g., 127.0.0.1 refused during restart)
                    check = await self._send(
                        "Runtime.evaluate",
                        {"expression": "Boolean(document.querySelector('.canvas'))", "returnByValue": True},
                    )
                    if not (check.get("result") or {}).get("value"):
                        raise RuntimeError("Rendered page missing .canvas root (refusing to screenshot error page)")
                    # Capture exact rendered .todo-row bounding boxes (after client-side auto-scaling)
                    hit_eval = await self._send(
                        "Runtime.evaluate",
                        {
                            "expression": (
                                "Array.from(document.querySelectorAll('.todo-row[data-todo-idx]')).map(el => {"
                                "  const card = el.closest('.card');"
                                "  const r = el.getBoundingClientRect();"
                                "  return {"
                                "    wid: card ? (card.dataset.widgetId || '') : '',"
                                "    idx: parseInt(el.dataset.todoIdx, 10),"
                                "    top: r.top, bottom: r.bottom, left: r.left, right: r.right"
                                "  };"
                                "})"
                            ),
                            "returnByValue": True,
                        },
                    )
                    hits = (hit_eval.get("result") or {}).get("value")
                    self.last_todo_hitboxes = hits if isinstance(hits, list) else []
                    shot = await self._send("Page.captureScreenshot", {"format": "png", "fromSurface": True})
                    self._render_count += 1
                    return base64.b64decode(shot["data"])
                except Exception as exc:
                    logger.warning("Warm Chromium CDP attempt %d failed: %s", attempt + 1, exc)
                    await self._teardown_unlocked()
                    if attempt == 1:
                        raise
            raise RuntimeError("Warm Chromium CDP capture failed")


_warm_cdp = _WarmChromiumCDP()


async def shutdown_warm_chromium() -> None:
    await _warm_cdp.shutdown()


async def _oneshot_screenshot(chromium: str, render_url: str, win_w: int, win_h: int) -> bytes:
    with tempfile.TemporaryDirectory(prefix="inkycal-render-") as tmpdir:
        raw_png = Path(tmpdir) / "raw.png"
        user_data_dir = Path(tmpdir) / "profile"
        cmd = [
            chromium,
            "--headless=new",
            "--no-sandbox",
            "--disable-gpu",
            "--disable-dev-shm-usage",
            "--disable-extensions",
            "--disable-background-networking",
            "--hide-scrollbars",
            f"--user-data-dir={user_data_dir}",
            f"--window-size={win_w},{win_h}",
            "--force-device-scale-factor=1",
            "--virtual-time-budget=5000",
            f"--screenshot={raw_png}",
            render_url,
        ]
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            _, stderr = await asyncio.wait_for(proc.communicate(), timeout=45.0)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            raise RuntimeError("Chromium screenshot timed out after 45s")

        if proc.returncode != 0 or not raw_png.exists():
            err_text = stderr.decode("utf-8", errors="replace").strip()[-400:]
            raise RuntimeError(f"Chromium exited with code {proc.returncode}: {err_text}")
        return raw_png.read_bytes()


async def render_page_to_png(
    config: DashboardConfig,
    page: PageConfig,
    *,
    render_url: str,
    effective_fl_intensity: Optional[int] = None,
    battery_save_stage: str = "off",
    output_dir: Optional[Path] = None,
    clock_tick: bool = False,
    partial_refresh: bool = False,
    save_thumb: bool = True,
    thumb_theme: str = "light",
) -> dict:
    out_dir = output_dir or get_output_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    png_path = out_dir / "inkycal.png"
    meta_path = out_dir / "meta.json"

    chromium = find_chromium_binary()
    if not chromium:
        raise RuntimeError("Chromium binary not found in PATH (set INKYCAL_CHROMIUM_BIN or install chromium).")

    phys_w = config.display.width
    phys_h = config.display.height
    orientation = config.display.orientation
    if orientation in ("landscape_cw", "landscape_ccw"):
        win_w, win_h = phys_h, phys_w
    else:
        win_w, win_h = phys_w, phys_h

    try:
        raw_bytes = await _warm_cdp.capture(chromium, render_url, win_w, win_h)
        todo_hitboxes = list(getattr(_warm_cdp, "last_todo_hitboxes", []) or [])
    except Exception as exc:
        todo_hitboxes = []
        logger.warning("Falling back to one-shot Chromium screenshot: %s", exc)
        # Verify the local render URL is reachable before one-shot Chromium so we never screenshot an error page
        async with httpx.AsyncClient(timeout=10.0) as client:
            probe = await client.get(render_url)
            if probe.status_code != 200 or 'class="canvas"' not in probe.text:
                raise RuntimeError(
                    f"Render URL returned HTTP {probe.status_code} without valid canvas; aborting screenshot"
                )
        raw_bytes = await _oneshot_screenshot(chromium, render_url, win_w, win_h)

    sha, size_bytes, raw_gray = postprocess_for_kindle_with_gray(
        raw_bytes,
        png_path,
        width=phys_w,
        height=phys_h,
        orientation=orientation,
        contrast=config.display.contrast,
        dither=config.display.dither,
    )
    if save_thumb:
        async def _bg_thumb() -> None:
            try:
                await asyncio.to_thread(
                    save_page_thumbnail, raw_bytes, page.id, theme=thumb_theme, output_dir=out_dir
                )
            except Exception:
                logger.debug("Thumbnail save skipped for %s", page.id)

        asyncio.create_task(_bg_thumb())

    fl_out = (
        effective_fl_intensity
        if effective_fl_intensity is not None
        else config.display.kindle_fl_intensity
    )
    now_utc = datetime.now(timezone.utc)
    now_iso = now_utc.isoformat()
    has_page_sb = bool(getattr(page, "status_bar", None) and page.status_bar.enabled)
    has_page_sb_clock = bool(has_page_sb and page.status_bar.show_clock)
    has_clock = has_page_sb_clock or any(
        w.type == "clock" or (w.type == "status_bar" and w.settings.get("show_clock", True))
        for w in page.widgets
    )
    has_status_bar = has_page_sb or any(w.type in ("status_bar", "battery") for w in page.widgets)
    has_live_market = page_has_live_market(page, now_utc)
    has_weather = any(w.type in ("weather", "hourly_weather") for w in page.widgets)
    has_ha = any(w.type == "home_assistant" for w in page.widgets)
    cam_intervals = [
        int(w.settings.get("refresh_seconds", 120) or 0)
        for w in page.widgets
        if w.type == "ha_camera" and int(w.settings.get("refresh_seconds", 120) or 0) > 0
    ]
    ha_poll = int(config.home_assistant.live_refresh_seconds or 0)
    base_poll = max(60, config.schedule.interval_minutes * 60)
    bs_pause_clock = (
        (battery_save_stage == "low" and bool(config.battery_save.pause_live_updates))
        or battery_save_stage == "critical"
    )
    if battery_save_stage == "low":
        bs_poll = max(60, config.battery_save.interval_minutes * 60)
        eff_poll = max(base_poll, bs_poll) if bs_pause_clock else min(60, bs_poll)
    elif battery_save_stage == "critical":
        eff_poll = max(900, config.battery_save.critical_wake_minutes * 60)
    elif has_clock or has_status_bar:
        eff_poll = 60
    elif cam_intervals:
        eff_poll = min(max(60, min(cam_intervals)), base_poll)
    elif has_ha and ha_poll > 0:
        eff_poll = min(max(60, ha_poll), base_poll)
    elif has_live_market:
        eff_poll = min(120, base_poll)
    elif has_weather:
        eff_poll = min(300, base_poll)
    else:
        eff_poll = base_poll

    meta = {
        "hash": sha,
        "updated_at": now_iso,
        "page_id": page.id,
        "page_name": page.name,
        "width": phys_w,
        "height": phys_h,
        "orientation": orientation,
        "fl_intensity": fl_out,
        "daytime_fl_intensity": int(config.display.kindle_fl_intensity),
        "fl_timeout_seconds": int(config.display.fl_timeout_seconds),
        "fl_always_on_usb": bool(config.display.fl_always_on_usb),
        "page_transition": str(config.display.page_transition or "instant"),
        "battery_save_stage": battery_save_stage,
        "battery_save_pause_clock": bs_pause_clock,
        "critical_wake_minutes": int(config.battery_save.critical_wake_minutes),
        "has_clock": has_clock,
        "has_status_bar": has_status_bar,
        "has_live_market": has_live_market,
        "has_weather": has_weather,
        "has_ha": has_ha,
        "clock_tick": bool(clock_tick),
        "partial_refresh": bool(partial_refresh or clock_tick),
        "fast_page_flip": bool(config.display.fast_page_flip),
        "clean_every_n_flips": int(config.display.clean_every_n_flips),
        "poll_seconds": eff_poll,
        "standby_page_id": config.display.standby_page_id,
        "standby_wake_on_tap": config.display.standby_wake_on_tap,
        "gestures": config.gestures.model_dump(mode="json"),
        "scroll_zones": compute_scroll_zones(config, page),
    }
    tmp_meta = meta_path.with_suffix(".json.tmp")
    tmp_meta.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp_meta, 0o644)
    os.replace(tmp_meta, meta_path)
    return {**meta, "image_bytes": size_bytes, "todo_hitboxes": todo_hitboxes, "raw_gray": raw_gray}


def sync_meta_from_config(
    config: DashboardConfig,
    out_dir: Path,
    *,
    effective_fl_intensity: Optional[int] = None,
) -> bool:
    """Update runtime settings in meta.json immediately when config changes (no full redraw)."""
    meta_path = out_dir / "meta.json"
    if not meta_path.exists():
        return False
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if not isinstance(meta, dict):
            return False
    except Exception:
        return False
    fl_out = (
        int(effective_fl_intensity)
        if effective_fl_intensity is not None
        else int(config.display.kindle_fl_intensity)
    )
    meta["fl_intensity"] = fl_out
    meta["daytime_fl_intensity"] = int(config.display.kindle_fl_intensity)
    meta["fl_timeout_seconds"] = int(config.display.fl_timeout_seconds)
    meta["fl_always_on_usb"] = bool(config.display.fl_always_on_usb)
    meta["fast_page_flip"] = bool(config.display.fast_page_flip)
    meta["clean_every_n_flips"] = int(config.display.clean_every_n_flips)
    meta["page_transition"] = str(config.display.page_transition or "instant")
    meta["standby_page_id"] = config.display.standby_page_id
    meta["standby_wake_on_tap"] = bool(config.display.standby_wake_on_tap)
    meta["gestures"] = config.gestures.model_dump(mode="json")
    tmp_meta = meta_path.with_suffix(".json.tmp")
    tmp_meta.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    os.chmod(tmp_meta, 0o644)
    os.replace(tmp_meta, meta_path)
    return True


async def _render_url_to_pil(url: str, width: int, height: int, scale_factor: float = 1.0) -> Image.Image:
    """Capture a URL at physical (width, height) using logical HiDPI viewport + deviceScaleFactor."""
    sf = max(0.5, min(3.0, float(scale_factor or 1.0)))
    log_w = max(320, int(round(width / sf)))
    log_h = max(320, int(round(height / sf)))
    chromium = _find_chromium()
    if not chromium:
        raise RuntimeError("Chromium binary not found for rendering.")
    raw_png = await _WARM_CDP.capture(chromium, url, log_w, log_h, scale_factor=sf)
    img = Image.open(io.BytesIO(raw_png))
    img.load()
    if img.size != (width, height):
        img = img.resize((width, height), Image.Resampling.LANCZOS)
    return img
