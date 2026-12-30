(() => {
  "use strict";

  const ROOT_BASE = (() => {
    try {
      const u = new URL(document.baseURI || window.location.href);
      return (u.origin + u.pathname).replace(/\/(?:devices|mdm)\/?$/, "").replace(/\/+$/, "");
    } catch {
      return "";
    }
  })();
  const API_BASE = `${ROOT_BASE}/api`;
  const UI_PREFS_KEY = "kindle_studio_ui_prefs_v1";
  const COLS = 12;
  const ROWS = 16;

  function loadUiPrefs() {
    try {
      return JSON.parse(localStorage.getItem(UI_PREFS_KEY) || "{}") || {};
    } catch {
      return {};
    }
  }

  function saveUiPrefs(patch) {
    try {
      const next = { ...loadUiPrefs(), ...patch };
      localStorage.setItem(UI_PREFS_KEY, JSON.stringify(next));
    } catch {
      // ignore storage quota/privacy errors
    }
  }

  const initialPrefs = loadUiPrefs();
  let config = null;
  let activeDevice = initialPrefs.activeDevice === "tablet" ? "tablet" : "kindle";
  let activeDeviceId = initialPrefs.activeDeviceId || null;
  let modalDeviceId = null;
  let activePageId = initialPrefs.activePageId || null;
  let selectedWidgetId = null;
  let viewMode = "edit"; // Always Designer mode (Live E-Ink view lives at ./eink/)
  let pageSettingsSection = ["general", "background", "status_bar"].includes(initialPrefs.pageSettingsSection)
    ? initialPrefs.pageSettingsSection
    : "general";
  let widgetInspectorSection = ["content", "layout", "appearance"].includes(initialPrefs.widgetInspectorSection)
    ? initialPrefs.widgetInspectorSection
    : "content";
  const lastBgKindByPage = new Map();
  let previewTheme = ["auto", "light", "dark"].includes(initialPrefs.previewTheme) ? initialPrefs.previewTheme : "auto";
  let dirty = false;
  let needsPngRender = true;
  let htmlRefreshTimer = null;
  let pngRenderInFlight = false;
  let saveInFlight = false;
  let saveQueued = false;

  // Undo / Redo & Widget Clipboard state
  const MAX_HISTORY = 50;
  let undoStack = [];
  let redoStack = [];
  let lastCommittedJson = null;
  let copiedWidget = null;

  // Hover & focus help tooltips (popover="hint" + interestfor + conditional polyfills)
  let _helpTipSeq = 0;
  const _supportsAnchorArea = typeof CSS !== "undefined" && CSS.supports("position-area: block-start");

  function helpTipHtml(text, label = "More info") {
    const cleanText = String(text || "").trim();
    if (!cleanText) return "";
    return `<span class="help-tip-slot" data-help="${escapeAttr(cleanText)}" data-help-label="${escapeAttr(label)}"></span>`;
  }

  function _positionFallbackPopover(pop, trigger) {
    if (_supportsAnchorArea || !trigger || !pop) return;
    const rect = trigger.getBoundingClientRect();
    pop.style.position = "fixed";
    pop.style.inset = "auto";
    pop.style.margin = "0";
    // Place above trigger by default, flip below if near top of viewport
    const pw = Math.min(260, window.innerWidth - 16);
    const left = Math.max(8, Math.min(window.innerWidth - pw - 8, rect.left + rect.width / 2 - pw / 2));
    pop.style.left = `${Math.round(left)}px`;
    const estH = pop.offsetHeight || 64;
    if (rect.top - estH - 10 >= 8) {
      pop.style.top = `${Math.round(rect.top - estH - 8)}px`;
    } else {
      pop.style.top = `${Math.round(rect.bottom + 8)}px`;
    }
  }

  function upgradeHelpTooltips(root = document) {
    const slots = root.querySelectorAll("[data-help]");
    slots.forEach((slot) => {
      const text = (slot.getAttribute("data-help") || "").trim();
      if (!text) return;
      const label = (slot.getAttribute("data-help-label") || "More information").trim();
      const id = `htip-${++_helpTipSeq}`;

      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "help-tip";
      btn.setAttribute("interestfor", id);
      btn.setAttribute("aria-label", `Help: ${label}`);
      btn.setAttribute("aria-describedby", id);
      btn.innerHTML = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>`;
      // Hover & focus only: prevent clicks inside <label> from toggling checkboxes
      btn.addEventListener("click", (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
      });

      const pop = document.createElement("div");
      pop.id = id;
      pop.className = "help-popover";
      pop.setAttribute("popover", "hint");
      pop.setAttribute("role", "tooltip");
      pop.textContent = text;

      slot.replaceWith(btn, pop);
    });
  }

  function initHelpTooltipInfra() {
    upgradeHelpTooltips(document);

    // Ensure single-open behavior & fallback positioning for browsers without popover="hint" or anchor positioning
    document.addEventListener("beforetoggle", (ev) => {
      const target = ev.target;
      if (!target || !target.classList || !target.classList.contains("help-popover")) return;
      if (ev.newState === "open") {
        document.querySelectorAll(".help-popover:popover-open").forEach((other) => {
          if (other !== target && typeof other.hidePopover === "function") {
            try { other.hidePopover(); } catch {}
          }
        });
        if (!_supportsAnchorArea) {
          const trig = document.querySelector(`[interestfor="${CSS.escape(target.id)}"]`);
          requestAnimationFrame(() => _positionFallbackPopover(target, trig));
        }
      }
    }, true);

    // Conditionally load polyfills only when native browser support is missing
    if (!Object.hasOwn(HTMLElement.prototype, "popover")) {
      import("https://unpkg.com/@oddbird/popover-polyfill@latest/dist/popover.min.js").catch(() => {});
    }
    if (!("interestForElement" in HTMLButtonElement.prototype)) {
      import("https://unpkg.com/interestfor@latest").catch(() => {});
    }
  }

  function updateUndoButtons() {
    const u = $("#btn-undo");
    const r = $("#btn-redo");
    if (u) u.disabled = undoStack.length === 0;
    if (r) r.disabled = redoStack.length === 0;
  }

  function recordHistorySnapshot() {
    if (!config) return;
    const curJson = JSON.stringify(config);
    if (lastCommittedJson && lastCommittedJson !== curJson) {
      undoStack.push(lastCommittedJson);
      if (undoStack.length > MAX_HISTORY) undoStack.shift();
      redoStack = [];
    }
    lastCommittedJson = curJson;
    updateUndoButtons();
  }

  function restoreHistoryState(jsonStr, label) {
    config = JSON.parse(jsonStr);
    lastCommittedJson = jsonStr;
    if (config.pages.length && !config.pages.some((p) => p.id === activePageId)) {
      activePageId = config.pages[0].id;
    }
    const page = activePage();
    if (!page || !page.widgets.some((w) => w.id === selectedWidgetId)) {
      selectedWidgetId = null;
    }
    updateUndoButtons();
    applyOrientationClasses();
    renderPages();
    renderCanvas();
    renderInspector();
    dirty = true;
    needsPngRender = true;
    saveConfig(true).then(() => {
      if (viewMode === "png") renderAndShowLivePng();
      else loadHtmlPreview(false);
    }).catch(() => {});
    showToast(label);
  }

  function performUndo() {
    if (!undoStack.length || !config) return;
    const curJson = JSON.stringify(config);
    redoStack.push(curJson);
    const prevJson = undoStack.pop();
    restoreHistoryState(prevJson, "Undone");
  }

  function performRedo() {
    if (!redoStack.length || !config) return;
    const curJson = JSON.stringify(config);
    undoStack.push(curJson);
    const nextJson = redoStack.pop();
    restoreHistoryState(nextJson, "Redone");
  }

  function duplicateSelectedWidget() {
    const w = selectedWidget();
    const page = activePage();
    if (!w || !page) return;
    ensureWidgetPct(w);
    const copy = structuredClone(w);
    copy.id = uid("w");
    copy.x_pct = Number(Math.min(100 - copy.w_pct, w.x_pct + 3).toFixed(3));
    copy.y_pct = Number(Math.min(100 - copy.h_pct, w.y_pct + 3).toFixed(3));
    copy.z_index = page.widgets.reduce((m, item) => Math.max(m, item.z_index ?? 1), 0) + 1;
    page.widgets.push(copy);
    selectedWidgetId = copy.id;
    renderPages();
    renderGridOverlay();
    renderInspector();
    markDirty(true, true);
    showToast(`Duplicated ${defaultTitle(w.type)}`);
  }

  function pasteCopiedWidget() {
    const page = activePage();
    if (!copiedWidget || !page) return;
    const copy = structuredClone(copiedWidget);
    ensureWidgetPct(copy);
    copy.id = uid("w");
    copy.x_pct = Number(Math.min(100 - copy.w_pct, copy.x_pct + 3).toFixed(3));
    copy.y_pct = Number(Math.min(100 - copy.h_pct, copy.y_pct + 3).toFixed(3));
    copy.z_index = page.widgets.reduce((m, item) => Math.max(m, item.z_index ?? 1), 0) + 1;
    page.widgets.push(copy);
    selectedWidgetId = copy.id;
    renderPages();
    renderGridOverlay();
    renderInspector();
    markDirty(true, true);
    showToast(`Pasted ${defaultTitle(copy.type)}`);
  }

  function removeSelectedWidget() {
    const w = selectedWidget();
    const page = activePage();
    if (!w || !page) return;
    const title = defaultTitle(w.type);
    page.widgets = page.widgets.filter((item) => item.id !== w.id);
    selectedWidgetId = null;
    markDirty(true, true);
    renderPages();
    renderGridOverlay();
    renderInspector();
    showToast(`Removed ${title}`);
  }

  const $ = (sel) => document.querySelector(sel);

  function confirmAction({ title, message, confirmLabel = "Confirm", danger = false, altLabel = "", altDanger = true }) {
    return new Promise((resolve) => {
      const dlg = $("#confirm-dialog");
      $("#confirm-title").textContent = title;
      $("#confirm-message").textContent = message;
      const okBtn = $("#btn-confirm-ok");
      const altBtn = $("#btn-confirm-alt");
      okBtn.textContent = confirmLabel;
      okBtn.className = `btn ${danger ? "btn-danger" : "btn-primary"}`;
      if (altBtn) {
        if (altLabel) {
          altBtn.textContent = altLabel;
          altBtn.className = `btn ${altDanger ? "btn-danger" : "btn-secondary"}`;
          altBtn.classList.remove("hidden");
        } else {
          altBtn.classList.add("hidden");
        }
      }
      let result = false;

      const cleanup = (val) => {
        okBtn.removeEventListener("click", onOk);
        if (altBtn) altBtn.removeEventListener("click", onAlt);
        $("#btn-confirm-cancel").removeEventListener("click", onCancel);
        $("#btn-close-confirm").removeEventListener("click", onCancel);
        dlg.removeEventListener("close", onClose);
        resolve(val);
      };
      const onOk = () => { result = true; dlg.close("ok"); };
      const onAlt = () => { result = "alt"; dlg.close("alt"); };
      const onCancel = () => { result = false; dlg.close("cancel"); };
      const onClose = () => {
        const res = result || (dlg.returnValue === "alt" ? "alt" : dlg.returnValue === "ok");
        dlg.returnValue = "";
        cleanup(res);
      };
      okBtn.addEventListener("click", onOk);
      if (altBtn && altLabel) altBtn.addEventListener("click", onAlt);
      $("#btn-confirm-cancel").addEventListener("click", onCancel);
      $("#btn-close-confirm").addEventListener("click", onCancel);
      dlg.addEventListener("close", onClose);
      dlg.showModal();
    });
  }

  function showToast(msg) {
    const el = $("#toast");
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(showToast._timer);
    showToast._timer = setTimeout(() => el.classList.remove("show"), 2600);
  }

  function setSyncPill(text, state = "") {
    const el = $("#sync-pill");
    if (!el) return;
    el.textContent = text;
    el.className = `sync-pill${state ? " " + state : ""}`;
  }

  let currentScale = 0.62;

  function ensurePageStatusBar(page) {
    if (!page) return null;
    if (!page.status_bar || typeof page.status_bar !== "object") {
      page.status_bar = {
        enabled: false,
        position: "top",
        style: "bar",
        backdrop: "glass",
        show_battery: true,
        show_wifi: true,
        show_page: true,
        show_clock: true,
        show_frontlight: true,
        show_updated: false,
        use_24h: false,
      };
    }
    return page.status_bar;
  }

  function migrateLegacyStatusBars(cfg) {
    if (!cfg || !Array.isArray(cfg.pages)) return false;
    let migrated = false;
    cfg.pages.forEach((p) => {
      const sb = ensurePageStatusBar(p);
      const idx = (p.widgets || []).findIndex((w) => w.type === "status_bar");
      if (idx !== -1) {
        const w = p.widgets[idx];
        const s = w.settings || {};
        if (!sb.enabled) {
          sb.enabled = true;
          sb.position = s.position === "bottom" ? "bottom" : "top";
          sb.style = s.style === "pill" ? "pill" : "bar";
          sb.backdrop = w.backdrop || "glass";
          sb.show_battery = s.show_battery !== false;
          sb.show_wifi = s.show_wifi !== false;
          sb.show_page = s.show_page !== false;
          sb.show_clock = s.show_clock !== false;
          sb.show_frontlight = s.show_frontlight !== false;
          sb.show_updated = s.show_updated === true;
          sb.use_24h = s.use_24h === true;
        }
        p.widgets = p.widgets.filter((item) => item.type !== "status_bar");
        migrated = true;
      }
    });
    return migrated;
  }

  const KIOSK_COLOR_SWATCHES = [
    { key: "sky", hex: "#38bdf8", label: "Sky" },
    { key: "indigo", hex: "#818cf8", label: "Indigo" },
    { key: "violet", hex: "#a78bfa", label: "Violet" },
    { key: "rose", hex: "#fb7185", label: "Rose" },
    { key: "coral", hex: "#fb923c", label: "Coral" },
    { key: "amber", hex: "#fbbf24", label: "Amber" },
    { key: "emerald", hex: "#34d399", label: "Emerald" },
    { key: "teal", hex: "#2dd4bf", label: "Teal" },
    { key: "cyan", hex: "#22d3ee", label: "Cyan" },
    { key: "slate", hex: "#cbd5e1", label: "Slate" },
    { key: "terracotta", hex: "#d95d39", label: "MCM Terracotta" },
    { key: "mustard", hex: "#dda137", label: "MCM Mustard" },
    { key: "olive", hex: "#606c38", label: "MCM Olive" },
    { key: "peacock", hex: "#2a6f72", label: "MCM Peacock" },
    { key: "braun", hex: "#ea580c", label: "Braun Orange" },
  ];

  function resolveKioskHex(val) {
    const s = String(val || "").trim().toLowerCase();
    if (!s) return "";
    const hit = KIOSK_COLOR_SWATCHES.find((c) => c.key === s);
    if (hit) return hit.hex;
    if (/^#[0-9a-f]{6}$/.test(s)) return s;
    if (/^#[0-9a-f]{3}$/.test(s)) return "#" + s.slice(1).split("").map((c) => c + c).join("");
    return "";
  }

  function hexToRgbCsv(hex) {
    const h = String(hex || "").replace("#", "");
    if (h.length !== 6) return "56, 189, 248";
    return `${parseInt(h.slice(0, 2), 16)}, ${parseInt(h.slice(2, 4), 16)}, ${parseInt(h.slice(4, 6), 16)}`;
  }

  function buildSurfacePickerHtml(currentBackdrop, deviceKind, dataAttr) {
    const val = currentBackdrop || (deviceKind === "tablet" ? "glass" : "solid");
    const curPg = typeof activePage === "function" ? activePage() : null;
    const effTheme = (curPg && curPg.theme) || (config && config.tablet_display && config.tablet_display.theme) || "";
    const isAntique = deviceKind === "tablet" && effTheme === "antique_os";
    const isOrchard = deviceKind === "tablet" && effTheme === "orchard_os";
    const opts = deviceKind === "tablet"
      ? (isAntique
        ? [
            ["glass", "Aero Glass", "Vista / 7 glossy translucent glass window with specular sheen"],
            ["solid", "98 Solid", "Classic 1998 opaque beveled gray window & navy title bar"],
            ["scrim", "Acrylic", "Win 10 flat dark frosted acrylic window with 1px accent border"],
            ["transparent", "Gadget", "Chrome-free floating desktop widget"],
          ]
        : isOrchard
          ? [
              ["glass", "Aqua Glass", "OS X glossy pinstripe glass window with candy-gel traffic lights"],
              ["solid", "Platinum", "Classic System 7 / Mac OS 9 pinstriped title bar & crisp shadow"],
              ["scrim", "Vibrancy", "macOS Dark Mode frosted vibrancy window"],
              ["transparent", "Widget", "Chrome-free floating OS X Dashboard widget"],
            ]
          : [
              ["glass", "Glass", "Frosted specular glass card"],
              ["solid", "Solid", "Opaque card surface"],
              ["scrim", "Soft Veil", "Subtle translucent backdrop behind text"],
              ["transparent", "Clear", "No card surface (text & icons only)"],
            ])
      : [
          ["solid", "Solid", "Crisp opaque E-Ink card"],
          ["glass", "Frosted", "Translucent frosted card over photo backgrounds"],
          ["transparent", "Clear", "No card background"],
          ["halo", "Text Halo", "Transparent card with crisp text halo"],
          ["inverted", "Inverted", "High-contrast inverted card"],
        ];
    return `
      <div class="surface-picker-grid" role="group" aria-label="Surface style">
        ${opts.map(([k, lbl, tip]) => {
          const on = val === k;
          return `<button type="button" class="surface-tile${on ? " active" : ""}" aria-pressed="${on ? "true" : "false"}" data-${dataAttr}="${k}" title="${escapeAttr(tip)}"><span class="surface-swatch sw-${k}" aria-hidden="true"></span><span>${lbl}</span></button>`;
        }).join("")}
      </div>
    `;
  }

  function buildTextColorRowHtml(currentVal, dataAttr, hexId) {
    const curHex = resolveKioskHex(currentVal);
    const presets = [
      ["#ffffff", "White"],
      ["#0f172a", "Dark Slate"],
      ["#fbbf24", "Warm Gold"],
      ["#38bdf8", "Sky Blue"],
      ["#34d399", "Emerald"],
    ];
    return `
      <div class="color-swatch-row">
        <button type="button" class="color-swatch color-swatch-none${!curHex ? " active" : ""}" data-${dataAttr}="" title="Auto Text Color" aria-label="Auto text color"></button>
        ${presets.map(([hex, lbl]) => `<button type="button" class="color-swatch${curHex === hex ? " active" : ""}" data-${dataAttr}="${hex}" style="background:${hex};" title="${lbl}" aria-label="${lbl}"></button>`).join("")}
        <input type="color" class="color-picker-chip" id="${hexId}" value="${curHex || "#ffffff"}" title="Custom text color" aria-label="Custom text color">
      </div>
    `;
  }

  function buildSwatchRowHtml(currentVal, clsPrefix, allowAuto = true) {
    const curHex = resolveKioskHex(currentVal);
    const autoBtn = allowAuto
      ? `<button type="button" class="color-swatch color-swatch-none${!curHex ? " active" : ""}" data-${clsPrefix}="" title="Default / Auto" aria-label="Default color"></button>`
      : "";
    const presets = KIOSK_COLOR_SWATCHES.map(
      (c) =>
        `<button type="button" class="color-swatch${curHex === c.hex ? " active" : ""}" data-${clsPrefix}="${c.hex}" style="background:${c.hex};" title="${c.label}" aria-label="${c.label}"></button>`
    ).join("");
    return `<div class="color-swatch-row">${autoBtn}${presets}<input type="color" class="color-picker-chip" id="${clsPrefix}-hex" value="${curHex || "#38bdf8"}" title="Pick custom color" aria-label="Pick custom color"><input type="text" class="color-hex-input" id="${clsPrefix}-hextxt" value="${curHex || ""}" placeholder="#RRGGBB" maxlength="7" aria-label="Hex color code" style="width:76px;padding:3px 6px;font-size:11.5px;font-family:monospace;"></div>`;
  }

  function currentPages() {
    if (!config) return [];
    if (activeDevice === "tablet") {
      if (!Array.isArray(config.tablet_pages)) config.tablet_pages = [];
      return config.tablet_pages;
    }
    if (!Array.isArray(config.pages)) config.pages = [];
    return config.pages;
  }

  function setCurrentPages(arr) {
    if (!config) return;
    if (activeDevice === "tablet") config.tablet_pages = arr;
    else config.pages = arr;
  }

  function getDevices() {
    if (config && Array.isArray(config.devices) && config.devices.length) {
      return config.devices;
    }
    const d = (config && config.display) || {};
    const td = (config && config.tablet_display) || {};
    return [
      {
        id: "default-eink",
        name: "Primary E-Ink Display",
        kind: "eink",
        hardware_id: "kindle_pw1",
        width: d.width || 758,
        height: d.height || 1024,
        orientation: d.orientation || "portrait",
        color_eink: false,
        eink_webview: false,
        page_ids: [],
        enabled: true,
      },
      {
        id: "default-tablet",
        name: "Primary Tablet Kiosk",
        kind: "tablet",
        hardware_id: "lenovo_tab_p11_plus",
        width: td.width || 2000,
        height: td.height || 1200,
        orientation: "landscape_cw",
        color_eink: false,
        eink_webview: false,
        page_ids: [],
        enabled: true,
      },
    ];
  }

  function activeDeviceProfile() {
    const devs = getDevices();
    let dev = activeDeviceId ? devs.find((x) => x.id === activeDeviceId) : null;
    if (!dev) {
      const wantKind = activeDevice === "tablet" ? "tablet" : "eink";
      dev = devs.find((x) => x.kind === wantKind) || devs[0];
    }
    if (dev) {
      activeDeviceId = dev.id;
      activeDevice = dev.kind === "tablet" ? "tablet" : "kindle";
    }
    return dev;
  }

  function devicesOfClass(kind) {
    return getDevices().filter((d) => d.kind === kind);
  }

  function allPagesOfClass(kind) {
    if (!config) return [];
    if (kind === "tablet") {
      if (!Array.isArray(config.tablet_pages)) config.tablet_pages = [];
      return config.tablet_pages;
    }
    if (!Array.isArray(config.pages)) config.pages = [];
    return config.pages;
  }

  function deviceHasPage(dev, pageId) {
    if (!dev) return true;
    if (!Array.isArray(dev.page_ids) || dev.page_ids.length === 0) return true;
    return dev.page_ids.includes(pageId);
  }

  function devicesForPage(pageId, kind) {
    return devicesOfClass(kind).filter((d) => deviceHasPage(d, pageId));
  }

  function visiblePagesForActiveDevice() {
    const dev = activeDeviceProfile();
    const all = currentPages();
    if (!dev || !Array.isArray(dev.page_ids) || dev.page_ids.length === 0) return all;
    const filtered = all.filter((p) => dev.page_ids.includes(p.id));
    return filtered.length ? filtered : all;
  }

  function setDevicePageAssigned(dev, pageId, assigned) {
    if (!dev) return false;
    const allClassPages = allPagesOfClass(dev.kind);
    if (!Array.isArray(dev.page_ids) || dev.page_ids.length === 0) {
      dev.page_ids = allClassPages.map((p) => p.id);
    }
    if (assigned) {
      if (!dev.page_ids.includes(pageId)) dev.page_ids.push(pageId);
      return true;
    }
    const next = dev.page_ids.filter((id) => id !== pageId);
    if (next.length === 0) {
      showToast(`"${dev.name}" must keep at least 1 page`);
      return false;
    }
    dev.page_ids = next;
    return true;
  }

  function modalDeviceProfile() {
    const devs = getDevices();
    if (modalDeviceId) {
      const hit = devs.find((d) => d.id === modalDeviceId);
      if (hit) return hit;
    }
    const act = activeDeviceProfile();
    if (act) modalDeviceId = act.id;
    return act;
  }

  function deviceEffectiveDims(dev) {
    if (!dev) return { w: 758, h: 1024, orient: "portrait", isLand: false };
    const isTab = dev.kind === "tablet";
    if (dev.id === "default-eink" && config && config.display) {
      const d = config.display;
      const orient = d.orientation || "portrait";
      const isLand = orient === "landscape_cw" || orient === "landscape_ccw";
      return { w: isLand ? (d.height || 1024) : (d.width || 758), h: isLand ? (d.width || 758) : (d.height || 1024), orient, isLand };
    }
    if (dev.id === "default-tablet" && config && config.tablet_display) {
      const td = config.tablet_display;
      const bw = td.width || dev.width || 2000;
      const bh = td.height || dev.height || 1200;
      const orient = dev.orientation || (bw >= bh ? "landscape_cw" : "portrait");
      const isPort = orient === "portrait";
      const w = isPort ? Math.min(bw, bh) : Math.max(bw, bh);
      const h = isPort ? Math.max(bw, bh) : Math.min(bw, bh);
      return { w, h, orient, isLand: !isPort };
    }
    const orient = dev.orientation || (dev.width > dev.height ? "landscape_cw" : "portrait");
    const baseW = dev.width || (isTab ? 2000 : 758);
    const baseH = dev.height || (isTab ? 1200 : 1024);
    if (isTab) {
      const isPort = orient === "portrait";
      const w = isPort ? Math.min(baseW, baseH) : Math.max(baseW, baseH);
      const h = isPort ? Math.max(baseW, baseH) : Math.min(baseW, baseH);
      return { w, h, orient, isLand: !isPort };
    }
    const isLand = orient === "landscape_cw" || orient === "landscape_ccw";
    const w = isLand ? Math.max(baseW, baseH) : Math.min(baseW, baseH);
    const h = isLand ? Math.min(baseW, baseH) : Math.max(baseW, baseH);
    return { w, h, orient, isLand };
  }

  function deviceIconSvg(dev) {
    if (dev && dev.kind === "tablet") {
      return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="4" width="20" height="16" rx="2"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>`;
    }
    return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="2" width="16" height="20" rx="2"/><line x1="8" y1="18" x2="16" y2="18"/></svg>`;
  }

  function wireTablistKeyboard(tablist, orientation = "horizontal") {
    if (!tablist || tablist.dataset.kbWired === "1") return;
    tablist.dataset.kbWired = "1";
    const prevKey = orientation === "vertical" ? "ArrowUp" : "ArrowLeft";
    const nextKey = orientation === "vertical" ? "ArrowDown" : "ArrowRight";
    tablist.addEventListener("keydown", (ev) => {
      if (![prevKey, nextKey, "Home", "End"].includes(ev.key)) return;
      const tabs = Array.from(tablist.querySelectorAll('[role="tab"]')).filter(
        (t) => !t.disabled && !t.classList.contains("hidden") && t.offsetParent !== null
      );
      if (tabs.length < 2) return;
      const curIdx = tabs.indexOf(document.activeElement);
      if (curIdx === -1) return;
      ev.preventDefault();
      let nextIdx = curIdx;
      if (ev.key === nextKey) nextIdx = (curIdx + 1) % tabs.length;
      else if (ev.key === prevKey) nextIdx = (curIdx - 1 + tabs.length) % tabs.length;
      else if (ev.key === "Home") nextIdx = 0;
      else if (ev.key === "End") nextIdx = tabs.length - 1;
      tabs.forEach((t, i) => t.setAttribute("tabindex", i === nextIdx ? "0" : "-1"));
      tabs[nextIdx].focus();
      tabs[nextIdx].click();
    });
  }

  function closeDevicePickerMenu(restoreFocus = false) {
    const menu = $("#device-picker-menu");
    const btn = $("#btn-device-picker");
    if (menu) menu.classList.add("hidden");
    if (btn) {
      btn.setAttribute("aria-expanded", "false");
      if (restoreFocus) btn.focus();
    }
  }

  function renderDevicePicker() {
    const dev = activeDeviceProfile();
    const devs = getDevices();
    const iconEl = $("#dp-active-icon");
    const nameEl = $("#dp-active-name");
    const metaEl = $("#dp-active-meta");
    const menuEl = $("#device-picker-menu");
    if (dev && iconEl && nameEl && metaEl) {
      const dims = deviceEffectiveDims(dev);
      const typeLbl = dev.eink_webview ? "E-Ink WebView" : (dev.kind === "tablet" ? "Tablet / Kiosk" : "E-Ink");
      iconEl.innerHTML = deviceIconSvg(dev);
      nameEl.textContent = dev.name || dev.id;
      metaEl.textContent = `${typeLbl} · ${dims.w}×${dims.h}`;
    }
    if (!menuEl) return;
    const einkDevs = devs.filter((d) => d.kind === "eink");
    const tabDevs = devs.filter((d) => d.kind === "tablet");
    const renderOpt = (d) => {
      const isAct = dev && d.id === dev.id;
      const dims = deviceEffectiveDims(d);
      const hw = _hardwareCatalog.find((c) => c.id === d.hardware_id);
      const isGeneric = Boolean(hw && hw.generic) || String(d.hardware_id || "").startsWith("generic_");
      const isVerified = isGeneric || (hw ? Boolean(hw.verified) : (d.hardware_id === "kindle_pw1" || d.hardware_id === "lenovo_tab_p11_plus" || d.hardware_id === "lenovo_tab_one"));
      const kindLbl = d.eink_webview ? "Android E-Ink" : (d.kind === "tablet" ? "Tablet / Kiosk" : (d.color_eink ? "Color E-Ink" : "E-Ink"));
      const assignedCount = allPagesOfClass(d.kind).filter((p) => deviceHasPage(d, p.id)).length;
      return `
        <button type="button" class="dp-option${isAct ? " active" : ""}" aria-pressed="${isAct ? "true" : "false"}" data-pick-dev="${escapeAttr(d.id)}">
          <span class="dp-icon" aria-hidden="true">${deviceIconSvg(d)}</span>
          <span class="dp-opt-info">
            <span class="dp-opt-title">${escapeHtml(d.name || d.id)}${!isVerified ? '<span class="dp-badge untested">Community</span>' : ""}</span>
            <span class="dp-opt-sub">${escapeHtml(kindLbl)} · ${dims.w}×${dims.h} · ${assignedCount} page${assignedCount === 1 ? "" : "s"}</span>
          </span>
        </button>`;
    };
    let html = "";
    if (einkDevs.length) {
      html += `<div class="dp-group-label">E-Ink Displays</div>` + einkDevs.map(renderOpt).join("");
    }
    if (tabDevs.length) {
      html += `<div class="dp-group-label">Tablets &amp; Wall Kiosks</div>` + tabDevs.map(renderOpt).join("");
    }
    html += `
      <div class="dp-divider"></div>
      <button type="button" class="dp-manage-btn" id="btn-dp-manage">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>
        <span>Add / Manage Devices…</span>
      </button>`;
    menuEl.innerHTML = html;
    menuEl.querySelectorAll("[data-pick-dev]").forEach((opt) => {
      opt.addEventListener("click", () => {
        const id = opt.getAttribute("data-pick-dev");
        closeDevicePickerMenu();
        setActiveDeviceById(id);
      });
    });
    const manageBtn = $("#btn-dp-manage");
    if (manageBtn) {
      manageBtn.addEventListener("click", () => {
        closeDevicePickerMenu();
        if (window.ClereShell) window.ClereShell.switchView("devices");
        else window.location.href = `${ROOT_BASE}/devices/`;
      });
    }
  }

  function syncDeviceUi() {
    const dev = activeDeviceProfile();
    const isTab = activeDevice === "tablet";
    renderDevicePicker();
    document.querySelectorAll('[data-device-only="tablet"]').forEach((el) => {
      el.classList.toggle("hidden", !isTab);
    });
    const openKindle = $("#btn-open-kindle");
    if (openKindle) {
      openKindle.classList.toggle("hidden", isTab);
      if (!isTab && dev) {
        if (dev.url_slug) {
          openKindle.href = `${ROOT_BASE}/${encodeURIComponent(dev.url_slug)}/`;
        } else {
          openKindle.href = dev.id === "default-eink" ? `${ROOT_BASE}/eink/` : `${ROOT_BASE}/api/devices/${encodeURIComponent(dev.id)}/render.png`;
        }
      }
    }
    const openKiosk = $("#btn-open-kiosk");
    if (openKiosk) {
      openKiosk.classList.toggle("hidden", !isTab);
      if (isTab && dev) {
        openKiosk.href = dev.url_slug
          ? `${ROOT_BASE}/${encodeURIComponent(dev.url_slug)}/`
          : `${ROOT_BASE}/kiosk/?device=${encodeURIComponent(dev.id)}`;
      }
    }
    const settingsMdm = $("#btn-settings-open-devices");
    const mdmHref = dev ? `${ROOT_BASE}/devices/?device=${encodeURIComponent(dev.id)}` : `${ROOT_BASE}/devices/`;
    if (settingsMdm) {
      settingsMdm.href = mdmHref;
      if (!settingsMdm.dataset.spaWired) {
        settingsMdm.dataset.spaWired = "1";
        settingsMdm.addEventListener("click", (ev) => {
          if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
          ev.preventDefault();
          $("#device-dialog")?.close();
          window.ClereShell?.switchView("devices", { deviceId: activeDeviceId || undefined });
        });
      }
    }
    const modeSw = $("#view-mode-switch");
    if (modeSw) modeSw.classList.toggle("hidden", isTab);
    const renderBtn = $("#btn-render");
    if (renderBtn) renderBtn.classList.toggle("hidden", isTab);
    const topLbl = $("#topbar-dev-label");
    if (topLbl) topLbl.textContent = "Settings";
    for (const sel of ["#toggle-touch-zones", "#toggle-interact"]) {
      const inp = $(sel);
      if (inp && inp.closest("label")) inp.closest("label").classList.toggle("hidden", isTab);
    }
    if (isTab && viewMode !== "edit") {
      viewMode = "edit";
      const pngWrap = $("#png-preview-wrap");
      if (pngWrap) pngWrap.classList.add("hidden");
    }
    const previewThemeBar = $(".preview-theme-switch");
    if (previewThemeBar) {
      previewThemeBar.setAttribute("aria-label", isTab ? "Preview Tablet Theme" : "Preview E-Ink Theme");
      previewThemeBar.title = isTab
        ? "Preview Light or Dark mode without changing your saved Tablet setting"
        : "Preview Light or Dark E-Ink theme without changing your saved E-Ink setting";
    }
    const statusLine = $("#status-line");
    if (statusLine && dev) {
      const cur = activePage();
      if (isTab) {
        statusLine.textContent = `Page: ${cur ? cur.name : "—"}`;
      }
    }
  }

  function setActiveDeviceById(id) {
    const devs = getDevices();
    const dev = devs.find((x) => x.id === id);
    if (!dev) return;
    if (activeDeviceId === dev.id && activeDevice === (dev.kind === "tablet" ? "tablet" : "kindle")) return;
    activeDeviceId = dev.id;
    activeDevice = dev.kind === "tablet" ? "tablet" : "kindle";
    saveUiPrefs({ activeDevice, activeDeviceId });
    selectedWidgetId = null;
    const vis = visiblePagesForActiveDevice();
    if (!vis.some((p) => p.id === activePageId)) {
      activePageId = vis.length ? vis[0].id : null;
      saveUiPrefs({ activePageId });
    }
    syncDeviceUi();
    applyOrientationClasses();
    renderPages();
    renderCanvas();
    renderInspector();
    if (activeDevice === "kindle") {
      refreshStatus();
      refreshDeviceStatus();
    }
  }

  function setActiveDevice(devKind) {
    const wantKind = devKind === "tablet" ? "tablet" : "eink";
    const match = getDevices().find((d) => d.kind === wantKind);
    if (match) setActiveDeviceById(match.id);
  }

  function logicalStageDims() {
    const dev = activeDeviceProfile();
    const isTab = activeDevice === "tablet";
    const d = (config && config.display) || {};
    const td = (config && config.tablet_display) || {};
    const eff = deviceEffectiveDims(dev);
    const fullW = eff.w;
    const fullH = eff.h;
    const pad = isTab ? (td.padding_px ?? 28) : (d.padding_px ?? 14);
    const gap = isTab ? (td.gap_px ?? 18) : (d.gap_px ?? 10);
    const page = activePage();
    const widgets = (page && page.widgets) || [];
    const sb = page && page.status_bar;
    const sbOn = Boolean(sb && sb.enabled);
    const hasSbTop = (sbOn && sb.position !== "bottom") || widgets.some((w) => w.type === "status_bar" && (!w.settings || w.settings.position !== "bottom"));
    const hasSbBot = (sbOn && sb.position === "bottom") || widgets.some((w) => w.type === "status_bar" && w.settings && w.settings.position === "bottom");
    const sbReserve = 46 + gap / 2;
    const padTop = hasSbTop ? Math.max(pad, sbReserve) : pad;
    const padBottom = hasSbBot ? Math.max(pad, sbReserve) : pad;
    return {
      fullW,
      fullH,
      pad,
      padTop,
      padBottom,
      gap,
      scale: currentScale,
      innerW: Math.max(100, fullW - 2 * pad),
      innerH: Math.max(100, fullH - padTop - padBottom),
    };
  }

  function applyCanvasInset(previewSbPos = null) {
    const dims = logicalStageDims();
    const pad = dims.pad;
    let padTop = dims.padTop;
    let padBottom = dims.padBottom;
    if (previewSbPos === "top" || previewSbPos === "bottom") {
      const sbReserve = 46 + dims.gap / 2;
      padTop = previewSbPos === "top" ? Math.max(pad, sbReserve) : pad;
      padBottom = previewSbPos === "bottom" ? Math.max(pad, sbReserve) : pad;
    }
    const scale = currentScale;
    const insetStr = `${(padTop * scale).toFixed(1)}px ${(pad * scale).toFixed(1)}px ${(padBottom * scale).toFixed(1)}px ${(pad * scale).toFixed(1)}px`;
    const canvas = $("#grid-canvas");
    const guides = $("#snap-guides");
    if (canvas) canvas.style.inset = insetStr;
    if (guides) guides.style.inset = insetStr;
    // Live-preview the exact vertical room reservation inside the HTML iframe too
    const iframe = $("#html-preview");
    if (iframe && iframe.contentDocument) {
      const cEl = iframe.contentDocument.querySelector(".canvas");
      if (cEl) cEl.style.padding = `${padTop}px ${pad}px ${padBottom}px ${pad}px`;
    }
    return { pad, padTop, padBottom, scale };
  }

  function updateStageScale() {
    const stage = $(".stage");
    const screen = $("#kindle-screen");
    if (!stage || !screen) return;
    const dev = activeDeviceProfile();
    const eff = deviceEffectiveDims(dev);
    const isLand = eff.isLand;
    const frameRow = $("#stage-frame-row");
    if (frameRow) frameRow.classList.toggle("is-landscape", isLand);
    const fullW = eff.w;
    const fullH = eff.h;
    screen.style.setProperty("--logical-w", `${fullW}px`);
    screen.style.setProperty("--logical-h", `${fullH}px`);

    // Reserve room for stage padding, bezel frame, chin, and bottom stage-controls bar
    const topbar = $(".topbar");
    const controls = $(".stage-controls");
    const maxH = Math.min(
      stage.clientHeight || window.innerHeight,
      window.innerHeight - (topbar ? topbar.offsetHeight : 60)
    );
    const controlsH = controls ? controls.offsetHeight + 16 : 36;
    const availW = Math.max(240, stage.clientWidth - (isLand ? 196 : 172));
    const availH = Math.max(220, maxH - controlsH - (isLand ? 84 : 118));
    const fit = Math.min(availW / fullW, availH / fullH);
    currentScale = Math.max(0.20, Math.min(1.25, Number(fit.toFixed(4))));
    screen.style.setProperty("--scale", String(currentScale));

    applyCanvasInset();

    const page = activePage();
    if (page) {
      document.querySelectorAll(".grid-widget").forEach((node) => {
        const w = page.widgets.find((item) => item.id === node.dataset.id);
        if (w) applyWidgetBox(node, w);
      });
    }
  }

  function ensureWidgetPct(w) {
    if (w.x_pct == null) w.x_pct = (w.x / COLS) * 100;
    if (w.y_pct == null) w.y_pct = (w.y / ROWS) * 100;
    if (w.w_pct == null) w.w_pct = (w.w / COLS) * 100;
    if (w.h_pct == null) w.h_pct = (w.h / ROWS) * 100;
    if (w.z_index == null) w.z_index = 1;
    if (w.transparent_bg == null) w.transparent_bg = false;
    if (!w.backdrop) w.backdrop = w.transparent_bg ? "halo" : "glass";
    if (w.type === "status_bar") {
      w.settings = w.settings || {};
      const pos = w.settings.position === "bottom" ? "bottom" : "top";
      w.settings.position = pos;
      const { innerH, gap } = logicalStageDims();
      const hPct = Math.max(4, Math.min(12, ((46 + gap) / Math.max(200, innerH)) * 100));
      w.x_pct = 0;
      w.w_pct = 100;
      w.h_pct = Number(hPct.toFixed(3));
      w.y_pct = pos === "bottom" ? Number((100 - hPct).toFixed(3)) : 0;
      if (w.z_index < 20) w.z_index = 20;
    }
    return w;
  }

  function computeEffectiveScale(w) {
    ensureWidgetPct(w);
    const isAuto = w.auto_scale !== false && Math.abs((w.font_scale ?? 1.0) - 1.0) <= 0.01;
    if (!isAuto) return Math.max(0.5, Math.min(2.5, Number(w.font_scale ?? 1.0)));
    const { innerW, innerH, gap } = logicalStageDims();
    const cardW = Math.max(40, (w.w_pct / 100) * innerW - gap);
    const cardH = Math.max(30, (w.h_pct / 100) * innerH - gap);
    const refs = {
      clock: [340, 175],
      date: [235, 155],
      weather: [250, 210],
      hourly_weather: [400, 175],
      sun_moon_aqi: [250, 165],
      workday: [260, 155],
      countdown: [250, 150],
      world_clock: [380, 105],
      quote: [340, 115],
      uptime: [360, 105],
      stocks: [280, 155],
      calendar: [380, 250],
      feeds: [380, 260],
      todos: [300, 210],
      mini_calendar: [255, 220],
      habits: [260, 165],
      on_this_day: [350, 155],
      local_events: [380, 250],
      sports: [280, 185],
      home_assistant: [260, 165],
      philips_hue: [260, 165],
      ha_camera: [360, 220],
      battery: [160, 80],
      status_bar: [520, 48],
      qrcode: [220, 220],
      photo: [360, 360],
    };
    let [rw, rh] = refs[w.type] || [300, 190];
    if (w.type === "workday" && cardH < 135 && cardW >= 420) {
      rh = 82;
    }
    const wr = cardW / rw;
    const hr = cardH / rh;
    const geom = Math.sqrt(wr * hr);
    const tight = Math.min(wr, hr);
    const capped = Math.min(geom, Math.max(wr, hr) * 0.92, tight * 1.15);
    if (w.type === "date") {
      return Number(Math.max(0.62, Math.min(1.85, Math.min(geom, tight * 1.05))).toFixed(2));
    }
    if (w.type === "clock") {
      return Number(Math.max(0.68, Math.min(1.85, Math.min(geom, tight * 1.10))).toFixed(2));
    }
    if (["feeds", "calendar", "todos"].includes(w.type)) {
      return Number(Math.max(0.78, Math.min(1.50, 0.88 + (capped - 0.85) * 0.40)).toFixed(2));
    }
    if (w.type === "stocks") {
      return Number(Math.max(0.75, Math.min(1.65, 0.92 + (capped - 0.85) * 0.48)).toFixed(2));
    }
    return Number(Math.max(0.68, Math.min(1.95, capped)).toFixed(2));
  }

  function syncWidgetToIframe(w) {
    const iframe = $("#html-preview");
    if (!iframe || !iframe.contentDocument) return false;
    const card = iframe.contentDocument.querySelector(`[data-widget-id="${CSS.escape(w.id)}"]`);
    if (!card) return false;
    ensureWidgetPct(w);
    const { pad, padTop, padBottom, gap } = logicalStageDims();
    const halfGap = gap / 2;
    const effScale = computeEffectiveScale(w);
    if (w.type === "status_bar") {
      const isBot = w.settings && w.settings.position === "bottom";
      card.style.left = `${-pad}px`;
      card.style.width = `calc(100% + ${2 * pad}px)`;
      card.style.height = "46px";
      if (isBot) {
        card.style.top = "auto";
        card.style.bottom = `${-padBottom}px`;
      } else {
        card.style.bottom = "auto";
        card.style.top = `${-padTop}px`;
      }
      card.style.zIndex = String(Math.max(20, w.z_index ?? 20));
      card.classList.toggle("card-sb-bottom", isBot);
      card.classList.toggle("card-sb-top", !isBot);
    } else {
      card.style.bottom = "auto";
      card.style.left = `calc(${w.x_pct.toFixed(4)}% + ${halfGap.toFixed(1)}px)`;
      card.style.top = `calc(${w.y_pct.toFixed(4)}% + ${halfGap.toFixed(1)}px)`;
      card.style.width = `calc(${w.w_pct.toFixed(4)}% - ${gap}px)`;
      card.style.height = `calc(${w.h_pct.toFixed(4)}% - ${gap}px)`;
      card.style.zIndex = String(w.z_index ?? 1);
    }
    const isAuto = w.auto_scale !== false && Math.abs((w.font_scale ?? 1.0) - 1.0) <= 0.01;
    card.dataset.autoScale = isAuto ? "1" : "0";
    card.style.setProperty("--widget-scale", effScale.toFixed(2));
    card.style.fontSize = `${effScale.toFixed(2)}em`;
    if (isAuto && iframe.contentWindow && typeof iframe.contentWindow.__clereFitCard === "function") {
      iframe.contentWindow.__clereFitCard(card);
    }
    card.classList.toggle("card-bordered", !!w.show_border);
    card.classList.toggle("card-plain", !w.show_border);
    for (const c of ["card-bg-solid", "card-bg-scrim", "card-bg-glass", "card-bg-transparent", "card-bg-halo", "card-bg-inverted"]) {
      card.classList.remove(c);
    }
    card.classList.add(`card-bg-${w.backdrop || "solid"}`);
    for (const c of ["align-h-left", "align-h-center", "align-h-right", "align-v-top", "align-v-center", "align-v-bottom"]) {
      card.classList.remove(c);
    }
    if (w.align_h && w.align_h !== "auto") card.classList.add(`align-h-${w.align_h}`);
    if (w.align_v && w.align_v !== "auto") card.classList.add(`align-v-${w.align_v}`);
    if (activeDevice === "tablet") {
      const accHex = resolveKioskHex(w.accent_color);
      const txtHex = resolveKioskHex(w.text_color);
      const tint = w.card_tint || "neutral";
      const tintA = Math.max(0.05, Math.min(1.0, Number(w.tint_opacity ?? 0.42)));
      const tintA2 = Number((tintA * 0.55).toFixed(2));
      card.classList.remove("card-has-accent", "card-tint-tinted", "card-tint-gradient", "card-custom-text");
      if (accHex) {
        card.classList.add("card-has-accent");
        if (tint === "tinted" || tint === "gradient") card.classList.add(`card-tint-${tint}`);
        card.style.setProperty("--w-accent", accHex);
        card.style.setProperty("--w-accent-rgb", hexToRgbCsv(accHex));
        card.style.setProperty("--w-tint-a", tintA.toFixed(2));
        card.style.setProperty("--w-tint-a2", tintA2.toFixed(2));
      } else {
        card.style.removeProperty("--w-accent");
        card.style.removeProperty("--w-accent-rgb");
        card.style.removeProperty("--w-tint-a");
        card.style.removeProperty("--w-tint-a2");
      }
      if (txtHex) {
        card.classList.add("card-custom-text");
        card.style.setProperty("--w-text", txtHex);
        card.style.color = txtHex;
      } else {
        card.style.removeProperty("--w-text");
        card.style.color = "";
      }
    }
    if (w.type === "photo") {
      const img = card.querySelector(".photo-frame img");
      if (img) {
        const op = w.settings.opacity ?? 1.0;
        const br = w.settings.brightness ?? 1.0;
        img.style.opacity = String(op);
        img.style.filter = `brightness(${br})`;
      }
    }
    return true;
  }

  function markDirty(refreshPreview = true, immediate = false) {
    dirty = true;
    needsPngRender = true;
    $("#btn-save").textContent = "Save *";
    $("#studio-unsaved-dot")?.classList.remove("hidden");
    setSyncPill("Saving…", "busy");
    clearTimeout(htmlRefreshTimer);
    const delay = immediate ? 40 : 220;
    htmlRefreshTimer = setTimeout(async () => {
      try {
        recordHistorySnapshot();
        await saveConfig(true);
        if (refreshPreview) {
          if (viewMode === "png") {
            await renderAndShowLivePng();
          } else {
            loadHtmlPreview(false);
          }
        }
      } catch {
        setSyncPill("Save failed", "");
      }
    }, delay);
  }

  function clearDirty() {
    dirty = false;
    $("#btn-save").textContent = "Save";
    $("#studio-unsaved-dot")?.classList.add("hidden");
    setSyncPill("Saved", "ok");
  }

  function activePage() {
    const pages = currentPages();
    if (!pages.length) return null;
    return pages.find((p) => p.id === activePageId) || pages[0];
  }

  function selectedWidget() {
    const page = activePage();
    if (!page || !selectedWidgetId) return null;
    return page.widgets.find((w) => w.id === selectedWidgetId) || null;
  }

  function uid(prefix) {
    return `${prefix}-${Math.random().toString(36).slice(2, 8)}`;
  }

  async function apiFetch(path, opts = {}) {
    let res;
    try {
      res = await fetch(`${API_BASE}${path}`, {
        headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
        redirect: "manual",
        ...opts,
      });
    } catch (err) {
      throw err;
    }
    if (res.type === "opaqueredirect" || res.status === 401 || res.status === 403) {
      showToast("Session expired — reload to sign back in");
      throw new Error("Session expired (please reload to sign back in)");
    }
    if (!res.ok) {
      const txt = await res.text();
      throw new Error(txt || `HTTP ${res.status}`);
    }
    return res.json();
  }

  function applyOrientationClasses() {
    const dev = activeDeviceProfile();
    const isTab = activeDevice === "tablet";
    const eff = deviceEffectiveDims(dev);
    const orient = eff.orient;
    const isCw = !isTab && orient === "landscape_cw";
    const isCcw = !isTab && orient === "landscape_ccw";
    const isLand = !isTab && (isCw || isCcw);

    const bezel = $("#kindle-bezel");
    const screen = $("#kindle-screen");
    bezel.classList.toggle("tablet-mode", isTab);
    bezel.classList.toggle("landscape-cw", isCw);
    bezel.classList.toggle("landscape-ccw", isCcw);
    screen.classList.toggle("tablet-mode", isTab);
    screen.classList.toggle("landscape", isLand);
    screen.classList.toggle("landscape-cw", isCw);
    screen.classList.toggle("landscape-ccw", isCcw);
    updateStageScale();
  }

  let aiArtPollTimer = null;
  let aiArtTickTimer = null;
  let activeAiArtJobs = [];

  function renderAiArtProgressBadges() {
    document.querySelectorAll(".ai-card-progress").forEach((el) => el.remove());
    if (!activeAiArtJobs.length || viewMode !== "edit") return;
    const page = activePage();
    if (!page) return;
    const pageJobs = activeAiArtJobs.filter((j) => j.page_id === page.id);
    pageJobs.forEach((job) => {
      const host = job.widget_id
        ? document.querySelector(`.grid-widget[data-id="${CSS.escape(job.widget_id)}"]`)
        : $("#kindle-screen");
      if (!host) return;
      const overlay = document.createElement("div");
      overlay.className = "ai-card-progress";
      overlay.innerHTML = `
        <div class="ai-mini-spin" aria-hidden="true"></div>
        <div class="ai-prog-stage">${escapeHtml(job.stage || "Generating AI artwork…")}</div>
        <div class="ai-prog-meta">Elapsed: ${job.elapsed_seconds || 0}s · Feel free to navigate away</div>
      `;
      host.appendChild(overlay);
    });
  }

  function watchAiArtJobs() {
    if (!aiArtTickTimer) {
      aiArtTickTimer = setInterval(() => {
        if (!activeAiArtJobs.length) return;
        activeAiArtJobs.forEach((j) => { j.elapsed_seconds = (j.elapsed_seconds || 0) + 1; });
        renderAiArtProgressBadges();
      }, 1000);
    }
    if (aiArtPollTimer) return;
    setSyncPill("Generating AI art…", "busy");
    aiArtPollTimer = setInterval(async () => {
      try {
        const st = await apiFetch("/ai/status");
        activeAiArtJobs = st.active_art_jobs || [];
        renderAiArtProgressBadges();
        if (!st.pending_art_jobs) {
          clearInterval(aiArtPollTimer);
          aiArtPollTimer = null;
          if (aiArtTickTimer) { clearInterval(aiArtTickTimer); aiArtTickTimer = null; }
          activeAiArtJobs = [];
          renderAiArtProgressBadges();
          setSyncPill("Saved", "ok");
          if (st.last_error) {
            showToast(`AI art failed: ${st.last_error}`);
          } else {
            showToast("AI e-ink artwork ready!");
          }
          if (viewMode === "edit") loadHtmlPreview(false);
        } else {
          const secs = activeAiArtJobs[0] ? activeAiArtJobs[0].elapsed_seconds : 0;
          setSyncPill(`Generating AI art (${secs}s)…`, "busy");
        }
      } catch {
        clearInterval(aiArtPollTimer);
        aiArtPollTimer = null;
      }
    }, 2000);
  }

  async function requestAiArtGeneration(pageId, widgetId = null) {
    if (!isAiReady()) {
      openDeviceModal("ai");
      showToast("Add your Gemini API key in Kindle & Settings → AI first");
      return;
    }
    const targetLabel = widgetId ? "this AI artwork card" : "this page background";
    if (!window.confirm(`Generate new AI artwork for ${targetLabel}?\n\nThis uses 1 Gemini image API call and replaces any cached image.`)) {
      return;
    }
    try {
      await saveConfig(true);
      const res = await apiFetch("/ai/generate-art", {
        method: "POST",
        body: JSON.stringify({ page_id: pageId, widget_id: widgetId }),
      });
      if (res.started) {
        const model = (config.ai && config.ai.image_model) || "gemini-3.1-flash-lite-image";
        activeAiArtJobs = activeAiArtJobs.filter((j) => !(j.page_id === pageId && j.widget_id === widgetId));
        activeAiArtJobs.push({ page_id: pageId, widget_id: widgetId, model, stage: `Generating with ${model}…`, elapsed_seconds: 0 });
        renderAiArtProgressBadges();
        showToast("Generating AI artwork in background — feel free to keep editing or switch pages");
        watchAiArtJobs();
      } else {
        showToast(res.error || "Could not start AI art generation");
      }
    } catch (err) {
      showToast(`AI art error: ${err.message}`);
    }
  }

  function isAiReady() {
    const ai = config && config.ai;
    return Boolean(ai && ai.enabled !== false && String(ai.api_key || "").trim().length > 0);
  }

  function syncAiUiState() {
    const ready = isAiReady();
    document.body.classList.toggle("ai-ready", ready);
    document.querySelectorAll('.palette-btn[data-ai-only="1"]').forEach((btn) => {
      btn.setAttribute("draggable", ready ? "true" : "false");
    });
  }

  async function refreshAiDiagnostics() {
    const box = $("#ai-diag-box");
    const testEl = $("#ai-test-status");
    if (!box) return;
    try {
      const st = await apiFetch("/ai/status");
      const badge = st.configured ? "Configured & Active" : (st.has_key ? "Paused (toggle off)" : "Not configured");
      if (testEl && !st.last_error) {
        testEl.textContent = badge;
      }
      const errHtml = st.last_error
        ? `<div class="ai-diag-err">Last Error: ${escapeHtml(st.last_error)}</div>`
        : `<div style="color:#16a34a;font-weight:600;">No recent errors</div>`;
      const cdHtml = st.cooldown_seconds > 0
        ? `<div class="ai-diag-err">Rate-limit cooldown: ${st.cooldown_seconds}s remaining</div>`
        : "";
      box.innerHTML = `
        <div><strong>Status:</strong> ${escapeHtml(badge)} · <strong>Calls today:</strong> ${st.calls_today || 0}</div>
        <div><strong>Models:</strong> ${escapeHtml(st.text_model)} / ${escapeHtml(st.image_model)}</div>
        ${cdHtml}
        ${errHtml}
      `;
    } catch (err) {
      box.innerHTML = `<div class="ai-diag-err">Unable to load AI status: ${escapeHtml(err.message)}</div>`;
    }
  }

  async function loadAll() {
    config = await apiFetch("/config");
    const migratedSb = migrateLegacyStatusBars(config);
    lastCommittedJson = JSON.stringify(config);
    undoStack = [];
    redoStack = [];
    updateUndoButtons();
    activeDeviceProfile();
    const pages = visiblePagesForActiveDevice();
    if (pages.length) {
      const exists = activePageId && pages.some((p) => p.id === activePageId);
      if (!exists) activePageId = pages[0].id;
    }
    syncAiUiState();
    syncDeviceUi();
    applyOrientationClasses();
    renderPages();
    renderCanvas();
    renderInspector();
    if (migratedSb) {
      markDirty(false, false);
    }
    await refreshStatus();
    refreshDeviceStatus();
  }

  async function refreshStatus() {
    try {
      const st = await apiFetch("/status");
      if (config && config.display && !dirty && !saveInFlight) {
        let displayChanged = false;
        if (st.orientation && st.orientation !== config.display.orientation) {
          config.display.orientation = st.orientation;
          if ($("#set-orientation")) $("#set-orientation").value = st.orientation;
          displayChanged = true;
        }
        if (st.theme && st.theme !== config.display.theme) {
          config.display.theme = st.theme;
          if ($("#set-theme")) $("#set-theme").value = st.theme;
          displayChanged = true;
        }
        if (displayChanged) {
          applyOrientationClasses();
          renderCanvas();
        }
      }
      const hashShort = st.image_hash ? st.image_hash.slice(0, 8) : "none";
      const pageTxt = st.active_page_name || "—";
      const errTxt = st.last_error ? ` · Error: ${st.last_error}` : "";
      if (activeDevice === "tablet" && config && config.tablet_display) {
        const cur = activePage();
        $("#status-line").textContent = `Page: ${cur ? cur.name : "—"}`;
      } else {
        $("#status-line").textContent = `Active: ${pageTxt} · #${hashShort}${errTxt}`;
      }
    } catch {
      $("#status-line").textContent = "Status unavailable";
    }
  }

  async function saveConfig(silent = false) {
    if (saveInFlight) {
      saveQueued = true;
      return;
    }
    saveInFlight = true;
    try {
      do {
        saveQueued = false;
        await apiFetch("/config", {
          method: "PUT",
          body: JSON.stringify(config),
        });
      } while (saveQueued);
      clearDirty();
      applyOrientationClasses();
      if (!silent) showToast("Configuration saved");
    } finally {
      saveInFlight = false;
    }
  }

  async function triggerRender() {
    const btn = $("#btn-render");
    btn.disabled = true;
    if (viewMode === "png") setPngLoading(true);
    try {
      if (dirty) await saveConfig(true);
      const page = activePage();
      const pageId = page ? page.id : null;
      try {
        // Renders active page on appserver AND immediately pushes to Kindle in a single pass
        const resp = await apiFetch("/device/action", {
          method: "POST",
          body: JSON.stringify({ action: "refresh", page_id: pageId }),
        });
        needsPngRender = false;
        if (resp.status) applyDeviceStatus(resp.status);
        showToast(`Rendered & pushed "${page ? page.name : "dashboard"}" to Kindle`);
      } catch {
        // Kindle offline or unreachable: render already succeeded or run fallback render
        const st = await apiFetch("/render", {
          method: "POST",
          body: JSON.stringify({ page_id: pageId }),
        });
        needsPngRender = false;
        showToast(st.last_error
          ? `Render error: ${st.last_error}`
          : `Rendered "${st.active_page_name}" (Kindle offline — will sync next poll)`);
      }
      await refreshStatus();
      if (viewMode === "png") loadPngPreview();
      else loadHtmlPreview();
    } catch (err) {
      if (viewMode === "png") setPngLoading(false);
      showToast(`Render failed: ${err.message}`);
    } finally {
      btn.disabled = false;
    }
  }

  /* ---------- Kindle Device Status & Controls (moved to /mdm/) ---------- */
  function applyDeviceStatus(st) {
    if (!$("#dev-dot")) return;
    const topDot = $("#topbar-dev-dot");
    const topLabel = $("#topbar-dev-label");
    const dot = $("#dev-dot");
    const txt = $("#dev-status-text");
    const syncBadge = $("#dev-sync-badge");

    let lastBatterySaveManual = false;
    function updateBatterySaveUi(stage, manual) {
      lastBatterySaveManual = !!manual;
      const badge = $("#bs-status-badge");
      const btn = $("#btn-dev-bs-toggle");
      if (badge) {
        if (stage === "critical") {
          badge.textContent = "Stage 2 · Critical (Wi-Fi Off)";
          badge.className = "sync-badge pending";
        } else if (stage === "low") {
          badge.textContent = manual ? "Stage 1 · Manual ECO" : "Stage 1 · Low Battery";
          badge.className = "sync-badge pending";
        } else {
          badge.textContent = "Off";
          badge.className = "sync-badge synced";
        }
      }
      if (btn) {
        btn.textContent = manual ? "Disable Battery Save" : "Enable Battery Save";
      }
    }

    if (st) {
      updateBatterySaveUi(st.battery_save_stage || "off", !!st.battery_save_manual);
    }

    if (activeDevice === "tablet") {
      if (topDot) topDot.classList.add("hidden");
      if (topLabel) topLabel.textContent = "Settings";
      return;
    }
    if (st && st.reachable) {
      topDot.className = "dev-dot online";
      const ecoTag = st.battery_save_stage === "critical"
        ? " · CRIT"
        : (st.battery_save_stage === "low" ? " · ECO" : "");
      topLabel.textContent = st.battery_percent != null
        ? `Devices · ${st.battery_percent}%${st.charging ? " +" : ""}${ecoTag}`
        : `Devices · Online${ecoTag}`;

      dot.className = "dev-dot online";
      txt.textContent = st.dashboard_running ? "Online · Dashboard Active" : "Online · Kindle UI";

      if (st.in_sync) {
        syncBadge.textContent = "In Sync";
        syncBadge.className = "sync-badge synced";
      } else {
        syncBadge.textContent = "Update Pending";
        syncBadge.className = "sync-badge pending";
      }

      const battStr = st.battery_percent != null
        ? `${st.battery_percent}%${st.charging ? " (Charging)" : ""}`
        : "—";
      const pwrParts = [];
      if (st.battery_current_ma != null) pwrParts.push(`${st.battery_current_ma > 0 ? "+" : ""}${st.battery_current_ma} mA`);
      if (st.battery_temp_f != null) pwrParts.push(`${st.battery_temp_f}°F`);

      const wifiParts = [];
      if (st.wifi_ssid) wifiParts.push(st.wifi_ssid);
      if (st.wifi_signal_dbm != null) wifiParts.push(`${st.wifi_signal_dbm} dBm`);

      $("#tel-batt").textContent = battStr;
      $("#tel-power").textContent = pwrParts.length ? pwrParts.join(" · ") : "—";
      $("#tel-wifi").textContent = wifiParts.length ? wifiParts.join(" · ") : "—";
      $("#tel-uptime").textContent = st.uptime || "—";
      $("#tel-storage").textContent = st.storage_free ? `${st.storage_free} (${st.storage_used_pct || ""})` : "—";
      $("#tel-mac").textContent = [st.firmware, st.mac_address].filter(Boolean).join(" · ") || "—";

      const sideDot = $("#dev-side-dot");
      const sideState = $("#dev-side-state");
      const sideBatt = $("#dev-side-batt");
      const sideSync = $("#dev-side-sync");

      if (sideDot) sideDot.className = "dev-dot online";
      if (sideState) sideState.textContent = st.dashboard_running ? "Dashboard Active" : "Kindle UI";
      if (sideBatt) sideBatt.textContent = st.battery_percent != null ? `Batt ${st.battery_percent}%${st.charging ? "+" : ""}` : "Online";
      if (sideSync) sideSync.textContent = st.in_sync ? "In Sync" : "Pending";

      if (st.fl_intensity != null) {
        $("#dev-fl-slider").value = st.fl_intensity;
        $("#dev-fl-val").textContent = String(st.fl_intensity);
      }
      $("#dev-autostart").checked = !!st.autostart_enabled;
      for (const id of ["#btn-dev-start", "#btn-dev-stop", "#btn-dev-clean", "#btn-dev-reboot", "#btn-dev-fl", "#btn-dev-push-page", "#btn-dev-standby-toggle"]) {
        const el = $(id);
        if (el) el.disabled = false;
      }
    } else {
      topDot.className = "dev-dot offline";
      const hasKindleIp = Boolean(config?.display?.kindle_ip && String(config.display.kindle_ip).trim());
      topLabel.textContent = hasKindleIp ? "Kindle · Offline" : "Kindle · Not set";
      dot.className = "dev-dot offline";
      txt.textContent = !hasKindleIp
        ? "Not configured — set Kindle IP in Logs & Network"
        : (st && st.error)
          ? `Offline (${st.error})`
          : "Kindle Offline";
      syncBadge.textContent = hasKindleIp ? "Offline" : "Not Set";
      syncBadge.className = "sync-badge";
      for (const id of ["#btn-dev-start", "#btn-dev-stop", "#btn-dev-clean", "#btn-dev-reboot", "#btn-dev-fl", "#btn-dev-push-page", "#btn-dev-standby-toggle"]) {
        const el = $(id);
        if (el) el.disabled = true;
      }
      const sideDot = $("#dev-side-dot");
      const sideState = $("#dev-side-state");
      const sideBatt = $("#dev-side-batt");
      const sideSync = $("#dev-side-sync");
      if (sideDot) sideDot.className = "dev-dot offline";
      if (sideState) sideState.textContent = "Kindle Offline";
      if (sideBatt) sideBatt.textContent = "—";
      if (sideSync) sideSync.textContent = "Offline";
      for (const id of ["#tel-batt", "#tel-power", "#tel-wifi", "#tel-uptime", "#tel-storage", "#tel-mac"]) {
        $(id).textContent = "—";
      }
    }
  }

  async function refreshDeviceStatus() {
    try {
      const st = await apiFetch("/device/status");
      applyDeviceStatus(st);
    } catch (err) {
      applyDeviceStatus({ reachable: false, error: err.message });
    }
  }

  async function loadDeviceLogs() {
    const pre = $("#dev-log-output");
    const ep = $("#kindle-http-endpoint");
    if (ep && window.location.hostname) {
      ep.textContent = `http://${window.location.hostname}:8086/clere.png`;
    }
    const kip = String(config?.display?.kindle_ip || "").trim();
    if (!kip) {
      if (pre) pre.textContent = "No Kindle IP configured yet. Enter your Kindle's LAN IP above and click Reconnect to view live logs.";
      return;
    }
    pre.textContent = "Loading…";
    try {
      const data = await apiFetch("/device/logs?lines=40");
      pre.textContent = data.logs || "(Empty log)";
    } catch (err) {
      pre.textContent = `Could not fetch logs from ${kip}: ${err.message}`;
    }
  }

  async function runDeviceAction(action, value = null, overridePageId = null) {
    if (action === "reboot" && !window.confirm("Reboot the Kindle Paperwhite now?")) {
      return;
    }
    const btns = ["#btn-dev-start", "#btn-dev-stop", "#btn-dev-clean", "#btn-dev-reboot", "#btn-dev-fl", "#btn-dev-push-page", "#btn-dev-standby-toggle"];
    btns.forEach((s) => { const el = $(s); if (el) el.disabled = true; });
    try {
      if (action === "refresh" && dirty) await saveConfig(true);
      const page = activePage();
      const targetPageId = overridePageId || (action === "refresh" && page ? page.id : null);
      const resp = await apiFetch("/device/action", {
        method: "POST",
        body: JSON.stringify({ action, value, page_id: targetPageId }),
      });
      if (resp.status) applyDeviceStatus(resp.status);
      const labels = {
        start: "Dashboard started on Kindle",
        stop: "Kindle UI restored",
        refresh: "Rendered & pushed to Kindle",
        deep_clean: "Anti-ghosting deep clean complete",
        frontlight: `Frontlight set to ${value}`,
        autostart_on: "Auto-start on boot enabled",
        autostart_off: "Auto-start on boot disabled",
        standby_toggle: "Toggled Kindle standby",
        reboot: "Rebooting Kindle…",
      };
      showToast(labels[action] || "Done");
      if (action === "refresh") {
        await refreshStatus();
        if (viewMode === "png") loadPngPreview();
      }
    } catch (err) {
      showToast(`Device error: ${err.message}`);
    } finally {
      btns.forEach((s) => { const el = $(s); if (el) el.disabled = false; });
    }
  }

  function setPngLoading(isLoading) {
    const wrap = $("#png-preview-wrap");
    const overlay = $("#png-loading");
    if (!wrap || !overlay) return;
    wrap.classList.toggle("loading", isLoading);
    overlay.classList.toggle("hidden", !isLoading);
  }

  async function renderAndShowLivePng() {
    if (pngRenderInFlight) return;
    pngRenderInFlight = true;
    setPngLoading(true);
    try {
      if (dirty) await saveConfig(true);
      const page = activePage();
      const st = await apiFetch("/render", {
        method: "POST",
        body: JSON.stringify({ page_id: page ? page.id : null }),
      });
      needsPngRender = false;
      await refreshStatus();
      loadPngPreview();
      if (st.last_error) {
        setPngLoading(false);
        showToast(`Render error: ${st.last_error}`);
      }
    } catch (err) {
      setPngLoading(false);
      showToast(`Live PNG render failed: ${err.message}`);
    } finally {
      pngRenderInFlight = false;
    }
  }

  /* ---------- Pages Sidebar ---------- */
  function updateStagePageNav() {
    const prevBtn = $("#btn-stage-prev-page");
    const nextBtn = $("#btn-stage-next-page");
    if (!prevBtn || !nextBtn) return;
    const pages = currentPages();
    const multi = pages.length > 1;
    prevBtn.classList.toggle("is-hidden", !multi);
    nextBtn.classList.toggle("is-hidden", !multi);
    prevBtn.disabled = !multi;
    nextBtn.disabled = !multi;
    if (!multi) return;
    const idx = Math.max(0, pages.findIndex((p) => p.id === activePageId));
    const prevPage = pages[(idx - 1 + pages.length) % pages.length];
    const nextPage = pages[(idx + 1) % pages.length];
    const prevTitle = `Previous Page: ${prevPage.name}${prevPage.enabled === false ? " (Disabled)" : ""} ([ or ⌥←)`;
    const nextTitle = `Next Page: ${nextPage.name}${nextPage.enabled === false ? " (Disabled)" : ""} (] or ⌥→)`;
    prevBtn.title = prevTitle;
    prevBtn.setAttribute("aria-label", prevTitle);
    nextBtn.title = nextTitle;
    nextBtn.setAttribute("aria-label", nextTitle);
  }

  function stepStagePage(delta) {
    const pages = currentPages();
    if (pages.length <= 1) return;
    const curIdx = Math.max(0, pages.findIndex((p) => p.id === activePageId));
    const nextIdx = (curIdx + delta + pages.length) % pages.length;
    const target = pages[nextIdx];
    if (!target) return;
    if (previewOverlayActive) clearPreviewOverlay();
    activePageId = target.id;
    saveUiPrefs({ activePageId });
    selectedWidgetId = null;
    needsPngRender = true;
    syncDeviceUi();
    renderPages();
    renderCanvas();
    renderInspector();
    showToast(`${nextIdx + 1} / ${pages.length} · ${target.name}${target.enabled === false ? " (Disabled)" : ""}`);
  }

  function renderPages() {
    const list = $("#page-list");
    updateStagePageNav();
    list.innerHTML = "";
    const curDev = activeDeviceProfile();
    const cur = activePage();
    const allClassPages = currentPages();
    const pages = visiblePagesForActiveDevice();
    let draggedPageId = null;
    pages.forEach((p) => {
      const div = document.createElement("div");
      div.className = `page-item${cur && p.id === cur.id ? " active" : ""}`;
      div.draggable = pages.length > 1;
      div.tabIndex = 0;
      div.setAttribute("role", "button");
      if (cur && p.id === cur.id) div.setAttribute("aria-current", "page");
      div.dataset.pageId = p.id;
      const sched = (p.schedule.start_hour === 0 && p.schedule.end_hour === 24)
        ? "All day"
        : `${String(p.schedule.start_hour).padStart(2, "0")}:00–${String(p.schedule.end_hour).padStart(2, "0")}:00`;
      const isStandby = activeDevice === "kindle" && !!(config.display && config.display.standby_page_id === p.id);
      const sharedDevs = curDev ? devicesForPage(p.id, curDev.kind) : [];
      const isShared = sharedDevs.length > 1;
      const sharedNames = sharedDevs.map((d) => d.name || d.id).join(", ");
      const sharedMetaHtml = isShared
        ? `<span class="page-shared-meta" title="Shared across ${sharedDevs.length} devices: ${escapeAttr(sharedNames)}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>${sharedDevs.length}</span>`
        : "";
      const subParts = [p.enabled ? sched : "Disabled"];
      if (isStandby) subParts.push("Standby");
      subParts.push(`${p.widgets.length} ${p.widgets.length === 1 ? "card" : "cards"}`);
      div.innerHTML = `
        <span class="page-drag-handle" title="Drag to reorder" aria-hidden="true">
          <svg viewBox="0 0 16 16" fill="currentColor"><circle cx="5.5" cy="3.5" r="1.2"/><circle cx="10.5" cy="3.5" r="1.2"/><circle cx="5.5" cy="8" r="1.2"/><circle cx="10.5" cy="8" r="1.2"/><circle cx="5.5" cy="12.5" r="1.2"/><circle cx="10.5" cy="12.5" r="1.2"/></svg>
        </span>
        <div class="page-item-info">
          <div class="page-item-name"><span class="page-item-title">${escapeHtml(p.name)}</span></div>
          <div class="page-item-sub"><span class="page-item-sub-text">${escapeHtml(subParts.join(" · "))}</span>${sharedMetaHtml}</div>
        </div>
        <div class="page-item-actions">
          <button type="button" class="page-act-btn act-dup" title="Duplicate Page" aria-label="Duplicate ${escapeAttr(p.name)}">
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>
          </button>
          <button type="button" class="page-act-btn danger act-del" title="${isShared ? "Remove from this device" : "Delete Page"}" aria-label="${isShared ? "Remove" : "Delete"} ${escapeAttr(p.name)}" ${pages.length <= 1 ? "disabled" : ""}>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/></svg>
          </button>
        </div>
      `;
      div.addEventListener("dragstart", (ev) => {
        if (ev.target.closest && ev.target.closest(".page-act-btn")) {
          ev.preventDefault();
          return;
        }
        draggedPageId = p.id;
        div.classList.add("dragging");
        if (ev.dataTransfer) {
          ev.dataTransfer.effectAllowed = "move";
          ev.dataTransfer.setData("text/plain", p.id);
        }
      });
      div.addEventListener("dragend", () => {
        draggedPageId = null;
        list.querySelectorAll(".page-item").forEach((el) => el.classList.remove("dragging", "drop-before", "drop-after"));
      });
      div.addEventListener("dragover", (ev) => {
        if (!draggedPageId || draggedPageId === p.id) return;
        ev.preventDefault();
        if (ev.dataTransfer) ev.dataTransfer.dropEffect = "move";
        const rect = div.getBoundingClientRect();
        const isAfter = ev.clientY > rect.top + rect.height / 2;
        list.querySelectorAll(".page-item").forEach((el) => el.classList.remove("drop-before", "drop-after"));
        div.classList.add(isAfter ? "drop-after" : "drop-before");
      });
      div.addEventListener("dragleave", () => {
        div.classList.remove("drop-before", "drop-after");
      });
      div.addEventListener("drop", (ev) => {
        ev.preventDefault();
        const srcId = draggedPageId || (ev.dataTransfer && ev.dataTransfer.getData("text/plain"));
        list.querySelectorAll(".page-item").forEach((el) => el.classList.remove("dragging", "drop-before", "drop-after"));
        if (!srcId || srcId === p.id) return;
        const arr = [...currentPages()];
        const fromIdx = arr.findIndex((item) => item.id === srcId);
        let toIdx = arr.findIndex((item) => item.id === p.id);
        if (fromIdx === -1 || toIdx === -1) return;
        const rect = div.getBoundingClientRect();
        const insertAfter = ev.clientY > rect.top + rect.height / 2;
        const [moved] = arr.splice(fromIdx, 1);
        toIdx = arr.findIndex((item) => item.id === p.id);
        arr.splice(insertAfter ? toIdx + 1 : toIdx, 0, moved);
        setCurrentPages(arr);
        renderPages();
        markDirty(true, true);
        showToast(`Moved "${moved.name}"`);
      });
      div.addEventListener("click", (ev) => {
        if (ev.target.closest(".page-act-btn")) return;
        if (previewOverlayActive) clearPreviewOverlay();
        activePageId = p.id;
        saveUiPrefs({ activePageId });
        selectedWidgetId = null;
        needsPngRender = true;
        syncDeviceUi();
        renderPages();
        renderCanvas();
        renderInspector();
      });
      div.addEventListener("keydown", (ev) => {
        if (ev.target !== div) return;
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          div.click();
          return;
        }
        if (ev.altKey && (ev.key === "ArrowUp" || ev.key === "ArrowDown") && pages.length > 1) {
          ev.preventDefault();
          const arr = [...currentPages()];
          const visIdx = pages.findIndex((x) => x.id === p.id);
          const swapVisIdx = ev.key === "ArrowUp" ? visIdx - 1 : visIdx + 1;
          if (swapVisIdx < 0 || swapVisIdx >= pages.length) return;
          const targetId = pages[swapVisIdx].id;
          const fromIdx = arr.findIndex((x) => x.id === p.id);
          const toIdx = arr.findIndex((x) => x.id === targetId);
          if (fromIdx === -1 || toIdx === -1) return;
          const [moved] = arr.splice(fromIdx, 1);
          arr.splice(toIdx, 0, moved);
          setCurrentPages(arr);
          renderPages();
          markDirty(true, true);
          const nextEl = $("#page-list")?.querySelector(`.page-item[data-page-id="${CSS.escape(p.id)}"]`);
          if (nextEl) nextEl.focus();
          showToast(`Moved "${moved.name}" ${ev.key === "ArrowUp" ? "up" : "down"}`);
        }
      });
      div.querySelector(".act-dup").addEventListener("click", async (ev) => {
        ev.stopPropagation();
        const ok = await confirmAction({
          title: "Duplicate Page",
          message: `Create a duplicate copy of "${p.name}"?`,
          confirmLabel: "Duplicate",
          danger: false,
        });
        if (!ok) return;
        const copy = structuredClone(p);
        copy.id = uid("page");
        copy.name = `${p.name} Copy`;
        copy.widgets.forEach((w) => (w.id = uid("w")));
        currentPages().push(copy);
        if (curDev && Array.isArray(curDev.page_ids) && curDev.page_ids.length > 0) {
          curDev.page_ids.push(copy.id);
        }
        activePageId = copy.id;
        selectedWidgetId = null;
        renderDevicePicker();
        renderPages();
        renderCanvas();
        renderInspector();
        markDirty(true, true);
        showToast(`Duplicated "${p.name}"`);
      });
      div.querySelector(".act-del").addEventListener("click", async (ev) => {
        ev.stopPropagation();
        if (pages.length <= 1) return;
        const assignedDevs = curDev ? devicesForPage(p.id, curDev.kind) : [];
        let removeFromAll = false;
        if (assignedDevs.length > 1 && curDev) {
          const canDeleteAll = currentPages().length > 1;
          const devNames = assignedDevs.map((d) => d.name || d.id).join(", ");
          const choice = await confirmAction({
            title: "Remove Shared Page",
            message: `"${p.name}" is shared across ${assignedDevs.length} devices (${devNames}). Remove it only from "${curDev.name}", or permanently remove it from all devices?`,
            confirmLabel: `Remove from ${curDev.name}`,
            danger: false,
            altLabel: canDeleteAll ? "Remove from All" : "",
            altDanger: true,
          });
          if (!choice) return;
          if (choice !== "alt") {
            if (!setDevicePageAssigned(curDev, p.id, false)) return;
            if (activePageId === p.id) {
              const nextVis = visiblePagesForActiveDevice();
              activePageId = nextVis.length ? nextVis[0].id : null;
              selectedWidgetId = null;
            }
            renderDevicePicker();
            renderPages();
            renderCanvas();
            renderInspector();
            markDirty(true, true);
            showToast(`Removed "${p.name}" from ${curDev.name}`);
            return;
          }
          removeFromAll = true;
        }
        if (!removeFromAll) {
          const ok = await confirmAction({
            title: "Delete Page",
            message: `Permanently delete "${p.name}" and its ${p.widgets.length} widget(s)?`,
            confirmLabel: "Delete Page",
            danger: true,
          });
          if (!ok) return;
        }
        setCurrentPages(currentPages().filter((item) => item.id !== p.id));
        if (curDev) {
          devicesOfClass(curDev.kind).forEach((d) => {
            if (Array.isArray(d.page_ids) && d.page_ids.length > 0) {
              d.page_ids = d.page_ids.filter((pid) => pid !== p.id);
            }
          });
        }
        if (activeDevice === "kindle" && config.display && config.display.standby_page_id === p.id) {
          config.display.standby_page_id = "";
        }
        if (activePageId === p.id) {
          const nextVis = visiblePagesForActiveDevice();
          activePageId = nextVis.length ? nextVis[0].id : (currentPages()[0] ? currentPages()[0].id : null);
          selectedWidgetId = null;
        }
        renderDevicePicker();
        renderPages();
        renderCanvas();
        renderInspector();
        markDirty(true, true);
        showToast(removeFromAll ? `Removed "${p.name}" from all devices` : `Deleted "${p.name}"`);
      });
      list.appendChild(div);
    });

    // Optional "+ Link Existing Page" bar when multiple devices exist in this class and unassigned pages are available
    const linkBar = $("#page-link-bar");
    if (linkBar && curDev) {
      const classDevs = devicesOfClass(curDev.kind);
      const visIds = new Set(pages.map((x) => x.id));
      const unassigned = allClassPages.filter((x) => !visIds.has(x.id));
      if (classDevs.length > 1 && unassigned.length > 0) {
        linkBar.classList.remove("hidden");
        linkBar.innerHTML = `
          <select id="link-existing-page-sel" aria-label="Link existing page to ${escapeAttr(curDev.name)}">
            ${unassigned.map((u) => `<option value="${escapeAttr(u.id)}">${escapeHtml(u.name)}</option>`).join("")}
          </select>
          <button type="button" class="btn btn-secondary btn-sm" id="btn-link-existing-page">+ Link</button>
        `;
        $("#btn-link-existing-page").addEventListener("click", () => {
          const targetId = $("#link-existing-page-sel").value;
          if (!targetId) return;
          setDevicePageAssigned(curDev, targetId, true);
          activePageId = targetId;
          saveUiPrefs({ activePageId });
          renderDevicePicker();
          renderPages();
          renderCanvas();
          renderInspector();
          markDirty(true, true);
          const linked = allClassPages.find((x) => x.id === targetId);
          showToast(`Linked "${linked ? linked.name : targetId}" to ${curDev.name}`);
        });
      } else {
        linkBar.classList.add("hidden");
        linkBar.innerHTML = "";
      }
    }

    renderPageSharingSection($("#page-sharing-slot"), cur);
  }

  function renderPageSharingSection(container, page) {
    if (!container) return;
    const curDev = activeDeviceProfile();
    if (!page || !curDev) {
      container.innerHTML = "";
      return;
    }
    const sameClass = devicesOfClass(curDev.kind);
    const otherKind = curDev.kind === "tablet" ? "eink" : "tablet";
    const otherClass = devicesOfClass(otherKind);
    const assignedDevs = devicesForPage(page.id, curDev.kind);
    const isShared = assignedDevs.length > 1;
    container.innerHTML = `
      <div class="insp-section-head" style="margin:0;">
        <span class="lbl-help">Sharing${helpTipHtml("Live-share this page across devices of the same display class (edit once, updates everywhere), fork an independent copy, or copy & adapt it to another display class.", "Sharing")}</span>
      </div>
      ${sameClass.length > 1 ? `
        <div class="muted" style="font-size:11px;">Shown on (${curDev.kind === "tablet" ? "Tablet / Kiosk" : "E-Ink"} devices):</div>
        <div class="device-share-list" id="pbg-share-list">
          ${sameClass.map((d) => {
            const on = deviceHasPage(d, page.id);
            const dims = deviceEffectiveDims(d);
            return `
              <label class="device-share-row">
                <span class="device-share-row-left">
                  <input type="checkbox" data-share-dev="${escapeAttr(d.id)}" ${on ? "checked" : ""}>
                  <span>${escapeHtml(d.name || d.id)}</span>
                </span>
                <span class="device-share-row-meta">${dims.w}×${dims.h}</span>
              </label>`;
          }).join("")}
        </div>
        ${isShared ? `
          <button type="button" class="btn btn-secondary btn-sm" id="btn-fork-page" style="width:100%;">Fork Copy for ${escapeHtml(curDev.name)}</button>
        ` : ""}
      ` : ""}
      ${otherClass.length ? `
        <label style="display:flex;flex-direction:column;gap:4px;">
          <span class="muted" style="font-size:11px;">Copy &amp; Adapt to ${otherKind === "tablet" ? "Tablet / Kiosk" : "E-Ink"}:</span>
          <div style="display:flex;gap:6px;align-items:center;">
            <select id="pbg-adapt-target" style="flex:1;min-width:0;">
              ${otherClass.map((d) => `<option value="${escapeAttr(d.id)}">${escapeHtml(d.name || d.id)}</option>`).join("")}
            </select>
            <button type="button" class="btn btn-secondary btn-sm" id="btn-adapt-page">Copy</button>
          </div>
        </label>
      ` : ""}
    `;
    upgradeHelpTooltips(container);

    container.querySelectorAll("[data-share-dev]").forEach((cb) => {
      cb.addEventListener("change", () => {
        const targetId = cb.getAttribute("data-share-dev");
        const targetDev = getDevices().find((d) => d.id === targetId);
        if (!targetDev) return;
        const ok = setDevicePageAssigned(targetDev, page.id, cb.checked);
        if (!ok) {
          cb.checked = !cb.checked;
          return;
        }
        if (targetDev.id === curDev.id && !cb.checked) {
          const nextVis = visiblePagesForActiveDevice();
          if (nextVis.length) {
            activePageId = nextVis[0].id;
            saveUiPrefs({ activePageId });
          }
        }
        renderDevicePicker();
        renderPages();
        renderCanvas();
        renderInspector();
        markDirty(true, true);
        showToast(cb.checked ? `Shared "${page.name}" with ${targetDev.name}` : `Unassigned "${page.name}" from ${targetDev.name}`);
      });
    });

    const forkBtn = container.querySelector("#btn-fork-page");
    if (forkBtn) {
      forkBtn.addEventListener("click", () => {
        const fork = structuredClone(page);
        fork.id = uid("page");
        fork.name = `${page.name} (${curDev.name})`;
        fork.widgets.forEach((w) => (w.id = uid("w")));
        currentPages().push(fork);
        setDevicePageAssigned(curDev, fork.id, true);
        setDevicePageAssigned(curDev, page.id, false);
        activePageId = fork.id;
        saveUiPrefs({ activePageId });
        selectedWidgetId = null;
        renderDevicePicker();
        renderPages();
        renderCanvas();
        renderInspector();
        markDirty(true, true);
        showToast(`Forked "${page.name}" for ${curDev.name}`);
      });
    }

    const adaptBtn = container.querySelector("#btn-adapt-page");
    if (adaptBtn) {
      adaptBtn.addEventListener("click", async () => {
        const targetId = container.querySelector("#pbg-adapt-target")?.value;
        const targetDev = getDevices().find((d) => d.id === targetId);
        if (!targetDev) return;
        const adapted = structuredClone(page);
        adapted.id = uid("page");
        adapted.name = `${page.name} (${targetDev.kind === "tablet" ? "Kiosk" : "E-Ink"})`;
        adapted.theme = null;
        if (targetDev.kind === "eink") {
          if (adapted.background && adapted.background.kind === "video") {
            adapted.background.kind = "none";
            adapted.background.video_id = "";
          }
          adapted.widgets = (adapted.widgets || [])
            .filter((w) => w.type !== "kiosk_launcher" && w.type !== "kiosk_games")
            .map((w) => {
              w.id = uid("w");
              if (w.backdrop === "glass") w.backdrop = "solid";
              w.card_tint = "neutral";
              w.accent_color = "";
              return w;
            });
          if (adapted.status_bar) {
            adapted.status_bar.backdrop = "solid";
            adapted.status_bar.card_tint = "neutral";
            adapted.status_bar.accent_color = "";
          }
        } else {
          adapted.widgets = (adapted.widgets || [])
            .filter((w) => w.type !== "battery")
            .map((w) => {
              w.id = uid("w");
              return w;
            });
          if (adapted.status_bar) {
            adapted.status_bar.backdrop = "glass";
            adapted.status_bar.show_frontlight = false;
          }
        }
        const destPool = allPagesOfClass(targetDev.kind);
        destPool.push(adapted);
        if (Array.isArray(targetDev.page_ids) && targetDev.page_ids.length > 0) {
          targetDev.page_ids.push(adapted.id);
        }
        renderDevicePicker();
        await saveConfig(true);
        showToast(`Copied & adapted "${page.name}" to ${targetDev.name}`);
      });
    }
  }

  function renderPagesLight() {
    updateStagePageNav();
    const items = $("#page-list").children;
    const curDev = activeDeviceProfile();
    const pages = visiblePagesForActiveDevice();
    pages.forEach((p, idx) => {
      if (!items[idx]) return;
      const sched = (p.schedule.start_hour === 0 && p.schedule.end_hour === 24)
        ? "All day"
        : `${String(p.schedule.start_hour).padStart(2, "0")}:00–${String(p.schedule.end_hour).padStart(2, "0")}:00`;
      const isStandby = activeDevice === "kindle" && !!(config.display && config.display.standby_page_id === p.id);
      const sharedDevs = curDev ? devicesForPage(p.id, curDev.kind) : [];
      const isShared = sharedDevs.length > 1;
      const sharedNames = sharedDevs.map((d) => d.name || d.id).join(", ");
      const sharedMetaHtml = isShared
        ? `<span class="page-shared-meta" title="Shared across ${sharedDevs.length} devices: ${escapeAttr(sharedNames)}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/><path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/></svg>${sharedDevs.length}</span>`
        : "";
      const subParts = [p.enabled ? sched : "Disabled"];
      if (isStandby) subParts.push("Standby");
      subParts.push(`${p.widgets.length} ${p.widgets.length === 1 ? "card" : "cards"}`);
      const nameEl = items[idx].querySelector(".page-item-name");
      const subEl = items[idx].querySelector(".page-item-sub");
      if (nameEl) {
        nameEl.innerHTML = `<span class="page-item-title">${escapeHtml(p.name)}</span>`;
      }
      if (subEl) subEl.innerHTML = `<span class="page-item-sub-text">${escapeHtml(subParts.join(" · "))}</span>${sharedMetaHtml}`;
    });
  }

  function renderTouchZonesOverlay() {
    const wrap = $("#touch-zones-overlay");
    if (!wrap) return;
    const show = $("#toggle-touch-zones") && $("#toggle-touch-zones").checked && viewMode === "edit";
    wrap.classList.toggle("hidden", !show);
    if (!show || !config || !config.gestures || !config.gestures.enabled) {
      wrap.innerHTML = "";
      return;
    }
    const shortLabels = {
      open_settings: "Settings",
      open_page_chooser: "Pages",
      next_page: "Next",
      prev_page: "Prev",
      refresh: "Refresh",
      cycle_frontlight: "Light",
      toggle_theme: "Theme",
      cycle_orientation: "Rotate",
      jump_watchface: "Page",
      exit_dashboard: "Exit",
    };
    const g = config.gestures;
    const corners = [
      ["tl", g.hot_corner_tl],
      ["tr", g.hot_corner_tr],
      ["bl", g.hot_corner_bl],
      ["br", g.hot_corner_br],
    ];
    wrap.innerHTML = corners
      .filter(([, act]) => act && act !== "disabled")
      .map(([pos, act]) =>
        `<div class="tz-zone tz-zone-${pos}"><span class="tz-zone-lbl">${escapeHtml(shortLabels[act] || act)}</span></div>`
      )
      .join("");
  }

  /* ---------- Combined Live HTML + Interactive 12x16 Snap Grid ---------- */
  function renderCanvas() {
    const isPng = viewMode === "png";
    $("#png-preview-wrap").classList.toggle("hidden", !isPng);
    $("#grid-canvas").classList.toggle("hidden", isPng);
    $("#html-preview").classList.toggle("hidden", isPng);
    document.querySelectorAll(".stage-controls-designer").forEach((el) => el.classList.toggle("hidden", isPng));
    renderTouchZonesOverlay();

    if (isPng) {
      if (needsPngRender || dirty) {
        renderAndShowLivePng();
      } else {
        loadPngPreview();
      }
      return;
    }

    loadHtmlPreview();
    renderGridOverlay();
  }

  function renderGridOverlay() {
    const canvas = $("#grid-canvas");
    const { innerW, innerH } = logicalStageDims();
    applyCanvasInset();

    canvas.innerHTML = "";
    const page = activePage();
    if (!page) return;

    page.widgets.forEach((w) => {
      ensureWidgetPct(w);
      const el = document.createElement("div");
      el.className = `grid-widget${w.id === selectedWidgetId ? " selected" : ""}`;
      el.dataset.id = w.id;
      applyWidgetBox(el, w);
      const pxW = Math.round((w.w_pct / 100) * innerW);
      const pxH = Math.round((w.h_pct / 100) * innerH);
      if (w.type === "status_bar") {
        el.innerHTML = "";
      } else {
        el.innerHTML = `
          <div class="rh rh-n" data-dir="n"></div>
          <div class="rh rh-s" data-dir="s"></div>
          <div class="rh rh-e" data-dir="e"></div>
          <div class="rh rh-w" data-dir="w"></div>
          <div class="rh rh-nw" data-dir="nw"></div>
          <div class="rh rh-ne" data-dir="ne"></div>
          <div class="rh rh-sw" data-dir="sw"></div>
          <div class="rh rh-se" data-dir="se"></div>
        `;
      }

      el.addEventListener("pointerdown", (e) => {
        const rh = e.target.closest(".rh");
        if (rh) {
          startResize(e, w, el, rh.dataset.dir);
        } else {
          startDrag(e, w, el);
        }
      });

      canvas.appendChild(el);
    });
    renderAiArtProgressBadges();
  }

  function applyWidgetBox(el, w) {
    ensureWidgetPct(w);
    const { pad, padTop, padBottom, gap, scale } = logicalStageDims();
    if (w.type === "status_bar") {
      const padScaled = pad * scale;
      const padTopScaled = padTop * scale;
      const padBotScaled = padBottom * scale;
      const hScaled = 46 * scale;
      const isBot = w.settings && w.settings.position === "bottom";
      el.style.left = `${(-padScaled).toFixed(1)}px`;
      el.style.width = `calc(100% + ${(2 * padScaled).toFixed(1)}px)`;
      el.style.height = `${hScaled.toFixed(1)}px`;
      if (isBot) {
        el.style.top = "auto";
        el.style.bottom = `${(-padBotScaled).toFixed(1)}px`;
      } else {
        el.style.bottom = "auto";
        el.style.top = `${(-padTopScaled).toFixed(1)}px`;
      }
      el.style.zIndex = String(Math.max(20, w.z_index ?? 20));
      return;
    }
    const halfGap = (gap / 2) * scale;
    const gapScaled = gap * scale;
    el.style.bottom = "auto";
    el.style.left = `calc(${w.x_pct.toFixed(4)}% + ${halfGap.toFixed(1)}px)`;
    el.style.top = `calc(${w.y_pct.toFixed(4)}% + ${halfGap.toFixed(1)}px)`;
    el.style.width = `calc(${w.w_pct.toFixed(4)}% - ${gapScaled.toFixed(1)}px)`;
    el.style.height = `calc(${w.h_pct.toFixed(4)}% - ${gapScaled.toFixed(1)}px)`;
    el.style.zIndex = String(w.z_index ?? 1);
  }

  function formatWidgetSubtitle(w) {
    if (!w) return "";
    const name = (w.title || "").trim() || defaultTitle(w.type);
    if (w.type === "status_bar") {
      const posLbl = (w.settings && w.settings.position === "bottom") ? "Bottom" : "Top";
      return `${name} · ${posLbl}`;
    }
    ensureWidgetPct(w);
    const { innerW, innerH } = logicalStageDims();
    const pxW = Math.round((w.w_pct / 100) * innerW);
    const pxH = Math.round((w.h_pct / 100) * innerH);
    return `${name} · ${pxW}×${pxH}px · z${w.z_index ?? 1}`;
  }

  function updateWidgetPill(_el, w) {
    if (!w || w.id !== selectedWidgetId) return;
    const subEl = $("#inspector-subtitle");
    if (subEl) subEl.textContent = formatWidgetSubtitle(w);
  }

  function clearSnapGuides() {
    const g = $("#snap-guides");
    if (g) g.innerHTML = "";
  }

  function renderSnapGuides(vLines, hLines) {
    const g = $("#snap-guides");
    if (!g) return;
    g.innerHTML = "";
    const seenV = new Set();
    vLines.forEach((item) => {
      const pct = typeof item === "object" ? item.pos : item;
      const isCenter = typeof item === "object" && item.kind === "center";
      const key = `${pct.toFixed(2)}:${isCenter ? "c" : "e"}`;
      if (seenV.has(key)) return;
      seenV.add(key);
      const line = document.createElement("div");
      line.className = `snap-line-v${isCenter ? " snap-center" : ""}`;
      line.style.left = `${pct}%`;
      g.appendChild(line);
    });
    const seenH = new Set();
    hLines.forEach((item) => {
      const pct = typeof item === "object" ? item.pos : item;
      const isCenter = typeof item === "object" && item.kind === "center";
      const key = `${pct.toFixed(2)}:${isCenter ? "c" : "e"}`;
      if (seenH.has(key)) return;
      seenH.add(key);
      const line = document.createElement("div");
      line.className = `snap-line-h${isCenter ? " snap-center" : ""}`;
      line.style.top = `${pct}%`;
      g.appendChild(line);
    });
  }

  function collectSnapTargets(excludeId) {
    const xs = [
      { pos: 0, kind: "edge" },
      { pos: 25, kind: "center" },
      { pos: 33.333, kind: "center" },
      { pos: 50, kind: "center" },
      { pos: 66.667, kind: "center" },
      { pos: 75, kind: "center" },
      { pos: 100, kind: "edge" },
    ];
    const ys = [
      { pos: 0, kind: "edge" },
      { pos: 25, kind: "center" },
      { pos: 33.333, kind: "center" },
      { pos: 50, kind: "center" },
      { pos: 66.667, kind: "center" },
      { pos: 75, kind: "center" },
      { pos: 100, kind: "edge" },
    ];
    const ws = [];
    const hs = [];
    const page = activePage();
    if (!page) return { xs, ys, ws, hs };
    const others = [];
    page.widgets.forEach((other) => {
      if (other.id === excludeId) return;
      ensureWidgetPct(other);
      others.push(other);
      xs.push(
        { pos: other.x_pct, kind: "edge" },
        { pos: other.x_pct + other.w_pct / 2, kind: "center" },
        { pos: other.x_pct + other.w_pct, kind: "edge" }
      );
      ys.push(
        { pos: other.y_pct, kind: "edge" },
        { pos: other.y_pct + other.h_pct / 2, kind: "center" },
        { pos: other.y_pct + other.h_pct, kind: "edge" }
      );
      ws.push(other.w_pct);
      hs.push(other.h_pct);
    });
    // Midpoints between pairs of other widgets (for equal-spacing centering)
    for (let i = 0; i < others.length; i++) {
      for (let j = i + 1; j < others.length; j++) {
        const a = others[i], b = others[j];
        const aR = a.x_pct + a.w_pct, bR = b.x_pct + b.w_pct;
        if (aR < b.x_pct) xs.push({ pos: (aR + b.x_pct) / 2, kind: "center" });
        else if (bR < a.x_pct) xs.push({ pos: (bR + a.x_pct) / 2, kind: "center" });
        const aB = a.y_pct + a.h_pct, bB = b.y_pct + b.h_pct;
        if (aB < b.y_pct) ys.push({ pos: (aB + b.y_pct) / 2, kind: "center" });
        else if (bB < a.y_pct) ys.push({ pos: (bB + a.y_pct) / 2, kind: "center" });
      }
    }
    return { xs, ys, ws, hs };
  }

  function snapMove(x, y, w, h, targets, threshX, threshY) {
    const vLines = [];
    const hLines = [];
    let bestDx = threshX + 1;
    let snapX = x;
    const xAnchors = [
      { pos: x, kind: "edge" },
      { pos: x + w / 2, kind: "center" },
      { pos: x + w, kind: "edge" },
    ];
    for (const tx of targets.xs) {
      for (const a of xAnchors) {
        const d = tx.pos - a.pos;
        if (Math.abs(d) < Math.abs(bestDx)) {
          bestDx = d;
          snapX = x + d;
        }
      }
    }
    if (Math.abs(bestDx) <= threshX) {
      x = Math.max(0, Math.min(100 - w, snapX));
    }

    let bestDy = threshY + 1;
    let snapY = y;
    const yAnchors = [
      { pos: y, kind: "edge" },
      { pos: y + h / 2, kind: "center" },
      { pos: y + h, kind: "edge" },
    ];
    for (const ty of targets.ys) {
      for (const a of yAnchors) {
        const d = ty.pos - a.pos;
        if (Math.abs(d) < Math.abs(bestDy)) {
          bestDy = d;
          snapY = y + d;
        }
      }
    }
    if (Math.abs(bestDy) <= threshY) {
      y = Math.max(0, Math.min(100 - h, snapY));
    }

    // Show ALL simultaneously aligned edge & center guides
    const tol = 0.12;
    const finalX = [
      { pos: x, kind: "edge" },
      { pos: x + w / 2, kind: "center" },
      { pos: x + w, kind: "edge" },
    ];
    for (const tx of targets.xs) {
      for (const a of finalX) {
        if (Math.abs(tx.pos - a.pos) <= tol) {
          vLines.push({ pos: tx.pos, kind: (tx.kind === "center" || a.kind === "center") ? "center" : "edge" });
        }
      }
    }
    const finalY = [
      { pos: y, kind: "edge" },
      { pos: y + h / 2, kind: "center" },
      { pos: y + h, kind: "edge" },
    ];
    for (const ty of targets.ys) {
      for (const a of finalY) {
        if (Math.abs(ty.pos - a.pos) <= tol) {
          hLines.push({ pos: ty.pos, kind: (ty.kind === "center" || a.kind === "center") ? "center" : "edge" });
        }
      }
    }
    return { x, y, vLines, hLines };
  }

  function snapEdge(val, list, thresh, fixedOpposite = null, matchSizes = null, isMaxSide = true) {
    let best = thresh + 1;
    let out = val;
    let matched = null;
    for (const t of list) {
      const d = t.pos - val;
      if (Math.abs(d) < Math.abs(best)) {
        best = d;
        out = t.pos;
        matched = { pos: t.pos, kind: t.kind };
      }
    }
    // Also snap when resizing makes this widget's center align with a center target
    if (fixedOpposite !== null) {
      for (const t of list) {
        if (t.kind !== "center") continue;
        const neededVal = 2 * t.pos - fixedOpposite;
        const d = neededVal - val;
        if (Math.abs(d) < Math.abs(best)) {
          best = d;
          out = neededVal;
          matched = { pos: t.pos, kind: "center" };
        }
      }
      // Also snap to match another widget's exact width/height
      if (matchSizes && matchSizes.length) {
        for (const sz of matchSizes) {
          const neededVal = isMaxSide ? fixedOpposite + sz : fixedOpposite - sz;
          const d = neededVal - val;
          if (Math.abs(d) < Math.abs(best)) {
            best = d;
            out = neededVal;
            matched = { pos: neededVal, kind: "edge" };
          }
        }
      }
    }
    return Math.abs(best) <= thresh ? { val: out, guide: matched } : { val, guide: null };
  }

  function selectWidget(id) {
    selectedWidgetId = id;
    const page = activePage();
    document.querySelectorAll(".grid-widget").forEach((node) => {
      const isSel = node.dataset.id === id;
      node.classList.toggle("selected", isSel);
      const w = page && page.widgets.find((item) => item.id === node.dataset.id);
      if (w) node.style.zIndex = String(w.z_index ?? 1);
    });
    renderInspector();
  }

  function startDrag(e, w, el) {
    e.preventDefault();
    ensureWidgetPct(w);
    selectWidget(w.id);
    const canvasRect = $("#grid-canvas").getBoundingClientRect();
    const startX = e.clientX;
    const startY = e.clientY;
    const origX = w.x_pct;
    const origY = w.y_pct;
    const targets = collectSnapTargets(w.id);
    const threshX = (11 / canvasRect.width) * 100;
    const threshY = (11 / canvasRect.height) * 100;
    let moved = false;

    el.classList.add("dragging");
    el.setPointerCapture(e.pointerId);

    const onMove = (ev) => {
      const dxPct = ((ev.clientX - startX) / canvasRect.width) * 100;
      const dyPct = ((ev.clientY - startY) / canvasRect.height) * 100;
      if (w.type === "status_bar") {
        const ptrYPct = ((ev.clientY - canvasRect.top) / canvasRect.height) * 100;
        const nextPos = ptrYPct >= 50 ? "bottom" : "top";
        if (w.settings.position !== nextPos) {
          moved = true;
          w.settings.position = nextPos;
          ensureWidgetPct(w);
          applyCanvasInset();
          applyWidgetBox(el, w);
          updateWidgetPill(el, w);
          syncWidgetToIframe(w);
        }
        return;
      }
      let nx = Math.max(0, Math.min(100 - w.w_pct, origX + dxPct));
      let ny = Math.max(0, Math.min(100 - w.h_pct, origY + dyPct));

      const useSnap = $("#toggle-snap") && $("#toggle-snap").checked && !ev.shiftKey;
      if (useSnap) {
        const s = snapMove(nx, ny, w.w_pct, w.h_pct, targets, threshX, threshY);
        nx = Math.max(0, Math.min(100 - w.w_pct, s.x));
        ny = Math.max(0, Math.min(100 - w.h_pct, s.y));
        renderSnapGuides(s.vLines, s.hLines);
      } else {
        clearSnapGuides();
      }

      if (Math.abs(nx - w.x_pct) > 0.01 || Math.abs(ny - w.y_pct) > 0.01) {
        moved = true;
        w.x_pct = Number(nx.toFixed(3));
        w.y_pct = Number(ny.toFixed(3));
        applyWidgetBox(el, w);
        updateWidgetPill(el, w);
        syncWidgetToIframe(w);
      }
    };

    const onUp = () => {
      el.classList.remove("dragging");
      el.removeEventListener("pointermove", onMove);
      el.removeEventListener("pointerup", onUp);
      clearSnapGuides();
      renderInspector();
      if (moved) markDirty(w.type === "status_bar", true);
    };

    el.addEventListener("pointermove", onMove);
    el.addEventListener("pointerup", onUp);
  }

  function startResize(e, w, el, dir) {
    e.preventDefault();
    e.stopPropagation();
    ensureWidgetPct(w);
    selectWidget(w.id);
    const canvasRect = $("#grid-canvas").getBoundingClientRect();
    const startX = e.clientX;
    const startY = e.clientY;
    const origX = w.x_pct;
    const origY = w.y_pct;
    const origW = w.w_pct;
    const origH = w.h_pct;
    const targets = collectSnapTargets(w.id);
    const threshX = (11 / canvasRect.width) * 100;
    const threshY = (11 / canvasRect.height) * 100;
    const minW = 8;
    const minH = 5;
    let resized = false;

    el.classList.add("dragging");
    el.setPointerCapture(e.pointerId);

    const onMove = (ev) => {
      const dxPct = ((ev.clientX - startX) / canvasRect.width) * 100;
      const dyPct = ((ev.clientY - startY) / canvasRect.height) * 100;
      const useSnap = $("#toggle-snap") && $("#toggle-snap").checked && !ev.shiftKey;

      let left = origX;
      let right = origX + origW;
      let top = origY;
      let bottom = origY + origH;
      const vLines = [];
      const hLines = [];

      if (dir.includes("e")) {
        right = Math.max(left + minW, Math.min(100, origX + origW + dxPct));
        if (useSnap) {
          const s = snapEdge(right, targets.xs, threshX, left, targets.ws, true);
          if (s.guide !== null && s.val >= left + minW && s.val <= 100) { right = s.val; vLines.push(s.guide); }
        }
      }
      if (dir.includes("w")) {
        left = Math.max(0, Math.min(right - minW, origX + dxPct));
        if (useSnap) {
          const s = snapEdge(left, targets.xs, threshX, right, targets.ws, false);
          if (s.guide !== null && s.val <= right - minW && s.val >= 0) { left = s.val; vLines.push(s.guide); }
        }
      }
      if (dir.includes("s")) {
        bottom = Math.max(top + minH, Math.min(100, origY + origH + dyPct));
        if (useSnap) {
          const s = snapEdge(bottom, targets.ys, threshY, top, targets.hs, true);
          if (s.guide !== null && s.val >= top + minH && s.val <= 100) { bottom = s.val; hLines.push(s.guide); }
        }
      }
      if (dir.includes("n")) {
        top = Math.max(0, Math.min(bottom - minH, origY + dyPct));
        if (useSnap) {
          const s = snapEdge(top, targets.ys, threshY, bottom, targets.hs, false);
          if (s.guide !== null && s.val <= bottom - minH && s.val >= 0) { top = s.val; hLines.push(s.guide); }
        }
      }

      if (useSnap) renderSnapGuides(vLines, hLines);
      else clearSnapGuides();

      const nw = right - left;
      const nh = bottom - top;
      if (
        Math.abs(left - w.x_pct) > 0.01 ||
        Math.abs(top - w.y_pct) > 0.01 ||
        Math.abs(nw - w.w_pct) > 0.01 ||
        Math.abs(nh - w.h_pct) > 0.01
      ) {
        resized = true;
        w.x_pct = Number(left.toFixed(3));
        w.y_pct = Number(top.toFixed(3));
        w.w_pct = Number(nw.toFixed(3));
        w.h_pct = Number(nh.toFixed(3));
        applyWidgetBox(el, w);
        updateWidgetPill(el, w);
        syncWidgetToIframe(w);
      }
    };

    const onUp = () => {
      el.classList.remove("dragging");
      el.removeEventListener("pointermove", onMove);
      el.removeEventListener("pointerup", onUp);
      clearSnapGuides();
      renderInspector();
      if (resized) {
        // Reload iframe only for server-sized SVG/paginated widgets (instant via 5-min cache)
        const needsServerReflow = ["hourly_weather", "photo", "calendar", "feeds", "todos", "stocks"].includes(w.type);
        markDirty(needsServerReflow, true);
      }
    };

    el.addEventListener("pointermove", onMove);
    el.addEventListener("pointerup", onUp);
  }

  function applyPreviewThemeToIframe() {
    const iframe = $("#html-preview");
    const doc = iframe && iframe.contentDocument;
    if (!doc || !doc.body) return;
    if (activeDevice === "tablet" && previewTheme === "auto") return;
    const page = activePage();
    const effTheme = (page && page.theme) || (config && config.display && config.display.theme) || "light";
    let isDark = false;
    if (previewTheme === "dark") {
      isDark = true;
    } else if (previewTheme === "light") {
      isDark = false;
    } else {
      if (effTheme === "dark") {
        isDark = true;
      } else if (effTheme === "auto" && config && config.schedule && config.schedule.quiet_hours && config.schedule.quiet_hours.enabled) {
        const hr = new Date().getHours();
        const s = config.schedule.quiet_hours.start_hour;
        const e = config.schedule.quiet_hours.end_hour;
        isDark = s < e ? (hr >= s && hr < e) : (s > e ? (hr >= s || hr < e) : false);
      }
    }
    doc.body.classList.toggle("theme-dark", isDark);
    doc.body.classList.toggle("theme-light", !isDark);
    if (activeDevice !== "tablet") {
      doc.body.classList.toggle("eink-orchard", effTheme === "orchard_os");
      doc.body.classList.toggle("eink-antique", effTheme === "antique_os");
      doc.body.classList.toggle("eink-broadsheet", effTheme === "broadsheet");
    }
  }

  let altHeld = false;
  let interactPinned = false;
  let previewOverlayActive = false;

  function updateInteractUi() {
    const screen = $("#kindle-screen");
    if (!screen) return;
    const active = viewMode === "edit" && (altHeld || interactPinned || previewOverlayActive);
    screen.classList.toggle("interact-active", active);
  }

  async function clearPreviewOverlay() {
    if (!previewOverlayActive) return;
    previewOverlayActive = false;
    updateInteractUi();
    try {
      await apiFetch("/preview/clear-overlay", { method: "POST" });
    } catch {
      /* ignore */
    }
  }

  function loadHtmlPreview(fresh = false, includeOverlay = false) {
    const page = activePage();
    if (!page) return;
    if (fresh) setSyncPill("Fetching live data…", "busy");
    const iframe = $("#html-preview");
    iframe.onload = () => {
      applyPreviewThemeToIframe();
      if (!saveInFlight && !dirty) setSyncPill("Saved", "ok");
    };
    const params = [];
    const curDev = activeDeviceProfile();
    params.push(`device=${activeDevice}`);
    if (curDev && curDev.id) params.push(`device_id=${encodeURIComponent(curDev.id)}`);
    if (activeDevice === "tablet" && curDev) {
      const eff = deviceEffectiveDims(curDev);
      params.push(`vw=${eff.w}`);
      params.push(`vh=${eff.h}`);
    } else if (activeDevice === "kindle" && curDev && curDev.color_eink) {
      params.push("color_eink=1");
    }
    if (fresh) params.push("fresh=1");
    if (activeDevice === "kindle" && (includeOverlay || previewOverlayActive)) params.push("overlay=1");
    if (previewTheme === "light" || previewTheme === "dark") params.push(`theme=${previewTheme}`);
    if (activeDevice === "kindle" && curDev) {
      const orient = curDev.id === "default-eink" ? (config?.display?.orientation || curDev.orientation) : curDev.orientation;
      if (orient) params.push(`orientation=${encodeURIComponent(orient)}`);
    }
    params.push(`t=${Date.now()}`);
    iframe.src = `${API_BASE}/render-html/${encodeURIComponent(page.id)}?${params.join("&")}`;
  }

  function loadPngPreview() {
    const img = $("#png-preview");
    setPngLoading(true);
    img.onload = () => setPngLoading(false);
    img.onerror = () => setPngLoading(false);
    img.src = `${API_BASE}/preview.png?t=${Date.now()}`;
  }

  function ensurePageBackground(page) {
    if (!page.background) {
      page.background = {
        kind: "none",
        opacity: 1.0,
        brightness: 1.0,
        blur_px: 0,
        fit: "cover",
        rotation: "daily",
        dither: true,
        show_caption: false,
        photo_id: "",
        rss_url: "",
      };
    }
    return page.background;
  }

  const PHOTO_BG_KINDS = new Set([
    "uploaded", "bing", "nasa_apod", "artic", "met", "wikimedia", "xkcd", "rss_image",
    "ai_art", "ai_weather_art", "ai_comic",
  ]);
  const LIVE_FEED_BG_KINDS = PHOTO_BG_KINDS;

  const BG_CATEGORIES = [
    {
      id: "video",
      label: "Motion & Video (Tablet)",
      tabletOnly: true,
      items: [{ kind: "video", label: "Video Wallpaper" }],
    },
    {
      id: "mcm",
      label: "Mid-Century Modern",
      items: [
        { kind: "mcm_bauhaus", label: "Bauhaus Blocks" },
        { kind: "mcm_breezeblock", label: "Breeze-Block" },
        { kind: "mcm_walnut", label: "Walnut & Brass" },
        { kind: "mcm_starburst", label: "Atomic Starbursts" },
      ],
    },
    {
      id: "art",
      label: "Vector Digital Art",
      items: [
        { kind: "mountain_layers", label: "Mountain Horizon" },
        { kind: "bauhaus_geo", label: "Geometric Poster" },
        { kind: "wave_ribbons", label: "Silk Waves" },
        { kind: "isometric_cubes", label: "Isometric Cubes" },
        { kind: "sunburst_halftone", label: "Halftone Sunburst" },
        { kind: "circuit_minimal", label: "Tech Circuitry" },
        { kind: "zen_ripples", label: "Zen Ripples" },
      ],
    },
    {
      id: "grids",
      label: "Minimal Utility Grids",
      items: [
        { kind: "dots", label: "Dot Grid" },
        { kind: "grid", label: "Graph Grid" },
        { kind: "ruled", label: "Notebook Ruled" },
        { kind: "hatch", label: "Diagonal Hatch" },
        { kind: "topo", label: "Topo Contours" },
        { kind: "stars", label: "Starfield" },
        { kind: "botanical", label: "Botanical Line" },
      ],
    },
    {
      id: "photos",
      label: "Photos & Live Feeds",
      items: [
        { kind: "uploaded", label: "Uploaded Photos" },
        { kind: "bing", label: "Bing Daily" },
        { kind: "nasa_apod", label: "NASA APOD" },
        { kind: "artic", label: "Art Inst. Chicago" },
        { kind: "met", label: "The Met Museum" },
        { kind: "wikimedia", label: "Wikimedia Daily" },
        { kind: "xkcd", label: "xkcd Comic" },
        { kind: "rss_image", label: "Custom RSS Feed" },
      ],
    },
    {
      id: "ai",
      label: "AI Art (Gemini)",
      items: [
        { kind: "ai_art", label: "Custom AI Art", aiOnly: true },
        { kind: "ai_weather_art", label: "Weather Artwork", aiOnly: true },
        { kind: "ai_comic", label: "Daily Comic", aiOnly: true },
      ],
    },
  ];

  function bgCategoryForKind(kind) {
    for (const cat of BG_CATEGORIES) {
      if (cat.items.some((it) => it.kind === kind)) return cat.id;
    }
    return "art";
  }

  function bgPreviewSvg(kind) {
    switch (kind) {
      case "video":
        return `<svg viewBox="0 0 80 50"><defs><linearGradient id="gv" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#1e3a5f"/><stop offset="100%" stop-color="#0f172a"/></linearGradient></defs><rect width="80" height="50" fill="url(#gv)"/><circle cx="40" cy="25" r="11" fill="rgba(255,255,255,0.16)" stroke="#38bdf8" stroke-width="1.5"/><polygon points="37,20 46,25 37,30" fill="#e2e8f0"/></svg>`;
      case "mcm_bauhaus":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#f3ead8"/><rect x="0" y="0" width="28" height="32" fill="#d95d39"/><circle cx="56" cy="22" r="14" fill="#dda137"/><rect x="28" y="32" width="52" height="18" fill="#2a6f72"/><rect x="0" y="32" width="28" height="18" fill="#2b2623"/></svg>`;
      case "mcm_breezeblock":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#f4efe4"/><g fill="none" stroke="#c89d66" stroke-width="1.6"><rect x="4" y="4" width="22" height="20"/><circle cx="15" cy="14" r="6"/><rect x="29" y="4" width="22" height="20"/><circle cx="40" cy="14" r="6"/><rect x="54" y="4" width="22" height="20"/><circle cx="65" cy="14" r="6"/><rect x="4" y="26" width="22" height="20"/><circle cx="15" cy="36" r="6"/><rect x="29" y="26" width="22" height="20"/><circle cx="40" cy="36" r="6"/><rect x="54" y="26" width="22" height="20"/><circle cx="65" cy="36" r="6"/></g></svg>`;
      case "mcm_walnut":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#2c1e16"/><g fill="#4a3222"><rect x="4" width="6" height="50"/><rect x="14" width="6" height="50"/><rect x="24" width="6" height="50"/><rect x="34" width="6" height="50"/><rect x="44" width="6" height="50"/><rect x="54" width="6" height="50"/><rect x="64" width="6" height="50"/></g><line x1="0" y1="25" x2="80" y2="25" stroke="#d4a359" stroke-width="2"/></svg>`;
      case "mcm_starburst":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#1e2426"/><g stroke="#dda137" stroke-width="1.4" stroke-linecap="round"><line x1="24" y1="12" x2="24" y2="30"/><line x1="15" y1="21" x2="33" y2="21"/><line x1="18" y1="15" x2="30" y2="27"/><line x1="30" y1="15" x2="18" y2="27"/></g><circle cx="24" cy="21" r="2.5" fill="#d95d39"/><g stroke="#2a9d8f" stroke-width="1.2" stroke-linecap="round"><line x1="58" y1="22" x2="58" y2="38"/><line x1="50" y1="30" x2="66" y2="30"/><line x1="52" y1="24" x2="64" y2="36"/><line x1="64" y1="24" x2="52" y2="36"/></g><circle cx="58" cy="30" r="2" fill="#f4efe4"/></svg>`;
      case "mountain_layers":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#e5e7eb"/><circle cx="62" cy="12" r="5" fill="#9ca3af"/><polygon points="0,36 22,16 44,34 62,20 80,36 80,50 0,50" fill="#9ca3af"/><polygon points="0,42 18,26 38,40 58,28 80,44 80,50 0,50" fill="#4b5563"/><polygon points="0,48 28,36 52,46 80,38 80,50 0,50" fill="#1f2937"/></svg>`;
      case "bauhaus_geo":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#f3f4f6"/><circle cx="26" cy="25" r="14" fill="#374151"/><polygon points="48,10 72,42 36,42" fill="#9ca3af"/><rect x="10" y="34" width="32" height="6" fill="#111827"/></svg>`;
      case "wave_ribbons":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#f3f4f6"/><path d="M0 16 Q20 6 40 16 T80 16" fill="none" stroke="#9ca3af" stroke-width="2"/><path d="M0 24 Q20 14 40 24 T80 24" fill="none" stroke="#6b7280" stroke-width="2.2"/><path d="M0 32 Q20 22 40 32 T80 32" fill="none" stroke="#374151" stroke-width="2.5"/><path d="M0 40 Q20 30 40 40 T80 40" fill="none" stroke="#111827" stroke-width="2"/></svg>`;
      case "isometric_cubes":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#e5e7eb"/><g transform="translate(24,10)"><polygon points="16,0 32,9 16,18 0,9" fill="#d1d5db"/><polygon points="0,9 16,18 16,34 0,25" fill="#6b7280"/><polygon points="32,9 16,18 16,34 32,25" fill="#374151"/></g></svg>`;
      case "sunburst_halftone":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#f3f4f6"/><g stroke="#4b5563" stroke-width="1.5"><line x1="40" y1="48" x2="6" y2="8"/><line x1="40" y1="48" x2="22" y2="4"/><line x1="40" y1="48" x2="40" y2="2"/><line x1="40" y1="48" x2="58" y2="4"/><line x1="40" y1="48" x2="74" y2="8"/></g><circle cx="40" cy="46" r="12" fill="#1f2937"/></svg>`;
      case "circuit_minimal":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#111827"/><g fill="none" stroke="#60a5fa" stroke-width="1.4"><path d="M6 14 H26 L34 22 H54"/><path d="M12 36 H36 L44 28 H70"/><path d="M40 6 V16"/></g><circle cx="54" cy="22" r="2.5" fill="#93c5fd"/><circle cx="70" cy="28" r="2.5" fill="#93c5fd"/><circle cx="12" cy="36" r="2.5" fill="#93c5fd"/></svg>`;
      case "zen_ripples":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#f3f4f6"/><g fill="none" stroke="#6b7280" stroke-width="1.2"><circle cx="40" cy="25" r="6"/><circle cx="40" cy="25" r="12"/><circle cx="40" cy="25" r="18"/><circle cx="40" cy="25" r="24"/></g><circle cx="40" cy="25" r="2.5" fill="#374151"/></svg>`;
      case "dots":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#f8fafc"/><g fill="#64748b">${[10,22,34,46,58,70].map((x)=>[10,20,30,40].map((y)=>`<circle cx="${x}" cy="${y}" r="1.4"/>`).join("")).join("")}</g></svg>`;
      case "grid":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#f8fafc"/><g stroke="#cbd5e1" stroke-width="1">${[16,32,48,64].map((x)=>`<line x1="${x}" y1="0" x2="${x}" y2="50"/>`).join("")}${[12,25,38].map((y)=>`<line x1="0" y1="${y}" x2="80" y2="${y}"/>`).join("")}</g></svg>`;
      case "ruled":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#f8fafc"/><g stroke="#94a3b8" stroke-width="1">${[10,18,26,34,42].map((y)=>`<line x1="0" y1="${y}" x2="80" y2="${y}"/>`).join("")}</g><line x1="14" y1="0" x2="14" y2="50" stroke="#f87171" stroke-width="1"/></svg>`;
      case "hatch":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#f8fafc"/><g stroke="#94a3b8" stroke-width="1.1">${[-30,-18,-6,6,18,30,42,54,66].map((x)=>`<line x1="${x}" y1="50" x2="${x+40}" y2="0"/>`).join("")}</g></svg>`;
      case "topo":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#f3f4f6"/><g fill="none" stroke="#64748b" stroke-width="1.2"><ellipse cx="32" cy="26" rx="10" ry="6"/><ellipse cx="32" cy="26" rx="18" ry="11"/><ellipse cx="36" cy="25" rx="28" ry="17"/><ellipse cx="58" cy="16" rx="12" ry="8"/></g></svg>`;
      case "stars":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#0f172a"/><g fill="#e2e8f0"><circle cx="14" cy="12" r="1.4"/><circle cx="28" cy="28" r="1"/><circle cx="42" cy="10" r="1.8"/><circle cx="56" cy="34" r="1.2"/><circle cx="68" cy="18" r="1.5"/><circle cx="20" cy="40" r="1.1"/><circle cx="48" cy="22" r="0.9"/><circle cx="72" cy="42" r="1.3"/></g></svg>`;
      case "botanical":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#f4f6f2"/><g fill="none" stroke="#4d7c5a" stroke-width="1.4" stroke-linecap="round"><path d="M18 46 Q34 26 56 8"/><path d="M28 34 Q18 28 16 18 Q26 20 28 34"/><path d="M40 22 Q54 22 60 16 Q50 12 40 22"/><path d="M34 28 Q46 32 52 38 Q40 38 34 28"/></g></svg>`;
      case "uploaded":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#1e293b"/><rect x="16" y="10" width="48" height="30" rx="3" fill="#334155" stroke="#94a3b8" stroke-width="1.2"/><circle cx="28" cy="20" r="3" fill="#fbbf24"/><polyline points="18,38 34,24 46,34 54,27 62,38" fill="none" stroke="#cbd5e1" stroke-width="1.5"/></svg>`;
      case "bing":
        return `<svg viewBox="0 0 80 50"><defs><linearGradient id="gb" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stop-color="#38bdf8"/><stop offset="100%" stop-color="#1e3a8a"/></linearGradient></defs><rect width="80" height="50" fill="url(#gb)"/><circle cx="56" cy="15" r="6" fill="#fde047"/><polygon points="0,50 28,24 52,42 66,30 80,50" fill="#0f172a" opacity="0.65"/></svg>`;
      case "nasa_apod":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#090d16"/><circle cx="38" cy="26" r="10" fill="#f97316"/><ellipse cx="38" cy="26" rx="22" ry="5" fill="none" stroke="#93c5fd" stroke-width="1.5" transform="rotate(-14 38 26)"/><circle cx="16" cy="12" r="1.2" fill="#fff"/><circle cx="66" cy="14" r="1.4" fill="#fff"/></svg>`;
      case "artic":
      case "met":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#27221d"/><rect x="18" y="8" width="44" height="34" rx="2" fill="#e7dec8" stroke="#b48a4e" stroke-width="2.5"/><circle cx="40" cy="22" r="6" fill="#8b5e3c"/><path d="M24 38 Q40 28 56 38" fill="#526b5c"/></svg>`;
      case "wikimedia":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#1e293b"/><circle cx="40" cy="25" r="13" fill="none" stroke="#94a3b8" stroke-width="1.5"/><ellipse cx="40" cy="25" rx="6" ry="13" fill="none" stroke="#94a3b8" stroke-width="1.2"/><line x1="27" y1="25" x2="53" y2="25" stroke="#94a3b8" stroke-width="1.2"/></svg>`;
      case "xkcd":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#f8fafc"/><rect x="8" y="8" width="64" height="34" fill="none" stroke="#0f172a" stroke-width="1.5"/><circle cx="32" cy="19" r="4" fill="none" stroke="#0f172a" stroke-width="1.4"/><path d="M32 23 V33 M26 27 L38 25 M32 33 L28 39 M32 33 L36 39" stroke="#0f172a" stroke-width="1.4" stroke-linecap="round"/></svg>`;
      case "rss_image":
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#1f2937"/><g fill="none" stroke="#fb923c" stroke-width="2.2" stroke-linecap="round"><path d="M26 36 A16 16 0 0 1 42 20"/><path d="M26 36 A26 26 0 0 1 52 10"/></g><circle cx="28" cy="34" r="3" fill="#fb923c"/></svg>`;
      case "ai_art":
      case "ai_weather_art":
      case "ai_comic":
        return `<svg viewBox="0 0 80 50"><defs><linearGradient id="gai" x1="0" y1="0" x2="1" y2="1"><stop offset="0%" stop-color="#312e81"/><stop offset="100%" stop-color="#0f172a"/></linearGradient></defs><rect width="80" height="50" fill="url(#gai)"/><path d="M40 11 L43 21 L53 24 L43 27 L40 37 L37 27 L27 24 L37 21 Z" fill="#60a5fa"/><path d="M58 10 L59.5 14 L63.5 15.5 L59.5 17 L58 21 L56.5 17 L52.5 15.5 L56.5 14 Z" fill="#a78bfa"/></svg>`;
      default:
        return `<svg viewBox="0 0 80 50"><rect width="80" height="50" fill="#1f2937"/></svg>`;
    }
  }

  function syncBackgroundToIframe(bg) {
    const iframe = $("#html-preview");
    const doc = iframe && iframe.contentDocument;
    if (!doc) return false;
    const el = doc.querySelector(".page-bg");
    if (!el) return false;
    if (el.classList.contains("page-bg-pattern")) {
      const blur = bg.blur_px ?? 0;
      el.style.opacity = String(bg.opacity ?? 1.0);
      el.style.filter = blur > 0 ? `blur(${blur}px)` : "";
      return true;
    }
    const img = el.querySelector(".page-bg-img, .page-bg-video");
    if (img) {
      const op = bg.opacity ?? 1.0;
      const br = bg.brightness ?? 1.0;
      const blur = bg.blur_px ?? 0;
      img.style.opacity = String(op);
      img.style.filter = `brightness(${br})${blur > 0 ? ` blur(${blur}px)` : ""}`;
      img.style.objectFit = bg.fit || "cover";
      if (blur > 0) {
        const pad = blur * 2 + 4;
        img.style.position = "absolute";
        img.style.inset = `-${pad}px`;
        img.style.width = `calc(100% + ${pad * 2}px)`;
        img.style.height = `calc(100% + ${pad * 2}px)`;
      } else {
        img.style.position = "";
        img.style.inset = "";
        img.style.width = "";
        img.style.height = "";
      }
      return true;
    }
    return false;
  }

  function renderPageBackgroundInspector(body) {
    const page = activePage();
    const titleEl = $("#inspector-title");
    const subEl = $("#inspector-subtitle");
    if (titleEl) titleEl.textContent = "Page Settings";
    if (subEl) subEl.textContent = page ? page.name : "";
    if (!page) {
      body.innerHTML = `<p class="muted">Select a page to configure its settings.</p>`;
      return;
    }
    const bg = ensurePageBackground(page);
    const sb = ensurePageStatusBar(page);
    const isTab = activeDevice === "tablet";
    const curIsStandby = !isTab && !!(config.display && config.display.standby_page_id === page.id);
    const curTheme = page.theme || "";
    const sec = pageSettingsSection;
    const isVideo = bg.kind === "video";
    const isPhoto = PHOTO_BG_KINDS.has(bg.kind) || isVideo;
    const isNone = bg.kind === "none";
    const opPct = Math.round((bg.opacity ?? 1.0) * 100);
    const brPct = Math.round((bg.brightness ?? 1.0) * 100);
    const blurPx = bg.blur_px ?? 0;

    body.innerHTML = `
      <div class="insp-pill-tabs" id="psec-tablist" role="tablist" aria-label="Page settings sections">
        <button type="button" class="insp-pill-tab${sec === "general" ? " active" : ""}" role="tab" aria-selected="${sec === "general" ? "true" : "false"}" tabindex="${sec === "general" ? "0" : "-1"}" data-psec="general" title="General &amp; Schedule">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/></svg>
          <span class="ipt-label">General</span>
        </button>
        <button type="button" class="insp-pill-tab${sec === "background" ? " active" : ""}" role="tab" aria-selected="${sec === "background" ? "true" : "false"}" tabindex="${sec === "background" ? "0" : "-1"}" data-psec="background" title="Background">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><polyline points="21 15 16 10 5 21"/></svg>
          <span class="ipt-label">Background</span>
        </button>
        <button type="button" class="insp-pill-tab${sec === "status_bar" ? " active" : ""}" role="tab" aria-selected="${sec === "status_bar" ? "true" : "false"}" tabindex="${sec === "status_bar" ? "0" : "-1"}" data-psec="status_bar" title="Status Bar">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="2"/><line x1="3" y1="9" x2="21" y2="9"/></svg>
          <span class="ipt-label">Status Bar</span>
        </button>
      </div>
      <hr class="insp-sec-divider">
      <div class="wi-sec-pane${sec === "general" ? "" : " hidden"}" role="tabpanel" data-psec-pane="general">
      <label>
        Page Name
        <input type="text" id="pm-name" value="${escapeAttr(page.name)}">
      </label>
      ${isTab ? `
      <label>
        <span class="lbl-help">Kiosk Theme${helpTipHtml("Choose Molten Silica or Mid-Century Modern (Warm Parchment Light / Walnut Dark) for this page.", "Kiosk Theme")}</span>
        <select id="pm-theme">
          <option value="" ${!curTheme ? "selected" : ""}>Default (${escapeAttr((config.tablet_display && config.tablet_display.theme) || "ambient_dark")})</option>
          <option value="ambient_auto" ${curTheme === "ambient_auto" ? "selected" : ""}>Molten Silica (Auto)</option>
          <option value="glass_light" ${curTheme === "glass_light" ? "selected" : ""}>Molten Silica (Light)</option>
          <option value="ambient_dark" ${curTheme === "ambient_dark" ? "selected" : ""}>Molten Silica (Dark)</option>
          <option value="mcm_light" ${curTheme === "mcm_light" ? "selected" : ""}>Mid-Century Light (Parchment)</option>
          <option value="mcm_dark" ${curTheme === "mcm_dark" ? "selected" : ""}>Mid-Century Dark (Walnut)</option>
          <option value="mcm_auto" ${curTheme === "mcm_auto" ? "selected" : ""}>Mid-Century Auto (System)</option>
          <option value="antique_os" ${curTheme === "antique_os" ? "selected" : ""}>Antique OS</option>
          <option value="orchard_os" ${curTheme === "orchard_os" ? "selected" : ""}>Orchard OS</option>
        </select>
      </label>
      <button type="button" class="btn btn-secondary btn-sm" id="pm-theme-all" style="width:100%;justify-content:center;">Apply Theme to All Tablet Pages</button>
      ` : `
      <label>
        <span class="lbl-help">E-Ink Theme${helpTipHtml("Override the global E-Ink theme for this page (Light, Dark, Orchard OS pinstripes, Antique OS bevels, or Broadsheet editorial).", "E-Ink Theme")}</span>
        <select id="pm-theme">
          <option value="" ${!curTheme ? "selected" : ""}>Default (${escapeAttr((config.display && config.display.theme) || "light")})</option>
          <option value="light" ${curTheme === "light" ? "selected" : ""}>Light</option>
          <option value="dark" ${curTheme === "dark" ? "selected" : ""}>Dark</option>
          <option value="orchard_os" ${curTheme === "orchard_os" ? "selected" : ""}>Orchard OS</option>
          <option value="antique_os" ${curTheme === "antique_os" ? "selected" : ""}>Antique OS</option>
          <option value="broadsheet" ${curTheme === "broadsheet" ? "selected" : ""}>Broadsheet</option>
        </select>
      </label>
      <button type="button" class="btn btn-secondary btn-sm" id="pm-theme-all" style="width:100%;justify-content:center;">Apply Theme to All E-Ink Pages</button>
      `}
      <div class="form-grid">
        <label><span class="lbl-help">Start Hr${helpTipHtml("Hour (0–23) when this page becomes active in Time-of-Day schedule mode.", "Start Hour")}</span><input type="number" id="pm-start" aria-label="Start Hour" min="0" max="23" value="${page.schedule.start_hour}"></label>
        <label><span class="lbl-help">End Hr${helpTipHtml("Hour (1–24) when this page stops showing in Time-of-Day schedule mode.", "End Hour")}</span><input type="number" id="pm-end" aria-label="End Hour" min="1" max="24" value="${page.schedule.end_hour}"></label>
      </div>
      <label class="checkbox-row">
        <input type="checkbox" id="pm-enabled" ${page.enabled ? "checked" : ""}>
        Enabled in schedule
      </label>
      ${!isTab ? `
      <label class="checkbox-row">
        <input type="checkbox" id="pm-standby" ${curIsStandby ? "checked" : ""}>
        <span>Use as standby screen</span>${helpTipHtml("Displays this page automatically when you press the Kindle's physical power button to enter soft standby.", "Use as standby screen")}
      </label>
      ` : ""}
      <div style="display:flex;gap:6px;margin-top:4px;">
        <button type="button" class="btn btn-secondary btn-sm" id="btn-auto-reflow" style="flex:1;" title="Reflow widgets into a clean grid for the current portrait or landscape orientation">Auto-Reflow</button>
        <button type="button" class="btn btn-secondary btn-sm" id="btn-export-page" style="flex:1;" title="Export this page layout as shareable JSON (secrets scrubbed)">Export JSON</button>
      </div>
      </div>
      <div class="wi-sec-pane${sec === "background" ? "" : " hidden"}" data-psec-pane="background">
      <label class="checkbox-row">
        <input type="checkbox" id="pbg-enabled" ${!isNone ? "checked" : ""}>
        Show background on this page
      </label>
      ${!isNone ? (() => {
        const availCats = BG_CATEGORIES.filter((c) => !c.tabletOnly || activeDevice === "tablet");
        const activeCatId = bgCategoryForKind(bg.kind);
        const activeCat = availCats.find((c) => c.id === activeCatId) || availCats[0];
        return `
        <label>
          Category
          <select id="pbg-cat">
            ${availCats.map((c) => `<option value="${c.id}" ${c.id === activeCat.id ? "selected" : ""}>${escapeHtml(c.label)}</option>`).join("")}
          </select>
        </label>
        ${activeCat.items.length > 1 ? `
        <div class="bg-preset-grid" id="pbg-preset-grid" role="listbox" aria-label="${escapeAttr(activeCat.label)} backgrounds">
          ${activeCat.items.map((it) => {
            const dis = it.aiOnly && !isAiReady() && bg.kind !== it.kind;
            const on = bg.kind === it.kind;
            return `
              <button type="button" class="bg-preset-card${on ? " active" : ""}" role="option" aria-selected="${on ? "true" : "false"}" data-bg-kind="${it.kind}" ${dis ? "disabled" : ""} title="${escapeAttr(it.label + (dis ? " (Configure AI in Settings)" : ""))}">
                <span class="bg-preset-thumb" aria-hidden="true">${bgPreviewSvg(it.kind)}</span>
                <span class="bg-preset-label">${escapeHtml(it.label)}</span>
              </button>`;
          }).join("")}
        </div>
        ` : ""}
        `;
      })() : ""}
      ${!isNone ? `
      ${bg.kind === "ai_art" ? `
      <label>
        AI Art Prompt
        <input type="text" id="pbg-aiprompt" value="${escapeAttr(bg.ai_prompt || "")}" placeholder="e.g. minimalist woodblock print of autumn mountains">
      </label>` : ""}
      ${(bg.kind === "ai_art" || bg.kind === "ai_weather_art" || bg.kind === "ai_comic") ? `
      <div class="pbg-actions">
        <button type="button" class="btn btn-secondary btn-sm" id="pbg-ai-regen" ${!isAiReady() ? "disabled" : ""}>Regenerate AI Art</button>
      </div>` : ""}
      ${!isNone ? `
      <label>
        <span class="lbl-inline"><span>Opacity</span><span id="pbg-op-val">${opPct}%</span></span>
        <input type="range" id="pbg-op" min="0.05" max="1.0" step="0.05" value="${bg.opacity ?? 1.0}">
      </label>
      <label>
        <span class="lbl-inline"><span>Soft Blur</span><span id="pbg-blur-val">${blurPx}px</span></span>
        <input type="range" id="pbg-blur" min="0" max="8" step="1" value="${blurPx}">
      </label>` : ""}
      ${isPhoto ? `
      <label>
        <span class="lbl-inline"><span>Brightness</span><span id="pbg-br-val">${brPct}%</span></span>
        <input type="range" id="pbg-br" min="0.4" max="1.8" step="0.05" value="${bg.brightness ?? 1.0}">
      </label>
      <div class="form-grid">
        <label>Fit
          <select id="pbg-fit">
            <option value="cover" ${bg.fit !== "contain" ? "selected" : ""}>Cover (Fill)</option>
            <option value="contain" ${bg.fit === "contain" ? "selected" : ""}>Contain</option>
          </select>
        </label>
        ${LIVE_FEED_BG_KINDS.has(bg.kind) ? `
        <label>Rotation
          <select id="pbg-rot">
            <option value="daily" ${bg.rotation !== "refresh" ? "selected" : ""}>Daily</option>
            <option value="refresh" ${bg.rotation === "refresh" ? "selected" : ""}>Every Refresh</option>
          </select>
        </label>` : ""}
      </div>
      ${activeDevice === "kindle" ? `<label class="checkbox-row"><input type="checkbox" id="pbg-dither" ${bg.dither !== false ? "checked" : ""}><span>Floyd-Steinberg dither</span>${helpTipHtml("Stipples background photo grays into fine 1-bit patterns for smoother gradients on e-ink without affecting widget text.", "Background Dither")}</label>` : ""}
      ${bg.kind === "rss_image" ? `<label class="checkbox-row"><input type="checkbox" id="pbg-cap" ${bg.show_caption ? "checked" : ""}>Show subtle corner caption</label>` : ""}
      ` : ""}
      ${bg.kind === "rss_image" ? `
      <label>Image RSS / Atom Feed URL
        <input type="url" id="pbg-rss" value="${escapeAttr(bg.rss_url || "")}" placeholder="https://example.com/photos/feed.xml">
      </label>
      ` : ""}
      ${bg.kind === "uploaded" ? `
      <div class="media-box">
        <div style="display:flex;align-items:center;gap:6px;">
          <label class="btn btn-secondary btn-sm media-upload-btn" style="flex:1;">
            Upload Photos (JPG / PNG / WebP)
            <input type="file" id="pbg-upload" accept="image/*" multiple hidden>
          </label>
          ${helpTipHtml("Click a photo to pin it as the background, or leave unpinned to rotate.", "Uploaded Photos")}
        </div>
        <div id="pbg-gallery" class="media-gallery">Loading gallery…</div>
      </div>
      ` : ""}
      ${bg.kind === "video" && activeDevice === "tablet" ? `
      <div class="media-box">
        <div style="display:flex;align-items:center;gap:6px;">
          <label class="btn btn-secondary btn-sm media-upload-btn" style="flex:1;">
            Upload Video (MP4 / WebM / MOV)
            <input type="file" id="pbg-vid-upload" accept="video/mp4,video/webm,video/quicktime,.mp4,.webm,.mov,.m4v" hidden>
          </label>
          ${helpTipHtml("Click a video to pin it as wallpaper, or leave unpinned to rotate daily. Seamless loops play on the active tablet page only.", "Video Wallpapers")}
        </div>
        <div id="pbg-video-gallery" class="media-gallery">Loading videos…</div>
      </div>
      ` : ""}
      ` : ""}
      <div class="pbg-actions">
        <button type="button" class="btn btn-secondary btn-sm" id="pbg-apply-all" ${currentPages().length <= 1 ? "disabled" : ""}>Apply Background to All Pages</button>
      </div>
      </div>
      <div class="wi-sec-pane${sec === "status_bar" ? "" : " hidden"}" data-psec-pane="status_bar">
      <label class="checkbox-row">
        <input type="checkbox" id="psb-enabled" ${sb.enabled ? "checked" : ""}>
        Show status bar on this page
      </label>
      ${sb.enabled ? `
      <label>
        Dock Position
        <div class="seg-pill" id="psb-pos" role="group" aria-label="Status bar dock position">
          <button type="button" class="seg-pill-btn ${sb.position !== "bottom" ? "active" : ""}" data-sbpos="top">Top Edge</button>
          <button type="button" class="seg-pill-btn ${sb.position === "bottom" ? "active" : ""}" data-sbpos="bottom">Bottom Edge</button>
        </div>
      </label>
      <label>
        <span class="lbl-help">Bar Layout${helpTipHtml("Split Edge Bar spans the full width (clock/page left, telemetry right). Centered Floating Pill groups everything into a compact center capsule.", "Status Bar Layout")}</span>
        <select id="psb-style" aria-label="Status bar layout">
          <option value="bar" ${sb.style !== "pill" ? "selected" : ""}>Split Edge Bar</option>
          <option value="pill" ${sb.style === "pill" ? "selected" : ""}>Centered Floating Pill</option>
        </select>
      </label>
      <label>
        <span class="lbl-help">Surface${helpTipHtml("Choose how the status bar sits over your page: Glass adds a frosted sheen, Solid is opaque, Soft Veil fades subtly, and Clear shows only text & icons.", "Status Bar Surface")}</span>
        ${buildSurfacePickerHtml(sb.backdrop || (activeDevice === "tablet" ? "glass" : "solid"), activeDevice, "psb-surf")}
      </label>
      <label class="checkbox-row"><input type="checkbox" id="psb-bat" ${sb.show_battery !== false ? "checked" : ""}> Battery % &amp; charging</label>
      <label class="checkbox-row"><input type="checkbox" id="psb-wifi" ${sb.show_wifi !== false ? "checked" : ""}> Wi-Fi signal</label>
      <label class="checkbox-row"><input type="checkbox" id="psb-page" ${sb.show_page !== false ? "checked" : ""}> Page name &amp; dots</label>
      <label class="checkbox-row"><input type="checkbox" id="psb-clk" ${sb.show_clock !== false ? "checked" : ""}><span>Smart clock</span>${helpTipHtml("Shows the current time in the status bar, and automatically hides itself on pages that already have a dedicated Clock widget.", "Smart Clock")}</label>
      ${activeDevice !== "tablet" ? `<label class="checkbox-row"><input type="checkbox" id="psb-fl" ${sb.show_frontlight !== false ? "checked" : ""}> Frontlight %</label>` : ""}
      <label class="checkbox-row"><input type="checkbox" id="psb-upd" ${sb.show_updated === true ? "checked" : ""}> Last updated time</label>
      <label class="checkbox-row"><input type="checkbox" id="psb-24h" ${sb.use_24h === true ? "checked" : ""}> 24-hour time</label>
      ${activeDevice === "tablet" ? `
      ${(sb.backdrop || "glass") !== "transparent" && (sb.backdrop || "glass") !== "halo" ? `
      <div class="field-group" style="display:flex;flex-direction:column;gap:4px;">
        <span style="font-size:11.5px;font-weight:600;color:var(--muted);">Status Bar Tint</span>
        ${buildSwatchRowHtml(sb.accent_color || "", "psbacc", true)}
      </div>
      ${resolveKioskHex(sb.accent_color) ? `
      <label style="display:flex;flex-direction:column;gap:4px;">
        <span style="display:flex;justify-content:space-between;font-size:11.5px;font-weight:600;color:var(--muted);"><span>Tint Opacity</span><strong id="psb-tint-op-val">${Math.round(Number(sb.tint_opacity ?? 0.42) * 100)}%</strong></span>
        <input type="range" id="psb-tint-op" min="5" max="100" step="5" value="${Math.round(Number(sb.tint_opacity ?? 0.42) * 100)}">
      </label>
      ` : ""}
      ` : ""}
      <div class="field-group" style="display:flex;flex-direction:column;gap:4px;">
        <span style="font-size:11.5px;font-weight:600;color:var(--muted);">Text Color</span>
        ${buildTextColorRowHtml(sb.text_color || "", "psbtxt", "psbtxt-hex")}
      </div>
      ` : ""}
      <div class="pbg-actions">
        <button type="button" class="btn btn-secondary btn-sm" id="psb-apply-all" ${currentPages().length <= 1 ? "disabled" : ""}>Apply Status Bar to All Pages</button>
      </div>
      ` : ""}
      </div>
    `;
    upgradeHelpTooltips(body);

    wireTablistKeyboard(body.querySelector("#psec-tablist"), "horizontal");
    body.querySelectorAll("[data-psec]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const next = btn.dataset.psec;
        if (!next || next === pageSettingsSection) return;
        pageSettingsSection = next;
        saveUiPrefs({ pageSettingsSection });
        body.querySelectorAll("[data-psec]").forEach((b) => {
          const on = b.dataset.psec === pageSettingsSection;
          b.classList.toggle("active", on);
          b.setAttribute("aria-selected", on ? "true" : "false");
          b.setAttribute("tabindex", on ? "0" : "-1");
        });
        body.querySelectorAll("[data-psec-pane]").forEach((pane) => {
          pane.classList.toggle("hidden", pane.dataset.psecPane !== pageSettingsSection);
        });
      });
    });

    if ($("#pm-name")) {
      $("#pm-name").addEventListener("input", (e) => {
        page.name = e.target.value || "Untitled";
        const sub = $("#inspector-subtitle");
        if (sub) sub.textContent = page.name;
        markDirty(true);
        renderPagesLight();
      });
    }
    if ($("#pm-start")) {
      $("#pm-start").addEventListener("change", (e) => {
        page.schedule.start_hour = clampInt(e.target.value, 0, 23);
        markDirty(false, true);
        renderPagesLight();
      });
    }
    if ($("#pm-end")) {
      $("#pm-end").addEventListener("change", (e) => {
        page.schedule.end_hour = clampInt(e.target.value, 1, 24);
        markDirty(false, true);
        renderPagesLight();
      });
    }
    if ($("#pm-enabled")) {
      $("#pm-enabled").addEventListener("change", (e) => {
        page.enabled = e.target.checked;
        markDirty(false, true);
        renderPagesLight();
      });
    }
    if ($("#pm-theme")) {
      $("#pm-theme").addEventListener("change", (e) => {
        page.theme = e.target.value || null;
        applyPreviewThemeToIframe();
        markDirty(true, true);
      });
    }
    if ($("#pm-theme-all")) {
      $("#pm-theme-all").addEventListener("click", () => {
        const isTab = activeDevice === "tablet";
        if (isTab) {
          const chosen = ($("#pm-theme") && $("#pm-theme").value) || (config.tablet_display && config.tablet_display.theme) || "ambient_dark";
          if (!config.tablet_display) config.tablet_display = {};
          config.tablet_display.theme = chosen;
          (config.tablet_pages || []).forEach((p) => {
            p.theme = chosen;
          });
          renderInspector();
          markDirty(true, true);
          showToast("Applied theme to all tablet pages");
        } else {
          const chosen = ($("#pm-theme") && $("#pm-theme").value) || (config.display && config.display.theme) || "light";
          if (!config.display) config.display = {};
          config.display.theme = chosen;
          (config.pages || []).forEach((p) => {
            p.theme = chosen;
          });
          applyPreviewThemeToIframe();
          renderInspector();
          markDirty(true, true);
          showToast("Applied theme to all E-Ink pages");
        }
      });
    }
    if ($("#pm-standby")) {
      $("#pm-standby").addEventListener("change", (e) => {
        if (!config.display) config.display = {};
        if (e.target.checked) {
          config.display.standby_page_id = page.id;
          showToast(`"${page.name}" set as standby screen`);
        } else if (config.display.standby_page_id === page.id) {
          config.display.standby_page_id = "";
          showToast("Standby screen reset to Keep Current Page");
        }
        markDirty(false, true);
        renderPagesLight();
      });
    }
    if ($("#btn-auto-reflow")) {
      $("#btn-auto-reflow").addEventListener("click", () => {
        const widgets = page.widgets || [];
        if (!widgets.length) return;
        const dims = deviceEffectiveDims(activeDeviceProfile());
        const cols = dims.isLand ? (widgets.length >= 4 ? 3 : Math.min(2, widgets.length)) : (widgets.length >= 4 ? 2 : 1);
        const rows = Math.ceil(widgets.length / cols);
        const cellW = 100 / cols;
        const cellH = 100 / rows;
        widgets.forEach((w, idx) => {
          const r = Math.floor(idx / cols);
          const c = idx % cols;
          const isLastRow = r === rows - 1;
          const itemsInRow = isLastRow ? (widgets.length - r * cols) : cols;
          const rowCellW = 100 / itemsInRow;
          w.x_pct = Number((c * rowCellW).toFixed(3));
          w.y_pct = Number((r * cellH).toFixed(3));
          w.w_pct = Number(rowCellW.toFixed(3));
          w.h_pct = Number(cellH.toFixed(3));
        });
        renderCanvas();
        markDirty(true, true);
        showToast(`Reflowed ${widgets.length} cards into ${cols}×${rows} grid (Cmd/Ctrl+Z to undo)`);
      });
    }
    if ($("#btn-export-page")) {
      $("#btn-export-page").addEventListener("click", () => {
        const clean = structuredClone(page);
        (clean.widgets || []).forEach((w) => {
          if (w.settings && typeof w.settings === "object") {
            if (Array.isArray(w.settings.ical_urls)) {
              w.settings.ical_urls = w.settings.ical_urls.map(() => "https://example.com/calendar.ics");
            }
            if (w.settings.token) w.settings.token = "";
          }
        });
        const payload = { schema: "dashboard-studio-page-v1", kind: activeDevice === "tablet" ? "tablet" : "eink", page: clean };
        const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        a.href = url;
        a.download = `${(page.name || "page").toLowerCase().replace(/[^a-z0-9]+/g, "-")}.json`;
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        showToast(`Exported "${page.name}" (secrets scrubbed)`);
      });
    }

    if ($("#pbg-enabled")) {
      $("#pbg-enabled").addEventListener("change", (e) => {
        if (e.target.checked) {
          const prev = lastBgKindByPage.get(page.id);
          bg.kind = prev && prev !== "none" ? prev : "mountain_layers";
        } else {
          if (bg.kind && bg.kind !== "none") lastBgKindByPage.set(page.id, bg.kind);
          bg.kind = "none";
        }
        renderInspector();
        markDirty(true, true);
      });
    }

    const applyBgKind = (nextKind) => {
      const prevIsPhoto = PHOTO_BG_KINDS.has(bg.kind) || bg.kind === "video";
      const nextIsPhoto = PHOTO_BG_KINDS.has(nextKind) || nextKind === "video";
      bg.kind = nextKind;
      if (!prevIsPhoto && nextIsPhoto) {
        let switched = 0;
        page.widgets.forEach((w) => {
          ensureWidgetPct(w);
          if (w.type !== "photo" && w.backdrop === "solid") {
            w.backdrop = "glass";
            syncWidgetToIframe(w);
            switched++;
          }
        });
        if (switched > 0) {
          showToast(`Switched ${switched} widget(s) to Molten Silica for readability`);
        }
      }
      renderInspector();
      markDirty(true, true);
    };

    if ($("#pbg-cat")) {
      $("#pbg-cat").addEventListener("change", (e) => {
        const cat = BG_CATEGORIES.find((c) => c.id === e.target.value);
        if (!cat || !cat.items.length) return;
        const firstAllowed = cat.items.find((it) => !it.aiOnly || isAiReady()) || cat.items[0];
        if (firstAllowed) applyBgKind(firstAllowed.kind);
      });
    }

    body.querySelectorAll("[data-bg-kind]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const nextKind = btn.getAttribute("data-bg-kind");
        if (nextKind && nextKind !== bg.kind) applyBgKind(nextKind);
      });
    });

    if ($("#pbg-op")) {
      $("#pbg-op").addEventListener("input", (e) => {
        bg.opacity = parseFloat(e.target.value);
        $("#pbg-op-val").textContent = `${Math.round(bg.opacity * 100)}%`;
        const synced = syncBackgroundToIframe(bg);
        markDirty(!synced);
      });
    }
    if ($("#pbg-br")) {
      $("#pbg-br").addEventListener("input", (e) => {
        bg.brightness = parseFloat(e.target.value);
        $("#pbg-br-val").textContent = `${Math.round(bg.brightness * 100)}%`;
        const synced = syncBackgroundToIframe(bg);
        markDirty(!synced);
      });
    }
    if ($("#pbg-blur")) {
      $("#pbg-blur").addEventListener("input", (e) => {
        bg.blur_px = clampInt(e.target.value, 0, 8);
        $("#pbg-blur-val").textContent = `${bg.blur_px}px`;
        const synced = syncBackgroundToIframe(bg);
        markDirty(!synced);
      });
    }
    if ($("#pbg-fit")) {
      $("#pbg-fit").addEventListener("change", (e) => {
        bg.fit = e.target.value;
        markDirty(true, true);
      });
    }
    if ($("#pbg-rot")) {
      $("#pbg-rot").addEventListener("change", (e) => {
        bg.rotation = e.target.value;
        markDirty(true, true);
      });
    }
    if ($("#pbg-dither")) {
      $("#pbg-dither").addEventListener("change", (e) => {
        bg.dither = e.target.checked;
        markDirty(true, true);
      });
    }
    if ($("#pbg-cap")) {
      $("#pbg-cap").addEventListener("change", (e) => {
        bg.show_caption = e.target.checked;
        markDirty(true, true);
      });
    }
    if ($("#pbg-rss")) {
      $("#pbg-rss").addEventListener("change", (e) => {
        bg.rss_url = e.target.value.trim();
        markDirty(true, true);
      });
    }
    if ($("#pbg-aiprompt")) {
      $("#pbg-aiprompt").addEventListener("change", (e) => {
        bg.ai_prompt = e.target.value.trim();
        markDirty(true, true);
      });
    }
    if ($("#pbg-ai-regen")) {
      $("#pbg-ai-regen").addEventListener("click", () => {
        requestAiArtGeneration(page.id, null);
      });
    }

    if ($("#pbg-apply-all")) {
      $("#pbg-apply-all").addEventListener("click", () => {
        const snapshot = structuredClone(bg);
        const isPh = PHOTO_BG_KINDS.has(snapshot.kind) || snapshot.kind === "video";
        const targetPages = currentPages();
        let scrimCount = 0;
        targetPages.forEach((p) => {
          p.background = structuredClone(snapshot);
          if (isPh) {
            p.widgets.forEach((w) => {
              ensureWidgetPct(w);
              if (w.type !== "photo" && w.backdrop === "solid") {
                w.backdrop = "glass";
                scrimCount++;
              }
            });
          }
        });
        markDirty(true, true);
        const extra = scrimCount > 0 ? ` (${scrimCount} widget(s) set to Molten Silica)` : "";
        showToast(`Applied background to all ${targetPages.length} pages${extra}`);
      });
    }

    if ($("#psb-enabled")) {
      $("#psb-enabled").addEventListener("change", (e) => {
        sb.enabled = e.target.checked;
        applyCanvasInset();
        renderGridOverlay();
        renderPages();
        renderInspector();
        markDirty(true, true);
      });
    }
    if ($("#psb-pos")) {
      $("#psb-pos").querySelectorAll(".seg-pill-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          sb.position = btn.dataset.sbpos === "bottom" ? "bottom" : "top";
          applyCanvasInset();
          renderGridOverlay();
          renderPages();
          renderInspector();
          markDirty(true, true);
        });
      });
    }
    if ($("#psb-style")) {
      $("#psb-style").addEventListener("change", (e) => {
        sb.style = e.target.value;
        markDirty(true, true);
      });
    }
    body.querySelectorAll("[data-psb-surf]").forEach((btn) => {
      btn.addEventListener("click", () => {
        sb.backdrop = btn.dataset.psbSurf || "glass";
        renderInspector();
        markDirty(true, true);
      });
    });
    [
      ["#psb-bat", "show_battery"],
      ["#psb-wifi", "show_wifi"],
      ["#psb-page", "show_page"],
      ["#psb-clk", "show_clock"],
      ["#psb-fl", "show_frontlight"],
      ["#psb-upd", "show_updated"],
      ["#psb-24h", "use_24h"],
    ].forEach(([sel, key]) => {
      const el = $(sel);
      if (el) {
        el.addEventListener("change", (e) => {
          sb[key] = e.target.checked;
          markDirty(true, true);
        });
      }
    });
    body.querySelectorAll("[data-psbacc]").forEach((btn) => {
      btn.addEventListener("click", () => {
        sb.accent_color = btn.dataset.psbacc || "";
        sb.card_tint = sb.accent_color ? "tinted" : "neutral";
        renderInspector();
        markDirty(true, true);
      });
    });
    if ($("#psbacc-hex") || $("#psbacc-hextxt")) {
      const applyPsbHex = (val, commit) => {
        const hex = resolveKioskHex(val);
        if (!hex) return;
        sb.accent_color = hex;
        sb.card_tint = "tinted";
        if ($("#psbacc-hex")) $("#psbacc-hex").value = hex;
        if ($("#psbacc-hextxt")) $("#psbacc-hextxt").value = hex;
        body.querySelectorAll("[data-psbacc]").forEach((b) => b.classList.toggle("active", b.dataset.psbacc === hex));
        if (commit) renderInspector();
        markDirty(true, commit);
      };
      if ($("#psbacc-hex")) {
        $("#psbacc-hex").addEventListener("input", (e) => applyPsbHex(e.target.value, false));
        $("#psbacc-hex").addEventListener("change", (e) => applyPsbHex(e.target.value, true));
      }
      if ($("#psbacc-hextxt")) {
        $("#psbacc-hextxt").addEventListener("input", (e) => applyPsbHex(e.target.value, false));
        $("#psbacc-hextxt").addEventListener("change", (e) => applyPsbHex(e.target.value, true));
      }
    }
    body.querySelectorAll("[data-psbtxt]").forEach((btn) => {
      btn.addEventListener("click", () => {
        sb.text_color = btn.dataset.psbtxt || "";
        renderInspector();
        markDirty(true, true);
      });
    });
    if ($("#psbtxt-hex")) {
      const applyPsbTxt = (val, commit) => {
        sb.text_color = val;
        if (commit) renderInspector();
        markDirty(true, commit);
      };
      $("#psbtxt-hex").addEventListener("input", (e) => applyPsbTxt(e.target.value, false));
      $("#psbtxt-hex").addEventListener("change", (e) => applyPsbTxt(e.target.value, true));
    }
    if ($("#psb-tint-op")) {
      $("#psb-tint-op").addEventListener("input", (e) => {
        const pct = clampInt(e.target.value, 5, 100);
        sb.tint_opacity = Number((pct / 100).toFixed(2));
        if ($("#psb-tint-op-val")) $("#psb-tint-op-val").textContent = `${pct}%`;
        const iframe = $("#html-preview");
        const sbCard = iframe && iframe.contentDocument && iframe.contentDocument.querySelector('[data-widget-id="__page_status_bar__"]');
        if (sbCard) {
          sbCard.style.setProperty("--w-tint-a", sb.tint_opacity.toFixed(2));
          sbCard.style.setProperty("--w-tint-a2", (sb.tint_opacity * 0.62).toFixed(2));
        }
      });
      $("#psb-tint-op").addEventListener("change", () => markDirty(false, true));
    }
    if ($("#psb-apply-all")) {
      $("#psb-apply-all").addEventListener("click", () => {
        const snap = structuredClone(sb);
        const targetPages = currentPages();
        targetPages.forEach((p) => {
          p.status_bar = structuredClone(snap);
        });
        renderPages();
        markDirty(true, true);
        showToast(`Applied status bar to all ${targetPages.length} pages`);
      });
    }

    if (bg.kind === "uploaded" && $("#pbg-upload")) {
      const refreshBgGallery = async () => {
        const gal = $("#pbg-gallery");
        if (!gal) return;
        try {
          const data = await apiFetch("/media");
          const photos = data.photos || [];
          if (!photos.length) {
            gal.innerHTML = `<span class="muted" style="font-size:11px;">No uploaded photos yet.</span>`;
            return;
          }
          gal.innerHTML = "";
          photos.forEach((photo) => {
            const isPinned = bg.photo_id === photo.id;
            const tile = document.createElement("div");
            tile.className = `media-tile${isPinned ? " pinned" : ""}`;
            tile.title = photo.name || photo.id;
            tile.innerHTML = `
              <img src="${escapeAttr(photo.url)}" alt="${escapeAttr(photo.name || "Photo")}">
              ${isPinned ? '<span class="media-pin-tag">PINNED</span>' : ""}
              <button type="button" class="media-del" aria-label="Delete photo">×</button>
            `;
            tile.addEventListener("click", (ev) => {
              if (ev.target.classList.contains("media-del")) return;
              bg.photo_id = isPinned ? "" : photo.id;
              markDirty(true, true);
              refreshBgGallery();
            });
            tile.querySelector(".media-del").addEventListener("click", async (ev) => {
              ev.stopPropagation();
              await apiFetch(`/media/${encodeURIComponent(photo.id)}`, { method: "DELETE" });
              if (bg.photo_id === photo.id) bg.photo_id = "";
              showToast("Photo deleted");
              markDirty(true, true);
              refreshBgGallery();
            });
            gal.appendChild(tile);
          });
        } catch (err) {
          gal.textContent = err.message;
        }
      };

      $("#pbg-upload").addEventListener("change", async (e) => {
        const files = e.target.files;
        if (!files || !files.length) return;
        const form = new FormData();
        for (const f of files) form.append("files", f);
        try {
          const res = await fetch(`${API_BASE}/media/upload`, { method: "POST", body: form });
          if (!res.ok) throw new Error(await res.text());
          const data = await res.json();
          showToast(`Uploaded ${data.uploaded.length} photo(s)`);
          e.target.value = "";
          await refreshBgGallery();
          markDirty(true, true);
        } catch (err) {
          showToast(`Upload failed: ${err.message}`);
        }
      });
      refreshBgGallery();
    }

    if (bg.kind === "video" && activeDevice === "tablet" && $("#pbg-video-gallery")) {
      const refreshVideoGallery = async () => {
        const gal = $("#pbg-video-gallery");
        if (!gal) return;
        try {
          const data = await apiFetch("/media/videos");
          const videos = data.videos || [];
          if (!videos.length) {
            gal.innerHTML = `<span class="muted" style="font-size:11px;">No looping videos uploaded yet.</span>`;
            return;
          }
          gal.innerHTML = "";
          videos.forEach((vid) => {
            const isPinned = bg.video_id === vid.id;
            const tile = document.createElement("div");
            tile.className = `media-tile${isPinned ? " pinned" : ""}`;
            const mb = vid.size_bytes ? ` · ${(vid.size_bytes / (1024 * 1024)).toFixed(1)} MB` : "";
            const dur = vid.duration_s ? ` · ${Math.round(vid.duration_s)}s` : "";
            tile.title = `${vid.name || vid.id}${dur}${mb}`;
            const posterSrc = vid.poster_url || `/dashboards/api/kiosk/video/${encodeURIComponent(vid.id)}/poster`;
            tile.innerHTML = `
              <img src="${escapeAttr(posterSrc)}" alt="${escapeAttr(vid.name || "Video")}">
              ${isPinned ? '<span class="media-pin-tag">PINNED</span>' : ""}
              <button type="button" class="media-del" aria-label="Delete video">×</button>
            `;
            tile.addEventListener("click", (ev) => {
              if (ev.target.classList.contains("media-del")) return;
              bg.video_id = isPinned ? "" : vid.id;
              markDirty(true, true);
              refreshVideoGallery();
            });
            tile.querySelector(".media-del").addEventListener("click", async (ev) => {
              ev.stopPropagation();
              await apiFetch(`/media/videos/${encodeURIComponent(vid.id)}`, { method: "DELETE" });
              if (bg.video_id === vid.id) bg.video_id = "";
              showToast("Video deleted");
              markDirty(true, true);
              refreshVideoGallery();
            });
            gal.appendChild(tile);
          });
        } catch (err) {
          gal.textContent = err.message;
        }
      };

      if ($("#pbg-vid-upload")) {
        $("#pbg-vid-upload").addEventListener("change", async (e) => {
          const inp = e.target;
          const file = inp.files && inp.files[0];
          if (!file) return;
          const form = new FormData();
          form.append("file", file);
          inp.disabled = true;
          showToast(`Uploading & optimizing ${file.name} (creating seamless loop)…`);
          try {
            const res = await fetch(`${API_BASE}/media/videos`, { method: "POST", body: form });
            if (!res.ok) throw new Error(await res.text());
            const data = await res.json();
            const v = data.video || {};
            if (v.id) {
              bg.video_id = v.id;
            }
            const mb = v.size_bytes ? ` (${(v.size_bytes / (1024 * 1024)).toFixed(1)} MB)` : "";
            showToast(v.optimized ? `Optimized seamless loop${mb}` : `Uploaded ${file.name}${mb}`);
            inp.value = "";
            await refreshVideoGallery();
            markDirty(true, true);
          } catch (err) {
            showToast(`Upload failed: ${err.message}`);
          } finally {
            inp.disabled = false;
          }
        });
      }
      refreshVideoGallery();
    }
  }

  /* ---------- Right Widget Inspector ---------- */
  function renderInspector() {
    const body = $("#inspector-body");
    const w = selectedWidget();
    if (!w) {
      renderPageBackgroundInspector(body);
      return;
    }
    const titleEl = $("#inspector-title");
    const subEl = $("#inspector-subtitle");
    if (titleEl) titleEl.textContent = "Widget Inspector";
    if (subEl) subEl.textContent = formatWidgetSubtitle(w);

    ensureWidgetPct(w);
    const { innerW, innerH } = logicalStageDims();
    const pxX = Math.round((w.x_pct / 100) * innerW);
    const pxY = Math.round((w.y_pct / 100) * innerH);
    const pxW = Math.round((w.w_pct / 100) * innerW);
    const pxH = Math.round((w.h_pct / 100) * innerH);

    const hasTitle = Boolean((w.title || "").trim());
    const allowCustomTitle = true;
    const isAutoScale = w.auto_scale !== false && Math.abs((w.font_scale ?? 1.0) - 1.0) <= 0.01;
    const effScaleNow = computeEffectiveScale(w);
    const allTypes = [
      ["clock", "Clock / Face"], ["date", "Date"], ["weather", "Weather"],
      ["hourly_weather", "Hourly Weather"], ["sun_moon_aqi", "Sun / Moon / AQI"],
      ["calendar", "Calendar (iCal)"], ["feeds", "News / RSS"], ["todos", "To-Do List"],
      ["quote", "Quote / Note"], ["workday", "Workday / FY"],
      ["countdown", "Countdown"], ["stocks", "Stocks / Crypto"], ["uptime", "Uptime Strip"],
      ["photo", "Photo / Art"], ["mini_calendar", "Mini Calendar"], ["habits", "Habit Tracker"],
      ["qrcode", "QR Code"], ["on_this_day", "On This Day"], ["local_events", "Local Events"], ["sports", "Sports Scores"],
      ["home_assistant", "Home Assistant"],
      ["philips_hue", "Philips Hue"],
      ["ha_camera", "HA Camera"],
      ["ai_briefing", "AI Briefing"],
      ["ai_prompt", "AI Custom Prompt"],
      ...(activeDevice === "tablet" ? [["kiosk_launcher", "Launcher"], ["kiosk_games", "Games"]] : [["battery", "Kindle Battery"]]),
    ];
    const wSec = widgetInspectorSection;
    body.innerHTML = `
      <div class="wi-sticky-bar">
        <button type="button" class="btn btn-secondary btn-sm" id="wi-back-page">← Page</button>
        <div style="display:flex;gap:5px;">
          <button type="button" class="btn btn-secondary btn-sm" id="wi-top-dup" title="Duplicate card">Duplicate</button>
          <button type="button" class="btn btn-danger btn-sm" id="wi-top-del" title="Remove card">Remove</button>
        </div>
      </div>
      <div class="insp-pill-tabs" id="wsec-tablist" role="tablist" aria-label="Widget inspector sections">
        <button type="button" class="insp-pill-tab${wSec === "content" ? " active" : ""}" role="tab" aria-selected="${wSec === "content" ? "true" : "false"}" tabindex="${wSec === "content" ? "0" : "-1"}" data-wsec="content" title="Content &amp; Settings">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/></svg>
          <span class="ipt-label">Content</span>
        </button>
        <button type="button" class="insp-pill-tab${wSec === "layout" ? " active" : ""}" role="tab" aria-selected="${wSec === "layout" ? "true" : "false"}" tabindex="${wSec === "layout" ? "0" : "-1"}" data-wsec="layout" title="Layout &amp; Size">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="5 9 2 12 5 15"/><polyline points="9 5 12 2 15 5"/><polyline points="15 19 12 22 9 19"/><polyline points="19 9 22 12 19 15"/><line x1="2" y1="12" x2="22" y2="12"/><line x1="12" y1="2" x2="12" y2="22"/></svg>
          <span class="ipt-label">Layout</span>
        </button>
        <button type="button" class="insp-pill-tab${wSec === "appearance" ? " active" : ""}" role="tab" aria-selected="${wSec === "appearance" ? "true" : "false"}" tabindex="${wSec === "appearance" ? "0" : "-1"}" data-wsec="appearance" title="Appearance &amp; Style">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 2.69l5.66 5.66a8 8 0 1 1-11.31 0z"/></svg>
          <span class="ipt-label">Style</span>
        </button>
      </div>
      <hr class="insp-sec-divider">

      <div class="wi-sec-pane${wSec === "content" ? "" : " hidden"}" role="tabpanel" data-wi-sec="content">
        <label>
          Widget Type (Replace in Place)
          <select id="wi-replace-type">
            ${allTypes.map(([val, lbl]) => {
              const aiOnly = val === "ai_briefing" || val === "ai_prompt";
              const dis = aiOnly && !isAiReady() && w.type !== val ? "disabled" : "";
              const sfx = aiOnly && !isAiReady() ? " (Configure AI)" : "";
              return `<option value="${val}" ${w.type === val ? "selected" : ""} ${dis}>${escapeHtml(lbl + sfx)}</option>`;
            }).join("")}
          </select>
        </label>
        <label class="checkbox-row">
          <input type="checkbox" id="wi-show-title" ${hasTitle ? "checked" : ""}>
          Show card title (${escapeHtml(defaultTitle(w.type))})
        </label>
        ${allowCustomTitle && hasTitle ? `
        <label>
          Custom Title
          <input type="text" id="wi-title" value="${escapeAttr(w.title)}">
        </label>` : ""}
        <div id="wi-specific"></div>
      </div>

      <div class="wi-sec-pane${wSec === "layout" ? "" : " hidden"}" data-wi-sec="layout">
        <div class="form-grid">
          <label>X (px)<input type="number" id="wi-px-x" min="0" max="${innerW}" value="${pxX}"></label>
          <label>Y (px)<input type="number" id="wi-px-y" min="0" max="${innerH}" value="${pxY}"></label>
          <label>Width (px)<input type="number" id="wi-px-w" min="40" max="${innerW}" value="${pxW}"></label>
          <label>Height (px)<input type="number" id="wi-px-h" min="30" max="${innerH}" value="${pxH}"></label>
        </div>
        <div class="geo-row" style="align-items:center;justify-content:space-between;">
          <span class="muted lbl-help" style="font-size:12px;">Layer: <strong id="wi-z-val">z${w.z_index ?? 1}</strong>${helpTipHtml("Controls stacking order when widgets overlap on the canvas. Higher z-index cards appear on top.", "Widget Layer")}</span>
          <div style="display:flex;gap:5px;">
            <button type="button" class="btn btn-secondary btn-sm" id="wi-z-down">Send Back</button>
            <button type="button" class="btn btn-secondary btn-sm" id="wi-z-up">Bring Front</button>
          </div>
        </div>
        <label class="checkbox-row">
          <input type="checkbox" id="wi-auto-scale" ${isAutoScale ? "checked" : ""}>
          <span>Auto-scale to fit card (${effScaleNow.toFixed(2)}x)</span>${helpTipHtml("Automatically scales text and icons to fit this card's width and height. Uncheck to set a manual scale multiplier.", "Auto-scale")}
        </label>
        ${!isAutoScale ? `
        <label>
          <span class="lbl-inline"><span>Manual Scale Override</span><span><span id="wi-fs-val">${w.font_scale.toFixed(2)}</span>x</span></span>
          <input type="range" id="wi-fs" min="0.5" max="4.0" step="0.05" value="${w.font_scale}">
        </label>` : ""}
        <label>
          Horizontal Alignment
          <div class="align-group" id="wi-align-h" role="group" aria-label="Horizontal Alignment">
            ${[["auto", "Auto"], ["left", "Left"], ["center", "Center"], ["right", "Right"]].map(([v, lbl]) => {
              const on = (w.align_h || "auto") === v;
              return `<button type="button" class="align-btn${on ? " active" : ""}" aria-pressed="${on ? "true" : "false"}" data-ah="${v}">${lbl}</button>`;
            }).join("")}
          </div>
        </label>
        <label>
          Vertical Alignment
          <div class="align-group" id="wi-align-v" role="group" aria-label="Vertical Alignment">
            ${[["auto", "Auto"], ["top", "Top"], ["center", "Middle"], ["bottom", "Bottom"]].map(([v, lbl]) => {
              const on = (w.align_v || "auto") === v;
              return `<button type="button" class="align-btn${on ? " active" : ""}" aria-pressed="${on ? "true" : "false"}" data-av="${v}">${lbl}</button>`;
            }).join("")}
          </div>
        </label>
      </div>

      <div class="wi-sec-pane${wSec === "appearance" ? "" : " hidden"}" role="tabpanel" data-wi-sec="appearance">
        <div class="field-group" style="display:flex;flex-direction:column;gap:5px;">
          <span class="lbl-help" style="font-size:11.5px;font-weight:600;color:var(--muted);">Card Surface${helpTipHtml("Controls how the card stands out over your page background.", "Card Surface")}</span>
          ${buildSurfacePickerHtml(w.backdrop || (activeDevice === "tablet" ? "glass" : "solid"), activeDevice, "wi-surf")}
        </div>
        <label class="checkbox-row">
          <input type="checkbox" id="wi-border" ${w.show_border ? "checked" : ""}>
          Show card border
        </label>
        ${activeDevice === "tablet" ? `
        <div class="form-section" style="margin-top:6px;padding-top:8px;border-top:1px solid var(--border);display:flex;flex-direction:column;gap:10px;">
          <div class="field-group" style="display:flex;flex-direction:column;gap:4px;">
            <span style="font-size:11.5px;font-weight:600;color:var(--muted);">Accent Color</span>
            ${buildSwatchRowHtml(w.accent_color || "", "wiacc", true)}
          </div>
          ${(w.backdrop || "glass") !== "transparent" && (w.backdrop || "glass") !== "halo" ? `
          <div class="field-group" style="display:flex;flex-direction:column;gap:4px;">
            <span style="font-size:11.5px;font-weight:600;color:var(--muted);">Surface Tint</span>
            <div class="seg-pill" id="wi-tint-grp" role="group" aria-label="Card surface tint">
              <button type="button" class="seg-pill-btn ${(w.card_tint || "neutral") === "neutral" ? "active" : ""}" data-tint="neutral">Neutral</button>
              <button type="button" class="seg-pill-btn ${w.card_tint === "tinted" ? "active" : ""}" data-tint="tinted">Tinted</button>
              <button type="button" class="seg-pill-btn ${w.card_tint === "gradient" ? "active" : ""}" data-tint="gradient">Glow</button>
            </div>
            ${w.card_tint === "tinted" || w.card_tint === "gradient" ? `
            <label style="display:flex;flex-direction:column;gap:4px;margin-top:4px;">
              <span style="display:flex;justify-content:space-between;font-size:11.5px;font-weight:600;color:var(--muted);"><span>Tint Opacity</span><strong id="wi-tint-op-val">${Math.round(Number(w.tint_opacity ?? 0.42) * 100)}%</strong></span>
              <input type="range" id="wi-tint-op" min="5" max="100" step="5" value="${Math.round(Number(w.tint_opacity ?? 0.42) * 100)}">
            </label>
            ` : ""}
          </div>
          ` : ""}
          <div class="field-group" style="display:flex;flex-direction:column;gap:4px;">
            <span style="font-size:11.5px;font-weight:600;color:var(--muted);">Text Color</span>
            ${buildTextColorRowHtml(w.text_color || "", "witxt", "witxt-hex")}
          </div>
        </div>
        ` : ""}
        <div class="pbg-actions" style="margin-top:8px;">
          <button type="button" class="btn btn-secondary btn-sm" id="wi-apply-style-page" ${(activePage()?.widgets || []).length <= 1 ? "disabled" : ""}>Apply Style to Page</button>
        </div>
      </div>
    `;
    upgradeHelpTooltips(body);

    wireTablistKeyboard(body.querySelector("#wsec-tablist"), "horizontal");
    body.querySelectorAll("[data-wsec]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const next = btn.dataset.wsec;
        if (!next || next === widgetInspectorSection) return;
        widgetInspectorSection = next;
        saveUiPrefs({ widgetInspectorSection });
        body.querySelectorAll("[data-wsec]").forEach((b) => {
          const on = b.dataset.wsec === widgetInspectorSection;
          b.classList.toggle("active", on);
          b.setAttribute("aria-selected", on ? "true" : "false");
          b.setAttribute("tabindex", on ? "0" : "-1");
        });
        body.querySelectorAll("[data-wi-sec]").forEach((pane) => {
          pane.classList.toggle("hidden", pane.dataset.wiSec !== widgetInspectorSection);
        });
      });
    });

    if ($("#wi-back-page")) {
      $("#wi-back-page").addEventListener("click", () => {
        selectedWidgetId = null;
        renderCanvas();
        renderInspector();
      });
    }
    if ($("#wi-top-dup")) {
      $("#wi-top-dup").addEventListener("click", () => duplicateSelectedWidget());
    }
    if ($("#wi-top-del")) {
      $("#wi-top-del").addEventListener("click", () => removeSelectedWidget());
    }
    $("#wi-replace-type").addEventListener("change", (e) => {
      replaceWidgetInPlace(w, e.target.value);
    });
    $("#wi-show-title").addEventListener("change", (e) => {
      w.title = e.target.checked ? (w.title || defaultTitle(w.type)) : "";
      markDirty(true, true);
      renderInspector();
    });
    if ($("#wi-title")) {
      $("#wi-title").addEventListener("input", (e) => {
        w.title = e.target.value;
        updateWidgetPill(null, w);
        markDirty(true);
      });
    }
    const syncOverlayAndIframe = (needsReflow = false) => {
      const node = document.querySelector(`.grid-widget[data-id="${CSS.escape(w.id)}"]`);
      if (node) {
        applyWidgetBox(node, w);
        updateWidgetPill(node, w);
      }
      syncWidgetToIframe(w);
      markDirty(needsReflow, true);
    };
    const updatePx = () => {
      const nx = clampInt($("#wi-px-x").value, 0, innerW);
      const ny = clampInt($("#wi-px-y").value, 0, innerH);
      const nw = clampInt($("#wi-px-w").value, 40, innerW);
      const nh = clampInt($("#wi-px-h").value, 30, innerH);
      w.w_pct = Number(Math.min(100, (nw / innerW) * 100).toFixed(3));
      w.h_pct = Number(Math.min(100, (nh / innerH) * 100).toFixed(3));
      w.x_pct = Number(Math.min(100 - w.w_pct, (nx / innerW) * 100).toFixed(3));
      w.y_pct = Number(Math.min(100 - w.h_pct, (ny / innerH) * 100).toFixed(3));
      syncOverlayAndIframe(["hourly_weather", "photo", "calendar", "feeds", "todos", "stocks"].includes(w.type));
    };
    for (const id of ["#wi-px-x", "#wi-px-y", "#wi-px-w", "#wi-px-h"]) {
      $(id).addEventListener("change", updatePx);
    }
    $("#wi-z-up").addEventListener("click", () => {
      const page = activePage();
      if (!page) return;
      const others = page.widgets.filter((item) => item.id !== w.id);
      const maxZ = others.reduce((m, item) => Math.max(m, item.z_index ?? 1), 0);
      if (maxZ >= 99) {
        page.widgets
          .slice()
          .sort((a, b) => (a.z_index ?? 1) - (b.z_index ?? 1))
          .forEach((item, idx) => { item.z_index = idx + 1; });
        w.z_index = page.widgets.length + 1;
      } else {
        w.z_index = maxZ + 1;
      }
      $("#wi-z-val").textContent = `z${w.z_index}`;
      page.widgets.forEach((item) => {
        const node = document.querySelector(`.grid-widget[data-id="${CSS.escape(item.id)}"]`);
        if (node) { applyWidgetBox(node, item); updateWidgetPill(node, item); }
        syncWidgetToIframe(item);
      });
      markDirty(false, true);
    });
    $("#wi-z-down").addEventListener("click", () => {
      const page = activePage();
      if (!page) return;
      const others = page.widgets.filter((item) => item.id !== w.id);
      const minZ = others.reduce((m, item) => Math.min(m, item.z_index ?? 1), 100);
      if (minZ > 0) {
        w.z_index = minZ - 1;
      } else {
        others.forEach((item) => { item.z_index = Math.min(100, (item.z_index ?? 0) + 1); });
        w.z_index = 0;
      }
      $("#wi-z-val").textContent = `z${w.z_index}`;
      page.widgets.forEach((item) => {
        const node = document.querySelector(`.grid-widget[data-id="${CSS.escape(item.id)}"]`);
        if (node) { applyWidgetBox(node, item); updateWidgetPill(node, item); }
        syncWidgetToIframe(item);
      });
      markDirty(false, true);
    });
    $("#wi-auto-scale").addEventListener("change", (e) => {
      if (e.target.checked) {
        w.auto_scale = true;
        w.font_scale = 1.0;
      } else {
        w.auto_scale = false;
        w.font_scale = computeEffectiveScale(w);
      }
      syncWidgetToIframe(w);
      renderInspector();
      markDirty(true, true);
    });
    if ($("#wi-fs")) {
      $("#wi-fs").addEventListener("input", (e) => {
        w.auto_scale = false;
        w.font_scale = parseFloat(e.target.value);
        $("#wi-fs-val").textContent = w.font_scale.toFixed(2);
        syncWidgetToIframe(w);
        markDirty(false);
      });
    }
    $("#wi-align-h").querySelectorAll(".align-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        w.align_h = btn.dataset.ah;
        $("#wi-align-h").querySelectorAll(".align-btn").forEach((b) => {
          const on = b === btn;
          b.classList.toggle("active", on);
          b.setAttribute("aria-pressed", on ? "true" : "false");
        });
        syncWidgetToIframe(w);
        markDirty(false, true);
      });
    });
    $("#wi-align-v").querySelectorAll(".align-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        w.align_v = btn.dataset.av;
        $("#wi-align-v").querySelectorAll(".align-btn").forEach((b) => {
          const on = b === btn;
          b.classList.toggle("active", on);
          b.setAttribute("aria-pressed", on ? "true" : "false");
        });
        syncWidgetToIframe(w);
        markDirty(false, true);
      });
    });
    $("#wi-border").addEventListener("change", (e) => {
      w.show_border = e.target.checked;
      syncWidgetToIframe(w);
      markDirty(false, true);
    });
    body.querySelectorAll("[data-wi-surf]").forEach((btn) => {
      btn.addEventListener("click", () => {
        w.backdrop = btn.dataset.wiSurf || (activeDevice === "tablet" ? "glass" : "solid");
        w.transparent_bg = w.backdrop === "halo";
        syncWidgetToIframe(w);
        renderInspector();
        markDirty(false, true);
      });
    });
    body.querySelectorAll("[data-wiacc]").forEach((btn) => {
      btn.addEventListener("click", () => {
        w.accent_color = btn.dataset.wiacc || "";
        if (!w.accent_color) w.card_tint = "neutral";
        syncWidgetToIframe(w);
        renderInspector();
        markDirty(false, true);
      });
    });
    if ($("#wiacc-hex") || $("#wiacc-hextxt")) {
      const applyAccHex = (val, commit) => {
        const hex = resolveKioskHex(val);
        if (!hex) return;
        w.accent_color = hex;
        if ($("#wiacc-hex")) $("#wiacc-hex").value = hex;
        if ($("#wiacc-hextxt")) $("#wiacc-hextxt").value = hex;
        body.querySelectorAll("[data-wiacc]").forEach((b) => b.classList.toggle("active", b.dataset.wiacc === hex));
        syncWidgetToIframe(w);
        markDirty(commit, commit);
      };
      if ($("#wiacc-hex")) {
        $("#wiacc-hex").addEventListener("input", (e) => applyAccHex(e.target.value, false));
        $("#wiacc-hex").addEventListener("change", (e) => applyAccHex(e.target.value, true));
      }
      if ($("#wiacc-hextxt")) {
        $("#wiacc-hextxt").addEventListener("input", (e) => applyAccHex(e.target.value, false));
        $("#wiacc-hextxt").addEventListener("change", (e) => applyAccHex(e.target.value, true));
      }
    }
    body.querySelectorAll("#wi-tint-grp [data-tint]").forEach((btn) => {
      btn.addEventListener("click", () => {
        w.card_tint = btn.dataset.tint || "neutral";
        if (w.card_tint !== "neutral" && !resolveKioskHex(w.accent_color)) {
          w.accent_color = "#38bdf8";
        }
        syncWidgetToIframe(w);
        renderInspector();
        markDirty(false, true);
      });
    });
    if ($("#wi-tint-op")) {
      $("#wi-tint-op").addEventListener("input", (e) => {
        const pct = clampInt(e.target.value, 5, 100);
        w.tint_opacity = Number((pct / 100).toFixed(2));
        if ($("#wi-tint-op-val")) $("#wi-tint-op-val").textContent = `${pct}%`;
        syncWidgetToIframe(w);
      });
      $("#wi-tint-op").addEventListener("change", () => markDirty(false, true));
    }
    body.querySelectorAll("[data-witxt]").forEach((btn) => {
      btn.addEventListener("click", () => {
        w.text_color = btn.dataset.witxt || "";
        syncWidgetToIframe(w);
        renderInspector();
        markDirty(false, true);
      });
    });
    if ($("#witxt-hex")) {
      const onTxtHex = (e, commit) => {
        w.text_color = e.target.value;
        syncWidgetToIframe(w);
        markDirty(commit, commit);
      };
      $("#witxt-hex").addEventListener("input", (e) => onTxtHex(e, false));
      $("#witxt-hex").addEventListener("change", (e) => onTxtHex(e, true));
    }
    if ($("#wi-apply-style-page")) {
      $("#wi-apply-style-page").addEventListener("click", () => {
        const p = activePage();
        if (!p) return;
        let count = 0;
        (p.widgets || []).forEach((other) => {
          if (other.type === "status_bar") return;
          other.backdrop = w.backdrop;
          other.transparent_bg = !!w.transparent_bg;
          other.show_border = !!w.show_border;
          other.accent_color = w.accent_color || "";
          other.card_tint = w.card_tint || "neutral";
          other.tint_opacity = w.tint_opacity ?? 0.42;
          other.text_color = w.text_color || "";
          syncWidgetToIframe(other);
          count++;
        });
        markDirty(true, true);
        showToast(`Applied style to ${count} widgets on "${p.name}"`);
      });
    }
    renderTypeSpecificInspector(w, $("#wi-specific"));
  }

  const US_HOLIDAYS = [
    ["new_years", "New Year's Day"],
    ["mlk_day", "MLK Jr. Day"],
    ["presidents_day", "Presidents' Day"],
    ["memorial_day", "Memorial Day"],
    ["juneteenth", "Juneteenth"],
    ["independence_day", "Independence Day"],
    ["labor_day", "Labor Day"],
    ["indigenous_peoples", "Columbus / Indigenous Peoples' Day"],
    ["veterans_day", "Veterans Day"],
    ["thanksgiving", "Thanksgiving"],
    ["christmas", "Christmas Day"],
  ];

  const MONTHS = [
    [1, "January (Standard Calendar Year)"],
    [2, "February"],
    [3, "March"],
    [4, "April"],
    [5, "May"],
    [6, "June"],
    [7, "July"],
    [8, "August"],
    [9, "September"],
    [10, "October (US Federal FY)"],
    [11, "November"],
    [12, "December"],
  ];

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

  function buildTimezoneSelectHtml(curTz) {
    const POPULAR_TZS = [
      ["America/New_York", "New York (ET)"],
      ["America/Chicago", "Chicago (CT)"],
      ["America/Denver", "Denver (MT)"],
      ["America/Los_Angeles", "Los Angeles (PT)"],
      ["America/Anchorage", "Anchorage (AKT)"],
      ["Pacific/Honolulu", "Honolulu (HT)"],
      ["America/Toronto", "Toronto"],
      ["America/Vancouver", "Vancouver"],
      ["America/Sao_Paulo", "São Paulo"],
      ["UTC", "UTC"],
      ["Europe/London", "London (UK)"],
      ["Europe/Amsterdam", "Amsterdam / Holland (CET)"],
      ["Europe/Stockholm", "Stockholm / Sweden (CET)"],
      ["Europe/Paris", "Paris (CET)"],
      ["Europe/Berlin", "Berlin (CET)"],
      ["Europe/Rome", "Rome (CET)"],
      ["Europe/Athens", "Athens (EET)"],
      ["Asia/Dubai", "Dubai (GST)"],
      ["Asia/Kolkata", "Mumbai / India (IST)"],
      ["Asia/Bangkok", "Bangkok (ICT)"],
      ["Asia/Singapore", "Singapore (SGT)"],
      ["Asia/Hong_Kong", "Hong Kong (HKT)"],
      ["Asia/Tokyo", "Tokyo (JST)"],
      ["Asia/Seoul", "Seoul (KST)"],
      ["Australia/Sydney", "Sydney (AEST)"],
      ["Pacific/Auckland", "Auckland (NZST)"],
    ];
    const allTzs = (typeof Intl !== "undefined" && Intl.supportedValuesOf)
      ? Intl.supportedValuesOf("timeZone")
      : POPULAR_TZS.map(([tz]) => tz);
    const popSet = new Set(POPULAR_TZS.map(([tz]) => tz));
    const popOpts = POPULAR_TZS.map(([tz, lbl]) =>
      `<option value="${escapeAttr(tz)}" ${curTz === tz ? "selected" : ""}>${escapeHtml(lbl)}</option>`
    ).join("");
    const otherOpts = allTzs
      .filter((tz) => !popSet.has(tz))
      .map((tz) => `<option value="${escapeAttr(tz)}" ${curTz === tz ? "selected" : ""}>${escapeHtml(tz.replace(/_/g, " "))}</option>`)
      .join("");
    const customOpt = curTz && !popSet.has(curTz) && !allTzs.includes(curTz)
      ? `<option value="${escapeAttr(curTz)}" selected>${escapeHtml(curTz)}</option>`
      : "";
    return `${customOpt}<optgroup label="Popular Cities">${popOpts}</optgroup><optgroup label="All Timezones">${otherOpts}</optgroup>`;
  }

  function renderTypeSpecificInspector(w, container) {
    const s = w.settings;
    if (w.type === "clock") {
      const style = s.style || "header";
      const centralTz = (config && config.schedule && config.schedule.timezone) || "America/New_York";
      const isTzOverride = Boolean(s.override_timezone);
      const curTz = s.timezone || centralTz;
      container.innerHTML = `
        <label>Clock Face Style
          <select id="sp-cstyle">
            <option value="header" ${style === "header" ? "selected" : ""}>Date / Time Bar</option>
            <option value="analog" ${style === "analog" ? "selected" : ""}>Analog Watchface</option>
            <option value="swiss" ${style === "swiss" ? "selected" : ""}>Swiss Railway (Mondaine)</option>
            <option value="braun" ${style === "braun" ? "selected" : ""}>Braun / Dieter Rams Minimal</option>
            <option value="lcd" ${style === "lcd" ? "selected" : ""}>Retro 7-Segment LCD</option>
            <option value="dotmatrix" ${style === "dotmatrix" ? "selected" : ""}>Dot-Matrix LED</option>
            <option value="orbit" ${style === "orbit" ? "selected" : ""}>Concentric Orbit Rings</option>
            <option value="newspaper" ${style === "newspaper" ? "selected" : ""}>Typographic Newspaper Serif</option>
            <option value="word" ${style === "word" ? "selected" : ""}>Word Clock</option>
            <option value="flip" ${style === "flip" ? "selected" : ""}>Split-Flap / Flip Clock</option>
            <option value="editorial" ${style === "editorial" ? "selected" : ""}>Editorial Minimalist</option>
            <option value="vertical" ${style === "vertical" ? "selected" : ""}>Vertical Stacked</option>
            <option value="ai_literary" ${style === "ai_literary" ? "selected" : ""} ${!isAiReady() && style !== "ai_literary" ? "disabled" : ""}>AI · Literary / Author Clock${!isAiReady() ? " (Configure AI)" : ""}</option>
          </select>
        </label>
        ${style === "ai_literary" ? `
        <label>Passage Refresh Interval
          <select id="sp-ai-cint">
            <option value="15" ${Number(s.ai_interval_min || 15) === 15 ? "selected" : ""}>Every 15 minutes</option>
            <option value="30" ${Number(s.ai_interval_min || 15) === 30 ? "selected" : ""}>Every 30 minutes</option>
            <option value="60" ${Number(s.ai_interval_min || 15) === 60 ? "selected" : ""}>Every 60 minutes</option>
          </select>
        </label>` : ""}
        ${style === "analog" ? `
        <label>Analog Dial Theme
          <select id="sp-dial">
            <option value="bauhaus" ${(s.dial_theme || "bauhaus") === "bauhaus" ? "selected" : ""}>Bauhaus (Clean Ticks)</option>
            <option value="roman" ${s.dial_theme === "roman" ? "selected" : ""}>Classic Roman Numerals</option>
          </select>
        </label>` : ""}
        ${!isTzOverride ? `
        <div class="bg-page-badge">Timezone: <strong>${escapeHtml(centralTz)}</strong> (Central)</div>
        <div class="geo-row">
          <button type="button" class="btn btn-secondary btn-sm" id="sp-tz-edit-central">Edit Central…</button>
          <button type="button" class="btn btn-secondary btn-sm" id="sp-tz-override">Override</button>
        </div>
        ` : `
        <div class="geo-row" style="justify-content:space-between;align-items:center;">
          <span class="muted" style="font-size:12px;">Custom clock timezone</span>
          <button type="button" class="btn btn-secondary btn-sm" id="sp-tz-revert">Use Central</button>
        </div>
        <label>Timezone
          <select id="sp-tz-sel">${buildTimezoneSelectHtml(curTz)}</select>
        </label>
        <label>City / Zone Label (optional)
          <input type="text" id="sp-tz-lbl" value="${escapeAttr(s.tz_label || "")}" placeholder="${escapeAttr(curTz.split("/").pop().replace(/_/g, " "))}">
        </label>
        `}
        <label class="checkbox-row"><input type="checkbox" id="sp-date" ${s.show_date !== false ? "checked" : ""}> Show date</label>
        <label class="checkbox-row"><input type="checkbox" id="sp-24h" ${s.use_24h ? "checked" : ""}> 24-hour clock</label>
        <label class="checkbox-row"><input type="checkbox" id="sp-ampm" ${s.show_ampm !== false ? "checked" : ""} ${s.use_24h ? "disabled" : ""}> Show AM / PM</label>
        <label class="checkbox-row"><input type="checkbox" id="sp-upd" ${s.show_updated === true ? "checked" : ""}> Show updated timestamp</label>
      `;
      $("#sp-cstyle").addEventListener("change", (e) => {
        s.style = e.target.value;
        markDirty(true, true);
        renderInspector();
      });
      if ($("#sp-ai-cint")) {
        $("#sp-ai-cint").addEventListener("change", (e) => {
          s.ai_interval_min = clampInt(e.target.value, 5, 60);
          markDirty(true, true);
        });
      }
      if ($("#sp-dial")) {
        $("#sp-dial").addEventListener("change", (e) => { s.dial_theme = e.target.value; markDirty(true, true); });
      }
      if ($("#sp-tz-edit-central")) $("#sp-tz-edit-central").addEventListener("click", () => openDeviceModal("schedule"));
      if ($("#sp-tz-override")) {
        $("#sp-tz-override").addEventListener("click", () => {
          s.override_timezone = true;
          s.timezone = s.timezone || centralTz;
          markDirty(true, true);
          renderInspector();
        });
      }
      if ($("#sp-tz-revert")) {
        $("#sp-tz-revert").addEventListener("click", () => {
          s.override_timezone = false;
          s.tz_label = "";
          markDirty(true, true);
          renderInspector();
        });
      }
      if ($("#sp-tz-sel")) {
        $("#sp-tz-sel").addEventListener("change", (e) => {
          s.timezone = e.target.value;
          markDirty(true, true);
          renderInspector();
        });
      }
      if ($("#sp-tz-lbl")) {
        $("#sp-tz-lbl").addEventListener("input", (e) => { s.tz_label = e.target.value; markDirty(true); });
      }
      $("#sp-date").addEventListener("change", (e) => { s.show_date = e.target.checked; markDirty(true, true); });
      $("#sp-24h").addEventListener("change", (e) => {
        s.use_24h = e.target.checked;
        if ($("#sp-ampm")) $("#sp-ampm").disabled = s.use_24h;
        markDirty(true, true);
      });
      $("#sp-ampm").addEventListener("change", (e) => { s.show_ampm = e.target.checked; markDirty(true, true); });
      $("#sp-upd").addEventListener("change", (e) => { s.show_updated = e.target.checked; markDirty(true, true); });
      return;
    }

    if (w.type === "date") {
      const style = s.style || "banner";
      container.innerHTML = `
        <label>Date Style
          <select id="sp-dstyle">
            <option value="banner" ${style === "banner" ? "selected" : ""}>Banner (Full Date)</option>
            <option value="calendar_page" ${style === "calendar_page" ? "selected" : ""}>Tear-Off Calendar Page</option>
            <option value="minimal" ${style === "minimal" ? "selected" : ""}>Editorial Stacked</option>
          </select>
        </label>
        <label class="checkbox-row"><input type="checkbox" id="sp-dyr" ${s.show_year !== false ? "checked" : ""}> Show year</label>
        <label class="checkbox-row"><input type="checkbox" id="sp-dwk" ${s.show_week_num ? "checked" : ""}> Show week &amp; day-of-year</label>
      `;
      $("#sp-dstyle").addEventListener("change", (e) => { s.style = e.target.value; markDirty(true, true); });
      $("#sp-dyr").addEventListener("change", (e) => { s.show_year = e.target.checked; markDirty(true, true); });
      $("#sp-dwk").addEventListener("change", (e) => { s.show_week_num = e.target.checked; markDirty(true, true); });
      return;
    }

    if (w.type === "hourly_weather" || w.type === "sun_moon_aqi") {
      const isHourly = w.type === "hourly_weather";
      const isOverride = Boolean(s.override_location) || s.use_global_location === false;
      const gLoc = (config && config.location) || { location_name: "New York", units: "imperial" };
      container.innerHTML = `
        ${!isOverride ? `
        <div class="bg-page-badge">Location: <strong>${escapeHtml(gLoc.location_name || "Shared")}</strong> (Central)</div>
        <div class="geo-row">
          <button type="button" class="btn btn-secondary btn-sm" id="sp-edit-glob">Edit Central Location…</button>
          <button type="button" class="btn btn-secondary btn-sm" id="sp-override-loc">Override</button>
        </div>
        ` : `
        <div class="geo-row" style="justify-content:space-between;align-items:center;">
          <span class="muted" style="font-size:12px;">Custom card location override</span>
          <button type="button" class="btn btn-secondary btn-sm" id="sp-revert-loc">Use Central</button>
        </div>
        <label>
          Search City (Open-Meteo)
          <div class="geo-row">
            <input type="text" id="sp-geo-q" placeholder="e.g. Boston">
            <button type="button" class="btn btn-secondary btn-sm" id="sp-geo-btn">Find</button>
          </div>
          <div id="sp-geo-res" class="geo-results"></div>
        </label>
        <label>Display Location<input type="text" id="sp-loc" value="${escapeAttr(s.location_name || "")}"></label>
        <div class="form-grid">
          <label>Latitude<input type="number" step="0.0001" id="sp-lat" value="${s.latitude ?? 40.7128}"></label>
          <label>Longitude<input type="number" step="0.0001" id="sp-lon" value="${s.longitude ?? -74.006}"></label>
        </div>
        `}
        ${isHourly ? `
        <div class="form-grid">
          ${!isOverride ? "" : `
          <label>Units
            <select id="sp-units">
              <option value="imperial" ${s.units !== "metric" ? "selected" : ""}>Imperial (°F)</option>
              <option value="metric" ${s.units === "metric" ? "selected" : ""}>Metric (°C)</option>
            </select>
          </label>`}
          <label>Hours Ahead<input type="number" id="sp-hrs" min="6" max="24" value="${s.hours ?? 12}"></label>
        </div>
        <label class="checkbox-row"><input type="checkbox" id="sp-hw-show-loc" ${s.show_location !== false ? "checked" : ""}> Show location name</label>` : ""}
      `;
      if ($("#sp-edit-glob")) $("#sp-edit-glob").addEventListener("click", () => openDeviceModal("location"));
      if ($("#sp-override-loc")) {
        $("#sp-override-loc").addEventListener("click", () => {
          s.override_location = true;
          s.use_global_location = false;
          markDirty(true, true);
          renderInspector();
        });
      }
      if ($("#sp-revert-loc")) {
        $("#sp-revert-loc").addEventListener("click", () => {
          s.override_location = false;
          s.use_global_location = true;
          markDirty(true, true);
          renderInspector();
        });
      }
      if ($("#sp-loc")) $("#sp-loc").addEventListener("input", (e) => { s.location_name = e.target.value; markDirty(true); });
      if ($("#sp-lat")) $("#sp-lat").addEventListener("change", (e) => { s.latitude = parseFloat(e.target.value); markDirty(true); });
      if ($("#sp-lon")) $("#sp-lon").addEventListener("change", (e) => { s.longitude = parseFloat(e.target.value); markDirty(true); });
      if (isHourly) {
        if ($("#sp-hw-show-loc")) {
          $("#sp-hw-show-loc").addEventListener("change", (e) => {
            s.show_location = e.target.checked;
            markDirty(true, true);
          });
        }
        if ($("#sp-units")) $("#sp-units").addEventListener("change", (e) => { s.units = e.target.value; markDirty(true); });
        $("#sp-hrs").addEventListener("change", (e) => { s.hours = clampInt(e.target.value, 6, 24); markDirty(true); });
      }
      wireCityGeocode(s);
      return;
    }

    if (w.type === "stocks") {
      const symStr = Array.isArray(s.symbols)
        ? s.symbols.join(", ")
        : (String(s.symbols || "SPY").trim() || "SPY");
      container.innerHTML = `
        <label>Yahoo Finance Ticker(s) <span class="muted" style="font-weight:400;">(1 = Hero, 2+ = Watchlist)</span>
          <input type="text" id="sp-syms" value="${escapeAttr(symStr)}" placeholder="e.g. SPY or AAPL, SPY, BTC-USD">
        </label>
        <label class="checkbox-row">
          <input type="checkbox" id="sp-spark" ${s.show_sparkline !== false ? "checked" : ""}>
          Show daily sparkline
        </label>
      `;
      $("#sp-syms").addEventListener("input", (e) => {
        const syms = e.target.value
          .split(/[\s,]+/)
          .map((x) => x.trim().toUpperCase())
          .filter(Boolean)
          .slice(0, 10);
        s.symbols = syms;
        markDirty(true);
      });
      $("#sp-spark").addEventListener("change", (e) => { s.show_sparkline = e.target.checked; markDirty(true, true); });
      return;
    }

    if (w.type === "countdown") {
      const selectedHols = new Set(s.us_holidays || []);
      s.custom_dates = s.custom_dates || [];
      const holBoxes = US_HOLIDAYS.map(([k, label]) => `
        <label class="checkbox-row">
          <input type="checkbox" class="sp-hol" value="${k}" ${selectedHols.has(k) ? "checked" : ""}>
          ${escapeHtml(label)}
        </label>
      `).join("");
      const cdStyle = s.display_style || "auto";
      container.innerHTML = `
        <label>Display Format
          <select id="sp-cd-style">
            <option value="auto" ${cdStyle === "auto" ? "selected" : ""}>Auto (Hero for 1 date, List for 2+)</option>
            <option value="list" ${cdStyle === "list" ? "selected" : ""}>List (Multiple Dates)</option>
            <option value="hero" ${cdStyle === "hero" ? "selected" : ""}>Hero (Big Single Next Date)</option>
          </select>
        </label>
        <label class="checkbox-row">
          <input type="checkbox" id="sp-next-hol" ${s.include_next_us_holiday !== false ? "checked" : ""}>
          Auto-include Next Upcoming US Holiday
        </label>
        <label>Pinned Auto-Rolling US Holidays
          <div class="holiday-grid">${holBoxes}</div>
        </label>
        <label>Max Items<input type="number" id="sp-cd-max" min="1" max="12" value="${s.max_items ?? 5}"></label>
        <label>Custom Target Dates</label>
        <div id="sp-cd-list" class="todo-editor-list"></div>
        <button type="button" class="btn btn-secondary btn-sm" id="sp-cd-add">+ Add Custom Date</button>
      `;
      $("#sp-cd-style").addEventListener("change", (e) => { s.display_style = e.target.value; markDirty(true, true); });
      $("#sp-next-hol").addEventListener("change", (e) => { s.include_next_us_holiday = e.target.checked; markDirty(true); });
      $("#sp-cd-max").addEventListener("change", (e) => { s.max_items = clampInt(e.target.value, 1, 12); markDirty(true); });
      container.querySelectorAll(".sp-hol").forEach((cb) => {
        cb.addEventListener("change", () => {
          s.us_holidays = [...container.querySelectorAll(".sp-hol:checked")].map((x) => x.value);
          markDirty(true);
        });
      });
      const list = $("#sp-cd-list");
      s.custom_dates.forEach((item, idx) => {
        const row = document.createElement("div");
        row.className = "todo-editor-row";
        row.innerHTML = `
          <input type="text" placeholder="Event" value="${escapeAttr(item.label || "")}">
          <input type="text" placeholder="YYYY-MM-DD" value="${escapeAttr(item.date || "")}" style="max-width:108px;">
          <button type="button" class="btn-icon" aria-label="Delete">×</button>
        `;
        row.children[0].addEventListener("input", (e) => { item.label = e.target.value; markDirty(true); });
        row.children[1].addEventListener("input", (e) => { item.date = e.target.value; markDirty(true); });
        row.children[2].addEventListener("click", () => {
          s.custom_dates.splice(idx, 1);
          markDirty(true);
          renderInspector();
        });
        list.appendChild(row);
      });
      $("#sp-cd-add").addEventListener("click", () => {
        s.custom_dates.push({ label: "Vacation", date: "2027-07-01" });
        markDirty(true);
        renderInspector();
      });
      return;
    }

    if (w.type === "workday") {
      const fyMonth = Number(s.fiscal_year_start_month ?? 1);
      const monthOpts = MONTHS.map(([num, name]) =>
        `<option value="${num}" ${fyMonth === num ? "selected" : ""}>${escapeHtml(name)}</option>`
      ).join("");
      container.innerHTML = `
        <div class="form-grid">
          <label>Start Hour (0–23)<input type="number" id="sp-wd-s" min="0" max="23" value="${s.start_hour ?? 9}"></label>
          <label>End Hour (1–24)<input type="number" id="sp-wd-e" min="1" max="24" value="${s.end_hour ?? 17}"></label>
        </div>
        <label>Company Fiscal Year Start Month
          <select id="sp-fy-m">${monthOpts}</select>
        </label>
        <label class="checkbox-row"><input type="checkbox" id="sp-wd-wk" ${s.show_week !== false ? "checked" : ""}> Show workweek progress</label>
        <label class="checkbox-row"><input type="checkbox" id="sp-wd-q" ${s.show_quarter !== false ? "checked" : ""}> Show fiscal quarter progress</label>
      `;
      $("#sp-wd-s").addEventListener("change", (e) => { s.start_hour = clampInt(e.target.value, 0, 23); markDirty(true); });
      $("#sp-wd-e").addEventListener("change", (e) => { s.end_hour = clampInt(e.target.value, 1, 24); markDirty(true); });
      $("#sp-fy-m").addEventListener("change", (e) => { s.fiscal_year_start_month = clampInt(e.target.value, 1, 12); markDirty(true); });
      $("#sp-wd-wk").addEventListener("change", (e) => { s.show_week = e.target.checked; markDirty(true); });
      $("#sp-wd-q").addEventListener("change", (e) => { s.show_quarter = e.target.checked; markDirty(true); });
      return;
    }

    if (w.type === "world_clock") {
      s.zones = s.zones || [];
      const POPULAR_TZS = [
        ["America/New_York", "New York (ET)", "NYC"],
        ["America/Chicago", "Chicago (CT)", "CHI"],
        ["America/Denver", "Denver (MT)", "DEN"],
        ["America/Los_Angeles", "Los Angeles (PT)", "LAX"],
        ["America/Anchorage", "Anchorage (AKT)", "ANC"],
        ["Pacific/Honolulu", "Honolulu (HT)", "HNL"],
        ["America/Toronto", "Toronto", "TOR"],
        ["America/Vancouver", "Vancouver", "YVR"],
        ["America/Sao_Paulo", "São Paulo", "SAO"],
        ["UTC", "UTC", "UTC"],
        ["Europe/London", "London (UK)", "LON"],
        ["Europe/Paris", "Paris (CET)", "PAR"],
        ["Europe/Berlin", "Berlin (CET)", "BER"],
        ["Europe/Rome", "Rome (CET)", "ROM"],
        ["Europe/Athens", "Athens (EET)", "ATH"],
        ["Asia/Dubai", "Dubai (GST)", "DXB"],
        ["Asia/Kolkata", "Mumbai / India (IST)", "IND"],
        ["Asia/Bangkok", "Bangkok (ICT)", "BKK"],
        ["Asia/Singapore", "Singapore (SGT)", "SIN"],
        ["Asia/Hong_Kong", "Hong Kong (HKT)", "HKG"],
        ["Asia/Tokyo", "Tokyo (JST)", "TYO"],
        ["Asia/Seoul", "Seoul (KST)", "SEL"],
        ["Australia/Sydney", "Sydney (AEST)", "SYD"],
        ["Pacific/Auckland", "Auckland (NZST)", "AKL"],
      ];
      const allTzs = (typeof Intl !== "undefined" && Intl.supportedValuesOf)
        ? Intl.supportedValuesOf("timeZone")
        : POPULAR_TZS.map(([tz]) => tz);
      const popSet = new Set(POPULAR_TZS.map(([tz]) => tz));
      const popShortMap = Object.fromEntries(POPULAR_TZS.map(([tz, , code]) => [tz, code]));

      const buildTzOptions = (curTz) => {
        const popOpts = POPULAR_TZS.map(([tz, lbl]) =>
          `<option value="${escapeAttr(tz)}" ${curTz === tz ? "selected" : ""}>${escapeHtml(lbl)}</option>`
        ).join("");
        const otherOpts = allTzs
          .filter((tz) => !popSet.has(tz))
          .map((tz) => `<option value="${escapeAttr(tz)}" ${curTz === tz ? "selected" : ""}>${escapeHtml(tz.replace(/_/g, " "))}</option>`)
          .join("");
        const customOpt = curTz && !popSet.has(curTz) && !allTzs.includes(curTz)
          ? `<option value="${escapeAttr(curTz)}" selected>${escapeHtml(curTz)}</option>`
          : "";
        return `${customOpt}<optgroup label="Popular Cities">${popOpts}</optgroup><optgroup label="All Timezones">${otherOpts}</optgroup>`;
      };

      container.innerHTML = `
        <label class="checkbox-row"><input type="checkbox" id="sp-wc-24h" ${s.use_24h ? "checked" : ""}> 24-hour format</label>
        <label>Timezones</label>
        <div id="sp-wc-list" class="todo-editor-list"></div>
        <button type="button" class="btn btn-secondary btn-sm" id="sp-wc-add">+ Add Zone</button>
      `;
      $("#sp-wc-24h").addEventListener("change", (e) => { s.use_24h = e.target.checked; markDirty(true); });
      const list = $("#sp-wc-list");
      s.zones.forEach((z, idx) => {
        const row = document.createElement("div");
        row.className = "todo-editor-row";
        row.innerHTML = `
          <input type="text" placeholder="Label" value="${escapeAttr(z.label || "")}" style="max-width:68px;">
          <select aria-label="Timezone">${buildTzOptions(z.timezone || "UTC")}</select>
          <button type="button" class="btn-icon" aria-label="Delete">×</button>
        `;
        row.children[0].addEventListener("input", (e) => { z.label = e.target.value; markDirty(true); });
        row.children[1].addEventListener("change", (e) => {
          const prevDefault = popShortMap[z.timezone] || (z.timezone || "").split("/").pop().replace(/_/g, " ").slice(0, 6).toUpperCase();
          z.timezone = e.target.value;
          if (!z.label || z.label === "UTC" || z.label === prevDefault) {
            z.label = popShortMap[z.timezone] || z.timezone.split("/").pop().replace(/_/g, " ").slice(0, 6).toUpperCase();
            row.children[0].value = z.label;
          }
          markDirty(true, true);
        });
        row.children[2].addEventListener("click", () => {
          s.zones.splice(idx, 1);
          markDirty(true, true);
          renderInspector();
        });
        list.appendChild(row);
      });
      $("#sp-wc-add").addEventListener("click", () => {
        s.zones.push({ label: "LON", timezone: "Europe/London" });
        markDirty(true, true);
        renderInspector();
      });
      return;
    }

    if (w.type === "uptime") {
      s.targets = s.targets || [];
      container.innerHTML = `
        <label>Service Targets (http(s)://… or host:port)</label>
        <div id="sp-up-list" class="todo-editor-list"></div>
        <button type="button" class="btn btn-secondary btn-sm" id="sp-up-add">+ Add Target</button>
      `;
      const list = $("#sp-up-list");
      s.targets.forEach((t, idx) => {
        const row = document.createElement("div");
        row.className = "todo-editor-row";
        row.innerHTML = `
          <input type="text" placeholder="Label" value="${escapeAttr(t.label || "")}" style="max-width:84px;">
          <input type="text" placeholder="homeassistant.local:8123" value="${escapeAttr(t.target || "")}">
          <button type="button" class="btn-icon" aria-label="Delete">×</button>
        `;
        row.children[0].addEventListener("input", (e) => { t.label = e.target.value; markDirty(true); });
        row.children[1].addEventListener("input", (e) => { t.target = e.target.value; markDirty(true); });
        row.children[2].addEventListener("click", () => {
          s.targets.splice(idx, 1);
          markDirty(true);
          renderInspector();
        });
        list.appendChild(row);
      });
      $("#sp-up-add").addEventListener("click", () => {
        s.targets.push({ label: "Service", target: "http://homeassistant.local:8123" });
        markDirty(true);
        renderInspector();
      });
      return;
    }

    if (w.type === "photo") {
      const src = s.source || "uploaded";
      const showArtQuery = src === "artic" || src === "met";
      const showRssUrl = src === "rss_image";
      const showUploadBox = src === "uploaded";
      container.innerHTML = `
        <label>Image Source
          <select id="sp-psrc">
            <option value="uploaded" ${src === "uploaded" ? "selected" : ""}>Uploaded Photos</option>
            <option value="bing" ${src === "bing" ? "selected" : ""}>Bing Photo of the Day</option>
            <option value="nasa_apod" ${src === "nasa_apod" ? "selected" : ""}>NASA Astronomy Picture of the Day</option>
            <option value="artic" ${src === "artic" ? "selected" : ""}>Art Institute of Chicago (Public Domain)</option>
            <option value="met" ${src === "met" ? "selected" : ""}>Metropolitan Museum of Art (Open Access)</option>
            <option value="wikimedia" ${src === "wikimedia" ? "selected" : ""}>Wikimedia Picture of the Day</option>
            <option value="xkcd" ${src === "xkcd" ? "selected" : ""}>Daily XKCD Comic</option>
            <option value="rss_image" ${src === "rss_image" ? "selected" : ""}>Custom Image RSS / Atom Feed</option>
            <option value="ai_art" ${src === "ai_art" ? "selected" : ""} ${!isAiReady() && src !== "ai_art" ? "disabled" : ""}>AI · Custom E-Ink Art${!isAiReady() ? " (Configure AI)" : ""}</option>
            <option value="ai_weather_art" ${src === "ai_weather_art" ? "selected" : ""} ${!isAiReady() && src !== "ai_weather_art" ? "disabled" : ""}>AI · Weather-Reactive Art${!isAiReady() ? " (Configure AI)" : ""}</option>
            <option value="ai_comic" ${src === "ai_comic" ? "selected" : ""} ${!isAiReady() && src !== "ai_comic" ? "disabled" : ""}>AI · Daily Editorial Sketch / Comic${!isAiReady() ? " (Configure AI)" : ""}</option>
          </select>
        </label>
        ${src === "ai_art" ? `<label>AI Art Prompt<input type="text" id="sp-ph-aiprompt" value="${escapeAttr(s.ai_prompt || "")}" placeholder="e.g. minimalist ink sketch of a lighthouse"></label>` : ""}
        ${(src === "ai_art" || src === "ai_weather_art" || src === "ai_comic") ? `
      <div class="pbg-actions">
          <button type="button" class="btn btn-secondary btn-sm" id="sp-ph-airegen" ${!isAiReady() ? "disabled" : ""}>Generate / Regenerate AI Art</button>
          <span class="muted" style="font-size:11px;">On-demand only (stays within free tier). Runs in background so you can navigate away.</span>
        </div>` : ""}
        ${showArtQuery ? `
        <label>Art Topic / Search Query (optional)
          <input type="text" id="sp-artq" value="${escapeAttr(s.art_query || "")}" placeholder="e.g. woodblock, landscape, etching">
        </label>` : ""}
        ${showRssUrl ? `
        <label>Image RSS / Atom Feed URL
          <input type="text" id="sp-rssimg" value="${escapeAttr(s.rss_feed_url || "")}" placeholder="https://example.com/photos/feed.xml">
        </label>` : ""}
        <div class="form-grid">
          <label>Fit
            <select id="sp-pfit">
              <option value="cover" ${(s.fit || "cover") === "cover" ? "selected" : ""}>Cover (Fill)</option>
              <option value="contain" ${s.fit === "contain" ? "selected" : ""}>Contain (Letterbox)</option>
            </select>
          </label>
          <label>Rotation
            <select id="sp-prot">
              <option value="daily" ${(s.rotation || "daily") === "daily" ? "selected" : ""}>Daily</option>
              <option value="refresh" ${s.rotation === "refresh" ? "selected" : ""}>Every Refresh</option>
            </select>
          </label>
        </div>
        <div class="form-grid">
          <label>
            Opacity (<span id="sp-pop-val">${Math.round((s.opacity ?? 1.0) * 100)}%</span>)
            <input type="range" id="sp-pop" min="0.1" max="1.0" step="0.05" value="${s.opacity ?? 1.0}">
          </label>
          <label>
            Brightness (<span id="sp-pbr-val">${Math.round((s.brightness ?? 1.0) * 100)}%</span>)
            <input type="range" id="sp-pbr" min="0.4" max="1.8" step="0.05" value="${s.brightness ?? 1.0}">
          </label>
        </div>
        ${activeDevice === "kindle" ? `<label class="checkbox-row"><input type="checkbox" id="sp-pdith" ${s.dither !== false ? "checked" : ""}> Floyd-Steinberg e-ink dithering</label>` : ""}
        <label class="checkbox-row"><input type="checkbox" id="sp-pcap" ${s.show_caption !== false ? "checked" : ""}> Show caption</label>
        ${showUploadBox ? `
        <div id="sp-media-box">
          <label>Upload Photos (PNG/JPEG/WebP)
            <input type="file" id="sp-pupload" accept="image/*" multiple>
          </label>
          <div class="muted" style="font-size:11px;margin-top:4px;">Click a thumbnail to pin/unpin it · × to delete</div>
          <div id="sp-gallery" class="media-gallery"></div>
        </div>` : ""}
      `;
      $("#sp-psrc").addEventListener("change", (e) => {
        s.source = e.target.value;
        markDirty(true, true);
        renderInspector();
      });
      if ($("#sp-ph-aiprompt")) {
        $("#sp-ph-aiprompt").addEventListener("change", (e) => { s.ai_prompt = e.target.value.trim(); markDirty(true, true); });
      }
      if ($("#sp-ph-airegen")) {
        $("#sp-ph-airegen").addEventListener("click", () => {
          const p = activePage();
          if (p) requestAiArtGeneration(p.id, w.id);
        });
      }
      if ($("#sp-artq")) {
        $("#sp-artq").addEventListener("change", (e) => { s.art_query = e.target.value; markDirty(true, true); });
      }
      if ($("#sp-rssimg")) {
        $("#sp-rssimg").addEventListener("change", (e) => { s.rss_feed_url = e.target.value; markDirty(true, true); });
      }
      $("#sp-pfit").addEventListener("change", (e) => { s.fit = e.target.value; markDirty(true, true); });
      $("#sp-prot").addEventListener("change", (e) => { s.rotation = e.target.value; markDirty(true, true); });
      $("#sp-pop").addEventListener("input", (e) => {
        s.opacity = parseFloat(e.target.value);
        $("#sp-pop-val").textContent = `${Math.round(s.opacity * 100)}%`;
        syncWidgetToIframe(w);
        markDirty(false);
      });
      $("#sp-pbr").addEventListener("input", (e) => {
        s.brightness = parseFloat(e.target.value);
        $("#sp-pbr-val").textContent = `${Math.round(s.brightness * 100)}%`;
        syncWidgetToIframe(w);
        markDirty(false);
      });
      if ($("#sp-pdith")) $("#sp-pdith").addEventListener("change", (e) => { s.dither = e.target.checked; markDirty(true, true); });
      $("#sp-pcap").addEventListener("change", (e) => { s.show_caption = e.target.checked; markDirty(true, true); });

      const refreshGallery = async () => {
        const gal = $("#sp-gallery");
        if (!gal) return;
        try {
          const data = await apiFetch("/media");
          gal.innerHTML = "";
          if (!data.photos.length) {
            gal.innerHTML = `<span class="muted" style="grid-column:1/-1;font-size:11px;">No uploaded photos yet.</span>`;
            return;
          }
          data.photos.forEach((photo) => {
            const isPinned = s.pinned_photo_id === photo.id;
            const tile = document.createElement("div");
            tile.className = `media-thumb${isPinned ? " pinned" : ""}`;
            tile.title = photo.name || photo.id;
            tile.innerHTML = `
              <img src="${escapeAttr(photo.url)}" alt="${escapeAttr(photo.name || "Photo")}">
              ${isPinned ? '<span class="media-pin-tag">PINNED</span>' : ""}
              <button type="button" class="media-del" aria-label="Delete photo">×</button>
            `;
            tile.addEventListener("click", (ev) => {
              if (ev.target.classList.contains("media-del")) return;
              s.pinned_photo_id = isPinned ? "" : photo.id;
              markDirty(true, true);
              refreshGallery();
            });
            tile.querySelector(".media-del").addEventListener("click", async (ev) => {
              ev.stopPropagation();
              await apiFetch(`/media/${encodeURIComponent(photo.id)}`, { method: "DELETE" });
              if (s.pinned_photo_id === photo.id) s.pinned_photo_id = "";
              showToast("Photo deleted");
              markDirty(true, true);
              refreshGallery();
            });
            gal.appendChild(tile);
          });
        } catch (err) {
          gal.textContent = err.message;
        }
      };

      if ($("#sp-pupload")) {
        $("#sp-pupload").addEventListener("change", async (e) => {
          const files = e.target.files;
          if (!files || !files.length) return;
          const form = new FormData();
          for (const f of files) form.append("files", f);
          try {
            const res = await fetch(`${API_BASE}/media/upload`, { method: "POST", body: form });
            if (!res.ok) throw new Error(await res.text());
            const data = await res.json();
            showToast(`Uploaded ${data.uploaded.length} photo(s)`);
            e.target.value = "";
            await refreshGallery();
            markDirty(true, true);
          } catch (err) {
            showToast(`Upload failed: ${err.message}`);
          }
        });
        refreshGallery();
      }
      return;
    }

    if (w.type === "weather") {
      const isOverride = Boolean(s.override_location) || s.use_global_location === false;
      const gLoc = (config && config.location) || { location_name: "New York", units: "imperial" };
      container.innerHTML = `
        ${!isOverride ? `
        <div class="bg-page-badge">Location: <strong>${escapeHtml(gLoc.location_name || "Shared")}</strong> (Central)</div>
        <div class="geo-row">
          <button type="button" class="btn btn-secondary btn-sm" id="sp-edit-glob">Edit Central Location…</button>
          <button type="button" class="btn btn-secondary btn-sm" id="sp-override-loc">Override</button>
        </div>
        ` : `
        <div class="geo-row" style="justify-content:space-between;align-items:center;">
          <span class="muted" style="font-size:12px;">Custom card location override</span>
          <button type="button" class="btn btn-secondary btn-sm" id="sp-revert-loc">Use Central</button>
        </div>
        <label>
          Search City (Open-Meteo)
          <div class="geo-row">
            <input type="text" id="sp-geo-q" placeholder="e.g. Boston">
            <button type="button" class="btn btn-secondary btn-sm" id="sp-geo-btn">Find</button>
          </div>
          <div id="sp-geo-res" class="geo-results"></div>
        </label>
        <label>Display Location<input type="text" id="sp-loc" value="${escapeAttr(s.location_name || "")}"></label>
        <div class="form-grid">
          <label>Latitude<input type="number" step="0.0001" id="sp-lat" value="${s.latitude ?? 40.7128}"></label>
          <label>Longitude<input type="number" step="0.0001" id="sp-lon" value="${s.longitude ?? -74.006}"></label>
        </div>
        `}
        <div class="form-grid">
          ${!isOverride ? "" : `
          <label>Units
            <select id="sp-units">
              <option value="imperial" ${s.units !== "metric" ? "selected" : ""}>Imperial (°F)</option>
              <option value="metric" ${s.units === "metric" ? "selected" : ""}>Metric (°C)</option>
            </select>
          </label>`}
          <label>Forecast Days<input type="number" id="sp-days" min="1" max="5" value="${s.forecast_days ?? 3}"></label>
        </div>
        <label class="checkbox-row"><input type="checkbox" id="sp-wx-show-loc" ${s.show_location !== false ? "checked" : ""}> Show location name</label>
        <label>Provider
          <select id="sp-prov">
            <option value="open-meteo" ${s.provider !== "openweathermap" ? "selected" : ""}>Open-Meteo (No API key)</option>
            <option value="openweathermap" ${s.provider === "openweathermap" ? "selected" : ""}>OpenWeatherMap</option>
          </select>
        </label>
        <label>OpenWeatherMap API Key (optional)
          <input type="password" id="sp-owm" value="${escapeAttr(s.owm_api_key || "")}" placeholder="Only needed for OWM">
        </label>
      `;
      if ($("#sp-edit-glob")) $("#sp-edit-glob").addEventListener("click", () => openDeviceModal("location"));
      if ($("#sp-override-loc")) {
        $("#sp-override-loc").addEventListener("click", () => {
          s.override_location = true;
          s.use_global_location = false;
          markDirty(true, true);
          renderInspector();
        });
      }
      if ($("#sp-revert-loc")) {
        $("#sp-revert-loc").addEventListener("click", () => {
          s.override_location = false;
          s.use_global_location = true;
          markDirty(true, true);
          renderInspector();
        });
      }
      if ($("#sp-loc")) $("#sp-loc").addEventListener("input", (e) => { s.location_name = e.target.value; markDirty(true); });
      if ($("#sp-lat")) $("#sp-lat").addEventListener("change", (e) => { s.latitude = parseFloat(e.target.value); markDirty(true); });
      if ($("#sp-lon")) $("#sp-lon").addEventListener("change", (e) => { s.longitude = parseFloat(e.target.value); markDirty(true); });
      if ($("#sp-units")) $("#sp-units").addEventListener("change", (e) => { s.units = e.target.value; markDirty(true); });
      $("#sp-days").addEventListener("change", (e) => { s.forecast_days = clampInt(e.target.value, 1, 5); markDirty(true); });
      $("#sp-wx-show-loc").addEventListener("change", (e) => { s.show_location = e.target.checked; markDirty(true, true); });
      $("#sp-prov").addEventListener("change", (e) => { s.provider = e.target.value; markDirty(true); });
      $("#sp-owm").addEventListener("input", (e) => { s.owm_api_key = e.target.value; markDirty(); });
      wireCityGeocode(s);
      return;
    }

    if (w.type === "calendar") {
      const urls = (s.ical_urls || []).join("\n");
      container.innerHTML = `
        <label>iCal (.ics) URLs (one per line)
          <textarea id="sp-ical" placeholder="https://calendar.google.com/calendar/ical/.../basic.ics">${escapeHtml(urls)}</textarea>
        </label>
        <div class="form-grid">
          <label>Days Ahead<input type="number" id="sp-cdays" min="1" max="30" value="${s.days_ahead ?? 7}"></label>
          <label>Max Events<input type="number" id="sp-cmax" min="1" max="30" value="${s.max_events ?? 9}"></label>
        </div>
      `;
      $("#sp-ical").addEventListener("input", (e) => {
        s.ical_urls = e.target.value.split("\n").map((u) => u.trim()).filter(Boolean);
        markDirty(true);
      });
      $("#sp-cdays").addEventListener("change", (e) => { s.days_ahead = clampInt(e.target.value, 1, 30); markDirty(true); });
      $("#sp-cmax").addEventListener("change", (e) => { s.max_events = clampInt(e.target.value, 1, 30); markDirty(true); });
      return;
    }

    if (w.type === "feeds") {
      const BUILTIN_RSS_FEEDS = [
        {
          group: "World & US News",
          items: [
            ["NPR Top News", "https://feeds.npr.org/1001/rss.xml"],
            ["BBC World News", "https://feeds.bbci.co.uk/news/world/rss.xml"],
            ["New York Times", "https://rss.nytimes.com/services/xml/rss/nyt/HomePage.xml"],
            ["The Guardian World", "https://www.theguardian.com/world/rss"],
            ["PBS NewsHour", "https://www.pbs.org/newshour/feeds/rss/headlines"],
          ],
        },
        {
          group: "Tech & Engineering",
          items: [
            ["Hacker News", "https://hnrss.org/frontpage"],
            ["Ars Technica", "https://feeds.arstechnica.com/arstechnica/index"],
            ["The Verge", "https://www.theverge.com/rss/index.xml"],
            ["TechCrunch", "https://techcrunch.com/feed/"],
            ["Lobsters", "https://lobste.rs/rss"],
            ["9to5Mac", "https://9to5mac.com/feed/"],
          ],
        },
        {
          group: "Science & Space",
          items: [
            ["NASA Breaking News", "https://www.nasa.gov/rss/dyn/breaking_news.rss"],
            ["ScienceDaily Top News", "https://www.sciencedaily.com/rss/top.xml"],
            ["Quanta Magazine", "https://api.quantamagazine.org/feed/"],
          ],
        },
        {
          group: "Business & Markets",
          items: [
            ["CNBC Top News", "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100003114"],
            ["NYT Business", "https://rss.nytimes.com/services/xml/rss/nyt/Business.xml"],
            ["MarketWatch Top Stories", "https://feeds.content.dowjones.io/public/rss/mw_topstories"],
          ],
        },
        {
          group: "Sports",
          items: [
            ["ESPN Top Headlines", "https://www.espn.com/espn/rss/news"],
            ["BBC Sport", "https://feeds.bbci.co.uk/sport/rss.xml"],
          ],
        },
      ];
      const presetOpts = BUILTIN_RSS_FEEDS.map(
        (g) =>
          `<optgroup label="${escapeAttr(g.group)}">` +
          g.items.map(([lbl, u]) => `<option value="${escapeAttr(u)}">${escapeHtml(lbl)}</option>`).join("") +
          `</optgroup>`
      ).join("");
      const feedLabelByUrl = new Map();
      BUILTIN_RSS_FEEDS.forEach((g) => g.items.forEach(([lbl, u]) => feedLabelByUrl.set(u, lbl)));
      const shortFeedLabel = (u) => {
        if (feedLabelByUrl.has(u)) return feedLabelByUrl.get(u);
        try {
          const parsed = new URL(u);
          return parsed.hostname.replace(/^www\./, "");
        } catch {
          return u.slice(0, 28);
        }
      };
      const curUrls = Array.isArray(s.feed_urls) ? s.feed_urls : [];
      const pillsHtml = curUrls.length
        ? curUrls
            .map(
              (u, idx) =>
                `<span class="feed-pill" title="${escapeAttr(u)}">` +
                `<span class="feed-pill-lbl">${escapeHtml(shortFeedLabel(u))}</span>` +
                `<button type="button" class="feed-pill-x" data-fidx="${idx}" aria-label="Remove ${escapeAttr(shortFeedLabel(u))}">×</button>` +
                `</span>`
            )
            .join("")
        : `<span class="muted" style="font-size:11px;">No feeds enabled yet. Pick one below or add a custom URL.</span>`;
      container.innerHTML = `
        <div>
          <span class="muted" style="font-size:11px;font-weight:700;">Enabled Feeds</span>
          <div class="feed-pills" id="sp-feed-pills">${pillsHtml}</div>
        </div>
        <label>Add Built-in Feed
          <select id="sp-feed-preset">
            <option value="">Choose a built-in RSS feed…</option>
            ${presetOpts}
          </select>
        </label>
        <label>Add Custom RSS / Atom URL
          <div class="geo-row">
            <input type="url" id="sp-feed-custom" placeholder="https://example.com/feed.xml">
            <button type="button" class="btn btn-secondary btn-sm" id="sp-feed-add-custom">Add</button>
          </div>
        </label>
        <label>Max Headlines<input type="number" id="sp-fmax" min="1" max="20" value="${s.max_items ?? 8}"></label>
        <label class="checkbox-row"><input type="checkbox" id="sp-fsumm" ${s.show_summary ? "checked" : ""}> Show article summaries</label>
      `;
      container.querySelectorAll(".feed-pill-x").forEach((btn) => {
        btn.addEventListener("click", () => {
          const idx = parseInt(btn.dataset.fidx, 10);
          const cur = Array.isArray(s.feed_urls) ? [...s.feed_urls] : [];
          if (idx >= 0 && idx < cur.length) {
            cur.splice(idx, 1);
            s.feed_urls = cur;
            markDirty(true, true);
            renderInspector();
          }
        });
      });
      $("#sp-feed-preset").addEventListener("change", (e) => {
        const chosenUrl = (e.target.value || "").trim();
        if (!chosenUrl) return;
        const chosenLbl = e.target.options[e.target.selectedIndex]?.textContent || "Feed";
        const cur = Array.isArray(s.feed_urls) ? [...s.feed_urls] : [];
        if (!cur.includes(chosenUrl)) {
          cur.push(chosenUrl);
          s.feed_urls = cur;
          markDirty(true, true);
          showToast(`Added ${chosenLbl}`);
          renderInspector();
        } else {
          showToast(`${chosenLbl} is already in your feeds`);
          e.target.value = "";
        }
      });
      const addCustomFeed = () => {
        const inp = $("#sp-feed-custom");
        const val = (inp.value || "").trim();
        if (!val) return;
        const cur = Array.isArray(s.feed_urls) ? [...s.feed_urls] : [];
        if (!cur.includes(val)) {
          cur.push(val);
          s.feed_urls = cur;
          markDirty(true, true);
          showToast("Added custom RSS feed");
          renderInspector();
        } else {
          showToast("Feed is already in your list");
          inp.value = "";
        }
      };
      $("#sp-feed-add-custom").addEventListener("click", addCustomFeed);
      $("#sp-feed-custom").addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          addCustomFeed();
        }
      });
      $("#sp-fmax").addEventListener("change", (e) => { s.max_items = clampInt(e.target.value, 1, 20); markDirty(true); });
      $("#sp-fsumm").addEventListener("change", (e) => { s.show_summary = e.target.checked; markDirty(true); });
      return;
    }

    if (w.type === "todos") {
      s.items = s.items || [];
      const doneStyle = s.done_style === "check_only" ? "check_only" : "strikethrough";
      container.innerHTML = `
        <label>Task Source
          <select id="sp-tsrc">
            <option value="local" ${s.source !== "todoist" ? "selected" : ""}>Built-in Checklist</option>
            <option value="todoist" ${s.source === "todoist" ? "selected" : ""}>Todoist API</option>
          </select>
        </label>
        <label>Completed Item Style
          <select id="sp-tdone">
            <option value="strikethrough" ${doneStyle === "strikethrough" ? "selected" : ""}>Checkmark + Cross Out</option>
            <option value="check_only" ${doneStyle === "check_only" ? "selected" : ""}>Checkmark Only</option>
          </select>
        </label>
        <div id="sp-todo-body"></div>
      `;
      $("#sp-tsrc").addEventListener("change", (e) => {
        s.source = e.target.value;
        markDirty(true);
        renderInspector();
      });
      $("#sp-tdone").addEventListener("change", (e) => {
        s.done_style = e.target.value;
        markDirty(true, true);
      });
      const tbody = $("#sp-todo-body");
      if (s.source === "todoist") {
        tbody.innerHTML = `
          <label>Todoist API Token<input type="password" id="sp-ttok" value="${escapeAttr(s.todoist_token || "")}"></label>
          <label>Max Tasks<input type="number" id="sp-tmax" min="1" max="50" value="${s.max_items ?? 20}"></label>
        `;
        $("#sp-ttok").addEventListener("input", (e) => { s.todoist_token = e.target.value; markDirty(true); });
        $("#sp-tmax").addEventListener("change", (e) => { s.max_items = clampInt(e.target.value, 1, 50); markDirty(true); });
      } else {
        const list = document.createElement("div");
        list.className = "todo-editor-list";
        s.items.forEach((item, idx) => {
          const row = document.createElement("div");
          row.className = "todo-editor-row";
          row.innerHTML = `
            <input type="checkbox" ${item.done ? "checked" : ""}>
            <input type="text" value="${escapeAttr(item.text)}">
            <button type="button" class="btn-icon" aria-label="Delete item">×</button>
          `;
          row.children[0].addEventListener("change", (e) => { item.done = e.target.checked; markDirty(true); });
          row.children[1].addEventListener("input", (e) => { item.text = e.target.value; markDirty(true); });
          row.children[2].addEventListener("click", () => {
            s.items.splice(idx, 1);
            markDirty(true);
            renderInspector();
          });
          list.appendChild(row);
        });
        const addBtn = document.createElement("button");
        addBtn.type = "button";
        addBtn.className = "btn btn-secondary btn-sm";
        addBtn.textContent = "+ Add Task";
        addBtn.addEventListener("click", () => {
          s.items.push({ text: "New task", done: false });
          markDirty(true);
          renderInspector();
        });
        tbody.appendChild(list);
        tbody.appendChild(addBtn);
      }
      return;
    }

    if (w.type === "quote") {
      const qm = s.mode || "quotes";
      const isAiQ = qm.startsWith("ai_");
      container.innerHTML = `
        <label>Mode
          <select id="sp-qmode">
            <option value="quotes" ${qm === "quotes" ? "selected" : ""}>Daily Quote</option>
            <option value="jokes" ${qm === "jokes" ? "selected" : ""}>Daily Joke</option>
            <option value="custom" ${qm === "custom" ? "selected" : ""}>Custom Daily Note</option>
            <option value="ai_trivia" ${qm === "ai_trivia" ? "selected" : ""} ${!isAiReady() && qm !== "ai_trivia" ? "disabled" : ""}>AI · Trivia (Tap to Reveal)${!isAiReady() ? " (Configure AI)" : ""}</option>
            <option value="ai_riddle" ${qm === "ai_riddle" ? "selected" : ""} ${!isAiReady() && qm !== "ai_riddle" ? "disabled" : ""}>AI · Riddle / Brainteaser${!isAiReady() ? " (Configure AI)" : ""}</option>
            <option value="ai_word" ${qm === "ai_word" ? "selected" : ""} ${!isAiReady() && qm !== "ai_word" ? "disabled" : ""}>AI · Word of the Day${!isAiReady() ? " (Configure AI)" : ""}</option>
            <option value="ai_fact" ${qm === "ai_fact" ? "selected" : ""} ${!isAiReady() && qm !== "ai_fact" ? "disabled" : ""}>AI · Daily Fact${!isAiReady() ? " (Configure AI)" : ""}</option>
          </select>
        </label>
        ${isAiQ ? `
        <label>Topic Focus (optional)
          <input type="text" id="sp-qtopic" value="${escapeAttr(s.ai_topic || "")}" placeholder="e.g. science, history, tech, geography">
        </label>
        <p class="muted" style="font-size:11px;margin:0;">Tap the card on Kindle (or ⌥+Click here) to reveal the answer or advance to the next item.</p>
        ` : `
        <label>Custom Text<textarea id="sp-qtxt">${escapeHtml(s.custom_text || "")}</textarea></label>
        <label>Author / Footer<input type="text" id="sp-qauth" value="${escapeAttr(s.author || "")}"></label>
        `}
      `;
      $("#sp-qmode").addEventListener("change", (e) => { s.mode = e.target.value; markDirty(true, true); renderInspector(); });
      if ($("#sp-qtopic")) $("#sp-qtopic").addEventListener("change", (e) => { s.ai_topic = e.target.value.trim(); markDirty(true, true); });
      if ($("#sp-qtxt")) $("#sp-qtxt").addEventListener("input", (e) => { s.custom_text = e.target.value; markDirty(true); });
      if ($("#sp-qauth")) $("#sp-qauth").addEventListener("input", (e) => { s.author = e.target.value; markDirty(true); });
      return;
    }

    if (w.type === "ai_briefing") {
      container.innerHTML = `
        <label>Tone
          <select id="sp-aib-tone">
            <option value="concise" ${(s.tone || "concise") === "concise" ? "selected" : ""}>Concise Executive</option>
            <option value="warm" ${s.tone === "warm" ? "selected" : ""}>Warm &amp; Conversational</option>
            <option value="bullet points" ${s.tone === "bullet points" ? "selected" : ""}>Crisp Bullet Points</option>
          </select>
        </label>
        <label>Refresh Cadence
          <select id="sp-aib-hrs">
            <option value="2" ${Number(s.refresh_hours || 4) === 2 ? "selected" : ""}>Every 2 hours</option>
            <option value="4" ${Number(s.refresh_hours || 4) === 4 ? "selected" : ""}>Every 4 hours (Default)</option>
            <option value="6" ${Number(s.refresh_hours || 4) === 6 ? "selected" : ""}>Every 6 hours</option>
            <option value="12" ${Number(s.refresh_hours || 4) === 12 ? "selected" : ""}>Twice daily (12 hrs)</option>
          </select>
        </label>
        <label class="checkbox-row"><input type="checkbox" id="sp-aib-wx" ${s.include_weather !== false ? "checked" : ""}> Include live Weather</label>
        <label class="checkbox-row"><input type="checkbox" id="sp-aib-cal" ${s.include_calendar !== false ? "checked" : ""}> Include Calendar events</label>
        <label class="checkbox-row"><input type="checkbox" id="sp-aib-todo" ${s.include_todos !== false ? "checked" : ""}> Include open To-Dos</label>
        <label class="checkbox-row"><input type="checkbox" id="sp-aib-news" ${s.include_news !== false ? "checked" : ""}> Include top Headlines</label>
        <label class="checkbox-row"><input type="checkbox" id="sp-aib-ha" ${s.include_ha === true ? "checked" : ""}> Include Home Assistant status</label>
      `;
      $("#sp-aib-tone").addEventListener("change", (e) => { s.tone = e.target.value; markDirty(true, true); });
      $("#sp-aib-hrs").addEventListener("change", (e) => { s.refresh_hours = clampInt(e.target.value, 1, 24); markDirty(true, true); });
      [["#sp-aib-wx", "include_weather"], ["#sp-aib-cal", "include_calendar"], ["#sp-aib-todo", "include_todos"], ["#sp-aib-news", "include_news"], ["#sp-aib-ha", "include_ha"]].forEach(([sel, k]) => {
        $(sel).addEventListener("change", (e) => { s[k] = e.target.checked; markDirty(true, true); });
      });
      return;
    }

    if (w.type === "ai_prompt") {
      container.innerHTML = `
        <label>Custom Prompt
          <textarea id="sp-aip-txt" placeholder="e.g. Give me one practical Linux or networking tip with a short command example.">${escapeHtml(s.prompt || "")}</textarea>
        </label>
        <label>Refresh Cadence
          <select id="sp-aip-min">
            <option value="30" ${Number(s.refresh_minutes || 180) === 30 ? "selected" : ""}>Every 30 minutes</option>
            <option value="60" ${Number(s.refresh_minutes || 180) === 60 ? "selected" : ""}>Every hour</option>
            <option value="180" ${Number(s.refresh_minutes || 180) === 180 ? "selected" : ""}>Every 3 hours (Default)</option>
            <option value="360" ${Number(s.refresh_minutes || 180) === 360 ? "selected" : ""}>Every 6 hours</option>
            <option value="1440" ${Number(s.refresh_minutes || 180) === 1440 ? "selected" : ""}>Once daily</option>
          </select>
        </label>
        <label class="checkbox-row"><input type="checkbox" id="sp-aip-wx" ${s.include_weather === true ? "checked" : ""}> Pass live Weather context</label>
        <label class="checkbox-row"><input type="checkbox" id="sp-aip-cal" ${s.include_calendar === true ? "checked" : ""}> Pass Calendar context</label>
        <label class="checkbox-row"><input type="checkbox" id="sp-aip-ha" ${s.include_ha === true ? "checked" : ""}> Pass Home Assistant context</label>
      `;
      $("#sp-aip-txt").addEventListener("change", (e) => { s.prompt = e.target.value.trim(); markDirty(true, true); });
      $("#sp-aip-min").addEventListener("change", (e) => { s.refresh_minutes = clampInt(e.target.value, 15, 1440); markDirty(true, true); });
      [["#sp-aip-wx", "include_weather"], ["#sp-aip-cal", "include_calendar"], ["#sp-aip-ha", "include_ha"]].forEach(([sel, k]) => {
        $(sel).addEventListener("change", (e) => { s[k] = e.target.checked; markDirty(true, true); });
      });
      return;
    }

    if (w.type === "mini_calendar") {
      container.innerHTML = `
        <label class="checkbox-row"><input type="checkbox" id="sp-mc-mon" ${s.start_monday ? "checked" : ""}> Start week on Monday</label>
      `;
      $("#sp-mc-mon").addEventListener("change", (e) => { s.start_monday = e.target.checked; markDirty(true, true); });
      return;
    }

    if (w.type === "habits") {
      s.habits = s.habits || [{ name: "Drink Water", dates: [] }, { name: "Workout", dates: [] }];
      container.innerHTML = `
        <span class="muted" style="font-size:11px;">Tap any habit row on the Kindle to check/uncheck today.</span>
        <div id="sp-hab-list" class="todo-editor-list"></div>
        <button type="button" class="btn btn-secondary btn-sm" id="sp-hab-add">+ Add Habit</button>
      `;
      const list = $("#sp-hab-list");
      s.habits.forEach((h, idx) => {
        const row = document.createElement("div");
        row.className = "todo-editor-row";
        row.innerHTML = `
          <input type="text" value="${escapeAttr(h.name || "")}" placeholder="Habit name">
          <button type="button" class="btn-icon" aria-label="Delete">×</button>
        `;
        row.children[0].addEventListener("input", (e) => { h.name = e.target.value; markDirty(true); });
        row.children[1].addEventListener("click", () => { s.habits.splice(idx, 1); markDirty(true, true); renderInspector(); });
        list.appendChild(row);
      });
      $("#sp-hab-add").addEventListener("click", () => {
        s.habits.push({ name: "Read 20 min", dates: [] });
        markDirty(true, true);
        renderInspector();
      });
      return;
    }

    if (w.type === "qrcode") {
      const mode = s.mode || "url";
      container.innerHTML = `
        <label>QR Type
          <select id="sp-qrmode">
            <option value="url" ${mode === "url" ? "selected" : ""}>URL / Text</option>
            <option value="wifi" ${mode === "wifi" ? "selected" : ""}>Wi-Fi Network Login</option>
          </select>
        </label>
        ${mode === "wifi" ? `
        <label>Wi-Fi SSID<input type="text" id="sp-qr-ssid" value="${escapeAttr(s.wifi_ssid || "")}" placeholder="GuestWiFi"></label>
        <label>Wi-Fi Password<input type="password" id="sp-qr-pwd" value="${escapeAttr(s.wifi_password || "")}"></label>
        <label>Security
          <select id="sp-qr-sec">
            <option value="WPA" ${(s.wifi_security || "WPA") === "WPA" ? "selected" : ""}>WPA / WPA2 / WPA3</option>
            <option value="WEP" ${s.wifi_security === "WEP" ? "selected" : ""}>WEP</option>
            <option value="nopass" ${s.wifi_security === "nopass" ? "selected" : ""}>Open (No Password)</option>
          </select>
        </label>` : `
        <label>URL or Text<input type="text" id="sp-qr-txt" value="${escapeAttr(s.text || "")}" placeholder="https://example.local"></label>`}
        <label>Caption Label (optional)<input type="text" id="sp-qr-lbl" value="${escapeAttr(s.label || "")}" placeholder="Scan to connect"></label>
      `;
      $("#sp-qrmode").addEventListener("change", (e) => { s.mode = e.target.value; markDirty(true, true); renderInspector(); });
      if ($("#sp-qr-ssid")) $("#sp-qr-ssid").addEventListener("input", (e) => { s.wifi_ssid = e.target.value; markDirty(true); });
      if ($("#sp-qr-pwd")) $("#sp-qr-pwd").addEventListener("input", (e) => { s.wifi_password = e.target.value; markDirty(true); });
      if ($("#sp-qr-sec")) $("#sp-qr-sec").addEventListener("change", (e) => { s.wifi_security = e.target.value; markDirty(true); });
      if ($("#sp-qr-txt")) $("#sp-qr-txt").addEventListener("input", (e) => { s.text = e.target.value; markDirty(true); });
      $("#sp-qr-lbl").addEventListener("input", (e) => { s.label = e.target.value; markDirty(true); });
      return;
    }

    if (w.type === "on_this_day") {
      container.innerHTML = `
        <label>Max History Events<input type="number" id="sp-otd-max" min="1" max="6" value="${s.max_items ?? 3}"></label>
      `;
      $("#sp-otd-max").addEventListener("change", (e) => { s.max_items = clampInt(e.target.value, 1, 6); markDirty(true, true); });
      return;
    }

    if (w.type === "local_events") {
      const useGlobal = s.use_global_location !== false;
      const src = s.source || "auto";
      const cat = s.category || "all";
      const feedsText = (s.feed_urls || []).join("\n");
      const customEvs = Array.isArray(s.custom_events) ? s.custom_events : [];
      const customText = customEvs
        .map((ev) => [ev.date || "", ev.time || "", ev.title || "", ev.venue || "", ev.category || ""].join(" | "))
        .join("\n");
      const showLocation = src === "auto" || src === "ticketmaster" || src === "news";
      const showTmKey = src === "auto" || src === "ticketmaster";
      const showRadius = src === "ticketmaster" || (src === "auto" && !!(s.ticketmaster_api_key || "").trim());
      const showDaysAhead = src !== "news";
      const showFeeds = src === "auto" || src === "feeds";
      const showCustom = src === "auto" || src === "custom";

      container.innerHTML = `
        <label>Event Source
          <select id="sp-ev-src">
            <option value="auto" ${src === "auto" ? "selected" : ""}>Auto (Pinned + Calendars + Local News)</option>
            <option value="feeds" ${src === "feeds" ? "selected" : ""}>Community Calendar / Event URL (.ics / RSS / Page)</option>
            <option value="ticketmaster" ${src === "ticketmaster" ? "selected" : ""}>Ticketmaster Discovery API</option>
            <option value="news" ${src === "news" ? "selected" : ""}>Local Happenings (Keyless News)</option>
            <option value="custom" ${src === "custom" ? "selected" : ""}>Pinned Events Only</option>
          </select>
        </label>
        ${showLocation ? `
        <label class="inline-check"><input type="checkbox" id="sp-ev-glob" ${useGlobal ? "checked" : ""}> Use Global Location (${escapeHtml((config && config.location && config.location.location_name) || "City")})</label>
        <div id="sp-ev-loc-wrap" style="${useGlobal ? "display:none;" : ""}">
          <label>Custom City / Town<input type="text" id="sp-ev-loc" value="${escapeAttr(s.location_name || "")}" placeholder="e.g. Brockway, PA"></label>
        </div>
        ` : ""}
        <label>Category Filter
          <select id="sp-ev-cat">
            <option value="all" ${cat === "all" ? "selected" : ""}>All Events</option>
            <option value="music" ${cat === "music" ? "selected" : ""}>Music &amp; Concerts</option>
            <option value="sports" ${cat === "sports" ? "selected" : ""}>Sports</option>
            <option value="arts" ${cat === "arts" ? "selected" : ""}>Arts &amp; Theatre</option>
            <option value="family" ${cat === "family" ? "selected" : ""}>Family &amp; Holiday</option>
            <option value="community" ${cat === "community" ? "selected" : ""}>Community &amp; Markets</option>
          </select>
        </label>
        ${(showRadius || showDaysAhead) ? `
        <div class="${showRadius && showDaysAhead ? "grid-2" : ""}">
          ${showRadius ? `<label>Radius (mi)<input type="number" id="sp-ev-rad" min="5" max="200" value="${s.radius_miles ?? 35}"></label>` : ""}
          ${showDaysAhead ? `<label>Days Ahead<input type="number" id="sp-ev-days" min="1" max="60" value="${s.days_ahead ?? 14}"></label>` : ""}
        </div>
        ` : ""}
        <div class="grid-2">
          <label>Max Events<input type="number" id="sp-ev-max" min="1" max="15" value="${s.max_items ?? 6}"></label>
          <label class="inline-check" style="margin-top:20px;"><input type="checkbox" id="sp-ev-venue" ${s.show_venue !== false ? "checked" : ""}> Show Venue</label>
        </div>
        ${showTmKey ? `
        <label>Ticketmaster API Key ${src === "auto" ? "(optional, free tier)" : "(free tier)"}<input type="password" id="sp-ev-tmkey" value="${escapeAttr(s.ticketmaster_api_key || "")}" placeholder="Paste key for live concerts &amp; shows"></label>
        ` : ""}
        ${showFeeds ? `
        <label>Calendar / Event URLs (.ics, RSS, or event page, one per line)
          <textarea id="sp-ev-feeds" rows="2" placeholder="https://www.statecollege.com/events/">${escapeHtml(feedsText)}</textarea>
        </label>
        ` : ""}
        ${showCustom ? `
        <label>Pinned Local Events (YYYY-MM-DD | Time | Title | Venue | Category)
          <textarea id="sp-ev-custom" rows="3" placeholder="2026-12-24 | 7:00 PM | Candlelight Service | Main St | Holiday">${escapeHtml(customText)}</textarea>
        </label>
        ` : ""}
      `;
      $("#sp-ev-src").addEventListener("change", (e) => {
        s.source = e.target.value;
        renderInspector();
        markDirty(true, true);
      });
      if ($("#sp-ev-glob")) {
        $("#sp-ev-glob").addEventListener("change", (e) => {
          s.use_global_location = e.target.checked;
          if ($("#sp-ev-loc-wrap")) $("#sp-ev-loc-wrap").style.display = e.target.checked ? "none" : "";
          markDirty(true, true);
        });
      }
      if ($("#sp-ev-loc")) {
        $("#sp-ev-loc").addEventListener("input", (e) => { s.location_name = e.target.value; markDirty(true); });
        $("#sp-ev-loc").addEventListener("change", () => markDirty(true, true));
      }
      $("#sp-ev-cat").addEventListener("change", (e) => { s.category = e.target.value; markDirty(true, true); });
      if ($("#sp-ev-rad")) {
        $("#sp-ev-rad").addEventListener("change", (e) => { s.radius_miles = clampInt(e.target.value, 5, 200); markDirty(true, true); });
      }
      if ($("#sp-ev-days")) {
        $("#sp-ev-days").addEventListener("change", (e) => { s.days_ahead = clampInt(e.target.value, 1, 60); markDirty(true, true); });
      }
      $("#sp-ev-max").addEventListener("change", (e) => { s.max_items = clampInt(e.target.value, 1, 15); markDirty(true, true); });
      $("#sp-ev-venue").addEventListener("change", (e) => { s.show_venue = e.target.checked; markDirty(true, true); });
      if ($("#sp-ev-tmkey")) {
        $("#sp-ev-tmkey").addEventListener("input", (e) => { s.ticketmaster_api_key = e.target.value.trim(); markDirty(true); });
        $("#sp-ev-tmkey").addEventListener("change", (e) => {
          s.ticketmaster_api_key = e.target.value.trim();
          renderInspector();
          markDirty(true, true);
        });
      }
      if ($("#sp-ev-feeds")) {
        const parseFeeds = (val) => val.split("\n").map((u) => u.trim()).filter(Boolean);
        $("#sp-ev-feeds").addEventListener("input", (e) => { s.feed_urls = parseFeeds(e.target.value); markDirty(true); });
        $("#sp-ev-feeds").addEventListener("change", (e) => { s.feed_urls = parseFeeds(e.target.value); markDirty(true, true); });
      }
      if ($("#sp-ev-custom")) {
        const parseCustom = (val) =>
          val
            .split("\n")
            .map((line) => line.trim())
            .filter(Boolean)
            .map((line) => {
              const p = line.split("|").map((x) => x.trim());
              return {
                date: p[0] || "",
                time: p[1] || "",
                title: p[2] || p[0] || "",
                venue: p[3] || "",
                category: p[4] || "Local",
              };
            })
            .filter((ev) => ev.title);
        $("#sp-ev-custom").addEventListener("input", (e) => { s.custom_events = parseCustom(e.target.value); markDirty(true); });
        $("#sp-ev-custom").addEventListener("change", (e) => { s.custom_events = parseCustom(e.target.value); markDirty(true, true); });
      }
      return;
    }

    if (w.type === "sports") {
      const lg = s.league || "nfl";
      container.innerHTML = `
        <label>League
          <select id="sp-sp-lg">
            <option value="nfl" ${lg === "nfl" ? "selected" : ""}>NFL</option>
            <option value="nba" ${lg === "nba" ? "selected" : ""}>NBA</option>
            <option value="mlb" ${lg === "mlb" ? "selected" : ""}>MLB</option>
            <option value="nhl" ${lg === "nhl" ? "selected" : ""}>NHL</option>
            <option value="mls" ${lg === "mls" ? "selected" : ""}>MLS</option>
            <option value="epl" ${lg === "epl" ? "selected" : ""}>Premier League (EPL)</option>
          </select>
        </label>
        <label>Filter Teams (optional abbreviations, comma-separated)
          <input type="text" id="sp-sp-teams" value="${escapeAttr(s.teams || "")}" placeholder="e.g. PHI, BOS, NYY (blank = all)">
        </label>
        <label>Max Games<input type="number" id="sp-sp-max" min="1" max="10" value="${s.max_games ?? 5}"></label>
      `;
      $("#sp-sp-lg").addEventListener("change", (e) => { s.league = e.target.value; markDirty(true, true); });
      $("#sp-sp-teams").addEventListener("input", (e) => { s.teams = e.target.value; markDirty(true); });
      $("#sp-sp-max").addEventListener("change", (e) => { s.max_games = clampInt(e.target.value, 1, 10); markDirty(true); });
      return;
    }

    if (w.type === "home_assistant") {
      s.entities = s.entities || [];
      const gha = (config && config.home_assistant) || {};
      const hasToken = !!(gha.token || s.ha_token);
      const haUrl = gha.url || s.ha_url || "http://homeassistant.local:8123";
      const layout = s.layout || "auto";
      container.innerHTML = `
        <div class="geo-row" style="justify-content:space-between;align-items:center;padding:6px 8px;border:1px solid var(--border);border-radius:6px;background:var(--surface-2);">
          <span style="font-size:11.5px;">${hasToken ? `Connected: <strong>${escapeHtml(haUrl.replace(/^https?:\/\//, ""))}</strong>` : "<strong>No HA token set</strong>"}</span>
          <button type="button" class="btn btn-secondary btn-sm" id="sp-ha-cfg">Settings</button>
        </div>
        <label>Card Layout
          <select id="sp-ha-layout">
            <option value="auto" ${layout === "auto" ? "selected" : ""}>Auto (Hero / Tiles / List)</option>
            <option value="tiles" ${layout === "tiles" ? "selected" : ""}>Tile Grid (Adaptive Tappable)</option>
            <option value="list" ${layout === "list" ? "selected" : ""}>Compact List</option>
            <option value="hero" ${layout === "hero" ? "selected" : ""}>Single Entity Hero</option>
          </select>
        </label>
        <div class="geo-row" style="justify-content:space-between;align-items:center;">
          <label style="margin:0;">Entities (${s.entities.length})</label>
          <button type="button" class="btn btn-primary btn-sm" id="sp-ha-add">+ Add Entity</button>
        </div>
        <div id="sp-ha-list" class="todo-editor-list"></div>
      `;
      $("#sp-ha-cfg").addEventListener("click", () => openDeviceModal("ha"));
      $("#sp-ha-layout").addEventListener("change", (e) => { s.layout = e.target.value; markDirty(true, true); });
      $("#sp-ha-add").addEventListener("click", () => openHaEntityPicker(w));

      const list = $("#sp-ha-list");
      if (!s.entities.length) {
        list.innerHTML = '<div class="muted" style="font-size:11.5px;padding:4px 0;">No entities yet. Click <strong>+ Add Entity</strong> to browse Home Assistant.</div>';
      }
      s.entities.forEach((ent, idx) => {
        const row = document.createElement("div");
        row.className = "todo-editor-row";
        row.innerHTML = `
          <input type="text" value="${escapeAttr(ent.label || "")}" placeholder="Label" style="max-width:105px;">
          <input type="text" value="${escapeAttr(ent.entity_id || "")}" placeholder="light.desk">
          <button type="button" class="btn-icon" aria-label="Delete">×</button>
        `;
        row.children[0].addEventListener("input", (e) => { ent.label = e.target.value; markDirty(true); });
        row.children[1].addEventListener("change", (e) => { ent.entity_id = e.target.value.trim(); markDirty(true, true); });
        row.children[2].addEventListener("click", () => { s.entities.splice(idx, 1); markDirty(true, true); renderInspector(); });
        list.appendChild(row);
      });
      return;
    }

    if (w.type === "philips_hue") {
      s.items = s.items || [];
      const ghue = (config && config.philips_hue) || { bridges: [] };
      const activeBridges = (ghue.bridges || []).filter((b) => b.enabled !== false && b.ip && b.app_key);
      const layout = s.layout || "auto";
      container.innerHTML = `
        <div class="geo-row" style="justify-content:space-between;align-items:center;padding:6px 8px;border:1px solid var(--border);border-radius:6px;background:var(--surface-2);">
          <span style="font-size:11.5px;">${activeBridges.length ? `Paired: <strong>${activeBridges.length} Hue Bridge${activeBridges.length === 1 ? "" : "s"}</strong>` : "<strong>No Hue Bridge paired</strong>"}</span>
          <button type="button" class="btn btn-secondary btn-sm" id="sp-hue-cfg">Settings</button>
        </div>
        <label>Card Layout
          <select id="sp-hue-layout">
            <option value="auto" ${layout === "auto" ? "selected" : ""}>Auto (Hero / Tiles / List)</option>
            <option value="tiles" ${layout === "tiles" ? "selected" : ""}>Tile Grid (Adaptive Tappable)</option>
            <option value="list" ${layout === "list" ? "selected" : ""}>Compact List</option>
            <option value="hero" ${layout === "hero" ? "selected" : ""}>Single Control Hero</option>
          </select>
        </label>
        <div class="geo-row" style="justify-content:space-between;align-items:center;">
          <label style="margin:0;">Controls (${s.items.length})</label>
          <button type="button" class="btn btn-primary btn-sm" id="sp-hue-add">+ Add Hue Control</button>
        </div>
        <div id="sp-hue-list" class="todo-editor-list"></div>
      `;
      $("#sp-hue-cfg").addEventListener("click", () => openDeviceModal("hue"));
      $("#sp-hue-layout").addEventListener("change", (e) => { s.layout = e.target.value; markDirty(true, true); });
      $("#sp-hue-add").addEventListener("click", () => openHueResourcePicker(w));

      const list = $("#sp-hue-list");
      if (!s.items.length) {
        list.innerHTML = '<div class="muted" style="font-size:11.5px;padding:4px 0;">No controls yet. Click <strong>+ Add Hue Control</strong> to browse your Hue Bridges.</div>';
      }
      s.items.forEach((it, idx) => {
        const row = document.createElement("div");
        row.className = "todo-editor-row";
        const kBadge = (it.kind || "light").replace("_", " ");
        row.innerHTML = `
          <input type="text" value="${escapeAttr(it.label || "")}" placeholder="Label" style="flex:1;">
          <span class="hue-kind-badge">${escapeHtml(kBadge)}</span>
          <button type="button" class="btn-icon" aria-label="Delete">×</button>
        `;
        row.children[0].addEventListener("input", (e) => { it.label = e.target.value; markDirty(true); });
        row.children[2].addEventListener("click", () => { s.items.splice(idx, 1); markDirty(true, true); renderInspector(); });
        list.appendChild(row);
      });
      return;
    }

    if (w.type === "ha_camera") {
      const gha = (config && config.home_assistant) || {};
      const hasToken = !!(gha.token || s.ha_token);
      const haUrl = gha.url || s.ha_url || "http://homeassistant.local:8123";
      const curEid = s.entity_id || "";
      const refSec = s.refresh_seconds ?? 120;
      const fit = s.fit || "cover";
      const contrast = s.contrast ?? 1.15;
      const brightness = s.brightness ?? 1.0;
      container.innerHTML = `
        <div class="geo-row" style="justify-content:space-between;align-items:center;padding:6px 8px;border:1px solid var(--border);border-radius:6px;background:var(--surface-2);">
          <span style="font-size:11.5px;">${hasToken ? `Connected: <strong>${escapeHtml(haUrl.replace(/^https?:\/\//, ""))}</strong>` : "<strong>No HA token set</strong>"}</span>
          <button type="button" class="btn btn-secondary btn-sm" id="sp-cam-cfg">Settings</button>
        </div>
        <label>Camera Entity
          <select id="sp-cam-sel" ${hasToken ? "" : "disabled"}>
            <option value="${escapeAttr(curEid)}">${curEid ? escapeHtml(curEid) : "Loading cameras…"}</option>
          </select>
        </label>
        <label>Manual Camera Entity ID (optional)
          <input type="text" id="sp-cam-eid" value="${escapeAttr(curEid)}" placeholder="camera.front_door">
        </label>
        <div class="form-grid">
          <label>Snapshot Refresh
            <select id="sp-cam-ref">
              <option value="0" ${refSec === 0 ? "selected" : ""}>Tap Only (Manual)</option>
              <option value="60" ${refSec === 60 ? "selected" : ""}>Every 1 min</option>
              <option value="120" ${refSec === 120 ? "selected" : ""}>Every 2 min</option>
              <option value="300" ${refSec === 300 ? "selected" : ""}>Every 5 min</option>
              <option value="900" ${refSec === 900 ? "selected" : ""}>Every 15 min</option>
            </select>
          </label>
          <label>Image Fit
            <select id="sp-cam-fit">
              <option value="cover" ${fit === "cover" ? "selected" : ""}>Cover (Fill)</option>
              <option value="contain" ${fit === "contain" ? "selected" : ""}>Contain (Fit All)</option>
            </select>
          </label>
        </div>
        <label>
          <span class="lbl-inline"><span>Contrast</span><span id="sp-cam-con-val">${contrast.toFixed(2)}</span></span>
          <input type="range" id="sp-cam-con" min="0.7" max="1.8" step="0.05" value="${contrast}">
        </label>
        <label>
          <span class="lbl-inline"><span>Brightness</span><span id="sp-cam-bri-val">${brightness.toFixed(2)}</span></span>
          <input type="range" id="sp-cam-bri" min="0.6" max="1.6" step="0.05" value="${brightness}">
        </label>
        ${activeDevice === "kindle" ? `<label class="checkbox-row"><input type="checkbox" id="sp-cam-dith" ${s.dither !== false ? "checked" : ""}> Floyd-Steinberg E-Ink dithering</label>` : ""}
        <label class="checkbox-row"><input type="checkbox" id="sp-cam-ts" ${s.show_timestamp !== false ? "checked" : ""}> Show snapshot timestamp badge</label>
        <p class="muted" style="font-size:11px;margin:0;">Tap the camera card on your Kindle anytime to grab an instant fresh snapshot.</p>
      `;
      $("#sp-cam-cfg").addEventListener("click", () => openDeviceModal("ha"));
      const sel = $("#sp-cam-sel");
      if (hasToken && sel) {
        apiFetch("/ha/entities?q=camera.").then((data) => {
          const cams = (data.entities || []).filter((e) => e.domain === "camera");
          if (!cams.length) {
            sel.innerHTML = `<option value="${escapeAttr(curEid)}">${curEid ? escapeHtml(curEid) : "No camera.* entities found"}</option>`;
            return;
          }
          const opts = ['<option value="">— Select a camera —</option>'];
          cams.forEach((c) => {
            opts.push(`<option value="${escapeAttr(c.entity_id)}" ${c.entity_id === curEid ? "selected" : ""}>${escapeHtml(c.name)} (${escapeHtml(c.entity_id)})</option>`);
          });
          if (curEid && !cams.some((c) => c.entity_id === curEid)) {
            opts.push(`<option value="${escapeAttr(curEid)}" selected>${escapeHtml(curEid)}</option>`);
          }
          sel.innerHTML = opts.join("");
        }).catch(() => {});
        sel.addEventListener("change", (e) => {
          s.entity_id = e.target.value;
          $("#sp-cam-eid").value = s.entity_id;
          markDirty(true, true);
        });
      }
      $("#sp-cam-eid").addEventListener("change", (e) => {
        s.entity_id = e.target.value.trim();
        markDirty(true, true);
      });
      $("#sp-cam-ref").addEventListener("change", (e) => { s.refresh_seconds = clampInt(e.target.value, 0, 3600); markDirty(true); });
      $("#sp-cam-fit").addEventListener("change", (e) => { s.fit = e.target.value; markDirty(true, true); });
      $("#sp-cam-con").addEventListener("input", (e) => { $("#sp-cam-con-val").textContent = parseFloat(e.target.value).toFixed(2); });
      $("#sp-cam-con").addEventListener("change", (e) => { s.contrast = parseFloat(e.target.value); markDirty(true, true); });
      $("#sp-cam-bri").addEventListener("input", (e) => { $("#sp-cam-bri-val").textContent = parseFloat(e.target.value).toFixed(2); });
      $("#sp-cam-bri").addEventListener("change", (e) => { s.brightness = parseFloat(e.target.value); markDirty(true, true); });
      if ($("#sp-cam-dith")) $("#sp-cam-dith").addEventListener("change", (e) => { s.dither = e.target.checked; markDirty(true, true); });
      $("#sp-cam-ts").addEventListener("change", (e) => { s.show_timestamp = e.target.checked; markDirty(true, true); });
      return;
    }

    if (w.type === "battery") {
      const bst = s.style || "compact";
      container.innerHTML = `
        <label>Battery Style
          <select id="sp-bat-st">
            <option value="compact" ${bst === "compact" ? "selected" : ""}>Compact (Icon + %)</option>
            <option value="card" ${bst === "card" ? "selected" : ""}>Detailed Gauge Bar</option>
            <option value="icon_only" ${bst === "icon_only" ? "selected" : ""}>Minimal Badge</option>
          </select>
        </label>
        <label class="checkbox-row"><input type="checkbox" id="sp-bat-pct" ${s.show_percent !== false ? "checked" : ""}> Show percentage</label>
        <label class="checkbox-row"><input type="checkbox" id="sp-bat-chg" ${s.show_charging !== false ? "checked" : ""}> Show charging bolt &amp; status</label>
        <label class="checkbox-row"><input type="checkbox" id="sp-bat-det" ${s.show_details ? "checked" : ""}> Show power draw (mA) &amp; temp (°F)</label>
      `;
      $("#sp-bat-st").addEventListener("change", (e) => { s.style = e.target.value; markDirty(true, true); });
      $("#sp-bat-pct").addEventListener("change", (e) => { s.show_percent = e.target.checked; markDirty(true, true); });
      $("#sp-bat-chg").addEventListener("change", (e) => { s.show_charging = e.target.checked; markDirty(true, true); });
      $("#sp-bat-det").addEventListener("change", (e) => { s.show_details = e.target.checked; markDirty(true, true); });
      return;
    }

    if (w.type === "status_bar") {
      const sbst = s.style || "pill";
      const sbPos = s.position === "bottom" ? "bottom" : "top";
      container.innerHTML = `
        <label>Dock Position
          <div class="align-group" id="sp-sb-pos">
            <button type="button" class="align-btn${sbPos === "top" ? " active" : ""}" data-sbpos="top">Top</button>
            <button type="button" class="align-btn${sbPos === "bottom" ? " active" : ""}" data-sbpos="bottom">Bottom</button>
          </div>
        </label>
        <label>Bar Layout
          <select id="sp-sb-st">
            <option value="pill" ${sbst === "pill" ? "selected" : ""}>Centered Floating Pill</option>
            <option value="bar" ${sbst === "bar" ? "selected" : ""}>Split Edge Bar (Left / Right)</option>
          </select>
        </label>
        <label class="checkbox-row"><input type="checkbox" id="sp-sb-batt" ${s.show_battery !== false ? "checked" : ""}> Battery % + charging bolt</label>
        <label class="checkbox-row"><input type="checkbox" id="sp-sb-wifi" ${s.show_wifi !== false ? "checked" : ""}> Wi-Fi signal bars</label>
        <label class="checkbox-row"><input type="checkbox" id="sp-sb-page" ${s.show_page !== false ? "checked" : ""}> Page name &amp; indicator dots</label>
        <label class="checkbox-row"><input type="checkbox" id="sp-sb-clk" ${s.show_clock !== false ? "checked" : ""}> Smart clock (only on pages without a Clock widget)</label>
        ${activeDevice !== "tablet" ? `<label class="checkbox-row"><input type="checkbox" id="sp-sb-fl" ${s.show_frontlight !== false ? "checked" : ""}> Frontlight brightness %</label>` : ""}
        <label class="checkbox-row"><input type="checkbox" id="sp-sb-upd" ${s.show_updated ? "checked" : ""}> Last updated timestamp</label>
        <label class="checkbox-row"><input type="checkbox" id="sp-sb-24h" ${s.use_24h ? "checked" : ""}> 24-hour time format</label>
        <p class="muted" style="font-size:11px;margin:0;">Always docks thin at Top or Bottom (Portrait &amp; Landscape) and automatically clears active hot-corner icons.</p>
      `;
      container.querySelectorAll("#sp-sb-pos .align-btn").forEach((btn) => {
        btn.addEventListener("click", () => {
          s.position = btn.dataset.sbpos === "bottom" ? "bottom" : "top";
          ensureWidgetPct(w);
          renderGridOverlay();
          renderInspector();
          markDirty(true, true);
        });
      });
      $("#sp-sb-st").addEventListener("change", (e) => { s.style = e.target.value; markDirty(true, true); });
      $("#sp-sb-batt").addEventListener("change", (e) => { s.show_battery = e.target.checked; markDirty(true, true); });
      $("#sp-sb-wifi").addEventListener("change", (e) => { s.show_wifi = e.target.checked; markDirty(true, true); });
      $("#sp-sb-page").addEventListener("change", (e) => { s.show_page = e.target.checked; markDirty(true, true); });
      $("#sp-sb-clk").addEventListener("change", (e) => { s.show_clock = e.target.checked; markDirty(true, true); });
      if ($("#sp-sb-fl")) $("#sp-sb-fl").addEventListener("change", (e) => { s.show_frontlight = e.target.checked; markDirty(true, true); });
      $("#sp-sb-upd").addEventListener("change", (e) => { s.show_updated = e.target.checked; markDirty(true, true); });
      $("#sp-sb-24h").addEventListener("change", (e) => { s.use_24h = e.target.checked; markDirty(true, true); });
      return;
    }

    if (w.type === "kiosk_games") {
      const allGames = [
        ["wordle", "Daily Wordle"],
        ["connections", "Connections (AI Daily)"],
        ["2048", "2048"],
        ["minesweeper", "Minesweeper"],
        ["snake", "Snake"],
        ["brick_breaker", "Brick Breaker"],
      ];
      const mode = s.mode || "hub";
      const pinned = s.game || "wordle";
      const cols = s.columns || 3;
      const enabled = Array.isArray(s.games) && s.games.length ? s.games : allGames.map(([id]) => id);
      container.innerHTML = `
        <label>Display Mode
          <select id="sp-kg-mode">
            <option value="hub" ${mode !== "single" ? "selected" : ""}>Game Hub (All Games)</option>
            <option value="single" ${mode === "single" ? "selected" : ""}>Single Pinned Game</option>
          </select>
        </label>
        ${mode === "single" ? `
        <label>Pinned Game
          <select id="sp-kg-game">
            ${allGames.map(([id, lbl]) => `<option value="${id}" ${pinned === id ? "selected" : ""}>${escapeHtml(lbl)}</option>`).join("")}
          </select>
        </label>` : `
        <label>Grid Columns
          <select id="sp-kg-cols">
            ${[1, 2, 3].map((n) => `<option value="${n}" ${Number(cols) === n ? "selected" : ""}>${n} Column${n > 1 ? "s" : ""}</option>`).join("")}
          </select>
        </label>
        <div style="display:flex;flex-direction:column;gap:4px;">
          <span style="font-size:11.5px;font-weight:600;color:var(--muted);">Visible Games</span>
          ${allGames.map(([id, lbl]) => `<label class="checkbox-row"><input type="checkbox" class="sp-kg-chk" data-gid="${id}" ${enabled.includes(id) ? "checked" : ""}> ${escapeHtml(lbl)}</label>`).join("")}
        </div>`}
        <hr style="border:0;border-top:1px solid var(--border);margin:4px 0;">
        <label class="checkbox-row">
          <input type="checkbox" id="sp-kg-ai" ${s.ai_enabled !== false ? "checked" : ""}>
          Enable AI hints &amp; daily AI puzzles
        </label>
        ${s.ai_enabled !== false ? `
        <label>AI Puzzle Difficulty (Connections)
          <select id="sp-kg-diff">
            <option value="casual" ${s.ai_difficulty === "casual" ? "selected" : ""}>Casual (Family-Friendly)</option>
            <option value="standard" ${(!s.ai_difficulty || s.ai_difficulty === "standard") ? "selected" : ""}>Standard (Balanced)</option>
            <option value="challenging" ${s.ai_difficulty === "challenging" ? "selected" : ""}>Challenging (Tricky Wordplay)</option>
          </select>
        </label>` : ""}
        <p class="muted" style="font-size:11px;margin:4px 0 0;">Tapping any game on the tablet opens a contained, nearly full-screen game modal with local streak &amp; high-score tracking.</p>
      `;
      $("#sp-kg-mode").addEventListener("change", (e) => {
        s.mode = e.target.value;
        renderInspector();
        markDirty(true, true);
      });
      if ($("#sp-kg-game")) {
        $("#sp-kg-game").addEventListener("change", (e) => {
          s.game = e.target.value;
          markDirty(true, true);
        });
      }
      if ($("#sp-kg-cols")) {
        $("#sp-kg-cols").addEventListener("change", (e) => {
          s.columns = clampInt(e.target.value, 1, 6);
          markDirty(true, true);
        });
      }
      container.querySelectorAll(".sp-kg-chk").forEach((chk) => {
        chk.addEventListener("change", () => {
          const picked = Array.from(container.querySelectorAll(".sp-kg-chk"))
            .filter((el) => el.checked)
            .map((el) => el.dataset.gid);
          s.games = picked.length ? picked : ["wordle"];
          markDirty(true, true);
        });
      });
      if ($("#sp-kg-ai")) {
        $("#sp-kg-ai").addEventListener("change", (e) => {
          s.ai_enabled = e.target.checked;
          renderInspector();
          markDirty(true, true);
        });
      }
      if ($("#sp-kg-diff")) {
        $("#sp-kg-diff").addEventListener("change", (e) => {
          s.ai_difficulty = e.target.value;
          markDirty(true, true);
        });
      }
      return;
    }

    if (w.type === "kiosk_launcher") {
      if (!Array.isArray(s.items)) s.items = [];
      const lay = s.layout || "grid";
      const cols = s.columns || 2;
      const icons = ["clere", "ha", "home", "sofa", "bed", "light", "thermostat", "checklist", "grid", "tv", "music", "lock", "camera", "wrench", "link"];
      const accents = ["sky", "indigo", "violet", "rose", "coral", "amber", "emerald", "teal", "cyan", "slate"];
      const curDev = activeDeviceProfile();
      const activeTabId = (curDev && curDev.kind === "tablet")
        ? curDev.id
        : ((config?.devices || []).find((d) => d.kind === "tablet" && d.android_kiosk?.enabled)?.id || "default-tablet");
      const discoveredApps = (tabletInstalledAppsCache && tabletInstalledAppsCache.get(activeTabId)) || [];
      if (!discoveredApps.length && !tabletInstalledAppsCache.has(activeTabId)) {
        tabletInstalledAppsCache.set(activeTabId, []);
        fetchTabletInstalledApps(activeTabId, false).then((apps) => {
          if (apps.length) renderInspector();
        });
      }
      const mergedApps = discoveredApps;
      const itemsHtml = s.items.map((it, idx) => {
        const curHex = resolveKioskHex(it.accent || "sky") || "#38bdf8";
        const tType = it.target_type || "url";
        const curPkg = it.package || "";
        const curAct = it.tablet_action || "screen_off";
        const appOpts = mergedApps.map((a) => `<option value="${escapeAttr(a.package)}" ${curPkg === a.package ? "selected" : ""}>${escapeHtml(a.label)}</option>`).join("");
        const customOpt = (curPkg && !mergedApps.some((a) => a.package === curPkg))
          ? `<option value="${escapeAttr(curPkg)}" selected>${escapeHtml(it.label || curPkg)}</option>`
          : "";
        return `
        <div class="kl-item-card" data-kl-idx="${idx}" draggable="true">
          <div class="kl-card-head">
            <span class="kl-drag-handle" title="Drag to reorder">
              <svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><circle cx="5.5" cy="3.5" r="1.2"/><circle cx="10.5" cy="3.5" r="1.2"/><circle cx="5.5" cy="8" r="1.2"/><circle cx="10.5" cy="8" r="1.2"/><circle cx="5.5" cy="12.5" r="1.2"/><circle cx="10.5" cy="12.5" r="1.2"/></svg>
              <span>#${idx + 1}</span>
            </span>
            <button type="button" class="btn btn-danger btn-sm kl-btn-rm" style="padding:2px 8px;font-size:11px;">Remove</button>
          </div>
          <div class="kl-item-row">
            <input type="text" class="kl-in-lbl" value="${escapeAttr(it.label || "")}" placeholder="Label">
            <input type="text" class="kl-in-sub" value="${escapeAttr(it.subtitle || "")}" placeholder="Subtitle (optional)">
          </div>
          <select class="kl-in-type">
            <option value="url" ${tType === "url" ? "selected" : ""}>Target: Web URL</option>
            <option value="android_app" ${tType === "android_app" ? "selected" : ""}>Target: Android App (Clere Kiosk)</option>
            <option value="tablet_action" ${tType === "tablet_action" ? "selected" : ""}>Target: Tablet Action</option>
          </select>
          ${tType === "android_app" ? `
            <select class="kl-in-pkg-pick">
              <option value="">${discoveredApps.length ? "— Choose an installed app —" : "— Click Load Tablet Apps to discover —"}</option>
              ${appOpts}${customOpt}
            </select>
          ` : tType === "tablet_action" ? `
            <select class="kl-in-act">
              <option value="screen_off" ${curAct === "screen_off" ? "selected" : ""}>Screen Off</option>
              <option value="blackout" ${curAct === "blackout" ? "selected" : ""}>Blackout Overlay (Tap to Wake)</option>
              <option value="reload" ${curAct === "reload" ? "selected" : ""}>Reload Dashboard</option>
            </select>
          ` : `
            <input type="text" class="kl-in-url" value="${escapeAttr(it.url || "")}" placeholder="https://... or http://homeassistant.local:8123/...">
          `}
          <div class="kl-item-row" style="grid-template-columns:1fr 1fr auto;align-items:center;">
            <select class="kl-in-ico">${tType === "android_app" ? `<option value="app_icon" ${(it.icon || "app_icon") === "app_icon" ? "selected" : ""}>Icon: App Icon</option>` : ""}${icons.map((ic) => `<option value="${ic}" ${(it.icon || (tType === "android_app" ? "app_icon" : "home")) === ic ? "selected" : ""}>Icon: ${ic}</option>`).join("")}</select>
            <select class="kl-in-acc">${accents.map((ac) => `<option value="${ac}" ${(it.accent || "sky") === ac ? "selected" : ""}>Color: ${ac}</option>`).join("")}<option value="${curHex}" ${!accents.includes(it.accent || "sky") ? "selected" : ""}>Custom (${curHex})</option></select>
            <input type="color" class="color-picker-chip kl-in-hex" value="${curHex}" title="Custom button color">
          </div>
        </div>
      `;
      }).join("");
      container.innerHTML = `
        <label>Layout
          <select id="sp-kl-lay">
            <option value="grid" ${lay === "grid" ? "selected" : ""}>Tile Grid</option>
            <option value="row" ${lay === "row" ? "selected" : ""}>Horizontal Row</option>
            <option value="pills" ${lay === "pills" ? "selected" : ""}>Compact Pills</option>
          </select>
        </label>
        <label>Grid Columns (1–6)
          <input type="number" id="sp-kl-cols" min="1" max="6" value="${cols}">
        </label>
        <div style="font-size:11px;font-weight:700;margin:8px 0 4px;">Quick Presets</div>
        <div class="kl-presets">
          <button type="button" class="btn btn-secondary btn-sm" data-kl-preset="ha_home">+ HA Controls</button>
          <button type="button" class="btn btn-secondary btn-sm" data-kl-preset="apps">+ Clere Studio</button>
          <button type="button" class="btn btn-secondary btn-sm" data-kl-preset="screen_off">+ Sleep Screen</button>
        </div>
        <div style="display:flex;justify-content:space-between;align-items:center;margin:10px 0 4px;">
          <span style="font-size:11px;font-weight:700;">Buttons (${s.items.length})</span>
          <button type="button" class="btn btn-secondary btn-sm" id="sp-kl-fetch-apps">${discoveredApps.length ? `Refresh Tablet Apps (${discoveredApps.length})` : "Load Tablet Apps"}</button>
        </div>
        <div id="sp-kl-list">${itemsHtml}</div>
        <button type="button" class="btn btn-secondary btn-sm" id="sp-kl-add">+ Add Custom Button</button>
      `;
      $("#sp-kl-lay").addEventListener("change", (e) => { s.layout = e.target.value; markDirty(true, true); });
      $("#sp-kl-cols").addEventListener("change", (e) => { s.columns = clampInt(e.target.value, 1, 6); markDirty(true, true); });
      $("#sp-kl-fetch-apps").addEventListener("click", async (ev) => {
        const btn = ev.currentTarget;
        btn.disabled = true;
        btn.textContent = "Loading…";
        try {
          const apps = await fetchTabletInstalledApps(activeTabId, true);
          showToast(
            apps.length
              ? `Loaded ${apps.length} installed apps — pick one under Target: Android App`
              : "No tablet apps found yet — ensure Clere App is connected"
          );
        } finally {
          renderInspector();
        }
      });
      const PRESETS = {
        ha_home: { label: "Home Controls", subtitle: "Lights, Climate & Rooms", target_type: "url", url: "http://homeassistant.local:8123/", icon: "ha", accent: "sky" },
        apps: { label: "Clere Studio", subtitle: "Layout Designer", target_type: "url", url: "./", icon: "clere", accent: "violet" },
        screen_off: { label: "Sleep Screen", subtitle: "Turn off display", target_type: "tablet_action", tablet_action: "screen_off", url: "#", icon: "bed", accent: "slate" },
      };
      container.querySelectorAll("[data-kl-preset]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const p = PRESETS[btn.dataset.klPreset];
          if (!p) return;
          s.items.push({ ...p });
          renderInspector();
          markDirty(true, true);
        });
      });
      $("#sp-kl-add").addEventListener("click", () => {
        s.items.push({ label: "New Shortcut", subtitle: "", target_type: "url", url: "http://homeassistant.local:8123/", icon: "link", accent: "sky" });
        renderInspector();
        markDirty(true, true);
      });
      let draggedKlIdx = null;
      container.querySelectorAll(".kl-item-card").forEach((card) => {
        const idx = parseInt(card.dataset.klIdx, 10);
        const it = s.items[idx];
        if (!it) return;
        card.addEventListener("dragstart", (ev) => {
          if (ev.target.closest && ev.target.closest("input, select, button")) {
            ev.preventDefault();
            return;
          }
          draggedKlIdx = idx;
          card.classList.add("dragging");
          if (ev.dataTransfer) {
            ev.dataTransfer.effectAllowed = "move";
            ev.dataTransfer.setData("text/plain", String(idx));
          }
        });
        card.addEventListener("dragend", () => {
          draggedKlIdx = null;
          container.querySelectorAll(".kl-item-card").forEach((el) => el.classList.remove("dragging", "drop-before", "drop-after"));
        });
        card.addEventListener("dragover", (ev) => {
          if (draggedKlIdx === null || draggedKlIdx === idx) return;
          ev.preventDefault();
          const rect = card.getBoundingClientRect();
          const after = ev.clientY > rect.top + rect.height / 2;
          card.classList.toggle("drop-before", !after);
          card.classList.toggle("drop-after", after);
        });
        card.addEventListener("dragleave", () => {
          card.classList.remove("drop-before", "drop-after");
        });
        card.addEventListener("drop", (ev) => {
          if (draggedKlIdx === null || draggedKlIdx === idx) return;
          ev.preventDefault();
          const rect = card.getBoundingClientRect();
          const after = ev.clientY > rect.top + rect.height / 2;
          const [moved] = s.items.splice(draggedKlIdx, 1);
          let insertAt = idx > draggedKlIdx ? idx - 1 : idx;
          if (after) insertAt += 1;
          s.items.splice(insertAt, 0, moved);
          draggedKlIdx = null;
          renderInspector();
          markDirty(true, true);
        });
        card.querySelector(".kl-in-lbl").addEventListener("input", (e) => { it.label = e.target.value; markDirty(true, false); });
        card.querySelector(".kl-in-sub").addEventListener("input", (e) => { it.subtitle = e.target.value; markDirty(true, false); });
        card.querySelector(".kl-in-type").addEventListener("change", (e) => {
          it.target_type = e.target.value;
          if (it.target_type === "tablet_action" && !it.tablet_action) it.tablet_action = "screen_off";
          if (it.target_type === "android_app") it.icon = "app_icon";
          renderInspector();
          markDirty(true, true);
        });
        const urlIn = card.querySelector(".kl-in-url");
        if (urlIn) urlIn.addEventListener("input", (e) => { it.url = e.target.value; markDirty(true, false); });
        const pkgPick = card.querySelector(".kl-in-pkg-pick");
        if (pkgPick) {
          pkgPick.addEventListener("change", (e) => {
            if (!e.target.value) return;
            it.package = e.target.value;
            it.url = "#";
            const found = mergedApps.find((a) => a.package === it.package);
            if (found) {
              if (!it.label || it.label === "New Shortcut") it.label = found.label;
              if (found.icon_data_uri) {
                it.icon_data_uri = found.icon_data_uri;
                it.icon = "app_icon";
              }
            }
            renderInspector();
            markDirty(true, true);
          });
        }
        const actIn = card.querySelector(".kl-in-act");
        if (actIn) actIn.addEventListener("change", (e) => { it.tablet_action = e.target.value; markDirty(true, true); });
        card.querySelector(".kl-in-ico").addEventListener("change", (e) => { it.icon = e.target.value; markDirty(true, true); });
        card.querySelector(".kl-in-acc").addEventListener("change", (e) => {
          it.accent = e.target.value;
          const hexInp = card.querySelector(".kl-in-hex");
          if (hexInp) hexInp.value = resolveKioskHex(it.accent) || "#38bdf8";
          markDirty(true, true);
        });
        const hexInp = card.querySelector(".kl-in-hex");
        if (hexInp) {
          const onKlHex = (e, commit) => {
            it.accent = e.target.value;
            markDirty(true, commit);
          };
          hexInp.addEventListener("input", (e) => onKlHex(e, false));
          hexInp.addEventListener("change", (e) => onKlHex(e, true));
        }
        card.querySelector(".kl-btn-rm").addEventListener("click", () => {
          s.items.splice(idx, 1);
          renderInspector();
          markDirty(true, true);
        });
      });
      return;
    }
  }

  /* ---------- Home Assistant Entity Picker Modal ---------- */
  let haEntityCache = null;
  let haPickerTargetWidget = null;
  let haPickerSelected = new Map();
  let haPickerDomain = "all";

  function haDomainMatches(domain, filter) {
    if (filter === "all") return true;
    if (filter === "light") return domain === "light";
    if (filter === "switch") return domain === "switch" || domain === "input_boolean" || domain === "fan";
    if (filter === "scene") return domain === "scene" || domain === "script";
    if (filter === "climate") return domain === "climate";
    if (filter === "sensor") return domain === "sensor" || domain === "binary_sensor" || domain === "person";
    if (filter === "media") return domain === "media_player" || domain === "lock" || domain === "cover";
    return true;
  }

  function updateHaPickerCount() {
    const el = $("#ha-pick-count");
    if (el) el.textContent = `${haPickerSelected.size} selected`;
  }

  function renderHaPickerList() {
    const list = $("#ha-pick-list");
    if (!list) return;
    if (!haEntityCache) {
      list.innerHTML = '<div class="muted" style="padding:18px;text-align:center;">Loading entities from Home Assistant…</div>';
      return;
    }
    if (!haEntityCache.ok) {
      list.innerHTML = `
        <div style="padding:20px;text-align:center;display:flex;flex-direction:column;align-items:center;gap:10px;">
          <div class="muted">${escapeHtml(haEntityCache.error || "Could not load Home Assistant entities.")}</div>
          <button type="button" class="btn btn-primary btn-sm" id="ha-pick-open-cfg">Open Home Assistant Settings</button>
        </div>
      `;
      const btn = $("#ha-pick-open-cfg");
      if (btn) btn.addEventListener("click", () => { $("#ha-picker-dialog").close(); openDeviceModal("ha"); });
      return;
    }
    const q = ($("#ha-pick-search").value || "").trim().toLowerCase();
    const ctrlOnly = $("#ha-pick-ctrl").checked;
    const items = (haEntityCache.entities || []).filter((it) => {
      if (ctrlOnly && !it.controllable) return false;
      if (!haDomainMatches(it.domain, haPickerDomain)) return false;
      if (q && !it.name.toLowerCase().includes(q) && !it.entity_id.toLowerCase().includes(q) && !it.domain.toLowerCase().includes(q)) {
        return false;
      }
      return true;
    });
    if (!items.length) {
      list.innerHTML = '<div class="muted" style="padding:18px;text-align:center;">No matching entities found.</div>';
      return;
    }
    list.innerHTML = "";
    items.slice(0, 250).forEach((it) => {
      const checked = haPickerSelected.has(it.entity_id);
      const row = document.createElement("label");
      row.className = `ha-pick-item${checked ? " selected" : ""}`;
      row.innerHTML = `
        <input type="checkbox" ${checked ? "checked" : ""}>
        <div class="ha-pick-main">
          <div class="ha-pick-name">${escapeHtml(it.name)}</div>
          <div class="ha-pick-sub"><span class="ha-dom-tag">${escapeHtml(it.domain)}</span><span>${escapeHtml(it.entity_id)}</span></div>
        </div>
        <span class="ha-pick-state">${escapeHtml(it.state)}</span>
      `;
      const cb = row.querySelector("input");
      cb.addEventListener("change", () => {
        if (cb.checked) {
          haPickerSelected.set(it.entity_id, { label: it.name, entity_id: it.entity_id });
          row.classList.add("selected");
        } else {
          haPickerSelected.delete(it.entity_id);
          row.classList.remove("selected");
        }
        updateHaPickerCount();
      });
      list.appendChild(row);
    });
  }

  async function loadHaEntitiesForPicker(force = false) {
    if (!force && haEntityCache && haEntityCache.ok) {
      renderHaPickerList();
      return;
    }
    haEntityCache = null;
    renderHaPickerList();
    try {
      haEntityCache = await apiFetch("/ha/entities");
    } catch (err) {
      haEntityCache = { ok: false, error: err.message, entities: [] };
    }
    renderHaPickerList();
  }

  function openHaEntityPicker(widget) {
    haPickerTargetWidget = widget;
    haPickerSelected = new Map();
    (widget.settings.entities || []).forEach((e) => {
      const eid = String((typeof e === "object" ? e.entity_id : e) || "").trim();
      const lbl = String((typeof e === "object" ? e.label : "") || "").trim();
      if (eid) haPickerSelected.set(eid, { label: lbl || eid, entity_id: eid });
    });
    haPickerDomain = "all";
    document.querySelectorAll("#ha-pick-pills .ha-pill").forEach((b) => {
      b.classList.toggle("active", b.dataset.haDom === "all");
    });
    $("#ha-pick-search").value = "";
    $("#ha-pick-ctrl").checked = false;
    $("#ha-manual-drawer").open = false;
    $("#ha-man-lbl").value = "";
    $("#ha-man-eid").value = "";
    updateHaPickerCount();
    $("#ha-picker-dialog").showModal();
    $("#ha-pick-search").focus();
    loadHaEntitiesForPicker(false);
  }

  /* ---------- Philips Hue Bridge Pairing & Resource Picker ---------- */
  let hueResourceCache = null;
  let huePickerTargetWidget = null;
  let huePickerSelected = new Map();
  let huePickerCategory = "all";
  let huePickerCollapsed = new Set(["scene"]);
  let huePairTimerId = null;
  let huePairAbort = false;

  function ensureHueConfig() {
    if (!config.philips_hue) config.philips_hue = { bridges: [], live_refresh_seconds: 60 };
    if (!Array.isArray(config.philips_hue.bridges)) config.philips_hue.bridges = [];
    return config.philips_hue;
  }

  function renderHueBridges() {
    const box = $("#hue-bridge-list");
    if (!box) return;
    const hue = ensureHueConfig();
    if (!hue.bridges.length) {
      box.innerHTML = '<div class="muted" style="font-size:12px;padding:4px 0;">No Philips Hue Bridges paired yet. Enter your Bridge IP below and click <strong>Pair Bridge</strong>.</div>';
      return;
    }
    box.innerHTML = "";
    hue.bridges.forEach((br, idx) => {
      const card = document.createElement("div");
      card.className = "hue-bridge-card";
      const enabled = br.enabled !== false;
      card.innerHTML = `
        <div class="hue-bridge-meta">
          <div style="display:flex;align-items:center;gap:6px;">
            <span class="dev-dot ${enabled ? "online" : ""}" aria-hidden="true"></span>
            <strong>${escapeHtml(br.name || "Hue Bridge")}</strong>
          </div>
          <span class="muted" style="font-size:11.5px;">${escapeHtml(br.ip || "")}${br.bridge_id ? ` · ${escapeHtml(br.bridge_id)}` : ""}</span>
          <span class="muted hue-br-status" style="font-size:11px;"></span>
        </div>
        <div class="hue-bridge-actions">
          <button type="button" class="btn btn-secondary btn-sm" data-act="test">Test</button>
          <button type="button" class="btn btn-secondary btn-sm" data-act="toggle">${enabled ? "Disable" : "Enable"}</button>
          <button type="button" class="btn-icon" data-act="delete" aria-label="Remove bridge" title="Remove bridge">×</button>
        </div>
      `;
      const stEl = card.querySelector(".hue-br-status");
      card.querySelector('[data-act="test"]').addEventListener("click", async (ev) => {
        const b = ev.currentTarget;
        b.disabled = true;
        stEl.textContent = "Testing…";
        try {
          const res = await apiFetch("/hue/test", {
            method: "POST",
            body: JSON.stringify({ ip: br.ip, app_key: br.app_key }),
          });
          if (res.ok) {
            stEl.textContent = `Connected · ${res.rooms} rooms, ${res.lights} lights, ${res.scenes} scenes`;
          } else {
            stEl.textContent = res.error || "Connection failed";
          }
        } catch (err) {
          stEl.textContent = `Error: ${err.message}`;
        } finally {
          b.disabled = false;
        }
      });
      card.querySelector('[data-act="toggle"]').addEventListener("click", async () => {
        br.enabled = !enabled;
        hueResourceCache = null;
        renderHueBridges();
        await saveConfig(true);
        renderInspector();
      });
      card.querySelector('[data-act="delete"]').addEventListener("click", async () => {
        hue.bridges.splice(idx, 1);
        hueResourceCache = null;
        renderHueBridges();
        await saveConfig(true);
        renderInspector();
        showToast(`Removed ${br.name || "Hue Bridge"}`);
      });
      box.appendChild(card);
    });
  }

  function cancelHuePairing() {
    huePairAbort = true;
    if (huePairTimerId) {
      clearInterval(huePairTimerId);
      huePairTimerId = null;
    }
    const banner = $("#hue-pair-banner");
    if (banner) banner.classList.add("hidden");
    const btn = $("#btn-hue-pair");
    if (btn) btn.disabled = false;
  }

  async function startHuePairing() {
    const ipInput = $("#hue-pair-ip");
    const nameInput = $("#hue-pair-name");
    const ip = (ipInput ? ipInput.value : "").trim();
    if (!ip) {
      showToast("Enter your Philips Hue Bridge IP address first.", true);
      if (ipInput) ipInput.focus();
      return;
    }
    cancelHuePairing();
    huePairAbort = false;
    const btn = $("#btn-hue-pair");
    const banner = $("#hue-pair-banner");
    const msgEl = $("#hue-pair-msg");
    const timerEl = $("#hue-pair-timer");
    if (btn) btn.disabled = true;
    if (banner) banner.classList.remove("hidden");
    if (msgEl) msgEl.textContent = "Press the round link button on top of your Philips Hue Bridge…";

    let remaining = 30;
    if (timerEl) timerEl.textContent = `${remaining}s`;
    huePairTimerId = setInterval(() => {
      remaining -= 1;
      if (timerEl) timerEl.textContent = `${Math.max(0, remaining)}s`;
      if (remaining <= 0) {
        cancelHuePairing();
        showToast("Pairing timed out. Press the bridge link button and try again.", true);
      }
    }, 1000);

    const deadline = Date.now() + 30000;
    while (!huePairAbort && Date.now() < deadline) {
      try {
        const res = await apiFetch("/hue/pair", {
          method: "POST",
          body: JSON.stringify({ ip }),
        });
        if (huePairAbort) return;
        if (res.status === "paired" && res.app_key) {
          cancelHuePairing();
          const hue = ensureHueConfig();
          const customName = (nameInput ? nameInput.value : "").trim();
          const newBridge = {
            id: uid("hue"),
            name: customName || res.name || "Hue Bridge",
            ip: res.ip || ip,
            app_key: res.app_key,
            bridge_id: res.bridge_id || "",
            enabled: true,
          };
          hue.bridges.push(newBridge);
          hueResourceCache = null;
          if (ipInput) ipInput.value = "";
          if (nameInput) nameInput.value = "";
          renderHueBridges();
          await saveConfig(true);
          renderInspector();
          if (viewMode === "edit") loadHtmlPreview(true);
          showToast(`Paired ${newBridge.name}!`);
          return;
        }
        if (res.status === "error") {
          cancelHuePairing();
          showToast(res.error || "Could not reach Hue Bridge.", true);
          return;
        }
      } catch (err) {
        cancelHuePairing();
        showToast(`Pairing failed: ${err.message}`, true);
        return;
      }
      await new Promise((r) => setTimeout(r, 2000));
    }
  }

  function hueKindIconSvg(kind) {
    if (kind === "master") return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 10.5L12 3l9 7.5"/><path d="M5 9.5V20h14V9.5"/><circle cx="12" cy="14" r="2"/></svg>';
    if (kind === "room" || kind === "zone") return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 12h18"/><path d="M12 4v16"/></svg>';
    if (kind === "plug") return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 22v-5"/><path d="M9 8V2"/><path d="M15 8V2"/><path d="M18 8v5a4 4 0 0 1-4 4h-4a4 4 0 0 1-4-4V8Z"/></svg>';
    if (kind === "scene") return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l1.9 4.6L18.5 9.5l-4.6 1.9L12 16l-1.9-4.6L5.5 9.5l4.6-1.9L12 3z"/></svg>';
    if (kind === "motion") return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="5" r="2"/><path d="M10 9l-3 5h4l-1 6"/><path d="M14 9l3 3.5"/></svg>';
    if (kind === "temperature") return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 14.76V3.5a2.5 2.5 0 0 0-5 0v11.26a4.5 4.5 0 1 0 5 0z"/></svg>';
    if (kind === "light_level") return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2"/></svg>';
    if (kind === "contact") return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="3" width="10" height="18" rx="1.5"/><path d="M14 3l6 2v14l-6 2"/></svg>';
    if (kind === "battery") return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="7" width="18" height="10" rx="2"/><path d="M22 11v2"/><path d="M6 11v2M10 11v2"/></svg>';
    return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18h6"/><path d="M10 22h4"/><path d="M15.09 14c.18-.98.65-1.74 1.41-2.5A4.65 4.65 0 0 0 18 8 6 6 0 0 0 6 8c0 1 .23 2.23 1.5 3.5A4.61 4.61 0 0 1 8.91 14"/></svg>';
  }

  function renderHueSelectedChips() {
    const tray = $("#hue-pick-selected");
    if (!tray) return;
    const entries = Array.from(huePickerSelected.values());
    if (!entries.length) {
      tray.classList.add("hidden");
      tray.innerHTML = "";
      return;
    }
    tray.classList.remove("hidden");
    tray.innerHTML = "";
    entries.forEach((it) => {
      const chip = document.createElement("span");
      chip.className = "hue-sel-chip";
      chip.innerHTML = `
        <span title="${escapeAttr(it.label || it.item_id)}">${escapeHtml(it.label || it.item_id)}</span>
        <button type="button" class="hue-sel-chip-rm" title="Remove ${escapeAttr(it.label || it.item_id)}" aria-label="Remove ${escapeAttr(it.label || it.item_id)}">
          <svg viewBox="0 0 24 24" width="11" height="11" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
        </button>
      `;
      chip.querySelector("button").addEventListener("click", () => {
        huePickerSelected.delete(it.item_id);
        updateHuePickerCount();
        renderHuePickerList();
      });
      tray.appendChild(chip);
    });
  }

  function updateHuePickerCount() {
    const el = $("#hue-pick-count");
    if (el) el.textContent = `${huePickerSelected.size} selected`;
    renderHueSelectedChips();
  }

  function hueGroupKey(kind) {
    if (kind === "room" || kind === "zone") return "room";
    if (["motion", "temperature", "light_level", "contact", "battery"].includes(kind)) return "sensor";
    return kind || "light";
  }

  function renderHuePickerList() {
    const list = $("#hue-pick-list");
    if (!list) return;
    if (!hueResourceCache) {
      list.innerHTML = '<div class="muted" style="padding:18px;text-align:center;">Loading resources from Philips Hue Bridges…</div>';
      return;
    }
    const q = ($("#hue-pick-search")?.value || "").trim().toLowerCase();
    const bridgeFilter = $("#hue-pick-bridge")?.value || "";
    const filtered = hueResourceCache.filter((item) => {
      if (bridgeFilter && item.bridge_id !== bridgeFilter) return false;
      if (huePickerCategory !== "all" && hueGroupKey(item.kind) !== huePickerCategory) return false;
      if (q) {
        const hay = `${item.label || ""} ${item.subtitle || ""} ${item.kind || ""} ${item.bridge_name || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
    if (!filtered.length) {
      list.innerHTML = '<div class="muted" style="padding:18px;text-align:center;">No matching Hue controls found.</div>';
      return;
    }

    const plusSvg = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>';
    const checkSvg = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>';
    const chevSvg = '<svg class="hue-pick-chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 12 15 18 9"/></svg>';

    const buildRow = (item) => {
      const selected = huePickerSelected.has(item.item_id);
      const row = document.createElement("div");
      row.className = `hue-pick-row-btn${selected ? " selected" : ""}${item.is_on ? " is-on" : ""}`;
      row.setAttribute("role", "button");
      row.setAttribute("tabindex", "0");
      row.setAttribute("aria-pressed", selected ? "true" : "false");
      const subTxt = item.subtitle || "";
      row.innerHTML = `
        <span class="hue-pick-ico" aria-hidden="true">${hueKindIconSvg(item.kind)}</span>
        <div class="ha-pick-main">
          <div class="ha-pick-name">${escapeHtml(item.label || item.item_id)}</div>
          ${subTxt ? `<div class="ha-pick-sub"><span>${escapeHtml(subTxt)}</span></div>` : ""}
        </div>
        <span class="ha-pick-state${item.is_on ? " is-on" : ""}">${escapeHtml(item.value || "")}</span>
        <span class="hue-pick-act" title="${selected ? "Remove from widget" : "Add to widget"}" aria-hidden="true">${selected ? checkSvg : plusSvg}</span>
      `;
      const toggleItem = () => {
        const nowSelected = !huePickerSelected.has(item.item_id);
        if (nowSelected) {
          huePickerSelected.set(item.item_id, {
            item_id: item.item_id,
            bridge_id: item.bridge_id,
            kind: item.kind,
            resource_id: item.resource_id,
            owner_id: item.owner_id || "",
            label: item.short_label || item.label || item.item_id,
          });
        } else {
          huePickerSelected.delete(item.item_id);
        }
        row.classList.toggle("selected", nowSelected);
        row.setAttribute("aria-pressed", nowSelected ? "true" : "false");
        const actBtn = row.querySelector(".hue-pick-act");
        if (actBtn) {
          actBtn.innerHTML = nowSelected ? checkSvg : plusSvg;
          actBtn.title = nowSelected ? "Remove from widget" : "Add to widget";
          actBtn.setAttribute("aria-label", actBtn.title);
        }
        updateHuePickerCount();
      };
      row.addEventListener("click", toggleItem);
      row.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter" || ev.key === " ") {
          ev.preventDefault();
          toggleItem();
        }
      });
      return row;
    };

    list.innerHTML = "";
    const showGrouped = huePickerCategory === "all" && !q;
    if (!showGrouped) {
      filtered.forEach((item) => list.appendChild(buildRow(item)));
      return;
    }

    const groupDefs = [
      { key: "master", label: "Master" },
      { key: "room", label: "Rooms & Zones" },
      { key: "light", label: "Lights" },
      { key: "plug", label: "Plugs" },
      { key: "sensor", label: "Sensors" },
      { key: "scene", label: "Scenes" },
    ];
    groupDefs.forEach((g) => {
      const gItems = filtered.filter((it) => hueGroupKey(it.kind) === g.key);
      if (!gItems.length) return;
      const isCollapsed = huePickerCollapsed.has(g.key);
      const hdr = document.createElement("button");
      hdr.type = "button";
      hdr.className = `hue-pick-group-hdr${isCollapsed ? " collapsed" : ""}`;
      hdr.setAttribute("aria-expanded", isCollapsed ? "false" : "true");
      hdr.innerHTML = `
        <span class="hue-pick-group-left">${chevSvg}<span>${escapeHtml(g.label)}</span></span>
        <span class="hue-pick-group-cnt">${gItems.length}</span>
      `;
      hdr.addEventListener("click", () => {
        if (huePickerCollapsed.has(g.key)) huePickerCollapsed.delete(g.key);
        else huePickerCollapsed.add(g.key);
        renderHuePickerList();
      });
      list.appendChild(hdr);
      if (!isCollapsed) {
        gItems.forEach((item) => list.appendChild(buildRow(item)));
      }
    });
  }

  async function loadHueResourcesForPicker(force = false) {
    const list = $("#hue-pick-list");
    if (!force && hueResourceCache) {
      renderHuePickerList();
      return;
    }
    if (list) list.innerHTML = '<div class="muted" style="padding:18px;text-align:center;">Loading resources from Philips Hue Bridges…</div>';
    try {
      const res = await apiFetch("/hue/resources");
      if (!res.ok) {
        if (list) list.innerHTML = `<div class="muted" style="padding:18px;text-align:center;">${escapeHtml(res.error || "Could not load Hue resources.")}</div>`;
        return;
      }
      hueResourceCache = res.resources || [];
      renderHuePickerList();
    } catch (err) {
      if (list) list.innerHTML = `<div class="muted" style="padding:18px;text-align:center;">Error: ${escapeHtml(err.message)}</div>`;
    }
  }

  function openHueResourcePicker(widget) {
    huePickerTargetWidget = widget;
    huePickerSelected = new Map();
    (widget.settings.items || []).forEach((it) => {
      const iid = String((typeof it === "object" ? it.item_id : it) || "").trim();
      if (iid) huePickerSelected.set(iid, typeof it === "object" ? { ...it } : { item_id: iid, label: iid });
    });
    huePickerCategory = "all";
    document.querySelectorAll("#hue-pick-pills .ha-pill").forEach((b) => {
      b.classList.toggle("active", b.dataset.hueCat === "all");
    });
    const searchEl = $("#hue-pick-search");
    if (searchEl) searchEl.value = "";
    const brSel = $("#hue-pick-bridge");
    const bridges = (ensureHueConfig().bridges || []).filter((b) => b.enabled !== false && b.ip && b.app_key);
    if (brSel) {
      if (bridges.length > 1) {
        brSel.classList.remove("hidden");
        brSel.innerHTML = '<option value="">All Bridges</option>' + bridges.map((b) => `<option value="${escapeAttr(b.id)}">${escapeHtml(b.name || b.ip)}</option>`).join("");
      } else {
        brSel.classList.add("hidden");
        brSel.innerHTML = "";
      }
    }
    updateHuePickerCount();
    $("#hue-picker-dialog").showModal();
    if (searchEl) searchEl.focus();
    loadHueResourcesForPicker(false);
  }

  /* ---------- Unified Settings Modal (Kindle, Schedule, Location, Display, Standby, Touch, Logs) ---------- */
  function openScheduleModal() {
    openDeviceModal("schedule");
  }

  function wireCityGeocode(s) {
    const btn = $("#sp-geo-btn");
    if (!btn) return;
    btn.addEventListener("click", async () => {
      const q = $("#sp-geo-q").value.trim();
      if (q.length < 2) return;
      const box = $("#sp-geo-res");
      box.textContent = "Searching…";
      try {
        const data = await apiFetch(`/geocode?q=${encodeURIComponent(q)}`);
        box.innerHTML = "";
        if (!data.results.length) {
          box.textContent = "No matching cities found.";
          return;
        }
        data.results.forEach((r) => {
          const b = document.createElement("button");
          b.type = "button";
          b.className = "geo-pick";
          b.textContent = `${r.name} (${r.latitude.toFixed(2)}, ${r.longitude.toFixed(2)})`;
          b.addEventListener("click", () => {
            s.location_name = r.name;
            s.latitude = r.latitude;
            s.longitude = r.longitude;
            markDirty(true);
            renderInspector();
          });
          box.appendChild(b);
        });
      } catch (err) {
        box.textContent = `Search failed: ${err.message}`;
      }
    });
  }

  function syncGestureTargetVisibility() {
    document.querySelectorAll(".gest-select[data-slot]").forEach((sel) => {
      const slot = sel.dataset.slot;
      const targetSel = document.querySelector(`.gest-page-target[data-for-slot="${CSS.escape(slot)}"]`);
      if (targetSel) {
        targetSel.classList.toggle("hidden", sel.value !== "jump_watchface");
      }
    });
  }

  function populateGesturePageTargets(savedMap = {}) {
    const opts =
      '<option value="">Auto (Watchface / First Page)</option>' +
      (config && config.pages ? config.pages : [])
        .map((p) => `<option value="${escapeAttr(p.id)}">Target: ${escapeHtml(p.name)}</option>`)
        .join("");
    document.querySelectorAll(".gest-page-target[data-for-slot]").forEach((sel) => {
      const slot = sel.dataset.forSlot;
      sel.innerHTML = opts;
      const want = savedMap[slot] || "";
      sel.value = want;
      if (sel.value !== want) sel.value = "";
    });
    syncGestureTargetVisibility();
  }

  function collectGesturePageTargets() {
    const out = {};
    document.querySelectorAll(".gest-page-target[data-for-slot]").forEach((sel) => {
      const slot = sel.dataset.forSlot;
      if (slot && sel.value) out[slot] = sel.value;
    });
    return out;
  }

  let _hardwareCatalog = [];
  let _detectedViewports = {};

  async function ensureHardwareCatalog() {
    if (_hardwareCatalog.length) return _hardwareCatalog;
    try {
      const res = await fetch(`${API_BASE}/devices/catalog`, { cache: "no-store" });
      if (res.ok) {
        const d = await res.json();
        _hardwareCatalog = Array.isArray(d.catalog) ? d.catalog : [];
      }
    } catch {}
    return _hardwareCatalog;
  }

  async function refreshDetectedViewports() {
    try {
      const res = await fetch(`${API_BASE}/devices`, { cache: "no-store" });
      if (res.ok) {
        const d = await res.json();
        const map = {};
        (d.devices || []).forEach((item) => {
          if (item && item.id && item.detected_viewport) {
            map[item.id] = item.detected_viewport;
          }
        });
        _detectedViewports = map;
      }
    } catch {}
    return _detectedViewports;
  }

  function renderNewDevicePagePicker() {
    const pickEl = $("#new-dev-pages-pick");
    const modeEl = $("#new-dev-pages-mode");
    const clsEl = $("#new-dev-class");
    if (!pickEl || !modeEl || !clsEl) return;
    if (modeEl.value !== "pick") {
      pickEl.classList.add("hidden");
      pickEl.innerHTML = "";
      return;
    }
    const isTab = clsEl.value === "generic_tablet" || clsEl.value === "generic_android_eink";
    const pool = isTab ? (config.tablet_pages || []) : (config.pages || []);
    pickEl.classList.remove("hidden");
    if (!pool.length) {
      pickEl.innerHTML = '<span class="muted" style="font-size:12px;">No existing pages of this type yet.</span>';
      return;
    }
    pickEl.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding-bottom:6px;margin-bottom:6px;border-bottom:1px solid var(--border);font-size:11.5px;">
        <span class="muted" id="new-dev-pages-count">Selected ${pool.length} of ${pool.length}</span>
        <span style="display:flex;gap:8px;">
          <button type="button" class="btn btn-secondary btn-sm" id="new-dev-pages-all" style="padding:2px 8px;font-size:11px;">All</button>
          <button type="button" class="btn btn-secondary btn-sm" id="new-dev-pages-none" style="padding:2px 8px;font-size:11px;">None</button>
        </span>
      </div>
      <div style="max-height:148px;overflow-y:auto;display:flex;flex-direction:column;gap:4px;padding-right:4px;">
        ${pool
          .map((p) => `<label class="checkbox-row" style="margin:0;padding:3px 6px;border-radius:6px;font-size:12px;"><input type="checkbox" data-new-dev-pid="${escapeAttr(p.id)}" checked><span>${escapeHtml(p.name || p.id)}</span></label>`)
          .join("")}
      </div>
    `;
    const updateCount = () => {
      const cbs = pickEl.querySelectorAll("[data-new-dev-pid]");
      const checked = pickEl.querySelectorAll("[data-new-dev-pid]:checked").length;
      const cnt = $("#new-dev-pages-count");
      if (cnt) cnt.textContent = `Selected ${checked} of ${cbs.length}`;
    };
    pickEl.querySelectorAll("[data-new-dev-pid]").forEach((cb) => cb.addEventListener("change", updateCount));
    if ($("#new-dev-pages-all")) {
      $("#new-dev-pages-all").addEventListener("click", () => {
        pickEl.querySelectorAll("[data-new-dev-pid]").forEach((cb) => { cb.checked = true; });
        updateCount();
      });
    }
    if ($("#new-dev-pages-none")) {
      $("#new-dev-pages-none").addEventListener("click", () => {
        pickEl.querySelectorAll("[data-new-dev-pid]").forEach((cb) => { cb.checked = false; });
        updateCount();
      });
    }
  }

  async function applyDetectedViewportToDevice(devId) {
    const dev = (config.devices || []).find((x) => x.id === devId);
    const vp = _detectedViewports[devId];
    if (!dev || !vp) return;
    const isPort = vp.height > vp.width;
    dev.width = vp.width;
    dev.height = vp.height;
    dev.orientation = isPort ? "portrait" : "landscape_cw";
    if (dev.id === "default-tablet" && config.tablet_display) {
      config.tablet_display.width = vp.width;
      config.tablet_display.height = vp.height;
    }
    await saveConfig(true);
    populateModalDeviceFields();
    renderDevicesPane();
    syncDeviceUi();
    updateTabletSettingsSummary();
    applyOrientationClasses();
    renderCanvas();
    showToast(`Updated "${dev.name}" to ${vp.width}×${vp.height}`);
  }

  async function renderDevicesPane() {
    const listEl = $("#devices-list");
    const clsSel = $("#new-dev-class");
    const hwSel = $("#new-dev-hw");
    const noteEl = $("#new-dev-hw-note");
    if (!listEl || !hwSel) return;
    const [cat] = await Promise.all([ensureHardwareCatalog(), refreshDetectedViewports()]);
    const byId = Object.fromEntries(cat.map((c) => [c.id, c]));

    const applyProfileToAddForm = (prof) => {
      if (!prof) return;
      if ($("#new-dev-w")) $("#new-dev-w").value = prof.width;
      if ($("#new-dev-h")) $("#new-dev-h").value = prof.height;
      if ($("#new-dev-scale")) $("#new-dev-scale").value = Number(prof.scale_factor || 1.0).toFixed(2);
      if ($("#new-dev-orient")) $("#new-dev-orient").value = prof.width >= prof.height ? "landscape_cw" : "portrait";
      if ($("#new-dev-ip-wrap")) $("#new-dev-ip-wrap").classList.toggle("hidden", prof.kind !== "eink");
      if (noteEl) noteEl.textContent = prof.notes || "";
      renderNewDevicePagePicker();
    };

    if (hwSel.dataset.bound !== "1" && cat.length) {
      hwSel.dataset.bound = "1";
      const namedModels = cat.filter((c) => !c.generic);
      hwSel.innerHTML =
        '<option value="">None — custom settings</option>' +
        namedModels
          .map((c) => `<option value="${escapeAttr(c.id)}">${escapeHtml(c.name)} (${c.width}×${c.height})</option>`)
          .join("");
      hwSel.addEventListener("change", () => {
        const cur = byId[hwSel.value];
        if (!cur) {
          applyProfileToAddForm(byId[clsSel?.value || "generic_tablet"]);
          return;
        }
        if (clsSel) {
          if (cur.kind === "tablet") clsSel.value = cur.eink_webview ? "generic_android_eink" : "generic_tablet";
          else clsSel.value = cur.color_eink ? "generic_color_eink" : "generic_eink";
        }
        applyProfileToAddForm(cur);
      });
      if (clsSel) {
        clsSel.addEventListener("change", () => {
          hwSel.value = "";
          applyProfileToAddForm(byId[clsSel.value]);
        });
      }
      if ($("#new-dev-orient")) {
        $("#new-dev-orient").addEventListener("change", () => {
          const wEl = $("#new-dev-w");
          const hEl = $("#new-dev-h");
          if (!wEl || !hEl) return;
          const rw = Number(wEl.value) || 1920;
          const rh = Number(hEl.value) || 1200;
          const isPort = $("#new-dev-orient").value === "portrait";
          wEl.value = isPort ? Math.min(rw, rh) : Math.max(rw, rh);
          hEl.value = isPort ? Math.max(rw, rh) : Math.min(rw, rh);
        });
      }
      if ($("#new-dev-pages-mode")) {
        $("#new-dev-pages-mode").addEventListener("change", renderNewDevicePagePicker);
      }
      applyProfileToAddForm(byId[clsSel?.value || "generic_tablet"]);
    } else {
      renderNewDevicePagePicker();
    }

    const devs = Array.isArray(config.devices) ? config.devices : [];
    if (!devs.length) {
      listEl.innerHTML = '<div class="muted">No devices configured yet.</div>';
      return;
    }
    listEl.innerHTML = devs
      .map((d) => {
        const hw = byId[d.hardware_id] || {};
        const isGeneric = Boolean(hw.generic) || String(d.hardware_id || "").startsWith("generic_");
        const verified = Boolean(hw.verified);
        const kindLbl = d.kind === "tablet" ? (d.eink_webview ? "Android E-Ink" : "Tablet Kiosk") : (d.color_eink ? "Color E-Ink" : "E-Ink");
        const badgeHtml = isGeneric
          ? `<span style="padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;background:rgba(56,189,248,0.16);color:#38bdf8;border:1px solid rgba(56,189,248,0.38);">${escapeHtml(kindLbl)}</span>`
          : verified
            ? '<span style="padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;background:rgba(16,185,129,0.18);color:#10b981;border:1px solid rgba(16,185,129,0.4);">Verified</span>'
            : '<span style="padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;background:rgba(245,158,11,0.16);color:#f59e0b;border:1px solid rgba(245,158,11,0.4);">Community Preset</span>';
        const slug = String(d.url_slug || "").trim();
        const endpoint = slug
          ? new URL(`./${encodeURIComponent(slug)}/`, window.location.href).href
          : d.kind === "tablet"
            ? new URL(`./kiosk/?device=${encodeURIComponent(d.id)}`, window.location.href).href
            : new URL(d.id === "default-eink" ? "./eink/" : `./api/devices/${encodeURIComponent(d.id)}/render.png`, window.location.href).href;
        const canDel = d.id !== "default-eink" && d.id !== "default-tablet";
        const det = _detectedViewports[d.id];
        const effD = deviceEffectiveDims(d);
        const detDiffers = det && (Math.abs(det.width - effD.w) > 8 || Math.abs(det.height - effD.h) > 8);
        const detHtml = detDiffers
          ? `<div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:6px 10px;border-radius:8px;background:rgba(56,189,248,0.10);border:1px solid rgba(56,189,248,0.34);font-size:12px;">
               <span>Detected live viewport: <strong>${det.width}×${det.height}</strong>${det.dpr ? ` (${det.dpr}×)` : ""}</span>
               <button type="button" class="btn btn-primary btn-sm" data-use-det-vp="${escapeAttr(d.id)}">Use detected size</button>
             </div>`
          : "";
        return `<div style="padding:11px 13px;border-radius:10px;border:1px solid var(--border);background:var(--surface-2);display:flex;flex-direction:column;gap:8px;">
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;flex:1;min-width:0;">
              <input type="text" class="dev-name-input" data-rename-dev="${escapeAttr(d.id)}" value="${escapeAttr(d.name)}" aria-label="Device name" title="Click to rename device" placeholder="Device name">
              ${badgeHtml}
              <span class="muted" style="font-size:12px;">${isGeneric ? "" : `${escapeHtml(kindLbl)} · `}${effD.w}×${effD.h}</span>
            </div>
            <div style="display:flex;align-items:center;gap:6px;">
              ${d.kind === "eink" ? `<span style="display:inline-flex;align-items:center;gap:4px;"><a class="btn btn-secondary btn-sm ak-btn-link" href="./api/devices/${encodeURIComponent(d.id)}/client-bundle.zip" download>Setup Zip</a>${helpTipHtml("Downloads a pre-configured client bundle with this device's ID and server URL (config.env + scripts). Unzip onto your E-Ink reader (e.g. /mnt/us/dashboard on Kindle or /mnt/onboard/.adds/clere on Kobo) and run the start script.", "Setup Zip")}</span>` : ""}
              ${canDel ? `<button type="button" class="btn btn-danger btn-sm" data-del-dev="${escapeAttr(d.id)}">Remove</button>` : ""}
            </div>
          </div>
          ${detHtml}
          <div style="display:flex;align-items:center;gap:8px;font-size:12px;flex-wrap:wrap;">
            <span class="muted">Custom URL:</span>
            <span style="display:inline-flex;align-items:center;gap:2px;font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px;">
              <span class="muted">/</span>
              <input type="text" data-slug-dev="${escapeAttr(d.id)}" value="${escapeAttr(slug)}" placeholder="${d.kind === "tablet" ? "tab-one" : "office-eink"}" aria-label="Custom URL path" title="Optional custom URL slug (lowercase letters, numbers, hyphens)" style="width:140px;padding:3px 7px;font-size:12px;font-family:inherit;">
              <span class="muted">/</span>
            </span>
          </div>
          <div class="dev-endpoint-row">
            <code>${escapeHtml(endpoint)}</code>
            <button type="button" class="btn btn-secondary btn-sm" data-copy-url="${escapeAttr(endpoint)}" title="Copy URL to clipboard">Copy</button>
            <a class="btn btn-secondary btn-sm" href="${escapeAttr(endpoint)}" target="_blank" rel="noopener" title="Open device URL">Open</a>
          </div>
        </div>`;
      })
      .join("");
    upgradeHelpTooltips(listEl);

    listEl.querySelectorAll("[data-use-det-vp]").forEach((btn) => {
      btn.addEventListener("click", () => applyDetectedViewportToDevice(btn.getAttribute("data-use-det-vp")));
    });

    listEl.querySelectorAll("[data-copy-url]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const url = btn.getAttribute("data-copy-url") || "";
        try {
          await navigator.clipboard.writeText(url);
          const orig = btn.textContent;
          btn.textContent = "Copied";
          setTimeout(() => { btn.textContent = orig; }, 1600);
          showToast("Copied URL to clipboard");
        } catch {
          showToast("Copy failed — select the URL manually");
        }
      });
    });

    listEl.querySelectorAll("[data-slug-dev]").forEach((inp) => {
      inp.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") {
          ev.preventDefault();
          inp.blur();
        } else if (ev.key === "Escape") {
          const id = inp.getAttribute("data-slug-dev");
          const dev = (config.devices || []).find((x) => x.id === id);
          if (dev) inp.value = dev.url_slug || "";
          inp.blur();
        }
      });
      inp.addEventListener("change", async () => {
        const id = inp.getAttribute("data-slug-dev");
        const dev = (config.devices || []).find((x) => x.id === id);
        if (!dev) return;
        const prev = dev.url_slug || "";
        const nextSlug = inp.value.trim().replace(/^\/+|\/+$/g, "").toLowerCase().replace(/[\s_]+/g, "-");
        if (nextSlug === prev) {
          inp.value = prev;
          return;
        }
        dev.url_slug = nextSlug;
        try {
          await saveConfig(true);
          renderDevicesPane();
          syncDeviceUi();
          showToast(nextSlug ? `Device URL set to /${nextSlug}/` : "Cleared custom device URL");
        } catch (err) {
          dev.url_slug = prev;
          inp.value = prev;
          showToast(`Invalid URL path: ${err.message || err}`);
        }
      });
    });

    listEl.querySelectorAll("[data-rename-dev]").forEach((inp) => {
      inp.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") {
          ev.preventDefault();
          inp.blur();
        } else if (ev.key === "Escape") {
          const id = inp.getAttribute("data-rename-dev");
          const dev = (config.devices || []).find((x) => x.id === id);
          if (dev) inp.value = dev.name;
          inp.blur();
        }
      });
      inp.addEventListener("change", async () => {
        const id = inp.getAttribute("data-rename-dev");
        const dev = (config.devices || []).find((x) => x.id === id);
        if (!dev) return;
        const nextName = inp.value.trim();
        if (!nextName) {
          inp.value = dev.name;
          return;
        }
        if (nextName === dev.name) return;
        dev.name = nextName;
        await saveConfig(true);
        syncDeviceUi();
        populateModalDeviceFields();
        renderPages();
        renderInspector();
        showToast(`Renamed device to "${nextName}"`);
      });
    });

    listEl.querySelectorAll("[data-del-dev]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const id = btn.getAttribute("data-del-dev");
        config.devices = (config.devices || []).filter((x) => x.id !== id);
        if (activeDeviceId === id) {
          const fallback = getDevices()[0];
          if (fallback) {
            activeDeviceId = fallback.id;
            activeDevice = fallback.kind === "tablet" ? "tablet" : "kindle";
            saveUiPrefs({ activeDevice, activeDeviceId });
          }
        }
        if (modalDeviceId === id) {
          modalDeviceId = activeDeviceProfile()?.id || null;
        }
        await saveConfig(true);
        renderDevicesPane();
        populateModalDeviceFields();
        syncDeviceModalScope();
        syncDeviceUi();
        applyOrientationClasses();
        renderPages();
        renderCanvas();
        renderInspector();
        if (activeDevice === "kindle") refreshStatus();
        showToast("Removed device");
      });
    });
  }

  function populateModalDeviceFields() {
    const dev = modalDeviceProfile();
    const picker = $("#dev-modal-picker");
    if (picker) {
      const devs = getDevices();
      picker.innerHTML = devs
        .map((d) => {
          const tag = d.kind === "tablet" ? (d.eink_webview ? "E-Ink WebView" : "Tablet") : "E-Ink";
          return `<option value="${escapeAttr(d.id)}" ${dev && d.id === dev.id ? "selected" : ""}>${escapeHtml(d.name || d.id)} (${tag})</option>`;
        })
        .join("");
    }
    if (!dev) return;
    const td = (config && config.tablet_display) || {};
    if (dev.kind === "tablet") {
      const eff = deviceEffectiveDims(dev);
      if ($("#tab-pane-heading")) $("#tab-pane-heading").textContent = `${dev.name} — Display & Orientation`;
      if ($("#tab-status-title")) $("#tab-status-title").textContent = dev.eink_webview ? "E-Ink WebView Kiosk" : "Live Browser Kiosk";
      if ($("#set-tab-orient")) $("#set-tab-orient").value = eff.orient === "portrait" ? "portrait" : "landscape_cw";
      if ($("#set-tab-scale")) $("#set-tab-scale").value = Number(dev.scale_factor ?? 1.0).toFixed(2);
      if ($("#set-tab-width")) $("#set-tab-width").value = eff.w;
      if ($("#set-tab-height")) $("#set-tab-height").value = eff.h;
      if ($("#set-tab-theme")) $("#set-tab-theme").value = (dev.theme && dev.theme !== "auto" ? dev.theme : null) || td.theme || "ambient_dark";
      if ($("#set-tab-pad")) $("#set-tab-pad").value = dev.padding_px ?? td.padding_px ?? 28;
      if ($("#set-tab-gap")) $("#set-tab-gap").value = dev.gap_px ?? td.gap_px ?? 18;
      if ($("#set-tab-idle")) $("#set-tab-idle").value = dev.idle_return_seconds ?? td.idle_return_seconds ?? 180;
      if ($("#set-tab-eink-webview")) $("#set-tab-eink-webview").checked = Boolean(dev.eink_webview);
      const detBanner = $("#tab-detected-vp");
      if (detBanner) {
        const det = _detectedViewports[dev.id];
        if (det && (Math.abs(det.width - eff.w) > 8 || Math.abs(det.height - eff.h) > 8)) {
          detBanner.classList.remove("hidden");
          detBanner.innerHTML = `<span>Detected live viewport from this device: <strong>${det.width}×${det.height}</strong>${det.dpr ? ` (${det.dpr}×)` : ""}</span><button type="button" class="btn btn-primary btn-sm" id="btn-tab-use-det-vp">Use detected size</button>`;
          const btn = $("#btn-tab-use-det-vp");
          if (btn) btn.addEventListener("click", () => applyDetectedViewportToDevice(dev.id));
        } else {
          detBanner.classList.add("hidden");
          detBanner.innerHTML = "";
        }
      }
    } else {
      const orient = dev.id === "default-eink" ? (config.display.orientation || "portrait") : (dev.orientation || "portrait");
      if ($("#set-orientation")) $("#set-orientation").value = orient;
      if ($("#set-eink-scale")) $("#set-eink-scale").value = Number(dev.scale_factor ?? 1.0).toFixed(2);
      if ($("#set-eink-width")) $("#set-eink-width").value = dev.id === "default-eink" ? (config.display.width || dev.width || 758) : (dev.width || 758);
      if ($("#set-eink-height")) $("#set-eink-height").value = dev.id === "default-eink" ? (config.display.height || dev.height || 1024) : (dev.height || 1024);
      if ($("#set-eink-color")) $("#set-eink-color").checked = Boolean(dev.color_eink);
      if ($("#set-page-transition")) $("#set-page-transition").value = (dev.id === "default-eink" ? config.display.page_transition : dev.page_transition) || "sweep_lr";
    }
  }

  function openDeviceModal(initialTab = null) {
    const GLOBAL_TABS = new Set(["ha", "hue", "ai", "backup"]);
    if (initialTab === "location" || initialTab === "schedule") {
      window.location.href = "./mdm/?section=policies";
      return;
    }
    if (typeof initialTab === "string" && !GLOBAL_TABS.has(initialTab)) {
      const dev = activeDeviceProfile();
      window.location.href = dev ? `./mdm/?device=${encodeURIComponent(dev.id)}` : "./mdm/";
      return;
    }

    const ha = config.home_assistant || { url: "http://homeassistant.local:8123", token: "", live_refresh_seconds: 60 };
    $("#set-ha-url").value = ha.url || "http://homeassistant.local:8123";
    $("#set-ha-token").value = ha.token || "";
    $("#set-ha-poll").value = ha.live_refresh_seconds ?? 60;
    const hue = ensureHueConfig();
    if ($("#set-hue-poll")) $("#set-hue-poll").value = hue.live_refresh_seconds ?? 60;
    renderHueBridges();
    const AI_PROVIDER_CATALOG = {
      gemini: {
        name: "Gemini",
        label: "Google AI Studio API Key",
        placeholder: "Paste API key from aistudio.google.com/apikey",
        testLabel: "Testing Gemini API…",
        textModels: [
          ["gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite (Fastest · Default)"],
          ["gemini-4-hydrogen", "Gemini 4 Hydrogen (Balanced)"],
          ["gemini-4-neon", "Gemini 4 Neon (Frontier)"],
        ],
        imageModels: [
          ["svg-free-tier", "Vector SVG E-Ink Art (Free Tier · Uses Text Model)"],
          ["gemini-3.1-flash-lite-image", "Nano Banana 2 Lite (Paid Tier · Fastest)"],
          ["gemini-nano-banana-2.1", "Nano Banana 2.1 (Paid Tier · High Efficiency)"],
          ["gemini-3-pro-image", "Nano Banana Pro (Paid Tier · High Quality)"],
        ],
      },
      anthropic: {
        name: "Claude",
        label: "Anthropic API Key",
        placeholder: "Paste API key from console.anthropic.com (sk-ant-…)",
        testLabel: "Testing Claude API…",
        textModels: [
          ["claude-sonnet-4-6", "Claude Sonnet 4.6 (Balanced · Default)"],
          ["claude-haiku-4-5", "Claude Haiku 4.5 (Fastest · Low Cost)"],
          ["claude-opus-4-6", "Claude Opus 4.6 (Highest Capability)"],
        ],
        imageModels: [
          ["svg-free-tier", "Vector SVG E-Ink Art (Generated by Claude)"],
        ],
      },
      openai: {
        name: "OpenAI",
        label: "OpenAI API Key",
        placeholder: "Paste API key from platform.openai.com (sk-…)",
        testLabel: "Testing OpenAI API…",
        textModels: [
          ["gpt-4.1-mini", "GPT-4.1 mini (Fastest · Default)"],
          ["gpt-4.1", "GPT-4.1 (Balanced)"],
          ["gpt-4o-mini", "GPT-4o mini (Budget)"],
        ],
        imageModels: [
          ["svg-free-tier", "Vector SVG E-Ink Art (Uses Text Model)"],
          ["gpt-image-1", "GPT Image 1 (Raster E-Ink Art)"],
        ],
      },
      openai_compatible: {
        name: "OpenAI-Compatible",
        label: "API Key (optional for local Ollama / LM Studio)",
        placeholder: "Leave blank for local Ollama, or paste API key",
        testLabel: "Testing custom endpoint…",
        textModels: [
          ["llama3.2", "Llama 3.2 (Ollama local)"],
          ["qwen2.5", "Qwen 2.5 (Ollama local)"],
          ["anthropic/claude-sonnet-4-6", "OpenRouter · Claude Sonnet 4.6"],
        ],
        imageModels: [
          ["svg-free-tier", "Vector SVG E-Ink Art (Uses Text Model)"],
        ],
      },
    };
    window.__clereSyncAiProvider = function (provider, preferredText, preferredImage, liveModels = null) {
      const p = AI_PROVIDER_CATALOG[provider] ? provider : "gemini";
      const spec = AI_PROVIDER_CATALOG[p];
      if ($("#set-ai-key-label")) $("#set-ai-key-label").textContent = spec.label;
      if ($("#set-ai-key")) $("#set-ai-key").placeholder = spec.placeholder;
      if ($("#set-ai-base-url-wrap")) $("#set-ai-base-url-wrap").classList.toggle("hidden", p !== "openai_compatible");
      const dl = $("#ai-text-models-list");
      const tInp = $("#set-ai-text-model");
      const entries = Array.isArray(liveModels) && liveModels.length
        ? liveModels.map((id) => [id, id])
        : spec.textModels;
      if (dl) {
        dl.innerHTML = entries
          .map(([v, lbl]) => `<option value="${escapeAttr(v)}">${escapeHtml(lbl)}</option>`)
          .join("");
      }
      if (tInp) {
        if (preferredText) {
          tInp.value = preferredText;
        } else if (!tInp.value || !liveModels) {
          tInp.value = entries[0][0];
        }
      }
      const iSel = $("#set-ai-image-model");
      if (iSel) {
        iSel.innerHTML = spec.imageModels
          .map(([v, lbl]) => `<option value="${escapeAttr(v)}">${escapeHtml(lbl)}</option>`)
          .join("");
        const validI = spec.imageModels.some(([v]) => v === preferredImage);
        iSel.value = validI ? preferredImage : spec.imageModels[0][0];
      }
      return spec;
    };
    const ai = config.ai || {};
    const inferredProv = (ai.provider)
      || (ai.base_url ? "openai_compatible"
      : String(ai.text_model || "").startsWith("claude") ? "anthropic"
      : String(ai.text_model || "").startsWith("gpt-") ? "openai" : "gemini");
    if ($("#set-ai-enabled")) $("#set-ai-enabled").checked = ai.enabled !== false;
    if ($("#set-ai-provider")) $("#set-ai-provider").value = inferredProv;
    if ($("#set-ai-base-url")) $("#set-ai-base-url").value = ai.base_url || "";
    window.__clereSyncAiProvider(inferredProv, ai.text_model, ai.image_model);
    if ($("#set-ai-key")) $("#set-ai-key").value = ai.api_key || "";
    refreshAiDiagnostics();
    if ($("#ha-test-status")) $("#ha-test-status").textContent = ha.token ? "Token saved" : "Not configured";

    const prefs = loadUiPrefs();
    const savedTab = GLOBAL_TABS.has(prefs.devTab) ? prefs.devTab : "ha";
    const requestedTab = (typeof initialTab === "string" && GLOBAL_TABS.has(initialTab)) ? initialTab : savedTab;
    selectDeviceTab(requestedTab);
    $("#device-dialog").showModal();
  }

  function updateTabletSettingsSummary() {
    const dev = modalDeviceProfile();
    const td = (config && config.tablet_display) || {};
    const allPages = (config && Array.isArray(config.tablet_pages)) ? config.tablet_pages : [];
    const devPages = dev ? allPages.filter((p) => deviceHasPage(dev, p.id)) : allPages;
    const enabledCount = devPages.filter((p) => p.enabled !== false).length;
    const eff = dev ? deviceEffectiveDims(dev) : { w: td.width ?? 2000, h: td.height ?? 1200, orient: "landscape_cw", isLand: true };
    const w = eff.w;
    const h = eff.h;
    const themeLabels = {
      ambient_dark: "Molten Silica (Dark)",
      glass_light: "Molten Silica (Light)",
      ambient_auto: "Molten Silica (Auto)",
      mcm_light: "Mid-Century Light",
      mcm_dark: "Mid-Century Dark",
      mcm_auto: "Mid-Century Auto",
      antique_os: "Antique OS",
      orchard_os: "Orchard OS",
      broadsheet: "Broadsheet",
    };
    const rawTheme = (dev && dev.theme && dev.theme !== "auto" ? dev.theme : null) || td.theme || "ambient_dark";
    const themeLabel = themeLabels[rawTheme] || rawTheme;
    const idleSec = (dev && dev.idle_return_seconds != null ? dev.idle_return_seconds : td.idle_return_seconds) ?? 180;
    const idleStr = idleSec > 0 ? `${idleSec}s idle` : "no idle return";
    const orientStr = eff.orient === "portrait" ? "Portrait" : "Landscape";
    const devId = dev ? dev.id : "default-tablet";
    const relKioskUrl = `./kiosk/?device=${encodeURIComponent(devId)}`;

    if ($("#tab-side-name") && dev) $("#tab-side-name").textContent = dev.name || "Tablet Kiosk";
    if ($("#tab-side-dims")) $("#tab-side-dims").textContent = `${w}×${h}`;
    if ($("#tab-side-pages")) $("#tab-side-pages").textContent = `${enabledCount} ${enabledCount === 1 ? "page" : "pages"}`;
    if ($("#tab-stat-dims")) $("#tab-stat-dims").textContent = `${w} × ${h}`;
    if ($("#tab-stat-pages")) $("#tab-stat-pages").textContent = `${enabledCount} of ${devPages.length}`;
    if ($("#tab-stat-theme")) $("#tab-stat-theme").textContent = themeLabel;
    if ($("#tab-stat-timing")) $("#tab-stat-timing").textContent = `${orientStr} · ${idleStr}`;
    if ($("#tab-open-live-btn")) $("#tab-open-live-btn").href = relKioskUrl;
    if ($("#tab-kiosk-url")) {
      try {
        $("#tab-kiosk-url").textContent = new URL(relKioskUrl, window.location.href).href;
      } catch {
        $("#tab-kiosk-url").textContent = relKioskUrl;
      }
    }
  }

  function syncDeviceModalScope() {
    const dev = modalDeviceProfile();
    const isTab = dev ? dev.kind === "tablet" : activeDevice === "tablet";
    const titleEl = $("#device-title");
    if (titleEl) {
      titleEl.textContent = "Devices & Settings";
    }
    const navEl = $("#dev-nav");
    if (navEl) {
      navEl.setAttribute("aria-label", "Device and dashboard settings sections");
    }
    document.querySelectorAll('#device-dialog [data-dev-scope="kindle"]').forEach((el) => {
      el.classList.toggle("hidden", isTab);
    });
    document.querySelectorAll('#device-dialog [data-dev-scope="tablet"]').forEach((el) => {
      el.classList.toggle("hidden", !isTab);
    });
    if (isTab) {
      updateTabletSettingsSummary();
    }
  }

  function selectDeviceTab(tabId) {
    const dev = modalDeviceProfile();
    const isTab = dev ? dev.kind === "tablet" : activeDevice === "tablet";
    const valid = isTab
      ? ["devices", "tablet", "android", "schedule", "location", "ha", "hue", "ai", "backup"]
      : ["devices", "status", "schedule", "location", "ha", "hue", "ai", "backup", "display", "standby", "touch", "logs"];
    const fallback = isTab ? "tablet" : "status";
    const target = valid.includes(tabId) ? tabId : fallback;
    document.querySelectorAll(".dev-nav-btn").forEach((btn) => {
      const active = btn.dataset.devTab === target;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    document.querySelectorAll(".dev-pane").forEach((pane) => {
      pane.classList.toggle("hidden", pane.dataset.devPane !== target);
    });
    saveUiPrefs(isTab ? { tabletDevTab: target } : { devTab: target });
    if (target === "devices") {
      renderDevicesPane();
    } else if (target === "logs" && !isTab) {
      loadDeviceLogs();
    } else if (target === "ai") {
      refreshAiDiagnostics();
    } else if (target === "backup") {
      refreshBackupPane();
    } else if (target === "tablet" && isTab) {
      updateTabletSettingsSummary();
    } else if (target === "android" && isTab) {
      refreshAndroidKioskPane();
    }
  }

  // ── Android Kiosk & DIY MDM Pane ──────────────────────────────────
  const tabletInstalledAppsCache = new Map();

  function ensureAndroidKioskObj(dev) {
    if (!dev) return null;
    if (!dev.android_kiosk) {
      dev.android_kiosk = {
        enabled: false,
        agent_token: "",
        kiosk_pin: "0000",
        lock_task_enabled: true,
        allowed_packages: [],
        quiet_mode: "off",
        quiet_use_custom_hours: false,
        quiet_start_hour: 23,
        quiet_end_hour: 6,
        quiet_brightness: 15,
        day_brightness: 180,
        auto_brightness: false,
        motion_wake_enabled: false,
        motion_sensitivity: "medium",
        motion_wake_in_quiet_hours: false,
        motion_timeout_seconds: 120,
      };
    }
    return dev.android_kiosk;
  }

  async function fetchTabletInstalledApps(deviceId, refresh = false) {
    if (!deviceId) return [];
    try {
      const data = await apiFetch(`/tablet/${encodeURIComponent(deviceId)}/apps${refresh ? "?refresh=1" : ""}`);
      const apps = Array.isArray(data.apps) ? data.apps : [];
      tabletInstalledAppsCache.set(deviceId, apps);
      return apps;
    } catch {
      return tabletInstalledAppsCache.get(deviceId) || [];
    }
  }

  function formatAkBrightness(v) {
    const n = clampInt(v, 0, 255);
    return `${Math.round((n / 255) * 100)}% (${n}/255)`;
  }

  function cleanDeviceModelName(raw) {
    const parts = String(raw || "").trim().split(/\s+/).filter(Boolean);
    if (parts.length >= 2 && parts[0].toLowerCase() === parts[1].toLowerCase()) {
      parts.shift();
    }
    return parts.join(" ");
  }

  function syncAkAutoBrUi(autoOn, online) {
    const isAuto = Boolean(autoOn);
    if ($("#set-ak-auto-br")) $("#set-ak-auto-br").checked = isAuto;
    if ($("#ak-br-slider")) $("#ak-br-slider").disabled = !online || isAuto;
    if ($("#btn-ak-set-br")) $("#btn-ak-set-br").disabled = !online || isAuto;
    if ($("#set-ak-dbr")) $("#set-ak-dbr").disabled = isAuto;
  }

  function syncAkQuietUi(ak) {
    const obj = typeof ak === "string" ? { quiet_mode: ak } : (ak || {});
    const m = obj.quiet_mode || "off";
    const custom = Boolean(obj.quiet_use_custom_hours);
    const labels = { off: "Off", dim: "Dim", blackout: "Blackout", screen_off: "Screen Off" };
    const qh = config?.schedule?.quiet_hours;
    const fmtH = (h) => `${String(clampInt(h, 0, 23)).padStart(2, "0")}:00`;
    let winStr = "";
    if (custom) {
      winStr = ` · ${fmtH(obj.quiet_start_hour ?? 23)}–${fmtH(obj.quiet_end_hour ?? 6)}`;
    } else if (qh && qh.enabled) {
      winStr = ` · ${fmtH(qh.start_hour)}–${fmtH(qh.end_hour)} (Global)`;
    } else {
      winStr = " · Global Off";
    }
    if ($("#ak-quiet-pill")) $("#ak-quiet-pill").textContent = `${labels[m] || m}${m !== "off" ? winStr : ""}`;
    if ($("#ak-quiet-br-grid")) $("#ak-quiet-br-grid").classList.toggle("hidden", m === "off");
    if ($("#ak-qh-global-box")) $("#ak-qh-global-box").classList.toggle("hidden", custom);
    if ($("#ak-qh-custom-grid")) $("#ak-qh-custom-grid").classList.toggle("hidden", !custom);
    if ($("#ak-qh-global-summary")) {
      $("#ak-qh-global-summary").textContent = qh && qh.enabled
        ? `Global schedule: ${fmtH(qh.start_hour)}–${fmtH(qh.end_hour)}`
        : "Global schedule: Disabled";
    }
    document.querySelectorAll('input[name="ak-qsched"]').forEach((r) => {
      r.checked = r.value === (custom ? "custom" : "global");
    });
    document.querySelectorAll('input[name="ak-qmode"]').forEach((r) => {
      r.checked = r.value === m;
    });
  }

  function syncAkMotionUi(ak) {
    const on = Boolean(ak.motion_wake_enabled);
    const sens = ak.motion_sensitivity || "medium";
    const tSec = ak.motion_timeout_seconds ?? 120;
    const sensLabel = sens.charAt(0).toUpperCase() + sens.slice(1);
    if ($("#ak-motion-pill")) {
      $("#ak-motion-pill").textContent = on ? `${sensLabel}${tSec > 0 ? ` · ${tSec}s` : ""}` : "Off";
    }
    if ($("#ak-motion-opts")) $("#ak-motion-opts").classList.toggle("hidden", !on);
    document.querySelectorAll('input[name="ak-msens"]').forEach((r) => {
      r.checked = r.value === sens;
    });
  }

  function renderAndroidAllowedApps(dev, apps) {
    const box = $("#ak-allowed-apps");
    const cnt = $("#ak-apps-count");
    if (cnt) cnt.textContent = String(apps.length);
    if ($("#ak-apps-pill")) $("#ak-apps-pill").textContent = `${apps.length} ${apps.length === 1 ? "app" : "apps"}`;
    if (!box) return;
    if (!apps.length) {
      box.innerHTML = '<div class="muted" style="font-size:12px;padding:10px;">Connect tablet to discover installed apps.</div>';
      return;
    }
    const ak = ensureAndroidKioskObj(dev);
    const selected = new Set(ak.allowed_packages || []);
    const q = ($("#ak-apps-search")?.value || "").trim().toLowerCase();
    const filtered = q
      ? apps.filter((a) => a.label.toLowerCase().includes(q) || a.package.toLowerCase().includes(q))
      : apps;
    if (!filtered.length) {
      box.innerHTML = '<div class="muted" style="font-size:12px;padding:10px;">No apps match that filter.</div>';
      return;
    }
    box.innerHTML = filtered
      .map(
        (a) => `
        <label class="ak-app-row">
          <input type="checkbox" class="ak-allow-chk" value="${escapeAttr(a.package)}" ${selected.has(a.package) ? "checked" : ""}>
          ${a.icon_data_uri ? `<img src="${escapeAttr(a.icon_data_uri)}" alt="" style="width:20px;height:20px;border-radius:5px;flex:0 0 auto;object-fit:cover;">` : ""}
          <span class="ak-app-name">${escapeHtml(a.label)}</span>
          <span class="ak-app-pkg" title="${escapeAttr(a.package)}">${escapeHtml(a.package)}</span>
        </label>`
      )
      .join("");
    box.querySelectorAll(".ak-allow-chk").forEach((chk) => {
      chk.addEventListener("change", () => {
        const cur = new Set(ak.allowed_packages || []);
        if (chk.checked) cur.add(chk.value);
        else cur.delete(chk.value);
        ak.allowed_packages = Array.from(cur);
        saveConfig(true);
      });
    });
  }

  async function refreshAndroidKioskPane() {
    const dev = modalDeviceProfile();
    if (!dev || dev.kind !== "tablet") return;
    const ak = ensureAndroidKioskObj(dev);

    if ($("#set-ak-enabled")) $("#set-ak-enabled").checked = Boolean(ak.enabled);
    if ($("#set-ak-qstart")) $("#set-ak-qstart").value = String(ak.quiet_start_hour ?? 23);
    if ($("#set-ak-qend")) $("#set-ak-qend").value = String(ak.quiet_end_hour ?? 6);
    syncAkQuietUi(ak);
    if ($("#set-ak-qbr")) $("#set-ak-qbr").value = String(ak.quiet_brightness ?? 15);
    if ($("#set-ak-dbr")) $("#set-ak-dbr").value = String(ak.day_brightness ?? 180);
    syncAkAutoBrUi(Boolean(ak.auto_brightness), false);
    if ($("#set-ak-motion-enabled")) $("#set-ak-motion-enabled").checked = Boolean(ak.motion_wake_enabled);
    if ($("#set-ak-mtimeout")) $("#set-ak-mtimeout").value = String(ak.motion_timeout_seconds ?? 120);
    if ($("#set-ak-mquiet")) $("#set-ak-mquiet").checked = Boolean(ak.motion_wake_in_quiet_hours);
    syncAkMotionUi(ak);
    if ($("#set-ak-pin")) $("#set-ak-pin").value = ak.kiosk_pin || "0000";
    if ($("#set-ak-locktask")) $("#set-ak-locktask").checked = ak.lock_task_enabled !== false;

    try {
      const st = await apiFetch(`/tablet/${encodeURIComponent(dev.id)}/status`);
      const online = Boolean(st.reachable);
      if ($("#ak-dot")) {
        $("#ak-dot").classList.toggle("online", online);
        $("#ak-dot").classList.toggle("offline", !online);
      }
      if ($("#ak-status-text")) {
        $("#ak-status-text").textContent = !st.enabled
          ? "Agent disabled — toggle Enabled above to pair"
          : online
            ? "Connected via WebSocket"
            : "Waiting for tablet connection…";
      }
      if ($("#ak-mode-badge")) {
        $("#ak-mode-badge").textContent = !online
          ? "Offline"
          : st.is_device_owner
            ? "Device Owner MDM"
            : "Standard Mode";
      }
      if ($("#btn-ak-open-mdm")) {
        $("#btn-ak-open-mdm").href = `./mdm/?device=${encodeURIComponent(dev.id)}`;
      }
      const authBadge = $("#ak-auth-badge");
      if (authBadge) {
        const authOn = Boolean(st.studio_auth_enabled);
        authBadge.textContent = authOn ? "Studio Auth: Protected" : "Studio Auth: LAN Open";
        authBadge.title = authOn
          ? "STUDIO_PASSWORD Basic Auth is enabled on this server."
          : "STUDIO_PASSWORD is not set (optional — set in /etc/clere/clere.env to require Basic Auth). Same-origin CSRF protection is active.";
        authBadge.classList.toggle("is-protected", authOn);
        authBadge.classList.toggle("is-open", !authOn);
      }
      // Collapse Pairing section automatically once paired & online (unless user opened QR panel)
      const pairDetails = $("#ak-sec-pairing");
      if (pairDetails && !pairDetails._userToggled) {
        pairDetails.open = !online;
      }
      if ($("#ak-tel-batt")) {
        $("#ak-tel-batt").textContent =
          st.battery_percent != null
            ? `${st.battery_percent}%${st.charging ? " ⚡" : ""}${st.battery_temp_c != null ? ` · ${st.battery_temp_c}°C` : ""}`
            : "—";
      }
      if ($("#ak-tel-wifi")) {
        $("#ak-tel-wifi").textContent = st.wifi_ssid
          ? `${st.wifi_ssid}${st.wifi_signal_dbm != null ? ` (${st.wifi_signal_dbm} dBm)` : ""}`
          : st.wifi_signal_dbm != null
            ? `${st.wifi_signal_dbm} dBm`
            : "—";
      }
      if ($("#ak-tel-screen")) {
        const sc = st.screen_on == null ? "—" : st.screen_on ? "On" : "Off";
        const br = st.screen_brightness != null ? `${Math.round((st.screen_brightness / 255) * 100)}%` : "—";
        const isAuto = Boolean(st.auto_brightness);
        $("#ak-tel-screen").textContent = `${sc} · ${br}${isAuto ? " (Auto)" : ""}`;
        if (st.screen_brightness != null && $("#ak-br-slider")) {
          $("#ak-br-slider").value = String(st.screen_brightness);
          if ($("#ak-br-val")) {
            $("#ak-br-val").textContent = isAuto
              ? `Auto · ${formatAkBrightness(st.screen_brightness)}`
              : formatAkBrightness(st.screen_brightness);
          }
        }
      }
      if ($("#ak-tel-mem")) {
        const ram = st.ram_free_mb != null ? `${(st.ram_free_mb / 1024).toFixed(1)} GB RAM` : "—";
        const sto = st.storage_free_mb != null ? `${Math.round(st.storage_free_mb / 1024)} GB free` : "—";
        $("#ak-tel-mem").textContent = `${ram} · ${sto}`;
      }
      if ($("#ak-tel-model")) {
        const cleanModel = cleanDeviceModelName(st.device_model);
        $("#ak-tel-model").textContent = cleanModel
          ? `${cleanModel}${st.android_version ? ` · Android ${st.android_version}` : ""}`
          : "—";
      }
      if ($("#ak-tel-ver")) {
        $("#ak-tel-ver").textContent = st.app_version ? `v${st.app_version}` : "—";
      }

      const caps = new Set(Array.isArray(st.capabilities) ? st.capabilities : []);
      if ($("#ak-caps-row")) {
        $("#ak-caps-row").innerHTML = caps.size
          ? `<strong>Active capabilities:</strong> ${Array.from(caps).map((c) => escapeHtml(c.replace(/_/g, " "))).join(" · ")}`
          : "";
      }
      if ($("#ak-mdm-hint")) {
        $("#ak-mdm-hint").textContent = st.is_device_owner ? "" : "(needs Device Owner)";
      }
      if ($("#ak-locktask-note")) {
        $("#ak-locktask-note").textContent = st.is_device_owner
          ? "Device Owner active — Clere & checked apps are pinned."
          : "Saved for later; activates once Device Owner MDM is enabled via USB or Zero-Touch QR.";
      }
      document.querySelectorAll('[data-dev-pane="android"] [data-ak-act], [data-dev-pane="android"] #btn-ak-shot, [data-dev-pane="android"] #btn-ak-remote, [data-dev-pane="android"] #btn-ak-set-br, [data-dev-pane="android"] #btn-ak-wipe').forEach((btn) => {
        const reqCap = btn.getAttribute("data-ak-cap");
        btn.disabled = !online || (reqCap && !caps.has(reqCap));
      });
      const autoActive = online ? Boolean(st.auto_brightness ?? ak.auto_brightness) : Boolean(ak.auto_brightness);
      syncAkAutoBrUi(autoActive, online);
      if ($("#ak-apk-meta")) {
        const apk = st.apk || {};
        $("#ak-apk-meta").textContent = apk.available
          ? `Server APK ready: v${apk.version_name} (${(apk.size_bytes / (1024 * 1024)).toFixed(1)} MB) · SHA-256 ${String(apk.apk_sha256 || "").slice(0, 12)}…`
          : "No clere-kiosk.apk on server yet. Run ./scripts/build_android_client.sh or upload an APK below.";
      }
    } catch (err) {
      if ($("#ak-status-text")) $("#ak-status-text").textContent = `Status error: ${err.message}`;
    }

    const apps = await fetchTabletInstalledApps(dev.id, false);
    renderAndroidAllowedApps(dev, apps);
  }

  function wireAndroidKioskControls() {
    const bindField = (id, evName, fn) => {
      const el = $(id);
      if (!el || el._akWired) return;
      el._akWired = true;
      el.addEventListener(evName, () => {
        const dev = modalDeviceProfile();
        if (!dev || dev.kind !== "tablet") return;
        const ak = ensureAndroidKioskObj(dev);
        fn(ak, el);
        saveConfig(true);
      });
    };
    bindField("#set-ak-enabled", "change", (ak, el) => { ak.enabled = el.checked; });
    bindField("#set-ak-qbr", "change", (ak, el) => { ak.quiet_brightness = clampInt(el.value, 0, 255); });
    bindField("#set-ak-dbr", "change", (ak, el) => { ak.day_brightness = clampInt(el.value, 1, 255); });
    bindField("#set-ak-motion-enabled", "change", (ak, el) => {
      ak.motion_wake_enabled = el.checked;
      syncAkMotionUi(ak);
    });
    bindField("#set-ak-mtimeout", "change", (ak, el) => {
      ak.motion_timeout_seconds = clampInt(el.value, 0, 3600);
      syncAkMotionUi(ak);
    });
    bindField("#set-ak-mquiet", "change", (ak, el) => { ak.motion_wake_in_quiet_hours = el.checked; });
    bindField("#set-ak-pin", "change", (ak, el) => {
      const digits = el.value.replace(/\D+/g, "");
      if (digits.length >= 4 && digits.length <= 8) ak.kiosk_pin = digits;
    });
    bindField("#set-ak-locktask", "change", (ak, el) => { ak.lock_task_enabled = el.checked; });

    // Per-tablet Quiet Hours schedule (Follow Global vs Custom)
    bindField("#set-ak-qstart", "change", (ak, el) => {
      ak.quiet_start_hour = clampInt(el.value, 0, 23);
      syncAkQuietUi(ak);
    });
    bindField("#set-ak-qend", "change", (ak, el) => {
      ak.quiet_end_hour = clampInt(el.value, 0, 23);
      syncAkQuietUi(ak);
    });
    document.querySelectorAll('input[name="ak-qsched"]').forEach((radio) => {
      if (radio._akWired) return;
      radio._akWired = true;
      radio.addEventListener("change", () => {
        if (!radio.checked) return;
        const dev = modalDeviceProfile();
        if (!dev || dev.kind !== "tablet") return;
        const ak = ensureAndroidKioskObj(dev);
        ak.quiet_use_custom_hours = radio.value === "custom";
        syncAkQuietUi(ak);
        saveConfig(true);
      });
    });
    const editGlobalQhBtn = $("#btn-ak-edit-global-qh");
    if (editGlobalQhBtn && !editGlobalQhBtn._akWired) {
      editGlobalQhBtn._akWired = true;
      editGlobalQhBtn.addEventListener("click", () => selectDeviceTab("schedule"));
    }

    document.querySelectorAll('input[name="ak-msens"]').forEach((radio) => {
      if (radio._akWired) return;
      radio._akWired = true;
      radio.addEventListener("change", () => {
        if (!radio.checked) return;
        const dev = modalDeviceProfile();
        if (!dev || dev.kind !== "tablet") return;
        const ak = ensureAndroidKioskObj(dev);
        ak.motion_sensitivity = radio.value;
        syncAkMotionUi(ak);
        saveConfig(true);
      });
    });

    document.querySelectorAll('input[name="ak-qmode"]').forEach((radio) => {
      if (radio._akWired) return;
      radio._akWired = true;
      radio.addEventListener("change", () => {
        if (!radio.checked) return;
        const dev = modalDeviceProfile();
        if (!dev || dev.kind !== "tablet") return;
        const ak = ensureAndroidKioskObj(dev);
        ak.quiet_mode = radio.value;
        syncAkQuietUi(ak);
        saveConfig(true);
      });
    });

    const pairDetails = $("#ak-sec-pairing");
    if (pairDetails && !pairDetails._akWired) {
      pairDetails._akWired = true;
      pairDetails.addEventListener("toggle", () => { pairDetails._userToggled = true; });
    }

    const pinToggle = $("#btn-ak-toggle-pin");
    if (pinToggle && !pinToggle._akWired) {
      pinToggle._akWired = true;
      pinToggle.addEventListener("click", () => {
        const inp = $("#set-ak-pin");
        if (!inp) return;
        const showing = inp.type === "text";
        inp.type = showing ? "password" : "text";
        pinToggle.textContent = showing ? "Show" : "Hide";
        pinToggle.setAttribute("aria-pressed", showing ? "false" : "true");
        pinToggle.setAttribute("aria-label", showing ? "Show PIN" : "Hide PIN");
      });
    }

    const copyAdb = $("#btn-ak-copy-adb");
    if (copyAdb && !copyAdb._akWired) {
      copyAdb._akWired = true;
      copyAdb.addEventListener("click", async () => {
        const txt = $("#ak-adb-cmd")?.textContent?.trim() || "";
        if (!txt) return;
        try {
          await navigator.clipboard.writeText(txt);
          showToast("ADB command copied");
        } catch {
          showToast("Select and copy the command manually");
        }
      });
    }

    const wipeBtn = $("#btn-ak-wipe");
    if (wipeBtn && !wipeBtn._akWired) {
      wipeBtn._akWired = true;
      wipeBtn.addEventListener("click", async () => {
        const dev = modalDeviceProfile();
        if (!dev) return;
        const typed = window.prompt(
          `EMERGENCY FACTORY WIPE\n\nThis will permanently erase ALL data on "${dev.name}" and reset it to factory defaults.\n\nType WIPE to confirm:`
        );
        if (typed === null) return;
        if (typed.trim() !== "WIPE") {
          showToast("Factory wipe cancelled (confirmation did not match WIPE)");
          return;
        }
        try {
          await apiFetch(`/tablet/${encodeURIComponent(dev.id)}/action`, {
            method: "POST",
            body: JSON.stringify({ action: "system.wipe", params: { confirm: "WIPE" } }),
          });
          showToast(`Emergency factory wipe sent to ${dev.name}`);
          setTimeout(() => refreshAndroidKioskPane(), 1000);
        } catch (err) {
          showToast(err.message);
        }
      });
    }

    const apkFileIn = $("#ak-apk-file");
    if (apkFileIn && !apkFileIn._akWired) {
      apkFileIn._akWired = true;
      apkFileIn.addEventListener("change", () => {
        const f = apkFileIn.files?.[0];
        if ($("#ak-apk-filename")) $("#ak-apk-filename").textContent = f ? f.name : "No file selected";
        if ($("#btn-ak-upload-apk")) $("#btn-ak-upload-apk").disabled = !f;
      });
    }

    const appApkIn = $("#ak-app-apk-file");
    const appApkBtn = $("#btn-ak-install-app-apk");
    if (appApkIn && !appApkIn._akWired) {
      appApkIn._akWired = true;
      appApkIn.addEventListener("change", () => {
        const f = appApkIn.files?.[0];
        if ($("#ak-app-apk-filename")) $("#ak-app-apk-filename").textContent = f ? f.name : "Install any Android app silently (MDM)";
        if (appApkBtn) appApkBtn.disabled = !f;
      });
    }
    if (appApkBtn && !appApkBtn._akWired) {
      appApkBtn._akWired = true;
      appApkBtn.addEventListener("click", async () => {
        const dev = modalDeviceProfile();
        const f = $("#ak-app-apk-file")?.files?.[0];
        if (!dev || !f) {
          showToast("Select an app .apk file first");
          return;
        }
        appApkBtn.disabled = true;
        const origText = appApkBtn.textContent;
        appApkBtn.textContent = "Installing…";
        const fd = new FormData();
        fd.append("file", f);
        try {
          const resp = await fetch(`./api/tablet/${encodeURIComponent(dev.id)}/install-apk`, { method: "POST", body: fd });
          if (!resp.ok) throw new Error((await resp.json().catch(() => ({}))).detail || "Install failed");
          showToast(`Silently installing ${f.name} on tablet…`);
          if ($("#ak-app-apk-file")) $("#ak-app-apk-file").value = "";
          if ($("#ak-app-apk-filename")) $("#ak-app-apk-filename").textContent = "Install any Android app silently (MDM)";
          setTimeout(async () => {
            const apps = await fetchTabletInstalledApps(dev.id, true);
            renderAndroidAllowedApps(dev, apps);
          }, 5000);
        } catch (err) {
          showToast(err.message);
          appApkBtn.disabled = false;
        } finally {
          appApkBtn.textContent = origText;
        }
      });
    }

    const brSlider = $("#ak-br-slider");
    if (brSlider && !brSlider._akWired) {
      brSlider._akWired = true;
      brSlider.addEventListener("input", () => {
        if ($("#ak-br-val")) $("#ak-br-val").textContent = formatAkBrightness(brSlider.value);
      });
    }
    const autoBrChk = $("#set-ak-auto-br");
    if (autoBrChk && !autoBrChk._akWired) {
      autoBrChk._akWired = true;
      autoBrChk.addEventListener("change", async () => {
        const dev = modalDeviceProfile();
        if (!dev || dev.kind !== "tablet") return;
        const ak = ensureAndroidKioskObj(dev);
        const enabled = autoBrChk.checked;
        ak.auto_brightness = enabled;
        syncAkAutoBrUi(enabled, true);
        saveConfig(true);
        try {
          await apiFetch(`/tablet/${encodeURIComponent(dev.id)}/action`, {
            method: "POST",
            body: JSON.stringify({ action: "display.auto_brightness", params: { enabled } }),
          });
          showToast(enabled ? "Auto brightness enabled" : "Manual brightness enabled");
          setTimeout(() => refreshAndroidKioskPane(), 350);
        } catch (err) {
          // Offline tablet: saved to policy and will apply on next reconnect
          showToast(enabled ? "Auto brightness saved (applies on reconnect)" : "Manual brightness saved");
        }
      });
    }
    const brBtn = $("#btn-ak-set-br");
    if (brBtn && !brBtn._akWired) {
      brBtn._akWired = true;
      brBtn.addEventListener("click", async () => {
        const dev = modalDeviceProfile();
        if (!dev) return;
        const ak = ensureAndroidKioskObj(dev);
        ak.auto_brightness = false;
        saveConfig(true);
        try {
          await apiFetch(`/tablet/${encodeURIComponent(dev.id)}/action`, {
            method: "POST",
            body: JSON.stringify({ action: "display.brightness", params: { value: Number($("#ak-br-slider").value || 180) } }),
          });
          showToast("Brightness updated");
          refreshAndroidKioskPane();
        } catch (err) {
          showToast(err.message);
        }
      });
    }
    const refBtn = $("#btn-ak-refresh");
    if (refBtn && !refBtn._akWired) {
      refBtn._akWired = true;
      refBtn.addEventListener("click", () => refreshAndroidKioskPane());
    }
    document.querySelectorAll('[data-dev-pane="android"] [data-ak-act]').forEach((btn) => {
      if (btn._akWired) return;
      btn._akWired = true;
      btn.addEventListener("click", async () => {
        const dev = modalDeviceProfile();
        if (!dev) return;
        const act = btn.getAttribute("data-ak-act");
        try {
          await apiFetch(`/tablet/${encodeURIComponent(dev.id)}/action`, {
            method: "POST",
            body: JSON.stringify({ action: act, params: {} }),
          });
          showToast(`Sent ${act}`);
          setTimeout(() => refreshAndroidKioskPane(), 500);
        } catch (err) {
          showToast(err.message);
        }
      });
    });
    const shotBtn = $("#btn-ak-shot");
    if (shotBtn && !shotBtn._akWired) {
      shotBtn._akWired = true;
      shotBtn.addEventListener("click", () => {
        const dev = modalDeviceProfile();
        if (!dev) return;
        const wrap = $("#ak-shot-wrap");
        const img = $("#ak-shot-img");
        if (!wrap || !img) return;
        wrap.classList.remove("hidden");
        img.src = `./api/tablet/${encodeURIComponent(dev.id)}/screenshot?t=${Date.now()}`;
      });
    }

    // Live Remote Control modal (WebSocket binary stream + interactive touch/keys/text)
    let remoteWs = null;
    let remotePingTimer = null;
    let remoteFpsTimer = null;
    let remoteFramesInWindow = 0;
    let remoteLatencyMs = null;
    let remoteBusyDecode = false;
    let remoteA11yEnabled = false;
    let remoteStreamLive = false;

    function syncRemoteInputControls() {
      const canControl = Boolean(remoteStreamLive && remoteA11yEnabled && remoteWs && remoteWs.readyState === WebSocket.OPEN);
      const dlg = $("#ak-remote-dialog");
      dlg?.querySelectorAll("[data-remote-key]").forEach((btn) => { btn.disabled = !canControl; });
      if ($("#ak-remote-text-input")) $("#ak-remote-text-input").disabled = !canControl;
      if ($("#btn-ak-remote-send")) $("#btn-ak-remote-send").disabled = !canControl;
      $("#ak-remote-stage")?.classList.toggle("view-only", !canControl);
    }

    function formatRemoteError(rawErr) {
      const s = String(rawErr || "Stream failed to start");
      if (/unsupported command.*stream\.start/i.test(s)) {
        return "This tablet is running an older Clere App version. Click Push OTA APK in the Clere App tab to upgrade to v1.5.0+.";
      }
      return s;
    }

    function closeRemoteSession() {
      if (remotePingTimer) { clearInterval(remotePingTimer); remotePingTimer = null; }
      if (remoteFpsTimer) { clearInterval(remoteFpsTimer); remoteFpsTimer = null; }
      if (remoteWs) {
        try { remoteWs.close(1000, "Closed by user"); } catch {}
        remoteWs = null;
      }
      remoteFramesInWindow = 0;
      remoteLatencyMs = null;
      remoteBusyDecode = false;
      remoteStreamLive = false;
      syncRemoteInputControls();
    }

    function updateRemoteA11yBadge(enabled) {
      remoteA11yEnabled = Boolean(enabled);
      const badge = $("#ak-remote-a11y-badge");
      if (badge) {
        badge.textContent = remoteA11yEnabled
          ? "Accessibility: Enabled (Interactive)"
          : "Accessibility: Not enabled (View-Only)";
        badge.classList.toggle("ok", remoteA11yEnabled);
        badge.classList.toggle("warn", !remoteA11yEnabled);
      }
      if (!remoteA11yEnabled) {
        $("#ak-remote-setup-box")?.classList.remove("hidden");
        $("#btn-ak-remote-setup")?.setAttribute("aria-expanded", "true");
      }
      syncRemoteInputControls();
    }

    function openRemoteControlModal() {
      const dev = modalDeviceProfile();
      const dlg = $("#ak-remote-dialog");
      const canvas = $("#ak-remote-canvas");
      if (!dev || !dlg || !canvas) return;

      closeRemoteSession();
      if ($("#ak-remote-title")) $("#ak-remote-title").textContent = `Remote Control · ${dev.name}`;
      if ($("#ak-remote-status")) $("#ak-remote-status").textContent = "Connecting…";
      if ($("#ak-remote-stats")) $("#ak-remote-stats").textContent = "— fps";
      if ($("#ak-remote-overlay-text")) $("#ak-remote-overlay-text").textContent = "Starting live screen stream…";
      $("#ak-remote-overlay")?.classList.remove("hidden");
      $("#ak-remote-dot")?.classList.remove("online");
      $("#ak-remote-setup-box")?.classList.add("hidden");
      $("#btn-ak-remote-setup")?.setAttribute("aria-expanded", "false");

      if (!dlg.open) dlg.showModal();

      const httpBase = new URL(".", window.location.href);
      const wsProto = httpBase.protocol === "https:" ? "wss:" : "ws:";
      const wsUrl = `${wsProto}//${httpBase.host}${httpBase.pathname.replace(/\/+$/, "")}/api/tablet/${encodeURIComponent(dev.id)}/remote-ws?fps=12&max_width=960&quality=70`;
      const ws = new WebSocket(wsUrl);
      ws.binaryType = "blob";
      remoteWs = ws;

      const ctx = canvas.getContext("2d");

      ws.addEventListener("open", () => {
        if (remoteWs !== ws) return;
        $("#ak-remote-dot")?.classList.add("online");
        if ($("#ak-remote-status")) $("#ak-remote-status").textContent = "Connected · starting capture…";
        remotePingTimer = setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: "ping", ts: Date.now() }));
          }
        }, 3000);
        remoteFpsTimer = setInterval(() => {
          const fps = remoteFramesInWindow;
          remoteFramesInWindow = 0;
          const latStr = remoteLatencyMs != null ? ` · ${remoteLatencyMs} ms` : "";
          if ($("#ak-remote-stats")) $("#ak-remote-stats").textContent = `${fps} fps${latStr}`;
        }, 1000);
      });

      ws.addEventListener("message", async (ev) => {
        if (remoteWs !== ws) return;
        if (typeof ev.data === "string") {
          try {
            const msg = JSON.parse(ev.data);
            if (msg.type === "remote_ready") {
              updateRemoteA11yBadge(msg.accessibility_enabled);
              if (msg.adb_accessibility_cmd && $("#ak-remote-adb-a11y")) {
                $("#ak-remote-adb-a11y").textContent = msg.adb_accessibility_cmd;
              }
              if (msg.adb_project_media_cmd && $("#ak-remote-adb-media")) {
                $("#ak-remote-adb-media").textContent = msg.adb_project_media_cmd;
              }
            } else if (msg.type === "stream_started") {
              remoteStreamLive = true;
              syncRemoteInputControls();
              const mode = msg.result?.mode === "kiosk_window" ? "Live · Kiosk View" : "Live · Full Screen";
              if ($("#ak-remote-status")) $("#ak-remote-status").textContent = mode;
            } else if (msg.type === "stream_error") {
              remoteStreamLive = false;
              syncRemoteInputControls();
              if ($("#ak-remote-overlay-text")) $("#ak-remote-overlay-text").textContent = formatRemoteError(msg.error);
              $("#ak-remote-overlay")?.classList.remove("hidden");
              if ($("#ak-remote-status")) $("#ak-remote-status").textContent = "Upgrade needed";
            } else if (msg.type === "input_error") {
              showToast(msg.error || "Remote input failed");
              if (/accessibility/i.test(String(msg.error || ""))) {
                updateRemoteA11yBadge(false);
              }
            } else if (msg.type === "pong" && typeof msg.ts === "number") {
              remoteLatencyMs = Math.max(0, Date.now() - msg.ts);
            }
          } catch {}
          return;
        }
        // Binary JPEG frame
        remoteFramesInWindow += 1;
        if (remoteBusyDecode) return;
        remoteBusyDecode = true;
        try {
          const bmp = await createImageBitmap(ev.data);
          if (canvas.width !== bmp.width || canvas.height !== bmp.height) {
            canvas.width = bmp.width;
            canvas.height = bmp.height;
          }
          ctx.drawImage(bmp, 0, 0);
          bmp.close();
          $("#ak-remote-overlay")?.classList.add("hidden");
          if ($("#ak-remote-status")) $("#ak-remote-status").textContent = "Live";
        } catch {
        } finally {
          remoteBusyDecode = false;
        }
      });

      ws.addEventListener("close", (ev) => {
        if (remoteWs !== ws) return;
        closeRemoteSession();
        $("#ak-remote-dot")?.classList.remove("online");
        const friendlyReason = formatRemoteError(ev.reason || "Disconnected");
        if ($("#ak-remote-status")) $("#ak-remote-status").textContent = ev.reason ? (friendlyReason.length > 48 ? "Disconnected" : friendlyReason) : "Disconnected";
        if (dlg.open && ev.code !== 1000) {
          if ($("#ak-remote-overlay-text")) $("#ak-remote-overlay-text").textContent = friendlyReason;
          $("#ak-remote-overlay")?.classList.remove("hidden");
        }
      });
    }

    const remoteBtn = $("#btn-ak-remote");
    if (remoteBtn && !remoteBtn._akWired) {
      remoteBtn._akWired = true;
      remoteBtn.addEventListener("click", () => openRemoteControlModal());
    }

    const remoteDlg = $("#ak-remote-dialog");
    if (remoteDlg && !remoteDlg._akWired) {
      remoteDlg._akWired = true;
      remoteDlg.addEventListener("close", () => {
        closeRemoteSession();
        remoteDlg.returnValue = "";
      });
      $("#btn-ak-remote-close")?.addEventListener("click", () => remoteDlg.close());
      $("#btn-ak-remote-setup")?.addEventListener("click", () => {
        const box = $("#ak-remote-setup-box");
        const btn = $("#btn-ak-remote-setup");
        if (!box || !btn) return;
        const hidden = box.classList.toggle("hidden");
        btn.setAttribute("aria-expanded", String(!hidden));
      });
      remoteDlg.querySelectorAll("[data-copy-el]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const targetId = btn.getAttribute("data-copy-el");
          const txt = document.getElementById(targetId)?.textContent?.trim() || "";
          if (!txt) return;
          try {
            await navigator.clipboard.writeText(txt);
            showToast("ADB command copied");
          } catch {
            showToast("Select and copy the command manually");
          }
        });
      });

      // Canvas pointer interaction: click -> tap, drag -> swipe
      const canvas = $("#ak-remote-canvas");
      const ripple = $("#ak-remote-ripple");
      let dragStart = null;
      const showRipple = (clientX, clientY) => {
        const stage = $("#ak-remote-stage");
        if (!ripple || !stage) return;
        const sr = stage.getBoundingClientRect();
        ripple.style.left = `${clientX - sr.left}px`;
        ripple.style.top = `${clientY - sr.top}px`;
        ripple.classList.remove("hidden");
        setTimeout(() => ripple.classList.add("hidden"), 220);
      };
      const normCoords = (ev) => {
        const rect = canvas.getBoundingClientRect();
        const x = Math.max(0, Math.min(1, (ev.clientX - rect.left) / Math.max(1, rect.width)));
        const y = Math.max(0, Math.min(1, (ev.clientY - rect.top) / Math.max(1, rect.height)));
        return { x, y };
      };
      canvas?.addEventListener("pointerdown", (ev) => {
        if (ev.button !== 0 || !remoteStreamLive || !remoteA11yEnabled || !remoteWs || remoteWs.readyState !== WebSocket.OPEN) return;
        canvas.setPointerCapture(ev.pointerId);
        const { x, y } = normCoords(ev);
        dragStart = { x, y, clientX: ev.clientX, clientY: ev.clientY, t: Date.now() };
      });
      canvas?.addEventListener("pointerup", (ev) => {
        if (!dragStart || !remoteWs || remoteWs.readyState !== WebSocket.OPEN) {
          dragStart = null;
          return;
        }
        const end = normCoords(ev);
        const dx = ev.clientX - dragStart.clientX;
        const dy = ev.clientY - dragStart.clientY;
        const dist = Math.hypot(dx, dy);
        showRipple(ev.clientX, ev.clientY);
        if (dist < 12) {
          remoteWs.send(JSON.stringify({ type: "tap", x_norm: end.x, y_norm: end.y }));
        } else {
          const dur = Math.max(80, Math.min(1200, Date.now() - dragStart.t));
          remoteWs.send(JSON.stringify({
            type: "swipe",
            x1: dragStart.x,
            y1: dragStart.y,
            x2: end.x,
            y2: end.y,
            duration_ms: dur,
          }));
        }
        dragStart = null;
      });
      canvas?.addEventListener("pointercancel", () => { dragStart = null; });

      // Navigation buttons (Back / Home / Recents)
      remoteDlg.querySelectorAll("[data-remote-key]").forEach((btn) => {
        btn.addEventListener("click", () => {
          if (!remoteWs || remoteWs.readyState !== WebSocket.OPEN) return;
          remoteWs.send(JSON.stringify({ type: "key", key: btn.getAttribute("data-remote-key") }));
        });
      });

      // Text input form
      $("#ak-remote-text-form")?.addEventListener("submit", (ev) => {
        ev.preventDefault();
        const inp = $("#ak-remote-text-input");
        const val = inp?.value || "";
        if (!val || !remoteWs || remoteWs.readyState !== WebSocket.OPEN) return;
        remoteWs.send(JSON.stringify({ type: "text", text: val }));
        inp.value = "";
      });
    }
    const appsBtn = $("#btn-ak-refresh-apps");
    if (appsBtn && !appsBtn._akWired) {
      appsBtn._akWired = true;
      appsBtn.addEventListener("click", async () => {
        const dev = modalDeviceProfile();
        if (!dev) return;
        const apps = await fetchTabletInstalledApps(dev.id, true);
        renderAndroidAllowedApps(dev, apps);
        showToast(`Discovered ${apps.length} installed apps`);
      });
    }
    const appsSearch = $("#ak-apps-search");
    if (appsSearch && !appsSearch._akWired) {
      appsSearch._akWired = true;
      appsSearch.addEventListener("input", () => {
        const dev = modalDeviceProfile();
        if (!dev) return;
        const cached = tabletInstalledAppsCache.get(dev.id) || [];
        renderAndroidAllowedApps(dev, cached);
      });
    }

    async function loadAndRenderProvisioningQrs(showTab = "pair") {
      const dev = modalDeviceProfile();
      if (!dev) return;
      const baseServerUrl = new URL(".", window.location.href).href.replace(/\/+$/, "");
      const qs = new URLSearchParams({
        server_url: baseServerUrl,
        wifi_ssid: ($("#ak-zt-ssid")?.value || "").trim(),
        wifi_password: $("#ak-zt-pass")?.value || "",
      });
      const data = await apiFetch(`/tablet/${encodeURIComponent(dev.id)}/provisioning?${qs.toString()}`);
      if ($("#ak-pair-svg")) $("#ak-pair-svg").innerHTML = data.pairing.qr_svg;
      if ($("#ak-zt-svg")) $("#ak-zt-svg").innerHTML = data.zero_touch.qr_svg;
      if ($("#ak-zt-note")) {
        $("#ak-zt-note").textContent = data.zero_touch.ready
          ? "Ready for factory-reset Zero-Touch scan."
          : "Build or upload a signed clere-kiosk.apk first to embed the signature checksum.";
      }
      if ($("#ak-adb-cmd") && data.adb_device_owner_cmd) {
        $("#ak-adb-cmd").textContent = data.adb_device_owner_cmd;
      }
      $("#ak-qr-panel")?.classList.remove("hidden");
      if (showTab === "zt") {
        $("#ak-qr-card-zt")?.classList.remove("hidden");
        $("#ak-qr-card-pair")?.classList.add("hidden");
        $("#btn-ak-qr-tab-zt")?.classList.add("btn-primary");
        $("#btn-ak-qr-tab-zt")?.classList.remove("btn-secondary");
        $("#btn-ak-qr-tab-pair")?.classList.add("btn-secondary");
        $("#btn-ak-qr-tab-pair")?.classList.remove("btn-primary");
      } else {
        $("#ak-qr-card-pair")?.classList.remove("hidden");
        $("#ak-qr-card-zt")?.classList.add("hidden");
        $("#btn-ak-qr-tab-pair")?.classList.add("btn-primary");
        $("#btn-ak-qr-tab-pair")?.classList.remove("btn-secondary");
        $("#btn-ak-qr-tab-zt")?.classList.add("btn-secondary");
        $("#btn-ak-qr-tab-zt")?.classList.remove("btn-primary");
      }
      config = await apiFetch("/config");
      refreshAndroidKioskPane();
    }

    const qrBtn = $("#btn-ak-gen-qr");
    if (qrBtn && !qrBtn._akWired) {
      qrBtn._akWired = true;
      qrBtn.addEventListener("click", async () => {
        const panel = $("#ak-qr-panel");
        const isOpen = panel && !panel.classList.contains("hidden");
        if (isOpen) {
          panel.classList.add("hidden");
          qrBtn.textContent = "Show Pairing QR";
          qrBtn.setAttribute("aria-expanded", "false");
          return;
        }
        try {
          await loadAndRenderProvisioningQrs("pair");
          qrBtn.textContent = "Hide Pairing QR";
          qrBtn.setAttribute("aria-expanded", "true");
          panel?.scrollIntoView({ behavior: "smooth", block: "nearest" });
        } catch (err) {
          showToast(err.message);
        }
      });
    }
    const ztRegenBtn = $("#btn-ak-zt-regen");
    if (ztRegenBtn && !ztRegenBtn._akWired) {
      ztRegenBtn._akWired = true;
      ztRegenBtn.addEventListener("click", async () => {
        try {
          await loadAndRenderProvisioningQrs("zt");
          showToast("Zero-Touch QR updated with Wi-Fi settings");
        } catch (err) {
          showToast(err.message);
        }
      });
    }
    const qrTabPair = $("#btn-ak-qr-tab-pair");
    const qrTabZt = $("#btn-ak-qr-tab-zt");
    if (qrTabPair && qrTabZt && !qrTabPair._akWired) {
      qrTabPair._akWired = true;
      qrTabPair.addEventListener("click", () => {
        $("#ak-qr-card-pair")?.classList.remove("hidden");
        $("#ak-qr-card-zt")?.classList.add("hidden");
        qrTabPair.classList.add("btn-primary");
        qrTabPair.classList.remove("btn-secondary");
        qrTabZt.classList.add("btn-secondary");
        qrTabZt.classList.remove("btn-primary");
      });
      qrTabZt.addEventListener("click", () => {
        $("#ak-qr-card-zt")?.classList.remove("hidden");
        $("#ak-qr-card-pair")?.classList.add("hidden");
        qrTabZt.classList.add("btn-primary");
        qrTabZt.classList.remove("btn-secondary");
        qrTabPair.classList.add("btn-secondary");
        qrTabPair.classList.remove("btn-primary");
      });
    }
    const rotBtn = $("#btn-ak-rotate-tok");
    if (rotBtn && !rotBtn._akWired) {
      rotBtn._akWired = true;
      rotBtn.addEventListener("click", async () => {
        const dev = modalDeviceProfile();
        if (!dev) return;
        try {
          await apiFetch(`/tablet/${encodeURIComponent(dev.id)}/rotate-token`, { method: "POST" });
          await loadAndRenderProvisioningQrs("pair");
          showToast("Agent token rotated — scan the updated Pairing QR on tablet");
        } catch (err) {
          showToast(err.message);
        }
      });
    }
    const upBtn = $("#btn-ak-upload-apk");
    if (upBtn && !upBtn._akWired) {
      upBtn._akWired = true;
      upBtn.addEventListener("click", async () => {
        const f = $("#ak-apk-file")?.files?.[0];
        if (!f) {
          showToast("Select a .apk file first");
          return;
        }
        const fd = new FormData();
        fd.append("file", f);
        try {
          const resp = await fetch("./api/tablet/apk", { method: "POST", body: fd });
          if (!resp.ok) throw new Error((await resp.json().catch(() => ({}))).detail || "Upload failed");
          showToast("APK uploaded to Clere server");
          refreshAndroidKioskPane();
        } catch (err) {
          showToast(err.message);
        }
      });
    }

    // One-Scan Auto-Enrollment QR in Devices & Profiles tab
    const enrollBtn = $("#btn-dev-enroll-qr");
    if (enrollBtn && !enrollBtn._akWired) {
      enrollBtn._akWired = true;
      enrollBtn.addEventListener("click", async () => {
        const card = $("#dev-enroll-qr-card");
        const isOpen = card && !card.classList.contains("hidden");
        if (isOpen) {
          card.classList.add("hidden");
          enrollBtn.textContent = "Show Enrollment QR";
          enrollBtn.setAttribute("aria-expanded", "false");
          return;
        }
        try {
          const baseServerUrl = new URL(".", window.location.href).href.replace(/\/+$/, "");
          const data = await apiFetch(`/tablet/enrollment-qr?server_url=${encodeURIComponent(baseServerUrl)}`, { method: "POST" });
          if ($("#dev-enroll-qr-svg")) $("#dev-enroll-qr-svg").innerHTML = data.qr_svg;
          if ($("#dev-enroll-qr-meta")) {
            const mins = Math.round((data.expires_in_seconds || 900) / 60);
            $("#dev-enroll-qr-meta").textContent = `Valid for ${mins} minutes · open Clere App on the tablet and tap Scan Pairing QR Code.`;
          }
          card?.classList.remove("hidden");
          enrollBtn.textContent = "Hide Enrollment QR";
          enrollBtn.setAttribute("aria-expanded", "true");
          card?.scrollIntoView({ behavior: "smooth", block: "nearest" });
        } catch (err) {
          showToast(err.message);
        }
      });
    }
    const enrollRefresh = $("#btn-dev-enroll-refresh");
    if (enrollRefresh && !enrollRefresh._akWired) {
      enrollRefresh._akWired = true;
      enrollRefresh.addEventListener("click", async () => {
        try {
          config = await apiFetch("/config");
          renderDevicesPane();
          populateDevicePickers();
          showToast("Device list refreshed");
        } catch (err) {
          showToast(err.message);
        }
      });
    }
    const copyTabUrl = $("#btn-tab-copy-url");
    if (copyTabUrl && !copyTabUrl._akWired) {
      copyTabUrl._akWired = true;
      copyTabUrl.addEventListener("click", async () => {
        const txt = $("#tab-kiosk-url")?.textContent?.trim() || "";
        if (!txt) return;
        try { await navigator.clipboard.writeText(txt); showToast("Kiosk URL copied"); } catch {}
      });
    }
    const copyKindleUrl = $("#btn-kindle-copy-url");
    if (copyKindleUrl && !copyKindleUrl._akWired) {
      copyKindleUrl._akWired = true;
      copyKindleUrl.addEventListener("click", async () => {
        const txt = $("#kindle-http-endpoint")?.textContent?.trim() || "";
        if (!txt) return;
        try { await navigator.clipboard.writeText(txt); showToast("Kindle endpoint copied"); } catch {}
      });
    }
  }
  wireAndroidKioskControls();

  // ── Backup & Restore ──────────────────────────────────────────────
  let pendingBackupFile = null;
  let pendingBackupPassphrase = "";

  function formatBytesShort(n) {
    const v = Number(n || 0);
    if (v < 1024) return `${v} B`;
    if (v < 1024 * 1024) return `${(v / 1024).toFixed(1)} KB`;
    if (v < 1024 * 1024 * 1024) return `${(v / (1024 * 1024)).toFixed(1)} MB`;
    return `${(v / (1024 * 1024 * 1024)).toFixed(2)} GB`;
  }

  function syncBackupExportControls() {
    const fmt = ($("#backup-export-fmt")?.value || "zip").toLowerCase();
    const mediaOpts = $("#backup-media-opts");
    if (mediaOpts) mediaOpts.classList.toggle("hidden", fmt !== "zip");
    const scrub = !!$("#backup-scrub-secrets")?.checked;
    const encRow = $("#backup-enc-toggle-row");
    const encToggle = $("#backup-encrypt-toggle");
    const encFields = $("#backup-enc-fields");
    if (encRow) encRow.classList.toggle("hidden", scrub);
    if (scrub && encToggle) encToggle.checked = false;
    if (encFields) encFields.classList.toggle("hidden", scrub || !encToggle?.checked);
  }

  function syncBackupRestoreMediaToggle() {
    const phOn = !$("#backup-res-photos-row")?.classList.contains("hidden") && !!$("#backup-res-photos")?.checked;
    const vidOn = !$("#backup-res-videos-row")?.classList.contains("hidden") && !!$("#backup-res-videos")?.checked;
    const repRow = $("#backup-res-replace-row");
    if (repRow) repRow.classList.toggle("hidden", !(phOn || vidOn));
  }

  function resetBackupRestoreUi(keepResult = false) {
    pendingBackupFile = null;
    pendingBackupPassphrase = "";
    if ($("#inp-backup-file")) $("#inp-backup-file").value = "";
    if ($("#backup-file-name")) $("#backup-file-name").textContent = "No file selected";
    if ($("#backup-restore-pass")) $("#backup-restore-pass").value = "";
    $("#backup-unlock-box")?.classList.add("hidden");
    $("#backup-unlock-err")?.classList.add("hidden");
    $("#backup-preview-box")?.classList.add("hidden");
    if (!keepResult) $("#backup-restore-result")?.classList.add("hidden");
  }

  function renderBackupNotices(container, notices, includeHaAction = false) {
    if (!container) return;
    container.innerHTML = "";
    (notices || []).forEach((n) => {
      const div = document.createElement("div");
      div.className = `backup-notice ${n.level || "info"}`;
      const span = document.createElement("span");
      span.textContent = n.message || "";
      div.appendChild(span);
      if (includeHaAction && (n.code === "ha_credentials_needed" || n.code === "ha_token_empty")) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn btn-secondary btn-sm";
        btn.textContent = "Open Home Assistant Settings";
        btn.addEventListener("click", () => selectDeviceTab("ha"));
        div.appendChild(btn);
      }
      container.appendChild(div);
    });
  }

  async function refreshBackupPane() {
    syncBackupExportControls();
    const invBar = $("#backup-inventory-bar");
    const snapList = $("#backup-snapshots-list");
    try {
      const [inv, snaps] = await Promise.all([
        apiFetch("/backup/inventory"),
        apiFetch("/backup/snapshots"),
      ]);
      const c = inv.counts || {};
      const envLabel = inv.environment === "ha_addon" ? "Home Assistant Add-on" : "Standalone";
      if (invBar) {
        invBar.innerHTML = `
          <span><strong>Environment:</strong> ${escapeHtml(envLabel)}</span>
          <span><strong>Devices:</strong> ${c.devices ?? 0}</span>
          <span><strong>Pages:</strong> ${(c.eink_pages ?? 0) + (c.tablet_pages ?? 0)}</span>
          <span><strong>Photos:</strong> ${c.photos ?? 0} (${formatBytesShort(c.photos_bytes)})</span>
          <span><strong>Videos:</strong> ${c.videos ?? 0} (${formatBytesShort(c.videos_bytes)})</span>
        `;
      }
      if ($("#backup-inc-photos-lbl")) {
        $("#backup-inc-photos-lbl").textContent = `Include uploaded photos (${c.photos ?? 0} · ${formatBytesShort(c.photos_bytes)})`;
      }
      if ($("#backup-inc-videos-lbl")) {
        $("#backup-inc-videos-lbl").textContent = `Include ambient video wallpapers (${c.videos ?? 0} · ${formatBytesShort(c.videos_bytes)})`;
      }
      if (snapList) {
        const items = snaps.snapshots || [];
        if (!items.length) {
          snapList.innerHTML = `<span class="muted" style="font-size:12px;">No local snapshots saved yet.</span>`;
        } else {
          snapList.innerHTML = "";
          items.forEach((s) => {
            const row = document.createElement("div");
            row.className = "backup-snap-row";
            const when = s.modified_at ? new Date(s.modified_at).toLocaleString() : s.name;
            const badgeCls = s.kind === "pre-restore" ? "pre-restore" : "auto";
            const badgeText = s.kind === "pre-restore" ? "Pre-Restore" : "Auto";
            row.innerHTML = `
              <div class="backup-snap-meta">
                <div class="backup-snap-title">
                  <span>${escapeHtml(when)}</span>
                  <span class="backup-snap-badge ${badgeCls}">${badgeText}</span>
                </div>
                <span class="muted" style="font-size:11px;">${escapeHtml(s.name)} · ${formatBytesShort(s.size_bytes)}</span>
              </div>
              <div class="backup-snap-actions">
                <a class="btn btn-secondary btn-sm" href="${API_BASE}/backup/snapshots/${encodeURIComponent(s.name)}" download="${escapeHtml(s.name)}">Download</a>
                <button type="button" class="btn btn-secondary btn-sm" data-restore-snap="${escapeHtml(s.name)}">Restore</button>
              </div>
            `;
            const restoreBtn = row.querySelector("[data-restore-snap]");
            restoreBtn.addEventListener("click", async () => {
              if (!window.confirm(`Restore local snapshot "${s.name}"? Your current configuration will be saved as a pre-restore snapshot first.`)) {
                return;
              }
              restoreBtn.disabled = true;
              try {
                await apiFetch(`/backup/snapshots/${encodeURIComponent(s.name)}/restore`, { method: "POST" });
                await loadAll();
                await refreshBackupPane();
                showToast(`Restored snapshot ${s.name}`);
              } catch (err) {
                showToast(`Snapshot restore failed: ${err.message}`, true);
              } finally {
                restoreBtn.disabled = false;
              }
            });
            snapList.appendChild(row);
          });
        }
      }
    } catch (err) {
      if (invBar) invBar.textContent = `Unable to load backup info: ${err.message}`;
    }
  }

  async function inspectSelectedBackup(file, passphrase = "") {
    const unlockBox = $("#backup-unlock-box");
    const unlockErr = $("#backup-unlock-err");
    const previewBox = $("#backup-preview-box");
    const resBanner = $("#backup-restore-result");
    resBanner?.classList.add("hidden");
    unlockErr?.classList.add("hidden");

    const form = new FormData();
    form.append("file", file);
    if (passphrase) form.append("passphrase", passphrase);

    const res = await fetch(`${API_BASE}/backup/inspect`, { method: "POST", body: form });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const detail = data.detail || {};
      const msg = typeof detail === "string" ? detail : (detail.message || `Inspect failed (${res.status})`);
      if (detail && detail.code === "invalid_passphrase") {
        unlockBox?.classList.remove("hidden");
        if (unlockErr) {
          unlockErr.textContent = msg;
          unlockErr.classList.remove("hidden");
        }
        return;
      }
      resetBackupRestoreUi();
      showToast(msg, true);
      return;
    }

    if (data.needs_passphrase) {
      previewBox?.classList.add("hidden");
      unlockBox?.classList.remove("hidden");
      $("#backup-restore-pass")?.focus();
      return;
    }

    pendingBackupPassphrase = passphrase;
    unlockBox?.classList.add("hidden");
    previewBox?.classList.remove("hidden");

    const c = data.counts || {};
    const sec = data.available_sections || {};
    const when = data.created_at ? new Date(data.created_at).toLocaleString() : "Unknown";
    const envLabel = data.source_env === "ha_addon" ? "HA Add-on" : (data.source_env === "standalone" ? "Standalone" : "Config JSON");
    const summaryEl = $("#backup-preview-summary");
    if (summaryEl) {
      summaryEl.innerHTML = `
        <div class="backup-stat"><span>Created</span><strong>${escapeHtml(when)}</strong></div>
        <div class="backup-stat"><span>Source</span><strong>${escapeHtml(envLabel)}${data.encrypted ? " · Encrypted" : ""}</strong></div>
        <div class="backup-stat"><span>Devices / Pages</span><strong>${c.devices ?? 0} / ${(c.eink_pages ?? 0) + (c.tablet_pages ?? 0)}</strong></div>
        <div class="backup-stat"><span>Photos / Videos</span><strong>${c.photos ?? 0} / ${c.videos ?? 0}</strong></div>
      `;
    }
    renderBackupNotices($("#backup-preview-notices"), data.notices || [], false);

    if ($("#backup-res-config")) $("#backup-res-config").checked = true;
    const phRow = $("#backup-res-photos-row");
    const vidRow = $("#backup-res-videos-row");
    if (phRow) {
      phRow.classList.toggle("hidden", !sec.photos);
      if ($("#backup-res-photos")) $("#backup-res-photos").checked = !!sec.photos;
      if ($("#backup-res-photos-lbl")) {
        $("#backup-res-photos-lbl").textContent = `Restore Photos (${c.photos ?? 0} · ${formatBytesShort(c.photos_bytes)})`;
      }
    }
    if (vidRow) {
      vidRow.classList.toggle("hidden", !sec.videos);
      if ($("#backup-res-videos")) $("#backup-res-videos").checked = !!sec.videos;
      if ($("#backup-res-videos-lbl")) {
        $("#backup-res-videos-lbl").textContent = `Restore Video Wallpapers (${c.videos ?? 0} · ${formatBytesShort(c.videos_bytes)})`;
      }
    }
    if ($("#backup-res-replace")) $("#backup-res-replace").checked = false;
    syncBackupRestoreMediaToggle();
  }

  function defaultTitle(type) {
    return {
      clock: "Clock Face",
      date: "Date",
      weather: "Weather",
      hourly_weather: "Hourly Weather",
      sun_moon_aqi: "Sky & Air",
      calendar: "Upcoming Schedule",
      feeds: "Headlines",
      todos: "To-Do",
      quote: "Daily Quote",
      world_clock: "World Clock",
      workday: "Workday",
      countdown: "Countdown",
      stocks: "Markets",
      uptime: "Homelab Status",
      photo: "Photo Frame",
      mini_calendar: "Calendar",
      habits: "Daily Habits",
      qrcode: "QR Code",
      on_this_day: "On This Day",
      local_events: "Local Events",
      sports: "Sports",
      home_assistant: "Home Assistant",
      philips_hue: "Philips Hue",
      ha_camera: "HA Camera",
      ai_briefing: "Daily AI Briefing",
      ai_prompt: "AI Prompt",
      battery: "Battery",
      status_bar: "Status Bar",
      kiosk_launcher: "Quick Controls",
      kiosk_games: "Games",
    }[type] || type;
  }

  function replaceWidgetInPlace(targetWidget, newType) {
    if (!targetWidget || !newType || targetWidget.type === newType) return;
    const fresh = defaultWidget(newType);
    targetWidget.type = fresh.type;
    targetWidget.title = fresh.title;
    targetWidget.settings = fresh.settings;
    targetWidget.auto_scale = true;
    targetWidget.font_scale = 1.0;
    selectedWidgetId = targetWidget.id;
    renderPages();
    renderGridOverlay();
    renderInspector();
    markDirty(true, true);
    showToast(`Replaced widget with ${defaultTitle(newType)}`);
  }

  function defaultWidget(type) {
    const base = {
      id: uid("w"),
      type,
      title: type === "clock" || type === "date" || type === "quote" || type === "photo" ? "" : defaultTitle(type),
      x: 0,
      y: 0,
      w: 6,
      h: 4,
      show_border: false,
      backdrop: type === "photo" ? "solid" : (activeDevice === "tablet" ? "glass" : "solid"),
      auto_scale: true,
      font_scale: 1.0,
      settings: {},
    };
    if (type === "clock") {
      base.w = 12; base.h = 2;
      base.settings = { style: "header", dial_theme: "bauhaus", show_date: true, show_updated: false, use_24h: false };
    } else if (type === "date") {
      base.w = 6; base.h = 3;
      base.settings = { style: "calendar_page", show_year: true, show_week_num: false };
    } else if (type === "weather") {
      base.w = 5; base.h = 5;
      base.settings = { use_global_location: true, provider: "open-meteo", location_name: "New York", latitude: 40.7128, longitude: -74.006, units: "imperial", forecast_days: 3, owm_api_key: "" };
    } else if (type === "hourly_weather") {
      base.w = 12; base.h = 4;
      base.settings = { use_global_location: true, location_name: "New York", latitude: 40.7128, longitude: -74.006, units: "imperial", hours: 12 };
    } else if (type === "sun_moon_aqi") {
      base.w = 6; base.h = 4;
      base.settings = { use_global_location: true, location_name: "New York", latitude: 40.7128, longitude: -74.006 };
    } else if (type === "calendar") {
      base.w = 12; base.h = 6;
      base.settings = { ical_urls: [], days_ahead: 7, max_events: 9 };
    } else if (type === "feeds") {
      base.w = 12; base.h = 6;
      base.settings = { feed_urls: ["https://feeds.npr.org/1001/rss.xml"], max_items: 8, show_summary: false };
    } else if (type === "todos") {
      base.w = 6; base.h = 5;
      base.settings = { source: "local", done_style: "strikethrough", todoist_token: "", max_items: 20, items: [{ text: "New task", done: false }] };
    } else if (type === "quote") {
      base.w = 12; base.h = 3;
      base.settings = { mode: "quotes", custom_text: "", author: "" };
    } else if (type === "world_clock") {
      base.w = 12; base.h = 2;
      base.settings = { use_24h: false, zones: [{ label: "NYC", timezone: "America/New_York" }, { label: "LON", timezone: "Europe/London" }, { label: "TYO", timezone: "Asia/Tokyo" }] };
    } else if (type === "workday") {
      base.w = 6; base.h = 4;
      base.settings = { start_hour: 9, end_hour: 17, fiscal_year_start_month: 1, show_week: true, show_quarter: true };
    } else if (type === "countdown") {
      base.w = 6; base.h = 4;
      base.settings = { include_next_us_holiday: true, us_holidays: ["thanksgiving", "christmas"], max_items: 5, custom_dates: [] };
    } else if (type === "stocks") {
      base.w = 4; base.h = 3;
      base.title = "";
      base.settings = { symbols: ["SPY"], show_sparkline: true };
    } else if (type === "uptime") {
      base.w = 12; base.h = 3;
      base.settings = { targets: [] };
    } else if (type === "photo") {
      base.w = 12; base.h = 10;
      base.settings = { source: "uploaded", fit: "cover", rotation: "daily", dither: true, show_caption: true, pinned_photo_id: "" };
    } else if (type === "mini_calendar") {
      base.w = 6; base.h = 5;
      base.title = "";
      base.settings = { start_monday: false };
    } else if (type === "habits") {
      base.w = 6; base.h = 4;
      base.settings = { habits: [{ name: "Drink Water", dates: [] }, { name: "Workout", dates: [] }, { name: "Read", dates: [] }] };
    } else if (type === "qrcode") {
      base.w = 4; base.h = 4;
      base.title = "";
      base.settings = { mode: "url", text: "https://example.local", label: "Clere" };
    } else if (type === "on_this_day") {
      base.w = 12; base.h = 4;
      base.settings = { max_items: 3 };
    } else if (type === "local_events") {
      base.w = 6; base.h = 6;
      base.settings = {
        use_global_location: true,
        location_name: "",
        source: "auto",
        category: "all",
        radius_miles: 35,
        days_ahead: 14,
        max_items: 6,
        show_venue: true,
        ticketmaster_api_key: "",
        feed_urls: [],
        custom_events: [],
      };
    } else if (type === "sports") {
      base.w = 6; base.h = 5;
      base.settings = { league: "nfl", teams: "", max_games: 5 };
    } else if (type === "home_assistant") {
      base.w = 6; base.h = 4;
      base.settings = { ha_url: "http://homeassistant.local:8123", ha_token: "", entities: [] };
    } else if (type === "philips_hue") {
      base.w = 6; base.h = 4;
      base.settings = { layout: "auto", show_inline_scenes: true, max_inline_scenes: 4, items: [] };
    } else if (type === "ha_camera") {
      base.w = 8; base.h = 5;
      base.settings = { entity_id: "", fit: "cover", dither: true, contrast: 1.15, brightness: 1.0, refresh_seconds: 120, show_timestamp: true };
    } else if (type === "ai_briefing") {
      base.w = 12; base.h = 4;
      base.settings = { tone: "concise", refresh_hours: 4, include_weather: true, include_calendar: true, include_todos: true, include_news: true, include_ha: false };
    } else if (type === "ai_prompt") {
      base.w = 6; base.h = 4;
      base.settings = { prompt: "Give me one practical Linux or networking tip with a concise command example.", refresh_minutes: 180, include_weather: false, include_calendar: false, include_ha: false };
    } else if (type === "battery") {
      base.w = 3; base.h = 2;
      base.title = "";
      base.show_border = false;
      base.settings = { style: "compact", show_percent: true, show_charging: true, show_details: false };
    } else if (type === "status_bar") {
      base.x = 0; base.y = 0; base.w = 12; base.h = 1;
      base.x_pct = 0; base.y_pct = 0; base.w_pct = 100; base.h_pct = 5.5;
      base.z_index = 20;
      base.title = "";
      base.show_border = false;
      base.backdrop = "glass";
      base.settings = {
        position: "top",
        style: "bar",
        show_battery: true,
        show_wifi: true,
        show_page: true,
        show_clock: true,
        show_frontlight: true,
        show_updated: false,
        use_24h: false,
      };
    } else if (type === "kiosk_games") {
      base.w = 8; base.h = 5;
      base.title = "";
      base.backdrop = "glass";
      base.show_border = false;
      base.settings = {
        mode: "hub",
        game: "wordle",
        columns: 3,
        games: ["wordle", "connections", "2048", "minesweeper", "snake", "brick_breaker"],
      };
    } else if (type === "kiosk_launcher") {
      base.w = 8; base.h = 5;
      base.title = "Quick Controls";
      base.backdrop = "glass";
      base.show_border = true;
      base.settings = {
        layout: "grid",
        columns: 2,
        items: [
          { label: "Home Controls", subtitle: "Lights, Climate & Rooms", url: "http://homeassistant.local:8123/", icon: "home", accent: "sky" },
          { label: "Living Room", subtitle: "Lights & Media", url: "http://homeassistant.local:8123/lovelace/0", icon: "sofa", accent: "amber" },
        ],
      };
    }
    return base;
  }

  function createPageFromTemplate(tpl) {
    const id = uid("page");
    if (tpl === "watchface") {
      const clk = defaultWidget("clock");
      clk.x = 1; clk.y = 3; clk.w = 10; clk.h = 10; clk.show_border = false;
      clk.settings = { style: "analog", dial_theme: "bauhaus", show_updated: false, use_24h: false };
      const wx = defaultWidget("weather"); wx.x = 0; wx.y = 0; wx.w = 5; wx.h = 3;
      const sky = defaultWidget("sun_moon_aqi"); sky.x = 7; sky.y = 0; sky.w = 5; sky.h = 3;
      const wd = defaultWidget("workday"); wd.x = 0; wd.y = 13; wd.w = 5; wd.h = 3;
      const cd = defaultWidget("countdown"); cd.x = 7; cd.y = 13; cd.w = 5; cd.h = 3;
      return { id, name: "Watchface", enabled: true, schedule: { start_hour: 0, end_hour: 24 }, widgets: [wx, sky, clk, wd, cd] };
    }
    if (tpl === "wordclock") {
      const clk = defaultWidget("clock");
      clk.x = 0; clk.y = 0; clk.w = 12; clk.h = 10; clk.show_border = true;
      clk.settings = { style: "word", dial_theme: "bauhaus", show_updated: false, use_24h: false };
      const sky = defaultWidget("sun_moon_aqi"); sky.x = 0; sky.y = 10; sky.w = 12; sky.h = 3;
      const qt = defaultWidget("quote"); qt.x = 0; qt.y = 13; qt.w = 12; qt.h = 3;
      return { id, name: "Word Clock", enabled: true, schedule: { start_hour: 0, end_hour: 24 }, widgets: [clk, sky, qt] };
    }
    if (tpl === "flipdesk") {
      const clk = defaultWidget("clock");
      clk.x = 0; clk.y = 0; clk.w = 12; clk.h = 6; clk.show_border = true;
      clk.settings = { style: "flip", dial_theme: "bauhaus", show_updated: false, use_24h: false };
      const wc = defaultWidget("world_clock"); wc.x = 0; wc.y = 6; wc.w = 12; wc.h = 2;
      const hw = defaultWidget("hourly_weather"); hw.x = 0; hw.y = 8; hw.w = 12; hw.h = 5;
      const cd = defaultWidget("countdown"); cd.x = 0; cd.y = 13; cd.w = 12; cd.h = 3;
      return { id, name: "Flip Desk Clock", enabled: true, schedule: { start_hour: 0, end_hour: 24 }, widgets: [clk, wc, hw, cd] };
    }
    if (tpl === "desk") {
      const clk = defaultWidget("clock"); clk.x = 0; clk.y = 0; clk.w = 12; clk.h = 2;
      const wc = defaultWidget("world_clock"); wc.x = 0; wc.y = 2; wc.w = 12; wc.h = 2;
      const hw = defaultWidget("hourly_weather"); hw.x = 0; hw.y = 4; hw.w = 12; hw.h = 4;
      const wd = defaultWidget("workday"); wd.x = 0; wd.y = 8; wd.w = 6; wd.h = 4;
      const st = defaultWidget("stocks"); st.x = 6; st.y = 8; st.w = 6; st.h = 4;
      const up = defaultWidget("uptime"); up.x = 0; up.y = 12; up.w = 12; up.h = 4;
      return { id, name: "Desk Briefing", enabled: true, schedule: { start_hour: 8, end_hour: 18 }, widgets: [clk, wc, hw, wd, st, up] };
    }
    if (tpl === "planner") {
      const clk = defaultWidget("clock"); clk.x = 0; clk.y = 0; clk.w = 12; clk.h = 2;
      const wx = defaultWidget("weather"); wx.x = 0; wx.y = 2; wx.w = 5; wx.h = 5;
      const td = defaultWidget("todos"); td.x = 5; td.y = 2; td.w = 7; td.h = 5;
      const cal = defaultWidget("calendar"); cal.x = 0; cal.y = 7; cal.w = 12; cal.h = 7;
      const qt = defaultWidget("quote"); qt.x = 0; qt.y = 14; qt.w = 12; qt.h = 2;
      return { id, name: "Morning Planner", enabled: true, schedule: { start_hour: 5, end_hour: 17 }, widgets: [clk, wx, td, cal, qt] };
    }
    if (tpl === "markets") {
      const clk = defaultWidget("clock"); clk.x = 0; clk.y = 0; clk.w = 12; clk.h = 2;
      const st = defaultWidget("stocks"); st.x = 0; st.y = 2; st.w = 12; st.h = 5;
      const fd = defaultWidget("feeds"); fd.x = 0; fd.y = 7; fd.w = 12; fd.h = 6;
      const up = defaultWidget("uptime"); up.x = 0; up.y = 13; up.w = 12; up.h = 3;
      return { id, name: "News & Markets", enabled: true, schedule: { start_hour: 9, end_hour: 21 }, widgets: [clk, st, fd, up] };
    }
    if (tpl === "ambient") {
      const ph = defaultWidget("photo"); ph.x = 0; ph.y = 0; ph.w = 12; ph.h = 10;
      const clk = defaultWidget("clock"); clk.x = 0; clk.y = 10; clk.w = 7; clk.h = 6; clk.show_border = true;
      clk.settings = { style: "editorial", dial_theme: "bauhaus", show_updated: false, use_24h: false };
      const sky = defaultWidget("sun_moon_aqi"); sky.x = 7; sky.y = 10; sky.w = 5; sky.h = 6;
      return { id, name: "Ambient Photo", enabled: true, schedule: { start_hour: 18, end_hour: 24 }, widgets: [ph, clk, sky] };
    }
    return {
      id,
      name: `Page ${currentPages().length + 1}`,
      enabled: true,
      schedule: { start_hour: 0, end_hour: 24 },
      widgets: [defaultWidget("clock")],
    };
  }

  function clampInt(val, min, max) {
    const n = parseInt(val, 10);
    if (Number.isNaN(n)) return min;
    return Math.max(min, Math.min(max, n));
  }

  function escapeHtml(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  function escapeAttr(s) {
    return escapeHtml(s);
  }

  /* ---------- Event Wiring ---------- */
  document.addEventListener("DOMContentLoaded", () => {
    // Fallback light-dismiss for browsers without <dialog closedby>
    if (!("closedBy" in HTMLDialogElement.prototype)) {
      const outside = (e, dlg) => {
        const r = dlg.getBoundingClientRect();
        return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
      };
      for (const dlg of document.querySelectorAll('dialog[closedby="any"]')) {
        let pressedOut = false;
        dlg.addEventListener("pointerdown", (e) => { pressedOut = outside(e, dlg); });
        dlg.addEventListener("pointerup", (e) => { if (pressedOut && outside(e, dlg)) dlg.close(); });
      }
    }

    for (const dlg of document.querySelectorAll("dialog")) {
      if (dlg.id === "confirm-dialog") continue;
      dlg.addEventListener("close", (e) => { e.target.returnValue = ""; });
    }

    // Restore persisted UI preferences from localStorage
    const showOutlines = initialPrefs.showOutlines !== false;
    const smartSnap = initialPrefs.smartSnap !== false;
    const showTouchZones = Boolean(initialPrefs.showTouchZones);
    $("#toggle-grid").checked = showOutlines;
    $("#grid-canvas").classList.toggle("show-grid", showOutlines);
    if ($("#toggle-snap")) $("#toggle-snap").checked = smartSnap;
    if ($("#toggle-touch-zones")) $("#toggle-touch-zones").checked = showTouchZones;

    document.querySelectorAll(".pt-btn").forEach((b) => {
      const active = b.dataset.pt === previewTheme;
      b.classList.toggle("active", active);
      b.setAttribute("aria-pressed", String(active));
    });
    document.querySelectorAll(".pt-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        previewTheme = btn.dataset.pt;
        saveUiPrefs({ previewTheme });
        document.querySelectorAll(".pt-btn").forEach((b) => {
          const active = b.dataset.pt === previewTheme;
          b.classList.toggle("active", active);
          b.setAttribute("aria-pressed", String(active));
        });
        applyPreviewThemeToIframe();
      });
    });

    $("#toggle-grid").addEventListener("change", (e) => {
      $("#grid-canvas").classList.toggle("show-grid", e.target.checked);
      saveUiPrefs({ showOutlines: e.target.checked });
    });
    if ($("#toggle-snap")) {
      $("#toggle-snap").addEventListener("change", (e) => {
        saveUiPrefs({ smartSnap: e.target.checked });
      });
    }
    if ($("#toggle-touch-zones")) {
      $("#toggle-touch-zones").addEventListener("change", (e) => {
        saveUiPrefs({ showTouchZones: e.target.checked });
        renderTouchZonesOverlay();
      });
    }

    $("#btn-refresh-data").addEventListener("click", () => {
      if (viewMode === "png") {
        renderAndShowLivePng();
      } else {
        loadHtmlPreview(true);
        showToast("Refreshing live data…");
      }
    });

    // Click empty canvas space or anywhere outside the Kindle canvas in the stage to deselect
    $(".stage").addEventListener("pointerdown", (e) => {
      if (e.target.closest(".grid-widget") || e.target.closest(".stage-controls")) return;
      if (selectedWidgetId) selectWidget(null);
    });

    $("#btn-undo").addEventListener("click", () => performUndo());
    $("#btn-redo").addEventListener("click", () => performRedo());

    // Studio Keyboard Shortcuts: Undo/Redo, Copy/Paste/Duplicate, Delete, Save, Arrow Nudge, Esc
    document.addEventListener("keydown", (e) => {
      if (document.querySelector("dialog[open]")) return;
      const tag = (e.target && e.target.tagName) || "";
      const isEditingField = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (e.target && e.target.isContentEditable);
      const mod = e.metaKey || e.ctrlKey;
      const key = (e.key || "").toLowerCase();

      if (mod && key === "s") {
        e.preventDefault();
        saveConfig().then(() => { if (viewMode === "edit") loadHtmlPreview(); }).catch((err) => showToast(err.message));
        return;
      }
      if (isEditingField) return;

      if (mod && key === "z" && !e.shiftKey) {
        e.preventDefault();
        performUndo();
        return;
      }
      if ((mod && key === "y") || (mod && key === "z" && e.shiftKey)) {
        e.preventDefault();
        performRedo();
        return;
      }

      if (
        (!mod && !e.altKey && !e.shiftKey && (e.key === "[" || e.key === "]")) ||
        (!mod && e.altKey && (e.key === "ArrowLeft" || e.key === "ArrowRight"))
      ) {
        if (currentPages().length > 1) {
          e.preventDefault();
          const delta = (e.key === "[" || e.key === "ArrowLeft") ? -1 : 1;
          stepStagePage(delta);
          return;
        }
      }
      if (viewMode !== "edit") return;

      if (mod && key === "c") {
        const w = selectedWidget();
        if (w) {
          e.preventDefault();
          copiedWidget = structuredClone(w);
          showToast(`Copied ${defaultTitle(w.type)}`);
        }
        return;
      }
      if (mod && (key === "v" || key === "p")) {
        if (copiedWidget) {
          e.preventDefault();
          pasteCopiedWidget();
        }
        return;
      }
      if (mod && key === "d") {
        if (selectedWidget()) {
          e.preventDefault();
          duplicateSelectedWidget();
        }
        return;
      }
      if (e.key === "Delete" || e.key === "Backspace") {
        if (selectedWidget()) {
          e.preventDefault();
          removeSelectedWidget();
        }
        return;
      }
      if (e.key === "Escape" && selectedWidgetId) {
        selectWidget(null);
        return;
      }
      const w = selectedWidget();
      if (!w) return;
      const stepPx = e.shiftKey ? 10 : 1;
      const { innerW, innerH } = logicalStageDims();
      let dx = 0, dy = 0;
      if (e.key === "ArrowLeft") dx = -stepPx;
      else if (e.key === "ArrowRight") dx = stepPx;
      else if (e.key === "ArrowUp") dy = -stepPx;
      else if (e.key === "ArrowDown") dy = stepPx;
      else return;
      e.preventDefault();
      ensureWidgetPct(w);
      w.x_pct = Number(Math.max(0, Math.min(100 - w.w_pct, w.x_pct + (dx / innerW) * 100)).toFixed(3));
      w.y_pct = Number(Math.max(0, Math.min(100 - w.h_pct, w.y_pct + (dy / innerH) * 100)).toFixed(3));
      const node = document.querySelector(`.grid-widget[data-id="${CSS.escape(w.id)}"]`);
      if (node) { applyWidgetBox(node, w); updateWidgetPill(node, w); }
      syncWidgetToIframe(w);
      markDirty(false);
    });

    $("#btn-stage-prev-page")?.addEventListener("click", () => stepStagePage(-1));
    $("#btn-stage-next-page")?.addEventListener("click", () => stepStagePage(1));

    $("#btn-save").addEventListener("click", async () => {
      try {
        await saveConfig();
        if (viewMode === "edit") loadHtmlPreview();
      } catch (e) {
        showToast(e.message);
      }
    });
    $("#btn-render").addEventListener("click", () => triggerRender());

    // Unified Kindle & Dashboard Settings modal (sidebar tabs + auto-save on change)
    $("#set-contrast")?.addEventListener("input", (e) => {
      if ($("#set-contrast-val")) $("#set-contrast-val").textContent = parseFloat(e.target.value).toFixed(2);
    });
    $("#btn-detect-loc")?.addEventListener("click", () => {
      if (!navigator.geolocation) {
        showToast("Browser geolocation not available — use City Search below");
        return;
      }
      const btn = $("#btn-detect-loc");
      btn.disabled = true;
      btn.textContent = "Detecting…";
      navigator.geolocation.getCurrentPosition(
        async (pos) => {
          try {
            const lat = Number(pos.coords.latitude.toFixed(4));
            const lon = Number(pos.coords.longitude.toFixed(4));
            $("#set-loc-lat").value = lat;
            $("#set-loc-lon").value = lon;
            const rev = await apiFetch(`/reverse-geocode?lat=${lat}&lon=${lon}`);
            if (rev && rev.name) $("#set-loc-name").value = rev.name;
            showToast(`Detected: ${rev.name || `${lat}, ${lon}`}`);
            scheduleDevAutosave("location");
          } catch (err) {
            showToast(`Location detected, reverse-lookup failed: ${err.message}`);
            scheduleDevAutosave("location");
          } finally {
            btn.disabled = false;
            btn.textContent = "Detect My Location";
          }
        },
        (err) => {
          btn.disabled = false;
          btn.textContent = "Detect My Location";
          showToast(`Geolocation declined (${err.message}) — use City Search below`);
        },
        { timeout: 10000 }
      );
    });

    $("#btn-set-geo")?.addEventListener("click", async () => {
      const q = $("#set-geo-q").value.trim();
      if (q.length < 2) return;
      const box = $("#set-geo-res");
      box.textContent = "Searching…";
      try {
        const data = await apiFetch(`/geocode?q=${encodeURIComponent(q)}`);
        box.innerHTML = "";
        if (!data.results.length) {
          box.textContent = "No matching cities found.";
          return;
        }
        data.results.forEach((r) => {
          const b = document.createElement("button");
          b.type = "button";
          b.className = "geo-pick";
          b.textContent = `${r.name} (${r.latitude.toFixed(2)}, ${r.longitude.toFixed(2)})`;
          b.addEventListener("click", () => {
            $("#set-loc-name").value = r.name;
            $("#set-loc-lat").value = Number(r.latitude.toFixed(4));
            $("#set-loc-lon").value = Number(r.longitude.toFixed(4));
            if (r.timezone) {
              $("#set-tz").value = r.timezone;
              if ($("#set-tab-tz")) $("#set-tab-tz").value = r.timezone;
            }
            box.innerHTML = "";
            scheduleDevAutosave("location");
          });
          box.appendChild(b);
        });
      } catch (err) {
        box.textContent = `Search failed: ${err.message}`;
      }
    });

    let devSaveTimer = null;
    let devPillResetTimer = null;
    function setDevAutosavePill(state, text) {
      const pill = $("#dev-autosave-pill");
      if (!pill) return;
      pill.className = `dev-autosave-pill${state ? " " + state : ""}`;
      pill.textContent = text;
    }
    function scheduleDevAutosave(kind) {
      setDevAutosavePill("saving", "Saving…");
      clearTimeout(devSaveTimer);
      clearTimeout(devPillResetTimer);
      devSaveTimer = setTimeout(async () => {
        try {
          if (kind === "schedule") {
            config.schedule.interval_minutes = clampInt($("#set-interval").value, 1, 360);
            config.schedule.mode = $("#set-mode").value;
            config.schedule.timezone = $("#set-tz").value.trim() || "America/New_York";
            config.schedule.quiet_hours.enabled = $("#set-qh-enabled").checked;
            config.schedule.quiet_hours.start_hour = clampInt($("#set-qh-start").value, 0, 23);
            config.schedule.quiet_hours.end_hour = clampInt($("#set-qh-end").value, 0, 23);
            config.schedule.quiet_hours.interval_minutes = clampInt($("#set-qh-interval").value, 15, 360);
            config.schedule.quiet_hours.quiet_fl_intensity = clampInt($("#set-qh-fl").value, 0, 24);
            config.schedule.quiet_hours.frontlight_override = $("#set-qh-fl-override").checked;
            await saveConfig(true);
            renderInspector();
            if (viewMode === "edit") loadHtmlPreview(true);
            await refreshStatus();
          } else if (kind === "location") {
            config.location = {
              location_name: $("#set-loc-name").value.trim() || "Home",
              latitude: parseFloat($("#set-loc-lat").value) || 40.7128,
              longitude: parseFloat($("#set-loc-lon").value) || -74.006,
              units: $("#set-loc-units").value || "imperial",
            };
            config.schedule.timezone = $("#set-tz").value.trim() || config.schedule.timezone || "America/New_York";
            await saveConfig(true);
            renderInspector();
            if (viewMode === "edit") loadHtmlPreview(true);
            await refreshStatus();
          } else if (kind === "ha") {
            haEntityCache = null;
            config.home_assistant = {
              url: $("#set-ha-url").value.trim() || "http://homeassistant.local:8123",
              token: $("#set-ha-token").value.trim(),
              live_refresh_seconds: clampInt($("#set-ha-poll").value, 0, 3600),
            };
            await saveConfig(true);
            renderInspector();
            if (viewMode === "edit") loadHtmlPreview(true);
            await refreshStatus();
          } else if (kind === "hue") {
            const hue = ensureHueConfig();
            hue.live_refresh_seconds = clampInt($("#set-hue-poll").value, 0, 3600);
            await saveConfig(true);
            await refreshStatus();
          } else if (kind === "ai") {
            config.ai = {
              enabled: $("#set-ai-enabled").checked,
              provider: ($("#set-ai-provider") && $("#set-ai-provider").value) || "gemini",
              api_key: $("#set-ai-key").value.trim(),
              base_url: ($("#set-ai-base-url") && $("#set-ai-base-url").value.trim()) || "",
              text_model: $("#set-ai-text-model").value.trim() || "gemini-3.5-flash-lite",
              image_model: $("#set-ai-image-model").value || "svg-free-tier",
            };
            syncAiUiState();
            await saveConfig(true);
            renderInspector();
            await refreshAiDiagnostics();
            if (viewMode === "edit") loadHtmlPreview(false);
          } else if (kind === "display" || kind === "standby") {
            const dev = modalDeviceProfile();
            const newOrient = $("#set-orientation").value;
            const newScale = $("#set-eink-scale") ? Math.max(0.5, Math.min(3.0, parseFloat($("#set-eink-scale").value) || 1.0)) : 1.0;
            const newW = $("#set-eink-width") ? clampInt($("#set-eink-width").value, 320, 4096) : null;
            const newH = $("#set-eink-height") ? clampInt($("#set-eink-height").value, 320, 4096) : null;
            const newColor = $("#set-eink-color") ? Boolean($("#set-eink-color").checked) : null;
            if (dev && dev.kind === "eink") {
              dev.orientation = newOrient;
              dev.scale_factor = newScale;
              if (newW !== null) dev.width = newW;
              if (newH !== null) dev.height = newH;
              if (newColor !== null) dev.color_eink = newColor;
              if ($("#set-page-transition")) dev.page_transition = $("#set-page-transition").value || "sweep_lr";
            }
            if (!dev || dev.id === "default-eink") {
              config.display.orientation = newOrient;
              if (newW !== null) config.display.width = newW;
              if (newH !== null) config.display.height = newH;
            }
            config.display.kindle_fl_intensity = clampInt($("#set-fl").value, 0, 24);
            if ($("#set-theme")) {
              config.display.theme = $("#set-theme").value;
              config.pages.forEach((p) => { p.theme = null; });
            }
            const prevContrast = config.display.contrast;
            const prevDither = config.display.dither;
            config.display.contrast = parseFloat($("#set-contrast").value);
            config.display.padding_px = clampInt($("#set-pad").value, 0, 32);
            config.display.gap_px = clampInt($("#set-gap").value, 0, 24);
            config.display.dither = $("#set-dither").checked;
            config.display.fast_page_flip = $("#set-fast-page-flip").checked;
            config.display.clean_every_n_flips = clampInt($("#set-clean-flips").value, 0, 50);
            if ($("#set-page-transition")) {
              config.display.page_transition = $("#set-page-transition").value || "instant";
            }
            config.display.standby_page_id = $("#set-standby-page").value || "";
            config.display.standby_wake_on_tap = $("#set-standby-wake-tap").checked;
            if ($("#set-fl-timeout")) {
              config.display.fl_timeout_seconds = clampInt($("#set-fl-timeout").value, 0, 3600);
            }
            if ($("#set-fl-always-usb")) {
              config.display.fl_always_on_usb = $("#set-fl-always-usb").checked;
            }
            config.battery_save = {
              enabled: $("#set-bs-enabled").checked,
              low_threshold_percent: clampInt($("#set-bs-low-pct").value, 5, 80),
              hysteresis_percent: clampInt($("#set-bs-hyst").value, 1, 20),
              interval_minutes: clampInt($("#set-bs-interval").value, 15, 360),
              pause_live_updates: $("#set-bs-pause-live").checked,
              frontlight_override: $("#set-bs-fl-override").checked,
              low_fl_intensity: clampInt($("#set-bs-fl-level").value, 0, 24),
              critical_enabled: $("#set-bs-crit-enabled").checked,
              critical_threshold_percent: clampInt($("#set-bs-crit-pct").value, 3, 50),
              critical_wake_minutes: clampInt($("#set-bs-crit-wake").value, 15, 360),
            };
            await saveConfig(true);
            renderPagesLight();
            needsPngRender = true;
            renderCanvas();
            if (kind === "display" && (config.display.contrast !== prevContrast || config.display.dither !== prevDither)) {
              try {
                await apiFetch("/render", { method: "POST", body: JSON.stringify({}) });
                needsPngRender = false;
                if (viewMode === "png") renderCanvas();
              } catch {}
            }
            await refreshStatus();
            if (kind === "standby") await refreshDeviceStatus();
          } else if (kind === "touch") {
            config.gestures = {
              enabled: $("#gest-enabled").checked,
              hot_corner_tl: $("#gest-hc-tl").value,
              hot_corner_tr: $("#gest-hc-tr").value,
              hot_corner_bl: $("#gest-hc-bl").value,
              hot_corner_br: $("#gest-hc-br").value,
              swipe_left: "disabled",
              swipe_right: "disabled",
              swipe_down: "disabled",
              swipe_up: "disabled",
              long_press: $("#gest-long").value,
              power_double_press: $("#gest-power-double") ? $("#gest-power-double").value : "disabled",
              power_triple_press: $("#gest-power-triple") ? $("#gest-power-triple").value : "disabled",
              jump_page_targets: collectGesturePageTargets(),
              manual_hold_minutes: clampInt($("#gest-hold").value, -1, 1440),
              widget_scroll_enabled: $("#gest-scroll").checked,
              interactive_widgets: $("#gest-interactive").checked,
              show_hot_corner_indicators: $("#gest-hc-indicators").checked,
              hot_corner_icon_size_px: clampInt($("#gest-hc-size").value, 10, 32),
              hot_corner_inset_px: clampInt($("#gest-hc-inset").value, 4, 60),
              show_gesture_feedback: $("#gest-feedback").checked,
            };
            await saveConfig(true);
            renderTouchZonesOverlay();
            if (viewMode === "edit") loadHtmlPreview(true);
            await refreshStatus();
          } else if (kind === "tablet") {
            const dev = modalDeviceProfile();
            const orient = $("#set-tab-orient") ? $("#set-tab-orient").value : "landscape_cw";
            const rawW = clampInt($("#set-tab-width").value, 320, 4096);
            const rawH = clampInt($("#set-tab-height").value, 320, 4096);
            const isPort = orient === "portrait";
            const effW = isPort ? Math.min(rawW, rawH) : Math.max(rawW, rawH);
            const effH = isPort ? Math.max(rawW, rawH) : Math.min(rawW, rawH);
            const scale = $("#set-tab-scale") ? Math.max(0.5, Math.min(3.0, parseFloat($("#set-tab-scale").value) || 1.0)) : 1.0;
            const theme = $("#set-tab-theme").value || "ambient_dark";
            const pad = clampInt($("#set-tab-pad").value, 0, 64);
            const gap = clampInt($("#set-tab-gap").value, 0, 40);
            const idle = clampInt($("#set-tab-idle").value, 0, 3600);
            const einkWebview = $("#set-tab-eink-webview") ? Boolean($("#set-tab-eink-webview").checked) : false;
            if ($("#set-tab-width")) $("#set-tab-width").value = effW;
            if ($("#set-tab-height")) $("#set-tab-height").value = effH;
            if (dev && dev.kind === "tablet") {
              dev.orientation = orient;
              dev.width = effW;
              dev.height = effH;
              dev.scale_factor = scale;
              dev.theme = theme;
              dev.padding_px = pad;
              dev.gap_px = gap;
              dev.idle_return_seconds = idle;
              dev.eink_webview = einkWebview;
            }
            if (!dev || dev.id === "default-tablet") {
              if (!config.tablet_display) config.tablet_display = {};
              config.tablet_display.width = effW;
              config.tablet_display.height = effH;
              config.tablet_display.theme = theme;
              config.tablet_display.padding_px = pad;
              config.tablet_display.gap_px = gap;
              config.tablet_display.idle_return_seconds = idle;
            }
            await saveConfig(true);
            renderDevicesPane();
            syncDeviceUi();
            updateTabletSettingsSummary();
            applyOrientationClasses();
            renderPages();
            renderCanvas();
            renderInspector();
          } else if (kind === "ip") {
            config.display.kindle_ip = $("#set-kindle-ip").value.trim();
            await saveConfig(true);
            await refreshDeviceStatus();
          }
          setDevAutosavePill("saved", "Saved");
          devPillResetTimer = setTimeout(() => setDevAutosavePill("", "Auto-save on"), 2200);
        } catch (err) {
          setDevAutosavePill("", "Save failed");
          showToast(`Save failed: ${err.message}`);
        }
      }, 220);
    }

    $("#btn-device").addEventListener("click", () => openDeviceModal());
    if ($("#btn-add-device")) {
      $("#btn-add-device").addEventListener("click", async () => {
        const cat = await ensureHardwareCatalog();
        const clsId = $("#new-dev-class")?.value || "generic_tablet";
        const presetId = $("#new-dev-hw")?.value || "";
        const hw = cat.find((c) => c.id === (presetId || clsId)) || cat[0];
        if (!hw) return;
        const isTab = clsId === "generic_tablet" || clsId === "generic_android_eink";
        const isColorEink = clsId === "generic_color_eink" || clsId === "generic_android_eink";
        const isEinkWebview = clsId === "generic_android_eink";
        const orient = $("#new-dev-orient")?.value || (hw.width >= hw.height ? "landscape_cw" : "portrait");
        const rawW = clampInt($("#new-dev-w")?.value || hw.width, 320, 4096);
        const rawH = clampInt($("#new-dev-h")?.value || hw.height, 320, 4096);
        const isPort = orient === "portrait";
        const effW = isTab ? (isPort ? Math.min(rawW, rawH) : Math.max(rawW, rawH)) : rawW;
        const effH = isTab ? (isPort ? Math.max(rawW, rawH) : Math.min(rawW, rawH)) : rawH;
        const scale = Math.max(0.5, Math.min(3.0, parseFloat($("#new-dev-scale")?.value) || hw.scale_factor || 1.0));
        const name = ($("#new-dev-name")?.value || "").trim() || hw.name;
        const slug = ($("#new-dev-slug")?.value || "").trim().replace(/^\/+|\/+$/g, "").toLowerCase().replace(/[\s_]+/g, "-");
        const ip = ($("#new-dev-ip")?.value || "").trim();
        const pagesMode = $("#new-dev-pages-mode")?.value || "all";
        const id = `dev-${Math.random().toString(36).slice(2, 8)}`;

        let pageIds = [];
        if (pagesMode === "blank") {
          const newPid = `page-${Math.random().toString(36).slice(2, 8)}`;
          const blankPage = {
            id: newPid,
            name: `${name} Home`,
            enabled: true,
            schedule: { start_hour: 0, end_hour: 24 },
            widgets: [],
          };
          if (isTab) {
            if (!Array.isArray(config.tablet_pages)) config.tablet_pages = [];
            config.tablet_pages.push(blankPage);
          } else {
            if (!Array.isArray(config.pages)) config.pages = [];
            config.pages.push(blankPage);
          }
          pageIds = [newPid];
        } else if (pagesMode === "pick") {
          pageIds = Array.from(document.querySelectorAll("#new-dev-pages-pick [data-new-dev-pid]:checked"))
            .map((cb) => cb.getAttribute("data-new-dev-pid"))
            .filter(Boolean);
        }

        if (!Array.isArray(config.devices)) config.devices = [];
        config.devices.push({
          id,
          name,
          kind: isTab ? "tablet" : "eink",
          hardware_id: presetId || clsId,
          width: effW,
          height: effH,
          scale_factor: scale,
          orientation: orient,
          color_eink: isColorEink,
          eink_webview: isEinkWebview,
          ip_address: ip,
          url_slug: slug,
          theme: isTab ? (config.tablet_display?.theme || "ambient_dark") : (config.display?.theme || "auto"),
          page_transition: isTab ? "instant" : (config.display?.page_transition || "sweep_lr"),
          page_ids: pageIds,
          enabled: true,
        });
        try {
          await saveConfig(true);
        } catch (err) {
          config.devices = config.devices.filter((d) => d.id !== id);
          showToast(`Could not add device: ${err.message || err}`);
          return;
        }
        if ($("#new-dev-name")) $("#new-dev-name").value = "";
        if ($("#new-dev-slug")) $("#new-dev-slug").value = "";
        if ($("#new-dev-ip")) $("#new-dev-ip").value = "";
        if ($("#new-dev-hw")) $("#new-dev-hw").value = "";
        if ($("#new-dev-pages-mode")) $("#new-dev-pages-mode").value = "all";
        renderNewDevicePagePicker();
        renderDevicesPane();
        populateModalDeviceFields();
        renderDevicePicker();
        renderPages();
        renderInspector();
        showToast(`Added device "${name}"`);
      });
    }
    $("#btn-close-device").addEventListener("click", () => $("#device-dialog").close());
    $("#btn-dev-poll")?.addEventListener("click", () => refreshDeviceStatus());
    document.querySelectorAll(".dev-nav-btn[data-dev-tab]").forEach((btn) => {
      btn.addEventListener("click", () => selectDeviceTab(btn.dataset.devTab));
    });

    // Auto-save Schedule controls
    for (const sel of ["#set-interval", "#set-mode", "#set-qh-enabled", "#set-qh-start", "#set-qh-end", "#set-qh-interval", "#set-qh-fl", "#set-qh-fl-override"]) {
      const el = $(sel);
      if (el) el.addEventListener("change", () => scheduleDevAutosave("schedule"));
    }
    // Auto-save Location & Timezone controls
    for (const sel of ["#set-loc-name", "#set-loc-units", "#set-loc-lat", "#set-loc-lon", "#set-tz"]) {
      const el = $(sel);
      if (el) el.addEventListener("change", () => scheduleDevAutosave("location"));
    }
    // Auto-save Home Assistant controls & Test Connection
    for (const sel of ["#set-ha-url", "#set-ha-token", "#set-ha-poll"]) {
      const el = $(sel);
      if (el) el.addEventListener("change", () => scheduleDevAutosave("ha"));
    }
    if ($("#set-ai-provider")) {
      $("#set-ai-provider").addEventListener("change", () => {
        if (window.__clereSyncAiProvider) {
          window.__clereSyncAiProvider($("#set-ai-provider").value, null, null);
        }
        scheduleDevAutosave("ai");
      });
    }
    for (const sel of ["#set-ai-enabled", "#set-ai-key", "#set-ai-base-url", "#set-ai-text-model", "#set-ai-image-model"]) {
      const el = $(sel);
      if (el) el.addEventListener("change", () => scheduleDevAutosave("ai"));
    }

    // Backup & Restore controls
    if ($("#backup-export-fmt")) $("#backup-export-fmt").addEventListener("change", syncBackupExportControls);
    if ($("#backup-scrub-secrets")) $("#backup-scrub-secrets").addEventListener("change", syncBackupExportControls);
    if ($("#backup-encrypt-toggle")) $("#backup-encrypt-toggle").addEventListener("change", syncBackupExportControls);
    if ($("#backup-res-photos")) $("#backup-res-photos").addEventListener("change", syncBackupRestoreMediaToggle);
    if ($("#backup-res-videos")) $("#backup-res-videos").addEventListener("change", syncBackupRestoreMediaToggle);

    if ($("#btn-backup-export")) {
      $("#btn-backup-export").addEventListener("click", async () => {
        const btn = $("#btn-backup-export");
        const statusEl = $("#backup-export-status");
        const fmt = $("#backup-export-fmt")?.value || "zip";
        const includePhotos = !!$("#backup-inc-photos")?.checked;
        const includeVideos = !!$("#backup-inc-videos")?.checked;
        const scrubSecrets = !!$("#backup-scrub-secrets")?.checked;
        const useEnc = !scrubSecrets && !!$("#backup-encrypt-toggle")?.checked;
        let passphrase = null;
        if (useEnc) {
          const p1 = ($("#backup-enc-pass")?.value || "").trim();
          const p2 = ($("#backup-enc-pass2")?.value || "").trim();
          if (!p1) {
            showToast("Enter a passphrase to encrypt the backup", true);
            return;
          }
          if (p1 !== p2) {
            showToast("Passphrases do not match", true);
            return;
          }
          passphrase = p1;
        }
        btn.disabled = true;
        if (statusEl) statusEl.textContent = "Building backup archive…";
        try {
          const res = await fetch(`${API_BASE}/backup/export`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
              format: fmt,
              include_photos: includePhotos,
              include_videos: includeVideos,
              scrub_secrets: scrubSecrets,
              passphrase,
            }),
          });
          if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            const msg = typeof err.detail === "string" ? err.detail : (err.detail?.message || `Export failed (${res.status})`);
            throw new Error(msg);
          }
          const blob = await res.blob();
          const cd = res.headers.get("Content-Disposition") || "";
          const m = cd.match(/filename="([^"]+)"/);
          const filename = m ? m[1] : (fmt === "json" ? "clere-config.json" : "clere-backup.zip");
          const url = URL.createObjectURL(blob);
          const a = document.createElement("a");
          a.href = url;
          a.download = filename;
          a.click();
          setTimeout(() => URL.revokeObjectURL(url), 1500);
          if (statusEl) statusEl.textContent = `Downloaded ${filename} (${formatBytesShort(blob.size)})`;
          if ($("#backup-enc-pass")) $("#backup-enc-pass").value = "";
          if ($("#backup-enc-pass2")) $("#backup-enc-pass2").value = "";
          showToast(`Exported ${filename}`);
        } catch (err) {
          if (statusEl) statusEl.textContent = "";
          showToast(`Backup export failed: ${err.message}`, true);
        } finally {
          btn.disabled = false;
        }
      });
    }

    if ($("#btn-backup-choose") && $("#inp-backup-file")) {
      $("#btn-backup-choose").addEventListener("click", () => $("#inp-backup-file").click());
      $("#inp-backup-file").addEventListener("change", async (ev) => {
        const file = ev.target.files?.[0];
        if (!file) return;
        pendingBackupFile = file;
        pendingBackupPassphrase = "";
        if ($("#backup-file-name")) $("#backup-file-name").textContent = `${file.name} (${formatBytesShort(file.size)})`;
        await inspectSelectedBackup(file, "");
      });
    }

    if ($("#btn-backup-unlock")) {
      $("#btn-backup-unlock").addEventListener("click", async () => {
        if (!pendingBackupFile) return;
        const pass = ($("#backup-restore-pass")?.value || "").trim();
        await inspectSelectedBackup(pendingBackupFile, pass);
      });
    }

    if ($("#btn-backup-cancel")) {
      $("#btn-backup-cancel").addEventListener("click", () => resetBackupRestoreUi(false));
    }

    if ($("#btn-backup-apply")) {
      $("#btn-backup-apply").addEventListener("click", async () => {
        if (!pendingBackupFile) return;
        const restoreConfig = !!$("#backup-res-config")?.checked;
        const restorePhotos = !$("#backup-res-photos-row")?.classList.contains("hidden") && !!$("#backup-res-photos")?.checked;
        const restoreVideos = !$("#backup-res-videos-row")?.classList.contains("hidden") && !!$("#backup-res-videos")?.checked;
        const replaceMedia = !!$("#backup-res-replace")?.checked;
        if (!restoreConfig && !restorePhotos && !restoreVideos) {
          showToast("Select at least one section to restore", true);
          return;
        }
        const btn = $("#btn-backup-apply");
        btn.disabled = true;
        try {
          const form = new FormData();
          form.append("file", pendingBackupFile);
          if (pendingBackupPassphrase) form.append("passphrase", pendingBackupPassphrase);
          form.append("restore_config", restoreConfig ? "true" : "false");
          form.append("restore_photos", restorePhotos ? "true" : "false");
          form.append("restore_videos", restoreVideos ? "true" : "false");
          form.append("replace_media", replaceMedia ? "true" : "false");

          const res = await fetch(`${API_BASE}/backup/restore`, { method: "POST", body: form });
          const data = await res.json().catch(() => ({}));
          if (!res.ok) {
            const detail = data.detail || {};
            throw new Error(typeof detail === "string" ? detail : (detail.message || `Restore failed (${res.status})`));
          }
          resetBackupRestoreUi(true);
          const resultEl = $("#backup-restore-result");
          if (resultEl) {
            const parts = [];
            if (data.restored_config) parts.push("configuration");
            if (data.restored_photos) parts.push(`${data.restored_photos} photo(s)`);
            if (data.restored_videos) parts.push(`${data.restored_videos} video(s)`);
            const summaryNotices = [
              {
                level: "success",
                code: "restore_ok",
                message: `Restored ${parts.join(", ") || "backup"}.${data.pre_restore_snapshot ? ` Safety snapshot saved (${data.pre_restore_snapshot}).` : ""}`,
              },
              ...(data.notices || []),
            ];
            renderBackupNotices(resultEl, summaryNotices, true);
            resultEl.classList.remove("hidden");
          }
          await loadAll();
          await refreshBackupPane();
          showToast("Backup restored successfully");
        } catch (err) {
          showToast(`Restore failed: ${err.message}`, true);
        } finally {
          btn.disabled = false;
        }
      });
    }
    if ($("#btn-refresh-ai-models")) {
      $("#btn-refresh-ai-models").addEventListener("click", async () => {
        const btn = $("#btn-refresh-ai-models");
        const statusEl = $("#ai-test-status");
        const prov = ($("#set-ai-provider") && $("#set-ai-provider").value) || "gemini";
        btn.disabled = true;
        statusEl.textContent = "Fetching live model list…";
        try {
          const res = await apiFetch("/ai/models", {
            method: "POST",
            body: JSON.stringify({
              provider: prov,
              api_key: $("#set-ai-key").value.trim(),
              base_url: ($("#set-ai-base-url") && $("#set-ai-base-url").value.trim()) || "",
            }),
          });
          if (res.ok && Array.isArray(res.models) && res.models.length) {
            if (window.__clereSyncAiProvider) {
              window.__clereSyncAiProvider(prov, $("#set-ai-text-model").value.trim(), $("#set-ai-image-model").value, res.models);
            }
            statusEl.textContent = `Loaded ${res.models.length} live models`;
            statusEl.style.color = "#16a34a";
            showToast(`Loaded ${res.models.length} models from provider`);
          } else {
            statusEl.textContent = res.error || "No models returned";
            statusEl.style.color = "var(--danger)";
          }
        } catch (err) {
          statusEl.textContent = `Error: ${err.message}`;
          statusEl.style.color = "var(--danger)";
        } finally {
          btn.disabled = false;
        }
      });
    }
    if ($("#btn-test-ai")) {
      $("#btn-test-ai").addEventListener("click", async () => {
        const statusEl = $("#ai-test-status");
        const btn = $("#btn-test-ai");
        const prov = ($("#set-ai-provider") && $("#set-ai-provider").value) || "gemini";
        const provLabel = prov === "anthropic" ? "Claude" : prov === "openai" ? "OpenAI" : prov === "openai_compatible" ? "Endpoint" : "Gemini";
        btn.disabled = true;
        statusEl.textContent = `Testing ${provLabel} API…`;
        try {
          const res = await apiFetch("/ai/test", {
            method: "POST",
            body: JSON.stringify({
              provider: prov,
              api_key: $("#set-ai-key").value.trim(),
              base_url: ($("#set-ai-base-url") && $("#set-ai-base-url").value.trim()) || "",
              text_model: $("#set-ai-text-model").value.trim(),
            }),
          });
          if (res.ok) {
            statusEl.textContent = `Connected (${res.latency_ms}ms · ${res.model})`;
            statusEl.style.color = "#16a34a";
            showToast(`${provLabel} API key verified!`);
          } else {
            statusEl.textContent = res.error || "Connection failed";
            statusEl.style.color = "var(--danger)";
            showToast(res.error || `${provLabel} test failed`);
          }
          await refreshAiDiagnostics();
        } catch (err) {
          statusEl.textContent = err.message;
          statusEl.style.color = "var(--danger)";
        } finally {
          btn.disabled = false;
        }
      });
    }
    $("#btn-test-ha").addEventListener("click", async () => {
      const st = $("#ha-test-status");
      const btn = $("#btn-test-ha");
      st.textContent = "Testing connection…";
      btn.disabled = true;
      try {
        const res = await apiFetch("/ha/test", {
          method: "POST",
          body: JSON.stringify({
            url: $("#set-ha-url").value.trim() || "http://homeassistant.local:8123",
            token: $("#set-ha-token").value.trim(),
          }),
        });
        st.textContent = res.ok
          ? `Connected · ${res.total} entities available`
          : (res.error || "Connection failed");
      } catch (err) {
        st.textContent = `Error: ${err.message}`;
      } finally {
        btn.disabled = false;
      }
    });

    // Home Assistant Entity Picker Modal events
    $("#btn-close-ha-picker").addEventListener("click", () => $("#ha-picker-dialog").close());
    $("#btn-ha-pick-cancel").addEventListener("click", () => $("#ha-picker-dialog").close());
    $("#btn-ha-pick-refresh").addEventListener("click", () => loadHaEntitiesForPicker(true));
    $("#ha-pick-search").addEventListener("input", () => renderHaPickerList());
    $("#ha-pick-ctrl").addEventListener("change", () => renderHaPickerList());
    document.querySelectorAll("#ha-pick-pills .ha-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        haPickerDomain = btn.dataset.haDom || "all";
        document.querySelectorAll("#ha-pick-pills .ha-pill").forEach((b) => {
          b.classList.toggle("active", b === btn);
        });
        renderHaPickerList();
      });
    });
    $("#btn-ha-man-add").addEventListener("click", () => {
      const eid = $("#ha-man-eid").value.trim();
      const lbl = $("#ha-man-lbl").value.trim() || eid;
      if (!eid) return;
      haPickerSelected.set(eid, { label: lbl, entity_id: eid });
      $("#ha-man-lbl").value = "";
      $("#ha-man-eid").value = "";
      updateHaPickerCount();
      renderHaPickerList();
      showToast(`Added ${eid}`);
    });
    $("#btn-ha-pick-done").addEventListener("click", () => {
      if (haPickerTargetWidget) {
        haPickerTargetWidget.settings.entities = Array.from(haPickerSelected.values());
        markDirty(true, true);
        renderInspector();
      }
      $("#ha-picker-dialog").close();
    });

    // Philips Hue Bridge pairing & Resource Picker events
    if ($("#btn-hue-pair")) $("#btn-hue-pair").addEventListener("click", () => startHuePairing());
    if ($("#btn-hue-pair-cancel")) $("#btn-hue-pair-cancel").addEventListener("click", () => cancelHuePairing());
    if ($("#set-hue-poll")) $("#set-hue-poll").addEventListener("change", () => scheduleDevAutosave("hue"));
    if ($("#btn-hue-man-add")) {
      $("#btn-hue-man-add").addEventListener("click", async () => {
        const ip = ($("#hue-man-ip")?.value || "").trim();
        const key = ($("#hue-man-key")?.value || "").trim();
        const nm = ($("#hue-man-name")?.value || "").trim() || "Hue Bridge";
        if (!ip || !key) {
          showToast("Enter both Bridge IP and Application Key.", true);
          return;
        }
        const hue = ensureHueConfig();
        hue.bridges.push({ id: uid("hue"), name: nm, ip, app_key: key, bridge_id: "", enabled: true });
        hueResourceCache = null;
        $("#hue-man-ip").value = "";
        $("#hue-man-key").value = "";
        $("#hue-man-name").value = "";
        renderHueBridges();
        await saveConfig(true);
        renderInspector();
        showToast(`Added ${nm}`);
      });
    }
    if ($("#btn-close-hue-picker")) $("#btn-close-hue-picker").addEventListener("click", () => $("#hue-picker-dialog").close());
    if ($("#btn-hue-pick-cancel")) $("#btn-hue-pick-cancel").addEventListener("click", () => $("#hue-picker-dialog").close());
    if ($("#btn-hue-pick-refresh")) $("#btn-hue-pick-refresh").addEventListener("click", () => loadHueResourcesForPicker(true));
    if ($("#hue-pick-search")) $("#hue-pick-search").addEventListener("input", () => renderHuePickerList());
    if ($("#hue-pick-bridge")) $("#hue-pick-bridge").addEventListener("change", () => renderHuePickerList());
    document.querySelectorAll("#hue-pick-pills .ha-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        huePickerCategory = btn.dataset.hueCat || "all";
        document.querySelectorAll("#hue-pick-pills .ha-pill").forEach((b) => {
          b.classList.toggle("active", b === btn);
        });
        renderHuePickerList();
      });
    });
    if ($("#btn-hue-pick-done")) {
      $("#btn-hue-pick-done").addEventListener("click", () => {
        if (huePickerTargetWidget) {
          huePickerTargetWidget.settings.items = Array.from(huePickerSelected.values());
          markDirty(true, true);
          renderInspector();
        }
        $("#hue-picker-dialog").close();
      });
    }

    $("#btn-dev-save-ip")?.addEventListener("click", () => scheduleDevAutosave("ip"));
    $("#set-kindle-ip")?.addEventListener("change", () => scheduleDevAutosave("ip"));
    $("#btn-dev-start")?.addEventListener("click", () => runDeviceAction("start"));
    $("#btn-dev-stop")?.addEventListener("click", () => runDeviceAction("stop"));
    $("#btn-dev-clean")?.addEventListener("click", () => runDeviceAction("deep_clean"));
    $("#btn-dev-reboot")?.addEventListener("click", () => runDeviceAction("reboot"));
    $("#btn-dev-standby-toggle")?.addEventListener("click", () => runDeviceAction("standby_toggle"));
    $("#btn-dev-bs-toggle")?.addEventListener("click", async () => {
      const btn = $("#btn-dev-bs-toggle");
      const enable = btn.textContent.trim().startsWith("Enable");
      btn.disabled = true;
      try {
        await apiFetch("/device/battery-save", {
          method: "POST",
          body: JSON.stringify({ enabled: enable }),
        });
        showToast(enable ? "Battery Save Mode enabled" : "Battery Save Mode disabled");
        await refreshDeviceStatus();
        await refreshStatus();
      } catch (err) {
        showToast(`Battery Save toggle failed: ${err.message}`, true);
      } finally {
        btn.disabled = false;
      }
    });
    $("#btn-dev-push-page")?.addEventListener("click", () => {
      const pid = $("#dev-page-select")?.value;
      runDeviceAction("refresh", null, pid);
    });
    $("#dev-fl-slider")?.addEventListener("input", (e) => {
      if ($("#dev-fl-val")) $("#dev-fl-val").textContent = e.target.value;
    });
    $("#btn-dev-fl")?.addEventListener("click", () => {
      runDeviceAction("frontlight", clampInt($("#dev-fl-slider")?.value, 0, 24));
    });
    $("#dev-autostart")?.addEventListener("change", (e) => {
      runDeviceAction(e.target.checked ? "autostart_on" : "autostart_off");
    });
    $("#btn-dev-logs")?.addEventListener("click", () => loadDeviceLogs());

    // In-modal device switcher (lets user configure any E-Ink or Tablet device without closing Settings)
    const modalPicker = $("#dev-modal-picker");
    if (modalPicker) {
      modalPicker.addEventListener("change", () => {
        modalDeviceId = modalPicker.value;
        populateModalDeviceFields();
        syncDeviceModalScope();
        const curActiveBtn = document.querySelector(".dev-nav-btn.active");
        const curTab = curActiveBtn ? curActiveBtn.dataset.devTab : null;
        selectDeviceTab(curTab);
        const dev = modalDeviceProfile();
        if (dev && dev.kind === "eink") refreshDeviceStatus();
      });
    }

    // Auto-save Tablet Kiosk controls
    for (const sel of [
      "#set-tab-orient", "#set-tab-scale", "#set-tab-width", "#set-tab-height",
      "#set-tab-theme", "#set-tab-pad", "#set-tab-gap", "#set-tab-idle",
      "#set-tab-eink-webview",
    ]) {
      const el = $(sel);
      if (el) el.addEventListener("change", () => scheduleDevAutosave("tablet"));
    }
    // Auto-save Display & Orientation controls
    for (const sel of ["#set-orientation", "#set-eink-scale", "#set-eink-width", "#set-eink-height", "#set-eink-color", "#set-fl", "#set-theme", "#set-contrast", "#set-pad", "#set-gap", "#set-dither", "#set-fast-page-flip", "#set-clean-flips", "#set-page-transition"]) {
      const el = $(sel);
      if (el) el.addEventListener("change", () => scheduleDevAutosave("display"));
    }
    // Auto-save Power & Standby controls
    for (const sel of [
      "#set-standby-page", "#set-standby-wake-tap",
      "#set-fl-timeout", "#set-fl-always-usb",
      "#set-bs-enabled", "#set-bs-low-pct", "#set-bs-hyst", "#set-bs-interval",
      "#set-bs-pause-live", "#set-bs-fl-override", "#set-bs-fl-level",
      "#set-bs-crit-enabled", "#set-bs-crit-pct", "#set-bs-crit-wake",
    ]) {
      const el = $(sel);
      if (!el) continue;
      el.addEventListener("change", () => scheduleDevAutosave("standby"));
      if (el.tagName === "INPUT" && el.type === "number") {
        el.addEventListener("input", () => scheduleDevAutosave("standby"));
      }
    }

    // Populate Touch Gesture dropdowns & bind auto-save
    document.querySelectorAll(".gest-select").forEach((sel) => {
      sel.innerHTML = GESTURE_ACTIONS.map(([val, lbl]) =>
        `<option value="${val}">${escapeHtml(lbl)}</option>`
      ).join("");
      sel.addEventListener("change", () => syncGestureTargetVisibility());
    });
    document.querySelectorAll(".gest-page-target").forEach((sel) => {
      sel.addEventListener("change", () => scheduleDevAutosave("touch"));
    });
    for (const sel of [
      "#gest-enabled", "#gest-hc-tl", "#gest-hc-tr", "#gest-hc-bl", "#gest-hc-br",
      "#gest-long", "#gest-power-double", "#gest-power-triple", "#gest-hold", "#gest-scroll", "#gest-interactive",
      "#gest-hc-indicators", "#gest-hc-size", "#gest-hc-inset", "#gest-feedback",
    ]) {
      const el = $(sel);
      if (el) el.addEventListener("change", () => scheduleDevAutosave("touch"));
    }

    $("#btn-add-page").addEventListener("click", () => {
      $("#template-dialog").showModal();
    });
    $("#btn-close-template").addEventListener("click", () => $("#template-dialog").close());
    const importPageInp = $("#inp-import-page");
    if (importPageInp) {
      importPageInp.addEventListener("change", async (ev) => {
        const file = ev.target.files && ev.target.files[0];
        if (!file) return;
        try {
          const parsed = JSON.parse(await file.text());
          const rawPage = parsed && parsed.page ? parsed.page : parsed;
          if (!rawPage || !Array.isArray(rawPage.widgets)) {
            throw new Error("Invalid page JSON format");
          }
          const imported = structuredClone(rawPage);
          imported.id = uid("page");
          imported.name = String(imported.name || "Imported Page").slice(0, 60);
          imported.widgets.forEach((w) => { w.id = uid("w"); });
          currentPages().push(imported);
          const curDev = activeDeviceProfile();
          if (curDev && Array.isArray(curDev.page_ids) && curDev.page_ids.length > 0) {
            curDev.page_ids.push(imported.id);
          }
          activePageId = imported.id;
          saveUiPrefs({ activePageId });
          selectedWidgetId = null;
          $("#template-dialog").close();
          renderDevicePicker();
          renderPages();
          renderGridOverlay();
          renderInspector();
          await saveConfig(true);
          renderCanvas();
          showToast(`Imported "${imported.name}"`);
        } catch (err) {
          showToast(`Import failed: ${err.message}`);
        } finally {
          importPageInp.value = "";
        }
      });
    }
    document.querySelectorAll(".template-card").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const page = createPageFromTemplate(btn.dataset.tpl);
        if (activeDevice === "kindle") {
          ensurePageStatusBar(page).enabled = true;
        }
        currentPages().push(page);
        const curDev = activeDeviceProfile();
        if (curDev && Array.isArray(curDev.page_ids) && curDev.page_ids.length > 0) {
          curDev.page_ids.push(page.id);
        }
        activePageId = page.id;
        saveUiPrefs({ activePageId });
        selectedWidgetId = null;
        $("#template-dialog").close();
        renderDevicePicker();
        renderPages();
        renderGridOverlay();
        renderInspector();
        // Save before loading HTML preview so the backend knows the new page ID (zero 404s)
        await saveConfig(true);
        renderCanvas();
      });
    });

    let draggingPaletteType = null;
    let dropGhostEl = null;

    const clearPaletteDropUI = () => {
      if (dropGhostEl) { dropGhostEl.remove(); dropGhostEl = null; }
      document.querySelectorAll(".grid-widget.drop-replace-target").forEach((n) => n.classList.remove("drop-replace-target"));
      applyCanvasInset(null);
    };

    document.querySelectorAll(".palette-btn").forEach((btn) => {
      btn.addEventListener("dragstart", (e) => {
        if (btn.dataset.aiOnly === "1" && !isAiReady()) {
          e.preventDefault();
          return;
        }
        draggingPaletteType = btn.dataset.add;
        e.dataTransfer.setData("text/plain", draggingPaletteType);
        e.dataTransfer.effectAllowed = "copy";
      });
      btn.addEventListener("dragend", () => {
        draggingPaletteType = null;
        clearPaletteDropUI();
      });
      btn.addEventListener("click", () => {
        if (btn.dataset.aiOnly === "1" && !isAiReady()) {
          openDeviceModal("ai");
          showToast("Add your Gemini API key in Kindle & Settings → AI to enable AI widgets");
          return;
        }
        const page = activePage();
        if (!page) return;
        if (btn.dataset.add === "status_bar") {
          const existingSb = page.widgets.find((item) => item.type === "status_bar");
          if (existingSb) {
            selectedWidgetId = existingSb.id;
            renderGridOverlay();
            renderInspector();
            showToast("Status Bar already on this page");
            return;
          }
          const w = defaultWidget("status_bar");
          ensureWidgetPct(w);
          page.widgets.push(w);
          selectedWidgetId = w.id;
          renderPages();
          renderGridOverlay();
          renderInspector();
          markDirty(true, true);
          return;
        }
        const w = defaultWidget(btn.dataset.add);
        const wp = (w.w / COLS) * 100;
        const hp = (w.h / ROWS) * 100;
        const maxBottomPct = page.widgets.reduce((acc, item) => {
          ensureWidgetPct(item);
          return Math.max(acc, item.y_pct + item.h_pct);
        }, 0);
        w.x_pct = 0;
        w.y_pct = Number(Math.max(0, Math.min(100 - hp, maxBottomPct)).toFixed(2));
        w.w_pct = Number(wp.toFixed(2));
        w.h_pct = Number(hp.toFixed(2));
        w.z_index = page.widgets.reduce((m, item) => Math.max(m, item.z_index ?? 1), 0) + 1;
        page.widgets.push(w);
        selectedWidgetId = w.id;
        renderPages();
        renderGridOverlay();
        renderInspector();
        markDirty(true, true);
      });
    });

    const gridCanvas = $("#grid-canvas");
    gridCanvas.addEventListener("dragover", (e) => {
      if (!draggingPaletteType || viewMode !== "edit") return;
      e.preventDefault();
      e.dataTransfer.dropEffect = "copy";

      // Status Bar never replaces existing widgets; preview Top or Bottom flush dock + live room reservation
      if (draggingPaletteType === "status_bar") {
        document.querySelectorAll(".grid-widget.drop-replace-target").forEach((n) => n.classList.remove("drop-replace-target"));
        clearSnapGuides();
        const screenRect = $("#kindle-screen").getBoundingClientRect();
        const pos = ((e.clientY - screenRect.top) / screenRect.height) >= 0.5 ? "bottom" : "top";
        const { pad, padTop, padBottom, scale } = applyCanvasInset(pos);
        if (!dropGhostEl) {
          dropGhostEl = document.createElement("div");
          dropGhostEl.className = "palette-drop-ghost";
          gridCanvas.appendChild(dropGhostEl);
        }
        dropGhostEl.textContent = pos === "bottom" ? "Dock Status Bar at Bottom" : "Dock Status Bar at Top";
        dropGhostEl.style.left = `${(-pad * scale).toFixed(1)}px`;
        dropGhostEl.style.width = `calc(100% + ${(2 * pad * scale).toFixed(1)}px)`;
        dropGhostEl.style.height = `${(46 * scale).toFixed(1)}px`;
        if (pos === "bottom") {
          dropGhostEl.style.top = "auto";
          dropGhostEl.style.bottom = `${(-padBottom * scale).toFixed(1)}px`;
        } else {
          dropGhostEl.style.bottom = "auto";
          dropGhostEl.style.top = `${(-padTop * scale).toFixed(1)}px`;
        }
        return;
      }

      const targetNode = e.target.closest(".grid-widget");
      document.querySelectorAll(".grid-widget.drop-replace-target").forEach((n) => {
        if (n !== targetNode) n.classList.remove("drop-replace-target");
      });
      if (targetNode) {
        targetNode.classList.add("drop-replace-target");
        if (dropGhostEl) { dropGhostEl.remove(); dropGhostEl = null; }
        return;
      }
      const rect = gridCanvas.getBoundingClientRect();
      const tpl = defaultWidget(draggingPaletteType);
      const wp = (tpl.w / COLS) * 100;
      const hp = (tpl.h / ROWS) * 100;
      const cxPct = ((e.clientX - rect.left) / rect.width) * 100;
      const cyPct = ((e.clientY - rect.top) / rect.height) * 100;
      let xp = Math.max(0, Math.min(100 - wp, cxPct - wp / 2));
      let yp = Math.max(0, Math.min(100 - hp, cyPct - hp / 2));
      if ($("#toggle-snap") && $("#toggle-snap").checked && !e.shiftKey) {
        const targets = collectSnapTargets(null);
        const sn = snapMove(xp, yp, wp, hp, targets, (11 / rect.width) * 100, (11 / rect.height) * 100);
        xp = sn.x;
        yp = sn.y;
        renderSnapGuides(sn.vLines, sn.hLines);
      } else {
        clearSnapGuides();
      }
      if (!dropGhostEl) {
        dropGhostEl = document.createElement("div");
        dropGhostEl.className = "palette-drop-ghost";
        dropGhostEl.textContent = defaultTitle(draggingPaletteType);
        gridCanvas.appendChild(dropGhostEl);
      }
      dropGhostEl.style.left = `${xp.toFixed(2)}%`;
      dropGhostEl.style.top = `${yp.toFixed(2)}%`;
      dropGhostEl.style.width = `${wp.toFixed(2)}%`;
      dropGhostEl.style.height = `${hp.toFixed(2)}%`;
    });

    gridCanvas.addEventListener("dragleave", (e) => {
      if (!gridCanvas.contains(e.relatedTarget)) { clearPaletteDropUI(); clearSnapGuides(); }
    });

    gridCanvas.addEventListener("drop", (e) => {
      e.preventDefault();
      const wType = draggingPaletteType || e.dataTransfer.getData("text/plain");
      clearPaletteDropUI();
      clearSnapGuides();
      draggingPaletteType = null;
      const page = activePage();
      if (!page || !wType) return;

      // Status Bar: never replace existing widgets; dock at Top or Bottom based on drop half
      if (wType === "status_bar") {
        const screenRect = $("#kindle-screen").getBoundingClientRect();
        const pos = ((e.clientY - screenRect.top) / screenRect.height) >= 0.5 ? "bottom" : "top";
        const existingSb = page.widgets.find((item) => item.type === "status_bar");
        if (existingSb) {
          existingSb.settings = existingSb.settings || {};
          existingSb.settings.position = pos;
          ensureWidgetPct(existingSb);
          selectedWidgetId = existingSb.id;
        } else {
          const w = defaultWidget("status_bar");
          w.settings.position = pos;
          ensureWidgetPct(w);
          page.widgets.push(w);
          selectedWidgetId = w.id;
        }
        renderPages();
        renderGridOverlay();
        renderInspector();
        markDirty(true, true);
        showToast(`Status Bar docked at ${pos === "bottom" ? "Bottom" : "Top"}`);
        return;
      }

      const targetNode = e.target.closest(".grid-widget");
      if (targetNode) {
        const existing = page.widgets.find((item) => item.id === targetNode.dataset.id);
        if (existing) {
          replaceWidgetInPlace(existing, wType);
          return;
        }
      }

      const rect = gridCanvas.getBoundingClientRect();
      const w = defaultWidget(wType);
      const wp = (w.w / COLS) * 100;
      const hp = (w.h / ROWS) * 100;
      const cxPct = ((e.clientX - rect.left) / rect.width) * 100;
      const cyPct = ((e.clientY - rect.top) / rect.height) * 100;
      let xp = Math.max(0, Math.min(100 - wp, cxPct - wp / 2));
      let yp = Math.max(0, Math.min(100 - hp, cyPct - hp / 2));
      if ($("#toggle-snap") && $("#toggle-snap").checked && !e.shiftKey) {
        const targets = collectSnapTargets(null);
        const sn = snapMove(xp, yp, wp, hp, targets, (11 / rect.width) * 100, (11 / rect.height) * 100);
        xp = sn.x;
        yp = sn.y;
      }
      w.x_pct = Number(xp.toFixed(2));
      w.y_pct = Number(yp.toFixed(2));
      w.w_pct = Number(wp.toFixed(2));
      w.h_pct = Number(hp.toFixed(2));
      w.z_index = page.widgets.reduce((m, item) => Math.max(m, item.z_index ?? 1), 0) + 1;
      page.widgets.push(w);
      selectedWidgetId = w.id;
      renderPages();
      renderGridOverlay();
      renderInspector();
      markDirty(true, true);
      showToast(`Added ${defaultTitle(wType)}`);
    });

    if (window.ResizeObserver && $(".stage")) {
      const ro = new ResizeObserver(() => updateStageScale());
      ro.observe($(".stage"));
    } else {
      window.addEventListener("resize", () => updateStageScale());
    }

    // Designer Kindle Tap Emulation (hold Option/Alt or toggle Interact)
    const toggleInteract = $("#toggle-interact");
    if (toggleInteract) {
      toggleInteract.addEventListener("change", () => {
        interactPinned = toggleInteract.checked;
        updateInteractUi();
        if (interactPinned) {
          showToast("Interact mode on — click anywhere on the Kindle to emulate taps");
        }
      });
    }

    window.addEventListener("keydown", (e) => {
      if (e.key === "Alt" && !altHeld) {
        altHeld = true;
        updateInteractUi();
      } else if (e.key === "Escape" && previewOverlayActive) {
        e.preventDefault();
        clearPreviewOverlay().then(() => loadHtmlPreview(false));
      }
    });
    window.addEventListener("keyup", (e) => {
      if (e.key === "Alt" && altHeld) {
        altHeld = false;
        updateInteractUi();
      }
    });
    window.addEventListener("blur", () => {
      if (altHeld) {
        altHeld = false;
        updateInteractUi();
      }
    });

    const tapLayer = $("#tap-capture-layer");
    if (tapLayer) {
      tapLayer.addEventListener("click", async (e) => {
        if (viewMode !== "edit") return;
        const page = activePage();
        if (!page) return;
        const rect = tapLayer.getBoundingClientRect();
        const relX = e.clientX - rect.left;
        const relY = e.clientY - rect.top;
        const isLand = config.display.orientation === "landscape_cw" || config.display.orientation === "landscape_ccw";
        const logicalW = isLand ? (config.display.height || 1024) : (config.display.width || 758);
        const logicalH = isLand ? (config.display.width || 758) : (config.display.height || 1024);
        const lx = Math.max(0, Math.round((relX / Math.max(1, rect.width)) * logicalW));
        const ly = Math.max(0, Math.round((relY / Math.max(1, rect.height)) * logicalH));

        // Collect live DOM todo-row hitboxes from the preview iframe so Interact mode matches rendered scaling 1:1
        let todoHitboxes = null;
        try {
          const iframe = $("#html-preview");
          const idoc = iframe && iframe.contentDocument;
          if (idoc) {
            const rows = idoc.querySelectorAll(".todo-row[data-todo-idx]");
            if (rows.length) {
              todoHitboxes = Array.from(rows).map((el) => {
                const card = el.closest(".card");
                const r = el.getBoundingClientRect();
                return {
                  wid: card ? (card.dataset.widgetId || "") : "",
                  idx: parseInt(el.dataset.todoIdx, 10),
                  top: r.top,
                  bottom: r.bottom,
                  left: r.left,
                  right: r.right,
                };
              });
            }
          }
        } catch {}

        // Visual tap ripple feedback
        const rip = document.createElement("div");
        rip.className = "tap-ripple";
        rip.style.left = `${relX}px`;
        rip.style.top = `${relY}px`;
        tapLayer.appendChild(rip);
        setTimeout(() => rip.remove(), 480);

        try {
          if (dirty) await saveConfig(true);
          setSyncPill("Emulating tap…", "busy");
          const payload = { lx, ly, page_id: page.id };
          if (todoHitboxes) payload.todo_hitboxes = todoHitboxes;
          const res = await apiFetch("/preview/tap", {
            method: "POST",
            body: JSON.stringify(payload),
          });
          previewOverlayActive = Boolean(res.has_overlay);
          if (res.active_page_id && res.active_page_id !== activePageId && config.pages.some((p) => p.id === res.active_page_id)) {
            activePageId = res.active_page_id;
            saveUiPrefs({ activePageId });
            selectedWidgetId = null;
            renderPages();
            renderGridOverlay();
            renderInspector();
          }
          updateInteractUi();
          if (res.handled) {
            loadHtmlPreview(false, true);
            if (res.local_action === "exit") {
              showToast("Simulated: Exit to Kindle UI");
            } else if (res.local_action === "deep_clean") {
              showToast("Simulated: Deep Clean Screen");
            } else if (res.fl_intensity !== undefined) {
              showToast(`Simulated: Frontlight ${Math.round((res.fl_intensity / 24) * 100)}%`);
            } else if (res.has_overlay) {
              const ovNames = {
                page_picker: "Page Selector",
                settings: "Quick Settings",
                camera: "Full-Screen Camera",
                calendar_event: "Event Details",
                weather_detail: "7-Day Weather",
                month_calendar: "Full Calendar",
                article: "Article Reader",
                stock_detail: "Stock Detail",
              };
              const lbl = ovNames[res.overlay_type] || "Overlay";
              showToast(`Opened ${lbl} (click to interact, Esc to close)`);
            }
            // Refresh once more after HA press-pulse settles (2.2s)
            if (!res.has_overlay && res.redraw === "fast") {
              setTimeout(() => {
                if (!previewOverlayActive) loadHtmlPreview(false, false);
              }, 2300);
            } else if (res.has_overlay && (res.overlay_type === "article" || res.overlay_type === "stock_detail") && res.ai_loading) {
              setTimeout(() => {
                if (previewOverlayActive) loadHtmlPreview(false, true);
              }, 2800);
              setTimeout(() => {
                if (previewOverlayActive) loadHtmlPreview(false, true);
              }, 6000);
            }
          } else {
            setSyncPill("Saved", "ok");
          }
        } catch (err) {
          setSyncPill("Error", "err");
          showToast(`Tap failed: ${err.message}`);
        }
      });
    }

    const filterWidgetPalette = () => {
      const inp = $("#widget-search");
      const q = (inp ? inp.value : "").trim().toLowerCase();
      const palette = $("#widget-palette");
      if (!palette) return;
      const isTab = activeDevice === "tablet";
      let visibleTotal = 0;
      const catVisible = {};
      palette.querySelectorAll(".palette-btn").forEach((btn) => {
        const deviceOnly = btn.getAttribute("data-device-only");
        const allowed = !deviceOnly || (deviceOnly === "tablet" && isTab);
        const text = `${btn.textContent || ""} ${btn.dataset.add || ""} ${btn.title || ""}`.toLowerCase();
        const match = allowed && (!q || text.includes(q));
        btn.classList.toggle("search-hidden", !match);
        if (match) {
          visibleTotal++;
          const cat = btn.dataset.cat || "";
          if (cat) catVisible[cat] = true;
        }
      });
      palette.querySelectorAll(".palette-cat").forEach((catEl) => {
        const cat = catEl.dataset.cat || "";
        catEl.classList.toggle("hidden", !catVisible[cat]);
      });
      const emptyEl = $("#widget-search-empty");
      if (emptyEl) emptyEl.classList.toggle("hidden", visibleTotal > 0);
    };

    const widgetSearchInp = $("#widget-search");
    if (widgetSearchInp) {
      widgetSearchInp.addEventListener("input", filterWidgetPalette);
      widgetSearchInp.addEventListener("keydown", (ev) => {
        if (ev.key === "Escape" && widgetSearchInp.value) {
          ev.stopPropagation();
          widgetSearchInp.value = "";
          filterWidgetPalette();
        }
      });
    }

    // Floating Hover/Focus Widget Preview Card (all 25 widgets, E-Ink & Tablet adaptive)
    const widgetPreviewSvg = (type, isTab) => {
      const bg = isTab ? "#162033" : "#f4f2ec";
      const card = isTab ? "rgba(255,255,255,0.08)" : "#ffffff";
      const fg = isTab ? "#f1f5f9" : "#111827";
      const muted = isTab ? "#94a3b8" : "#6b7280";
      const acc = isTab ? "#38bdf8" : "#111827";
      const acc2 = isTab ? "#34d399" : "#4b5563";
      const warn = isTab ? "#fbbf24" : "#374151";
      const bdr = isTab ? "rgba(255,255,255,0.14)" : "#d4d0c5";
      const frame = (inner) => `<svg viewBox="0 0 160 100" xmlns="http://www.w3.org/2000/svg"><rect width="160" height="100" fill="${bg}"/><rect x="8" y="8" width="144" height="84" rx="8" fill="${card}" stroke="${bdr}" stroke-width="1"/>${inner}</svg>`;
      switch (type) {
        case "clock":
          return frame(`<rect x="18" y="24" width="52" height="52" rx="6" fill="${isTab ? "#0f172a" : "#111827"}"/><rect x="90" y="24" width="52" height="52" rx="6" fill="${isTab ? "#0f172a" : "#111827"}"/><text x="44" y="61" text-anchor="middle" font-size="30" font-weight="800" fill="#fff" font-family="system-ui">09</text><text x="116" y="61" text-anchor="middle" font-size="30" font-weight="800" fill="#fff" font-family="system-ui">41</text><circle cx="80" cy="44" r="2.5" fill="${acc}"/><circle cx="80" cy="57" r="2.5" fill="${acc}"/>`);
        case "date":
          return frame(`<text x="80" y="34" text-anchor="middle" font-size="10" font-weight="700" fill="${acc}" letter-spacing="1.5" font-family="system-ui">MONDAY</text><text x="80" y="64" text-anchor="middle" font-size="26" font-weight="800" fill="${fg}" font-family="system-ui">DEC 21</text><text x="80" y="80" text-anchor="middle" font-size="9" fill="${muted}" font-family="system-ui">2026</text>`);
        case "weather":
          return frame(`<circle cx="38" cy="40" r="10" fill="${warn}"/><text x="58" y="48" font-size="24" font-weight="800" fill="${fg}" font-family="system-ui">68°</text><text x="58" y="60" font-size="9" fill="${muted}" font-family="system-ui">Mostly Clear</text><g fill="${muted}" font-size="8" font-family="system-ui" text-anchor="middle"><text x="34" y="80">Tue 71°</text><text x="80" y="80">Wed 66°</text><text x="126" y="80">Thu 64°</text></g>`);
        case "hourly_weather":
          return frame(`<polyline points="20,66 44,50 68,54 92,38 116,44 140,34" fill="none" stroke="${acc}" stroke-width="2.4" stroke-linecap="round"/><g fill="${fg}">${[[20,66],[44,50],[68,54],[92,38],[116,44],[140,34]].map(([x,y])=>`<circle cx="${x}" cy="${y}" r="2.6"/>`).join("")}</g><g fill="${muted}" font-size="8" font-family="system-ui" text-anchor="middle"><text x="20" y="82">9a</text><text x="68" y="82">1p</text><text x="116" y="82">5p</text><text x="140" y="82">7p</text></g>`);
        case "sun_moon_aqi":
          return frame(`<path d="M22 62 A58 46 0 0 1 138 62" fill="none" stroke="${muted}" stroke-dasharray="3 3" stroke-width="1.5"/><circle cx="76" cy="28" r="7" fill="${warn}"/><line x1="18" y1="62" x2="142" y2="62" stroke="${bdr}"/><text x="24" y="78" font-size="8.5" fill="${fg}" font-family="system-ui">Rise 6:48</text><text x="136" y="78" text-anchor="end" font-size="8.5" fill="${acc2}" font-family="system-ui">AQI 24 · Good</text>`);
        case "calendar":
          return frame(`<g font-family="system-ui"><rect x="18" y="20" width="3" height="16" rx="1.5" fill="${acc}"/><text x="27" y="29" font-size="9.5" font-weight="700" fill="${fg}">Design Review</text><text x="27" y="38" font-size="8" fill="${muted}">10:00 – 10:45 AM</text><rect x="18" y="45" width="3" height="16" rx="1.5" fill="${acc2}"/><text x="27" y="54" font-size="9.5" font-weight="700" fill="${fg}">Lunch with Alex</text><text x="27" y="63" font-size="8" fill="${muted}">12:30 PM</text><rect x="18" y="70" width="3" height="14" rx="1.5" fill="${warn}"/><text x="27" y="80" font-size="9.5" font-weight="700" fill="${fg}">Dentist Appt</text></g>`);
        case "mini_calendar":
          return frame(`<text x="80" y="24" text-anchor="middle" font-size="9.5" font-weight="700" fill="${fg}" font-family="system-ui">December 2026</text><g font-size="7.5" fill="${muted}" font-family="system-ui" text-anchor="middle">${["S","M","T","W","T","F","S"].map((d,i)=>`<text x="${26+i*18}" y="38">${d}</text>`).join("")}</g><circle cx="62" cy="54" r="7.5" fill="${acc}"/><g font-size="7.5" fill="${fg}" font-family="system-ui" text-anchor="middle">${[14,15,16,17,18,19,20].map((d,i)=>`<text x="${26+i*18}" y="57" fill="${i===2?"#fff":fg}">${d}</text>`).join("")}${[21,22,23,24,25,26,27].map((d,i)=>`<text x="${26+i*18}" y="74">${d}</text>`).join("")}</g>`);
        case "todos":
          return frame(`<g font-family="system-ui" font-size="9.5" fill="${fg}"><rect x="18" y="21" width="10" height="10" rx="2.5" fill="${acc2}"/><polyline points="20.5,26 22.5,28 26,23.5" fill="none" stroke="#fff" stroke-width="1.5"/><text x="34" y="29" text-decoration="line-through" fill="${muted}">Water plants</text><rect x="18" y="42" width="10" height="10" rx="2.5" fill="none" stroke="${muted}" stroke-width="1.4"/><text x="34" y="50">Order coffee beans</text><rect x="18" y="63" width="10" height="10" rx="2.5" fill="none" stroke="${muted}" stroke-width="1.4"/><text x="34" y="71">Prep weekend trip</text></g>`);
        case "habits":
          return frame(`<g font-family="system-ui" font-size="9" fill="${fg}"><text x="18" y="34">Read 20m</text>${[0,1,2,3,4,5].map((i)=>`<circle cx="${76+i*12}" cy="31" r="4" fill="${i<5?acc2:bdr}"/>`).join("")}<text x="18" y="56">Workout</text>${[0,1,2,3,4,5].map((i)=>`<circle cx="${76+i*12}" cy="53" r="4" fill="${i!==2?acc:bdr}"/>`).join("")}<text x="18" y="78">Hydrate</text>${[0,1,2,3,4,5].map((i)=>`<circle cx="${76+i*12}" cy="75" r="4" fill="${i<4?warn:bdr}"/>`).join("")}</g>`);
        case "workday":
          return frame(`<text x="18" y="30" font-size="8.5" font-weight="700" fill="${muted}" font-family="system-ui">WORKDAY</text><text x="142" y="30" text-anchor="end" font-size="11" font-weight="800" fill="${fg}" font-family="system-ui">68%</text><rect x="18" y="36" width="124" height="8" rx="4" fill="${bdr}"/><rect x="18" y="36" width="84" height="8" rx="4" fill="${acc}"/><text x="18" y="64" font-size="8.5" font-weight="700" fill="${muted}" font-family="system-ui">WORKWEEK</text><text x="142" y="64" text-anchor="end" font-size="11" font-weight="800" fill="${fg}" font-family="system-ui">42%</text><rect x="18" y="70" width="124" height="8" rx="4" fill="${bdr}"/><rect x="18" y="70" width="52" height="8" rx="4" fill="${acc2}"/>`);
        case "countdown":
          return frame(`<text x="80" y="28" text-anchor="middle" font-size="9" font-weight="700" fill="${muted}" font-family="system-ui">SUMMER TRIP</text><text x="80" y="64" text-anchor="middle" font-size="32" font-weight="800" fill="${acc}" font-family="system-ui">42</text><text x="80" y="80" text-anchor="middle" font-size="9.5" font-weight="600" fill="${fg}" font-family="system-ui">DAYS REMAINING</text>`);
        case "qrcode":
          return frame(`<rect x="52" y="18" width="56" height="56" rx="4" fill="#fff"/><g fill="#111827"><rect x="57" y="23" width="14" height="14"/><rect x="60" y="26" width="8" height="8" fill="#fff"/><rect x="62" y="28" width="4" height="4"/><rect x="89" y="23" width="14" height="14"/><rect x="92" y="26" width="8" height="8" fill="#fff"/><rect x="94" y="28" width="4" height="4"/><rect x="57" y="55" width="14" height="14"/><rect x="60" y="58" width="8" height="8" fill="#fff"/><rect x="62" y="60" width="4" height="4"/><rect x="76" y="42" width="6" height="6"/><rect x="86" y="48" width="8" height="8"/><rect x="76" y="56" width="6" height="10"/><rect x="96" y="60" width="6" height="8"/></g><text x="80" y="86" text-anchor="middle" font-size="8" fill="${muted}" font-family="system-ui">Guest Wi-Fi</text>`);
        case "feeds":
          return frame(`<g font-family="system-ui"><rect x="18" y="18" width="28" height="10" rx="2" fill="${acc}"/><text x="32" y="25.5" text-anchor="middle" font-size="6.5" font-weight="700" fill="#fff">NEWS</text><text x="18" y="40" font-size="9.5" font-weight="700" fill="${fg}">Top headlines stream live</text><line x1="18" y1="48" x2="142" y2="48" stroke="${bdr}"/><text x="18" y="60" font-size="9" font-weight="600" fill="${fg}">Tap any story for full summary</text><line x1="18" y1="68" x2="142" y2="68" stroke="${bdr}"/><text x="18" y="80" font-size="8.5" fill="${muted}">Supports RSS, Atom &amp; AI TL;DR</text></g>`);
        case "stocks":
          return frame(`<text x="18" y="28" font-size="10" font-weight="800" fill="${fg}" font-family="system-ui">NVDA</text><text x="142" y="28" text-anchor="end" font-size="9.5" font-weight="700" fill="${acc2}" font-family="system-ui">+2.50%</text><text x="18" y="48" font-size="18" font-weight="800" fill="${fg}" font-family="system-ui">$141.22</text><polyline points="18,80 42,74 66,77 90,64 116,66 142,54" fill="none" stroke="${acc2}" stroke-width="2.2" stroke-linecap="round"/><circle cx="142" cy="54" r="3" fill="${acc2}"/>`);
        case "sports":
          return frame(`<text x="80" y="24" text-anchor="middle" font-size="8" font-weight="700" fill="${acc}" font-family="system-ui">FINAL · NBA</text><text x="34" y="54" text-anchor="middle" font-size="12" font-weight="800" fill="${fg}" font-family="system-ui">BOS</text><text x="80" y="56" text-anchor="middle" font-size="16" font-weight="800" fill="${fg}" font-family="system-ui">112 - 104</text><text x="126" y="54" text-anchor="middle" font-size="12" font-weight="800" fill="${muted}" font-family="system-ui">NYK</text><text x="80" y="78" text-anchor="middle" font-size="8" fill="${muted}" font-family="system-ui">NFL · NBA · MLB · NHL · Soccer</text>`);
        case "on_this_day":
          return frame(`<text x="18" y="28" font-size="10" font-weight="800" fill="${acc}" font-family="system-ui">1968</text><text x="18" y="44" font-size="9.5" font-weight="600" fill="${fg}" font-family="system-ui">Apollo 8 launches toward</text><text x="18" y="57" font-size="9.5" font-weight="600" fill="${fg}" font-family="system-ui">the Moon from Florida.</text><text x="18" y="78" font-size="8" fill="${muted}" font-family="system-ui">Wikipedia On This Day</text>`);
        case "local_events":
          return frame(`<g font-family="system-ui"><rect x="16" y="18" width="36" height="12" rx="3" fill="${acc}"/><text x="34" y="26.5" text-anchor="middle" font-size="7" font-weight="700" fill="#fff">TODAY</text><text x="58" y="27" font-size="9" font-weight="700" fill="${fg}">Winter Market</text><text x="58" y="37" font-size="7.5" fill="${muted}">Main St · 5 PM</text><line x1="16" y1="45" x2="144" y2="45" stroke="${bdr}"/><rect x="16" y="52" width="36" height="12" rx="3" fill="${card}" stroke="${bdr}"/><text x="34" y="60.5" text-anchor="middle" font-size="7" font-weight="700" fill="${fg}">FRI</text><text x="58" y="61" font-size="9" font-weight="700" fill="${fg}">Live Acoustic Night</text><text x="58" y="71" font-size="7.5" fill="${muted}">Town Hall · 7 PM</text></g>`);
        case "quote":
          return frame(`<text x="20" y="34" font-size="22" font-weight="800" fill="${acc}" font-family="Georgia">“</text><text x="80" y="48" text-anchor="middle" font-size="9.5" font-style="italic" fill="${fg}" font-family="Georgia">Simplicity is the ultimate</text><text x="80" y="62" text-anchor="middle" font-size="9.5" font-style="italic" fill="${fg}" font-family="Georgia">sophistication.</text><text x="80" y="80" text-anchor="middle" font-size="8" fill="${muted}" font-family="system-ui">Quote · Note · AI Trivia/Riddle</text>`);
        case "home_assistant":
          return frame(`<rect x="16" y="18" width="60" height="30" rx="6" fill="${isTab ? "rgba(251,191,36,0.22)" : "#e5e7eb"}" stroke="${warn}"/><text x="24" y="36" font-size="9" font-weight="700" fill="${fg}" font-family="system-ui">Patio</text><circle cx="64" cy="33" r="4" fill="${warn}"/><rect x="84" y="18" width="60" height="30" rx="6" fill="${card}" stroke="${bdr}"/><text x="92" y="36" font-size="9" font-weight="700" fill="${muted}" font-family="system-ui">Fan</text><rect x="16" y="58" width="128" height="22" rx="11" fill="${bdr}"/><rect x="16" y="58" width="84" height="22" rx="11" fill="${warn}"/><circle cx="90" cy="69" r="8" fill="#fff"/>`);
        case "philips_hue":
          return frame(`<rect x="16" y="16" width="128" height="34" rx="7" fill="${isTab ? "rgba(245,158,11,0.22)" : "#e5e7eb"}" stroke="${warn}"/><text x="24" y="32" font-size="9" font-weight="700" fill="${fg}" font-family="system-ui">Living Room</text><rect x="24" y="38" width="32" height="8" rx="4" fill="${warn}"/><rect x="60" y="38" width="38" height="8" rx="4" fill="${bdr}"/><rect x="16" y="58" width="128" height="20" rx="10" fill="${bdr}"/><rect x="16" y="58" width="90" height="20" rx="10" fill="${warn}"/><circle cx="96" cy="68" r="7" fill="#fff"/>`);
        case "ha_camera":
          return frame(`<rect x="16" y="16" width="128" height="68" rx="5" fill="#0f172a"/><polygon points="16,74 52,46 84,66 112,48 144,74 144,84 16,84" fill="#334155"/><circle cx="28" cy="27" r="3.5" fill="#ef4444"/><text x="36" y="30" font-size="8" font-weight="700" fill="#f8fafc" font-family="system-ui">LIVE · FRONT DOOR</text>`);
        case "uptime":
          return frame(`<g font-family="system-ui" font-size="8.5" fill="${fg}"><circle cx="24" cy="30" r="4" fill="${acc2}"/><text x="34" y="33">Router</text><text x="140" y="33" text-anchor="end" fill="${muted}">2 ms</text><circle cx="24" cy="50" r="4" fill="${acc2}"/><text x="34" y="53">Home Assistant</text><text x="140" y="53" text-anchor="end" fill="${muted}">6 ms</text><circle cx="24" cy="70" r="4" fill="${acc2}"/><text x="34" y="73">NAS Server</text><text x="140" y="73" text-anchor="end" fill="${muted}">4 ms</text></g>`);
        case "photo":
          return frame(`<rect x="16" y="16" width="128" height="68" rx="5" fill="${isTab ? "#1e3a5f" : "#d1d5db"}"/><circle cx="42" cy="34" r="7" fill="${warn}"/><polygon points="16,84 54,48 86,72 114,52 144,84" fill="${isTab ? "#0f172a" : "#4b5563"}"/>`);
        case "ai_briefing":
          return frame(`<path d="M24 22 L26 27 L31 29 L26 31 L24 36 L22 31 L17 29 L22 27 Z" fill="${acc}"/><text x="37" y="32" font-size="10" font-weight="700" fill="${fg}" font-family="system-ui">Morning Briefing</text><rect x="18" y="44" width="120" height="5" rx="2.5" fill="${muted}" opacity="0.5"/><rect x="18" y="55" width="104" height="5" rx="2.5" fill="${muted}" opacity="0.4"/><rect x="18" y="66" width="112" height="5" rx="2.5" fill="${muted}" opacity="0.35"/>`);
        case "ai_prompt":
          return frame(`<text x="18" y="30" font-size="9" font-weight="700" fill="${acc}" font-family="monospace">&gt; Custom Prompt</text><rect x="18" y="42" width="118" height="5" rx="2.5" fill="${fg}" opacity="0.55"/><rect x="18" y="53" width="96" height="5" rx="2.5" fill="${muted}" opacity="0.45"/><rect x="18" y="64" width="108" height="5" rx="2.5" fill="${muted}" opacity="0.35"/>`);
        case "kiosk_launcher":
          return frame(`<g><rect x="18" y="20" width="58" height="26" rx="6" fill="${isTab ? "rgba(56,189,248,0.2)" : "#e5e7eb"}" stroke="${acc}"/><text x="47" y="36" text-anchor="middle" font-size="8.5" font-weight="700" fill="${fg}" font-family="system-ui">Lights</text><rect x="84" y="20" width="58" height="26" rx="6" fill="${isTab ? "rgba(52,211,153,0.18)" : "#e5e7eb"}" stroke="${acc2}"/><text x="113" y="36" text-anchor="middle" font-size="8.5" font-weight="700" fill="${fg}" font-family="system-ui">Cameras</text><rect x="18" y="54" width="58" height="26" rx="6" fill="${card}" stroke="${bdr}"/><text x="47" y="70" text-anchor="middle" font-size="8.5" font-weight="700" fill="${fg}" font-family="system-ui">Calendar</text><rect x="84" y="54" width="58" height="26" rx="6" fill="${card}" stroke="${bdr}"/><text x="113" y="70" text-anchor="middle" font-size="8.5" font-weight="700" fill="${fg}" font-family="system-ui">Apps</text></g>`);
        case "kiosk_games":
          return frame(`<g font-family="system-ui" font-weight="800" font-size="10" text-anchor="middle"><rect x="20" y="20" width="22" height="22" rx="4" fill="#22c55e"/><text x="31" y="35" fill="#fff">W</text><rect x="46" y="20" width="22" height="22" rx="4" fill="#eab308"/><text x="57" y="35" fill="#fff">O</text><rect x="72" y="20" width="22" height="22" rx="4" fill="#475569"/><text x="83" y="35" fill="#fff">R</text><rect x="98" y="20" width="22" height="22" rx="4" fill="#22c55e"/><text x="109" y="35" fill="#fff">D</text><rect x="20" y="52" width="120" height="24" rx="6" fill="${isTab ? "rgba(56,189,248,0.18)" : "#e5e7eb"}"/><text x="80" y="67" font-size="8.5" fill="${fg}">Wordle · 2048 · Snake · Bricks</text></g>`);
        default:
          return frame(`<text x="80" y="54" text-anchor="middle" font-size="11" font-weight="700" fill="${fg}" font-family="system-ui">${escapeHtml(type)}</text>`);
      }
    };

    const WIDGET_PREVIEW_META = {
      clock: { title: "Clock / Face", desc: "Digital, analog watchface, word clock, split-flap, or world clock.", tags: ["Digital", "Analog", "Flip", "AI Literary"], ai: true },
      date: { title: "Date", desc: "Clean typographic day, date, and calendar header.", tags: ["Editorial", "Compact"] },
      weather: { title: "Weather", desc: "Current conditions plus multi-day forecast.", tags: ["Forecast", "Tap for 7-Day"] },
      hourly_weather: { title: "Hourly Weather", desc: "Temperature curve and precipitation chance over the next hours.", tags: ["Sparkline", "Hourly"] },
      sun_moon_aqi: { title: "Sun / Moon / AQI", desc: "Solar arc, sunrise/sunset, moon phase, and Air Quality Index.", tags: ["Solar Arc", "AQI"] },
      calendar: { title: "Calendar (iCal)", desc: "Upcoming events from one or more iCal / ICS feeds.", tags: ["ICS Feeds", "Tap for Details"] },
      mini_calendar: { title: "Mini Calendar", desc: "Month grid highlighting today and scheduled event dots.", tags: ["Month View"] },
      todos: { title: "To-Do List", desc: "Interactive checklist with tap-to-complete items.", tags: ["Checklist", "Interactive"] },
      habits: { title: "Habit Tracker", desc: "Daily streak dots for tracking routines at a glance.", tags: ["Streaks", "Interactive"] },
      workday: { title: "Workday / FY", desc: "Progress bars for workday, workweek, and fiscal quarter.", tags: ["Progress Bars"] },
      countdown: { title: "Countdown", desc: "Big-number countdown to an upcoming trip, holiday, or milestone.", tags: ["Target Date"] },
      qrcode: { title: "QR Code", desc: "Scannable QR code for guest Wi-Fi, URLs, or quick links.", tags: ["Wi-Fi", "URL"] },
      feeds: { title: "News / RSS", desc: "Live RSS/Atom headlines with tap-to-read summaries & QR links.", tags: ["RSS / Atom", "AI TL;DR"], ai: true },
      stocks: { title: "Stocks / Crypto", desc: "Live market prices, daily % change, and intraday sparklines.", tags: ["Sparklines", "Tap for Detail"] },
      sports: { title: "Sports Scores", desc: "Live and recent game scores for your favorite leagues & teams.", tags: ["NFL · NBA · MLB · NHL"] },
      on_this_day: { title: "On This Day", desc: "Daily historical event pulled automatically from Wikipedia.", tags: ["Daily History"] },
      local_events: { title: "Local Events", desc: "Upcoming concerts, community calendars (.ics/RSS), local happenings & pinned town events.", tags: ["Local", "Ticketmaster", "iCal / RSS"] },
      quote: { title: "Quote / Note", desc: "Daily quotes, pinned sticky notes, or AI trivia & riddles.", tags: ["Notes", "AI Trivia"], ai: true },
      home_assistant: { title: "Home Assistant", desc: "Live entity states, toggles, scenes, and tablet brightness sliders.", tags: ["Toggles", "Sliders", "Live State"] },
      philips_hue: { title: "Philips Hue", desc: "Direct local Hue Bridge control for rooms, scenes, lights, plugs, and sensors.", tags: ["Rooms", "Scenes", "Sliders", "SSE"] },
      ha_camera: { title: "HA Camera", desc: "Live camera snapshot feed from Home Assistant (tap to expand).", tags: ["Live Feed", "Full-Screen"] },
      uptime: { title: "Uptime Strip", desc: "HTTP/TCP health status and latency pills for homelab services.", tags: ["Health Checks"] },
      photo: { title: "Photo / Art", desc: "Uploaded photos, museum art, NASA APOD, or AI-generated art.", tags: ["Gallery", "AI Art"], ai: true },
      ai_briefing: { title: "AI Briefing", desc: "Daily Gemini-generated summary of your weather, schedule & news.", tags: ["Gemini AI"], ai: true },
      ai_prompt: { title: "AI Custom Prompt", desc: "Run any custom Gemini prompt on a schedule and display the result.", tags: ["Custom Prompt", "Gemini AI"], ai: true },
      kiosk_launcher: { title: "Launcher", desc: "Touch-friendly navigation tiles for pages, HA controls & web apps.", tags: ["Tablet Only", "Touch Tiles"] },
      kiosk_games: { title: "Games", desc: "Playable Wordle, Connections, 2048, Minesweeper, Snake & Brick Breaker.", tags: ["Tablet Only", "6 Games"] },
    };

    const previewPop = $("#widget-preview-pop");
    let previewTimer = null;
    let previewVisible = false;

    const hideWidgetPreview = () => {
      if (previewTimer) { clearTimeout(previewTimer); previewTimer = null; }
      previewVisible = false;
      if (previewPop) {
        previewPop.classList.add("hidden");
        previewPop.setAttribute("aria-hidden", "true");
      }
    };

    const showWidgetPreview = (btn) => {
      if (!previewPop || !btn) return;
      const type = btn.dataset.add;
      const meta = WIDGET_PREVIEW_META[type];
      if (!meta) return;
      const isTab = activeDevice === "tablet";
      previewPop.innerHTML = `
        <div class="wpp-canvas ${isTab ? "tablet" : "eink"}">${widgetPreviewSvg(type, isTab)}</div>
        <div class="wpp-head">
          <span class="wpp-title">${escapeHtml(meta.title)}</span>
          <span class="wpp-mode-pill">${isTab ? "Tablet" : "E-Ink"}</span>
        </div>
        <p class="wpp-desc">${escapeHtml(meta.desc)}</p>
        <div class="wpp-tags">${meta.tags.map((t) => `<span class="wpp-tag${t.startsWith("AI") || t.includes("Gemini") ? " ai" : ""}">${escapeHtml(t)}</span>`).join("")}</div>
      `;
      previewPop.classList.remove("hidden");
      previewPop.setAttribute("aria-hidden", "false");
      previewVisible = true;
      const sidebar = $(".sidebar");
      const sbRect = sidebar ? sidebar.getBoundingClientRect() : btn.getBoundingClientRect();
      const btnRect = btn.getBoundingClientRect();
      const popH = previewPop.offsetHeight || 220;
      const left = Math.min(window.innerWidth - 260, Math.round(sbRect.right + 10));
      const top = Math.max(12, Math.min(window.innerHeight - popH - 12, Math.round(btnRect.top + btnRect.height / 2 - popH / 2)));
      previewPop.style.left = `${left}px`;
      previewPop.style.top = `${top}px`;
    };

    const paletteEl = $("#widget-palette");
    if (paletteEl && previewPop) {
      paletteEl.querySelectorAll(".palette-btn").forEach((btn) => {
        btn.addEventListener("mouseenter", () => {
          if (previewTimer) clearTimeout(previewTimer);
          previewTimer = setTimeout(() => showWidgetPreview(btn), previewVisible ? 30 : 120);
        });
        btn.addEventListener("focus", () => showWidgetPreview(btn));
        btn.addEventListener("blur", hideWidgetPreview);
        btn.addEventListener("dragstart", hideWidgetPreview);
        btn.addEventListener("click", hideWidgetPreview);
      });
      paletteEl.addEventListener("mouseleave", hideWidgetPreview);
    }

    const selectSidebarTab = (tab) => {
      const next = tab === "widgets" ? "widgets" : "pages";
      document.querySelectorAll(".sidebar-tab-btn").forEach((btn) => {
        const on = btn.dataset.sidebarTab === next;
        btn.classList.toggle("active", on);
        btn.setAttribute("aria-selected", on ? "true" : "false");
        btn.setAttribute("tabindex", on ? "0" : "-1");
      });
      document.querySelectorAll("[data-sidebar-pane]").forEach((pane) => {
        pane.classList.toggle("hidden", pane.dataset.sidebarPane !== next);
      });
      saveUiPrefs({ sidebarTab: next });
    };
    document.querySelectorAll(".sidebar-tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => selectSidebarTab(btn.dataset.sidebarTab));
    });
    wireTablistKeyboard($("#sidebar-tablist"), "horizontal");
    wireTablistKeyboard($("#dev-nav"), "vertical");
    selectSidebarTab(initialPrefs.sidebarTab === "widgets" ? "widgets" : "pages");

    const dpBtn = $("#btn-device-picker");
    const dpMenu = $("#device-picker-menu");
    if (dpBtn && dpMenu) {
      const openDpMenu = (focusFirst = false) => {
        renderDevicePicker();
        dpMenu.classList.remove("hidden");
        dpBtn.setAttribute("aria-expanded", "true");
        if (focusFirst) {
          const first = dpMenu.querySelector("button");
          if (first) first.focus();
        }
      };
      dpBtn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        if (!dpMenu.classList.contains("hidden")) closeDevicePickerMenu();
        else openDpMenu(false);
      });
      dpBtn.addEventListener("keydown", (ev) => {
        if (ev.key === "ArrowDown" || ev.key === "ArrowUp") {
          ev.preventDefault();
          openDpMenu(true);
        }
      });
      dpMenu.addEventListener("keydown", (ev) => {
        if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(ev.key)) return;
        const items = Array.from(dpMenu.querySelectorAll("button"));
        if (!items.length) return;
        const idx = items.indexOf(document.activeElement);
        ev.preventDefault();
        let next = 0;
        if (ev.key === "ArrowDown") next = idx === -1 ? 0 : (idx + 1) % items.length;
        else if (ev.key === "ArrowUp") next = idx === -1 ? items.length - 1 : (idx - 1 + items.length) % items.length;
        else if (ev.key === "Home") next = 0;
        else if (ev.key === "End") next = items.length - 1;
        items[next].focus();
      });
      document.addEventListener("click", (ev) => {
        if (!dpMenu.classList.contains("hidden") && !ev.target.closest("#device-picker")) {
          closeDevicePickerMenu(false);
        }
      });
      document.addEventListener("keydown", (ev) => {
        if (ev.key === "Escape" && !dpMenu.classList.contains("hidden")) {
          ev.stopPropagation();
          closeDevicePickerMenu(true);
        }
      });
    }

    // Unified Studio <-> Device Management SPA Shell Router
    let currentShellView = "studio";
    let studioBooted = false;

    function selectStudioDeepTarget(mode, pageId) {
      if (mode === "tablet" || mode === "eink" || mode === "kindle") {
        setActiveDevice(mode === "tablet" ? "tablet" : "eink");
      }
      if (pageId) {
        const pool = activeDevice === "tablet" ? (config?.tablet_pages || []) : (config?.pages || []);
        if (pool.some((p) => p.id === pageId)) {
          activePageId = pageId;
          selectedWidgetId = null;
          saveUiPrefs({ activePageId });
          renderPages();
          renderCanvas();
          renderInspector();
        }
      }
    }

    function applyShellView(view, opts = {}) {
      const target = view === "devices" ? "devices" : "studio";
      const prev = currentShellView;
      currentShellView = target;
      const isDevices = target === "devices";

      $("#view-studio")?.classList.toggle("hidden", isDevices);
      $("#view-devices")?.classList.toggle("hidden", !isDevices);
      $("#topbar-studio-controls")?.classList.toggle("hidden", isDevices);
      $("#topbar-devices-controls")?.classList.toggle("hidden", !isDevices);
      $("#status-line")?.classList.toggle("hidden", isDevices);
      $("#mdm-fleet-summary")?.classList.toggle("hidden", !isDevices);

      document.querySelectorAll("#app-mode-switch [data-app-view]").forEach((btn) => {
        const active = btn.getAttribute("data-app-view") === target;
        btn.classList.toggle("active", active);
        btn.setAttribute("aria-selected", active ? "true" : "false");
      });

      if (opts.pushState !== false) {
        const nextUrl = new URL(isDevices ? `${ROOT_BASE}/devices/` : `${ROOT_BASE}/`, window.location.href);
        if (isDevices) {
          if (opts.deviceId) nextUrl.searchParams.set("device", opts.deviceId);
          if (opts.section) nextUrl.searchParams.set("section", opts.section);
        }
        if (nextUrl.href !== window.location.href) {
          history.pushState({ view: target }, "", nextUrl.href);
        }
      }

      if (isDevices) {
        document.title = "Clere — Device Management";
        window.ClereMDM?.activate({
          deviceId: opts.deviceId,
          section: opts.section,
        });
      } else {
        document.title = "Clere Studio";
        window.ClereMDM?.deactivate?.();
        if (prev === "devices" && studioBooted) {
          if (!dirty) {
            loadAll().then(() => {
              if (opts.mode || opts.pageId) selectStudioDeepTarget(opts.mode, opts.pageId);
            }).catch(() => {});
          } else if (opts.mode || opts.pageId) {
            selectStudioDeepTarget(opts.mode, opts.pageId);
          }
        } else if (opts.mode || opts.pageId) {
          selectStudioDeepTarget(opts.mode, opts.pageId);
        }
      }
    }

    window.ClereShell = {
      rootBase: ROOT_BASE,
      get activeView() { return currentShellView; },
      isDevicesActive() { return currentShellView === "devices"; },
      switchView(view, opts = {}) { applyShellView(view, opts); },
    };

    document.querySelectorAll("#app-mode-switch [data-app-view]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const target = btn.getAttribute("data-app-view");
        if (target && target !== currentShellView) {
          applyShellView(target, { pushState: true });
        }
      });
    });

    window.addEventListener("popstate", () => {
      const p = window.location.pathname;
      const isDevPath = /\/(?:devices|mdm)\/?$/.test(p);
      const sp = new URLSearchParams(window.location.search);
      applyShellView(isDevPath ? "devices" : "studio", {
        pushState: false,
        deviceId: sp.get("device") || undefined,
        section: sp.get("section") || undefined,
        mode: sp.get("mode") || undefined,
        pageId: sp.get("page") || undefined,
      });
    });

    const initialIsDevices = /\/(?:devices|mdm)\/?$/.test(window.location.pathname);
    if (initialIsDevices) {
      const sp = new URLSearchParams(window.location.search);
      applyShellView("devices", {
        pushState: false,
        deviceId: sp.get("device") || undefined,
        section: sp.get("section") || undefined,
      });
    }

    initHelpTooltipInfra();
    loadAll()
      .then(() => {
        studioBooted = true;
        // Support deep-linking directly to a specific page (?mode=tablet|eink&page=<id>)
        const deepParams = new URLSearchParams(window.location.search);
        const deepMode = deepParams.get("mode");
        const deepPage = deepParams.get("page");
        if (deepMode || deepPage) {
          selectStudioDeepTarget(deepMode, deepPage);
        }
        // First-Run Setup Wizard: only auto-open on brand-new default installs (and when on Studio view)
        const obDlg = $("#onboarding-dialog");
        const isFreshDefault =
          !window.ClereShell.isDevicesActive() &&
          config &&
          config.location &&
          config.location.location_name === "New York" &&
          !(config.home_assistant && config.home_assistant.token) &&
          !(config.ai && config.ai.api_key) &&
          !initialPrefs.onboardingDone;
        if (obDlg && isFreshDefault) {
          if ($("#ob-loc-name")) $("#ob-loc-name").value = config.location.location_name || "";
          if ($("#ob-units")) $("#ob-units").value = config.location.units || "imperial";
          if ($("#ob-tz")) $("#ob-tz").value = (config.schedule && config.schedule.timezone) || Intl.DateTimeFormat().resolvedOptions().timeZone || "America/New_York";
          obDlg.showModal();
        }
      })
      .catch((err) => showToast(`Load failed: ${err.message}`));

    const dismissOnboarding = () => {
      saveUiPrefs({ onboardingDone: true });
      if ($("#onboarding-dialog")) $("#onboarding-dialog").close();
    };
    if ($("#btn-close-onboarding")) $("#btn-close-onboarding").addEventListener("click", dismissOnboarding);
    if ($("#btn-ob-skip")) $("#btn-ob-skip").addEventListener("click", dismissOnboarding);
    if ($("#btn-ob-save")) {
      $("#btn-ob-save").addEventListener("click", async () => {
        const city = ($("#ob-loc-name")?.value || "").trim();
        const units = $("#ob-units")?.value || "imperial";
        const tz = ($("#ob-tz")?.value || "").trim();
        if (config.location) {
          if (city) config.location.location_name = city;
          config.location.units = units;
          if (city) {
            try {
              const geo = await apiFetch(`/geocode?q=${encodeURIComponent(city)}`);
              const hit = geo && Array.isArray(geo.results) && geo.results[0];
              if (hit) {
                config.location.latitude = hit.latitude;
                config.location.longitude = hit.longitude;
              }
            } catch { /* fallback to saved coords */ }
          }
        }
        if (tz && config.schedule) config.schedule.timezone = tz;
        dismissOnboarding();
        await saveConfig(true);
        renderCanvas();
        showToast("Setup saved!");
      });
    }
    // Support opening Studio Settings directly from /mdm/ and returning on close
    const urlParams = new URLSearchParams(window.location.search);
    const returnPath = urlParams.get("return");
    if (urlParams.get("settings") === "1") {
      openDeviceModal(urlParams.get("tab") || "ha");
      if (returnPath && returnPath.startsWith("/")) {
        $("#device-dialog")?.addEventListener("close", () => {
          window.location.href = returnPath;
        }, { once: true });
      }
    }
    // Keep Web UI synced with Kindle-side orientation/theme/page changes
    setInterval(() => {
      if (!document.hidden && !saveInFlight) refreshStatus();
    }, 8000);
    window.addEventListener("focus", () => {
      if (!saveInFlight) refreshStatus();
    });
  });
})();
