(() => {
  const $ = (sel) => document.querySelector(sel);
  const APP_BASE = (() => {
    if (window.ClereShell?.rootBase) return window.ClereShell.rootBase;
    try {
      const u = new URL(document.baseURI || window.location.href);
      return (u.origin + u.pathname).replace(/\/(?:devices|mdm)\/?$/, "").replace(/\/+$/, "");
    } catch {
      return "";
    }
  })();
  let mdmActive = false;
  let mdmWired = false;
  const BOLT_SVG = `<svg class="ico ico-bolt" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><polygon points="13 2 3 14 12 14 11 22 21 10 12 10 13 2"/></svg>`;

  const SECTION_LABELS = {
    location: "Location & Timezone",
    quiet_hours: "Schedule & Quiet Hours",
    tablet_display: "Display & Layout",
    motion_wake: "Motion Wake",
    guardrails: "Guardrails & PIN",
    scheduled_reboot: "Scheduled Reboot",
    allowed_apps: "Allowed Apps",
    eink_display: "E-Ink Display",
    eink_power: "Power & Standby",
    eink_touch: "Touch & Hot-Corners",
    pages: "Pages",
  };
  const ALL_SECTIONS = Object.keys(SECTION_LABELS);

  const TARGET_SECTIONS = {
    all: ["location", "quiet_hours"],
    tablet: ["quiet_hours", "tablet_display", "motion_wake", "guardrails", "scheduled_reboot", "allowed_apps", "pages"],
    eink: ["quiet_hours", "eink_display", "eink_power", "eink_touch", "pages"],
  };
  const TARGET_LABELS = { all: "Global", tablet: "Tablet", eink: "E-Ink" };
  const DEFAULTS_ICON_SVG = `<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/></svg>`;
  let policyDefaultsMode = false;
  const TARGET_ICONS = {
    all: `<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><line x1="2" y1="12" x2="22" y2="12"/><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/></svg>`,
    tablet: `<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="2" y="4" width="20" height="16" rx="2"/><line x1="18" y1="12" x2="18.01" y2="12"/></svg>`,
    eink: `<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5" y="2" width="14" height="20" rx="2"/><line x1="9" y1="7" x2="15" y2="7"/><line x1="9" y1="11" x2="15" y2="11"/><line x1="9" y1="15" x2="13" y2="15"/></svg>`,
  };
  function sectionsForTarget(target) { return TARGET_SECTIONS[target] || TARGET_SECTIONS.tablet; }

  const HELP_SVG = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>`;

  function initHelpTooltips() {
    const pop = $("#mdm-help-pop");
    if (!pop) return;
    let activeBtn = null;
    const hide = () => {
      activeBtn = null;
      if (typeof pop.hidePopover === "function") {
        try { pop.hidePopover(); } catch {}
      }
    };
    const show = (btn) => {
      const txt = btn.getAttribute("data-help") || "";
      if (!txt) return;
      activeBtn = btn;
      pop.textContent = txt;
      if (typeof pop.showPopover === "function") {
        try { pop.hidePopover(); } catch {}
        try { pop.showPopover(); } catch {}
      }
      const r = btn.getBoundingClientRect();
      const pr = pop.getBoundingClientRect();
      const margin = 8;
      let left = r.left + r.width / 2 - pr.width / 2;
      left = Math.max(margin, Math.min(window.innerWidth - pr.width - margin, left));
      let top = r.top - pr.height - 8;
      if (top < margin) top = r.bottom + 8;
      pop.style.left = `${Math.round(left)}px`;
      pop.style.top = `${Math.round(top)}px`;
    };
    document.querySelectorAll(".mdm-help-slot[data-help]").forEach((slot) => {
      if (slot.querySelector(".mdm-help-btn")) return;
      const helpText = slot.getAttribute("data-help") || "";
      const helpLabel = slot.getAttribute("data-help-label") || "Help";
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "mdm-help-btn";
      btn.setAttribute("aria-label", `Help: ${helpLabel}`);
      btn.setAttribute("data-help", helpText);
      btn.innerHTML = HELP_SVG;
      btn.addEventListener("mouseenter", () => show(btn));
      btn.addEventListener("mouseleave", () => { if (activeBtn === btn) hide(); });
      btn.addEventListener("focus", () => show(btn));
      btn.addEventListener("blur", () => { if (activeBtn === btn) hide(); });
      btn.addEventListener("click", (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        if (activeBtn === btn) hide();
        else show(btn);
      });
      slot.appendChild(btn);
    });
    window.addEventListener("scroll", hide, true);
    document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") hide(); });
  }

  const GESTURE_ACTIONS = [
    ["open_settings", "Open Kindle Quick Settings"],
    ["open_page_chooser", "Open Page Chooser"],
    ["next_page", "Next Page"],
    ["prev_page", "Previous Page"],
    ["refresh", "Refresh (Clean Flash)"],
    ["cycle_frontlight", "Cycle Frontlight (0%→100%)"],
    ["toggle_theme", "Toggle E-Ink Theme (Light/Dark/Auto)"],
    ["cycle_orientation", "Cycle Orientation (Portrait/Landscape)"],
    ["jump_watchface", "Jump to Page"],
    ["exit_dashboard", "Exit to Normal Kindle UI"],
    ["disabled", "Disabled"],
  ];

  let config = null;
  let hardwareCatalog = [];
  let kindleStatus = null;
  let activeNav = "devices";
  let selectedDeviceId = new URLSearchParams(window.location.search).get("device") || "";
  let editingPolicyId = null;
  let selectedPageId = null;
  let deployTargetAppId = null;

  const statusMap = new Map();
  let policiesData = { policies: [], assignments: {} };
  let pagesOverview = { pages: [], eink_pages: [], tablets: [], eink_devices: [], page_policies: [] };
  let libraryData = { clere_kiosk: {}, apps: [] };
  let fleetApps = [];
  let peSelectedApps = new Set();
  let peSelectedPages = new Set();
  let pgSelectedDevs = new Set();
  let pgSelectedPols = new Set();
  let fleetSelectedIds = new Set();
  let pgTabSelectedIds = new Set();
  let pgEinkSelectedIds = new Set();
  let bulkPagesCtx = null;
  let pgPreviewDims = { vw: 2000, vh: 1200 };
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

  function allDevices() {
    return config?.devices || [];
  }

  function tabletDevices() {
    return allDevices().filter((d) => d.kind === "tablet");
  }

  function einkDevices() {
    return allDevices().filter((d) => d.kind !== "tablet");
  }

  function currentAnyDevice() {
    return allDevices().find((d) => d.id === selectedDeviceId) || null;
  }

  function currentDevice() {
    return tabletDevices().find((d) => d.id === selectedDeviceId) || null;
  }

  function allOverviewPages() {
    return [...(pagesOverview.pages || []), ...(pagesOverview.eink_pages || [])];
  }

  function renderHierarchicalSidebar() {
    // 1. Indented Devices (Tablets + E-Ink)
    const devWrap = $("#rail-children-devices");
    if (devWrap) {
      devWrap.innerHTML = allDevices().map((d) => {
        const isTab = d.kind === "tablet";
        const online = isTab ? Boolean(statusMap.get(d.id)?.reachable) : Boolean(kindleStatus?.reachable);
        const active = activeNav === "devices" && selectedDeviceId === d.id;
        return `
          <button type="button" class="mdm-rail-child ${active ? "active" : ""}" ${active ? 'aria-current="page"' : ""} data-rail-dev="${escapeHtml(d.id)}">
            <span class="dev-dot ${online ? "online" : ""}" aria-hidden="true"></span>
            <span class="mdm-rail-child-label">${escapeHtml(d.name)}</span>
            ${isTab ? "" : `<span class="mdm-kind-tag">E-Ink</span>`}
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

    // 2. Indented Policies (Pinned Defaults + Divider + Global / Tablet / E-Ink Policies)
    const polWrap = $("#rail-children-policies");
    if (polWrap) {
      const defActive = activeNav === "policies" && policyDefaultsMode;
      const defBtnHtml = `
        <button type="button" class="mdm-rail-child ${defActive ? "active" : ""}" ${defActive ? 'aria-current="page"' : ""} data-rail-defaults="1" title="Fleet Policy Defaults">
          <span class="mdm-inline" style="color:var(--muted);flex-shrink:0;">${DEFAULTS_ICON_SVG}</span>
          <span class="mdm-rail-child-label">Defaults</span>
        </button>
        <div class="mdm-rail-divider" aria-hidden="true"></div>`;
      const polItemsHtml = (policiesData.policies || []).map((p) => {
        const active = activeNav === "policies" && !policyDefaultsMode && editingPolicyId === p.id;
        const tgt = p.target || "tablet";
        const tgtLabel = TARGET_LABELS[tgt] || "Tablet";
        const icon = TARGET_ICONS[tgt] || TARGET_ICONS.tablet;
        return `
          <button type="button" class="mdm-rail-child ${active ? "active" : ""}" ${active ? 'aria-current="page"' : ""} data-rail-pol="${escapeHtml(p.id)}" title="${escapeHtml(tgtLabel)} Policy">
            <span class="mdm-inline" style="color:var(--muted);flex-shrink:0;">${icon}</span>
            <span class="mdm-rail-child-label">${escapeHtml(p.name)}</span>
          </button>`;
      }).join("");
      polWrap.innerHTML = defBtnHtml + polItemsHtml;
      polWrap.querySelector("[data-rail-defaults]")?.addEventListener("click", () => {
        activeNav = "policies";
        showSectionShell("policies");
        openPolicyDefaultsView();
      });
      polWrap.querySelectorAll("[data-rail-pol]").forEach((b) => {
        b.addEventListener("click", () => {
          activeNav = "policies";
          showSectionShell("policies");
          openPolicyEditor(b.getAttribute("data-rail-pol"));
        });
      });
    }

    // 3. Indented Pages (Tablet + E-Ink, with matching SVG icons)
    const pgWrap = $("#rail-children-pages");
    if (pgWrap) {
      pgWrap.innerHTML = allOverviewPages().map((pg) => {
        const active = activeNav === "pages" && selectedPageId === pg.id;
        const isEink = pg.kind === "eink";
        const icon = isEink ? TARGET_ICONS.eink : TARGET_ICONS.tablet;
        const label = isEink ? "E-Ink Page" : "Tablet Page";
        return `
          <button type="button" class="mdm-rail-child ${active ? "active" : ""}" ${active ? 'aria-current="page"' : ""} data-rail-page="${escapeHtml(pg.id)}" title="${escapeHtml(label)}">
            <span class="mdm-inline" style="color:var(--muted);flex-shrink:0;">${icon}</span>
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
    const devs = allDevices();
    await Promise.all([
      ...tabs.map(async (d) => {
        try {
          statusMap.set(d.id, await apiFetch(`/tablet/${encodeURIComponent(d.id)}/status`));
        } catch {
          statusMap.set(d.id, { reachable: false });
        }
      }),
      einkDevices().length
        ? apiFetch("/device/status").then((r) => { kindleStatus = r; }).catch(() => { kindleStatus = { reachable: false }; })
        : Promise.resolve(),
      hardwareCatalog.length
        ? Promise.resolve()
        : apiFetch("/devices/catalog").then((r) => { hardwareCatalog = Array.isArray(r) ? r : (r.catalog || []); populateHardwareCatalogSelect(); }).catch(() => {}),
      apiFetch("/tablet/policies").then((r) => { policiesData = r; }).catch(() => {}),
      apiFetch("/tablet/pages-overview").then((r) => { pagesOverview = r; }).catch(() => {}),
      apiFetch("/tablet/library/apps").then((r) => { libraryData = r; }).catch(() => {}),
      apiFetch("/tablet/fleet/apps").then((r) => { fleetApps = r.apps || []; }).catch(() => {}),
    ]);

    const onlineTabs = tabs.filter((d) => statusMap.get(d.id)?.reachable).length;
    const onlineEink = einkDevices().length && kindleStatus?.reachable ? 1 : 0;
    $("#mdm-fleet-summary").textContent = `${onlineTabs + onlineEink}/${devs.length} devices online`;
    $("#nav-count-devices").textContent = String(devs.length);
    $("#nav-count-policies").textContent = String((policiesData.policies || []).length);
    $("#nav-count-pages").textContent = String(allOverviewPages().length);
    $("#nav-count-apps").textContent = String(1 + (libraryData.apps || []).length);

    const sampleSt = tabs.length ? (statusMap.get(tabs[0].id) || {}) : {};
    const authOn = Boolean(sampleSt.studio_auth_enabled);
    $("#mdm-auth-badge").textContent = authOn ? "Studio Auth: Protected" : "Studio Auth: LAN Open";
    $("#mdm-auth-badge").classList.toggle("ok", authOn);
    const apk = libraryData.clere_kiosk || sampleSt.apk || {};
    $("#mdm-apk-badge").textContent = apk.available ? `APK v${apk.version_name}` : "APK: Not built";

    renderHierarchicalSidebar();

    if (activeNav === "devices") {
      const sel = currentAnyDevice();
      if (selectedDeviceId && sel) {
        if (sel.kind === "tablet") renderDeviceDetail();
        else renderEinkDetail();
      } else {
        renderFleetTable();
      }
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
    if (mdmActive) {
      const u = new URL(window.location.href);
      u.searchParams.delete("device");
      history.replaceState(null, "", u.toString());
      document.title = "Devices · Clere — Device Management";
    }
    $("#devices-fleet-view").classList.remove("hidden");
    $("#device-detail-view").classList.add("hidden");
    $("#eink-detail-view").classList.add("hidden");
    renderFleetTable();
    renderHierarchicalSidebar();
  }

  function showDeviceDetail(devId) {
    selectedDeviceId = devId;
    const dev = currentAnyDevice();
    if (!dev) { showFleetList(); return; }
    if (mdmActive) {
      const u = new URL(window.location.href);
      u.searchParams.set("device", devId);
      history.replaceState(null, "", u.toString());
    }
    $("#devices-fleet-view").classList.add("hidden");
    if (dev.kind === "tablet") {
      $("#eink-detail-view").classList.add("hidden");
      $("#device-detail-view").classList.remove("hidden");
      renderDeviceDetail();
    } else {
      $("#device-detail-view").classList.add("hidden");
      $("#eink-detail-view").classList.remove("hidden");
      renderEinkDetail();
    }
    renderHierarchicalSidebar();
  }

  function syncFleetSelectionUi() {
    const tabs = tabletDevices();
    const validIds = new Set(tabs.map((d) => d.id));
    for (const id of Array.from(fleetSelectedIds)) {
      if (!validIds.has(id)) fleetSelectedIds.delete(id);
    }
    const selCount = fleetSelectedIds.size;
    const allChk = $("#fleet-select-all");
    if (allChk) {
      allChk.disabled = tabs.length === 0;
      allChk.checked = tabs.length > 0 && selCount === tabs.length;
      allChk.indeterminate = selCount > 0 && selCount < tabs.length;
    }
    const suffix = selCount > 0 ? ` (${selCount})` : "";
    const btns = [
      ["#btn-fleet-wake", `Wake${suffix}`],
      ["#btn-fleet-sleep", `Sleep${suffix}`],
      ["#btn-fleet-reload", `Reload${suffix}`],
      ["#btn-fleet-ota", `Push OTA${suffix}`],
    ];
    for (const [sel, label] of btns) {
      const b = $(sel);
      if (b) {
        b.textContent = label;
        b.disabled = selCount === 0;
      }
    }
  }

  function renderFleetTable() {
    const tabTbody = $("#fleet-devices-tbody");
    const einkTbody = $("#fleet-eink-tbody");
    const tabs = tabletDevices();
    const einks = einkDevices();
    if ($("#fleet-tablet-count")) $("#fleet-tablet-count").textContent = String(tabs.length);
    if ($("#fleet-eink-count")) $("#fleet-eink-count").textContent = String(einks.length);
    $("#fleet-empty-state")?.classList.toggle("hidden", tabs.length > 0);
    $("#fleet-eink-empty")?.classList.toggle("hidden", einks.length > 0);

    const polById = new Map((policiesData.policies || []).map((p) => [p.id, p]));

    if (tabTbody) {
      tabTbody.innerHTML = tabs.map((d) => {
        const st = statusMap.get(d.id) || {};
        const online = Boolean(st.reachable);
        const batt = st.battery_percent != null ? `${st.battery_percent}%${st.charging ? ` ${BOLT_SVG}` : ""}` : "—";
        const ver = st.app_version ? `v${st.app_version}` : "—";
        const mode = !online ? "Offline" : st.is_device_owner ? "Device Owner" : "Standard";
        const pols = (d.android_kiosk?.policy_ids || []).map((pid) => polById.get(pid)?.name).filter(Boolean);
        const polHtml = pols.length
          ? pols.map((n) => `<span class="mdm-pill accent">${escapeHtml(n)}</span>`).join(" ")
          : `<span class="muted">Direct settings</span>`;
        const liveUrl = d.url_slug ? `${APP_BASE}/${encodeURIComponent(d.url_slug)}/` : `${APP_BASE}/kiosk/?device=${encodeURIComponent(d.id)}`;
        return `
          <tr>
            <td class="mdm-col-check">
              <input type="checkbox" data-fleet-sel="${escapeHtml(d.id)}" aria-label="Select ${escapeHtml(d.name)}" ${fleetSelectedIds.has(d.id) ? "checked" : ""}>
            </td>
            <th scope="row">
              <button type="button" class="mdm-link-btn" data-open-dev="${escapeHtml(d.id)}">${escapeHtml(d.name)}</button>
              <div class="muted" style="font-size:11.5px;font-weight:400;">${escapeHtml(st.device_model || `${d.width}×${d.height}`)}</div>
            </th>
            <td><span class="mdm-inline"><span class="dev-dot ${online ? "online" : ""}"></span>${online ? "Online" : "Offline"}</span></td>
            <td><span class="mdm-inline">${batt}</span></td>
            <td><span class="mdm-pill ${online && st.is_device_owner ? "ok" : ""}">${escapeHtml(ver)} · ${escapeHtml(mode)}</span></td>
            <td>${polHtml}</td>
            <td>
              <div class="mdm-btn-row">
                <button type="button" class="btn btn-primary btn-sm" data-fleet-remote="${escapeHtml(d.id)}" ${online ? "" : "disabled"}>Remote</button>
                <a class="btn btn-secondary btn-sm" href="${liveUrl}" target="_blank" rel="noopener">Live</a>
                <button type="button" class="btn btn-secondary btn-sm" data-open-dev="${escapeHtml(d.id)}">Manage</button>
              </div>
            </td>
          </tr>`;
      }).join("");
    }

    if (einkTbody) {
      einkTbody.innerHTML = einks.map((d) => {
        const ks = kindleStatus || {};
        const online = Boolean(ks.reachable);
        const batt = ks.battery_percent != null ? `${ks.battery_percent}%${ks.charging ? ` ${BOLT_SVG}` : ""}` : "—";
        const liveUrl = d.url_slug ? `${APP_BASE}/${encodeURIComponent(d.url_slug)}/` : `${APP_BASE}/eink/`;
        const pols = (d.android_kiosk?.policy_ids || []).map((pid) => polById.get(pid)?.name).filter(Boolean);
        const ipTxt = d.ip || config?.display?.kindle_ip || "Pull client";
        const polHtml = pols.length
          ? `${pols.map((n) => `<span class="mdm-pill accent">${escapeHtml(n)}</span>`).join(" ")} <span class="muted" style="font-size:11.5px;">· ${escapeHtml(ipTxt)}</span>`
          : `<span class="muted" style="font-size:12px;">${escapeHtml(ipTxt)}</span>`;
        return `
          <tr>
            <th scope="row">
              <button type="button" class="mdm-link-btn" data-open-dev="${escapeHtml(d.id)}">${escapeHtml(d.name)}</button>
              <div class="muted" style="font-size:11.5px;font-weight:400;">${escapeHtml(d.hardware_id || "e-ink")} · ${d.width}×${d.height}</div>
            </th>
            <td><span class="mdm-inline"><span class="dev-dot ${online ? "online" : ""}"></span>${online ? (ks.standby ? "Standby" : "Online") : "Offline"}</span></td>
            <td><span class="mdm-inline">${batt}</span></td>
            <td><span class="mdm-pill">${escapeHtml(d.orientation || config?.display?.orientation || "portrait")}</span></td>
            <td>${polHtml}</td>
            <td>
              <div class="mdm-btn-row">
                <a class="btn btn-secondary btn-sm" href="${liveUrl}" target="_blank" rel="noopener">Live</a>
                <button type="button" class="btn btn-secondary btn-sm" data-open-dev="${escapeHtml(d.id)}">Manage</button>
              </div>
            </td>
          </tr>`;
      }).join("");
    }

    document.querySelectorAll("[data-fleet-sel]").forEach((chk) => {
      chk.addEventListener("change", () => {
        const id = chk.getAttribute("data-fleet-sel");
        if (chk.checked) fleetSelectedIds.add(id);
        else fleetSelectedIds.delete(id);
        syncFleetSelectionUi();
      });
    });
    document.querySelectorAll("#devices-fleet-view [data-open-dev]").forEach((b) => {
      b.addEventListener("click", () => showDeviceDetail(b.getAttribute("data-open-dev")));
    });
    document.querySelectorAll("[data-fleet-remote]").forEach((b) => {
      b.addEventListener("click", () => {
        selectedDeviceId = b.getAttribute("data-fleet-remote");
        openRemoteModal();
      });
    });
    syncFleetSelectionUi();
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
    if (mdmActive) document.title = `${dev.name} · Clere — Device Management`;
    $("#mdm-dev-name").textContent = dev.name;
    $("#mdm-dev-dot").classList.toggle("online", online);
    $("#mdm-dev-status-text").textContent = !dev.android_kiosk?.enabled
      ? "MDM agent disabled"
      : online ? "Connected via WebSocket" : "Offline · waiting for tablet connection…";
    $("#mdm-mode-badge").textContent = !online ? "Offline" : st.is_device_owner ? "Device Owner MDM" : "Standard Mode";
    $("#mdm-mode-badge").classList.toggle("ok", online && st.is_device_owner);
    $("#mdm-enabled").checked = Boolean(dev.android_kiosk?.enabled);
    $("#btn-mdm-remote").disabled = !online;

    const liveUrl = dev.url_slug ? `${APP_BASE}/${encodeURIComponent(dev.url_slug)}/` : `${APP_BASE}/kiosk/?device=${encodeURIComponent(dev.id)}`;
    if ($("#btn-mdm-open-kiosk")) $("#btn-mdm-open-kiosk").href = liveUrl;
    if ($("#tab-kiosk-url")) $("#tab-kiosk-url").textContent = liveUrl;
    if ($("#tab-dev-name")) $("#tab-dev-name").value = dev.name || "";
    if ($("#tab-dev-slug")) $("#tab-dev-slug").value = dev.url_slug || "";
    const td = config?.tablet_display || {};
    if ($("#set-tab-scale")) $("#set-tab-scale").value = String(dev.scale_factor ?? 1.0);
    if ($("#set-tab-width")) $("#set-tab-width").value = String(dev.width || td.width || 2000);
    if ($("#set-tab-height")) $("#set-tab-height").value = String(dev.height || td.height || 1200);
    if ($("#btn-tab-delete-dev")) $("#btn-tab-delete-dev").disabled = allDevices().length <= 1;

    const vpBanner = $("#tab-detected-vp");
    if (vpBanner) {
      if (st.viewport_w && st.viewport_h && (st.viewport_w !== dev.width || st.viewport_h !== dev.height)) {
        vpBanner.classList.remove("hidden");
        vpBanner.innerHTML = `
          <span>Detected live viewport: <strong>${st.viewport_w} × ${st.viewport_h}</strong> (currently configured as ${dev.width} × ${dev.height}).</span>
          <button type="button" class="btn btn-secondary btn-sm" id="btn-apply-vp">Match Detected Size</button>`;
        $("#btn-apply-vp")?.addEventListener("click", () => {
          $("#set-tab-width").value = String(st.viewport_w);
          $("#set-tab-height").value = String(st.viewport_h);
          $("#set-tab-orient").value = st.viewport_h > st.viewport_w ? "portrait" : "landscape_cw";
          showToast("Dimensions updated — click Save Display Settings to apply");
        });
      } else {
        vpBanner.classList.add("hidden");
      }
    }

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
    syncDisplayAudioSliders(online);

    // Assigned policies checklist (Tablet & Shared policies only)
    const assignedSet = new Set(dev.android_kiosk?.policy_ids || []);
    const allPols = (policiesData.policies || []).filter((p) => (p.target || "tablet") !== "eink");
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

    // Direct & policy-inherited pages checklist for this tablet
    const tabPgGrid = $("#dev-assigned-pages-grid");
    if (tabPgGrid) {
      const ovTab = (pagesOverview.tablets || []).find((t) => t.id === dev.id);
      const directSet = new Set(dev.page_ids || []);
      const tabPages = pagesOverview.pages || [];
      tabPgGrid.innerHTML = tabPages.length
        ? tabPages.map((pg) => {
            const src = ovTab?.page_sources?.[pg.id];
            const viaPol = Boolean(src && src !== "direct");
            const checked = viaPol || directSet.has(pg.id);
            return `
              <label class="mdm-chip-check ${viaPol ? "is-locked" : ""}" ${viaPol ? `title="Assigned via policy (${escapeHtml(src)}) — edit the policy to change"` : ""}>
                <input type="checkbox" data-dev-pg="${escapeHtml(pg.id)}" ${checked ? "checked" : ""} ${viaPol ? "disabled" : ""}>
                <span class="mdm-chip-text">${escapeHtml(pg.name)}${viaPol ? `<span class="mdm-chip-sub">Via Policy: ${escapeHtml(src)}</span>` : ""}</span>
              </label>`;
          }).join("")
        : `<div class="muted" style="font-size:12px;grid-column:1/-1;">No tablet pages found in Studio.</div>`;
    }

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

  function syncDisplayAudioSliders(forceOnline = null) {
    const dev = currentDevice();
    const online = forceOnline !== null ? Boolean(forceOnline) : Boolean(dev && statusMap.get(dev.id)?.reachable);
    const autoBr = Boolean($("#mdm-auto-br")?.checked);
    const muted = Boolean($("#mdm-mute")?.checked);
    if ($("#mdm-br-slider")) $("#mdm-br-slider").disabled = !online || autoBr;
    if ($("#btn-mdm-set-br")) $("#btn-mdm-set-br").disabled = !online || autoBr;
    if ($("#mdm-vol-slider")) $("#mdm-vol-slider").disabled = !online || muted;
    if ($("#btn-mdm-set-vol")) $("#btn-mdm-set-vol").disabled = !online || muted;
  }

  async function runFleetBulkAction(action) {
    const ids = Array.from(fleetSelectedIds);
    if (!ids.length) { showToast("Select at least one tablet first"); return; }
    try {
      const res = await apiFetch("/tablet/fleet/action", {
        method: "POST",
        body: JSON.stringify({ action, device_ids: ids }),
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
    policyDefaultsMode = false;
    editingPolicyId = null;
    if (mdmActive) document.title = "Policies · Clere — Device Management";
    $("#policies-list-view").classList.remove("hidden");
    $("#policies-defaults-view")?.classList.add("hidden");
    $("#policy-editor-view").classList.add("hidden");
    try { policiesData = await apiFetch("/tablet/policies"); } catch {}
    renderPoliciesList();
    renderHierarchicalSidebar();
  }

  function initBiStateControls() {
    document.querySelectorAll(".mdm-tri[data-bi-id]").forEach((grp) => {
      if (grp.children.length > 0) return;
      const biId = grp.getAttribute("data-bi-id");
      grp.innerHTML = [
        ["off", "Off"],
        ["on", "On"],
      ].map(([val, label], i) => `
        <button type="button" class="mdm-tri-btn" role="radio" data-tri-val="${val}" aria-checked="${val === "off" ? "true" : "false"}" tabindex="${i === 0 ? "0" : "-1"}">${label}</button>
      `).join("");
      const btns = Array.from(grp.querySelectorAll(".mdm-tri-btn"));
      btns.forEach((btn, idx) => {
        btn.addEventListener("click", () => {
          setBi(biId, btn.getAttribute("data-tri-val") === "on");
          $("#def-dirty-pill")?.classList.remove("hidden");
        });
        btn.addEventListener("keydown", (ev) => {
          if (ev.key === "ArrowRight" || ev.key === "ArrowLeft") {
            ev.preventDefault();
            const next = (idx + 1) % btns.length;
            btns[next].click();
            btns[next].focus();
          }
        });
      });
    });
  }

  function setBi(biId, val) {
    const grp = document.querySelector(`.mdm-tri[data-bi-id="${biId}"]`);
    if (!grp) return;
    const state = val ? "on" : "off";
    grp.setAttribute("data-bi-state", state);
    grp.querySelectorAll(".mdm-tri-btn").forEach((b) => {
      const active = b.getAttribute("data-tri-val") === state;
      b.setAttribute("aria-checked", String(active));
      b.setAttribute("tabindex", active ? "0" : "-1");
    });
  }

  function getBi(biId) {
    const grp = document.querySelector(`.mdm-tri[data-bi-id="${biId}"]`);
    return grp?.getAttribute("data-bi-state") === "on";
  }

  function activateDefCat(catName, focus = false) {
    const visibleTabs = Array.from(document.querySelectorAll("#def-ws-nav [data-def-cat]")).filter((t) => !t.classList.contains("hidden"));
    const match = visibleTabs.find((t) => t.getAttribute("data-def-cat") === catName) || visibleTabs[0];
    if (!match) return;
    const chosen = match.getAttribute("data-def-cat");
    document.querySelectorAll("#def-ws-nav [data-def-cat]").forEach((b) => {
      const on = b.getAttribute("data-def-cat") === chosen;
      b.classList.toggle("active", on);
      b.setAttribute("aria-selected", String(on));
      b.setAttribute("tabindex", on ? "0" : "-1");
    });
    document.querySelectorAll("[data-def-panel]").forEach((p) => {
      p.classList.toggle("hidden", p.getAttribute("data-def-panel") !== chosen);
    });
    if (focus) { match.focus(); match.scrollIntoView({ block: "nearest", inline: "nearest" }); }
  }

  function selectDefPlatform(plat) {
    document.querySelectorAll("[data-def-platform]").forEach((b) => {
      const on = b.getAttribute("data-def-platform") === plat;
      b.classList.toggle("active", on);
      b.setAttribute("aria-selected", String(on));
    });
    document.querySelectorAll("#def-ws-nav [data-def-plat]").forEach((b) => {
      b.classList.toggle("hidden", b.getAttribute("data-def-plat") !== plat);
    });
    const firstTab = document.querySelector(`#def-ws-nav [data-def-plat="${plat}"]`);
    if (firstTab) activateDefCat(firstTab.getAttribute("data-def-cat"));
  }

  async function openPolicyDefaultsView() {
    initBiStateControls();
    policyDefaultsMode = true;
    editingPolicyId = null;
    if (mdmActive) document.title = "Policy Defaults · Clere — Device Management";
    $("#policies-list-view").classList.add("hidden");
    $("#policy-editor-view").classList.add("hidden");
    $("#policies-defaults-view")?.classList.remove("hidden");
    $("#def-dirty-pill")?.classList.add("hidden");
    renderHierarchicalSidebar();
    try {
      const data = await apiFetch("/tablet/policy-defaults");
      const g = data.global || {};
      const t = data.tablet || {};
      const e = data.eink || {};
      // Global
      $("#def-loc-name").value = g.location_name ?? "New York";
      $("#def-loc-units").value = g.units || "imperial";
      $("#def-loc-tz").value = g.timezone || "America/New_York";
      $("#def-loc-lat").value = String(g.latitude ?? 40.7128);
      $("#def-loc-lon").value = String(g.longitude ?? -74.006);
      $("#def-global-qstart").value = String(g.quiet_start_hour ?? 23);
      $("#def-global-qend").value = String(g.quiet_end_hour ?? 6);
      // Tablet
      $("#def-qmode").value = t.quiet_mode || "off";
      $("#def-qbr").value = String(t.quiet_brightness ?? 15);
      $("#def-dbr").value = String(t.day_brightness ?? 180);
      setBi("def-autobr", Boolean(t.auto_brightness));
      setBi("def-auto-screen-off", Boolean(t.auto_screen_off_enabled));
      $("#def-auto-screen-off-sec").value = String(t.auto_screen_off_seconds ?? 300);
      $("#def-tab-orient").value = t.tablet_orientation || "landscape_cw";
      $("#def-tab-theme").value = t.tablet_theme || "ambient_dark";
      $("#def-tab-idle").value = String(t.tablet_idle_return_seconds ?? 180);
      $("#def-tab-pad").value = String(t.tablet_padding_px ?? 28);
      $("#def-tab-gap").value = String(t.tablet_gap_px ?? 18);
      setBi("def-tab-eink-wv", Boolean(t.tablet_is_eink_webview));
      $("#def-motion-sens").value = t.motion_sensitivity || "medium";
      $("#def-motion-timeout").value = String(t.motion_timeout_seconds ?? 120);
      setBi("def-motion-en", Boolean(t.motion_wake_enabled));
      setBi("def-motion-quiet", Boolean(t.motion_wake_in_quiet_hours));
      $("#def-orient").value = t.orientation_lock || "auto";
      $("#def-pin").value = t.kiosk_pin || "0000";
      setBi("def-lock-task", t.lock_task_enabled !== false);
      setBi("def-dis-vol", Boolean(t.disallow_volume_keys));
      setBi("def-dis-usb", Boolean(t.disallow_usb_file_transfer));
      setBi("def-dis-reset", Boolean(t.disallow_factory_reset));
      setBi("def-dis-media", Boolean(t.disallow_mount_physical_media));
      $("#def-reboot-sched").value = t.reboot_schedule || "off";
      $("#def-reboot-hour").value = String(t.reboot_hour ?? 4);
      $("#def-reboot-day").value = String(t.reboot_weekday ?? 6);
      // E-Ink
      $("#def-sched-int").value = String(e.schedule_interval_minutes ?? 15);
      $("#def-sched-mode").value = e.schedule_mode || "schedule";
      $("#def-qh-int").value = String(e.quiet_interval_minutes ?? 60);
      $("#def-qh-fl").value = String(e.quiet_fl_intensity ?? 0);
      setBi("def-qh-en", e.quiet_hours_enabled !== false);
      setBi("def-qh-fl-ov", e.quiet_fl_override !== false);
      $("#def-eink-orient").value = e.eink_orientation || "portrait";
      $("#def-eink-fl").value = String(e.eink_frontlight ?? 0);
      $("#def-eink-theme").value = e.eink_theme || "auto";
      $("#def-eink-contrast").value = String(e.eink_contrast ?? 1.15);
      $("#def-eink-pad").value = String(e.eink_padding_px ?? 14);
      $("#def-eink-gap").value = String(e.eink_gap_px ?? 10);
      $("#def-eink-clean").value = String(e.eink_clean_every_n_flips ?? 6);
      $("#def-eink-trans").value = e.eink_page_transition || "sweep_lr";
      setBi("def-eink-dither", Boolean(e.eink_dither));
      setBi("def-eink-fast-flip", e.eink_fast_page_flip !== false);

      const einkPages = config?.pages || [];
      const defSb = $("#def-eink-sb-page");
      if (defSb) {
        defSb.innerHTML = [
          `<option value="">Keep Current Page (Freeze Screen)</option>`,
          `<option value="__frontlight_only__">Frontlight Off Only (Keep Running)</option>`,
          `<option value="__blank_white__">Blank White Screen</option>`,
          ...einkPages.map((p) => `<option value="${escapeHtml(p.id)}">Page: ${escapeHtml(p.name)}</option>`),
        ].join("");
        defSb.value = e.eink_standby_page_id ?? "";
      }
      document.querySelectorAll(".def-eink-gest-select").forEach((sel) => {
        if (!sel.options.length) {
          sel.innerHTML = GESTURE_ACTIONS.map(([v, l]) => `<option value="${v}">${escapeHtml(l)}</option>`).join("");
        }
      });
      $("#def-eink-pdbl").value = e.eink_power_double_press || "disabled";
      $("#def-eink-ptrp").value = e.eink_power_triple_press || "disabled";
      $("#def-eink-fl-to").value = String(e.eink_fl_timeout_seconds ?? 0);
      setBi("def-eink-sb-wake", e.eink_standby_wake_on_tap !== false);
      setBi("def-eink-fl-usb", e.eink_fl_always_on_usb !== false);
      setBi("def-eink-bs-en", e.eink_bs_enabled !== false);
      $("#def-eink-bs-low").value = String(e.eink_bs_low_pct ?? 20);
      $("#def-eink-bs-hyst").value = String(e.eink_bs_hyst_pct ?? 5);
      $("#def-eink-bs-int").value = String(e.eink_bs_interval_min ?? 60);
      $("#def-eink-bs-fl").value = String(e.eink_bs_low_fl ?? 4);
      $("#def-eink-bs-crit").value = String(e.eink_bs_crit_pct ?? 10);
      $("#def-eink-bs-wake").value = String(e.eink_bs_crit_wake_min ?? 60);
      setBi("def-eink-bs-pause", e.eink_bs_pause_live !== false);
      setBi("def-eink-bs-flov", Boolean(e.eink_bs_fl_override));
      setBi("def-eink-bs-crit-en", e.eink_bs_crit_enabled !== false);

      setBi("def-eink-gest-en", e.eink_gest_enabled !== false);
      $("#def-eink-tl").value = e.eink_hot_corner_tl || "disabled";
      $("#def-eink-tr").value = e.eink_hot_corner_tr || "open_settings";
      $("#def-eink-bl").value = e.eink_hot_corner_bl || "prev_page";
      $("#def-eink-br").value = e.eink_hot_corner_br || "next_page";
      $("#def-eink-long").value = e.eink_long_press || "exit_dashboard";
      $("#def-eink-hold").value = String(e.eink_manual_hold_minutes ?? 60);
      $("#def-eink-hc-sz").value = String(e.eink_hc_icon_size ?? 16);
      $("#def-eink-hc-in").value = String(e.eink_hc_inset ?? 22);
      setBi("def-eink-scroll", e.eink_widget_scroll !== false);
      setBi("def-eink-inter", e.eink_interactive_widgets !== false);
      setBi("def-eink-hc-ind", e.eink_show_hc_indicators !== false);
      setBi("def-eink-fb", e.eink_show_feedback !== false);
    } catch (err) {
      showToast(`Failed to load defaults: ${err.message}`);
    }
  }

  async function savePolicyDefaults() {
    const payload = {
      global: {
        location_name: $("#def-loc-name").value.trim() || "New York",
        units: $("#def-loc-units").value || "imperial",
        timezone: $("#def-loc-tz").value.trim() || "America/New_York",
        latitude: Number($("#def-loc-lat").value || 40.7128),
        longitude: Number($("#def-loc-lon").value || -74.006),
        quiet_start_hour: Number($("#def-global-qstart").value || 23),
        quiet_end_hour: Number($("#def-global-qend").value || 6),
      },
      tablet: {
        quiet_mode: $("#def-qmode").value || "off",
        quiet_use_custom_hours: false,
        quiet_brightness: Number($("#def-qbr").value || 15),
        day_brightness: Number($("#def-dbr").value || 180),
        auto_brightness: getBi("def-autobr"),
        auto_screen_off_enabled: getBi("def-auto-screen-off"),
        auto_screen_off_seconds: Math.max(15, Math.min(7200, Number($("#def-auto-screen-off-sec").value || 300))),
        tablet_orientation: $("#def-tab-orient").value || "landscape_cw",
        tablet_theme: $("#def-tab-theme").value || "ambient_dark",
        tablet_idle_return_seconds: Number($("#def-tab-idle").value || 0),
        tablet_padding_px: Number($("#def-tab-pad").value || 28),
        tablet_gap_px: Number($("#def-tab-gap").value || 18),
        tablet_is_eink_webview: getBi("def-tab-eink-wv"),
        motion_wake_enabled: getBi("def-motion-en"),
        motion_sensitivity: $("#def-motion-sens").value || "medium",
        motion_wake_in_quiet_hours: getBi("def-motion-quiet"),
        motion_timeout_seconds: Number($("#def-motion-timeout").value || 120),
        orientation_lock: $("#def-orient").value || "auto",
        kiosk_pin: $("#def-pin").value.trim() || "0000",
        lock_task_enabled: getBi("def-lock-task"),
        disallow_volume_keys: getBi("def-dis-vol"),
        disallow_usb_file_transfer: getBi("def-dis-usb"),
        disallow_factory_reset: getBi("def-dis-reset"),
        disallow_mount_physical_media: getBi("def-dis-media"),
        reboot_schedule: $("#def-reboot-sched").value || "off",
        reboot_hour: Number($("#def-reboot-hour").value || 4),
        reboot_weekday: Number($("#def-reboot-day").value || 6),
      },
      eink: {
        schedule_interval_minutes: Number($("#def-sched-int").value || 15),
        schedule_mode: $("#def-sched-mode").value || "schedule",
        quiet_interval_minutes: Number($("#def-qh-int").value || 60),
        quiet_fl_intensity: Number($("#def-qh-fl").value || 0),
        quiet_hours_enabled: getBi("def-qh-en"),
        quiet_fl_override: getBi("def-qh-fl-ov"),
        eink_orientation: $("#def-eink-orient").value || "portrait",
        eink_frontlight: Number($("#def-eink-fl").value || 0),
        eink_theme: $("#def-eink-theme").value || "auto",
        eink_contrast: Number($("#def-eink-contrast").value || 1.15),
        eink_padding_px: Number($("#def-eink-pad").value || 14),
        eink_gap_px: Number($("#def-eink-gap").value || 10),
        eink_clean_every_n_flips: Number($("#def-eink-clean").value || 6),
        eink_page_transition: $("#def-eink-trans").value || "sweep_lr",
        eink_dither: getBi("def-eink-dither"),
        eink_fast_page_flip: getBi("def-eink-fast-flip"),
        eink_standby_page_id: $("#def-eink-sb-page").value || "",
        eink_fl_timeout_seconds: Number($("#def-eink-fl-to").value || 0),
        eink_power_double_press: $("#def-eink-pdbl").value || "disabled",
        eink_power_triple_press: $("#def-eink-ptrp").value || "disabled",
        eink_standby_wake_on_tap: getBi("def-eink-sb-wake"),
        eink_fl_always_on_usb: getBi("def-eink-fl-usb"),
        eink_bs_enabled: getBi("def-eink-bs-en"),
        eink_bs_low_pct: Number($("#def-eink-bs-low").value || 20),
        eink_bs_hyst_pct: Number($("#def-eink-bs-hyst").value || 5),
        eink_bs_interval_min: Number($("#def-eink-bs-int").value || 60),
        eink_bs_low_fl: Number($("#def-eink-bs-fl").value || 4),
        eink_bs_crit_pct: Number($("#def-eink-bs-crit").value || 10),
        eink_bs_crit_wake_min: Number($("#def-eink-bs-wake").value || 60),
        eink_bs_pause_live: getBi("def-eink-bs-pause"),
        eink_bs_fl_override: getBi("def-eink-bs-flov"),
        eink_bs_crit_enabled: getBi("def-eink-bs-crit-en"),
        eink_gest_enabled: getBi("def-eink-gest-en"),
        eink_hot_corner_tl: $("#def-eink-tl").value || "disabled",
        eink_hot_corner_tr: $("#def-eink-tr").value || "open_settings",
        eink_hot_corner_bl: $("#def-eink-bl").value || "prev_page",
        eink_hot_corner_br: $("#def-eink-br").value || "next_page",
        eink_long_press: $("#def-eink-long").value || "exit_dashboard",
        eink_manual_hold_minutes: Number($("#def-eink-hold").value ?? 60),
        eink_hc_icon_size: Number($("#def-eink-hc-sz").value || 16),
        eink_hc_inset: Number($("#def-eink-hc-in").value || 22),
        eink_widget_scroll: getBi("def-eink-scroll"),
        eink_interactive_widgets: getBi("def-eink-inter"),
        eink_show_hc_indicators: getBi("def-eink-hc-ind"),
        eink_show_feedback: getBi("def-eink-fb"),
      },
    };
    const btn = $("#btn-def-save");
    if (btn) btn.disabled = true;
    try {
      const res = await apiFetch("/tablet/policy-defaults", { method: "PUT", body: JSON.stringify(payload) });
      $("#def-dirty-pill")?.classList.add("hidden");
      const syncedCnt = Object.values(res.synced || {}).filter(Boolean).length;
      showToast(syncedCnt ? `Policy defaults saved · synced ${syncedCnt} tablet${syncedCnt === 1 ? "" : "s"}` : "Policy defaults saved");
      await refreshAll();
    } catch (err) {
      showToast(err.message);
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  const GRIP_ICON_SVG = `<svg class="ico" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="9" cy="6" r="1.6"/><circle cx="15" cy="6" r="1.6"/><circle cx="9" cy="12" r="1.6"/><circle cx="15" cy="12" r="1.6"/><circle cx="9" cy="18" r="1.6"/><circle cx="15" cy="18" r="1.6"/></svg>`;

  const POLICY_CATEGORY_FIELDS = {
    location: ["location_name", "latitude", "longitude", "units", "timezone"],
    quiet_hours: ["schedule_interval_minutes", "schedule_mode", "quiet_hours_enabled", "quiet_interval_minutes", "quiet_fl_intensity", "quiet_fl_override", "quiet_mode", "quiet_use_custom_hours", "quiet_start_hour", "quiet_end_hour", "quiet_brightness", "day_brightness", "auto_brightness", "auto_screen_off_enabled", "auto_screen_off_seconds"],
    tablet_display: ["tablet_orientation", "tablet_theme", "tablet_idle_return_seconds", "tablet_padding_px", "tablet_gap_px", "tablet_is_eink_webview"],
    motion_wake: ["motion_wake_enabled", "motion_sensitivity", "motion_wake_in_quiet_hours", "motion_timeout_seconds"],
    guardrails: ["kiosk_pin", "lock_task_enabled", "disallow_volume_keys", "disallow_usb_file_transfer", "disallow_factory_reset", "disallow_mount_physical_media", "orientation_lock"],
    scheduled_reboot: ["reboot_schedule", "reboot_hour", "reboot_weekday"],
    allowed_apps: ["allowed_packages"],
    eink_display: ["eink_orientation", "eink_frontlight", "eink_theme", "eink_contrast", "eink_padding_px", "eink_gap_px", "eink_dither", "eink_fast_page_flip", "eink_clean_every_n_flips", "eink_page_transition"],
    eink_power: ["eink_standby_page_id", "eink_standby_wake_on_tap", "eink_fl_timeout_seconds", "eink_fl_always_on_usb", "eink_power_double_press", "eink_power_triple_press", "eink_bs_enabled", "eink_bs_low_pct", "eink_bs_hyst_pct", "eink_bs_interval_min", "eink_bs_pause_live", "eink_bs_fl_override", "eink_bs_low_fl", "eink_bs_crit_enabled", "eink_bs_crit_pct", "eink_bs_crit_wake_min"],
    eink_touch: ["eink_gest_enabled", "eink_hot_corner_tl", "eink_hot_corner_tr", "eink_hot_corner_bl", "eink_hot_corner_br", "eink_long_press", "eink_manual_hold_minutes", "eink_widget_scroll", "eink_interactive_widgets", "eink_show_hc_indicators", "eink_hc_icon_size", "eink_hc_inset", "eink_show_feedback"],
    pages: ["page_ids"],
  };

  function countPolicyConfiguredSettings(pol) {
    let total = 0;
    for (const [cat, fields] of Object.entries(POLICY_CATEGORY_FIELDS)) {
      for (const f of fields) {
        const v = pol?.[f];
        if (f === "allowed_packages" || f === "page_ids") {
          if (Array.isArray(v) && v.length > 0) total += v.length;
        } else if (v !== null && v !== undefined && v !== "") {
          total += 1;
        }
      }
    }
    return total;
  }

  function announcePolicyDnd(msg) {
    const live = $("#policies-dnd-live");
    if (!live) return;
    live.textContent = "";
    requestAnimationFrame(() => { live.textContent = msg; });
  }

  function moveNodeBefore(container, node, refNode) {
    if (typeof container.moveBefore === "function") {
      try { container.moveBefore(node, refNode); return; } catch {}
    }
    if (refNode) refNode.before(node);
    else container.appendChild(node);
  }

  function animateFlip(rows, beforeRects) {
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    rows.forEach((row) => {
      const prev = beforeRects.get(row);
      if (!prev) return;
      const next = row.getBoundingClientRect();
      const dy = prev.top - next.top;
      if (Math.abs(dy) < 1) return;
      row.animate(
        [{ transform: `translateY(${dy}px)` }, { transform: "translateY(0)" }],
        { duration: 160, easing: "cubic-bezier(0.2, 0.8, 0.2, 1)" }
      );
    });
  }

  function updatePriorityPillsInDom(listEl) {
    const rows = Array.from(listEl.querySelectorAll(".mdm-pol-row"));
    rows.forEach((row, idx) => {
      const num = idx + 1;
      const pill = row.querySelector(".mdm-prio-pill");
      if (pill) {
        pill.textContent = `#${num}`;
        pill.classList.toggle("top", num === 1);
      }
      const handle = row.querySelector(".mdm-drag-handle");
      if (handle) {
        const nm = row.getAttribute("data-pol-name") || "Policy";
        handle.setAttribute("aria-label", `Reorder ${nm}, priority ${num} of ${rows.length}`);
      }
    });
  }

  async function persistPolicyOrder(listEl, prevOrderIds) {
    const newIds = Array.from(listEl.querySelectorAll(".mdm-pol-row")).map((r) => r.getAttribute("data-pol-id"));
    if (JSON.stringify(newIds) === JSON.stringify(prevOrderIds)) return;
    updatePriorityPillsInDom(listEl);
    try {
      const res = await apiFetch("/tablet/policies/reorder", {
        method: "POST",
        body: JSON.stringify({ policy_ids: newIds }),
      });
      if (Array.isArray(res.policies)) {
        policiesData.policies = res.policies;
      }
      renderHierarchicalSidebar();
      const syncedCnt = Object.values(res.synced || {}).filter(Boolean).length;
      showToast(syncedCnt ? `Policy priority saved · synced ${syncedCnt} tablet${syncedCnt === 1 ? "" : "s"}` : "Policy priority saved");
    } catch (err) {
      showToast(`Reorder failed: ${err.message}`);
      renderPoliciesList();
    }
  }

  function renderPoliciesList() {
    const listEl = $("#policies-sortable-list");
    const banner = $("#policies-priority-banner");
    const pols = (policiesData.policies || []).slice().sort((a, b) => (a.priority || 100) - (b.priority || 100));
    $("#policies-empty").classList.toggle("hidden", pols.length > 0);
    if (banner) banner.classList.toggle("hidden", pols.length === 0);
    if (!pols.length) { if (listEl) listEl.innerHTML = ""; return; }

    listEl.innerHTML = pols.map((p, idx) => {
      const rank = idx + 1;
      const target = p.target || "tablet";
      const secs = p.managed_sections || [];
      const assigned = policiesData.assignments?.[p.id] || [];
      const cfgCount = countPolicyConfiguredSettings(p);
      const secPills = secs.length
        ? secs.map((s) => `<span class="mdm-pill accent">${escapeHtml(SECTION_LABELS[s] || s)}</span>`).join(" ")
        : `<span class="mdm-pill">Empty policy</span>`;
      return `
        <div class="mdm-pol-row" role="listitem" data-pol-id="${escapeHtml(p.id)}" data-pol-name="${escapeHtml(p.name)}">
          <button type="button" class="mdm-drag-handle" aria-pressed="false" aria-label="Reorder ${escapeHtml(p.name)}, priority ${rank} of ${pols.length}" title="Drag or press Space + Arrow keys to reorder">
            ${GRIP_ICON_SVG}
          </button>
          <span class="mdm-prio-pill ${rank === 1 ? "top" : ""}" title="Global priority rank (#1 wins conflicts)">#${rank}</span>
          <div class="mdm-pol-main">
            <div class="mdm-pol-title-row">
              <span class="mdm-inline" style="color:var(--muted);flex-shrink:0;">${TARGET_ICONS[target] || TARGET_ICONS.tablet}</span>
              <button type="button" class="mdm-link-btn" data-edit-pol="${escapeHtml(p.id)}" style="font-size:14px;">${escapeHtml(p.name)}</button>
              <span class="mdm-kind-tag">${escapeHtml(TARGET_LABELS[target] || "Tablet")}</span>
              <span class="mdm-pill">${cfgCount} setting${cfgCount === 1 ? "" : "s"}</span>
              <span class="mdm-pill">${assigned.length} device${assigned.length === 1 ? "" : "s"}</span>
            </div>
            ${p.description ? `<div class="mdm-pol-meta">${escapeHtml(p.description)}</div>` : ""}
            <div class="mdm-btn-row" style="margin-top:6px;">${secPills}</div>
          </div>
          <div class="mdm-pol-actions">
            <button type="button" class="btn btn-secondary btn-sm" data-edit-pol="${escapeHtml(p.id)}">Edit Policy</button>
          </div>
        </div>`;
    }).join("");

    listEl.querySelectorAll("[data-edit-pol]").forEach((b) => {
      b.addEventListener("click", () => openPolicyEditor(b.getAttribute("data-edit-pol")));
    });
    bindPolicyDragReorder(listEl);
  }

  function bindPolicyDragReorder(listEl) {
    let activeDrag = null;
    let kbGrab = null;

    const clearDropMarkers = () => {
      listEl.querySelectorAll(".mdm-pol-row[data-drop]").forEach((r) => r.removeAttribute("data-drop"));
    };

    listEl.querySelectorAll(".mdm-drag-handle").forEach((handle) => {
      const row = handle.closest(".mdm-pol-row");
      if (!row) return;

      // Pointer drag-and-drop (single-axis vertical)
      handle.addEventListener("pointerdown", (e) => {
        if (e.button !== 0 && e.pointerType === "mouse") return;
        if (kbGrab) return;
        e.preventDefault();
        handle.setPointerCapture(e.pointerId);
        const prevOrderIds = Array.from(listEl.querySelectorAll(".mdm-pol-row")).map((r) => r.getAttribute("data-pol-id"));
        activeDrag = { pointerId: e.pointerId, row, handle, prevOrderIds, dropTarget: null, dropPos: null };
        row.classList.add("is-dragging");
      });

      handle.addEventListener("pointermove", (e) => {
        if (!activeDrag || activeDrag.pointerId !== e.pointerId) return;
        const siblings = Array.from(listEl.querySelectorAll(".mdm-pol-row")).filter((r) => r !== activeDrag.row);
        clearDropMarkers();
        let target = null;
        let pos = null;
        for (const sib of siblings) {
          const rect = sib.getBoundingClientRect();
          const mid = rect.top + rect.height / 2;
          if (e.clientY < mid) {
            target = sib;
            pos = "before";
            break;
          }
          target = sib;
          pos = "after";
        }
        if (target && pos) {
          target.setAttribute("data-drop", pos);
          activeDrag.dropTarget = target;
          activeDrag.dropPos = pos;
        }
      });

      const finishPointerDrag = (cancel = false) => {
        if (!activeDrag) return;
        const { row: dragRow, prevOrderIds, dropTarget, dropPos } = activeDrag;
        activeDrag = null;
        dragRow.classList.remove("is-dragging");
        clearDropMarkers();
        if (cancel || !dropTarget || !dropPos) return;

        const rowsBefore = Array.from(listEl.querySelectorAll(".mdm-pol-row"));
        const beforeRects = new Map(rowsBefore.map((r) => [r, r.getBoundingClientRect()]));
        const refNode = dropPos === "before" ? dropTarget : dropTarget.nextElementSibling;
        if (refNode !== dragRow) {
          moveNodeBefore(listEl, dragRow, refNode);
          animateFlip(Array.from(listEl.querySelectorAll(".mdm-pol-row")), beforeRects);
          const newIdx = Array.from(listEl.querySelectorAll(".mdm-pol-row")).indexOf(dragRow) + 1;
          announcePolicyDnd(`Moved ${dragRow.getAttribute("data-pol-name")} to priority ${newIdx}`);
          persistPolicyOrder(listEl, prevOrderIds);
        }
      };

      handle.addEventListener("pointerup", (e) => {
        if (!activeDrag || activeDrag.pointerId !== e.pointerId) return;
        finishPointerDrag(false);
      });
      handle.addEventListener("pointercancel", () => finishPointerDrag(true));

      // Keyboard grab-move-drop mode (Space/Enter to grab/drop, ArrowUp/ArrowDown to move, Escape to cancel)
      handle.addEventListener("keydown", (e) => {
        if (e.key === " " || e.key === "Enter") {
          e.preventDefault();
          if (!kbGrab) {
            const prevOrderIds = Array.from(listEl.querySelectorAll(".mdm-pol-row")).map((r) => r.getAttribute("data-pol-id"));
            kbGrab = { row, handle, prevOrderIds };
            handle.setAttribute("aria-pressed", "true");
            row.classList.add("is-grabbed");
            const idx = Array.from(listEl.querySelectorAll(".mdm-pol-row")).indexOf(row) + 1;
            announcePolicyDnd(`Grabbed ${row.getAttribute("data-pol-name")} at priority ${idx}. Use Up and Down arrows to move, Space or Enter to drop, Escape to cancel.`);
          } else if (kbGrab.row === row) {
            const { prevOrderIds } = kbGrab;
            kbGrab = null;
            handle.setAttribute("aria-pressed", "false");
            row.classList.remove("is-grabbed");
            const idx = Array.from(listEl.querySelectorAll(".mdm-pol-row")).indexOf(row) + 1;
            announcePolicyDnd(`Dropped ${row.getAttribute("data-pol-name")} at priority ${idx}.`);
            persistPolicyOrder(listEl, prevOrderIds);
          }
          return;
        }
        if (!kbGrab || kbGrab.row !== row) return;
        if (e.key === "Escape") {
          e.preventDefault();
          const { prevOrderIds } = kbGrab;
          kbGrab = null;
          handle.setAttribute("aria-pressed", "false");
          row.classList.remove("is-grabbed");
          // Restore original DOM order
          const byId = new Map(Array.from(listEl.querySelectorAll(".mdm-pol-row")).map((r) => [r.getAttribute("data-pol-id"), r]));
          prevOrderIds.forEach((id) => { const r = byId.get(id); if (r) listEl.appendChild(r); });
          updatePriorityPillsInDom(listEl);
          handle.focus();
          announcePolicyDnd("Reorder cancelled.");
          return;
        }
        if (e.key === "ArrowUp" || e.key === "ArrowDown") {
          e.preventDefault();
          const rowsBefore = Array.from(listEl.querySelectorAll(".mdm-pol-row"));
          const beforeRects = new Map(rowsBefore.map((r) => [r, r.getBoundingClientRect()]));
          const idx = rowsBefore.indexOf(row);
          if (e.key === "ArrowUp" && idx > 0) {
            moveNodeBefore(listEl, row, rowsBefore[idx - 1]);
          } else if (e.key === "ArrowDown" && idx < rowsBefore.length - 1) {
            moveNodeBefore(listEl, row, rowsBefore[idx + 1].nextElementSibling);
          } else {
            return;
          }
          animateFlip(Array.from(listEl.querySelectorAll(".mdm-pol-row")), beforeRects);
          updatePriorityPillsInDom(listEl);
          handle.focus();
          const newIdx = Array.from(listEl.querySelectorAll(".mdm-pol-row")).indexOf(row) + 1;
          announcePolicyDnd(`Moved ${row.getAttribute("data-pol-name")} to priority ${newIdx} of ${rowsBefore.length}`);
        }
      });
    });

    // Global Escape cancels an active pointer drag
    const onKeyEsc = (e) => {
      if (e.key === "Escape" && activeDrag) {
        activeDrag.row.classList.remove("is-dragging");
        clearDropMarkers();
        activeDrag = null;
        announcePolicyDnd("Reorder cancelled.");
      }
    };
    if (listEl._escHandler) document.removeEventListener("keydown", listEl._escHandler);
    listEl._escHandler = onKeyEsc;
    document.addEventListener("keydown", onKeyEsc);
  }

  // --- Tri-State Segmented Controls (Not set / Off / On) ---
  function initTriStateControls() {
    document.querySelectorAll(".mdm-tri[data-tri-id]").forEach((grp) => {
      if (grp.children.length > 0) return;
      const triId = grp.getAttribute("data-tri-id");
      const opts = [
        ["unset", "Not set"],
        ["off", "Off"],
        ["on", "On"],
      ];
      grp.innerHTML = opts.map(([val, label], i) => `
        <button type="button" class="mdm-tri-btn" role="radio" data-tri-val="${val}" aria-checked="${val === "unset" ? "true" : "false"}" tabindex="${i === 0 ? "0" : "-1"}">${label}</button>
      `).join("");
      const btns = Array.from(grp.querySelectorAll(".mdm-tri-btn"));
      btns.forEach((btn, idx) => {
        btn.addEventListener("click", () => {
          const val = btn.getAttribute("data-tri-val");
          setTri(triId, val === "on" ? true : val === "off" ? false : null);
          $("#pol-dirty-pill")?.classList.remove("hidden");
          updatePolicyCategoryCounts();
        });
        btn.addEventListener("keydown", (ev) => {
          if (ev.key === "ArrowRight" || ev.key === "ArrowLeft") {
            ev.preventDefault();
            const next = ev.key === "ArrowRight" ? (idx + 1) % btns.length : (idx - 1 + btns.length) % btns.length;
            btns[next].click();
            btns[next].focus();
          }
        });
      });
    });
  }

  function setTri(triId, val) {
    const grp = document.querySelector(`.mdm-tri[data-tri-id="${triId}"]`);
    if (!grp) return;
    const state = val === true ? "on" : val === false ? "off" : "unset";
    grp.setAttribute("data-tri-state", state);
    grp.querySelectorAll(".mdm-tri-btn").forEach((b) => {
      const active = b.getAttribute("data-tri-val") === state;
      b.setAttribute("aria-checked", String(active));
      b.setAttribute("tabindex", active ? "0" : "-1");
    });
    const row = grp.closest(".mdm-tri-row");
    if (row) row.classList.toggle("is-configured", state !== "unset");
  }

  function getTri(triId) {
    const grp = document.querySelector(`.mdm-tri[data-tri-id="${triId}"]`);
    const st = grp?.getAttribute("data-tri-state") || "unset";
    if (st === "on") return true;
    if (st === "off") return false;
    return null;
  }

  function setInputOrBlank(id, val) {
    const el = $(`#${id}`);
    if (!el) return;
    el.value = (val === null || val === undefined) ? "" : String(val);
  }

  function readStrOrNull(id) {
    const v = ($(`#${id}`)?.value || "").trim();
    return v === "" ? null : v;
  }

  function readIntOrNull(id) {
    const v = ($(`#${id}`)?.value || "").trim();
    if (v === "") return null;
    const n = parseInt(v, 10);
    return Number.isNaN(n) ? null : n;
  }

  function readFloatOrNull(id) {
    const v = ($(`#${id}`)?.value || "").trim();
    if (v === "") return null;
    const n = parseFloat(v);
    return Number.isNaN(n) ? null : n;
  }

  function activatePolicyTab(tabName, focus = false) {
    const tabs = Array.from(document.querySelectorAll("#pe-ws-nav [data-pe-tab]")).filter((t) => !t.classList.contains("hidden"));
    const match = tabs.find((t) => t.getAttribute("data-pe-tab") === tabName) || tabs[0];
    if (!match) return;
    const chosen = match.getAttribute("data-pe-tab");
    document.querySelectorAll("#pe-ws-nav [data-pe-tab]").forEach((t) => {
      const on = t.getAttribute("data-pe-tab") === chosen;
      t.classList.toggle("active", on);
      t.setAttribute("aria-selected", String(on));
      t.setAttribute("tabindex", on ? "0" : "-1");
    });
    document.querySelectorAll("[data-pe-panel]").forEach((p) => {
      p.classList.toggle("hidden", p.getAttribute("data-pe-panel") !== chosen);
    });
    if (focus) {
      match.focus();
      match.scrollIntoView({ block: "nearest", inline: "nearest" });
    }
  }

  function updatePolicyCategoryCounts() {
    const target = $("#pe-target")?.value || "tablet";
    const allowedCats = new Set(["assignments", ...sectionsForTarget(target)]);
    let totalSettings = 0;

    // Highlight configured scalar inputs/selects
    document.querySelectorAll("#policy-editor-form .mdm-field").forEach((wrap) => {
      const ctrl = wrap.querySelector("input, select");
      const hasVal = ctrl ? String(ctrl.value || "").trim() !== "" : false;
      wrap.classList.toggle("is-configured", hasVal);
    });

    // Assigned devices count
    const devCount = document.querySelectorAll("[data-pe-dev]:checked").length;
    const devBadge = document.querySelector('[data-pe-count="assignments"]');
    if (devBadge) {
      devBadge.textContent = String(devCount);
      devBadge.classList.toggle("has-val", devCount > 0);
    }

    // Count configured fields inside each visible category panel
    document.querySelectorAll("[data-pe-panel]").forEach((panel) => {
      const cat = panel.getAttribute("data-pe-panel");
      if (!cat || cat === "assignments") return;
      let cnt = 0;
      if (cat === "allowed_apps") {
        cnt = peSelectedApps.size;
      } else if (cat === "pages") {
        cnt = peSelectedPages.size;
      } else {
        panel.querySelectorAll(".mdm-field").forEach((wrap) => {
          if (wrap.classList.contains("hidden")) return;
          const ctrl = wrap.querySelector("input:not(.eink-gest-target), select:not(.eink-gest-target)");
          if (ctrl && String(ctrl.value || "").trim() !== "") cnt += 1;
        });
        panel.querySelectorAll(".mdm-tri-row").forEach((row) => {
          if (row.closest(".hidden") && row.closest(".hidden") !== panel) return;
          const grp = row.querySelector(".mdm-tri");
          if (grp && grp.getAttribute("data-tri-state") && grp.getAttribute("data-tri-state") !== "unset") cnt += 1;
        });
      }
      const badge = document.querySelector(`[data-pe-count="${cat}"]`);
      if (badge) {
        badge.textContent = String(cnt);
        badge.classList.toggle("has-val", cnt > 0);
      }
      if (allowedCats.has(cat)) totalSettings += cnt;
    });

    const totPill = $("#pol-configured-total");
    if (totPill) totPill.textContent = `${totalSettings} configured`;
  }

  function syncPolicyTargetUi() {
    const target = $("#pe-target")?.value || "tablet";
    document.querySelectorAll("#pe-ws-nav [data-pe-targets]").forEach((tab) => {
      const allowed = (tab.getAttribute("data-pe-targets") || "").split(",");
      tab.classList.toggle("hidden", !allowed.includes(target));
    });
    document.querySelectorAll("[data-pe-only]").forEach((el) => {
      el.classList.toggle("hidden", el.getAttribute("data-pe-only") !== target);
    });
    const qTitle = $("#pe-quiet-title");
    const qTabLbl = $("#pe-quiet-tab-label");
    const qHelpBtn = $("#pe-quiet-help")?.querySelector(".mdm-help-btn");
    if (qTitle) qTitle.textContent = target === "eink" ? "Refresh Schedule & Quiet Hours" : target === "all" ? "Quiet Hours Window (All Devices)" : "Quiet Hours & Brightness";
    if (qTabLbl) qTabLbl.textContent = target === "eink" ? "Refresh & Quiet" : "Quiet Hours";
    if (qHelpBtn) {
      qHelpBtn.setAttribute(
        "data-help",
        target === "eink"
          ? "Controls E-Ink data refresh interval, multi-page rotation, overnight quiet window, and night frontlight dimming."
          : "Controls overnight dimming, blackout, or screen-off behavior and daytime brightness for assigned tablets."
      );
    }
    const devs = target === "all" ? allDevices() : target === "eink" ? einkDevices() : tabletDevices();
    const curChecked = new Set(Array.from(document.querySelectorAll("[data-pe-dev]:checked")).map((c) => c.getAttribute("data-pe-dev")));
    if (editingPolicyId && curChecked.size === 0) {
      (policiesData.assignments?.[editingPolicyId] || []).forEach((id) => curChecked.add(id));
    }
    $("#pe-devices-list").innerHTML = devs.map((d) => `
      <label class="mdm-chip-check">
        <input type="checkbox" data-pe-dev="${escapeHtml(d.id)}" ${curChecked.has(d.id) ? "checked" : ""}>
        <span>${escapeHtml(d.name)}</span>
        <span class="mdm-kind-tag">${d.kind === "tablet" ? "Tablet" : "E-Ink"}</span>
      </label>`).join("") || `<span class="muted">No matching devices configured yet.</span>`;
    $("#pe-devices-list").querySelectorAll("[data-pe-dev]").forEach((c) => {
      c.addEventListener("change", () => {
        $("#pol-dirty-pill")?.classList.remove("hidden");
        updatePolicyCategoryCounts();
      });
    });
    renderPolicyPagesGrid();

    // Ensure currently active tab is valid for this target
    const activeTab = document.querySelector('#pe-ws-nav [data-pe-tab][aria-selected="true"]');
    if (!activeTab || activeTab.classList.contains("hidden")) {
      activatePolicyTab("assignments");
    }
    updatePolicyCategoryCounts();
  }

  function openPolicyEditor(policyId = null, defaultTarget = "tablet") {
    initTriStateControls();
    policyDefaultsMode = false;
    editingPolicyId = policyId;
    const pols = (policiesData.policies || []).slice().sort((a, b) => (a.priority || 100) - (b.priority || 100));
    const pol = policyId ? pols.find((p) => p.id === policyId) : null;
    const rank = pol ? (pols.indexOf(pol) + 1) : (pols.length + 1);
    const target = pol?.target || defaultTarget || "tablet";

    $("#policies-list-view").classList.add("hidden");
    $("#policies-defaults-view")?.classList.add("hidden");
    $("#policy-editor-view").classList.remove("hidden");
    $("#policy-editor-heading").textContent = pol ? `Edit Policy: ${pol.name}` : `New ${TARGET_LABELS[target] || "Tablet"} Policy`;
    if ($("#pe-priority-badge")) {
      $("#pe-priority-badge").textContent = `#${rank}`;
      $("#pe-priority-badge").classList.toggle("top", rank === 1);
    }
    $("#btn-pol-delete").classList.toggle("hidden", !pol);
    $("#pol-dirty-pill").classList.add("hidden");

    $("#pe-name").value = pol?.name || "";
    $("#pe-desc").value = pol?.description || "";
    if ($("#pe-target")) $("#pe-target").value = target;

    const einkPages = config?.pages || [];

    // Populate sparse scalar fields (null/undefined -> blank "")
    setInputOrBlank("pe-loc-name", pol?.location_name);
    setInputOrBlank("pe-loc-units", pol?.units);
    setInputOrBlank("pe-loc-tz", pol?.timezone);
    setInputOrBlank("pe-loc-lat", pol?.latitude);
    setInputOrBlank("pe-loc-lon", pol?.longitude);
    if ($("#pe-geo-q")) $("#pe-geo-q").value = "";
    if ($("#pe-geo-res")) $("#pe-geo-res").innerHTML = "";

    // Schedule & Quiet Hours
    setInputOrBlank("pe-sched-interval", pol?.schedule_interval_minutes);
    setInputOrBlank("pe-sched-mode", pol?.schedule_mode);
    setTri("pe-qh-enabled", pol?.quiet_hours_enabled ?? null);
    setInputOrBlank("pe-qh-interval", pol?.quiet_interval_minutes);
    setInputOrBlank("pe-qh-fl", pol?.quiet_fl_intensity);
    setTri("pe-qh-fl-override", pol?.quiet_fl_override ?? null);
    setInputOrBlank("pe-qmode", pol?.quiet_mode);
    setInputOrBlank("pe-qstart", pol?.quiet_start_hour);
    setInputOrBlank("pe-qend", pol?.quiet_end_hour);
    setInputOrBlank("pe-qbr", pol?.quiet_brightness);
    setInputOrBlank("pe-dbr", pol?.day_brightness);
    setTri("pe-autobr", pol?.auto_brightness ?? null);
    setTri("pe-auto-screen-off", pol?.auto_screen_off_enabled ?? null);
    setInputOrBlank("pe-auto-screen-off-sec", pol?.auto_screen_off_seconds);

    // Tablet Display & Layout
    setInputOrBlank("pe-tab-orient", pol?.tablet_orientation);
    setInputOrBlank("pe-tab-theme", pol?.tablet_theme);
    setInputOrBlank("pe-tab-idle", pol?.tablet_idle_return_seconds);
    setInputOrBlank("pe-tab-pad", pol?.tablet_padding_px);
    setInputOrBlank("pe-tab-gap", pol?.tablet_gap_px);
    setTri("pe-tab-eink-wv", pol?.tablet_is_eink_webview ?? null);

    // E-Ink Display, Power & Touch
    setInputOrBlank("pe-eink-orient", pol?.eink_orientation);
    setInputOrBlank("pe-eink-fl", pol?.eink_frontlight);
    setInputOrBlank("pe-eink-theme", pol?.eink_theme);
    setInputOrBlank("pe-eink-pad", pol?.eink_padding_px);
    setInputOrBlank("pe-eink-gap", pol?.eink_gap_px);
    setInputOrBlank("pe-eink-clean", pol?.eink_clean_every_n_flips);
    setInputOrBlank("pe-eink-trans", pol?.eink_page_transition);
    setInputOrBlank("pe-eink-contrast", pol?.eink_contrast);
    setTri("pe-eink-dither", pol?.eink_dither ?? null);
    setTri("pe-eink-fast-flip", pol?.eink_fast_page_flip ?? null);

    const sbSel = $("#pe-eink-sb-page");
    sbSel.innerHTML = [
      `<option value="">— Not configured —</option>`,
      `<option value="__frontlight_only__">Frontlight Off Only (Keep Running)</option>`,
      `<option value="__blank_white__">Blank White Screen</option>`,
      ...einkPages.map((p) => `<option value="${escapeHtml(p.id)}">Page: ${escapeHtml(p.name)}</option>`),
    ].join("");
    sbSel.value = pol?.eink_standby_page_id ?? "";
    setTri("pe-eink-sb-wake", pol?.eink_standby_wake_on_tap ?? null);
    setInputOrBlank("pe-eink-fl-to", pol?.eink_fl_timeout_seconds);
    setTri("pe-eink-fl-usb", pol?.eink_fl_always_on_usb ?? null);
    setTri("pe-eink-bs-en", pol?.eink_bs_enabled ?? null);
    setInputOrBlank("pe-eink-bs-low", pol?.eink_bs_low_pct);
    setInputOrBlank("pe-eink-bs-hyst", pol?.eink_bs_hyst_pct);
    setInputOrBlank("pe-eink-bs-int", pol?.eink_bs_interval_min);
    setInputOrBlank("pe-eink-bs-fl", pol?.eink_bs_low_fl);
    setInputOrBlank("pe-eink-bs-crit", pol?.eink_bs_crit_pct);
    setInputOrBlank("pe-eink-bs-wake", pol?.eink_bs_crit_wake_min);
    setTri("pe-eink-bs-pause", pol?.eink_bs_pause_live ?? null);
    setTri("pe-eink-bs-flov", pol?.eink_bs_fl_override ?? null);
    setTri("pe-eink-bs-crit-en", pol?.eink_bs_crit_enabled ?? null);

    setTri("pe-eink-gest-en", pol?.eink_gest_enabled ?? null);
    setInputOrBlank("pe-eink-hold", pol?.eink_manual_hold_minutes);
    setTri("pe-eink-scroll", pol?.eink_widget_scroll ?? null);
    setTri("pe-eink-inter", pol?.eink_interactive_widgets ?? null);
    setTri("pe-eink-hc-ind", pol?.eink_show_hc_indicators ?? null);
    setTri("pe-eink-fb", pol?.eink_show_feedback ?? null);
    setInputOrBlank("pe-eink-hc-sz", pol?.eink_hc_icon_size);
    setInputOrBlank("pe-eink-hc-in", pol?.eink_hc_inset);

    const slotVals = {
      power_double_press: pol?.eink_power_double_press ?? "",
      power_triple_press: pol?.eink_power_triple_press ?? "",
      hot_corner_tl: pol?.eink_hot_corner_tl ?? "",
      hot_corner_tr: pol?.eink_hot_corner_tr ?? "",
      hot_corner_bl: pol?.eink_hot_corner_bl ?? "",
      hot_corner_br: pol?.eink_hot_corner_br ?? "",
      long_press: pol?.eink_long_press ?? "",
    };
    const jumpTargets = pol?.eink_jump_page_targets || {};
    document.querySelectorAll(".eink-gest-select").forEach((sel) => {
      const slot = sel.getAttribute("data-slot");
      if (!sel.options.length) {
        sel.innerHTML = `<option value="">— Not configured —</option>` + GESTURE_ACTIONS.map(([v, l]) => `<option value="${v}">${escapeHtml(l)}</option>`).join("");
      }
      sel.value = slotVals[slot] || "";
      const tgt = document.querySelector(`.eink-gest-target[data-for-slot="${slot}"]`);
      if (tgt) {
        tgt.innerHTML = einkPages.map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.name)}</option>`).join("");
        if (jumpTargets[slot]) tgt.value = jumpTargets[slot];
      }
    });
    syncEinkGestureTargets();

    // Motion Wake
    setTri("pe-motion-en", pol?.motion_wake_enabled ?? null);
    setInputOrBlank("pe-motion-sens", pol?.motion_sensitivity);
    setInputOrBlank("pe-motion-timeout", pol?.motion_timeout_seconds);
    setTri("pe-motion-quiet", pol?.motion_wake_in_quiet_hours ?? null);

    // Guardrails & PIN
    setTri("pe-lock-task", pol?.lock_task_enabled ?? null);
    setTri("pe-dis-vol", pol?.disallow_volume_keys ?? null);
    setTri("pe-dis-usb", pol?.disallow_usb_file_transfer ?? null);
    setTri("pe-dis-reset", pol?.disallow_factory_reset ?? null);
    setTri("pe-dis-media", pol?.disallow_mount_physical_media ?? null);
    setInputOrBlank("pe-orient", pol?.orientation_lock);
    setInputOrBlank("pe-pin", pol?.kiosk_pin);

    // Scheduled Reboot
    setInputOrBlank("pe-reboot-sched", pol?.reboot_schedule);
    setInputOrBlank("pe-reboot-hour", pol?.reboot_hour);
    setInputOrBlank("pe-reboot-day", pol?.reboot_weekday);

    peSelectedApps = new Set(pol?.allowed_packages || []);
    peSelectedPages = new Set(pol?.page_ids || []);
    if ($("#pe-apps-search")) $("#pe-apps-search").value = "";
    if ($("#pe-pages-search")) $("#pe-pages-search").value = "";
    if ($("#pe-custom-pkg")) $("#pe-custom-pkg").value = "";
    renderPolicyAppsGrid();
    syncPolicyTargetUi();

    // Auto-select first configured setting category, or first visible setting category for this target
    const validSecs = sectionsForTarget(target);
    const firstActiveCat = (pol?.managed_sections || []).find((s) => validSecs.includes(s)) || validSecs[0] || "assignments";
    activatePolicyTab(firstActiveCat);
    renderHierarchicalSidebar();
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
        updatePolicyCategoryCounts();
      });
    });
  }

  function renderPolicyPagesGrid() {
    const grid = $("#pe-pages-list");
    if (!grid) return;
    const q = ($("#pe-pages-search")?.value || "").trim().toLowerCase();
    const target = $("#pe-target")?.value || "tablet";
    const pool = target === "eink" ? (pagesOverview.eink_pages || []) : (pagesOverview.pages || []);
    const pages = pool.filter((pg) => !q || pg.name.toLowerCase().includes(q));
    if (!pages.length) {
      grid.innerHTML = `<div class="muted" style="font-size:12px;grid-column:1/-1;">No matching Studio ${target === "eink" ? "E-Ink" : "tablet"} pages.</div>`;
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
        updatePolicyCategoryCounts();
      });
    });
  }

  // ==================== PAGES ====================
  async function loadPagesView() {
    selectedPageId = null;
    if (mdmActive) document.title = "Pages · Clere — Device Management";
    $("#pages-overview-view").classList.remove("hidden");
    $("#page-detail-view").classList.add("hidden");
    try { pagesOverview = await apiFetch("/tablet/pages-overview"); } catch {}
    renderPagesOverview();
    renderHierarchicalSidebar();
  }

  function syncPagesBulkUi() {
    const tabPages = pagesOverview.pages || [];
    const einkPages = pagesOverview.eink_pages || [];
    const validTab = new Set(tabPages.map((p) => p.id));
    const validEink = new Set(einkPages.map((p) => p.id));
    for (const id of Array.from(pgTabSelectedIds)) if (!validTab.has(id)) pgTabSelectedIds.delete(id);
    for (const id of Array.from(pgEinkSelectedIds)) if (!validEink.has(id)) pgEinkSelectedIds.delete(id);

    const tAll = $("#pages-tab-select-all");
    if (tAll) {
      tAll.disabled = tabPages.length === 0;
      tAll.checked = tabPages.length > 0 && pgTabSelectedIds.size === tabPages.length;
      tAll.indeterminate = pgTabSelectedIds.size > 0 && pgTabSelectedIds.size < tabPages.length;
    }
    const eAll = $("#pages-eink-select-all");
    if (eAll) {
      eAll.disabled = einkPages.length === 0;
      eAll.checked = einkPages.length > 0 && pgEinkSelectedIds.size === einkPages.length;
      eAll.indeterminate = pgEinkSelectedIds.size > 0 && pgEinkSelectedIds.size < einkPages.length;
    }
    const tSuf = pgTabSelectedIds.size ? ` (${pgTabSelectedIds.size})` : "";
    const eSuf = pgEinkSelectedIds.size ? ` (${pgEinkSelectedIds.size})` : "";
    if ($("#btn-pg-bulk-tab-devs")) { $("#btn-pg-bulk-tab-devs").textContent = `Assign to Tablets${tSuf}…`; $("#btn-pg-bulk-tab-devs").disabled = pgTabSelectedIds.size === 0; }
    if ($("#btn-pg-bulk-tab-pols")) { $("#btn-pg-bulk-tab-pols").textContent = `Assign to Policies${tSuf}…`; $("#btn-pg-bulk-tab-pols").disabled = pgTabSelectedIds.size === 0; }
    if ($("#btn-pg-bulk-eink-devs")) { $("#btn-pg-bulk-eink-devs").textContent = `Assign to E-Ink${eSuf}…`; $("#btn-pg-bulk-eink-devs").disabled = pgEinkSelectedIds.size === 0; }
    if ($("#btn-pg-bulk-eink-pols")) { $("#btn-pg-bulk-eink-pols").textContent = `Assign to Policies${eSuf}…`; $("#btn-pg-bulk-eink-pols").disabled = pgEinkSelectedIds.size === 0; }
  }

  function renderPagesOverview() {
    const tabPages = pagesOverview.pages || [];
    const einkPages = pagesOverview.eink_pages || [];
    const tablets = pagesOverview.tablets || [];
    const einks = pagesOverview.eink_devices || [];
    const policies = policiesData.policies || [];
    if ($("#pages-tablet-count")) $("#pages-tablet-count").textContent = String(tabPages.length);
    if ($("#pages-eink-count")) $("#pages-eink-count").textContent = String(einkPages.length);

    const buildRows = (list, pool, targetKind) => {
      const selSet = targetKind === "eink" ? pgEinkSelectedIds : pgTabSelectedIds;
      const selAttr = targetKind === "eink" ? "data-pg-eink-sel" : "data-pg-tab-sel";
      return list.length
        ? list.map((pg) => {
            const assignedDevs = pool.filter((t) => (t.effective_page_ids || []).includes(pg.id));
            const assignedPols = policies.filter((p) => (p.target || "tablet") === targetKind && (p.managed_sections || []).includes("pages") && (p.page_ids || []).includes(pg.id));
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
                <td class="mdm-col-check">
                  <input type="checkbox" ${selAttr}="${escapeHtml(pg.id)}" aria-label="Select ${escapeHtml(pg.name)}" ${selSet.has(pg.id) ? "checked" : ""}>
                </td>
                <th scope="row">
                  <button type="button" class="mdm-link-btn" data-open-page="${escapeHtml(pg.id)}">${escapeHtml(pg.name)}</button>
                  ${pg.enabled ? "" : `<span class="mdm-pill" style="margin-left:6px;">Disabled</span>`}
                </th>
                <td class="muted">${pg.widget_count}</td>
                <td>${devSummary}</td>
                <td>${polSummary}</td>
              </tr>`;
          }).join("")
        : `<tr><td colspan="5" class="muted">No ${targetKind === "eink" ? "E-Ink" : "tablet"} pages found in Studio.</td></tr>`;
    };

    if ($("#pages-tablet-tbody")) $("#pages-tablet-tbody").innerHTML = buildRows(tabPages, tablets, "tablet");
    if ($("#pages-eink-tbody")) $("#pages-eink-tbody").innerHTML = buildRows(einkPages, einks, "eink");

    document.querySelectorAll("[data-pg-tab-sel]").forEach((chk) => {
      chk.addEventListener("change", () => {
        const id = chk.getAttribute("data-pg-tab-sel");
        if (chk.checked) pgTabSelectedIds.add(id); else pgTabSelectedIds.delete(id);
        syncPagesBulkUi();
      });
    });
    document.querySelectorAll("[data-pg-eink-sel]").forEach((chk) => {
      chk.addEventListener("change", () => {
        const id = chk.getAttribute("data-pg-eink-sel");
        if (chk.checked) pgEinkSelectedIds.add(id); else pgEinkSelectedIds.delete(id);
        syncPagesBulkUi();
      });
    });
    document.querySelectorAll("#pages-overview-view [data-open-page]").forEach((b) => {
      b.addEventListener("click", () => openPageDetail(b.getAttribute("data-open-page")));
    });
    syncPagesBulkUi();

    const pages = allOverviewPages();
    const pageById = new Map(pages.map((p) => [p.id, p]));
    const allDevs = [...tablets, ...einks];
    $("#pages-effective-grid").innerHTML = allDevs.map((t) => {
      const isTab = t.kind !== "eink";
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
            <span class="mdm-inline">
              <span class="dev-dot ${(isTab ? t.reachable : kindleStatus?.reachable) ? "online" : ""}"></span>
              <strong>${escapeHtml(t.name)}</strong>
              <span class="mdm-kind-tag">${isTab ? "Tablet" : "E-Ink"}</span>
            </span>
            ${isTab ? `<button type="button" class="btn btn-secondary btn-sm" data-reload-tab="${escapeHtml(t.id)}" ${t.reachable ? "" : "disabled"}>Reload</button>` : ""}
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

  function activatePageTab(tabName, focus = false) {
    const pgTabs = Array.from(document.querySelectorAll("#pg-ws-nav [data-pg-tab]"));
    pgTabs.forEach((b) => {
      const on = b.getAttribute("data-pg-tab") === tabName;
      b.classList.toggle("active", on);
      b.setAttribute("aria-selected", String(on));
      b.setAttribute("tabindex", on ? "0" : "-1");
      if (on && focus) { b.focus(); b.scrollIntoView({ block: "nearest", inline: "nearest" }); }
    });
    document.querySelectorAll("[data-pg-panel]").forEach((p) => {
      p.classList.toggle("hidden", p.getAttribute("data-pg-panel") !== tabName);
    });
    if (tabName === "preview") {
      const pg = allOverviewPages().find((p) => p.id === selectedPageId);
      const frame = $("#pg-preview-frame");
      if (pg && (!frame?.getAttribute("src") || !frame.src)) {
        renderPagePreview(pg, false);
      } else {
        requestAnimationFrame(layoutPagePreview);
      }
    }
  }

  function updatePageDetailCounts() {
    const dBadge = $("#pg-count-devices");
    const pBadge = $("#pg-count-policies");
    const pg = allOverviewPages().find((p) => p.id === selectedPageId);
    const isEink = pg?.kind === "eink";
    const pool = isEink ? (pagesOverview.eink_devices || []) : (pagesOverview.tablets || []);
    const effDevCnt = pool.filter((t) => {
      const src = t.page_sources?.[selectedPageId];
      return Boolean(src && src !== "direct") || pgSelectedDevs.has(t.id);
    }).length;
    if (dBadge) { dBadge.textContent = String(effDevCnt); dBadge.classList.toggle("has-val", effDevCnt > 0); }
    if (pBadge) { pBadge.textContent = String(pgSelectedPols.size); pBadge.classList.toggle("has-val", pgSelectedPols.size > 0); }
  }

  function openPageDetail(pageId) {
    selectedPageId = pageId;
    const pg = allOverviewPages().find((p) => p.id === pageId);
    if (!pg) { loadPagesView(); return; }
    const isEink = pg.kind === "eink";
    const targetKind = isEink ? "eink" : "tablet";
    if (mdmActive) document.title = `${pg.name} · Pages · Clere — Device Management`;
    $("#pages-overview-view").classList.add("hidden");
    $("#page-detail-view").classList.remove("hidden");
    $("#page-detail-title").textContent = pg.name;
    $("#page-detail-meta").textContent = `${isEink ? "E-Ink Page" : "Tablet Page"} · ${pg.widget_count} widgets · ${pg.enabled ? "Enabled" : "Disabled"}`;
    const editLink = $("#btn-pg-edit-studio");
    if (editLink) {
      const targetMode = isEink ? "eink" : "tablet";
      editLink.setAttribute("href", `${APP_BASE}/?mode=${targetMode}&page=${encodeURIComponent(pageId)}`);
      editLink.onclick = (ev) => {
        if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
        if (window.ClereShell) {
          ev.preventDefault();
          window.ClereShell.switchView("studio", { mode: targetMode, pageId });
        }
      };
    }
    $("#pg-dirty-pill").classList.add("hidden");
    $("#pg-policies-card")?.classList.remove("hidden");
    if ($("#pg-dev-search")) $("#pg-dev-search").value = "";
    if ($("#pg-pol-search")) $("#pg-pol-search").value = "";

    const pool = isEink ? (pagesOverview.eink_devices || []) : (pagesOverview.tablets || []);
    pgSelectedDevs = new Set(
      pool.filter((t) => (t.direct_page_ids || []).includes(pageId)).map((t) => t.id)
    );
    pgSelectedPols = new Set(
      (policiesData.policies || [])
        .filter((p) => (p.target || "tablet") === targetKind && (p.managed_sections || []).includes("pages") && (p.page_ids || []).includes(pageId))
        .map((p) => p.id)
    );
    resetPagePreview();
    activatePageTab("devices");
    renderPageDetailGrids();
    updatePageDetailCounts();
    renderHierarchicalSidebar();
  }

  function resetPagePreview() {
    const frame = $("#pg-preview-frame");
    const meta = $("#pg-preview-meta");
    if (meta) meta.textContent = "Live render loads on demand when viewing this tab.";
    if (frame) frame.removeAttribute("src");
  }

  function layoutPagePreview() {
    const stage = $("#pg-preview-stage");
    const box = $("#pg-preview-box");
    const frame = $("#pg-preview-frame");
    if (!stage || !box || !frame) return;
    const availW = Math.max(220, stage.clientWidth - 24);
    const maxH = 380;
    const { vw, vh } = pgPreviewDims;
    const scale = Math.min(availW / vw, maxH / vh, 1);
    box.style.width = `${Math.round(vw * scale)}px`;
    box.style.height = `${Math.round(vh * scale)}px`;
    frame.style.width = `${vw}px`;
    frame.style.height = `${vh}px`;
    frame.style.transform = `scale(${scale})`;
  }

  function renderPagePreview(pg, forceFresh = false) {
    const frame = $("#pg-preview-frame");
    const meta = $("#pg-preview-meta");
    if (!frame || !pg) return;
    const isEink = pg.kind === "eink";
    let vw = 2000;
    let vh = 1200;
    if (isEink) {
      const d = einkDevices()[0];
      const orient = d?.orientation || config?.display?.orientation || "portrait";
      const bw = d?.width || config?.display?.width || 758;
      const bh = d?.height || config?.display?.height || 1024;
      const isLand = orient === "landscape_cw" || orient === "landscape_ccw";
      vw = isLand ? Math.max(bw, bh) : Math.min(bw, bh);
      vh = isLand ? Math.min(bw, bh) : Math.max(bw, bh);
    } else {
      const d = tabletDevices()[0];
      const orient = d?.orientation || config?.tablet_display?.orientation || "landscape_cw";
      const bw = d?.width || config?.tablet_display?.width || 2000;
      const bh = d?.height || config?.tablet_display?.height || 1200;
      vw = orient === "portrait" ? Math.min(bw, bh) : Math.max(bw, bh);
      vh = orient === "portrait" ? Math.max(bw, bh) : Math.min(bw, bh);
    }
    pgPreviewDims = { vw, vh };
    if (meta) meta.textContent = `${isEink ? "E-Ink" : "Tablet"} live preview · ${vw}×${vh}`;
    frame.src = `${APP_BASE}/api/render-html/${encodeURIComponent(pg.id)}?device=${isEink ? "kindle" : "tablet"}&vw=${vw}&vh=${vh}${forceFresh ? "&fresh=1" : ""}&_t=${Date.now()}`;
    requestAnimationFrame(layoutPagePreview);
  }

  function renderPageDetailGrids() {
    const devGrid = $("#pg-devices-grid");
    const polGrid = $("#pg-policies-grid");
    const dq = ($("#pg-dev-search")?.value || "").trim().toLowerCase();
    const pq = ($("#pg-pol-search")?.value || "").trim().toLowerCase();
    const pg = allOverviewPages().find((p) => p.id === selectedPageId);
    const isEink = pg?.kind === "eink";

    const pool = (isEink ? (pagesOverview.eink_devices || []) : (pagesOverview.tablets || []))
      .filter((t) => !dq || t.name.toLowerCase().includes(dq));
    devGrid.innerHTML = pool.length
      ? pool.map((t) => {
          const src = t.page_sources?.[selectedPageId];
          const viaPol = Boolean(src && src !== "direct");
          const checked = viaPol || pgSelectedDevs.has(t.id);
          const online = isEink ? Boolean(kindleStatus?.reachable) : Boolean(t.reachable);
          return `
            <label class="mdm-chip-check ${viaPol ? "is-locked" : ""}" ${viaPol ? `title="Assigned via policy (${escapeHtml(src)}) — edit the policy to change"` : ""}>
              <input type="checkbox" data-pg-dev="${escapeHtml(t.id)}" ${checked ? "checked" : ""} ${viaPol ? "disabled" : ""}>
              <span class="dev-dot ${online ? "online" : ""}" aria-hidden="true"></span>
              <span class="mdm-chip-text">${escapeHtml(t.name)}${viaPol ? `<span class="mdm-chip-sub">Via Policy: ${escapeHtml(src)}</span>` : ""}</span>
            </label>`;
        }).join("")
      : `<div class="muted" style="font-size:12px;grid-column:1/-1;">No matching devices.</div>`;

    devGrid.querySelectorAll("[data-pg-dev]").forEach((chk) => {
      chk.addEventListener("change", () => {
        const id = chk.getAttribute("data-pg-dev");
        if (chk.checked) pgSelectedDevs.add(id);
        else pgSelectedDevs.delete(id);
        $("#pg-dirty-pill").classList.remove("hidden");
      });
    });

    const targetKind = isEink ? "eink" : "tablet";
    const policies = (policiesData.policies || []).filter((p) => (p.target || "tablet") === targetKind && (!pq || p.name.toLowerCase().includes(pq)));
    polGrid.innerHTML = policies.length
      ? policies.map((p) => `
          <label class="mdm-chip-check">
            <input type="checkbox" data-pg-pol="${escapeHtml(p.id)}" ${pgSelectedPols.has(p.id) ? "checked" : ""}>
            <span class="mdm-chip-text">${escapeHtml(p.name)}<span class="mdm-chip-sub">${(policiesData.assignments?.[p.id] || []).length} assigned devices</span></span>
          </label>`).join("")
      : `<div class="muted" style="font-size:12px;grid-column:1/-1;">No ${isEink ? "E-Ink" : "Tablet"} policies created yet.</div>`;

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
    if (mdmActive) document.title = "Apps · Clere — Device Management";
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

    // Fleet bulk actions & multi-select
    $("#fleet-select-all")?.addEventListener("change", (e) => {
      fleetSelectedIds.clear();
      if (e.target.checked) {
        tabletDevices().forEach((d) => fleetSelectedIds.add(d.id));
      }
      document.querySelectorAll("[data-fleet-sel]").forEach((chk) => {
        chk.checked = e.target.checked;
      });
      syncFleetSelectionUi();
    });
    $("#btn-fleet-wake")?.addEventListener("click", () => runFleetBulkAction("screen.on"));
    $("#btn-fleet-sleep")?.addEventListener("click", () => runFleetBulkAction("screen.off"));
    $("#btn-fleet-reload")?.addEventListener("click", () => runFleetBulkAction("browser.reload"));
    $("#btn-fleet-ota")?.addEventListener("click", () => runFleetBulkAction("system.ota"));
    $("#btn-fleet-refresh")?.addEventListener("click", () => refreshAll());
    // Page detail side-tabs (Assigned Devices | Assigned Policies | Page Preview)
    const pgTabs = Array.from(document.querySelectorAll("#pg-ws-nav [data-pg-tab]"));
    pgTabs.forEach((b, idx) => {
      b.addEventListener("click", () => activatePageTab(b.getAttribute("data-pg-tab")));
      b.addEventListener("keydown", (ev) => {
        const nextKey = wsMq.matches ? "ArrowRight" : "ArrowDown";
        const prevKey = wsMq.matches ? "ArrowLeft" : "ArrowUp";
        if (ev.key === nextKey) { ev.preventDefault(); activatePageTab(pgTabs[(idx + 1) % pgTabs.length].getAttribute("data-pg-tab"), true); }
        else if (ev.key === prevKey) { ev.preventDefault(); activatePageTab(pgTabs[(idx - 1 + pgTabs.length) % pgTabs.length].getAttribute("data-pg-tab"), true); }
        else if (ev.key === "Home") { ev.preventDefault(); activatePageTab(pgTabs[0].getAttribute("data-pg-tab"), true); }
        else if (ev.key === "End") { ev.preventDefault(); activatePageTab(pgTabs[pgTabs.length - 1].getAttribute("data-pg-tab"), true); }
      });
    });
    $("#page-assign-form")?.addEventListener("change", () => updatePageDetailCounts());
    $("#btn-pg-preview-refresh")?.addEventListener("click", () => {
      const pg = allOverviewPages().find((p) => p.id === selectedPageId);
      if (pg) renderPagePreview(pg, true);
    });
    if (typeof ResizeObserver === "function" && $("#pg-preview-stage")) {
      new ResizeObserver(() => layoutPagePreview()).observe($("#pg-preview-stage"));
    }
    $("#btn-back-to-devices")?.addEventListener("click", () => showFleetList());
    $("#btn-dev-goto-policies")?.addEventListener("click", () => switchNav("policies"));

    // Sync vertical/horizontal aria-orientation for all inner workspace tablists
    const wsMq = window.matchMedia("(max-width: 1039px)");
    const syncWsOrientation = () => {
      const orient = wsMq.matches ? "horizontal" : "vertical";
      document.querySelectorAll(".mdm-ws-nav[role='tablist']").forEach((nav) => {
        nav.setAttribute("aria-orientation", orient);
      });
    };
    syncWsOrientation();
    wsMq.addEventListener("change", syncWsOrientation);

    // Device detail side-tabs with roving tabindex + vertical/horizontal arrow keys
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
      if (focus) {
        btn.focus();
        btn.scrollIntoView({ block: "nearest", inline: "nearest" });
      }
    }
    dTabs.forEach((btn, idx) => {
      btn.addEventListener("click", () => activateDevTab(btn));
      btn.addEventListener("keydown", (ev) => {
        const nextKey = wsMq.matches ? "ArrowRight" : "ArrowDown";
        const prevKey = wsMq.matches ? "ArrowLeft" : "ArrowUp";
        if (ev.key === nextKey) { ev.preventDefault(); activateDevTab(dTabs[(idx + 1) % dTabs.length], true); }
        else if (ev.key === prevKey) { ev.preventDefault(); activateDevTab(dTabs[(idx - 1 + dTabs.length) % dTabs.length], true); }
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
    $("#mdm-auto-br")?.addEventListener("change", (e) => {
      syncDisplayAudioSliders();
      runDeviceAction("display.auto_brightness", { enabled: e.target.checked });
    });
    $("#mdm-vol-slider")?.addEventListener("input", (e) => { $("#mdm-vol-val").textContent = `${Number(e.target.value || 0)}%`; });
    $("#btn-mdm-set-vol")?.addEventListener("click", () => runDeviceAction("audio.volume", { percent: Number($("#mdm-vol-slider").value || 50) }));
    $("#mdm-mute")?.addEventListener("change", (e) => {
      syncDisplayAudioSliders();
      runDeviceAction("audio.mute", { muted: e.target.checked });
    });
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

    // Policies subview switcher (Policies | Defaults) & Defaults platform + category side-tabs
    initBiStateControls();
    document.querySelectorAll("[data-pol-subview]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (btn.getAttribute("data-pol-subview") === "defaults") openPolicyDefaultsView();
        else loadPoliciesView();
      });
    });
    document.querySelectorAll("[data-def-platform]").forEach((btn) => {
      btn.addEventListener("click", () => selectDefPlatform(btn.getAttribute("data-def-platform")));
    });
    document.querySelectorAll("#def-ws-nav [data-def-cat]").forEach((b) => {
      b.addEventListener("click", () => activateDefCat(b.getAttribute("data-def-cat")));
      b.addEventListener("keydown", (ev) => {
        const visibleTabs = Array.from(document.querySelectorAll("#def-ws-nav [data-def-cat]")).filter((t) => !t.classList.contains("hidden"));
        const idx = visibleTabs.indexOf(b);
        if (idx < 0) return;
        const nextKey = wsMq.matches ? "ArrowRight" : "ArrowDown";
        const prevKey = wsMq.matches ? "ArrowLeft" : "ArrowUp";
        if (ev.key === nextKey) { ev.preventDefault(); activateDefCat(visibleTabs[(idx + 1) % visibleTabs.length].getAttribute("data-def-cat"), true); }
        else if (ev.key === prevKey) { ev.preventDefault(); activateDefCat(visibleTabs[(idx - 1 + visibleTabs.length) % visibleTabs.length].getAttribute("data-def-cat"), true); }
        else if (ev.key === "Home") { ev.preventDefault(); activateDefCat(visibleTabs[0].getAttribute("data-def-cat"), true); }
        else if (ev.key === "End") { ev.preventDefault(); activateDefCat(visibleTabs[visibleTabs.length - 1].getAttribute("data-def-cat"), true); }
      });
    });
    $("#policy-defaults-form")?.addEventListener("input", () => $("#def-dirty-pill")?.classList.remove("hidden"));
    $("#policy-defaults-form")?.addEventListener("change", () => $("#def-dirty-pill")?.classList.remove("hidden"));
    $("#btn-def-save")?.addEventListener("click", () => savePolicyDefaults());

    // Policies editor (sparse tri-state + inner side-tabbed categories)
    initTriStateControls();
    document.querySelectorAll("[data-new-policy-target]").forEach((b) => {
      b.addEventListener("click", () => openPolicyEditor(null, b.getAttribute("data-new-policy-target") || "tablet"));
    });
    $("#pe-target")?.addEventListener("change", () => {
      syncPolicyTargetUi();
      $("#pol-dirty-pill").classList.remove("hidden");
    });

    // Policy editor inner category side-tabs
    document.querySelectorAll("#pe-ws-nav [data-pe-tab]").forEach((btn) => {
      btn.addEventListener("click", () => activatePolicyTab(btn.getAttribute("data-pe-tab")));
      btn.addEventListener("keydown", (ev) => {
        const visibleTabs = Array.from(document.querySelectorAll("#pe-ws-nav [data-pe-tab]")).filter((t) => !t.classList.contains("hidden"));
        const idx = visibleTabs.indexOf(btn);
        if (idx < 0) return;
        const nextKey = wsMq.matches ? "ArrowRight" : "ArrowDown";
        const prevKey = wsMq.matches ? "ArrowLeft" : "ArrowUp";
        if (ev.key === nextKey) { ev.preventDefault(); activatePolicyTab(visibleTabs[(idx + 1) % visibleTabs.length].getAttribute("data-pe-tab"), true); }
        else if (ev.key === prevKey) { ev.preventDefault(); activatePolicyTab(visibleTabs[(idx - 1 + visibleTabs.length) % visibleTabs.length].getAttribute("data-pe-tab"), true); }
        else if (ev.key === "Home") { ev.preventDefault(); activatePolicyTab(visibleTabs[0].getAttribute("data-pe-tab"), true); }
        else if (ev.key === "End") { ev.preventDefault(); activatePolicyTab(visibleTabs[visibleTabs.length - 1].getAttribute("data-pe-tab"), true); }
      });
    });

    // Reset Category / Clear Selection buttons inside Policy Editor
    document.querySelectorAll("[data-pe-clear-cat]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const cat = btn.getAttribute("data-pe-clear-cat");
        const panel = document.querySelector(`[data-pe-panel="${cat}"]`);
        if (!panel) return;
        if (cat === "allowed_apps") {
          peSelectedApps.clear();
          renderPolicyAppsGrid();
        } else if (cat === "pages") {
          peSelectedPages.clear();
          renderPolicyPagesGrid();
        } else {
          panel.querySelectorAll("input, select").forEach((el) => {
            if (el.type === "search") return;
            el.value = "";
          });
          panel.querySelectorAll(".mdm-tri[data-tri-id]").forEach((grp) => {
            setTri(grp.getAttribute("data-tri-id"), null);
          });
          if (cat === "eink_power" || cat === "eink_touch") syncEinkGestureTargets();
        }
        $("#pol-dirty-pill")?.classList.remove("hidden");
        updatePolicyCategoryCounts();
      });
    });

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
      updatePolicyCategoryCounts();
    });
    $("#policy-editor-form")?.addEventListener("input", () => {
      $("#pol-dirty-pill").classList.remove("hidden");
      updatePolicyCategoryCounts();
    });
    $("#policy-editor-form")?.addEventListener("change", () => {
      $("#pol-dirty-pill").classList.remove("hidden");
      updatePolicyCategoryCounts();
    });
    $("#policy-editor-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const target = $("#pe-target")?.value || "tablet";
      const jumpTargets = {};
      document.querySelectorAll(".eink-gest-select").forEach((sel) => {
        const slot = sel.getAttribute("data-slot");
        if (slot && sel.value === "jump_watchface") {
          const tgt = document.querySelector(`.eink-gest-target[data-for-slot="${slot}"]`);
          if (tgt && tgt.value) jumpTargets[slot] = tgt.value;
        }
      });
      const payload = {
        id: editingPolicyId || ($("#pe-name").value || "policy").toLowerCase().replace(/[^a-z0-9]+/g, "-"),
        name: $("#pe-name").value.trim(),
        description: $("#pe-desc").value.trim(),
        target,
        sparse_migrated: true,
        location_name: target === "all" ? readStrOrNull("pe-loc-name") : null,
        latitude: target === "all" ? readFloatOrNull("pe-loc-lat") : null,
        longitude: target === "all" ? readFloatOrNull("pe-loc-lon") : null,
        units: target === "all" ? readStrOrNull("pe-loc-units") : null,
        timezone: target === "all" ? readStrOrNull("pe-loc-tz") : null,
        schedule_interval_minutes: target === "eink" ? readIntOrNull("pe-sched-interval") : null,
        schedule_mode: target === "eink" ? readStrOrNull("pe-sched-mode") : null,
        quiet_hours_enabled: target === "eink" ? getTri("pe-qh-enabled") : null,
        quiet_interval_minutes: target === "eink" ? readIntOrNull("pe-qh-interval") : null,
        quiet_fl_intensity: target === "eink" ? readIntOrNull("pe-qh-fl") : null,
        quiet_fl_override: target === "eink" ? getTri("pe-qh-fl-override") : null,
        quiet_mode: target === "tablet" ? readStrOrNull("pe-qmode") : null,
        quiet_use_custom_hours: null,
        quiet_start_hour: target === "all" ? readIntOrNull("pe-qstart") : null,
        quiet_end_hour: target === "all" ? readIntOrNull("pe-qend") : null,
        quiet_brightness: target === "tablet" ? readIntOrNull("pe-qbr") : null,
        day_brightness: target === "tablet" ? readIntOrNull("pe-dbr") : null,
        auto_brightness: target === "tablet" ? getTri("pe-autobr") : null,
        auto_screen_off_enabled: target === "tablet" ? getTri("pe-auto-screen-off") : null,
        auto_screen_off_seconds: target === "tablet" ? readIntOrNull("pe-auto-screen-off-sec") : null,
        tablet_orientation: target === "tablet" ? readStrOrNull("pe-tab-orient") : null,
        tablet_theme: target === "tablet" ? readStrOrNull("pe-tab-theme") : null,
        tablet_idle_return_seconds: target === "tablet" ? readIntOrNull("pe-tab-idle") : null,
        tablet_padding_px: target === "tablet" ? readIntOrNull("pe-tab-pad") : null,
        tablet_gap_px: target === "tablet" ? readIntOrNull("pe-tab-gap") : null,
        tablet_is_eink_webview: target === "tablet" ? getTri("pe-tab-eink-wv") : null,
        motion_wake_enabled: target === "tablet" ? getTri("pe-motion-en") : null,
        motion_sensitivity: target === "tablet" ? readStrOrNull("pe-motion-sens") : null,
        motion_timeout_seconds: target === "tablet" ? readIntOrNull("pe-motion-timeout") : null,
        motion_wake_in_quiet_hours: target === "tablet" ? getTri("pe-motion-quiet") : null,
        kiosk_pin: target === "tablet" ? readStrOrNull("pe-pin") : null,
        lock_task_enabled: target === "tablet" ? getTri("pe-lock-task") : null,
        disallow_volume_keys: target === "tablet" ? getTri("pe-dis-vol") : null,
        disallow_usb_file_transfer: target === "tablet" ? getTri("pe-dis-usb") : null,
        disallow_factory_reset: target === "tablet" ? getTri("pe-dis-reset") : null,
        disallow_mount_physical_media: target === "tablet" ? getTri("pe-dis-media") : null,
        orientation_lock: target === "tablet" ? readStrOrNull("pe-orient") : null,
        reboot_schedule: target === "tablet" ? readStrOrNull("pe-reboot-sched") : null,
        reboot_hour: target === "tablet" ? readIntOrNull("pe-reboot-hour") : null,
        reboot_weekday: target === "tablet" ? readIntOrNull("pe-reboot-day") : null,
        eink_orientation: target === "eink" ? readStrOrNull("pe-eink-orient") : null,
        eink_frontlight: target === "eink" ? readIntOrNull("pe-eink-fl") : null,
        eink_theme: target === "eink" ? readStrOrNull("pe-eink-theme") : null,
        eink_contrast: target === "eink" ? readFloatOrNull("pe-eink-contrast") : null,
        eink_padding_px: target === "eink" ? readIntOrNull("pe-eink-pad") : null,
        eink_gap_px: target === "eink" ? readIntOrNull("pe-eink-gap") : null,
        eink_dither: target === "eink" ? getTri("pe-eink-dither") : null,
        eink_fast_page_flip: target === "eink" ? getTri("pe-eink-fast-flip") : null,
        eink_clean_every_n_flips: target === "eink" ? readIntOrNull("pe-eink-clean") : null,
        eink_page_transition: target === "eink" ? readStrOrNull("pe-eink-trans") : null,
        eink_standby_page_id: target === "eink" ? readStrOrNull("pe-eink-sb-page") : null,
        eink_standby_wake_on_tap: target === "eink" ? getTri("pe-eink-sb-wake") : null,
        eink_fl_timeout_seconds: target === "eink" ? readIntOrNull("pe-eink-fl-to") : null,
        eink_fl_always_on_usb: target === "eink" ? getTri("pe-eink-fl-usb") : null,
        eink_power_double_press: target === "eink" ? readStrOrNull("pe-eink-pdbl") : null,
        eink_power_triple_press: target === "eink" ? readStrOrNull("pe-eink-ptrp") : null,
        eink_bs_enabled: target === "eink" ? getTri("pe-eink-bs-en") : null,
        eink_bs_low_pct: target === "eink" ? readIntOrNull("pe-eink-bs-low") : null,
        eink_bs_hyst_pct: target === "eink" ? readIntOrNull("pe-eink-bs-hyst") : null,
        eink_bs_interval_min: target === "eink" ? readIntOrNull("pe-eink-bs-int") : null,
        eink_bs_pause_live: target === "eink" ? getTri("pe-eink-bs-pause") : null,
        eink_bs_fl_override: target === "eink" ? getTri("pe-eink-bs-flov") : null,
        eink_bs_low_fl: target === "eink" ? readIntOrNull("pe-eink-bs-fl") : null,
        eink_bs_crit_enabled: target === "eink" ? getTri("pe-eink-bs-crit-en") : null,
        eink_bs_crit_pct: target === "eink" ? readIntOrNull("pe-eink-bs-crit") : null,
        eink_bs_crit_wake_min: target === "eink" ? readIntOrNull("pe-eink-bs-wake") : null,
        eink_gest_enabled: target === "eink" ? getTri("pe-eink-gest-en") : null,
        eink_hot_corner_tl: target === "eink" ? readStrOrNull("pe-eink-tl") : null,
        eink_hot_corner_tr: target === "eink" ? readStrOrNull("pe-eink-tr") : null,
        eink_hot_corner_bl: target === "eink" ? readStrOrNull("pe-eink-bl") : null,
        eink_hot_corner_br: target === "eink" ? readStrOrNull("pe-eink-br") : null,
        eink_long_press: target === "eink" ? readStrOrNull("pe-eink-long") : null,
        eink_manual_hold_minutes: target === "eink" ? readIntOrNull("pe-eink-hold") : null,
        eink_widget_scroll: target === "eink" ? getTri("pe-eink-scroll") : null,
        eink_interactive_widgets: target === "eink" ? getTri("pe-eink-inter") : null,
        eink_show_hc_indicators: target === "eink" ? getTri("pe-eink-hc-ind") : null,
        eink_hc_icon_size: target === "eink" ? readIntOrNull("pe-eink-hc-sz") : null,
        eink_hc_inset: target === "eink" ? readIntOrNull("pe-eink-hc-in") : null,
        eink_show_feedback: target === "eink" ? getTri("pe-eink-fb") : null,
        eink_jump_page_targets: target === "eink" ? jumpTargets : {},
        allowed_packages: target === "tablet" ? Array.from(peSelectedApps) : [],
        page_ids: (target === "tablet" || target === "eink") ? Array.from(peSelectedPages) : [],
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
        showToast("Policy saved & synced");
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

    wireUnifiedDeviceControls();
  }

  // ==================== E-INK / KINDLE DETAIL & UNIFIED DEVICE MANAGEMENT ====================
  function syncEinkGestureTargets() {
    const pages = config?.pages || [];
    document.querySelectorAll(".eink-gest-select").forEach((sel) => {
      const slot = sel.getAttribute("data-slot");
      const tgt = document.querySelector(`.eink-gest-target[data-for-slot="${slot}"]`);
      if (!tgt) return;
      const isJump = sel.value === "jump_watchface";
      tgt.classList.toggle("hidden", !isJump);
      if (isJump && !tgt.options.length) {
        tgt.innerHTML = pages.map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.name)}</option>`).join("");
      }
    });
  }

  async function renderEinkDetail() {
    const dev = currentAnyDevice();
    if (!dev || dev.kind === "tablet") { showFleetList(); return; }
    try { kindleStatus = await apiFetch("/device/status"); } catch { kindleStatus = { reachable: false }; }
    const st = kindleStatus || {};
    const online = Boolean(st.reachable);
    const disp = config?.display || {};
    const gest = config?.gestures || {};
    const bs = config?.battery_save || {};
    const pages = config?.pages || [];

    if (mdmActive) document.title = `${dev.name} · Clere — Device Management`;
    $("#eink-dev-name").textContent = dev.name;
    $("#eink-dev-dot").classList.toggle("online", online);
    $("#eink-dev-status-text").textContent = online
      ? (st.standby ? "Soft Standby · Wi-Fi & SSH active" : st.dashboard_running ? "Dashboard Running" : "Online · Kindle UI")
      : `Offline · ${dev.ip || disp.kindle_ip || "No SSH IP configured"}`;
    const syncB = $("#eink-sync-badge");
    syncB.textContent = !online ? "Offline" : st.standby ? "Standby" : st.dashboard_running ? "Running" : "Idle";
    syncB.classList.toggle("ok", online && st.dashboard_running);

    const liveUrl = dev.url_slug ? `${APP_BASE}/${encodeURIComponent(dev.url_slug)}/` : `${APP_BASE}/eink/`;
    $("#btn-eink-open-live").href = liveUrl;

    $("#eink-tel-batt").innerHTML = st.battery_percent != null
      ? `${st.battery_percent}%${st.charging ? ` ${BOLT_SVG}` : ""}`
      : "—";
    $("#eink-tel-power").textContent = st.current_ma != null ? `${st.current_ma} mA` : "—";
    $("#eink-tel-wifi").textContent = st.wifi_ssid || st.ip || "—";
    $("#eink-tel-uptime").textContent = st.uptime || "—";
    $("#eink-tel-storage").textContent = st.storage_free || "—";
    $("#eink-tel-mac").textContent = [st.model, st.mac].filter(Boolean).join(" · ") || dev.hardware_id || "—";

    const pgSel = $("#eink-page-select");
    pgSel.innerHTML = pages.map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.name)}</option>`).join("");
    const fl = st.frontlight != null ? st.frontlight : (disp.kindle_fl_intensity ?? 0);
    $("#eink-fl-slider").value = String(fl);
    $("#eink-fl-val").textContent = String(fl);
    $("#eink-autostart").checked = Boolean(st.autostart);

    document.querySelectorAll("[data-eink-act], #btn-eink-fl, #btn-eink-push-page, #btn-eink-standby-toggle, #btn-eink-bs-toggle, #btn-eink-load-logs").forEach((b) => {
      b.disabled = !online;
    });

    const bsActive = Boolean(st.battery_save_stage > 0);
    $("#eink-bs-badge").textContent = bsActive ? `Battery Save: Stage ${st.battery_save_stage}` : "Battery Save: Off";
    $("#eink-bs-badge").classList.toggle("warn", bsActive);
    $("#btn-eink-bs-toggle").textContent = bsActive ? "Exit Battery Save" : "Enable Battery Save";

    // Assigned E-Ink & Shared policies
    const assignedSet = new Set(dev.android_kiosk?.policy_ids || []);
    const einkPols = (policiesData.policies || []).filter((p) => (p.target || "tablet") !== "tablet");
    const polWrap = $("#eink-assigned-policies");
    if (polWrap) {
      polWrap.innerHTML = einkPols.length
        ? einkPols.map((p) => {
            const secs = (p.managed_sections || []).map((s) => SECTION_LABELS[s] || s).join(", ") || "No sections";
            return `
              <label class="mdm-eff-row" style="cursor:pointer;">
                <span class="mdm-inline">
                  <input type="checkbox" data-eink-pol="${escapeHtml(p.id)}" ${assignedSet.has(p.id) ? "checked" : ""}>
                  <strong>${escapeHtml(p.name)}</strong>
                </span>
                <span class="muted" style="font-size:11.5px;">${escapeHtml(secs)}</span>
              </label>`;
          }).join("")
        : `<div class="muted" style="font-size:12.5px;">No E-Ink or Shared policies created yet. Click <strong>Manage Policies</strong> to create one.</div>`;
      polWrap.querySelectorAll("[data-eink-pol]").forEach((chk) => {
        chk.addEventListener("change", async () => {
          const pid = chk.getAttribute("data-eink-pol");
          const curAssign = new Set(policiesData.assignments?.[pid] || []);
          if (chk.checked) curAssign.add(dev.id);
          else curAssign.delete(dev.id);
          try {
            await apiFetch(`/tablet/policies/${encodeURIComponent(pid)}/assign`, {
              method: "POST",
              body: JSON.stringify({ device_ids: Array.from(curAssign) }),
            });
            showToast("E-Ink policy assignment updated");
            await refreshAll();
          } catch (err) { showToast(err.message); }
        });
      });
    }
    const effWrap = $("#eink-effective-preview");
    if (effWrap) {
      const secSource = {};
      for (const pid of dev.android_kiosk?.policy_ids || []) {
        const pol = einkPols.find((p) => p.id === pid);
        if (!pol) continue;
        for (const s of pol.managed_sections || []) secSource[s] = pol.name;
      }
      effWrap.innerHTML = sectionsForTarget("eink").map((s) => `
        <div class="mdm-eff-row">
          <span>${escapeHtml(SECTION_LABELS[s] || s)}</span>
          <span class="mdm-pill ${secSource[s] ? "accent" : ""}">${escapeHtml(secSource[s] || "Global fallback")}</span>
        </div>`).join("");
    }

    // Direct & policy-inherited pages checklist for this E-Ink device
    const einkPgGrid = $("#eink-assigned-pages-grid");
    if (einkPgGrid) {
      const ovEink = (pagesOverview.eink_devices || []).find((t) => t.id === dev.id);
      const directSet = new Set(dev.page_ids || []);
      const ePages = pagesOverview.eink_pages || [];
      einkPgGrid.innerHTML = ePages.length
        ? ePages.map((pg) => {
            const src = ovEink?.page_sources?.[pg.id];
            const viaPol = Boolean(src && src !== "direct");
            const checked = viaPol || directSet.has(pg.id);
            return `
              <label class="mdm-chip-check ${viaPol ? "is-locked" : ""}" ${viaPol ? `title="Assigned via policy (${escapeHtml(src)}) — edit the policy to change"` : ""}>
                <input type="checkbox" data-eink-pg="${escapeHtml(pg.id)}" ${checked ? "checked" : ""} ${viaPol ? "disabled" : ""}>
                <span class="mdm-chip-text">${escapeHtml(pg.name)}${viaPol ? `<span class="mdm-chip-sub">Via Policy: ${escapeHtml(src)}</span>` : ""}</span>
              </label>`;
          }).join("")
        : `<div class="muted" style="font-size:12px;grid-column:1/-1;">No E-Ink pages found in Studio.</div>`;
    }

    // Hardware, Logs & Network
    $("#eink-edit-name").value = dev.name || "";
    $("#eink-edit-slug").value = dev.url_slug || "";
    $("#eink-set-width").value = String(dev.width || disp.width || 758);
    $("#eink-set-height").value = String(dev.height || disp.height || 1024);
    $("#eink-set-scale").value = String(dev.scale_factor ?? 1.0);
    $("#eink-set-color").checked = Boolean(dev.color_eink);
    $("#eink-set-ip").value = dev.ip || disp.kindle_ip || "";
    const host = window.location.hostname || "YOUR_SERVER";
    const ep = dev.url_slug
      ? `http://${host}:8086/${dev.url_slug}/render.png`
      : `http://${host}:8086/api/devices/${dev.id}/render.png`;
    $("#eink-http-endpoint").textContent = ep;
    $("#btn-eink-client-bundle").href = `${APP_BASE}/api/devices/${encodeURIComponent(dev.id)}/client-bundle.zip`;
    $("#btn-eink-delete-dev").disabled = allDevices().length <= 1;
  }

  function populateHardwareCatalogSelect() {
    const sel = $("#new-dev-hw");
    if (!sel) return;
    const opts = [`<option value="">None — custom settings</option>`];
    for (const hw of hardwareCatalog) {
      opts.push(`<option value="${escapeHtml(hw.id)}">${escapeHtml(hw.name)} (${hw.width}×${hw.height})</option>`);
    }
    sel.innerHTML = opts.join("");
  }

  async function deleteSelectedDevice() {
    const dev = currentAnyDevice();
    if (!dev) return;
    if (allDevices().length <= 1) { showToast("Cannot delete the last device"); return; }
    if (!window.confirm(`Delete device profile "${dev.name}"? This only removes the profile from Clere.`)) return;
    try {
      config.devices = config.devices.filter((d) => d.id !== dev.id);
      config = await apiFetch("/config", { method: "PUT", body: JSON.stringify(config) });
      showToast(`Deleted "${dev.name}"`);
      showFleetList();
      await refreshAll();
    } catch (err) {
      showToast(err.message);
    }
  }

  function wireUnifiedDeviceControls() {
    // Tablet Hardware & Endpoint form (per-device hardware dimensions only)
    $("#tab-display-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const dev = currentDevice();
      if (!dev) return;
      dev.name = ($("#tab-dev-name").value || "").trim() || dev.name;
      dev.url_slug = ($("#tab-dev-slug").value || "").trim().toLowerCase().replace(/[^a-z0-9_-]/g, "");
      dev.scale_factor = Number($("#set-tab-scale").value) || 1.0;
      dev.width = Number($("#set-tab-width").value) || 2000;
      dev.height = Number($("#set-tab-height").value) || 1200;
      try {
        config = await apiFetch("/config", { method: "PUT", body: JSON.stringify(config) });
        showToast("Tablet hardware settings saved");
        if (statusMap.get(dev.id)?.reachable) {
          apiFetch(`/tablet/${encodeURIComponent(dev.id)}/action`, {
            method: "POST",
            body: JSON.stringify({ action: "browser.reload", params: {} }),
          }).catch(() => {});
        }
        await refreshAll();
      } catch (err) {
        showToast(err.message);
      }
    });
    $("#btn-tab-delete-dev")?.addEventListener("click", deleteSelectedDevice);
    $("#btn-eink-goto-policies")?.addEventListener("click", () => switchNav("policies"));
    $("#btn-dev-goto-pages")?.addEventListener("click", () => switchNav("pages"));
    $("#btn-eink-goto-pages")?.addEventListener("click", () => switchNav("pages"));
    $("#btn-mdm-settings")?.addEventListener("click", () => openMdmSettingsModal());
    wireMdmSettingsModal();
    $("#btn-dev-save-pages")?.addEventListener("click", async () => {
      const dev = currentDevice();
      if (!dev) return;
      const pageIds = Array.from(document.querySelectorAll("[data-dev-pg]:checked:not(:disabled)")).map((c) => c.getAttribute("data-dev-pg"));
      try {
        await apiFetch(`/tablet/${encodeURIComponent(dev.id)}/pages`, {
          method: "PUT",
          body: JSON.stringify({ page_ids: pageIds, reload: true }),
        });
        showToast("Tablet page assignments saved & synced");
        await refreshAll();
      } catch (err) { showToast(err.message); }
    });
    $("#btn-eink-save-pages")?.addEventListener("click", async () => {
      const dev = currentAnyDevice();
      if (!dev || dev.kind === "tablet") return;
      dev.page_ids = Array.from(document.querySelectorAll("[data-eink-pg]:checked:not(:disabled)")).map((c) => c.getAttribute("data-eink-pg"));
      try {
        config = await apiFetch("/config", { method: "PUT", body: JSON.stringify(config) });
        showToast("E-Ink page assignments saved");
        await refreshAll();
      } catch (err) { showToast(err.message); }
    });

    // Bulk Page Assignment & Read-Only Effective Policy Viewer
    $("#pages-tab-select-all")?.addEventListener("change", (e) => {
      pgTabSelectedIds.clear();
      if (e.target.checked) (pagesOverview.pages || []).forEach((p) => pgTabSelectedIds.add(p.id));
      document.querySelectorAll("[data-pg-tab-sel]").forEach((c) => { c.checked = e.target.checked; });
      syncPagesBulkUi();
    });
    $("#pages-eink-select-all")?.addEventListener("change", (e) => {
      pgEinkSelectedIds.clear();
      if (e.target.checked) (pagesOverview.eink_pages || []).forEach((p) => pgEinkSelectedIds.add(p.id));
      document.querySelectorAll("[data-pg-eink-sel]").forEach((c) => { c.checked = e.target.checked; });
      syncPagesBulkUi();
    });
    $("#btn-pg-bulk-tab-devs")?.addEventListener("click", () => openBulkPagesDialog("tablet", "devices"));
    $("#btn-pg-bulk-tab-pols")?.addEventListener("click", () => openBulkPagesDialog("tablet", "policies"));
    $("#btn-pg-bulk-eink-devs")?.addEventListener("click", () => openBulkPagesDialog("eink", "devices"));
    $("#btn-pg-bulk-eink-pols")?.addEventListener("click", () => openBulkPagesDialog("eink", "policies"));
    $("#btn-bulk-pg-close")?.addEventListener("click", () => $("#mdm-bulk-pages-dialog")?.close());
    $("#btn-bulk-pg-cancel")?.addEventListener("click", () => $("#mdm-bulk-pages-dialog")?.close());
    $("#mdm-bulk-pages-form")?.addEventListener("submit", handleBulkPagesSubmit);

    $("#btn-dev-view-effective")?.addEventListener("click", () => {
      const dev = currentDevice();
      if (dev) openEffectivePolicyModal(dev);
    });
    $("#btn-eink-view-effective")?.addEventListener("click", () => {
      const dev = currentAnyDevice();
      if (dev) openEffectivePolicyModal(dev);
    });
    $("#btn-eff-close")?.addEventListener("click", () => $("#mdm-effective-dialog")?.close());

    // E-Ink back, refresh, delete, tabs
    $("#btn-eink-back-to-devices")?.addEventListener("click", showFleetList);
    $("#btn-eink-refresh")?.addEventListener("click", () => renderEinkDetail());
    $("#btn-eink-delete-dev")?.addEventListener("click", deleteSelectedDevice);

    const einkTabs = Array.from(document.querySelectorAll("[data-eink-tab]"));
    const activateEinkTab = (tabName, focusTab = false) => {
      einkTabs.forEach((b) => {
        const on = b.getAttribute("data-eink-tab") === tabName;
        b.classList.toggle("active", on);
        b.setAttribute("aria-selected", String(on));
        b.setAttribute("tabindex", on ? "0" : "-1");
        if (on && focusTab) {
          b.focus();
          b.scrollIntoView({ block: "nearest", inline: "nearest" });
        }
      });
      document.querySelectorAll("[data-eink-pane]").forEach((p) => {
        p.classList.toggle("hidden", p.getAttribute("data-eink-pane") !== tabName);
      });
      if (tabName === "logs") loadEinkLogs();
    };
    einkTabs.forEach((b, idx) => {
      b.addEventListener("click", () => activateEinkTab(b.getAttribute("data-eink-tab")));
      b.addEventListener("keydown", (ev) => {
        const nextKey = wsMq.matches ? "ArrowRight" : "ArrowDown";
        const prevKey = wsMq.matches ? "ArrowLeft" : "ArrowUp";
        if (ev.key === nextKey) { ev.preventDefault(); activateEinkTab(einkTabs[(idx + 1) % einkTabs.length].getAttribute("data-eink-tab"), true); }
        else if (ev.key === prevKey) { ev.preventDefault(); activateEinkTab(einkTabs[(idx - 1 + einkTabs.length) % einkTabs.length].getAttribute("data-eink-tab"), true); }
        else if (ev.key === "Home") { ev.preventDefault(); activateEinkTab(einkTabs[0].getAttribute("data-eink-tab"), true); }
        else if (ev.key === "End") { ev.preventDefault(); activateEinkTab(einkTabs[einkTabs.length - 1].getAttribute("data-eink-tab"), true); }
      });
    });

    // E-Ink SSH actions
    document.querySelectorAll("[data-eink-act]").forEach((b) => {
      b.addEventListener("click", async () => {
        const act = b.getAttribute("data-eink-act");
        if (act === "reboot" && !window.confirm("Reboot the Kindle now?")) return;
        try {
          await apiFetch("/device/action", { method: "POST", body: JSON.stringify({ action: act }) });
          showToast(`Sent: ${act}`);
          setTimeout(() => renderEinkDetail(), 1200);
        } catch (err) { showToast(err.message); }
      });
    });
    $("#btn-eink-push-page")?.addEventListener("click", async () => {
      const pid = $("#eink-page-select")?.value;
      if (!pid) return;
      try {
        await apiFetch("/device/action", { method: "POST", body: JSON.stringify({ action: "refresh", page_id: pid }) });
        showToast("Page pushed to Kindle");
      } catch (err) { showToast(err.message); }
    });
    $("#eink-fl-slider")?.addEventListener("input", (e) => { $("#eink-fl-val").textContent = e.target.value; });
    $("#btn-eink-fl")?.addEventListener("click", async () => {
      try {
        await apiFetch("/device/action", { method: "POST", body: JSON.stringify({ action: "frontlight", value: Number($("#eink-fl-slider").value) }) });
        showToast(`Frontlight set to ${$("#eink-fl-slider").value}`);
      } catch (err) { showToast(err.message); }
    });
    $("#eink-autostart")?.addEventListener("change", async (e) => {
      try {
        await apiFetch("/device/action", { method: "POST", body: JSON.stringify({ action: e.target.checked ? "autostart_on" : "autostart_off" }) });
        showToast(e.target.checked ? "Auto-start enabled" : "Auto-start disabled");
      } catch (err) { showToast(err.message); }
    });
    $("#btn-eink-standby-toggle")?.addEventListener("click", async () => {
      try {
        await apiFetch("/device/action", { method: "POST", body: JSON.stringify({ action: "standby_toggle" }) });
        showToast("Toggled soft standby");
        setTimeout(() => renderEinkDetail(), 1000);
      } catch (err) { showToast(err.message); }
    });
    $("#btn-eink-bs-toggle")?.addEventListener("click", async () => {
      const active = Boolean(kindleStatus?.battery_save_stage > 0);
      try {
        await apiFetch("/device/battery-save", { method: "POST", body: JSON.stringify({ enabled: !active }) });
        showToast(active ? "Exited Battery Save" : "Entered Battery Save");
        setTimeout(() => renderEinkDetail(), 800);
      } catch (err) { showToast(err.message); }
    });

    async function loadEinkLogs() {
      const pre = $("#eink-logs-pre");
      if (!pre) return;
      pre.textContent = "Fetching Kindle logs…";
      try {
        const res = await apiFetch("/device/logs?lines=40");
        pre.textContent = res.logs || res.output || "(No log output)";
      } catch (err) {
        pre.textContent = `Could not fetch logs: ${err.message}`;
      }
    }
    $("#btn-eink-load-logs")?.addEventListener("click", loadEinkLogs);
    $("#eink-set-contrast")?.addEventListener("input", (e) => {
      $("#eink-set-contrast-val").textContent = Number(e.target.value).toFixed(2);
    });
    document.querySelectorAll(".eink-gest-select").forEach((s) => {
      s.addEventListener("change", syncEinkGestureTargets);
    });

    // E-Ink Display form
    $("#eink-display-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const dev = currentAnyDevice();
      if (!dev) return;
      dev.orientation = $("#eink-set-orientation").value;
      dev.scale_factor = Number($("#eink-set-scale").value) || 1.0;
      dev.width = Number($("#eink-set-width").value) || 758;
      dev.height = Number($("#eink-set-height").value) || 1024;
      dev.theme = $("#eink-set-theme").value;
      dev.color_eink = $("#eink-set-color").checked;
      dev.page_transition = $("#eink-set-transition").value;
      config.display = Object.assign({}, config.display || {}, {
        orientation: dev.orientation,
        width: dev.width,
        height: dev.height,
        kindle_fl_intensity: Number($("#eink-set-fl").value) || 0,
        theme: dev.theme,
        contrast: Number($("#eink-set-contrast").value) || 1.15,
        padding_px: Number($("#eink-set-pad").value) || 12,
        gap_px: Number($("#eink-set-gap").value) || 10,
        dither: $("#eink-set-dither").checked,
        fast_page_flip: $("#eink-set-fast-flip").checked,
        clean_every_n_flips: Number($("#eink-set-clean-flips").value) || 0,
        page_transition: dev.page_transition,
      });
      try {
        config = await apiFetch("/config", { method: "PUT", body: JSON.stringify(config) });
        showToast("E-Ink display settings saved");
        await refreshAll();
      } catch (err) { showToast(err.message); }
    });

    // E-Ink Standby & Battery Save form
    $("#eink-standby-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      config.display = Object.assign({}, config.display || {}, {
        standby_page_id: $("#eink-set-standby-page").value || "",
        standby_wake_on_tap: $("#eink-set-standby-wake-tap").checked,
        fl_timeout_seconds: Number($("#eink-set-fl-timeout").value) || 0,
        fl_always_on_usb: $("#eink-set-fl-always-usb").checked,
      });
      config.gestures = Object.assign({}, config.gestures || {}, {
        power_double_press: $("#eink-gest-power-double").value,
        power_triple_press: $("#eink-gest-power-triple").value,
        jump_page_targets: Object.assign({}, config.gestures?.jump_page_targets || {}, {
          power_double_press: $("#eink-gest-target-power_double_press")?.value || "",
          power_triple_press: $("#eink-gest-target-power_triple_press")?.value || "",
        }),
      });
      config.battery_save = Object.assign({}, config.battery_save || {}, {
        enabled: $("#eink-set-bs-enabled").checked,
        low_threshold_percent: Number($("#eink-set-bs-low-pct").value) || 20,
        hysteresis_percent: Number($("#eink-set-bs-hyst").value) || 5,
        interval_minutes: Number($("#eink-set-bs-interval").value) || 60,
        pause_live_updates: $("#eink-set-bs-pause-live").checked,
        frontlight_override: $("#eink-set-bs-fl-override").checked,
        low_fl_intensity: Number($("#eink-set-bs-fl-level").value) || 4,
        critical_enabled: $("#eink-set-bs-crit-enabled").checked,
        critical_threshold_percent: Number($("#eink-set-bs-crit-pct").value) || 10,
        critical_wake_minutes: Number($("#eink-set-bs-crit-wake").value) || 60,
      });
      try {
        config = await apiFetch("/config", { method: "PUT", body: JSON.stringify(config) });
        showToast("Power & standby settings saved");
      } catch (err) { showToast(err.message); }
    });

    // E-Ink Touch & Hot-Corners form
    $("#eink-touch-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const targets = Object.assign({}, config.gestures?.jump_page_targets || {});
      for (const slot of ["hot_corner_tl", "hot_corner_tr", "hot_corner_bl", "hot_corner_br", "long_press"]) {
        const t = document.querySelector(`.eink-gest-target[data-for-slot="${slot}"]`);
        if (t) targets[slot] = t.value || "";
      }
      config.gestures = Object.assign({}, config.gestures || {}, {
        enabled: $("#eink-gest-enabled").checked,
        hot_corner_tl: $("#eink-gest-tl").value,
        hot_corner_tr: $("#eink-gest-tr").value,
        hot_corner_bl: $("#eink-gest-bl").value,
        hot_corner_br: $("#eink-gest-br").value,
        long_press: $("#eink-gest-long").value,
        manual_hold_minutes: Number($("#eink-gest-hold").value),
        widget_scroll_enabled: $("#eink-gest-scroll").checked,
        interactive_widgets: $("#eink-gest-interactive").checked,
        show_hot_corner_indicators: $("#eink-gest-hc-indicators").checked,
        hot_corner_icon_size_px: Number($("#eink-gest-hc-size").value) || 16,
        hot_corner_inset_px: Number($("#eink-gest-hc-inset").value) || 22,
        show_gesture_feedback: $("#eink-gest-feedback").checked,
        jump_page_targets: targets,
      });
      try {
        config = await apiFetch("/config", { method: "PUT", body: JSON.stringify(config) });
        showToast("Touch & hot-corner settings saved");
      } catch (err) { showToast(err.message); }
    });

    // E-Ink Hardware, Network & Identity form
    $("#eink-net-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const dev = currentAnyDevice();
      if (!dev) return;
      dev.name = ($("#eink-edit-name").value || "").trim() || dev.name;
      dev.url_slug = ($("#eink-edit-slug").value || "").trim().toLowerCase().replace(/[^a-z0-9_-]/g, "");
      dev.width = Number($("#eink-set-width").value) || 758;
      dev.height = Number($("#eink-set-height").value) || 1024;
      dev.scale_factor = Number($("#eink-set-scale").value) || 1.0;
      dev.color_eink = $("#eink-set-color").checked;
      dev.ip = ($("#eink-set-ip").value || "").trim();
      config.display = Object.assign({}, config.display || {}, {
        width: dev.width,
        height: dev.height,
        kindle_ip: dev.ip,
      });
      try {
        config = await apiFetch("/config", { method: "PUT", body: JSON.stringify(config) });
        showToast("E-Ink hardware & network settings saved");
        await refreshAll();
      } catch (err) { showToast(err.message); }
    });

    // Add / Enroll Device modal tabs + manual device creation
    const addTabs = Array.from(document.querySelectorAll("[data-add-tab]"));
    addTabs.forEach((b) => {
      b.addEventListener("click", () => {
        const t = b.getAttribute("data-add-tab");
        addTabs.forEach((x) => {
          const on = x.getAttribute("data-add-tab") === t;
          x.classList.toggle("active", on);
          x.setAttribute("aria-selected", String(on));
          x.setAttribute("tabindex", on ? "0" : "-1");
        });
        document.querySelectorAll("[data-add-pane]").forEach((p) => {
          p.classList.toggle("hidden", p.getAttribute("data-add-pane") !== t);
        });
      });
    });
    $("#btn-add-dev-cancel")?.addEventListener("click", () => $("#mdm-enroll-dialog").close());
    const syncManualClassFields = () => {
      const cls = $("#new-dev-class").value;
      const isEink = cls === "generic_eink" || cls === "generic_color_eink";
      $("#new-dev-ip-wrap")?.classList.toggle("hidden", !isEink);
      if (isEink) {
        $("#new-dev-w").value = "758"; $("#new-dev-h").value = "1024"; $("#new-dev-orient").value = "portrait";
      } else {
        $("#new-dev-w").value = "1920"; $("#new-dev-h").value = "1200"; $("#new-dev-orient").value = "landscape_cw";
      }
    };
    $("#new-dev-class")?.addEventListener("change", syncManualClassFields);
    $("#new-dev-hw")?.addEventListener("change", () => {
      const hw = hardwareCatalog.find((h) => h.id === $("#new-dev-hw").value);
      if (!hw) { $("#new-dev-hw-note").textContent = ""; return; }
      $("#new-dev-w").value = String(hw.width || 1920);
      $("#new-dev-h").value = String(hw.height || 1200);
      $("#new-dev-scale").value = String(hw.scale_factor || 1.0);
      $("#new-dev-orient").value = hw.orientation || (hw.height > hw.width ? "portrait" : "landscape_cw");
      if (!$("#new-dev-name").value.trim()) $("#new-dev-name").value = hw.name;
      $("#new-dev-hw-note").textContent = hw.notes || "";
      $("#new-dev-ip-wrap")?.classList.toggle("hidden", hw.kind !== "eink");
    });
    $("#apane-manual")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const cls = $("#new-dev-class").value;
      const hw = hardwareCatalog.find((h) => h.id === $("#new-dev-hw").value);
      const isEink = hw ? hw.kind === "eink" : (cls === "generic_eink" || cls === "generic_color_eink");
      const name = ($("#new-dev-name").value || "").trim() || (isEink ? "E-Ink Display" : "Tablet Kiosk");
      const slug = ($("#new-dev-slug").value || "").trim().toLowerCase().replace(/[^a-z0-9_-]/g, "");
      const baseId = (slug || name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "")) || "device";
      const existing = new Set(allDevices().map((d) => d.id));
      let id = baseId;
      let n = 2;
      while (existing.has(id)) { id = `${baseId}-${n++}`; }
      const newDev = {
        id,
        name,
        kind: isEink ? "eink" : "tablet",
        hardware_id: hw ? hw.id : cls,
        width: Number($("#new-dev-w").value) || (isEink ? 758 : 1920),
        height: Number($("#new-dev-h").value) || (isEink ? 1024 : 1200),
        orientation: $("#new-dev-orient").value || "landscape_cw",
        scale_factor: Number($("#new-dev-scale").value) || 1.0,
        color_eink: cls === "generic_color_eink" || Boolean(hw?.color_eink),
        is_eink_webview: cls === "generic_android_eink" || Boolean(hw?.is_eink_webview),
        ip: isEink ? ($("#new-dev-ip").value || "").trim() : "",
        url_slug: slug,
        theme: isEink ? (config.display?.theme || "auto") : (config.tablet_display?.theme || "ambient_dark"),
        page_transition: "instant",
        enabled: true,
        page_ids: [],
      };
      try {
        config.devices.push(newDev);
        config = await apiFetch("/config", { method: "PUT", body: JSON.stringify(config) });
        $("#mdm-enroll-dialog").close();
        $("#apane-manual").reset();
        showToast(`Added "${newDev.name}"`);
        await refreshAll();
        showDeviceDetail(newDev.id);
      } catch (err) {
        showToast(err.message);
      }
    });
    // Policy Location geocode search & browser detect
    $("#btn-pe-geo")?.addEventListener("click", async () => {
      const q = ($("#pe-geo-q")?.value || "").trim();
      const box = $("#pe-geo-res");
      if (q.length < 2 || !box) return;
      box.innerHTML = `<span class="muted" style="font-size:12px;">Searching…</span>`;
      try {
        const res = await apiFetch(`/geocode?q=${encodeURIComponent(q)}`);
        const items = res.results || [];
        box.innerHTML = items.length
          ? items.map((r, i) => `<button type="button" class="mdm-geo-item" data-geo-idx="${i}">${escapeHtml(r.name)}${r.admin1 ? `, ${escapeHtml(r.admin1)}` : ""}${r.country ? ` (${escapeHtml(r.country)})` : ""} · ${escapeHtml(r.timezone || "")}</button>`).join("")
          : `<span class="muted" style="font-size:12px;">No matching cities found.</span>`;
        box.querySelectorAll("[data-geo-idx]").forEach((btn) => {
          btn.addEventListener("click", () => {
            const r = items[Number(btn.getAttribute("data-geo-idx"))];
            if (!r) return;
            $("#pe-loc-name").value = r.name || "";
            $("#pe-loc-lat").value = String(Number(r.latitude).toFixed(4));
            $("#pe-loc-lon").value = String(Number(r.longitude).toFixed(4));
            if (r.timezone) $("#pe-loc-tz").value = r.timezone;
            box.innerHTML = "";
            $("#pol-dirty-pill").classList.remove("hidden");
          });
        });
      } catch (err) {
        box.innerHTML = `<span class="muted" style="font-size:12px;">${escapeHtml(err.message)}</span>`;
      }
    });
    $("#btn-pe-detect-loc")?.addEventListener("click", () => {
      if (!navigator.geolocation) { showToast("Geolocation not supported by browser"); return; }
      navigator.geolocation.getCurrentPosition(async (pos) => {
        const lat = Number(pos.coords.latitude.toFixed(4));
        const lon = Number(pos.coords.longitude.toFixed(4));
        $("#pe-loc-lat").value = String(lat);
        $("#pe-loc-lon").value = String(lon);
        try {
          const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
          if (tz) $("#pe-loc-tz").value = tz;
        } catch {}
        try {
          const rev = await apiFetch(`/reverse-geocode?lat=${lat}&lon=${lon}`);
          if (rev.name) $("#pe-loc-name").value = rev.name;
        } catch {}
        $("#pol-dirty-pill").classList.remove("hidden");
        showToast("Location detected");
      }, () => showToast("Location permission denied"));
    });

    initHelpTooltips();
  }

  // ==================== NATIVE CORE SETTINGS MODAL ON /MDM/ ====================
  let msHuePairAbort = false;

  function renderMsHueBridges() {
    const list = $("#ms-hue-list");
    if (!list) return;
    const bridges = config?.philips_hue?.bridges || [];
    list.innerHTML = bridges.length
      ? bridges.map((b) => `
          <div class="mdm-eff-row">
            <div>
              <strong>${escapeHtml(b.name || "Hue Bridge")}</strong>
              <span class="muted" style="font-size:12px;margin-left:6px;">${escapeHtml(b.ip)}</span>
            </div>
            <div class="mdm-btn-row">
              <button type="button" class="btn btn-secondary btn-sm" data-ms-hue-test="${escapeHtml(b.id)}">Test</button>
              <button type="button" class="btn btn-danger btn-sm" data-ms-hue-del="${escapeHtml(b.id)}">Remove</button>
            </div>
          </div>`).join("")
      : `<div class="muted" style="font-size:12px;">No Philips Hue Bridges paired yet.</div>`;
    list.querySelectorAll("[data-ms-hue-test]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const b = (config?.philips_hue?.bridges || []).find((x) => x.id === btn.getAttribute("data-ms-hue-test"));
        if (!b) return;
        try {
          const r = await apiFetch("/hue/test", { method: "POST", body: JSON.stringify({ ip: b.ip, app_key: b.app_key }) });
          showToast(r.ok ? `Connected to ${b.name || b.ip}` : (r.error || "Connection failed"));
        } catch (err) { showToast(err.message); }
      });
    });
    list.querySelectorAll("[data-ms-hue-del]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = btn.getAttribute("data-ms-hue-del");
        if (!window.confirm("Remove this Hue Bridge?")) return;
        config.philips_hue.bridges = (config.philips_hue.bridges || []).filter((x) => x.id !== id);
        try {
          config = await apiFetch("/config", { method: "PUT", body: JSON.stringify(config) });
          renderMsHueBridges();
          showToast("Hue Bridge removed");
        } catch (err) { showToast(err.message); }
      });
    });
  }

  async function loadMsBackupInfo() {
    try {
      const inv = await apiFetch("/backup/inventory");
      const c = inv.counts || inv || {};
      const totalPages = (c.eink_pages || 0) + (c.tablet_pages || 0);
      const env = inv.environment === "ha_addon" ? "Home Assistant Add-on" : "Standalone";
      if ($("#ms-bk-inv")) {
        $("#ms-bk-inv").textContent = `Environment: ${env} · Devices: ${c.devices || 0} · Pages: ${totalPages} · Photos: ${c.photos || 0} · Videos: ${c.videos || 0}`;
      }
    } catch {}
    try {
      const sn = await apiFetch("/backup/snapshots");
      const list = sn.snapshots || [];
      const wrap = $("#ms-bk-snaps");
      if (wrap) {
        wrap.innerHTML = list.length
          ? list.slice(0, 8).map((s) => `
              <div class="mdm-eff-row">
                <span style="font-size:12px;"><strong>${escapeHtml(s.name)}</strong></span>
                <button type="button" class="btn btn-secondary btn-sm" data-ms-snap-restore="${escapeHtml(s.name)}">Restore</button>
              </div>`).join("")
          : `<div class="muted" style="font-size:12px;">No local snapshots yet.</div>`;
        wrap.querySelectorAll("[data-ms-snap-restore]").forEach((btn) => {
          btn.addEventListener("click", async () => {
            const name = btn.getAttribute("data-ms-snap-restore");
            if (!window.confirm(`Restore snapshot "${name}"?`)) return;
            try {
              await apiFetch(`/backup/snapshots/${encodeURIComponent(name)}/restore`, { method: "POST" });
              showToast("Snapshot restored");
              await refreshAll();
              openMdmSettingsModal("backup");
            } catch (err) { showToast(err.message); }
          });
        });
      }
    } catch {}
  }

  function openMdmSettingsModal(tab = "ha") {
    const dlg = $("#mdm-settings-dialog");
    if (!dlg || !config) return;
    const ha = config.home_assistant || {};
    $("#ms-ha-url").value = ha.url || "http://homeassistant.local:8123";
    $("#ms-ha-token").value = ha.token || "";
    $("#ms-ha-poll").value = String(ha.live_refresh_seconds ?? 60);
    $("#ms-ha-status").textContent = ha.token ? "Token saved" : "Not configured";

    if ($("#ms-hue-poll")) $("#ms-hue-poll").value = String(config.philips_hue?.live_refresh_seconds ?? 60);
    renderMsHueBridges();

    const ai = config.ai || {};
    $("#ms-ai-en").checked = ai.enabled !== false;
    $("#ms-ai-prov").value = ai.provider || "gemini";
    $("#ms-ai-burl").value = ai.base_url || "";
    $("#ms-ai-burl-wrap").classList.toggle("hidden", ($("#ms-ai-prov").value !== "openai_compatible"));
    $("#ms-ai-key").value = ai.api_key || "";
    $("#ms-ai-model").value = ai.text_model || "gemini-3.5-flash-lite";
    $("#ms-ai-img-model").value = ai.image_model || "svg-free-tier";
    $("#ms-ai-status").textContent = ai.api_key ? "API key saved" : "Not configured";

    document.querySelectorAll("[data-ms-tab]").forEach((b) => {
      const on = b.getAttribute("data-ms-tab") === tab;
      b.classList.toggle("active", on);
      b.setAttribute("aria-selected", String(on));
    });
    document.querySelectorAll("[data-ms-pane]").forEach((p) => {
      p.classList.toggle("hidden", p.getAttribute("data-ms-pane") !== tab);
    });
    if (tab === "backup") loadMsBackupInfo();
    if (!dlg.open) dlg.showModal();
  }

  function wireMdmSettingsModal() {
    $("#btn-ms-close")?.addEventListener("click", () => {
      msHuePairAbort = true;
      $("#mdm-settings-dialog")?.close();
    });
    document.querySelectorAll("[data-ms-tab]").forEach((b) => {
      b.addEventListener("click", () => {
        const t = b.getAttribute("data-ms-tab");
        document.querySelectorAll("[data-ms-tab]").forEach((x) => {
          const on = x === b;
          x.classList.toggle("active", on);
          x.setAttribute("aria-selected", String(on));
        });
        document.querySelectorAll("[data-ms-pane]").forEach((p) => {
          p.classList.toggle("hidden", p.getAttribute("data-ms-pane") !== t);
        });
        if (t === "backup") loadMsBackupInfo();
      });
    });

    // Home Assistant save & test
    $("#ms-ha-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      config.home_assistant = Object.assign({}, config.home_assistant || {}, {
        url: $("#ms-ha-url").value.trim(),
        token: $("#ms-ha-token").value.trim(),
        live_refresh_seconds: Number($("#ms-ha-poll").value || 0),
      });
      try {
        config = await apiFetch("/config", { method: "PUT", body: JSON.stringify(config) });
        showToast("Home Assistant settings saved");
      } catch (err) { showToast(err.message); }
    });
    $("#btn-ms-ha-test")?.addEventListener("click", async () => {
      $("#ms-ha-status").textContent = "Testing…";
      try {
        const r = await apiFetch("/ha/test", {
          method: "POST",
          body: JSON.stringify({ url: $("#ms-ha-url").value.trim(), token: $("#ms-ha-token").value.trim() }),
        });
        $("#ms-ha-status").textContent = r.ok ? `Connected · ${r.total || 0} entities` : (r.error || "Failed");
      } catch (err) { $("#ms-ha-status").textContent = err.message; }
    });

    // Hue pairing & poll save
    $("#btn-ms-hue-cancel")?.addEventListener("click", () => { msHuePairAbort = true; });
    $("#btn-ms-hue-pair")?.addEventListener("click", async () => {
      const ip = ($("#ms-hue-ip")?.value || "").trim();
      const name = ($("#ms-hue-name")?.value || "").trim() || "Hue Bridge";
      if (!ip) { showToast("Enter Bridge IP first"); return; }
      msHuePairAbort = false;
      $("#btn-ms-hue-cancel").classList.remove("hidden");
      $("#btn-ms-hue-pair").disabled = true;
      for (let left = 30; left > 0 && !msHuePairAbort; left -= 2) {
        $("#ms-hue-pair-status").textContent = `Press the link button on your Hue Bridge… (${left}s)`;
        try {
          const r = await apiFetch("/hue/pair", { method: "POST", body: JSON.stringify({ ip, device_name: "clere" }) });
          if (r.ok && r.app_key) {
            config.philips_hue = config.philips_hue || { bridges: [], live_refresh_seconds: 60 };
            config.philips_hue.bridges = (config.philips_hue.bridges || []).filter((b) => b.ip !== ip);
            config.philips_hue.bridges.push({ id: `hue-${Date.now()}`, name, ip, app_key: r.app_key });
            config = await apiFetch("/config", { method: "PUT", body: JSON.stringify(config) });
            renderMsHueBridges();
            $("#ms-hue-pair-status").textContent = `Paired ${name} (${ip})!`;
            showToast("Philips Hue Bridge paired");
            break;
          }
        } catch {}
        await new Promise((res) => setTimeout(res, 2000));
      }
      $("#btn-ms-hue-cancel").classList.add("hidden");
      $("#btn-ms-hue-pair").disabled = false;
    });
    $("#ms-hue-poll-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      config.philips_hue = Object.assign({}, config.philips_hue || { bridges: [] }, {
        live_refresh_seconds: Number($("#ms-hue-poll").value || 0),
      });
      try {
        config = await apiFetch("/config", { method: "PUT", body: JSON.stringify(config) });
        showToast("Hue polling saved");
      } catch (err) { showToast(err.message); }
    });

    // AI save, refresh models, test
    $("#ms-ai-prov")?.addEventListener("change", () => {
      $("#ms-ai-burl-wrap").classList.toggle("hidden", $("#ms-ai-prov").value !== "openai_compatible");
    });
    $("#ms-ai-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      config.ai = Object.assign({}, config.ai || {}, {
        enabled: $("#ms-ai-en").checked,
        provider: $("#ms-ai-prov").value,
        base_url: $("#ms-ai-burl").value.trim(),
        api_key: $("#ms-ai-key").value.trim(),
        text_model: $("#ms-ai-model").value.trim(),
        image_model: $("#ms-ai-img-model").value,
      });
      try {
        config = await apiFetch("/config", { method: "PUT", body: JSON.stringify(config) });
        showToast("AI settings saved");
      } catch (err) { showToast(err.message); }
    });
    $("#btn-ms-ai-models")?.addEventListener("click", async () => {
      try {
        const r = await apiFetch("/ai/models", {
          method: "POST",
          body: JSON.stringify({ provider: $("#ms-ai-prov").value, api_key: $("#ms-ai-key").value.trim(), base_url: $("#ms-ai-burl").value.trim() }),
        });
        const list = r.models || [];
        $("#ms-ai-models-list").innerHTML = list.map((m) => `<option value="${escapeHtml(m.id || m)}"></option>`).join("");
        showToast(`Loaded ${list.length} models`);
      } catch (err) { showToast(err.message); }
    });
    $("#btn-ms-ai-test")?.addEventListener("click", async () => {
      $("#ms-ai-status").textContent = "Testing…";
      try {
        const r = await apiFetch("/ai/test", {
          method: "POST",
          body: JSON.stringify({
            provider: $("#ms-ai-prov").value,
            api_key: $("#ms-ai-key").value.trim(),
            base_url: $("#ms-ai-burl").value.trim(),
            text_model: $("#ms-ai-model").value.trim(),
          }),
        });
        $("#ms-ai-status").textContent = r.ok ? `Connected (${r.model || "OK"})` : (r.error || "Failed");
      } catch (err) { $("#ms-ai-status").textContent = err.message; }
    });

    // Backup export & restore
    $("#btn-ms-bk-export")?.addEventListener("click", async () => {
      const fmt = $("#ms-bk-fmt").value;
      const body = {
        format: fmt,
        include_photos: $("#ms-bk-photos").checked,
        include_videos: $("#ms-bk-videos").checked,
        scrub_secrets: $("#ms-bk-scrub").checked,
        passphrase: $("#ms-bk-pass").value || "",
      };
      try {
        const resp = await fetch(`${APP_BASE}/api/backup/export`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const blob = await resp.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = fmt === "json" ? "clere-config.json" : "clere-backup.zip";
        document.body.appendChild(a);
        a.click();
        a.remove();
        URL.revokeObjectURL(url);
        showToast("Backup downloaded");
      } catch (err) { showToast(err.message); }
    });
    $("#ms-bk-file")?.addEventListener("change", (e) => {
      const f = e.target.files?.[0];
      if ($("#ms-bk-file-name")) $("#ms-bk-file-name").textContent = f ? f.name : "No file selected";
    });
    $("#btn-ms-bk-restore")?.addEventListener("click", async () => {
      const file = $("#ms-bk-file")?.files?.[0];
      if (!file) { showToast("Choose a backup file first"); return; }
      if (!window.confirm(`Restore backup "${file.name}"? A safety snapshot will be saved first.`)) return;
      const fd = new FormData();
      fd.append("file", file);
      fd.append("passphrase", $("#ms-bk-rpass")?.value || "");
      fd.append("restore_config", "true");
      fd.append("restore_photos", "true");
      fd.append("restore_videos", "true");
      try {
        await apiFetch("/backup/restore", { method: "POST", body: fd });
        showToast("Backup restored");
        await refreshAll();
        loadMsBackupInfo();
      } catch (err) { showToast(err.message); }
    });
  }

  // ==================== BULK PAGE ASSIGNMENT & EFFECTIVE POLICY VIEWER ====================
  function openBulkPagesDialog(kind, mode) {
    const selIds = Array.from(kind === "eink" ? pgEinkSelectedIds : pgTabSelectedIds);
    if (!selIds.length) { showToast("Select at least one page first"); return; }
    bulkPagesCtx = { kind, mode, pageIds: selIds };
    const isPol = mode === "policies";
    $("#mdm-bulk-pages-title").textContent = isPol
      ? `Assign ${selIds.length} Page${selIds.length === 1 ? "" : "s"} to Policies`
      : `Assign ${selIds.length} Page${selIds.length === 1 ? "" : "s"} to ${kind === "eink" ? "E-Ink Displays" : "Tablets"}`;
    $("#mdm-bulk-pg-desc").textContent = `Choose which ${isPol ? `${kind === "eink" ? "E-Ink" : "Tablet"} policies` : `${kind === "eink" ? "E-Ink displays" : "tablets"}`} should include or exclude the ${selIds.length} selected page${selIds.length === 1 ? "" : "s"}.`;
    $("#mdm-bulk-pg-op").value = "add";

    const listWrap = $("#mdm-bulk-pg-targets");
    if (isPol) {
      const pols = (policiesData.policies || []).filter((p) => (p.target || "tablet") === kind);
      listWrap.innerHTML = pols.length
        ? pols.map((p) => `
            <label class="mdm-eff-row" style="cursor:pointer;">
              <span class="mdm-inline">
                <input type="checkbox" data-bulk-tgt="${escapeHtml(p.id)}">
                <strong>${escapeHtml(p.name)}</strong>
              </span>
              <span class="muted" style="font-size:11.5px;">${(p.page_ids || []).length} pages</span>
            </label>`).join("")
        : `<div class="muted" style="font-size:12px;">No ${kind === "eink" ? "E-Ink" : "Tablet"} policies created yet.</div>`;
    } else {
      const devs = kind === "eink" ? einkDevices() : tabletDevices();
      listWrap.innerHTML = devs.length
        ? devs.map((d) => `
            <label class="mdm-eff-row" style="cursor:pointer;">
              <span class="mdm-inline">
                <input type="checkbox" data-bulk-tgt="${escapeHtml(d.id)}">
                <strong>${escapeHtml(d.name)}</strong>
              </span>
              <span class="muted" style="font-size:11.5px;">${(d.page_ids || []).length} direct pages</span>
            </label>`).join("")
        : `<div class="muted" style="font-size:12px;">No ${kind === "eink" ? "E-Ink displays" : "tablets"} configured.</div>`;
    }
    $("#mdm-bulk-pages-dialog")?.showModal();
  }

  async function handleBulkPagesSubmit(e) {
    e.preventDefault();
    if (!bulkPagesCtx) return;
    const { kind, mode, pageIds } = bulkPagesCtx;
    const op = $("#mdm-bulk-pg-op")?.value || "add";
    const targetIds = Array.from(document.querySelectorAll("[data-bulk-tgt]:checked")).map((c) => c.getAttribute("data-bulk-tgt"));
    if (!targetIds.length) { showToast("Select at least one target"); return; }

    $("#btn-bulk-pg-confirm").disabled = true;
    try {
      if (mode === "policies") {
        for (const pid of targetIds) {
          const pol = (policiesData.policies || []).find((p) => p.id === pid);
          if (!pol) continue;
          const nextPages = new Set(pol.page_ids || []);
          pageIds.forEach((id) => { if (op === "add") nextPages.add(id); else nextPages.delete(id); });
          const nextSecs = new Set(pol.managed_sections || []);
          if (op === "add") nextSecs.add("pages");
          const updated = Object.assign({}, pol, {
            managed_sections: Array.from(nextSecs),
            page_ids: Array.from(nextPages),
          });
          await apiFetch(`/tablet/policies/${encodeURIComponent(pid)}`, { method: "PUT", body: JSON.stringify(updated) });
        }
      } else if (kind === "tablet") {
        for (const did of targetIds) {
          const dev = tabletDevices().find((d) => d.id === did);
          if (!dev) continue;
          const nextPages = new Set(dev.page_ids || []);
          pageIds.forEach((id) => { if (op === "add") nextPages.add(id); else nextPages.delete(id); });
          await apiFetch(`/tablet/${encodeURIComponent(did)}/pages`, {
            method: "PUT",
            body: JSON.stringify({ page_ids: Array.from(nextPages), reload: true }),
          });
        }
      } else {
        for (const did of targetIds) {
          const dev = einkDevices().find((d) => d.id === did);
          if (!dev) continue;
          const nextPages = new Set(dev.page_ids || []);
          pageIds.forEach((id) => { if (op === "add") nextPages.add(id); else nextPages.delete(id); });
          dev.page_ids = Array.from(nextPages);
        }
        config = await apiFetch("/config", { method: "PUT", body: JSON.stringify(config) });
      }
      $("#mdm-bulk-pages-dialog")?.close();
      if (kind === "eink") pgEinkSelectedIds.clear();
      else pgTabSelectedIds.clear();
      showToast(`Updated ${targetIds.length} ${mode === "policies" ? "polic" + (targetIds.length === 1 ? "y" : "ies") : "device" + (targetIds.length === 1 ? "" : "s")}`);
      await refreshAll();
    } catch (err) {
      showToast(err.message);
    } finally {
      $("#btn-bulk-pg-confirm").disabled = false;
    }
  }

  async function openEffectivePolicyModal(dev) {
    const dlg = $("#mdm-effective-dialog");
    const body = $("#mdm-effective-body");
    if (!dlg || !body || !dev) return;

    $("#mdm-effective-title").textContent = `Effective Policy · ${dev.name}`;
    $("#mdm-effective-sub").textContent = "Loading effective configuration…";
    body.innerHTML = `<div class="muted" style="padding:12px;">Resolving per-setting precedence…</div>`;
    dlg.showModal();

    let data;
    try {
      data = await apiFetch(`/tablet/${encodeURIComponent(dev.id)}/effective-policy`);
    } catch (err) {
      body.innerHTML = `<div class="muted" style="padding:12px;">Failed to load effective policy: ${escapeHtml(err.message)}</div>`;
      return;
    }

    const assigned = data.assigned_policies || [];
    const conflicts = data.conflicts || [];
    const fs = data.field_sources || {};
    $("#mdm-effective-sub").textContent = `${assigned.length} assigned polic${assigned.length === 1 ? "y" : "ies"}${conflicts.length ? ` · ${conflicts.length} override${conflicts.length === 1 ? "" : "s"}` : ""} · Read-only`;

    const fmtVal = (v, type = "text") => {
      if (v === null || v === undefined || v === "") return "—";
      if (typeof v === "boolean") return v ? "On" : "Off";
      if (type === "hour") return `${v}:00`;
      if (type === "sec") return `${v} sec`;
      if (type === "min") return `${v} min`;
      if (type === "px") return `${v} px`;
      if (type === "pct") return `${v}%`;
      if (type === "fl") return `${v} / 24`;
      return String(v);
    };

    const renderFieldRow = (label, fieldKey, fmtType = "text", defaultTag = "Default") => {
      const info = fs[fieldKey];
      if (!info) return "";
      const isPol = info.source_type === "policy";
      const srcBadge = isPol
        ? `<button type="button" class="mdm-pill accent" style="cursor:pointer;" data-eff-edit-pol="${escapeHtml(info.policy_id)}" title="Edit ${escapeHtml(info.policy_name)}">#${info.priority} ${escapeHtml(info.policy_name)}</button>`
        : `<span class="mdm-pill">${escapeHtml(defaultTag)}</span>`;
      const conflictBadges = (info.overridden || []).map((ov) =>
        `<span class="mdm-conflict-pill" title="${escapeHtml(info.policy_name)} (#${info.priority}) overrides ${escapeHtml(ov.policy_name)} (#${ov.priority})">Overrides #${ov.priority} ${escapeHtml(ov.policy_name)}: ${escapeHtml(fmtVal(ov.value, fmtType))}</span>`
      ).join("");
      return `
        <div class="mdm-eff-item">
          <span class="mdm-eff-item-label">${escapeHtml(label)}</span>
          <span class="mdm-eff-item-val">${escapeHtml(fmtVal(info.value, fmtType))}</span>
          <div class="mdm-eff-item-src">${srcBadge}${conflictBadges}</div>
        </div>`;
    };

    const groups = [
      {
        title: "Location & Timezone",
        fields: [
          ["Location", "location_name"],
          ["Timezone", "timezone"],
          ["Units", "units"],
          ["Latitude", "latitude"],
          ["Longitude", "longitude"],
        ],
      },
    ];

    if (dev.kind === "tablet") {
      groups.push(
        {
          title: "Quiet Behavior & Brightness",
          fields: [
            ["Quiet Action", "quiet_mode"],
            ["Quiet Start", "quiet_start_hour", "hour"],
            ["Quiet End", "quiet_end_hour", "hour"],
            ["Quiet Brightness", "quiet_brightness"],
            ["Day Brightness", "day_brightness"],
            ["Auto Brightness", "auto_brightness"],
            ["Auto Screen Off", "auto_screen_off_enabled"],
            ["Idle Screen-Off Timeout", "auto_screen_off_seconds", "sec"],
          ],
        },
        {
          title: "Display, Layout & Theme",
          fields: [
            ["Orientation", "tablet_orientation"],
            ["Default Theme", "tablet_theme"],
            ["Idle Return", "tablet_idle_return_seconds", "sec"],
            ["Canvas Padding", "tablet_padding_px", "px"],
            ["Widget Gap", "tablet_gap_px", "px"],
            ["Reduced-Motion Mode", "tablet_is_eink_webview"],
          ],
        },
        {
          title: "Motion Wake",
          fields: [
            ["Motion Wake", "motion_wake_enabled"],
            ["Sensitivity", "motion_sensitivity"],
            ["Auto-Sleep Timeout", "motion_timeout_seconds", "sec"],
            ["Wake in Quiet Hours", "motion_wake_in_quiet_hours"],
          ],
        },
        {
          title: "Hardware Guardrails & PIN",
          fields: [
            ["Lock Task Mode", "lock_task_enabled"],
            ["Orientation Lock", "orientation_lock"],
            ["Lock Volume Keys", "disallow_volume_keys"],
            ["Block USB Transfer", "disallow_usb_file_transfer"],
            ["Block Factory Reset", "disallow_factory_reset"],
            ["Block External Storage", "disallow_mount_physical_media"],
            ["Admin PIN", "kiosk_pin"],
          ],
        },
        {
          title: "Scheduled Reboot",
          fields: [
            ["Schedule", "reboot_schedule"],
            ["Reboot Hour", "reboot_hour", "hour"],
            ["Weekday (0=Mon…6=Sun)", "reboot_weekday"],
          ],
        }
      );
    } else {
      groups.push(
        {
          title: "Refresh Schedule & Quiet Hours",
          fields: [
            ["Refresh Interval", "schedule_interval_minutes", "min"],
            ["Multi-Page Mode", "schedule_mode"],
            ["Overnight Slowdown", "quiet_hours_enabled"],
            ["Quiet Start", "quiet_start_hour", "hour"],
            ["Quiet End", "quiet_end_hour", "hour"],
            ["Quiet Interval", "quiet_interval_minutes", "min"],
            ["Quiet Frontlight", "quiet_fl_intensity", "fl"],
            ["Auto-Dim Frontlight", "quiet_fl_override"],
          ],
        },
        {
          title: "E-Ink Display & Orientation",
          fields: [
            ["Orientation", "eink_orientation"],
            ["Theme", "eink_theme"],
            ["Daytime Frontlight", "eink_frontlight", "fl"],
            ["Grayscale Contrast", "eink_contrast"],
            ["1-Bit Dithering", "eink_dither"],
            ["Partial Refresh", "eink_fast_page_flip"],
            ["Clean Every N Flips", "eink_clean_every_n_flips"],
            ["Page Transition", "eink_page_transition"],
          ],
        },
        {
          title: "Power, Standby & Battery Save",
          fields: [
            ["Standby Screen", "eink_standby_page_id"],
            ["Wake on Tap", "eink_standby_wake_on_tap"],
            ["Frontlight Timeout", "eink_fl_timeout_seconds", "sec"],
            ["Always On via USB", "eink_fl_always_on_usb"],
            ["Battery Save", "eink_bs_enabled"],
            ["Low Battery Threshold", "eink_bs_low_pct", "pct"],
            ["Critical Threshold", "eink_bs_crit_pct", "pct"],
          ],
        },
        {
          title: "Touch & Hot-Corners",
          fields: [
            ["Touch Controls", "eink_gest_enabled"],
            ["Top-Left", "eink_hot_corner_tl"],
            ["Top-Right", "eink_hot_corner_tr"],
            ["Bottom-Left", "eink_hot_corner_bl"],
            ["Bottom-Right", "eink_hot_corner_br"],
            ["Long-Press", "eink_long_press"],
            ["Page Hold", "eink_manual_hold_minutes", "min"],
          ],
        }
      );
    }

    const htmlParts = groups.map((g, gIdx) => {
      const defTag = gIdx === 0 ? "Global Default" : (dev.kind === "tablet" ? "Tablet Default" : "E-Ink Default");
      return `
      <div class="mdm-eff-sec">
        <div class="mdm-eff-sec-head"><strong style="font-size:13px;">${escapeHtml(g.title)}</strong></div>
        <div class="mdm-eff-table">
          ${g.fields.map(([lbl, key, fmt]) => renderFieldRow(lbl, key, fmt, defTag)).join("")}
        </div>
      </div>`;
    });

    // Additive union: Allowed Apps (tablet only)
    if (dev.kind === "tablet") {
      const pkgs = data.allowed_packages || [];
      htmlParts.push(`
        <div class="mdm-eff-sec">
          <div class="mdm-eff-sec-head">
            <strong style="font-size:13px;">Allowed Lock-Task Apps</strong>
            <span class="mdm-pill">Additive union</span>
          </div>
          <div class="mdm-eff-table">
            ${pkgs.length
              ? pkgs.map((p) => `
                  <div class="mdm-eff-item">
                    <span class="mdm-eff-item-val" style="grid-column:1/3;">${escapeHtml(p.package)}</span>
                    <div class="mdm-eff-item-src">${(p.policies || []).map((nm) => `<span class="mdm-pill accent">${escapeHtml(nm)}</span>`).join("")}</div>
                  </div>`).join("")
              : `<div class="mdm-eff-item"><span class="muted">None (Clere Kiosk only)</span></div>`}
          </div>
        </div>`);
    }

    // Additive union: Assigned Pages
    const pgs = data.pages || [];
    htmlParts.push(`
      <div class="mdm-eff-sec">
        <div class="mdm-eff-sec-head">
          <strong style="font-size:13px;">Assigned Pages</strong>
          <span class="mdm-pill">Additive union</span>
        </div>
        <div class="mdm-eff-table">
          ${pgs.length
            ? pgs.map((pg) => `
                <div class="mdm-eff-item">
                  <span class="mdm-eff-item-val" style="grid-column:1/3;">${escapeHtml(pg.name)}</span>
                  <div class="mdm-eff-item-src">${(pg.sources || []).map((nm) => `<span class="mdm-pill ${nm === "Direct" ? "" : "accent"}">${escapeHtml(nm)}</span>`).join("")}</div>
                </div>`).join("")
            : `<div class="mdm-eff-item"><span class="muted">All enabled ${dev.kind === "tablet" ? "tablet" : "E-Ink"} pages</span></div>`}
        </div>
      </div>`);

    body.innerHTML = htmlParts.join("");
    body.querySelectorAll("[data-eff-edit-pol]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const pid = btn.getAttribute("data-eff-edit-pol");
        dlg.close();
        activeNav = "policies";
        showSectionShell("policies");
        openPolicyEditor(pid);
      });
    });
  }

  function activateMdm(opts = {}) {
    mdmActive = true;
    if (!mdmWired) {
      mdmWired = true;
      wireUi();
    }
    if (opts.deviceId !== undefined) {
      selectedDeviceId = opts.deviceId || "";
    }
    const targetSection = opts.section || new URLSearchParams(window.location.search).get("section");
    return refreshAll().then(() => {
      if (!mdmActive) return;
      if (targetSection && ["devices", "policies", "pages", "apps"].includes(targetSection)) {
        switchNav(targetSection);
      } else if (selectedDeviceId && currentAnyDevice()) {
        showDeviceDetail(selectedDeviceId);
      } else {
        showFleetList();
      }
    });
  }

  function deactivateMdm() {
    mdmActive = false;
    try {
      const dlg = $("#mdm-remote-dialog");
      if (dlg?.open) dlg.close();
    } catch {}
  }

  window.ClereMDM = {
    activate: activateMdm,
    deactivate: deactivateMdm,
    refreshAll,
  };

  if (window.ClereShell?.isDevicesActive?.() || /\/(?:devices|mdm)\/?$/.test(window.location.pathname)) {
    const sp = new URLSearchParams(window.location.search);
    activateMdm({
      deviceId: sp.get("device") || "",
      section: sp.get("section") || undefined,
    });
  }
})();
