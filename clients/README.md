# Community E-Ink & Display Clients

Clere supports multiple E-Ink and Tablet/Wall displays from a single server instance.

## Verified Clients
- **Kindle Paperwhite 1 (EY21)** — [`kindle-client/`](../kindle-client/): Static ARMv7 C push daemon (`inkycal_push.c`) with direct `/dev/fb0` `mxcfb` blitting, 16-LUT hardware page transitions, touch gestures, and `cyttsp` ghost-touch filtering.
- **Tablets & Wall Displays** — Built-in Web Kiosk (`/dashboards/kiosk/?device=<device_id>`): Verified on Lenovo Tab P11 Plus (Fully Kiosk Browser / Chrome).

## Untested Community Starters (PRs Welcome!)
| Directory | Target Hardware | Transport | Status |
| :--- | :--- | :--- | :--- |
| [`kobo/`](./kobo/) | Kobo Clara / Libra / Sage / Elipsa | HTTP PNG + `fbink` | *Untested* |
| [`pocketbook/`](./pocketbook/) | PocketBook InkPad Color 3 (Kaleido 3) | HTTP Color PNG + InkView SDK | *Untested* |
| Web Kiosk (`?device=<id>`) | Android E-Ink (Boox / Bigme / Supernote) | WebView with `eink_webview` mode | *Untested* |
| Web Kiosk (`?device=<id>`) | iPad / Fire Tablet / 1080p & 4K Monitors | Browser / PWA Kiosk | *Untested* |

## Server Endpoints for Custom Clients
Create a device under **Devices & Settings → Devices & Profiles**, then point your client at:
- **Metadata**: `GET /api/devices/<device_id>/meta.json`
- **Native PNG (Grayscale or Kaleido 3 Color)**: `GET /api/devices/<device_id>/render.png`
- **Web Kiosk**: `GET /dashboards/kiosk/?device=<device_id>`
