#!/bin/sh
# Wake Kindle frontlight to Daytime Frontlight on user interaction and auto-off after fl_timeout_seconds.
# Optional arg $1: explicit brightness level (0..24); if omitted, uses daytime_fl_intensity from meta.json.
# Optional arg $2: "timer_only" to start/reset the off timer without changing current brightness.
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:$PATH"

META_FILE="/tmp/inkycal_meta.json"
STANDBY_FLAG="/tmp/inkycal_standby"
TIMER_ID_FILE="/tmp/inkycal_fl_timer_id"
OVERRIDE_FL="${1:-}"
MODE="${2:-}"

[ -f "$STANDBY_FLAG" ] && exit 0
[ ! -s "$META_FILE" ] && exit 0

TIMEOUT=$(sed -n 's/.*"fl_timeout_seconds"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$META_FILE" | head -n 1)
[ -z "$TIMEOUT" ] && TIMEOUT=0

ALWAYS_USB=0
grep -q '"fl_always_on_usb"[[:space:]]*:[[:space:]]*true' "$META_FILE" && ALWAYS_USB=1

WAKE_FL="$OVERRIDE_FL"
if [ -z "$WAKE_FL" ]; then
    WAKE_FL=$(sed -n 's/.*"daytime_fl_intensity"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$META_FILE" | head -n 1)
fi
[ -z "$WAKE_FL" ] && WAKE_FL=0

CHG=$(lipc-get-prop com.lab126.powerd isCharging 2>/dev/null | tr -cd '0-9')

if [ "$MODE" != "timer_only" ] && [ "$WAKE_FL" -gt 0 ]; then
    sh /mnt/us/dashboard/set_frontlight.sh "$WAKE_FL" >/dev/null 2>&1
fi

# Always On (timeout == 0) or plugged into USB with fl_always_on_usb enabled -> cancel any pending off-timer
if [ "$TIMEOUT" -le 0 ] || { [ "$ALWAYS_USB" = "1" ] && [ "$CHG" = "1" ]; }; then
    rm -f "$TIMER_ID_FILE"
    exit 0
fi

# Arm / reset background auto-off timer
TOK="$$_$(date +%s)"
printf '%s\n' "$TOK" > "$TIMER_ID_FILE"
(
    trap '' HUP
    sleep "$TIMEOUT"
    CUR_TOK=$(cat "$TIMER_ID_FILE" 2>/dev/null || true)
    if [ "$CUR_TOK" = "$TOK" ]; then
        rm -f "$TIMER_ID_FILE"
        # Re-check latest timeout & USB charging settings right before turning off
        NOW_TIMEOUT=$(sed -n 's/.*"fl_timeout_seconds"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$META_FILE" 2>/dev/null | head -n 1)
        [ -z "$NOW_TIMEOUT" ] && NOW_TIMEOUT=0
        if [ "$NOW_TIMEOUT" -le 0 ]; then
            exit 0
        fi
        NOW_ALWAYS_USB=0
        grep -q '"fl_always_on_usb"[[:space:]]*:[[:space:]]*true' "$META_FILE" 2>/dev/null && NOW_ALWAYS_USB=1
        NOW_CHG=$(lipc-get-prop com.lab126.powerd isCharging 2>/dev/null | tr -cd '0-9')
        if [ "$NOW_ALWAYS_USB" = "1" ] && [ "$NOW_CHG" = "1" ]; then
            exit 0
        fi
        sh /mnt/us/dashboard/set_frontlight.sh 0 >/dev/null 2>&1
    fi
) >/dev/null 2>&1 &
