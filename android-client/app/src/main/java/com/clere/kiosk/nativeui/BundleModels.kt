package com.clere.kiosk.nativeui

import org.json.JSONArray
import org.json.JSONObject

data class WidgetRectPct(
    val x: Float,
    val y: Float,
    val w: Float,
    val h: Float,
)

data class WidgetStyle(
    val cardStyle: String = "glass",
    val accentColor: String = "",
    val textColor: String = "",
    val cardTint: String = "neutral",
    val tintOpacity: Float = 0.42f,
    val fontScale: Float = 1.0f,
    val hideHeader: Boolean = false,
    val borderless: Boolean = false,
)

data class NativeWidget(
    val id: String,
    val type: String,
    val title: String,
    val zIndex: Int,
    val rect: WidgetRectPct,
    val style: WidgetStyle,
    val settings: JSONObject,
    val data: JSONObject,
)

data class PageBg(
    val kind: String = "none",
    val opacity: Float = 1.0f,
    val brightness: Float = 1.0f,
    val blurPx: Int = 0,
    val fit: String = "cover",
    val caption: String = "",
    val videoId: String = "",
    val videoPath: String = "",
    val posterPath: String = "",
    val imageDataUri: String = "",
)

data class StatusBarCfg(
    val enabled: Boolean = false,
    val position: String = "top",
    val style: String = "bar",
    val backdrop: String = "glass",
    val accentColor: String = "",
    val cardTint: String = "neutral",
    val tintOpacity: Float = 0.42f,
    val textColor: String = "",
    val showBattery: Boolean = true,
    val showWifi: Boolean = true,
    val showPage: Boolean = true,
    val showClock: Boolean = true,
    val use24h: Boolean = false,
)

data class NativePage(
    val id: String,
    val name: String,
    val theme: String,
    val statusBar: StatusBarCfg,
    val background: PageBg,
    val widgets: List<NativeWidget>,
)

data class DisplayCfg(
    val width: Int = 2000,
    val height: Int = 1200,
    val theme: String = "ambient_dark",
    val paddingPx: Int = 14,
    val gapPx: Int = 10,
    val refreshSeconds: Int = 60,
    val idleReturnSeconds: Int = 180,
    val deviceId: String = "",
    val deviceName: String = "",
)

data class KioskBundle(
    val schemaVersion: Int,
    val configVer: String,
    val generatedAt: String,
    val timezone: String,
    val activePageId: String,
    val locationName: String,
    val units: String,
    val display: DisplayCfg,
    val pages: List<NativePage>,
)

object BundleParser {
    fun parse(rawJson: String): KioskBundle {
        val root = JSONObject(rawJson)
        val dispObj = root.optJSONObject("display") ?: JSONObject()
        val locObj = root.optJSONObject("location") ?: JSONObject()

        val display = DisplayCfg(
            width = dispObj.optInt("width", 2000),
            height = dispObj.optInt("height", 1200),
            theme = dispObj.optString("theme", "ambient_dark").ifBlank { "ambient_dark" },
            paddingPx = dispObj.optInt("padding_px", 14),
            gapPx = dispObj.optInt("gap_px", 10),
            refreshSeconds = dispObj.optInt("refresh_seconds", 60).coerceAtLeast(15),
            idleReturnSeconds = dispObj.optInt("idle_return_seconds", 180).coerceAtLeast(0),
            deviceId = dispObj.optString("device_id", ""),
            deviceName = dispObj.optString("device_name", ""),
        )

        val pagesArr = root.optJSONArray("pages") ?: JSONArray()
        val pages = buildList {
            for (i in 0 until pagesArr.length()) {
                val pObj = pagesArr.optJSONObject(i) ?: continue
                add(parsePage(pObj))
            }
        }

        return KioskBundle(
            schemaVersion = root.optInt("schema_version", 2),
            configVer = root.optString("config_ver", ""),
            generatedAt = root.optString("generated_at", ""),
            timezone = root.optString("timezone", "America/New_York").ifBlank { "America/New_York" },
            activePageId = root.optString("active_page_id", pages.firstOrNull()?.id ?: ""),
            locationName = locObj.optString("name", ""),
            units = locObj.optString("units", "imperial"),
            display = display,
            pages = pages,
        )
    }

    private fun parsePage(obj: JSONObject): NativePage {
        val sbObj = obj.optJSONObject("status_bar") ?: JSONObject()
        val bgObj = obj.optJSONObject("background") ?: JSONObject()
        val wArr = obj.optJSONArray("widgets") ?: JSONArray()

        val widgets = buildList {
            for (i in 0 until wArr.length()) {
                val wObj = wArr.optJSONObject(i) ?: continue
                add(parseWidget(wObj))
            }
        }.sortedBy { it.zIndex }

        return NativePage(
            id = obj.optString("id", ""),
            name = obj.optString("name", "Page"),
            theme = obj.optString("theme", ""),
            statusBar = StatusBarCfg(
                enabled = sbObj.optBoolean("enabled", false),
                position = sbObj.optString("position", "top"),
                style = sbObj.optString("style", "bar"),
                backdrop = sbObj.optString("backdrop", "glass"),
                accentColor = sbObj.optString("accent_color", ""),
                cardTint = sbObj.optString("card_tint", "neutral"),
                tintOpacity = sbObj.optDouble("tint_opacity", 0.42).toFloat().coerceIn(0.05f, 1.0f),
                textColor = sbObj.optString("text_color", ""),
                showBattery = sbObj.optBoolean("show_battery", true),
                showWifi = sbObj.optBoolean("show_wifi", true),
                showPage = sbObj.optBoolean("show_page", true),
                showClock = sbObj.optBoolean("show_clock", true),
                use24h = sbObj.optBoolean("use_24h", false),
            ),
            background = PageBg(
                kind = bgObj.optString("kind", "none"),
                opacity = bgObj.optDouble("opacity", 1.0).toFloat().coerceIn(0.05f, 1.0f),
                brightness = bgObj.optDouble("brightness", 1.0).toFloat().coerceIn(0.4f, 1.8f),
                blurPx = bgObj.optInt("blur_px", 0).coerceIn(0, 24),
                fit = bgObj.optString("fit", "cover"),
                caption = bgObj.optString("caption", ""),
                videoId = bgObj.optString("video_id", ""),
                videoPath = bgObj.optString("video_path", ""),
                posterPath = bgObj.optString("poster_path", ""),
                imageDataUri = bgObj.optString("image_data_uri", ""),
            ),
            widgets = widgets,
        )
    }

    private fun parseWidget(obj: JSONObject): NativeWidget {
        val rObj = obj.optJSONObject("rect_pct") ?: JSONObject()
        val sObj = obj.optJSONObject("style") ?: JSONObject()
        return NativeWidget(
            id = obj.optString("id", ""),
            type = obj.optString("type", ""),
            title = obj.optString("title", ""),
            zIndex = obj.optInt("z_index", 0),
            rect = WidgetRectPct(
                x = rObj.optDouble("x", 0.0).toFloat().coerceIn(0f, 100f),
                y = rObj.optDouble("y", 0.0).toFloat().coerceIn(0f, 100f),
                w = rObj.optDouble("w", 25.0).toFloat().coerceIn(1f, 100f),
                h = rObj.optDouble("h", 25.0).toFloat().coerceIn(1f, 100f),
            ),
            style = WidgetStyle(
                cardStyle = sObj.optString("card_style", "glass"),
                accentColor = sObj.optString("accent_color", ""),
                textColor = sObj.optString("text_color", ""),
                cardTint = sObj.optString("card_tint", "neutral"),
                tintOpacity = sObj.optDouble("tint_opacity", 0.42).toFloat().coerceIn(0.05f, 1.0f),
                fontScale = sObj.optDouble("font_scale", 1.0).toFloat().coerceIn(0.6f, 2.0f),
                hideHeader = sObj.optBoolean("hide_header", false),
                borderless = sObj.optBoolean("borderless", false),
            ),
            settings = obj.optJSONObject("settings") ?: JSONObject(),
            data = obj.optJSONObject("data") ?: JSONObject(),
        )
    }
}
