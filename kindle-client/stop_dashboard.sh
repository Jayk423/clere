#!/bin/sh
# Stop Kindle E-Ink Dashboard mode and restore normal Kindle UI
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:$PATH"

PID_FILE="/tmp/inkycal_dashboard.pid"
PUSH_PID_FILE="/tmp/inkycal_push.pid"
TOUCH_PID_FILE="/tmp/inkycal_touch.pid"
POWER_PID_FILE="/tmp/inkycal_power.pid"

killall inkycal-push >/dev/null 2>&1 || true
for pf in "$PID_FILE" "$PUSH_PID_FILE" "$TOUCH_PID_FILE" "$POWER_PID_FILE"; do
    if [ -f "$pf" ]; then
        OLD_PID=$(cat "$pf" 2>/dev/null)
        [ -n "$OLD_PID" ] && kill "$OLD_PID" 2>/dev/null
        rm -f "$pf"
    fi
done

rm -f /tmp/inkycal.hash /tmp/inkycal_standby /tmp/inkycal_saved_fl
lipc-set-prop com.lab126.powerd preventScreenSaver 0 >/dev/null 2>&1
initctl start lab126_gui >/dev/null 2>&1 || true
initctl start pillow >/dev/null 2>&1 || true
initctl start framework >/dev/null 2>&1 || /etc/init.d/framework start >/dev/null 2>&1 || true
