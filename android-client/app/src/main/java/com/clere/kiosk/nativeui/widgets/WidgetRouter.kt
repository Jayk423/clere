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
import com.clere.kiosk.nativeui.resolveWidgetPalette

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
            HaCameraWidgetContent(widget, palette, page.id, repo)
        }
        return
    }

    val cardTitle = widget.title.ifBlank {
        widget.type.replace("_", " ").split(" ").joinToString(" ") { it.replaceFirstChar { c -> c.uppercase() } }
    }
    val wPalette = resolveWidgetPalette(palette, widget.style)
    ClereCard(
        style = widget.style,
        palette = palette,
        contentPadding = if (widget.type in listOf("home_assistant", "philips_hue")) 10.dp else 14.dp,
        title = cardTitle,
        modifier = Modifier.fillMaxSize(),
    ) {
        when (widget.type) {
            "clock" -> ClockWidgetContent(widget, bundle.timezone, wPalette)
            "date" -> DateWidgetContent(widget, bundle.timezone, wPalette)
            "weather" -> WeatherWidgetContent(widget, wPalette, page.id, repo)
            "hourly_weather" -> HourlyWeatherWidgetContent(widget, wPalette, page.id, repo)
            "sun_moon_aqi" -> SunMoonAqiWidgetContent(widget, wPalette, page.id, repo)
            "world_clock" -> WorldClockWidgetContent(widget, wPalette)
            "calendar" -> CalendarWidgetContent(widget, wPalette)
            "mini_calendar" -> MiniCalendarWidgetContent(widget, wPalette)
            "todos" -> TodosWidgetContent(widget, page.id, wPalette, repo)
            "habits" -> HabitsWidgetContent(widget, page.id, wPalette, repo)
            "countdown" -> CountdownWidgetContent(widget, wPalette)
            "workday" -> WorkdayWidgetContent(widget, wPalette)
            "quote" -> QuoteWidgetContent(widget, page.id, wPalette, repo)
            "feeds" -> FeedsWidgetContent(widget, wPalette, repo, onOpenWebOverlay)
            "stocks" -> StocksWidgetContent(widget, wPalette, page.id, repo)
            "uptime" -> UptimeWidgetContent(widget, wPalette)
            "local_events" -> LocalEventsWidgetContent(widget, wPalette, page.id, repo)
            "on_this_day" -> OnThisDayWidgetContent(widget, wPalette)
            "photo" -> PhotoWidgetContent(widget, wPalette)
            "home_assistant" -> HomeAssistantWidgetContent(widget, wPalette, repo)
            "philips_hue" -> PhilipsHueWidgetContent(widget, wPalette, repo)
            "kiosk_launcher" -> LauncherWidgetContent(widget, wPalette, controller, onRunTabletAction, onOpenWebOverlay)
            "ai_briefing", "ai_prompt", "text", "note", "sports" ->
                GenericInfoWidgetContent(widget, wPalette)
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
    if (palette.chromeStyle != com.clere.kiosk.nativeui.CardChromeStyle.STANDARD) return
    if (widget.style.hideHeader || title.isBlank()) return
    val txtColor = parseHexColorOrNull(widget.style.textColor) ?: palette.headerText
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
