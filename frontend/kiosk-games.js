(() => {
  "use strict";

  const API_GAMES = (() => {
    const p = window.location.pathname || "";
    const idx = p.indexOf("/api/kiosk/");
    return idx >= 0 ? p.slice(0, idx) + "/api/kiosk/games" : "/dashboards/api/kiosk/games";
  })();
  const STATS_KEY = "kiosk_games_stats_v1";
  const STATE_KEY = "kiosk_games_daily_v1";

  const dialogEl = document.getElementById("kg-dialog");
  const tabsEl = document.getElementById("kg-tabs");
  const topControlsEl = document.getElementById("kg-top-controls");
  const modalStageEl = document.getElementById("kg-stage");
  const closeBtn = document.getElementById("kg-close");

  const SVG = {
    flame: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#f59e0b" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.38-.5-2-1-3-1.072-2.143-.224-4.054 2-6 .5 2.5 2 4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.153.433-2.294 1-3a2.5 2.5 0 0 0 2.5 2.5z"/></svg>',
    trophy: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#f59e0b" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9H4.5a2.5 2.5 0 0 1 0-5H6"/><path d="M18 9h1.5a2.5 2.5 0 0 0 0-5H18"/><path d="M4 22h16"/><path d="M10 14.66V17c0 .55-.47.98-.97 1.21C7.85 18.75 7 20.24 7 22"/><path d="M14 14.66V17c0 .55.47.98.97 1.21C16.15 18.75 17 20.24 17 22"/><path d="M18 2H6v7a6 6 0 0 0 12 0V2Z"/></svg>',
    sparkle: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3L12 3Z"/></svg>',
    bulb: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 14c.2-1 .7-1.7 1.5-2.5 1-.9 1.5-2.2 1.5-3.5A6 6 0 0 0 6 8c0 1 .2 2.2 1.5 3.5.7.7 1.3 1.5 1.5 2.5"/><path d="M9 18h6"/><path d="M10 22h4"/></svg>',
    shuffle: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="16 3 21 3 21 8"/><line x1="4" y1="20" x2="21" y2="3"/><polyline points="21 16 21 21 16 21"/><line x1="15" y1="15" x2="21" y2="21"/><line x1="4" y1="4" x2="9" y2="9"/></svg>',
    clear: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m15 9-6 6"/><path d="m9 9 6 6"/></svg>',
    check: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>',
    refresh: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/></svg>',
    backspace: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 4H8l-7 8 7 8h13a2 2 0 0 0 2-2V6a2 2 0 0 0-2-2z"/><line x1="18" y1="9" x2="12" y2="15"/><line x1="12" y1="9" x2="18" y2="15"/></svg>',
    flag: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z"/><line x1="4" y1="22" x2="4" y2="15"/></svg>',
    mine: '<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="5" fill="currentColor"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.2 2.2M16.9 16.9l2.2 2.2M19.1 4.9l-2.2 2.2M7.1 16.9l-2.2 2.2"/></svg>',
    clock: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><polyline points="12 7 12 12 15 14"/></svg>',
    layers: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#38bdf8" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 12 12 17 22 12"/><polyline points="2 17 12 22 22 17"/></svg>',
    star: '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="#10b981" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>',
  };

  const GAMES = [
    {
      id: "wordle",
      name: "Daily Wordle",
      ico: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg>',
    },
    {
      id: "connections",
      name: "Connections",
      ico: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="7" cy="7" r="3"/><circle cx="17" cy="7" r="3"/><circle cx="7" cy="17" r="3"/><circle cx="17" cy="17" r="3"/><path d="M10 7h4M10 17h4M7 10v4M17 10v4"/></svg>',
    },
    {
      id: "2048",
      name: "2048",
      ico: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="3"/><path d="M12 3v18M3 12h18"/></svg>',
    },
    {
      id: "minesweeper",
      name: "Minesweeper",
      ico: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="5"/><path d="M12 2v3M12 19v3M2 12h3M19 12h3"/></svg>',
    },
    {
      id: "snake",
      name: "Snake",
      ico: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 18h8a4 4 0 0 0 0-8H9a3 3 0 0 1 0-6h10"/></svg>',
    },
    {
      id: "brick_breaker",
      name: "Brick Breaker",
      ico: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="5" height="3" rx="1"/><rect x="9.5" y="4" width="5" height="3" rx="1"/><rect x="16" y="4" width="5" height="3" rx="1"/><circle cx="12" cy="13" r="2"/><path d="M7 19h10"/></svg>',
    },
  ];

  let activeModalGame = "wordle";
  let modalCleanup = null;
  let onModalStatsChanged = null;
  let dailyCache = null;
  let modalOpts = { aiEnabled: true, difficulty: "standard" };

  function esc(s) {
    return String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function drawRoundRect(ctx, x, y, w, h, r) {
    const rad = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + rad, y);
    ctx.lineTo(x + w - rad, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + rad);
    ctx.lineTo(x + w, y + h - rad);
    ctx.quadraticCurveTo(x + w, y + h, x + w - rad, y + h);
    ctx.lineTo(x + rad, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - rad);
    ctx.lineTo(x, y + rad);
    ctx.quadraticCurveTo(x, y, x + rad, y);
    ctx.closePath();
  }

  function fitCanvasHiDPI(cv, ctx, logicalW, logicalH, availW, availH) {
    if (!cv || !ctx || availW < 40 || availH < 40) return;
    const aspect = logicalW / logicalH;
    let dispW = Math.floor(availW);
    let dispH = Math.floor(dispW / aspect);
    if (dispH > availH) {
      dispH = Math.floor(availH);
      dispW = Math.floor(dispH * aspect);
    }
    dispW = Math.max(80, dispW);
    dispH = Math.max(80, dispH);
    const dpr = Math.min(3, Math.max(1, Number(window.devicePixelRatio) || 1));
    const bufW = Math.max(1, Math.round(dispW * dpr));
    const bufH = Math.max(1, Math.round(dispH * dpr));
    cv.style.width = `${dispW}px`;
    cv.style.height = `${dispH}px`;
    if (cv.width !== bufW || cv.height !== bufH) {
      cv.width = bufW;
      cv.height = bufH;
    }
    ctx.setTransform(bufW / logicalW, 0, 0, bufH / logicalH, 0, 0);
  }

  function bindResize(host, onResize) {
    const measure = () => {
      if (!host.isAlive()) return;
      const pa = host.root.querySelector(".kg-playarea");
      if (!pa) return;
      const w = pa.clientWidth;
      const h = pa.clientHeight;
      if (w >= 40 && h >= 40) onResize(w, h, pa);
    };
    let ro = null;
    if (typeof ResizeObserver === "function") {
      ro = new ResizeObserver(() => measure());
      ro.observe(host.root);
    }
    window.addEventListener("resize", measure);
    host.setCleanup(() => {
      if (ro) { try { ro.disconnect(); } catch {} }
      window.removeEventListener("resize", measure);
    });
    return () => requestAnimationFrame(measure);
  }

  function todayStr() {
    return new Date().toISOString().slice(0, 10);
  }

  function loadStats() {
    try {
      return JSON.parse(localStorage.getItem(STATS_KEY) || "{}") || {};
    } catch {
      return {};
    }
  }

  function saveStats(mutator, onChanged) {
    const st = loadStats();
    mutator(st);
    try {
      localStorage.setItem(STATS_KEY, JSON.stringify(st));
    } catch {}
    if (typeof onChanged === "function") onChanged();
    return st;
  }

  function loadDailyState() {
    try {
      const raw = JSON.parse(localStorage.getItem(STATE_KEY) || "{}") || {};
      if (raw.date !== todayStr()) return { date: todayStr() };
      return raw;
    } catch {
      return { date: todayStr() };
    }
  }

  function saveDailyState(patch) {
    const cur = loadDailyState();
    Object.assign(cur, patch, { date: todayStr() });
    try {
      localStorage.setItem(STATE_KEY, JSON.stringify(cur));
    } catch {}
    return cur;
  }

  async function fetchDailyBundle(opts) {
    const cacheTag = `${todayStr()}:${opts.aiEnabled ? 1 : 0}:${opts.difficulty}`;
    if (dailyCache && dailyCache._tag === cacheTag) {
      return dailyCache;
    }
    const qs = `ai=${opts.aiEnabled ? 1 : 0}&difficulty=${encodeURIComponent(opts.difficulty)}&t=${Date.now()}`;
    const res = await fetch(`${API_GAMES}/daily?${qs}`, { cache: "no-store" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    dailyCache = await res.json();
    dailyCache._tag = cacheTag;
    return dailyCache;
  }

  async function requestAiHint(game, context, opts) {
    const res = await fetch(`${API_GAMES}/hint`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ game, context, use_ai: opts.aiEnabled }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return res.json();
  }

  function expandBtnHtml(host, gameId) {
    if (!host.inline) return "";
    return `<button type="button" class="kg-btn kg-expand-btn" data-kg-expand="${gameId}" aria-label="Expand game" title="Open larger modal"><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="15 3 21 3 21 9"/><polyline points="9 21 3 21 3 15"/><line x1="21" y1="3" x2="14" y2="10"/><line x1="3" y1="21" x2="10" y2="14"/></svg></button>`;
  }

  function wireExpandBtn(host) {
    if (!host.inline) return;
    const btn = host.root.querySelector("[data-kg-expand]");
    if (btn) {
      btn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        const gid = btn.getAttribute("data-kg-expand") || "wordle";
        if (window.parent && window.parent !== window) {
          window.parent.postMessage(
            { type: "kiosk-games-open", game: gid, aiEnabled: host.opts.aiEnabled, difficulty: host.opts.difficulty },
            "*"
          );
        }
      });
    }
  }

  // =========================================================================
  // 1. DAILY WORDLE
  // =========================================================================
  async function mountWordle(host) {
    host.root.innerHTML = `<div class="kg-banner">Loading today's Wordle…</div>`;
    let bundle;
    try {
      bundle = await fetchDailyBundle(host.opts);
    } catch {
      host.root.innerHTML = `<div class="kg-banner">Could not load today's Wordle. Check connection.</div>`;
      return;
    }
    if (!host.isAlive()) return;

    const target = String(bundle.wordle?.word || "AMBER").toUpperCase();
    const wordFact = String(bundle.wordle?.fact || "");
    const ds = loadDailyState();
    let guesses = Array.isArray(ds.wordleGuesses) ? ds.wordleGuesses.slice(0, 6) : [];
    let current = "";
    let done = guesses.includes(target) || guesses.length >= 6;
    let checking = false;
    let anim = { popCol: -1, flipRow: -1, winRow: -1, shakeRow: -1 };
    let bannerMsg = done
      ? guesses.includes(target)
        ? `Solved in ${guesses.length}/6! ${wordFact}`
        : `Answer: ${target}. ${wordFact}`
      : "";

    function scoreGuess(g) {
      const res = Array(5).fill("absent");
      const rem = target.split("");
      for (let i = 0; i < 5; i++) {
        if (g[i] === rem[i]) {
          res[i] = "correct";
          rem[i] = null;
        }
      }
      for (let i = 0; i < 5; i++) {
        if (res[i] === "correct") continue;
        const idx = rem.indexOf(g[i]);
        if (idx !== -1) {
          res[i] = "present";
          rem[idx] = null;
        }
      }
      return res;
    }

    function keyStates() {
      const rank = { absent: 1, present: 2, correct: 3 };
      const map = {};
      guesses.forEach((g) => {
        const sc = scoreGuess(g);
        for (let i = 0; i < 5; i++) {
          const ch = g[i];
          if (!map[ch] || rank[sc[i]] > rank[map[ch]]) map[ch] = sc[i];
        }
      });
      return map;
    }

    function layoutWordle(pw, ph, pa) {
      const keyH = Math.max(34, Math.min(68, Math.floor(ph * (host.inline ? 0.105 : 0.095))));
      const kbGap = Math.max(4, Math.round(keyH * 0.13));
      const kbTotalH = keyH * 3 + kbGap * 2;
      const availH = Math.max(120, ph - kbTotalH - 14);
      const gGap = Math.max(4, Math.min(10, Math.round(availH * 0.018)));
      const cell = Math.max(24, Math.floor(Math.min((availH - gGap * 5) / 6, (pw - gGap * 4) / 5)));
      pa.style.setProperty("--wd-cell", `${cell}px`);
      pa.style.setProperty("--wd-gap", `${gGap}px`);
      pa.style.setProperty("--wd-fz", `${Math.max(14, Math.round(cell * 0.54))}px`);
      pa.style.setProperty("--wd-key-h", `${keyH}px`);
      pa.style.setProperty("--wd-kb-gap", `${kbGap}px`);
      pa.style.setProperty("--wd-key-fz", `${Math.max(12, Math.round(keyH * 0.34))}px`);
    }
    const triggerWordleLayout = bindResize(host, layoutWordle);

    function render() {
      const st = loadStats().wordle || {};
      const kmap = keyStates();
      let rowsHtml = "";
      for (let r = 0; r < 6; r++) {
        const g = guesses[r];
        const sc = g ? scoreGuess(g) : null;
        let cells = "";
        for (let c = 0; c < 5; c++) {
          const ch = g ? g[c] : r === guesses.length ? current[c] || "" : "";
          let cls = sc ? ` ${sc[c]}` : ch ? " filled" : "";
          let stAttr = "";
          if (r === guesses.length && c === anim.popCol) cls += " wd-pop";
          if (r === anim.flipRow) {
            cls += " wd-flip";
            stAttr = ` style="--wd-d:${c * 95}ms;"`;
          } else if (r === anim.winRow) {
            cls += " wd-win";
            stAttr = ` style="--wd-d:${c * 75}ms;"`;
          }
          cells += `<div class="wd-cell${cls}"${stAttr}>${esc(ch)}</div>`;
        }
        const rowCls = r === anim.shakeRow ? " wd-shake" : "";
        rowsHtml += `<div class="wd-row${rowCls}">${cells}</div>`;
      }
      anim = { popCol: -1, flipRow: -1, winRow: -1, shakeRow: -1 };
      const kbRows = [
        ["Q", "W", "E", "R", "T", "Y", "U", "I", "O", "P"],
        ["A", "S", "D", "F", "G", "H", "J", "K", "L"],
        ["ENTER", "Z", "X", "C", "V", "B", "N", "M", "DEL"],
      ];
      const kbHtml = kbRows
        .map(
          (row) =>
            `<div class="wd-kb-row">${row
              .map((k) => {
                const wide = k.length > 1 ? " wide" : "";
                const ks = kmap[k] ? ` ${kmap[k]}` : "";
                const label = k === "DEL" ? SVG.backspace : k;
                return `<button type="button" class="wd-key${wide}${ks}" data-wkey="${k}" style="display:inline-flex;align-items:center;justify-content:center;">${label}</button>`;
              })
              .join("")}</div>`
        )
        .join("");

      const metaHtml = `
        ${host.inline ? `<span style="display:inline-flex;align-items:center;gap:5px;">${GAMES[0].ico}<strong>Wordle</strong></span>` : ""}
        <span style="display:inline-flex;align-items:center;gap:4px;">${SVG.flame}<strong>${st.streak || 0}</strong></span>
        <span style="display:inline-flex;align-items:center;gap:4px;">${SVG.trophy}<strong>${st.wins || 0}</strong></span>
      `;
      const actionsHtml = `
        <button type="button" class="kg-btn" data-wd-hint ${done ? "disabled" : ""}>${host.opts.aiEnabled ? SVG.sparkle : SVG.bulb}<span>${host.opts.aiEnabled ? "AI Hint" : "Hint"}</span></button>
        ${expandBtnHtml(host, "wordle")}
      `;
      host.renderChrome(
        metaHtml,
        actionsHtml,
        `<div class="kg-banner" data-wd-banner>${esc(bannerMsg)}</div>
         <div class="kg-playarea">
           <div class="wd-grid">${rowsHtml}</div>
           <div class="wd-kb">${kbHtml}</div>
         </div>`
      );

      wireExpandBtn(host);
      triggerWordleLayout();
      host.root.querySelectorAll("[data-wkey]").forEach((b) => {
        b.addEventListener("click", () => handleKey(b.dataset.wkey));
      });
      const hintBtn = host.q("[data-wd-hint]");
      if (hintBtn) {
        hintBtn.addEventListener("click", async () => {
          hintBtn.disabled = true;
          bannerMsg = "Getting a subtle clue…";
          const bEl = host.root.querySelector("[data-wd-banner]");
          if (bEl) bEl.textContent = bannerMsg;
          try {
            const h = await requestAiHint("wordle", { word: target, guesses }, host.opts);
            bannerMsg = `Hint: ${h.hint || "Try common vowels."}`;
          } catch {
            bannerMsg = `Starts with "${target[0]}".`;
          }
          render();
        });
      }
    }

    async function handleKey(k) {
      if (done || checking) return;
      if (k === "DEL" || k === "Backspace") {
        current = current.slice(0, -1);
        render();
        return;
      }
      if (k === "ENTER" || k === "Enter") {
        if (current.length < 5) {
          bannerMsg = "Enter a 5-letter word.";
          anim.shakeRow = guesses.length;
          render();
          return;
        }
        const candidate = current;
        if (candidate !== target) {
          checking = true;
          let ok = true;
          try {
            const res = await fetch(`${API_GAMES}/wordle-check?word=${encodeURIComponent(candidate)}`, { cache: "no-store" });
            if (res.ok) {
              const d = await res.json();
              ok = Boolean(d.valid);
            }
          } catch {}
          checking = false;
          if (!host.isAlive()) return;
          if (!ok) {
            bannerMsg = `"${candidate}" is not in the word list.`;
            anim.shakeRow = guesses.length;
            render();
            return;
          }
        }
        const rowIdx = guesses.length;
        guesses.push(candidate);
        current = "";
        saveDailyState({ wordleGuesses: guesses });
        anim.flipRow = rowIdx;
        if (guesses[rowIdx] === target) {
          done = true;
          anim.winRow = rowIdx;
          bannerMsg = `Solved in ${guesses.length}/6! ${wordFact}`;
          saveStats((st) => {
            const w = st.wordle || { wins: 0, streak: 0, lastDate: "" };
            if (w.lastDate !== todayStr()) {
              w.wins = (w.wins || 0) + 1;
              w.streak = (w.streak || 0) + 1;
              w.lastDate = todayStr();
              w.solvedToday = true;
            }
            st.wordle = w;
          }, host.onStats);
        } else if (guesses.length >= 6) {
          done = true;
          bannerMsg = `Answer: ${target}. ${wordFact}`;
          saveStats((st) => {
            const w = st.wordle || { wins: 0, streak: 0, lastDate: "" };
            w.streak = 0;
            w.lastDate = todayStr();
            w.solvedToday = false;
            st.wordle = w;
          }, host.onStats);
        } else {
          bannerMsg = "";
        }
        render();
        return;
      }
      if (/^[A-Z]$/.test(k) && current.length < 5) {
        current += k;
        anim.popCol = current.length - 1;
        render();
      }
    }

    const onKeyDown = (ev) => {
      if (!host.isKeyTarget()) return;
      if (ev.key === "Backspace") handleKey("DEL");
      else if (ev.key === "Enter") handleKey("ENTER");
      else if (/^[a-zA-Z]$/.test(ev.key)) handleKey(ev.key.toUpperCase());
    };
    window.addEventListener("keydown", onKeyDown);
    host.setCleanup(() => window.removeEventListener("keydown", onKeyDown));
    render();
  }

  // =========================================================================
  // 2. CONNECTIONS
  // =========================================================================
  async function mountConnections(host, forceFresh = false) {
    host.root.innerHTML = `<div class="kg-banner">${forceFresh ? "Generating a brand-new Connections puzzle…" : "Loading today's Connections…"}</div>`;
    let puzzle;
    try {
      if (forceFresh) {
        const qs = `fresh=1&ai=${host.opts.aiEnabled ? 1 : 0}&difficulty=${encodeURIComponent(host.opts.difficulty)}&t=${Date.now()}`;
        const res = await fetch(`${API_GAMES}/connections?${qs}`, { cache: "no-store" });
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        puzzle = (await res.json()).connections;
      } else {
        const bundle = await fetchDailyBundle(host.opts);
        puzzle = bundle.connections;
      }
    } catch {
      host.root.innerHTML = `<div class="kg-banner">Could not load Connections puzzle.</div>`;
      return;
    }
    if (!host.isAlive() || !puzzle) return;

    const groups = puzzle.groups || [];
    let solved = [];
    let remaining = [];
    groups.forEach((g) => g.words.forEach((w) => remaining.push(w)));
    for (let i = remaining.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [remaining[i], remaining[j]] = [remaining[j], remaining[i]];
    }
    let selected = [];
    let mistakes = 0;
    const maxMistakes = 4;
    let bannerMsg = puzzle.ai_generated ? "AI puzzle ready — find 4 groups of 4." : "Find 4 groups of 4 related words.";
    let gameOver = false;
    let cnAnim = { shakeSel: false, shuffleWave: false, newSolvedIdx: -1 };

    function render() {
      const st = loadStats().connections || {};
      const solvedHtml = solved
        .map(
          (g, idx) =>
            `<div class="cn-solved d${g.difficulty || 1}${idx === cnAnim.newSolvedIdx ? " cn-banner-in" : ""}">
               <div class="cn-solved-title">${esc(g.title)}</div>
               <div class="cn-solved-words">${esc(g.words.join(", "))}</div>
             </div>`
        )
        .join("");
      const tilesHtml = remaining
        .map((w, idx) => {
          const isSel = selected.includes(w);
          const shake = isSel && cnAnim.shakeSel ? " cn-shake" : "";
          const shuf = cnAnim.shuffleWave ? " cn-shuffle" : "";
          const dAttr = cnAnim.shuffleWave ? ` style="--cn-d:${idx * 16}ms;"` : "";
          return `<button type="button" class="cn-tile${isSel ? " sel" : ""}${shake}${shuf}"${dAttr} data-cnw="${esc(w)}">${esc(w)}</button>`;
        })
        .join("");
      cnAnim = { shakeSel: false, shuffleWave: false, newSolvedIdx: -1 };
      const dotsHtml = Array.from({ length: maxMistakes }, (_, i) => `<span class="cn-dot${i < mistakes ? " used" : ""}"></span>`).join("");

      host.renderChrome(
        `<span>Mistakes: <span class="cn-dots">${dotsHtml}</span></span>
         <span style="display:inline-flex;align-items:center;gap:4px;">${SVG.flame}<strong>${st.streak || 0}</strong></span>`,
        `<button type="button" class="kg-btn" data-cn-shuffle ${gameOver ? "disabled" : ""}>${SVG.shuffle}<span>Shuffle</span></button>
         <button type="button" class="kg-btn" data-cn-clear ${!selected.length || gameOver ? "disabled" : ""}>${SVG.clear}<span>Clear</span></button>
         <button type="button" class="kg-btn" data-cn-hint ${gameOver ? "disabled" : ""}>${host.opts.aiEnabled ? SVG.sparkle : SVG.bulb}<span>${host.opts.aiEnabled ? "AI Hint" : "Hint"}</span></button>
         <button type="button" class="kg-btn primary" data-cn-submit ${selected.length !== 4 || gameOver ? "disabled" : ""}>${SVG.check}<span>Submit</span></button>
         <button type="button" class="kg-btn" data-cn-new>${SVG.refresh}<span>New</span></button>
         ${expandBtnHtml(host, "connections")}`,
        `<div class="kg-banner" data-cn-banner>${esc(bannerMsg)}</div>
         <div class="kg-playarea">
           <div class="cn-wrap">
             ${solvedHtml}
             ${remaining.length ? `<div class="cn-grid">${tilesHtml}</div>` : ""}
           </div>
         </div>`
      );

      wireExpandBtn(host);
      host.root.querySelectorAll("[data-cnw]").forEach((btn) => {
        btn.addEventListener("click", () => {
          if (gameOver) return;
          const w = btn.dataset.cnw;
          const idx = selected.indexOf(w);
          if (idx !== -1) selected.splice(idx, 1);
          else if (selected.length < 4) selected.push(w);
          render();
        });
      });
      const shBtn = host.q("[data-cn-shuffle]");
      if (shBtn) {
        shBtn.addEventListener("click", () => {
          for (let i = remaining.length - 1; i > 0; i--) {
            const j = Math.floor(Math.random() * (i + 1));
            [remaining[i], remaining[j]] = [remaining[j], remaining[i]];
          }
          cnAnim.shuffleWave = true;
          render();
        });
      }
      const clrBtn = host.q("[data-cn-clear]");
      if (clrBtn) clrBtn.addEventListener("click", () => { selected = []; render(); });
      const newBtn = host.q("[data-cn-new]");
      if (newBtn) newBtn.addEventListener("click", () => mountConnections(host, true));
      const hintBtn = host.q("[data-cn-hint]");
      if (hintBtn) {
        hintBtn.addEventListener("click", async () => {
          hintBtn.disabled = true;
          bannerMsg = "Getting a category nudge…";
          const bEl = host.root.querySelector("[data-cn-banner]");
          if (bEl) bEl.textContent = bannerMsg;
          const unsolved = groups.filter((g) => !solved.includes(g));
          try {
            const h = await requestAiHint("connections", { remaining_groups: unsolved }, host.opts);
            bannerMsg = `Hint: ${h.hint || "Look for a hidden theme."}`;
          } catch {
            bannerMsg = unsolved[0] ? `Try pairing "${unsolved[0].words[0]}" and "${unsolved[0].words[1]}".` : "";
          }
          render();
        });
      }
      const subBtn = host.q("[data-cn-submit]");
      if (subBtn) {
        subBtn.addEventListener("click", () => {
          if (selected.length !== 4 || gameOver) return;
          const match = groups.find((g) => !solved.includes(g) && g.words.every((w) => selected.includes(w)));
          if (match) {
            cnAnim.newSolvedIdx = solved.length;
            solved.push(match);
            remaining = remaining.filter((w) => !match.words.includes(w));
            selected = [];
            if (solved.length === 4) {
              gameOver = true;
              bannerMsg = "Perfect! You solved all 4 categories.";
              saveStats((st) => {
                const c = st.connections || { wins: 0, streak: 0, lastDate: "" };
                if (c.lastDate !== todayStr()) {
                  c.wins = (c.wins || 0) + 1;
                  c.streak = (c.streak || 0) + 1;
                  c.lastDate = todayStr();
                  c.solvedToday = true;
                }
                st.connections = c;
              }, host.onStats);
            } else {
              bannerMsg = `Found "${match.title}"!`;
            }
          } else {
            const oneAway = groups.some((g) => !solved.includes(g) && g.words.filter((w) => selected.includes(w)).length === 3);
            mistakes += 1;
            if (mistakes >= maxMistakes) {
              gameOver = true;
              solved = groups.slice();
              remaining = [];
              selected = [];
              bannerMsg = "Out of tries — here were the 4 groups.";
            } else {
              cnAnim.shakeSel = true;
              bannerMsg = oneAway ? "One away! Three of those belong together." : "Not quite a group — try again.";
            }
          }
          render();
        });
      }
    }
    render();
  }

  // =========================================================================
  // 3. 2048 (Smooth GPU-Accelerated Sliding Tiles + Merge Pop)
  // =========================================================================
  function mount2048(host) {
    const COLORS = {
      2: ["#eee4da", "#1c1917"],
      4: ["#ede0c8", "#1c1917"],
      8: ["#f2b179", "#ffffff"],
      16: ["#f59563", "#ffffff"],
      32: ["#f67c5f", "#ffffff"],
      64: ["#d95d39", "#ffffff"],
      128: ["#edcf72", "#1c1917"],
      256: ["#edcc61", "#1c1917"],
      512: ["#edc850", "#1c1917"],
      1024: ["#edc53f", "#1c1917"],
      2048: ["#10b981", "#ffffff"],
    };

    let board = []; // 4x4 of tile objects { id, val, r, c } or null
    let nextTileId = 1;
    let score = 0;
    let best = (loadStats()["2048"] || {}).best || 0;
    const tileEls = new Map(); // id -> DOM element

    const dpadHtml = `<div class="arc-dpad" aria-label="2048 Controls">
      <span></span>
      <button type="button" data-g2dir="up" aria-label="Up"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="m18 15-6-6-6 6"/></svg></button>
      <span></span>
      <button type="button" data-g2dir="left" aria-label="Left"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="m15 18-6-6 6-6"/></svg></button>
      <span></span>
      <button type="button" data-g2dir="right" aria-label="Right"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="m9 18 6-6-6-6"/></svg></button>
      <span></span>
      <button type="button" data-g2dir="down" aria-label="Down"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="m6 9 6 6 6-6"/></svg></button>
      <span></span>
    </div>`;

    host.renderChrome(
      `<span style="display:inline-flex;align-items:center;gap:4px;">${SVG.star}<strong data-g2-score>0</strong></span>
       <span style="display:inline-flex;align-items:center;gap:4px;">${SVG.trophy}<strong data-g2-best>${best.toLocaleString()}</strong></span>`,
      `<button type="button" class="kg-btn" data-g2-new>${SVG.refresh}<span>New</span></button>
       ${expandBtnHtml(host, "2048")}`,
      `<div class="kg-banner" data-g2-banner>${host.inline ? "" : "Swipe anywhere on the board (or tap arrows) to merge tiles."}</div>
       <div class="kg-playarea">
         <div class="arc-wrap">
           <div class="g2048-board" data-g2-board>
             <div class="g2048-bg">${'<div class="g2048-slot"></div>'.repeat(16)}</div>
             <div class="g2048-tiles" data-g2-tiles></div>
           </div>
           ${dpadHtml}
         </div>
       </div>`
    );

    wireExpandBtn(host);
    const boardEl = host.root.querySelector("[data-g2-board]");
    const tilesLayer = host.root.querySelector("[data-g2-tiles]");
    const scoreEl = host.q("[data-g2-score]");
    const bestEl = host.q("[data-g2-best]");
    const bannerEl = host.root.querySelector("[data-g2-banner]");

    function styleTileInner(inner, val) {
      const [bg, fg] = COLORS[val] || ["#0f172a", "#ffffff"];
      const fz = val >= 1024 ? "var(--g2-fz-sm, 22px)" : val >= 128 ? "var(--g2-fz-md, 26px)" : "var(--g2-fz-lg, 32px)";
      inner.style.background = bg;
      inner.style.color = fg;
      inner.style.fontSize = fz;
      inner.textContent = String(val);
    }

    const trigger2048Layout = bindResize(host, (pw, ph, pa) => {
      const dpad = pa.querySelector(".arc-dpad");
      const dpadBtn = Math.max(44, Math.min(78, Math.floor(Math.min(ph * 0.145, pw * 0.09))));
      if (dpad) dpad.style.setProperty("--dpad-btn", `${dpadBtn}px`);
      const dpadTotal = dpadBtn * 3 + 16 + 24;
      const boardSz = Math.max(160, Math.floor(Math.min(ph - 4, pw - dpadTotal)));
      const gap = Math.max(6, Math.round(boardSz * 0.024));
      if (boardEl) {
        boardEl.style.width = `${boardSz}px`;
        boardEl.style.height = `${boardSz}px`;
        boardEl.style.setProperty("--g2-pad", `${gap}px`);
        boardEl.style.setProperty("--g2-gap", `${gap}px`);
        boardEl.style.setProperty("--g2-fz-sm", `${Math.max(14, Math.round(boardSz * 0.068))}px`);
        boardEl.style.setProperty("--g2-fz-md", `${Math.max(16, Math.round(boardSz * 0.086))}px`);
        boardEl.style.setProperty("--g2-fz-lg", `${Math.max(18, Math.round(boardSz * 0.112))}px`);
      }
    });
    trigger2048Layout();

    function createTileDom(tile, animClass) {
      const el = document.createElement("div");
      el.className = "g2048-tile";
      el.style.setProperty("--r", String(tile.r));
      el.style.setProperty("--c", String(tile.c));
      const inner = document.createElement("div");
      inner.className = `g2048-tile-in${animClass ? ` ${animClass}` : ""}`;
      styleTileInner(inner, tile.val);
      el.appendChild(inner);
      tilesLayer.appendChild(el);
      tileEls.set(tile.id, el);
      return el;
    }

    function syncHud(msg) {
      if (scoreEl) scoreEl.textContent = score.toLocaleString();
      if (bestEl) bestEl.textContent = best.toLocaleString();
      if (bannerEl && msg !== undefined) bannerEl.textContent = msg;
    }

    function spawn() {
      const empty = [];
      for (let r = 0; r < 4; r++) for (let c = 0; c < 4; c++) if (!board[r][c]) empty.push([r, c]);
      if (!empty.length) return;
      const [r, c] = empty[Math.floor(Math.random() * empty.length)];
      const tile = { id: nextTileId++, val: Math.random() < 0.9 ? 2 : 4, r, c };
      board[r][c] = tile;
      createTileDom(tile, "g2048-new");
    }

    function reset() {
      board = Array.from({ length: 4 }, () => [null, null, null, null]);
      score = 0;
      tileEls.clear();
      if (tilesLayer) tilesLayer.innerHTML = "";
      syncHud(host.inline ? "" : "Swipe anywhere on the board to merge tiles.");
      spawn();
      spawn();
    }

    function hasMoves() {
      for (let r = 0; r < 4; r++) {
        for (let c = 0; c < 4; c++) {
          if (!board[r][c]) return true;
          if (c < 3 && board[r][c + 1] && board[r][c].val === board[r][c + 1].val) return true;
          if (r < 3 && board[r + 1][c] && board[r][c].val === board[r + 1][c].val) return true;
        }
      }
      return false;
    }

    function slideTiles(line) {
      const nz = line.filter(Boolean);
      const out = [];
      const absorbed = [];
      const merged = [];
      for (let i = 0; i < nz.length; i++) {
        if (nz[i + 1] && nz[i].val === nz[i + 1].val) {
          const keeper = nz[i];
          const gone = nz[i + 1];
          keeper.val *= 2;
          score += keeper.val;
          out.push(keeper);
          merged.push(keeper);
          absorbed.push({ gone, dest: keeper });
          i++;
        } else {
          out.push(nz[i]);
        }
      }
      while (out.length < 4) out.push(null);
      return { out, absorbed, merged };
    }

    function move(dir) {
      let moved = false;
      const allAbsorbed = [];
      const allMerged = [];

      const applyLine = (coords) => {
        const line = coords.map(([r, c]) => board[r][c]);
        const { out, absorbed, merged } = slideTiles(line);
        for (let i = 0; i < 4; i++) {
          const [r, c] = coords[i];
          const t = out[i];
          if (t && (t.r !== r || t.c !== c)) moved = true;
          board[r][c] = t;
          if (t) { t.r = r; t.c = c; }
        }
        if (absorbed.length) moved = true;
        allAbsorbed.push(...absorbed);
        allMerged.push(...merged);
      };

      if (dir === "left") {
        for (let r = 0; r < 4; r++) applyLine([[r, 0], [r, 1], [r, 2], [r, 3]]);
      } else if (dir === "right") {
        for (let r = 0; r < 4; r++) applyLine([[r, 3], [r, 2], [r, 1], [r, 0]]);
      } else if (dir === "up") {
        for (let c = 0; c < 4; c++) applyLine([[0, c], [1, c], [2, c], [3, c]]);
      } else if (dir === "down") {
        for (let c = 0; c < 4; c++) applyLine([[3, c], [2, c], [1, c], [0, c]]);
      }

      if (!moved) return;

      // 1. Glide every surviving tile smoothly to its new (r, c)
      for (let r = 0; r < 4; r++) {
        for (let c = 0; c < 4; c++) {
          const t = board[r][c];
          if (!t) continue;
          const el = tileEls.get(t.id);
          if (el) {
            el.style.setProperty("--r", String(t.r));
            el.style.setProperty("--c", String(t.c));
          }
        }
      }
      // 2. Glide absorbed tiles into their merge target, then remove them
      allAbsorbed.forEach(({ gone, dest }) => {
        const el = tileEls.get(gone.id);
        if (el) {
          el.style.zIndex = "1";
          el.style.setProperty("--r", String(dest.r));
          el.style.setProperty("--c", String(dest.c));
          tileEls.delete(gone.id);
          setTimeout(() => { if (el.parentNode) el.remove(); }, 150);
        }
      });
      // 3. Pop merged tiles after slide completes
      allMerged.forEach((t) => {
        const el = tileEls.get(t.id);
        if (el) {
          el.style.zIndex = "3";
          const inner = el.querySelector(".g2048-tile-in");
          if (inner) {
            setTimeout(() => {
              styleTileInner(inner, t.val);
              inner.classList.remove("g2048-new", "g2048-merge");
              void inner.offsetWidth;
              inner.classList.add("g2048-merge");
            }, 95);
          }
        }
      });

      // Subtle directional board nudge
      if (boardEl) {
        boardEl.classList.remove("nudge-left", "nudge-right", "nudge-up", "nudge-down");
        void boardEl.offsetWidth;
        boardEl.classList.add(`nudge-${dir}`);
      }

      if (score > best) {
        best = score;
        saveStats((st) => { st["2048"] = { best }; }, host.onStats);
      }

      setTimeout(() => {
        if (!host.isAlive()) return;
        spawn();
        syncHud(!hasMoves() ? `No moves left! Final score: ${score.toLocaleString()}.` : undefined);
      }, 115);
      syncHud();
    }

    host.q("[data-g2-new]").addEventListener("click", reset);
    host.root.querySelectorAll("[data-g2dir]").forEach((b) => b.addEventListener("click", () => move(b.dataset.g2dir)));
    if (boardEl) {
      let sx = 0, sy = 0;
      boardEl.addEventListener("pointerdown", (ev) => {
        sx = ev.clientX;
        sy = ev.clientY;
        try { boardEl.setPointerCapture(ev.pointerId); } catch {}
      });
      boardEl.addEventListener("pointerup", (ev) => {
        const dx = ev.clientX - sx;
        const dy = ev.clientY - sy;
        if (Math.max(Math.abs(dx), Math.abs(dy)) < 24) return;
        if (Math.abs(dx) > Math.abs(dy)) move(dx > 0 ? "right" : "left");
        else move(dy > 0 ? "down" : "up");
      });
    }

    const onKey = (ev) => {
      if (!host.isKeyTarget()) return;
      const map = { ArrowLeft: "left", ArrowRight: "right", ArrowUp: "up", ArrowDown: "down" };
      if (map[ev.key]) {
        ev.preventDefault();
        move(map[ev.key]);
      }
    };
    window.addEventListener("keydown", onKey);
    host.setCleanup(() => window.removeEventListener("keydown", onKey));
    reset();
  }

  // =========================================================================
  // 4. MINESWEEPER
  // =========================================================================
  function mountMinesweeper(host) {
    const DIFFS = {
      easy: { label: "8×8", rows: 8, cols: 8, mines: 10 },
      med: { label: "10×10", rows: 10, cols: 10, mines: 18 },
      hard: { label: "12×12", rows: 12, cols: 12, mines: 28 },
    };
    const NUM_CLR = ["", "#38bdf8", "#22c55e", "#ef4444", "#8b5cf6", "#f59e0b", "#06b6d4", "#ec4899", "#94a3b8"];

    let diffKey = "easy";
    let grid = [];
    let firstClick = true;
    let flagMode = false;
    let gameOver = false;
    let startAt = 0;
    let elapsed = 0;
    let timerId = null;
    let hintCell = null;
    let msAnim = { revealed: new Map(), flagged: null, boom: false };
    let bannerMsg = host.inline ? "" : "Tap a square to start (first tap is always safe).";

    function reset() {
      clearInterval(timerId);
      timerId = null;
      const { rows, cols } = DIFFS[diffKey];
      grid = Array.from({ length: rows }, () =>
        Array.from({ length: cols }, () => ({ mine: false, open: false, flag: false, adj: 0 }))
      );
      firstClick = true;
      gameOver = false;
      elapsed = 0;
      hintCell = null;
      bannerMsg = host.inline ? "" : "Tap a square to start (first tap is always safe).";
      render();
    }

    function placeMines(safeR, safeC) {
      const { rows, cols, mines } = DIFFS[diffKey];
      let placed = 0;
      while (placed < mines) {
        const r = Math.floor(Math.random() * rows);
        const c = Math.floor(Math.random() * cols);
        if (grid[r][c].mine || (Math.abs(r - safeR) <= 1 && Math.abs(c - safeC) <= 1)) continue;
        grid[r][c].mine = true;
        placed++;
      }
      for (let r = 0; r < rows; r++) {
        for (let c = 0; c < cols; c++) {
          let cnt = 0;
          for (let dr = -1; dr <= 1; dr++) {
            for (let dc = -1; dc <= 1; dc++) {
              const nr = r + dr, nc = c + dc;
              if (nr >= 0 && nr < rows && nc >= 0 && nc < cols && grid[nr][nc].mine) cnt++;
            }
          }
          grid[r][c].adj = cnt;
        }
      }
      startAt = Date.now();
      timerId = setInterval(() => {
        if (!gameOver && host.isAlive()) {
          elapsed = Math.floor((Date.now() - startAt) / 1000);
          const tEl = host.q("[data-ms-time]");
          if (tEl) tEl.textContent = `${elapsed}s`;
        }
      }, 1000);
    }

    function reveal(r, c, originR = r, originC = c) {
      const { rows, cols } = DIFFS[diffKey];
      const cell = grid[r][c];
      if (cell.open || cell.flag) return;
      cell.open = true;
      const dist = Math.hypot(r - originR, c - originC);
      msAnim.revealed.set(`${r},${c}`, Math.min(260, Math.round(dist * 24)));
      if (cell.adj === 0 && !cell.mine) {
        for (let dr = -1; dr <= 1; dr++) {
          for (let dc = -1; dc <= 1; dc++) {
            const nr = r + dr, nc = c + dc;
            if (nr >= 0 && nr < rows && nc >= 0 && nc < cols) reveal(nr, nc, originR, originC);
          }
        }
      }
    }

    function checkWin() {
      const { rows, cols, mines } = DIFFS[diffKey];
      let opened = 0;
      for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) if (grid[r][c].open) opened++;
      if (opened === rows * cols - mines) {
        gameOver = true;
        clearInterval(timerId);
        elapsed = Math.max(1, Math.floor((Date.now() - startAt) / 1000));
        bannerMsg = `Board cleared in ${elapsed}s!`;
        saveStats((st) => {
          const m = st.minesweeper || { wins: 0, bestSec: null };
          m.wins = (m.wins || 0) + 1;
          if (!m.bestSec || elapsed < m.bestSec) m.bestSec = elapsed;
          st.minesweeper = m;
        }, host.onStats);
      }
    }

    function layoutMs(pw, ph, pa) {
      const { cols } = DIFFS[diffKey];
      const gridEl = pa.querySelector(".ms-grid");
      if (!gridEl) return;
      const gap = host.inline ? 3 : 5;
      const pad = host.inline ? 12 : 18;
      const avail = Math.min(pw, ph) - pad - gap * (cols - 1) - 4;
      const cellPx = Math.max(20, Math.floor(avail / cols));
      gridEl.style.gridTemplateColumns = `repeat(${cols}, ${cellPx}px)`;
      gridEl.style.setProperty("--ms-cell", `${cellPx}px`);
      gridEl.style.setProperty("--ms-gap", `${gap}px`);
      gridEl.style.setProperty("--ms-pad", `${Math.round(pad / 2)}px`);
      gridEl.style.setProperty("--ms-fz", `${Math.max(12, Math.round(cellPx * 0.46))}px`);
      gridEl.style.setProperty("--ms-ico", `${Math.max(12, Math.round(cellPx * 0.50))}px`);
    }
    const triggerMsLayout = bindResize(host, layoutMs);

    function render() {
      const { rows, cols, mines } = DIFFS[diffKey];
      let flags = 0;
      grid.forEach((row) => row.forEach((c) => { if (c.flag) flags++; }));
      let html = "";
      for (let r = 0; r < rows; r++) {
        for (let c = 0; c < cols; c++) {
          const cell = grid[r][c];
          const isHint = hintCell && hintCell[0] === r && hintCell[1] === c;
          let cls = "ms-cell";
          let content = "";
          let style = "";
          if (cell.open) {
            cls += " open";
            if (cell.mine) {
              cls += " mine";
              content = SVG.mine;
            } else if (cell.adj > 0) {
              style += `color:${NUM_CLR[cell.adj]};`;
              content = String(cell.adj);
            }
          } else if (cell.flag) {
            cls += " flag";
            content = SVG.flag;
          }
          const key = `${r},${c}`;
          if (msAnim.revealed.has(key)) {
            cls += " ms-reveal";
            style += `--ms-d:${msAnim.revealed.get(key)}ms;`;
          }
          if (msAnim.flagged === key) cls += " ms-flag-pop";
          if (isHint) cls += " hint";
          html += `<button type="button" class="${cls}" data-mr="${r}" data-mc="${c}" style="${style}">${content}</button>`;
        }
      }
      const boomCls = msAnim.boom ? " ms-boom" : "";
      msAnim = { revealed: new Map(), flagged: null, boom: false };
      host.renderChrome(
        `<span style="display:inline-flex;align-items:center;gap:4px;color:#ef4444;">${SVG.mine}<strong>${Math.max(0, mines - flags)}</strong></span>
         <span style="display:inline-flex;align-items:center;gap:4px;">${SVG.clock}<strong data-ms-time>${elapsed}s</strong></span>`,
        `${Object.entries(DIFFS)
          .map(([k, v]) => `<button type="button" class="kg-btn${k === diffKey ? " primary" : ""}" data-mdiff="${k}">${v.label}</button>`)
          .join("")}
         <button type="button" class="kg-btn${flagMode ? " active" : ""}" data-ms-flag>${SVG.flag}<span>${flagMode ? "Flag: ON" : "Flag: OFF"}</span></button>
         <button type="button" class="kg-btn" data-ms-hint ${gameOver ? "disabled" : ""}>${SVG.bulb}<span>Hint</span></button>
         <button type="button" class="kg-btn" data-ms-new>${SVG.refresh}<span>Reset</span></button>
         ${expandBtnHtml(host, "minesweeper")}`,
        `<div class="kg-banner">${esc(bannerMsg)}</div>
         <div class="kg-playarea">
           <div class="ms-grid${boomCls}" style="grid-template-columns:repeat(${cols}, var(--ms-cell, 48px));">${html}</div>
         </div>`
      );

      wireExpandBtn(host);
      triggerMsLayout();
      host.qa("[data-mdiff]").forEach((b) => {
        b.addEventListener("click", () => { diffKey = b.dataset.mdiff; reset(); });
      });
      const flBtn = host.q("[data-ms-flag]");
      if (flBtn) flBtn.addEventListener("click", () => { flagMode = !flagMode; render(); });
      const nwBtn = host.q("[data-ms-new]");
      if (nwBtn) nwBtn.addEventListener("click", reset);
      const hnBtn = host.q("[data-ms-hint]");
      if (hnBtn) {
        hnBtn.addEventListener("click", () => {
          if (gameOver) return;
          if (firstClick) {
            hintCell = [Math.floor(rows / 2), Math.floor(cols / 2)];
            bannerMsg = "Safe starting square highlighted in green.";
            render();
            return;
          }
          const safe = [];
          for (let r = 0; r < rows; r++) for (let c = 0; c < cols; c++) if (!grid[r][c].open && !grid[r][c].mine && !grid[r][c].flag) safe.push([r, c]);
          if (safe.length) {
            hintCell = safe[Math.floor(Math.random() * safe.length)];
            bannerMsg = "Guaranteed safe square highlighted in green.";
            render();
          }
        });
      }
      host.root.querySelectorAll("[data-mr]").forEach((btn) => {
        btn.addEventListener("click", () => {
          if (gameOver) return;
          hintCell = null;
          const r = Number(btn.dataset.mr), c = Number(btn.dataset.mc);
          const cell = grid[r][c];
          if (flagMode) {
            if (!cell.open) {
              cell.flag = !cell.flag;
              if (cell.flag) msAnim.flagged = `${r},${c}`;
            }
            render();
            return;
          }
          if (cell.flag || cell.open) return;
          if (firstClick) {
            firstClick = false;
            placeMines(r, c);
          }
          if (cell.mine) {
            gameOver = true;
            msAnim.boom = true;
            clearInterval(timerId);
            grid.forEach((row) => row.forEach((x) => { if (x.mine) x.open = true; }));
            bannerMsg = "Boom! Tap Reset to play again.";
          } else {
            reveal(r, c, r, c);
            bannerMsg = "";
            checkWin();
          }
          render();
        });
      });
    }

    host.setCleanup(() => clearInterval(timerId));
    reset();
  }

  // =========================================================================
  // 5. SNAKE
  // =========================================================================
  function mountSnake(host) {
    const COLS = 20, ROWS = 16, CELL = 26;
    const W = COLS * CELL, H = ROWS * CELL;
    let snake = [], dir = { x: 1, y: 0 }, nextDir = { x: 1, y: 0 }, food = { x: 12, y: 8 };
    let score = 0, best = (loadStats().snake || {}).best || 0;
    let alive = true, started = !host.inline, tickTimer = null;

    host.renderChrome(
      `<span style="display:inline-flex;align-items:center;gap:4px;">${SVG.star}<strong data-snk-score>0</strong></span>
       <span style="display:inline-flex;align-items:center;gap:4px;">${SVG.trophy}<strong data-snk-best>${best}</strong></span>`,
      `<button type="button" class="kg-btn primary" data-snk-new>${SVG.refresh}<span>New</span></button>
       ${expandBtnHtml(host, "snake")}`,
      `<div class="kg-banner" data-snk-banner>${host.inline ? "" : "Swipe on the board or use the D-pad to steer."}</div>
       <div class="kg-playarea">
         <div class="arc-wrap">
           <div style="position:relative;display:inline-flex;align-items:center;justify-content:center;">
             <canvas class="arc-canvas" data-snk-cv width="${W}" height="${H}"></canvas>
             <button type="button" class="kg-btn primary" data-snk-start style="position:absolute;padding:13px 26px;font-size:16px;border-radius:999px;box-shadow:0 12px 32px rgba(0,0,0,0.5);${started ? "display:none;" : ""}"><svg width="16" height="16" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><polygon points="6 4 20 12 6 20 6 4"/></svg><span>Start Snake</span></button>
           </div>
           <div class="arc-dpad" aria-label="Snake Controls">
             <span></span>
             <button type="button" data-sdir="up" aria-label="Up"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="m18 15-6-6-6 6"/></svg></button>
             <span></span>
             <button type="button" data-sdir="left" aria-label="Left"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="m15 18-6-6 6-6"/></svg></button>
             <span></span>
             <button type="button" data-sdir="right" aria-label="Right"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="m9 18 6-6-6-6"/></svg></button>
             <span></span>
             <button type="button" data-sdir="down" aria-label="Down"><svg width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5"><path d="m6 9 6 6 6-6"/></svg></button>
             <span></span>
           </div>
         </div>
       </div>`
    );

    wireExpandBtn(host);
    const cv = host.root.querySelector("[data-snk-cv]");
    const ctx = cv.getContext("2d");

    const triggerSnakeLayout = bindResize(host, (pw, ph, pa) => {
      const dpad = pa.querySelector(".arc-dpad");
      const dpadBtn = Math.max(44, Math.min(78, Math.floor(Math.min(ph * 0.145, pw * 0.09))));
      if (dpad) dpad.style.setProperty("--dpad-btn", `${dpadBtn}px`);
      const dpadTotal = dpadBtn * 3 + 16 + 24;
      fitCanvasHiDPI(cv, ctx, W, H, Math.max(120, pw - dpadTotal), Math.max(120, ph - 4));
      draw();
    });

    function placeFood() {
      for (let i = 0; i < 200; i++) {
        const fx = Math.floor(Math.random() * COLS);
        const fy = Math.floor(Math.random() * ROWS);
        if (!snake.some((s) => s.x === fx && s.y === fy)) {
          food = { x: fx, y: fy };
          return;
        }
      }
    }

    function startSnake() {
      if (started && alive) return;
      if (!alive) { reset(true); return; }
      started = true;
      const stBtn = host.root.querySelector("[data-snk-start]");
      if (stBtn) stBtn.style.display = "none";
      clearInterval(tickTimer);
      tickTimer = setInterval(tick, 130);
    }

    function setDir(d) {
      if (!started && alive) startSnake();
      if (d === "up" && dir.y !== 1) nextDir = { x: 0, y: -1 };
      else if (d === "down" && dir.y !== -1) nextDir = { x: 0, y: 1 };
      else if (d === "left" && dir.x !== 1) nextDir = { x: -1, y: 0 };
      else if (d === "right" && dir.x !== -1) nextDir = { x: 1, y: 0 };
    }

    function draw() {
      ctx.fillStyle = "#101318";
      ctx.fillRect(0, 0, W, H);
      ctx.strokeStyle = "rgba(255,255,255,0.04)";
      ctx.lineWidth = 1;
      for (let x = 0; x <= COLS; x++) {
        ctx.beginPath(); ctx.moveTo(x * CELL, 0); ctx.lineTo(x * CELL, H); ctx.stroke();
      }
      for (let y = 0; y <= ROWS; y++) {
        ctx.beginPath(); ctx.moveTo(0, y * CELL); ctx.lineTo(W, y * CELL); ctx.stroke();
      }
      ctx.fillStyle = "#d95d39";
      ctx.beginPath();
      ctx.arc(food.x * CELL + CELL / 2, food.y * CELL + CELL / 2, CELL * 0.38, 0, Math.PI * 2);
      ctx.fill();
      snake.forEach((s, i) => {
        ctx.fillStyle = i === 0 ? "#4ade80" : "#22c55e";
        drawRoundRect(ctx, s.x * CELL + 2, s.y * CELL + 2, CELL - 4, CELL - 4, 6);
        ctx.fill();
      });
    }

    function tick() {
      if (!alive || !host.isAlive()) return;
      dir = nextDir;
      const head = { x: snake[0].x + dir.x, y: snake[0].y + dir.y };
      if (head.x < 0 || head.x >= COLS || head.y < 0 || head.y >= ROWS || snake.some((s) => s.x === head.x && s.y === head.y)) {
        alive = false;
        clearInterval(tickTimer);
        const bEl = host.root.querySelector("[data-snk-banner]");
        if (bEl) bEl.textContent = `Game Over! Score: ${score}. Tap New to replay.`;
        return;
      }
      snake.unshift(head);
      if (head.x === food.x && head.y === food.y) {
        score += 1;
        if (score > best) {
          best = score;
          saveStats((st) => { st.snake = { best }; }, host.onStats);
        }
        const sEl = host.q("[data-snk-score]");
        const bEl = host.q("[data-snk-best]");
        if (sEl) sEl.textContent = String(score);
        if (bEl) bEl.textContent = String(best);
        placeFood();
      } else {
        snake.pop();
      }
      draw();
    }

    function reset(autoStart = false) {
      clearInterval(tickTimer);
      snake = [{ x: 8, y: 8 }, { x: 7, y: 8 }, { x: 6, y: 8 }];
      dir = { x: 1, y: 0 };
      nextDir = { x: 1, y: 0 };
      score = 0;
      alive = true;
      started = autoStart || !host.inline;
      placeFood();
      const sEl = host.q("[data-snk-score]");
      const bEl = host.root.querySelector("[data-snk-banner]");
      const stBtn = host.root.querySelector("[data-snk-start]");
      if (sEl) sEl.textContent = "0";
      if (bEl) bEl.textContent = host.inline ? "" : "Swipe on the board or use the D-pad to steer.";
      if (stBtn) stBtn.style.display = started ? "none" : "inline-flex";
      draw();
      if (started) tickTimer = setInterval(tick, 130);
    }

    host.q("[data-snk-new]").addEventListener("click", () => reset(true));
    const snkStartBtn = host.root.querySelector("[data-snk-start]");
    if (snkStartBtn) snkStartBtn.addEventListener("click", startSnake);
    host.root.querySelectorAll("[data-sdir]").forEach((b) => b.addEventListener("click", () => setDir(b.dataset.sdir)));
    let sx = 0, sy = 0;
    cv.addEventListener("pointerdown", (ev) => { sx = ev.clientX; sy = ev.clientY; try { cv.setPointerCapture(ev.pointerId); } catch {} });
    cv.addEventListener("pointerup", (ev) => {
      const dx = ev.clientX - sx, dy = ev.clientY - sy;
      if (Math.max(Math.abs(dx), Math.abs(dy)) < 20) return;
      setDir(Math.abs(dx) > Math.abs(dy) ? (dx > 0 ? "right" : "left") : (dy > 0 ? "down" : "up"));
    });
    const onKey = (ev) => {
      if (!host.isKeyTarget()) return;
      const map = { ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right" };
      if (map[ev.key]) { ev.preventDefault(); setDir(map[ev.key]); }
    };
    window.addEventListener("keydown", onKey);
    host.setCleanup(() => { clearInterval(tickTimer); window.removeEventListener("keydown", onKey); });
    reset();
    triggerSnakeLayout();
  }

  // =========================================================================
  // 6. BRICK BREAKER (Escalating AI Levels + 8 Minimalist Vector Power-Ups)
  // =========================================================================
  function mountBrickBreaker(host) {
    const W = 720, H = 420;
    let best = (loadStats().brick_breaker || {}).best || 0;
    let score = 0, lives = 3, level = 1, rafId = 0, running = false;
    let basePaddleW = 114;
    let paddleW = 114;
    const paddleH = 14;
    let paddleX = W / 2 - paddleW / 2;
    let balls = [];
    let bricks = [];
    let sparks = [];
    let capsules = [];
    let lasers = [];
    let shieldCharges = 0;
    let shieldFlash = 0;
    let lastLaserAt = 0;
    let fx = { fire: 0, wide: 0, laser: 0, slow: 0, shrink: 0, fast: 0 };
    let levelCache = {};
    let levelName = "Classic Arcade";
    const ROW_COLORS = ["#d95d39", "#f59e0b", "#10b981", "#38bdf8", "#8b5cf6", "#ec4899"];
    const FALLBACK_GRID = [
      "1111111111",
      "1111111111",
      "1111111111",
      "1111111111",
      ".11111111.",
      "..........",
    ];
    const PU_META = {
      multi: { color: "#38bdf8", bad: false },
      fire: { color: "#f97316", bad: false },
      life: { color: "#10b981", bad: false },
      wide: { color: "#f59e0b", bad: false },
      laser: { color: "#a855f7", bad: false },
      shield: { color: "#14b8a6", bad: false },
      slow: { color: "#6366f1", bad: false },
      shrink: { color: "#ef4444", bad: true },
      fast: { color: "#ef4444", bad: true },
    };

    function heartsHtml(n) {
      const total = Math.max(3, Math.min(5, n));
      let out = "";
      for (let i = 0; i < total; i++) {
        const alive = i < n;
        out += `<svg width="18" height="18" viewBox="0 0 24 24" fill="${alive ? "#ef4444" : "none"}" stroke="${alive ? "#ef4444" : "currentColor"}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" style="opacity:${alive ? 1 : 0.32};vertical-align:middle;" aria-hidden="true"><path d="M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z"/></svg>`;
      }
      return out;
    }

    host.renderChrome(
      `<span style="display:inline-flex;align-items:center;gap:4px;">${SVG.star}<strong data-bb-score>0</strong></span>
       <span style="display:inline-flex;align-items:center;gap:4px;" aria-label="Lives"><span data-bb-lives style="display:inline-flex;align-items:center;gap:3px;">${heartsHtml(3)}</span></span>
       <span style="display:inline-flex;align-items:center;gap:4px;">${SVG.layers}<strong data-bb-lvl>1</strong></span>
       <span style="display:inline-flex;align-items:center;gap:4px;">${SVG.trophy}<strong data-bb-best>${best.toLocaleString()}</strong></span>`,
      `<button type="button" class="kg-btn primary" data-bb-new>${SVG.refresh}<span>New</span></button>
       ${expandBtnHtml(host, "brick_breaker")}`,
      `<div class="kg-banner" data-bb-banner>${host.inline ? "" : "Level 1 · Classic Arcade"}</div>
       <div class="kg-playarea">
         <div style="position:relative;display:inline-flex;align-items:center;justify-content:center;">
           <canvas class="arc-canvas" data-bb-cv width="${W}" height="${H}"></canvas>
           <button type="button" class="kg-btn primary" data-bb-start style="position:absolute;padding:14px 28px;font-size:17px;border-radius:999px;box-shadow:0 12px 32px rgba(0,0,0,0.5);"><svg width="17" height="17" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><polygon points="6 4 20 12 6 20 6 4"/></svg><span data-bb-start-lbl>Start Game</span></button>
         </div>
       </div>`
    );

    wireExpandBtn(host);
    const cv = host.root.querySelector("[data-bb-cv]");
    const ctx = cv.getContext("2d");
    const triggerBbLayout = bindResize(host, (pw, ph) => {
      fitCanvasHiDPI(cv, ctx, W, H, Math.max(120, pw - 4), Math.max(120, ph - 4));
    });
    triggerBbLayout();

    function prefetchLevel(lvl) {
      if (levelCache[lvl]) return Promise.resolve(levelCache[lvl]);
      const qs = `level=${lvl}&ai=${host.opts.aiEnabled ? 1 : 0}&t=${Date.now()}`;
      return fetch(`${API_GAMES}/brick-level?${qs}`, { cache: "no-store" })
        .then((r) => (r.ok ? r.json() : null))
        .then((data) => {
          if (data && Array.isArray(data.grid)) levelCache[lvl] = data;
          return data;
        })
        .catch(() => null);
    }

    function applyGrid(grid, title, isAi) {
      bricks = [];
      const rows = grid.length || 6;
      const cols = 10, pad = 6, offX = 18, offY = 30;
      const bw = (W - offX * 2 - pad * (cols - 1)) / cols;
      const bh = 22;
      for (let r = 0; r < rows; r++) {
        const rowStr = String(grid[r] || "");
        for (let c = 0; c < cols; c++) {
          const ch = rowStr[c] || ".";
          if (ch === ".") continue;
          const solid = ch === "X";
          const hp = solid ? 99 : Math.max(1, Math.min(3, Number(ch) || 1));
          bricks.push({
            x: offX + c * (bw + pad),
            y: offY + r * (bh + pad),
            w: bw,
            h: bh,
            hp,
            maxHp: hp,
            solid,
            flash: 0,
            color: solid ? "#64748b" : ROW_COLORS[r % ROW_COLORS.length],
          });
        }
      }
      levelName = title || `Stage ${level}`;
      const bEl = host.root.querySelector("[data-bb-banner]");
      if (bEl) {
        const tag = isAi ? " (AI)" : "";
        bEl.textContent = `Level ${level} · ${levelName}${tag}`;
      }
    }

    function spawnSparks(x, y, color, count = 8) {
      for (let i = 0; i < count; i++) {
        const ang = (Math.PI * 2 * i) / count + Math.random() * 0.4;
        const sp = 1.6 + Math.random() * 2.6;
        sparks.push({ x, y, vx: Math.cos(ang) * sp, vy: Math.sin(ang) * sp, life: 1.0, color });
      }
    }

    function maybeDropPowerup(br) {
      const chance = br.maxHp >= 2 ? 0.60 : 0.32;
      if (Math.random() > chance) return;
      const goodPool = ["multi", "fire", "wide", "laser", "shield", "slow"];
      if (lives < 5) goodPool.push("life");
      const pickBad = level >= 2 && Math.random() < 0.16;
      const type = pickBad
        ? (Math.random() < 0.5 ? "shrink" : "fast")
        : goodPool[Math.floor(Math.random() * goodPool.length)];
      capsules.push({
        x: br.x + br.w / 2,
        y: br.y + br.h / 2,
        vy: 2.3 + Math.random() * 0.5,
        type,
      });
    }

    function activatePowerup(type) {
      const now = performance.now();
      const meta = PU_META[type];
      if (meta) spawnSparks(paddleX + paddleW / 2, H - 28, meta.color, 12);
      if (type === "multi") {
        const toAdd = [];
        for (const b of balls) {
          if (balls.length + toAdd.length >= 6) break;
          const sp = Math.hypot(b.vx, b.vy) || 4.4;
          const ang = Math.atan2(b.vy, b.vx);
          toAdd.push({ x: b.x, y: b.y, vx: Math.cos(ang + 0.32) * sp, vy: Math.sin(ang + 0.32) * sp, r: b.r });
          b.vx = Math.cos(ang - 0.22) * sp;
          b.vy = Math.sin(ang - 0.22) * sp;
        }
        balls.push(...toAdd);
      } else if (type === "fire") {
        fx.fire = Math.max(fx.fire, now) + 8000;
        fx.fire = Math.min(now + 12000, fx.fire);
      } else if (type === "life") {
        lives = Math.min(5, lives + 1);
        syncHud();
      } else if (type === "wide") {
        fx.shrink = 0;
        fx.wide = now + 12000;
      } else if (type === "laser") {
        fx.laser = now + 8000;
      } else if (type === "shield") {
        shieldCharges = Math.min(2, shieldCharges + 1);
      } else if (type === "slow") {
        fx.fast = 0;
        fx.slow = now + 10000;
      } else if (type === "shrink") {
        fx.wide = 0;
        fx.shrink = now + 8000;
      } else if (type === "fast") {
        fx.slow = 0;
        fx.fast = now + 8000;
      }
    }

    function drawCapsuleGlyph(cx, cy, type) {
      ctx.save();
      ctx.strokeStyle = "#ffffff";
      ctx.fillStyle = "#ffffff";
      ctx.lineWidth = 1.8;
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      if (type === "multi") {
        ctx.beginPath(); ctx.arc(cx - 4.5, cy, 3.2, 0, Math.PI * 2); ctx.fill();
        ctx.beginPath(); ctx.arc(cx + 4.5, cy, 3.2, 0, Math.PI * 2); ctx.fill();
      } else if (type === "fire") {
        ctx.beginPath();
        ctx.moveTo(cx, cy - 6);
        ctx.quadraticCurveTo(cx + 6, cy, cx, cy + 5.5);
        ctx.quadraticCurveTo(cx - 6, cy, cx, cy - 6);
        ctx.fill();
      } else if (type === "life") {
        ctx.beginPath();
        ctx.moveTo(cx, cy + 5);
        ctx.bezierCurveTo(cx - 8, cy, cx - 6, cy - 6, cx, cy - 2);
        ctx.bezierCurveTo(cx + 6, cy - 6, cx + 8, cy, cx, cy + 5);
        ctx.fill();
      } else if (type === "wide") {
        ctx.beginPath();
        ctx.moveTo(cx - 7, cy); ctx.lineTo(cx + 7, cy);
        ctx.moveTo(cx - 4, cy - 3.5); ctx.lineTo(cx - 7.5, cy); ctx.lineTo(cx - 4, cy + 3.5);
        ctx.moveTo(cx + 4, cy - 3.5); ctx.lineTo(cx + 7.5, cy); ctx.lineTo(cx + 4, cy + 3.5);
        ctx.stroke();
      } else if (type === "shrink") {
        ctx.beginPath();
        ctx.moveTo(cx - 8, cy); ctx.lineTo(cx - 2, cy);
        ctx.moveTo(cx + 8, cy); ctx.lineTo(cx + 2, cy);
        ctx.moveTo(cx - 4.5, cy - 3.2); ctx.lineTo(cx - 1.5, cy); ctx.lineTo(cx - 4.5, cy + 3.2);
        ctx.moveTo(cx + 4.5, cy - 3.2); ctx.lineTo(cx + 1.5, cy); ctx.lineTo(cx + 4.5, cy + 3.2);
        ctx.stroke();
      } else if (type === "laser") {
        ctx.beginPath();
        ctx.moveTo(cx - 4.5, cy + 5); ctx.lineTo(cx - 4.5, cy - 5);
        ctx.moveTo(cx + 4.5, cy + 5); ctx.lineTo(cx + 4.5, cy - 5);
        ctx.stroke();
      } else if (type === "shield") {
        ctx.beginPath();
        ctx.moveTo(cx - 8, cy + 1);
        ctx.quadraticCurveTo(cx, cy - 4, cx + 8, cy + 1);
        ctx.stroke();
      } else if (type === "slow") {
        ctx.beginPath();
        ctx.moveTo(cx - 4.5, cy - 5); ctx.lineTo(cx + 4.5, cy - 5);
        ctx.lineTo(cx - 4.5, cy + 5); ctx.lineTo(cx + 4.5, cy + 5);
        ctx.closePath();
        ctx.stroke();
      } else if (type === "fast") {
        ctx.beginPath();
        ctx.moveTo(cx - 5, cy - 4); ctx.lineTo(cx, cy); ctx.lineTo(cx - 5, cy + 4);
        ctx.moveTo(cx + 1, cy - 4); ctx.lineTo(cx + 6, cy); ctx.lineTo(cx + 1, cy + 4);
        ctx.stroke();
      }
      ctx.restore();
    }

    function syncHud() {
      const s = host.q("[data-bb-score]");
      const l = host.q("[data-bb-lives]");
      const lv = host.q("[data-bb-lvl]");
      const b = host.q("[data-bb-best]");
      if (s) s.textContent = score.toLocaleString();
      if (l) l.innerHTML = heartsHtml(lives);
      if (lv) lv.textContent = String(level);
      if (b) b.textContent = best.toLocaleString();
    }

    function setOverlay(show, label) {
      const btn = host.root.querySelector("[data-bb-start]");
      const lbl = host.root.querySelector("[data-bb-start-lbl]");
      if (lbl && label) lbl.textContent = label;
      if (btn) btn.style.display = show ? "inline-flex" : "none";
    }

    function resetBall(pauseForStart = false) {
      basePaddleW = Math.max(78, 114 - (level - 1) * 5);
      paddleW = basePaddleW;
      paddleX = Math.max(8, Math.min(W - paddleW - 8, paddleX));
      const sp = Math.min(7.2, 3.8 + (level - 1) * 0.44);
      balls = [{ x: paddleX + paddleW / 2, y: H - 40, vx: (Math.random() < 0.5 ? -1 : 1) * sp * 0.82, vy: -sp, r: 8 }];
      lasers = [];
      if (pauseForStart) {
        running = false;
        setOverlay(true, lives <= 0 ? "Play Again" : level > 1 ? `Start Level ${level}` : "Start Game");
      }
    }

    async function loadLevel(lvl, pauseForStart = false) {
      level = lvl;
      capsules = [];
      lasers = [];
      fx = { fire: 0, wide: 0, laser: 0, slow: 0, shrink: 0, fast: 0 };
      syncHud();
      const cached = levelCache[lvl];
      if (cached) {
        applyGrid(cached.grid, cached.name, cached.ai_generated);
      } else if (lvl === 1) {
        applyGrid(FALLBACK_GRID, "Classic Arcade", false);
      } else {
        const bEl = host.root.querySelector("[data-bb-banner]");
        if (bEl) bEl.textContent = `Generating Level ${lvl}…`;
        const data = await prefetchLevel(lvl);
        if (!host.isAlive()) return;
        if (data && Array.isArray(data.grid)) applyGrid(data.grid, data.name, data.ai_generated);
        else applyGrid(FALLBACK_GRID, `Stage ${lvl}`, false);
      }
      resetBall(pauseForStart);
      prefetchLevel(lvl + 1);
    }

    function reset(autoStart = false) {
      score = 0; lives = 3; level = 1; running = autoStart; sparks = []; capsules = []; lasers = [];
      shieldCharges = 0; shieldFlash = 0;
      fx = { fire: 0, wide: 0, laser: 0, slow: 0, shrink: 0, fast: 0 };
      basePaddleW = 114;
      paddleW = 114;
      paddleX = W / 2 - paddleW / 2;
      setOverlay(!autoStart, "Start Game");
      loadLevel(1, !autoStart);
    }

    function hitBrick(br, isFireball) {
      br.flash = 1.0;
      if (br.solid) return false;
      br.hp = isFireball ? 0 : (br.hp - 1);
      if (br.hp <= 0) {
        score += br.maxHp === 3 ? 350 : br.maxHp === 2 ? 200 : 100;
        spawnSparks(br.x + br.w / 2, br.y + br.h / 2, isFireball ? "#f97316" : br.color);
        maybeDropPowerup(br);
      } else {
        score += 50;
      }
      if (score > best) {
        best = score;
        saveStats((st) => { st.brick_breaker = { best }; }, host.onStats);
      }
      syncHud();
      return br.hp <= 0;
    }

    function loop() {
      if (!host.isAlive()) return;
      const now = performance.now();
      ctx.fillStyle = "#101318";
      ctx.fillRect(0, 0, W, H);

      // Update active timed power-ups
      const isFire = fx.fire > now;
      const isLaser = fx.laser > now;
      const targetPW = fx.wide > now ? Math.min(185, basePaddleW * 1.52) : fx.shrink > now ? Math.max(58, basePaddleW * 0.68) : basePaddleW;
      if (Math.abs(paddleW - targetPW) > 0.5) {
        const cx = paddleX + paddleW / 2;
        paddleW += (targetPW - paddleW) * 0.2;
        paddleX = Math.max(8, Math.min(W - paddleW - 8, cx - paddleW / 2));
      }
      const speedMult = fx.slow > now ? 0.68 : fx.fast > now ? 1.30 : 1.0;

      if (running) {
        // Auto-fire twin lasers
        if (isLaser && now - lastLaserAt > 310) {
          lastLaserAt = now;
          lasers.push({ x: paddleX + 10, y: H - 32, vy: -9.5 });
          lasers.push({ x: paddleX + paddleW - 10, y: H - 32, vy: -9.5 });
        }
        // Move laser bolts
        for (let i = lasers.length - 1; i >= 0; i--) {
          const lz = lasers[i];
          lz.y += lz.vy;
          if (lz.y < 0) { lasers.splice(i, 1); continue; }
          for (const br of bricks) {
            if (br.hp <= 0) continue;
            if (lz.x >= br.x && lz.x <= br.x + br.w && lz.y >= br.y && lz.y <= br.y + br.h) {
              hitBrick(br, false);
              lasers.splice(i, 1);
              break;
            }
          }
        }
        // Move falling capsules
        const py = H - 28;
        for (let i = capsules.length - 1; i >= 0; i--) {
          const cap = capsules[i];
          cap.y += cap.vy;
          if (cap.y >= py - 10 && cap.y <= py + paddleH + 8 && cap.x >= paddleX - 16 && cap.x <= paddleX + paddleW + 16) {
            activatePowerup(cap.type);
            capsules.splice(i, 1);
            continue;
          }
          if (cap.y > H + 20) capsules.splice(i, 1);
        }
        // Move all active balls
        for (let bi = balls.length - 1; bi >= 0; bi--) {
          const b = balls[bi];
          b.x += b.vx * speedMult;
          b.y += b.vy * speedMult;
          if (b.x - b.r < 0) { b.x = b.r; b.vx = Math.abs(b.vx); }
          if (b.x + b.r > W) { b.x = W - b.r; b.vx = -Math.abs(b.vx); }
          if (b.y - b.r < 0) { b.y = b.r; b.vy = Math.abs(b.vy); }
          if (b.vy > 0 && b.y + b.r >= py && b.y - b.r <= py + paddleH && b.x >= paddleX && b.x <= paddleX + paddleW) {
            const hit = (b.x - (paddleX + paddleW / 2)) / (paddleW / 2);
            const speed = Math.hypot(b.vx, b.vy);
            b.vx = hit * speed * 0.92;
            b.vy = -Math.max(2.8, Math.sqrt(Math.max(1, speed * speed - b.vx * b.vx)));
            b.y = py - b.r;
          }
          // Floor shield bounce
          if (b.vy > 0 && shieldCharges > 0 && b.y + b.r >= H - 6) {
            b.y = H - 6 - b.r;
            b.vy = -Math.abs(b.vy);
            shieldCharges -= 1;
            shieldFlash = 1.0;
            spawnSparks(b.x, H - 6, "#14b8a6", 10);
          }
          // Brick collisions
          let hitDone = false;
          for (const br of bricks) {
            if (br.hp <= 0) continue;
            if ((!hitDone || isFire) && b.x + b.r > br.x && b.x - b.r < br.x + br.w && b.y + b.r > br.y && b.y - b.r < br.y + br.h) {
              if (!isFire || br.solid) {
                hitDone = true;
                const overlapL = b.x + b.r - br.x;
                const overlapR = br.x + br.w - (b.x - b.r);
                const overlapT = b.y + b.r - br.y;
                const overlapB = br.y + br.h - (b.y - b.r);
                if (Math.min(overlapL, overlapR) < Math.min(overlapT, overlapB)) b.vx = -b.vx;
                else b.vy = -b.vy;
              }
              hitBrick(br, isFire);
            }
          }
          if (b.y - b.r > H) {
            balls.splice(bi, 1);
          }
        }
        // Check level clear
        const breakableLeft = bricks.reduce((acc, br) => acc + (!br.solid && br.hp > 0 ? 1 : 0), 0);
        if (bricks.length > 0 && breakableLeft === 0) {
          loadLevel(level + 1, false);
        }
        // Only lose a life when ALL balls are lost
        if (balls.length === 0) {
          lives -= 1;
          fx = { fire: 0, wide: 0, laser: 0, slow: 0, shrink: 0, fast: 0 };
          syncHud();
          if (lives <= 0) {
            running = false;
            setOverlay(true, "Play Again");
            const bEl = host.root.querySelector("[data-bb-banner]");
            if (bEl) bEl.textContent = `Game Over on Level ${level}! Score: ${score.toLocaleString()}.`;
          } else {
            resetBall(true);
            setOverlay(true, "Launch Ball");
          }
        }
      }

      // Draw Floor Shield barrier
      if (shieldCharges > 0 || shieldFlash > 0) {
        if (shieldFlash > 0) shieldFlash = Math.max(0, shieldFlash - 0.08);
        ctx.fillStyle = shieldFlash > 0.2 ? "#5eead4" : "rgba(20, 184, 166, 0.72)";
        ctx.fillRect(0, H - 5, W, 5);
      }

      // Draw Bricks
      for (const br of bricks) {
        if (br.hp <= 0) continue;
        if (br.flash > 0) br.flash = Math.max(0, br.flash - 0.12);
        ctx.fillStyle = br.flash > 0.3 ? "#ffffff" : br.color;
        drawRoundRect(ctx, br.x, br.y, br.w, br.h, 5);
        ctx.fill();
        if (br.solid) {
          ctx.strokeStyle = "#cbd5e1";
          ctx.lineWidth = 1.6;
          ctx.stroke();
          ctx.fillStyle = "#e2e8f0";
          ctx.fillRect(br.x + 5, br.y + br.h / 2 - 1.5, 3, 3);
          ctx.fillRect(br.x + br.w - 8, br.y + br.h / 2 - 1.5, 3, 3);
        } else if (br.maxHp >= 2) {
          ctx.strokeStyle = br.maxHp === 3 ? "#fde68a" : "rgba(255,255,255,0.65)";
          ctx.lineWidth = br.maxHp === 3 ? 2 : 1.3;
          ctx.stroke();
          if (br.hp < br.maxHp) {
            ctx.strokeStyle = "rgba(15,23,42,0.75)";
            ctx.lineWidth = 1.6;
            ctx.beginPath();
            ctx.moveTo(br.x + br.w * 0.35, br.y + 3);
            ctx.lineTo(br.x + br.w * 0.52, br.y + br.h * 0.55);
            ctx.lineTo(br.x + br.w * 0.65, br.y + br.h - 3);
            ctx.stroke();
          }
        }
      }

      // Draw Falling Minimalist Vector Capsules
      for (const cap of capsules) {
        const meta = PU_META[cap.type] || { color: "#38bdf8", bad: false };
        ctx.save();
        ctx.fillStyle = meta.color;
        if (meta.bad) {
          // Sharp hexagonal/diamond badge for chaos debuffs to dodge
          ctx.beginPath();
          ctx.moveTo(cap.x, cap.y - 12);
          ctx.lineTo(cap.x + 15, cap.y);
          ctx.lineTo(cap.x, cap.y + 12);
          ctx.lineTo(cap.x - 15, cap.y);
          ctx.closePath();
          ctx.fill();
          ctx.strokeStyle = "#fecaca";
          ctx.lineWidth = 1.6;
          ctx.stroke();
        } else {
          drawRoundRect(ctx, cap.x - 16, cap.y - 10, 32, 20, 10);
          ctx.fill();
          ctx.strokeStyle = "rgba(255,255,255,0.55)";
          ctx.lineWidth = 1.2;
          ctx.stroke();
        }
        drawCapsuleGlyph(cap.x, cap.y, cap.type);
        ctx.restore();
      }

      // Draw Laser Bolts
      if (lasers.length) {
        ctx.fillStyle = "#c084fc";
        for (const lz of lasers) {
          ctx.fillRect(lz.x - 2, lz.y - 10, 4, 12);
        }
      }

      // Draw Sparks
      for (let i = sparks.length - 1; i >= 0; i--) {
        const sp = sparks[i];
        sp.x += sp.vx;
        sp.y += sp.vy;
        sp.life -= 0.06;
        if (sp.life <= 0) { sparks.splice(i, 1); continue; }
        ctx.globalAlpha = sp.life;
        ctx.fillStyle = sp.color;
        ctx.fillRect(sp.x - 2, sp.y - 2, 4, 4);
      }
      ctx.globalAlpha = 1;

      // Draw Paddle (+ Laser emitters / Wide golden rim)
      ctx.fillStyle = fx.shrink > now ? "#fca5a5" : "#f3ece1";
      drawRoundRect(ctx, paddleX, H - 28, paddleW, paddleH, 7);
      ctx.fill();
      if (fx.wide > now) {
        ctx.strokeStyle = "#f59e0b";
        ctx.lineWidth = 2;
        ctx.stroke();
      }
      if (isLaser) {
        ctx.fillStyle = "#a855f7";
        ctx.fillRect(paddleX + 6, H - 34, 6, 7);
        ctx.fillRect(paddleX + paddleW - 12, H - 34, 6, 7);
      }

      // Draw Balls (Fiery glow when Fireball active)
      for (const b of balls) {
        if (isFire) {
          ctx.fillStyle = "rgba(249, 115, 22, 0.32)";
          ctx.beginPath();
          ctx.arc(b.x, b.y, b.r + 5, 0, Math.PI * 2);
          ctx.fill();
          ctx.fillStyle = "#f97316";
        } else {
          ctx.fillStyle = "#f59e0b";
        }
        ctx.beginPath();
        ctx.arc(b.x, b.y, b.r, 0, Math.PI * 2);
        ctx.fill();
      }

      // Draw Minimalist Icon-Only Active Timer Bars (top-left of canvas)
      const activeFx = [
        ["fire", 8000], ["wide", 12000], ["laser", 8000], ["slow", 10000], ["shrink", 8000], ["fast", 8000],
      ].filter(([k]) => fx[k] > now);
      let ax = 12;
      for (const [k, maxMs] of activeFx) {
        const rem = Math.max(0, Math.min(1, (fx[k] - now) / maxMs));
        const clr = PU_META[k].color;
        ctx.fillStyle = "rgba(15,23,42,0.72)";
        drawRoundRect(ctx, ax, 6, 44, 18, 9);
        ctx.fill();
        ctx.fillStyle = clr;
        drawRoundRect(ctx, ax, 6, Math.max(18, 44 * rem), 18, 9);
        ctx.fill();
        drawCapsuleGlyph(ax + 11, 15, k);
        ax += 50;
      }

      rafId = requestAnimationFrame(loop);
    }

    function movePaddleToClientX(clientX) {
      const rect = cv.getBoundingClientRect();
      const relX = ((clientX - rect.left) / Math.max(1, rect.width)) * W;
      paddleX = Math.max(8, Math.min(W - paddleW - 8, relX - paddleW / 2));
      if (!running && lives > 0 && balls[0]) balls[0].x = paddleX + paddleW / 2;
    }

    const startBtn = host.root.querySelector("[data-bb-start]");
    if (startBtn) {
      startBtn.addEventListener("click", () => {
        if (lives <= 0) {
          reset(true);
        } else {
          running = true;
          setOverlay(false);
        }
      });
    }
    cv.addEventListener("pointerdown", (ev) => { try { cv.setPointerCapture(ev.pointerId); } catch {} movePaddleToClientX(ev.clientX); });
    cv.addEventListener("pointermove", (ev) => { if (ev.buttons > 0 || ev.pointerType === "touch") movePaddleToClientX(ev.clientX); });
    const onKey = (ev) => {
      if (!host.isKeyTarget()) return;
      if (ev.key === "ArrowLeft") { ev.preventDefault(); paddleX = Math.max(8, paddleX - 36); if (!running && lives > 0 && balls[0]) balls[0].x = paddleX + paddleW / 2; }
      else if (ev.key === "ArrowRight") { ev.preventDefault(); paddleX = Math.min(W - paddleW - 8, paddleX + 36); if (!running && lives > 0 && balls[0]) balls[0].x = paddleX + paddleW / 2; }
    };
    window.addEventListener("keydown", onKey);
    host.q("[data-bb-new]").addEventListener("click", () => reset(false));
    host.setCleanup(() => { cancelAnimationFrame(rafId); window.removeEventListener("keydown", onKey); });
    reset(false);
    rafId = requestAnimationFrame(loop);
  }

  function mountById(host, gameId) {
    if (gameId === "wordle") mountWordle(host);
    else if (gameId === "connections") mountConnections(host);
    else if (gameId === "2048") mount2048(host);
    else if (gameId === "minesweeper") mountMinesweeper(host);
    else if (gameId === "snake") mountSnake(host);
    else if (gameId === "brick_breaker") mountBrickBreaker(host);
  }

  // =========================================================================
  // MODAL HOST (#kg-dialog)
  // =========================================================================
  function cleanupModal() {
    if (typeof modalCleanup === "function") {
      try { modalCleanup(); } catch {}
    }
    modalCleanup = null;
  }

  function renderTabs() {
    if (!tabsEl) return;
    const g = GAMES.find((x) => x.id === activeModalGame) || GAMES[0];
    tabsEl.innerHTML = `<div style="display:inline-flex;align-items:center;gap:10px;font-size:18px;font-weight:800;letter-spacing:-0.01em;color:var(--kg-fg);"><span style="width:32px;height:32px;border-radius:9px;background:var(--kg-surface-hi);border:1px solid var(--kg-border);display:inline-flex;align-items:center;justify-content:center;">${g.ico}</span><span>${esc(g.name)}</span></div>`;
  }

  function makeHost(rootEl, inline, opts, onStats, isAliveFn, isKeyFn, setCleanupFn) {
    const controlsEl = !inline && topControlsEl ? topControlsEl : rootEl;
    return {
      root: rootEl,
      inline,
      opts,
      onStats,
      isAlive: isAliveFn,
      isKeyTarget: isKeyFn,
      setCleanup: setCleanupFn,
      q: (sel) => controlsEl.querySelector(sel) || rootEl.querySelector(sel),
      qa: (sel) => {
        const a = Array.from(controlsEl.querySelectorAll(sel));
        const b = controlsEl === rootEl ? [] : Array.from(rootEl.querySelectorAll(sel));
        return a.concat(b);
      },
      renderChrome: (metaHtml, actionsHtml, bodyHtml) => {
        if (!inline && topControlsEl) {
          topControlsEl.innerHTML = `<div class="kg-meta">${metaHtml}</div><div class="kg-actions">${actionsHtml}</div>`;
          rootEl.innerHTML = bodyHtml;
        } else {
          rootEl.innerHTML = `<div class="kg-subbar"><div class="kg-meta">${metaHtml}</div><div class="kg-actions">${actionsHtml}</div></div>${bodyHtml}`;
        }
      },
    };
  }

  function switchModalGame(gameId) {
    const valid = GAMES.some((g) => g.id === gameId) ? gameId : "wordle";
    activeModalGame = valid;
    cleanupModal();
    renderTabs();
    if (topControlsEl) topControlsEl.innerHTML = "";
    if (!modalStageEl) return;
    modalStageEl.innerHTML = "";
    const cleanups = [];
    modalCleanup = () => { cleanups.forEach((fn) => { try { fn(); } catch {} }); };
    const host = makeHost(
      modalStageEl,
      false,
      modalOpts,
      onModalStatsChanged,
      () => Boolean(dialogEl && dialogEl.open && activeModalGame === valid),
      () => Boolean(dialogEl && dialogEl.open && activeModalGame === valid),
      (fn) => { if (typeof fn === "function") cleanups.push(fn); }
    );
    mountById(host, valid);
  }

  function openGames(gameId, onCloseStatsCb, opts) {
    if (!dialogEl) return;
    onModalStatsChanged = onCloseStatsCb || null;
    if (opts && typeof opts === "object") {
      modalOpts = {
        aiEnabled: opts.aiEnabled !== false,
        difficulty: opts.difficulty || "standard",
      };
    }
    if (!dialogEl.open) dialogEl.showModal();
    switchModalGame(gameId || "wordle");
  }

  function closeGames() {
    cleanupModal();
    if (dialogEl && dialogEl.open) dialogEl.close();
    if (typeof onModalStatsChanged === "function") onModalStatsChanged();
  }

  if (closeBtn) closeBtn.addEventListener("click", closeGames);
  if (dialogEl) {
    dialogEl.addEventListener("click", (ev) => {
      if (ev.target === dialogEl) closeGames();
    });
    dialogEl.addEventListener("close", () => {
      cleanupModal();
      if (typeof onModalStatsChanged === "function") onModalStatsChanged();
    });
  }

  // =========================================================================
  // INLINE HOST (Single Pinned Game directly inside a dashboard widget card)
  // =========================================================================
  function mountInline(containerEl, gameId, opts) {
    if (!containerEl) return;
    const valid = GAMES.some((g) => g.id === gameId) ? gameId : "wordle";
    const resolvedOpts = {
      aiEnabled: !opts || opts.aiEnabled !== false,
      difficulty: (opts && opts.difficulty) || "standard",
    };
    // Prevent touch drags inside an inline game from swiping dashboard pages
    ["touchstart", "touchmove", "touchend"].forEach((evName) => {
      containerEl.addEventListener(evName, (ev) => ev.stopPropagation(), { passive: true });
    });
    const cleanups = [];
    const host = makeHost(
      containerEl,
      true,
      resolvedOpts,
      null,
      () => containerEl.isConnected,
      () => containerEl.isConnected && (!dialogEl || !dialogEl.open),
      (fn) => { if (typeof fn === "function") cleanups.push(fn); }
    );
    mountById(host, valid);
    return () => { cleanups.forEach((fn) => { try { fn(); } catch {} }); };
  }

  function autoMountInlineGames() {
    document.querySelectorAll("[data-kg-inline]").forEach((el) => {
      if (el.dataset.kgMounted === "1") return;
      el.dataset.kgMounted = "1";
      const gid = el.getAttribute("data-kg-inline") || "wordle";
      const ai = el.getAttribute("data-kg-ai") !== "0";
      const diff = el.getAttribute("data-kg-diff") || "standard";
      mountInline(el, gid, { aiEnabled: ai, difficulty: diff });
    });
  }

  window.KioskGames = { open: openGames, close: closeGames, mountInline, autoMountInlineGames };
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", autoMountInlineGames);
  } else {
    autoMountInlineGames();
  }
})();
