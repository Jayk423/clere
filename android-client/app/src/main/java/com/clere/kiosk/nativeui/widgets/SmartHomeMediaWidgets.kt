package com.clere.kiosk.nativeui.widgets

import android.annotation.SuppressLint
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color as AndroidColor
import android.graphics.drawable.BitmapDrawable
import android.graphics.drawable.Drawable
import android.net.http.SslError
import android.webkit.JavascriptInterface
import android.webkit.SslErrorHandler
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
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
import androidx.compose.material.icons.rounded.Air
import androidx.compose.material.icons.rounded.Apps
import androidx.compose.material.icons.rounded.Bed
import androidx.compose.material.icons.rounded.Build
import androidx.compose.material.icons.rounded.Checklist
import androidx.compose.material.icons.rounded.ChevronRight
import androidx.compose.material.icons.rounded.Computer
import androidx.compose.material.icons.rounded.FitnessCenter
import androidx.compose.material.icons.rounded.Home
import androidx.compose.material.icons.rounded.Lightbulb
import androidx.compose.material.icons.rounded.Link
import androidx.compose.material.icons.rounded.Lock
import androidx.compose.material.icons.rounded.LockOpen
import androidx.compose.material.icons.rounded.MusicNote
import androidx.compose.material.icons.rounded.PowerSettingsNew
import androidx.compose.material.icons.rounded.Restaurant
import androidx.compose.material.icons.rounded.Thermostat
import androidx.compose.material.icons.rounded.Tv
import androidx.compose.material.icons.rounded.Videocam
import androidx.compose.material.icons.rounded.Weekend
import androidx.compose.material.icons.rounded.WbSunny
import androidx.compose.material3.Icon
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import com.clere.kiosk.DeviceController
import com.clere.kiosk.LocalTlsHelper
import com.clere.kiosk.Prefs
import com.clere.kiosk.nativeui.BundleRepository
import com.clere.kiosk.nativeui.ClerePalette
import com.clere.kiosk.nativeui.NativeWidget
import com.clere.kiosk.nativeui.decodeDataUriBitmap
import com.clere.kiosk.nativeui.parseHexColorOrNull
import org.json.JSONArray
import java.net.URLEncoder
import kotlin.math.ceil

private fun smartHomeIconFor(label: String, kindOrDomain: String): ImageVector {
    val l = label.lowercase()
    val d = kindOrDomain.lowercase()
    return when {
        "lock" in d || "lock" in l -> if ("unlock" in d) Icons.Rounded.LockOpen else Icons.Rounded.Lock
        "fan" in d || "fan" in l -> Icons.Rounded.Air
        "bed" in l || "loft" in l -> Icons.Rounded.Bed
        "dining" in l || "kitchen" in l -> Icons.Rounded.Restaurant
        "dojo" in l || "gym" in l -> Icons.Rounded.FitnessCenter
        "office" in l || "entertainment" in l || "tv" in l -> Icons.Rounded.Computer
        "living" in l -> Icons.Rounded.Weekend
        "all" in l -> Icons.Rounded.Home
        "light" in d || "light" in l || "lamp" in l -> Icons.Rounded.Lightbulb
        else -> Icons.Rounded.PowerSettingsNew
    }
}

private fun parseRgbColor(arr: JSONArray?): Color? {
    if (arr == null || arr.length() < 3) return null
    val r = arr.optInt(0, -1)
    val g = arr.optInt(1, -1)
    val b = arr.optInt(2, -1)
    if (r < 0 || g < 0 || b < 0) return null
    return Color(r.coerceIn(0, 255), g.coerceIn(0, 255), b.coerceIn(0, 255))
}

data class WebOverlaySpec(
    val title: String,
    val url: String,
    val autoOpenGame: String = "",
)

/** Tactile pill brightness slider matching Studio's slider bar across all dark & light themes. */
@Composable
private fun ClerePillSlider(
    valuePct: Float,
    isOn: Boolean,
    accentColor: Color,
    isFan: Boolean,
    palette: ClerePalette,
    onValueChange: (Float) -> Unit,
    onCommit: (Int) -> Unit,
    modifier: Modifier = Modifier,
) {
    val latestOnChange by rememberUpdatedState(onValueChange)
    val latestOnCommit by rememberUpdatedState(onCommit)
    val frac = (if (isOn) valuePct else 0f).coerceIn(0f, 100f) / 100f
    val pctTextColor = if (palette.isDark || palette.themeId == "antique_os") Color(0xE6FFFFFF) else Color(0xCC0F172A)
    BoxWithConstraints(
        modifier = modifier
            .fillMaxWidth()
            .height(40.dp)
            .clip(RoundedCornerShape(999.dp))
            .background(palette.sliderTrackBg)
            .border(1.dp, palette.innerTileBorder, RoundedCornerShape(999.dp))
            .pointerInput(Unit) {
                detectTapGestures { offset ->
                    val pct = ((offset.x / size.width.toFloat()) * 100f).coerceIn(1f, 100f)
                    latestOnChange(pct)
                    latestOnCommit(pct.toInt())
                }
            }
            .pointerInput(Unit) {
                var dragPct = valuePct
                detectHorizontalDragGestures(
                    onDragStart = { offset ->
                        dragPct = ((offset.x / size.width.toFloat()) * 100f).coerceIn(1f, 100f)
                        latestOnChange(dragPct)
                    },
                    onHorizontalDrag = { change, _ ->
                        change.consume()
                        dragPct = ((change.position.x / size.width.toFloat()) * 100f).coerceIn(1f, 100f)
                        latestOnChange(dragPct)
                    },
                    onDragEnd = { latestOnCommit(dragPct.toInt().coerceIn(1, 100)) },
                )
            }
    ) {
        val thumbSize = 32.dp
        val inset = 4.dp
        val minFillWidth = thumbSize + inset * 2
        val fillWidth = (minFillWidth + (maxWidth - minFillWidth).coerceAtLeast(0.dp) * frac).coerceAtMost(maxWidth)

        if (isOn && frac > 0.005f) {
            Box(
                modifier = Modifier
                    .fillMaxHeight()
                    .width(fillWidth)
                    .clip(RoundedCornerShape(999.dp))
                    .background(
                        Brush.horizontalGradient(
                            listOf(accentColor.copy(alpha = 0.55f), accentColor.copy(alpha = 0.94f))
                        )
                    ),
                contentAlignment = Alignment.CenterEnd,
            ) {
                Box(
                    modifier = Modifier
                        .padding(end = inset)
                        .size(thumbSize)
                        .clip(CircleShape)
                        .background(Color(0xFFF8FAFC)),
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        imageVector = if (isFan) Icons.Rounded.Air else Icons.Rounded.WbSunny,
                        contentDescription = null,
                        tint = Color(0xFF0F172A),
                        modifier = Modifier.size(18.dp),
                    )
                }
            }
            if (frac < 0.78f) {
                Text(
                    text = "${valuePct.toInt()}%",
                    color = pctTextColor,
                    fontSize = 12.5.sp,
                    fontWeight = FontWeight.ExtraBold,
                    modifier = Modifier
                        .align(Alignment.CenterEnd)
                        .padding(end = 14.dp),
                )
            }
        } else {
            Box(
                modifier = Modifier
                    .padding(start = inset)
                    .align(Alignment.CenterStart)
                    .size(thumbSize)
                    .clip(CircleShape)
                    .background(Color(0xFFF8FAFC)),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    imageVector = if (isFan) Icons.Rounded.Air else Icons.Rounded.WbSunny,
                    contentDescription = null,
                    tint = Color(0xFF0F172A),
                    modifier = Modifier.size(18.dp),
                )
            }
            Text(
                text = "0%",
                color = pctTextColor,
                fontSize = 12.5.sp,
                fontWeight = FontWeight.Bold,
                modifier = Modifier
                    .align(Alignment.CenterEnd)
                    .padding(end = 14.dp),
            )
        }
    }
}

@Composable
private fun ClereControlTile(
    label: String,
    subtitle: String,
    statusText: String,
    isOn: Boolean,
    toggleable: Boolean,
    supportsSlider: Boolean,
    sliderPct: Float,
    isFan: Boolean,
    icon: ImageVector,
    glowColor: Color,
    palette: ClerePalette,
    onToggle: (Boolean) -> Unit,
    onCardClick: (() -> Unit)? = null,
    onSliderChange: (Float) -> Unit,
    onSliderCommit: (Int) -> Unit,
    modifier: Modifier = Modifier,
) {
    val tileShape = RoundedCornerShape(18.dp)
    val isAntiqueActive = palette.themeId == "antique_os" && isOn
    val tileTextPrimary = if (isAntiqueActive) Color.White else palette.textPrimary
    val tileTextSecondary = if (isAntiqueActive) Color(0xFFDCE6FF) else palette.textSecondary
    val bgBrush = when {
        isAntiqueActive -> Brush.horizontalGradient(listOf(Color(0xFF0F1E8C), Color(0xFF1A2DB5)))
        isOn && palette.isDark -> Brush.verticalGradient(listOf(glowColor.copy(alpha = 0.28f), palette.innerTileBg))
        isOn && !palette.isDark -> Brush.horizontalGradient(listOf(glowColor.copy(alpha = 0.24f), palette.innerTileBg))
        else -> Brush.verticalGradient(listOf(palette.innerTileBg, palette.innerTileBg))
    }
    val borderColor = if (isOn) glowColor.copy(alpha = 0.72f) else palette.innerTileBorder

    Column(
        modifier = modifier
            .fillMaxSize()
            .clip(tileShape)
            .background(bgBrush)
            .border(if (isOn) 1.5.dp else 1.dp, borderColor, tileShape)
            .clickable(enabled = toggleable || onCardClick != null) {
                if (onCardClick != null) onCardClick() else onToggle(!isOn)
            }
            .padding(16.dp),
        verticalArrangement = Arrangement.SpaceBetween,
    ) {
        // Top row: Icon badge on left, Status + Switch on right
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween,
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Box(
                modifier = Modifier
                    .size(40.dp)
                    .clip(RoundedCornerShape(11.dp))
                    .background(if (isOn) glowColor.copy(alpha = 0.22f) else palette.sliderTrackBg)
                    .border(1.dp, if (isOn) glowColor.copy(alpha = 0.65f) else palette.innerTileBorder, RoundedCornerShape(11.dp)),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    imageVector = icon,
                    contentDescription = null,
                    tint = if (isOn) (if (isAntiqueActive) Color.White else glowColor) else tileTextPrimary.copy(alpha = 0.8f),
                    modifier = Modifier.size(21.dp),
                )
            }
            Row(
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                Text(
                    text = statusText,
                    color = if (isOn) (if (isAntiqueActive) Color(0xFFFBBF24) else glowColor) else tileTextSecondary,
                    fontSize = 13.sp,
                    fontWeight = FontWeight.Bold,
                    maxLines = 1,
                )
                if (toggleable) {
                    Switch(
                        checked = isOn,
                        onCheckedChange = onToggle,
                        colors = SwitchDefaults.colors(
                            checkedThumbColor = Color.White,
                            checkedTrackColor = glowColor,
                            checkedBorderColor = Color.Transparent,
                            uncheckedThumbColor = Color.White,
                            uncheckedTrackColor = if (palette.isDark) Color(0x38FFFFFF) else Color(0x330F172A),
                            uncheckedBorderColor = palette.innerTileBorder,
                        ),
                    )
                }
            }
        }

        // Middle: Bold Title + optional ROOM/ZONE subtitle
        Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Text(
                text = label,
                color = tileTextPrimary,
                fontSize = 19.sp,
                fontWeight = FontWeight.ExtraBold,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            if (subtitle.isNotBlank()) {
                Text(
                    text = subtitle.uppercase(),
                    color = tileTextSecondary,
                    fontSize = 10.5.sp,
                    fontWeight = FontWeight.Bold,
                    letterSpacing = 0.8.sp,
                    maxLines = 1,
                )
            }
        }

        // Bottom: Tactile Pill Slider or "Tap to turn on" action pill
        if (supportsSlider) {
            ClerePillSlider(
                valuePct = sliderPct,
                isOn = isOn,
                accentColor = glowColor,
                isFan = isFan,
                palette = palette,
                onValueChange = onSliderChange,
                onCommit = onSliderCommit,
            )
        } else {
            Box(
                modifier = Modifier
                    .fillMaxWidth()
                    .height(38.dp)
                    .clip(RoundedCornerShape(999.dp))
                    .background(if (isOn) glowColor.copy(alpha = 0.25f) else palette.sliderTrackBg)
                    .border(1.dp, if (isOn) glowColor.copy(alpha = 0.55f) else palette.innerTileBorder, RoundedCornerShape(999.dp)),
                contentAlignment = Alignment.Center,
            ) {
                Text(
                    text = if (isOn) "● Tap to turn off" else "● Tap to turn on",
                    color = if (isOn) tileTextPrimary else tileTextSecondary,
                    fontSize = 12.5.sp,
                    fontWeight = FontWeight.Bold,
                )
            }
        }
    }
}

@Composable
fun HomeAssistantWidgetContent(
    widget: NativeWidget,
    palette: ClerePalette,
    repo: BundleRepository? = null,
) {
    val haptic = LocalHapticFeedback.current
    val entities = widget.data.optJSONArray("entities") ?: widget.data.optJSONArray("items")
    if (entities == null || entities.length() == 0) {
        Column(modifier = Modifier.fillMaxSize()) {
            WidgetHeader(widget.title.ifBlank { "Home Assistant" }, widget, palette)
            Text(widget.data.optString("error", "No entities configured"), color = palette.textSecondary, fontSize = 13.sp)
        }
        return
    }
    val count = minOf(entities.length(), 12)
    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val cols = when {
            count >= 7 && maxWidth >= 820.dp -> 4
            count >= 3 && maxWidth >= 600.dp -> 3
            count >= 2 && maxWidth >= 360.dp -> 2
            else -> 1
        }
        val rows = ceil(count.toDouble() / cols).toInt().coerceAtLeast(1)

        Column(
            modifier = Modifier.fillMaxSize(),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            for (r in 0 until rows) {
                Row(
                    modifier = Modifier.weight(1f).fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    for (c in 0 until cols) {
                        val idx = r * cols + c
                        if (idx >= count) {
                            Spacer(modifier = Modifier.weight(1f))
                            continue
                        }
                        val ent = entities.optJSONObject(idx) ?: continue
                        val entityId = ent.optString("entity_id", "")
                        val label = ent.optString("label", ent.optString("name", entityId))
                        val value = ent.optString("value", ent.optString("state", ""))
                        val toggleable = ent.optBoolean("toggleable", true)
                        val serverOn = ent.optBoolean("is_on", value.equals("on", ignoreCase = true))
                        var optimisticOn by remember(entityId, serverOn) { mutableStateOf(serverOn) }
                        val supportsBri = ent.optBoolean("supports_brightness", false) || ent.optBoolean("supports_percentage", false)
                        val briPct = ent.optInt("brightness_pct", ent.optInt("percentage", 0))
                        var sliderVal by remember(entityId, briPct) { mutableFloatStateOf(briPct.toFloat()) }
                        val glow = parseRgbColor(ent.optJSONArray("rgb_color")) ?: palette.accent
                        val isFan = entityId.startsWith("fan.") || "fan" in label.lowercase()

                        Box(modifier = Modifier.weight(1f).fillMaxHeight()) {
                            ClereControlTile(
                                label = label,
                                subtitle = "",
                                statusText = if (optimisticOn && value.equals("Off", ignoreCase = true)) "On" else value,
                                isOn = optimisticOn,
                                toggleable = toggleable && entityId.isNotBlank(),
                                supportsSlider = supportsBri,
                                sliderPct = sliderVal,
                                isFan = isFan,
                                icon = smartHomeIconFor(label, entityId),
                                glowColor = glow,
                                palette = palette,
                                onToggle = { next ->
                                    haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                                    optimisticOn = next
                                    repo?.toggleHaEntity(entityId)
                                },
                                onSliderChange = { v ->
                                    sliderVal = v
                                    if (!optimisticOn) optimisticOn = true
                                },
                                onSliderCommit = { pct ->
                                    repo?.controlHaEntity(entityId, if (isFan) "percentage" else "brightness", pct)
                                },
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun PhilipsHueWidgetContent(
    widget: NativeWidget,
    palette: ClerePalette,
    repo: BundleRepository? = null,
) {
    val haptic = LocalHapticFeedback.current
    val items = widget.data.optJSONArray("items")
    var detailRoom by remember { mutableStateOf<Triple<String, String, Pair<Boolean, Int>>?>(null) }
    if (items == null || items.length() == 0) {
        Column(modifier = Modifier.fillMaxSize()) {
            WidgetHeader(widget.title.ifBlank { "Philips Hue" }, widget, palette)
            Text(widget.data.optString("error", "No Hue lights configured"), color = palette.textSecondary, fontSize = 13.sp)
        }
        return
    }
    val count = minOf(items.length(), 12)
    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        val cols = when {
            (count == 4 || count >= 7) && maxWidth >= 780.dp -> 4
            count >= 3 && maxWidth >= 560.dp -> 3
            count >= 2 && maxWidth >= 340.dp -> 2
            else -> 1
        }
        val rows = ceil(count.toDouble() / cols).toInt().coerceAtLeast(1)

        Column(
            modifier = Modifier.fillMaxSize(),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            for (r in 0 until rows) {
                Row(
                    modifier = Modifier.weight(1f).fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    for (c in 0 until cols) {
                        val idx = r * cols + c
                        if (idx >= count) {
                            Spacer(modifier = Modifier.weight(1f))
                            continue
                        }
                        val it = items.optJSONObject(idx) ?: continue
                        val itemId = it.optString("item_id", "")
                        val label = it.optString("label", "Light")
                        val kind = it.optString("kind", "room").replace("_", " ")
                        val value = it.optString("value", "")
                        val serverOn = it.optBoolean("is_on", false)
                        var optimisticOn by remember(itemId, serverOn) { mutableStateOf(serverOn) }
                        val supportsBri = it.optBoolean("supports_brightness", true)
                        val briPct = it.optInt("brightness_pct", 0)
                        var sliderVal by remember(itemId, briPct) { mutableFloatStateOf(briPct.toFloat()) }
                        val glow = parseRgbColor(it.optJSONArray("rgb_color")) ?: Color(0xFFF59E0B)

                        Box(modifier = Modifier.weight(1f).fillMaxHeight()) {
                            ClereControlTile(
                                label = label,
                                subtitle = kind,
                                statusText = if (optimisticOn) "On · ${sliderVal.toInt()}%" else "Off",
                                isOn = optimisticOn,
                                toggleable = itemId.isNotBlank(),
                                supportsSlider = supportsBri,
                                sliderPct = sliderVal,
                                isFan = false,
                                icon = smartHomeIconFor(label, kind),
                                glowColor = glow,
                                palette = palette,
                                onToggle = { next ->
                                    haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                                    optimisticOn = next
                                    repo?.toggleHueItem(itemId)
                                },
                                onCardClick = if (itemId.isNotBlank() && kind != "scene") {
                                    { detailRoom = Triple(itemId, label, Pair(optimisticOn, sliderVal.toInt())) }
                                } else null,
                                onSliderChange = { v ->
                                    sliderVal = v
                                    if (!optimisticOn) optimisticOn = true
                                },
                                onSliderCommit = { pct ->
                                    repo?.controlHueItem(itemId, "brightness", pct)
                                },
                            )
                        }
                    }
                }
            }
        }
    }

    val openRoom = detailRoom
    if (openRoom != null) {
        HueRoomDetailModal(
            itemId = openRoom.first,
            initialLabel = openRoom.second,
            initialOn = openRoom.third.first,
            initialBrightness = openRoom.third.second,
            repo = repo,
            onDismiss = { detailRoom = null },
        )
    }
}

@Composable
fun PhotoWidgetContent(widget: NativeWidget, palette: ClerePalette) {
    val dataUri = widget.data.optString("data_uri", "")
    val fit = widget.data.optString("fit", widget.settings.optString("fit", "cover"))
    val caption = widget.data.optString("caption", "")
    val bmp = remember(dataUri) { if (dataUri.isNotBlank()) decodeDataUriBitmap(dataUri) else null }

    Column(modifier = Modifier.fillMaxSize()) {
        WidgetHeader(widget.title, widget, palette)
        Box(
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth()
                .clip(RoundedCornerShape(12.dp))
                .background(Color(0x44000000))
        ) {
            if (bmp != null) {
                Image(
                    bitmap = bmp.asImageBitmap(),
                    contentDescription = caption,
                    contentScale = if (fit == "contain") ContentScale.Fit else ContentScale.Crop,
                    modifier = Modifier.fillMaxSize(),
                )
            } else {
                Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                    Text(widget.data.optString("empty_hint", "No photo"), color = palette.textSecondary, fontSize = 13.sp)
                }
            }
            if (caption.isNotBlank() && widget.settings.optBoolean("show_caption", true)) {
                Box(
                    modifier = Modifier
                        .align(Alignment.BottomCenter)
                        .fillMaxWidth()
                        .background(
                            Brush.verticalGradient(listOf(Color.Transparent, Color(0xCC000000)))
                        )
                        .padding(horizontal = 12.dp, vertical = 8.dp),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        text = caption,
                        color = Color.White,
                        fontSize = 12.5.sp,
                        fontWeight = FontWeight.SemiBold,
                        textAlign = TextAlign.Center,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
            }
        }
    }
}

@Composable
fun HaCameraWidgetContent(
    widget: NativeWidget,
    palette: ClerePalette,
    pageId: String = "",
    repo: BundleRepository? = null,
) {
    val dataUri = widget.data.optString("data_uri", "")
    val entityId = widget.data.optString("entity_id", widget.settings.optString("entity_id", ""))
    val fallbackName = entityId.substringAfter(".").replace("_", " ")
        .split(" ").joinToString(" ") { w -> w.replaceFirstChar { it.uppercase() } }
    val label = widget.title.ifBlank { widget.settings.optString("label", "") }.ifBlank { fallbackName }.ifBlank { "Camera" }
    val updated = widget.data.optString("captured_at", widget.data.optString("updated_at", ""))
    val bmp = remember(dataUri) { if (dataUri.isNotBlank()) decodeDataUriBitmap(dataUri) else null }
    var showModal by remember { mutableStateOf(false) }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .clickable { showModal = true }
    ) {
        if (bmp != null) {
            Image(
                bitmap = bmp.asImageBitmap(),
                contentDescription = label,
                contentScale = ContentScale.Crop,
                modifier = Modifier.fillMaxSize(),
            )
        } else {
            Box(modifier = Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
                Text(widget.data.optString("error", "Camera unavailable"), color = palette.textSecondary, fontSize = 13.sp)
            }
        }
        // Top-left dark pill with green live dot + actual camera name (matches Studio)
        Row(
            modifier = Modifier
                .align(Alignment.TopStart)
                .padding(10.dp)
                .clip(RoundedCornerShape(999.dp))
                .background(Color(0xB8090D16))
                .padding(horizontal = 10.dp, vertical = 5.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(6.dp),
        ) {
            Box(modifier = Modifier.size(7.dp).clip(CircleShape).background(Color(0xFF34D399)))
            Text(label, color = Color.White, fontSize = 12.sp, fontWeight = FontWeight.Bold, maxLines = 1)
        }
        // Subtle top-right expand badge indicating tap-to-enlarge
        Box(
            modifier = Modifier
                .align(Alignment.TopEnd)
                .padding(10.dp)
                .clip(RoundedCornerShape(999.dp))
                .background(Color(0x99090D16))
                .padding(horizontal = 8.dp, vertical = 4.dp),
        ) {
            Text("⤢", color = Color(0xFFE2E8F0), fontSize = 12.sp, fontWeight = FontWeight.Bold)
        }
        // Bottom-right timestamp pill
        if (updated.isNotBlank()) {
            Box(
                modifier = Modifier
                    .align(Alignment.BottomEnd)
                    .padding(10.dp)
                    .clip(RoundedCornerShape(999.dp))
                    .background(Color(0xB8090D16))
                    .padding(horizontal = 9.dp, vertical = 4.dp)
            ) {
                Text(updated, color = Color(0xFFE2E8F0), fontSize = 11.sp, fontWeight = FontWeight.SemiBold)
            }
        }
    }

    if (showModal) {
        CameraDetailModal(
            title = label,
            initialDataUri = dataUri,
            initialCapturedAt = updated,
            initialError = widget.data.optString("error", ""),
            pageId = pageId,
            widgetId = widget.id,
            repo = repo,
            onDismiss = { showModal = false },
        )
    }
}

@Composable
fun LauncherWidgetContent(
    widget: NativeWidget,
    palette: ClerePalette,
    controller: DeviceController? = null,
    onRunTabletAction: (String) -> Unit = {},
    onOpenWebOverlay: (WebOverlaySpec) -> Unit = {},
) {
    val haptic = LocalHapticFeedback.current
    val items = widget.settings.optJSONArray("items")
    if (items == null || items.length() == 0) {
        Column(modifier = Modifier.fillMaxSize()) {
            WidgetHeader(widget.title.ifBlank { "Launcher" }, widget, palette)
            Text("No launcher shortcuts", color = palette.textSecondary, fontSize = 13.sp)
        }
        return
    }
    val count = items.length()
    val iconTints = listOf(Color(0xFF38BDF8), Color(0xFFF59E0B), Color(0xFF34D399), Color(0xFFA78BFA), Color(0xFFF472B6), Color(0xFF60A5FA))

    BoxWithConstraints(modifier = Modifier.fillMaxSize()) {
        // 2x2 grid when wide (Home Hub), 1-column full-height stack when tall/narrow (Games & Apps)
        val cols = if (maxWidth > maxHeight * 1.35f && count >= 2) 2 else 1
        val rows = ceil(count.toDouble() / cols).toInt().coerceAtLeast(1)

        Column(
            modifier = Modifier.fillMaxSize(),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            for (r in 0 until rows) {
                Row(
                    modifier = Modifier.weight(1f).fillMaxWidth(),
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    for (c in 0 until cols) {
                        val idx = r * cols + c
                        if (idx >= count) {
                            Spacer(modifier = Modifier.weight(1f))
                            continue
                        }
                        val it = items.optJSONObject(idx) ?: continue
                        val label = it.optString("label", "App")
                        val sub = it.optString("subtitle", it.optString("description", ""))
                        val targetType = it.optString("target_type", it.optString("kind", "url")).trim().lowercase()
                        val pkg = it.optString("package", it.optString("package_name", "")).trim()
                        val tAction = it.optString("tablet_action", it.optString("action", "")).trim()
                        val targetUrl = it.optString("url", "").trim()
                        val iconName = it.optString("icon", if (targetType == "android_app") "app_icon" else "home").trim().lowercase()
                        val iconDataUri = it.optString("icon_data_uri", "").trim()
                        val accentRaw = it.optString("accent", "").trim().lowercase()
                        val tint = resolveLauncherAccent(accentRaw) ?: iconTints[idx % iconTints.size]

                        val context = LocalContext.current
                        val wantsAppIcon = (targetType == "android_app" || pkg.isNotBlank()) &&
                            (iconName.isBlank() || iconName == "app_icon")
                        val appBitmap = remember(pkg, iconDataUri, wantsAppIcon) {
                            when {
                                wantsAppIcon && pkg.isNotBlank() -> {
                                    loadInstalledAppIconBitmap(context, pkg)
                                        ?: if (iconDataUri.isNotBlank()) decodeDataUriBitmap(iconDataUri) else null
                                }
                                iconDataUri.isNotBlank() && iconName == "app_icon" -> decodeDataUriBitmap(iconDataUri)
                                else -> null
                            }
                        }

                        Row(
                            modifier = Modifier
                                .weight(1f)
                                .fillMaxHeight()
                                .clip(RoundedCornerShape(14.dp))
                                .background(palette.innerTileBg)
                                .border(1.dp, palette.innerTileBorder, RoundedCornerShape(14.dp))
                                .clickable {
                                    haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                                    when {
                                        targetType == "android_app" && pkg.isNotBlank() -> controller?.launchApp(pkg)
                                        targetType == "tablet_action" && tAction.isNotBlank() -> onRunTabletAction(tAction)
                                        targetUrl.isNotBlank() && targetUrl != "#" -> onOpenWebOverlay(WebOverlaySpec(title = label, url = targetUrl))
                                        pkg.isNotBlank() -> controller?.launchApp(pkg)
                                        tAction.isNotBlank() -> onRunTabletAction(tAction)
                                    }
                                }
                                .padding(horizontal = 14.dp, vertical = 10.dp),
                            verticalAlignment = Alignment.CenterVertically,
                            horizontalArrangement = Arrangement.spacedBy(12.dp),
                        ) {
                            if (appBitmap != null) {
                                Image(
                                    bitmap = appBitmap.asImageBitmap(),
                                    contentDescription = label,
                                    contentScale = ContentScale.Crop,
                                    modifier = Modifier
                                        .size(40.dp)
                                        .clip(RoundedCornerShape(10.dp)),
                                )
                            } else {
                                Box(
                                    modifier = Modifier
                                        .size(40.dp)
                                        .clip(RoundedCornerShape(10.dp))
                                        .background(tint.copy(alpha = 0.18f)),
                                    contentAlignment = Alignment.Center,
                                ) {
                                    Icon(
                                        imageVector = resolveLauncherIcon(iconName),
                                        contentDescription = null,
                                        tint = tint,
                                        modifier = Modifier.size(21.dp),
                                    )
                                }
                            }
                            Column(modifier = Modifier.weight(1f)) {
                                Text(
                                    text = label,
                                    color = palette.textPrimary,
                                    fontSize = 15.sp,
                                    fontWeight = FontWeight.Bold,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                                if (sub.isNotBlank()) {
                                    Text(
                                        text = sub,
                                        color = palette.textSecondary,
                                        fontSize = 12.sp,
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis,
                                    )
                                }
                            }
                            Icon(
                                imageVector = Icons.Rounded.ChevronRight,
                                contentDescription = null,
                                tint = palette.textSecondary,
                                modifier = Modifier.size(20.dp),
                            )
                        }
                    }
                }
            }
        }
    }
}

private fun loadInstalledAppIconBitmap(context: android.content.Context, pkg: String): Bitmap? {
    return try {
        val drawable: Drawable = context.packageManager.getApplicationIcon(pkg)
        if (drawable is BitmapDrawable && drawable.bitmap != null) {
            drawable.bitmap
        } else {
            val size = 96
            val bmp = Bitmap.createBitmap(size, size, Bitmap.Config.ARGB_8888)
            val canvas = Canvas(bmp)
            drawable.setBounds(0, 0, size, size)
            drawable.draw(canvas)
            bmp
        }
    } catch (_: Exception) {
        null
    }
}

private fun resolveLauncherIcon(name: String): ImageVector = when (name.trim().lowercase()) {
    "home", "ha", "clere" -> Icons.Rounded.Home
    "sofa" -> Icons.Rounded.Weekend
    "bed" -> Icons.Rounded.Bed
    "light" -> Icons.Rounded.Lightbulb
    "thermostat" -> Icons.Rounded.Thermostat
    "checklist" -> Icons.Rounded.Checklist
    "tv" -> Icons.Rounded.Tv
    "music" -> Icons.Rounded.MusicNote
    "lock" -> Icons.Rounded.Lock
    "camera" -> Icons.Rounded.Videocam
    "wrench" -> Icons.Rounded.Build
    "link" -> Icons.Rounded.Link
    else -> Icons.Rounded.Apps
}

private fun resolveLauncherAccent(raw: String): Color? {
    val s = raw.trim().lowercase()
    if (s.isBlank()) return null
    return when (s) {
        "sky", "cyan" -> Color(0xFF38BDF8)
        "blue" -> Color(0xFF60A5FA)
        "indigo" -> Color(0xFF818CF8)
        "violet", "purple" -> Color(0xFFA78BFA)
        "emerald", "green" -> Color(0xFF34D399)
        "teal" -> Color(0xFF2DD4BF)
        "amber", "yellow" -> Color(0xFFF59E0B)
        "orange" -> Color(0xFFFB923C)
        "rose", "pink", "red" -> Color(0xFFF472B6)
        "slate", "gray", "neutral" -> Color(0xFF94A3B8)
        else -> parseHexColorOrNull(s)
    }
}

@SuppressLint("SetJavaScriptEnabled")
@Composable
fun WebWidgetSlot(
    pageId: String,
    widget: NativeWidget,
    palette: ClerePalette,
    repo: BundleRepository,
    controller: DeviceController,
    onRunTabletAction: (String) -> Unit,
    onOpenWebOverlay: (WebOverlaySpec) -> Unit = {},
    modifier: Modifier = Modifier,
) {
    val context = LocalContext.current
    val prefs = remember(context) { Prefs(context) }
    val latestOpenOverlay by rememberUpdatedState(onOpenWebOverlay)
    val devQ = if (prefs.deviceId.isNotBlank()) "&device=${URLEncoder.encode(prefs.deviceId, "UTF-8")}" else ""

    BoxWithConstraints(
        modifier = modifier.clip(RoundedCornerShape(palette.cardRadius))
    ) {
        val vw = maxWidth.value.toInt().coerceIn(200, 3840)
        val vh = maxHeight.value.toInt().coerceIn(160, 2160)
        val url = remember(pageId, widget.id, devQ, vw, vh) {
            repo.resolveServerUrl(
                "/api/kiosk/v2/widget/${URLEncoder.encode(pageId, "UTF-8")}/${URLEncoder.encode(widget.id, "UTF-8")}.html?vw=$vw&vh=$vh&dpr=1$devQ"
            )
        }
        val kioskUrl = remember(devQ) {
            repo.resolveServerUrl("/kiosk/${if (devQ.isNotBlank()) "?${devQ.removePrefix("&")}" else ""}")
        }

        AndroidView(
            factory = { ctx ->
                WebView(ctx).apply {
                    setBackgroundColor(AndroidColor.TRANSPARENT)
                    settings.javaScriptEnabled = true
                    settings.domStorageEnabled = true
                    settings.useWideViewPort = true
                    settings.loadWithOverviewMode = true
                    settings.mixedContentMode = WebSettings.MIXED_CONTENT_ALWAYS_ALLOW
                    webViewClient = object : WebViewClient() {
                        override fun onReceivedSslError(view: WebView?, handler: SslErrorHandler?, error: SslError?) {
                            if (LocalTlsHelper.matchesPinnedWebViewCert(prefs, error)) handler?.proceed() else handler?.cancel()
                        }

                        override fun onPageFinished(view: WebView?, url: String?) {
                            super.onPageFinished(view, url)
                            view?.evaluateJavascript(
                                """
                                (function(){
                                  if (window.__clereNativeBridgeLoaded) return;
                                  window.__clereNativeBridgeLoaded = true;
                                  window.addEventListener('message', function(ev) {
                                    var d = ev && ev.data;
                                    if (!d || typeof d !== 'object') return;
                                    if (d.type === 'kiosk-games-open' && window.clereAndroid && window.clereAndroid.openGame) {
                                      window.clereAndroid.openGame(String(d.game || 'wordle'));
                                    }
                                  });
                                })();
                                """.trimIndent(),
                                null,
                            )
                        }
                    }
                    addJavascriptInterface(
                        object {
                            @JavascriptInterface fun isNativeKiosk(): Boolean = true
                            @JavascriptInterface fun isDeviceOwner(): Boolean = controller.isDeviceOwner()
                            @JavascriptInterface fun launchApp(pkg: String): Boolean = controller.launchApp(pkg)
                            @JavascriptInterface fun runAction(act: String): Boolean {
                                onRunTabletAction(act)
                                return true
                            }
                            @JavascriptInterface fun openGame(gameId: String) {
                                val gUrl = repo.resolveServerUrl("/api/kiosk/game/${URLEncoder.encode(gameId, "UTF-8")}")
                                post {
                                    latestOpenOverlay(
                                        WebOverlaySpec(
                                            title = gameId.replace("_", " ").replaceFirstChar { it.uppercase() },
                                            url = gUrl,
                                            autoOpenGame = "",
                                        )
                                    )
                                }
                            }
                        },
                        "clereAndroid",
                    )
                    tag = url
                    loadUrl(url)
                }
            },
            update = { wv ->
                if (wv.tag != url) {
                    wv.tag = url
                    wv.loadUrl(url)
                }
            },
            modifier = Modifier.fillMaxSize(),
        )
    }
}

@SuppressLint("SetJavaScriptEnabled")
@Composable
fun InAppWebOverlay(
    spec: WebOverlaySpec,
    repo: BundleRepository,
    controller: DeviceController,
    onRunTabletAction: (String) -> Unit,
    onClose: () -> Unit,
) {
    val context = LocalContext.current
    val prefs = remember(context) { Prefs(context) }
    val resolvedUrl = remember(spec.url) { repo.resolveServerUrl(spec.url) }
    var webViewRef by remember { mutableStateOf<WebView?>(null) }
    var canGoBack by remember { mutableStateOf(false) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(Color(0xFF090D16))
    ) {
        // Compact native overlay header bar (controls kept on left, clear of the top-right 5-tap Admin PIN corner)
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .height(48.dp)
                .background(Color(0xFF111827))
                .padding(horizontal = 14.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Box(
                modifier = Modifier
                    .clip(RoundedCornerShape(8.dp))
                    .background(Color(0xFF2563EB))
                    .clickable { onClose() }
                    .padding(horizontal = 14.dp, vertical = 6.dp)
            ) {
                Text("✕ Close", color = Color.White, fontSize = 13.sp, fontWeight = FontWeight.Bold)
            }
            if (canGoBack) {
                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(8.dp))
                        .background(Color(0x26FFFFFF))
                        .clickable {
                            val wv = webViewRef
                            if (wv != null && wv.canGoBack()) wv.goBack() else onClose()
                        }
                        .padding(horizontal = 12.dp, vertical = 6.dp)
                ) {
                    Text("← Back", color = Color.White, fontSize = 13.sp, fontWeight = FontWeight.Bold)
                }
            }
            Text(
                text = spec.title.ifBlank { resolvedUrl },
                color = Color(0xFFF8FAFC),
                fontSize = 15.sp,
                fontWeight = FontWeight.Bold,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f),
            )
        }

        AndroidView(
            factory = { ctx ->
                WebView(ctx).apply {
                    setBackgroundColor(AndroidColor.parseColor("#090d16"))
                    settings.javaScriptEnabled = true
                    settings.domStorageEnabled = true
                    settings.useWideViewPort = true
                    settings.loadWithOverviewMode = true
                    settings.mediaPlaybackRequiresUserGesture = false
                    settings.mixedContentMode = WebSettings.MIXED_CONTENT_ALWAYS_ALLOW
                    webViewClient = object : WebViewClient() {
                        override fun onReceivedSslError(view: WebView?, handler: SslErrorHandler?, error: SslError?) {
                            if (LocalTlsHelper.matchesPinnedWebViewCert(prefs, error)) handler?.proceed() else handler?.cancel()
                        }

                        override fun onPageFinished(view: WebView?, url: String?) {
                            super.onPageFinished(view, url)
                            canGoBack = view?.canGoBack() == true
                            if (spec.autoOpenGame.isNotBlank()) {
                                val g = spec.autoOpenGame.replace("'", "")
                                view?.evaluateJavascript(
                                    "setTimeout(function(){ window.KioskGames && window.KioskGames.open && window.KioskGames.open('$g'); }, 350);",
                                    null,
                                )
                            }
                        }

                        override fun doUpdateVisitedHistory(view: WebView?, url: String?, isReload: Boolean) {
                            super.doUpdateVisitedHistory(view, url, isReload)
                            canGoBack = view?.canGoBack() == true
                        }
                    }
                    addJavascriptInterface(
                        object {
                            @JavascriptInterface fun isNativeKiosk(): Boolean = true
                            @JavascriptInterface fun isDeviceOwner(): Boolean = controller.isDeviceOwner()
                            @JavascriptInterface fun launchApp(pkg: String): Boolean = controller.launchApp(pkg)
                            @JavascriptInterface fun runAction(act: String): Boolean {
                                onRunTabletAction(act)
                                return true
                            }
                        },
                        "clereAndroid",
                    )
                    loadUrl(resolvedUrl)
                    webViewRef = this
                }
            },
            modifier = Modifier.weight(1f).fillMaxWidth(),
        )
    }
}
