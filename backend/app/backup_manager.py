from __future__ import annotations

import base64
import copy
import io
import json
import os
import re
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from .config_store import ConfigStore
from .media_store import MediaStore, VideoStore
from .schemas import DashboardConfig, ensure_default_devices

BACKUP_FORMAT_VERSION = 1
CLERE_VERSION = "2.0.0"
PBKDF2_ITERATIONS = 260_000

_SNAPSHOT_NAME_RE = re.compile(r"^config-[A-Za-z0-9_-]+\.json$")
_PHOTO_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
_VIDEO_ASSET_EXTS = {".mp4", ".webm", ".jpg", ".jpeg", ".png"}

_WIDGET_SECRET_KEYS = {
    "owm_api_key",
    "todoist_token",
    "token",
    "api_key",
    "secret",
    "password",
    "application_key",
    "client_key",
}


class BackupError(Exception):
    """Base error for invalid or corrupted backup archives."""

    def __init__(self, message: str, code: str = "invalid_backup") -> None:
        super().__init__(message)
        self.code = code


class BackupPassphraseError(BackupError):
    """Raised when a passphrase is missing or incorrect for an encrypted backup."""

    def __init__(self, message: str, code: str = "invalid_passphrase") -> None:
        super().__init__(message, code=code)


def is_ha_supervisor_env() -> bool:
    return bool(os.environ.get("SUPERVISOR_TOKEN", "").strip())


def _is_supervisor_url(url: str) -> bool:
    u = (url or "").strip().lower()
    return u.startswith("http://supervisor") or u.startswith("https://supervisor")


def _config_uses_ha(cfg: DashboardConfig) -> bool:
    all_pages = list(cfg.pages or []) + list(cfg.tablet_pages or [])
    for page in all_pages:
        for w in page.widgets or []:
            if w.type in ("home_assistant", "ha_camera"):
                return True
            if w.type == "quick_links":
                for link in (w.settings or {}).get("links") or []:
                    if isinstance(link, dict) and "homeassistant" in str(link.get("url", "")).lower():
                        return True
    return False


def _derive_key(passphrase: str, salt: bytes, iterations: int = PBKDF2_ITERATIONS) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=iterations,
    )
    return kdf.derive(passphrase.encode("utf-8"))


def encrypt_json_payload(payload: Dict[str, Any], passphrase: str) -> Dict[str, Any]:
    if not passphrase:
        raise BackupPassphraseError("Passphrase cannot be empty.", code="passphrase_required")
    salt = os.urandom(16)
    nonce = os.urandom(12)
    key = _derive_key(passphrase, salt, PBKDF2_ITERATIONS)
    plaintext = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, None)
    return {
        "clere_encrypted_backup": True,
        "version": BACKUP_FORMAT_VERSION,
        "kdf": "pbkdf2-sha256",
        "iterations": PBKDF2_ITERATIONS,
        "salt": base64.b64encode(salt).decode("ascii"),
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
    }


def decrypt_json_payload(envelope: Dict[str, Any], passphrase: str) -> Dict[str, Any]:
    if not passphrase:
        raise BackupPassphraseError("This backup is encrypted. Please enter the passphrase.", code="passphrase_required")
    try:
        salt = base64.b64decode(envelope["salt"])
        nonce = base64.b64decode(envelope["nonce"])
        ciphertext = base64.b64decode(envelope["ciphertext"])
        iterations = int(envelope.get("iterations", PBKDF2_ITERATIONS))
    except Exception as exc:
        raise BackupError("Encrypted backup payload is malformed.") from exc
    key = _derive_key(passphrase, salt, iterations)
    try:
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, None)
    except InvalidTag as exc:
        raise BackupPassphraseError("Incorrect passphrase.", code="invalid_passphrase") from exc
    try:
        data = json.loads(plaintext.decode("utf-8"))
    except Exception as exc:
        raise BackupError("Decrypted backup payload is not valid JSON.") from exc
    if not isinstance(data, dict):
        raise BackupError("Decrypted backup payload is not a JSON object.")
    return data


def _prepare_config_for_export(
    cfg: DashboardConfig,
    *,
    scrub_secrets: bool,
) -> Tuple[Dict[str, Any], bool]:
    """Dump DashboardConfig to dict, always stripping ephemeral HA Supervisor token."""
    data = cfg.model_dump(mode="json")
    sup_tok = os.environ.get("SUPERVISOR_TOKEN", "").strip()
    ha = data.get("home_assistant")
    ha_supervisor_managed = False

    if isinstance(ha, dict):
        ha_url = str(ha.get("url") or "")
        ha_tok = str(ha.get("token") or "")
        if _is_supervisor_url(ha_url) or (sup_tok and ha_tok == sup_tok):
            ha_supervisor_managed = True
            if sup_tok and ha_tok == sup_tok:
                ha["token"] = ""
            elif _is_supervisor_url(ha_url):
                ha["token"] = ""

    if scrub_secrets:
        if isinstance(ha, dict):
            ha["token"] = ""
        hue = data.get("philips_hue")
        if isinstance(hue, dict) and isinstance(hue.get("bridges"), list):
            for bridge in hue["bridges"]:
                if isinstance(bridge, dict):
                    bridge["application_key"] = ""
                    if "client_key" in bridge:
                        bridge["client_key"] = ""
        ai = data.get("ai")
        if isinstance(ai, dict):
            ai["api_key"] = ""
        for page_list_key in ("pages", "tablet_pages"):
            pages = data.get(page_list_key)
            if not isinstance(pages, list):
                continue
            for page in pages:
                if not isinstance(page, dict):
                    continue
                for widget in page.get("widgets") or []:
                    if not isinstance(widget, dict):
                        continue
                    settings = widget.get("settings")
                    if not isinstance(settings, dict):
                        continue
                    for k in list(settings.keys()):
                        lk = k.lower()
                        if lk in _WIDGET_SECRET_KEYS or lk.endswith(("_token", "_api_key", "_secret", "_password")):
                            if isinstance(settings[k], str):
                                settings[k] = ""
                        elif lk == "ical_urls" and isinstance(settings[k], list):
                            settings[k] = []

    return data, ha_supervisor_managed


def get_backup_inventory(
    store: ConfigStore,
    media_store: MediaStore,
    video_store: VideoStore,
) -> Dict[str, Any]:
    """Return current instance stats to inform the Export UI."""
    cfg = store.load()
    photos = media_store.list_photos()
    videos = video_store.list_videos()
    photos_bytes = sum(int(p.get("size_bytes", 0)) for p in photos)
    videos_bytes = sum(int(v.get("size_bytes", 0)) for v in videos)
    for v in videos:
        poster = video_store.get_poster_path(v["id"])
        if poster and poster.exists():
            videos_bytes += poster.stat().st_size
    return {
        "clere_version": CLERE_VERSION,
        "environment": "ha_addon" if is_ha_supervisor_env() else "standalone",
        "counts": {
            "devices": len(cfg.devices or []),
            "eink_pages": len(cfg.pages or []),
            "tablet_pages": len(cfg.tablet_pages or []),
            "photos": len(photos),
            "photos_bytes": photos_bytes,
            "videos": len(videos),
            "videos_bytes": videos_bytes,
        },
    }


def create_backup(
    store: ConfigStore,
    media_store: MediaStore,
    video_store: VideoStore,
    *,
    fmt: str = "zip",
    include_photos: bool = True,
    include_videos: bool = True,
    scrub_secrets: bool = False,
    passphrase: Optional[str] = None,
) -> Tuple[bytes, str, str]:
    """Build a backup archive (.zip) or config-only (.json).

    Returns (payload_bytes, filename, media_type).
    """
    fmt_clean = (fmt or "zip").strip().lower()
    if fmt_clean not in ("zip", "json"):
        raise BackupError(f"Unsupported backup format '{fmt_clean}'. Use 'zip' or 'json'.")

    cfg = store.load()
    cfg_dict, ha_supervisor_managed = _prepare_config_for_export(cfg, scrub_secrets=scrub_secrets)
    ts_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")
    ts_slug = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")

    use_encryption = bool(passphrase and passphrase.strip()) and not scrub_secrets
    clean_pass = (passphrase or "").strip()

    photos_list = media_store.list_photos() if (fmt_clean == "zip" and include_photos) else []
    videos_list = video_store.list_videos() if (fmt_clean == "zip" and include_videos) else []

    photos_bytes = 0
    photo_files: List[Tuple[str, Path]] = []
    if fmt_clean == "zip" and include_photos and media_store.directory.exists():
        for item in photos_list:
            fname = Path(str(item.get("filename", ""))).name
            if not fname:
                continue
            p = media_store.directory / fname
            if p.is_file():
                photo_files.append((fname, p))
                photos_bytes += p.stat().st_size

    videos_bytes = 0
    video_files: List[Tuple[str, Path]] = []
    if fmt_clean == "zip" and include_videos and video_store.directory.exists():
        for p in sorted(video_store.directory.iterdir()):
            if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in _VIDEO_ASSET_EXTS:
                video_files.append((p.name, p))
                videos_bytes += p.stat().st_size

    manifest: Dict[str, Any] = {
        "format_version": BACKUP_FORMAT_VERSION,
        "clere_version": CLERE_VERSION,
        "created_at": ts_iso,
        "source_env": "ha_addon" if (is_ha_supervisor_env() or ha_supervisor_managed) else "standalone",
        "ha_supervisor_managed": ha_supervisor_managed,
        "secrets_scrubbed": bool(scrub_secrets),
        "encrypted": use_encryption,
        "sections": {
            "config": True,
            "photos": bool(fmt_clean == "zip" and include_photos),
            "videos": bool(fmt_clean == "zip" and include_videos),
        },
        "counts": {
            "devices": len(cfg.devices or []),
            "eink_pages": len(cfg.pages or []),
            "tablet_pages": len(cfg.tablet_pages or []),
            "photos": len(photo_files),
            "photos_bytes": photos_bytes,
            "videos": len(videos_list),
            "videos_bytes": videos_bytes,
        },
    }

    if fmt_clean == "json":
        envelope: Dict[str, Any] = {
            "clere_backup": True,
            "manifest": manifest,
        }
        if use_encryption:
            envelope["encrypted_config"] = encrypt_json_payload(cfg_dict, clean_pass)
        else:
            envelope["config"] = cfg_dict
        raw = (json.dumps(envelope, indent=2) + "\n").encode("utf-8")
        return raw, f"clere-config-{ts_slug}.json", "application/json"

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest, indent=2) + "\n")
        if use_encryption:
            enc = encrypt_json_payload(cfg_dict, clean_pass)
            zf.writestr("config.enc", json.dumps(enc, indent=2) + "\n")
        else:
            zf.writestr("config.json", json.dumps(cfg_dict, indent=2) + "\n")

        if include_photos:
            zf.writestr("photos/index.json", json.dumps(photos_list, indent=2) + "\n")
            for fname, fpath in photo_files:
                zf.write(fpath, arcname=f"photos/{fname}", compress_type=zipfile.ZIP_STORED)

        if include_videos:
            mf_path = video_store.directory / "manifest.json"
            if mf_path.is_file():
                zf.write(mf_path, arcname="videos/manifest.json")
            else:
                zf.writestr("videos/manifest.json", "[]\n")
            for fname, fpath in video_files:
                zf.write(fpath, arcname=f"videos/{fname}", compress_type=zipfile.ZIP_STORED)

    return buf.getvalue(), f"clere-backup-{ts_slug}.zip", "application/zip"


def _validate_zip_member(name: str) -> str:
    if name.startswith("/") or "\\" in name or ".." in Path(name).parts:
        raise BackupError(f"Unsafe path in backup archive: {name}")
    return name


def _parse_backup_archive(
    raw_bytes: bytes,
    passphrase: Optional[str] = None,
) -> Dict[str, Any]:
    """Parse a .zip or .json backup into a normalized structure.

    If the archive is encrypted and no passphrase was provided, returns
    a partial dict with `needs_passphrase=True` so the caller can prompt the user.
    """
    if not raw_bytes:
        raise BackupError("Backup file is empty.")

    clean_pass = (passphrase or "").strip()

    # 1. ZIP bundle
    if zipfile.is_zipfile(io.BytesIO(raw_bytes)):
        try:
            zf = zipfile.ZipFile(io.BytesIO(raw_bytes), mode="r")
        except zipfile.BadZipFile as exc:
            raise BackupError("Backup ZIP file is corrupted.") from exc

        with zf:
            names = [_validate_zip_member(n) for n in zf.namelist()]
            name_set = set(names)

            manifest: Dict[str, Any] = {}
            if "manifest.json" in name_set:
                try:
                    manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
                except Exception as exc:
                    raise BackupError("Backup manifest.json is invalid.") from exc

            has_enc = "config.enc" in name_set
            has_plain = "config.json" in name_set
            if not has_enc and not has_plain:
                raise BackupError("Backup ZIP does not contain config.json or config.enc.")

            photo_members = [
                n for n in names
                if n.startswith("photos/") and not n.endswith("/") and Path(n).suffix.lower() in _PHOTO_EXTS
            ]
            video_members = [
                n for n in names
                if n.startswith("videos/") and not n.endswith("/") and Path(n).suffix.lower() in _VIDEO_ASSET_EXTS
            ]
            photos_bytes = sum(zf.getinfo(n).file_size for n in photo_members)
            videos_bytes = sum(zf.getinfo(n).file_size for n in video_members)
            video_count = sum(
                1 for n in video_members if Path(n).suffix.lower() in VideoStore.ALLOWED_EXTS
            )

            has_photos_section = bool(
                (manifest.get("sections") or {}).get("photos")
                or "photos/index.json" in name_set
                or photo_members
            )
            has_videos_section = bool(
                (manifest.get("sections") or {}).get("videos")
                or "videos/manifest.json" in name_set
                or video_members
            )

            if has_enc and not clean_pass:
                return {
                    "format": "zip",
                    "encrypted": True,
                    "needs_passphrase": True,
                    "manifest": manifest,
                    "config_dict": None,
                    "config": None,
                    "has_photos": has_photos_section,
                    "has_videos": has_videos_section,
                    "photos_count": len(photo_members),
                    "photos_bytes": photos_bytes,
                    "videos_count": video_count,
                    "videos_bytes": videos_bytes,
                }

            if has_enc:
                try:
                    enc_obj = json.loads(zf.read("config.enc").decode("utf-8"))
                except Exception as exc:
                    raise BackupError("Encrypted config.enc is malformed.") from exc
                cfg_dict = decrypt_json_payload(enc_obj, clean_pass)
            else:
                try:
                    cfg_dict = json.loads(zf.read("config.json").decode("utf-8"))
                except Exception as exc:
                    raise BackupError("config.json inside backup is not valid JSON.") from exc

            try:
                cfg = ensure_default_devices(DashboardConfig.model_validate(cfg_dict))
            except Exception as exc:
                raise BackupError(f"Backup configuration failed validation: {exc}") from exc

            return {
                "format": "zip",
                "encrypted": has_enc,
                "needs_passphrase": False,
                "manifest": manifest,
                "config_dict": cfg_dict,
                "config": cfg,
                "has_photos": has_photos_section,
                "has_videos": has_videos_section,
                "photos_count": len(photo_members),
                "photos_bytes": photos_bytes,
                "videos_count": video_count,
                "videos_bytes": videos_bytes,
            }

    # 2. JSON envelope or raw DashboardConfig JSON
    try:
        parsed = json.loads(raw_bytes.decode("utf-8"))
    except Exception as exc:
        raise BackupError("File is neither a valid ZIP archive nor valid JSON.") from exc

    if not isinstance(parsed, dict):
        raise BackupError("Backup JSON must be an object.")

    if parsed.get("clere_backup"):
        manifest = parsed.get("manifest") if isinstance(parsed.get("manifest"), dict) else {}
        if "encrypted_config" in parsed:
            if not clean_pass:
                return {
                    "format": "json",
                    "encrypted": True,
                    "needs_passphrase": True,
                    "manifest": manifest,
                    "config_dict": None,
                    "config": None,
                    "has_photos": False,
                    "has_videos": False,
                    "photos_count": 0,
                    "photos_bytes": 0,
                    "videos_count": 0,
                    "videos_bytes": 0,
                }
            cfg_dict = decrypt_json_payload(parsed["encrypted_config"], clean_pass)
            encrypted = True
        elif isinstance(parsed.get("config"), dict):
            cfg_dict = parsed["config"]
            encrypted = False
        else:
            raise BackupError("Backup JSON envelope is missing config data.")
        fmt = "json"
    elif parsed.get("clere_encrypted_backup"):
        if not clean_pass:
            return {
                "format": "json",
                "encrypted": True,
                "needs_passphrase": True,
                "manifest": {},
                "config_dict": None,
                "config": None,
                "has_photos": False,
                "has_videos": False,
                "photos_count": 0,
                "photos_bytes": 0,
                "videos_count": 0,
                "videos_bytes": 0,
            }
        cfg_dict = decrypt_json_payload(parsed, clean_pass)
        manifest = {}
        encrypted = True
        fmt = "json"
    else:
        # Raw DashboardConfig JSON (e.g., downloaded local snapshot or config.json)
        cfg_dict = parsed
        manifest = {}
        encrypted = False
        fmt = "raw_config"

    try:
        cfg = ensure_default_devices(DashboardConfig.model_validate(cfg_dict))
    except Exception as exc:
        raise BackupError(f"Backup configuration failed validation: {exc}") from exc

    return {
        "format": fmt,
        "encrypted": encrypted,
        "needs_passphrase": False,
        "manifest": manifest,
        "config_dict": cfg_dict,
        "config": cfg,
        "has_photos": False,
        "has_videos": False,
        "photos_count": 0,
        "photos_bytes": 0,
        "videos_count": 0,
        "videos_bytes": 0,
    }


def _build_notices(parsed: Dict[str, Any]) -> List[Dict[str, str]]:
    """Build helpful, non-intrusive cross-instance & secrets notices."""
    notices: List[Dict[str, str]] = []
    manifest = parsed.get("manifest") or {}
    cfg: Optional[DashboardConfig] = parsed.get("config")
    target_is_ha = is_ha_supervisor_env()

    if manifest.get("secrets_scrubbed"):
        notices.append({
            "level": "info",
            "code": "secrets_scrubbed",
            "message": "Secrets were scrubbed from this backup. Re-enter any API keys or integration tokens in Settings after restoring.",
        })

    if cfg is not None:
        ha_url = (cfg.home_assistant.url or "").strip()
        ha_tok = (cfg.home_assistant.token or "").strip()
        from_ha_sup = bool(manifest.get("ha_supervisor_managed") or _is_supervisor_url(ha_url))
        uses_ha = _config_uses_ha(cfg)

        if not target_is_ha and from_ha_sup:
            msg = (
                "This backup used Home Assistant Add-on Supervisor auth. "
                "Its URL will be reset to http://homeassistant.local:8123 — "
                "update your Home Assistant URL and add a Long-Lived Access Token in Settings → Home Assistant."
            )
            notices.append({"level": "warning", "code": "ha_credentials_needed", "message": msg})
        elif not target_is_ha and uses_ha and not ha_tok and not manifest.get("secrets_scrubbed"):
            notices.append({
                "level": "info",
                "code": "ha_token_empty",
                "message": "Your layout includes Home Assistant widgets, but no HA token is saved in this backup. Add a Long-Lived Access Token in Settings → Home Assistant.",
            })
        elif target_is_ha and not ha_tok:
            notices.append({
                "level": "info",
                "code": "ha_auto_wired",
                "message": "Running on Home Assistant Add-on: Home Assistant connection will be wired automatically via Supervisor.",
            })

    return notices


def inspect_backup(
    raw_bytes: bytes,
    passphrase: Optional[str] = None,
) -> Dict[str, Any]:
    """Inspect a backup file without modifying any server state."""
    parsed = _parse_backup_archive(raw_bytes, passphrase=passphrase)
    manifest = parsed.get("manifest") or {}

    if parsed["needs_passphrase"]:
        return {
            "valid": True,
            "format": parsed["format"],
            "encrypted": True,
            "needs_passphrase": True,
            "created_at": manifest.get("created_at", ""),
            "clere_version": manifest.get("clere_version", ""),
            "source_env": manifest.get("source_env", "unknown"),
            "secrets_scrubbed": bool(manifest.get("secrets_scrubbed", False)),
            "available_sections": {
                "config": True,
                "photos": parsed["has_photos"],
                "videos": parsed["has_videos"],
            },
            "counts": manifest.get("counts") or {
                "photos": parsed["photos_count"],
                "photos_bytes": parsed["photos_bytes"],
                "videos": parsed["videos_count"],
                "videos_bytes": parsed["videos_bytes"],
            },
            "notices": [],
        }

    cfg: DashboardConfig = parsed["config"]
    return {
        "valid": True,
        "format": parsed["format"],
        "encrypted": parsed["encrypted"],
        "needs_passphrase": False,
        "created_at": manifest.get("created_at", ""),
        "clere_version": manifest.get("clere_version", ""),
        "source_env": manifest.get("source_env", "unknown"),
        "secrets_scrubbed": bool(manifest.get("secrets_scrubbed", False)),
        "available_sections": {
            "config": True,
            "photos": parsed["has_photos"],
            "videos": parsed["has_videos"],
        },
        "counts": {
            "devices": len(cfg.devices or []),
            "eink_pages": len(cfg.pages or []),
            "tablet_pages": len(cfg.tablet_pages or []),
            "photos": parsed["photos_count"],
            "photos_bytes": parsed["photos_bytes"],
            "videos": parsed["videos_count"],
            "videos_bytes": parsed["videos_bytes"],
        },
        "notices": _build_notices(parsed),
    }


def _save_pre_restore_snapshot(store: ConfigStore) -> Optional[str]:
    if not store.path.exists():
        return None
    backup_dir = store.path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    snap_name = f"config-pre-restore-{ts}.json"
    dst = backup_dir / snap_name
    if dst.exists():
        snap_name = f"config-pre-restore-{ts}-{os.urandom(2).hex()}.json"
        dst = backup_dir / snap_name
    shutil.copy2(store.path, dst)
    return snap_name


def _restore_photos_from_zip(
    zf: zipfile.ZipFile,
    media_store: MediaStore,
    *,
    replace_media: bool,
) -> int:
    media_store.directory.mkdir(parents=True, exist_ok=True)
    names = [_validate_zip_member(n) for n in zf.namelist()]
    photo_members = [
        n for n in names
        if n.startswith("photos/") and not n.endswith("/") and Path(n).suffix.lower() in _PHOTO_EXTS
    ]

    imported_index: List[Dict[str, Any]] = []
    if "photos/index.json" in names:
        try:
            raw_idx = json.loads(zf.read("photos/index.json").decode("utf-8"))
            if isinstance(raw_idx, list):
                imported_index = [x for x in raw_idx if isinstance(x, dict) and x.get("id") and x.get("filename")]
        except Exception:
            imported_index = []

    imported_filenames = set()
    restored_count = 0
    for member in photo_members:
        fname = Path(member).name
        if not fname or fname.startswith("."):
            continue
        dst = media_store.directory / fname
        dst.write_bytes(zf.read(member))
        imported_filenames.add(fname)
        restored_count += 1

    existing_index = media_store._load_index()
    if replace_media:
        for item in existing_index:
            old_fname = Path(str(item.get("filename", ""))).name
            if old_fname and old_fname not in imported_filenames:
                (media_store.directory / old_fname).unlink(missing_ok=True)
        merged_index = [
            item for item in imported_index
            if (media_store.directory / Path(str(item.get("filename", ""))).name).is_file()
        ]
    else:
        by_id: Dict[str, Dict[str, Any]] = {}
        for item in existing_index:
            if item.get("id"):
                by_id[str(item["id"])] = item
        for item in imported_index:
            fname = Path(str(item.get("filename", ""))).name
            if fname and (media_store.directory / fname).is_file():
                clean_item = copy.deepcopy(item)
                clean_item["filename"] = fname
                by_id[str(item["id"])] = clean_item
        merged_index = list(by_id.values())

    media_store._save_index(merged_index)
    return restored_count


def _restore_videos_from_zip(
    zf: zipfile.ZipFile,
    video_store: VideoStore,
    *,
    replace_media: bool,
) -> int:
    video_store.directory.mkdir(parents=True, exist_ok=True)
    names = [_validate_zip_member(n) for n in zf.namelist()]
    video_members = [
        n for n in names
        if n.startswith("videos/") and not n.endswith("/") and Path(n).suffix.lower() in _VIDEO_ASSET_EXTS
    ]

    imported_manifest: List[Dict[str, Any]] = []
    if "videos/manifest.json" in names:
        try:
            raw_mf = json.loads(zf.read("videos/manifest.json").decode("utf-8"))
            if isinstance(raw_mf, list):
                imported_manifest = [x for x in raw_mf if isinstance(x, dict) and x.get("id")]
        except Exception:
            imported_manifest = []

    imported_filenames = set()
    restored_videos = 0
    for member in video_members:
        fname = Path(member).name
        if not fname or fname.startswith("."):
            continue
        dst = video_store.directory / fname
        dst.write_bytes(zf.read(member))
        imported_filenames.add(fname)
        if Path(fname).suffix.lower() in VideoStore.ALLOWED_EXTS:
            restored_videos += 1

    if replace_media:
        for p in list(video_store.directory.iterdir()):
            if p.is_file() and not p.name.startswith(".") and p.suffix.lower() in _VIDEO_ASSET_EXTS:
                if p.name not in imported_filenames:
                    p.unlink(missing_ok=True)
        merged_manifest = imported_manifest
    else:
        existing_manifest = video_store._load_manifest()
        by_id: Dict[str, Dict[str, Any]] = {}
        for item in existing_manifest:
            if item.get("id"):
                by_id[str(item["id"])] = item
        for item in imported_manifest:
            by_id[str(item["id"])] = copy.deepcopy(item)
        merged_manifest = list(by_id.values())

    video_store._save_manifest(merged_manifest)
    return restored_videos


def restore_backup(
    store: ConfigStore,
    media_store: MediaStore,
    video_store: VideoStore,
    raw_bytes: bytes,
    *,
    passphrase: Optional[str] = None,
    restore_config: bool = True,
    restore_photos: bool = True,
    restore_videos: bool = True,
    replace_media: bool = False,
) -> Dict[str, Any]:
    """Validate and apply a backup archive to the current Clere instance."""
    parsed = _parse_backup_archive(raw_bytes, passphrase=passphrase)
    if parsed["needs_passphrase"]:
        raise BackupPassphraseError("This backup is encrypted. Please enter the passphrase.", code="passphrase_required")

    notices = _build_notices(parsed)
    pre_restore_snapshot: Optional[str] = None
    saved_config: Optional[DashboardConfig] = None
    restored_photos_count = 0
    restored_videos_count = 0

    if restore_config:
        cfg: DashboardConfig = parsed["config"]
        if not cfg.pages:
            raise BackupError("Backup configuration has no pages.")
        if not is_ha_supervisor_env() and _is_supervisor_url(cfg.home_assistant.url):
            cfg.home_assistant.url = "http://homeassistant.local:8123"
            cfg.home_assistant.token = ""
        pre_restore_snapshot = _save_pre_restore_snapshot(store)
        store.save(cfg)
        saved_config = store.load()

    if parsed["format"] == "zip" and (restore_photos or restore_videos):
        with zipfile.ZipFile(io.BytesIO(raw_bytes), mode="r") as zf:
            if restore_photos and parsed["has_photos"]:
                restored_photos_count = _restore_photos_from_zip(
                    zf, media_store, replace_media=replace_media
                )
            if restore_videos and parsed["has_videos"]:
                restored_videos_count = _restore_videos_from_zip(
                    zf, video_store, replace_media=replace_media
                )

    return {
        "restored": True,
        "restored_config": bool(restore_config),
        "restored_photos": restored_photos_count,
        "restored_videos": restored_videos_count,
        "pre_restore_snapshot": pre_restore_snapshot,
        "notices": notices,
        "config": saved_config.model_dump(mode="json") if saved_config else None,
    }


def list_local_snapshots(store: ConfigStore) -> List[Dict[str, Any]]:
    backup_dir = store.path.parent / "backups"
    if not backup_dir.exists():
        return []
    out: List[Dict[str, Any]] = []
    for p in sorted(backup_dir.glob("config-*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        if not p.is_file() or not _SNAPSHOT_NAME_RE.match(p.name):
            continue
        st = p.stat()
        kind = "pre-restore" if "pre-restore" in p.name else "auto"
        out.append({
            "name": p.name,
            "kind": kind,
            "size_bytes": st.st_size,
            "modified_at": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).isoformat(timespec="seconds"),
        })
    return out


def get_local_snapshot_path(store: ConfigStore, name: str) -> Path:
    if not _SNAPSHOT_NAME_RE.match(name or ""):
        raise BackupError("Invalid snapshot filename.")
    p = (store.path.parent / "backups" / name).resolve()
    backup_dir = (store.path.parent / "backups").resolve()
    if p.parent != backup_dir or not p.is_file():
        raise BackupError("Snapshot not found.", code="not_found")
    return p


def restore_local_snapshot(store: ConfigStore, name: str) -> Dict[str, Any]:
    snap_path = get_local_snapshot_path(store, name)
    raw = snap_path.read_bytes()
    try:
        cfg_dict = json.loads(raw.decode("utf-8"))
        cfg = ensure_default_devices(DashboardConfig.model_validate(cfg_dict))
    except Exception as exc:
        raise BackupError(f"Snapshot failed validation: {exc}") from exc
    if not cfg.pages:
        raise BackupError("Snapshot has no pages.")
    pre_snap = _save_pre_restore_snapshot(store)
    store.save(cfg)
    loaded = store.load()
    return {
        "restored": True,
        "snapshot": name,
        "pre_restore_snapshot": pre_snap,
        "config": loaded.model_dump(mode="json"),
    }
