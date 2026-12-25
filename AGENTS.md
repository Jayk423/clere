# AGENTS.md — Clere Contributor & Agent Guide

This file documents the architecture, conventions, workflows, and guardrails for AI coding agents and human contributors working on **Clere**.

---

## 1. Project Overview

**Clere** is a self-hosted, multi-device visual dashboard studio and rendering engine that drives two distinct classes of displays from a single FastAPI backend:
1. **E-Ink Displays** (Kindle Paperwhite 1 verified via static ARMv7 C push daemon + community Kobo/PocketBook/Boox profiles) — rendered server-side via headless Chromium to monochrome/grayscale PNGs and pushed over plain HTTP using dirty-rect zlib frames (`push_hub.py` → `inkycal_push.c`).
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
│   └── tests/                  # Pytest suite (test_backend.py, test_hue.py)
├── frontend/                   # Zero-build vanilla HTML/CSS/ES6 frontend
│   ├── index.html              # Clere Visual Studio (drag-and-drop canvas editor)
│   ├── app.js                  # Studio state, canvas interactions, widget inspector, device switcher
│   ├── style.css               # Studio light/dark theme tokens (--accent, --fg, --bg)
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
│   └── build_kindle_client.sh  # Docker/Zig ARMv7 cross-compiler for inkycal-push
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
- Tablet Kiosk: `http://127.0.0.1:8087/kiosk/`
- Live E-Ink Preview: `http://127.0.0.1:8087/eink/` (or `http://127.0.0.1:8087/<url_slug>/` for any device with a custom `url_slug`)
- Health Check: `http://127.0.0.1:8087/api/health`

---

## 4. Key Architecture & Coding Conventions

### Frontend (Zero Build Step)
- `frontend/` is intentionally **vanilla HTML, CSS, and JavaScript** with no bundler or npm step. Keep it directly servable by FastAPI / Caddy.
- When editing `frontend/style.css` or `frontend/app.js`, bump the `?v=` cache-busting query string in `frontend/index.html` if needed.
- Respect both **Light** and **Dark** themes using CSS variables (`--accent`, `--fg`, `--bg`, `--border`) and maintain WCAG contrast.

### Dual Display Rendering (`html_builder.py`)
- Every widget must degrade cleanly between **full-color interactive Tablet Kiosk** mode and **high-contrast monochrome E-Ink** mode (`is_tablet` / device mode flags).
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
- **Raspberry Pi / Linux deploys**: Managed via `./scripts/deploy.sh` using `/opt/clere`, `/srv/web-apps/clere`, `/var/www/clere`, `/etc/clere`, `/var/lib/clere`, `caddy/clere.caddyfile`, and `systemd/clere.service`.
- **Docker / Home Assistant Add-on**: Pushing to `main` or tagging `v*.*.*` triggers `.github/workflows/docker-publish.yml`, which publishes multi-arch (`linux/amd64`, `linux/arm64`) images to `ghcr.io/jayk423/clere`.
