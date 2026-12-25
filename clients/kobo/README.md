# Kobo E-Reader Client (Untested · Community Starter)

> **Status: Untested** — This starter script has not yet been tested on physical Kobo hardware. Community PRs and feedback are welcome!

## Prerequisites
- Kobo e-reader (Clara, Libra, Sage, Elipsa) with **NickelMenu** or SSH access.
- [`FBInk`](https://github.com/NiLuJe/FBInk) installed on the Kobo (`/usr/local/bin/fbink` or `/mnt/onboard/.adds/fbink/bin/fbink`).

## Setup
1. In Clere, go to **Devices & Settings → Devices & Profiles** and add a Kobo device profile. Note its `device_id` (e.g. `dev-abc123`).
2. Copy `kobo_dashboard.sh` to `/mnt/onboard/.adds/clere/` on your Kobo.
3. Edit `SERVER_BASE` and `DEVICE_ID` at the top of `kobo_dashboard.sh`, then launch it from NickelMenu or SSH:
   ```sh
   sh /mnt/onboard/.adds/clere/kobo_dashboard.sh
   ```
