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
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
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
    val today = remember { java.time.LocalDate.now() }
    val ym = remember { java.time.YearMonth.of(today.year, today.monthValue) }
    val fallbackMonthLabel = remember(ym) {
        "${ym.month.name.lowercase().replaceFirstChar { it.uppercase() }} ${ym.year}"
    }
    val monthLabel = widget.data.optString("month_label", "").ifBlank { fallbackMonthLabel }
    val rawWeeks = widget.data.optJSONArray("weeks")
    val todayDay = widget.data.optInt("today_day", today.dayOfMonth)
    val dayHeaders = listOf("SU", "MO", "TU", "WE", "TH", "FR", "SA")

    val weeksGrid: List<List<Int>> = remember(rawWeeks, ym) {
        if (rawWeeks != null && rawWeeks.length() > 0) {
            buildList {
                for (r in 0 until rawWeeks.length()) {
                    val row = rawWeeks.optJSONArray(r) ?: continue
                    add(List(row.length()) { c -> row.optInt(c, 0) })
                }
            }
        } else {
            val firstDow = ym.atDay(1).dayOfWeek.value % 7 // Sunday = 0
            val daysInMonth = ym.lengthOfMonth()
            val cells = MutableList(firstDow) { 0 } + (1..daysInMonth).toList()
            val padded = cells + List((7 - (cells.size % 7)) % 7) { 0 }
            padded.chunked(7)
        }
    }

    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val scale = widget.style.fontScale
        val titleSp = (maxHeight.value * 0.095f * scale).coerceIn(17f, 28f).sp
        val hdrSp = (maxHeight.value * 0.062f * scale).coerceIn(11f, 17f).sp
        val numSp = (maxHeight.value * 0.075f * scale).coerceIn(14f, 24f).sp
        val isLarge = maxHeight >= 280.dp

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
                        fontWeight = FontWeight.ExtraBold,
                        textAlign = TextAlign.Center,
                        modifier = Modifier.weight(1f),
                    )
                }
            }
            weeksGrid.forEach { row ->
                Row(
                    modifier = Modifier.weight(1f).fillMaxWidth(),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    row.forEach { dayVal ->
                        val isToday = dayVal > 0 && dayVal == todayDay
                        Box(
                            modifier = Modifier.weight(1f),
                            contentAlignment = Alignment.Center,
                        ) {
                            Box(
                                modifier = Modifier
                                    .clip(RoundedCornerShape(8.dp))
                                    .background(if (isToday) palette.todayPillBg else Color.Transparent)
                                    .padding(horizontal = if (isLarge) 12.dp else 9.dp, vertical = if (isLarge) 6.dp else 3.dp),
                                contentAlignment = Alignment.Center,
                            ) {
                                Text(
                                    text = if (dayVal > 0) dayVal.toString() else "",
                                    color = if (isToday) palette.todayPillText else palette.textPrimary,
                                    fontSize = numSp,
                                    fontWeight = FontWeight.ExtraBold,
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun LocalEventsWidgetContent(
    widget: NativeWidget,
    palette: ClerePalette,
    pageId: String = "",
    repo: BundleRepository? = null,
) {
    val d = widget.data
    val loc = d.optString("location", widget.title.ifBlank { "Local Events" })
    val sourceSummary = d.optString("source_summary", "")
    val events = d.optJSONArray("events")
    var selectedIdx by remember { mutableStateOf<Int?>(null) }

    Column(modifier = Modifier.fillMaxSize()) {
        Row(
            modifier = Modifier.fillMaxWidth().padding(bottom = 10.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = loc.uppercase(),
                color = palette.textPrimary.copy(alpha = 0.82f),
                fontSize = 13.sp,
                fontWeight = FontWeight.ExtraBold,
                letterSpacing = 0.9.sp,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f),
            )
            if (sourceSummary.isNotBlank()) {
                Text(sourceSummary, color = palette.textSecondary, fontSize = 12.sp)
            }
        }

        if (events == null || events.length() == 0) {
            Text(d.optString("empty_hint", d.optString("error", "No upcoming local events")), color = palette.textSecondary, fontSize = 14.sp)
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

                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clip(RoundedCornerShape(8.dp))
                        .clickable { selectedIdx = idx }
                ) {
                    Row(
                        modifier = Modifier.fillMaxWidth().padding(vertical = 2.dp),
                        verticalAlignment = Alignment.Top,
                        horizontalArrangement = Arrangement.spacedBy(12.dp),
                    ) {
                        Column(modifier = Modifier.width(96.dp), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                            if (dateLbl.isNotBlank()) {
                                Box(
                                    modifier = Modifier
                                        .clip(RoundedCornerShape(6.dp))
                                        .background(Color(0xFFF8FAFC))
                                        .padding(horizontal = 8.dp, vertical = 3.dp)
                                ) {
                                    Text(
                                        text = dateLbl,
                                        color = Color(0xFF0F172A),
                                        fontSize = 12.sp,
                                        fontWeight = FontWeight.ExtraBold,
                                        maxLines = 1,
                                    )
                                }
                            }
                            if (timeLbl.isNotBlank()) {
                                Text(timeLbl, color = palette.textSecondary, fontSize = 12.sp, fontWeight = FontWeight.Medium, maxLines = 1)
                            }
                        }
                        Column(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                            Text(
                                text = title,
                                color = palette.textPrimary,
                                fontSize = (16f * widget.style.fontScale).sp,
                                fontWeight = FontWeight.ExtraBold,
                                maxLines = 2,
                                overflow = TextOverflow.Ellipsis,
                            )
                            val meta = buildList {
                                if (venue.isNotBlank()) add(venue)
                                if (cat.isNotBlank()) add(cat.uppercase())
                            }.joinToString(" · ")
                            if (meta.isNotBlank()) {
                                Text(meta, color = palette.textSecondary, fontSize = 12.5.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
                            }
                        }
                    }
                    if (idx < events.length() - 1) {
                        HorizontalDivider(modifier = Modifier.padding(top = 8.dp), color = palette.cardBorder.copy(alpha = 0.45f))
                    }
                }
            }
        }
    }

    val openIdx = selectedIdx
    if (openIdx != null && events != null) {
        LocalEventDetailModal(
            initialEvents = events,
            initialIndex = openIdx,
            location = loc,
            pageId = pageId,
            widgetId = widget.id,
            repo = repo,
            onDismiss = { selectedIdx = null },
        )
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
    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val count = minOf(items.length(), 4)
        val rowH = (maxHeight.value / count.coerceAtLeast(1))
        val titleSp = (rowH * 0.25f * widget.style.fontScale).coerceIn(16f, 24f).sp
        val subSp = (rowH * 0.16f * widget.style.fontScale).coerceIn(12f, 16f).sp
        val badgeSp = (rowH * 0.27f * widget.style.fontScale).coerceIn(18f, 26f).sp

        Column(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.SpaceEvenly) {
            for (i in 0 until count) {
                val c = items.optJSONObject(i) ?: continue
                val lbl = c.optString("label", c.optString("name", ""))
                val dateStr = c.optString("date_str", c.optString("date", ""))
                val daysNum = if (c.has("days_left")) c.optInt("days_left", 0) else c.optInt("days", 0)
                val daysTxt = c.optString("display", "").ifBlank { "${daysNum}d" }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Column(modifier = Modifier.weight(1f).padding(end = 10.dp)) {
                        Text(lbl, color = palette.textPrimary, fontSize = titleSp, fontWeight = FontWeight.ExtraBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        if (dateStr.isNotBlank()) {
                            Text(dateStr, color = palette.textSecondary, fontSize = subSp, maxLines = 1)
                        }
                    }
                    Box(
                        modifier = Modifier
                            .clip(RoundedCornerShape(10.dp))
                            .border(1.8.dp, palette.textPrimary.copy(alpha = 0.78f), RoundedCornerShape(10.dp))
                            .padding(horizontal = 12.dp, vertical = 6.dp)
                    ) {
                        Text(daysTxt, color = palette.textPrimary, fontSize = badgeSp, fontWeight = FontWeight.Black)
                    }
                }
                if (i < count - 1) {
                    HorizontalDivider(color = palette.cardBorder.copy(alpha = 0.55f))
                }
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
fun FeedsWidgetContent(
    widget: NativeWidget,
    palette: ClerePalette,
    repo: BundleRepository? = null,
    onOpenWebOverlay: (WebOverlaySpec) -> Unit = {},
) {
    val items = widget.data.optJSONArray("items") ?: widget.data.optJSONArray("entries")
    var selectedIdx by remember { mutableStateOf<Int?>(null) }

    Column(modifier = Modifier.fillMaxSize()) {
        if (items == null || items.length() == 0) {
            WidgetHeader(widget.title.ifBlank { "Headlines" }, widget, palette)
            Text("No feed items", color = palette.textSecondary, fontSize = 13.sp)
            return
        }
        val count = minOf(items.length(), 6)
        BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
            val rowH = maxHeight.value / count.coerceAtLeast(1)
            val titleSp = (rowH * 0.24f * widget.style.fontScale).coerceIn(15f, 21f).sp
            val sumSp = (rowH * 0.18f * widget.style.fontScale).coerceIn(12.5f, 16f).sp

            Column(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.SpaceEvenly) {
                for (idx in 0 until count) {
                    val it = items.optJSONObject(idx) ?: continue
                    val src = it.optString("source", "")
                    val title = it.optString("title", "")
                    val summary = it.optString("summary", "")
                    Column(
                        verticalArrangement = Arrangement.spacedBy(4.dp),
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(8.dp))
                            .clickable { selectedIdx = idx }
                            .padding(vertical = 2.dp),
                    ) {
                        Row(
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(10.dp),
                        ) {
                            if (src.isNotBlank()) {
                                Box(
                                    modifier = Modifier
                                        .clip(RoundedCornerShape(5.dp))
                                        .background(Color(0xFFE05A2B))
                                        .padding(horizontal = 7.dp, vertical = 3.dp)
                                ) {
                                    Text(
                                        text = src.uppercase(),
                                        color = Color.White,
                                        fontSize = 11.sp,
                                        fontWeight = FontWeight.ExtraBold,
                                        maxLines = 1,
                                    )
                                }
                            }
                            Text(
                                text = title,
                                color = palette.textPrimary,
                                fontSize = titleSp,
                                fontWeight = FontWeight.ExtraBold,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                                modifier = Modifier.weight(1f),
                            )
                        }
                        if (summary.isNotBlank()) {
                            Text(
                                text = summary,
                                color = palette.textSecondary,
                                fontSize = sumSp,
                                lineHeight = (sumSp.value * 1.28f).sp,
                                maxLines = 1,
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

    val openIdx = selectedIdx
    if (openIdx != null && items != null) {
        ArticleDetailModal(
            items = items,
            initialIndex = openIdx,
            repo = repo,
            onOpenUrl = { t, u -> onOpenWebOverlay(WebOverlaySpec(title = t, url = u)) },
            onDismiss = { selectedIdx = null },
        )
    }
}

@Composable
fun StocksWidgetContent(
    widget: NativeWidget,
    palette: ClerePalette,
    pageId: String = "",
    repo: BundleRepository? = null,
) {
    val quotes = widget.data.optJSONArray("quotes")
    var selectedIdx by remember { mutableStateOf<Int?>(null) }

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

            BoxWithConstraints(
                modifier = Modifier
                    .fillMaxSize()
                    .clickable { selectedIdx = 0 }
            ) {
                val cardMaxH = maxHeight.value
                val symSp = (cardMaxH * 0.11f * widget.style.fontScale).coerceIn(18f, 28f).sp
                val priceSp = minOf(cardMaxH * 0.30f, maxWidth.value * 0.165f)
                    .times(widget.style.fontScale)
                    .coerceIn(34f, 76f).sp

                Column(modifier = Modifier.fillMaxSize(), verticalArrangement = Arrangement.SpaceBetween) {
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(
                            text = sym,
                            color = palette.textPrimary,
                            fontSize = symSp,
                            fontWeight = FontWeight.Black,
                        )
                        Box(
                            modifier = Modifier
                                .clip(RoundedCornerShape(8.dp))
                                .background(chgColor.copy(alpha = 0.16f))
                                .border(1.dp, chgColor.copy(alpha = 0.55f), RoundedCornerShape(8.dp))
                                .padding(horizontal = 10.dp, vertical = 4.dp)
                        ) {
                            val arrow = if (isUp) "▲ +" else "▼ "
                            Text(
                                text = "$arrow${"%.2f".format(pct)}%",
                                color = chgColor,
                                fontSize = (symSp.value * 0.72f).coerceIn(13f, 18f).sp,
                                fontWeight = FontWeight.ExtraBold,
                            )
                        }
                    }

                    Text(
                        text = priceStr,
                        color = palette.textPrimary,
                        fontSize = priceSp,
                        fontWeight = FontWeight.Black,
                        letterSpacing = (-1.2).sp,
                        maxLines = 1,
                    )

                    if (pts.size >= 2) {
                        val minP = pts.minOrNull() ?: 0f
                        val maxP = pts.maxOrNull() ?: 1f
                        val span = (maxP - minP).coerceAtLeast(0.001f)
                        Canvas(
                            modifier = Modifier
                                .fillMaxWidth()
                                .height((cardMaxH * 0.28f).coerceIn(34f, 72f).dp)
                        ) {
                            val stepX = size.width / (pts.size - 1)
                            val linePath = Path()
                            val fillPath = Path()
                            pts.forEachIndexed { idx, v ->
                                val x = idx * stepX
                                val y = size.height - ((v - minP) / span) * (size.height * 0.82f) - size.height * 0.08f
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
                }
            }
        } else {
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
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(8.dp))
                            .clickable { selectedIdx = idx }
                            .padding(vertical = 3.dp),
                        horizontalArrangement = Arrangement.SpaceBetween,
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(sym, color = palette.textPrimary, fontSize = 15.sp, fontWeight = FontWeight.Bold)
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                            Text(price, color = palette.textPrimary, fontSize = 15.sp, fontWeight = FontWeight.SemiBold)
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

    val openIdx = selectedIdx
    if (openIdx != null && quotes != null) {
        StockDetailModal(
            quotes = quotes,
            initialIndex = openIdx,
            pageId = pageId,
            widgetId = widget.id,
            repo = repo,
            onDismiss = { selectedIdx = null },
        )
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
