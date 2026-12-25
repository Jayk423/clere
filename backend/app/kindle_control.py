from __future__ import annotations

import asyncio
import ipaddress
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, Literal, Optional


DeviceAction = Literal[
    "start",
    "stop",
    "refresh",
    "fast_refresh",
    "deep_clean",
    "sync_meta",
    "frontlight",
    "autostart_on",
    "autostart_off",
    "standby_toggle",
    "reboot",
]


_TELEMETRY_CACHE: Dict[str, tuple[float, Dict[str, Any]]] = {}


def wifi_signal_to_bars(dbm: Optional[int]) -> int:
    if dbm is None:
        return 0
    if dbm >= -55:
        return 4
    if dbm >= -67:
        return 3
    if dbm >= -78:
        return 2
    return 1


async def get_cached_kindle_status(
    ip: str,
    *,
    max_age: float = 15.0,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    key = (ip or "").strip()
    now = time.monotonic()
    cached = _TELEMETRY_CACHE.get(key)
    if not force_refresh and cached is not None and (now - cached[0]) < max_age:
        return dict(cached[1])
    res = await get_kindle_status(key)
    if res.get("reachable"):
        _TELEMETRY_CACHE[key] = (now, dict(res))
        return res
    # On transient SSH failure, keep previous good reading if we have one
    if cached is not None:
        return dict(cached[1])
    return res


def override_cached_frontlight(ip: str, fl_intensity: int) -> None:
    """Optimistically update cached frontlight level so immediate partial renders show the new %."""
    key = (ip or "").strip()
    clamped = max(0, min(24, int(fl_intensity)))
    now = time.monotonic()
    cached = _TELEMETRY_CACHE.get(key)
    if cached is not None:
        updated = dict(cached[1])
        updated["fl_intensity"] = clamped
        _TELEMETRY_CACHE[key] = (now, updated)
    else:
        _TELEMETRY_CACHE[key] = (
            now,
            {
                "reachable": True,
                "ip": key,
                "fl_intensity": clamped,
            },
        )


def _get_ssh_key_path() -> Path:
    return Path(
        os.environ.get("DASHBOARDS_SSH_KEY")
        or os.environ.get("INKYCAL_SSH_KEY")
        or "/var/lib/dashboards/.ssh/id_ed25519"
    )


def validate_lan_ip(ip_str: str) -> str:
    ip_clean = (ip_str or "").strip()
    try:
        addr = ipaddress.ip_address(ip_clean)
    except ValueError as exc:
        raise ValueError(f"Invalid IP address: {ip_clean}") from exc
    if not addr.is_private:
        raise ValueError(f"Kindle IP must be a private LAN address: {ip_clean}")
    return str(addr)


async def _run_kindle_ssh(ip: str, remote_cmd: str, timeout: float = 12.0) -> tuple[int, str, str]:
    target = validate_lan_ip(ip)
    key_path = _get_ssh_key_path()
    cmd = [
        "ssh",
        "-i",
        str(key_path),
        "-o",
        "BatchMode=yes",
        "-o",
        "ConnectTimeout=4",
        "-o",
        "StrictHostKeyChecking=no",
        "-o",
        "UserKnownHostsFile=/dev/null",
        f"root@{target}",
        remote_cmd,
    ]
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise RuntimeError(f"SSH command to Kindle ({target}) timed out")

    return (
        proc.returncode or 0,
        stdout.decode("utf-8", errors="replace").strip(),
        stderr.decode("utf-8", errors="replace").strip(),
    )


async def get_kindle_status(ip: str, server_hash: Optional[str] = None) -> Dict[str, Any]:
    try:
        target = validate_lan_ip(ip)
    except ValueError as exc:
        return {"reachable": False, "ip": ip, "error": str(exc)}

    probe = (
        'export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:$PATH"; '
        'BATT=$(lipc-get-prop com.lab126.powerd battLevel 2>/dev/null || echo ""); '
        'CHG=$(lipc-get-prop com.lab126.powerd isCharging 2>/dev/null || echo ""); '
        'FL=$(lipc-get-prop com.lab126.powerd flIntensity 2>/dev/null || echo ""); '
        'CURR=$(cat /sys/devices/system/yoshi_battery/yoshi_battery0/battery_current 2>/dev/null || echo ""); '
        'TEMP=$(cat /sys/devices/system/yoshi_battery/yoshi_battery0/battery_temperature 2>/dev/null || echo ""); '
        'RUN=0; '
        'if [ -f /tmp/inkycal_dashboard.pid ]; then '
        '  PID=$(cat /tmp/inkycal_dashboard.pid 2>/dev/null); '
        '  [ -n "$PID" ] && kill -0 "$PID" 2>/dev/null && RUN=1; '
        'fi; '
        'AUTO=0; [ -f /mnt/us/dashboard/autostart ] && AUTO=1; '
        'HASH=$(cat /tmp/inkycal.hash 2>/dev/null || echo ""); '
        'MAC=$(ifconfig wlan0 2>/dev/null | sed -n "s/.*HWaddr \\([^ ]*\\).*/\\1/p" | head -n 1); '
        'FW=$(cat /etc/prettyversion.txt 2>/dev/null | head -n 1); '
        'UP=$(uptime 2>/dev/null | sed "s/.*up //; s/,.*load average.*//"); '
        'DF=$(df -h /mnt/us 2>/dev/null | tail -n 1); '
        'IW=$(iwconfig wlan0 2>/dev/null | tr "\\n" " "); '
        'echo "BATT=$BATT"; echo "CHG=$CHG"; echo "FL=$FL"; '
        'echo "CURR=$CURR"; echo "TEMP=$TEMP"; '
        'echo "RUN=$RUN"; echo "AUTO=$AUTO"; echo "HASH=$HASH"; '
        'echo "MAC=$MAC"; echo "FW=$FW"; echo "UP=$UP"; echo "DF=$DF"; echo "IW=$IW"'
    )
    try:
        rc, out, err = await _run_kindle_ssh(target, probe, timeout=8.0)
    except Exception as exc:
        return {"reachable": False, "ip": target, "error": str(exc)}

    if rc != 0:
        return {
            "reachable": False,
            "ip": target,
            "error": err.splitlines()[-1] if err else f"SSH exited with code {rc}",
        }

    parsed: Dict[str, str] = {}
    for line in out.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            parsed[k.strip()] = v.strip()

    def _to_int(val: str) -> Optional[int]:
        try:
            return int(val)
        except (TypeError, ValueError):
            return None

    iw = parsed.get("IW", "")
    ssid_m = re.search(r'ESSID:"([^"]*)"', iw)
    sig_m = re.search(r"Signal level[:=](-?\d+)\s*dBm", iw)
    qual_m = re.search(r"Link Quality[:=](\d+/\d+)", iw)

    df_parts = parsed.get("DF", "").split()
    storage_free = df_parts[3] if len(df_parts) >= 5 else None
    storage_used_pct = df_parts[4] if len(df_parts) >= 5 else None

    fw_raw = parsed.get("FW", "")
    fw_clean = fw_raw.split("(")[0].strip() if fw_raw else None

    cur_hash = parsed.get("HASH") or None
    in_sync = bool(cur_hash and server_hash and cur_hash == server_hash)

    return {
        "reachable": True,
        "ip": target,
        "battery_percent": _to_int(parsed.get("BATT", "")),
        "charging": parsed.get("CHG") == "1",
        "battery_current_ma": _to_int(parsed.get("CURR", "")),
        "battery_temp_f": _to_int(parsed.get("TEMP", "")),
        "fl_intensity": _to_int(parsed.get("FL", "")),
        "wifi_ssid": ssid_m.group(1) if ssid_m else None,
        "wifi_signal_dbm": int(sig_m.group(1)) if sig_m else None,
        "wifi_quality": qual_m.group(1) if qual_m else None,
        "mac_address": parsed.get("MAC") or None,
        "firmware": fw_clean,
        "uptime": parsed.get("UP") or None,
        "storage_free": storage_free,
        "storage_used_pct": storage_used_pct,
        "dashboard_running": parsed.get("RUN") == "1",
        "autostart_enabled": parsed.get("AUTO") == "1",
        "current_hash": cur_hash,
        "in_sync": in_sync,
        "error": None,
    }


async def get_kindle_logs(ip: str, lines: int = 30) -> Dict[str, Any]:
    target = validate_lan_ip(ip)
    n = max(5, min(100, int(lines)))
    cmd = (
        f'if [ -f /tmp/inkycal_dashboard.log ]; then tail -n {n} /tmp/inkycal_dashboard.log; '
        'else echo "(No dashboard log entries yet)"; fi'
    )
    rc, out, err = await _run_kindle_ssh(target, cmd, timeout=8.0)
    if rc != 0:
        raise RuntimeError(err.splitlines()[-1] if err else f"SSH exited with code {rc}")
    return {"ip": target, "logs": out}


async def run_kindle_action(
    ip: str,
    action: DeviceAction,
    value: Optional[int] = None,
) -> Dict[str, Any]:
    target = validate_lan_ip(ip)

    if action == "start":
        cmd = "sh /mnt/us/dashboard/start_dashboard.sh"
        timeout = 25.0
    elif action == "stop":
        cmd = "sh /mnt/us/dashboard/stop_dashboard.sh"
        timeout = 15.0
    elif action == "refresh":
        cmd = "sh /mnt/us/dashboard/update_dashboard.sh force"
        timeout = 25.0
    elif action == "fast_refresh":
        cmd = "sh /mnt/us/dashboard/update_dashboard.sh fast"
        timeout = 20.0
    elif action == "deep_clean":
        cmd = "sh /mnt/us/dashboard/update_dashboard.sh deep_clean"
        timeout = 30.0
    elif action == "sync_meta":
        cmd = "sh /mnt/us/dashboard/update_dashboard.sh"
        timeout = 15.0
    elif action == "frontlight":
        level = max(0, min(24, int(value if value is not None else 0)))
        if level == 0:
            cmd = (
                'if [ -f /mnt/us/dashboard/set_frontlight.sh ]; then '
                'sh /mnt/us/dashboard/set_frontlight.sh 0; '
                'else '
                'export PATH="/usr/bin:/bin:$PATH"; '
                'lipc-set-prop com.lab126.powerd flAuto 0 2>/dev/null || true; '
                'lipc-set-prop com.lab126.powerd flIntensity 0; '
                'usleep 100000 2>/dev/null || sleep 1; '
                'for n in /sys/devices/system/fl_tps6116x/fl_tps6116x0/fl_intensity /sys/class/backlight/*/brightness; do '
                '[ -w "$n" ] && echo 0 > "$n" 2>/dev/null || true; '
                'done; fi'
            )
        else:
            cmd = (
                f'rm -f /tmp/inkycal_fl_timer_id; '
                f'if [ -f /tmp/inkycal_standby ] && [ "$(cat /tmp/inkycal_standby 2>/dev/null)" = "fl_only" ]; then '
                f'rm -f /tmp/inkycal_standby; fi; '
                f'if [ -f /mnt/us/dashboard/set_frontlight.sh ]; then '
                f'sh /mnt/us/dashboard/set_frontlight.sh {level}; '
                f'else export PATH="/usr/bin:/bin:$PATH"; lipc-set-prop com.lab126.powerd flIntensity {level}; fi'
            )
        timeout = 10.0
    elif action == "autostart_on":
        cmd = "mkdir -p /mnt/us/dashboard && touch /mnt/us/dashboard/autostart"
        timeout = 8.0
    elif action == "autostart_off":
        cmd = "rm -f /mnt/us/dashboard/autostart"
        timeout = 8.0
    elif action == "standby_toggle":
        cmd = "sh /mnt/us/dashboard/toggle_standby.sh toggle"
        timeout = 20.0
    elif action == "reboot":
        cmd = "nohup sh -c 'sleep 1; /sbin/reboot' >/dev/null 2>&1 &"
        timeout = 10.0
    else:
        raise ValueError(f"Unsupported action: {action}")

    rc, out, err = await _run_kindle_ssh(target, cmd, timeout=timeout)
    if rc != 0:
        raise RuntimeError(err.splitlines()[-1] if err else f"Kindle command failed (exit {rc})")
    return {"ok": True, "action": action, "ip": target, "output": out}
