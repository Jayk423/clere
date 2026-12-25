# Clere — Home Assistant Add-on

Multi-device visual studio and renderer for **E-Ink displays** (Kindle, Kobo, PocketBook, Boox) and **full-color Tablet / Wall Kiosks**.

## Features
- **Zero-config Home Assistant integration**: Automatically authenticates via Home Assistant Supervisor (`SUPERVISOR_TOKEN`) so lights, switches, scenes, sensors, and cameras work immediately.
- **Built-in Sidebar Ingress**: Open **Clere** right from your Home Assistant sidebar.
- **Direct Display Port (`8087`)**: Point your E-Ink client or tablet kiosk at `http://<homeassistant-ip>:8087/kiosk/` or `http://<homeassistant-ip>:8087/api/devices/default-eink/render.png`.
- **Pre-Configured E-Ink Setup Zip**: Download a ready-to-unzip client bundle from **Devices & Settings → Devices & Profiles**.

## Requirements
- **2 GB+ RAM recommended** (headless Chromium uses ~150–250 MB during E-Ink render bursts).

## Configuration Options
- `gemini_api_key` *(optional)*: Google Gemini API key to unlock AI Briefing, AI Custom Prompt, Literary Clock, News TL;DR, Trivia/Riddles, and AI Art.
- `studio_password` *(optional)*: Leave blank to rely on Home Assistant Ingress auth, or set a password to protect direct port `8087` access to Clere.
