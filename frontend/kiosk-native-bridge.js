(() => {
  "use strict";
  if (window.__clereNativeBridgeLoaded) return;
  window.__clereNativeBridgeLoaded = true;

  const PAGE_ID = (() => {
    if (document.body && document.body.dataset && document.body.dataset.pageId) {
      return document.body.dataset.pageId;
    }
    const m = (window.location.pathname || "").match(/\/api\/kiosk\/render\/([^/?#]+)/);
    return m ? decodeURIComponent(m[1]) : "";
  })();

  const API_BASE = (() => {
    const p = window.location.pathname || "";
    const idx = p.indexOf("/api/kiosk/");
    return idx >= 0 ? p.slice(0, idx) + "/api/kiosk" : "/api/kiosk";
  })();

  const esc = (s) =>
    String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");

  // Inject polished glassmorphic modal overlay styles matching kiosk.html / kiosk.js
  const styleEl = document.createElement("style");
  styleEl.textContent = `
    #cn-modal-backdrop {
      position: fixed; top: 0; left: 0; right: 0; bottom: 0; width: 100%; height: 100%;
      z-index: 99999; display: none; box-sizing: border-box;
      align-items: center; justify-content: center; padding: 28px;
      background: rgba(2, 6, 23, 0.76); backdrop-filter: blur(10px); -webkit-backdrop-filter: blur(10px);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }
    #cn-modal-backdrop.open { display: flex !important; }
    #cn-modal {
      display: flex !important; flex-direction: column;
      width: 92%; max-width: 860px; max-height: 88%; min-height: 180px; height: auto;
      border: 1px solid rgba(255,255,255,0.18); border-radius: 22px; overflow: hidden;
      background: rgba(12, 18, 32, 0.97); color: #f8fafc; box-shadow: 0 28px 72px rgba(0,0,0,0.75);
    }
    .cn-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 16px 20px; border-bottom: 1px solid rgba(255,255,255,0.12); flex: 0 0 auto; }
    .cn-title { font-size: 19px; font-weight: 800; letter-spacing: -0.01em; color: #f8fafc; }
    .cn-sub { font-size: 12.5px; color: #94a3b8; margin-top: 2px; }
    .cn-close { border: 1px solid rgba(255,255,255,0.18); background: rgba(255,255,255,0.08); color: #f8fafc; border-radius: 10px; padding: 7px 14px; font-weight: 700; font-size: 13px; cursor: pointer; flex: 0 0 auto; }
    .cn-body { padding: 18px 20px; overflow-y: auto; flex: 1 1 auto; min-height: 80px; font-size: 14.5px; line-height: 1.55; display: flex; flex-direction: column; gap: 12px; color: #f8fafc; }
    .cn-card { padding: 14px 16px; border-radius: 16px; background: rgba(255,255,255,0.055); border: 1px solid rgba(255,255,255,0.10); }
    .cn-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
    .cn-btn { border: 1px solid rgba(255,255,255,0.18); background: rgba(255,255,255,0.08); color: #f8fafc; border-radius: 10px; padding: 8px 14px; font-weight: 700; font-size: 13px; cursor: pointer; }
    .cn-btn:disabled { opacity: 0.35; cursor: default; }
    .cn-btn-primary, .cn-btn.active { background: #3b82f6; border-color: #3b82f6; color: #fff; }
    .cn-chips { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }
    .cn-actions { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-top: 4px; padding-top: 10px; border-top: 1px solid rgba(255,255,255,0.10); }
    .cn-art-summary { font-size: 15px; line-height: 1.62; color: rgba(241,245,249,0.92); white-space: pre-wrap; }
    .cn-qr-handoff { display: flex; align-items: center; gap: 16px; padding: 14px 16px; border-radius: 16px; background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.10); }
    .cn-qr-box { background: #ffffff; color: #0f172a; padding: 8px; border-radius: 10px; width: 104px; height: 104px; flex: 0 0 auto; display: flex; align-items: center; justify-content: center; }
    .cn-qr-box svg { width: 100%; height: 100%; display: block; color: #0f172a; fill: #0f172a; }
    .cn-wx-hero { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; padding: 16px 18px; border-radius: 16px; background: rgba(56,189,248,0.10); border: 1px solid rgba(56,189,248,0.28); }
    .cn-wx-temp { font-size: 40px; font-weight: 800; line-height: 1; }
    .cn-wx-cond { font-size: 17px; font-weight: 600; color: rgba(226,232,240,0.9); }
    .cn-wx-meta { display: flex; flex-wrap: wrap; gap: 14px; font-size: 13px; color: #cbd5e1; }
    .cn-hr-strip { display: flex; gap: 8px; overflow-x: auto; padding-bottom: 4px; }
    .cn-hr-pill { flex: 0 0 auto; min-width: 68px; text-align: center; padding: 10px 8px; border-radius: 12px; background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.10); }
    .cn-hr-time { font-size: 11.5px; color: #94a3b8; font-weight: 600; }
    .cn-hr-t { font-size: 17px; font-weight: 800; margin-top: 4px; }
    .cn-hr-p { font-size: 11px; color: #38bdf8; font-weight: 700; margin-top: 3px; min-height: 14px; }
    .cn-day-list { display: flex; flex-direction: column; gap: 6px; }
    .cn-day-row { display: grid; grid-template-columns: 76px 26px 1fr auto 84px; align-items: center; gap: 10px; padding: 10px 14px; border-radius: 12px; background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.08); font-size: 14px; }
    .cn-day-ico { width: 22px; height: 22px; display: inline-flex; align-items: center; justify-content: center; }
    .cn-day-ico svg { width: 20px; height: 20px; }
    .cn-list-item { display: flex; align-items: center; justify-content: space-between; gap: 14px; padding: 12px 16px; border-radius: 14px; background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.10); }
    .cn-cam-img { width: 100%; max-height: 62vh; object-fit: cover; border-radius: 14px; display: block; }
    .cn-hue-slider { width: 100%; accent-color: #fbbf24; height: 6px; margin-top: 8px; }
  `;
  document.head.appendChild(styleEl);

  let backdropEl = null;
  let modalEl = null;
  function ensureModal() {
    if (backdropEl && modalEl) return modalEl;
    backdropEl = document.createElement("div");
    backdropEl.id = "cn-modal-backdrop";
    backdropEl.innerHTML = `
      <div id="cn-modal" role="dialog" aria-modal="true">
        <div class="cn-head">
          <div><div class="cn-title" id="cn-title">Details</div><div class="cn-sub" id="cn-sub"></div></div>
          <button type="button" class="cn-close" id="cn-close">✕ Close</button>
        </div>
        <div class="cn-body" id="cn-body"></div>
      </div>
    `;
    backdropEl.addEventListener("click", (ev) => {
      if (ev.target === backdropEl) closeModal();
    });
    modalEl = backdropEl.querySelector("#cn-modal");
    modalEl.querySelector("#cn-close").addEventListener("click", closeModal);
    document.body.appendChild(backdropEl);
    return modalEl;
  }

  function openModal(title, sub, html) {
    const dlg = ensureModal();
    dlg.querySelector("#cn-title").textContent = title || "Details";
    dlg.querySelector("#cn-sub").textContent = sub || "";
    dlg.querySelector("#cn-body").innerHTML = html || "";
    backdropEl.classList.add("open");
  }

  function closeModal() {
    if (backdropEl) backdropEl.classList.remove("open");
  }

  async function loadAiTldrInto(boxId, payload) {
    try {
      const res = await fetch(`${API_BASE}/ai-tldr`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = res.ok ? await res.json() : null;
      const target = document.getElementById(boxId);
      if (!target) return;
      const bullets = Array.isArray(data?.bullets) ? data.bullets.filter(Boolean) : [];
      if (bullets.length) {
        target.innerHTML = `<ul style="margin:0;padding-left:18px;display:flex;flex-direction:column;gap:6px;">${bullets.map((b) => `<li>${esc(b)}</li>`).join("")}</ul>`;
      } else if (data?.summary) {
        target.innerHTML = `<div>${esc(data.summary)}</div>`;
      } else {
        target.innerHTML = '<div style="opacity:0.65;font-size:13.5px;">No AI summary available for this item.</div>';
      }
    } catch {
      const target = document.getElementById(boxId);
      if (target) target.innerHTML = '<div style="opacity:0.65;font-size:13.5px;">AI summary unavailable right now.</div>';
    }
  }

  // Wire Launcher links (android_app, tablet_action, url -> InAppWebOverlay)
  function wireLauncherLinks() {
    document.querySelectorAll("a[data-kl-url]").forEach((a) => {
      if (a.dataset.cnWired) return;
      a.dataset.cnWired = "1";
      const klType = (a.getAttribute("data-kl-type") || "url").toLowerCase();
      a.addEventListener("click", (ev) => {
        const bridge = window.clereAndroid;
        const pkg = a.getAttribute("data-kl-package") || "";
        const act = a.getAttribute("data-kl-action") || "";
        const url = a.getAttribute("data-kl-url") || a.getAttribute("href") || "";
        const lbl = (a.querySelector(".kl-label")?.textContent || a.textContent || "").trim();
        if (klType === "android_app" && pkg && bridge?.launchApp) {
          ev.preventDefault();
          bridge.launchApp(pkg);
        } else if (klType === "tablet_action" && act && bridge?.runAction) {
          ev.preventDefault();
          bridge.runAction(act);
        } else if (klType === "url" && url && url !== "#" && bridge?.openUrl) {
          ev.preventDefault();
          bridge.openUrl(lbl, url);
        }
      });
    });
  }

  function renderArticleModal(data, idx) {
    const items = Array.isArray(data.all_items) && data.all_items.length ? data.all_items : [data];
    const i = Math.max(0, Math.min(items.length - 1, idx));
    const cur = items[i] || data;
    const url = cur.url || data.url || "";
    const hasPrev = i > 0;
    const hasNext = i < items.length - 1;
    const aiBoxId = `cn-ai-tldr-${Date.now()}`;
    const aiHtml = data.ai_enabled
      ? `<div style="padding:14px 18px;border-radius:14px;background:rgba(56,189,248,0.10);border:1px solid rgba(56,189,248,0.32);">
           <div style="font-size:12px;font-weight:800;letter-spacing:0.08em;text-transform:uppercase;color:#38bdf8;margin-bottom:8px;">AI TL;DR</div>
           <div id="${aiBoxId}" style="font-size:14.5px;opacity:0.84;">Generating AI summary…</div>
         </div>`
      : "";
    const qrSvg = cur.qr_svg || (i === Number(data.active_index || 0) ? data.qr_svg : "") || "";
    const qrHtml = qrSvg
      ? `<div class="cn-qr-handoff">
           <div class="cn-qr-box" aria-hidden="true">${qrSvg}</div>
           <div>
             <div style="font-size:13.5px;font-weight:800;">Read full article on your phone</div>
             <div style="font-size:12px;opacity:0.72;margin-top:3px;">Scan with your camera to open the full story without leaving the kiosk.</div>
           </div>
         </div>`
      : "";
    const openBtn = url && window.clereAndroid?.openUrl
      ? `<button type="button" class="cn-btn cn-btn-primary" id="cn-art-open">Open Full Article</button>`
      : "";
    const navHtml = `
      <div class="cn-actions">
        <div style="display:flex;gap:8px;">
          <button type="button" class="cn-btn" id="cn-art-prev" ${hasPrev ? "" : "disabled"}>Prev</button>
          <button type="button" class="cn-btn" id="cn-art-next" ${hasNext ? "" : "disabled"}>Next</button>
        </div>
        <div style="display:flex;gap:8px;">
          ${openBtn}
          <button type="button" class="cn-btn" id="cn-art-done">Close</button>
        </div>
      </div>
    `;
    const summaryTxt = (cur.summary || "").trim();
    const summaryHtml = summaryTxt
      ? `<div class="cn-art-summary">${esc(summaryTxt)}</div>`
      : (data.ai_enabled ? "" : '<div class="cn-art-summary" style="opacity:0.7;">No summary provided by feed.</div>');
    openModal(
      cur.title || "Headline",
      [cur.source || data.source, items.length > 1 ? `${i + 1} of ${items.length}` : ""].filter(Boolean).join(" · "),
      `${aiHtml}${summaryHtml}${qrHtml}${navHtml}`
    );
    document.getElementById("cn-art-done")?.addEventListener("click", closeModal);
    document.getElementById("cn-art-open")?.addEventListener("click", () => {
      closeModal();
      window.clereAndroid.openUrl(cur.title || "Article", url);
    });
    if (data.ai_enabled) {
      loadAiTldrInto(aiBoxId, { kind: "article", title: cur.title || "", url, summary: cur.summary || "" });
    }
    if (hasPrev) document.getElementById("cn-art-prev")?.addEventListener("click", () => renderArticleModal(data, i - 1));
    if (hasNext) document.getElementById("cn-art-next")?.addEventListener("click", () => renderArticleModal(data, i + 1));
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
      cur.category ? `<span style="display:inline-flex;align-items:center;padding:4px 10px;border-radius:999px;background:rgba(148,163,184,0.16);border:1px solid rgba(148,163,184,0.32);font-size:12px;font-weight:700;text-transform:uppercase;">${esc(cur.category)}</span>` : "",
    ].filter(Boolean).join("");
    const metaRow = pills ? `<div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;">${pills}</div>` : "";
    const venueHtml = cur.venue ? `<div style="font-size:14px;opacity:0.86;"><strong>Location:</strong> ${esc(cur.venue)}</div>` : "";
    const descTxt = (cur.description || "").trim();
    const descHtml = descTxt
      ? `<div class="cn-art-summary">${esc(descTxt)}</div>`
      : '<div class="cn-art-summary" style="opacity:0.7;">No additional details provided by event feed.</div>';
    const qrHtml = cur.qr_svg
      ? `<div class="cn-qr-handoff">
           <div class="cn-qr-box" aria-hidden="true">${cur.qr_svg}</div>
           <div>
             <div style="font-size:13.5px;font-weight:800;">Open event details on your phone</div>
             <div style="font-size:12px;opacity:0.72;margin-top:3px;">Scan with your camera for directions, tickets, or full event info.</div>
           </div>
         </div>`
      : "";
    const navHtml = `
      <div class="cn-actions">
        <div style="display:flex;gap:8px;">
          <button type="button" class="cn-btn" id="cn-ev-prev" ${hasPrev ? "" : "disabled"}>Prev</button>
          <button type="button" class="cn-btn" id="cn-ev-next" ${hasNext ? "" : "disabled"}>Next</button>
        </div>
        <button type="button" class="cn-btn" id="cn-ev-done">Close</button>
      </div>
    `;
    const sub = [data.location, items.length > 1 ? `${i + 1} of ${items.length}` : ""].filter(Boolean).join(" · ");
    openModal(cur.title || "Local Event", sub, `${metaRow}${venueHtml}${descHtml}${qrHtml}${navHtml}`);
    document.getElementById("cn-ev-done")?.addEventListener("click", closeModal);
    if (hasPrev) document.getElementById("cn-ev-prev")?.addEventListener("click", () => renderEventModal(data, i - 1));
    if (hasNext) document.getElementById("cn-ev-next")?.addEventListener("click", () => renderEventModal(data, i + 1));
  }

  function renderInteractPayload(data, origMsg) {
    if (data.type === "sky_detail") {
      const sun = data.sun || {}, moon = data.moon || {}, air = data.air || {};
      const aqiVal = air.us_aqi;
      const aqiColor = aqiVal == null ? "#94a3b8" : (aqiVal <= 50 ? "#34d399" : (aqiVal <= 100 ? "#fbbf24" : (aqiVal <= 150 ? "#fb923c" : "#fb7185")));
      const aqiPct = aqiVal == null ? 0 : Math.min(100, Math.round((aqiVal / 200) * 100));
      const aqiAdvice = aqiVal == null ? "Air quality data unavailable."
        : (aqiVal <= 50 ? "Clean air — ideal for outdoor activities."
        : (aqiVal <= 100 ? "Acceptable air quality; unusually sensitive individuals should monitor symptoms."
        : (aqiVal <= 150 ? "Sensitive groups should consider reducing prolonged outdoor exertion."
        : "Unhealthy air quality — limit outdoor activity.")));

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
      openModal(data.title || "Sky & Air Quality", "Solar Arc, Lunar Cycle & Pollutants", `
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
                <div style="font-size:14px;color:rgba(226,232,240,0.82);margin-top:2px;">${esc(moon.illumination ?? moon.illumination_pct ?? "--")}% illuminated · Day ${esc(moon.age_days ?? "--")} of 29.5</div>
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
      `);
      return;
    }

    if (data.type === "weather_detail") {
      const c = data.current || {};
      const u = c.unit_sym || "°F";
      const hero = `
        <div class="cn-wx-hero">
          <div style="display:flex;align-items:baseline;gap:16px;">
            <div class="cn-wx-temp">${esc(c.temp ?? "--")}${esc(u)}</div>
            <div class="cn-wx-cond">${esc(c.condition || "")}</div>
          </div>
          <div class="cn-wx-meta">
            ${c.feels_like != null ? `<span>Feels ${esc(c.feels_like)}${esc(u)}</span>` : ""}
            ${c.humidity != null ? `<span>Humidity ${esc(c.humidity)}%</span>` : ""}
            ${c.wind != null ? `<span>Wind ${esc(c.wind)} ${esc(c.wind_sym || "mph")}</span>` : ""}
          </div>
        </div>
      `;
      const wxIconSvg = (kind) => {
        const k = String(kind || "").toLowerCase();
        if (k.includes("sun") || k.includes("clear")) return '<svg viewBox="0 0 24 24" fill="none" stroke="#fbbf24" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.93 4.93l1.41 1.41m11.32 11.32 1.41 1.41M2 12h2m16 0h2M4.93 19.07l1.41-1.41m11.32-11.32 1.41-1.41"/></svg>';
        if (k.includes("snow")) return '<svg viewBox="0 0 24 24" fill="none" stroke="#93c5fd" stroke-width="2" stroke-linecap="round"><path d="M6.5 15h11a4 4 0 0 0 .8-7.9A5.5 5.5 0 0 0 7 6a4 4 0 0 0-.5 9Z"/><path d="M9 19h.01M12 21h.01M15 19h.01" stroke-width="3"/></svg>';
        if (k.includes("rain") || k.includes("shower") || k.includes("drizzle")) return '<svg viewBox="0 0 24 24" fill="none" stroke="#38bdf8" stroke-width="2" stroke-linecap="round"><path d="M6.5 15h11a4 4 0 0 0 .8-7.9A5.5 5.5 0 0 0 7 6a4 4 0 0 0-.5 9Z"/><path d="M8 18v3m4-3v3m4-3v3"/></svg>';
        if (k.includes("storm") || k.includes("thunder")) return '<svg viewBox="0 0 24 24" fill="none" stroke="#fbbf24" stroke-width="2" stroke-linecap="round"><path d="M6.5 15h11a4 4 0 0 0 .8-7.9A5.5 5.5 0 0 0 7 6a4 4 0 0 0-.5 9Z"/><path d="M13 15l-2 4h3l-2 4"/></svg>';
        return '<svg viewBox="0 0 24 24" fill="none" stroke="#cbd5e1" stroke-width="2" stroke-linecap="round"><path d="M6.5 16h11a4 4 0 0 0 .8-7.9A5.5 5.5 0 0 0 7 7a4 4 0 0 0-.5 9Z"/></svg>';
      };
      const hrs = (data.hourly || []).map((h) => `
        <div class="cn-hr-pill">
          <div class="cn-hr-time">${esc(h.label || h.hour || "")}</div>
          <div class="cn-hr-t">${esc(h.temp ?? "--")}°</div>
          <div class="cn-hr-p">${(h.precip || 0) >= 10 ? `${esc(h.precip)}%` : ""}</div>
        </div>
      `).join("");
      const days = (data.daily || []).map((d) => `
        <div class="cn-day-row">
          <strong>${esc(d.day || "")}</strong>
          <span class="cn-day-ico" aria-hidden="true">${wxIconSvg(d.icon || d.condition)}</span>
          <span style="opacity:0.86;">${esc(d.condition || "")}</span>
          <span style="color:#38bdf8;font-weight:700;white-space:nowrap;">${(d.precip || 0) >= 10 ? `${esc(d.precip)}%` : ""}</span>
          <span style="text-align:right;white-space:nowrap;"><strong>${esc(d.high)}°</strong> <span style="opacity:0.65;">/ ${esc(d.low)}°</span></span>
        </div>
      `).join("");
      openModal(data.title || "Weather Forecast", "Hourly & 7-Day Outlook", `${hero}${hrs ? `<div class="cn-hr-strip">${hrs}</div>` : ""}${days ? `<div class="cn-day-list">${days}</div>` : ""}`);
      return;
    }

    if (data.type === "article" || data.type === "feed_detail") {
      renderArticleModal(data, Number(data.active_index || 0));
      return;
    }

    if (data.type === "local_event") {
      renderEventModal(data, Number(data.active_index || 0));
      return;
    }

    if (data.type === "stock_detail") {
      const quotes = data.quotes || [];
      const activeQ = quotes[Number(data.active_index || 0)] || quotes[0];
      const aiBoxId = `cn-ai-stk-${Date.now()}`;
      const aiHtml = (data.ai_enabled && activeQ && activeQ.symbol)
        ? `<div style="padding:14px 18px;border-radius:14px;background:rgba(56,189,248,0.10);border:1px solid rgba(56,189,248,0.32);">
             <div style="font-size:12px;font-weight:800;letter-spacing:0.08em;text-transform:uppercase;color:#38bdf8;margin-bottom:8px;">AI Market Brief · ${esc(activeQ.symbol)}</div>
             <div id="${aiBoxId}" style="font-size:14.5px;opacity:0.84;">Generating AI market brief…</div>
           </div>`
        : "";
      const qs = quotes.map((q) => {
        const chg = Number(q.change_pct ?? q.pct ?? 0);
        const clr = chg >= 0 ? "#34d399" : "#fb7185";
        return `
          <div class="cn-list-item">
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

    if (data.type === "calendar_detail") {
      const evs = (data.events || []).map((e) => `
        <div class="cn-list-item">
          <div>
            <div style="font-weight:700;font-size:15.5px;">${esc(e.summary || e.title || "Event")}</div>
            ${e.location ? `<div style="font-size:13px;opacity:0.72;">${esc(e.location)}</div>` : ""}
          </div>
          <div style="font-size:13px;color:#38bdf8;font-weight:700;white-space:nowrap;">${esc(e.when || e.start || "")}</div>
        </div>
      `).join("") || '<div style="opacity:0.75;">No upcoming events.</div>';
      openModal(data.title || "Upcoming Schedule", "", evs);
      return;
    }

    if (data.type === "photo") {
      openModal(
        data.title || "Artwork",
        data.source || "",
        data.data_uri
          ? `<img class="cn-cam-img" src="${esc(data.data_uri)}" alt="${esc(data.caption || data.title || "Artwork")}" style="object-fit:contain;background:rgba(0,0,0,0.35);">${data.caption ? `<div style="font-size:14.5px;opacity:0.88;text-align:center;">${esc(data.caption)}</div>` : ""}`
          : `<div style="opacity:0.75;">${esc(data.error || "Artwork unavailable.")}</div>`
      );
      return;
    }

    if (data.type === "camera") {
      openModal(
        data.title || "Camera",
        data.captured_at ? `Captured ${data.captured_at}` : "",
        data.data_uri
          ? `<img class="cn-cam-img" src="${esc(data.data_uri)}" alt="Camera Snapshot"><div class="cn-actions"><span></span><button type="button" class="cn-btn cn-btn-primary" id="cn-cam-ref">Refresh Snapshot</button></div>`
          : `<div style="opacity:0.75;">${esc(data.error || "Camera snapshot unavailable.")}</div>`
      );
      document.getElementById("cn-cam-ref")?.addEventListener("click", () => handleInteract({ ...origMsg, fresh: true }));
      return;
    }

    if (data.type === "text_detail") {
      const ansHtml = data.answer
        ? `<div>
             <button type="button" class="cn-btn cn-btn-primary" id="cn-reveal-ans">Reveal Answer</button>
             <div id="cn-ans-box" style="display:none;margin-top:10px;padding:14px 16px;border-radius:12px;background:rgba(52,211,153,0.14);border:1px solid rgba(52,211,153,0.35);font-size:16px;font-weight:700;">${esc(data.answer)}${data.detail ? `<div style="font-weight:400;margin-top:6px;opacity:0.85;">${esc(data.detail)}</div>` : ""}</div>
           </div>`
        : "";
      openModal(data.title || "Details", data.subtitle || "", `<div class="cn-art-summary">${esc(data.body || "")}</div>${ansHtml}`);
      const revBtn = document.getElementById("cn-reveal-ans");
      const ansBox = document.getElementById("cn-ans-box");
      if (revBtn && ansBox) {
        revBtn.addEventListener("click", () => {
          revBtn.style.display = "none";
          ansBox.style.display = "block";
        });
      }
      return;
    }

    if (data.html) {
      openModal(data.title || "Details", data.subtitle || "", data.html);
      return;
    }

    openModal(data.title || "Details", data.subtitle || "", `<div class="cn-card"><pre style="margin:0;white-space:pre-wrap;font-size:12px;color:#cbd5e1;">${esc(JSON.stringify(data, null, 2).slice(0, 1400))}</pre></div>`);
  }

  async function handleInteract(msg) {
    if (!PAGE_ID || !msg.widgetId) return;
    if (msg.widgetType !== "todos") {
      openModal("Loading…", "", '<div style="opacity:0.75;">Fetching details…</div>');
    }
    try {
      const res = await fetch(`${API_BASE}/interact`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          page_id: PAGE_ID,
          widget_id: msg.widgetId,
          item_index: Number(msg.itemIndex || 0),
          fresh: !!msg.fresh,
        }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if (data.type === "refresh") {
        closeModal();
        window.clereNativeRefresh();
        return;
      }
      renderInteractPayload(data, msg);
    } catch (err) {
      openModal("Error", "", `<div style="color:#f87171;">${esc(err.message)}</div>`);
    }
  }

  async function handleHueDetail(msg) {
    const itemId = msg.item_id || msg.itemId || "";
    if (!itemId) return;
    openModal(msg.label || "Philips Hue", "Loading lights & scenes…", '<div style="opacity:0.75;">Connecting to Hue Bridge…</div>');
    try {
      const res = await fetch(`${API_BASE}/hue/detail?item_id=${encodeURIComponent(itemId)}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const payload = await res.json();
      const it = payload.item || {};
      const scenes = Array.isArray(it.scenes) ? it.scenes : [];
      const children = Array.isArray(it.children) ? it.children : [];
      const masterPct = Number(it.brightness_pct ?? (it.is_on ? 100 : 0));
      const masterHtml = `
        <div class="cn-card">
          <div class="cn-row">
            <div><strong>${esc(it.label || msg.label || "Room")}</strong> <span style="color:#94a3b8;font-size:12.5px;">${esc(it.value || "")}</span></div>
            <button type="button" class="cn-btn ${it.is_on ? "active" : ""}" id="cn-hue-master-toggle">${it.is_on ? "On" : "Off"}</button>
          </div>
          <input type="range" min="0" max="100" value="${masterPct}" class="cn-hue-slider" id="cn-hue-master-bri">
        </div>
      `;
      const scenesHtml = scenes.length
        ? `<div class="cn-card"><div style="font-size:11.5px;font-weight:800;color:#94a3b8;text-transform:uppercase;">Scenes</div><div class="cn-chips">${scenes.map((s) => `<button type="button" class="cn-btn ${s.is_active ? "active" : ""}" data-hue-scene="${esc(s.scene_id)}">${esc(s.name)}</button>`).join("")}</div></div>`
        : "";
      const kidsHtml = children.length
        ? `<div class="cn-card"><div style="font-size:11.5px;font-weight:800;color:#94a3b8;text-transform:uppercase;margin-bottom:8px;">Individual Lights</div>${children.map((c) => `
            <div style="padding:8px 0;border-bottom:1px solid rgba(255,255,255,0.08);">
              <div class="cn-row">
                <span><strong>${esc(c.label)}</strong> <span style="color:#94a3b8;font-size:12px;">${esc(c.value || "")}</span></span>
                <button type="button" class="cn-btn ${c.is_on ? "active" : ""}" data-hue-toggle="${esc(c.item_id)}">${c.is_on ? "On" : "Off"}</button>
              </div>
              <input type="range" min="0" max="100" value="${Number(c.brightness_pct ?? (c.is_on ? 100 : 0))}" class="cn-hue-slider" data-hue-bri="${esc(c.item_id)}">
            </div>`).join("")}</div>`
        : "";
      openModal(it.label || msg.label || "Philips Hue", it.value || "", masterHtml + scenesHtml + kidsHtml);

      const syncParent = (updated) => {
        if (updated) {
          window.postMessage({ type: "kiosk-hue-sync", item_id: updated.item_id || itemId, item: updated }, "*");
        }
      };

      document.getElementById("cn-hue-master-toggle")?.addEventListener("click", async () => {
        const r = await fetch(`${API_BASE}/hue/toggle`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ item_id: itemId }),
        });
        const d = r.ok ? await r.json() : null;
        syncParent(d?.item);
        handleHueDetail(msg);
      });

      document.getElementById("cn-hue-master-bri")?.addEventListener("change", async (ev) => {
        const v = Number(ev.target.value || 0);
        const r = await fetch(`${API_BASE}/hue/control`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ item_id: itemId, action: "set_brightness", brightness_pct: v }),
        });
        const d = r.ok ? await r.json() : null;
        syncParent(d?.item);
      });

      modalEl.querySelectorAll("[data-hue-scene]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          const r = await fetch(`${API_BASE}/hue/control`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ item_id: itemId, action: "activate_scene", scene_id: btn.dataset.hueScene }),
          });
          const d = r.ok ? await r.json() : null;
          syncParent(d?.item);
          handleHueDetail(msg);
        });
      });

      modalEl.querySelectorAll("[data-hue-toggle]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          await fetch(`${API_BASE}/hue/toggle`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ item_id: btn.dataset.hueToggle }),
          });
          handleHueDetail(msg);
        });
      });

      modalEl.querySelectorAll("[data-hue-bri]").forEach((inp) => {
        inp.addEventListener("change", async () => {
          await fetch(`${API_BASE}/hue/control`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ item_id: inp.dataset.hueBri, action: "set_brightness", brightness_pct: Number(inp.value || 0) }),
          });
        });
      });
    } catch (err) {
      openModal("Philips Hue", "", `<div style="color:#f87171;">${esc(err.message)}</div>`);
    }
  }

  // Intercept all widget postMessage events (window.parent === window in direct WebView!)
  window.addEventListener("message", (ev) => {
    const d = ev && ev.data;
    if (!d || typeof d !== "object") return;
    if (d.type === "kiosk-interact") {
      handleInteract(d);
    } else if (d.type === "kiosk-hue-detail") {
      handleHueDetail(d);
    } else if (d.type === "kiosk-games-open") {
      if (window.clereAndroid && typeof window.clereAndroid.openGame === "function") {
        window.clereAndroid.openGame(String(d.game || "wordle"));
      }
    }
  });

  window.clereNativeRefresh = () => {
    window.location.reload();
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", wireLauncherLinks);
  } else {
    wireLauncherLinks();
  }
})();
