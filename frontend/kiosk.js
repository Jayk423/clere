(() => {
  "use strict";

  const KIOSK_ROOT = new URL(window.location.pathname.endsWith("/") ? ".." : ".", window.location.href).href.replace(/\/+$/, "");
  const API_BASE = `${KIOSK_ROOT}/api/kiosk`;
  const URL_QS = new URLSearchParams(window.location.search);
  const DEVICE_ID = URL_QS.get("device") || window.__CLERE_DEVICE_ID__ || "";
  const SINGLE_PAGE_ID = URL_QS.get("single_page") || "";
  const NATIVE_SHELL = URL_QS.get("native_shell") === "1";
  const trackEl = document.getElementById("kiosk-track");
  const dotsEl = document.getElementById("kiosk-dots");
  const offlineEl = document.getElementById("kiosk-offline");

  if (NATIVE_SHELL) {
    document.documentElement.style.background = "transparent";
    document.body.style.background = "transparent";
    const stageEl = document.getElementById("kiosk-stage");
    if (stageEl) stageEl.style.background = "transparent";
    if (trackEl) trackEl.style.background = "transparent";
    if (dotsEl) dotsEl.style.display = "none";
    if (offlineEl) offlineEl.style.display = "none";
  }

  let pages = [];
  let displayCfg = { width: 2000, height: 1200, refresh_seconds: 60 };
  let activeIndex = 0;
  let activePageId = null;
  let manualPageUntil = 0;
  let currentScale = 0.5;
  let refreshTimer = null;
  let isDragging = false;
  const slideMap = new Map(); // pageId -> { slide, scaler, frame }
  const pageHashes = new Map(); // pageId -> config hash from designer

  function setOffline(isOff) {
    if (offlineEl) offlineEl.classList.toggle("show", Boolean(isOff));
  }

  let lastVw = 0;
  let lastVh = 0;
  let resizeTimer = null;

  function getNativeViewport() {
    return {
      vw: Math.max(320, Math.round(window.innerWidth || 1000)),
      vh: Math.max(320, Math.round(window.innerHeight || 600)),
      dpr: Math.min(3, Math.max(1, Number(window.devicePixelRatio) || 1)),
    };
  }

  function fitAllScalers() {
    currentScale = 1.0;
    slideMap.forEach(({ scaler }) => {
      scaler.style.width = "100%";
      scaler.style.height = "100%";
      scaler.style.transform = "none";
    });
    applyTrackPosition(0, false);
    const { vw, vh } = getNativeViewport();
    if (lastVw && (Math.abs(vw - lastVw) > 6 || Math.abs(vh - lastVh) > 6)) {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => {
        pages.forEach((p) => refreshSlide(p.id, false));
      }, 240);
    }
  }

  function syncActiveSlideVideos() {
    slideMap.forEach(({ frame }, pid) => {
      try {
        if (frame && frame.contentWindow) {
          frame.contentWindow.postMessage({ type: "kiosk-active", active: pid === activePageId }, "*");
        }
      } catch {
        // ignore cross-origin restrictions
      }
    });
  }

  function circularDelta(idx, center, n, dragOffsetPx = 0) {
    if (n <= 1) return 0;
    if (n === 2) {
      if (idx === center) return 0;
      return dragOffsetPx > 0 ? -1 : 1;
    }
    let d = idx - center;
    if (d > n / 2) d -= n;
    if (d < -n / 2) d += n;
    return d;
  }

  function applyTrackPosition(dragOffsetPx = 0, animate = true, prevIdx = activeIndex) {
    if (!trackEl || !pages.length) return;
    const n = pages.length;
    const vw = window.innerWidth || 1000;
    pages.forEach((p, idx) => {
      const entry = slideMap.get(p.id);
      if (!entry || !entry.slide) return;
      const d = circularDelta(idx, activeIndex, n, dragOffsetPx);
      const prevD = circularDelta(idx, prevIdx, n, dragOffsetPx);
      const shouldAnim = animate && Math.abs(d) <= 1 && Math.abs(prevD) <= 1;
      entry.slide.classList.toggle("anim", shouldAnim);
      if (NATIVE_SHELL && n === 1) {
        entry.slide.style.transform = "none";
        entry.slide.style.willChange = "auto";
        entry.slide.style.backfaceVisibility = "visible";
      } else {
        const xPx = d * vw + dragOffsetPx;
        entry.slide.style.transform = `translate3d(${xPx.toFixed(1)}px, 0, 0)`;
      }
      const visible = Math.abs(d) <= 1 || Math.abs(prevD) <= 1;
      entry.slide.style.visibility = visible ? "visible" : "hidden";
      entry.slide.style.zIndex = idx === activeIndex ? "2" : visible ? "1" : "0";
    });
  }

  let dotsFadeTimer = null;
  function showDotsBriefly(ms = 2500) {
    if (!dotsEl || pages.length <= 1) return;
    dotsEl.classList.add("visible");
    clearTimeout(dotsFadeTimer);
    if (ms > 0) {
      dotsFadeTimer = setTimeout(() => {
        if (!isDragging) dotsEl.classList.remove("visible");
      }, ms);
    }
  }

  function renderDots() {
    if (!dotsEl) return;
    if (pages.length <= 1) {
      dotsEl.classList.add("hidden");
      dotsEl.innerHTML = "";
      return;
    }
    dotsEl.classList.remove("hidden");
    dotsEl.innerHTML = pages
      .map(
        (p, idx) =>
          `<button type="button" class="kiosk-dot${idx === activeIndex ? " active" : ""}" data-page-idx="${idx}" aria-label="${esc(p.name)}"></button>`
      )
      .join("");
    dotsEl.querySelectorAll(".kiosk-dot").forEach((btn) => {
      btn.addEventListener("click", () => {
        const nxtIdx = Number(btn.dataset.pageIdx || 0);
        if (nxtIdx === activeIndex || !pages[nxtIdx]) return;
        const prevIdx = activeIndex;
        manualPageUntil = Date.now() + 10 * 60 * 1000;
        activeIndex = nxtIdx;
        activePageId = pages[activeIndex].id;
        renderDots();
        applyTrackPosition(0, true, prevIdx);
        showDotsBriefly(2500);
        syncActiveSlideVideos();
      });
    });
  }

  function showKioskToast(msg) {
    let el = document.getElementById("clere-kiosk-toast");
    if (!el) {
      el = document.createElement("div");
      el.id = "clere-kiosk-toast";
      el.style.cssText =
        "position:fixed;bottom:24px;left:50%;transform:translateX(-50%);z-index:9999;padding:10px 16px;border-radius:999px;background:rgba(15,23,42,0.92);color:#f8fafc;font:600 13px/1.2 system-ui,-apple-system,sans-serif;box-shadow:0 8px 24px rgba(0,0,0,0.35);pointer-events:none;transition:opacity .2s;";
      document.body.appendChild(el);
    }
    el.textContent = msg;
    el.style.opacity = "1";
    clearTimeout(el._t);
    el._t = setTimeout(() => { el.style.opacity = "0"; }, 2600);
  }

  function wireFrameLinks(frame) {
    try {
      const doc = frame.contentDocument;
      if (!doc) return;
      doc.querySelectorAll("a[data-kl-url]").forEach((a) => {
        const klType = (a.getAttribute("data-kl-type") || "url").toLowerCase();
        if (klType === "url") {
          if (NATIVE_SHELL && window.clereAndroid && typeof window.clereAndroid.openUrl === "function") {
            a.addEventListener("click", (ev) => {
              const targetUrl = a.getAttribute("data-kl-url") || a.getAttribute("href") || "";
              if (!targetUrl || targetUrl === "#") return;
              ev.preventDefault();
              const lbl = (a.querySelector(".kl-label")?.textContent || a.textContent || "").trim();
              window.clereAndroid.openUrl(lbl, targetUrl);
            });
          } else {
            a.setAttribute("target", "_top");
          }
          return;
        }
        a.addEventListener("click", (ev) => {
          ev.preventDefault();
          const pkg = a.getAttribute("data-kl-package") || "";
          const act = a.getAttribute("data-kl-action") || "";
          const fallbackUrl = a.getAttribute("data-kl-url") || "";
          const bridge = window.clereAndroid;

          if (klType === "android_app") {
            if (bridge && typeof bridge.launchApp === "function" && pkg) {
              const ok = bridge.launchApp(pkg);
              if (!ok) showKioskToast(`App not installed: ${pkg}`);
              return;
            }
            if (pkg) {
              fetch(`${API_BASE}/tablet-action`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ device_id: DEVICE_ID || "", action: "launch_app", package: pkg }),
              })
                .then((r) => {
                  if (r.ok) return;
                  if (fallbackUrl && fallbackUrl !== "#") {
                    window.top.location.href = fallbackUrl;
                  } else {
                    showKioskToast("Requires Clere Android Kiosk app");
                  }
                })
                .catch(() => {
                  if (fallbackUrl && fallbackUrl !== "#") {
                    window.top.location.href = fallbackUrl;
                  } else {
                    showKioskToast("Requires Clere Android Kiosk app");
                  }
                });
              return;
            }
          }

          if (klType === "tablet_action") {
            if (act === "reload") {
              if (bridge && typeof bridge.runAction === "function") {
                bridge.runAction("reload");
              } else {
                window.location.reload();
              }
              return;
            }
            if (bridge && typeof bridge.runAction === "function" && act) {
              bridge.runAction(act);
              return;
            }
            fetch(`${API_BASE}/tablet-action`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ device_id: DEVICE_ID || "", action: act }),
            })
              .then((r) => {
                if (!r.ok) showKioskToast("Requires Clere Android Kiosk app");
              })
              .catch(() => showKioskToast("Requires Clere Android Kiosk app"));
          }
        });
      });
    } catch {
      // ignore cross-origin restrictions
    }
  }

  let lastReportedVp = "";
  function reportViewport() {
    const devId = DEVICE_ID || "default-tablet";
    const { vw, vh, dpr } = getNativeViewport();
    const orient = vh > vw ? "portrait" : "landscape_cw";
    const sig = `${devId}:${vw}x${vh}@${dpr.toFixed(2)}`;
    if (sig === lastReportedVp) return;
    lastReportedVp = sig;
    fetch(`${API_BASE}/report-viewport`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ device_id: devId, vw, vh, dpr: Number(dpr.toFixed(2)), orientation: orient }),
    }).catch(() => {});
  }

  function refreshSlide(pageId, fresh = false) {
    const entry = slideMap.get(pageId);
    if (!entry) return;
    const { vw, vh, dpr } = getNativeViewport();
    lastVw = vw;
    lastVh = vh;
    const devQs = DEVICE_ID ? `&device=${encodeURIComponent(DEVICE_ID)}` : "";
    const nsQs = NATIVE_SHELL ? "&native_shell=1" : "";
    const url = `${API_BASE}/render/${encodeURIComponent(pageId)}?live=1&vw=${vw}&vh=${vh}&dpr=${dpr.toFixed(2)}${devQs}${nsQs}${fresh ? "&fresh=1" : ""}&t=${Date.now()}`;
    entry.frame.onload = () => {
      setOffline(false);
      wireFrameLinks(entry.frame);
      syncActiveSlideVideos();
    };
    entry.frame.onerror = () => setOffline(true);
    entry.frame.src = url;
  }

  function mountCarouselSlides(newPages, forceFresh = false) {
    const newIds = newPages.map((p) => p.id);
    const prevIds = Array.from(slideMap.keys());
    const structureChanged = newIds.length !== prevIds.length || newIds.some((id, i) => id !== prevIds[i]);

    if (structureChanged) {
      trackEl.innerHTML = "";
      slideMap.clear();
      pageHashes.clear();
      currentScale = 1.0;
      newPages.forEach((p) => {
        const slide = document.createElement("div");
        slide.className = "kiosk-slide";
        slide.dataset.pageId = p.id;
        const scaler = document.createElement("div");
        scaler.className = "kiosk-scaler";
        scaler.style.width = "100%";
        scaler.style.height = "100%";
        scaler.style.transform = "none";
        const frame = document.createElement("iframe");
        frame.className = "kiosk-frame";
        frame.title = p.name || p.id;
        scaler.appendChild(frame);
        slide.appendChild(scaler);
        trackEl.appendChild(slide);
        slideMap.set(p.id, { slide, scaler, frame });
        pageHashes.set(p.id, p.hash || "");
        refreshSlide(p.id, forceFresh);
      });
      return true;
    } else if (!isDragging && (!modalEl || !modalEl.open)) {
      // Only reload individual slides whose configuration changed in Clere
      newPages.forEach((p) => {
        const prevHash = pageHashes.get(p.id);
        const nextHash = p.hash || "";
        if (forceFresh || (nextHash && nextHash !== prevHash)) {
          pageHashes.set(p.id, nextHash);
          refreshSlide(p.id, true);
        }
      });
    }
    return false;
  }

  async function syncPages(forceFresh = false) {
    try {
      const devQs = DEVICE_ID ? `&device=${encodeURIComponent(DEVICE_ID)}` : "";
      const res = await fetch(`${API_BASE}/pages?t=${Date.now()}${devQs}`, { cache: "no-store" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      setOffline(false);
      if (data.display) {
        displayCfg = { ...displayCfg, ...data.display };
        document.body.classList.toggle("eink-webview", Boolean(displayCfg.eink_webview));
      }
      const allPages = Array.isArray(data.pages) ? data.pages : [];
      pages = SINGLE_PAGE_ID ? allPages.filter((p) => p.id === SINGLE_PAGE_ID) : allPages;
      if (!pages.length) return;

      const prevIdx = activeIndex;
      const now = Date.now();
      const curIdx = pages.findIndex((p) => p.id === activePageId);
      if (curIdx === -1 || now > manualPageUntil) {
        const schedIdx = pages.findIndex((p) => p.id === data.active_page_id);
        activeIndex = schedIdx >= 0 ? schedIdx : 0;
        activePageId = pages[activeIndex].id;
      } else {
        activeIndex = curIdx;
      }

      const rebuilt = mountCarouselSlides(pages, forceFresh);
      if (rebuilt || (activeIndex !== prevIdx && !isDragging)) {
        fitAllScalers();
        renderDots();
        applyTrackPosition(0, !rebuilt, prevIdx);
        syncActiveSlideVideos();
      }
      scheduleRefresh();
    } catch {
      setOffline(true);
      scheduleRefresh();
    }
  }

  function scheduleRefresh() {
    clearTimeout(refreshTimer);
    // Lightweight config-change poll every 15s (zero iframe reloads unless designer updated a page)
    refreshTimer = setTimeout(() => syncPages(false), 15000);
  }

  let dragRafId = 0;
  let pendingDragDx = 0;

  window.clereNativeRefresh = () => syncPages(true);

  function handleDragMove(rawDx, unit) {
    if (pages.length <= 1) return;
    isDragging = true;
    showDotsBriefly(0);
    const dxPx = unit === "screen" ? rawDx : rawDx * currentScale;
    pendingDragDx = dxPx;
    if (!dragRafId) {
      dragRafId = requestAnimationFrame(() => {
        dragRafId = 0;
        if (isDragging) applyTrackPosition(pendingDragDx, false);
      });
    }
  }

  function handleDragEnd(rawDx, rawVx, unit) {
    isDragging = false;
    if (dragRafId) {
      cancelAnimationFrame(dragRafId);
      dragRafId = 0;
    }
    if (pages.length <= 1) return;
    const prevIdx = activeIndex;
    const dxPx = unit === "screen" ? rawDx : rawDx * currentScale;
    const vxPx = unit === "screen" ? (rawVx || 0) : (rawVx || 0) * currentScale;
    const threshold = window.innerWidth * 0.20;
    if (dxPx < -threshold || vxPx < -0.35) {
      activeIndex = (activeIndex + 1) % pages.length;
      manualPageUntil = Date.now() + 10 * 60 * 1000;
    } else if (dxPx > threshold || vxPx > 0.35) {
      activeIndex = (activeIndex - 1 + pages.length) % pages.length;
      manualPageUntil = Date.now() + 10 * 60 * 1000;
    }
    activePageId = pages[activeIndex].id;
    renderDots();
    applyTrackPosition(0, true, prevIdx);
    showDotsBriefly(2500);
    syncActiveSlideVideos();
  }

  const modalEl = document.getElementById("km-dialog");
  const modalTitle = document.getElementById("km-title");
  const modalSub = document.getElementById("km-sub");
  const modalBody = document.getElementById("km-body");
  const modalClose = document.getElementById("km-close");

  let _supportsDisplayTransition;
  function canTransitionDisplay() {
    if (_supportsDisplayTransition !== undefined) return _supportsDisplayTransition;
    if (!window.CSS?.supports?.("transition-behavior", "allow-discrete") || !document.body) {
      return false;
    }
    const probe = document.createElement("div");
    probe.style.cssText = "transition: display 1s allow-discrete !important; display: block;";
    document.body.appendChild(probe);
    getComputedStyle(probe).display;
    probe.style.display = "none";
    _supportsDisplayTransition = getComputedStyle(probe).display === "block";
    probe.remove();
    return _supportsDisplayTransition;
  }

  function supportsTopLayerExit() {
    return window.CSS?.supports?.("overlay", "auto") && canTransitionDisplay();
  }

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }

  async function closeModal() {
    if (!modalEl || !modalEl.open) return;
    if (!supportsTopLayerExit()) {
      modalEl.setAttribute("data-closing", "");
      const anims = typeof modalEl.getAnimations === "function" ? modalEl.getAnimations({ subtree: true }) : [];
      if (anims.length > 0) {
        await Promise.race([
          Promise.allSettled(anims.map((a) => a.finished)),
          new Promise((r) => setTimeout(r, 400)),
        ]);
      }
      if (!modalEl.hasAttribute("data-closing")) return;
      modalEl.removeAttribute("data-closing");
    }
    if (modalEl.open) modalEl.close();
  }

  let activeModalEra = "glass";

  function detectWidgetEra(widgetId, fallbackWidgetType) {
    try {
      const entry = slideMap.get(activePageId);
      const doc = entry && entry.frame && entry.frame.contentDocument;
      if (doc) {
        const card = (widgetId && doc.querySelector(`.card[data-widget-id="${CSS.escape(widgetId)}"]`))
          || (fallbackWidgetType && doc.querySelector(`.card[data-widget-type="${CSS.escape(fallbackWidgetType)}"]`));
        if (card) {
          if (card.classList.contains("card-bg-solid")) return "solid";
          if (card.classList.contains("card-bg-scrim")) return "scrim";
          if (card.classList.contains("card-bg-transparent")) return "transparent";
          if (card.classList.contains("card-bg-glass")) return "glass";
        }
      }
    } catch {}
    return "glass";
  }

  function applyModalTheme(el, era) {
    if (!el) return;
    const activePage = pages[activeIndex];
    const pTheme = String((activePage && activePage.theme) || (displayCfg && displayCfg.theme) || "");
    el.classList.toggle("km-theme-mcm", pTheme.startsWith("mcm_"));
    el.classList.toggle("km-theme-mcm-light", pTheme === "mcm_light");
    el.classList.toggle("km-theme-light", pTheme === "glass_light" || pTheme === "light");
    el.classList.toggle("km-theme-antique", pTheme === "antique_os");
    el.classList.toggle("km-theme-orchard", pTheme === "orchard_os");
    for (const e of ["solid", "glass", "scrim", "transparent"]) {
      el.classList.toggle(`km-era-${e}`, era === e);
    }
  }

  function openModal(title, sub, html, eraOverride) {
    if (!modalEl) return;
    if (eraOverride) activeModalEra = eraOverride;
    applyModalTheme(modalEl, activeModalEra);
    modalEl.removeAttribute("data-closing");
    modalTitle.textContent = title || "Details";
    modalSub.textContent = sub || "";
    modalBody.innerHTML = html || "";
    if (!modalEl.open) {
      if (typeof modalEl.showModal === "function") modalEl.showModal();
      else modalEl.setAttribute("open", "");
    }
  }

  if (modalClose) modalClose.addEventListener("click", closeModal);
  if (modalEl) {
    modalEl.addEventListener("click", (ev) => {
      if (ev.target === modalEl) closeModal();
    });
    modalEl.addEventListener("cancel", (ev) => {
      ev.preventDefault();
      closeModal();
    });
  }
  function stepPage(delta) {
    if (pages.length <= 1) return;
    if (modalEl && modalEl.open) return;
    const kgEl = document.getElementById("kg-dialog");
    if (kgEl && kgEl.open) return;
    const prevIdx = activeIndex;
    activeIndex = (activeIndex + delta + pages.length) % pages.length;
    activePageId = pages[activeIndex].id;
    manualPageUntil = Date.now() + 10 * 60 * 1000;
    renderDots();
    applyTrackPosition(0, true, prevIdx);
    showDotsBriefly(2500);
    syncActiveSlideVideos();
  }

  window.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") {
      closeModal();
    } else if (ev.key === "ArrowLeft") {
      ev.preventDefault();
      stepPage(-1);
    } else if (ev.key === "ArrowRight") {
      ev.preventDefault();
      stepPage(1);
    }
  });

  async function loadAiTldrInto(boxId, payload) {
    const box = document.getElementById(boxId);
    if (!box) return;
    try {
      const r = await fetch(`${API_BASE}/ai-tldr`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const d = await r.json();
      const target = document.getElementById(boxId);
      if (!target) return;
      const bullets = Array.isArray(d.bullets) ? d.bullets.filter(Boolean) : [];
      if (bullets.length) {
        target.innerHTML = `<ul style="margin:0;padding-left:20px;display:flex;flex-direction:column;gap:8px;font-size:16px;line-height:1.5;">${bullets.map((b) => `<li>${esc(b)}</li>`).join("")}</ul>`;
      } else if (d.error) {
        target.innerHTML = `<div style="opacity:0.7;font-size:14px;">${esc(d.error)}</div>`;
      } else {
        target.innerHTML = '<div style="opacity:0.65;font-size:14px;">No AI summary available for this item.</div>';
      }
    } catch {
      const target = document.getElementById(boxId);
      if (target) target.innerHTML = '<div style="opacity:0.65;font-size:14px;">AI summary unavailable right now.</div>';
    }
  }

  function renderArticleModal(data, idx) {
    const items = Array.isArray(data.all_items) && data.all_items.length ? data.all_items : [data];
    const i = Math.max(0, Math.min(items.length - 1, idx));
    const cur = items[i] || data;
    const url = cur.url || data.url || "";
    const hasPrev = i > 0;
    const hasNext = i < items.length - 1;
    const aiBoxId = `km-ai-tldr-${Date.now()}`;
    const aiHtml = data.ai_enabled
      ? `<div style="padding:14px 18px;border-radius:14px;background:rgba(56,189,248,0.10);border:1px solid rgba(56,189,248,0.32);">
           <div style="font-size:12px;font-weight:800;letter-spacing:0.08em;text-transform:uppercase;color:#38bdf8;margin-bottom:8px;">AI TL;DR</div>
           <div id="${aiBoxId}">
             <div class="km-shimmer" aria-label="Generating AI summary">
               <div class="km-shimmer-line" style="width:94%;"></div>
               <div class="km-shimmer-line" style="width:86%;"></div>
               <div class="km-shimmer-line" style="width:68%;"></div>
             </div>
           </div>
         </div>`
      : "";
    const qrSvg = cur.qr_svg || (i === Number(data.active_index || 0) ? data.qr_svg : "") || "";
    const qrHtml = qrSvg
      ? `<div class="km-qr-handoff">
           <div class="km-qr-box" aria-hidden="true">${qrSvg}</div>
           <div>
             <div style="font-size:13px;font-weight:800;letter-spacing:0.03em;">Read full article on your phone</div>
             <div style="font-size:12px;opacity:0.72;margin-top:3px;">Scan with your camera to open the full story without leaving the kiosk.</div>
           </div>
         </div>`
      : "";
    const navHtml = `
      <div class="km-actions">
        <div style="display:flex;gap:8px;">
          <button type="button" class="km-btn" id="km-art-prev" ${hasPrev ? "" : "disabled"}>Prev</button>
          <button type="button" class="km-btn" id="km-art-next" ${hasNext ? "" : "disabled"}>Next</button>
        </div>
        <button type="button" class="km-btn" id="km-art-done">Close</button>
      </div>
    `;
    const summaryTxt = (cur.summary || "").trim();
    const summaryHtml = summaryTxt
      ? `<div class="km-art-summary">${esc(summaryTxt)}</div>`
      : (data.ai_enabled ? "" : '<div class="km-art-summary" style="opacity:0.7;">No summary provided by feed.</div>');
    openModal(
      cur.title || "Headline",
      [cur.source || data.source, items.length > 1 ? `${i + 1} of ${items.length}` : ""].filter(Boolean).join(" · "),
      `${aiHtml}${summaryHtml}${qrHtml}${navHtml}`
    );
    const doneBtn = document.getElementById("km-art-done");
    if (doneBtn) doneBtn.addEventListener("click", closeModal);
    if (data.ai_enabled) {
      loadAiTldrInto(aiBoxId, {
        kind: "article",
        title: cur.title || "",
        url,
        summary: cur.summary || "",
      });
    }
    const prevBtn = document.getElementById("km-art-prev");
    const nextBtn = document.getElementById("km-art-next");
    if (prevBtn && hasPrev) prevBtn.addEventListener("click", () => renderArticleModal(data, i - 1));
    if (nextBtn && hasNext) nextBtn.addEventListener("click", () => renderArticleModal(data, i + 1));
  }

  function renderEventModal(data, idx) {
    const items = Array.isArray(data.all_events) && data.all_events.length ? data.all_events : [];
    if (!items.length) return;
    const i = Math.max(0, Math.min(items.length - 1, idx));
    const cur = items[i];
    const hasPrev = i > 0;
    const hasNext = i < items.length - 1;
    const whenTxt = [cur.date_label, cur.time_label].filter(Boolean).join(" · ");
    const pills = [
      whenTxt ? `<span style="display:inline-flex;align-items:center;padding:4px 10px;border-radius:999px;background:rgba(56,189,248,0.16);border:1px solid rgba(56,189,248,0.38);color:#38bdf8;font-size:12.5px;font-weight:800;">${esc(whenTxt)}</span>` : "",
      cur.category ? `<span style="display:inline-flex;align-items:center;padding:4px 10px;border-radius:999px;background:rgba(148,163,184,0.16);border:1px solid rgba(148,163,184,0.32);font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:0.04em;">${esc(cur.category)}</span>` : "",
    ].filter(Boolean).join("");
    const metaRow = pills ? `<div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin-bottom:10px;">${pills}</div>` : "";
    const venueHtml = cur.venue
      ? `<div style="font-size:14px;opacity:0.86;margin-bottom:10px;"><strong>Location:</strong> ${esc(cur.venue)}</div>`
      : "";
    const descTxt = (cur.description || "").trim();
    const descHtml = descTxt
      ? `<div class="km-art-summary">${esc(descTxt)}</div>`
      : `<div class="km-art-summary" style="opacity:0.7;">No additional details provided by event feed.</div>`;
    const qrHtml = cur.qr_svg
      ? `<div class="km-qr-handoff">
           <div class="km-qr-box" aria-hidden="true">${cur.qr_svg}</div>
           <div>
             <div style="font-size:13px;font-weight:800;letter-spacing:0.03em;">Open event details on your phone</div>
             <div style="font-size:12px;opacity:0.72;margin-top:3px;">Scan with your camera for directions, tickets, or full event info.</div>
           </div>
         </div>`
      : "";
    const navHtml = `
      <div class="km-actions">
        <div style="display:flex;gap:8px;">
          <button type="button" class="km-btn" id="km-ev-prev" ${hasPrev ? "" : "disabled"}>Prev</button>
          <button type="button" class="km-btn" id="km-ev-next" ${hasNext ? "" : "disabled"}>Next</button>
        </div>
        <button type="button" class="km-btn" id="km-ev-done">Close</button>
      </div>
    `;
    const sub = [data.location, items.length > 1 ? `${i + 1} of ${items.length}` : ""].filter(Boolean).join(" · ");
    openModal(cur.title || "Local Event", sub, `${metaRow}${venueHtml}${descHtml}${qrHtml}${navHtml}`);
    const doneBtn = document.getElementById("km-ev-done");
    if (doneBtn) doneBtn.addEventListener("click", closeModal);
    const prevBtn = document.getElementById("km-ev-prev");
    const nextBtn = document.getElementById("km-ev-next");
    if (prevBtn && hasPrev) prevBtn.addEventListener("click", () => renderEventModal(data, i - 1));
    if (nextBtn && hasNext) nextBtn.addEventListener("click", () => renderEventModal(data, i + 1));
  }

  async function handleWidgetInteract(msg) {
    if (!activePageId || !msg.widgetId) return;
    activeModalEra = detectWidgetEra(msg.widgetId);
    if (msg.widgetType !== "todos") {
      openModal("Loading…", "", '<div style="opacity:0.75;font-size:15px;">Fetching details…</div>', activeModalEra);
    }
    try {
      const res = await fetch(`${API_BASE}/interact`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          page_id: activePageId,
          widget_id: msg.widgetId,
          item_index: Number(msg.itemIndex || 0),
        }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if (data.type === "refresh") {
        closeModal();
        refreshSlide(activePageId, true);
        return;
      }
      if (data.type === "sky_detail") {
        const sun = data.sun || {};
        const moon = data.moon || {};
        const air = data.air || {};
        const aqiVal = air.us_aqi;
        const aqiColor = aqiVal == null ? "#94a3b8" : (aqiVal <= 50 ? "#34d399" : (aqiVal <= 100 ? "#fbbf24" : (aqiVal <= 150 ? "#fb923c" : "#fb7185")));
        const aqiPct = aqiVal == null ? 0 : Math.min(100, Math.round((aqiVal / 200) * 100));
        const aqiAdvice = aqiVal == null ? "Air quality data unavailable."
          : (aqiVal <= 50 ? "Clean air — ideal for outdoor activities."
          : (aqiVal <= 100 ? "Acceptable air quality; unusually sensitive individuals should monitor symptoms."
          : (aqiVal <= 150 ? "Sensitive groups should consider reducing prolonged outdoor exertion."
          : "Unhealthy air quality — limit outdoor activity.")));

        // Build glowing daylight arc SVG
        const pRaw = typeof sun.progress === "number" ? sun.progress : -1;
        const pClamped = Math.max(0, Math.min(1, pRaw));
        const theta = Math.PI * (1 - pClamped);
        const sx = 160 + 120 * Math.cos(theta);
        const sy = 112 - 84 * Math.sin(theta);
        const sunDot = sun.is_daylight
          ? `<circle cx="${sx.toFixed(1)}" cy="${sy.toFixed(1)}" r="10" fill="#fbbf24" stroke="#fef3c7" stroke-width="3"/>
             <circle cx="${sx.toFixed(1)}" cy="${sy.toFixed(1)}" r="18" fill="rgba(251,191,36,0.22)"/>`
          : `<text x="160" y="68" text-anchor="middle" fill="rgba(203,213,225,0.65)" font-size="13" font-weight="700">Sun Below Horizon</text>`;
        const sunArcSvg = `
          <svg viewBox="0 0 320 130" style="width:100%;max-width:340px;height:auto;display:block;margin:0 auto;">
            <line x1="22" y1="112" x2="298" y2="112" stroke="rgba(255,255,255,0.18)" stroke-width="1.5" stroke-dasharray="4 4"/>
            <path d="M 40 112 A 120 84 0 0 1 280 112" fill="none" stroke="rgba(251,191,36,0.30)" stroke-width="3" stroke-dasharray="5 5"/>
            ${sun.is_daylight ? `<path d="M 40 112 A 120 84 0 0 1 ${sx.toFixed(1)} ${sy.toFixed(1)}" fill="none" stroke="#fbbf24" stroke-width="3.5"/>` : ""}
            ${sunDot}
            <text x="40" y="127" text-anchor="middle" fill="#cbd5e1" font-size="11" font-weight="700">${esc(sun.sunrise || "--")}</text>
            <text x="160" y="127" text-anchor="middle" fill="#94a3b8" font-size="11" font-weight="600">Noon ${esc(sun.solar_noon || "--")}</text>
            <text x="280" y="127" text-anchor="middle" fill="#cbd5e1" font-size="11" font-weight="700">${esc(sun.sunset || "--")}</text>
          </svg>
        `;

        const html = `
          <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:14px;">
            <div style="padding:16px 18px;border-radius:16px;background:rgba(251,191,36,0.08);border:1px solid rgba(251,191,36,0.24);">
              <div style="font-size:12px;font-weight:800;letter-spacing:0.08em;text-transform:uppercase;color:#fbbf24;margin-bottom:8px;">Solar Path &amp; Daylight</div>
              ${sunArcSvg}
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:12px;font-size:13px;">
                <div><div style="opacity:0.68;font-size:11px;text-transform:uppercase;">Daylight</div><strong>${esc(sun.daylight || "--")}</strong></div>
                <div><div style="opacity:0.68;font-size:11px;text-transform:uppercase;">Golden Hour</div><strong>${esc(sun.golden_hour || "--")}</strong></div>
              </div>
            </div>

            <div style="padding:16px 18px;border-radius:16px;background:rgba(129,140,248,0.09);border:1px solid rgba(129,140,248,0.26);display:flex;flex-direction:column;justify-content:space-between;gap:12px;">
              <div style="font-size:12px;font-weight:800;letter-spacing:0.08em;text-transform:uppercase;color:#a5b4fc;">Lunar Cycle</div>
              <div style="display:flex;align-items:center;gap:16px;">
                <div style="width:74px;height:74px;flex:0 0 auto;filter:drop-shadow(0 0 12px rgba(165,180,252,0.35));">${moon.svg || ""}</div>
                <div>
                  <div style="font-size:21px;font-weight:800;">${esc(moon.name || "--")}</div>
                  <div style="font-size:14px;color:rgba(226,232,240,0.82);margin-top:2px;">${esc(moon.illumination ?? "--")}% illuminated · Day ${esc(moon.age_days ?? "--")} of 29.5</div>
                </div>
              </div>
              <div style="display:grid;grid-template-columns:1fr 1fr;gap:10px;font-size:13px;border-top:1px solid rgba(255,255,255,0.10);padding-top:10px;">
                <div><div style="opacity:0.68;font-size:11px;text-transform:uppercase;">Next Full Moon</div><strong>${moon.days_to_full != null ? `in ${esc(moon.days_to_full)}d` : "--"}</strong></div>
                <div><div style="opacity:0.68;font-size:11px;text-transform:uppercase;">Next New Moon</div><strong>${moon.days_to_new != null ? `in ${esc(moon.days_to_new)}d` : "--"}</strong></div>
              </div>
            </div>
          </div>

          <div style="padding:16px 18px;border-radius:16px;background:rgba(255,255,255,0.05);border:1px solid rgba(255,255,255,0.12);">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:10px;">
              <div style="font-size:12px;font-weight:800;letter-spacing:0.08em;text-transform:uppercase;color:${aqiColor};">Air Quality &amp; UV</div>
              <span style="padding:4px 12px;border-radius:999px;font-size:13px;font-weight:800;background:rgba(255,255,255,0.08);border:1px solid ${aqiColor};color:${aqiColor};">US AQI ${esc(aqiVal ?? "--")} · ${esc(air.aqi_label || "--")}</span>
            </div>
            <div style="height:8px;border-radius:999px;background:linear-gradient(90deg,#34d399 0%,#fbbf24 35%,#fb923c 65%,#fb7185 100%);position:relative;margin-bottom:12px;">
              <div style="position:absolute;top:-4px;left:calc(${aqiPct}% - 8px);width:16px;height:16px;border-radius:50%;background:#ffffff;border:3px solid #0f172a;box-shadow:0 0 8px rgba(0,0,0,0.6);"></div>
            </div>
            <div style="font-size:13.5px;color:rgba(226,232,240,0.85);margin-bottom:12px;">${esc(aqiAdvice)}</div>
            <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:10px;font-size:13px;border-top:1px solid rgba(255,255,255,0.10);padding-top:10px;">
              <div><div style="opacity:0.68;font-size:11px;text-transform:uppercase;">UV Now / Max</div><strong>${esc(air.uv_now ?? "--")} / ${esc(air.uv_max ?? "--")}</strong></div>
              <div><div style="opacity:0.68;font-size:11px;text-transform:uppercase;">PM 2.5</div><strong>${air.pm25 != null ? `${esc(air.pm25)} µg/m³` : "--"}</strong></div>
              <div><div style="opacity:0.68;font-size:11px;text-transform:uppercase;">PM 10</div><strong>${air.pm10 != null ? `${esc(air.pm10)} µg/m³` : "--"}</strong></div>
              <div><div style="opacity:0.68;font-size:11px;text-transform:uppercase;">Ozone (O₃)</div><strong>${air.ozone != null ? `${esc(air.ozone)} µg/m³` : "--"}</strong></div>
            </div>
          </div>
        `;
        openModal(data.title || "Sky & Air Quality", "Solar Arc, Lunar Cycle & Pollutants", html);
        return;
      }
      if (data.type === "weather_detail") {
        const c = data.current || {};
        const u = c.unit_sym || "°F";
        const hero = `
          <div class="km-wx-hero">
            <div style="display:flex;align-items:baseline;gap:16px;">
              <div class="km-wx-temp">${esc(c.temp ?? "--")}${esc(u)}</div>
              <div class="km-wx-cond">${esc(c.condition || "")}</div>
            </div>
            <div class="km-wx-meta">
              ${c.feels_like != null ? `<span>Feels ${esc(c.feels_like)}${esc(u)}</span>` : ""}
              ${c.humidity != null ? `<span>Humidity ${esc(c.humidity)}%</span>` : ""}
              ${c.wind != null ? `<span>Wind ${esc(c.wind)} ${esc(c.wind_sym || "mph")}</span>` : ""}
            </div>
          </div>
        `;
        const wxIconSvg = (kind) => {
          const k = String(kind || "").toLowerCase();
          if (k.includes("sun") || k.includes("clear")) return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.93 4.93l1.41 1.41m11.32 11.32 1.41 1.41M2 12h2m16 0h2M4.93 19.07l1.41-1.41m11.32-11.32 1.41-1.41"/></svg>';
          if (k.includes("snow")) return '<svg viewBox="0 0 24 24" fill="none" stroke="#93c5fd" stroke-width="2" stroke-linecap="round"><path d="M6.5 15h11a4 4 0 0 0 .8-7.9A5.5 5.5 0 0 0 7 6a4 4 0 0 0-.5 9Z"/><path d="M9 19h.01M12 21h.01M15 19h.01" stroke-width="3"/></svg>';
          if (k.includes("rain") || k.includes("shower") || k.includes("drizzle")) return '<svg viewBox="0 0 24 24" fill="none" stroke="#38bdf8" stroke-width="2" stroke-linecap="round"><path d="M6.5 15h11a4 4 0 0 0 .8-7.9A5.5 5.5 0 0 0 7 6a4 4 0 0 0-.5 9Z"/><path d="M8 18v3m4-3v3m4-3v3"/></svg>';
          if (k.includes("storm") || k.includes("thunder")) return '<svg viewBox="0 0 24 24" fill="none" stroke="#fbbf24" stroke-width="2" stroke-linecap="round"><path d="M6.5 15h11a4 4 0 0 0 .8-7.9A5.5 5.5 0 0 0 7 6a4 4 0 0 0-.5 9Z"/><path d="M13 15l-2 4h3l-2 4"/></svg>';
          return '<svg viewBox="0 0 24 24" fill="none" stroke="#cbd5e1" stroke-width="2" stroke-linecap="round"><path d="M6.5 16h11a4 4 0 0 0 .8-7.9A5.5 5.5 0 0 0 7 7a4 4 0 0 0-.5 9Z"/></svg>';
        };
        const dropSvg = '<svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor" style="vertical-align:-1px;margin-right:3px;" aria-hidden="true"><path d="M12 2.69l5.66 5.66a8 8 0 1 1-11.31 0z"/></svg>';
        const hrs = (data.hourly || []).map((h) => `
          <div class="km-hr-pill">
            <div class="km-hr-time">${esc(h.label || h.hour || "")}</div>
            <div class="km-hr-t">${esc(h.temp ?? "--")}°</div>
            <div class="km-hr-p">${(h.precip || 0) >= 10 ? `${dropSvg}${esc(h.precip)}%` : ""}</div>
          </div>
        `).join("");
        const days = (data.daily || []).map((d) => `
          <div class="km-day-row">
            <strong>${esc(d.day || "")}</strong>
            <span class="km-day-ico" aria-hidden="true">${wxIconSvg(d.icon || d.condition)}</span>
            <span style="opacity:0.86;">${esc(d.condition || "")}</span>
            <span style="color:#38bdf8;font-weight:700;white-space:nowrap;">${(d.precip || 0) >= 10 ? `${dropSvg}${esc(d.precip)}%` : ""}</span>
            <span style="text-align:right;white-space:nowrap;"><strong>${esc(d.high)}°</strong> <span style="opacity:0.65;">/ ${esc(d.low)}°</span></span>
          </div>
        `).join("");
        openModal(
          data.title || "Weather Forecast",
          "Hourly & 7-Day Outlook",
          `${hero}${hrs ? `<div class="km-hr-strip">${hrs}</div>` : ""}${days ? `<div class="km-day-list">${days}</div>` : ""}`
        );
        return;
      }
      if (data.type === "article") {
        renderArticleModal(data, Number(data.active_index || 0));
        return;
      }
      if (data.type === "local_event") {
        renderEventModal(data, Number(data.active_index || 0));
        return;
      }
      if (data.type === "calendar_detail") {
        const evs = (data.events || []).map((e) => `
          <div class="km-list-item">
            <div>
              <div style="font-weight:700;font-size:16px;">${esc(e.summary || e.title || "Event")}</div>
              ${e.location ? `<div style="font-size:13px;opacity:0.72;">${esc(e.location)}</div>` : ""}
            </div>
            <div style="font-size:13px;color:#38bdf8;font-weight:700;white-space:nowrap;">${esc(e.when || e.start || "")}</div>
          </div>
        `).join("") || '<div style="opacity:0.75;">No upcoming events.</div>';
        openModal(data.title || "Upcoming Schedule", "", evs);
        return;
      }
      if (data.type === "stock_detail") {
        const quotes = data.quotes || [];
        const activeQ = quotes[Number(data.active_index || 0)] || quotes[0];
        const aiBoxId = `km-ai-stk-${Date.now()}`;
        const aiHtml = (data.ai_enabled && activeQ && activeQ.symbol)
          ? `<div style="padding:14px 18px;border-radius:14px;background:rgba(56,189,248,0.10);border:1px solid rgba(56,189,248,0.32);">
               <div style="font-size:12px;font-weight:800;letter-spacing:0.08em;text-transform:uppercase;color:#38bdf8;margin-bottom:8px;">AI Market Brief · ${esc(activeQ.symbol)}</div>
               <div id="${aiBoxId}" style="font-size:15px;opacity:0.82;">Generating AI market brief…</div>
             </div>`
          : "";
        const qs = quotes.map((q) => {
          const chg = Number(q.change_pct ?? q.pct ?? 0);
          const clr = chg >= 0 ? "#34d399" : "#fb7185";
          return `
            <div class="km-list-item">
              <div>
                <div style="font-weight:800;font-size:17px;">${esc(q.symbol || "")}</div>
                <div style="font-size:13px;opacity:0.72;">${esc(q.name || "")}</div>
              </div>
              <div style="text-align:right;">
                <div style="font-weight:800;font-size:18px;">${esc(q.price ?? "--")}</div>
                <div style="font-size:13px;font-weight:700;color:${clr};">${chg >= 0 ? "+" : ""}${chg.toFixed(2)}%</div>
              </div>
            </div>
          `;
        }).join("") || '<div style="opacity:0.75;">No market quotes available.</div>';
        openModal(data.title || "Markets", "", `${aiHtml}${qs}`);
        if (data.ai_enabled && activeQ && activeQ.symbol) {
          loadAiTldrInto(aiBoxId, { kind: "stock", symbol: activeQ.symbol });
        }
        return;
      }
      if (data.type === "photo") {
        if (data.data_uri) {
          openModal(
            data.title || "Artwork",
            data.source || "",
            `<img class="km-cam-img" src="${esc(data.data_uri)}" alt="${esc(data.caption || data.title || "Artwork")}" style="max-height:66vh;object-fit:contain;background:rgba(0,0,0,0.35);">
             ${data.caption ? `<div style="font-size:15px;line-height:1.5;opacity:0.88;text-align:center;">${esc(data.caption)}</div>` : ""}`
          );
        } else {
          openModal(data.title || "Artwork", "", `<div style="opacity:0.75;">${esc(data.error || "Artwork unavailable.")}</div>`);
        }
        return;
      }
      if (data.type === "camera") {
        if (data.data_uri) {
          openModal(
            data.title || "Camera",
            data.captured_at ? `Captured ${data.captured_at}` : "",
            `<img class="km-cam-img" src="${esc(data.data_uri)}" alt="Camera Snapshot">
             <div class="km-actions"><span></span><button type="button" class="km-btn km-btn-primary" id="km-cam-ref">Refresh Snapshot</button></div>`
          );
          const refBtn = document.getElementById("km-cam-ref");
          if (refBtn) refBtn.addEventListener("click", () => handleWidgetInteract({ ...msg, fresh: true }));
        } else {
          openModal(data.title || "Camera", "", `<div style="opacity:0.75;">${esc(data.error || "Camera snapshot unavailable.")}</div>`);
        }
        return;
      }
      if (data.type === "text_detail") {
        const ansHtml = data.answer
          ? `<div style="margin-top:10px;">
               <button type="button" class="km-btn km-btn-primary" id="km-reveal-ans">Reveal Answer</button>
               <div id="km-ans-box" style="display:none;margin-top:12px;padding:14px 16px;border-radius:12px;background:rgba(52,211,153,0.14);border:1px solid rgba(52,211,153,0.35);font-size:16px;font-weight:700;">${esc(data.answer)}${data.detail ? `<div style="font-weight:400;margin-top:6px;opacity:0.85;">${esc(data.detail)}</div>` : ""}</div>
             </div>`
          : "";
        openModal(
          data.title || "Details",
          data.subtitle || "",
          `<div class="km-art-summary">${esc(data.body || "")}</div>${ansHtml}`
        );
        const revBtn = document.getElementById("km-reveal-ans");
        const ansBox = document.getElementById("km-ans-box");
        if (revBtn && ansBox) {
          revBtn.addEventListener("click", () => {
            revBtn.style.display = "none";
            ansBox.style.display = "block";
          });
        }
        return;
      }
      closeModal();
    } catch {
      closeModal();
    }
  }

  function notifyGameStatsUpdated() {
    slideMap.forEach(({ frame }) => {
      try {
        if (frame && frame.contentWindow) {
          frame.contentWindow.postMessage({ type: "kiosk-games-stats-refresh" }, "*");
        }
      } catch {}
    });
  }

  function broadcastHueSync(itemId, item) {
    if (!itemId || !item) return;
    slideMap.forEach(({ frame }) => {
      try {
        if (frame && frame.contentWindow) {
          frame.contentWindow.postMessage({ type: "kiosk-hue-sync", item_id: itemId, item }, "*");
        }
      } catch {}
    });
  }

  function hueSwatchesHtml(it) {
    if (!it.supports_color && !it.supports_color_temp) return "";
    const parts = [];
    if (it.supports_color_temp) {
      const minK = Number(it.min_kelvin) || 2000;
      const maxK = Number(it.max_kelvin) || 6500;
      [
        [Math.max(minK, 2200), "#ffb35c", "Candle"],
        [Math.max(minK, Math.min(maxK, 2900)), "#ffd89b", "Warm"],
        [Math.min(maxK, 5500), "#eef6ff", "Daylight"],
      ].forEach(([k, hex, lbl]) => {
        parts.push(`<button type="button" class="km-hue-swatch" data-hue-iid="${esc(it.item_id)}" data-hue-kelvin="${k}" title="${lbl}" aria-label="${lbl}" style="background:${hex};"></button>`);
      });
    }
    if (it.supports_color) {
      [
        ["232,93,58", "#e85d3a", "Terracotta"],
        ["245,158,11", "#f59e0b", "Amber"],
        ["16,185,129", "#10b981", "Emerald"],
        ["56,189,248", "#38bdf8", "Cyan"],
        ["168,85,247", "#a855f7", "Violet"],
      ].forEach(([rgb, hex, lbl]) => {
        parts.push(`<button type="button" class="km-hue-swatch" data-hue-iid="${esc(it.item_id)}" data-hue-rgb="${rgb}" title="${lbl}" aria-label="${lbl}" style="background:${hex};"></button>`);
      });
    }
    return parts.length ? `<div class="km-hue-swatches">${parts.join("")}</div>` : "";
  }

  function hueModalSliderHtml(iid, label, pct) {
    const v = Math.max(0, Math.min(100, Math.round(Number(pct) || 0)));
    const sunSvg = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>';
    return `<div class="km-hue-slider-wrap${v <= 0 ? " is-off" : ""}" role="slider" tabindex="0" aria-label="${esc(label)} brightness" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${v}" data-hue-slider="${esc(iid)}" style="--pct:${v};"><div class="km-hue-slider-fill"><div class="km-hue-slider-thumb" aria-hidden="true">${sunSvg}</div></div></div>`;
  }

  function hueCardColorAttrs(it) {
    const rgb = Array.isArray(it && it.rgb_color) && it.rgb_color.length === 3 ? it.rgb_color : null;
    const grads = Array.isArray(it && it.gradient_colors)
      ? it.gradient_colors.filter((c) => Array.isArray(c) && c.length === 3)
      : [];
    const parts = [];
    if (rgb) parts.push(`--km-rgb:${rgb[0]},${rgb[1]},${rgb[2]};`);
    const hasGrad = !!(it && it.is_on && grads.length >= 2);
    if (hasGrad) {
      const stops = grads.map((c) => `rgb(${c[0]},${c[1]},${c[2]})`).join(",");
      parts.push(`--km-grad:linear-gradient(90deg,${stops});`);
    }
    return {
      style: parts.length ? ` style="${parts.join("")}"` : "",
      cls: hasGrad ? " km-has-grad" : "",
    };
  }

  function applyHueCardColorEl(el, updated) {
    if (!el || !updated) return;
    el.classList.toggle("is-on", !!updated.is_on);
    if (Array.isArray(updated.rgb_color) && updated.rgb_color.length === 3) {
      el.style.setProperty("--km-rgb", `${updated.rgb_color[0]},${updated.rgb_color[1]},${updated.rgb_color[2]}`);
    }
    const grads = Array.isArray(updated.gradient_colors)
      ? updated.gradient_colors.filter((c) => Array.isArray(c) && c.length === 3)
      : [];
    if (updated.is_on && grads.length >= 2) {
      const stops = grads.map((c) => `rgb(${c[0]},${c[1]},${c[2]})`).join(",");
      el.style.setProperty("--km-grad", `linear-gradient(90deg,${stops})`);
      el.classList.add("km-has-grad");
    } else {
      el.classList.remove("km-has-grad");
    }
  }

  function renderHueDetailModal(item) {
    const bri = item.is_on ? Math.round(Number(item.brightness_pct ?? 100)) : 0;
    const subParts = [item.subtitle || (item.kind || "").toUpperCase()];
    const mainSlider = item.supports_brightness
      ? hueModalSliderHtml(item.item_id, item.label, bri)
      : "";
    const mainSwatches = hueSwatchesHtml(item);
    const mainCol = hueCardColorAttrs(item);

    const scenes = Array.isArray(item.scenes) ? item.scenes : [];
    const scenesHtml = scenes.length
      ? `<div>
           <div class="km-hue-sec-lbl">Scenes (${scenes.length})</div>
           <div class="km-hue-scenes">
             ${scenes.map((sc) => `<button type="button" class="km-hue-scene${sc.is_active ? " active" : ""}" data-hue-scene="${esc(sc.scene_id)}" data-hue-iid="${esc(item.item_id)}">${esc(sc.name)}</button>`).join("")}
           </div>
         </div>`
      : "";

    const children = Array.isArray(item.member_lights) ? item.member_lights : [];
    const childrenHtml = children.length
      ? `<div>
           <div class="km-hue-sec-lbl">Lights &amp; Plugs (${children.length})</div>
           <div class="km-hue-children">
             ${children.map((ch) => {
               const cbri = ch.is_on ? Math.round(Number(ch.brightness_pct ?? 100)) : 0;
               const cSlider = ch.supports_brightness
                 ? hueModalSliderHtml(ch.item_id, ch.label, cbri)
                 : "";
               const cCol = hueCardColorAttrs(ch);
               return `
                 <div class="km-hue-child${ch.is_on ? " is-on" : ""}${cCol.cls}" data-hue-card="${esc(ch.item_id)}"${cCol.style}>
                   <div class="km-hue-row-top">
                     <div>
                       <div class="km-hue-name">${esc(ch.label)}</div>
                       <div class="km-hue-val" data-hue-val="${esc(ch.item_id)}">${esc(ch.value || (ch.is_on ? "On" : "Off"))}</div>
                     </div>
                     <button type="button" class="km-hue-switch${ch.is_on ? " on" : ""}" data-hue-toggle="${esc(ch.item_id)}" aria-label="Toggle ${esc(ch.label)}"></button>
                   </div>
                   ${cSlider}
                   ${hueSwatchesHtml(ch)}
                 </div>`;
             }).join("")}
           </div>
         </div>`
      : "";

    const bodyHtml = `
      <div class="km-hue-wrap" id="km-hue-root">
        <div class="km-hue-main${item.is_on ? " is-on" : ""}${mainCol.cls}" data-hue-card="${esc(item.item_id)}"${mainCol.style}>
          <div class="km-hue-row-top">
            <div>
              <div class="km-hue-name">${esc(item.label)}</div>
              <div class="km-hue-val" data-hue-val="${esc(item.item_id)}">${esc(item.value || (item.is_on ? "On" : "Off"))}</div>
            </div>
            <button type="button" class="km-hue-switch${item.is_on ? " on" : ""}" data-hue-toggle="${esc(item.item_id)}" aria-label="Toggle ${esc(item.label)}"></button>
          </div>
          ${mainSlider}
          ${mainSwatches}
        </div>
        ${scenesHtml}
        ${childrenHtml}
      </div>
    `;
    openModal(item.label || "Philips Hue", subParts.join(" · "), bodyHtml);

    const root = document.getElementById("km-hue-root");
    if (!root) return;
    const syncCardDom = (iid, updated) => {
      if (!updated) return;
      const cardEl = root.querySelector(`[data-hue-card="${CSS.escape(iid)}"]`);
      if (cardEl) applyHueCardColorEl(cardEl, updated);
      const valEl = root.querySelector(`[data-hue-val="${CSS.escape(iid)}"]`);
      if (valEl) valEl.textContent = updated.value || (updated.is_on ? "On" : "Off");
      const swEl = root.querySelector(`[data-hue-toggle="${CSS.escape(iid)}"]`);
      if (swEl) swEl.classList.toggle("on", !!updated.is_on);
      const slEl = root.querySelector(`[data-hue-slider="${CSS.escape(iid)}"]`);
      if (slEl && slEl.dataset.dragging !== "1") {
        const pct = updated.is_on ? Math.round(Number(updated.brightness_pct ?? 100)) : 0;
        slEl.style.setProperty("--pct", String(pct));
        slEl.setAttribute("aria-valuenow", String(pct));
        slEl.classList.toggle("is-off", pct <= 0);
      }
      broadcastHueSync(iid, updated);
    };

    const refreshParentDetail = async () => {
      try {
        const r = await fetch(`${API_BASE}/hue/detail?item_id=${encodeURIComponent(item.item_id)}`, { cache: "no-store" });
        const d = r.ok ? await r.json() : null;
        if (d && d.item) {
          syncCardDom(item.item_id, d.item);
          (d.item.member_lights || []).forEach((ch) => syncCardDom(ch.item_id, ch));
          if (Array.isArray(d.item.scenes)) {
            const act = {};
            d.item.scenes.forEach((s) => { act[s.scene_id] = !!s.is_active; });
            root.querySelectorAll("[data-hue-scene]").forEach((btn) => {
              btn.classList.toggle("active", !!act[btn.getAttribute("data-hue-scene")]);
            });
          }
        }
      } catch {}
    };

    root.querySelectorAll("[data-hue-toggle]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const iid = btn.getAttribute("data-hue-toggle");
        btn.classList.toggle("on");
        try {
          const r = await fetch(`${API_BASE}/hue/toggle`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ item_id: iid }),
          });
          const d = r.ok ? await r.json() : null;
          if (d && d.item) syncCardDom(iid, d.item);
          if (item.kind === "room" || item.kind === "zone" || item.kind === "master") {
            setTimeout(refreshParentDetail, 260);
          }
        } catch {}
      });
    });

    const sliderTimers = {};
    root.querySelectorAll("[data-hue-slider]").forEach((wrap) => {
      const iid = wrap.getAttribute("data-hue-slider");
      let activePid = null;
      let lastV = Number(wrap.getAttribute("aria-valuenow")) || 0;

      const calcPct = (clientX) => {
        const rect = wrap.getBoundingClientRect();
        if (rect.width <= 1) return lastV;
        const h = rect.height || 44;
        const minX = rect.left + h * 0.5;
        const maxX = rect.right - h * 0.5;
        const ratio = maxX > minX ? (clientX - minX) / (maxX - minX) : (clientX - rect.left) / rect.width;
        return Math.max(0, Math.min(100, Math.round(ratio * 100)));
      };

      const renderVal = (v) => {
        lastV = v;
        wrap.style.setProperty("--pct", String(v));
        wrap.setAttribute("aria-valuenow", String(v));
        wrap.classList.toggle("is-off", v <= 0);
        const valEl = root.querySelector(`[data-hue-val="${CSS.escape(iid)}"]`);
        if (valEl) valEl.textContent = v > 0 ? `On · ${v}%` : "Off";
        const swEl = root.querySelector(`[data-hue-toggle="${CSS.escape(iid)}"]`);
        if (swEl) swEl.classList.toggle("on", v > 0);
      };

      const commitVal = (v) => {
        clearTimeout(sliderTimers[iid]);
        sliderTimers[iid] = setTimeout(async () => {
          try {
            const r = await fetch(`${API_BASE}/hue/control`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ item_id: iid, action: "set_brightness", brightness_pct: v }),
            });
            const d = r.ok ? await r.json() : null;
            if (d && d.item) syncCardDom(iid, d.item);
            if (item.kind === "room" || item.kind === "zone" || item.kind === "master") {
              setTimeout(refreshParentDetail, 260);
            }
          } catch {}
        }, 120);
      };

      wrap.addEventListener("pointerdown", (e) => {
        e.preventDefault();
        activePid = e.pointerId;
        wrap.dataset.dragging = "1";
        try { wrap.setPointerCapture(e.pointerId); } catch {}
        renderVal(calcPct(e.clientX));
      });
      wrap.addEventListener("pointermove", (e) => {
        if (activePid === null || e.pointerId !== activePid) return;
        renderVal(calcPct(e.clientX));
      });
      const finish = (e) => {
        if (activePid === null || (e && e.pointerId !== undefined && e.pointerId !== activePid)) return;
        activePid = null;
        wrap.dataset.dragging = "0";
        try { if (e && e.pointerId !== undefined) wrap.releasePointerCapture(e.pointerId); } catch {}
        commitVal(lastV);
      };
      wrap.addEventListener("pointerup", finish);
      wrap.addEventListener("pointercancel", finish);
    });

    root.querySelectorAll("[data-hue-scene]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const iid = btn.getAttribute("data-hue-iid");
        const sid = btn.getAttribute("data-hue-scene");
        root.querySelectorAll("[data-hue-scene]").forEach((b) => b.classList.toggle("active", b === btn));
        try {
          const r = await fetch(`${API_BASE}/hue/control`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ item_id: iid, action: "activate_scene", scene_id: sid }),
          });
          const d = r.ok ? await r.json() : null;
          if (d && d.item) syncCardDom(iid, d.item);
          setTimeout(refreshParentDetail, 300);
        } catch {}
      });
    });

    root.querySelectorAll(".km-hue-swatch").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const iid = btn.getAttribute("data-hue-iid");
        const rgb = btn.getAttribute("data-hue-rgb");
        const kelv = btn.getAttribute("data-hue-kelvin");
        const body = { item_id: iid, action: rgb ? "set_rgb" : "set_color_temp" };
        if (rgb) {
          body.rgb_color = rgb.split(",").map((n) => Number(n) || 0);
          const cardEl = root.querySelector(`[data-hue-card="${CSS.escape(iid)}"]`);
          if (cardEl) {
            cardEl.style.setProperty("--km-rgb", body.rgb_color.join(","));
            cardEl.classList.remove("km-has-grad");
            cardEl.classList.add("is-on");
          }
        } else {
          body.color_temp_kelvin = Number(kelv) || 2900;
        }
        try {
          const r = await fetch(`${API_BASE}/hue/control`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
          });
          const d = r.ok ? await r.json() : null;
          if (d && d.item) syncCardDom(iid, d.item);
          if (item.kind === "room" || item.kind === "zone" || item.kind === "master") {
            setTimeout(refreshParentDetail, 260);
          }
        } catch {}
      });
    });
  }

  async function openHueDetailModal(msg) {
    if (!msg || !msg.item_id) return;
    openModal(msg.label || "Philips Hue", (msg.kind || "").toUpperCase(), '<div style="opacity:0.75;font-size:15px;">Loading Hue controls…</div>');
    try {
      const r = await fetch(`${API_BASE}/hue/detail?item_id=${encodeURIComponent(msg.item_id)}`, { cache: "no-store" });
      const d = r.ok ? await r.json() : null;
      if (!d || !d.item) {
        openModal(msg.label || "Philips Hue", "", '<div style="opacity:0.75;font-size:15px;">Could not load Hue details.</div>');
        return;
      }
      renderHueDetailModal(d.item);
    } catch {
      openModal(msg.label || "Philips Hue", "", '<div style="opacity:0.75;font-size:15px;">Error connecting to Hue Bridge.</div>');
    }
  }

  window.addEventListener("message", (ev) => {
    if (!ev.data) return;
    if (ev.data.type === "kiosk-refresh") {
      refreshSlide(activePageId, true);
    } else if (ev.data.type === "kiosk-games-open") {
      const kgEl = document.getElementById("kg-dialog");
      applyModalTheme(kgEl, detectWidgetEra(ev.data.widgetId, "kiosk_games"));
      if (window.KioskGames && typeof window.KioskGames.open === "function") {
        window.KioskGames.open(ev.data.game || "wordle", notifyGameStatsUpdated, {
          aiEnabled: ev.data.aiEnabled !== false,
          difficulty: ev.data.difficulty || "standard",
        });
      }
    } else if (ev.data.type === "kiosk-hue-detail") {
      openHueDetailModal(ev.data);
    } else if (ev.data.type === "kiosk-interact") {
      handleWidgetInteract(ev.data);
    } else if (ev.data.type === "kiosk-drag-start") {
      isDragging = true;
    } else if (ev.data.type === "kiosk-drag-move") {
      handleDragMove(Number(ev.data.dx || 0), ev.data.unit);
    } else if (ev.data.type === "kiosk-key") {
      if (ev.data.key === "ArrowLeft") stepPage(-1);
      else if (ev.data.key === "ArrowRight") stepPage(1);
    } else if (ev.data.type === "kiosk-drag-end") {
      handleDragEnd(Number(ev.data.dx || 0), Number(ev.data.vx || 0), ev.data.unit);
    }
  });

  window.addEventListener("resize", () => {
    fitAllScalers();
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      reportViewport();
      pages.forEach((p) => refreshSlide(p.id, false));
    }, 280);
  });
  reportViewport();
  syncPages(false);
})();
