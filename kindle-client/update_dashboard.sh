#!/bin/sh
# Kindle Paperwhite 1 (EY21) E-Ink Dashboard Updater
# Fetches plain-HTTP PNG & metadata from Clere server (configured in config.env)
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:$PATH"

[ -f /mnt/us/dashboard/config.env ] && . /mnt/us/dashboard/config.env
SERVER_HOST="${SERVER_HOST:-192.168.1.100}"
SERVER_PORT="${SERVER_PORT:-8086}"
SERVER_BASE="http://${SERVER_HOST}:${SERVER_PORT}"
META_URL="${SERVER_BASE}/meta.json"
IMG_URL="${SERVER_BASE}/inkycal.png"

TMP_META="/tmp/inkycal_meta.json"
TMP_IMG="/tmp/inkycal_new.png"
CUR_IMG="/tmp/inkycal_current.png"
HASH_FILE="/tmp/inkycal.hash"
TICK_FILE="/tmp/inkycal_clock_ticks"
STANDBY_FLAG="/tmp/inkycal_standby"
LOG_FILE="/tmp/inkycal_dashboard.log"
FORCE="${1:-0}"

log_msg() {
    printf '[%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >> "$LOG_FILE"
    # Keep log compact in tmpfs (last 150 lines)
    if [ -f "$LOG_FILE" ] && [ "$(wc -l < "$LOG_FILE" 2>/dev/null || echo 0)" -gt 200 ]; then
        tail -n 150 "$LOG_FILE" > "${LOG_FILE}.tmp" 2>/dev/null && mv "${LOG_FILE}.tmp" "$LOG_FILE"
    fi
}

IN_STANDBY=0
FL_MUTED=0
STANDBY_MODE=""
if [ -f "$STANDBY_FLAG" ]; then
    FL_MUTED=1
    STANDBY_MODE=$(cat "$STANDBY_FLAG" 2>/dev/null || true)
    if [ "$FORCE" != "force" ]; then
        IN_STANDBY=1
        # Blank white standby never needs periodic redraws
        if [ "$STANDBY_MODE" = "blank_white" ]; then
            exit 0
        fi
    fi
fi

# Always keep screensaver disabled & Wi-Fi awake while in dashboard mode
lipc-set-prop com.lab126.powerd preventScreenSaver 1 >/dev/null 2>&1
lipc-set-prop com.lab126.wifid enable 1 >/dev/null 2>&1

# Fetch meta.json first to check hash, live update flags & frontlight intensity
NEW_HASH=""
FL_LEVEL=""
HAS_CLOCK="false"
HAS_WEATHER="false"
HAS_STATUS_BAR="false"
PARTIAL_REFRESH="false"
if wget -q -T 15 -O "$TMP_META" "$META_URL" 2>/dev/null && [ -s "$TMP_META" ]; then
    cp "$TMP_META" /tmp/meta.json 2>/dev/null || true
    NEW_HASH=$(sed -n 's/.*"hash"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$TMP_META" | head -n 1)
    FL_LEVEL=$(sed -n 's/.*"fl_intensity"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$TMP_META" | head -n 1)
    grep -q '"has_clock"[[:space:]]*:[[:space:]]*true' "$TMP_META" && HAS_CLOCK="true"
    grep -q '"has_weather"[[:space:]]*:[[:space:]]*true' "$TMP_META" && HAS_WEATHER="true"
    grep -q '"has_status_bar"[[:space:]]*:[[:space:]]*true' "$TMP_META" && HAS_STATUS_BAR="true"
    grep -q '"partial_refresh"[[:space:]]*:[[:space:]]*true' "$TMP_META" && PARTIAL_REFRESH="true"
    grep -q '"clock_tick"[[:space:]]*:[[:space:]]*true' "$TMP_META" && PARTIAL_REFRESH="true"
else
    log_msg "WARN: Failed to reach ${META_URL} (will retry next cycle)"
fi

# In standby: fl_only lets all normal updates run (just keeps frontlight off);
# keep/page standby only allows clock/weather/status-bar updates without turning frontlight on.
if [ "$IN_STANDBY" = "1" ]; then
    if [ "$STANDBY_MODE" != "fl_only" ] && [ "$HAS_CLOCK" != "true" ] && [ "$HAS_WEATHER" != "true" ] && [ "$HAS_STATUS_BAR" != "true" ]; then
        exit 0
    fi
fi
if [ "$FL_MUTED" = "1" ]; then
    rm -f /tmp/inkycal_fl_timer_id
    sh /mnt/us/dashboard/set_frontlight.sh 0 >/dev/null 2>&1
elif [ -n "$FL_LEVEL" ]; then
    FL_TIMEOUT=$(sed -n 's/.*"fl_timeout_seconds"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$TMP_META" | head -n 1)
    [ -z "$FL_TIMEOUT" ] && FL_TIMEOUT=0
    FL_USB_ON=0
    grep -q '"fl_always_on_usb"[[:space:]]*:[[:space:]]*true' "$TMP_META" && FL_USB_ON=1
    NOW_CHG=$(lipc-get-prop com.lab126.powerd isCharging 2>/dev/null | tr -cd '0-9')
    if [ "$FL_TIMEOUT" -gt 0 ] && ! { [ "$FL_USB_ON" = "1" ] && [ "$NOW_CHG" = "1" ]; }; then
        # Timeout mode active: scheduled/background refreshes never wake the frontlight
        if [ ! -f /tmp/inkycal_fl_timer_id ]; then
            sh /mnt/us/dashboard/set_frontlight.sh 0 >/dev/null 2>&1
        fi
    else
        rm -f /tmp/inkycal_fl_timer_id
        sh /mnt/us/dashboard/set_frontlight.sh "$FL_LEVEL" >/dev/null 2>&1
    fi
fi

OLD_HASH=""
[ -f "$HASH_FILE" ] && OLD_HASH=$(cat "$HASH_FILE" 2>/dev/null)

# Skip download & e-ink flash if image hash is unchanged (unless forced, fast, or deep_clean)
if [ "$FORCE" != "force" ] && [ "$FORCE" != "fast" ] && [ "$FORCE" != "deep_clean" ] && [ -n "$NEW_HASH" ] && [ "$NEW_HASH" = "$OLD_HASH" ] && [ -s "$CUR_IMG" ]; then
    exit 0
fi

# Download updated 758x1024 8-bit grayscale PNG over plain HTTP
if wget -q -T 25 -O "$TMP_IMG" "$IMG_URL" 2>/dev/null && [ -s "$TMP_IMG" ]; then
    mv "$TMP_IMG" "$CUR_IMG"
    [ -n "$NEW_HASH" ] && printf '%s\n' "$NEW_HASH" > "$HASH_FILE"
    SHORT_H=$(printf '%s' "$NEW_HASH" | cut -c1-8)
    if [ "$FORCE" = "deep_clean" ]; then
        printf '0\n' > "$TICK_FILE"
        eips -c
        sleep 1
        eips -c
        sleep 1
        eips -f -g "$CUR_IMG"
        log_msg "OK: Deep clean redraw (hash=${SHORT_H})"
    elif [ "$FORCE" = "fast" ]; then
        eips -g "$CUR_IMG"
        log_msg "OK: Fast partial redraw (hash=${SHORT_H})"
    elif [ "$PARTIAL_REFRESH" = "true" ] || [ "$IN_STANDBY" = "1" ]; then
        # Smooth partial refresh for clock ticks, live market/weather updates, & fast page flips; full clean every 30 updates
        TICKS=0
        [ -f "$TICK_FILE" ] && TICKS=$(cat "$TICK_FILE" 2>/dev/null | tr -cd '0-9')
        [ -z "$TICKS" ] && TICKS=0
        TICKS=$((TICKS + 1))
        if [ "$TICKS" -ge 30 ]; then
            printf '0\n' > "$TICK_FILE"
            eips -f -g "$CUR_IMG"
            log_msg "OK: Periodic clean redraw (hash=${SHORT_H})"
        else
            printf '%s\n' "$TICKS" > "$TICK_FILE"
            eips -g "$CUR_IMG"
            log_msg "OK: Partial refresh #${TICKS} (hash=${SHORT_H})"
        fi
    else
        printf '0\n' > "$TICK_FILE"
        eips -c
        sleep 1
        eips -f -g "$CUR_IMG"
        log_msg "OK: Full redraw (hash=${SHORT_H})"
    fi
else
    log_msg "WARN: Failed to download ${IMG_URL}"
fi
