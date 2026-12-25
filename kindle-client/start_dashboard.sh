#!/bin/sh
# Start 24/7 USB-powered Kindle E-Ink Dashboard mode
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:$PATH"

DASH_DIR="/mnt/us/dashboard"
PID_FILE="/tmp/inkycal_dashboard.pid"
PUSH_PID_FILE="/tmp/inkycal_push.pid"
TOUCH_PID_FILE="/tmp/inkycal_touch.pid"
POWER_PID_FILE="/tmp/inkycal_power.pid"

# Stop any prior loop, push daemon, touch daemon, & power button daemon
killall inkycal-push >/dev/null 2>&1 || true
for pf in "$PID_FILE" "$PUSH_PID_FILE" "$TOUCH_PID_FILE" "$POWER_PID_FILE"; do
    if [ -f "$pf" ]; then
        OLD_PID=$(cat "$pf" 2>/dev/null)
        [ -n "$OLD_PID" ] && kill "$OLD_PID" 2>/dev/null
        rm -f "$pf"
    fi
done
rm -f /tmp/inkycal_standby /tmp/inkycal_saved_fl

# Stop Kindle UI framework, pillow (top status bar), and lab126_gui so nothing overwrites the framebuffer
initctl stop framework >/dev/null 2>&1 || /etc/init.d/framework stop >/dev/null 2>&1 || true
initctl stop pillow >/dev/null 2>&1 || true
initctl stop lab126_gui >/dev/null 2>&1 || true
sleep 2

# Prevent screensaver & force immediate initial render
lipc-set-prop com.lab126.powerd preventScreenSaver 1 >/dev/null 2>&1
rm -f /tmp/inkycal.hash
sh "${DASH_DIR}/update_dashboard.sh" force

# Launch lightweight evdev touch gesture daemon
if [ -f "${DASH_DIR}/touch_daemon.lua" ] && [ -x /usr/bin/lua ]; then
    /usr/bin/lua "${DASH_DIR}/touch_daemon.lua" >>/tmp/inkycal_dashboard.log 2>&1 &
    echo $! > "$TOUCH_PID_FILE"
fi

# Launch power-button soft-standby interceptor
if [ -f "${DASH_DIR}/power_button_daemon.sh" ]; then
    sh "${DASH_DIR}/power_button_daemon.sh" >>/tmp/inkycal_dashboard.log 2>&1 &
    echo $! > "$POWER_PID_FILE"
fi

# Background polling loop: aligns to ~:06 past each minute when the page has a clock
# (unless paused by Battery Save Mode), otherwise sleeps poll_seconds from /tmp/inkycal_meta.json.
# In Stage 2 (critical battery), turns frontlight & Wi-Fi off and polls locally for USB plug-in.
(
    trap '' HUP
    [ -f "${DASH_DIR}/config.env" ] && . "${DASH_DIR}/config.env"
    SERVER_HOST="${SERVER_HOST:-192.168.1.100}"
    SERVER_PORT="${SERVER_PORT:-8086}"
    SERVER_BASE="http://${SERVER_HOST}:${SERVER_PORT}"
    while true; do
        # Stage 2: Critical Battery Save (Wi-Fi off + frontlight true 0 + local charging poll)
        if [ -s /tmp/inkycal_meta.json ] && grep -q '"battery_save_stage"[[:space:]]*:[[:space:]]*"critical"' /tmp/inkycal_meta.json; then
            WAKE_MIN=$(sed -n 's/.*"critical_wake_minutes"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' /tmp/inkycal_meta.json | head -n 1)
            [ -z "$WAKE_MIN" ] || [ "$WAKE_MIN" -lt 15 ] && WAKE_MIN=60
            WAKE_SEC=$((WAKE_MIN * 60))
            sh "${DASH_DIR}/set_frontlight.sh" 0 >/dev/null 2>&1
            lipc-set-prop com.lab126.wifid enable 0 >/dev/null 2>&1
            ELAPSED=0
            PLUGGED=0
            while [ "$ELAPSED" -lt "$WAKE_SEC" ]; do
                sleep 10
                ELAPSED=$((ELAPSED + 10))
                CHG=$(lipc-get-prop com.lab126.powerd isCharging 2>/dev/null | tr -cd '0-9')
                if [ "$CHG" = "1" ]; then
                    PLUGGED=1
                    break
                fi
            done
            # Re-enable Wi-Fi and wait up to 20s for link
            lipc-set-prop com.lab126.wifid enable 1 >/dev/null 2>&1
            WAIT_W=0
            while [ "$WAIT_W" -lt 20 ]; do
                if ifconfig wlan0 2>/dev/null | grep -q 'inet addr:'; then
                    break
                fi
                sleep 2
                WAIT_W=$((WAIT_W + 2))
            done
            if [ "$PLUGGED" = "1" ]; then
                wget -q -T 10 -O /dev/null "${SERVER_BASE}/action/battery-resume" 2>/dev/null || true
                sh "${DASH_DIR}/update_dashboard.sh" force
            else
                sh "${DASH_DIR}/update_dashboard.sh"
            fi
            continue
        fi

        # Real-time push daemon (preferred when static ARM binary is present)
        if [ -x "${DASH_DIR}/bin/inkycal-push" ]; then
            "${DASH_DIR}/bin/inkycal-push" --host "${SERVER_HOST}" --port "${SERVER_PORT}" >>/tmp/inkycal_dashboard.log 2>&1 &
            PUSH_PID=$!
            echo "$PUSH_PID" > "$PUSH_PID_FILE"
            wait "$PUSH_PID"
            PUSH_RC=$?
            rm -f "$PUSH_PID_FILE"
            if [ "$PUSH_RC" -eq 42 ]; then
                # Stage 2 Critical Battery handoff -> loop back to Wi-Fi-off sleep
                continue
            fi
            sleep 3
            continue
        fi

        SLEEP_SEC=900
        PAUSE_CLK=0
        if [ -s /tmp/inkycal_meta.json ] && grep -q '"battery_save_pause_clock"[[:space:]]*:[[:space:]]*true' /tmp/inkycal_meta.json; then
            PAUSE_CLK=1
        fi
        if [ "$PAUSE_CLK" = "0" ] && [ -s /tmp/inkycal_meta.json ] && grep -q '"has_clock"[[:space:]]*:[[:space:]]*true' /tmp/inkycal_meta.json; then
            SEC=$(date +%S | sed 's/^0//')
            [ -z "$SEC" ] && SEC=0
            SLEEP_SEC=$((66 - SEC))
            [ "$SLEEP_SEC" -lt 6 ] && SLEEP_SEC=$((SLEEP_SEC + 60))
        elif [ -s /tmp/inkycal_meta.json ]; then
            P=$(sed -n 's/.*"poll_seconds"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' /tmp/inkycal_meta.json | head -n 1)
            [ -n "$P" ] && [ "$P" -ge 60 ] && SLEEP_SEC="$P"
        fi
        sleep "$SLEEP_SEC"
        sh "${DASH_DIR}/update_dashboard.sh"
    done
) >/tmp/inkycal_dashboard.log 2>&1 &

echo $! > "$PID_FILE"
