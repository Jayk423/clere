# AGENTS.md — Clere Contributor & Agent Guide

This file documents the architecture, conventions, workflows, and guardrails for AI coding agents and human contributors working on **Clere**.

---

## 1. Project Overview

**Clere** is a self-hosted, multi-device visual dashboard studio and rendering engine that drives two distinct classes of displays from a single FastAPI backend:
1. **E-Ink Displays** (Kindle Paperwhite 1 verified via static ARMv7 C push daemon + community Kobo/PocketBook/Boox profiles) — rendered server-side via headless Chromium to monochrome/grayscale PNGs and pushed over plain HTTP using dirty-rect zlib frames (`push_hub.py` → `clere_push.c`).
2. **Tablet & Wall Kiosks** (`/kiosk/`) — rendered live in the browser with full-color themes (Modern, Mid-Century Modern, Molten Silica), looping video wallpapers, interactive touch games, and real-time Home Assistant / Philips Hue controls.

---

## 2. Repository Map

```text
clere/
├── backend/
│   ├── run.py                  # Uvicorn entrypoint (reads DASHBOARDS_HOST / DASHBOARDS_PORT)
│   ├── requirements.txt        # Python dependencies (FastAPI, Pydantic v2, httpx, Pillow, etc.)
│   ├── app/
│   │   ├── main.py             # FastAPI app, REST/SSE/WebSocket routes, static mounts, auth
│   │   ├── mdm_router.py       # Device Management API (tablets, policies, pages, apps, OTA)
│   │   ├── tablet_hub.py       # Persistent tablet WebSocket hub, telemetry & remote control
│   │   ├── backup_manager.py   # Full/encrypted ZIP & JSON config backup/restore + snapshots
│   │   ├── schemas.py          # Pydantic v2 models for devices, pages, widgets, themes, settings
│   │   ├── config_store.py     # Atomic JSON config persistence + migrations + defaults
│   │   ├── device_catalog.py   # Built-in hardware profiles (Kindle, Kobo, PocketBook, Tablets)
│   │   ├── html_builder.py     # Server-side HTML/CSS builder for E-Ink & Kiosk widget slides
│   │   ├── clock_faces.py      # Vector SVG clock face generators (Swiss, Braun, Split-Flap, etc.)
│   │   ├── renderer.py         # Playwright/Chromium screenshot renderer & grayscale quantization
│   │   ├── scheduler.py        # Background refresh & render scheduling loop
│   │   ├── push_hub.py         # Real-time dirty-rect diffing & zlib frame broadcaster for E-Ink
│   │   ├── kindle_control.py   # SSH remote control for jailbroken Kindle (wake, standby, deploy)
│   │   ├── ha_ws.py            # Home Assistant WebSocket state subscriber & service caller
│   │   ├── hue_sse.py          # Philips Hue CLIP v2 EventStream (SSE) live state listener
│   │   ├── media_store.py      # Photo & ffmpeg crossfaded video wallpaper storage
│   │   └── fetchers/           # 19 async data fetchers (weather, calendar, feeds, hue, AI, etc.)
│   └── tests/                  # Pytest suite (test_backend.py, test_backup.py, test_hue.py, test_tablet_mdm.py)
├── android-client/             # Native Kotlin Android Kiosk APK & Device Owner MDM agent
├── frontend/                   # Zero-build vanilla HTML/CSS/ES6 frontend
│   ├── index.html              # Unified SPA shell: Clere Studio (#view-studio) + Device Management (#view-devices)
│   ├── app.js                  # Studio state, canvas interactions, widget inspector, ClereShell SPA router
│   ├── style.css               # Shared Studio/topbar light/dark tokens (--accent, --text, --bg)
│   ├── mdm.js / mdm.css        # Device Management console controller & scoped styles (#view-devices)
│   ├── kiosk.html / kiosk.js   # Full-screen interactive Tablet / Wall Kiosk shell
│   ├── eink.html / eink.js     # Live E-Ink display preview & remote page controls
│   ├── logo.svg / favicon.svg  # B3 Polished Clere SVG brand mark (light/dark adaptive)
│   └── kiosk.webmanifest       # PWA manifest for tablet home-screen installs
├── clere/                      # Home Assistant Add-on definition (config.yaml, DOCS.md)
├── kindle-client/              # Jailbroken Kindle PW1 client (C push daemon, Lua touch daemon, shell)
├── clients/                    # Community E-Ink client starters (Kobo, PocketBook)
├── caddy/clere.caddyfile       # Plain-HTTP LAN reverse proxy for legacy E-Ink clients
├── systemd/clere.service       # Linux / Raspberry Pi systemd unit
├── scripts/
│   ├── deploy.sh               # SSH deployment script for Raspberry Pi + Kindle PW1
│   └── build_kindle_client.sh  # Docker/Zig ARMv7 cross-compiler for clere-push
├── docs/screenshots/           # README UI screenshots
├── Dockerfile                  # Multi-arch container image (amd64 / arm64)
├── docker-compose.yml          # Standalone Docker Compose stack
├── repository.yaml             # Home Assistant Add-on repository manifest
└── .github/workflows/          # Multi-arch GHCR Docker publish workflow
```

---

## 3. Running & Testing Locally

### Backend Unit Tests
Always run the test suite after modifying backend code:
```bash
cd backend
PYTHONPATH=. .venv/bin/pytest tests/ -v
```
*(Create the venv first if absent: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt pytest`.)*

### Local Development Server
```bash
cd backend
DASHBOARD_FRONTEND_DIR=../frontend \
DASHBOARDS_CONFIG_PATH=/tmp/clere-dev/config.json \
DASHBOARDS_OUTPUT_DIR=/tmp/clere-dev/output \
DASHBOARDS_MEDIA_DIR=/tmp/clere-dev/media \
.venv/bin/python run.py
```
- Studio UI: `http://127.0.0.1:8087/`
- Device Management: `http://127.0.0.1:8087/devices/` (legacy `/mdm/` redirects here)
- Tablet Kiosk: `http://127.0.0.1:8087/kiosk/`
- Live E-Ink Preview: `http://127.0.0.1:8087/eink/` (or `http://127.0.0.1:8087/<url_slug>/` for any device with a custom `url_slug`)
- Health Check: `http://127.0.0.1:8087/api/health`

---

## 4. Key Architecture & Coding Conventions

### Frontend (Zero Build Step)
- `frontend/` is intentionally **vanilla HTML, CSS, and JavaScript** with no bundler or npm step. Keep it directly servable by FastAPI / Caddy.
- When editing `frontend/style.css`, `frontend/mdm.css`, `frontend/app.js`, or `frontend/mdm.js`, bump the `?v=` cache-busting query string in `frontend/index.html`.
- Respect both **Light** and **Dark** themes using CSS variables (`--accent`, `--text`, `--bg`, `--border`) and maintain WCAG contrast.
- **Unified Studio ↔ Device Management SPA**: Studio (`#view-studio`) and Device Management (`#view-devices`) live inside `frontend/index.html` and switch instantaneously via `window.ClereShell.switchView(...)` + `history.pushState` (`/` ↔ `/devices/`). Both `app.js` and `mdm.js` compute an immutable `ROOT_BASE` at boot from `document.baseURI` (with `<base href="../">` injected by `main.py` on `/devices/`) so API calls and links stay safe under reverse-proxy subpath mounts and Home Assistant Ingress.
- **Scoped Device Management CSS & Checkboxes**: Keep all Device Management rules in `frontend/mdm.css` scoped under `#view-devices` / `#topbar-devices-controls`. Because `frontend/style.css` globally styles `input[type="checkbox"]` as `34×20px` pill toggles, selection checkboxes inside `#view-devices` (such as `.mdm-col-check` and `.mdm-chip-check`) must explicitly reset `appearance: auto; -webkit-appearance: checkbox;` and `::after { content: none; display: none; }` so they do not render as squished pill switches.

### Dual Display Rendering (`html_builder.py`) & Native Android Compose Parity (MANDATORY)
- Clere renders dashboards across **three targets**:
  1. **E-Ink Displays** (`backend/app/html_builder.py` monochrome/grayscale via Chromium → `push_hub.py`).
  2. **Browser Tablet Kiosk & Studio Preview** (`backend/app/html_builder.py` + `frontend/kiosk.js`).
  3. **Native Android Kiosk APK** (`android-client/app/src/main/java/com/clere/kiosk/nativeui/` — Pure Jetpack Compose `WidgetRouter` + `/api/kiosk/v2/bundle` via `backend/app/native_bundle.py`, with Media3 ExoPlayer `TextureView` video wallpapers and `InAppWebOverlay` for URLs/games).
- **MANDATORY Dual-Target Widget Rule:** Whenever you **add a new widget** or **modify an existing widget** (layout, scaling, settings, data keys, interactive detail modals, or theme/style variations), you **MUST** update **both**:
  - **Web / Studio / E-Ink:** `backend/app/html_builder.py` + `frontend/kiosk.js` (and `frontend/app.js` inspector if settings changed).
  - **Native Android Compose App:** `backend/app/native_bundle.py` (typed JSON payload & `_extract_widget_style`) + `android-client/.../nativeui/widgets/` (`TimeWeatherWidgets.kt`, `ProductivityWidgets.kt`, `SmartHomeMediaWidgets.kt`, `NativeDetailModals.kt`, `WidgetRouter.kt`) + `ClereTheme.kt` (if theme/surface tokens changed).
- **Theme & Surface Parity:** Every widget must use `ClerePalette` tokens (never hardcoded dark backgrounds/text) so all 6 themes (**Molten Silica Dark/Light/Auto**, **MCM Light/Dark/Auto**, **Antique OS** 4 Windows eras, and **Orchard OS** 4 macOS eras) and all per-widget `backdrop` / `card_tint` / `text_color` / `show_border` variations replicate identically.
- **Fast Local Visual Parity Loop (Before Installing APK):** Use the Roborazzi JVM Compose screenshot tests (`WidgetParityScreenshotTest.kt`, `ThemeParityScreenshotTest.kt`) via `:app:recordRoborazziDebug` and compare generated Compose PNGs side-by-side against local Studio Chrome reference PNGs before running `adb install -r` on a tablet.
- Avoid CSS animations, translucent blurs, or faint gray-on-gray text in E-Ink mode — E-Ink relies on crisp borders, solid contrast, and minimal dirty-rect churn.

### Data Fetchers (`backend/app/fetchers/`)
- All external network calls use `httpx` with explicit timeouts and TTL caching so renders stay fast and resilient when an upstream API is slow or offline.
- Never block the FastAPI event loop with synchronous I/O inside async routes.
- Identify outbound HTTP requests with `Clere/2.0 (+https://github.com/Jayk423/clere)`.

### Configuration & Environment Variables
- Config mutations go through `config_store.py` (atomic temp-file + `os.replace`) and are validated by Pydantic models in `schemas.py`.
- Keep backward compatibility for existing environment variable names (`DASHBOARDS_HOST`, `DASHBOARDS_PORT`, `DASHBOARDS_CONFIG_PATH`, `DASHBOARDS_OUTPUT_DIR`, `DASHBOARDS_MEDIA_DIR`, `DASHBOARD_FRONTEND_DIR`) used by Docker, Home Assistant add-on `clere/config.yaml`, and `systemd/clere.service`.

### Smart Home Integrations
- **Home Assistant (`ha_ws.py`)**: Supports both long-lived access tokens and automatic Supervisor ingress (`SUPERVISOR_TOKEN` + `http://supervisor/core`).
- **Philips Hue (`hue_sse.py`, `fetchers/hue.py`)**: Uses local CLIP v2 HTTPS API with self-signed bridge TLS handling and SSE event streaming.

---

## 5. Deployment & Security Guardrails

- **Never commit secrets or local runtime state**: `.gitignore` excludes `*.env` (except `*.env.example`), `config.json`, `media/`, SSH keys (`*.key`, `*.pem`, `id_ed25519*`), and `kindle-client/bin/`. Double-check `git status` before committing.
- **Raspberry Pi / Linux deploys**: Managed via `./scripts/deploy.sh` using `/opt/clere`, `/srv/web-apps/clere`, `/var/www/clere`, `/etc/clere`, `/var/lib/clere`, `caddy/clere.caddyfile`, and `systemd/clere.service`. Use the workspace skill `.agents/skills/deploy-and-ship/SKILL.md` for end-to-end verification, apps-server deploys (`https://apps.home.lan/dashboards/`), and GitHub PR/merge shipping.
- **Docker / Home Assistant Add-on**: Pushing to `main` or tagging `v*.*.*` triggers `.github/workflows/docker-publish.yml`, which publishes multi-arch (`linux/amd64`, `linux/arm64`) images to `ghcr.io/jayk423/clere`.

---

## 6. AI Transparency & GitHub Attribution (MANDATORY)

For transparency, every GitHub artifact created or updated by an AI coding agent **MUST** explicitly attach the **AI model and vendor/platform** used:

- **GitHub Issues & Issue/PR Comments:** End the body with a concise attribution footer, e.g.:
  ```markdown
  ---
  *Created with <Model Name> (<Vendor / Platform>, e.g., Google Antigravity).*
  ```
- **Pull Requests & Release Notes:** Include an **AI Attribution** line in the PR description (and squash-merge commit body), e.g.:
  ```markdown
  *Assisted by <Model Name> (<Vendor / Platform>, e.g., Google Antigravity).*
  ```
- **Git Commits:** Append a trailer to the commit message body when committing AI-authored changes, e.g.:
  ```text
  AI-Assisted-By: <Model Name> (<Vendor / Platform>)
  ```
- Always state the actual model and vendor accurately—never omit or fabricate attribution.
