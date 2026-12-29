package com.clere.kiosk.nativeui.widgets

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.clere.kiosk.nativeui.ClerePalette
import com.clere.kiosk.nativeui.NativeWidget
import com.clere.kiosk.nativeui.parseHexColorOrNull
import kotlinx.coroutines.delay
import java.time.ZoneId
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin

@Composable
fun ClockWidgetContent(
    widget: NativeWidget,
    defaultTz: String,
    palette: ClerePalette,
) {
    val styleMode = widget.settings.optString("style", "digital").lowercase()
    val use24h = widget.settings.optBoolean("use_24h", false)
    val showSeconds = widget.settings.optBoolean("show_seconds", false)
    val overrideTz = widget.settings.optBoolean("override_timezone", false)
    val tzStr = if (overrideTz) widget.settings.optString("timezone", defaultTz).ifBlank { defaultTz } else defaultTz
    val zone = remember(tzStr) { runCatching { ZoneId.of(tzStr) }.getOrDefault(ZoneId.systemDefault()) }
    val primaryColor = parseHexColorOrNull(widget.style.textColor) ?: palette.textPrimary
    val accentColor = parseHexColorOrNull(widget.style.accentColor) ?: palette.accent

    if (styleMode == "ai_literary") {
        val passage = widget.data.optString("passage", "Waiting for literary clock…").replace("**", "")
        val attr = widget.data.optString("attribution", "")
        Column(
            modifier = Modifier.fillMaxSize(),
            verticalArrangement = Arrangement.Center,
        ) {
            Text(
                text = passage,
                color = primaryColor,
                fontSize = (18f * widget.style.fontScale).sp,
                lineHeight = (24f * widget.style.fontScale).sp,
                fontWeight = FontWeight.Medium,
            )
            if (attr.isNotBlank()) {
                Spacer(modifier = Modifier.height(8.dp))
                Text(text = "— $attr", color = palette.textSecondary, fontSize = 12.sp)
            }
        }
        return
    }

    var now by remember { mutableStateOf(ZonedDateTime.now(zone)) }
    LaunchedEffect(zone) {
        while (true) {
            now = ZonedDateTime.now(zone)
            delay(1000L)
        }
    }

    if (styleMode in listOf("analog", "swiss", "braun", "orbit")) {
        Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            Canvas(
                modifier = Modifier
                    .fillMaxHeight(0.92f)
                    .aspectRatio(1f)
            ) {
                val radius = size.minDimension / 2f
                val center = Offset(size.width / 2f, size.height / 2f)
                drawCircle(
                    color = palette.cardBorder,
                    radius = radius,
                    center = center,
                    style = Stroke(width = 2.5f),
                )
                for (i in 0 until 12) {
                    val angle = (i * 30.0 - 90.0) * PI / 180.0
                    val inner = if (i % 3 == 0) radius * 0.78f else radius * 0.85f
                    val outer = radius * 0.94f
                    drawLine(
                        color = primaryColor.copy(alpha = if (i % 3 == 0) 0.9f else 0.5f),
                        start = Offset(center.x + (cos(angle) * inner).toFloat(), center.y + (sin(angle) * inner).toFloat()),
                        end = Offset(center.x + (cos(angle) * outer).toFloat(), center.y + (sin(angle) * outer).toFloat()),
                        strokeWidth = if (i % 3 == 0) 4f else 2f,
                        cap = StrokeCap.Round,
                    )
                }
                val hrAngle = (((now.hour % 12) + now.minute / 60.0) * 30.0 - 90.0) * PI / 180.0
                val minAngle = ((now.minute + now.second / 60.0) * 6.0 - 90.0) * PI / 180.0
                val secAngle = (now.second * 6.0 - 90.0) * PI / 180.0

                drawLine(
                    color = primaryColor,
                    start = center,
                    end = Offset(center.x + (cos(hrAngle) * radius * 0.52f).toFloat(), center.y + (sin(hrAngle) * radius * 0.52f).toFloat()),
                    strokeWidth = 6f,
                    cap = StrokeCap.Round,
                )
                drawLine(
                    color = primaryColor,
                    start = center,
                    end = Offset(center.x + (cos(minAngle) * radius * 0.74f).toFloat(), center.y + (sin(minAngle) * radius * 0.74f).toFloat()),
                    strokeWidth = 4f,
                    cap = StrokeCap.Round,
                )
                drawLine(
                    color = accentColor,
                    start = center,
                    end = Offset(center.x + (cos(secAngle) * radius * 0.80f).toFloat(), center.y + (sin(secAngle) * radius * 0.80f).toFloat()),
                    strokeWidth = 2f,
                    cap = StrokeCap.Round,
                )
                drawCircle(color = accentColor, radius = 5f, center = center)
            }
        }
        return
    }

    val timeFmt = remember(use24h, showSeconds) {
        DateTimeFormatter.ofPattern(
            when {
                use24h && showSeconds -> "HH:mm:ss"
                use24h -> "HH:mm"
                showSeconds -> "h:mm:ss"
                else -> "h:mm"
            }
        )
    }
    val amPm = if (use24h) "" else now.format(DateTimeFormatter.ofPattern("a"))
    val dateLine = now.format(DateTimeFormatter.ofPattern("EEEE, MMM d"))

    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val isWideHeader = maxWidth > maxHeight * 2.6f && maxHeight < 140.dp
        if (isWideHeader) {
            Row(
                modifier = Modifier.fillMaxSize(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Row(verticalAlignment = Alignment.Bottom) {
                    Text(
                        text = now.format(timeFmt),
                        color = primaryColor,
                        fontSize = (38f * widget.style.fontScale).sp,
                        fontWeight = FontWeight.Bold,
                        letterSpacing = (-1.2).sp,
                        maxLines = 1,
                    )
                    if (amPm.isNotBlank()) {
                        Text(
                            text = " $amPm",
                            color = palette.textSecondary,
                            fontSize = (16f * widget.style.fontScale).sp,
                            fontWeight = FontWeight.SemiBold,
                            modifier = Modifier.padding(bottom = 5.dp),
                        )
                    }
                }
                if (widget.settings.optBoolean("show_date", true)) {
                    Text(
                        text = dateLine,
                        color = palette.textSecondary,
                        fontSize = (16f * widget.style.fontScale).sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                }
            }
        } else {
            Column(
                modifier = Modifier.fillMaxSize(),
                verticalArrangement = Arrangement.Center,
            ) {
                Row(verticalAlignment = Alignment.Bottom) {
                    Text(
                        text = now.format(timeFmt),
                        color = primaryColor,
                        fontSize = (46f * widget.style.fontScale).sp,
                        fontWeight = FontWeight.Bold,
                        letterSpacing = (-1.5).sp,
                        maxLines = 1,
                    )
                    if (amPm.isNotBlank()) {
                        Text(
                            text = " $amPm",
                            color = palette.textSecondary,
                            fontSize = (18f * widget.style.fontScale).sp,
                            fontWeight = FontWeight.SemiBold,
                            modifier = Modifier.padding(bottom = 6.dp),
                        )
                    }
                }
                if (widget.settings.optBoolean("show_date", true)) {
                    Text(
                        text = dateLine,
                        color = palette.textSecondary,
                        fontSize = (14f * widget.style.fontScale).sp,
                        fontWeight = FontWeight.Medium,
                    )
                }
            }
        }
    }
}

@Composable
fun DateWidgetContent(
    widget: NativeWidget,
    defaultTz: String,
    palette: ClerePalette,
) {
    val zone = remember(defaultTz) { runCatching { ZoneId.of(defaultTz) }.getOrDefault(ZoneId.systemDefault()) }
    var now by remember { mutableStateOf(ZonedDateTime.now(zone)) }
    LaunchedEffect(zone) {
        while (true) {
            now = ZonedDateTime.now(zone)
            delay(30_000L)
        }
    }
    Column(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.Center) {
        Text(
            text = now.format(DateTimeFormatter.ofPattern("EEEE")).uppercase(),
            color = palette.accent,
            fontSize = (13f * widget.style.fontScale).sp,
            fontWeight = FontWeight.Bold,
            letterSpacing = 1.sp,
        )
        Text(
            text = now.format(DateTimeFormatter.ofPattern("MMMM d")),
            color = palette.textPrimary,
            fontSize = (28f * widget.style.fontScale).sp,
            fontWeight = FontWeight.Bold,
        )
        Text(
            text = now.year.toString(),
            color = palette.textSecondary,
            fontSize = (13f * widget.style.fontScale).sp,
        )
    }
}

@Composable
fun WeatherWidgetContent(
    widget: NativeWidget,
    palette: ClerePalette,
) {
    val d = widget.data
    val loc = d.optString("location", widget.title.ifBlank { "Weather" })
    val temp = d.opt("temp")?.toString() ?: d.opt("temperature")?.toString() ?: "—"
    val unit = d.optString("unit", "°")
    val cond = d.optString("condition", d.optString("summary", ""))
    val hi = d.opt("high")?.toString() ?: d.opt("temp_max")?.toString() ?: ""
    val lo = d.opt("low")?.toString() ?: d.opt("temp_min")?.toString() ?: ""
    val forecast = d.optJSONArray("daily") ?: d.optJSONArray("forecast")

    Column(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.SpaceBetween) {
        Column {
            WidgetHeader(loc, widget, palette)
            Row(verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Text(
                    text = if (temp == "—") "—" else "$temp$unit",
                    color = palette.textPrimary,
                    fontSize = (38f * widget.style.fontScale).sp,
                    fontWeight = FontWeight.Bold,
                )
                Column(modifier = Modifier.padding(bottom = 5.dp)) {
                    if (cond.isNotBlank()) {
                        Text(
                            text = cond,
                            color = palette.textPrimary,
                            fontSize = (14f * widget.style.fontScale).sp,
                            fontWeight = FontWeight.SemiBold,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                    if (hi.isNotBlank() || lo.isNotBlank()) {
                        Text(
                            text = "H:$hi°  L:$lo°",
                            color = palette.textSecondary,
                            fontSize = (12f * widget.style.fontScale).sp,
                        )
                    }
                }
            }
        }

        if (forecast != null && forecast.length() > 0) {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                val count = minOf(forecast.length(), 5)
                for (i in 0 until count) {
                    val item = forecast.optJSONObject(i) ?: continue
                    val day = item.optString("day", item.optString("label", "")).take(3)
                    val dHi = item.opt("high")?.toString() ?: item.opt("max")?.toString() ?: "—"
                    val dLo = item.opt("low")?.toString() ?: item.opt("min")?.toString() ?: ""
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        Text(day, color = palette.textSecondary, fontSize = 11.sp, fontWeight = FontWeight.SemiBold)
                        Text("$dHi°", color = palette.textPrimary, fontSize = 13.sp, fontWeight = FontWeight.Bold)
                        if (dLo.isNotBlank()) {
                            Text("$dLo°", color = palette.textSecondary, fontSize = 11.sp)
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun HourlyWeatherWidgetContent(
    widget: NativeWidget,
    palette: ClerePalette,
) {
    val hours = widget.data.optJSONArray("hours") ?: widget.data.optJSONArray("hourly")
    val temps = remember(hours) {
        buildList {
            if (hours != null) {
                for (i in 0 until minOf(hours.length(), 12)) {
                    val h = hours.optJSONObject(i) ?: continue
                    add(
                        Triple(
                            h.optString("label", h.optString("hour", "")),
                            h.optDouble("temp", Double.NaN).toFloat(),
                            h.optInt("precip_prob", h.optInt("precip", 0)),
                        )
                    )
                }
            }
        }
    }

    Column(modifier = Modifier.fillMaxSize()) {
        WidgetHeader(widget.title.ifBlank { "Hourly Forecast" }, widget, palette)
        if (temps.isEmpty()) {
            Text("No hourly data", color = palette.textSecondary, fontSize = 13.sp)
            return
        }
        val valid = temps.mapNotNull { if (it.second.isNaN()) null else it.second }
        val minT = (valid.minOrNull() ?: 0f) - 2f
        val maxT = (valid.maxOrNull() ?: 100f) + 2f
        val span = (maxT - minT).coerceAtLeast(1f)

        Canvas(
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth()
                .padding(vertical = 6.dp)
        ) {
            val stepX = if (temps.size > 1) size.width / (temps.size - 1) else size.width
            val path = Path()
            temps.forEachIndexed { idx, (_, t, precip) ->
                val x = idx * stepX
                if (precip > 0) {
                    val barH = size.height * (precip.coerceIn(0, 100) / 100f) * 0.4f
                    drawLine(
                        color = palette.accent.copy(alpha = 0.25f),
                        start = Offset(x, size.height),
                        end = Offset(x, size.height - barH),
                        strokeWidth = 10f,
                        cap = StrokeCap.Round,
                    )
                }
                if (!t.isNaN()) {
                    val y = size.height - ((t - minT) / span) * size.height * 0.85f - size.height * 0.08f
                    if (idx == 0) path.moveTo(x, y) else path.lineTo(x, y)
                    drawCircle(color = palette.accent, radius = 4f, center = Offset(x, y))
                }
            }
            drawPath(path = path, color = palette.accent, style = Stroke(width = 3f, cap = StrokeCap.Round))
        }

        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            val step = (temps.size / 5).coerceAtLeast(1)
            for (i in temps.indices step step) {
                val (lbl, t, _) = temps[i]
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Text(lbl, color = palette.textSecondary, fontSize = 10.sp)
                    Text(if (t.isNaN()) "—" else "${t.toInt()}°", color = palette.textPrimary, fontSize = 11.sp, fontWeight = FontWeight.Bold)
                }
            }
        }
    }
}

@Composable
fun SunMoonAqiWidgetContent(
    widget: NativeWidget,
    palette: ClerePalette,
) {
    val d = widget.data
    val sunrise = d.optString("sunrise", "—")
    val sunset = d.optString("sunset", "—")
    val aqi = d.opt("us_aqi")?.toString() ?: "—"
    val aqiLbl = d.optString("aqi_label", "")
    val uv = d.opt("uv_max")?.toString() ?: "—"
    val moon = d.optJSONObject("moon")?.optString("name", "") ?: ""

    Column(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.SpaceBetween) {
        WidgetHeader(widget.title.ifBlank { "Sun · Moon · AQI" }, widget, palette)
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Column {
                Text("SUNRISE", color = palette.textSecondary, fontSize = 10.sp, fontWeight = FontWeight.Bold)
                Text(sunrise, color = palette.textPrimary, fontSize = 16.sp, fontWeight = FontWeight.Bold)
            }
            Column(horizontalAlignment = Alignment.End) {
                Text("SUNSET", color = palette.textSecondary, fontSize = 10.sp, fontWeight = FontWeight.Bold)
                Text(sunset, color = palette.textPrimary, fontSize = 16.sp, fontWeight = FontWeight.Bold)
            }
        }
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text("AQI $aqi $aqiLbl", color = palette.positive, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
            Text("UV $uv", color = palette.textSecondary, fontSize = 13.sp)
        }
        if (moon.isNotBlank()) {
            Text("Moon: $moon", color = palette.textSecondary, fontSize = 12.sp)
        }
    }
}

@Composable
fun WorldClockWidgetContent(
    widget: NativeWidget,
    palette: ClerePalette,
) {
    val clocks = widget.data.optJSONArray("clocks")
    Column(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        WidgetHeader(widget.title.ifBlank { "World Clock" }, widget, palette)
        if (clocks == null || clocks.length() == 0) {
            Text("No cities configured", color = palette.textSecondary, fontSize = 13.sp)
            return
        }
        for (i in 0 until minOf(clocks.length(), 6)) {
            val c = clocks.optJSONObject(i) ?: continue
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text(c.optString("label", c.optString("city", "")), color = palette.textPrimary, fontSize = 14.sp, fontWeight = FontWeight.Medium)
                Text(c.optString("time", ""), color = palette.accent, fontSize = 14.sp, fontWeight = FontWeight.Bold)
            }
        }
    }
}
