<p align="center">
  <img src="frontend/logo.svg" alt="Clere logo" width="64" height="64" />
</p>

<h1 align="center">Clere</h1>

<p align="center">
  <strong>A self-hosted, drag-and-drop Multi-Device Dashboard Studio for E-Ink Displays and Tablet / Wall Kiosks.</strong>
</p>

<p align="center">
  <a href="https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2FJayk423%2Fclere">
    <img src="https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg" alt="Add Repository to Home Assistant" />
  </a>
  <img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT License" />
  <img src="https://img.shields.io/badge/docker-amd64%20%7C%20arm64-2496ED?logo=docker&logoColor=white" alt="Docker Multi-Arch" />
</p>

---

Design dashboards once in a visual WYSIWYG studio and drive **multiple E-Ink readers** (with direct `/dev/fb0` dirty-rect pushing and hardware-accelerated 16-LUT page transitions) alongside **full-color interactive wall tablets** (with Molten Silica & Mid-Century Modern themes, seamless looping video wallpapers, tactile Home Assistant & Philips Hue controls, and built-in touch games) — all from a single lightweight server.

## Screenshots

### Visual Dashboard Studio
Drag-and-drop freeform canvas with live device preview, smart snapping, multi-device page sharing, and an instant top-bar **Studio ↔ Device Management** switch.

![Clere Visual Dashboard Studio](docs/screenshots/studio-dark.png)

### Tablet & Wall Kiosk Mode
Full-color interactive wall display with looping ambient video wallpapers, frosted Molten Silica cards, live weather & hourly charts, solar & air quality telemetry, and tactile smart-home quick controls.

![Clere Tablet Kiosk Mode with Moving Wallpaper](docs/screenshots/kiosk-moving-wallpaper.gif)

![Clere Tablet Kiosk Home Hub](docs/screenshots/kiosk-tablet.png)

### Native Android Kiosk App (Jetpack Compose)
Pure Jetpack Compose rendering with optical Liquid Glass refraction, live Philips Hue room sliders & scenes, a Kindle-style Visual Page Picker, and real local Android app icons in the launcher.

| Philips Hue Controls | Visual Page Picker | Local Android App Launcher |
| :---: | :---: | :---: |
| ![Native Android Philips Hue Lights](docs/screenshots/android-hue-lights.png) | ![Native Android Visual Page Picker](docs/screenshots/android-page-picker.png) | ![Native Android Local App Launcher](docs/screenshots/android-local-apps.png) |

### Built-In Device Management (Android Device Owner MDM)
Unified fleet console for tablets and E-Ink displays with composable sparse policies (Allowed Apps, Quiet Hours, Idle Screen-Off, Page Assignments), silent OTA APK updates, and live remote control.

![Clere Device Management Console](docs/screenshots/device-management.png)

### Retro OS Themes — Antique OS & Orchard OS
Every Surface setting (`Solid`, `Glass`, `Soft Veil`, `Clear`) maps to a distinct classic OS era — from **98 Solid**, **Aero Glass**, and **Win 10 Acrylic** under **Antique OS** to **Platinum**, **Aqua Glass**, and **Vibrancy Dark** under **Orchard OS** (including matching Taskbar / Menu Bar status bars and interactive detail & arcade modals).

| Antique OS *(98 Solid · Aero Glass · Acrylic · Gadget)* | Orchard OS *(Platinum · Aqua Glass · Vibrancy · Widget)* |
| :---: | :---: |
| ![Antique OS Theme](docs/screenshots/theme-antique-os.png) | ![Orchard OS Theme](docs/screenshots/theme-orchard-os.png) |

---

## Highlights

### Visual Dashboard Studio
- **Drag-and-drop freeform canvas** with live HTML preview, smart snapping, layering (`z-index`), per-widget auto-scaling, undo/redo history, and instant page reordering.
- **20+ Built-In Widgets**:
  - **Time & Weather**: Clocks (Digital, Analog, Swiss, Braun, Split-Flap, LCD, Dot-Matrix, Orbit, Literary), Weather & Hourly Forecast, Sun/Moon/AQI, World Clock, Countdown.
  - **Productivity & Info**: Calendar (iCal) & Mini Calendar, RSS News Feeds (with QR code handoff), Stocks & Crypto Sparklines, To-Dos, Habits, Sports Scoreboard, Uptime Monitor, Quotes, On This Day.
  - **Smart Home & Media**: Home Assistant Controls & Live Cameras, Philips Hue CLIP v2 Lights & Rooms, Photo/Art Frames, AI Briefing & Custom Prompt Cards (Gemini, Claude, OpenAI, or Ollama/OpenAI-compatible with live model discovery), Quick Launcher, and Interactive Kiosk Games.
- **Multi-Device Profiles & Custom URLs**: Manage multiple named **E-Ink** and **Tablet / Wall Display** devices from a single Clere instance — each with its own hardware profile, resolution, orientation, theme, page deck, and optional custom URL slug (e.g. `http://<server>:8087/kitchen/` or `/office-eink/`, plus `/<slug>/render.png` and `/<slug>/meta.json`).

### E-Ink Engine (Kindle Paperwhite 1 Verified + Community Profiles)
- **Real-time dirty-rect framebuffer pushing** (`clere-push`, static ARMv7 C daemon) over plain HTTP with zlib compression and automatic waveform selection (`DU`, `GL16`, `GC16`).
- **16-LUT Hardware-Accelerated Page Transitions**: Sweep (`L→R`, `T→B`), 16-Block Diagonal, Random Mosaic, Checkerboard, Center-Out Ripple, Inward Spiral, Center-Out Curtain, and Random — keeping minute-by-minute clock ticks crisp and instant.
- **Touch Gestures & Hot Corners**: Swipe page turns, widget scrolling, Quick Settings & Page Picker overlays (with idle auto-dismiss), soft standby, Battery Save stages, and `cyttsp` capacitive ghost-touch filtering.

### Tablet & Wall Kiosk Mode
- **Modern, Mid-Century Modern & Retro OS Themes** — including **Molten Silica (Auto / Light / Dark)** Liquid Glass with optical backdrop refraction, **Mid-Century Modern**, **Antique OS** (Aero Glass, Win 98 Solid, Win 10 Acrylic, Gadget), and **Orchard OS** (Aqua Glass, OS 9 Platinum pinstripes, Dark Vibrancy, Widget) — plus per-card accent tints and WCAG auto-contrast.
- **Seamless Looping Video Wallpapers** with automatic `ffmpeg` crossfade optimization on upload.
- **Zero-Refresh Tactile Smart Home Controls**: Physical pill toggle switches, direct-pointer brightness/fan-speed/cover sliders with wordless processing feedback, color & warmth swatches, and live WebSocket / SSE state sync.
- **Drag-and-Drop Quick Launcher**: Launch URLs, tablet actions, or discovered native Android apps complete with real app icons synced from the tablet.
- **Interactive Kiosk Games Widget**: Daily Wordle (13k-word dictionary), Connections (with optional Gemini AI puzzles & hints), 2048, Minesweeper, Snake, and Brick Breaker (with AI-generated levels and 8 vector power-ups).

### Clere Android Kiosk APK & Device Management *(Self-Hosted)*
- **Unified Studio ↔ Device Management Console (`/devices/`)**: Switch instantaneously between **Studio** and **Device Management** from the top header switch without reloading — preserving unsaved Studio edits and jumping straight from any managed page into Studio.
- **Native Jetpack Compose Android Kiosk App (`android-client/`)**: Pure Jetpack Compose widget renderer (`WidgetRouter` + `/api/kiosk/v2/bundle`) with 60/120fps `HorizontalPager`, hardware-decoded offline-cached **Media3 ExoPlayer** (`TextureView`) video wallpapers, optical **Molten Silica Liquid Glass** refraction, native interactive detail modals (Solar Arc, Weather, Events + QR, Stocks AI Brief, News AI TL;DR + QR, Hue Rooms & Scenes), `InAppWebOverlay` for URLs/games, and persistent outbound WebSocket telemetry & RPC (`backend/app/tablet_hub.py`).
- **Dual-Target Widget Parity**: All widgets are maintained in parity across both Studio/Browser (`html_builder.py`) and Native Android Compose (`android-client/.../nativeui/`), verified locally with Roborazzi JVM Compose screenshot tests (`./gradlew :app:recordRoborazziDebug`).
- **One-Scan QR Auto-Enrollment & Zero-Touch MDM**: Click **Add Device** in **Device Management** to scan a QR code and auto-create/pair a new tablet in one step, or provision Device Owner MDM via Zero-Touch QR / ADB.
- **Sparse Tri-State Policies & Fleet Controls**: Layer reusable Global, Tablet, and E-Ink policies (Location, Quiet Hours, Display, Motion Wake, Guardrails & PIN, Scheduled Reboot, Allowed Apps, and Page Assignments) with priority ordering, effective-configuration previews, bulk Wake/Sleep/Reload/OTA actions, and live remote screen/touch control.
- **Live Telemetry & Hardware Controls**: Real-time battery/temperature, Wi-Fi signal, RAM/storage, live screenshots, Wake/Sleep/Blackout, native **Auto Brightness** + manual brightness slider, and front-camera **Motion Wake** (camera activates only while the screen is asleep).
- **Device Owner MDM & Encrypted Backups**: Lock Task Mode with searchable allowed-app checklists, PIN-protected on-device Admin Control panel, silent **Push OTA APK** self-updates, remote **third-party APK installer**, safeguarded **Emergency Remote Wipe**, and encrypted ZIP/JSON backup & snapshot restore.

---

## Supported Devices

| Device / Family | Mode | Resolution | Status |
| :--- | :--- | :--- | :--- |
| **Kindle Paperwhite 1 (EY21)** | E-Ink (Push `/dev/fb0`) | `758 × 1024` | **Verified** |
| **Lenovo Tab P11 Plus** (Clere Android Kiosk APK) | Tablet Kiosk + DIY MDM | `2000 × 1200` | **Verified** |
| **Kindle PW2 / PW3 / PW4 / Oasis** (i.MX6/7) | E-Ink (`mxcfb`) | `1072 × 1448` / `1264 × 1680` | *Untested (Community)* |
| **Kindle PW5 (11th Gen+) / Scribe** (MediaTek) | E-Ink (`hwtcon`) | `1236 × 1648` / `1860 × 2480` | *Untested (Community)* |
| **Kobo Clara / Libra / Sage / Elipsa** | E-Ink (Linux `mxcfb`/`hwtcon`) | `1072 × 1448` – `1404 × 1872` | *Untested (Community)* |
| **PocketBook InkPad Color 3** (Kaleido 3) | Color E-Ink (InkView SDK) | `1404 × 1872` | *Untested (Community)* |
| **Android E-Ink Tablets** (Boox / Bigme / Supernote) | Kiosk WebView (E-Ink Mode) | Native | *Untested (Community)* |
| **Generic Tablets & Wall Monitors** (iPad, Fire, 1080p/4K) | Tablet Kiosk | Native | *Untested (Community)* |

> Community PRs testing or extending device clients under [`clients/`](clients/) and [`kindle-client/`](kindle-client/) are welcome!

---

## Architecture Overview

```text
┌───────────────────────────────────┐       HTTP / WebSocket        ┌─────────────────────────────┐
│  Clere Studio & Device Management │ ◄───────────────────────────► │   FastAPI Backend (:8087)   │
│  frontend/index.html (/,/devices/)│                               │  • config_store & schemas   │
├───────────────────────────────────┤                               │  • 19 async data fetchers   │
│  Tablet Kiosk (/kiosk/)           │ ◄── Live HA WS / Hue SSE ───► │  • html_builder + Chromium  │
│  Clere Android APK + MDM          │ ◄── Outbound WS / RPC ──────► │  • tablet_hub & push_hub    │
└───────────────────────────────────┘                               └──────────────┬──────────────┘
                                                                           │ Plain HTTP / zlib
                                                                           ▼
                                                            ┌─────────────────────────────┐
                                                            │  E-Ink Clients (/dev/fb0)   │
                                                            │  Kindle · Kobo · PocketBook │
                                                            └─────────────────────────────┘
```

---

## Quick Start

### Option A: Home Assistant Add-on
1. Click the **Add Repository to Home Assistant** badge at the top of this README (or manually add `https://github.com/Jayk423/clere` in **Settings → Add-ons → Add-on Store → Repositories**).
2. Install **Clere**, start the add-on, and open it directly from your Home Assistant sidebar (Ingress is pre-configured with automatic `SUPERVISOR_TOKEN` auth).
3. Point wall tablets at `http://<homeassistant-ip>:8087/kiosk/`.

### Option B: Docker Compose (Easiest Standalone)
```bash
cp .env.example .env
# Edit .env to pre-fill HOME_ASSISTANT_URL, GEMINI_API_KEY, or STUDIO_PASSWORD
docker compose up -d --build
```
- **Clere Studio**: `http://<your-server>:8087/`
- **Device Management**: `http://<your-server>:8087/devices/`
- **Tablet / Wall Kiosk**: `http://<your-server>:8087/kiosk/`
- **Live E-Ink Preview**: `http://<your-server>:8087/eink/`

### Option C: Linux / Raspberry Pi (`systemd` + `Caddy`)
1. Copy the deployment template and fill in your server details:
   ```bash
   cp deploy.env.example deploy.env
   ```
2. Create a Python 3.11+ virtualenv on the target host (`/opt/clere/.venv`) with Playwright Chromium installed:
   ```bash
   python3 -m venv /opt/clere/.venv
   /opt/clere/.venv/bin/pip install -r backend/requirements.txt
   /opt/clere/.venv/bin/playwright install chromium
   ```
3. Run the deployment script (supports interactive prompts if `deploy.env` is absent):
   ```bash
   ./scripts/deploy.sh --skip-kindle
   ```

### Building & Installing the Clere Android Kiosk APK *(Verified)*
1. Build and sign `android-client/dist/clere-kiosk.apk` using Docker (auto-generates a local gitignored signing keystore on first run):
   ```bash
   ./scripts/build_android_client.sh
   ```
2. Deploy or upload the APK to Clere (`./scripts/deploy.sh --skip-kindle` syncs it automatically, or upload it in **Device Management → Apps**).
3. Install `clere-kiosk.apk` on your Android tablet, open it, and click **Add Device** in **Device Management** to scan the QR code and auto-create/pair the tablet.
4. *(Optional — Device Owner MDM)* On a freshly reset tablet or one with no accounts signed in, enable full Lock Task Mode, silent OTA updates, remote APK installs, reboot, and emergency wipe via ADB:
   ```bash
   adb shell dpm set-device-owner com.clere.kiosk/.ClereDeviceAdminReceiver
   ```

### Installing the Kindle Paperwhite 1 Client *(Verified)*
1. Ensure your Kindle Paperwhite 1 is jailbroken with USBNetwork/SSH enabled and KUAL installed.
2. Set `KINDLE_IP` in `deploy.env` (or in **Devices & Settings** in the UI) and run:
   ```bash
   ./scripts/deploy.sh --rebuild-kindle
   ```
   This cross-compiles `kindle-client/src/clere_push.c` via Docker/Zig into a static ARMv7 binary, pushes `kindle-client/` + `config.env` to `/mnt/us/dashboard`, and starts the daemon.

### Other Popular E-Readers *(Conceptual · Untested)*
> **Note:** The workflows below have **not** been tested on physical hardware yet — they are conceptual starting points built around Clere's device-agnostic HTTP endpoints (`GET /api/devices/<device_id>/render.png` and `GET /api/devices/<device_id>/meta.json`). Community testing and PRs are very welcome!

For any device below, start by adding a matching profile in **Device Management → Add Device** in Clere and copying its `device_id`.

- **Newer Kindles (PW2 / PW3 / PW4 / PW5 / Oasis / Scribe)**:
  - Jailbreak the device and install KUAL + USBNetwork/SSH + [`FBInk`](https://github.com/NiLuJe/FBInk).
  - *i.MX6/7 models (PW2–PW4, Oasis)* use `mxcfb` similar to PW1; *MediaTek models (PW5 11th Gen+, Scribe)* use `hwtcon` where `FBInk` handles framebuffer ioctls automatically.
  - Run a lightweight polling loop (or adapt `kindle-client/update_dashboard.sh`) that fetches `/api/devices/<device_id>/render.png` and blits it via `fbink -c -g file=/tmp/clere.png,w=-1,h=-1`.
- **Kobo (Clara, Libra, Sage, Elipsa)**:
  - Install **NickelMenu** and [`FBInk`](https://github.com/NiLuJe/FBInk) (no invasive jailbreak required).
  - Copy [`clients/kobo/kobo_dashboard.sh`](clients/kobo/kobo_dashboard.sh) to `/mnt/onboard/.adds/clere/`, set `SERVER_BASE` and `DEVICE_ID`, and launch from NickelMenu or SSH. See [`clients/kobo/README.md`](clients/kobo/README.md).
- **PocketBook (InkPad Color 3, Era, Verse)**:
  - PocketBook runs open Linux with the official **InkView SDK** (no jailbreak needed — drop a compiled `.app` into `/applications/`).
  - Enable `color_eink` in the Clere device profile for Kaleido 3 color PNGs and compile [`clients/pocketbook/pocketbook_dashboard.c`](clients/pocketbook/pocketbook_dashboard.c) against `libinkview` and `libcurl`. See [`clients/pocketbook/README.md`](clients/pocketbook/README.md).
- **Android E-Ink Tablets (Onyx Boox, Bigme, Supernote)**:
  - No custom client or root required. Open `http://<your-server>:8087/kiosk/?device=<device_id>` in **Fully Kiosk Browser**, **EinkBro**, or Chrome.
  - Clere's E-Ink WebView mode automatically strips CSS animations and transitions for clean partial refreshes.
- **reMarkable (1 / 2 / Paper Pro) & DIY ESP32 / Inkplate / TRMNL Panels**:
  - Any device with Wi-Fi and a PNG/framebuffer loader can poll `GET /api/devices/<device_id>/render.png` (exact native resolution & 8-bit grayscale quantization) and read refresh timing from `GET /api/devices/<device_id>/meta.json`, then deep-sleep between intervals.

---

## Key Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `DASHBOARDS_HOST` | `127.0.0.1` | Bind address for FastAPI (`0.0.0.0` in Docker) |
| `DASHBOARDS_PORT` | `8087` | HTTP port for Clere Studio, API, and Kiosk |
| `DASHBOARDS_CONFIG_PATH` | `/etc/clere/config.json` | Persistent JSON configuration path |
| `DASHBOARDS_OUTPUT_DIR` | `/var/www/clere` | Rendered E-Ink PNG & metadata output directory |
| `DASHBOARDS_MEDIA_DIR` | `/var/lib/clere/photos` | Uploaded photos & looping video wallpapers |
| `DASHBOARD_FRONTEND_DIR` | `../frontend` | Path to static frontend assets |
| `HOME_ASSISTANT_URL` | *(optional)* | Pre-configured Home Assistant base URL |
| `GEMINI_API_KEY` | *(optional)* | Enables AI Briefing, Prompt Cards, Literary Clock, and AI Games |
| `STUDIO_PASSWORD` | *(optional)* | Enables HTTP Basic Auth on Studio & config endpoints |

---

## Development & Tests

```bash
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt pytest
PYTHONPATH=. .venv/bin/pytest tests/ -v
```

To run the dev server locally against the `frontend/` directory:
```bash
cd backend
DASHBOARD_FRONTEND_DIR=../frontend .venv/bin/python run.py
```

For architectural details and contribution guidelines for developers and AI agents, see [`AGENTS.md`](AGENTS.md).

## License

MIT — see [LICENSE](LICENSE).
