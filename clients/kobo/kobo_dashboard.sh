#!/bin/sh
# Clere — Kobo Linux E-Ink Client (Untested Community Starter)
# Requires FBInk (https://github.com/NiLuJe/FBInk)
[ -f "$(dirname "$0")/config.env" ] && . "$(dirname "$0")/config.env"

SERVER_BASE="${SERVER_URL:-${SERVER_BASE:-http://192.168.1.100:8087}}"
DEVICE_ID="${DEVICE_ID:-default-eink}"
INTERVAL_SEC="${INTERVAL_SEC:-60}"
FBINK="${FBINK:-fbink}"
TMP_PNG="/tmp/dashboard_studio_kobo.png"

while true; do
    BATT=""
    [ -r /sys/class/power_supply/mc13892_bat/capacity ] && BATT=$(cat /sys/class/power_supply/mc13892_bat/capacity 2>/dev/null)
    if command -v curl >/dev/null 2>&1; then
        curl -fsSL --max-time 20 ${BATT:+-H "X-Device-Battery: $BATT"} "${SERVER_BASE}/api/devices/${DEVICE_ID}/render.png" -o "$TMP_PNG" && \
            "$FBINK" -g file="$TMP_PNG",w=-1,h=-1 >/dev/null 2>&1 || true
    elif wget -q -T 15 -O "$TMP_PNG" "${SERVER_BASE}/api/devices/${DEVICE_ID}/render.png"; then
        "$FBINK" -g file="$TMP_PNG",w=-1,h=-1 >/dev/null 2>&1 || true
    fi
    sleep "$INTERVAL_SEC"
done
