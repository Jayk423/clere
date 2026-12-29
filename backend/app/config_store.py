from __future__ import annotations

import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

from .schemas import DashboardConfig, build_default_config, build_default_tablet_pages, ensure_default_devices


def get_config_path() -> Path:
    return Path(
        os.environ.get("DASHBOARDS_CONFIG_PATH")
        or os.environ.get("CLERE_CONFIG_PATH")
        or "/etc/dashboards/config.json"
    )


def get_output_dir() -> Path:
    return Path(
        os.environ.get("DASHBOARDS_OUTPUT_DIR")
        or os.environ.get("CLERE_OUTPUT_DIR")
        or "/var/www/dashboards"
    )


class ConfigStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or get_config_path()

    def load(self) -> DashboardConfig:
        if not self.path.exists():
            cfg = ensure_default_devices(build_default_config())
            try:
                self.save(cfg)
            except OSError:
                pass
            return cfg
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        cfg = DashboardConfig.model_validate(raw)
        if not cfg.tablet_pages:
            cfg.tablet_pages = build_default_tablet_pages(cfg.location)
        # Home Assistant Add-on zero-config auto-wiring via SUPERVISOR_TOKEN
        sup_tok = os.environ.get("SUPERVISOR_TOKEN", "").strip()
        if sup_tok and not (cfg.home_assistant.token or "").strip():
            cfg.home_assistant.url = os.environ.get("HOME_ASSISTANT_URL", "http://supervisor/core").strip() or "http://supervisor/core"
            cfg.home_assistant.token = sup_tok
        # Normalize policy priorities to sequential 1..N when uninitialized or duplicated
        if cfg.mdm_policies:
            prios = [p.priority for p in cfg.mdm_policies]
            if len(set(prios)) != len(prios) or all(pr == 100 for pr in prios):
                cfg.mdm_policies.sort(key=lambda p: p.priority)
                for idx, pol in enumerate(cfg.mdm_policies, start=1):
                    pol.priority = idx
        return ensure_default_devices(cfg)

    def save(self, config: DashboardConfig) -> DashboardConfig:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            backup_dir = self.path.parent / "backups"
            backup_dir.mkdir(parents=True, exist_ok=True)
            ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            backup_file = backup_dir / f"config-{ts}.json"
            shutil.copy2(self.path, backup_file)
            try:
                os.chmod(backup_file, 0o600)
            except OSError:
                pass
            auto_backups = sorted(
                p for p in backup_dir.glob("config-*.json") if "pre-restore" not in p.name
            )
            for old in auto_backups[:-15]:
                old.unlink(missing_ok=True)
            pre_backups = sorted(backup_dir.glob("config-pre-restore-*.json"))
            for old in pre_backups[:-10]:
                old.unlink(missing_ok=True)

        tmp_path = self.path.with_suffix(".json.tmp")
        payload = json.dumps(config.model_dump(mode="json"), indent=2)
        tmp_path.write_text(payload + "\n", encoding="utf-8")
        try:
            os.chmod(tmp_path, 0o600)
        except OSError:
            pass
        os.replace(tmp_path, self.path)
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass
        return config
