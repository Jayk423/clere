package com.clere.kiosk.nativeui

import android.content.Intent
import android.content.IntentFilter
import android.os.BatteryManager
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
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
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.wrapContentWidth
import androidx.compose.foundation.pager.HorizontalPager
import androidx.compose.foundation.pager.rememberPagerState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.clere.kiosk.DeviceController
import com.clere.kiosk.nativeui.widgets.InAppWebOverlay
import com.clere.kiosk.nativeui.widgets.PagePickerModal
import com.clere.kiosk.nativeui.widgets.RenderNativeWidget
import com.clere.kiosk.nativeui.widgets.WebOverlaySpec
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.time.ZonedDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter

@Composable
fun NativeKioskScreen(
    repo: BundleRepository,
    controller: DeviceController,
    onRunTabletAction: (String) -> Unit,
) {
    val uiState by repo.state.collectAsState()
    val bundle = uiState.bundle

    if (bundle == null || bundle.pages.isEmpty()) {
        Box(
            modifier = Modifier
                .fillMaxSize()
                .background(Color(0xFF090D16)),
            contentAlignment = Alignment.Center,
        ) {
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                CircularProgressIndicator(color = Color(0xFF60A5FA))
                Spacer(modifier = Modifier.height(14.dp))
                Text(
                    text = if (uiState.error != null) "Connecting to Clere… (${uiState.error})" else "Loading Clere Dashboard…",
                    color = Color(0xFF94A3B8),
                    fontSize = 14.sp,
                )
            }
        }
        return
    }

    val pages = bundle.pages
    val initialIdx = remember(bundle.activePageId, pages.size) {
        pages.indexOfFirst { it.id == bundle.activePageId }.coerceAtLeast(0)
    }
    // Infinite wrap-around paging when multiple pages exist so users never hit a dead end
    val loopEnabled = pages.size > 1
    val virtualPageCount = if (loopEnabled) Int.MAX_VALUE else 1
    val startVirtualPage = remember(bundle.activePageId, pages.size) {
        if (!loopEnabled) 0
        else {
            val mid = Int.MAX_VALUE / 2
            mid - (mid % pages.size) + initialIdx
        }
    }
    val pagerState = rememberPagerState(initialPage = startVirtualPage, pageCount = { virtualPageCount })
    val scope = rememberCoroutineScope()
    val currentRealIdx = if (loopEnabled) Math.floorMod(pagerState.currentPage, pages.size) else 0

    var showDots by remember { mutableStateOf(false) }
    var lastSwipeMs by remember { mutableLongStateOf(0L) }
    var activeOverlay by remember { mutableStateOf<WebOverlaySpec?>(null) }
    var showPagePicker by remember { mutableStateOf(false) }

    fun jumpToPage(targetIdx: Int) {
        if (!loopEnabled) return
        scope.launch {
            val n = pages.size
            var delta = targetIdx - currentRealIdx
            if (delta > n / 2) delta -= n
            if (delta < -n / 2) delta += n
            pagerState.animateScrollToPage(pagerState.currentPage + delta)
        }
    }

    LaunchedEffect(pagerState.currentPage) {
        showDots = true
        lastSwipeMs = System.currentTimeMillis()
        delay(2800L)
        if (System.currentTimeMillis() - lastSwipeMs >= 2700L) {
            showDots = false
        }
    }

    Box(modifier = Modifier.fillMaxSize()) {
        HorizontalPager(
            state = pagerState,
            beyondViewportPageCount = 1,
            modifier = Modifier
                .fillMaxSize()
                .clipToBounds(),
        ) { virtualIdx ->
            val pageIdx = if (loopEnabled) Math.floorMod(virtualIdx, pages.size) else 0
            val page = pages[pageIdx]
            val effectiveTheme = page.theme.ifBlank { bundle.display.theme }
            val palette = resolveClerePalette(effectiveTheme)

            // Decode page photo or fetch video poster bitmap for real Molten Silica Liquid Glass refraction
            val photoBmp = remember(page.background.imageDataUri) {
                if (page.background.imageDataUri.isNotBlank()) decodeDataUriBitmap(page.background.imageDataUri) else null
            }
            var posterBmp by remember(page.background.posterPath) { mutableStateOf<android.graphics.Bitmap?>(null) }
            LaunchedEffect(page.background.posterPath) {
                val pPath = page.background.posterPath
                if (photoBmp == null && pPath.isNotBlank()) {
                    posterBmp = kotlinx.coroutines.withContext(kotlinx.coroutines.Dispatchers.IO) {
                        runCatching {
                            val url = repo.resolveServerUrl(pPath)
                            val bytes = repo.downloadBytes(url)
                            if (bytes != null && bytes.isNotEmpty()) {
                                android.graphics.BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
                            } else null
                        }.getOrNull()
                    }
                }
            }
            val activeBackdropBmp = photoBmp ?: posterBmp

            CompositionLocalProvider(LocalBackdropBitmap provides activeBackdropBmp) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .clipToBounds()
            ) {
                PageBackgroundLayer(
                    bg = page.background,
                    palette = palette,
                    isActivePage = pagerState.currentPage == virtualIdx,
                    repo = repo,
                )

                val padDp = (bundle.display.paddingPx * 0.65f).dp.coerceIn(6.dp, 22.dp)
                val gapDp = (bundle.display.gapPx * 0.55f).dp.coerceIn(4.dp, 14.dp)

                Column(modifier = Modifier.fillMaxSize()) {
                    if (page.statusBar.enabled && page.statusBar.position != "bottom") {
                        NativeStatusBar(
                            cfg = page.statusBar,
                            pageName = page.name,
                            pageIndex = pageIdx,
                            pageCount = pages.size,
                            timezone = bundle.timezone,
                            palette = palette,
                            isBottom = false,
                            onOpenPagePicker = if (pages.size > 1) ({ showPagePicker = true }) else null,
                        )
                    }

                    BoxWithConstraints(
                        modifier = Modifier
                            .weight(1f)
                            .fillMaxWidth()
                            .padding(padDp)
                    ) {
                        val canvasW = maxWidth
                        val canvasH = maxHeight
                        val halfGap = gapDp / 2f

                        for (widget in page.widgets) {
                            val left = canvasW * (widget.rect.x / 100f) + halfGap
                            val top = canvasH * (widget.rect.y / 100f) + halfGap
                            val width = (canvasW * (widget.rect.w / 100f) - gapDp).coerceAtLeast(36.dp)
                            val height = (canvasH * (widget.rect.h / 100f) - gapDp).coerceAtLeast(36.dp)

                            Box(
                                modifier = Modifier
                                    .offset(x = left, y = top)
                                    .width(width)
                                    .height(height)
                            ) {
                                CompositionLocalProvider(LocalWidgetRectPct provides widget.rect) {
                                    RenderNativeWidget(
                                        widget = widget,
                                        page = page,
                                        bundle = bundle,
                                        palette = palette,
                                        repo = repo,
                                        controller = controller,
                                        onRunTabletAction = onRunTabletAction,
                                        onOpenWebOverlay = { spec -> activeOverlay = spec },
                                    )
                                }
                            }
                        }
                    }

                    if (page.statusBar.enabled && page.statusBar.position == "bottom") {
                        NativeStatusBar(
                            cfg = page.statusBar,
                            pageName = page.name,
                            pageIndex = pageIdx,
                            pageCount = pages.size,
                            timezone = bundle.timezone,
                            palette = palette,
                            isBottom = true,
                            onOpenPagePicker = if (pages.size > 1) ({ showPagePicker = true }) else null,
                        )
                    }
                }
            }
            }
        }

        // Subtle offline pill (non-blocking — cached dashboard remains fully usable)
        AnimatedVisibility(
            visible = uiState.isOffline,
            enter = fadeIn(),
            exit = fadeOut(),
            modifier = Modifier
                .align(Alignment.TopEnd)
                .padding(top = 12.dp, end = 16.dp),
        ) {
            Box(
                modifier = Modifier
                    .clip(RoundedCornerShape(999.dp))
                    .background(Color(0xCCF59E0B))
                    .clickable { repo.requestImmediateRefresh(fresh = true) }
                    .padding(horizontal = 10.dp, vertical = 4.dp)
            ) {
                Text(
                    text = "Offline · Cached",
                    color = Color(0xFF0F172A),
                    fontSize = 11.sp,
                    fontWeight = FontWeight.Bold,
                )
            }
        }

        // Auto-fading page indicator dots (matches Web Kiosk pill with wide blue active capsule)
        if (pages.size > 1) {
            AnimatedVisibility(
                visible = showDots,
                enter = fadeIn(),
                exit = fadeOut(),
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .padding(bottom = 12.dp),
            ) {
                Row(
                    horizontalArrangement = Arrangement.spacedBy(7.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    modifier = Modifier
                        .clip(RoundedCornerShape(999.dp))
                        .background(Color(0xB80F172A))
                        .padding(horizontal = 12.dp, vertical = 6.dp),
                ) {
                    pages.forEachIndexed { idx, _ ->
                        val active = idx == currentRealIdx
                        Box(
                            modifier = Modifier
                                .width(if (active) 20.dp else 7.dp)
                                .height(7.dp)
                                .clip(RoundedCornerShape(999.dp))
                                .background(if (active) Color(0xFF60A5FA) else Color(0x55FFFFFF))
                                .clickable { jumpToPage(idx) }
                        )
                    }
                    // Quick Page Picker trigger on the floating pill (handy when status bar is hidden)
                    Text(
                        text = "⊞",
                        color = Color(0xDDE2E8F0),
                        fontSize = 13.sp,
                        fontWeight = FontWeight.Bold,
                        modifier = Modifier
                            .padding(start = 4.dp)
                            .clickable { showPagePicker = true },
                    )
                }
            }
        }

        // Kindle-style visual Page Picker modal
        if (showPagePicker && pages.size > 1) {
            PagePickerModal(
                pages = pages,
                currentIndex = currentRealIdx,
                defaultTheme = bundle.display.theme,
                repo = repo,
                onSelectPage = { targetIdx ->
                    showPagePicker = false
                    jumpToPage(targetIdx)
                },
                onDismiss = { showPagePicker = false },
            )
        }

        // In-app fullscreen WebView modal for URL Launcher items and Kiosk Games
        val overlay = activeOverlay
        if (overlay != null) {
            InAppWebOverlay(
                spec = overlay,
                repo = repo,
                controller = controller,
                onRunTabletAction = onRunTabletAction,
                onClose = { activeOverlay = null },
            )
        }
    }
}

@Composable
fun NativeStatusBar(
    cfg: StatusBarCfg,
    pageName: String,
    pageIndex: Int,
    pageCount: Int,
    timezone: String,
    palette: ClerePalette,
    isBottom: Boolean = false,
    onOpenPagePicker: (() -> Unit)? = null,
    modifier: Modifier = Modifier,
) {
    val context = LocalContext.current
    var nowText by remember { mutableStateOf("") }
    var batteryPct by remember { mutableStateOf<Int?>(null) }

    LaunchedEffect(timezone, cfg.use24h) {
        val zone = runCatching { ZoneId.of(timezone) }.getOrDefault(ZoneId.systemDefault())
        val fmt = DateTimeFormatter.ofPattern(if (cfg.use24h) "HH:mm" else "h:mm a")
        while (true) {
            nowText = ZonedDateTime.now(zone).format(fmt)
            val bm = context.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
            val lvl = bm?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
            val scale = bm?.getIntExtra(BatteryManager.EXTRA_SCALE, 100) ?: 100
            if (lvl >= 0 && scale > 0) batteryPct = (lvl * 100) / scale
            delay(15_000L)
        }
    }

    val isPill = cfg.style.equals("pill", ignoreCase = true)
    val sbStyle = WidgetStyle(
        cardStyle = cfg.backdrop.ifBlank { "glass" },
        accentColor = cfg.accentColor,
        textColor = cfg.textColor,
        cardTint = cfg.cardTint,
        tintOpacity = cfg.tintOpacity,
    )
    val sbPalette = resolveWidgetPalette(palette, sbStyle)

    if (isPill) {
        // Centered floating pill matching Studio .card-sb-pill (width: max-content, centered horizontally)
        Box(
            modifier = modifier
                .fillMaxWidth()
                .padding(
                    top = if (isBottom) 2.dp else 8.dp,
                    bottom = if (isBottom) 8.dp else 2.dp,
                    start = 12.dp,
                    end = 12.dp,
                ),
            contentAlignment = Alignment.Center,
        ) {
            ClereStatusBarSurface(
                cfg = cfg,
                palette = palette,
                isPill = true,
                isBottom = isBottom,
                modifier = Modifier
                    .wrapContentWidth()
                    .height(32.dp)
                    .then(if (onOpenPagePicker != null) Modifier.clickable(onClick = onOpenPagePicker) else Modifier),
            ) {
                Row(
                    modifier = Modifier
                        .align(Alignment.Center)
                        .padding(horizontal = 16.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(14.dp),
                ) {
                    StatusBarLeftCluster(cfg, nowText, pageName, pageIndex, pageCount, sbPalette)
                    if (cfg.showBattery && batteryPct != null) {
                        Text(
                            text = "⚡ ${batteryPct}%",
                            color = sbPalette.textPrimary,
                            fontSize = 12.sp,
                            fontWeight = FontWeight.SemiBold,
                        )
                    }
                }
            }
        }
    } else {
        // Full-width edge-to-edge bar matching Studio .card-sb-top / .card-sb-bottom
        ClereStatusBarSurface(
            cfg = cfg,
            palette = palette,
            isPill = false,
            isBottom = isBottom,
            modifier = modifier
                .fillMaxWidth()
                .height(36.dp)
                .then(if (onOpenPagePicker != null) Modifier.clickable(onClick = onOpenPagePicker) else Modifier),
        ) {
            Row(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(horizontal = 16.dp),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                StatusBarLeftCluster(cfg, nowText, pageName, pageIndex, pageCount, sbPalette)
                Row(
                    horizontalArrangement = Arrangement.spacedBy(10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    if (cfg.showBattery && batteryPct != null) {
                        Text(
                            text = "⚡ ${batteryPct}%",
                            color = sbPalette.textPrimary,
                            fontSize = 12.sp,
                            fontWeight = FontWeight.SemiBold,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun StatusBarLeftCluster(
    cfg: StatusBarCfg,
    nowText: String,
    pageName: String,
    pageIndex: Int,
    pageCount: Int,
    palette: ClerePalette,
) {
    Row(
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        if (cfg.showClock && nowText.isNotBlank()) {
            Text(nowText, color = palette.textPrimary, fontSize = 12.5.sp, fontWeight = FontWeight.Bold)
            if (cfg.showPage) {
                Text("·", color = palette.textSecondary, fontSize = 12.sp)
            }
        }
        if (cfg.showPage) {
            Text(
                text = pageName,
                color = palette.textPrimary,
                fontSize = 12.5.sp,
                fontWeight = FontWeight.SemiBold,
            )
        }
        if (pageCount > 1) {
            Row(
                horizontalArrangement = Arrangement.spacedBy(4.dp),
                verticalAlignment = Alignment.CenterVertically,
                modifier = Modifier.padding(start = 4.dp),
            ) {
                for (i in 0 until pageCount) {
                    Box(
                        modifier = Modifier
                            .size(if (i == pageIndex) 6.dp else 4.5.dp)
                            .clip(CircleShape)
                            .background(
                                if (i == pageIndex) palette.textPrimary
                                else palette.textSecondary.copy(alpha = 0.45f)
                            )
                    )
                }
            }
        }
    }
}
