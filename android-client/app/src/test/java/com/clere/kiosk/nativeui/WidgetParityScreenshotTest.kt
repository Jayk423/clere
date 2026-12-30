package com.clere.kiosk.nativeui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onRoot
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import com.clere.kiosk.nativeui.widgets.ArticleDetailModal
import com.clere.kiosk.nativeui.widgets.ClockWidgetContent
import com.clere.kiosk.nativeui.widgets.CountdownWidgetContent
import com.clere.kiosk.nativeui.widgets.DateWidgetContent
import com.clere.kiosk.nativeui.widgets.FeedsWidgetContent
import com.clere.kiosk.nativeui.widgets.HomeAssistantWidgetContent
import com.clere.kiosk.nativeui.widgets.HourlyWeatherWidgetContent
import com.clere.kiosk.nativeui.widgets.LauncherWidgetContent
import com.clere.kiosk.nativeui.widgets.LocalEventsWidgetContent
import com.clere.kiosk.nativeui.widgets.MiniCalendarWidgetContent
import com.clere.kiosk.nativeui.widgets.PhilipsHueWidgetContent
import com.clere.kiosk.nativeui.widgets.SkyDetailModal
import com.clere.kiosk.nativeui.widgets.StocksWidgetContent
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
class WidgetParityScreenshotTest {

    @get:Rule
    val composeRule = createComposeRule()

    private fun outPath(name: String) = "build/outputs/roborazzi/$name.png"

    private fun w(
        id: String,
        type: String,
        title: String = "",
        settings: JSONObject = JSONObject(),
        data: JSONObject = JSONObject(),
        hideHeader: Boolean = true,
    ) = NativeWidget(
        id = id,
        type = type,
        title = title,
        zIndex = 0,
        rect = WidgetRectPct(0f, 0f, 1f, 1f),
        style = WidgetStyle(hideHeader = hideHeader),
        settings = settings,
        data = data,
    )

    @Composable
    private fun ParityCanvas(content: @Composable (ClerePalette) -> Unit) {
        val palette = resolveClerePalette("molten_silica")
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(Brush.verticalGradient(listOf(Color(0xFF0A0F1F), Color(0xFF0D1628))))
                .padding(16.dp)
        ) {
            content(palette)
        }
    }

    @Test
    fun renderClockAndDate() {
        val dateW = w("w-date", "date", settings = JSONObject().put("style", "stacked"))
        val flipW = w("w-flip", "clock", settings = JSONObject().put("style", "split_flap").put("use_24h", false))
        val analogW = w("w-analog", "clock", settings = JSONObject().put("style", "swiss_railway"))
        val barW = w("w-bar", "clock", settings = JSONObject().put("style", "bar").put("use_24h", false))

        composeRule.setContent {
            ParityCanvas { palette ->
                Column(verticalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.fillMaxSize()) {
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.weight(2f).fillMaxWidth()) {
                        ClereCard(dateW.style, palette, Modifier.weight(2f).fillMaxHeight()) {
                            DateWidgetContent(dateW, "America/New_York", palette)
                        }
                        ClereCard(flipW.style, palette, Modifier.weight(5f).fillMaxHeight()) {
                            ClockWidgetContent(flipW, "America/New_York", palette)
                        }
                        ClereCard(analogW.style, palette, Modifier.weight(5f).fillMaxHeight()) {
                            ClockWidgetContent(analogW, "America/New_York", palette)
                        }
                    }
                    ClereCard(barW.style, palette, Modifier.weight(1f).fillMaxWidth()) {
                        ClockWidgetContent(barW, "America/New_York", palette)
                    }
                }
            }
        }
        composeRule.onRoot().captureRoboImage(outPath("01_clock_date"))
    }

    @Test
    fun renderWeatherAndSky() {
        val wxData = JSONObject().apply {
            put("location", "State College, Pennsylvania, US")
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
        }
        val hrData = JSONObject().apply {
            put("peak_precip", 24)
            put("unit_sym", "°F")
            put("points", JSONArray().apply {
                put(JSONObject().put("label", "5p").put("temp", 37).put("precip", 10))
                put(JSONObject().put("label", "6p").put("temp", 37).put("precip", 12))
                put(JSONObject().put("label", "7p").put("temp", 36).put("precip", 19))
                put(JSONObject().put("label", "8p").put("temp", 36).put("precip", 22))
                put(JSONObject().put("label", "9p").put("temp", 35).put("precip", 24))
                put(JSONObject().put("label", "10p").put("temp", 35).put("precip", 20))
            })
        }
        val skyData = JSONObject().apply {
            put("sun", JSONObject().put("sunrise", "7:35 AM").put("sunset", "4:51 PM").put("solar_noon", "12:13 PM").put("daylight", "9h 16m").put("golden_hour", "4:06 - 4:51 PM").put("progress", 0.65).put("is_daylight", true))
            put("moon", JSONObject().put("name", "Waning Gibbous").put("illumination", 67).put("age_days", 20.5).put("days_to_full", 23.8).put("days_to_new", 9))
            put("air", JSONObject().put("us_aqi", 31).put("aqi_label", "Good").put("uv_max", 1.4).put("uv_now", 0).put("pm25", 5.2).put("pm10", 6.8).put("ozone", 67))
        }
        val cdData = JSONObject().apply {
            put("items", JSONArray().apply {
                put(JSONObject().put("label", "New Year's Day").put("date_str", "Jan 1, 2027").put("days_left", 3))
                put(JSONObject().put("label", "Jake's B-Day").put("date_str", "Jun 18, 2027").put("days_left", 171))
                put(JSONObject().put("label", "Kris's B-Day").put("date_str", "Sep 4, 2027").put("days_left", 249))
            })
        }
        val wxW = w("w-wx", "weather", data = wxData)
        val hrW = w("w-hr", "hourly_weather", data = hrData)
        val skyW = w("w-sky", "sun_moon_aqi", data = skyData)
        val calW = w("w-cal", "mini_calendar", data = JSONObject())
        val cdW = w("w-cd", "countdown", data = cdData)

        composeRule.setContent {
            ParityCanvas { palette ->
                Column(verticalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.fillMaxSize()) {
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.weight(1f).fillMaxWidth()) {
                        ClereCard(wxW.style, palette, Modifier.weight(1f).fillMaxHeight()) {
                            WeatherWidgetContent(wxW, palette)
                        }
                        ClereCard(hrW.style, palette, Modifier.weight(1f).fillMaxHeight()) {
                            HourlyWeatherWidgetContent(hrW, palette)
                        }
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.weight(1f).fillMaxWidth()) {
                        ClereCard(skyW.style, palette, Modifier.weight(1f).fillMaxHeight()) {
                            SunMoonAqiWidgetContent(skyW, palette)
                        }
                        ClereCard(calW.style, palette, Modifier.weight(1f).fillMaxHeight()) {
                            MiniCalendarWidgetContent(calW, palette)
                        }
                        ClereCard(cdW.style, palette, Modifier.weight(1f).fillMaxHeight()) {
                            CountdownWidgetContent(cdW, palette)
                        }
                    }
                }
            }
        }
        composeRule.onRoot().captureRoboImage(outPath("02_weather_sky"))
    }

    @Test
    fun renderStocksAndNews() {
        fun stk(sym: String, price: Double, pct: Double, hist: List<Double>) = w(
            "w-$sym", "stocks",
            data = JSONObject().put("show_sparkline", true).put("quotes", JSONArray().put(
                JSONObject().put("symbol", sym).put("price", price).put("pct", pct)
                    .put("history", JSONArray(hist))
            ))
        )
        val newsData = JSONObject().put("items", JSONArray().apply {
            put(JSONObject().put("source", "NPR TOPICS: NEWS").put("title", "Report says New Jersey organ transplant organization's practices put patients at risk").put("summary", "According to a new congressional report, an organ procurement organization in New Jersey and a hospital in New York have engaged in unethical practices."))
            put(JSONObject().put("source", "NPR TOPICS: NEWS").put("title", "Life goes on in Havana the day after").put("summary", "Casablanca, the neighborhood where the naval shipyard is located in Cuba, is a working-class fishing community."))
            put(JSONObject().put("source", "NPR TOPICS: NEWS").put("title", "Spacewalk to replace faulty pump on ISS successful").put("summary", "Astronauts Joshua Kutryk and Anil Menon have completed a spacewalk — their third in the last week."))
        })
        val spy = stk("SPY", 736.27, -0.31, listOf(738.0, 737.5, 737.8, 736.9, 736.27))
        val panw = stk("PANW", 507.71, 1.52, listOf(500.1, 502.4, 505.0, 506.2, 507.71))
        val nvda = stk("NVDA", 140.11, -1.23, listOf(142.0, 141.8, 141.1, 140.4, 140.11))
        val newsW = w("w-news", "feeds", data = newsData)

        composeRule.setContent {
            ParityCanvas { palette ->
                Column(verticalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.fillMaxSize()) {
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.weight(1f).fillMaxWidth()) {
                        ClereCard(spy.style, palette, Modifier.weight(1f).fillMaxHeight()) { StocksWidgetContent(spy, palette) }
                        ClereCard(panw.style, palette, Modifier.weight(1f).fillMaxHeight()) { StocksWidgetContent(panw, palette) }
                        ClereCard(nvda.style, palette, Modifier.weight(1f).fillMaxHeight()) { StocksWidgetContent(nvda, palette) }
                    }
                    ClereCard(newsW.style, palette, Modifier.weight(1.2f).fillMaxWidth()) {
                        FeedsWidgetContent(newsW, palette)
                    }
                }
            }
        }
        composeRule.onRoot().captureRoboImage(outPath("03_stocks_news"))
    }

    @Test
    fun renderLauncherAndEvents() {
        val evData = JSONObject().apply {
            put("location", "State College, Pennsylvania, US")
            put("source_summary", "Calendar/RSS")
            put("events", JSONArray().apply {
                put(JSONObject().put("title", "Winner Wonderland Drawings").put("date_label", "Today").put("time_label", "2 PM").put("venue", "Happy Valley Casino, State College").put("category", "Entertainment"))
                put(JSONObject().put("title", "Good Times Line Dancing — Beginner Lessons!").put("date_label", "Today").put("time_label", "6:30 PM").put("venue", "Pleasant Gap American Legion").put("category", "Beginner"))
                put(JSONObject().put("title", "Discovery Day, December 30").put("date_label", "Tomorrow").put("time_label", "10 AM").put("venue", "Schlow Library, 211 S. Allen St.").put("category", "Children Events"))
                put(JSONObject().put("title", "First Night State College").put("date_label", "Thu, Dec 31").put("time_label", "12 AM").put("venue", "DownTown State College").put("category", "Community Events"))
            })
        }
        val launchSettings = JSONObject().put("items", JSONArray().apply {
            put(JSONObject().put("label", "Home Controls").put("subtitle", "Lights, Climate & Rooms").put("url", "https://apps.home.lan/ha"))
            put(JSONObject().put("label", "Living Room").put("subtitle", "Lights & Media").put("url", "https://apps.home.lan/lr"))
            put(JSONObject().put("label", "Prep List").put("subtitle", "Turnover Checklist").put("url", "https://apps.home.lan/prep"))
            put(JSONObject().put("label", "Apps Hub").put("subtitle", "Home Web Apps").put("url", "https://apps.home.lan/"))
        })
        val evW = w("w-ev", "local_events", data = evData)
        val launchW = w("w-launch", "kiosk_launcher", settings = launchSettings)

        composeRule.setContent {
            ParityCanvas { palette ->
                Row(horizontalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.fillMaxSize()) {
                    ClereCard(evW.style, palette, Modifier.weight(7f).fillMaxHeight()) {
                        LocalEventsWidgetContent(evW, palette)
                    }
                    Column(modifier = Modifier.weight(5f).fillMaxHeight(), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                        ClereCard(launchW.style, palette, Modifier.weight(1f).fillMaxWidth()) {
                            LauncherWidgetContent(launchW, palette)
                        }
                        Spacer(modifier = Modifier.weight(1f))
                    }
                }
            }
        }
        composeRule.onRoot().captureRoboImage(outPath("04_launcher_events"))
    }

    @Test
    fun renderHueAndHa() {
        val hueData = JSONObject().put("items", JSONArray().apply {
            put(JSONObject().put("item_id", "h1").put("label", "Bedroom").put("kind", "room").put("is_on", false).put("brightness_pct", 0).put("supports_brightness", true))
            put(JSONObject().put("item_id", "h2").put("label", "Dining Room").put("kind", "room").put("is_on", true).put("brightness_pct", 18).put("supports_brightness", true).put("rgb_color", JSONArray(listOf(124, 58, 237))))
            put(JSONObject().put("item_id", "h3").put("label", "Living Room").put("kind", "room").put("is_on", true).put("brightness_pct", 55).put("supports_brightness", true).put("rgb_color", JSONArray(listOf(245, 158, 11))))
            put(JSONObject().put("item_id", "h4").put("label", "All Lights").put("kind", "master").put("is_on", true).put("brightness_pct", 88).put("supports_brightness", true).put("rgb_color", JSONArray(listOf(251, 191, 36))))
        })
        val haData = JSONObject().put("entities", JSONArray().apply {
            put(JSONObject().put("entity_id", "light.patio_ceiling").put("label", "Ceiling Lights").put("is_on", true).put("value", "33%").put("supports_brightness", true).put("brightness_pct", 33).put("rgb_color", JSONArray(listOf(245, 180, 90))))
            put(JSONObject().put("entity_id", "switch.wall_lights").put("label", "Wall Lights").put("is_on", true).put("value", "On").put("supports_brightness", false))
            put(JSONObject().put("entity_id", "fan.patio_fan").put("label", "Ceiling Fan").put("is_on", false).put("value", "Off").put("supports_percentage", true).put("percentage", 0))
        })
        val hueW = w("w-hue", "philips_hue", data = hueData)
        val haW = w("w-ha", "home_assistant", data = haData)

        composeRule.setContent {
            ParityCanvas { palette ->
                Column(verticalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.fillMaxSize()) {
                    ClereCard(hueW.style, palette, Modifier.weight(1f).fillMaxWidth(), contentPadding = 10.dp) {
                        PhilipsHueWidgetContent(hueW, palette)
                    }
                    ClereCard(haW.style, palette, Modifier.weight(1f).fillMaxWidth(), contentPadding = 10.dp) {
                        HomeAssistantWidgetContent(haW, palette)
                    }
                }
            }
        }
        composeRule.onRoot().captureRoboImage(outPath("05_hue_ha"))
    }

    @Test
    fun renderNativeModals() {
        val skyData = JSONObject().apply {
            put("title", "Sky & Air · State College, PA")
            put("sun", JSONObject().put("sunrise", "7:35 AM").put("sunset", "4:51 PM").put("solar_noon", "12:13 PM").put("daylight", "9h 16m").put("golden_hour", "4:06 - 4:51 PM").put("progress", 0.62).put("is_daylight", true))
            put("moon", JSONObject().put("name", "Waning Gibbous").put("illumination", 67).put("age_days", 20.5).put("days_to_full", 23.8).put("days_to_new", 9))
            put("air", JSONObject().put("us_aqi", 31).put("aqi_label", "Good").put("uv_max", 1.4).put("uv_now", 0).put("pm25", 5.2).put("pm10", 6.8).put("ozone", 67))
        }
        composeRule.setContent {
            ParityCanvas { _ ->
                SkyDetailModal(initialData = skyData, pageId = "", widgetId = "", repo = null, onDismiss = {})
            }
        }
        composeRule.onRoot().captureRoboImage(outPath("06_sky_modal"))
    }
}
