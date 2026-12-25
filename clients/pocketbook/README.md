# PocketBook InkPad Color 3 (Kaleido 3) Client (Untested · Community Starter)

> **Status: Untested** — This InkView SDK scaffold is provided as a starting point for PocketBook Linux devices (including Kaleido 3 color E-Ink like the InkPad Color 3). Community PRs welcome!

## Why PocketBook Is Great for Clere
- Runs open Linux with PocketBook's **InkView SDK** (no jailbreak required — drop a `.app` binary into `/applications/`).
- Supports **full-color Kaleido 3** rendering (`color_eink: true` in the Device Profile) and partial rectangular updates (`PartialUpdate(x, y, w, h)`), enabling staggered 16-block color transitions.

## Build Notes (InkView SDK)
1. Install the [PocketBook InkView SDK](https://github.com/pocketbook/SDK_6.3.0) toolchain.
2. Compile `pocketbook_dashboard.c` against `libinkview` and `libcurl`, then copy the resulting `.app` binary to `/applications/` on your PocketBook.
3. Configure `SERVER_BASE` and `DEVICE_ID` (from **Devices & Settings → Devices & Profiles**).
