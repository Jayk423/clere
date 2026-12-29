(() => {
  "use strict";
  if (window.__clereNativeBridgeLoaded) return;
  window.__clereNativeBridgeLoaded = true;

  const PAGE_ID = document.body?.dataset?.pageId || "";
  const API_BASE = (() => {
    const p = window.location.pathname;
    const idx = p.indexOf("/api/kiosk/");
    return idx >= 0 ? p.slice(0, idx) + "/api/kiosk" : "/api/kiosk";
  })();

  const esc = (s) =>
    String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");

  // Inject clean modal overlay styles once
  const styleEl = document.createElement("style");
  styleEl.textContent = `
    #cn-modal {
      position: fixed; inset: 0; margin: auto; padding: 0; border: 1px solid rgba(255,255,255,0.16);
      border-radius: 20px; width: min(860px, 92vw); max-height: 86vh; overflow: hidden;
      background: rgba(12, 18, 32, 0.96); color: #f8fafc; box-shadow: 0 24px 64px rgba(0,0,0,0.65);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    }
    #cn-modal::backdrop { background: rgba(2, 6, 23, 0.72); backdrop-filter: blur(8px); }
    #cn-modal[open] { display: flex; flex-direction: column; }
    .cn-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 14px 18px; border-bottom: 1px solid rgba(255,255,255,0.12); }
    .cn-title { font-size: 17px; font-weight: 800; }
    .cn-sub { font-size: 12px; color: #94a3b8; margin-top: 2px; }
    .cn-close { border: 1px solid rgba(255,255,255,0.18); background: rgba(255,255,255,0.08); color: #f8fafc; border-radius: 10px; padding: 6px 12px; font-weight: 700; font-size: 13px; cursor: pointer; }
    .cn-body { padding: 16px 18px; overflow-y: auto; flex: 1; font-size: 14px; line-height: 1.5; }
    .cn-card { padding: 12px 14px; border-radius: 14px; background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.10); margin-bottom: 10px; }
    .cn-row { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
    .cn-btn { border: 1px solid rgba(96,165,250,0.45); background: rgba(96,165,250,0.18); color: #f8fafc; border-radius: 10px; padding: 7px 12px; font-weight: 700; font-size: 13px; cursor: pointer; }
    .cn-btn.active { background: #3b82f6; border-color: #3b82f6; }
    .cn-chips { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }
  `;
  document.head.appendChild(styleEl);

  let modalEl = null;
  function ensureModal() {
    if (modalEl) return modalEl;
    modalEl = document.createElement("dialog");
    modalEl.id = "cn-modal";
    modalEl.innerHTML = `
      <div class="cn-head">
        <div><div class="cn-title" id="cn-title">Details</div><div class="cn-sub" id="cn-sub"></div></div>
        <button type="button" class="cn-close" id="cn-close">✕ Close</button>
      </div>
      <div class="cn-body" id="cn-body"></div>
    `;
    modalEl.addEventListener("click", (ev) => {
      if (ev.target === modalEl) modalEl.close();
    });
    modalEl.querySelector("#cn-close").addEventListener("click", () => modalEl.close());
    document.body.appendChild(modalEl);
    return modalEl;
  }

  function openModal(title, sub, html) {
    const dlg = ensureModal();
    dlg.querySelector("#cn-title").textContent = title || "Details";
    dlg.querySelector("#cn-sub").textContent = sub || "";
    dlg.querySelector("#cn-body").innerHTML = html || "";
    if (!dlg.open) dlg.showModal();
  }

  function closeModal() {
    if (modalEl && modalEl.open) modalEl.close();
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

  function renderInteractPayload(data) {
    if (data.type === "sky_detail") {
      const sun = data.sun || {}, moon = data.moon || {}, air = data.air || {};
      openModal(data.title || "Sky, Solar & Air Quality", data.subtitle || "", `
        <div class="cn-card">
          <div style="font-weight:800;color:#fbbf24;margin-bottom:6px;">SOLAR PATH</div>
          <div class="cn-row"><span>Sunrise: <strong>${esc(sun.sunrise || "—")}</strong></span><span>Noon: <strong>${esc(sun.solar_noon || "—")}</strong></span><span>Sunset: <strong>${esc(sun.sunset || "—")}</strong></span></div>
          <div style="margin-top:6px;color:#94a3b8;font-size:13px;">Daylight: ${esc(sun.daylight || "—")} · Golden Hour: ${esc(sun.golden_hour || "—")}</div>
        </div>
        <div class="cn-card">
          <div style="font-weight:800;color:#a5b4fc;margin-bottom:6px;">LUNAR CYCLE</div>
          <div class="cn-row"><span><strong>${esc(moon.name || "—")}</strong> (${esc(moon.illumination_pct ?? "—")}% illuminated)</span><span>Age: ${esc(moon.age_days ?? "—")}d</span></div>
        </div>
        <div class="cn-card">
          <div style="font-weight:800;color:#34d399;margin-bottom:6px;">AIR QUALITY & UV</div>
          <div class="cn-row"><span>US AQI: <strong>${esc(air.us_aqi ?? "—")} (${esc(air.aqi_label || "")})</strong></span><span>Max UV: <strong>${esc(air.uv_max ?? "—")}</strong></span></div>
        </div>
      `);
      return;
    }

    if (data.type === "article" || data.type === "feed_detail") {
      const qr = data.qr_svg ? `<div style="background:#fff;padding:10px;border-radius:12px;display:inline-block;margin-top:10px;">${data.qr_svg}</div>` : "";
      const linkBtn = data.url && window.clereAndroid?.openUrl
        ? `<button type="button" class="cn-btn" id="cn-open-article" style="margin-top:10px;">Open Full Article</button>`
        : "";
      openModal(data.title || "Article", data.source || data.subtitle || "", `
        <div class="cn-card">
          <p style="margin:0 0 8px;">${esc(data.summary || data.description || "No summary available.")}</p>
          ${linkBtn}
        </div>
        ${qr ? `<div style="text-align:center;">${qr}<div style="font-size:11px;color:#94a3b8;margin-top:4px;">Scan to read on phone</div></div>` : ""}
      `);
      const btn = document.getElementById("cn-open-article");
      if (btn && data.url) {
        btn.addEventListener("click", () => {
          closeModal();
          window.clereAndroid.openUrl(data.title || "Article", data.url);
        });
      }
      return;
    }

    if (data.html) {
      openModal(data.title || "Details", data.subtitle || "", data.html);
      return;
    }

    // Generic structured detail renderer (Weather, Stocks, Local Events, Calendar, Quotes)
    const rows = [];
    if (data.summary) rows.push(`<div class="cn-card"><p style="margin:0;">${esc(data.summary)}</p></div>`);
    if (Array.isArray(data.items) && data.items.length) {
      data.items.forEach((it) => {
        if (typeof it === "string") {
          rows.push(`<div class="cn-card">${esc(it)}</div>`);
        } else if (it && typeof it === "object") {
          const t = it.title || it.label || it.name || it.symbol || it.day || "";
          const v = it.value || it.summary || it.text || it.price_str || it.time_label || "";
          const sub = [it.date_label, it.venue, it.source, it.condition].filter(Boolean).join(" · ");
          rows.push(`<div class="cn-card"><div class="cn-row"><strong>${esc(t)}</strong><span>${esc(v)}</span></div>${sub ? `<div style="font-size:12px;color:#94a3b8;margin-top:4px;">${esc(sub)}</div>` : ""}</div>`);
        }
      });
    }
    if (Array.isArray(data.events) && data.events.length) {
      data.events.forEach((ev) => {
        const sub = [ev.date_label, ev.time_label, ev.venue].filter(Boolean).join(" · ");
        rows.push(`<div class="cn-card"><strong>${esc(ev.title || ev.summary || "")}</strong>${sub ? `<div style="font-size:12px;color:#94a3b8;margin-top:3px;">${esc(sub)}</div>` : ""}${ev.description ? `<p style="margin:6px 0 0;font-size:13px;color:#cbd5e1;">${esc(ev.description)}</p>` : ""}</div>`);
      });
    }
    if (Array.isArray(data.hours) && data.hours.length) {
      rows.push(`<div class="cn-card"><div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(74px,1fr));gap:8px;">${data.hours.slice(0, 12).map((h) => `<div style="text-align:center;padding:6px;border-radius:8px;background:rgba(255,255,255,0.05);"><div style="font-size:11px;color:#94a3b8;">${esc(h.label || h.hour)}</div><div style="font-weight:800;font-size:15px;">${esc(h.temp)}°</div><div style="font-size:11px;color:#60a5fa;">${esc(h.precip ?? 0)}%</div></div>`).join("")}</div></div>`);
    }
    if (Array.isArray(data.forecast) && data.forecast.length) {
      rows.push(`<div class="cn-card">${data.forecast.map((d) => `<div class="cn-row" style="padding:5px 0;border-bottom:1px solid rgba(255,255,255,0.07);"><strong>${esc(d.day)}</strong><span style="color:#94a3b8;">${esc(d.condition || "")}</span><span>${esc(d.high)}° / ${esc(d.low)}°</span></div>`).join("")}</div>`);
    }
    if (!rows.length) {
      rows.push(`<div class="cn-card"><pre style="margin:0;white-space:pre-wrap;font-size:12px;color:#cbd5e1;">${esc(JSON.stringify(data, null, 2).slice(0, 1400))}</pre></div>`);
    }
    openModal(data.title || "Details", data.subtitle || data.location || "", rows.join(""));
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
        }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if (data.type === "refresh") {
        closeModal();
        window.clereNativeRefresh();
        return;
      }
      renderInteractPayload(data);
    } catch (err) {
      openModal("Error", "", `<div style="color:#f87171;">${esc(err.message)}</div>`);
    }
  }

  async function handleHueDetail(msg) {
    const itemId = msg.itemId || "";
    if (!itemId) return;
    openModal(msg.label || "Philips Hue", "Loading lights & scenes…", '<div style="opacity:0.75;">Connecting to Hue Bridge…</div>');
    try {
      const res = await fetch(`${API_BASE}/hue/detail?item_id=${encodeURIComponent(itemId)}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const payload = await res.json();
      const it = payload.item || {};
      const scenes = Array.isArray(it.scenes) ? it.scenes : [];
      const children = Array.isArray(it.children) ? it.children : [];
      const scenesHtml = scenes.length
        ? `<div class="cn-card"><div style="font-size:11px;font-weight:800;color:#94a3b8;text-transform:uppercase;">Scenes</div><div class="cn-chips">${scenes.map((s) => `<button type="button" class="cn-btn ${s.is_active ? "active" : ""}" data-hue-scene="${esc(s.scene_id)}">${esc(s.name)}</button>`).join("")}</div></div>`
        : "";
      const kidsHtml = children.length
        ? `<div class="cn-card"><div style="font-size:11px;font-weight:800;color:#94a3b8;text-transform:uppercase;margin-bottom:8px;">Lights</div>${children.map((c) => `<div class="cn-row" style="padding:7px 0;border-bottom:1px solid rgba(255,255,255,0.08);"><span><strong>${esc(c.label)}</strong> <span style="color:#94a3b8;font-size:12px;">${esc(c.value || "")}</span></span><button type="button" class="cn-btn ${c.is_on ? "active" : ""}" data-hue-toggle="${esc(c.item_id)}">${c.is_on ? "On" : "Off"}</button></div>`).join("")}</div>`
        : "";
      openModal(it.label || msg.label || "Philips Hue", it.value || "", scenesHtml + kidsHtml || '<div class="cn-card">No scenes or sub-lights available.</div>');
      modalEl.querySelectorAll("[data-hue-scene]").forEach((btn) => {
        btn.addEventListener("click", async () => {
          await fetch(`${API_BASE}/hue/control`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ item_id: itemId, action: "activate_scene", scene_id: btn.dataset.hueScene }),
          });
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
