package com.clere.kiosk.nativeui.widgets

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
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
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.AcUnit
import androidx.compose.material.icons.rounded.Cloud
import androidx.compose.material.icons.rounded.Grain
import androidx.compose.material.icons.rounded.Thunderstorm
import androidx.compose.material.icons.rounded.WaterDrop
import androidx.compose.material.icons.rounded.WbCloudy
import androidx.compose.material.icons.rounded.WbSunny
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.drawIntoCanvas
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.graphics.vector.ImageVector
import com.clere.kiosk.nativeui.BundleRepository
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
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

private fun weatherIconFor(code: String): ImageVector {
    val c = code.lowercase()
    return when {
        "thunder" in c || "storm" in c -> Icons.Rounded.Thunderstorm
        "snow" in c || "sleet" in c -> Icons.Rounded.AcUnit
        "rain" in c || "drizzle" in c || "shower" in c -> Icons.Rounded.WaterDrop
        "fog" in c || "mist" in c || "haze" in c -> Icons.Rounded.Grain
        "partly" in c -> Icons.Rounded.WbCloudy
        "cloud" in c || "overcast" in c -> Icons.Rounded.Cloud
        else -> Icons.Rounded.WbSunny
    }
}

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
        Column(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.Center) {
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

    // Split-Flap / Flip Clock face (matches Home Hub giant two-tile flip clock)
    if (styleMode in listOf("split_flap", "flip", "flip_clock")) {
        val hourStr = if (use24h) "%02d".format(now.hour) else now.format(DateTimeFormatter.ofPattern("h"))
        val minStr = "%02d".format(now.minute)
        val amPm = if (use24h) "" else now.format(DateTimeFormatter.ofPattern("a"))
        BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
            val digitSp = minOf(maxHeight.value * 0.68f, maxWidth.value * 0.25f)
                .times(widget.style.fontScale)
                .coerceIn(40f, 150f).sp
            Row(
                modifier = Modifier.fillMaxSize(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                FlipTile(
                    text = hourStr,
                    badgeBottomLeft = amPm,
                    digitSp = digitSp,
                    primaryColor = primaryColor,
                    palette = palette,
                    modifier = Modifier.weight(1f).fillMaxHeight(0.92f),
                )
                Column(
                    verticalArrangement = Arrangement.spacedBy(16.dp),
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Box(modifier = Modifier.size(12.dp).clip(CircleShape).background(palette.textSecondary.copy(alpha = 0.85f)))
                    Box(modifier = Modifier.size(12.dp).clip(CircleShape).background(palette.textSecondary.copy(alpha = 0.85f)))
                }
                FlipTile(
                    text = minStr,
                    badgeBottomLeft = "",
                    digitSp = digitSp,
                    primaryColor = primaryColor,
                    palette = palette,
                    modifier = Modifier.weight(1f).fillMaxHeight(0.92f),
                )
            }
        }
        return
    }

    if (styleMode in listOf("analog", "swiss", "swiss_railway", "braun", "orbit")) {
        Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            Canvas(modifier = Modifier.fillMaxHeight(0.92f).aspectRatio(1f)) {
                val radius = size.minDimension / 2f
                val center = Offset(size.width / 2f, size.height / 2f)
                drawCircle(color = palette.cardBorder, radius = radius, center = center, style = Stroke(width = 2.5f))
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
                drawLine(primaryColor, center, Offset(center.x + (cos(hrAngle) * radius * 0.52f).toFloat(), center.y + (sin(hrAngle) * radius * 0.52f).toFloat()), 6f, StrokeCap.Round)
                drawLine(primaryColor, center, Offset(center.x + (cos(minAngle) * radius * 0.74f).toFloat(), center.y + (sin(minAngle) * radius * 0.74f).toFloat()), 4f, StrokeCap.Round)
                drawLine(accentColor, center, Offset(center.x + (cos(secAngle) * radius * 0.80f).toFloat(), center.y + (sin(secAngle) * radius * 0.80f).toFloat()), 2f, StrokeCap.Round)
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
    val fullDate = now.format(DateTimeFormatter.ofPattern("EEEE, MMMM d, yyyy"))
    val dayOfWeek = now.format(DateTimeFormatter.ofPattern("EEEE")).uppercase()
    val monthDayYear = now.format(DateTimeFormatter.ofPattern("MMMM d, yyyy"))

    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val isWideHeader = styleMode == "bar" || (maxWidth > maxHeight * 2.8f && maxHeight < 170.dp)
        if (isWideHeader) {
            // Matches News & Markets top bar: full date left, bold time right
            val barSp = (maxHeight.value * 0.34f * widget.style.fontScale).coerceIn(22f, 44f).sp
            Row(
                modifier = Modifier.fillMaxSize().padding(horizontal = 8.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = fullDate,
                    color = primaryColor,
                    fontSize = barSp,
                    fontWeight = FontWeight.ExtraBold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    text = if (amPm.isNotBlank()) "${now.format(timeFmt)} $amPm" else now.format(timeFmt),
                    color = primaryColor,
                    fontSize = barSp,
                    fontWeight = FontWeight.ExtraBold,
                    maxLines = 1,
                )
            }
        } else {
            // Centered hero clock (matches Dailies): DAY / Giant Time / divider / Month Day, Year
            val heroSp = (maxHeight.value * 0.34f * widget.style.fontScale).coerceIn(34f, 84f).sp
            Column(
                modifier = Modifier.fillMaxSize(),
                verticalArrangement = Arrangement.Center,
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                if (widget.settings.optBoolean("show_date", true)) {
                    Text(
                        text = dayOfWeek,
                        color = palette.textSecondary,
                        fontSize = (13f * widget.style.fontScale).sp,
                        fontWeight = FontWeight.Bold,
                        letterSpacing = 2.sp,
                    )
                    Spacer(modifier = Modifier.height(4.dp))
                }
                Row(verticalAlignment = Alignment.Bottom) {
                    Text(
                        text = now.format(timeFmt),
                        color = primaryColor,
                        fontSize = heroSp,
                        fontWeight = FontWeight.ExtraBold,
                        letterSpacing = (-1.5).sp,
                        maxLines = 1,
                    )
                    if (amPm.isNotBlank()) {
                        Text(
                            text = " $amPm",
                            color = palette.textSecondary,
                            fontSize = (heroSp.value * 0.38f).sp,
                            fontWeight = FontWeight.Bold,
                            modifier = Modifier.padding(bottom = 8.dp),
                        )
                    }
                }
                if (widget.settings.optBoolean("show_date", true)) {
                    HorizontalDivider(
                        modifier = Modifier.fillMaxWidth(0.55f).padding(vertical = 8.dp),
                        color = palette.cardBorder,
                    )
                    Text(
                        text = monthDayYear,
                        color = primaryColor.copy(alpha = 0.9f),
                        fontSize = (15f * widget.style.fontScale).sp,
                        fontWeight = FontWeight.SemiBold,
                    )
                }
            }
        }
    }
}

@Composable
private fun FlipTile(
    text: String,
    badgeBottomLeft: String,
    digitSp: androidx.compose.ui.unit.TextUnit,
    primaryColor: Color,
    palette: ClerePalette,
    modifier: Modifier = Modifier,
) {
    Box(
        modifier = modifier
            .clip(RoundedCornerShape(14.dp))
            .background(palette.innerTileBg)
            .border(1.5.dp, palette.innerTileBorder, RoundedCornerShape(14.dp)),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = text,
            color = primaryColor,
            fontSize = digitSp,
            fontWeight = FontWeight.ExtraBold,
            maxLines = 1,
        )
        HorizontalDivider(
            color = palette.innerTileBorder,
            thickness = 1.dp,
            modifier = Modifier.fillMaxWidth(),
        )
        if (badgeBottomLeft.isNotBlank()) {
            Text(
                text = badgeBottomLeft,
                color = palette.textSecondary,
                fontSize = 14.sp,
                fontWeight = FontWeight.Bold,
                modifier = Modifier
                    .align(Alignment.BottomStart)
                    .padding(start = 10.dp, bottom = 8.dp),
            )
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
    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val bigSp = minOf(maxHeight.value * 0.30f, maxWidth.value * 0.34f)
            .times(widget.style.fontScale)
            .coerceIn(28f, 76f).sp
        Column(
            modifier = Modifier.fillMaxSize(),
            verticalArrangement = Arrangement.Center,
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Text(
                text = now.format(DateTimeFormatter.ofPattern("EEEE")).uppercase(),
                color = palette.textPrimary.copy(alpha = 0.85f),
                fontSize = (bigSp.value * 0.34f).coerceIn(13f, 24f).sp,
                fontWeight = FontWeight.ExtraBold,
                letterSpacing = 2.sp,
                maxLines = 1,
            )
            Spacer(modifier = Modifier.height(6.dp))
            Text(
                text = now.format(DateTimeFormatter.ofPattern("MMM")).uppercase(),
                color = palette.textPrimary,
                fontSize = bigSp,
                fontWeight = FontWeight.Black,
                lineHeight = (bigSp.value * 1.02f).sp,
                maxLines = 1,
            )
            Text(
                text = now.dayOfMonth.toString(),
                color = palette.textPrimary,
                fontSize = (bigSp.value * 1.06f).sp,
                fontWeight = FontWeight.Black,
                lineHeight = (bigSp.value * 1.04f).sp,
                maxLines = 1,
            )
        }
    }
}

@Composable
fun WeatherWidgetContent(
    widget: NativeWidget,
    palette: ClerePalette,
    pageId: String = "",
    repo: BundleRepository? = null,
) {
    var showModal by remember { mutableStateOf(false) }
    val d = widget.data
    val loc = d.optString("location", widget.title.ifBlank { "Weather" })
    val tempVal = d.opt("temp")?.toString() ?: d.opt("temperature")?.toString() ?: "—"
    val unitSym = d.optString("unit_sym", "°F")
    val cond = d.optString("condition", d.optString("summary", ""))
    val iconCode = d.optString("icon", cond)
    val feels = d.opt("feels_like")?.toString() ?: ""
    val hum = d.opt("humidity")?.toString() ?: ""
    val wind = d.opt("wind")?.toString() ?: ""
    val windSym = d.optString("wind_sym", "mph")
    val forecast = d.optJSONArray("forecast") ?: d.optJSONArray("daily")

    BoxWithConstraints(
        modifier = Modifier
            .fillMaxSize()
            .clickable { showModal = true }
    ) {
        val tempSp = minOf(maxHeight.value * 0.22f, maxWidth.value * 0.088f)
            .times(widget.style.fontScale)
            .coerceIn(32f, 56f).sp
        val rowSp = (maxHeight.value * 0.068f * widget.style.fontScale).coerceIn(13f, 19f).sp
        val isWide = maxWidth >= 340.dp && forecast != null && forecast.length() > 0
        if (isWide) {
            Row(
                modifier = Modifier.fillMaxSize().padding(horizontal = 4.dp),
                horizontalArrangement = Arrangement.spacedBy(16.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                // Left: Location, Icon + Big Temp, Condition, Feels/Hum/Wind tightly grouped
                Column(
                    modifier = Modifier.weight(1.0f).fillMaxHeight(),
                    verticalArrangement = Arrangement.Center,
                ) {
                    Text(
                        text = loc,
                        color = palette.textPrimary.copy(alpha = 0.85f),
                        fontSize = (rowSp.value * 0.96f).sp,
                        fontWeight = FontWeight.Medium,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                    Spacer(modifier = Modifier.height(8.dp))
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        Icon(
                            imageVector = weatherIconFor(iconCode),
                            contentDescription = cond,
                            tint = Color(0xFFF59E0B),
                            modifier = Modifier.size((tempSp.value * 0.95f).dp),
                        )
                        Text(
                            text = if (tempVal == "—") "—" else "$tempVal$unitSym",
                            color = palette.textPrimary,
                            fontSize = tempSp,
                            fontWeight = FontWeight.Black,
                            maxLines = 1,
                        )
                    }
                    Spacer(modifier = Modifier.height(8.dp))
                    if (cond.isNotBlank()) {
                        Text(cond, color = palette.textPrimary, fontSize = (rowSp.value * 1.18f).sp, fontWeight = FontWeight.Bold, maxLines = 1)
                    }
                    Spacer(modifier = Modifier.height(4.dp))
                    val meta1 = buildList {
                        if (feels.isNotBlank()) add("Feels $feels$unitSym")
                        if (hum.isNotBlank()) add("Hum $hum%")
                    }.joinToString("  ")
                    if (meta1.isNotBlank()) {
                        Text(meta1, color = palette.textSecondary, fontSize = (rowSp.value * 0.88f).sp, maxLines = 1)
                    }
                    if (wind.isNotBlank()) {
                        Text("Wind $wind $windSym", color = palette.textSecondary, fontSize = (rowSp.value * 0.88f).sp, maxLines = 1)
                    }
                }

                // Right: Vertical 4-day forecast matching Studio
                Column(
                    modifier = Modifier.weight(1.1f).fillMaxHeight(),
                    verticalArrangement = Arrangement.SpaceEvenly,
                ) {
                    val count = minOf(forecast!!.length(), 4)
                    for (i in 0 until count) {
                        val item = forecast.optJSONObject(i) ?: continue
                        val day = item.optString("day", item.optString("label", ""))
                        val fIcon = item.optString("icon", item.optString("condition", ""))
                        val precip = item.optInt("precip", item.optInt("precip_prob", 0))
                        val dHi = item.opt("high")?.toString() ?: item.opt("max")?.toString() ?: "—"
                        val dLo = item.opt("low")?.toString() ?: item.opt("min")?.toString() ?: "—"
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Text(
                                text = day,
                                color = palette.textPrimary,
                                fontSize = rowSp,
                                fontWeight = FontWeight.Bold,
                                modifier = Modifier.width(58.dp),
                                maxLines = 1,
                            )
                            Icon(
                                imageVector = weatherIconFor(fIcon),
                                contentDescription = null,
                                tint = Color(0xFFF59E0B),
                                modifier = Modifier.size((rowSp.value * 1.35f).dp),
                            )
                            Text(
                                text = if (precip > 0) "$precip%" else "",
                                color = Color(0xFF38BDF8),
                                fontSize = (rowSp.value * 0.92f).sp,
                                fontWeight = FontWeight.Bold,
                                modifier = Modifier.width(42.dp),
                                textAlign = TextAlign.End,
                            )
                            Text(
                                text = "$dHi° / $dLo°",
                                color = palette.textPrimary,
                                fontSize = rowSp,
                                fontWeight = FontWeight.Bold,
                                textAlign = TextAlign.End,
                            )
                        }
                    }
                }
            }
        } else {
            Column(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.SpaceBetween) {
                Text(loc, color = palette.textSecondary, fontSize = 13.sp, maxLines = 1)
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Icon(weatherIconFor(iconCode), null, tint = Color(0xFFF59E0B), modifier = Modifier.size(36.dp))
                    Text(if (tempVal == "—") "—" else "$tempVal$unitSym", color = palette.textPrimary, fontSize = tempSp, fontWeight = FontWeight.Black)
                }
                Text(cond, color = palette.textPrimary, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
            }
        }
    }

    if (showModal) {
        WeatherDetailModal(
            initialData = d,
            pageId = pageId,
            widgetId = widget.id,
            repo = repo,
            onDismiss = { showModal = false },
        )
    }
}

@Composable
fun HourlyWeatherWidgetContent(
    widget: NativeWidget,
    palette: ClerePalette,
    pageId: String = "",
    repo: BundleRepository? = null,
) {
    var showModal by remember { mutableStateOf(false) }
    val pointsArr = widget.data.optJSONArray("points")
        ?: widget.data.optJSONArray("hours")
        ?: widget.data.optJSONArray("hourly")

    val pts = remember(pointsArr) {
        buildList {
            if (pointsArr != null) {
                for (i in 0 until minOf(pointsArr.length(), 10)) {
                    val h = pointsArr.optJSONObject(i) ?: continue
                    add(
                        Triple(
                            h.optString("label", h.optString("hour", "")),
                            h.optDouble("temp", Double.NaN).toFloat(),
                            h.optInt("precip", h.optInt("precip_prob", 0)),
                        )
                    )
                }
            }
        }
    }
    val peakPrecip = widget.data.optInt("peak_precip", pts.maxOfOrNull { it.third } ?: 0)
    val curveColor = Color(0xFFE68A3E)

    Column(
        modifier = Modifier
            .fillMaxSize()
            .clickable { showModal = true }
    ) {
        Text(
            text = if (pts.isNotEmpty()) "Peak precip chance $peakPrecip%" else widget.title.ifBlank { "Hourly Forecast" },
            color = palette.textPrimary,
            fontSize = (18f * widget.style.fontScale).sp,
            fontWeight = FontWeight.ExtraBold,
            maxLines = 1,
        )
        if (pts.isEmpty()) {
            Spacer(modifier = Modifier.height(8.dp))
            Text("No hourly data", color = palette.textSecondary, fontSize = 13.sp)
            return
        }

        val valid = pts.mapNotNull { if (it.second.isNaN()) null else it.second }
        val minT = (valid.minOrNull() ?: 0f) - 1.8f
        val maxT = (valid.maxOrNull() ?: 100f) + 1.8f
        val span = (maxT - minT).coerceAtLeast(1f)

        Spacer(modifier = Modifier.height(8.dp))
        Canvas(
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth()
                .padding(horizontal = 18.dp, vertical = 4.dp)
        ) {
            val stepX = if (pts.size > 1) size.width / (pts.size - 1) else size.width
            val topMargin = 28f
            val plotH = (size.height - topMargin - 6f).coerceAtLeast(24f)
            val linePath = Path()
            val fillPath = Path()
            val coords = mutableListOf<Offset>()

            pts.forEachIndexed { idx, (_, t, precip) ->
                val x = idx * stepX
                if (precip > 0) {
                    val barH = plotH * (precip.coerceIn(0, 100) / 100f) * 0.25f
                    drawLine(
                        color = palette.textSecondary.copy(alpha = 0.28f),
                        start = Offset(x, size.height),
                        end = Offset(x, size.height - barH),
                        strokeWidth = 10f,
                        cap = StrokeCap.Round,
                    )
                }
                val norm = if (t.isNaN()) 0.5f else ((t - minT) / span).coerceIn(0f, 1f)
                val y = topMargin + plotH * (1f - norm)
                coords.add(Offset(x, y))
            }

            coords.forEachIndexed { idx, pt ->
                if (idx == 0) {
                    linePath.moveTo(pt.x, pt.y)
                    fillPath.moveTo(pt.x, size.height)
                    fillPath.lineTo(pt.x, pt.y)
                } else {
                    val prev = coords[idx - 1]
                    val midX = (prev.x + pt.x) / 2f
                    linePath.cubicTo(midX, prev.y, midX, pt.y, pt.x, pt.y)
                    fillPath.cubicTo(midX, prev.y, midX, pt.y, pt.x, pt.y)
                }
            }
            if (coords.isNotEmpty()) {
                fillPath.lineTo(coords.last().x, size.height)
                fillPath.close()
                drawPath(
                    path = fillPath,
                    brush = Brush.verticalGradient(listOf(curveColor.copy(alpha = 0.28f), curveColor.copy(alpha = 0.04f))),
                )
                drawLine(color = curveColor.copy(alpha = 0.7f), start = Offset(coords.first().x, coords.first().y), end = Offset(coords.first().x, size.height), strokeWidth = 2f)
                drawLine(color = curveColor.copy(alpha = 0.7f), start = Offset(coords.last().x, coords.last().y), end = Offset(coords.last().x, size.height), strokeWidth = 2f)
                drawLine(color = curveColor.copy(alpha = 0.45f), start = Offset(coords.first().x, size.height), end = Offset(coords.last().x, size.height), strokeWidth = 1.5f)
                drawPath(path = linePath, color = curveColor, style = Stroke(width = 3f, cap = StrokeCap.Round))
                val textPaint = android.graphics.Paint().apply {
                    isAntiAlias = true
                    color = if (palette.isDark) android.graphics.Color.WHITE else android.graphics.Color.rgb(15, 23, 42)
                    textAlign = android.graphics.Paint.Align.CENTER
                    textSize = 14f * density
                    isFakeBoldText = true
                }
                coords.forEachIndexed { idx, pt ->
                    drawCircle(color = Color(0xFFFBBF24), radius = 4.5f, center = pt)
                    val t = pts[idx].second
                    if (!t.isNaN()) {
                        drawIntoCanvas { canvas ->
                            canvas.nativeCanvas.drawText("${t.toInt()}°", pt.x, pt.y - 10f * density, textPaint)
                        }
                    }
                }
            }
        }

        Row(
            modifier = Modifier.fillMaxWidth().padding(horizontal = 10.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            pts.forEach { (lbl, _, _) ->
                Text(lbl, color = palette.textPrimary.copy(alpha = 0.85f), fontSize = 12.5.sp, fontWeight = FontWeight.Bold)
            }
        }
    }

    if (showModal) {
        WeatherDetailModal(
            initialData = widget.data,
            pageId = pageId,
            widgetId = widget.id,
            repo = repo,
            onDismiss = { showModal = false },
        )
    }
}

@Composable
fun SunMoonAqiWidgetContent(
    widget: NativeWidget,
    palette: ClerePalette,
    pageId: String = "",
    repo: BundleRepository? = null,
) {
    var showModal by remember { mutableStateOf(false) }
    val d = widget.data
    val sunObj = d.optJSONObject("sun") ?: d
    val airObj = d.optJSONObject("air") ?: d
    val sunrise = sunObj.optString("sunrise", d.optString("sunrise", "—")).ifBlank { "—" }
    val sunset = sunObj.optString("sunset", d.optString("sunset", "—")).ifBlank { "—" }
    val aqi = (airObj.opt("us_aqi") ?: d.opt("us_aqi"))?.toString() ?: "—"
    val aqiLbl = airObj.optString("aqi_label", d.optString("aqi_label", ""))
    val uv = (airObj.opt("uv_max") ?: d.opt("uv_max"))?.toString() ?: "—"
    val moonObj = d.optJSONObject("moon")
    val moonName = moonObj?.optString("name", "Moon") ?: "Moon"
    val moonPct = moonObj?.optInt("illumination_pct", moonObj.optInt("illumination", 50)) ?: 50

    BoxWithConstraints(
        modifier = Modifier
            .fillMaxSize()
            .clickable { showModal = true }
    ) {
        val moonSz = (maxHeight.value * 0.27f).coerceIn(44f, 72f).dp
        val titleSp = (maxHeight.value * 0.088f * widget.style.fontScale).coerceIn(17f, 26f).sp
        val valSp = (maxHeight.value * 0.068f * widget.style.fontScale).coerceIn(14f, 20f).sp

        Column(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.SpaceBetween) {
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(14.dp),
            ) {
                MoonPhaseGraphic(
                    illuminationPct = moonPct,
                    modifier = Modifier.size(moonSz),
                    ringColor = if (palette.isDark) Color(0xFFF8FAFC) else Color(0xFF0F172A),
                )
                Column {
                    Text(
                        text = moonName,
                        color = palette.textPrimary,
                        fontSize = titleSp,
                        fontWeight = FontWeight.ExtraBold,
                        lineHeight = (titleSp.value * 1.12f).sp,
                    )
                    Text(
                        text = "$moonPct% illuminated",
                        color = palette.textSecondary,
                        fontSize = (valSp.value * 0.88f).sp,
                    )
                }
            }

            HorizontalDivider(color = palette.cardBorder.copy(alpha = 0.65f))

            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Row(modifier = Modifier.fillMaxWidth()) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("SUNRISE", color = palette.textSecondary, fontSize = 11.sp, fontWeight = FontWeight.Bold, letterSpacing = 0.6.sp)
                        Text(sunrise, color = palette.textPrimary, fontSize = valSp, fontWeight = FontWeight.ExtraBold)
                    }
                    Column(modifier = Modifier.weight(1f)) {
                        Text("SUNSET", color = palette.textSecondary, fontSize = 11.sp, fontWeight = FontWeight.Bold, letterSpacing = 0.6.sp)
                        Text(sunset, color = palette.textPrimary, fontSize = valSp, fontWeight = FontWeight.ExtraBold)
                    }
                }
                Row(modifier = Modifier.fillMaxWidth()) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("US AQI", color = palette.textSecondary, fontSize = 11.sp, fontWeight = FontWeight.Bold, letterSpacing = 0.6.sp)
                        Text(
                            text = if (aqiLbl.isNotBlank()) "$aqi ($aqiLbl)" else aqi,
                            color = palette.textPrimary,
                            fontSize = valSp,
                            fontWeight = FontWeight.ExtraBold,
                        )
                    }
                    Column(modifier = Modifier.weight(1f)) {
                        Text("MAX UV", color = palette.textSecondary, fontSize = 11.sp, fontWeight = FontWeight.Bold, letterSpacing = 0.6.sp)
                        Text(uv, color = palette.textPrimary, fontSize = valSp, fontWeight = FontWeight.ExtraBold)
                    }
                }
            }
        }
    }

    if (showModal) {
        SkyDetailModal(
            initialData = d,
            pageId = pageId,
            widgetId = widget.id,
            repo = repo,
            onDismiss = { showModal = false },
        )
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
