package com.clere.kiosk.nativeui

import android.graphics.Bitmap
import android.graphics.Canvas as AndroidCanvas
import android.graphics.LinearGradient
import android.graphics.Paint as AndroidPaint
import android.graphics.Shader
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.clere.kiosk.nativeui.widgets.ClockWidgetContent
import com.clere.kiosk.nativeui.widgets.DateWidgetContent
import com.clere.kiosk.nativeui.widgets.MiniCalendarWidgetContent
import com.clere.kiosk.nativeui.widgets.PhilipsHueWidgetContent
import com.clere.kiosk.nativeui.widgets.SunMoonAqiWidgetContent
import com.clere.kiosk.nativeui.widgets.WeatherWidgetContent
import com.github.takahirom.roborazzi.captureRoboImage
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

@RunWith(AndroidJUnit4::class)
@GraphicsMode(GraphicsMode.Mode.NATIVE)
@Config(sdk = [34], qualifiers = "w1333dp-h784dp-mdpi")
class ThemeParityScreenshotTest {

    @get:Rule
    val composeRule = createComposeRule()

    private fun w(id: String, type: String, title: String, settings: JSONObject = JSONObject(), data: JSONObject = JSONObject()) =
        NativeWidget(
            id = id,
            type = type,
            title = title,
            zIndex = 0,
            rect = WidgetRectPct(0f, 0f, 1f, 1f),
            style = WidgetStyle(hideHeader = false),
            settings = settings,
            data = data,
        )

    private fun captureTheme(themeId: String) {
        val dateW = w("w-date", "date", "Date", settings = JSONObject().put("style", "stacked"))
        val flipW = w("w-flip", "clock", "Clock", settings = JSONObject().put("style", "split_flap").put("use_24h", false))
        val wxW = w("w-wx", "weather", "Weather", data = JSONObject().apply {
            put("location", "State College, PA")
            put("temp", 37)
            put("unit_sym", "°F")
            put("condition", "Overcast")
            put("feels_like", 32)
            put("humidity", 89)
            put("wind", 3)
            put("wind_sym", "mph")
            put("daily", JSONArray().apply {
                put(JSONObject().put("day", "Today").put("high", 40).put("low", 34).put("precip", 37).put("condition", "Cloudy"))
                put(JSONObject().put("day", "Wed").put("high", 40).put("low", 32).put("precip", 41).put("condition", "Cloudy"))
                put(JSONObject().put("day", "Thu").put("high", 41).put("low", 30).put("precip", 0).put("condition", "Cloudy"))
                put(JSONObject().put("day", "Fri").put("high", 42).put("low", 28).put("precip", 16).put("condition", "Cloudy"))
            })
        })
        val skyW = w("w-sky", "sun_moon_aqi", "Sky & Air", data = JSONObject().apply {
            put("sunrise", "6:45 AM"); put("sunset", "5:15 PM")
            put("us_aqi", 28); put("aqi_label", "Good"); put("uv_max", 3.0)
            put("moon", JSONObject().put("name", "Waning Gibbous").put("illumination", 67))
        })
        val calW = w("w-cal", "mini_calendar", "Calendar")
        val hueW = w("w-hue", "philips_hue", "Lights", data = JSONObject().put("items", JSONArray().apply {
            put(JSONObject().put("item_id", "h1").put("label", "Living Room").put("kind", "room").put("is_on", true).put("brightness_pct", 78).put("supports_brightness", true).put("rgb_color", JSONArray(listOf(245, 158, 11))))
            put(JSONObject().put("item_id", "h2").put("label", "Desk Lamp").put("kind", "light").put("is_on", true).put("brightness_pct", 60).put("supports_brightness", true).put("rgb_color", JSONArray(listOf(245, 158, 11))))
        }))

        composeRule.setContent {
            val palette = resolveClerePalette(themeId)
            Box(modifier = Modifier.fillMaxSize()) {
                ClereThemeBackdrop(palette = palette)
                Column(
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                    modifier = Modifier.fillMaxSize().padding(16.dp),
                ) {
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.weight(1f).fillMaxWidth()) {
                        ClereCard(dateW.style, palette, Modifier.weight(2f).fillMaxHeight(), title = "Date") {
                            DateWidgetContent(dateW, "America/New_York", palette)
                        }
                        ClereCard(flipW.style, palette, Modifier.weight(4f).fillMaxHeight(), title = "Clock") {
                            ClockWidgetContent(flipW, "America/New_York", palette)
                        }
                        ClereCard(wxW.style, palette, Modifier.weight(6f).fillMaxHeight(), title = "Weather") {
                            WeatherWidgetContent(wxW, palette)
                        }
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.weight(1f).fillMaxWidth()) {
                        ClereCard(skyW.style, palette, Modifier.weight(4f).fillMaxHeight(), title = "Sky & Air") {
                            SunMoonAqiWidgetContent(skyW, palette)
                        }
                        ClereCard(calW.style, palette, Modifier.weight(4f).fillMaxHeight(), title = "Calendar") {
                            MiniCalendarWidgetContent(calW, palette)
                        }
                        ClereCard(hueW.style, palette, Modifier.weight(4f).fillMaxHeight(), contentPadding = 10.dp, title = "Lights") {
                            PhilipsHueWidgetContent(hueW, palette)
                        }
                    }
                }
            }
        }
        composeRule.onRoot().captureRoboImage("build/outputs/roborazzi/theme_$themeId.png")
    }

    @Test fun themeAmbientDark() = captureTheme("ambient_dark")
    @Test fun themeGlassLight() = captureTheme("glass_light")
    @Test fun themeMcmLight() = captureTheme("mcm_light")
    @Test fun themeMcmDark() = captureTheme("mcm_dark")
    @Test fun themeAntiqueOs() = captureTheme("antique_os")
    @Test fun themeOrchardOs() = captureTheme("orchard_os")

    @Test
    fun widgetStyleVariations() {
        val variants = listOf(
            "Glass" to WidgetStyle(cardStyle = "glass"),
            "Solid" to WidgetStyle(cardStyle = "solid"),
            "Scrim" to WidgetStyle(cardStyle = "scrim"),
            "Transparent" to WidgetStyle(cardStyle = "transparent", borderless = true),
            "Inverted" to WidgetStyle(cardStyle = "inverted"),
            "Tinted" to WidgetStyle(cardStyle = "glass", cardTint = "tinted", accentColor = "#7C3AED", tintOpacity = 0.50f),
            "Gradient" to WidgetStyle(cardStyle = "glass", cardTint = "gradient", accentColor = "#0EA5E9", tintOpacity = 0.55f),
            "Custom Text" to WidgetStyle(cardStyle = "glass", textColor = "#FBBF24", borderless = true),
        )
        composeRule.setContent {
            val palette = resolveClerePalette("ambient_dark")
            Box(modifier = Modifier.fillMaxSize()) {
                ClereThemeBackdrop(palette = palette)
                Column(verticalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.fillMaxSize().padding(16.dp)) {
                    variants.chunked(4).forEach { rowItems ->
                        Row(horizontalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.weight(1f).fillMaxWidth()) {
                            rowItems.forEach { (lbl, st) ->
                                val wPal = resolveWidgetPalette(palette, st)
                                val dw = NativeWidget("w-$lbl", "date", lbl, 0, WidgetRectPct(0f, 0f, 1f, 1f), st, JSONObject().put("style", "stacked"), JSONObject())
                                ClereCard(st, palette, Modifier.weight(1f).fillMaxHeight(), title = lbl) {
                                    DateWidgetContent(dw, "America/New_York", wPal)
                                }
                            }
                        }
                    }
                }
            }
        }
        composeRule.onRoot().captureRoboImage("build/outputs/roborazzi/widget_style_variations.png")
    }

    @Test
    fun widgetStyleVariationsOsThemes() {
        val antiqueEras = listOf(
            "Aero Glass (Vista/7)" to WidgetStyle(cardStyle = "glass"),
            "98 Solid (Win 98)" to WidgetStyle(cardStyle = "solid"),
            "Acrylic (Win 10)" to WidgetStyle(cardStyle = "scrim"),
            "Gadget (Floating)" to WidgetStyle(cardStyle = "transparent", borderless = true),
        )
        val orchardEras = listOf(
            "Aqua Glass (OS X)" to WidgetStyle(cardStyle = "glass"),
            "Platinum (OS 9)" to WidgetStyle(cardStyle = "solid"),
            "Vibrancy (Dark)" to WidgetStyle(cardStyle = "scrim"),
            "Widget (Floating)" to WidgetStyle(cardStyle = "transparent", borderless = true),
        )
        composeRule.setContent {
            Column(modifier = Modifier.fillMaxSize()) {
                listOf("antique_os" to antiqueEras, "orchard_os" to orchardEras).forEach { (tid, eras) ->
                    val palette = resolveClerePalette(tid)
                    Box(modifier = Modifier.weight(1f).fillMaxWidth()) {
                        ClereThemeBackdrop(palette = palette)
                        Row(
                            horizontalArrangement = Arrangement.spacedBy(12.dp),
                            modifier = Modifier.fillMaxSize().padding(14.dp),
                        ) {
                            eras.forEach { (lbl, st) ->
                                val wPal = resolveWidgetPalette(palette, st)
                                val dw = NativeWidget("w-$tid-$lbl", "date", lbl, 0, WidgetRectPct(0f, 0f, 1f, 1f), st, JSONObject().put("style", "stacked"), JSONObject())
                                ClereCard(st, palette, Modifier.weight(1f).fillMaxHeight(), title = lbl) {
                                    DateWidgetContent(dw, "America/New_York", wPal)
                                }
                            }
                        }
                    }
                }
            }
        }
        composeRule.onRoot().captureRoboImage("build/outputs/roborazzi/widget_variations_os_themes.png")
    }

    @Test
    fun liquidGlassRefractionOverBackground() {
        // Generate a crisp vivid diagonal-ribbon & glowing-orb wallpaper bitmap so optical refraction/skew is unmistakably visible
        val bmp = Bitmap.createBitmap(1333, 784, Bitmap.Config.ARGB_8888)
        val c = AndroidCanvas(bmp)
        val bgPaint = AndroidPaint(AndroidPaint.ANTI_ALIAS_FLAG).apply {
            shader = LinearGradient(
                0f, 0f, 1333f, 784f,
                intArrayOf(0xFF0F172A.toInt(), 0xFF1E1B4B.toInt(), 0xFF311042.toInt(), 0xFF0C2438.toInt()),
                floatArrayOf(0f, 0.35f, 0.7f, 1f),
                Shader.TileMode.CLAMP,
            )
        }
        c.drawRect(0f, 0f, 1333f, 784f, bgPaint)
        val orbPaint = AndroidPaint(AndroidPaint.ANTI_ALIAS_FLAG)
        orbPaint.color = 0xCCFF6B35.toInt(); c.drawCircle(290f, 220f, 190f, orbPaint)
        orbPaint.color = 0xCC38BDF8.toInt(); c.drawCircle(680f, 440f, 230f, orbPaint)
        orbPaint.color = 0xCCA855F7.toInt(); c.drawCircle(1060f, 250f, 210f, orbPaint)
        orbPaint.color = 0xCC10B981.toInt(); c.drawCircle(960f, 620f, 180f, orbPaint)
        // High-contrast diagonal grid lines to prove optical lens magnification & edge skew
        val linePaint = AndroidPaint(AndroidPaint.ANTI_ALIAS_FLAG).apply {
            color = 0x88FFFFFF.toInt()
            strokeWidth = 6f
        }
        for (i in -8..20) {
            c.drawLine(i * 95f, 0f, i * 95f + 380f, 784f, linePaint)
        }

        val r1 = WidgetRectPct(3f, 6f, 45f, 41f)
        val r2 = WidgetRectPct(52f, 6f, 45f, 41f)
        val r3 = WidgetRectPct(3f, 53f, 45f, 41f)
        val r4 = WidgetRectPct(52f, 53f, 45f, 41f)

        composeRule.setContent {
            val darkPal = resolveClerePalette("ambient_dark")
            val lightPal = resolveClerePalette("glass_light")
            CompositionLocalProvider(LocalBackdropBitmap provides bmp) {
                Box(modifier = Modifier.fillMaxSize()) {
                    Image(
                        bitmap = bmp.asImageBitmap(),
                        contentDescription = null,
                        contentScale = ContentScale.Crop,
                        modifier = Modifier.fillMaxSize(),
                    )
                    Column(
                        verticalArrangement = Arrangement.spacedBy(24.dp),
                        modifier = Modifier.fillMaxSize().padding(36.dp),
                    ) {
                        Row(horizontalArrangement = Arrangement.spacedBy(24.dp), modifier = Modifier.weight(1f).fillMaxWidth()) {
                            CompositionLocalProvider(LocalWidgetRectPct provides r1) {
                                val dw = w("w-d1", "date", "Date", settings = JSONObject().put("style", "stacked"))
                                ClereCard(dw.style, darkPal, Modifier.weight(1f).fillMaxHeight()) {
                                    DateWidgetContent(dw, "America/New_York", darkPal)
                                }
                            }
                            CompositionLocalProvider(LocalWidgetRectPct provides r2) {
                                val cw = w("w-c1", "clock", "Clock", settings = JSONObject().put("style", "split_flap"))
                                ClereCard(cw.style, darkPal, Modifier.weight(1f).fillMaxHeight()) {
                                    ClockWidgetContent(cw, "America/New_York", darkPal)
                                }
                            }
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(24.dp), modifier = Modifier.weight(1f).fillMaxWidth()) {
                            CompositionLocalProvider(LocalWidgetRectPct provides r3) {
                                val dw = w("w-d2", "date", "Date", settings = JSONObject().put("style", "stacked"))
                                ClereCard(dw.style, lightPal, Modifier.weight(1f).fillMaxHeight()) {
                                    DateWidgetContent(dw, "America/New_York", lightPal)
                                }
                            }
                            CompositionLocalProvider(LocalWidgetRectPct provides r4) {
                                val calW = w("w-cal", "mini_calendar", "Calendar")
                                ClereCard(calW.style, lightPal, Modifier.weight(1f).fillMaxHeight()) {
                                    MiniCalendarWidgetContent(calW, lightPal)
                                }
                            }
                        }
                    }
                }
            }
        }
        composeRule.onRoot().captureRoboImage("build/outputs/roborazzi/molten_silica_liquid_glass.png")
    }

    @Test
    @Config(qualifiers = "w1000dp-h580dp-mdpi")
    fun render_status_bar_styles() {
        // High-contrast striped/orb backdrop to prove Liquid Glass refraction on status bars too
        val bmp = android.graphics.Bitmap.createBitmap(1000, 580, android.graphics.Bitmap.Config.ARGB_8888)
        val c = android.graphics.Canvas(bmp)
        val p = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG)
        c.drawColor(android.graphics.Color.rgb(16, 28, 52))
        p.color = android.graphics.Color.argb(180, 0, 210, 255)
        c.drawCircle(240f, 40f, 180f, p)
        p.color = android.graphics.Color.argb(180, 255, 80, 180)
        c.drawCircle(760f, 60f, 190f, p)
        p.color = android.graphics.Color.argb(140, 255, 255, 255)
        p.strokeWidth = 6f
        for (i in -600..1600 step 42) {
            c.drawLine(i.toFloat(), 0f, (i + 580).toFloat(), 580f, p)
        }

        composeRule.setContent {
            val darkPal = resolveClerePalette("ambient_dark")
            val lightPal = resolveClerePalette("glass_light")
            val mcmLight = resolveClerePalette("mcm_light")
            val antique = resolveClerePalette("antique_os")
            val orchard = resolveClerePalette("orchard_os")
            CompositionLocalProvider(LocalBackdropBitmap provides bmp) {
                Box(modifier = Modifier.fillMaxSize()) {
                    Image(
                        bitmap = bmp.asImageBitmap(),
                        contentDescription = null,
                        contentScale = ContentScale.Crop,
                        modifier = Modifier.fillMaxSize(),
                    )
                    Column(
                        modifier = Modifier.fillMaxSize(),
                        verticalArrangement = Arrangement.spacedBy(14.dp),
                    ) {
                        // 1. Molten Silica Dark — Full-width Liquid Glass bar
                        NativeStatusBar(
                            cfg = StatusBarCfg(enabled = true, style = "bar", backdrop = "glass", showClock = true, showPage = true, showBattery = true),
                            pageName = "Molten Silica Dark · Bar",
                            pageIndex = 0, pageCount = 7, timezone = "America/New_York", palette = darkPal, isBottom = false,
                        )
                        // 2. Molten Silica Light — Centered Liquid Glass pill
                        NativeStatusBar(
                            cfg = StatusBarCfg(enabled = true, style = "pill", backdrop = "glass", showClock = true, showPage = true, showBattery = true),
                            pageName = "Molten Silica Light · Pill",
                            pageIndex = 1, pageCount = 7, timezone = "America/New_York", palette = lightPal, isBottom = false,
                        )
                        // 3. Mid-Century Modern Light — Full-width bar
                        NativeStatusBar(
                            cfg = StatusBarCfg(enabled = true, style = "bar", backdrop = "solid", showClock = true, showPage = true, showBattery = true),
                            pageName = "MCM Light · Solid Bar",
                            pageIndex = 2, pageCount = 7, timezone = "America/New_York", palette = mcmLight, isBottom = false,
                        )
                        // 4. Antique OS — 98 Solid 3D Bevel bar
                        NativeStatusBar(
                            cfg = StatusBarCfg(enabled = true, style = "bar", backdrop = "solid", showClock = true, showPage = true, showBattery = true),
                            pageName = "Antique OS · 98 Solid",
                            pageIndex = 3, pageCount = 7, timezone = "America/New_York", palette = antique, isBottom = false,
                        )
                        // 5. Antique OS — Aero Glass glossy pill
                        NativeStatusBar(
                            cfg = StatusBarCfg(enabled = true, style = "pill", backdrop = "glass", showClock = true, showPage = true, showBattery = true),
                            pageName = "Antique OS · Aero Glass",
                            pageIndex = 4, pageCount = 7, timezone = "America/New_York", palette = antique, isBottom = false,
                        )
                        // 6. Orchard OS — OS 9 Platinum Pinstripes bar
                        NativeStatusBar(
                            cfg = StatusBarCfg(enabled = true, style = "bar", backdrop = "solid", showClock = true, showPage = true, showBattery = true),
                            pageName = "Orchard OS · Platinum",
                            pageIndex = 5, pageCount = 7, timezone = "America/New_York", palette = orchard, isBottom = false,
                        )
                        // 7. Orchard OS — Aqua Glass pill
                        NativeStatusBar(
                            cfg = StatusBarCfg(enabled = true, style = "pill", backdrop = "glass", showClock = true, showPage = true, showBattery = true),
                            pageName = "Orchard OS · Aqua Glass",
                            pageIndex = 6, pageCount = 7, timezone = "America/New_York", palette = orchard, isBottom = false,
                        )
                        // 8. Orchard OS — Dark Vibrancy pill
                        NativeStatusBar(
                            cfg = StatusBarCfg(enabled = true, style = "pill", backdrop = "scrim", showClock = true, showPage = true, showBattery = true),
                            pageName = "Orchard OS · Vibrancy",
                            pageIndex = 2, pageCount = 7, timezone = "America/New_York", palette = orchard, isBottom = false,
                        )
                    }
                }
            }
        }
        composeRule.onRoot().captureRoboImage("build/outputs/roborazzi/status_bar_styles.png")
    }
}
