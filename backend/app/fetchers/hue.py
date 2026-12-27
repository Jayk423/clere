from __future__ import annotations

import asyncio
import math
import re
from typing import Any, Dict, List, Optional, Tuple

import httpx


_PLUG_ARCHETYPES = frozenset({"plug", "hue_smart_plug", "on_off_plug_in_unit"})


def normalize_bridge_ip(ip: str) -> str:
    """Normalize a user-entered Hue Bridge IP/host (strips scheme and trailing slash)."""
    clean = (ip or "").strip()
    clean = re.sub(r"^https?://", "", clean, flags=re.IGNORECASE)
    clean = clean.split("/", 1)[0].strip()
    return clean


def rgb_to_xy(r: int, g: int, b: int) -> Tuple[float, float]:
    """Convert 8-bit sRGB (0-255) to CIE 1931 xy coordinates for Philips Hue CLIP v2."""
    rf = max(0.0, min(1.0, r / 255.0))
    gf = max(0.0, min(1.0, g / 255.0))
    bf = max(0.0, min(1.0, b / 255.0))

    def _linearize(c: float) -> float:
        return ((c + 0.055) / 1.055) ** 2.4 if c > 0.04045 else c / 12.92

    rl, gl, bl = _linearize(rf), _linearize(gf), _linearize(bf)
    # Wide RGB D65 conversion matrix (recommended by Philips Hue API docs)
    X = rl * 0.664511 + gl * 0.154324 + bl * 0.162028
    Y = rl * 0.283881 + gl * 0.668433 + bl * 0.047685
    Z = rl * 0.000088 + gl * 0.072310 + bl * 0.986039
    total = X + Y + Z
    if total <= 1e-6:
        return (0.3127, 0.3290)  # D65 white point
    x = max(0.0, min(1.0, X / total))
    y = max(0.0, min(1.0, Y / total))
    return (round(x, 4), round(y, 4))


def xy_to_rgb(x: float, y: float, bri: float = 1.0) -> List[int]:
    """Convert CIE 1931 xy + brightness (0..1) to 8-bit sRGB [r, g, b]."""
    if y <= 1e-6:
        return [255, 214, 153]
    z = 1.0 - x - y
    Y = max(0.05, min(1.0, bri))
    X = (Y / y) * x
    Z = (Y / y) * z

    r = X * 1.656492 - Y * 0.354851 - Z * 0.255038
    g = -X * 0.707196 + Y * 1.655397 + Z * 0.036152
    b = X * 0.051713 - Y * 0.121364 + Z * 1.011530

    # Normalize if any channel > 1.0
    max_val = max(r, g, b, 1.0)
    r, g, b = max(0.0, r / max_val), max(0.0, g / max_val), max(0.0, b / max_val)

    def _gamma(c: float) -> int:
        v = 12.92 * c if c <= 0.0031308 else (1.0 + 0.055) * (c ** (1.0 / 2.4)) - 0.055
        return max(0, min(255, int(round(v * 255))))

    return [_gamma(r), _gamma(g), _gamma(b)]


def kelvin_to_mirek(kelvin: int, min_mirek: int = 153, max_mirek: int = 500) -> int:
    k = max(1000, min(20000, int(kelvin)))
    mirek = int(round(1_000_000 / k))
    return max(min_mirek, min(max_mirek, mirek))


def mirek_to_kelvin(mirek: int) -> int:
    m = max(50, int(mirek))
    return int(round(1_000_000 / m))


def kelvin_to_rgb(kelvin: int) -> List[int]:
    """Map color temperature (2000K..6500K) to a vibrant, readable UI sRGB triple."""
    k = max(2000, min(6500, int(kelvin)))
    stops = (
        (2000, (255, 147, 44)),
        (2700, (255, 196, 118)),
        (3400, (255, 224, 178)),
        (4200, (248, 246, 240)),
        (5500, (216, 236, 255)),
        (6500, (180, 218, 255)),
    )
    for i in range(len(stops) - 1):
        k0, c0 = stops[i]
        k1, c1 = stops[i + 1]
        if k0 <= k <= k1:
            t = (k - k0) / float(k1 - k0)
            return [int(round(c0[j] + (c1[j] - c0[j]) * t)) for j in range(3)]
    return list(stops[-1][1])


def build_gradient_colors(
    rgb_list: List[List[int]],
    max_stops: int = 5,
    dedup_dist: float = 34.0,
) -> Tuple[Optional[List[int]], List[List[int]]]:
    """Deduplicate near-identical RGB colors, sort smoothly by hue, and return (primary_rgb, gradient_stops).

    Returns (None, []) if empty, (rgb, []) if only 1 distinct color, or (primary_rgb, stops) for 2..max_stops.
    """
    valid: List[List[int]] = []
    for c in rgb_list:
        if isinstance(c, (list, tuple)) and len(c) == 3:
            rgb = [max(0, min(255, int(c[0]))), max(0, min(255, int(c[1]))), max(0, min(255, int(c[2])))]
            if not any(
                math.sqrt((rgb[0] - e[0]) ** 2 + (rgb[1] - e[1]) ** 2 + (rgb[2] - e[2]) ** 2) < dedup_dist
                for e in valid
            ):
                valid.append(rgb)
    if not valid:
        return (None, [])
    if len(valid) == 1:
        return (valid[0], [])

    def _hue_sort_key(rgb: List[int]) -> Tuple[int, float]:
        r, g, b = rgb[0] / 255.0, rgb[1] / 255.0, rgb[2] / 255.0
        mx, mn = max(r, g, b), min(r, g, b)
        d = mx - mn
        sat = 0.0 if mx <= 1e-6 else (d / mx)
        if d <= 1e-6:
            hue = 0.0
        elif mx == r:
            hue = ((g - b) / d) % 6.0
        elif mx == g:
            hue = ((b - r) / d) + 2.0
        else:
            hue = ((r - g) / d) + 4.0
        # Place low-saturation whites/neutrals gracefully at the start, then chromatic hues smoothly
        return (0 if sat < 0.16 else 1, hue)

    valid.sort(key=_hue_sort_key)
    if len(valid) > max_stops:
        idxs = [int(round(i * (len(valid) - 1) / float(max_stops - 1))) for i in range(max_stops)]
        valid = [valid[i] for i in idxs]

    # Pick the most chromatic stop as primary_rgb for single-color accents (status text / glow fallback)
    def _chroma(rgb: List[int]) -> int:
        return max(rgb) - min(rgb)

    primary = max(valid, key=_chroma)
    return (primary, valid)


def parse_hue_item_id(item_id: str) -> Tuple[str, str, str]:
    """Parse composite item_id '<bridge_id>:<kind>:<resource_id>'."""
    parts = (item_id or "").split(":", 2)
    if len(parts) != 3:
        return ("", "", "")
    return (parts[0].strip(), parts[1].strip(), parts[2].strip())


def _enabled_bridges(global_hue: Optional[Any]) -> List[Any]:
    if global_hue is None:
        return []
    bridges = getattr(global_hue, "bridges", None) or []
    return [b for b in bridges if getattr(b, "enabled", True) and normalize_bridge_ip(getattr(b, "ip", "")) and (getattr(b, "app_key", "") or "").strip()]


def _find_bridge(global_hue: Optional[Any], bridge_id: str) -> Optional[Any]:
    for b in _enabled_bridges(global_hue):
        if getattr(b, "id", "") == bridge_id:
            return b
    return None


async def pair_hue_bridge(ip: str, device_name: str = "dashboard_studio#server") -> Dict[str, Any]:
    """Attempt one CLIP v1/v2 link-button pairing handshake against a local Hue Bridge."""
    host = normalize_bridge_ip(ip)
    if not host:
        return {"ok": False, "status": "error", "error": "Enter a valid Hue Bridge IP address."}

    try:
        async with httpx.AsyncClient(verify=False, timeout=6.0) as client:
            resp = await client.post(
                f"https://{host}/api",
                json={"devicetype": device_name[:40], "generateclientkey": True},
            )
            resp.raise_for_status()
            payload = resp.json()
            if isinstance(payload, list) and payload:
                entry = payload[0]
                if "error" in entry:
                    err = entry["error"] or {}
                    err_type = err.get("type")
                    if err_type == 101:
                        return {
                            "ok": False,
                            "status": "waiting_for_button",
                            "message": "Press the round link button on top of your Philips Hue Bridge…",
                        }
                    return {
                        "ok": False,
                        "status": "error",
                        "error": err.get("description") or f"Bridge returned error {err_type}",
                    }
                if "success" in entry:
                    suc = entry["success"] or {}
                    app_key = str(suc.get("username") or "").strip()
                    if not app_key:
                        return {"ok": False, "status": "error", "error": "Bridge did not return an application key."}
                    bridge_id, bridge_name = await _fetch_bridge_identity(client, host, app_key)
                    return {
                        "ok": True,
                        "status": "paired",
                        "ip": host,
                        "app_key": app_key,
                        "bridge_id": bridge_id,
                        "name": bridge_name,
                    }
            return {"ok": False, "status": "error", "error": "Unexpected response from Hue Bridge."}
    except httpx.ConnectTimeout:
        return {"ok": False, "status": "error", "error": f"Connection timed out reaching {host}."}
    except httpx.ConnectError:
        return {"ok": False, "status": "error", "error": f"Could not connect to Hue Bridge at {host}."}
    except Exception as exc:
        return {"ok": False, "status": "error", "error": f"Pairing failed: {exc}"}


async def _fetch_bridge_identity(client: httpx.AsyncClient, host: str, app_key: str) -> Tuple[str, str]:
    """Fetch bridge_id and friendly device name from CLIP v2 after pairing."""
    bridge_id = ""
    bridge_name = "Hue Bridge"
    headers = {"hue-application-key": app_key}
    try:
        r_br = await client.get(f"https://{host}/clip/v2/resource/bridge", headers=headers)
        if r_br.status_code == 200:
            data = (r_br.json() or {}).get("data") or []
            if data:
                b0 = data[0]
                bridge_id = str(b0.get("bridge_id") or "")
                owner_rid = (b0.get("owner") or {}).get("rid")
                if owner_rid:
                    r_dev = await client.get(f"https://{host}/clip/v2/resource/device/{owner_rid}", headers=headers)
                    if r_dev.status_code == 200:
                        ddata = (r_dev.json() or {}).get("data") or []
                        if ddata:
                            nm = ((ddata[0].get("metadata") or {}).get("name") or "").strip()
                            if nm:
                                bridge_name = nm
    except Exception:
        pass
    return bridge_id, bridge_name


async def _fetch_bridge_resources_raw(
    ip: str, app_key: str, timeout: float = 8.0
) -> Tuple[Optional[List[Dict[str, Any]]], Optional[str]]:
    host = normalize_bridge_ip(ip)
    key = (app_key or "").strip()
    if not host or not key:
        return None, "Bridge IP or Application Key is missing."
    try:
        async with httpx.AsyncClient(verify=False, timeout=timeout) as client:
            resp = await client.get(
                f"https://{host}/clip/v2/resource",
                headers={"hue-application-key": key},
            )
            if resp.status_code == 403:
                return None, "Invalid Hue Application Key (HTTP 403)."
            resp.raise_for_status()
            body = resp.json() or {}
            return list(body.get("data") or []), None
    except httpx.ConnectTimeout:
        return None, f"Timed out connecting to Hue Bridge ({host})."
    except httpx.ConnectError:
        return None, f"Unreachable Hue Bridge ({host})."
    except Exception as exc:
        return None, f"Hue Bridge error ({host}): {exc}"


def _format_hue_temp(temp_c: Optional[float], units: str = "imperial") -> str:
    if temp_c is None:
        return "—"
    if units == "metric":
        return f"{temp_c:.1f}°C"
    temp_f = temp_c * 9.0 / 5.0 + 32.0
    return f"{temp_f:.1f}°F"


def _raw_light_level_to_lux(raw: Optional[int]) -> int:
    if raw is None or raw <= 0:
        return 0
    return int(round(10.0 ** ((raw - 1) / 10000.0)))


def index_bridge_resources(
    bridge_cfg: Any,
    raw_resources: List[Dict[str, Any]],
    *,
    units: str = "imperial",
    multi_bridge: bool = False,
) -> Dict[str, Dict[str, Any]]:
    """Index a bridge's CLIP v2 /resource snapshot into normalized Clere items."""
    bid = str(getattr(bridge_cfg, "id", "hue"))
    bname = str(getattr(bridge_cfg, "name", "Hue Bridge") or "Hue Bridge")

    by_type: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for res in raw_resources:
        rtype = str(res.get("type") or "")
        rid = str(res.get("id") or "")
        if rtype and rid:
            by_type.setdefault(rtype, {})[rid] = res

    devices = by_type.get("device", {})
    grouped_lights = by_type.get("grouped_light", {})
    rooms = by_type.get("room", {})
    zones = by_type.get("zone", {})
    bridge_homes = by_type.get("bridge_home", {})
    lights = by_type.get("light", {})
    scenes = by_type.get("scene", {})

    # Map device rid -> list of light rids (for resolving room member lights)
    lights_by_device: Dict[str, List[str]] = {}
    for lid, lt in lights.items():
        owner_rid = str((lt.get("owner") or {}).get("rid") or "")
        if owner_rid:
            lights_by_device.setdefault(owner_rid, []).append(lid)

    # Map group rid -> name (for scene subtitles)
    group_names: Dict[str, str] = {}
    for rid, rm in rooms.items():
        group_names[rid] = str((rm.get("metadata") or {}).get("name") or "Room")
    for rid, zn in zones.items():
        group_names[rid] = str((zn.get("metadata") or {}).get("name") or "Zone")
    for rid in bridge_homes:
        group_names[rid] = "All Lights"

    # Map group rid -> list of scenes
    scenes_by_group: Dict[str, List[Dict[str, Any]]] = {}
    for sid, sc in scenes.items():
        grp_rid = str((sc.get("group") or {}).get("rid") or "")
        sname = str((sc.get("metadata") or {}).get("name") or "Scene")
        active_state = str((sc.get("status") or {}).get("active") or "inactive")
        is_active = active_state != "inactive"
        if grp_rid:
            scenes_by_group.setdefault(grp_rid, []).append(
                {"scene_id": sid, "name": sname, "is_active": is_active}
            )
    for g_list in scenes_by_group.values():
        g_list.sort(key=lambda s: s["name"].lower())

    items: Dict[str, Dict[str, Any]] = {}

    def _device_name(res: Dict[str, Any], fallback: str) -> str:
        owner_rid = str((res.get("owner") or {}).get("rid") or "")
        dev = devices.get(owner_rid) or {}
        nm = str((dev.get("metadata") or {}).get("name") or "").strip()
        return nm or fallback

    # 1. Master Control (bridge_home -> grouped_light)
    for bh_id, bh in bridge_homes.items():
        gl_id = ""
        for svc in (bh.get("services") or []):
            if svc.get("rtype") == "grouped_light":
                gl_id = str(svc.get("rid") or "")
                break
        if not gl_id or gl_id not in grouped_lights:
            continue
        gl = grouped_lights[gl_id]
        is_on = bool((gl.get("on") or {}).get("on", False))
        dim = gl.get("dimming") or {}
        bri = int(round(float(dim["brightness"]))) if "brightness" in dim and dim["brightness"] is not None else None
        val_txt = (f"On · {bri}%" if (is_on and bri is not None) else ("On" if is_on else "Off"))
        lbl = f"All Lights ({bname})" if multi_bridge else "All Lights"
        item_id = f"{bid}:master:{gl_id}"
        items[item_id] = {
            "item_id": item_id,
            "bridge_id": bid,
            "bridge_name": bname,
            "kind": "master",
            "resource_type": "grouped_light",
            "resource_id": gl_id,
            "owner_id": bh_id,
            "label": lbl,
            "subtitle": bname,
            "is_on": is_on,
            "value": val_txt,
            "toggleable": True,
            "unavailable": False,
            "supports_brightness": "dimming" in gl,
            "brightness_pct": bri,
            "supports_color": False,
            "supports_color_temp": False,
            "rgb_color": None,
            "gradient_colors": [],
            "archetype": "home",
            "scenes": scenes_by_group.get(bh_id, []),
        }

    # 2. Rooms & Zones
    for kind, grp_map in (("room", rooms), ("zone", zones)):
        for gid, grp in grp_map.items():
            gl_id = ""
            for svc in (grp.get("services") or []):
                if svc.get("rtype") == "grouped_light":
                    gl_id = str(svc.get("rid") or "")
                    break
            if not gl_id or gl_id not in grouped_lights:
                continue
            gl = grouped_lights[gl_id]
            grp_meta = grp.get("metadata") or {}
            name = str(grp_meta.get("name") or kind.title())
            grp_arch = str(grp_meta.get("archetype") or "").strip().lower()
            is_on = bool((gl.get("on") or {}).get("on", False))
            dim = gl.get("dimming") or {}
            bri = int(round(float(dim["brightness"]))) if "brightness" in dim and dim["brightness"] is not None else None
            val_txt = (f"On · {bri}%" if (is_on and bri is not None) else ("On" if is_on else "Off"))
            item_id = f"{bid}:{kind}:{gl_id}"
            # Resolve member light/plug rids belonging to this room or zone
            member_lids: List[str] = []
            for ch in (grp.get("children") or []):
                ch_rtype = str(ch.get("rtype") or "")
                ch_rid = str(ch.get("rid") or "")
                if ch_rtype == "light" and ch_rid in lights:
                    member_lids.append(ch_rid)
                elif ch_rtype == "device" and ch_rid in lights_by_device:
                    member_lids.extend(lights_by_device[ch_rid])
            items[item_id] = {
                "item_id": item_id,
                "bridge_id": bid,
                "bridge_name": bname,
                "kind": kind,
                "resource_type": "grouped_light",
                "resource_id": gl_id,
                "owner_id": gid,
                "label": name,
                "subtitle": f"{kind.title()} · {bname}" if multi_bridge else kind.title(),
                "is_on": is_on,
                "value": val_txt,
                "toggleable": True,
                "unavailable": False,
                "supports_brightness": "dimming" in gl,
                "brightness_pct": bri,
                "supports_color": False,
                "supports_color_temp": False,
                "rgb_color": None,
                "gradient_colors": [],
                "archetype": grp_arch,
                "scenes": scenes_by_group.get(gid, []),
                "member_light_ids": member_lids,
            }

    # 3. Individual Lights & Smart Plugs
    for lid, lt in lights.items():
        meta = lt.get("metadata") or {}
        name = str(meta.get("name") or _device_name(lt, "Hue Light"))
        owner_rid = str((lt.get("owner") or {}).get("rid") or "")
        dev = devices.get(owner_rid) or {}
        prod_arch = str((dev.get("product_data") or {}).get("product_archetype") or "").lower()
        meta_arch = str(meta.get("archetype") or "").lower()
        has_dimming = isinstance(lt.get("dimming"), dict) and ("brightness" in lt["dimming"])
        is_plug = (not has_dimming) or (prod_arch in _PLUG_ARCHETYPES) or (meta_arch in _PLUG_ARCHETYPES)

        kind = "plug" if is_plug else "light"
        is_on = bool((lt.get("on") or {}).get("on", False))
        bri = int(round(float(lt["dimming"]["brightness"]))) if has_dimming else None

        ct = lt.get("color_temperature") or {}
        mirek_schema = ct.get("mirek_schema") or {}
        supports_ct = (not is_plug) and bool(mirek_schema or ct.get("mirek") is not None)
        min_mirek = int(mirek_schema.get("mirek_minimum") or 153)
        max_mirek = int(mirek_schema.get("mirek_maximum") or 500)
        cur_mirek = ct.get("mirek")
        cur_kelvin = mirek_to_kelvin(int(cur_mirek)) if (cur_mirek is not None and ct.get("mirek_valid", True)) else None

        col = lt.get("color") or {}
        supports_color = (not is_plug) and isinstance(col.get("xy"), dict)
        rgb_color = None
        mirek_valid = bool(ct.get("mirek_valid")) and cur_kelvin is not None
        if not is_plug:
            if mirek_valid and cur_kelvin is not None:
                rgb_color = kelvin_to_rgb(cur_kelvin)
            elif supports_color and isinstance(col.get("xy"), dict) and "x" in col["xy"] and "y" in col["xy"]:
                rgb_color = xy_to_rgb(float(col["xy"]["x"]), float(col["xy"]["y"]), 1.0)
            elif cur_kelvin is not None:
                rgb_color = kelvin_to_rgb(cur_kelvin)
            elif has_dimming:
                rgb_color = [255, 214, 153]

        if is_plug:
            val_txt = "On" if is_on else "Off"
        else:
            val_txt = (f"On · {bri}%" if (is_on and bri is not None) else ("On" if is_on else "Off"))

        item_id = f"{bid}:{kind}:{lid}"
        items[item_id] = {
            "item_id": item_id,
            "bridge_id": bid,
            "bridge_name": bname,
            "kind": kind,
            "resource_type": "light",
            "resource_id": lid,
            "owner_id": owner_rid,
            "label": name,
            "subtitle": f"{'Smart Plug' if is_plug else 'Light'} · {bname}" if multi_bridge else ("Smart Plug" if is_plug else "Light"),
            "is_on": is_on,
            "value": val_txt,
            "toggleable": True,
            "unavailable": False,
            "supports_brightness": (not is_plug) and has_dimming,
            "brightness_pct": bri,
            "supports_color": supports_color,
            "supports_color_temp": supports_ct,
            "min_kelvin": mirek_to_kelvin(max_mirek),
            "max_kelvin": mirek_to_kelvin(min_mirek),
            "min_mirek": min_mirek,
            "max_mirek": max_mirek,
            "color_temp_kelvin": cur_kelvin,
            "rgb_color": rgb_color,
            "gradient_colors": [],
            "archetype": meta_arch or prod_arch,
            "scenes": [],
        }

    # 3b. Aggregate live colors & multi-stop gradients for Rooms, Zones, and Master from currently-On member lights
    light_items_by_rid = {
        it["resource_id"]: it
        for it in items.values()
        if it.get("kind") == "light" and it.get("bridge_id") == bid
    }
    all_on_light_rgbs = [
        it["rgb_color"]
        for it in light_items_by_rid.values()
        if it.get("is_on") and isinstance(it.get("rgb_color"), list)
    ]
    for it in items.values():
        k = it.get("kind")
        if k in ("room", "zone"):
            if it.get("is_on"):
                on_rgbs = [
                    light_items_by_rid[lid]["rgb_color"]
                    for lid in (it.get("member_light_ids") or [])
                    if lid in light_items_by_rid
                    and light_items_by_rid[lid].get("is_on")
                    and isinstance(light_items_by_rid[lid].get("rgb_color"), list)
                ]
                primary_rgb, grad_stops = build_gradient_colors(on_rgbs)
                it["rgb_color"] = primary_rgb
                it["gradient_colors"] = grad_stops
        elif k == "master":
            if it.get("is_on"):
                primary_rgb, grad_stops = build_gradient_colors(all_on_light_rgbs)
                it["rgb_color"] = primary_rgb
                it["gradient_colors"] = grad_stops

    # 4. Standalone Scenes
    for sid, sc in scenes.items():
        name = str((sc.get("metadata") or {}).get("name") or "Scene")
        grp_rid = str((sc.get("group") or {}).get("rid") or "")
        grp_name = group_names.get(grp_rid, "")
        active_state = str((sc.get("status") or {}).get("active") or "inactive")
        is_active = active_state != "inactive"
        sub = f"{grp_name} · {bname}" if (grp_name and multi_bridge) else (grp_name or (bname if multi_bridge else "Scene"))
        item_id = f"{bid}:scene:{sid}"
        items[item_id] = {
            "item_id": item_id,
            "bridge_id": bid,
            "bridge_name": bname,
            "kind": "scene",
            "resource_type": "scene",
            "resource_id": sid,
            "owner_id": grp_rid,
            "label": f"{name} ({grp_name})" if grp_name else name,
            "short_label": name,
            "subtitle": sub,
            "is_on": is_active,
            "value": "Active" if is_active else "Activate",
            "toggleable": True,
            "unavailable": False,
            "supports_brightness": False,
            "brightness_pct": None,
            "supports_color": False,
            "supports_color_temp": False,
            "rgb_color": None,
            "scenes": [],
        }

    # 5. Sensors (Motion, Temperature, Light Level, Contact, Battery)
    for mid, m in by_type.get("motion", {}).items():
        if m.get("enabled") is False:
            continue
        m_val = (m.get("motion") or {}).get("motion_report", {}).get("motion")
        if m_val is None:
            m_val = (m.get("motion") or {}).get("motion")
        is_motion = bool(m_val)
        dname = _device_name(m, "Motion Sensor")
        item_id = f"{bid}:motion:{mid}"
        items[item_id] = {
            "item_id": item_id,
            "bridge_id": bid,
            "bridge_name": bname,
            "kind": "motion",
            "resource_type": "motion",
            "resource_id": mid,
            "owner_id": str((m.get("owner") or {}).get("rid") or ""),
            "label": f"{dname} Motion",
            "subtitle": f"Motion Sensor · {bname}" if multi_bridge else "Motion Sensor",
            "is_on": is_motion,
            "value": "Motion" if is_motion else "Clear",
            "toggleable": False,
            "unavailable": False,
            "supports_brightness": False,
            "supports_color": False,
            "supports_color_temp": False,
            "rgb_color": None,
            "scenes": [],
        }

    for tid, t in by_type.get("temperature", {}).items():
        if t.get("enabled") is False:
            continue
        t_obj = t.get("temperature") or {}
        temp_c = (t_obj.get("temperature_report") or {}).get("temperature")
        if temp_c is None:
            temp_c = t_obj.get("temperature")
        dname = _device_name(t, "Temp Sensor")
        item_id = f"{bid}:temperature:{tid}"
        items[item_id] = {
            "item_id": item_id,
            "bridge_id": bid,
            "bridge_name": bname,
            "kind": "temperature",
            "resource_type": "temperature",
            "resource_id": tid,
            "owner_id": str((t.get("owner") or {}).get("rid") or ""),
            "label": f"{dname} Temp",
            "subtitle": f"Temperature · {bname}" if multi_bridge else "Temperature",
            "is_on": False,
            "value": _format_hue_temp(float(temp_c) if temp_c is not None else None, units=units),
            "toggleable": False,
            "unavailable": temp_c is None,
            "supports_brightness": False,
            "supports_color": False,
            "supports_color_temp": False,
            "rgb_color": None,
            "scenes": [],
        }

    for llid, ll in by_type.get("light_level", {}).items():
        if ll.get("enabled") is False:
            continue
        l_obj = ll.get("light") or {}
        raw_lvl = (l_obj.get("light_level_report") or {}).get("light_level")
        if raw_lvl is None:
            raw_lvl = l_obj.get("light_level")
        lux = _raw_light_level_to_lux(int(raw_lvl)) if raw_lvl is not None else None
        dname = _device_name(ll, "Light Sensor")
        item_id = f"{bid}:light_level:{llid}"
        items[item_id] = {
            "item_id": item_id,
            "bridge_id": bid,
            "bridge_name": bname,
            "kind": "light_level",
            "resource_type": "light_level",
            "resource_id": llid,
            "owner_id": str((ll.get("owner") or {}).get("rid") or ""),
            "label": f"{dname} Lux",
            "subtitle": f"Light Level · {bname}" if multi_bridge else "Light Level",
            "is_on": False,
            "value": f"{lux} lx" if lux is not None else "—",
            "toggleable": False,
            "unavailable": lux is None,
            "supports_brightness": False,
            "supports_color": False,
            "supports_color_temp": False,
            "rgb_color": None,
            "scenes": [],
        }

    for cid, c in by_type.get("contact", {}).items():
        if c.get("enabled") is False:
            continue
        state = str((c.get("contact_report") or {}).get("state") or "")
        is_open = state == "no_contact"
        val_txt = "Open" if is_open else ("Closed" if state == "contact" else "—")
        dname = _device_name(c, "Contact Sensor")
        item_id = f"{bid}:contact:{cid}"
        items[item_id] = {
            "item_id": item_id,
            "bridge_id": bid,
            "bridge_name": bname,
            "kind": "contact",
            "resource_type": "contact",
            "resource_id": cid,
            "owner_id": str((c.get("owner") or {}).get("rid") or ""),
            "label": dname,
            "subtitle": f"Contact Sensor · {bname}" if multi_bridge else "Contact Sensor",
            "is_on": is_open,
            "value": val_txt,
            "toggleable": False,
            "unavailable": not state,
            "supports_brightness": False,
            "supports_color": False,
            "supports_color_temp": False,
            "rgb_color": None,
            "scenes": [],
        }

    for pid, dp in by_type.get("device_power", {}).items():
        pstate = dp.get("power_state") or {}
        blevel = pstate.get("battery_level")
        if blevel is None:
            continue
        dname = _device_name(dp, "Hue Accessory")
        item_id = f"{bid}:battery:{pid}"
        items[item_id] = {
            "item_id": item_id,
            "bridge_id": bid,
            "bridge_name": bname,
            "kind": "battery",
            "resource_type": "device_power",
            "resource_id": pid,
            "owner_id": str((dp.get("owner") or {}).get("rid") or ""),
            "label": f"{dname} Battery",
            "subtitle": f"Battery · {bname}" if multi_bridge else "Battery",
            "is_on": int(blevel) <= 20,
            "value": f"{int(blevel)}%",
            "toggleable": False,
            "unavailable": False,
            "supports_brightness": False,
            "supports_color": False,
            "supports_color_temp": False,
            "rgb_color": None,
            "scenes": [],
        }

    return items


async def test_hue_bridge(ip: str, app_key: str) -> Dict[str, Any]:
    """Verify connectivity & app_key for a single Hue Bridge and summarize resources."""
    host = normalize_bridge_ip(ip)
    key = (app_key or "").strip()
    if not host or not key:
        return {"ok": False, "error": "Enter both Bridge IP and Application Key."}
    raw, err = await _fetch_bridge_resources_raw(host, key, timeout=6.0)
    if err is not None or raw is None:
        return {"ok": False, "error": err or "Could not reach Hue Bridge."}

    counts: Dict[str, int] = {}
    bridge_id = ""
    bridge_name = "Hue Bridge"
    devices_by_id: Dict[str, Dict[str, Any]] = {}
    for res in raw:
        rt = str(res.get("type") or "")
        counts[rt] = counts.get(rt, 0) + 1
        if rt == "device" and res.get("id"):
            devices_by_id[str(res["id"])] = res
    for res in raw:
        if res.get("type") == "bridge":
            bridge_id = str(res.get("bridge_id") or "")
            owner_rid = str((res.get("owner") or {}).get("rid") or "")
            dev = devices_by_id.get(owner_rid) or {}
            nm = str((dev.get("metadata") or {}).get("name") or "").strip()
            if nm:
                bridge_name = nm
            break

    return {
        "ok": True,
        "ip": host,
        "bridge_id": bridge_id,
        "name": bridge_name,
        "lights": counts.get("light", 0),
        "rooms": counts.get("room", 0),
        "zones": counts.get("zone", 0),
        "scenes": counts.get("scene", 0),
        "sensors": sum(counts.get(k, 0) for k in ("motion", "temperature", "light_level", "contact")),
    }


async def _fetch_all_bridges_indexed(
    bridges: List[Any], *, units: str = "imperial"
) -> Tuple[Dict[str, Dict[str, Any]], List[str]]:
    if not bridges:
        return {}, []
    multi = len(bridges) > 1
    results = await asyncio.gather(
        *[_fetch_bridge_resources_raw(getattr(b, "ip", ""), getattr(b, "app_key", "")) for b in bridges],
        return_exceptions=True,
    )
    merged: Dict[str, Dict[str, Any]] = {}
    errors: List[str] = []
    for br, res in zip(bridges, results):
        if isinstance(res, Exception):
            errors.append(f"{getattr(br, 'name', 'Hue Bridge')}: {res}")
            continue
        raw, err = res
        if err or raw is None:
            errors.append(err or f"{getattr(br, 'name', 'Hue Bridge')}: unavailable")
            continue
        merged.update(index_bridge_resources(br, raw, units=units, multi_bridge=multi))
    return merged, errors


_KIND_ORDER = {
    "master": 0,
    "room": 1,
    "zone": 2,
    "light": 3,
    "plug": 4,
    "scene": 5,
    "motion": 6,
    "temperature": 7,
    "light_level": 8,
    "contact": 9,
    "battery": 10,
}


async def list_hue_resources(
    bridges: List[Any],
    *,
    query: str = "",
    bridge_id: str = "",
    units: str = "imperial",
) -> Dict[str, Any]:
    """List searchable Hue resources across all enabled (or a specific) Hue Bridge."""
    active = [
        b for b in bridges
        if getattr(b, "enabled", True)
        and normalize_bridge_ip(getattr(b, "ip", ""))
        and (getattr(b, "app_key", "") or "").strip()
        and (not bridge_id or getattr(b, "id", "") == bridge_id)
    ]
    if not active:
        return {"ok": False, "error": "No Philips Hue Bridge paired yet. Pair one in Settings → Philips Hue.", "resources": []}

    indexed, errors = await _fetch_all_bridges_indexed(active, units=units)
    if not indexed and errors:
        return {"ok": False, "error": errors[0], "resources": []}

    q = (query or "").strip().lower()
    out: List[Dict[str, Any]] = []
    for item in indexed.values():
        if q:
            hay = f"{item.get('label', '')} {item.get('subtitle', '')} {item.get('kind', '')} {item.get('bridge_name', '')}".lower()
            if q not in hay:
                continue
        out.append(item)

    out.sort(key=lambda x: (_KIND_ORDER.get(x.get("kind", ""), 99), str(x.get("label", "")).lower()))
    return {"ok": True, "resources": out, "warnings": errors}


async def fetch_philips_hue(
    settings: Dict[str, Any],
    *,
    global_hue: Optional[Any] = None,
    global_location: Optional[Any] = None,
) -> Dict[str, Any]:
    """Fetch live states for items configured in a philips_hue widget."""
    bridges = _enabled_bridges(global_hue)
    if not bridges:
        return {
            "items": [],
            "empty_hint": "Pair a Philips Hue Bridge in Settings → Philips Hue.",
        }

    cfg_items = settings.get("items") or []
    if not cfg_items:
        return {
            "items": [],
            "empty_hint": "Add Hue rooms, lights, scenes, plugs, or sensors in the widget inspector.",
        }

    units = str(getattr(global_location, "units", "imperial") or "imperial")
    # Only query bridges actually referenced by this widget
    needed_bids = {
        parse_hue_item_id(it.get("item_id", "") if isinstance(it, dict) else str(it))[0]
        for it in cfg_items
    }
    target_bridges = [b for b in bridges if getattr(b, "id", "") in needed_bids] or bridges
    indexed, errors = await _fetch_all_bridges_indexed(target_bridges, units=units)
    if not indexed and errors:
        return {"error": errors[0], "items": []}

    resolved: List[Dict[str, Any]] = []
    for raw_it in cfg_items:
        if isinstance(raw_it, dict):
            iid = str(raw_it.get("item_id") or "").strip()
            custom_lbl = str(raw_it.get("label") or "").strip()
            fallback_kind = str(raw_it.get("kind") or "light")
        else:
            iid = str(raw_it).strip()
            custom_lbl = ""
            fallback_kind = parse_hue_item_id(iid)[1] or "light"
        if not iid:
            continue
        found = indexed.get(iid)
        if found is not None:
            entry = dict(found)
            if custom_lbl:
                entry["label"] = custom_lbl
            resolved.append(entry)
        else:
            bid, kind, rid = parse_hue_item_id(iid)
            resolved.append(
                {
                    "item_id": iid,
                    "bridge_id": bid,
                    "kind": kind or fallback_kind,
                    "resource_type": kind or fallback_kind,
                    "resource_id": rid,
                    "label": custom_lbl or iid,
                    "is_on": False,
                    "value": "Offline",
                    "toggleable": False,
                    "unavailable": True,
                    "supports_brightness": False,
                    "supports_color": False,
                    "supports_color_temp": False,
                    "rgb_color": None,
                    "scenes": [],
                }
            )
    return {"items": resolved, "warnings": errors}


async def fetch_hue_states_batch(
    item_ids: List[str],
    *,
    global_hue: Optional[Any] = None,
    global_location: Optional[Any] = None,
) -> Dict[str, Dict[str, Any]]:
    """Fetch current normalized states for a list of composite Hue item_ids (used by Kiosk 15s sync)."""
    bridges = _enabled_bridges(global_hue)
    if not bridges or not item_ids:
        return {}
    needed_bids = {parse_hue_item_id(iid)[0] for iid in item_ids}
    target_bridges = [b for b in bridges if getattr(b, "id", "") in needed_bids]
    if not target_bridges:
        return {}
    units = str(getattr(global_location, "units", "imperial") or "imperial")
    indexed, _ = await _fetch_all_bridges_indexed(target_bridges, units=units)
    return {iid: indexed[iid] for iid in item_ids if iid in indexed}


async def fetch_hue_item_detail(
    item_id: str,
    *,
    global_hue: Optional[Any] = None,
    global_location: Optional[Any] = None,
) -> Optional[Dict[str, Any]]:
    """Fetch full detail for one Hue control, including all scenes and member lights if room/zone/master."""
    bid, kind, _rid = parse_hue_item_id(item_id)
    bridge = _find_bridge(global_hue, bid)
    if bridge is None:
        return None
    units = str(getattr(global_location, "units", "imperial") or "imperial")
    indexed, _ = await _fetch_all_bridges_indexed([bridge], units=units)
    item = indexed.get(item_id)
    if item is None:
        return None
    detail = dict(item)
    member_lights: List[Dict[str, Any]] = []
    if kind in ("room", "zone"):
        for lid in (item.get("member_light_ids") or []):
            child = indexed.get(f"{bid}:light:{lid}") or indexed.get(f"{bid}:plug:{lid}")
            if child:
                member_lights.append(child)
    elif kind == "master":
        for cand in indexed.values():
            if cand.get("bridge_id") == bid and cand.get("kind") in ("light", "plug"):
                member_lights.append(cand)
    member_lights.sort(key=lambda x: str(x.get("label", "")).lower())
    detail["member_lights"] = member_lights
    return detail


async def control_hue_resource(
    item_id: str,
    payload: Dict[str, Any],
    *,
    global_hue: Optional[Any] = None,
    global_location: Optional[Any] = None,
) -> Tuple[bool, Optional[Dict[str, Any]]]:
    """Execute a CLIP v2 control command (toggle, brightness, color temp, RGB, or scene recall)."""
    bid, kind, rid = parse_hue_item_id(item_id)
    if not bid or not kind or not rid:
        return False, None
    bridge = _find_bridge(global_hue, bid)
    if bridge is None:
        return False, None

    host = normalize_bridge_ip(getattr(bridge, "ip", ""))
    app_key = (getattr(bridge, "app_key", "") or "").strip()
    headers = {"hue-application-key": app_key, "Content-Type": "application/json"}
    action = str(payload.get("action") or "toggle").strip().lower()

    try:
        async with httpx.AsyncClient(verify=False, timeout=6.0) as client:
            # Explicit scene activation (either standalone scene tile or inline room/zone scene pill)
            if action == "activate_scene" or kind == "scene":
                target_scene_id = str(payload.get("scene_id") or (rid if kind == "scene" else "")).strip()
                if not target_scene_id:
                    return False, None
                resp = await client.put(
                    f"https://{host}/clip/v2/resource/scene/{target_scene_id}",
                    headers=headers,
                    json={"recall": {"action": "active"}},
                )
                if resp.status_code not in (200, 207):
                    return False, None
                # Refresh item state so room/zone reflects active scene & brightness
                states = await fetch_hue_states_batch([item_id], global_hue=global_hue, global_location=global_location)
                return True, states.get(item_id)

            # Non-controllable sensors cannot be toggled
            if kind in ("motion", "temperature", "light_level", "contact", "battery"):
                return False, None

            rtype = "grouped_light" if kind in ("master", "room", "zone") else "light"
            url = f"https://{host}/clip/v2/resource/{rtype}/{rid}"
            put_body: Dict[str, Any] = {}

            if action == "toggle":
                cur_resp = await client.get(url, headers=headers)
                if cur_resp.status_code != 200:
                    return False, None
                cur_data = ((cur_resp.json() or {}).get("data") or [{}])[0]
                cur_on = bool((cur_data.get("on") or {}).get("on", False))
                put_body = {"on": {"on": not cur_on}}
            elif action == "set_on":
                put_body = {"on": {"on": bool(payload.get("on", True))}}
            elif action == "set_brightness":
                pct = max(0, min(100, int(payload.get("brightness_pct", 0))))
                if pct <= 0:
                    put_body = {"on": {"on": False}}
                else:
                    put_body = {"on": {"on": True}, "dimming": {"brightness": float(pct)}}
            elif action == "set_color_temp":
                kelvin = int(payload.get("color_temp_kelvin", 2900))
                mirek = kelvin_to_mirek(kelvin)
                put_body = {"on": {"on": True}, "color_temperature": {"mirek": mirek}}
            elif action == "set_rgb":
                rgb = payload.get("rgb_color")
                if not isinstance(rgb, list) or len(rgb) != 3:
                    return False, None
                x, y = rgb_to_xy(int(rgb[0]), int(rgb[1]), int(rgb[2]))
                put_body = {"on": {"on": True}, "color": {"xy": {"x": x, "y": y}}}
            else:
                return False, None

            resp = await client.put(url, headers=headers, json=put_body)
            if resp.status_code not in (200, 207):
                return False, None

            # Give the bridge a brief moment to settle grouped_light aggregation before reading back
            await asyncio.sleep(0.12 if rtype == "grouped_light" else 0.05)
            states = await fetch_hue_states_batch([item_id], global_hue=global_hue, global_location=global_location)
            return True, states.get(item_id)
    except Exception:
        return False, None
