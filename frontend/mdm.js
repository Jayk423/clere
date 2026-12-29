(() => {
  const $ = (sel) => document.querySelector(sel);
  const APP_BASE = new URL(window.location.pathname.endsWith("/") ? ".." : ".", window.location.href).href.replace(/\/+$/, "");

  let config = null;
  let selectedDeviceId = new URLSearchParams(window.location.search).get("device") || "";
  const statusMap = new Map();
  const appsMap = new Map();
  let saveTimer = null;
  let toastTimer = null;

  function showToast(msg) {
    const el = $("#mdm-toast");
    if (!el) return;
    el.textContent = msg;
    if (typeof el.showPopover === "function") {
      try { el.hidePopover(); } catch {}
      try { el.showPopover(); } catch {}
    }
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      el.classList.remove("show");
      if (typeof el.hidePopover === "function") {
        try { el.hidePopover(); } catch {}
      }
    }, 2600);
  }

  const BOLT_SVG = `<svg class="ico ico-bolt" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>`;

  function escapeHtml(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  async function apiFetch(path, opts = {}) {
    const headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
    if (opts.body instanceof FormData) delete headers["Content-Type"];
    const resp = await fetch(`${APP_BASE}/api${path}`, Object.assign({}, opts, { headers }));
    if (!resp.ok) {
      const err = await resp.json().catch(() => ({}));
      throw new Error(err.detail || `HTTP ${resp.status}`);
    }
    return resp.json();
  }

  function tabletDevices() {
    return (config?.devices || []).filter((d) => d.kind === "tablet");
  }

  function currentDevice() {
    return tabletDevices().find((d) => d.id === selectedDeviceId) || null;
  }

  function ensureAk(dev) {
    if (!dev.android_kiosk) dev.android_kiosk = {};
    return dev.android_kiosk;
  }

  function scheduleSave() {
    clearTimeout(saveTimer);
    if ($("#mdm-sync-pill")) {
      $("#mdm-sync-pill").textContent = "Saving…";
      $("#mdm-sync-pill").classList.remove("ok");
    }
    saveTimer = setTimeout(async () => {
      if (!config) return;
      try {
        config = await apiFetch("/config", { method: "PUT", body: JSON.stringify(config) });
        if ($("#mdm-sync-pill")) {
          $("#mdm-sync-pill").textContent = "Synced";
          $("#mdm-sync-pill").classList.add("ok");
        }
        showToast("Policy saved & synced");
      } catch (err) {
        if ($("#mdm-sync-pill")) $("#mdm-sync-pill").textContent = "Save error";
        showToast(`Save failed: ${err.message}`);
      }
    }, 350);
  }

  async function loadFleet() {
    try {
      config = await apiFetch("/config");
    } catch (err) {
      showToast(`Failed to load config: ${err.message}`);
      return;
    }
    const tabs = tabletDevices();
    if (!tabs.length) {
      $("#mdm-empty-state")?.classList.remove("hidden");
      $("#mdm-workspace")?.classList.add("hidden");
      $("#mdm-fleet-summary").textContent = "0 tablets configured";
      $("#mdm-device-list").innerHTML = "";
      return;
    }
    $("#mdm-empty-state")?.classList.add("hidden");
    $("#mdm-workspace")?.classList.remove("hidden");

    if (!tabs.some((d) => d.id === selectedDeviceId)) {
      selectedDeviceId = tabs[0].id;
    }

    await Promise.all(
      tabs.map(async (d) => {
        try {
          const st = await apiFetch(`/tablet/${encodeURIComponent(d.id)}/status`);
          statusMap.set(d.id, st);
        } catch {
          statusMap.set(d.id, { reachable: false });
        }
      })
    );

    const onlineCount = tabs.filter((d) => statusMap.get(d.id)?.reachable).length;
    $("#mdm-fleet-summary").textContent = `${onlineCount}/${tabs.length} tablets online`;

    const firstSt = statusMap.get(selectedDeviceId) || statusMap.get(tabs[0].id) || {};
    const authOn = Boolean(firstSt.studio_auth_enabled);
    const authBadge = $("#mdm-auth-badge");
    if (authBadge) {
      authBadge.textContent = authOn ? "Studio Auth: Protected" : "Studio Auth: LAN Open";
      authBadge.classList.toggle("ok", authOn);
    }
    const apk = firstSt.apk || {};
    if ($("#mdm-apk-badge")) {
      $("#mdm-apk-badge").textContent = apk.available ? `APK v${apk.version_name}` : "APK: Not built";
    }

    renderSidebar();
    await renderSelectedDevice();
  }

  function renderSidebar() {
    const list = $("#mdm-device-list");
    if (!list) return;
    const tabs = tabletDevices();
    list.innerHTML = tabs
      .map((d) => {
        const st = statusMap.get(d.id) || {};
        const online = Boolean(st.reachable);
        const batt = st.battery_percent != null ? `${st.battery_percent}%${st.charging ? ` ${BOLT_SVG}` : ""}` : "—";
        const ver = st.app_version ? `v${st.app_version}` : (d.android_kiosk?.enabled ? "Waiting" : "Disabled");
        return `
          <button type="button" class="mdm-dev-item ${d.id === selectedDeviceId ? "active" : ""}" ${d.id === selectedDeviceId ? 'aria-current="true"' : ""} data-select-dev="${escapeHtml(d.id)}">
            <div class="mdm-dev-item-top">
              <span class="mdm-inline"><span class="dev-dot ${online ? "online" : ""}"></span>${escapeHtml(d.name)}</span>
              <span class="muted" style="font-size:11.5px;">${escapeHtml(ver)}</span>
            </div>
            <div class="mdm-dev-item-sub">
              <span>${st.is_device_owner ? "Device Owner" : (online ? "Standard" : "Offline")}</span>
              <span class="mdm-inline">${batt}</span>
            </div>
          </button>`;
      })
      .join("");

    list.querySelectorAll("[data-select-dev]").forEach((btn) => {
      btn.addEventListener("click", () => {
        selectedDeviceId = btn.getAttribute("data-select-dev");
        const u = new URL(window.location.href);
        u.searchParams.set("device", selectedDeviceId);
        history.replaceState(null, "", u.toString());
        renderSidebar();
        renderSelectedDevice();
      });
    });
  }

  async function renderSelectedDevice() {
    const dev = currentDevice();
    if (!dev) return;
    const ak = ensureAk(dev);
    let st = statusMap.get(dev.id) || {};
    try {
      st = await apiFetch(`/tablet/${encodeURIComponent(dev.id)}/status`);
      statusMap.set(dev.id, st);
    } catch {}

    const online = Boolean(st.reachable);
    const caps = new Set(Array.isArray(st.capabilities) ? st.capabilities : []);

    $("#mdm-dev-name").textContent = dev.name;
    document.title = `${dev.name} · Clere MDM`;
    $("#mdm-dev-dot")?.classList.toggle("online", online);
    $("#mdm-dev-status-text").textContent = !ak.enabled
      ? "MDM agent disabled — toggle MDM Enabled to pair"
      : online
        ? "Connected via WebSocket"
        : "Offline · waiting for tablet connection…";
    $("#mdm-mode-badge").textContent = !online ? "Offline" : st.is_device_owner ? "Device Owner MDM" : "Standard Mode";
    $("#mdm-mode-badge").classList.toggle("ok", online && st.is_device_owner);
    $("#mdm-enabled").checked = Boolean(ak.enabled);
    $("#btn-mdm-remote").disabled = !online;

    $("#tel-batt").innerHTML = st.battery_percent != null
      ? `${st.battery_percent}%${st.charging ? ` ${BOLT_SVG}` : ""}${st.battery_temp_c != null ? ` · ${escapeHtml(st.battery_temp_c)}°C` : ""}`
      : "—";
    $("#tel-wifi").textContent = st.wifi_ssid
      ? `${st.wifi_ssid}${st.wifi_signal_dbm != null ? ` (${st.wifi_signal_dbm} dBm)` : ""}`
      : st.wifi_signal_dbm != null ? `${st.wifi_signal_dbm} dBm` : "—";

    const sc = st.screen_on == null ? "—" : st.screen_on ? "On" : "Off";
    const brPct = st.screen_brightness != null ? `${Math.round((st.screen_brightness / 255) * 100)}%` : "—";
    $("#tel-screen").textContent = `${sc} · ${brPct}${st.auto_brightness ? " (Auto)" : ""}`;
    if (st.screen_brightness != null) {
      $("#mdm-br-slider").value = String(st.screen_brightness);
      $("#mdm-br-val").textContent = `${Math.round((st.screen_brightness / 255) * 100)}% (${st.screen_brightness}/255)`;
    }
    $("#mdm-auto-br").checked = Boolean(online ? (st.auto_brightness ?? ak.auto_brightness) : ak.auto_brightness);

    const volPct = st.media_volume_pct != null ? st.media_volume_pct : 50;
    $("#tel-vol").textContent = st.media_volume_pct != null ? `${volPct}%${st.media_muted ? " (Muted)" : ""}` : "—";
    $("#mdm-vol-slider").value = String(volPct);
    $("#mdm-vol-val").textContent = `${volPct}%`;
    $("#mdm-mute").checked = Boolean(st.media_muted);

    const ram = st.ram_free_mb != null ? `${(st.ram_free_mb / 1024).toFixed(1)} GB RAM` : "—";
    const sto = st.storage_free_mb != null ? `${Math.round(st.storage_free_mb / 1024)} GB free` : "—";
    $("#tel-mem").textContent = `${ram} · ${sto}`;
    $("#tel-model").textContent = [st.device_model, st.app_version ? `v${st.app_version}` : ""].filter(Boolean).join(" · ") || "—";

    $("#mdm-caps-row").innerHTML = caps.size
      ? `<strong>Active capabilities:</strong> ${Array.from(caps).map((c) => escapeHtml(c.replace(/_/g, " "))).join(" · ")}`
      : "";
    $("#mdm-do-hint").textContent = st.is_device_owner ? "" : "(Reboot & OTA require Device Owner MDM)";

    document.querySelectorAll("[data-mdm-act], [data-media-act], #btn-mdm-shot, #btn-mdm-set-br, #btn-mdm-set-vol, #btn-mdm-load-logs, #btn-mdm-wipe").forEach((btn) => {
      const reqCap = btn.getAttribute("data-mdm-cap");
      btn.disabled = !online || (reqCap && !caps.has(reqCap));
    });

    const apk = st.apk || {};
    $("#mdm-apk-meta").textContent = apk.available
      ? `Server APK ready: v${apk.version_name} (${(apk.size_bytes / (1024 * 1024)).toFixed(1)} MB) · SHA-256 ${String(apk.apk_sha256 || "").slice(0, 12)}…`
      : "No clere-kiosk.apk built or uploaded yet.";

    // Sync Policies & Guardrails form fields
    $("#pol-lock-task").checked = ak.lock_task_enabled !== false;
    $("#pol-disallow-vol").checked = Boolean(ak.disallow_volume_keys);
    $("#pol-disallow-usb").checked = Boolean(ak.disallow_usb_file_transfer);
    $("#pol-disallow-reset").checked = Boolean(ak.disallow_factory_reset);
    $("#pol-disallow-media").checked = Boolean(ak.disallow_mount_physical_media);
    $("#pol-orient-lock").value = ak.orientation_lock || "auto";
    $("#pol-pin").value = ak.kiosk_pin || "0000";

    $("#pol-reboot-sched").value = ak.reboot_schedule || "off";
    $("#pol-reboot-hour").value = String(ak.reboot_hour ?? 4);
    $("#pol-reboot-day").value = String(ak.reboot_weekday ?? 6);
    $("#pol-reboot-day-wrap").classList.toggle("hidden", (ak.reboot_schedule || "off") !== "weekly");

    $("#pol-qmode").value = ak.quiet_mode || "off";
    $("#pol-qsched").value = ak.quiet_use_custom_hours ? "custom" : "global";
    $("#pol-qcustom-grid").classList.toggle("hidden", !ak.quiet_use_custom_hours);
    $("#pol-qstart").value = String(ak.quiet_start_hour ?? 23);
    $("#pol-qend").value = String(ak.quiet_end_hour ?? 6);
    $("#pol-qbr").value = String(ak.quiet_brightness ?? 15);
    $("#pol-dbr").value = String(ak.day_brightness ?? 180);

    $("#pol-motion-en").checked = Boolean(ak.motion_wake_enabled);
    $("#pol-motion-sens").value = ak.motion_sensitivity || "medium";
    $("#pol-motion-timeout").value = String(ak.motion_timeout_seconds ?? 120);
    $("#pol-motion-quiet").checked = Boolean(ak.motion_wake_in_quiet_hours);

    // Recent events
    const evs = Array.isArray(st.recent_events) ? st.recent_events.slice().reverse() : [];
    $("#mdm-events-list").innerHTML = evs.length
      ? evs.map((e) => `<div class="mdm-event-row"><strong>${escapeHtml(e.event)}</strong><span class="muted">${escapeHtml(JSON.stringify(e.data || {}))} · ${escapeHtml(String(e.at || "").slice(11, 19))}</span></div>`).join("")
      : `<div class="muted" style="font-size:12px;">No recent device events yet.</div>`;

    await loadInstalledApps(dev, false);
  }

  async function loadInstalledApps(dev, refresh) {
    try {
      const res = await apiFetch(`/tablet/${encodeURIComponent(dev.id)}/apps?refresh=${refresh ? "true" : "false"}`);
      appsMap.set(dev.id, res.apps || []);
    } catch {}
    renderAppsList(dev);
  }

  function renderAppsList(dev) {
    const el = $("#mdm-apps-list");
    if (!el) return;
    const apps = appsMap.get(dev.id) || [];
    const q = ($("#mdm-apps-search")?.value || "").trim().toLowerCase();
    const allowed = new Set(ensureAk(dev).allowed_packages || []);
    const filtered = apps.filter((a) => !q || a.label.toLowerCase().includes(q) || a.package.toLowerCase().includes(q));
    if (!filtered.length) {
      el.innerHTML = `<div class="muted" style="font-size:12px;">No apps discovered yet. Click Refresh Apps when tablet is online.</div>`;
      return;
    }
    el.innerHTML = filtered
      .map((a) => `
        <label class="mdm-app-row">
          <input type="checkbox" data-app-pkg="${escapeHtml(a.package)}" ${allowed.has(a.package) ? "checked" : ""}>
          ${a.icon_data_uri ? `<img src="${a.icon_data_uri}" alt="">` : ""}
          <span>${escapeHtml(a.label)}</span>
        </label>`)
      .join("");
    el.querySelectorAll("[data-app-pkg]").forEach((chk) => {
      chk.addEventListener("change", () => {
        const ak = ensureAk(dev);
        const set = new Set(ak.allowed_packages || []);
        const pkg = chk.getAttribute("data-app-pkg");
        if (chk.checked) set.add(pkg);
        else set.delete(pkg);
        ak.allowed_packages = Array.from(set);
        scheduleSave();
      });
    });
  }

  async function runAction(action, params = {}) {
    const dev = currentDevice();
    if (!dev) return;
    try {
      await apiFetch(`/tablet/${encodeURIComponent(dev.id)}/action`, {
        method: "POST",
        body: JSON.stringify({ action, params }),
      });
      showToast(`Sent ${action}`);
      setTimeout(() => renderSelectedDevice(), 450);
    } catch (err) {
      showToast(err.message);
    }
  }

  // ── Remote Control Modal ──────────────────────────────────────────
  let remoteWs = null;
  let remotePingTimer = null;
  let remoteFpsTimer = null;
  let remoteFrames = 0;
  let remoteLatencyMs = null;
  let remoteBusy = false;
  let remoteA11y = false;
  let remoteLive = false;

  function syncRemoteInputs() {
    const canTouch = Boolean(remoteLive && remoteA11y && remoteWs && remoteWs.readyState === WebSocket.OPEN);
    const wsOpen = Boolean(remoteWs && remoteWs.readyState === WebSocket.OPEN);
    const dlg = $("#mdm-remote-dialog");
    dlg?.querySelectorAll("[data-remote-key]").forEach((btn) => {
      const k = btn.getAttribute("data-remote-key");
      btn.disabled = (k === "vol_up" || k === "vol_down") ? !wsOpen : !canTouch;
    });
    dlg?.querySelectorAll("[data-remote-action]").forEach((btn) => { btn.disabled = !wsOpen; });
    if ($("#mdm-remote-text-input")) $("#mdm-remote-text-input").disabled = !canTouch;
    if ($("#btn-mdm-remote-send")) $("#btn-mdm-remote-send").disabled = !canTouch;
    if ($("#btn-mdm-remote-paste")) $("#btn-mdm-remote-paste").disabled = !canTouch;
    $("#mdm-remote-stage")?.classList.toggle("view-only", !canTouch);
  }

  function closeRemote() {
    if (remotePingTimer) { clearInterval(remotePingTimer); remotePingTimer = null; }
    if (remoteFpsTimer) { clearInterval(remoteFpsTimer); remoteFpsTimer = null; }
    if (remoteWs) {
      try { remoteWs.close(1000, "Closed"); } catch {}
      remoteWs = null;
    }
    remoteFrames = 0;
    remoteLatencyMs = null;
    remoteBusy = false;
    remoteLive = false;
    syncRemoteInputs();
  }

  function updateA11yBadge(enabled) {
    remoteA11y = Boolean(enabled);
    const b = $("#mdm-remote-a11y-badge");
    if (b) {
      b.textContent = remoteA11y ? "Accessibility: Enabled (Interactive)" : "Accessibility: Not enabled (View-Only)";
      b.classList.toggle("ok", remoteA11y);
      b.classList.toggle("warn", !remoteA11y);
    }
    if (!remoteA11y) {
      $("#mdm-remote-setup-box")?.classList.remove("hidden");
      $("#btn-mdm-remote-setup")?.setAttribute("aria-expanded", "true");
    }
    syncRemoteInputs();
  }

  function openRemoteModal() {
    const dev = currentDevice();
    const dlg = $("#mdm-remote-dialog");
    const canvas = $("#mdm-remote-canvas");
    if (!dev || !dlg || !canvas) return;

    closeRemote();
    $("#mdm-remote-title").textContent = `Remote Control · ${dev.name}`;
    $("#mdm-remote-status").textContent = "Connecting…";
    $("#mdm-remote-stats").textContent = "— fps";
    $("#mdm-remote-overlay-text").textContent = "Starting live screen stream…";
    $("#mdm-remote-overlay").classList.remove("hidden");
    $("#mdm-remote-dot").classList.remove("online");
    $("#mdm-remote-setup-box").classList.add("hidden");
    $("#btn-mdm-remote-setup").setAttribute("aria-expanded", "false");

    if (!dlg.open) dlg.showModal();

    const mode = $("#mdm-remote-mode")?.value || "auto";
    const wsProto = APP_BASE.startsWith("https://") ? "wss://" : "ws://";
    const wsBase = APP_BASE.replace(/^https?:\/\//, wsProto);
    const ws = new WebSocket(`${wsBase}/api/tablet/${encodeURIComponent(dev.id)}/remote-ws?fps=12&max_width=960&quality=70&mode=${encodeURIComponent(mode)}`);
    ws.binaryType = "blob";
    remoteWs = ws;
    const ctx = canvas.getContext("2d");

    ws.addEventListener("open", () => {
      if (remoteWs !== ws) return;
      $("#mdm-remote-dot").classList.add("online");
      $("#mdm-remote-status").textContent = "Connected · starting capture…";
      syncRemoteInputs();
      remotePingTimer = setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "ping", ts: Date.now() }));
      }, 3000);
      remoteFpsTimer = setInterval(() => {
        const fps = remoteFrames;
        remoteFrames = 0;
        const lat = remoteLatencyMs != null ? ` · ${remoteLatencyMs} ms` : "";
        $("#mdm-remote-stats").textContent = `${fps} fps${lat}`;
      }, 1000);
    });

    ws.addEventListener("message", async (ev) => {
      if (remoteWs !== ws) return;
      if (typeof ev.data === "string") {
        try {
          const msg = JSON.parse(ev.data);
          if (msg.type === "remote_ready") {
            updateA11yBadge(msg.accessibility_enabled);
            if (msg.adb_accessibility_cmd) $("#mdm-adb-a11y").textContent = msg.adb_accessibility_cmd;
            if (msg.adb_project_media_cmd) $("#mdm-adb-media").textContent = msg.adb_project_media_cmd;
          } else if (msg.type === "stream_started") {
            remoteLive = true;
            syncRemoteInputs();
            $("#mdm-remote-status").textContent = msg.result?.mode === "kiosk_window" ? "Live · Kiosk View" : "Live · Full Screen";
          } else if (msg.type === "stream_error") {
            remoteLive = false;
            syncRemoteInputs();
            $("#mdm-remote-overlay-text").textContent = msg.error || "Stream failed";
            $("#mdm-remote-overlay").classList.remove("hidden");
            $("#mdm-remote-status").textContent = "Error";
          } else if (msg.type === "input_ok") {
            const r = msg.result || {};
            if (r.media_volume_pct != null) {
              showToast(`Volume: ${r.media_volume_pct}%`);
            } else if (msg.cmd === "browser.reload") {
              showToast("Dashboard reloaded");
            } else if (msg.cmd === "screen.on") {
              showToast("Tablet woken");
            } else if (msg.cmd === "screen.off") {
              showToast("Tablet put to sleep");
            } else if (msg.cmd === "input.key" && r.key) {
              showToast(`Sent ${r.key}`);
            }
          } else if (msg.type === "input_error") {
            showToast(msg.error || "Input failed");
          } else if (msg.type === "pong" && typeof msg.ts === "number") {
            remoteLatencyMs = Math.max(0, Date.now() - msg.ts);
          }
        } catch {}
        return;
      }
      remoteFrames += 1;
      if (remoteBusy) return;
      remoteBusy = true;
      try {
        const bmp = await createImageBitmap(ev.data);
        if (canvas.width !== bmp.width || canvas.height !== bmp.height) {
          canvas.width = bmp.width;
          canvas.height = bmp.height;
        }
        ctx.drawImage(bmp, 0, 0);
        bmp.close();
        $("#mdm-remote-overlay").classList.add("hidden");
      } catch {
      } finally {
        remoteBusy = false;
      }
    });

    ws.addEventListener("close", (ev) => {
      if (remoteWs !== ws) return;
      closeRemote();
      $("#mdm-remote-dot").classList.remove("online");
      $("#mdm-remote-status").textContent = ev.reason || "Disconnected";
      if (dlg.open && ev.code !== 1000) {
        $("#mdm-remote-overlay-text").textContent = ev.reason || "Remote session ended";
        $("#mdm-remote-overlay").classList.remove("hidden");
      }
    });
  }

  function wireUi() {
    // Tabs with roving tabindex & Arrow/Home/End keyboard navigation (Modern Web Guidance)
    const tabBtns = Array.from(document.querySelectorAll("[data-mdm-tab]"));
    function activateTab(btn, focusTab = false) {
      const target = btn.getAttribute("data-mdm-tab");
      tabBtns.forEach((b) => {
        const active = b === btn;
        b.classList.toggle("active", active);
        b.setAttribute("aria-selected", String(active));
        b.setAttribute("tabindex", active ? "0" : "-1");
      });
      document.querySelectorAll("[data-mdm-pane]").forEach((p) => {
        p.classList.toggle("hidden", p.getAttribute("data-mdm-pane") !== target);
      });
      if (focusTab) btn.focus();
    }
    tabBtns.forEach((btn, idx) => {
      btn.addEventListener("click", () => activateTab(btn));
      btn.addEventListener("keydown", (ev) => {
        if (ev.key === "ArrowRight") {
          ev.preventDefault();
          activateTab(tabBtns[(idx + 1) % tabBtns.length], true);
        } else if (ev.key === "ArrowLeft") {
          ev.preventDefault();
          activateTab(tabBtns[(idx - 1 + tabBtns.length) % tabBtns.length], true);
        } else if (ev.key === "Home") {
          ev.preventDefault();
          activateTab(tabBtns[0], true);
        } else if (ev.key === "End") {
          ev.preventDefault();
          activateTab(tabBtns[tabBtns.length - 1], true);
        }
      });
    });

    $("#btn-mdm-refresh-fleet")?.addEventListener("click", () => loadFleet());
    $("#btn-mdm-refresh")?.addEventListener("click", () => renderSelectedDevice());
    $("#btn-mdm-remote")?.addEventListener("click", () => openRemoteModal());

    $("#mdm-enabled")?.addEventListener("change", (e) => {
      const dev = currentDevice();
      if (!dev) return;
      ensureAk(dev).enabled = e.target.checked;
      scheduleSave();
    });

    // Brightness & Volume
    $("#mdm-br-slider")?.addEventListener("input", (e) => {
      const v = Number(e.target.value || 0);
      $("#mdm-br-val").textContent = `${Math.round((v / 255) * 100)}% (${v}/255)`;
    });
    $("#btn-mdm-set-br")?.addEventListener("click", () => runAction("display.brightness", { value: Number($("#mdm-br-slider").value || 180) }));
    $("#mdm-auto-br")?.addEventListener("change", (e) => {
      const dev = currentDevice();
      if (dev) { ensureAk(dev).auto_brightness = e.target.checked; scheduleSave(); }
      runAction("display.auto_brightness", { enabled: e.target.checked });
    });

    $("#mdm-vol-slider")?.addEventListener("input", (e) => {
      $("#mdm-vol-val").textContent = `${Number(e.target.value || 0)}%`;
    });
    $("#btn-mdm-set-vol")?.addEventListener("click", () => runAction("audio.volume", { percent: Number($("#mdm-vol-slider").value || 50) }));
    $("#mdm-mute")?.addEventListener("change", (e) => runAction("audio.mute", { muted: e.target.checked }));

    document.querySelectorAll("[data-media-act]").forEach((btn) => {
      btn.addEventListener("click", () => runAction("media.control", { action: btn.getAttribute("data-media-act") }));
    });
    document.querySelectorAll("[data-mdm-act]").forEach((btn) => {
      btn.addEventListener("click", () => runAction(btn.getAttribute("data-mdm-act"), {}));
    });

    $("#btn-mdm-shot")?.addEventListener("click", () => {
      const dev = currentDevice();
      if (!dev) return;
      $("#mdm-shot-wrap").classList.remove("hidden");
      $("#mdm-shot-img").src = `${APP_BASE}/api/tablet/${encodeURIComponent(dev.id)}/screenshot?t=${Date.now()}`;
    });

    // Apps & 3rd-party APK
    $("#btn-mdm-refresh-apps")?.addEventListener("click", async () => {
      const dev = currentDevice();
      if (!dev) return;
      await loadInstalledApps(dev, true);
      showToast("Installed apps refreshed");
    });
    $("#mdm-apps-search")?.addEventListener("input", () => {
      const dev = currentDevice();
      if (dev) renderAppsList(dev);
    });
    $("#mdm-app-apk-file")?.addEventListener("change", (e) => {
      const f = e.target.files?.[0];
      $("#mdm-app-apk-name").textContent = f ? f.name : "Silently install any Android app (Device Owner MDM)";
      $("#btn-mdm-install-app-apk").disabled = !f;
    });
    $("#btn-mdm-install-app-apk")?.addEventListener("click", async () => {
      const dev = currentDevice();
      const f = $("#mdm-app-apk-file")?.files?.[0];
      if (!dev || !f) return;
      const fd = new FormData();
      fd.append("file", f);
      $("#btn-mdm-install-app-apk").disabled = true;
      try {
        await apiFetch(`/tablet/${encodeURIComponent(dev.id)}/install-apk`, { method: "POST", body: fd });
        showToast(`Installing ${f.name} on ${dev.name}…`);
        $("#mdm-app-apk-file").value = "";
        $("#mdm-app-apk-name").textContent = "Silently install any Android app (Device Owner MDM)";
      } catch (err) {
        showToast(err.message);
        $("#btn-mdm-install-app-apk").disabled = false;
      }
    });

    // Provisioning QR & APK Upload
    async function loadProvisioning(tab = "pair") {
      const dev = currentDevice();
      if (!dev) return;
      const qs = new URLSearchParams({
        server_url: APP_BASE,
        wifi_ssid: ($("#mdm-zt-ssid")?.value || "").trim(),
        wifi_password: $("#mdm-zt-pass")?.value || "",
      });
      const data = await apiFetch(`/tablet/${encodeURIComponent(dev.id)}/provisioning?${qs.toString()}`);
      $("#mdm-pair-svg").innerHTML = data.pairing.qr_svg;
      $("#mdm-zt-svg").innerHTML = data.zero_touch.qr_svg;
      $("#mdm-zt-note").textContent = data.zero_touch.ready ? "Ready for factory-reset Zero-Touch scan." : "Build or upload clere-kiosk.apk first.";
      if (data.adb_device_owner_cmd) $("#mdm-adb-do").textContent = data.adb_device_owner_cmd;
      $("#mdm-qr-panel").classList.remove("hidden");
      const isZt = tab === "zt";
      $("#mdm-qr-zt-card").classList.toggle("hidden", !isZt);
      $("#mdm-qr-pair-card").classList.toggle("hidden", isZt);
    }

    $("#btn-mdm-gen-qr")?.addEventListener("click", async () => {
      const p = $("#mdm-qr-panel");
      if (!p.classList.contains("hidden")) {
        p.classList.add("hidden");
        $("#btn-mdm-gen-qr").textContent = "Show Pairing QR";
        return;
      }
      try {
        await loadProvisioning("pair");
        $("#btn-mdm-gen-qr").textContent = "Hide Pairing QR";
      } catch (err) { showToast(err.message); }
    });
    $("#btn-mdm-qr-pair")?.addEventListener("click", () => {
      $("#mdm-qr-pair-card").classList.remove("hidden");
      $("#mdm-qr-zt-card").classList.add("hidden");
    });
    $("#btn-mdm-qr-zt")?.addEventListener("click", () => {
      $("#mdm-qr-zt-card").classList.remove("hidden");
      $("#mdm-qr-pair-card").classList.add("hidden");
    });
    $("#btn-mdm-zt-regen")?.addEventListener("click", () => loadProvisioning("zt").then(() => showToast("Zero-Touch QR updated")).catch((e) => showToast(e.message)));
    $("#btn-mdm-rotate-tok")?.addEventListener("click", async () => {
      const dev = currentDevice();
      if (!dev) return;
      try {
        await apiFetch(`/tablet/${encodeURIComponent(dev.id)}/rotate-token`, { method: "POST" });
        await loadProvisioning("pair");
        showToast("Token rotated — scan updated Pairing QR");
      } catch (err) { showToast(err.message); }
    });

    $("#mdm-server-apk-file")?.addEventListener("change", (e) => {
      const f = e.target.files?.[0];
      $("#mdm-server-apk-name").textContent = f ? f.name : "No file selected";
      $("#btn-mdm-upload-apk").disabled = !f;
    });
    $("#btn-mdm-upload-apk")?.addEventListener("click", async () => {
      const f = $("#mdm-server-apk-file")?.files?.[0];
      if (!f) return;
      const fd = new FormData();
      fd.append("file", f);
      try {
        await apiFetch("/tablet/apk", { method: "POST", body: fd });
        showToast("Server APK uploaded");
        renderSelectedDevice();
      } catch (err) { showToast(err.message); }
    });

    // Policies & Guardrails bindings
    const bindPol = (sel, ev, fn) => {
      $(sel)?.addEventListener(ev, () => {
        const dev = currentDevice();
        if (!dev) return;
        fn(ensureAk(dev), $(sel));
        scheduleSave();
      });
    };
    bindPol("#pol-lock-task", "change", (ak, el) => { ak.lock_task_enabled = el.checked; });
    bindPol("#pol-disallow-vol", "change", (ak, el) => { ak.disallow_volume_keys = el.checked; });
    bindPol("#pol-disallow-usb", "change", (ak, el) => { ak.disallow_usb_file_transfer = el.checked; });
    bindPol("#pol-disallow-reset", "change", (ak, el) => { ak.disallow_factory_reset = el.checked; });
    bindPol("#pol-disallow-media", "change", (ak, el) => { ak.disallow_mount_physical_media = el.checked; });
    bindPol("#pol-orient-lock", "change", (ak, el) => { ak.orientation_lock = el.value; });
    bindPol("#pol-pin", "change", (ak, el) => {
      const d = el.value.replace(/\D+/g, "");
      if (d.length >= 4 && d.length <= 8) ak.kiosk_pin = d;
    });
    $("#btn-pol-pin-vis")?.addEventListener("click", () => {
      const inp = $("#pol-pin");
      const show = inp.type === "password";
      inp.type = show ? "text" : "password";
      $("#btn-pol-pin-vis").textContent = show ? "Hide" : "Show";
    });
    bindPol("#pol-reboot-sched", "change", (ak, el) => {
      ak.reboot_schedule = el.value;
      $("#pol-reboot-day-wrap").classList.toggle("hidden", el.value !== "weekly");
    });
    bindPol("#pol-reboot-hour", "change", (ak, el) => { ak.reboot_hour = Math.max(0, Math.min(23, Number(el.value || 4))); });
    bindPol("#pol-reboot-day", "change", (ak, el) => { ak.reboot_weekday = Math.max(0, Math.min(6, Number(el.value || 6))); });
    bindPol("#pol-qmode", "change", (ak, el) => { ak.quiet_mode = el.value; });
    bindPol("#pol-qsched", "change", (ak, el) => {
      ak.quiet_use_custom_hours = el.value === "custom";
      $("#pol-qcustom-grid").classList.toggle("hidden", !ak.quiet_use_custom_hours);
    });
    bindPol("#pol-qstart", "change", (ak, el) => { ak.quiet_start_hour = Math.max(0, Math.min(23, Number(el.value || 23))); });
    bindPol("#pol-qend", "change", (ak, el) => { ak.quiet_end_hour = Math.max(0, Math.min(23, Number(el.value || 6))); });
    bindPol("#pol-qbr", "change", (ak, el) => { ak.quiet_brightness = Math.max(0, Math.min(255, Number(el.value || 15))); });
    bindPol("#pol-dbr", "change", (ak, el) => { ak.day_brightness = Math.max(1, Math.min(255, Number(el.value || 180))); });
    bindPol("#pol-motion-en", "change", (ak, el) => { ak.motion_wake_enabled = el.checked; });
    bindPol("#pol-motion-sens", "change", (ak, el) => { ak.motion_sensitivity = el.value; });
    bindPol("#pol-motion-timeout", "change", (ak, el) => { ak.motion_timeout_seconds = Math.max(0, Math.min(3600, Number(el.value || 120))); });
    bindPol("#pol-motion-quiet", "change", (ak, el) => { ak.motion_wake_in_quiet_hours = el.checked; });

    $("#btn-mdm-wipe")?.addEventListener("click", async () => {
      const dev = currentDevice();
      if (!dev) return;
      const typed = window.prompt(`EMERGENCY FACTORY WIPE\n\nType WIPE to permanently erase "${dev.name}":`);
      if (typed?.trim() !== "WIPE") return;
      await runAction("system.wipe", { confirm: "WIPE" });
    });

    // Diagnostics & Logs
    $("#btn-mdm-load-logs")?.addEventListener("click", async () => {
      const dev = currentDevice();
      if (!dev) return;
      $("#mdm-logs-pre").textContent = "Fetching logs from tablet…";
      try {
        const res = await apiFetch(`/tablet/${encodeURIComponent(dev.id)}/logs?lines=200`);
        $("#mdm-logs-pre").textContent = (res.lines || []).join("\n") || "(No log lines returned)";
      } catch (err) {
        $("#mdm-logs-pre").textContent = `Failed to load logs: ${err.message}`;
      }
    });
    $("#btn-mdm-copy-logs")?.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText($("#mdm-logs-pre").textContent || ""); showToast("Logs copied"); } catch {}
    });
    $("#btn-mdm-clear-logs")?.addEventListener("click", () => { $("#mdm-logs-pre").textContent = ""; });

    // Copy ADB buttons
    document.querySelectorAll("[data-copy-id]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const txt = document.getElementById(btn.getAttribute("data-copy-id"))?.textContent?.trim() || "";
        if (!txt) return;
        try { await navigator.clipboard.writeText(txt); showToast("Command copied"); } catch {}
      });
    });

    // Enroll modal
    $("#btn-mdm-enroll")?.addEventListener("click", async () => {
      const dlg = $("#mdm-enroll-dialog");
      dlg.showModal();
      $("#mdm-enroll-meta").textContent = "Generating enrollment QR…";
      $("#mdm-enroll-svg").innerHTML = "";
      try {
        const data = await apiFetch(`/tablet/enrollment-qr?server_url=${encodeURIComponent(APP_BASE)}`, { method: "POST" });
        $("#mdm-enroll-svg").innerHTML = data.qr_svg;
        $("#mdm-enroll-meta").textContent = `Valid for ${Math.round((data.expires_in_seconds || 900) / 60)} minutes · scan with Clere Kiosk.`;
      } catch (err) { $("#mdm-enroll-meta").textContent = err.message; }
    });
    $("#btn-mdm-enroll-close")?.addEventListener("click", () => $("#mdm-enroll-dialog").close());
    $("#btn-mdm-enroll-done")?.addEventListener("click", () => { $("#mdm-enroll-dialog").close(); loadFleet(); });

    // Remote Control modal wiring
    const remoteDlg = $("#mdm-remote-dialog");
    remoteDlg?.addEventListener("close", () => { closeRemote(); remoteDlg.returnValue = ""; });
    $("#btn-mdm-remote-close")?.addEventListener("click", () => remoteDlg.close());
    $("#btn-mdm-remote-setup")?.addEventListener("click", () => {
      const box = $("#mdm-remote-setup-box");
      const hidden = box.classList.toggle("hidden");
      $("#btn-mdm-remote-setup").setAttribute("aria-expanded", String(!hidden));
    });
    $("#mdm-remote-mode")?.addEventListener("change", (e) => {
      if (remoteWs && remoteWs.readyState === WebSocket.OPEN) {
        remoteWs.send(JSON.stringify({ type: "stream_mode", mode: e.target.value }));
      }
    });
    remoteDlg?.querySelectorAll("[data-remote-key]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (remoteWs?.readyState === WebSocket.OPEN) {
          remoteWs.send(JSON.stringify({ type: "key", key: btn.getAttribute("data-remote-key") }));
        }
      });
    });
    remoteDlg?.querySelectorAll("[data-remote-action]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (remoteWs?.readyState === WebSocket.OPEN) {
          remoteWs.send(JSON.stringify({ type: "action", action: btn.getAttribute("data-remote-action") }));
        }
      });
    });
    $("#mdm-remote-text-form")?.addEventListener("submit", (e) => {
      e.preventDefault();
      const inp = $("#mdm-remote-text-input");
      if (inp.value && remoteWs?.readyState === WebSocket.OPEN) {
        remoteWs.send(JSON.stringify({ type: "text", text: inp.value }));
        inp.value = "";
      }
    });
    $("#btn-mdm-remote-paste")?.addEventListener("click", async () => {
      if (remoteWs?.readyState !== WebSocket.OPEN) return;
      try {
        const clip = await navigator.clipboard.readText();
        if (clip) {
          remoteWs.send(JSON.stringify({ type: "text", text: clip }));
          showToast("Clipboard pasted to tablet");
        }
      } catch {
        showToast("Clipboard permission denied by browser");
      }
    });

    // Direct desktop keyboard forwarding when Remote Control modal is open
    document.addEventListener("keydown", (ev) => {
      if (!remoteDlg?.open || !remoteLive || !remoteA11y || remoteWs?.readyState !== WebSocket.OPEN) return;
      const tag = (document.activeElement?.tagName || "").toUpperCase();
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (ev.key === "Escape" || ev.metaKey || ev.ctrlKey || ev.altKey) return;
      if (ev.key === "Enter") {
        ev.preventDefault();
        remoteWs.send(JSON.stringify({ type: "key", key: "enter" }));
      } else if (ev.key === "Backspace") {
        ev.preventDefault();
        remoteWs.send(JSON.stringify({ type: "key", key: "backspace" }));
      } else if (ev.key === "Tab") {
        ev.preventDefault();
        remoteWs.send(JSON.stringify({ type: "key", key: "tab" }));
      } else if (ev.key.length === 1) {
        ev.preventDefault();
        remoteWs.send(JSON.stringify({ type: "text", text: ev.key }));
      }
    });

    // Canvas pointer interaction
    const canvas = $("#mdm-remote-canvas");
    const ripple = $("#mdm-remote-ripple");
    let dragStart = null;
    const showRipple = (cx, cy) => {
      const sr = $("#mdm-remote-stage").getBoundingClientRect();
      ripple.style.left = `${cx - sr.left}px`;
      ripple.style.top = `${cy - sr.top}px`;
      ripple.classList.remove("hidden");
      setTimeout(() => ripple.classList.add("hidden"), 220);
    };
    const norm = (ev) => {
      const r = canvas.getBoundingClientRect();
      return {
        x: Math.max(0, Math.min(1, (ev.clientX - r.left) / Math.max(1, r.width))),
        y: Math.max(0, Math.min(1, (ev.clientY - r.top) / Math.max(1, r.height))),
      };
    };
    canvas?.addEventListener("pointerdown", (ev) => {
      if (document.activeElement && document.activeElement !== document.body) {
        try { document.activeElement.blur(); } catch {}
      }
      if (ev.button !== 0 || !remoteLive || !remoteA11y || remoteWs?.readyState !== WebSocket.OPEN) return;
      canvas.setPointerCapture(ev.pointerId);
      const { x, y } = norm(ev);
      dragStart = { x, y, cx: ev.clientX, cy: ev.clientY, t: Date.now() };
    });
    canvas?.addEventListener("pointerup", (ev) => {
      if (!dragStart || remoteWs?.readyState !== WebSocket.OPEN) { dragStart = null; return; }
      const end = norm(ev);
      const dist = Math.hypot(ev.clientX - dragStart.cx, ev.clientY - dragStart.cy);
      showRipple(ev.clientX, ev.clientY);
      if (dist < 12) {
        remoteWs.send(JSON.stringify({ type: "tap", x_norm: end.x, y_norm: end.y }));
      } else {
        remoteWs.send(JSON.stringify({
          type: "swipe",
          x1: dragStart.x, y1: dragStart.y, x2: end.x, y2: end.y,
          duration_ms: Math.max(80, Math.min(1200, Date.now() - dragStart.t)),
        }));
      }
      dragStart = null;
    });
    canvas?.addEventListener("pointercancel", () => { dragStart = null; });
  }

  wireUi();
  loadFleet();
})();
