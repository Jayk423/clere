package com.clere.kiosk.nativeui.widgets

import android.annotation.SuppressLint
import android.graphics.Color as AndroidColor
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
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.text.font.FontWeight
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
import java.net.URLEncoder

@Composable
fun HomeAssistantWidgetContent(
    widget: NativeWidget,
    palette: ClerePalette,
    repo: BundleRepository,
) {
    val haptic = LocalHapticFeedback.current
    val entities = widget.data.optJSONArray("entities") ?: widget.data.optJSONArray("items")
    Column(modifier = Modifier.fillMaxSize()) {
        WidgetHeader(widget.title.ifBlank { "Home Assistant" }, widget, palette)
        if (entities == null || entities.length() == 0) {
            Text(widget.data.optString("error", "No entities configured"), color = palette.textSecondary, fontSize = 13.sp)
            return
        }
        val count = minOf(entities.length(), 18)
        BoxWithConstraints(modifier = Modifier.weight(1f).fillMaxWidth()) {
            val cols = when {
                count <= 2 -> 1
                maxWidth >= 760.dp -> 3
                maxWidth >= 420.dp -> 2
                else -> 1
            }
            LazyVerticalGrid(
                columns = GridCells.Fixed(cols),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
                modifier = Modifier.fillMaxSize(),
            ) {
                items(count) { idx ->
                    val ent = entities.optJSONObject(idx) ?: return@items
                    val entityId = ent.optString("entity_id", "")
                    val label = ent.optString("label", ent.optString("name", entityId))
                    val value = ent.optString("value", ent.optString("state", ""))
                    val toggleable = ent.optBoolean("toggleable", false)
                    val serverOn = ent.optBoolean("is_on", value.equals("on", ignoreCase = true))
                    var optimisticOn by remember(entityId, serverOn) { mutableStateOf(serverOn) }
                    val supportsBri = ent.optBoolean("supports_brightness", false)
                    val briPct = ent.optInt("brightness_pct", -1)
                    val tileBg = if (optimisticOn) {
                        palette.accent.copy(alpha = if (palette.isDark) 0.22f else 0.14f)
                    } else {
                        if (palette.isDark) Color(0x26FFFFFF) else Color(0x140F172A)
                    }
                    val tileBorder = if (optimisticOn) {
                        palette.accent.copy(alpha = 0.48f)
                    } else {
                        palette.cardBorder
                    }

                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(14.dp))
                            .background(tileBg)
                            .border(1.dp, tileBorder, RoundedCornerShape(14.dp))
                            .clickable(enabled = toggleable && entityId.isNotBlank()) {
                                haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                                optimisticOn = !optimisticOn
                                repo.toggleHaEntity(entityId)
                            }
                            .padding(horizontal = 14.dp, vertical = 12.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(modifier = Modifier.weight(1f).padding(end = 8.dp)) {
                                Text(
                                    text = label,
                                    color = palette.textPrimary,
                                    fontSize = (14.5f * widget.style.fontScale).sp,
                                    fontWeight = FontWeight.SemiBold,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                )
                                Text(
                                    text = if (optimisticOn && value.equals("Off", ignoreCase = true)) "On" else value,
                                    color = if (optimisticOn) palette.accent else palette.textSecondary,
                                    fontSize = (12f * widget.style.fontScale).sp,
                                    fontWeight = FontWeight.Medium,
                                    maxLines = 1,
                                )
                            }
                            if (toggleable && entityId.isNotBlank()) {
                                Switch(
                                    checked = optimisticOn,
                                    onCheckedChange = { next ->
                                        haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                                        optimisticOn = next
                                        repo.toggleHaEntity(entityId)
                                    },
                                    colors = SwitchDefaults.colors(
                                        checkedThumbColor = Color.White,
                                        checkedTrackColor = palette.accent,
                                        checkedBorderColor = Color.Transparent,
                                        uncheckedThumbColor = if (palette.isDark) Color(0xDDF8FAFC) else Color.White,
                                        uncheckedTrackColor = if (palette.isDark) Color(0x33FFFFFF) else Color(0x330F172A),
                                        uncheckedBorderColor = palette.cardBorder,
                                    ),
                                )
                            }
                        }
                        if (supportsBri && optimisticOn && entityId.isNotBlank()) {
                            var sliderVal by remember(entityId, briPct) {
                                mutableFloatStateOf((if (briPct > 0) briPct else 50).toFloat())
                            }
                            Slider(
                                value = sliderVal,
                                onValueChange = { sliderVal = it },
                                onValueChangeFinished = {
                                    repo.controlHaEntity(entityId, "brightness", sliderVal.toInt())
                                },
                                valueRange = 1f..100f,
                                colors = SliderDefaults.colors(
                                    thumbColor = Color.White,
                                    activeTrackColor = palette.accent,
                                    inactiveTrackColor = if (palette.isDark) Color(0x2EFFFFFF) else Color(0x240F172A),
                                    activeTickColor = Color.Transparent,
                                    inactiveTickColor = Color.Transparent,
                                ),
                                modifier = Modifier.height(26.dp),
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
    repo: BundleRepository,
) {
    val haptic = LocalHapticFeedback.current
    val items = widget.data.optJSONArray("items")
    Column(modifier = Modifier.fillMaxSize()) {
        WidgetHeader(widget.title.ifBlank { "Philips Hue" }, widget, palette)
        if (items == null || items.length() == 0) {
            Text(widget.data.optString("error", "No Hue lights configured"), color = palette.textSecondary, fontSize = 13.sp)
            return
        }
        val count = minOf(items.length(), 14)
        BoxWithConstraints(modifier = Modifier.weight(1f).fillMaxWidth()) {
            val cols = when {
                count <= 2 -> 1
                maxWidth >= 760.dp -> 3
                maxWidth >= 420.dp -> 2
                else -> 1
            }
            LazyVerticalGrid(
                columns = GridCells.Fixed(cols),
                horizontalArrangement = Arrangement.spacedBy(10.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
                modifier = Modifier.fillMaxSize(),
            ) {
                items(count) { idx ->
                    val it = items.optJSONObject(idx) ?: return@items
                    val itemId = it.optString("item_id", "")
                    val label = it.optString("label", "Light")
                    val value = it.optString("value", "")
                    val serverOn = it.optBoolean("is_on", false)
                    var optimisticOn by remember(itemId, serverOn) { mutableStateOf(serverOn) }
                    val supportsBri = it.optBoolean("supports_brightness", false)
                    val briPct = it.optInt("brightness_pct", -1)
                    val tileBg = if (optimisticOn) {
                        palette.accent.copy(alpha = if (palette.isDark) 0.22f else 0.14f)
                    } else {
                        if (palette.isDark) Color(0x26FFFFFF) else Color(0x140F172A)
                    }

                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(14.dp))
                            .background(tileBg)
                            .border(1.dp, if (optimisticOn) palette.accent.copy(alpha = 0.48f) else palette.cardBorder, RoundedCornerShape(14.dp))
                            .clickable(enabled = itemId.isNotBlank()) {
                                haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                                optimisticOn = !optimisticOn
                                repo.toggleHueItem(itemId)
                            }
                            .padding(horizontal = 14.dp, vertical = 12.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(modifier = Modifier.weight(1f).padding(end = 8.dp)) {
                                Text(label, color = palette.textPrimary, fontSize = 14.5.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                Text(value, color = if (optimisticOn) palette.accent else palette.textSecondary, fontSize = 12.sp, maxLines = 1)
                            }
                            if (itemId.isNotBlank()) {
                                Switch(
                                    checked = optimisticOn,
                                    onCheckedChange = { next ->
                                        haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                                        optimisticOn = next
                                        repo.toggleHueItem(itemId)
                                    },
                                    colors = SwitchDefaults.colors(
                                        checkedThumbColor = Color.White,
                                        checkedTrackColor = palette.accent,
                                        checkedBorderColor = Color.Transparent,
                                        uncheckedThumbColor = if (palette.isDark) Color(0xDDF8FAFC) else Color.White,
                                        uncheckedTrackColor = if (palette.isDark) Color(0x33FFFFFF) else Color(0x330F172A),
                                        uncheckedBorderColor = palette.cardBorder,
                                    ),
                                )
                            }
                        }
                        if (supportsBri && optimisticOn && itemId.isNotBlank()) {
                            var sliderVal by remember(itemId, briPct) {
                                mutableFloatStateOf((if (briPct > 0) briPct else 50).toFloat())
                            }
                            Slider(
                                value = sliderVal,
                                onValueChange = { sliderVal = it },
                                onValueChangeFinished = {
                                    repo.controlHueItem(itemId, "brightness", sliderVal.toInt())
                                },
                                valueRange = 1f..100f,
                                colors = SliderDefaults.colors(
                                    thumbColor = Color.White,
                                    activeTrackColor = palette.accent,
                                    inactiveTrackColor = if (palette.isDark) Color(0x2EFFFFFF) else Color(0x240F172A),
                                    activeTickColor = Color.Transparent,
                                    inactiveTickColor = Color.Transparent,
                                ),
                                modifier = Modifier.height(26.dp),
                            )
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun PhotoWidgetContent(widget: NativeWidget, palette: ClerePalette) {
    val dataUri = widget.data.optString("data_uri", "")
    val fit = widget.data.optString("fit", widget.settings.optString("fit", "cover"))
    val caption = widget.data.optString("caption", "")
    val bmp = remember(dataUri) { if (dataUri.isNotBlank()) decodeDataUriBitmap(dataUri) else null }

    Box(modifier = Modifier.fillMaxSize()) {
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
                    .align(Alignment.BottomStart)
                    .fillMaxWidth()
                    .background(Color(0x88000000))
                    .padding(horizontal = 10.dp, vertical = 6.dp)
            ) {
                Text(caption, color = Color.White, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
    }
}

@Composable
fun HaCameraWidgetContent(widget: NativeWidget, palette: ClerePalette) {
    val dataUri = widget.data.optString("data_uri", "")
    val label = widget.data.optString("label", widget.title.ifBlank { "Camera" })
    val updated = widget.data.optString("updated_at", "")
    val bmp = remember(dataUri) { if (dataUri.isNotBlank()) decodeDataUriBitmap(dataUri) else null }

    Box(modifier = Modifier.fillMaxSize()) {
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
        Row(
            modifier = Modifier
                .align(Alignment.BottomStart)
                .fillMaxWidth()
                .background(Color(0x88000000))
                .padding(horizontal = 10.dp, vertical = 5.dp),
            horizontalArrangement = Arrangement.SpaceBetween,
        ) {
            Text(label, color = Color.White, fontSize = 11.5.sp, fontWeight = FontWeight.SemiBold)
            if (updated.isNotBlank()) Text(updated, color = Color(0xFFCBD5E1), fontSize = 11.sp)
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun LauncherWidgetContent(
    widget: NativeWidget,
    palette: ClerePalette,
    controller: DeviceController,
    onRunTabletAction: (String) -> Unit,
) {
    val haptic = LocalHapticFeedback.current
    val items = widget.settings.optJSONArray("items")
    Column(modifier = Modifier.fillMaxSize()) {
        WidgetHeader(widget.title.ifBlank { "Launcher" }, widget, palette)
        if (items == null || items.length() == 0) {
            Text("No launcher shortcuts", color = palette.textSecondary, fontSize = 13.sp)
            return
        }
        FlowRow(
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            for (i in 0 until items.length()) {
                val it = items.optJSONObject(i) ?: continue
                val label = it.optString("label", "App")
                val kind = it.optString("kind", "")
                val pkg = it.optString("package", it.optString("package_name", ""))
                val action = it.optString("action", "")

                Box(
                    modifier = Modifier
                        .clip(RoundedCornerShape(12.dp))
                        .background(palette.accent.copy(alpha = 0.16f))
                        .clickable {
                            haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                            when {
                                kind == "android_app" && pkg.isNotBlank() -> controller.launchApp(pkg)
                                kind == "tablet_action" && action.isNotBlank() -> onRunTabletAction(action)
                                pkg.isNotBlank() -> controller.launchApp(pkg)
                            }
                        }
                        .padding(horizontal = 14.dp, vertical = 10.dp)
                ) {
                    Text(label, color = palette.textPrimary, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                }
            }
        }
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
    modifier: Modifier = Modifier,
) {
    val context = LocalContext.current
    val prefs = remember(context) { Prefs(context) }
    val devQ = if (prefs.deviceId.isNotBlank()) "&device=${URLEncoder.encode(prefs.deviceId, "UTF-8")}" else ""
    val url = remember(pageId, widget.id, devQ) {
        repo.resolveServerUrl("/api/kiosk/v2/widget/${URLEncoder.encode(pageId, "UTF-8")}/${URLEncoder.encode(widget.id, "UTF-8")}.html?dpr=1$devQ")
    }

    Box(
        modifier = modifier
            .clip(RoundedCornerShape(palette.cardRadius))
    ) {
        AndroidView(
            factory = { ctx ->
                WebView(ctx).apply {
                    setBackgroundColor(AndroidColor.TRANSPARENT)
                    settings.javaScriptEnabled = true
                    settings.domStorageEnabled = true
                    settings.mixedContentMode = WebSettings.MIXED_CONTENT_ALWAYS_ALLOW
                    webViewClient = object : WebViewClient() {
                        override fun onReceivedSslError(view: WebView?, handler: SslErrorHandler?, error: SslError?) {
                            if (LocalTlsHelper.matchesPinnedWebViewCert(prefs, error)) handler?.proceed() else handler?.cancel()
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
