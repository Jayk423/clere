(() => {
  "use strict";

  const API = "../api";
  const DEVICE_ID = new URLSearchParams(window.location.search).get("device") || window.__CLERE_DEVICE_ID__ || "";
  const imgEl = document.getElementById("kv-img");
  const bezelEl = document.getElementById("kv-bezel");
  const screenEl = document.getElementById("kv-screen");
  const dotEl = document.getElementById("kv-dot");
  const connEl = document.getElementById("kv-conn");
  const pageEl = document.getElementById("kv-page");
  const wifiEl = document.getElementById("kv-wifi");
  const btnPrev = document.getElementById("kv-prev");
  const btnNext = document.getElementById("kv-next");
  const btnRefresh = document.getElementById("kv-refresh");

  let lastHash = null;
  let currentOrient = "portrait";
  let sseConnected = false;
  let eventSource = null;

  function fitScreen() {
    const isLand = currentOrient === "landscape_cw" || currentOrient === "landscape_ccw";
    const logW = isLand ? 1024 : 758;
    const logH = isLand ? 758 : 1024;
    const bar = document.querySelector(".kv-bar");
    const availW = Math.max(240, window.innerWidth - (isLand ? 116 : 84));
    const availH = Math.max(240, window.innerHeight - (bar ? bar.offsetHeight : 56) - (isLand ? 104 : 132));
    const scale = Math.max(0.25, Math.min(1.2, Math.min(availW / logW, availH / logH)));
    screenEl.style.setProperty("--scale", scale.toFixed(4));
  }

  function applyOrientation(orient) {
    currentOrient = orient || "portrait";
    const isCw = currentOrient === "landscape_cw";
    const isCcw = currentOrient === "landscape_ccw";
    const isLand = isCw || isCcw;
    bezelEl.classList.toggle("landscape", isLand);
    bezelEl.classList.toggle("landscape-ccw", isCcw);
    screenEl.classList.toggle("landscape", isLand);
    screenEl.classList.toggle("rot-cw", isCw);
    screenEl.classList.toggle("rot-ccw", isCcw);
    fitScreen();
  }

  function loadImage(force = false) {
    if (!force && lastHash && imgEl.dataset.hash === lastHash) return;
    imgEl.dataset.hash = lastHash || String(Date.now());
    if (DEVICE_ID && DEVICE_ID !== "default-eink") {
      imgEl.src = `${API}/devices/${encodeURIComponent(DEVICE_ID)}/render.png?t=${Date.now()}`;
    } else {
      imgEl.src = `${API}/preview.png?t=${Date.now()}`;
    }
  }

  function applyRenderUpdate(st, forceImg = false) {
    if (st.page_name || st.active_page_name) {
      pageEl.textContent = `Page: ${st.page_name || st.active_page_name}`;
    }
    applyOrientation(st.orientation || "portrait");
    if (st.image_hash && st.image_hash !== lastHash) {
      lastHash = st.image_hash;
      loadImage(true);
    } else if (forceImg || !imgEl.getAttribute("src")) {
      loadImage(true);
    }
  }

  async function pollStatus(forceImg = false) {
    try {
      const r = await fetch(`${API}/status`, { cache: "no-store" });
      if (!r.ok) return;
      const st = await r.json();
      applyRenderUpdate(st, forceImg);
    } catch {
      // ignore transient network errors
    }
  }

  function connectLiveEvents() {
    if (typeof EventSource === "undefined") return;
    if (eventSource) {
      try { eventSource.close(); } catch {}
    }
    eventSource = new EventSource(`${API}/live/events`);
    eventSource.addEventListener("open", () => {
      sseConnected = true;
    });
    eventSource.addEventListener("render", (ev) => {
      sseConnected = true;
      try {
        const data = JSON.parse(ev.data);
        applyRenderUpdate(data, false);
      } catch {
        // ignore malformed payload
      }
    });
    eventSource.addEventListener("error", () => {
      sseConnected = false;
    });
  }

  async function pollDevice() {
    try {
      const r = await fetch(`${API}/device/status`, { cache: "no-store" });
      if (!r.ok) return;
      const d = await r.json();
      if (d.reachable) {
        dotEl.className = "kv-dot online";
        const batt = d.battery_percent != null ? `${d.battery_percent}%` : "Online";
        const chg = d.charging ? " · Charging" : "";
        connEl.textContent = `Kindle · ${batt}${chg}`;
        wifiEl.textContent = d.wifi_ssid
          ? `Wi-Fi: ${d.wifi_ssid}${d.wifi_signal_dbm != null ? ` (${d.wifi_signal_dbm} dBm)` : ""}`
          : "Wi-Fi: Connected";
      } else {
        dotEl.className = "kv-dot offline";
        connEl.textContent = "Kindle · Offline";
        wifiEl.textContent = "Wi-Fi: —";
      }
    } catch {
      dotEl.className = "kv-dot offline";
      connEl.textContent = "Kindle · Offline";
    }
  }

  async function runAction(path, btn) {
    btn.disabled = true;
    try {
      await fetch(`${API}${path}`, { cache: "no-store" });
      await pollStatus(true);
    } finally {
      btn.disabled = false;
    }
  }

  btnPrev.addEventListener("click", () => runAction("/kindle/prev", btnPrev));
  btnNext.addEventListener("click", () => runAction("/kindle/next", btnNext));
  btnRefresh.addEventListener("click", () => runAction("/kindle/refresh", btnRefresh));

  window.addEventListener("keydown", (ev) => {
    if (ev.target && /^(INPUT|TEXTAREA|SELECT)$/.test(ev.target.tagName)) return;
    if (ev.key === "ArrowLeft" && !btnPrev.disabled) {
      ev.preventDefault();
      runAction("/kindle/prev", btnPrev);
    } else if (ev.key === "ArrowRight" && !btnNext.disabled) {
      ev.preventDefault();
      runAction("/kindle/next", btnNext);
    }
  });

  window.addEventListener("resize", fitScreen);
  fitScreen();
  pollStatus(true);
  pollDevice();
  connectLiveEvents();
  setInterval(() => { if (!document.hidden && !sseConnected) pollStatus(false); }, 15000);
  setInterval(() => { if (!document.hidden) pollDevice(); }, 20000);
})();
