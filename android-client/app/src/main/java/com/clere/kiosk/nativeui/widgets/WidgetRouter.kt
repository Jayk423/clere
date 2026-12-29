package com.clere.kiosk.nativeui.widgets

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.height
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.clere.kiosk.DeviceController
import com.clere.kiosk.nativeui.BundleRepository
import com.clere.kiosk.nativeui.ClereCard
import com.clere.kiosk.nativeui.ClerePalette
import com.clere.kiosk.nativeui.KioskBundle
import com.clere.kiosk.nativeui.NativePage
import com.clere.kiosk.nativeui.NativeWidget
import com.clere.kiosk.nativeui.parseHexColorOrNull

@Composable
fun RenderNativeWidget(
    widget: NativeWidget,
    page: NativePage,
    bundle: KioskBundle,
    palette: ClerePalette,
    repo: BundleRepository,
    controller: DeviceController,
    onRunTabletAction: (String) -> Unit,
    onOpenWebOverlay: (WebOverlaySpec) -> Unit = {},
) {
    // Games and specialized HTML widgets render cleanly via the single-widget WebView escape hatch
    if (widget.type == "kiosk_games" || widget.type == "qrcode") {
        WebWidgetSlot(
            pageId = page.id,
            widget = widget,
            palette = palette,
            repo = repo,
            controller = controller,
            onRunTabletAction = onRunTabletAction,
            onOpenWebOverlay = onOpenWebOverlay,
            modifier = Modifier.fillMaxSize(),
        )
        return
    }

    // Full-bleed camera widget skips default card padding; Photo keeps card header + rounded frame
    if (widget.type == "ha_camera") {
        ClereCard(
            style = widget.style,
            palette = palette,
            contentPadding = 0.dp,
            modifier = Modifier.fillMaxSize(),
        ) {
            HaCameraWidgetContent(widget, palette)
        }
        return
    }

    ClereCard(
        style = widget.style,
        palette = palette,
        contentPadding = if (widget.type in listOf("home_assistant", "philips_hue")) 10.dp else 14.dp,
        modifier = Modifier.fillMaxSize(),
    ) {
        when (widget.type) {
            "clock" -> ClockWidgetContent(widget, bundle.timezone, palette)
            "date" -> DateWidgetContent(widget, bundle.timezone, palette)
            "weather" -> WeatherWidgetContent(widget, palette)
            "hourly_weather" -> HourlyWeatherWidgetContent(widget, palette)
            "sun_moon_aqi" -> SunMoonAqiWidgetContent(widget, palette)
            "world_clock" -> WorldClockWidgetContent(widget, palette)
            "calendar" -> CalendarWidgetContent(widget, palette)
            "mini_calendar" -> MiniCalendarWidgetContent(widget, palette)
            "todos" -> TodosWidgetContent(widget, page.id, palette, repo)
            "habits" -> HabitsWidgetContent(widget, page.id, palette, repo)
            "countdown" -> CountdownWidgetContent(widget, palette)
            "workday" -> WorkdayWidgetContent(widget, palette)
            "quote" -> QuoteWidgetContent(widget, page.id, palette, repo)
            "feeds" -> FeedsWidgetContent(widget, palette)
            "stocks" -> StocksWidgetContent(widget, palette)
            "uptime" -> UptimeWidgetContent(widget, palette)
            "local_events" -> LocalEventsWidgetContent(widget, palette)
            "on_this_day" -> OnThisDayWidgetContent(widget, palette)
            "photo" -> PhotoWidgetContent(widget, palette)
            "home_assistant" -> HomeAssistantWidgetContent(widget, palette, repo)
            "philips_hue" -> PhilipsHueWidgetContent(widget, palette, repo)
            "kiosk_launcher" -> LauncherWidgetContent(widget, palette, controller, onRunTabletAction, onOpenWebOverlay)
            "ai_briefing", "ai_prompt", "text", "note", "sports" ->
                GenericInfoWidgetContent(widget, palette)
            else -> WebWidgetSlot(
                pageId = page.id,
                widget = widget,
                palette = palette,
                repo = repo,
                controller = controller,
                onRunTabletAction = onRunTabletAction,
                onOpenWebOverlay = onOpenWebOverlay,
                modifier = Modifier.fillMaxSize(),
            )
        }
    }
}

@Composable
fun WidgetHeader(
    title: String,
    widget: NativeWidget,
    palette: ClerePalette,
) {
    if (widget.style.hideHeader || title.isBlank()) return
    val txtColor = parseHexColorOrNull(widget.style.textColor) ?: palette.textSecondary
    Column {
        Text(
            text = title.uppercase(),
            color = txtColor,
            fontSize = (11f * widget.style.fontScale).sp,
            fontWeight = FontWeight.Bold,
            letterSpacing = 0.8.sp,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
        Spacer(modifier = Modifier.height(6.dp))
    }
}
