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
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.clere.kiosk.nativeui.BundleRepository
import com.clere.kiosk.nativeui.ClerePalette
import com.clere.kiosk.nativeui.NativeWidget

@Composable
fun CalendarWidgetContent(widget: NativeWidget, palette: ClerePalette) {
    val events = widget.data.optJSONArray("events")
    Column(modifier = Modifier.fillMaxSize()) {
        WidgetHeader(widget.title.ifBlank { "Calendar" }, widget, palette)
        if (events == null || events.length() == 0) {
            Text("No upcoming events", color = palette.textSecondary, fontSize = 13.sp)
            return
        }
        LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(minOf(events.length(), 12)) { idx ->
                val ev = events.optJSONObject(idx) ?: return@items
                Column(modifier = Modifier.fillMaxWidth()) {
                    Text(
                        text = ev.optString("summary", ev.optString("title", "Event")),
                        color = palette.textPrimary,
                        fontSize = (13.5f * widget.style.fontScale).sp,
                        fontWeight = FontWeight.SemiBold,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                    val meta = listOf(ev.optString("date_label", ""), ev.optString("time_label", ""))
                        .filter { it.isNotBlank() }
                        .joinToString(" · ")
                    if (meta.isNotBlank()) {
                        Text(meta, color = palette.textSecondary, fontSize = 11.5.sp, maxLines = 1)
                    }
                }
            }
        }
    }
}

@Composable
fun MiniCalendarWidgetContent(widget: NativeWidget, palette: ClerePalette) {
    val monthLabel = widget.data.optString("month_label", widget.title.ifBlank { "Calendar" })
    val weeks = widget.data.optJSONArray("weeks")
    val todayDay = widget.data.optInt("today_day", -1)
    val dayHeaders = listOf("SU", "MO", "TU", "WE", "TH", "FR", "SA")

    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val isLarge = maxHeight >= 280.dp
        val titleSp = if (isLarge) 22.sp else 17.sp
        val numSp = if (isLarge) 18.sp else 14.sp
        val hdrSp = if (isLarge) 13.sp else 11.sp

        Column(modifier = Modifier.fillMaxSize()) {
            Text(
                text = monthLabel,
                color = palette.textPrimary,
                fontSize = titleSp,
                fontWeight = FontWeight.ExtraBold,
                textAlign = TextAlign.Center,
                modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp),
            )
            Row(modifier = Modifier.fillMaxWidth().padding(bottom = 4.dp)) {
                dayHeaders.forEach { d ->
                    Text(
                        text = d,
                        color = palette.textSecondary,
                        fontSize = hdrSp,
                        fontWeight = FontWeight.Bold,
                        textAlign = TextAlign.Center,
                        modifier = Modifier.weight(1f),
                    )
                }
            }
            if (weeks != null && weeks.length() > 0) {
                for (r in 0 until weeks.length()) {
                    val row = weeks.optJSONArray(r) ?: continue
                    Row(
                        modifier = Modifier.weight(1f).fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        for (c in 0 until row.length()) {
                            val dayVal = row.optInt(c, 0)
                            val isToday = dayVal > 0 && dayVal == todayDay
                            Box(
                                modifier = Modifier.weight(1f),
                                contentAlignment = Alignment.Center,
                            ) {
                                Box(
                                    modifier = Modifier
                                        .clip(RoundedCornerShape(8.dp))
                                        .background(if (isToday) palette.accent else Color.Transparent)
                                        .padding(horizontal = if (isLarge) 12.dp else 8.dp, vertical = if (isLarge) 6.dp else 3.dp),
                                    contentAlignment = Alignment.Center,
                                ) {
                                    Text(
                                        text = if (dayVal > 0) dayVal.toString() else "",
                                        color = if (isToday) Color.White else palette.textPrimary,
                                        fontSize = numSp,
                                        fontWeight = if (isToday) FontWeight.ExtraBold else FontWeight.Bold,
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun LocalEventsWidgetContent(widget: NativeWidget, palette: ClerePalette) {
    val d = widget.data
    val loc = d.optString("location", widget.title.ifBlank { "Local Events" })
    val sourceSummary = d.optString("source_summary", "")
    val events = d.optJSONArray("events")

    Column(modifier = Modifier.fillMaxSize()) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(bottom = 8.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = loc.uppercase(),
                color = palette.textSecondary,
                fontSize = 11.5.sp,
                fontWeight = FontWeight.Bold,
                letterSpacing = 0.8.sp,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f),
            )
            if (sourceSummary.isNotBlank()) {
                Text(sourceSummary, color = palette.textSecondary, fontSize = 11.sp)
            }
        }

        if (events == null || events.length() == 0) {
            Text(d.optString("empty_hint", d.optString("error", "No upcoming local events")), color = palette.textSecondary, fontSize = 13.sp)
            return
        }

        LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.weight(1f)) {
            items(minOf(events.length(), 12)) { idx ->
                val ev = events.optJSONObject(idx) ?: return@items
                val title = ev.optString("title", "")
                val dateLbl = ev.optString("date_label", "")
                val timeLbl = ev.optString("time_label", "")
                val venue = ev.optString("venue", "")
                val cat = ev.optString("category", "")
                val isToday = ev.optBoolean("is_today", false)

                Column {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        if (dateLbl.isNotBlank()) {
                            Box(
                                modifier = Modifier
                                    .clip(RoundedCornerShape(6.dp))
                                    .background(if (isToday) palette.accent else Color(0xE6F8FAFC))
                                    .padding(horizontal = 8.dp, vertical = 4.dp)
                            ) {
                                Text(
                                    text = dateLbl,
                                    color = if (isToday) Color.White else Color(0xFF0F172A),
                                    fontSize = 11.sp,
                                    fontWeight = FontWeight.Bold,
                                    maxLines = 1,
                                )
                            }
                        }
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = title,
                                color = palette.textPrimary,
                                fontSize = 14.sp,
                                fontWeight = FontWeight.Bold,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                            val sub = listOf(timeLbl, venue).filter { it.isNotBlank() }.joinToString(" · ")
                            if (sub.isNotBlank()) {
                                Text(sub, color = palette.textSecondary, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                            }
                        }
                        if (cat.isNotBlank()) {
                            Text(cat, color = palette.textSecondary, fontSize = 11.sp, fontWeight = FontWeight.SemiBold)
                        }
                    }
                    if (idx < events.length() - 1) {
                        HorizontalDivider(modifier = Modifier.padding(top = 8.dp), color = palette.cardBorder.copy(alpha = 0.5f))
                    }
                }
            }
        }
    }
}

@Composable
fun OnThisDayWidgetContent(widget: NativeWidget, palette: ClerePalette) {
    val items = widget.data.optJSONArray("items") ?: widget.data.optJSONArray("events")
    Column(modifier = Modifier.fillMaxSize()) {
        WidgetHeader(widget.title.ifBlank { "On This Day" }, widget, palette)
        if (items == null || items.length() == 0) {
            Text(widget.data.optString("error", "No history events available"), color = palette.textSecondary, fontSize = 13.sp)
            return
        }
        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.SpaceEvenly) {
            val count = minOf(items.length(), 4)
            for (i in 0 until count) {
                val ev = items.optJSONObject(i) ?: continue
                val yr = ev.opt("year")?.toString() ?: ""
                val txt = ev.optString("text", "")
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                    verticalAlignment = Alignment.Top,
                ) {
                    Text(
                        text = yr,
                        color = Color(0xFFF59E0B),
                        fontSize = 14.sp,
                        fontWeight = FontWeight.ExtraBold,
                        modifier = Modifier.width(44.dp),
                    )
                    Text(
                        text = txt,
                        color = palette.textPrimary,
                        fontSize = 13.sp,
                        lineHeight = 18.sp,
                        maxLines = 3,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f),
                    )
                }
                if (i < count - 1) {
                    HorizontalDivider(color = palette.cardBorder.copy(alpha = 0.45f))
                }
            }
        }
    }
}

@Composable
fun TodosWidgetContent(
    widget: NativeWidget,
    pageId: String,
    palette: ClerePalette,
    repo: BundleRepository,
) {
    val haptic = LocalHapticFeedback.current
    val items = widget.data.optJSONArray("items") ?: widget.data.optJSONArray("todos")
    Column(modifier = Modifier.fillMaxSize()) {
        WidgetHeader(widget.title.ifBlank { "To-Do List" }, widget, palette)
        if (items == null || items.length() == 0) {
            Text("All caught up", color = palette.textSecondary, fontSize = 13.sp)
            return
        }
        LazyColumn(verticalArrangement = Arrangement.spacedBy(7.dp)) {
            items(minOf(items.length(), 15)) { idx ->
                val it = items.optJSONObject(idx) ?: return@items
                val done = it.optBoolean("done", it.optBoolean("completed", false))
                val label = it.optString("text", it.optString("title", ""))
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(8.dp))
                        .clickable {
                            haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                            repo.interactWidget(pageId, widget.id, "toggle_todo", mapOf("index" to idx))
                        }
                        .padding(vertical = 3.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Box(
                        modifier = Modifier
                            .size(16.dp)
                            .clip(CircleShape)
                            .background(if (done) palette.positive else palette.cardBorder),
                    )
                    Text(
                        text = label,
                        color = if (done) palette.textSecondary else palette.textPrimary,
                        fontSize = (13.5f * widget.style.fontScale).sp,
                        textDecoration = if (done) TextDecoration.LineThrough else TextDecoration.None,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
        }
    }
}

@Composable
fun HabitsWidgetContent(
    widget: NativeWidget,
    pageId: String,
    palette: ClerePalette,
    repo: BundleRepository,
) {
    val haptic = LocalHapticFeedback.current
    val habits = widget.data.optJSONArray("habits")
    Column(modifier = Modifier.fillMaxSize()) {
        WidgetHeader(widget.title.ifBlank { "Habits" }, widget, palette)
        if (habits == null || habits.length() == 0) {
            Text("No habits configured", color = palette.textSecondary, fontSize = 13.sp)
            return
        }
        LazyColumn(verticalArrangement = Arrangement.spacedBy(7.dp)) {
            items(minOf(habits.length(), 10)) { idx ->
                val h = habits.optJSONObject(idx) ?: return@items
                val done = h.optBoolean("done_today", false)
                val name = h.optString("name", "Habit")
                val streak = h.optInt("streak", 0)
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(8.dp))
                        .clickable {
                            haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                            repo.interactWidget(pageId, widget.id, "toggle_habit", mapOf("index" to idx))
                        }
                        .padding(vertical = 3.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = if (done) "✓ $name" else "○ $name",
                        color = if (done) palette.positive else palette.textPrimary,
                        fontSize = 13.5.sp,
                        fontWeight = FontWeight.Medium,
                    )
                    if (streak > 0) {
                        Text("${streak}d", color = palette.accent, fontSize = 12.sp, fontWeight = FontWeight.Bold)
                    }
                }
            }
        }
    }
}

@Composable
fun CountdownWidgetContent(widget: NativeWidget, palette: ClerePalette) {
    val items = widget.data.optJSONArray("items") ?: widget.data.optJSONArray("countdowns")
    if (items == null || items.length() == 0) {
        Column(modifier = Modifier.fillMaxSize()) {
            WidgetHeader(widget.title.ifBlank { "Countdown" }, widget, palette)
            Text("No countdowns set", color = palette.textSecondary, fontSize = 13.sp)
        }
        return
    }
    Column(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.SpaceEvenly) {
        val count = minOf(items.length(), 4)
        for (i in 0 until count) {
            val c = items.optJSONObject(i) ?: continue
            val lbl = c.optString("label", c.optString("name", ""))
            val dateStr = c.optString("date_str", "")
            val daysTxt = c.optString("display", "${c.optInt("days", 0)}d")
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Column(modifier = Modifier.weight(1f).padding(end = 8.dp)) {
                    Text(lbl, color = palette.textPrimary, fontSize = 15.sp, fontWeight = FontWeight.ExtraBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    if (dateStr.isNotBlank()) {
                        Text(dateStr, color = palette.textSecondary, fontSize = 12.sp, maxLines = 1)
                    }
                }
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(8.dp))
                        .border(1.5.dp, palette.textPrimary.copy(alpha = 0.7f), RoundedCornerShape(8.dp))
                        .padding(horizontal = 10.dp, vertical = 5.dp)
                ) {
                    Text(daysTxt, color = palette.textPrimary, fontSize = 16.sp, fontWeight = FontWeight.ExtraBold)
                }
            }
            if (i < count - 1) {
                HorizontalDivider(color = palette.cardBorder.copy(alpha = 0.55f))
            }
        }
    }
}

@Composable
fun WorkdayWidgetContent(widget: NativeWidget, palette: ClerePalette) {
    val d = widget.data
    val bars = d.optJSONArray("bars")
    Column(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        WidgetHeader(widget.title.ifBlank { "Workday Progress" }, widget, palette)
        if (bars != null && bars.length() > 0) {
            for (i in 0 until minOf(bars.length(), 4)) {
                val b = bars.optJSONObject(i) ?: continue
                val pct = b.optDouble("pct", 0.0).toFloat().coerceIn(0f, 100f) / 100f
                Column {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text(b.optString("label", ""), color = palette.textPrimary, fontSize = 12.5.sp, fontWeight = FontWeight.SemiBold)
                        Text("${(pct * 100).toInt()}%", color = palette.textSecondary, fontSize = 12.sp)
                    }
                    Spacer(modifier = Modifier.height(4.dp))
                    LinearProgressIndicator(
                        progress = { pct },
                        color = palette.accent,
                        trackColor = palette.cardBorder,
                        modifier = Modifier.fillMaxWidth().height(6.dp).clip(RoundedCornerShape(999.dp)),
                    )
                }
            }
        } else {
            Text(d.optString("summary", "Workday"), color = palette.textPrimary, fontSize = 14.sp)
        }
    }
}

@Composable
fun QuoteWidgetContent(
    widget: NativeWidget,
    pageId: String,
    palette: ClerePalette,
    repo: BundleRepository,
) {
    val text = widget.data.optString("text", widget.data.optString("question", ""))
    Column(
        modifier = Modifier
            .fillMaxSize()
            .clickable { repo.interactWidget(pageId, widget.id, "next_quote") },
    ) {
        WidgetHeader(widget.title, widget, palette)
        Box(modifier = Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.Center) {
            Text(
                text = text.ifBlank { "Tap to load quote…" },
                color = palette.textPrimary,
                fontSize = (18f * widget.style.fontScale).sp,
                lineHeight = (24f * widget.style.fontScale).sp,
                fontStyle = FontStyle.Italic,
                fontWeight = FontWeight.Medium,
                textAlign = TextAlign.Center,
            )
        }
    }
}

@Composable
fun FeedsWidgetContent(widget: NativeWidget, palette: ClerePalette) {
    val items = widget.data.optJSONArray("items") ?: widget.data.optJSONArray("entries")
    Column(modifier = Modifier.fillMaxSize()) {
        if (items == null || items.length() == 0) {
            WidgetHeader(widget.title.ifBlank { "Headlines" }, widget, palette)
            Text("No feed items", color = palette.textSecondary, fontSize = 13.sp)
            return
        }
        val count = minOf(items.length(), 6)
        Column(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.SpaceEvenly) {
            for (idx in 0 until count) {
                val it = items.optJSONObject(idx) ?: continue
                val src = it.optString("source", "")
                val title = it.optString("title", "")
                val summary = it.optString("summary", "")
                Column(verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Row(
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        if (src.isNotBlank()) {
                            Box(
                                modifier = Modifier
                                    .clip(RoundedCornerShape(4.dp))
                                    .background(Color(0x33F59E0B))
                                    .padding(horizontal = 6.dp, vertical = 2.dp)
                            ) {
                                Text(
                                    text = src.uppercase(),
                                    color = Color(0xFFF59E0B),
                                    fontSize = 10.sp,
                                    fontWeight = FontWeight.ExtraBold,
                                    maxLines = 1,
                                )
                            }
                        }
                        Text(
                            text = title,
                            color = palette.textPrimary,
                            fontSize = 14.5.sp,
                            fontWeight = FontWeight.Bold,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                            modifier = Modifier.weight(1f),
                        )
                    }
                    if (summary.isNotBlank()) {
                        Text(
                            text = summary,
                            color = palette.textSecondary,
                            fontSize = 12.sp,
                            lineHeight = 16.sp,
                            maxLines = 2,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
                if (idx < count - 1) {
                    HorizontalDivider(color = palette.cardBorder.copy(alpha = 0.45f))
                }
            }
        }
    }
}

@Composable
fun StocksWidgetContent(widget: NativeWidget, palette: ClerePalette) {
    val quotes = widget.data.optJSONArray("quotes")
    Column(modifier = Modifier.fillMaxSize()) {
        if (quotes == null || quotes.length() == 0) {
            WidgetHeader(widget.title.ifBlank { "Markets" }, widget, palette)
            Text("No tickers configured", color = palette.textSecondary, fontSize = 13.sp)
            return
        }

        // Single-ticker Hero Card matching News & Markets (SPY / PANW / NVDA)
        if (quotes.length() == 1) {
            val q = quotes.optJSONObject(0) ?: return
            val sym = q.optString("symbol", "")
            val priceNum = q.optDouble("price", Double.NaN)
            val priceStr = q.optString("price_str", if (priceNum.isNaN()) "—" else "$${"%.2f".format(priceNum)}")
            val pct = if (q.has("pct")) q.optDouble("pct", 0.0) else q.optDouble("change_pct", 0.0)
            val isUp = pct >= 0.0
            val chgColor = if (isUp) palette.positive else palette.negative
            val sparkColor = Color(0xFFE68A3E)
            val histArr = q.optJSONArray("history")
            val pts = buildList {
                if (histArr != null) {
                    for (i in 0 until histArr.length()) {
                        val v = histArr.optDouble(i, Double.NaN)
                        if (!v.isNaN()) add(v.toFloat())
                    }
                }
            }

            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    text = sym,
                    color = palette.textPrimary,
                    fontSize = (18f * widget.style.fontScale).sp,
                    fontWeight = FontWeight.ExtraBold,
                )
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(999.dp))
                        .background(chgColor.copy(alpha = 0.16f))
                        .border(1.dp, chgColor.copy(alpha = 0.5f), RoundedCornerShape(999.dp))
                        .padding(horizontal = 8.dp, vertical = 3.dp)
                ) {
                    val arrow = if (isUp) "▲ +" else "▼ "
                    Text(
                        text = "$arrow${"%.2f".format(pct)}%",
                        color = chgColor,
                        fontSize = 12.sp,
                        fontWeight = FontWeight.Bold,
                    )
                }
            }
            Text(
                text = priceStr,
                color = palette.textPrimary,
                fontSize = (30f * widget.style.fontScale).sp,
                fontWeight = FontWeight.ExtraBold,
                modifier = Modifier.padding(top = 2.dp),
            )

            if (pts.size >= 2) {
                val minP = pts.minOrNull() ?: 0f
                val maxP = pts.maxOrNull() ?: 1f
                val span = (maxP - minP).coerceAtLeast(0.001f)
                Canvas(
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxWidth()
                        .padding(top = 8.dp)
                ) {
                    val stepX = size.width / (pts.size - 1)
                    val linePath = Path()
                    val fillPath = Path()
                    pts.forEachIndexed { idx, v ->
                        val x = idx * stepX
                        val y = size.height - ((v - minP) / span) * (size.height * 0.86f) - size.height * 0.06f
                        if (idx == 0) {
                            linePath.moveTo(x, y)
                            fillPath.moveTo(x, size.height)
                            fillPath.lineTo(x, y)
                        } else {
                            linePath.lineTo(x, y)
                            fillPath.lineTo(x, y)
                        }
                    }
                    fillPath.lineTo(size.width, size.height)
                    fillPath.close()
                    drawPath(fillPath, Brush.verticalGradient(listOf(sparkColor.copy(alpha = 0.28f), Color.Transparent)))
                    drawPath(linePath, sparkColor, style = Stroke(width = 3f, cap = StrokeCap.Round))
                }
            }
            return
        }

        WidgetHeader(widget.title.ifBlank { "Markets" }, widget, palette)
        LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(minOf(quotes.length(), 10)) { idx ->
                val q = quotes.optJSONObject(idx) ?: return@items
                val sym = q.optString("symbol", "")
                val priceNum = q.optDouble("price", Double.NaN)
                val price = q.optString("price_str", if (priceNum.isNaN()) "—" else "$${"%.2f".format(priceNum)}")
                val chg = if (q.has("pct")) q.optDouble("pct", 0.0) else q.optDouble("change_pct", 0.0)
                val chgColor = if (chg >= 0) palette.positive else palette.negative
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(sym, color = palette.textPrimary, fontSize = 14.sp, fontWeight = FontWeight.Bold)
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text(price, color = palette.textPrimary, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
                        Box(
                            modifier = Modifier
                                .clip(RoundedCornerShape(999.dp))
                                .background(chgColor.copy(alpha = 0.16f))
                                .padding(horizontal = 7.dp, vertical = 2.dp)
                        ) {
                            Text("${if (chg >= 0) "+" else ""}${"%.2f".format(chg)}%", color = chgColor, fontSize = 12.sp, fontWeight = FontWeight.Bold)
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun UptimeWidgetContent(widget: NativeWidget, palette: ClerePalette) {
    val results = widget.data.optJSONArray("results")
    Column(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        WidgetHeader(widget.title.ifBlank { "Uptime" }, widget, palette)
        if (results == null || results.length() == 0) {
            Text("No targets configured", color = palette.textSecondary, fontSize = 13.sp)
            return
        }
        for (i in 0 until minOf(results.length(), 8)) {
            val r = results.optJSONObject(i) ?: continue
            val ok = r.optBoolean("ok", r.optBoolean("up", false))
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Box(modifier = Modifier.size(8.dp).clip(CircleShape).background(if (ok) palette.positive else palette.negative))
                    Text(r.optString("name", r.optString("url", "")), color = palette.textPrimary, fontSize = 13.sp)
                }
                val ms = r.optInt("latency_ms", -1)
                Text(if (ms >= 0) "${ms}ms" else if (ok) "UP" else "DOWN", color = palette.textSecondary, fontSize = 12.sp)
            }
        }
    }
}

@Composable
fun GenericInfoWidgetContent(widget: NativeWidget, palette: ClerePalette) {
    val body = widget.data.optString("text", "")
        .ifBlank { widget.settings.optString("text", "") }
        .ifBlank { widget.data.optString("summary", "") }
    Column(modifier = Modifier.fillMaxSize()) {
        WidgetHeader(widget.title.ifBlank { widget.type.replace("_", " ") }, widget, palette)
        Text(
            text = body.ifBlank { "No content available" },
            color = palette.textPrimary,
            fontSize = (13.5f * widget.style.fontScale).sp,
            lineHeight = (19f * widget.style.fontScale).sp,
        )
    }
}
