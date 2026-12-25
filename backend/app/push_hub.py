from __future__ import annotations

import asyncio
import json
import logging
import struct
import zlib
from dataclasses import dataclass
from typing import Any, AsyncIterator, Optional

from PIL import Image, ImageChops

logger = logging.getLogger("inkycal.push_hub")

MAGIC = b"INKY"
HEADER_FMT = "<4sBBHHHHHII"
HEADER_SIZE = struct.calcsize(HEADER_FMT)  # 24 bytes

MSG_FRAME = 1
MSG_META = 2
MSG_KEEPALIVE = 3
MSG_DEEP_CLEAN = 4

WAVEFORM_DU = 0
WAVEFORM_GL16 = 1
WAVEFORM_GC16 = 2
WAVEFORM_A2 = 3

FLAG_ZLIB = 0x0001
FLAG_FULL_FLASH = 0x0002
FLAG_FORCE = 0x0004
FLAG_PAGE_CHANGE = 0x0008


# Precomputed 256-byte LUT mapping 8-bit grayscale to Kindle PW1's native 16 e-ink levels (0, 17, ..., 255)
_EINK_16_LUT = bytes(min(255, ((v + 8) // 17) * 17) for v in range(256))


def quantize_eink_16(raw: bytes) -> bytes:
    """Fast C-level 16-level e-ink quantization for 2-3x smaller zlib payloads."""
    return raw.translate(_EINK_16_LUT)
@dataclass
class FrameDiff:
    x: int
    y: int
    w: int
    h: int
    waveform: int
    full_flash: bool
    raw_bytes: bytes


def pack_packet(
    msg_type: int,
    payload: bytes = b"",
    *,
    waveform: int = WAVEFORM_GL16,
    flags: int = 0,
    x: int = 0,
    y: int = 0,
    w: int = 0,
    h: int = 0,
    seq: int = 0,
) -> bytes:
    header = struct.pack(
        HEADER_FMT,
        MAGIC,
        msg_type & 0xFF,
        waveform & 0xFF,
        flags & 0xFFFF,
        x & 0xFFFF,
        y & 0xFFFF,
        w & 0xFFFF,
        h & 0xFFFF,
        len(payload),
        seq & 0xFFFFFFFF,
    )
    return header + payload


def unpack_header(data: bytes) -> dict[str, Any]:
    if len(data) < HEADER_SIZE:
        raise ValueError(f"Header too short: {len(data)} < {HEADER_SIZE}")
    magic, msg_type, waveform, flags, x, y, w, h, payload_len, seq = struct.unpack(
        HEADER_FMT, data[:HEADER_SIZE]
    )
    if magic != MAGIC:
        raise ValueError(f"Invalid magic: {magic!r}")
    return {
        "msg_type": msg_type,
        "waveform": waveform,
        "flags": flags,
        "x": x,
        "y": y,
        "w": w,
        "h": h,
        "payload_len": payload_len,
        "seq": seq,
    }


def compute_dirty_rect(
    prev_bytes: Optional[bytes],
    cur_bytes: bytes,
    width: int,
    height: int,
    *,
    partial_refresh: bool = True,
    force_full: bool = False,
    periodic_clean: bool = False,
) -> Optional[FrameDiff]:
    """Compute minimal 4px-aligned dirty rect and auto-select e-ink waveform."""
    expected = width * height
    if len(cur_bytes) != expected:
        raise ValueError(f"Frame size mismatch: got {len(cur_bytes)}, expected {expected}")

    need_full = (
        prev_bytes is None
        or len(prev_bytes) != expected
        or force_full
        or not partial_refresh
        or periodic_clean
    )
    if need_full:
        return FrameDiff(
            x=0,
            y=0,
            w=width,
            h=height,
            waveform=WAVEFORM_GC16 if (not partial_refresh or force_full or periodic_clean) else WAVEFORM_GL16,
            full_flash=(not partial_refresh or force_full or periodic_clean),
            raw_bytes=cur_bytes,
        )

    if prev_bytes == cur_bytes:
        return None

    prev_img = Image.frombytes("L", (width, height), prev_bytes)
    cur_img = Image.frombytes("L", (width, height), cur_bytes)
    # Ignore invisible <=5/255 1-LSB Chromium jitter (16-level e-ink step is 17/255)
    diff_mask = ImageChops.difference(prev_img, cur_img).point(lambda p: 255 if p >= 6 else 0)
    bbox = diff_mask.getbbox()
    if bbox is None:
        return None

    x1, y1, x2, y2 = bbox
    # Pad to 4-pixel boundaries for clean mxcfb DMA alignment
    x1 = x1 & ~3
    y1 = y1 & ~3
    x2 = min(width, (x2 + 3) & ~3)
    y2 = min(height, (y2 + 3) & ~3)
    w = max(1, x2 - x1)
    h = max(1, y2 - y1)

    cropped = cur_img.crop((x1, y1, x2, y2))
    area_ratio = (w * h) / float(expected)

    waveform = WAVEFORM_GL16
    if area_ratio <= 0.25:
        hist = cropped.histogram()
        mid_gray = sum(hist[32:224])
        if (mid_gray / float(w * h)) < 0.12:
            waveform = WAVEFORM_DU

    return FrameDiff(
        x=x1,
        y=y1,
        w=w,
        h=h,
        waveform=waveform,
        full_flash=False,
        raw_bytes=cropped.tobytes(),
    )


class PushHub:
    """In-memory pub/sub hub for real-time Kindle binary stream and browser SSE Live View."""

    PERIODIC_CLEAN_TICKS = 30

    def __init__(self) -> None:
        self._kindle_queues: set[asyncio.Queue[bytes]] = set()
        self._sse_queues: set[asyncio.Queue[dict[str, Any]]] = set()
        self._seq: int = 0
        self._partial_ticks: int = 0
        self._last_frame_bytes: Optional[bytes] = None
        self._last_dims: tuple[int, int] = (758, 1024)
        self._last_hash: Optional[str] = None
        self._last_meta: Optional[dict[str, Any]] = None
        self._closing: bool = False

    def close_all(self) -> None:
        """Close all open streams immediately on server shutdown so uvicorn exits fast."""
        self._closing = True
        for q in list(self._kindle_queues):
            try:
                q.put_nowait(b"")
            except Exception:
                pass
        for q in list(self._sse_queues):
            try:
                q.put_nowait({"type": "__close__"})
            except Exception:
                pass

    @property
    def kindle_client_count(self) -> int:
        return len(self._kindle_queues)

    @property
    def sse_client_count(self) -> int:
        return len(self._sse_queues)

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def _broadcast_kindle(self, packet: bytes) -> None:
        dead: list[asyncio.Queue[bytes]] = []
        for q in list(self._kindle_queues):
            try:
                if q.full():
                    try:
                        q.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                q.put_nowait(packet)
            except Exception:
                dead.append(q)
        for q in dead:
            self._kindle_queues.discard(q)

    def _broadcast_sse(self, event: dict[str, Any]) -> None:
        dead: list[asyncio.Queue[dict[str, Any]]] = []
        for q in list(self._sse_queues):
            try:
                if q.full():
                    try:
                        q.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                q.put_nowait(event)
            except Exception:
                dead.append(q)
        for q in dead:
            self._sse_queues.discard(q)

    def publish_meta(self, meta: dict[str, Any]) -> None:
        self._last_meta = dict(meta)
        payload = json.dumps(meta, separators=(",", ":")).encode("utf-8")
        pkt = pack_packet(MSG_META, payload, seq=self._next_seq())
        self._broadcast_kindle(pkt)

    def publish_deep_clean(self) -> None:
        self._partial_ticks = 0
        pkt = pack_packet(MSG_DEEP_CLEAN, b"", waveform=WAVEFORM_GC16, flags=FLAG_FULL_FLASH | FLAG_FORCE, seq=self._next_seq())
        self._broadcast_kindle(pkt)

    def publish_frame(
        self,
        raw_gray: bytes,
        width: int,
        height: int,
        meta: dict[str, Any],
        *,
        partial_refresh: bool = True,
        force_full: bool = False,
    ) -> Optional[FrameDiff]:
        """Diff against previous frame, compress dirty rect, and broadcast to Kindle & SSE."""
        periodic_clean = False
        if partial_refresh and not force_full:
            self._partial_ticks += 1
            if self._partial_ticks >= self.PERIODIC_CLEAN_TICKS:
                periodic_clean = True
                self._partial_ticks = 0
        else:
            self._partial_ticks = 0

        cur_page_id = str(meta.get("page_id") or "")
        prev_page_id = str((self._last_meta or {}).get("page_id") or "")
        is_page_change = bool(cur_page_id and prev_page_id and cur_page_id != prev_page_id)

        prev = self._last_frame_bytes if self._last_dims == (width, height) else None
        if is_page_change:
            use_flash = bool(force_full or periodic_clean)
            diff = FrameDiff(
                x=0,
                y=0,
                w=width,
                h=height,
                waveform=WAVEFORM_GC16 if use_flash else WAVEFORM_GL16,
                full_flash=use_flash,
                raw_bytes=raw_gray,
            )
        else:
            diff = compute_dirty_rect(
                prev,
                raw_gray,
                width,
                height,
                partial_refresh=partial_refresh,
                force_full=force_full,
                periodic_clean=periodic_clean,
            )

        self._last_frame_bytes = raw_gray
        self._last_dims = (width, height)
        self._last_hash = str(meta.get("hash") or "") or self._last_hash
        self._last_meta = dict(meta)

        # Always broadcast META first so Kindle updates hash, frontlight, scroll zones, & battery save stage
        meta_payload = json.dumps(meta, separators=(",", ":")).encode("utf-8")
        self._broadcast_kindle(pack_packet(MSG_META, meta_payload, seq=self._next_seq()))

        if diff is not None:
            compressed = zlib.compress(quantize_eink_16(diff.raw_bytes), level=1)
            flags = FLAG_ZLIB
            if diff.full_flash:
                flags |= FLAG_FULL_FLASH
            if force_full:
                flags |= FLAG_FORCE
            if is_page_change:
                flags |= FLAG_PAGE_CHANGE
            frame_pkt = pack_packet(
                MSG_FRAME,
                compressed,
                waveform=diff.waveform,
                flags=flags,
                x=diff.x,
                y=diff.y,
                w=diff.w,
                h=diff.h,
                seq=self._next_seq(),
            )
            self._broadcast_kindle(frame_pkt)
            logger.debug(
                "PushHub frame seq=%d rect=(%d,%d %dx%d) wf=%d flash=%s raw=%dB gz=%dB clients=%d",
                self._seq,
                diff.x,
                diff.y,
                diff.w,
                diff.h,
                diff.waveform,
                diff.full_flash,
                len(diff.raw_bytes),
                len(compressed),
                len(self._kindle_queues),
            )

        self._broadcast_sse(
            {
                "type": "render",
                "page_id": meta.get("page_id"),
                "page_name": meta.get("page_name"),
                "orientation": meta.get("orientation", "portrait"),
                "image_hash": meta.get("hash"),
                "updated_at": meta.get("updated_at"),
            }
        )
        return diff

    async def kindle_stream(
        self,
        *,
        since_hash: Optional[str] = None,
        keepalive_seconds: float = 20.0,
    ) -> AsyncIterator[bytes]:
        q: asyncio.Queue[bytes] = asyncio.Queue(maxsize=16)
        self._kindle_queues.add(q)
        logger.info("Kindle push client connected (since=%s, total=%d)", (since_hash or "")[:8], len(self._kindle_queues))
        try:
            # Send current META immediately on connect
            if self._last_meta is not None:
                meta_payload = json.dumps(self._last_meta, separators=(",", ":")).encode("utf-8")
                yield pack_packet(MSG_META, meta_payload, seq=self._next_seq())

            # Catch up with full frame if client hash differs from current frame
            if (
                self._last_frame_bytes is not None
                and self._last_hash
                and (not since_hash or since_hash != self._last_hash)
            ):
                w, h = self._last_dims
                compressed = zlib.compress(quantize_eink_16(self._last_frame_bytes), level=1)
                yield pack_packet(
                    MSG_FRAME,
                    compressed,
                    waveform=WAVEFORM_GL16,
                    flags=FLAG_ZLIB,
                    x=0,
                    y=0,
                    w=w,
                    h=h,
                    seq=self._next_seq(),
                )

            while not self._closing:
                try:
                    pkt = await asyncio.wait_for(q.get(), timeout=keepalive_seconds)
                    if not pkt:
                        break
                    yield pkt
                except asyncio.TimeoutError:
                    if self._closing:
                        break
                    yield pack_packet(MSG_KEEPALIVE, b"", seq=self._next_seq())
        finally:
            self._kindle_queues.discard(q)
            logger.info("Kindle push client disconnected (remaining=%d)", len(self._kindle_queues))

    async def sse_stream(self, *, keepalive_seconds: float = 25.0) -> AsyncIterator[str]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=16)
        self._sse_queues.add(q)
        try:
            if self._last_meta is not None:
                init_ev = {
                    "type": "render",
                    "page_id": self._last_meta.get("page_id"),
                    "page_name": self._last_meta.get("page_name"),
                    "orientation": self._last_meta.get("orientation", "portrait"),
                    "image_hash": self._last_meta.get("hash"),
                    "updated_at": self._last_meta.get("updated_at"),
                }
                yield f"event: render\ndata: {json.dumps(init_ev, separators=(',', ':'))}\n\n"

            while not self._closing:
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=keepalive_seconds)
                    if ev.get("type") == "__close__":
                        break
                    ev_type = ev.get("type", "render")
                    yield f"event: {ev_type}\ndata: {json.dumps(ev, separators=(',', ':'))}\n\n"
                except asyncio.TimeoutError:
                    if self._closing:
                        break
                    yield ": keepalive\n\n"
        finally:
            self._sse_queues.discard(q)
