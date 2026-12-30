package com.clere.kiosk.nativeui.widgets

import android.graphics.Bitmap
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.clere.kiosk.nativeui.BundleRepository
import com.clere.kiosk.nativeui.NativePage
import com.clere.kiosk.nativeui.decodeDataUriBitmap
import com.clere.kiosk.nativeui.resolveClerePalette
import com.google.zxing.BarcodeFormat
import com.google.zxing.qrcode.QRCodeWriter
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.roundToInt
import kotlin.math.sin

@Composable
fun ClereNativeModalFrame(
    title: String,
    subtitle: String = "",
    onDismiss: () -> Unit,
    content: @Composable () -> Unit,
) {
    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(usePlatformDefaultWidth = false),
    ) {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(Color(0xBC020617))
                .clickable(onClick = onDismiss)
                .padding(24.dp),
            contentAlignment = Alignment.Center,
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth(0.86f)
                    .widthIn(max = 860.dp)
                    .clip(RoundedCornerShape(22.dp))
                    .background(Color(0xF70C1220))
                    .border(1.dp, Color(0x2EFFFFFF), RoundedCornerShape(22.dp))
                    .clickable(enabled = false) {}
            ) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 20.dp, vertical = 16.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f).padding(end = 12.dp)) {
                        Text(
                            text = title,
                            color = Color(0xFFF8FAFC),
                            fontSize = 19.sp,
                            fontWeight = FontWeight.ExtraBold,
                            maxLines = 2,
                            overflow = TextOverflow.Ellipsis,
                        )
                        if (subtitle.isNotBlank()) {
                            Text(
                                text = subtitle,
                                color = Color(0xFF94A3B8),
                                fontSize = 12.5.sp,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        }
                    }
                    Box(
                        modifier = Modifier
                            .clip(RoundedCornerShape(10.dp))
                            .background(Color(0x14FFFFFF))
                            .border(1.dp, Color(0x2EFFFFFF), RoundedCornerShape(10.dp))
                            .clickable(onClick = onDismiss)
                            .padding(horizontal = 14.dp, vertical = 7.dp),
                    ) {
                        Text("✕ Close", color = Color(0xFFF8FAFC), fontSize = 13.sp, fontWeight = FontWeight.Bold)
                    }
                }
                HorizontalDivider(color = Color(0x1FFFFFFF))
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .verticalScroll(rememberScrollState())
                        .padding(20.dp),
                    verticalArrangement = Arrangement.spacedBy(14.dp),
                ) {
                    content()
                }
            }
        }
    }
}

@Composable
fun NativeQrCodeBox(url: String, sizeDp: Int = 96) {
    val bmp = remember(url) {
        if (url.isBlank()) null
        else runCatching {
            val matrix = QRCodeWriter().encode(url, BarcodeFormat.QR_CODE, 256, 256)
            val w = matrix.width
            val h = matrix.height
            val pixels = IntArray(w * h)
            for (y in 0 until h) {
                val off = y * w
                for (x in 0 until w) {
                    pixels[off + x] = if (matrix.get(x, y)) 0xFF0F172A.toInt() else 0xFFFFFFFF.toInt()
                }
            }
            Bitmap.createBitmap(pixels, w, h, Bitmap.Config.ARGB_8888)
        }.getOrNull()
    }
    if (bmp != null) {
        Box(
            modifier = Modifier
                .size(sizeDp.dp)
                .clip(RoundedCornerShape(12.dp))
                .background(Color.White)
                .padding(6.dp),
            contentAlignment = Alignment.Center,
        ) {
            Image(
                bitmap = bmp.asImageBitmap(),
                contentDescription = "QR Code",
                modifier = Modifier.fillMaxSize(),
            )
        }
    }
}

@Composable
fun SkyDetailModal(
    initialData: JSONObject,
    pageId: String,
    widgetId: String,
    repo: BundleRepository?,
    onDismiss: () -> Unit,
) {
    var payload by remember { mutableStateOf(initialData) }
    LaunchedEffect(pageId, widgetId) {
        if (repo != null && pageId.isNotBlank() && widgetId.isNotBlank()) {
            repo.fetchInteract(pageId, widgetId)?.let { fetched ->
                if (fetched.optString("type") == "sky_detail") payload = fetched
            }
        }
    }

    val sun = payload.optJSONObject("sun") ?: payload
    val moon = payload.optJSONObject("moon") ?: JSONObject()
    val air = payload.optJSONObject("air") ?: payload
    val title = payload.optString("title", "Sky & Air Quality").ifBlank { "Sky & Air Quality" }

    val sunrise = sun.optString("sunrise", "—")
    val sunset = sun.optString("sunset", "—")
    val solarNoon = sun.optString("solar_noon", "—")
    val daylight = sun.optString("daylight", "—")
    val goldenHour = sun.optString("golden_hour", "—")
    val progress = sun.optDouble("progress", -1.0).toFloat()
    val isDaylight = sun.optBoolean("is_daylight", progress in 0f..1f)

    val moonName = moon.optString("name", "—")
    val moonPct = moon.optInt("illumination", moon.optInt("illumination_pct", 50))
    val moonAge = moon.opt("age_days")?.toString() ?: "—"
    val daysFull = moon.opt("days_to_full")?.toString()
    val daysNew = moon.opt("days_to_new")?.toString()

    val aqiVal = air.optInt("us_aqi", -1)
    val aqiLabel = air.optString("aqi_label", "")
    val aqiColor = when {
        aqiVal < 0 -> Color(0xFF94A3B8)
        aqiVal <= 50 -> Color(0xFF34D399)
        aqiVal <= 100 -> Color(0xFFFBBF24)
        aqiVal <= 150 -> Color(0xFFFB923C)
        else -> Color(0xFFFB7185)
    }
    val aqiAdvice = when {
        aqiVal < 0 -> "Air quality data unavailable."
        aqiVal <= 50 -> "Clean air — ideal for outdoor activities."
        aqiVal <= 100 -> "Acceptable air quality; unusually sensitive individuals should monitor symptoms."
        aqiVal <= 150 -> "Sensitive groups should consider reducing prolonged outdoor exertion."
        else -> "Unhealthy air quality — limit outdoor activity."
    }
    val aqiPct = if (aqiVal < 0) 0f else (aqiVal / 200f).coerceIn(0f, 1f)

    ClereNativeModalFrame(
        title = title,
        subtitle = "Solar Arc, Lunar Cycle & Pollutants",
        onDismiss = onDismiss,
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            // Solar Path Card
            Column(
                modifier = Modifier
                    .weight(1f)
                    .clip(RoundedCornerShape(16.dp))
                    .background(Color(0x14FBBF24))
                    .border(1.dp, Color(0x3DFBBF24), RoundedCornerShape(16.dp))
                    .padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Text("SOLAR PATH & DAYLIGHT", color = Color(0xFFFBBF24), fontSize = 11.5.sp, fontWeight = FontWeight.ExtraBold, letterSpacing = 1.sp)
                Box(modifier = Modifier.fillMaxWidth().height(110.dp), contentAlignment = Alignment.Center) {
                    Canvas(modifier = Modifier.fillMaxSize()) {
                        val baseY = size.height * 0.84f
                        val padX = size.width * 0.10f
                        val arcW = size.width - padX * 2f
                        val arcH = size.height * 0.72f
                        drawLine(
                            color = Color(0x2EFFFFFF),
                            start = Offset(padX * 0.5f, baseY),
                            end = Offset(size.width - padX * 0.5f, baseY),
                            strokeWidth = 2f,
                            pathEffect = PathEffect.dashPathEffect(floatArrayOf(8f, 8f)),
                        )
                        drawArc(
                            color = Color(0x4DFBBF24),
                            startAngle = 180f,
                            sweepAngle = 180f,
                            useCenter = false,
                            topLeft = Offset(padX, baseY - arcH),
                            size = Size(arcW, arcH * 2f),
                            style = Stroke(width = 4f, pathEffect = PathEffect.dashPathEffect(floatArrayOf(10f, 10f))),
                        )
                        if (isDaylight) {
                            val p = progress.coerceIn(0f, 1f)
                            drawArc(
                                color = Color(0xFFFBBF24),
                                startAngle = 180f,
                                sweepAngle = 180f * p,
                                useCenter = false,
                                topLeft = Offset(padX, baseY - arcH),
                                size = Size(arcW, arcH * 2f),
                                style = Stroke(width = 5f, cap = StrokeCap.Round),
                            )
                            val theta = PI * (1.0 - p)
                            val sx = padX + arcW / 2f + (arcW / 2f) * cos(theta).toFloat()
                            val sy = baseY - arcH * sin(theta).toFloat()
                            drawCircle(Color(0x38FBBF24), radius = 18f, center = Offset(sx, sy))
                            drawCircle(Color(0xFFFBBF24), radius = 10f, center = Offset(sx, sy))
                        }
                    }
                    if (!isDaylight) {
                        Text("Sun Below Horizon", color = Color(0xA6CBD5E1), fontSize = 13.sp, fontWeight = FontWeight.Bold)
                    }
                }
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    Text(sunrise, color = Color(0xFFCBD5E1), fontSize = 11.5.sp, fontWeight = FontWeight.Bold)
                    Text("Noon $solarNoon", color = Color(0xFF94A3B8), fontSize = 11.sp)
                    Text(sunset, color = Color(0xFFCBD5E1), fontSize = 11.5.sp, fontWeight = FontWeight.Bold)
                }
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("DAYLIGHT", color = Color(0xFF94A3B8), fontSize = 10.sp, fontWeight = FontWeight.Bold)
                        Text(daylight, color = Color(0xFFF8FAFC), fontSize = 13.5.sp, fontWeight = FontWeight.Bold)
                    }
                    Column(modifier = Modifier.weight(1f)) {
                        Text("GOLDEN HOUR", color = Color(0xFF94A3B8), fontSize = 10.sp, fontWeight = FontWeight.Bold)
                        Text(goldenHour, color = Color(0xFFF8FAFC), fontSize = 13.5.sp, fontWeight = FontWeight.Bold)
                    }
                }
            }

            // Lunar Cycle Card
            Column(
                modifier = Modifier
                    .weight(1f)
                    .clip(RoundedCornerShape(16.dp))
                    .background(Color(0x17818CF8))
                    .border(1.dp, Color(0x42818CF8), RoundedCornerShape(16.dp))
                    .padding(16.dp),
                verticalArrangement = Arrangement.SpaceBetween,
            ) {
                Text("LUNAR CYCLE", color = Color(0xFFA5B4FC), fontSize = 11.5.sp, fontWeight = FontWeight.ExtraBold, letterSpacing = 1.sp)
                Spacer(modifier = Modifier.height(14.dp))
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                    MoonPhaseGraphic(illuminationPct = moonPct, modifier = Modifier.size(64.dp))
                    Column {
                        Text(moonName, color = Color(0xFFF8FAFC), fontSize = 20.sp, fontWeight = FontWeight.ExtraBold)
                        Text("$moonPct% illuminated · Day $moonAge of 29.5", color = Color(0xD1E2E8F0), fontSize = 13.sp)
                    }
                }
                Spacer(modifier = Modifier.height(16.dp))
                HorizontalDivider(color = Color(0x1AFFFFFF))
                Spacer(modifier = Modifier.height(10.dp))
                Row(modifier = Modifier.fillMaxWidth()) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("NEXT FULL MOON", color = Color(0xFF94A3B8), fontSize = 10.sp, fontWeight = FontWeight.Bold)
                        Text(if (daysFull != null) "in ${daysFull}d" else "—", color = Color(0xFFF8FAFC), fontSize = 13.5.sp, fontWeight = FontWeight.Bold)
                    }
                    Column(modifier = Modifier.weight(1f)) {
                        Text("NEXT NEW MOON", color = Color(0xFF94A3B8), fontSize = 10.sp, fontWeight = FontWeight.Bold)
                        Text(if (daysNew != null) "in ${daysNew}d" else "—", color = Color(0xFFF8FAFC), fontSize = 13.5.sp, fontWeight = FontWeight.Bold)
                    }
                }
            }
        }

        // Air Quality & UV Card
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(16.dp))
                .background(Color(0x0DFFFFFF))
                .border(1.dp, Color(0x1FFFFFFF), RoundedCornerShape(16.dp))
                .padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text("AIR QUALITY & UV", color = aqiColor, fontSize = 11.5.sp, fontWeight = FontWeight.ExtraBold, letterSpacing = 1.sp)
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(999.dp))
                        .background(Color(0x14FFFFFF))
                        .border(1.dp, aqiColor, RoundedCornerShape(999.dp))
                        .padding(horizontal = 12.dp, vertical = 4.dp),
                ) {
                    Text(
                        text = if (aqiVal >= 0) "US AQI $aqiVal · $aqiLabel" else "US AQI —",
                        color = aqiColor,
                        fontSize = 12.5.sp,
                        fontWeight = FontWeight.ExtraBold,
                    )
                }
            }
            Canvas(modifier = Modifier.fillMaxWidth().height(18.dp)) {
                val barY = size.height / 2f
                drawLine(
                    brush = Brush.horizontalGradient(
                        listOf(Color(0xFF34D399), Color(0xFFFBBF24), Color(0xFFFB923C), Color(0xFFFB7185))
                    ),
                    start = Offset(0f, barY),
                    end = Offset(size.width, barY),
                    strokeWidth = 10f,
                    cap = StrokeCap.Round,
                )
                val dotX = (size.width * aqiPct).coerceIn(10f, size.width - 10f)
                drawCircle(Color(0xFF0F172A), radius = 10f, center = Offset(dotX, barY))
                drawCircle(Color.White, radius = 7f, center = Offset(dotX, barY))
            }
            Text(aqiAdvice, color = Color(0xD9E2E8F0), fontSize = 13.5.sp)
            HorizontalDivider(color = Color(0x1AFFFFFF))
            Row(modifier = Modifier.fillMaxWidth()) {
                val uvNow = air.opt("uv_now")?.toString() ?: "—"
                val uvMax = air.opt("uv_max")?.toString() ?: "—"
                val pm25 = air.opt("pm25")?.toString()?.let { "$it µg/m³" } ?: "—"
                val pm10 = air.opt("pm10")?.toString()?.let { "$it µg/m³" } ?: "—"
                val ozone = air.opt("ozone")?.toString()?.let { "$it µg/m³" } ?: "—"
                listOf("UV NOW / MAX" to "$uvNow / $uvMax", "PM 2.5" to pm25, "PM 10" to pm10, "OZONE (O₃)" to ozone).forEach { (k, v) ->
                    Column(modifier = Modifier.weight(1f)) {
                        Text(k, color = Color(0xFF94A3B8), fontSize = 10.sp, fontWeight = FontWeight.Bold)
                        Text(v, color = Color(0xFFF8FAFC), fontSize = 13.5.sp, fontWeight = FontWeight.Bold)
                    }
                }
            }
        }
    }
}

@Composable
fun MoonPhaseGraphic(
    illuminationPct: Int,
    modifier: Modifier = Modifier,
    ringColor: Color = Color(0xFFF8FAFC),
) {
    Canvas(modifier = modifier) {
        val r = size.minDimension / 2f
        val c = Offset(size.width / 2f, size.height / 2f)
        drawCircle(color = Color(0xFF0F172A), radius = r, center = c)
        val frac = (illuminationPct.coerceIn(0, 100)) / 100f
        if (frac > 0.05f) {
            drawArc(
                color = Color(0xFFF8FAFC),
                startAngle = 90f,
                sweepAngle = 180f,
                useCenter = true,
            )
            val innerScale = (frac - 0.5f) * 2f
            val rx = r * kotlin.math.abs(innerScale)
            if (rx > 1f) {
                drawOval(
                    color = if (innerScale >= 0f) Color(0xFFF8FAFC) else Color(0xFF0F172A),
                    topLeft = Offset(c.x - rx, c.y - r),
                    size = Size(rx * 2f, r * 2f),
                )
            }
        }
        drawCircle(color = ringColor, radius = r, center = c, style = Stroke(width = 2.5f))
    }
}

@Composable
fun WeatherDetailModal(
    initialData: JSONObject,
    pageId: String,
    widgetId: String,
    repo: BundleRepository?,
    onDismiss: () -> Unit,
) {
    var payload by remember { mutableStateOf(initialData) }
    LaunchedEffect(pageId, widgetId) {
        if (repo != null && pageId.isNotBlank() && widgetId.isNotBlank()) {
            repo.fetchInteract(pageId, widgetId)?.let { fetched ->
                if (fetched.optString("type") == "weather_detail") payload = fetched
            }
        }
    }

    val cur = payload.optJSONObject("current") ?: payload
    val unitSym = cur.optString("unit_sym", "°F")
    val temp = cur.opt("temp")?.toString() ?: "—"
    val cond = cur.optString("condition", "")
    val feels = cur.opt("feels_like")?.toString()
    val hum = cur.opt("humidity")?.toString()
    val wind = cur.opt("wind")?.toString()
    val windSym = cur.optString("wind_sym", "mph")
    val hourly = payload.optJSONArray("hourly") ?: payload.optJSONArray("points")
    val daily = payload.optJSONArray("daily") ?: payload.optJSONArray("forecast")

    ClereNativeModalFrame(
        title = payload.optString("title", cur.optString("location", "Weather Forecast")),
        subtitle = "Hourly & 7-Day Outlook",
        onDismiss = onDismiss,
    ) {
        // Hero card
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(16.dp))
                .background(Color(0x1A38BDF8))
                .border(1.dp, Color(0x4738BDF8), RoundedCornerShape(16.dp))
                .padding(16.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Row(verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Text("$temp$unitSym", color = Color(0xFFF8FAFC), fontSize = 38.sp, fontWeight = FontWeight.ExtraBold)
                Text(cond, color = Color(0xE6E2E8F0), fontSize = 17.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(bottom = 5.dp))
            }
            Row(horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                if (!feels.isNullOrBlank()) Text("Feels $feels$unitSym", color = Color(0xFFCBD5E1), fontSize = 13.sp)
                if (!hum.isNullOrBlank()) Text("Humidity $hum%", color = Color(0xFFCBD5E1), fontSize = 13.sp)
                if (!wind.isNullOrBlank()) Text("Wind $wind $windSym", color = Color(0xFFCBD5E1), fontSize = 13.sp)
            }
        }

        // Hourly horizontal strip
        if (hourly != null && hourly.length() > 0) {
            Row(
                modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                for (i in 0 until minOf(hourly.length(), 14)) {
                    val h = hourly.optJSONObject(i) ?: continue
                    val p = h.optInt("precip", h.optInt("precip_prob", 0))
                    Column(
                        modifier = Modifier
                            .width(68.dp)
                            .clip(RoundedCornerShape(12.dp))
                            .background(Color(0x0FFFFFFF))
                            .border(1.dp, Color(0x1AFFFFFF), RoundedCornerShape(12.dp))
                            .padding(vertical = 10.dp, horizontal = 6.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                    ) {
                        Text(h.optString("label", h.optString("hour", "")), color = Color(0xFF94A3B8), fontSize = 11.5.sp, fontWeight = FontWeight.SemiBold)
                        Spacer(modifier = Modifier.height(4.dp))
                        Text("${h.opt("temp") ?: "—"}°", color = Color(0xFFF8FAFC), fontSize = 16.sp, fontWeight = FontWeight.ExtraBold)
                        Text(if (p >= 10) "$p%" else "", color = Color(0xFF38BDF8), fontSize = 11.sp, fontWeight = FontWeight.Bold)
                    }
                }
            }
        }

        // 7-day forecast list
        if (daily != null && daily.length() > 0) {
            Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                for (i in 0 until minOf(daily.length(), 7)) {
                    val d = daily.optJSONObject(i) ?: continue
                    val p = d.optInt("precip", d.optInt("precip_prob", 0))
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(12.dp))
                            .background(Color(0x0DFFFFFF))
                            .border(1.dp, Color(0x14FFFFFF), RoundedCornerShape(12.dp))
                            .padding(horizontal = 14.dp, vertical = 10.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween,
                    ) {
                        Text(d.optString("day", ""), color = Color(0xFFF8FAFC), fontSize = 14.sp, fontWeight = FontWeight.Bold, modifier = Modifier.width(68.dp))
                        Text(d.optString("condition", ""), color = Color(0xDCE2E8F0), fontSize = 13.5.sp, modifier = Modifier.weight(1f))
                        Text(if (p >= 10) "$p%" else "", color = Color(0xFF38BDF8), fontSize = 13.sp, fontWeight = FontWeight.Bold, modifier = Modifier.width(44.dp), textAlign = TextAlign.End)
                        Text("${d.opt("high") ?: "—"}° / ${d.opt("low") ?: "—"}°", color = Color(0xFFF8FAFC), fontSize = 14.sp, fontWeight = FontWeight.Bold, modifier = Modifier.width(84.dp), textAlign = TextAlign.End)
                    }
                }
            }
        }
    }
}

@Composable
fun LocalEventDetailModal(
    initialEvents: JSONArray,
    initialIndex: Int,
    location: String,
    pageId: String,
    widgetId: String,
    repo: BundleRepository?,
    onDismiss: () -> Unit,
) {
    var events by remember { mutableStateOf(initialEvents) }
    var idx by remember { mutableIntStateOf(initialIndex.coerceAtLeast(0)) }

    LaunchedEffect(pageId, widgetId) {
        if (repo != null && pageId.isNotBlank() && widgetId.isNotBlank()) {
            repo.fetchInteract(pageId, widgetId, initialIndex)?.let { fetched ->
                fetched.optJSONArray("all_events")?.let { if (it.length() > 0) events = it }
            }
        }
    }

    val safeIdx = idx.coerceIn(0, (events.length() - 1).coerceAtLeast(0))
    val cur = events.optJSONObject(safeIdx) ?: JSONObject()
    val whenTxt = listOf(cur.optString("date_label"), cur.optString("time_label")).filter { it.isNotBlank() }.joinToString(" · ")
    val cat = cur.optString("category")
    val venue = cur.optString("full_venue", cur.optString("venue"))
    val desc = cur.optString("description")
    val url = cur.optString("url")

    ClereNativeModalFrame(
        title = cur.optString("title", "Local Event"),
        subtitle = listOf(location, if (events.length() > 1) "${safeIdx + 1} of ${events.length()}" else "").filter { it.isNotBlank() }.joinToString(" · "),
        onDismiss = onDismiss,
    ) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (whenTxt.isNotBlank()) {
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(999.dp))
                        .background(Color(0x2938BDF8))
                        .border(1.dp, Color(0x6138BDF8), RoundedCornerShape(999.dp))
                        .padding(horizontal = 10.dp, vertical = 4.dp),
                ) {
                    Text(whenTxt, color = Color(0xFF38BDF8), fontSize = 12.sp, fontWeight = FontWeight.ExtraBold)
                }
            }
            if (cat.isNotBlank()) {
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(999.dp))
                        .background(Color(0x2994A3B8))
                        .border(1.dp, Color(0x5294A3B8), RoundedCornerShape(999.dp))
                        .padding(horizontal = 10.dp, vertical = 4.dp),
                ) {
                    Text(cat.uppercase(), color = Color(0xFFE2E8F0), fontSize = 11.5.sp, fontWeight = FontWeight.Bold)
                }
            }
        }
        if (venue.isNotBlank()) {
            Text("Location: $venue", color = Color(0xDDE2E8F0), fontSize = 14.sp, fontWeight = FontWeight.Medium)
        }
        Text(
            text = desc.ifBlank { "No additional details provided by event feed." },
            color = Color(0xEBF1F5F9),
            fontSize = 14.5.sp,
            lineHeight = 22.sp,
        )
        if (url.isNotBlank()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(16.dp))
                    .background(Color(0x0DFFFFFF))
                    .border(1.dp, Color(0x1AFFFFFF), RoundedCornerShape(16.dp))
                    .padding(14.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(16.dp),
            ) {
                NativeQrCodeBox(url, sizeDp = 96)
                Column {
                    Text("Open event details on your phone", color = Color(0xFFF8FAFC), fontSize = 14.sp, fontWeight = FontWeight.ExtraBold)
                    Spacer(modifier = Modifier.height(3.dp))
                    Text("Scan with your camera for directions, tickets, or full event info.", color = Color(0xB8E2E8F0), fontSize = 12.5.sp)
                }
            }
        }
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                ModalNavBtn("Prev", enabled = safeIdx > 0) { idx = safeIdx - 1 }
                ModalNavBtn("Next", enabled = safeIdx < events.length() - 1) { idx = safeIdx + 1 }
            }
            ModalNavBtn("Close", enabled = true, onClick = onDismiss)
        }
    }
}

@Composable
fun StockDetailModal(
    quotes: JSONArray,
    initialIndex: Int,
    pageId: String,
    widgetId: String,
    repo: BundleRepository?,
    onDismiss: () -> Unit,
) {
    val activeQ = quotes.optJSONObject(initialIndex.coerceIn(0, (quotes.length() - 1).coerceAtLeast(0))) ?: JSONObject()
    val symbol = activeQ.optString("symbol")
    var aiBullets by remember(symbol) { mutableStateOf<List<String>>(emptyList()) }
    var aiSummary by remember(symbol) { mutableStateOf<String?>(null) }
    var aiLoading by remember(symbol) { mutableStateOf(repo != null && symbol.isNotBlank()) }

    LaunchedEffect(symbol) {
        if (repo != null && symbol.isNotBlank()) {
            aiLoading = true
            val res = repo.fetchAiTldr(JSONObject().put("kind", "stock").put("symbol", symbol))
            val bArr = res?.optJSONArray("bullets")
            val list = buildList {
                if (bArr != null) for (i in 0 until bArr.length()) add(bArr.optString(i)).also {}
            }.filter { it.isNotBlank() }
            aiBullets = list
            aiSummary = res?.optString("summary")?.takeIf { it.isNotBlank() }
            aiLoading = false
        }
    }

    ClereNativeModalFrame(title = "Markets", subtitle = symbol, onDismiss = onDismiss) {
        if (symbol.isNotBlank()) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(14.dp))
                    .background(Color(0x1A38BDF8))
                    .border(1.dp, Color(0x5238BDF8), RoundedCornerShape(14.dp))
                    .padding(14.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Text("AI MARKET BRIEF · $symbol", color = Color(0xFF38BDF8), fontSize = 11.5.sp, fontWeight = FontWeight.ExtraBold, letterSpacing = 1.sp)
                when {
                    aiLoading -> Text("Generating AI market brief…", color = Color(0xD1E2E8F0), fontSize = 14.sp)
                    aiBullets.isNotEmpty() -> aiBullets.forEach { b ->
                        Text("• $b", color = Color(0xFFF1F5F9), fontSize = 14.sp, lineHeight = 20.sp)
                    }
                    aiSummary != null -> Text(aiSummary!!, color = Color(0xFFF1F5F9), fontSize = 14.sp, lineHeight = 20.sp)
                    else -> Text("Live quote summary for $symbol.", color = Color(0xB8CBD5E1), fontSize = 13.5.sp)
                }
            }
        }
        for (i in 0 until quotes.length()) {
            val q = quotes.optJSONObject(i) ?: continue
            val pct = q.optDouble("change_pct", q.optDouble("pct", 0.0))
            val clr = if (pct >= 0.0) Color(0xFF34D399) else Color(0xFFFB7185)
            val priceNum = q.optDouble("price", Double.NaN)
            val priceStr = if (priceNum.isNaN()) q.optString("price", "—") else String.format("%.2f", priceNum)
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(14.dp))
                    .background(Color(0x0DFFFFFF))
                    .border(1.dp, Color(0x1AFFFFFF), RoundedCornerShape(14.dp))
                    .padding(horizontal = 16.dp, vertical = 12.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column {
                    Text(q.optString("symbol"), color = Color(0xFFF8FAFC), fontSize = 17.sp, fontWeight = FontWeight.ExtraBold)
                    val nm = q.optString("name")
                    if (nm.isNotBlank()) Text(nm, color = Color(0xB8CBD5E1), fontSize = 12.5.sp)
                }
                Column(horizontalAlignment = Alignment.End) {
                    Text(priceStr, color = Color(0xFFF8FAFC), fontSize = 18.sp, fontWeight = FontWeight.ExtraBold)
                    Text("${if (pct >= 0) "+" else ""}${String.format("%.2f", pct)}%", color = clr, fontSize = 13.sp, fontWeight = FontWeight.Bold)
                }
            }
        }
    }
}

@Composable
fun ArticleDetailModal(
    items: JSONArray,
    initialIndex: Int,
    repo: BundleRepository?,
    onOpenUrl: (String, String) -> Unit,
    onDismiss: () -> Unit,
) {
    var idx by remember { mutableIntStateOf(initialIndex.coerceAtLeast(0)) }
    val safeIdx = idx.coerceIn(0, (items.length() - 1).coerceAtLeast(0))
    val cur = items.optJSONObject(safeIdx) ?: JSONObject()
    val title = cur.optString("title", "Headline")
    val source = cur.optString("source", "")
    val summary = cur.optString("summary", cur.optString("description", ""))
    val url = cur.optString("url", cur.optString("link", ""))

    var aiBullets by remember(safeIdx, url) { mutableStateOf<List<String>>(emptyList()) }
    var aiLoading by remember(safeIdx, url) { mutableStateOf(repo != null) }

    LaunchedEffect(safeIdx, url) {
        if (repo != null) {
            aiLoading = true
            val res = repo.fetchAiTldr(
                JSONObject().put("kind", "article").put("title", title).put("url", url).put("summary", summary)
            )
            val bArr = res?.optJSONArray("bullets")
            aiBullets = buildList {
                if (bArr != null) for (i in 0 until bArr.length()) {
                    val s = bArr.optString(i).trim()
                    if (s.isNotBlank()) add(s)
                }
            }
            aiLoading = false
        }
    }

    ClereNativeModalFrame(
        title = title,
        subtitle = listOf(source, if (items.length() > 1) "${safeIdx + 1} of ${items.length()}" else "").filter { it.isNotBlank() }.joinToString(" · "),
        onDismiss = onDismiss,
    ) {
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(14.dp))
                .background(Color(0x1A38BDF8))
                .border(1.dp, Color(0x5238BDF8), RoundedCornerShape(14.dp))
                .padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Text("AI TL;DR", color = Color(0xFF38BDF8), fontSize = 11.5.sp, fontWeight = FontWeight.ExtraBold, letterSpacing = 1.sp)
            when {
                aiLoading -> Text("Generating AI summary…", color = Color(0xD1E2E8F0), fontSize = 14.sp)
                aiBullets.isNotEmpty() -> aiBullets.forEach { b ->
                    Text("• $b", color = Color(0xFFF1F5F9), fontSize = 14.sp, lineHeight = 20.sp)
                }
                else -> Text("Summary unavailable.", color = Color(0xA6CBD5E1), fontSize = 13.5.sp)
            }
        }
        if (summary.isNotBlank()) {
            Text(summary, color = Color(0xEBF1F5F9), fontSize = 14.5.sp, lineHeight = 22.sp)
        }
        if (url.isNotBlank()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(16.dp))
                    .background(Color(0x0DFFFFFF))
                    .border(1.dp, Color(0x1AFFFFFF), RoundedCornerShape(16.dp))
                    .padding(14.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(16.dp),
            ) {
                NativeQrCodeBox(url, sizeDp = 96)
                Column {
                    Text("Read full article on your phone", color = Color(0xFFF8FAFC), fontSize = 14.sp, fontWeight = FontWeight.ExtraBold)
                    Spacer(modifier = Modifier.height(3.dp))
                    Text("Scan with your camera to open the full story without leaving the kiosk.", color = Color(0xB8E2E8F0), fontSize = 12.5.sp)
                }
            }
        }
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                ModalNavBtn("Prev", enabled = safeIdx > 0) { idx = safeIdx - 1 }
                ModalNavBtn("Next", enabled = safeIdx < items.length() - 1) { idx = safeIdx + 1 }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (url.isNotBlank()) {
                    ModalNavBtn("Open Full Article", enabled = true, primary = true) {
                        onDismiss()
                        onOpenUrl(title, url)
                    }
                }
                ModalNavBtn("Close", enabled = true, onClick = onDismiss)
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun HueRoomDetailModal(
    itemId: String,
    initialLabel: String,
    initialOn: Boolean,
    initialBrightness: Int,
    repo: BundleRepository?,
    onDismiss: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    var detail by remember { mutableStateOf<JSONObject?>(null) }
    var isOn by remember { mutableStateOf(initialOn) }
    var bri by remember { mutableFloatStateOf(initialBrightness.toFloat().coerceIn(0f, 100f)) }

    fun reloadDetail() {
        if (repo == null) return
        scope.launch {
            repo.fetchHueDetail(itemId)?.optJSONObject("item")?.let { it ->
                detail = it
                isOn = it.optBoolean("is_on", isOn)
                bri = it.optInt("brightness_pct", bri.roundToInt()).toFloat().coerceIn(0f, 100f)
            }
        }
    }

    LaunchedEffect(itemId) { reloadDetail() }

    val it = detail
    val scenes = it?.optJSONArray("scenes")
    val children = it?.optJSONArray("children")
    val subtitle = it?.optString("value", if (isOn) "${bri.roundToInt()}%" else "Off") ?: (if (isOn) "${bri.roundToInt()}%" else "Off")

    ClereNativeModalFrame(title = it?.optString("label")?.ifBlank { initialLabel } ?: initialLabel, subtitle = subtitle, onDismiss = onDismiss) {
        // Master room control
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(16.dp))
                .background(Color(0x0FFFFFFF))
                .border(1.dp, Color(0x1AFFFFFF), RoundedCornerShape(16.dp))
                .padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Text("${it?.optString("label")?.ifBlank { initialLabel } ?: initialLabel}  ·  ${if (isOn) "${bri.roundToInt()}%" else "Off"}", color = Color(0xFFF8FAFC), fontSize = 15.sp, fontWeight = FontWeight.Bold)
                ModalNavBtn(if (isOn) "On" else "Off", enabled = true, primary = isOn) {
                    isOn = !isOn
                    repo?.toggleHueItem(itemId)
                }
            }
            Slider(
                value = bri,
                onValueChange = { bri = it },
                onValueChangeFinished = {
                    isOn = bri > 0f
                    repo?.controlHueItem(itemId, "set_brightness", bri.roundToInt())
                },
                valueRange = 0f..100f,
                colors = SliderDefaults.colors(
                    thumbColor = Color(0xFFFBBF24),
                    activeTrackColor = Color(0xFFFBBF24),
                    inactiveTrackColor = Color(0x33FFFFFF),
                ),
            )
        }

        // Scenes
        if (scenes != null && scenes.length() > 0) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(16.dp))
                    .background(Color(0x0FFFFFFF))
                    .border(1.dp, Color(0x1AFFFFFF), RoundedCornerShape(16.dp))
                    .padding(14.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                Text("SCENES", color = Color(0xFF94A3B8), fontSize = 11.5.sp, fontWeight = FontWeight.ExtraBold, letterSpacing = 1.sp)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    for (i in 0 until scenes.length()) {
                        val s = scenes.optJSONObject(i) ?: continue
                        val sid = s.optString("scene_id")
                        val active = s.optBoolean("is_active", false)
                        ModalNavBtn(s.optString("name", "Scene"), enabled = true, primary = active) {
                            repo?.controlHueItem(itemId, "activate_scene", sid)
                            reloadDetail()
                        }
                    }
                }
            }
        }

        // Individual Lights
        if (children != null && children.length() > 0) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .clip(RoundedCornerShape(16.dp))
                    .background(Color(0x0FFFFFFF))
                    .border(1.dp, Color(0x1AFFFFFF), RoundedCornerShape(16.dp))
                    .padding(14.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text("INDIVIDUAL LIGHTS", color = Color(0xFF94A3B8), fontSize = 11.5.sp, fontWeight = FontWeight.ExtraBold, letterSpacing = 1.sp)
                for (i in 0 until children.length()) {
                    val c = children.optJSONObject(i) ?: continue
                    val cid = c.optString("item_id")
                    val cOn = c.optBoolean("is_on", false)
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(vertical = 4.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text("${c.optString("label")}  ${c.optString("value")}", color = Color(0xFFF8FAFC), fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
                        ModalNavBtn(if (cOn) "On" else "Off", enabled = true, primary = cOn) {
                            repo?.toggleHueItem(cid)
                            reloadDetail()
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun ModalNavBtn(
    label: String,
    enabled: Boolean,
    primary: Boolean = false,
    onClick: () -> Unit,
) {
    val bg = when {
        primary -> Color(0xFF3B82F6)
        else -> Color(0x14FFFFFF)
    }
    val border = if (primary) Color(0xFF3B82F6) else Color(0x2EFFFFFF)
    Box(
        modifier = Modifier
            .clip(RoundedCornerShape(10.dp))
            .background(bg.copy(alpha = if (enabled) bg.alpha else 0.05f))
            .border(1.dp, border.copy(alpha = if (enabled) border.alpha else 0.12f), RoundedCornerShape(10.dp))
            .clickable(enabled = enabled, onClick = onClick)
            .padding(horizontal = 14.dp, vertical = 8.dp),
    ) {
        Text(
            text = label,
            color = Color(0xFFF8FAFC).copy(alpha = if (enabled) 1f else 0.35f),
            fontSize = 13.sp,
            fontWeight = FontWeight.Bold,
        )
    }
}

@Composable
fun CameraDetailModal(
    title: String,
    initialDataUri: String,
    initialCapturedAt: String,
    initialError: String,
    pageId: String,
    widgetId: String,
    repo: BundleRepository?,
    onDismiss: () -> Unit,
) {
    val scope = rememberCoroutineScope()
    var liveDataUri by remember(initialDataUri) { mutableStateOf(initialDataUri) }
    var liveCapturedAt by remember(initialCapturedAt) { mutableStateOf(initialCapturedAt) }
    var liveError by remember(initialError) { mutableStateOf(initialError) }
    var isRefreshing by remember { mutableStateOf(false) }

    suspend fun refreshFrame() {
        if (repo == null || pageId.isBlank() || widgetId.isBlank()) return
        isRefreshing = true
        val res = repo.fetchInteract(pageId = pageId, widgetId = widgetId, fresh = true)
        if (res != null) {
            val uri = res.optString("data_uri", "")
            if (uri.isNotBlank()) liveDataUri = uri
            val cap = res.optString("captured_at", "")
            if (cap.isNotBlank()) liveCapturedAt = cap
            val err = res.optString("error", "")
            liveError = if (err == "null") "" else err
        }
        isRefreshing = false
    }

    // Fetch a fresh high-res frame on open and auto-refresh every 5s while the modal stays open
    LaunchedEffect(pageId, widgetId) {
        if (repo != null && pageId.isNotBlank() && widgetId.isNotBlank()) {
            refreshFrame()
            while (true) {
                delay(5_000L)
                refreshFrame()
            }
        }
    }

    val bmp = remember(liveDataUri) { if (liveDataUri.isNotBlank()) decodeDataUriBitmap(liveDataUri) else null }

    Dialog(
        onDismissRequest = onDismiss,
        properties = DialogProperties(usePlatformDefaultWidth = false),
    ) {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(Color(0xD8020617))
                .clickable(onClick = onDismiss)
                .padding(20.dp),
            contentAlignment = Alignment.Center,
        ) {
            Column(
                modifier = Modifier
                    .fillMaxWidth(0.92f)
                    .fillMaxHeight(0.88f)
                    .clip(RoundedCornerShape(22.dp))
                    .background(Color(0xFA090E1A))
                    .border(1.dp, Color(0x33FFFFFF), RoundedCornerShape(22.dp))
                    .clickable(enabled = false) {},
            ) {
                // Header bar with live dot, title, timestamp, Refresh, and Close
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 20.dp, vertical = 14.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                        modifier = Modifier.weight(1f),
                    ) {
                        Box(
                            modifier = Modifier
                                .size(10.dp)
                                .clip(CircleShape)
                                .background(Color(0xFF34D399))
                        )
                        Column {
                            Text(
                                text = title,
                                color = Color(0xFFF8FAFC),
                                fontSize = 18.sp,
                                fontWeight = FontWeight.ExtraBold,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                            val sub = buildString {
                                if (liveCapturedAt.isNotBlank()) append("Updated $liveCapturedAt")
                                if (isRefreshing) {
                                    if (isNotEmpty()) append(" · ")
                                    append("Refreshing…")
                                }
                            }
                            if (sub.isNotBlank()) {
                                Text(
                                    text = sub,
                                    color = Color(0xFF94A3B8),
                                    fontSize = 12.sp,
                                    maxLines = 1,
                                )
                            }
                        }
                    }
                    Row(
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        if (repo != null && pageId.isNotBlank() && widgetId.isNotBlank()) {
                            ModalNavBtn(
                                label = if (isRefreshing) "Refreshing…" else "↻ Refresh",
                                enabled = !isRefreshing,
                                primary = false,
                            ) {
                                scope.launch { refreshFrame() }
                            }
                        }
                        Box(
                            modifier = Modifier
                                .size(36.dp)
                                .clip(CircleShape)
                                .background(Color(0x1EFFFFFF))
                                .clickable(onClick = onDismiss),
                            contentAlignment = Alignment.Center,
                        ) {
                            Text("✕", color = Color(0xFFF8FAFC), fontSize = 16.sp, fontWeight = FontWeight.Bold)
                        }
                    }
                }
                HorizontalDivider(color = Color(0x1EFFFFFF))
                // Full-size uncropped camera stage
                Box(
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxWidth()
                        .background(Color(0xFF04070E))
                        .padding(12.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    if (bmp != null) {
                        Image(
                            bitmap = bmp.asImageBitmap(),
                            contentDescription = title,
                            contentScale = ContentScale.Fit,
                            modifier = Modifier
                                .fillMaxSize()
                                .clip(RoundedCornerShape(12.dp)),
                        )
                    } else {
                        Text(
                            text = liveError.ifBlank { "Camera frame unavailable" },
                            color = Color(0xFF94A3B8),
                            fontSize = 15.sp,
                            fontWeight = FontWeight.Medium,
                        )
                    }
                }
            }
        }
    }
}

/**
 * Kindle-style visual Page Picker modal for the Android Tablet Kiosk.
 * Displays a 3-column grid of miniature page layout previews with theme colors,
 * background thumbnails, widget blocks, widget counts, and a CURRENT badge.
 */
@Composable
fun PagePickerModal(
    pages: List<NativePage>,
    currentIndex: Int,
    defaultTheme: String,
    repo: BundleRepository?,
    onSelectPage: (Int) -> Unit,
    onDismiss: () -> Unit,
) {
    ClereNativeModalFrame(
        title = "Select Page",
        subtitle = "${pages.size} page${if (pages.size == 1) "" else "s"} · Tap any page to jump",
        onDismiss = onDismiss,
    ) {
        val rows = pages.chunked(3)
        Column(
            modifier = Modifier.fillMaxWidth(),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            rows.forEachIndexed { rowIdx, rowPages ->
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(14.dp),
                ) {
                    rowPages.forEachIndexed { colIdx, page ->
                        val absIdx = rowIdx * 3 + colIdx
                        val isCurrent = absIdx == currentIndex
                        val pageTheme = page.theme.ifBlank { defaultTheme }
                        val pal = resolveClerePalette(pageTheme)

                        val photoBmp = remember(page.background.imageDataUri) {
                            if (page.background.imageDataUri.isNotBlank()) decodeDataUriBitmap(page.background.imageDataUri) else null
                        }
                        var posterBmp by remember(page.background.posterPath) { mutableStateOf<Bitmap?>(null) }
                        LaunchedEffect(page.background.posterPath) {
                            val pPath = page.background.posterPath
                            if (photoBmp == null && pPath.isNotBlank() && repo != null) {
                                posterBmp = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
                                    runCatching {
                                        val bytes = repo.downloadBytes(repo.resolveServerUrl(pPath))
                                        if (bytes != null && bytes.isNotEmpty()) {
                                            android.graphics.BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
                                        } else null
                                    }.getOrNull()
                                }
                            }
                        }
                        val thumbBmp = photoBmp ?: posterBmp

                        Column(
                            modifier = Modifier
                                .weight(1f)
                                .clip(RoundedCornerShape(16.dp))
                                .background(if (isCurrent) Color(0x283B82F6) else Color(0x14FFFFFF))
                                .border(
                                    width = if (isCurrent) 2.5.dp else 1.dp,
                                    color = if (isCurrent) Color(0xFF60A5FA) else Color(0x28FFFFFF),
                                    shape = RoundedCornerShape(16.dp),
                                )
                                .clickable { onSelectPage(absIdx) }
                                .padding(10.dp),
                            verticalArrangement = Arrangement.spacedBy(8.dp),
                        ) {
                            // Miniature live layout preview (16:10)
                            BoxWithConstraints(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .aspectRatio(1.6f)
                                    .clip(RoundedCornerShape(10.dp))
                                    .background(Brush.verticalGradient(listOf(pal.bgTop, pal.bgBottom)))
                                    .border(1.dp, Color(0x22FFFFFF), RoundedCornerShape(10.dp)),
                            ) {
                                if (thumbBmp != null) {
                                    Image(
                                        bitmap = thumbBmp.asImageBitmap(),
                                        contentDescription = page.name,
                                        contentScale = ContentScale.Crop,
                                        modifier = Modifier.fillMaxSize(),
                                    )
                                }
                                val cw = maxWidth
                                val ch = maxHeight
                                for (w in page.widgets) {
                                    val wx = cw * (w.rect.x / 100f) + 2.dp
                                    val wy = ch * (w.rect.y / 100f) + 2.dp
                                    val ww = (cw * (w.rect.w / 100f) - 4.dp).coerceAtLeast(8.dp)
                                    val wh = (ch * (w.rect.h / 100f) - 4.dp).coerceAtLeast(6.dp)
                                    Box(
                                        modifier = Modifier
                                            .offset(x = wx, y = wy)
                                            .width(ww)
                                            .height(wh)
                                            .clip(RoundedCornerShape(4.dp))
                                            .background(pal.cardBg.copy(alpha = 0.80f))
                                            .border(0.75.dp, pal.cardBorder, RoundedCornerShape(4.dp)),
                                    )
                                }
                                // Page number badge top-left
                                Box(
                                    modifier = Modifier
                                        .align(Alignment.TopStart)
                                        .padding(6.dp)
                                        .clip(RoundedCornerShape(6.dp))
                                        .background(Color(0xB8090D16))
                                        .padding(horizontal = 6.dp, vertical = 2.dp),
                                ) {
                                    Text(
                                        text = "${absIdx + 1}",
                                        color = Color(0xFFE2E8F0),
                                        fontSize = 10.sp,
                                        fontWeight = FontWeight.Bold,
                                    )
                                }
                            }

                            // Tile footer: page name + widget count + CURRENT badge
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.SpaceBetween,
                                verticalAlignment = Alignment.CenterVertically,
                            ) {
                                Column(modifier = Modifier.weight(1f).padding(end = 6.dp)) {
                                    Text(
                                        text = page.name,
                                        color = Color(0xFFF8FAFC),
                                        fontSize = 14.sp,
                                        fontWeight = FontWeight.Bold,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis,
                                    )
                                    Text(
                                        text = "${page.widgets.size} widget${if (page.widgets.size == 1) "" else "s"}",
                                        color = Color(0xFF94A3B8),
                                        fontSize = 11.sp,
                                        maxLines = 1,
                                    )
                                }
                                if (isCurrent) {
                                    Box(
                                        modifier = Modifier
                                            .clip(RoundedCornerShape(999.dp))
                                            .background(Color(0xFF3B82F6))
                                            .padding(horizontal = 8.dp, vertical = 3.dp),
                                    ) {
                                        Text(
                                            text = "CURRENT",
                                            color = Color.White,
                                            fontSize = 9.5.sp,
                                            fontWeight = FontWeight.ExtraBold,
                                            letterSpacing = 0.5.sp,
                                        )
                                    }
                                }
                            }
                        }
                    }
                    // Keep 3-column grid aligned on final partial row
                    repeat(3 - rowPages.size) {
                        Spacer(modifier = Modifier.weight(1f))
                    }
                }
            }
        }
    }
}
