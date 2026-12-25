#!/bin/sh
# Centralized frontlight setter for Kindle Paperwhite 1 (EY21).
# On PW1, `lipc-set-prop com.lab126.powerd flIntensity 0` leaves a faint hardware PWM floor.
# Writing 0 directly to the backlight sysfs node(s) after powerd settles truly turns the LEDs off.
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:$PATH"

RAW="${1:-0}"
LEVEL=$(printf '%s' "$RAW" | tr -cd '0-9')
[ -z "$LEVEL" ] && LEVEL=0
[ "$LEVEL" -lt 0 ] && LEVEL=0
[ "$LEVEL" -gt 24 ] && LEVEL=24

lipc-set-prop com.lab126.powerd flAuto 0 >/dev/null 2>&1 || true
lipc-set-prop com.lab126.powerd flIntensity "$LEVEL" >/dev/null 2>&1 || true

if [ "$LEVEL" -eq 0 ]; then
    # Wait briefly for powerd to finish applying its floor value, then force hardware 0
    usleep 100000 2>/dev/null || sleep 1
    for node in \
        /sys/devices/system/fl_tps6116x/fl_tps6116x0/fl_intensity \
        /sys/class/backlight/*/brightness; do
        if [ -w "$node" ]; then
            echo 0 > "$node" 2>/dev/null || true
        fi
    done
fi
