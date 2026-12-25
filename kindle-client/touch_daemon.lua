#!/usr/bin/lua
-- Kindle Paperwhite 1 (EY21) Capacitive Touch Gesture Daemon (/dev/input/event0)
-- Supports Edge-Zone Gestures + In-Widget Paginated Scrolling + 3s Long-Press.

local EVENT_DEV = "/dev/input/event0"
local META_PATHS = { "/tmp/inkycal_meta.json", "/tmp/meta.json" }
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
local SWIPE_MIN_PX = 90
local TAP_MIN_SEC = 0.035
local TAP_MAX_SEC = 0.65
local TAP_MAX_MOVE = 45
local EDGE_REJECT_PX = 8
local LONG_PRESS_SEC = 2.8
local LONG_PRESS_MAX_MOVE = 80
local DEBOUNCE_SEC = 0.55
local BURST_WINDOW_SEC = 2.0
local BURST_MAX_EVENTS = 4
local BURST_COOLDOWN_SEC = 3.0
local PHYS_W = 758
local PHYS_H = 1024

local function u16_le(s, i)
  local b1, b2 = s:byte(i, i + 1)
  return b1 + b2 * 256
end

local function u32_le(s, i)
  local b1, b2, b3, b4 = s:byte(i, i + 3)
  return b1 + b2 * 256 + b3 * 65536 + b4 * 16777216
end

local function s32_le(s, i)
  local v = u32_le(s, i)
  if v >= 2147483648 then
    v = v - 4294967296
  end
  return v
end

local function read_meta_text()
  for _, p in ipairs(META_PATHS) do
    local f = io.open(p, "r")
    if f then
      local txt = f:read("*a")
      f:close()
      if txt and #txt > 10 then
        return txt
      end
    end
  end
  return ""
end

local function load_gesture_config()
  local cfg = {
    enabled = true,
    orientation = "portrait",
    swipe_left = "next_page",
    swipe_right = "prev_page",
    swipe_down = "disabled",
    swipe_up = "disabled",
    long_press = "exit_dashboard",
    widget_scroll_enabled = true,
    show_gesture_feedback = true,
    standby_wake_on_tap = true,
    scroll_zones = {},
  }
  local txt = read_meta_text()
  if txt == "" then
    return cfg
  end
  local orient = txt:match('"orientation"%s*:%s*"([^"]+)"')
  if orient then cfg.orientation = orient end
  if txt:match('"standby_wake_on_tap"%s*:%s*false') then cfg.standby_wake_on_tap = false end
  local gblock = txt:match('"gestures"%s*:%s*(%b{})')
  if gblock then
    if gblock:match('"enabled"%s*:%s*false') then cfg.enabled = false end
    if gblock:match('"show_gesture_feedback"%s*:%s*false') then cfg.show_gesture_feedback = false end
    if gblock:match('"widget_scroll_enabled"%s*:%s*false') then cfg.widget_scroll_enabled = false end
    for _, k in ipairs({ "swipe_left", "swipe_right", "swipe_down", "swipe_up", "long_press" }) do
      local v = gblock:match('"' .. k .. '"%s*:%s*"([^"]+)"')
      if v then cfg[k] = v end
    end
  end
  local zblock = txt:match('"scroll_zones"%s*:%s*(%b[])')
  if zblock then
    for item in zblock:gmatch("(%b{})") do
      local id = item:match('"id"%s*:%s*"([^"]+)"')
      local x1 = tonumber(item:match('"x1"%s*:%s*(%d+)'))
      local y1 = tonumber(item:match('"y1"%s*:%s*(%d+)'))
      local x2 = tonumber(item:match('"x2"%s*:%s*(%d+)'))
      local y2 = tonumber(item:match('"y2"%s*:%s*(%d+)'))
      if id and x1 and y1 and x2 and y2 then
        table.insert(cfg.scroll_zones, { id = id, x1 = x1, y1 = y1, x2 = x2, y2 = y2 })
      end
    end
  end
  return cfg
end

local function print_banner(msg)
  local clean = msg:gsub('["`$\\]', "")
  os.execute(string.format('/usr/sbin/eips 1 0 "%-24s" >/dev/null 2>&1', clean))
end

local function show_feedback(cfg, msg)
  if not cfg.show_gesture_feedback then return end
  print_banner(msg)
end

local function get_frontlight()
  local p = io.popen('/usr/bin/lipc-get-prop com.lab126.powerd flIntensity 2>/dev/null')
  local cur = 0
  if p then
    cur = tonumber(p:read("*a") or "0") or 0
    p:close()
  end
  return cur
end

local function set_frontlight(level, show_banner)
  local clamped = math.max(0, math.min(24, level))
  local pct = math.floor((clamped * 100 / 24) + 0.5)
  os.execute(string.format('/bin/sh /mnt/us/dashboard/set_frontlight.sh %d >/dev/null 2>&1', clamped))
  if clamped > 0 then
    os.execute(string.format('/bin/sh /mnt/us/dashboard/wake_frontlight.sh %d timer_only >/dev/null 2>&1 &', clamped))
  else
    os.execute('rm -f /tmp/inkycal_fl_timer_id')
  end
  if show_banner ~= false then
    print_banner(string.format("Light: %d%%", pct))
    os.execute('(TS=$$; echo $TS > /tmp/inkycal_banner_id; sleep 2; [ "$(cat /tmp/inkycal_banner_id 2>/dev/null)" = "$TS" ] && [ -f /tmp/inkycal.png ] && /usr/sbin/eips -g /tmp/inkycal.png >/dev/null 2>&1) &')
  end
end

local function cycle_frontlight()
  local cur = get_frontlight()
  local nxt = 0
  if cur < 3 then
    nxt = 6
  elseif cur < 9 then
    nxt = 12
  elseif cur < 15 then
    nxt = 18
  elseif cur < 21 then
    nxt = 24
  else
    nxt = 0
  end
  set_frontlight(nxt)
end

local function step_frontlight(delta_steps)
  local cur = get_frontlight()
  local snapped = math.floor((cur + 3) / 6) * 6
  set_frontlight(snapped + delta_steps * 6)
end

local function find_scroll_widget(cfg, x, y)
  for _, z in ipairs(cfg.scroll_zones) do
    if x >= z.x1 and x <= z.x2 and y >= z.y1 and y <= z.y2 then
      return z.id
    end
  end
  return nil
end

local function is_push_daemon_running()
  local f = io.open("/tmp/inkycal_push.pid", "r")
  if not f then return false end
  local pid = (f:read("*a") or ""):match("%d+")
  f:close()
  if not pid then return false end
  local rc = os.execute("kill -0 " .. pid .. " >/dev/null 2>&1")
  return rc == 0 or rc == true
end

local function execute_action(cfg, action)
  if not action or action == "disabled" then return end
  local push_on = is_push_daemon_running()

  if action == "next_page" then
    show_feedback(cfg, "Next page...")
    if push_on then
      os.execute('wget -q -T 20 -O /dev/null "' .. SERVER_BASE .. '/action/next" >/dev/null 2>&1')
    else
      os.execute('wget -q -T 25 -O /dev/null "' .. SERVER_BASE .. '/action/next" && sh /mnt/us/dashboard/update_dashboard.sh force')
    end
  elseif action == "prev_page" then
    show_feedback(cfg, "Prev page...")
    if push_on then
      os.execute('wget -q -T 20 -O /dev/null "' .. SERVER_BASE .. '/action/prev" >/dev/null 2>&1')
    else
      os.execute('wget -q -T 25 -O /dev/null "' .. SERVER_BASE .. '/action/prev" && sh /mnt/us/dashboard/update_dashboard.sh force')
    end
  elseif action == "refresh" then
    show_feedback(cfg, "Refreshing...")
    os.execute('wget -q -T 25 -O /dev/null "' .. SERVER_BASE .. '/action/refresh" && sh /mnt/us/dashboard/update_dashboard.sh deep_clean')
  elseif action == "jump_watchface" then
    show_feedback(cfg, "Jump to page...")
    if push_on then
      os.execute('wget -q -T 20 -O /dev/null "' .. SERVER_BASE .. '/action/watchface?slot=long_press" >/dev/null 2>&1')
    else
      os.execute('wget -q -T 25 -O /dev/null "' .. SERVER_BASE .. '/action/watchface?slot=long_press" && sh /mnt/us/dashboard/update_dashboard.sh force')
    end
  elseif action == "cycle_frontlight" then
    cycle_frontlight()
  elseif action == "exit_dashboard" then
    show_feedback(cfg, "Exiting dashboard...")
    os.execute('sh /mnt/us/dashboard/stop_dashboard.sh')
  else
    -- Generic server-side shortcut (open_page_chooser, open_settings, toggle_theme, cycle_orientation, etc.)
    local p = io.popen('wget -q -T 20 -O - "' .. SERVER_BASE .. '/action/gesture?act=' .. action .. '&slot=long_press" 2>/dev/null')
    if p then
      local resp = p:read("*a") or ""
      p:close()
      if not push_on then
        local redraw = resp:match('"redraw"%s*:%s*"([^"]+)"')
        if redraw == "fast" then
          os.execute('sh /mnt/us/dashboard/update_dashboard.sh fast >/dev/null 2>&1')
        elseif redraw == "full" then
          os.execute('sh /mnt/us/dashboard/update_dashboard.sh force >/dev/null 2>&1')
        end
      end
    end
  end
end

local function handle_tap(cfg, px, py)
  if not cfg.enabled then return end
  local url = string.format("%s/action/tap?x=%d&y=%d", SERVER_BASE, math.floor(px), math.floor(py))
  local p = io.popen('wget -q -T 25 -O - "' .. url .. '" 2>/dev/null')
  if not p then return end
  local resp = p:read("*a") or ""
  p:close()
  if not resp:match('"handled"%s*:%s*true') then
    return
  end
  local redraw = resp:match('"redraw"%s*:%s*"([^"]+)"')
  local fl = resp:match('"fl_intensity"%s*:%s*(%d+)')
  if fl then
    set_frontlight(tonumber(fl), redraw == "none" or not redraw)
  end
  local local_act = resp:match('"local_action"%s*:%s*"([^"]+)"')
  if local_act == "exit" then
    show_feedback(cfg, "Exiting dashboard...")
    os.execute('sh /mnt/us/dashboard/stop_dashboard.sh')
    return
  elseif local_act == "deep_clean" then
    os.execute('sh /mnt/us/dashboard/update_dashboard.sh deep_clean')
    return
  end
  if is_push_daemon_running() then
    -- Push daemon already receives the dirty-rect frame & meta over /action/stream
    return
  end
  if redraw == "fast" then
    os.execute('wget -q -T 10 -O /tmp/inkycal_meta.tmp "' .. SERVER_BASE .. '/meta.json" 2>/dev/null && [ -s /tmp/inkycal_meta.tmp ] && mv /tmp/inkycal_meta.tmp /tmp/inkycal_meta.json && cp /tmp/inkycal_meta.json /tmp/meta.json 2>/dev/null || true; if grep -q \'"fl_timeout_seconds"[[:space:]]*:[[:space:]]*0\\([^0-9]\\|$\\)\' /tmp/inkycal_meta.json 2>/dev/null; then rm -f /tmp/inkycal_fl_timer_id; fi')
    os.execute('wget -q -T 10 -O /tmp/inkycal_fast.png "' .. SERVER_BASE .. '/inkycal.png" && mv /tmp/inkycal_fast.png /tmp/inkycal.png && /usr/sbin/eips -g /tmp/inkycal.png >/dev/null 2>&1')
    local settle = tonumber(resp:match('"settle_sec"%s*:%s*(%d+)'))
    if settle and settle > 0 then
      os.execute(string.format('(sleep %d; wget -q -T 10 -O /tmp/inkycal_settle.png "%s/inkycal.png" && mv /tmp/inkycal_settle.png /tmp/inkycal.png && /usr/sbin/eips -g /tmp/inkycal.png) >/dev/null 2>&1 &', settle, SERVER_BASE))
    end
  elseif redraw == "full" then
    os.execute('sh /mnt/us/dashboard/update_dashboard.sh force')
  end
end

local function to_logical_coords(orient, px, py)
  if orient == "landscape_cw" then
    return py, PHYS_W - px, PHYS_H, PHYS_W
  elseif orient == "landscape_ccw" then
    return PHYS_H - py, px, PHYS_H, PHYS_W
  end
  return px, py, PHYS_W, PHYS_H
end

local function handle_vertical_swipe(cfg, phys_sx, phys_sy, log_dy)
  if not cfg.enabled then return end

  if cfg.widget_scroll_enabled then
    -- Inside a scrollable widget (scroll_zones are in physical coords)
    local wid = find_scroll_widget(cfg, phys_sx, phys_sy)
    if wid then
      local dir = (log_dy < 0) and "next" or "prev"
      show_feedback(cfg, dir == "next" and "Scroll next..." or "Scroll prev...")
      local url = string.format("%s/action/scroll?widget_id=%s&dir=%s", SERVER_BASE, wid, dir)
      if is_push_daemon_running() then
        os.execute('wget -q -T 15 -O /dev/null "' .. url .. '" >/dev/null 2>&1')
      else
        os.execute('wget -q -T 15 -O /dev/null "' .. url .. '" && wget -q -T 10 -O /tmp/inkycal_fast.png "' .. SERVER_BASE .. '/inkycal.png" && mv /tmp/inkycal_fast.png /tmp/inkycal.png && /usr/sbin/eips -g /tmp/inkycal.png >/dev/null 2>&1')
      end
      return
    end
  end

  -- Fallback to configured global vertical swipe
  execute_action(cfg, log_dy > 0 and cfg.swipe_down or cfg.swipe_up)
end

local dev, err = io.open(EVENT_DEV, "rb")
if not dev then
  io.stderr:write("Failed to open " .. EVENT_DEV .. ": " .. tostring(err) .. "\n")
  os.exit(1)
end

local touching = false
local synced_start = false
local got_x, got_y = false, false
local cur_x, cur_y = nil, nil
local start_t, start_x, start_y = 0, nil, nil
local last_action_t = 0
local burst_times = {}
local burst_cooldown_until = 0

while true do
  local chunk = dev:read(16)
  if not chunk or #chunk < 16 then
    break
  end
  local sec = u32_le(chunk, 1)
  local usec = u32_le(chunk, 5)
  local ev_type = u16_le(chunk, 9)
  local ev_code = u16_le(chunk, 11)
  local ev_val = s32_le(chunk, 13)
  local now_t = sec + (usec / 1000000.0)

  if ev_type == 3 then
    if ev_code == 0 or ev_code == 53 then
      cur_x = ev_val
      got_x = true
      if touching and not synced_start then start_x = ev_val end
    elseif ev_code == 1 or ev_code == 54 then
      cur_y = ev_val
      got_y = true
      if touching and not synced_start then start_y = ev_val end
    end
  elseif ev_type == 0 and ev_code == 0 then
    if touching and not synced_start and got_x and got_y and cur_x and cur_y then
      start_x = start_x or cur_x
      start_y = start_y or cur_y
      synced_start = true
    end
  elseif ev_type == 1 and ev_code == 330 then
    if ev_val == 1 then
      touching = true
      synced_start = false
      got_x, got_y = false, false
      cur_x, cur_y = nil, nil
      start_t = now_t
      start_x, start_y = nil, nil
    elseif ev_val == 0 and touching then
      touching = false
      synced_start = false
      local dt = now_t - start_t
      local sx = start_x or cur_x
      local sy = start_y or cur_y
      local lx = cur_x or sx
      local ly = cur_y or sy
      local has_fresh_coords = got_x and got_y and sx ~= nil and sy ~= nil and lx ~= nil and ly ~= nil
      -- Reset cached coords immediately so a bare BTN_TOUCH glitch can never replay stale coords
      got_x, got_y = false, false
      cur_x, cur_y = nil, nil
      start_x, start_y = nil, nil

      -- Track rapid capacitive noise bursts (e.g. cyttsp static/charger storms)
      local kept = {}
      for _, bt in ipairs(burst_times) do
        if (now_t - bt) <= BURST_WINDOW_SEC then
          table.insert(kept, bt)
        end
      end
      table.insert(kept, now_t)
      burst_times = kept
      if #burst_times >= BURST_MAX_EVENTS then
        burst_cooldown_until = now_t + BURST_COOLDOWN_SEC
      end

      if now_t >= burst_cooldown_until and (now_t - last_action_t) >= DEBOUNCE_SEC then
        local sf = io.open("/tmp/inkycal_standby", "r")
        local standby_mode = nil
        if sf then
          standby_mode = (sf:read("*a") or ""):gsub("%s+", "")
          sf:close()
        end
        local standby_handled = false
        if standby_mode and dt >= TAP_MIN_SEC then
          local cfg = load_gesture_config()
          if cfg.standby_wake_on_tap then
            last_action_t = now_t
            standby_handled = true
            os.execute('sh /mnt/us/dashboard/toggle_standby.sh off >/dev/null 2>&1')
          elseif standby_mode ~= "fl_only" then
            last_action_t = now_t
            standby_handled = true
          end
        end
        if not standby_handled and has_fresh_coords then
          local cfg = load_gesture_config()
          local lsx, lsy, log_w, _ = to_logical_coords(cfg.orientation, sx, sy)
          local lex, ley, _, _ = to_logical_coords(cfg.orientation, lx, ly)
          local dx = lex - lsx
          local dy = ley - lsy
          local adx, ady = math.abs(dx), math.abs(dy)
          local is_bezel_spike = (lx <= EDGE_REJECT_PX or lx >= (PHYS_W - EDGE_REJECT_PX) or ly <= EDGE_REJECT_PX or ly >= (PHYS_H - EDGE_REJECT_PX))
          if (adx >= SWIPE_MIN_PX or ady >= SWIPE_MIN_PX) and dt >= TAP_MIN_SEC and dt <= 2.5 then
            os.execute('/bin/sh /mnt/us/dashboard/wake_frontlight.sh >/dev/null 2>&1 &')
            last_action_t = now_t
            if adx > ady then
              if cfg.enabled then
                execute_action(cfg, dx < 0 and cfg.swipe_left or cfg.swipe_right)
              end
            else
              handle_vertical_swipe(cfg, sx, sy, dy)
            end
          elseif not is_bezel_spike and dt >= TAP_MIN_SEC and dt <= TAP_MAX_SEC and adx <= TAP_MAX_MOVE and ady <= TAP_MAX_MOVE then
            os.execute('/bin/sh /mnt/us/dashboard/wake_frontlight.sh >/dev/null 2>&1 &')
            last_action_t = now_t
            handle_tap(cfg, lx, ly)
          elseif dt >= LONG_PRESS_SEC and adx < LONG_PRESS_MAX_MOVE and ady < LONG_PRESS_MAX_MOVE then
            os.execute('/bin/sh /mnt/us/dashboard/wake_frontlight.sh >/dev/null 2>&1 &')
            last_action_t = now_t
            if cfg.enabled then execute_action(cfg, cfg.long_press) end
          end
        elseif not standby_handled and dt >= LONG_PRESS_SEC then
          last_action_t = now_t
          local cfg = load_gesture_config()
          if cfg.enabled then execute_action(cfg, cfg.long_press) end
        end
      end
    end
  end
end
