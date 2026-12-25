#!/bin/sh
# Rotation-proof watcher for powerd's "def:pbpress" log line in /var/log/messages.
# Because preventScreenSaver=1 is active, powerd ignores the power button (keeping
# Wi-Fi, SSH, and Linux awake) and logs "Power button pressed" cleanly.
# Uses Lua instead of BusyBox tail -f so syslog rotation never breaks detection.
trap '' HUP
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:$PATH"

exec /usr/bin/lua - <<'EOF'
local LOG_PATH = "/var/log/messages"
local TOGGLE_CMD = "sh /mnt/us/dashboard/toggle_standby.sh toggle >/dev/null 2>&1"
local BATT_CURR_PATH = "/sys/devices/system/yoshi_battery/yoshi_battery0/battery_current"
local META_PATH = "/tmp/inkycal_meta.json"
local function load_server_base()
  local host, port = "192.168.1.100", "8086"
  local cf = io.open("/mnt/us/dashboard/config.env", "r")
  if cf then
    local txt = cf:read("*a") or ""
    cf:close()
    local h = txt:match("SERVER_HOST=([^\r\n]+)")
    local p = txt:match("SERVER_PORT=([^\r\n]+)")
    if h and h ~= "" then host = h end
    if p and p ~= "" then port = p end
  end
  return "http://" .. host .. ":" .. port
end
local SERVER_BASE = load_server_base()
local RESUME_CMD = 'lipc-set-prop com.lab126.wifid enable 1 >/dev/null 2>&1; W=0; while [ "$W" -lt 16 ]; do ifconfig wlan0 2>/dev/null | grep -q "inet addr:" && break; sleep 2; W=$((W+2)); done; wget -q -T 10 -O /dev/null "' .. SERVER_BASE .. '/action/battery-resume" 2>/dev/null || true; sh /mnt/us/dashboard/update_dashboard.sh force >/dev/null 2>&1'
local last_ts = 0
local last_resume_ts = 0
local was_charging = false
local press_count = 0
local press_window_ticks = 0

local function read_meta_text()
  local mf = io.open(META_PATH, "r")
  if not mf then return "" end
  local txt = mf:read("*a") or ""
  mf:close()
  return txt
end

local function get_power_shortcut(key)
  local txt = read_meta_text()
  local act = txt:match('"' .. key .. '"%s*:%s*"([^"]+)"')
  return act or "disabled"
end

local function execute_shortcut(action, slot)
  if not action or action == "disabled" then return end
  if action == "exit_dashboard" then
    os.execute("sh /mnt/us/dashboard/stop_dashboard.sh >/dev/null 2>&1")
    return
  end
  -- Wake frontlight on power-button shortcut interaction (resets auto-off timer)
  os.execute("sh /mnt/us/dashboard/wake_frontlight.sh >/dev/null 2>&1 &")
  local url = SERVER_BASE .. "/action/gesture?act=" .. action .. "&slot=" .. slot
  local p = io.popen('wget -q -T 20 -O - "' .. url .. '" 2>/dev/null')
  if not p then return end
  local resp = p:read("*a") or ""
  p:close()
  local fl = resp:match('"fl_intensity"%s*:%s*(%d+)')
  if fl then
    os.execute(string.format("sh /mnt/us/dashboard/set_frontlight.sh %d >/dev/null 2>&1", tonumber(fl)))
  end
  local local_act = resp:match('"local_action"%s*:%s*"([^"]+)"')
  if local_act == "exit" then
    os.execute("sh /mnt/us/dashboard/stop_dashboard.sh >/dev/null 2>&1")
    return
  end
  local redraw = resp:match('"redraw"%s*:%s*"([^"]+)"')
  if redraw == "fast" then
    os.execute("sh /mnt/us/dashboard/update_dashboard.sh fast >/dev/null 2>&1")
  elseif redraw == "full" then
    os.execute("sh /mnt/us/dashboard/update_dashboard.sh force >/dev/null 2>&1")
  end
end

local function is_charging_now()
  local cf = io.open(BATT_CURR_PATH, "r")
  if cf then
    local val = tonumber(cf:read("*l") or "0") or 0
    cf:close()
    return val > 0
  end
  return false
end

local function in_battery_save()
  local txt = read_meta_text()
  return txt:match('"battery_save_stage"%s*:%s*"low"') ~= nil
      or txt:match('"battery_save_stage"%s*:%s*"critical"') ~= nil
end

local function open_at_end()
  local f = io.open(LOG_PATH, "r")
  if f then
    f:seek("end")
  end
  return f
end

local function handle_line(line)
  if line:find("def:pbpress", 1, true) or line:find("Power button pressed", 1, true) then
    local now = os.time()
    local dbl_act = get_power_shortcut("power_double_press")
    local tri_act = get_power_shortcut("power_triple_press")
    if dbl_act == "disabled" and tri_act == "disabled" then
      if (now - last_ts) >= 2 then
        last_ts = now
        os.execute(TOGGLE_CMD)
      end
      return
    end
    if press_count == 0 and (now - last_ts) < 1 then
      return
    end
    press_count = press_count + 1
    if press_count >= 3 and tri_act ~= "disabled" then
      press_count = 0
      press_window_ticks = 0
      last_ts = now
      execute_shortcut(tri_act, "power_triple_press")
    elseif press_count == 2 and tri_act == "disabled" and dbl_act ~= "disabled" then
      press_count = 0
      press_window_ticks = 0
      last_ts = now
      execute_shortcut(dbl_act, "power_double_press")
    else
      -- Arm/extend ~0.85s multi-click window (4 ticks x 250ms)
      press_window_ticks = 4
    end
  end
end

local f = open_at_end()
local tick = 0
local chg_tick = 0
was_charging = is_charging_now()

while true do
  if press_window_ticks > 0 then
    press_window_ticks = press_window_ticks - 1
    if press_window_ticks == 0 and press_count > 0 then
      local count = press_count
      press_count = 0
      last_ts = os.time()
      local dbl_act = get_power_shortcut("power_double_press")
      if count == 2 and dbl_act ~= "disabled" then
        execute_shortcut(dbl_act, "power_double_press")
      else
        os.execute(TOGGLE_CMD)
      end
    end
  end

  -- Every ~3s (12 ticks), detect USB plug-in locally (zero subprocesses) and immediately exit Eco mode
  chg_tick = chg_tick + 1
  if chg_tick >= 12 then
    chg_tick = 0
    local now_chg = is_charging_now()
    if now_chg and not was_charging then
      -- USB plugged in: if fl_always_on_usb is enabled, restore frontlight and cancel off-timer
      local txt = read_meta_text()
      if txt:match('"fl_always_on_usb"%s*:%s*true') then
        os.execute("sh /mnt/us/dashboard/wake_frontlight.sh >/dev/null 2>&1 &")
      end
    elseif (not now_chg) and was_charging then
      -- USB unplugged: arm auto-off timer if timeout is configured
      os.execute("sh /mnt/us/dashboard/wake_frontlight.sh '' timer_only >/dev/null 2>&1 &")
    end
    if now_chg and (not was_charging or in_battery_save()) then
      local now = os.time()
      if in_battery_save() and (now - last_resume_ts) >= 10 then
        last_resume_ts = now
        os.execute(RESUME_CMD)
      end
    end
    was_charging = now_chg
  end
  if not f then
    f = open_at_end()
  else
    -- Read any newly appended lines
    while true do
      local line = f:read("*l")
      if not line then break end
      handle_line(line)
    end
    -- Every ~1s (4 ticks), detect log rotation by comparing open fd end vs path end
    tick = tick + 1
    if tick >= 4 then
      tick = 0
      local cur_pos = f:seek() or 0
      local cur_end = f:seek("end") or cur_pos
      f:seek("set", cur_pos)
      local probe = io.open(LOG_PATH, "r")
      if probe then
        local probe_end = probe:seek("end") or 0
        if probe_end ~= cur_end then
          f:close()
          f = probe
          f:seek("set", 0)
          while true do
            local line = f:read("*l")
            if not line then break end
            handle_line(line)
          end
        else
          probe:close()
        end
      end
    end
  end
  os.execute("usleep 250000")
end
EOF
