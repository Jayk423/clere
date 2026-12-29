(() => {
  const $ = (sel) => document.querySelector(sel);
  const APP_BASE = new URL(window.location.pathname.endsWith("/") ? ".." : ".", window.location.href).href.replace(/\/+$/, "");
  const BOLT_SVG = `<svg class="ico ico-bolt" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>`;

  const SECTION_LABELS = {
    quiet_hours: "Quiet Hours",
    motion_wake: "Motion Wake",
    guardrails: "Guardrails & PIN",
    scheduled_reboot: "Scheduled Reboot",
    allowed_apps: "Allowed Apps",
    pages: "Pages",
  };
  const ALL_SECTIONS = Object.keys(SECTION_LABELS);

  let config = null;
  let activeNav = "devices";
  let selectedDeviceId = new URLSearchParams(window.location.search).get("device") || "";
  let editingPolicyId = null;
  let selectedPageId = null;
  let deployTargetAppId = null;

  const statusMap = new Map();
  let policiesData = { policies: [], assignments: {} };
  let pagesOverview = { pages: [], tablets: [], page_policies: [] };
  let libraryData = { clere_kiosk: {}, apps: [] };
  let fleetApps = [];
  let peSelectedApps = new Set();
  let peSelectedPages = new Set();
  let pgSelectedDevs = new Set();
  let pgSelectedPols = new Set();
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

  function renderHierarchicalSidebar() {
    // 1. Indented Devices
    const devWrap = $("#rail-children-devices");
    if (devWrap) {
      devWrap.innerHTML = tabletDevices().map((d) => {
        const online = Boolean(statusMap.get(d.id)?.reachable);
        const active = activeNav === "devices" && selectedDeviceId === d.id;
        return `
          <button type="button" class="mdm-rail-child ${active ? "active" : ""}" ${active ? 'aria-current="page"' : ""} data-rail-dev="${escapeHtml(d.id)}">
            <span class="dev-dot ${online ? "online" : ""}" aria-hidden="true"></span>
            <span class="mdm-rail-child-label">${escapeHtml(d.name)}</span>
          </button>`;
      }).join("");
      devWrap.querySelectorAll("[data-rail-dev]").forEach((b) => {
        b.addEventListener("click", () => {
          activeNav = "devices";
          showSectionShell("devices");
          showDeviceDetail(b.getAttribute("data-rail-dev"));
        });
      });
    }

    // 2. Indented Policies
    const polWrap = $("#rail-children-policies");
    if (polWrap) {
      polWrap.innerHTML = (policiesData.policies || []).map((p) => {
        const active = activeNav === "policies" && editingPolicyId === p.id;
        return `
          <button type="button" class="mdm-rail-child ${active ? "active" : ""}" ${active ? 'aria-current="page"' : ""} data-rail-pol="${escapeHtml(p.id)}">
            <span class="mdm-rail-child-label">${escapeHtml(p.name)}</span>
          </button>`;
      }).join("");
      polWrap.querySelectorAll("[data-rail-pol]").forEach((b) => {
        b.addEventListener("click", () => {
          activeNav = "policies";
          showSectionShell("policies");
          openPolicyEditor(b.getAttribute("data-rail-pol"));
        });
      });
    }

    // 3. Indented Pages
    const pgWrap = $("#rail-children-pages");
    if (pgWrap) {
      pgWrap.innerHTML = (pagesOverview.pages || []).map((pg) => {
        const active = activeNav === "pages" && selectedPageId === pg.id;
        return `
          <button type="button" class="mdm-rail-child ${active ? "active" : ""}" ${active ? 'aria-current="page"' : ""} data-rail-page="${escapeHtml(pg.id)}">
            <span class="mdm-rail-child-label">${escapeHtml(pg.name)}</span>
          </button>`;
      }).join("");
      pgWrap.querySelectorAll("[data-rail-page]").forEach((b) => {
        b.addEventListener("click", () => {
          activeNav = "pages";
          showSectionShell("pages");
          openPageDetail(b.getAttribute("data-rail-page"));
        });
      });
    }
  }

  function showSectionShell(section) {
    activeNav = section;
    document.querySelectorAll("[data-nav]").forEach((btn) => {
      const on = btn.getAttribute("data-nav") === section;
      btn.classList.toggle("active", on);
      if (on) btn.setAttribute("aria-current", "page");
      else btn.removeAttribute("aria-current");
    });
    document.querySelectorAll("[data-view]").forEach((v) => {
      v.classList.toggle("hidden", v.getAttribute("data-view") !== section);
    });
  }

  function switchNav(section) {
    showSectionShell(section);
    if (section === "devices") {
      showFleetList();
    } else if (section === "policies") {
      editingPolicyId = null;
      loadPoliciesView();
    } else if (section === "pages") {
      selectedPageId = null;
      loadPagesView();
    } else if (section === "apps") {
      loadAppsView();
    }
    renderHierarchicalSidebar();
  }

  async function refreshAll() {
    try {
      config = await apiFetch("/config");
    } catch (err) {
      showToast(`Failed to load config: ${err.message}`);
      return;
    }
    const tabs = tabletDevices();
    await Promise.all([
      ...tabs.map(async (d) => {
        try {
          statusMap.set(d.id, await apiFetch(`/tablet/${encodeURIComponent(d.id)}/status`));
        } catch {
          statusMap.set(d.id, { reachable: false });
        }
      }),
      apiFetch("/tablet/policies").then((r) => { policiesData = r; }).catch(() => {}),
      apiFetch("/tablet/pages-overview").then((r) => { pagesOverview = r; }).catch(() => {}),
      apiFetch("/tablet/library/apps").then((r) => { libraryData = r; }).catch(() => {}),
      apiFetch("/tablet/fleet/apps").then((r) => { fleetApps = r.apps || []; }).catch(() => {}),
    ]);

    const onlineCount = tabs.filter((d) => statusMap.get(d.id)?.reachable).length;
    $("#mdm-fleet-summary").textContent = `${onlineCount}/${tabs.length} tablets online`;
    $("#nav-count-devices").textContent = String(tabs.length);
    $("#nav-count-policies").textContent = String((policiesData.policies || []).length);
    $("#nav-count-pages").textContent = String((pagesOverview.pages || []).length);
    $("#nav-count-apps").textContent = String(1 + (libraryData.apps || []).length);

    const sampleSt = tabs.length ? (statusMap.get(tabs[0].id) || {}) : {};
    const authOn = Boolean(sampleSt.studio_auth_enabled);
    $("#mdm-auth-badge").textContent = authOn ? "Studio Auth: Protected" : "Studio Auth: LAN Open";
    $("#mdm-auth-badge").classList.toggle("ok", authOn);
    const apk = libraryData.clere_kiosk || sampleSt.apk || {};
    $("#mdm-apk-badge").textContent = apk.available ? `APK v${apk.version_name}` : "APK: Not built";

    renderHierarchicalSidebar();

    if (activeNav === "devices") {
      if (selectedDeviceId && currentDevice()) renderDeviceDetail();
      else renderFleetTable();
    } else if (activeNav === "policies") {
      if (editingPolicyId) openPolicyEditor(editingPolicyId);
      else renderPoliciesList();
    } else if (activeNav === "pages") {
      if (selectedPageId) openPageDetail(selectedPageId);
      else renderPagesOverview();
    } else if (activeNav === "apps") {
      renderAppsView();
    }
  }

  // ==================== DEVICES ====================
  function showFleetList() {
    selectedDeviceId = "";
    const u = new URL(window.location.href);
    u.searchParams.delete("device");
    history.replaceState(null, "", u.toString());
    document.title = "Devices · Clere MDM";
    $("#devices-fleet-view").classList.remove("hidden");
    $("#device-detail-view").classList.add("hidden");
    renderFleetTable();
    renderHierarchicalSidebar();
  }

  function showDeviceDetail(devId) {
    selectedDeviceId = devId;
    const u = new URL(window.location.href);
    u.searchParams.set("device", devId);
    history.replaceState(null, "", u.toString());
    $("#devices-fleet-view").classList.add("hidden");
    $("#device-detail-view").classList.remove("hidden");
    renderDeviceDetail();
    renderHierarchicalSidebar();
  }

  function renderFleetTable() {
    const tbody = $("#fleet-devices-tbody");
    const tabs = tabletDevices();
    $("#fleet-empty-state").classList.toggle("hidden", tabs.length > 0);
    if (!tabs.length) { tbody.innerHTML = ""; return; }

    const polById = new Map((policiesData.policies || []).map((p) => [p.id, p]));
    tbody.innerHTML = tabs.map((d) => {
      const st = statusMap.get(d.id) || {};
      const online = Boolean(st.reachable);
      const batt = st.battery_percent != null ? `${st.battery_percent}%${st.charging ? ` ${BOLT_SVG}` : ""}` : "—";
      const ver = st.app_version ? `v${st.app_version}` : "—";
      const mode = !online ? "Offline" : st.is_device_owner ? "Device Owner" : "Standard";
      const pols = (d.android_kiosk?.policy_ids || [])
        .map((pid) => polById.get(pid)?.name)
        .filter(Boolean);
      const polHtml = pols.length
        ? pols.map((n) => `<span class="mdm-pill accent">${escapeHtml(n)}</span>`).join(" ")
        : `<span class="muted">Direct settings</span>`;
      return `
        <tr>
          <th scope="row">
            <button type="button" class="mdm-link-btn" data-open-dev="${escapeHtml(d.id)}">${escapeHtml(d.name)}</button>
            <div class="muted" style="font-size:11.5px;font-weight:400;">${escapeHtml(st.device_model || d.id)}</div>
          </th>
          <td><span class="mdm-inline"><span class="dev-dot ${online ? "online" : ""}"></span>${online ? "Online" : "Offline"}</span></td>
          <td><span class="mdm-inline">${batt}</span></td>
          <td><span class="mdm-pill ${online && st.is_device_owner ? "ok" : ""}">${escapeHtml(ver)} · ${escapeHtml(mode)}</span></td>
          <td>${polHtml}</td>
          <td>
            <div class="mdm-btn-row">
              <button type="button" class="btn btn-primary btn-sm" data-fleet-remote="${escapeHtml(d.id)}" ${online ? "" : "disabled"}>Remote</button>
              <button type="button" class="btn btn-secondary btn-sm" data-open-dev="${escapeHtml(d.id)}">Manage</button>
            </div>
          </td>
        </tr>`;
    }).join("");

    tbody.querySelectorAll("[data-open-dev]").forEach((b) => {
      b.addEventListener("click", () => showDeviceDetail(b.getAttribute("data-open-dev")));
    });
    tbody.querySelectorAll("[data-fleet-remote]").forEach((b) => {
      b.addEventListener("click", () => {
        selectedDeviceId = b.getAttribute("data-fleet-remote");
        openRemoteModal();
      });
    });
  }

  async function renderDeviceDetail() {
    const dev = currentDevice();
    if (!dev) { showFleetList(); return; }
    let st = statusMap.get(dev.id) || {};
    try {
      st = await apiFetch(`/tablet/${encodeURIComponent(dev.id)}/status`);
      statusMap.set(dev.id, st);
    } catch {}

    const online = Boolean(st.reachable);
    const caps = new Set(Array.isArray(st.capabilities) ? st.capabilities : []);
    document.title = `${dev.name} · Clere MDM`;
    $("#mdm-dev-name").textContent = dev.name;
    $("#mdm-dev-dot").classList.toggle("online", online);
    $("#mdm-dev-status-text").textContent = !dev.android_kiosk?.enabled
      ? "MDM agent disabled"
      : online ? "Connected via WebSocket" : "Offline · waiting for tablet connection…";
    $("#mdm-mode-badge").textContent = !online ? "Offline" : st.is_device_owner ? "Device Owner MDM" : "Standard Mode";
    $("#mdm-mode-badge").classList.toggle("ok", online && st.is_device_owner);
    $("#mdm-enabled").checked = Boolean(dev.android_kiosk?.enabled);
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
    $("#mdm-auto-br").checked = Boolean(online ? (st.auto_brightness ?? dev.android_kiosk?.auto_brightness) : dev.android_kiosk?.auto_brightness);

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

    // Assigned policies checklist
    const assignedSet = new Set(dev.android_kiosk?.policy_ids || []);
    const allPols = policiesData.policies || [];
    $("#dev-assigned-policies").innerHTML = allPols.length
      ? allPols.map((p) => {
          const secs = (p.managed_sections || []).map((s) => SECTION_LABELS[s] || s).join(", ") || "No sections";
          return `
            <label class="mdm-eff-row" style="cursor:pointer;">
              <span class="mdm-inline">
                <input type="checkbox" data-dev-pol="${escapeHtml(p.id)}" ${assignedSet.has(p.id) ? "checked" : ""}>
                <strong>${escapeHtml(p.name)}</strong>
              </span>
              <span class="muted" style="font-size:11.5px;">${escapeHtml(secs)}</span>
            </label>`;
        }).join("")
      : `<div class="muted" style="font-size:12.5px;">No policies created yet. Click <strong>Manage Policies</strong> to create one.</div>`;

    $("#dev-assigned-policies").querySelectorAll("[data-dev-pol]").forEach((chk) => {
      chk.addEventListener("change", async () => {
        const pid = chk.getAttribute("data-dev-pol");
        const curAssign = new Set(policiesData.assignments?.[pid] || []);
        if (chk.checked) curAssign.add(dev.id);
        else curAssign.delete(dev.id);
        try {
          await apiFetch(`/tablet/policies/${encodeURIComponent(pid)}/assign`, {
            method: "POST",
            body: JSON.stringify({ device_ids: Array.from(curAssign) }),
          });
          showToast("Policy assignment updated & synced");
          await refreshAll();
        } catch (err) {
          showToast(err.message);
        }
      });
    });

    // Effective configuration preview
    const secSources = st.section_sources || {};
    const eff = st.effective_policy || {};
    const effPages = st.effective_page_ids || [];
    const previewRows = [
      ["Quiet Hours", eff.quiet_mode || "off", secSources.quiet_hours],
      ["Motion Wake", eff.motion_wake_enabled ? "Enabled" : "Off", secSources.motion_wake],
      ["Guardrails & Lock Task", `${eff.lock_task_enabled ? "Pinned" : "Unlocked"} · ${eff.orientation_lock || "auto"}`, secSources.guardrails],
      ["Scheduled Reboot", eff.reboot_schedule || "off", secSources.scheduled_reboot],
      ["Allowed Apps", `${eff.allowed_packages_count ?? 0} apps`, secSources.allowed_apps],
      ["Kiosk Pages", effPages.length ? `${effPages.length} assigned` : "All enabled pages", Object.values(st.page_sources || {}).find((s) => s !== "direct")],
    ];
    $("#dev-effective-preview").innerHTML = previewRows.map(([label, val, src]) => `
      <div class="mdm-eff-row">
        <span><strong>${escapeHtml(label)}</strong> · <span class="muted">${escapeHtml(val)}</span></span>
        <span class="mdm-pill ${src ? "accent" : ""}">${escapeHtml(src ? `Policy: ${src}` : "Device default")}</span>
      </div>`).join("");

    // Recent events
    const evs = Array.isArray(st.recent_events) ? st.recent_events.slice().reverse() : [];
    $("#mdm-events-list").innerHTML = evs.length
      ? evs.map((e) => `<div class="mdm-event-row"><strong>${escapeHtml(e.event)}</strong><span class="muted">${escapeHtml(JSON.stringify(e.data || {}))} · ${escapeHtml(String(e.at || "").slice(11, 19))}</span></div>`).join("")
      : `<div class="muted" style="font-size:12px;">No recent device events yet.</div>`;
  }

  async function runDeviceAction(action, params = {}) {
    const dev = currentDevice();
    if (!dev) return;
    try {
      await apiFetch(`/tablet/${encodeURIComponent(dev.id)}/action`, {
        method: "POST",
        body: JSON.stringify({ action, params }),
      });
      showToast(`Sent ${action}`);
      setTimeout(() => renderDeviceDetail(), 450);
    } catch (err) {
      showToast(err.message);
    }
  }

  async function runFleetBulkAction(action) {
    try {
      const res = await apiFetch("/tablet/fleet/action", {
        method: "POST",
        body: JSON.stringify({ action, device_ids: [] }),
      });
      const vals = Object.values(res.results || {});
      const ok = vals.filter((v) => v.ok).length;
      showToast(`${action}: succeeded on ${ok}/${vals.length} tablets`);
      setTimeout(() => refreshAll(), 600);
    } catch (err) {
      showToast(err.message);
    }
  }

  // ==================== POLICIES ====================
  async function loadPoliciesView() {
    document.title = "Policies · Clere MDM";
    $("#policies-list-view").classList.remove("hidden");
    $("#policy-editor-view").classList.add("hidden");
    try { policiesData = await apiFetch("/tablet/policies"); } catch {}
    renderPoliciesList();
  }

  function renderPoliciesList() {
    const grid = $("#policies-grid");
    const pols = policiesData.policies || [];
    $("#policies-empty").classList.toggle("hidden", pols.length > 0);
    if (!pols.length) { grid.innerHTML = ""; return; }

    grid.innerHTML = pols.map((p) => {
      const secs = p.managed_sections || [];
      const isFull = secs.length === ALL_SECTIONS.length;
      const assigned = policiesData.assignments?.[p.id] || [];
      const secPills = isFull
        ? `<span class="mdm-pill ok">Full Blueprint</span>`
        : secs.length
          ? secs.map((s) => `<span class="mdm-pill accent">${escapeHtml(SECTION_LABELS[s] || s)}</span>`).join(" ")
          : `<span class="mdm-pill">No sections</span>`;
      return `
        <div class="mdm-card" style="display:flex;flex-direction:column;gap:10px;">
          <div class="mdm-card-head">
            <h3 style="margin:0;">${escapeHtml(p.name)}</h3>
            <span class="mdm-pill">${assigned.length} tablet${assigned.length === 1 ? "" : "s"}</span>
          </div>
          ${p.description ? `<p class="muted" style="margin:0;font-size:12px;">${escapeHtml(p.description)}</p>` : ""}
          <div class="mdm-btn-row">${secPills}</div>
          <div class="mdm-btn-row" style="margin-top:auto;padding-top:6px;">
            <button type="button" class="btn btn-secondary btn-sm" data-edit-pol="${escapeHtml(p.id)}">Edit Policy</button>
          </div>
        </div>`;
    }).join("");

    grid.querySelectorAll("[data-edit-pol]").forEach((b) => {
      b.addEventListener("click", () => openPolicyEditor(b.getAttribute("data-edit-pol")));
    });
  }

  function syncSectionCardUi(sec, enabled) {
    const body = document.querySelector(`[data-sec-body="${sec}"]`);
    const badge = document.querySelector(`[data-sec-badge="${sec}"]`);
    const chk = document.querySelector(`[data-sec-toggle="${sec}"]`);
    if (chk) chk.checked = enabled;
    body?.classList.toggle("hidden", !enabled);
    if (badge) {
      badge.textContent = enabled ? "Managed" : "Not managed";
      badge.classList.toggle("ok", enabled);
    }
  }

  function openPolicyEditor(policyId = null) {
    editingPolicyId = policyId;
    const pol = policyId ? (policiesData.policies || []).find((p) => p.id === policyId) : null;
    $("#policies-list-view").classList.add("hidden");
    $("#policy-editor-view").classList.remove("hidden");
    $("#policy-editor-heading").textContent = pol ? `Edit Policy: ${pol.name}` : "New Policy";
    $("#btn-pol-delete").classList.toggle("hidden", !pol);
    $("#pol-dirty-pill").classList.add("hidden");

    $("#pe-name").value = pol?.name || "";
    $("#pe-desc").value = pol?.description || "";

    const managed = new Set(pol?.managed_sections || []);
    ALL_SECTIONS.forEach((sec) => syncSectionCardUi(sec, managed.has(sec)));

    // Populate fields
    $("#pe-qmode").value = pol?.quiet_mode || "off";
    $("#pe-qsched").value = pol?.quiet_use_custom_hours ? "custom" : "global";
    $("#pe-qstart").value = String(pol?.quiet_start_hour ?? 23);
    $("#pe-qend").value = String(pol?.quiet_end_hour ?? 6);
    $("#pe-qbr").value = String(pol?.quiet_brightness ?? 15);
    $("#pe-dbr").value = String(pol?.day_brightness ?? 180);
    $("#pe-autobr").checked = Boolean(pol?.auto_brightness);

    $("#pe-motion-en").checked = Boolean(pol?.motion_wake_enabled);
    $("#pe-motion-sens").value = pol?.motion_sensitivity || "medium";
    $("#pe-motion-timeout").value = String(pol?.motion_timeout_seconds ?? 120);
    $("#pe-motion-quiet").checked = Boolean(pol?.motion_wake_in_quiet_hours);

    $("#pe-lock-task").checked = pol ? pol.lock_task_enabled !== false : true;
    $("#pe-dis-vol").checked = Boolean(pol?.disallow_volume_keys);
    $("#pe-dis-usb").checked = Boolean(pol?.disallow_usb_file_transfer);
    $("#pe-dis-reset").checked = Boolean(pol?.disallow_factory_reset);
    $("#pe-dis-media").checked = Boolean(pol?.disallow_mount_physical_media);
    $("#pe-orient").value = pol?.orientation_lock || "auto";
    $("#pe-pin").value = pol?.kiosk_pin || "0000";

    $("#pe-reboot-sched").value = pol?.reboot_schedule || "off";
    $("#pe-reboot-hour").value = String(pol?.reboot_hour ?? 4);
    $("#pe-reboot-day").value = String(pol?.reboot_weekday ?? 6);

    peSelectedApps = new Set(pol?.allowed_packages || []);
    peSelectedPages = new Set(pol?.page_ids || []);
    if ($("#pe-apps-search")) $("#pe-apps-search").value = "";
    if ($("#pe-pages-search")) $("#pe-pages-search").value = "";
    if ($("#pe-custom-pkg")) $("#pe-custom-pkg").value = "";
    renderPolicyAppsGrid();
    renderPolicyPagesGrid();
    renderHierarchicalSidebar();

    const assignedDevs = new Set(pol ? (policiesData.assignments?.[pol.id] || []) : []);
    $("#pe-devices-list").innerHTML = tabletDevices().map((d) => `
      <label class="mdm-chip-check">
        <input type="checkbox" data-pe-dev="${escapeHtml(d.id)}" ${assignedDevs.has(d.id) ? "checked" : ""}>
        <span>${escapeHtml(d.name)}</span>
      </label>`).join("") || `<span class="muted">No tablets enrolled yet.</span>`;
  }

  function renderPolicyAppsGrid() {
    const grid = $("#pe-apps-grid");
    if (!grid) return;
    const q = ($("#pe-apps-search")?.value || "").trim().toLowerCase();
    const byPkg = new Map();
    fleetApps.forEach((a) => byPkg.set(a.package, a));
    peSelectedApps.forEach((pkg) => {
      if (!byPkg.has(pkg)) byPkg.set(pkg, { package: pkg, label: pkg, icon_data_uri: "", device_ids: [] });
    });
    const list = Array.from(byPkg.values())
      .filter((a) => !q || a.label.toLowerCase().includes(q) || a.package.toLowerCase().includes(q))
      .sort((a, b) => a.label.localeCompare(b.label));

    if (!list.length) {
      grid.innerHTML = `<div class="muted" style="font-size:12px;grid-column:1/-1;">No apps discovered yet. Click <strong>Refresh Fleet Apps</strong> while a tablet is online, or add a package ID below.</div>`;
      return;
    }
    grid.innerHTML = list.map((a) => `
      <label class="mdm-chip-check" title="${escapeHtml(a.package)}">
        <input type="checkbox" data-pe-app="${escapeHtml(a.package)}" ${peSelectedApps.has(a.package) ? "checked" : ""}>
        ${a.icon_data_uri ? `<img src="${a.icon_data_uri}" alt="">` : ""}
        <span class="mdm-chip-text">${escapeHtml(a.label)}<span class="mdm-chip-sub">${escapeHtml(a.package)}</span></span>
      </label>`).join("");

    grid.querySelectorAll("[data-pe-app]").forEach((chk) => {
      chk.addEventListener("change", () => {
        const pkg = chk.getAttribute("data-pe-app");
        if (chk.checked) peSelectedApps.add(pkg);
        else peSelectedApps.delete(pkg);
        $("#pol-dirty-pill").classList.remove("hidden");
      });
    });
  }

  function renderPolicyPagesGrid() {
    const grid = $("#pe-pages-list");
    if (!grid) return;
    const q = ($("#pe-pages-search")?.value || "").trim().toLowerCase();
    const pages = (pagesOverview.pages || []).filter((pg) => !q || pg.name.toLowerCase().includes(q));
    if (!pages.length) {
      grid.innerHTML = `<div class="muted" style="font-size:12px;grid-column:1/-1;">No matching Studio tablet pages.</div>`;
      return;
    }
    grid.innerHTML = pages.map((pg) => `
      <label class="mdm-chip-check">
        <input type="checkbox" data-pe-page="${escapeHtml(pg.id)}" ${peSelectedPages.has(pg.id) ? "checked" : ""}>
        <span class="mdm-chip-text">${escapeHtml(pg.name)}<span class="mdm-chip-sub">${pg.widget_count} widgets${pg.enabled ? "" : " · Disabled"}</span></span>
      </label>`).join("");

    grid.querySelectorAll("[data-pe-page]").forEach((chk) => {
      chk.addEventListener("change", () => {
        const pid = chk.getAttribute("data-pe-page");
        if (chk.checked) peSelectedPages.add(pid);
        else peSelectedPages.delete(pid);
        $("#pol-dirty-pill").classList.remove("hidden");
      });
    });
  }

  // ==================== PAGES ====================
  async function loadPagesView() {
    selectedPageId = null;
    document.title = "Pages · Clere MDM";
    $("#pages-overview-view").classList.remove("hidden");
    $("#page-detail-view").classList.add("hidden");
    try { pagesOverview = await apiFetch("/tablet/pages-overview"); } catch {}
    renderPagesOverview();
    renderHierarchicalSidebar();
  }

  function renderPagesOverview() {
    const pages = pagesOverview.pages || [];
    const tablets = pagesOverview.tablets || [];
    const policies = policiesData.policies || [];
    const tbody = $("#pages-overview-tbody");

    tbody.innerHTML = pages.length
      ? pages.map((pg) => {
          const assignedDevs = tablets.filter((t) => (t.effective_page_ids || []).includes(pg.id));
          const assignedPols = policies.filter((p) => (p.managed_sections || []).includes("pages") && (p.page_ids || []).includes(pg.id));
          const devSummary = assignedDevs.length
            ? (assignedDevs.length <= 3
                ? assignedDevs.map((t) => `<span class="mdm-pill">${escapeHtml(t.name)}</span>`).join(" ")
                : `<span class="mdm-pill">${assignedDevs.length} devices</span>`)
            : `<span class="muted">Default (all)</span>`;
          const polSummary = assignedPols.length
            ? assignedPols.map((p) => `<span class="mdm-pill accent">${escapeHtml(p.name)}</span>`).join(" ")
            : `<span class="muted">—</span>`;
          return `
            <tr>
              <th scope="row">
                <button type="button" class="mdm-link-btn" data-open-page="${escapeHtml(pg.id)}">${escapeHtml(pg.name)}</button>
                ${pg.enabled ? "" : `<span class="mdm-pill" style="margin-left:6px;">Disabled</span>`}
              </th>
              <td class="muted">${pg.widget_count}</td>
              <td>${devSummary}</td>
              <td>${polSummary}</td>
              <td><button type="button" class="btn btn-secondary btn-sm" data-open-page="${escapeHtml(pg.id)}">Assign</button></td>
            </tr>`;
        }).join("")
      : `<tr><td colspan="5" class="muted">No tablet pages found in Studio.</td></tr>`;

    tbody.querySelectorAll("[data-open-page]").forEach((b) => {
      b.addEventListener("click", () => openPageDetail(b.getAttribute("data-open-page")));
    });

    const pageById = new Map(pages.map((p) => [p.id, p]));
    $("#pages-effective-grid").innerHTML = tablets.map((t) => {
      const eff = t.effective_page_ids || [];
      const pills = eff.length
        ? eff.map((pid) => {
            const nm = pageById.get(pid)?.name || pid;
            const src = t.page_sources?.[pid];
            return `<span class="mdm-pill ${src && src !== "direct" ? "accent" : ""}">${escapeHtml(nm)}</span>`;
          }).join(" ")
        : `<span class="muted" style="font-size:12px;">All enabled Studio pages</span>`;
      return `
        <div class="mdm-card" style="display:flex;flex-direction:column;gap:8px;">
          <div class="mdm-card-head">
            <span class="mdm-inline"><span class="dev-dot ${t.reachable ? "online" : ""}"></span><strong>${escapeHtml(t.name)}</strong></span>
            <button type="button" class="btn btn-secondary btn-sm" data-reload-tab="${escapeHtml(t.id)}" ${t.reachable ? "" : "disabled"}>Reload</button>
          </div>
          <div class="mdm-btn-row">${pills}</div>
        </div>`;
    }).join("");

    $("#pages-effective-grid").querySelectorAll("[data-reload-tab]").forEach((b) => {
      b.addEventListener("click", async () => {
        const id = b.getAttribute("data-reload-tab");
        try {
          await apiFetch(`/tablet/${encodeURIComponent(id)}/action`, { method: "POST", body: JSON.stringify({ action: "browser.reload", params: {} }) });
          showToast("Tablet reloaded");
        } catch (err) { showToast(err.message); }
      });
    });
  }

  function openPageDetail(pageId) {
    selectedPageId = pageId;
    const pg = (pagesOverview.pages || []).find((p) => p.id === pageId);
    if (!pg) { loadPagesView(); return; }
    document.title = `${pg.name} · Pages · Clere MDM`;
    $("#pages-overview-view").classList.add("hidden");
    $("#page-detail-view").classList.remove("hidden");
    $("#page-detail-title").textContent = pg.name;
    $("#page-detail-meta").textContent = `${pg.widget_count} widgets · ${pg.enabled ? "Enabled" : "Disabled"}`;
    $("#pg-dirty-pill").classList.add("hidden");
    if ($("#pg-dev-search")) $("#pg-dev-search").value = "";
    if ($("#pg-pol-search")) $("#pg-pol-search").value = "";

    pgSelectedDevs = new Set(
      (pagesOverview.tablets || [])
        .filter((t) => (t.direct_page_ids || []).includes(pageId))
        .map((t) => t.id)
    );
    pgSelectedPols = new Set(
      (policiesData.policies || [])
        .filter((p) => (p.managed_sections || []).includes("pages") && (p.page_ids || []).includes(pageId))
        .map((p) => p.id)
    );
    renderPageDetailGrids();
    renderHierarchicalSidebar();
  }

  function renderPageDetailGrids() {
    const devGrid = $("#pg-devices-grid");
    const polGrid = $("#pg-policies-grid");
    const dq = ($("#pg-dev-search")?.value || "").trim().toLowerCase();
    const pq = ($("#pg-pol-search")?.value || "").trim().toLowerCase();

    const tablets = (pagesOverview.tablets || []).filter((t) => !dq || t.name.toLowerCase().includes(dq));
    devGrid.innerHTML = tablets.length
      ? tablets.map((t) => {
          const src = t.page_sources?.[selectedPageId];
          const viaPol = src && src !== "direct";
          return `
            <label class="mdm-chip-check">
              <input type="checkbox" data-pg-dev="${escapeHtml(t.id)}" ${pgSelectedDevs.has(t.id) ? "checked" : ""}>
              <span class="dev-dot ${t.reachable ? "online" : ""}" aria-hidden="true"></span>
              <span class="mdm-chip-text">${escapeHtml(t.name)}${viaPol ? `<span class="mdm-chip-sub">Via Policy: ${escapeHtml(src)}</span>` : ""}</span>
            </label>`;
        }).join("")
      : `<div class="muted" style="font-size:12px;grid-column:1/-1;">No matching tablets.</div>`;

    devGrid.querySelectorAll("[data-pg-dev]").forEach((chk) => {
      chk.addEventListener("change", () => {
        const id = chk.getAttribute("data-pg-dev");
        if (chk.checked) pgSelectedDevs.add(id);
        else pgSelectedDevs.delete(id);
        $("#pg-dirty-pill").classList.remove("hidden");
      });
    });

    const policies = (policiesData.policies || []).filter((p) => !pq || p.name.toLowerCase().includes(pq));
    polGrid.innerHTML = policies.length
      ? policies.map((p) => `
          <label class="mdm-chip-check">
            <input type="checkbox" data-pg-pol="${escapeHtml(p.id)}" ${pgSelectedPols.has(p.id) ? "checked" : ""}>
            <span class="mdm-chip-text">${escapeHtml(p.name)}<span class="mdm-chip-sub">${(policiesData.assignments?.[p.id] || []).length} assigned tablets</span></span>
          </label>`).join("")
      : `<div class="muted" style="font-size:12px;grid-column:1/-1;">No policies created yet.</div>`;

    polGrid.querySelectorAll("[data-pg-pol]").forEach((chk) => {
      chk.addEventListener("change", () => {
        const id = chk.getAttribute("data-pg-pol");
        if (chk.checked) pgSelectedPols.add(id);
        else pgSelectedPols.delete(id);
        $("#pg-dirty-pill").classList.remove("hidden");
      });
    });
  }

  // ==================== APPS ====================
  async function loadAppsView() {
    document.title = "Apps · Clere MDM";
    try { libraryData = await apiFetch("/tablet/library/apps"); } catch {}
    renderAppsView();
  }

  function renderAppsView() {
    const ck = libraryData.clere_kiosk || {};
    $("#apps-clere-meta").textContent = ck.available
      ? `Version ${ck.version_name} (code ${ck.version_code}) · ${(ck.size_bytes / (1024 * 1024)).toFixed(1)} MB · SHA-256 ${String(ck.apk_sha256 || "").slice(0, 12)}…`
      : "No clere-kiosk.apk available on server yet.";
    $("#btn-deploy-clere-kiosk").disabled = !ck.available;

    const apps = libraryData.apps || [];
    $("#apps-library-empty").classList.toggle("hidden", apps.length > 0);
    $("#apps-library-grid").innerHTML = apps.map((a) => `
      <div class="mdm-card" style="display:flex;flex-direction:column;gap:8px;">
        <div class="mdm-card-head">
          <h3 style="margin:0;">${escapeHtml(a.name)}</h3>
          ${a.version_name ? `<span class="mdm-pill">v${escapeHtml(a.version_name)}</span>` : ""}
        </div>
        <div class="muted" style="font-size:12px;">
          ${a.package_name ? `${escapeHtml(a.package_name)} · ` : ""}${(a.size_bytes / (1024 * 1024)).toFixed(1)} MB
        </div>
        ${a.notes ? `<p class="muted" style="margin:0;font-size:12px;">${escapeHtml(a.notes)}</p>` : ""}
        <div class="mdm-btn-row" style="margin-top:auto;padding-top:6px;">
          <button type="button" class="btn btn-primary btn-sm" data-deploy-app="${escapeHtml(a.id)}">Deploy…</button>
          <button type="button" class="btn btn-danger btn-sm" data-del-app="${escapeHtml(a.id)}">Delete</button>
        </div>
      </div>`).join("");

    $("#apps-library-grid").querySelectorAll("[data-deploy-app]").forEach((b) => {
      b.addEventListener("click", () => openDeployDialog(b.getAttribute("data-deploy-app")));
    });
    $("#apps-library-grid").querySelectorAll("[data-del-app]").forEach((b) => {
      b.addEventListener("click", async () => {
        const id = b.getAttribute("data-del-app");
        if (!window.confirm("Remove this APK from the library?")) return;
        try {
          await apiFetch(`/tablet/library/apps/${encodeURIComponent(id)}`, { method: "DELETE" });
          showToast("Removed from library");
          await refreshAll();
        } catch (err) { showToast(err.message); }
      });
    });
  }

  function openDeployDialog(appId) {
    deployTargetAppId = appId;
    const label = appId === "clere-kiosk" ? "Clere Kiosk OTA" : (libraryData.apps || []).find((a) => a.id === appId)?.name || appId;
    $("#mdm-deploy-title").textContent = `Deploy ${label}`;
    const tabs = tabletDevices();
    $("#mdm-deploy-devices").innerHTML = tabs.map((d) => {
      const st = statusMap.get(d.id) || {};
      const online = Boolean(st.reachable);
      return `
        <label class="mdm-eff-row" style="cursor:pointer;">
          <span class="mdm-inline">
            <input type="checkbox" data-deploy-dev="${escapeHtml(d.id)}" ${online ? "checked" : ""}>
            <span class="dev-dot ${online ? "online" : ""}"></span>
            <strong>${escapeHtml(d.name)}</strong>
          </span>
          <span class="muted" style="font-size:11.5px;">${online ? "Online" : "Offline"}</span>
        </label>`;
    }).join("");
    $("#mdm-deploy-dialog").showModal();
  }

  // ==================== REMOTE CONTROL MODAL ====================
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
    if (remoteWs) { try { remoteWs.close(1000, "Closed"); } catch {} remoteWs = null; }
    remoteFrames = 0; remoteLatencyMs = null; remoteBusy = false; remoteLive = false;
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
      remotePingTimer = setInterval(() => { if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "ping", ts: Date.now() })); }, 3000);
      remoteFpsTimer = setInterval(() => {
        const fps = remoteFrames; remoteFrames = 0;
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
            remoteLive = false; syncRemoteInputs();
            $("#mdm-remote-overlay-text").textContent = msg.error || "Stream failed";
            $("#mdm-remote-overlay").classList.remove("hidden");
            $("#mdm-remote-status").textContent = "Error";
          } else if (msg.type === "input_ok") {
            const r = msg.result || {};
            if (r.media_volume_pct != null) showToast(`Volume: ${r.media_volume_pct}%`);
            else if (msg.cmd === "browser.reload") showToast("Dashboard reloaded");
            else if (msg.cmd === "screen.on") showToast("Tablet woken");
            else if (msg.cmd === "screen.off") showToast("Tablet put to sleep");
            else if (msg.cmd === "input.key" && r.key) showToast(`Sent ${r.key}`);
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
          canvas.width = bmp.width; canvas.height = bmp.height;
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
    // Primary Left Rail & collapsible section chevrons
    document.querySelectorAll("[data-nav]").forEach((btn) => {
      btn.addEventListener("click", () => switchNav(btn.getAttribute("data-nav")));
    });
    document.querySelectorAll("[data-rail-toggle]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const grp = btn.getAttribute("data-rail-toggle");
        const children = document.getElementById(`rail-children-${grp}`);
        if (!children) return;
        const hidden = children.classList.toggle("hidden");
        btn.setAttribute("aria-expanded", String(!hidden));
      });
    });

    // Page Detail assignment form
    $("#btn-back-to-pages")?.addEventListener("click", () => loadPagesView());
    $("#pg-dev-search")?.addEventListener("input", () => renderPageDetailGrids());
    $("#pg-pol-search")?.addEventListener("input", () => renderPageDetailGrids());
    $("#page-assign-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!selectedPageId) return;
      try {
        await apiFetch(`/tablet/pages/${encodeURIComponent(selectedPageId)}/assign`, {
          method: "PUT",
          body: JSON.stringify({
            device_ids: Array.from(pgSelectedDevs),
            policy_ids: Array.from(pgSelectedPols),
            reload: true,
          }),
        });
        $("#pg-dirty-pill").classList.add("hidden");
        showToast("Page assignments saved & tablets reloaded");
        await refreshAll();
      } catch (err) {
        showToast(err.message);
      }
    });

    // Fleet bulk actions
    $("#btn-fleet-wake")?.addEventListener("click", () => runFleetBulkAction("screen.on"));
    $("#btn-fleet-sleep")?.addEventListener("click", () => runFleetBulkAction("screen.off"));
    $("#btn-fleet-reload")?.addEventListener("click", () => runFleetBulkAction("browser.reload"));
    $("#btn-fleet-ota")?.addEventListener("click", () => openDeployDialog("clere-kiosk"));
    $("#btn-fleet-refresh")?.addEventListener("click", () => refreshAll());
    $("#btn-back-to-devices")?.addEventListener("click", () => showFleetList());
    $("#btn-dev-goto-policies")?.addEventListener("click", () => switchNav("policies"));

    // Device detail tabs with roving tabindex + arrow keys
    const dTabs = Array.from(document.querySelectorAll("[data-dev-tab]"));
    function activateDevTab(btn, focus = false) {
      const target = btn.getAttribute("data-dev-tab");
      dTabs.forEach((b) => {
        const on = b === btn;
        b.classList.toggle("active", on);
        b.setAttribute("aria-selected", String(on));
        b.setAttribute("tabindex", on ? "0" : "-1");
      });
      document.querySelectorAll("[data-dev-pane]").forEach((p) => {
        p.classList.toggle("hidden", p.getAttribute("data-dev-pane") !== target);
      });
      if (focus) btn.focus();
    }
    dTabs.forEach((btn, idx) => {
      btn.addEventListener("click", () => activateDevTab(btn));
      btn.addEventListener("keydown", (ev) => {
        if (ev.key === "ArrowRight") { ev.preventDefault(); activateDevTab(dTabs[(idx + 1) % dTabs.length], true); }
        else if (ev.key === "ArrowLeft") { ev.preventDefault(); activateDevTab(dTabs[(idx - 1 + dTabs.length) % dTabs.length], true); }
        else if (ev.key === "Home") { ev.preventDefault(); activateDevTab(dTabs[0], true); }
        else if (ev.key === "End") { ev.preventDefault(); activateDevTab(dTabs[dTabs.length - 1], true); }
      });
    });

    // Device quick controls
    $("#btn-mdm-refresh")?.addEventListener("click", () => renderDeviceDetail());
    $("#btn-mdm-remote")?.addEventListener("click", () => openRemoteModal());
    $("#mdm-enabled")?.addEventListener("change", async (e) => {
      const dev = currentDevice();
      if (!dev) return;
      dev.android_kiosk.enabled = e.target.checked;
      try {
        config = await apiFetch("/config", { method: "PUT", body: JSON.stringify(config) });
        showToast(e.target.checked ? "MDM enabled" : "MDM disabled");
      } catch (err) { showToast(err.message); }
    });
    $("#mdm-br-slider")?.addEventListener("input", (e) => {
      const v = Number(e.target.value || 0);
      $("#mdm-br-val").textContent = `${Math.round((v / 255) * 100)}% (${v}/255)`;
    });
    $("#btn-mdm-set-br")?.addEventListener("click", () => runDeviceAction("display.brightness", { value: Number($("#mdm-br-slider").value || 180) }));
    $("#mdm-auto-br")?.addEventListener("change", (e) => runDeviceAction("display.auto_brightness", { enabled: e.target.checked }));
    $("#mdm-vol-slider")?.addEventListener("input", (e) => { $("#mdm-vol-val").textContent = `${Number(e.target.value || 0)}%`; });
    $("#btn-mdm-set-vol")?.addEventListener("click", () => runDeviceAction("audio.volume", { percent: Number($("#mdm-vol-slider").value || 50) }));
    $("#mdm-mute")?.addEventListener("change", (e) => runDeviceAction("audio.mute", { muted: e.target.checked }));
    document.querySelectorAll("[data-media-act]").forEach((b) => b.addEventListener("click", () => runDeviceAction("media.control", { action: b.getAttribute("data-media-act") })));
    document.querySelectorAll("[data-mdm-act]").forEach((b) => b.addEventListener("click", () => runDeviceAction(b.getAttribute("data-mdm-act"), {})));
    $("#btn-mdm-shot")?.addEventListener("click", () => {
      const dev = currentDevice(); if (!dev) return;
      $("#mdm-shot-wrap").classList.remove("hidden");
      $("#mdm-shot-img").src = `${APP_BASE}/api/tablet/${encodeURIComponent(dev.id)}/screenshot?t=${Date.now()}`;
    });
    $("#btn-mdm-wipe")?.addEventListener("click", async () => {
      const dev = currentDevice(); if (!dev) return;
      const typed = window.prompt(`EMERGENCY FACTORY WIPE\n\nType WIPE to permanently erase "${dev.name}":`);
      if (typed?.trim() === "WIPE") await runDeviceAction("system.wipe", { confirm: "WIPE" });
    });

    // Provisioning QR
    async function loadProv(tab = "pair") {
      const dev = currentDevice(); if (!dev) return;
      const qs = new URLSearchParams({ server_url: APP_BASE, wifi_ssid: ($("#mdm-zt-ssid")?.value || "").trim(), wifi_password: $("#mdm-zt-pass")?.value || "" });
      const data = await apiFetch(`/tablet/${encodeURIComponent(dev.id)}/provisioning?${qs.toString()}`);
      $("#mdm-pair-svg").innerHTML = data.pairing.qr_svg;
      $("#mdm-zt-svg").innerHTML = data.zero_touch.qr_svg;
      $("#mdm-zt-note").textContent = data.zero_touch.ready ? "Ready for factory-reset Zero-Touch scan." : "Build or upload clere-kiosk.apk first.";
      if (data.adb_device_owner_cmd) $("#mdm-adb-do").textContent = data.adb_device_owner_cmd;
      $("#mdm-qr-panel").classList.remove("hidden");
      $("#mdm-qr-zt-card").classList.toggle("hidden", tab !== "zt");
      $("#mdm-qr-pair-card").classList.toggle("hidden", tab === "zt");
    }
    $("#btn-mdm-gen-qr")?.addEventListener("click", async () => {
      const p = $("#mdm-qr-panel");
      if (!p.classList.contains("hidden")) { p.classList.add("hidden"); $("#btn-mdm-gen-qr").textContent = "Show Pairing QR"; return; }
      try { await loadProv("pair"); $("#btn-mdm-gen-qr").textContent = "Hide Pairing QR"; } catch (e) { showToast(e.message); }
    });
    $("#btn-mdm-qr-pair")?.addEventListener("click", () => { $("#mdm-qr-pair-card").classList.remove("hidden"); $("#mdm-qr-zt-card").classList.add("hidden"); });
    $("#btn-mdm-qr-zt")?.addEventListener("click", () => { $("#mdm-qr-zt-card").classList.remove("hidden"); $("#mdm-qr-pair-card").classList.add("hidden"); });
    $("#btn-mdm-zt-regen")?.addEventListener("click", () => loadProv("zt").then(() => showToast("Zero-Touch QR updated")).catch((e) => showToast(e.message)));
    $("#btn-mdm-rotate-tok")?.addEventListener("click", async () => {
      const dev = currentDevice(); if (!dev) return;
      try { await apiFetch(`/tablet/${encodeURIComponent(dev.id)}/rotate-token`, { method: "POST" }); await loadProv("pair"); showToast("Token rotated"); } catch (e) { showToast(e.message); }
    });

    // Diagnostics & Logs
    $("#btn-mdm-load-logs")?.addEventListener("click", async () => {
      const dev = currentDevice(); if (!dev) return;
      $("#mdm-logs-pre").textContent = "Fetching logs…";
      try {
        const res = await apiFetch(`/tablet/${encodeURIComponent(dev.id)}/logs?lines=200`);
        $("#mdm-logs-pre").textContent = (res.lines || []).join("\n") || "(No log lines returned)";
      } catch (e) { $("#mdm-logs-pre").textContent = `Failed to load logs: ${e.message}`; }
    });
    $("#btn-mdm-copy-logs")?.addEventListener("click", async () => { try { await navigator.clipboard.writeText($("#mdm-logs-pre").textContent || ""); showToast("Logs copied"); } catch {} });
    $("#btn-mdm-clear-logs")?.addEventListener("click", () => { $("#mdm-logs-pre").textContent = ""; });

    // Policies editor
    $("#btn-new-policy")?.addEventListener("click", () => openPolicyEditor(null));
    $("#btn-back-to-policies")?.addEventListener("click", () => loadPoliciesView());
    $("#btn-pol-cancel")?.addEventListener("click", () => loadPoliciesView());
    $("#pe-apps-search")?.addEventListener("input", () => renderPolicyAppsGrid());
    $("#pe-pages-search")?.addEventListener("input", () => renderPolicyPagesGrid());
    $("#btn-pe-refresh-apps")?.addEventListener("click", async () => {
      const btn = $("#btn-pe-refresh-apps");
      btn.disabled = true;
      try {
        const res = await apiFetch("/tablet/fleet/apps?refresh=true");
        fleetApps = res.apps || [];
        renderPolicyAppsGrid();
        showToast(`Discovered ${fleetApps.length} fleet apps`);
      } catch (err) {
        showToast(err.message);
      } finally {
        btn.disabled = false;
      }
    });
    $("#btn-pe-add-pkg")?.addEventListener("click", () => {
      const inp = $("#pe-custom-pkg");
      const pkg = (inp?.value || "").trim();
      if (!pkg) return;
      peSelectedApps.add(pkg);
      inp.value = "";
      renderPolicyAppsGrid();
      $("#pol-dirty-pill").classList.remove("hidden");
    });
    $("#btn-pol-full-blueprint")?.addEventListener("click", () => {
      ALL_SECTIONS.forEach((sec) => syncSectionCardUi(sec, true));
      $("#pol-dirty-pill").classList.remove("hidden");
    });
    document.querySelectorAll("[data-sec-toggle]").forEach((chk) => {
      chk.addEventListener("change", () => {
        syncSectionCardUi(chk.getAttribute("data-sec-toggle"), chk.checked);
        $("#pol-dirty-pill").classList.remove("hidden");
      });
    });
    $("#policy-editor-form")?.addEventListener("input", () => $("#pol-dirty-pill").classList.remove("hidden"));
    $("#policy-editor-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const managed_sections = ALL_SECTIONS.filter((s) => document.querySelector(`[data-sec-toggle="${s}"]`)?.checked);
      const payload = {
        id: editingPolicyId || ($("#pe-name").value || "policy").toLowerCase().replace(/[^a-z0-9]+/g, "-"),
        name: $("#pe-name").value.trim(),
        description: $("#pe-desc").value.trim(),
        managed_sections,
        quiet_mode: $("#pe-qmode").value,
        quiet_use_custom_hours: $("#pe-qsched").value === "custom",
        quiet_start_hour: Number($("#pe-qstart").value || 23),
        quiet_end_hour: Number($("#pe-qend").value || 6),
        quiet_brightness: Number($("#pe-qbr").value || 15),
        day_brightness: Number($("#pe-dbr").value || 180),
        auto_brightness: $("#pe-autobr").checked,
        motion_wake_enabled: $("#pe-motion-en").checked,
        motion_sensitivity: $("#pe-motion-sens").value,
        motion_timeout_seconds: Number($("#pe-motion-timeout").value || 120),
        motion_wake_in_quiet_hours: $("#pe-motion-quiet").checked,
        kiosk_pin: $("#pe-pin").value.trim() || "0000",
        lock_task_enabled: $("#pe-lock-task").checked,
        disallow_volume_keys: $("#pe-dis-vol").checked,
        disallow_usb_file_transfer: $("#pe-dis-usb").checked,
        disallow_factory_reset: $("#pe-dis-reset").checked,
        disallow_mount_physical_media: $("#pe-dis-media").checked,
        orientation_lock: $("#pe-orient").value,
        reboot_schedule: $("#pe-reboot-sched").value,
        reboot_hour: Number($("#pe-reboot-hour").value || 4),
        reboot_weekday: Number($("#pe-reboot-day").value || 6),
        allowed_packages: Array.from(peSelectedApps),
        page_ids: Array.from(peSelectedPages),
      };
      const assignedIds = Array.from(document.querySelectorAll("[data-pe-dev]:checked")).map((c) => c.getAttribute("data-pe-dev"));
      try {
        let savedId = editingPolicyId;
        if (editingPolicyId) {
          await apiFetch(`/tablet/policies/${encodeURIComponent(editingPolicyId)}`, { method: "PUT", body: JSON.stringify(payload) });
        } else {
          const res = await apiFetch("/tablet/policies", { method: "POST", body: JSON.stringify(payload) });
          savedId = res.policy.id;
        }
        await apiFetch(`/tablet/policies/${encodeURIComponent(savedId)}/assign`, { method: "POST", body: JSON.stringify({ device_ids: assignedIds }) });
        showToast("Policy saved & synced to tablets");
        await refreshAll();
        loadPoliciesView();
      } catch (err) {
        showToast(err.message);
      }
    });
    $("#btn-pol-delete")?.addEventListener("click", async () => {
      if (!editingPolicyId || !window.confirm("Delete this policy and unassign it from all tablets?")) return;
      try {
        await apiFetch(`/tablet/policies/${encodeURIComponent(editingPolicyId)}`, { method: "DELETE" });
        showToast("Policy deleted");
        await refreshAll();
        loadPoliciesView();
      } catch (err) { showToast(err.message); }
    });

    // Apps & Library
    $("#btn-deploy-clere-kiosk")?.addEventListener("click", () => openDeployDialog("clere-kiosk"));
    $("#apps-clere-apk-file")?.addEventListener("change", (e) => {
      const f = e.target.files?.[0];
      $("#apps-clere-apk-name").textContent = f ? f.name : "Upload a newly built clere-kiosk.apk";
      $("#btn-upload-clere-apk").disabled = !f;
    });
    $("#btn-upload-clere-apk")?.addEventListener("click", async () => {
      const f = $("#apps-clere-apk-file")?.files?.[0]; if (!f) return;
      const fd = new FormData(); fd.append("file", f);
      try { await apiFetch("/tablet/apk", { method: "POST", body: fd }); showToast("Server Clere Kiosk APK updated"); await refreshAll(); } catch (e) { showToast(e.message); }
    });
    $("#btn-add-lib-app")?.addEventListener("click", () => { $("#mdm-add-app-form").reset(); $("#mdm-add-app-dialog").showModal(); });
    $("#btn-add-app-close")?.addEventListener("click", () => $("#mdm-add-app-dialog").close());
    $("#btn-add-app-cancel")?.addEventListener("click", () => $("#mdm-add-app-dialog").close());
    $("#mdm-add-app-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const f = $("#lib-app-file")?.files?.[0]; if (!f) return;
      const fd = new FormData();
      fd.append("file", f);
      fd.append("name", $("#lib-app-name").value.trim());
      fd.append("package_name", $("#lib-app-pkg").value.trim());
      fd.append("version_name", $("#lib-app-ver").value.trim());
      fd.append("notes", $("#lib-app-notes").value.trim());
      $("#btn-add-app-submit").disabled = true;
      try {
        await apiFetch("/tablet/library/apps", { method: "POST", body: fd });
        $("#mdm-add-app-dialog").close();
        showToast("APK added to library");
        await refreshAll();
      } catch (err) {
        showToast(err.message);
      } finally {
        $("#btn-add-app-submit").disabled = false;
      }
    });

    $("#btn-deploy-close")?.addEventListener("click", () => $("#mdm-deploy-dialog").close());
    $("#btn-deploy-cancel")?.addEventListener("click", () => $("#mdm-deploy-dialog").close());
    $("#mdm-deploy-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!deployTargetAppId) return;
      const ids = Array.from(document.querySelectorAll("[data-deploy-dev]:checked")).map((c) => c.getAttribute("data-deploy-dev"));
      if (!ids.length) { showToast("Select at least one tablet"); return; }
      $("#btn-deploy-confirm").disabled = true;
      try {
        const res = await apiFetch(`/tablet/library/apps/${encodeURIComponent(deployTargetAppId)}/deploy`, {
          method: "POST",
          body: JSON.stringify({ device_ids: ids }),
        });
        const vals = Object.values(res.results || {});
        const ok = vals.filter((v) => v.ok).length;
        $("#mdm-deploy-dialog").close();
        showToast(`Deploy started on ${ok}/${vals.length} tablets`);
      } catch (err) {
        showToast(err.message);
      } finally {
        $("#btn-deploy-confirm").disabled = false;
      }
    });

    // Copy ADB buttons & Enroll dialog
    document.querySelectorAll("[data-copy-id]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const txt = document.getElementById(btn.getAttribute("data-copy-id"))?.textContent?.trim() || "";
        if (txt) try { await navigator.clipboard.writeText(txt); showToast("Command copied"); } catch {}
      });
    });
    $("#btn-mdm-enroll")?.addEventListener("click", async () => {
      $("#mdm-enroll-dialog").showModal();
      $("#mdm-enroll-meta").textContent = "Generating enrollment QR…";
      $("#mdm-enroll-svg").innerHTML = "";
      try {
        const data = await apiFetch(`/tablet/enrollment-qr?server_url=${encodeURIComponent(APP_BASE)}`, { method: "POST" });
        $("#mdm-enroll-svg").innerHTML = data.qr_svg;
        $("#mdm-enroll-meta").textContent = `Valid for ${Math.round((data.expires_in_seconds || 900) / 60)} minutes · scan with Clere Kiosk.`;
      } catch (err) { $("#mdm-enroll-meta").textContent = err.message; }
    });
    $("#btn-mdm-enroll-close")?.addEventListener("click", () => $("#mdm-enroll-dialog").close());
    $("#btn-mdm-enroll-done")?.addEventListener("click", () => { $("#mdm-enroll-dialog").close(); refreshAll(); });

    // Remote Control modal interactions
    const remoteDlg = $("#mdm-remote-dialog");
    remoteDlg?.addEventListener("close", () => { closeRemote(); remoteDlg.returnValue = ""; });
    $("#btn-mdm-remote-close")?.addEventListener("click", () => remoteDlg.close());
    $("#btn-mdm-remote-setup")?.addEventListener("click", () => {
      const hidden = $("#mdm-remote-setup-box").classList.toggle("hidden");
      $("#btn-mdm-remote-setup").setAttribute("aria-expanded", String(!hidden));
    });
    $("#mdm-remote-mode")?.addEventListener("change", (e) => {
      if (remoteWs?.readyState === WebSocket.OPEN) remoteWs.send(JSON.stringify({ type: "stream_mode", mode: e.target.value }));
    });
    remoteDlg?.querySelectorAll("[data-remote-key]").forEach((b) => b.addEventListener("click", () => {
      if (remoteWs?.readyState === WebSocket.OPEN) remoteWs.send(JSON.stringify({ type: "key", key: b.getAttribute("data-remote-key") }));
    }));
    remoteDlg?.querySelectorAll("[data-remote-action]").forEach((b) => b.addEventListener("click", () => {
      if (remoteWs?.readyState === WebSocket.OPEN) remoteWs.send(JSON.stringify({ type: "action", action: b.getAttribute("data-remote-action") }));
    }));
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
        if (clip) { remoteWs.send(JSON.stringify({ type: "text", text: clip })); showToast("Clipboard pasted to tablet"); }
      } catch { showToast("Clipboard permission denied by browser"); }
    });
    document.addEventListener("keydown", (ev) => {
      if (!remoteDlg?.open || !remoteLive || !remoteA11y || remoteWs?.readyState !== WebSocket.OPEN) return;
      const tag = (document.activeElement?.tagName || "").toUpperCase();
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
      if (ev.key === "Escape" || ev.metaKey || ev.ctrlKey || ev.altKey) return;
      if (ev.key === "Enter") { ev.preventDefault(); remoteWs.send(JSON.stringify({ type: "key", key: "enter" })); }
      else if (ev.key === "Backspace") { ev.preventDefault(); remoteWs.send(JSON.stringify({ type: "key", key: "backspace" })); }
      else if (ev.key === "Tab") { ev.preventDefault(); remoteWs.send(JSON.stringify({ type: "key", key: "tab" })); }
      else if (ev.key.length === 1) { ev.preventDefault(); remoteWs.send(JSON.stringify({ type: "text", text: ev.key })); }
    });
    const canvas = $("#mdm-remote-canvas");
    const ripple = $("#mdm-remote-ripple");
    let dragStart = null;
    const showRipple = (cx, cy) => {
      const sr = $("#mdm-remote-stage").getBoundingClientRect();
      ripple.style.left = `${cx - sr.left}px`; ripple.style.top = `${cy - sr.top}px`;
      ripple.classList.remove("hidden"); setTimeout(() => ripple.classList.add("hidden"), 220);
    };
    const norm = (ev) => {
      const r = canvas.getBoundingClientRect();
      return { x: Math.max(0, Math.min(1, (ev.clientX - r.left) / Math.max(1, r.width))), y: Math.max(0, Math.min(1, (ev.clientY - r.top) / Math.max(1, r.height))) };
    };
    canvas?.addEventListener("pointerdown", (ev) => {
      if (document.activeElement && document.activeElement !== document.body) try { document.activeElement.blur(); } catch {}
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
      if (dist < 12) remoteWs.send(JSON.stringify({ type: "tap", x_norm: end.x, y_norm: end.y }));
      else remoteWs.send(JSON.stringify({ type: "swipe", x1: dragStart.x, y1: dragStart.y, x2: end.x, y2: end.y, duration_ms: Math.max(80, Math.min(1200, Date.now() - dragStart.t)) }));
      dragStart = null;
    });
    canvas?.addEventListener("pointercancel", () => { dragStart = null; });
  }

  wireUi();
  refreshAll().then(() => {
    if (selectedDeviceId && currentDevice()) showDeviceDetail(selectedDeviceId);
    else showFleetList();
  });
})();
