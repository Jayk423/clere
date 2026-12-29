package com.clere.kiosk.nativeui.widgets

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontWeight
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
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f)) {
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
}

@Composable
fun MiniCalendarWidgetContent(widget: NativeWidget, palette: ClerePalette) {
    val monthLabel = widget.data.optString("month_label", widget.title.ifBlank { "Calendar" })
    val weeks = widget.data.optJSONArray("weeks")
    val todayDay = widget.data.optInt("today_day", -1)
    Column(modifier = Modifier.fillMaxSize()) {
        WidgetHeader(monthLabel, widget, palette)
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            listOf("S", "M", "T", "W", "T", "F", "S").forEach { d ->
                Text(d, color = palette.textSecondary, fontSize = 11.sp, fontWeight = FontWeight.Bold)
            }
        }
        Spacer(modifier = Modifier.height(6.dp))
        if (weeks != null) {
            for (r in 0 until weeks.length()) {
                val row = weeks.optJSONArray(r) ?: continue
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(vertical = 2.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    for (c in 0 until row.length()) {
                        val dayVal = row.optInt(c, 0)
                        val isToday = dayVal > 0 && dayVal == todayDay
                        Box(
                            modifier = Modifier
                                .size(24.dp)
                                .clip(CircleShape)
                                .background(if (isToday) palette.accent else androidx.compose.ui.graphics.Color.Transparent),
                            contentAlignment = Alignment.Center,
                        ) {
                            Text(
                                text = if (dayVal > 0) dayVal.toString() else "",
                                color = if (isToday) androidx.compose.ui.graphics.Color.White else palette.textPrimary,
                                fontSize = 11.5.sp,
                                fontWeight = if (isToday) FontWeight.Bold else FontWeight.Normal,
                            )
                        }
                    }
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
    Column(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        WidgetHeader(widget.title.ifBlank { "Countdown" }, widget, palette)
        if (items == null || items.length() == 0) {
            Text("No countdowns set", color = palette.textSecondary, fontSize = 13.sp)
            return
        }
        for (i in 0 until minOf(items.length(), 5)) {
            val c = items.optJSONObject(i) ?: continue
            Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text(c.optString("label", c.optString("name", "")), color = palette.textPrimary, fontSize = 14.sp, fontWeight = FontWeight.Medium)
                Text(c.optString("display", "${c.optInt("days", 0)}d"), color = palette.accent, fontSize = 15.sp, fontWeight = FontWeight.Bold)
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
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(6.dp)
                            .clip(RoundedCornerShape(999.dp)),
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
    val author = widget.data.optString("author", widget.data.optString("category", ""))
    Column(
        modifier = Modifier
            .fillMaxSize()
            .clickable { repo.interactWidget(pageId, widget.id, "next_quote") },
        verticalArrangement = Arrangement.Center,
    ) {
        WidgetHeader(widget.title, widget, palette)
        Text(
            text = text.ifBlank { "Tap to load quote…" },
            color = palette.textPrimary,
            fontSize = (15f * widget.style.fontScale).sp,
            lineHeight = (21f * widget.style.fontScale).sp,
            fontWeight = FontWeight.Medium,
        )
        if (author.isNotBlank()) {
            Spacer(modifier = Modifier.height(8.dp))
            Text("— $author", color = palette.textSecondary, fontSize = 12.sp)
        }
    }
}

@Composable
fun FeedsWidgetContent(widget: NativeWidget, palette: ClerePalette) {
    val items = widget.data.optJSONArray("items") ?: widget.data.optJSONArray("entries")
    Column(modifier = Modifier.fillMaxSize()) {
        WidgetHeader(widget.title.ifBlank { "Headlines" }, widget, palette)
        if (items == null || items.length() == 0) {
            Text("No feed items", color = palette.textSecondary, fontSize = 13.sp)
            return
        }
        LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            items(minOf(items.length(), 10)) { idx ->
                val it = items.optJSONObject(idx) ?: return@items
                Column {
                    Text(
                        text = it.optString("title", ""),
                        color = palette.textPrimary,
                        fontSize = 13.sp,
                        fontWeight = FontWeight.SemiBold,
                        maxLines = 2,
                        overflow = TextOverflow.Ellipsis,
                    )
                    val src = it.optString("source", "")
                    if (src.isNotBlank()) {
                        Text(src, color = palette.textSecondary, fontSize = 11.sp)
                    }
                }
            }
        }
    }
}

@Composable
fun StocksWidgetContent(widget: NativeWidget, palette: ClerePalette) {
    val quotes = widget.data.optJSONArray("quotes")
    Column(modifier = Modifier.fillMaxSize()) {
        WidgetHeader(widget.title.ifBlank { "Markets" }, widget, palette)
        if (quotes == null || quotes.length() == 0) {
            Text("No tickers configured", color = palette.textSecondary, fontSize = 13.sp)
            return
        }

        // Single-ticker Hero Card with full-bleed sparkline area chart
        if (quotes.length() == 1) {
            val q = quotes.optJSONObject(0) ?: return
            val sym = q.optString("symbol", "")
            val name = q.optString("name", "")
            val priceNum = q.optDouble("price", Double.NaN)
            val priceStr = q.optString("price_str", if (priceNum.isNaN()) "—" else "$${"%.2f".format(priceNum)}")
            val pct = if (q.has("pct")) q.optDouble("pct", 0.0) else q.optDouble("change_pct", 0.0)
            val delta = q.optDouble("delta", Double.NaN)
            val isUp = pct >= 0.0
            val chgColor = if (isUp) palette.positive else palette.negative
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
                verticalAlignment = Alignment.Top,
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(
                        text = sym,
                        color = palette.textPrimary,
                        fontSize = (20f * widget.style.fontScale).sp,
                        fontWeight = FontWeight.Bold,
                    )
                    if (name.isNotBlank() && !name.equals(sym, ignoreCase = true)) {
                        Text(
                            text = name,
                            color = palette.textSecondary,
                            fontSize = 11.5.sp,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
                Column(horizontalAlignment = Alignment.End) {
                    Text(
                        text = priceStr,
                        color = palette.textPrimary,
                        fontSize = (24f * widget.style.fontScale).sp,
                        fontWeight = FontWeight.Bold,
                    )
                    Box(
                        modifier = Modifier
                            .clip(RoundedCornerShape(999.dp))
                            .background(chgColor.copy(alpha = 0.16f))
                            .padding(horizontal = 8.dp, vertical = 2.dp)
                    ) {
                        val sign = if (isUp) "+" else ""
                        val deltaTxt = if (!delta.isNaN()) " ($sign${"%.2f".format(delta)})" else ""
                        Text(
                            text = "$sign${"%.2f".format(pct)}%$deltaTxt",
                            color = chgColor,
                            fontSize = 12.sp,
                            fontWeight = FontWeight.Bold,
                        )
                    }
                }
            }

            if (pts.size >= 2) {
                val minP = pts.minOrNull() ?: 0f
                val maxP = pts.maxOrNull() ?: 1f
                val span = (maxP - minP).coerceAtLeast(0.001f)
                Canvas(
                    modifier = Modifier
                        .weight(1f)
                        .fillMaxWidth()
                        .padding(top = 10.dp)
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

                    drawPath(
                        path = fillPath,
                        brush = Brush.verticalGradient(
                            colors = listOf(chgColor.copy(alpha = 0.28f), Color.Transparent),
                        ),
                    )
                    drawPath(
                        path = linePath,
                        color = chgColor,
                        style = Stroke(width = 3f, cap = StrokeCap.Round),
                    )
                }
            }
            return
        }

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
                            Text(
                                text = "${if (chg >= 0) "+" else ""}${"%.2f".format(chg)}%",
                                color = chgColor,
                                fontSize = 12.sp,
                                fontWeight = FontWeight.Bold,
                            )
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
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Box(
                        modifier = Modifier
                            .size(8.dp)
                            .clip(CircleShape)
                            .background(if (ok) palette.positive else palette.negative)
                    )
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
