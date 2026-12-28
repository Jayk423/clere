from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import main as app_main
from app.backup_manager import (
    BackupError,
    BackupPassphraseError,
    create_backup,
    inspect_backup,
    list_local_snapshots,
    restore_backup,
    restore_local_snapshot,
)
from app.config_store import ConfigStore
from app.media_store import MediaStore, VideoStore


def _make_png_bytes(color=(120, 180, 220)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), color).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture()
def stores(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    monkeypatch.setenv("CLERE_DISABLE_SCHEDULER", "1")
    cfg_store = ConfigStore(tmp_path / "config" / "config.json")
    photo_store = MediaStore(tmp_path / "media")
    vid_store = VideoStore(tmp_path / "videos")
    cfg = cfg_store.load()
    cfg.location.location_name = "Boston"
    cfg.home_assistant.url = "http://ha.local:8123"
    cfg.home_assistant.token = "llat-secret-token"
    cfg.ai.api_key = "gemini-secret-key"
    cfg.philips_hue.bridges = []
    cfg_store.save(cfg)
    return cfg_store, photo_store, vid_store


def test_full_zip_backup_inspect_and_restore_merge_and_replace(stores, tmp_path: Path):
    cfg_store, photo_store, vid_store = stores
    p1 = photo_store.save_photo(_make_png_bytes((10, 20, 30)), "sunset.png")
    vid_store.directory.mkdir(parents=True, exist_ok=True)
    (vid_store.directory / "waves.mp4").write_bytes(b"fake-mp4-data")
    (vid_store.directory / "waves.jpg").write_bytes(b"fake-jpg-poster")
    vid_store._save_manifest([{"id": "waves", "name": "Ocean Waves", "duration_s": 12.0}])

    raw_zip, fname, media_type = create_backup(
        cfg_store, photo_store, vid_store, fmt="zip", include_photos=True, include_videos=True
    )
    assert fname.endswith(".zip")
    assert media_type == "application/zip"

    info = inspect_backup(raw_zip)
    assert info["valid"] is True
    assert info["format"] == "zip"
    assert info["encrypted"] is False
    assert info["available_sections"] == {"config": True, "photos": True, "videos": True}
    assert info["counts"]["photos"] == 1
    assert info["counts"]["videos"] == 1

    # Restore onto a fresh target instance that already has its own local photo & video
    target_cfg = ConfigStore(tmp_path / "target" / "config.json")
    target_photos = MediaStore(tmp_path / "target" / "media")
    target_videos = VideoStore(tmp_path / "target" / "videos")
    target_cfg.load()
    local_photo = target_photos.save_photo(_make_png_bytes((200, 10, 10)), "local.png")
    target_videos.directory.mkdir(parents=True, exist_ok=True)
    (target_videos.directory / "localvid.mp4").write_bytes(b"local-mp4")
    target_videos._save_manifest([{"id": "localvid", "name": "Local Vid"}])

    # Default restore: MERGE media
    res = restore_backup(
        target_cfg, target_photos, target_videos, raw_zip,
        restore_config=True, restore_photos=True, restore_videos=True, replace_media=False,
    )
    assert res["restored"] is True
    assert res["pre_restore_snapshot"] is not None
    assert target_cfg.load().location.location_name == "Boston"
    assert target_cfg.load().home_assistant.token == "llat-secret-token"
    assert len(target_photos.list_photos()) == 2
    assert target_photos.get_photo_path(p1["id"]) is not None
    assert target_photos.get_photo_path(local_photo["id"]) is not None
    assert {v["id"] for v in target_videos.list_videos()} == {"waves", "localvid"}

    # Clean replace: removes local-only media
    restore_backup(
        target_cfg, target_photos, target_videos, raw_zip,
        restore_config=False, restore_photos=True, restore_videos=True, replace_media=True,
    )
    assert [p["id"] for p in target_photos.list_photos()] == [p1["id"]]
    assert [v["id"] for v in target_videos.list_videos()] == ["waves"]


def test_encrypted_zip_and_json_backup(stores, tmp_path: Path):
    cfg_store, photo_store, vid_store = stores
    raw_zip, _, _ = create_backup(
        cfg_store, photo_store, vid_store, fmt="zip", passphrase="correct-horse-battery"
    )

    # Without passphrase -> needs_passphrase
    locked = inspect_backup(raw_zip)
    assert locked["encrypted"] is True
    assert locked["needs_passphrase"] is True

    # Wrong passphrase -> BackupPassphraseError
    with pytest.raises(BackupPassphraseError) as exc_info:
        inspect_backup(raw_zip, passphrase="wrong-password")
    assert exc_info.value.code == "invalid_passphrase"

    # Correct passphrase -> succeeds
    unlocked = inspect_backup(raw_zip, passphrase="correct-horse-battery")
    assert unlocked["needs_passphrase"] is False
    assert unlocked["counts"]["devices"] >= 1

    # Encrypted JSON format also round-trips
    raw_json, jname, _ = create_backup(
        cfg_store, photo_store, vid_store, fmt="json", passphrase="my-json-pass"
    )
    assert jname.endswith(".json")
    assert b"llat-secret-token" not in raw_json
    assert inspect_backup(raw_json)["needs_passphrase"] is True
    target_cfg = ConfigStore(tmp_path / "enc_target" / "config.json")
    target_cfg.load()
    res = restore_backup(
        target_cfg, MediaStore(tmp_path / "enc_target" / "m"), VideoStore(tmp_path / "enc_target" / "v"),
        raw_json, passphrase="my-json-pass",
    )
    assert res["restored"] is True
    assert target_cfg.load().ai.api_key == "gemini-secret-key"


def test_scrub_secrets_strips_tokens(stores):
    cfg_store, photo_store, vid_store = stores
    raw_json, _, _ = create_backup(
        cfg_store, photo_store, vid_store, fmt="json", scrub_secrets=True
    )
    assert b"llat-secret-token" not in raw_json
    assert b"gemini-secret-key" not in raw_json
    info = inspect_backup(raw_json)
    assert info["secrets_scrubbed"] is True
    assert any(n["code"] == "secrets_scrubbed" for n in info["notices"])


def test_ha_addon_to_standalone_strips_supervisor_token_and_resets_url(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "ephemeral-sup-token-123")
    monkeypatch.setenv("HOME_ASSISTANT_URL", "http://supervisor/core")

    ha_store = ConfigStore(tmp_path / "ha" / "config.json")
    ha_store.load()
    raw_zip, _, _ = create_backup(
        ha_store, MediaStore(tmp_path / "ha" / "m"), VideoStore(tmp_path / "ha" / "v"), fmt="zip"
    )
    assert b"ephemeral-sup-token-123" not in raw_zip

    # Now switch to a standalone environment and inspect + restore
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    monkeypatch.delenv("HOME_ASSISTANT_URL", raising=False)

    info = inspect_backup(raw_zip)
    assert info["source_env"] == "ha_addon"
    assert any(n["code"] == "ha_credentials_needed" for n in info["notices"])

    standalone_store = ConfigStore(tmp_path / "standalone" / "config.json")
    standalone_store.load()
    restore_backup(
        standalone_store, MediaStore(tmp_path / "standalone" / "m"), VideoStore(tmp_path / "standalone" / "v"),
        raw_zip,
    )
    loaded = standalone_store.load()
    assert loaded.home_assistant.url == "http://homeassistant.local:8123"
    assert loaded.home_assistant.token == ""


def test_zip_slip_rejected():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("../evil.txt", "boom")
        zf.writestr("config.json", "{}")
    with pytest.raises(BackupError):
        inspect_backup(buf.getvalue())


def test_local_snapshots_and_api_routes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("CLERE_DISABLE_SCHEDULER", "1")
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    monkeypatch.delenv("STUDIO_PASSWORD", raising=False)

    test_store = ConfigStore(tmp_path / "api" / "config.json")
    test_media = MediaStore(tmp_path / "api" / "media")
    test_videos = VideoStore(tmp_path / "api" / "videos")
    cfg = test_store.load()
    cfg.location.location_name = "InitialCity"
    test_store.save(cfg)

    monkeypatch.setattr(app_main, "store", test_store)
    monkeypatch.setattr(app_main, "media_store", test_media)
    monkeypatch.setattr(app_main, "video_store", test_videos)

    client = TestClient(app_main.app)

    # Inventory
    r = client.get("/api/backup/inventory")
    assert r.status_code == 200
    assert r.json()["counts"]["devices"] >= 1

    # Export via POST
    r = client.post("/api/backup/export", json={"format": "zip", "include_photos": True, "include_videos": True})
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/zip"
    zip_bytes = r.content

    # Mutate current config
    cfg2 = test_store.load()
    cfg2.location.location_name = "ChangedCity"
    test_store.save(cfg2)
    assert test_store.load().location.location_name == "ChangedCity"

    # Inspect via API
    r = client.post("/api/backup/inspect", files={"file": ("backup.zip", zip_bytes, "application/zip")})
    assert r.status_code == 200
    assert r.json()["valid"] is True

    # Restore via API
    r = client.post(
        "/api/backup/restore",
        files={"file": ("backup.zip", zip_bytes, "application/zip")},
        data={"restore_config": "true", "restore_photos": "true", "restore_videos": "true"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["restored"] is True
    assert body["pre_restore_snapshot"] is not None
    assert test_store.load().location.location_name == "InitialCity"

    # Snapshots list + restore pre-restore snapshot back to ChangedCity
    snaps = client.get("/api/backup/snapshots").json()["snapshots"]
    assert any(s["name"] == body["pre_restore_snapshot"] for s in snaps)

    r = client.get(f"/api/backup/snapshots/{body['pre_restore_snapshot']}")
    assert r.status_code == 200
    assert json.loads(r.content)["location"]["location_name"] == "ChangedCity"

    r = client.post(f"/api/backup/snapshots/{body['pre_restore_snapshot']}/restore")
    assert r.status_code == 200
    assert test_store.load().location.location_name == "ChangedCity"
