from __future__ import annotations

import base64
import io
import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from PIL import Image, ImageEnhance, ImageOps


def get_media_dir() -> Path:
    return Path(
        os.environ.get("DASHBOARDS_MEDIA_DIR")
        or os.environ.get("DASHBOARD_MEDIA_DIR")
        or os.environ.get("INKYCAL_MEDIA_DIR")
        or "/var/lib/clere/photos"
    )


def get_video_dir() -> Path:
    explicit = os.environ.get("DASHBOARDS_VIDEO_DIR") or os.environ.get("DASHBOARD_VIDEO_DIR")
    if explicit:
        return Path(explicit)
    if (
        os.environ.get("DASHBOARDS_MEDIA_DIR")
        or os.environ.get("DASHBOARD_MEDIA_DIR")
        or os.environ.get("INKYCAL_MEDIA_DIR")
    ):
        return get_media_dir().parent / "videos"
    return Path("/var/lib/clere/videos")


class MediaStore:
    def __init__(self, directory: Optional[Path] = None) -> None:
        self.directory = directory or get_media_dir()

    def _meta_path(self) -> Path:
        return self.directory / "index.json"

    def _load_index(self) -> List[Dict[str, Any]]:
        if not self._meta_path().exists():
            return []
        try:
            data = json.loads(self._meta_path().read_text(encoding="utf-8"))
            return [item for item in data if (self.directory / item["filename"]).exists()]
        except Exception:
            return []

    def _save_index(self, items: List[Dict[str, Any]]) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        tmp = self._meta_path().with_suffix(".json.tmp")
        tmp.write_text(json.dumps(items, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self._meta_path())

    def list_photos(self) -> List[Dict[str, Any]]:
        return self._load_index()

    def save_photo(self, raw_bytes: bytes, original_name: str = "photo.png") -> Dict[str, Any]:
        self.directory.mkdir(parents=True, exist_ok=True)
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
                bg.paste(img.convert("RGBA"), mask=img.convert("RGBA").split()[3])
                img = bg.convert("RGB")
            else:
                img = img.convert("RGB")

            # Cap longest edge at 1024px to keep storage lean on Pi
            img.thumbnail((1024, 1024), Image.Resampling.LANCZOS)
            photo_id = uuid.uuid4().hex[:12]
            filename = f"{photo_id}.png"
            dst = self.directory / filename
            img.save(dst, format="PNG", optimize=True)
            width, height = img.size

        entry = {
            "id": photo_id,
            "filename": filename,
            "name": Path(original_name).name[:80],
            "width": width,
            "height": height,
            "size_bytes": dst.stat().st_size,
            "uploaded_at": datetime.now(timezone.utc).isoformat(),
        }
        items = self._load_index()
        items.append(entry)
        self._save_index(items)
        return entry

    def get_photo_path(self, photo_id: str) -> Optional[Path]:
        safe_id = "".join(c for c in photo_id if c.isalnum())
        for item in self._load_index():
            if item["id"] == safe_id:
                p = self.directory / item["filename"]
                if p.exists():
                    return p
        return None

    def delete_photo(self, photo_id: str) -> bool:
        safe_id = "".join(c for c in photo_id if c.isalnum())
        items = self._load_index()
        kept = []
        removed = False
        for item in items:
            if item["id"] == safe_id:
                (self.directory / item["filename"]).unlink(missing_ok=True)
                removed = True
            else:
                kept.append(item)
        if removed:
            self._save_index(kept)
        return removed


class VideoStore:
    """Stores looping ambient MP4/WebM video wallpapers and JPEG poster frames for Tablet Kiosk."""

    ALLOWED_EXTS = {".mp4", ".webm"}
    UPLOAD_EXTS = {".mp4", ".webm", ".mov", ".m4v"}

    def __init__(self, directory: Optional[Path] = None) -> None:
        self.directory = directory or get_video_dir()

    def _safe_id(self, video_id: str) -> str:
        return "".join(c for c in str(video_id or "") if c.isalnum() or c in ("-", "_"))[:64]

    def _load_manifest(self) -> List[Dict[str, Any]]:
        mf = self.directory / "manifest.json"
        if not mf.exists():
            return []
        try:
            data = json.loads(mf.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return [x for x in data if isinstance(x, dict)]
        except Exception:
            pass
        return []

    def _save_manifest(self, items: List[Dict[str, Any]]) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        mf = self.directory / "manifest.json"
        mf.write_text(json.dumps(items, indent=2), encoding="utf-8")

    def _load_meta_map(self) -> Dict[str, Dict[str, Any]]:
        return {str(x.get("id", "")): x for x in self._load_manifest() if x.get("id")}

    def list_videos(self) -> List[Dict[str, Any]]:
        if not self.directory.exists():
            return []
        meta_map = self._load_meta_map()
        out: List[Dict[str, Any]] = []
        for p in sorted(self.directory.iterdir()):
            if not p.is_file() or p.name.startswith(".") or p.suffix.lower() not in self.ALLOWED_EXTS:
                continue
            vid_id = p.stem
            poster = self.get_poster_path(vid_id)
            meta = meta_map.get(vid_id, {})
            label = str(meta.get("name") or "") or vid_id.replace("-", " ").replace("_", " ").title()
            item: Dict[str, Any] = {
                "id": vid_id,
                "name": label,
                "filename": p.name,
                "size_bytes": p.stat().st_size,
                "has_poster": poster is not None,
                "video_url": f"/dashboards/api/kiosk/video/{vid_id}",
                "poster_url": f"/dashboards/api/kiosk/video/{vid_id}/poster" if poster else "",
            }
            if meta.get("duration_s") is not None:
                item["duration_s"] = meta["duration_s"]
            if meta.get("optimized") is not None:
                item["optimized"] = bool(meta["optimized"])
            out.append(item)
        return out

    def get_video_path(self, video_id: str) -> Optional[Path]:
        sid = self._safe_id(video_id)
        if not sid or not self.directory.exists():
            return None
        for ext in (".mp4", ".webm"):
            p = self.directory / f"{sid}{ext}"
            if p.is_file():
                return p
        return None

    def get_poster_path(self, video_id: str) -> Optional[Path]:
        sid = self._safe_id(video_id)
        if not sid or not self.directory.exists():
            return None
        for ext in (".jpg", ".jpeg", ".png"):
            p = self.directory / f"{sid}{ext}"
            if p.is_file():
                return p
        return None

    def _probe_duration(self, path: Path) -> Optional[float]:
        import shutil
        import subprocess

        fp = shutil.which("ffprobe")
        if not fp:
            return None
        try:
            r = subprocess.run(
                [
                    fp,
                    "-v", "error",
                    "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1",
                    str(path),
                ],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            val = float((r.stdout or "").strip())
            return val if val > 0 else None
        except Exception:
            return None

    def _optimize_video(self, src_path: Path, dst_mp4: Path, dst_poster: Path) -> tuple[bool, Optional[float]]:
        """Downscale to <=1080p 30fps H.264 +faststart, strip audio, apply seamless xfade loop, and extract poster."""
        import shutil
        import subprocess

        ff = shutil.which("ffmpeg")
        if not ff:
            return False, None

        dur = self._probe_duration(src_path)
        scale_only = (
            "scale='min(1920,iw)':'min(1080,ih)':force_original_aspect_ratio=decrease,"
            "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p"
        )
        cmd = [ff, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src_path)]
        out_dur = dur
        if dur is not None and dur >= 4.0:
            eff_dur = min(dur, 60.0)
            fade = round(min(1.5, max(0.75, eff_dur * 0.12)), 2)
            offset = round(eff_dur - 2.0 * fade, 3)
            out_dur = round(eff_dur - fade, 2)
            fc = (
                f"[0:v]{scale_only},split=2[a][b];"
                f"[a]trim=start={fade}:end={eff_dur:.3f},setpts=PTS-STARTPTS,fps=30,settb=1/30[main];"
                f"[b]trim=start=0:end={fade},setpts=PTS-STARTPTS,fps=30,settb=1/30[tail];"
                f"[main][tail]xfade=transition=fade:duration={fade}:offset={offset}[out]"
            )
            cmd += ["-filter_complex", fc, "-map", "[out]"]
        else:
            cmd += ["-vf", f"{scale_only},fps=30"]

        cmd += [
            "-c:v", "libx264",
            "-preset", "fast",
            "-crf", "24",
            "-threads", "2",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            "-an",
            str(dst_mp4),
        ]
        try:
            r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180, check=False)
            ok = r.returncode == 0 and dst_mp4.is_file() and dst_mp4.stat().st_size > 1024
        except Exception:
            ok = False

        poster_src = dst_mp4 if ok else src_path
        try:
            subprocess.run(
                [
                    ff, "-y", "-hide_banner", "-loglevel", "error",
                    "-ss", "0.5", "-i", str(poster_src),
                    "-vf", "scale='min(1280,iw)':-2",
                    "-frames:v", "1", "-q:v", "4",
                    str(dst_poster),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=20,
                check=False,
            )
        except Exception:
            pass
        return ok, out_dur

    def save_video(self, raw_bytes: bytes, original_name: str = "wallpaper.mp4") -> Dict[str, Any]:
        self.directory.mkdir(parents=True, exist_ok=True)
        ext = Path(original_name).suffix.lower()
        if ext not in self.UPLOAD_EXTS:
            ext = ".mp4"
        vid_id = f"vid-{uuid.uuid4().hex[:10]}"
        tmp_src = self.directory / f".tmp-{vid_id}{ext}"
        dst_mp4 = self.directory / f"{vid_id}.mp4"
        dst_poster = self.directory / f"{vid_id}.jpg"
        tmp_src.write_bytes(raw_bytes)

        optimized = False
        duration_s: Optional[float] = None
        try:
            optimized, duration_s = self._optimize_video(tmp_src, dst_mp4, dst_poster)
            if optimized:
                final_path = dst_mp4
                tmp_src.unlink(missing_ok=True)
            else:
                dst_mp4.unlink(missing_ok=True)
                fallback_ext = ext if ext in self.ALLOWED_EXTS else ".mp4"
                final_path = self.directory / f"{vid_id}{fallback_ext}"
                tmp_src.replace(final_path)
        finally:
            tmp_src.unlink(missing_ok=True)

        display_name = Path(original_name).stem[:60] or vid_id
        manifest = [m for m in self._load_manifest() if m.get("id") != vid_id]
        meta_entry: Dict[str, Any] = {
            "id": vid_id,
            "name": display_name,
            "optimized": optimized,
        }
        if duration_s is not None:
            meta_entry["duration_s"] = round(duration_s, 2)
        manifest.append(meta_entry)
        self._save_manifest(manifest)

        poster = self.get_poster_path(vid_id)
        return {
            "id": vid_id,
            "name": display_name,
            "filename": final_path.name,
            "size_bytes": final_path.stat().st_size,
            "duration_s": meta_entry.get("duration_s"),
            "optimized": optimized,
            "has_poster": poster is not None,
            "video_url": f"/dashboards/api/kiosk/video/{vid_id}",
            "poster_url": f"/dashboards/api/kiosk/video/{vid_id}/poster" if poster else "",
        }

    def delete_video(self, video_id: str) -> bool:
        sid = self._safe_id(video_id)
        if not sid:
            return False
        removed = False
        for ext in (".mp4", ".webm", ".jpg", ".jpeg", ".png"):
            p = self.directory / f"{sid}{ext}"
            if p.exists():
                p.unlink(missing_ok=True)
                removed = True
        if removed:
            manifest = [m for m in self._load_manifest() if m.get("id") != sid]
            self._save_manifest(manifest)
        return removed


def image_bytes_to_eink_data_uri(
    raw_bytes: bytes,
    *,
    target_w: int = 700,
    target_h: int = 700,
    fit: str = "cover",
    dither: bool = True,
    contrast: float = 1.12,
    color: bool = False,
) -> str:
    """Convert image bytes into a crisp monochrome PNG (e-ink) or full-color JPEG (tablet) data URI."""
    with Image.open(io.BytesIO(raw_bytes)) as img:
        img = ImageOps.exif_transpose(img)
        if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
            bg = Image.new("RGBA", img.size, (255, 255, 255, 255))
            bg.paste(img.convert("RGBA"), mask=img.convert("RGBA").split()[3])
            out = bg.convert("RGB") if color else bg.convert("L")
        else:
            out = img.convert("RGB") if color else img.convert("L")

        if fit == "cover":
            out = ImageOps.fit(out, (target_w, target_h), method=Image.Resampling.LANCZOS)
        else:
            out = ImageOps.contain(out, (target_w, target_h), method=Image.Resampling.LANCZOS)

        if color:
            buf = io.BytesIO()
            out.save(buf, format="JPEG", quality=88, optimize=True)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            return f"data:image/jpeg;base64,{b64}"

        if abs(contrast - 1.0) > 0.01:
            out = ImageEnhance.Contrast(out).enhance(contrast)

        if dither:
            out = out.convert("1", dither=Image.Dither.FLOYDSTEINBERG).convert("L")

        buf = io.BytesIO()
        out.save(buf, format="PNG", optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/png;base64,{b64}"
