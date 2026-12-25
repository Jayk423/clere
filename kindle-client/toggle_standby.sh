#!/bin/sh
# Toggle or set Kindle soft-standby mode (frontlight off + standby screen, OS/Wi-Fi stays awake)
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:$PATH"

[ -f /mnt/us/dashboard/config.env ] && . /mnt/us/dashboard/config.env
SERVER_HOST="${SERVER_HOST:-192.168.1.100}"
SERVER_PORT="${SERVER_PORT:-8086}"
SERVER_BASE="http://${SERVER_HOST}:${SERVER_PORT}"
STANDBY_FLAG="/tmp/inkycal_standby"
SAVED_FL_FILE="/tmp/inkycal_saved_fl"
LOCK_DIR="/tmp/inkycal_standby.lock"
MODE="${1:-toggle}"

# Simple atomic lock to prevent overlapping power-button / tap toggles
if ! mkdir "$LOCK_DIR" 2>/dev/null; then
    exit 0
fi
trap 'rmdir "$LOCK_DIR" 2>/dev/null' EXIT INT TERM

if [ "$MODE" = "toggle" ]; then
    if [ -f "$STANDBY_FLAG" ]; then
        MODE="off"
    else
        MODE="on"
    fi
fi

if [ "$MODE" = "on" ]; then
    CUR_FL=$(lipc-get-prop com.lab126.powerd flIntensity 2>/dev/null | tr -cd '0-9')
    [ -n "$CUR_FL" ] && printf '%s\n' "$CUR_FL" > "$SAVED_FL_FILE"
    sh /mnt/us/dashboard/set_frontlight.sh 0 >/dev/null 2>&1
    touch "$STANDBY_FLAG"

    RESP=$(wget -q -T 10 -O - "${SERVER_BASE}/action/standby?state=on" 2>/dev/null || true)
    case "$RESP" in
        *'"redraw":"fl_only"'*|*'"redraw": "fl_only"'*)
            printf 'fl_only\n' > "$STANDBY_FLAG"
            case "$RESP" in
                *'"sb_refresh":true'*|*'"sb_refresh": true'*)
                    if wget -q -T 15 -O /tmp/inkycal_sb.png "${SERVER_BASE}/inkycal.png" && [ -s /tmp/inkycal_sb.png ]; then
                        mv /tmp/inkycal_sb.png /tmp/inkycal_current.png
                        /usr/sbin/eips -g /tmp/inkycal_current.png >/dev/null 2>&1
                    fi
                    ;;
            esac
            ;;
        *'"redraw":"blank_white"'*|*'"redraw": "blank_white"'*)
            printf 'blank_white\n' > "$STANDBY_FLAG"
            /usr/sbin/eips -c >/dev/null 2>&1
            sleep 1
            /usr/sbin/eips -c >/dev/null 2>&1
            ;;
        *'"redraw":"full"'*|*'"redraw": "full"'*)
            printf 'page\n' > "$STANDBY_FLAG"
            wget -q -T 10 -O /tmp/inkycal_meta.json "${SERVER_BASE}/meta.json" 2>/dev/null && cp /tmp/inkycal_meta.json /tmp/meta.json 2>/dev/null || true
            if wget -q -T 15 -O /tmp/inkycal_standby.png "${SERVER_BASE}/inkycal.png" && [ -s /tmp/inkycal_standby.png ]; then
                /usr/sbin/eips -c >/dev/null 2>&1
                sleep 1
                /usr/sbin/eips -f -g /tmp/inkycal_standby.png >/dev/null 2>&1
            fi
            ;;
        *)
            printf 'keep\n' > "$STANDBY_FLAG"
            case "$RESP" in
                *'"sb_refresh":true'*|*'"sb_refresh": true'*)
                    if wget -q -T 15 -O /tmp/inkycal_sb.png "${SERVER_BASE}/inkycal.png" && [ -s /tmp/inkycal_sb.png ]; then
                        mv /tmp/inkycal_sb.png /tmp/inkycal_current.png
                        /usr/sbin/eips -g /tmp/inkycal_current.png >/dev/null 2>&1
                    fi
                    ;;
            esac
            ;;
    esac
    # Re-assert frontlight 0 after powerd settles
    sh /mnt/us/dashboard/set_frontlight.sh 0 >/dev/null 2>&1
else
    PREV_MODE=$(cat "$STANDBY_FLAG" 2>/dev/null || true)
    rm -f "$STANDBY_FLAG"

    # Refresh meta.json so restored frontlight and auto-off timer honor current settings
    if wget -q -T 10 -O /tmp/inkycal_meta.tmp "${SERVER_BASE}/meta.json" 2>/dev/null && [ -s /tmp/inkycal_meta.tmp ]; then
        mv /tmp/inkycal_meta.tmp /tmp/inkycal_meta.json
        cp /tmp/inkycal_meta.json /tmp/meta.json 2>/dev/null || true
    else
        rm -f /tmp/inkycal_meta.tmp
    fi

    RESTORE_FL=""
    if [ -f "$SAVED_FL_FILE" ]; then
        RESTORE_FL=$(cat "$SAVED_FL_FILE" 2>/dev/null | tr -cd '0-9')
    fi
    if { [ -z "$RESTORE_FL" ] || [ "$RESTORE_FL" -eq 0 ]; } && [ -s /tmp/inkycal_meta.json ]; then
        META_FL=$(sed -n 's/.*"fl_intensity"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' /tmp/inkycal_meta.json | head -n 1)
        if [ -z "$META_FL" ] || [ "$META_FL" -eq 0 ]; then
            META_FL=$(sed -n 's/.*"daytime_fl_intensity"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' /tmp/inkycal_meta.json | head -n 1)
        fi
        [ -n "$META_FL" ] && RESTORE_FL="$META_FL"
    fi
    if [ -n "$RESTORE_FL" ]; then
        sh /mnt/us/dashboard/set_frontlight.sh "$RESTORE_FL" >/dev/null 2>&1
        if [ "$RESTORE_FL" -gt 0 ]; then
            sh /mnt/us/dashboard/wake_frontlight.sh "$RESTORE_FL" timer_only >/dev/null 2>&1 &
        else
            rm -f /tmp/inkycal_fl_timer_id
        fi
    fi

    FL_Q=""
    [ -n "$RESTORE_FL" ] && FL_Q="&fl=${RESTORE_FL}"
    RESP=$(wget -q -T 10 -O - "${SERVER_BASE}/action/standby?state=off${FL_Q}" 2>/dev/null || true)

    if [ "$PREV_MODE" = "fl_only" ]; then
        case "$RESP" in
            *'"sb_refresh":true'*|*'"sb_refresh": true'*)
                if wget -q -T 15 -O /tmp/inkycal_wake.png "${SERVER_BASE}/inkycal.png" && [ -s /tmp/inkycal_wake.png ]; then
                    mv /tmp/inkycal_wake.png /tmp/inkycal_current.png
                    /usr/sbin/eips -g /tmp/inkycal_current.png >/dev/null 2>&1
                fi
                ;;
        esac
        exit 0
    fi

    if wget -q -T 15 -O /tmp/inkycal_wake.png "${SERVER_BASE}/inkycal.png" && [ -s /tmp/inkycal_wake.png ]; then
        mv /tmp/inkycal_wake.png /tmp/inkycal_current.png
        if [ "$PREV_MODE" = "blank_white" ] || [ "$PREV_MODE" = "page" ]; then
            /usr/sbin/eips -f -g /tmp/inkycal_current.png >/dev/null 2>&1
        else
            /usr/sbin/eips -g /tmp/inkycal_current.png >/dev/null 2>&1
        fi
    fi
fi
