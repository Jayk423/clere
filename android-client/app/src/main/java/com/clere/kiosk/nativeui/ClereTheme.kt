package com.clere.kiosk.nativeui

import android.graphics.Bitmap
import android.graphics.RenderEffect as AndroidRenderEffect
import android.graphics.Shader
import android.os.Build
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.wrapContentWidth
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.drawBehind
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asComposeRenderEffect
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** Page-level background bitmap (photo wallpaper or video poster) for real Molten Silica Liquid Glass refraction. */
val LocalBackdropBitmap = compositionLocalOf<Bitmap?> { null }

/** Normalized 0..100% rect of the current widget card on the page for accurate backdrop UV sampling & edge skew. */
val LocalWidgetRectPct = compositionLocalOf<WidgetRectPct?> { null }

enum class CardChromeStyle {
    STANDARD,
    ANTIQUE_OS,
    ORCHARD_OS,
}

data class ClerePalette(
    val themeId: String,
    val isDark: Boolean,
    val bgTop: Color,
    val bgBottom: Color,
    val bgGlow: Color,
    val cardBg: Color,
    val cardBgBottom: Color,
    val cardSolidBg: Color,
    val cardBorder: Color,
    val cardBorderWidth: Dp,
    val textPrimary: Color,
    val textSecondary: Color,
    val headerText: Color,
    val accent: Color,
    val positive: Color,
    val negative: Color,
    val innerTileBg: Color,
    val innerTileBorder: Color,
    val sliderTrackBg: Color,
    val todayPillBg: Color,
    val todayPillText: Color,
    val cardRadius: Dp,
    val chromeStyle: CardChromeStyle = CardChromeStyle.STANDARD,
)

fun parseHexColorOrNull(hex: String?): Color? {
    val clean = (hex ?: "").trim().removePrefix("#")
    if (clean.length != 6 && clean.length != 8) return null
    return try {
        val parsed = clean.toLong(16)
        if (clean.length == 6) {
            Color((0xFF000000L or parsed).toInt())
        } else {
            Color(parsed.toInt())
        }
    } catch (_: Exception) {
        null
    }
}

@Composable
fun resolveClerePalette(themeName: String): ClerePalette {
    val sysDark = isSystemInDarkTheme()
    val t = themeName.trim().lowercase()
    return when (t) {
        "glass_light", "light" -> ClerePalette(
            themeId = "glass_light",
            isDark = false,
            bgTop = Color(0xFFF3ECE7),
            bgBottom = Color(0xFFDCE5FA),
            bgGlow = Color(0x66FFE4B5),
            cardBg = Color(0xD8FFFFFF),
            cardBgBottom = Color(0xC8F7F9FE),
            cardSolidBg = Color(0xF8FFFFFF),
            cardBorder = Color(0x280F172A),
            cardBorderWidth = 1.dp,
            textPrimary = Color(0xFF0F172A),
            textSecondary = Color(0xFF475569),
            headerText = Color(0xFF475569),
            accent = Color(0xFF2563EB),
            positive = Color(0xFF059669),
            negative = Color(0xFFDC2626),
            innerTileBg = Color(0xD8FFFFFF),
            innerTileBorder = Color(0x240F172A),
            sliderTrackBg = Color(0x1E0F172A),
            todayPillBg = Color(0xFF0F172A),
            todayPillText = Color(0xFFFFFFFF),
            cardRadius = 18.dp,
        )
        "mcm_light" -> ClerePalette(
            themeId = "mcm_light",
            isDark = false,
            bgTop = Color(0xFFF5F0E6),
            bgBottom = Color(0xFFEAE2D2),
            bgGlow = Color(0x00000000),
            cardBg = Color(0xF5F7F2E7),
            cardBgBottom = Color(0xF2F2EBDC),
            cardSolidBg = Color(0xFFFDFBF6),
            cardBorder = Color(0xFF231D17),
            cardBorderWidth = 1.5.dp,
            textPrimary = Color(0xFF1F1A15),
            textSecondary = Color(0xFF6B5D4D),
            headerText = Color(0xFF5A4D3C),
            accent = Color(0xFFD96B27),
            positive = Color(0xFF3E7A58),
            negative = Color(0xFFC0422A),
            innerTileBg = Color(0xF0FAF6EC),
            innerTileBorder = Color(0x40231D17),
            sliderTrackBg = Color(0x22231D17),
            todayPillBg = Color(0xFFD96B27),
            todayPillText = Color(0xFFFFFFFF),
            cardRadius = 12.dp,
        )
        "mcm_dark" -> ClerePalette(
            themeId = "mcm_dark",
            isDark = true,
            bgTop = Color(0xFF14110F),
            bgBottom = Color(0xFF0D0B09),
            bgGlow = Color(0x18D96B27),
            cardBg = Color(0xE8161310),
            cardBgBottom = Color(0xF0100E0C),
            cardSolidBg = Color(0xF5161310),
            cardBorder = Color(0x528A7356),
            cardBorderWidth = 1.dp,
            textPrimary = Color(0xFFF5EFE3),
            textSecondary = Color(0xFFB5A894),
            headerText = Color(0xFFC9A66B),
            accent = Color(0xFFE68A3E),
            positive = Color(0xFF63B382),
            negative = Color(0xFFE06652),
            innerTileBg = Color(0xD81D1814),
            innerTileBorder = Color(0x458A7356),
            sliderTrackBg = Color(0x990A0807),
            todayPillBg = Color(0xFFD96B27),
            todayPillText = Color(0xFFFFFFFF),
            cardRadius = 12.dp,
        )
        "mcm_auto" -> if (sysDark) resolveClerePalette("mcm_dark") else resolveClerePalette("mcm_light")
        "antique_os" -> ClerePalette(
            themeId = "antique_os",
            isDark = false,
            bgTop = Color(0xFF008080),
            bgBottom = Color(0xFF006D70),
            bgGlow = Color(0x00000000),
            cardBg = Color(0xF5D9EEF9),
            cardBgBottom = Color(0xF5C2E0F0),
            cardSolidBg = Color(0xFFCDE6F4),
            cardBorder = Color(0xFF3A5A6E),
            cardBorderWidth = 1.5.dp,
            textPrimary = Color(0xFF000000),
            textSecondary = Color(0xFF283C4A),
            headerText = Color(0xFF0A1F33),
            accent = Color(0xFF0F1E8C),
            positive = Color(0xFF006400),
            negative = Color(0xFF990000),
            innerTileBg = Color(0xF5EAF6FD),
            innerTileBorder = Color(0x661C3B57),
            sliderTrackBg = Color(0x28000000),
            todayPillBg = Color(0xFF0F1E8C),
            todayPillText = Color(0xFFFFFFFF),
            cardRadius = 10.dp,
            chromeStyle = CardChromeStyle.ANTIQUE_OS,
        )
        "orchard_os" -> ClerePalette(
            themeId = "orchard_os",
            isDark = false,
            bgTop = Color(0xFF4A6E99),
            bgBottom = Color(0xFF2E4A6D),
            bgGlow = Color(0x22FFFFFF),
            cardBg = Color(0xF5EFF4FA),
            cardBgBottom = Color(0xF5DFE7F2),
            cardSolidBg = Color(0xFFF4F7FB),
            cardBorder = Color(0x66FFFFFF),
            cardBorderWidth = 1.dp,
            textPrimary = Color(0xFF0F172A),
            textSecondary = Color(0xFF475569),
            headerText = Color(0xFF1E293B),
            accent = Color(0xFF1E7CF5),
            positive = Color(0xFF24A148),
            negative = Color(0xFFDC2626),
            innerTileBg = Color(0xE8FFFFFF),
            innerTileBorder = Color(0x2E0F172A),
            sliderTrackBg = Color(0x1E0F172A),
            todayPillBg = Color(0xFF1E7CF5),
            todayPillText = Color(0xFFFFFFFF),
            cardRadius = 14.dp,
            chromeStyle = CardChromeStyle.ORCHARD_OS,
        )
        "ambient_auto" -> if (sysDark) resolveClerePalette("ambient_dark") else resolveClerePalette("glass_light")
        else -> ClerePalette(
            themeId = "ambient_dark",
            isDark = true,
            bgTop = Color(0xFF121A33),
            bgBottom = Color(0xFF0A0F1F),
            bgGlow = Color(0x458A3B22),
            cardBg = Color(0xA6141C2E),
            cardBgBottom = Color(0xB80E1525),
            cardSolidBg = Color(0xEE141C2E),
            cardBorder = Color(0x2EFFFFFF),
            cardBorderWidth = 1.dp,
            textPrimary = Color(0xFFF8FAFC),
            textSecondary = Color(0xFF94A3B8),
            headerText = Color(0xFF94A3B8),
            accent = Color(0xFF60A5FA),
            positive = Color(0xFF34D399),
            negative = Color(0xFFF87171),
            innerTileBg = Color(0xCC121724),
            innerTileBorder = Color(0x28FFFFFF),
            sliderTrackBg = Color(0x990A0E17),
            todayPillBg = Color(0xFFE05A2B),
            todayPillText = Color(0xFFFFFFFF),
            cardRadius = 18.dp,
        )
    }
}

@Composable
fun ClereThemeBackdrop(
    palette: ClerePalette,
    modifier: Modifier = Modifier,
) {
    Box(
        modifier = modifier
            .fillMaxSize()
            .background(Brush.verticalGradient(listOf(palette.bgTop, palette.bgBottom)))
    ) {
        if (palette.bgGlow.alpha > 0.01f) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(
                        Brush.radialGradient(
                            colors = listOf(palette.bgGlow, Color.Transparent),
                            center = Offset(1050f, 120f),
                            radius = 900f,
                        )
                    )
            )
        }
    }
}

/** Derive a widget-scoped palette honoring inverted backdrop, OS dark eras (Acrylic/Vibrancy), transparent OS desktops, custom textColor, and custom accentColor. */
fun resolveWidgetPalette(base: ClerePalette, style: WidgetStyle): ClerePalette {
    val mode = style.cardStyle.lowercase()
    val isInverted = mode == "inverted"
    val isOsDarkEra = mode == "scrim" && base.chromeStyle != CardChromeStyle.STANDARD
    val isClearOnDarkDesktop = mode in listOf("clear", "transparent", "halo") && base.chromeStyle != CardChromeStyle.STANDARD
    val customText = parseHexColorOrNull(style.textColor)
    val customAccent = parseHexColorOrNull(style.accentColor)
    var p = if (isInverted || isOsDarkEra || isClearOnDarkDesktop) {
        if (base.isDark && isInverted) {
            base.copy(
                isDark = false,
                textPrimary = Color(0xFF0F172A),
                textSecondary = Color(0xFF475569),
                headerText = Color(0xFF334155),
                cardBorder = Color(0x330F172A),
                innerTileBg = Color(0xF0FFFFFF),
                innerTileBorder = Color(0x280F172A),
                sliderTrackBg = Color(0x1E0F172A),
            )
        } else {
            base.copy(
                isDark = true,
                textPrimary = Color(0xFFF8FAFC),
                textSecondary = Color(0xFFCBD5E1),
                headerText = Color(0xFFCBD5E1),
                cardBorder = Color(0x40FFFFFF),
                innerTileBg = Color(0xE0141C2E),
                innerTileBorder = Color(0x33FFFFFF),
                sliderTrackBg = Color(0x88090D16),
            )
        }
    } else base

    if (customText != null) {
        p = p.copy(
            textPrimary = customText,
            textSecondary = customText.copy(alpha = 0.74f),
            headerText = customText.copy(alpha = 0.78f),
        )
    }
    if (customAccent != null) {
        p = p.copy(accent = customAccent)
    }
    return p
}

@Composable
fun ClereCard(
    style: WidgetStyle,
    palette: ClerePalette,
    modifier: Modifier = Modifier,
    contentPadding: Dp = 14.dp,
    title: String = "",
    content: @Composable BoxScope.() -> Unit,
) {
    val customAccent = parseHexColorOrNull(style.accentColor)
    val mode = style.cardStyle.lowercase()
    val isClear = mode in listOf("clear", "transparent", "halo")
    val isInverted = mode == "inverted"
    val isAntique = palette.chromeStyle == CardChromeStyle.ANTIQUE_OS
    val isOrchard = palette.chromeStyle == CardChromeStyle.ORCHARD_OS

    // Era-specific corner radius for Antique OS (98 Solid & Acrylic = sharp 0dp) and Orchard OS (Platinum = sharp 0dp)
    val effectiveRadius = when {
        isAntique && (mode == "solid" || mode == "scrim") -> 0.dp
        isOrchard && mode == "solid" -> 0.dp
        else -> palette.cardRadius
    }
    val shape = RoundedCornerShape(effectiveRadius)

    val baseTop = when {
        isAntique && mode == "solid" -> Color(0xFFC8C8C8)
        isAntique && mode == "scrim" -> Color(0xEB10222A)
        isOrchard && mode == "solid" -> Color(0xFFF2F2F2)
        isOrchard && mode == "scrim" -> Color(0xEB1B2538)
        mode == "solid" -> palette.cardSolidBg
        mode == "scrim" -> if (palette.isDark) Color(0xCC060912) else Color(0xD8FFFFFF)
        isClear -> Color.Transparent
        mode == "soft_veil" -> palette.cardBg.copy(alpha = 0.45f)
        isInverted -> if (palette.isDark) Color(0xF5F8FAFC) else Color(0xF20F172A)
        else -> palette.cardBg
    }
    val baseBottom = when {
        isAntique && mode == "solid" -> Color(0xFFBDBDBD)
        isAntique && mode == "scrim" -> Color(0xF00D1C24)
        isOrchard && mode == "solid" -> Color(0xFFE8E8E8)
        isOrchard && mode == "scrim" -> Color(0xF0151E2E)
        mode == "solid" -> palette.cardSolidBg
        mode == "scrim" -> if (palette.isDark) Color(0xD9060912) else Color(0xE6F1F5F9)
        isClear -> Color.Transparent
        mode == "soft_veil" -> palette.cardBgBottom.copy(alpha = 0.45f)
        isInverted -> if (palette.isDark) Color(0xF0E2E8F0) else Color(0xF51E293B)
        else -> palette.cardBgBottom
    }
    val tintMode = style.cardTint.lowercase()
    val op = style.tintOpacity.coerceIn(0.10f, 0.85f)
    val finalTop = when {
        isClear || customAccent == null -> baseTop
        tintMode == "tinted" || tintMode == "gradient" -> customAccent.copy(alpha = op)
        else -> baseTop
    }
    val finalBottom = when {
        isClear || customAccent == null -> baseBottom
        tintMode == "tinted" -> customAccent.copy(alpha = (op * 0.88f).coerceIn(0.08f, 0.80f))
        tintMode == "gradient" -> baseBottom
        else -> baseBottom
    }

    val borderMod = if (style.borderless || isClear) {
        Modifier
    } else {
        val bWidth = when {
            isAntique && mode == "solid" -> 2.dp
            isOrchard && mode == "solid" -> 1.5.dp
            else -> palette.cardBorderWidth
        }
        val bColor = when {
            isAntique && mode == "solid" -> Color(0xFF404040)
            isAntique && mode == "scrim" -> customAccent?.copy(alpha = 0.7f) ?: Color(0x44FFFFFF)
            isOrchard && mode == "solid" -> Color(0xFF111111)
            isOrchard && mode == "scrim" -> Color(0x33FFFFFF)
            isInverted -> if (palette.isDark) Color(0x440F172A) else Color(0x44FFFFFF)
            customAccent != null && tintMode != "neutral" -> customAccent.copy(alpha = 0.55f)
            customAccent != null -> customAccent.copy(alpha = 0.40f)
            else -> palette.cardBorder
        }
        Modifier.border(BorderStroke(bWidth, bColor), shape = shape)
    }

    val shadowMod = if (!isClear && palette.chromeStyle != CardChromeStyle.STANDARD) {
        Modifier.shadow(6.dp, shape, ambientColor = Color(0x66000000), spotColor = Color(0x66000000))
    } else Modifier

    if (!isClear && palette.chromeStyle != CardChromeStyle.STANDARD) {
        Column(
            modifier = modifier
                .then(shadowMod)
                .clip(shape)
                .background(Brush.verticalGradient(listOf(finalTop, finalBottom)))
                .then(borderMod)
        ) {
            if (isAntique) {
                AntiqueOsTitleBar(title = title, era = mode, accent = customAccent)
            } else if (isOrchard) {
                OrchardOsTitleBar(title = title, era = mode)
            }
            Box(
                modifier = Modifier
                    .weight(1f)
                    .fillMaxWidth()
                    .padding(contentPadding),
                content = content,
            )
        }
        return
    }

    val isMoltenSilicaGlass = !isClear &&
        !isInverted &&
        mode == "glass" &&
        palette.chromeStyle == CardChromeStyle.STANDARD &&
        palette.themeId in listOf("ambient_dark", "glass_light")

    if (isMoltenSilicaGlass) {
        val bgBmp = LocalBackdropBitmap.current
        val widgetRect = LocalWidgetRectPct.current
        val glassTintTop = if (customAccent != null && tintMode != "neutral") {
            customAccent.copy(alpha = (op * 0.72f).coerceIn(0.14f, 0.58f))
        } else if (palette.isDark) {
            Color(0x6E10192D)
        } else {
            Color(0x88FFFFFF)
        }
        val glassTintBottom = if (customAccent != null && tintMode == "tinted") {
            customAccent.copy(alpha = (op * 0.62f).coerceIn(0.12f, 0.52f))
        } else if (palette.isDark) {
            Color(0x820B1120)
        } else {
            Color(0x70EEF4FF)
        }
        val specularRim = Brush.linearGradient(
            colors = if (palette.isDark) {
                listOf(Color(0x80FFFFFF), Color(0x20FFFFFF), Color(0x4893C5FD))
            } else {
                listOf(Color(0xE6FFFFFF), Color(0x55FFFFFF), Color(0x400F172A))
            },
            start = Offset(0f, 0f),
            end = Offset(600f, 400f),
        )
        Box(
            modifier = modifier
                .clip(shape)
                .then(if (style.borderless) Modifier else Modifier.border(BorderStroke(1.3.dp, specularRim), shape))
        ) {
            // 1. Optical Liquid Glass Refraction Layer (magnified, edge-skewed, hardware-blurred backdrop behind this card)
            if (bgBmp != null && widgetRect != null) {
                LiquidGlassRefractionLayer(
                    bitmap = bgBmp,
                    rect = widgetRect,
                    isDark = palette.isDark,
                )
            }
            // 2. Translucent Molten Silica tint + diagonal caustic light sheen
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .background(Brush.verticalGradient(listOf(glassTintTop, glassTintBottom)))
                    .background(
                        Brush.linearGradient(
                            colors = if (palette.isDark) {
                                listOf(Color(0x24FFFFFF), Color(0x04FFFFFF), Color(0x1438BDF8))
                            } else {
                                listOf(Color(0x55FFFFFF), Color(0x0AFFFFFF), Color(0x24BAE6FD))
                            },
                            start = Offset(0f, 0f),
                            end = Offset(900f, 650f),
                        )
                    )
            )
            // 3. Widget content
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(contentPadding),
                content = content,
            )
        }
        return
    }

    Box(
        modifier = modifier
            .clip(shape)
            .background(Brush.verticalGradient(listOf(finalTop, finalBottom)))
            .then(borderMod)
            .padding(contentPadding),
        content = content,
    )
}

/**
 * Replicates Molten Silica / Liquid Glass optical refraction:
 * - Samples the exact sub-rectangle of the page background behind this card
 * - Applies optical lens magnification (1.10x center zoom) + outward-skewed curved glass rim strips
 *   so background lines/colors visibly bend and skew along the glass edges
 * - Applies hardware RenderEffect blur on Android 12+ (API 31+) for silky frosted depth.
 */
@Composable
private fun LiquidGlassRefractionLayer(
    bitmap: Bitmap,
    rect: WidgetRectPct,
    isDark: Boolean,
) {
    val img = remember(bitmap) { bitmap.asImageBitmap() }
    val blurModifier = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
        Modifier.graphicsLayer {
            renderEffect = AndroidRenderEffect
                .createBlurEffect(24f, 24f, Shader.TileMode.CLAMP)
                .asComposeRenderEffect()
        }
    } else {
        Modifier
    }

    Canvas(modifier = Modifier.fillMaxSize().then(blurModifier)) {
        val bw = img.width.toFloat()
        val bh = img.height.toFloat()
        if (bw <= 1f || bh <= 1f || size.width <= 1f || size.height <= 1f) return@Canvas

        val rx = (rect.x / 100f).coerceIn(0f, 0.98f)
        val ry = (rect.y / 100f).coerceIn(0f, 0.98f)
        val rw = (rect.w / 100f).coerceIn(0.02f, 1f - rx)
        val rh = (rect.h / 100f).coerceIn(0.02f, 1f - ry)

        // Optical center lens (1.10x magnification = inset source crop by 4.5% on each side)
        val insetX = rw * 0.045f
        val insetY = rh * 0.045f
        val srcX = ((rx + insetX) * bw).toInt().coerceIn(0, img.width - 2)
        val srcY = ((ry + insetY) * bh).toInt().coerceIn(0, img.height - 2)
        val srcW = ((rw - insetX * 2f) * bw).toInt().coerceIn(1, img.width - srcX)
        val srcH = ((rh - insetY * 2f) * bh).toInt().coerceIn(1, img.height - srcY)

        drawImage(
            image = img,
            srcOffset = IntOffset(srcX, srcY),
            srcSize = IntSize(srcW, srcH),
            dstOffset = IntOffset.Zero,
            dstSize = IntSize(size.width.toInt().coerceAtLeast(1), size.height.toInt().coerceAtLeast(1)),
            alpha = if (isDark) 0.72f else 0.65f,
        )

        // Curved glass edge refraction strips (visibly bends/skews background along the 4 edges)
        val rimPx = (size.minDimension * 0.075f).toInt().coerceIn(8, 22)
        val skewX = (rw * 0.06f * bw).toInt()
        val skewY = (rh * 0.06f * bh).toInt()
        val wInt = size.width.toInt().coerceAtLeast(1)
        val hInt = size.height.toInt().coerceAtLeast(1)

        // Top refracted rim (pulled upward/outward)
        val topSrcY = (ry * bh - skewY).toInt().coerceIn(0, img.height - 2)
        val topSrcH = (rh * 0.14f * bh).toInt().coerceIn(1, img.height - topSrcY)
        drawImage(
            image = img,
            srcOffset = IntOffset(srcX, topSrcY),
            srcSize = IntSize(srcW, topSrcH),
            dstOffset = IntOffset(0, 0),
            dstSize = IntSize(wInt, rimPx),
            alpha = 0.55f,
        )
        // Bottom refracted rim (pulled downward/outward)
        val botSrcY = ((ry + rh * 0.86f) * bh + skewY).toInt().coerceIn(0, img.height - 2)
        val botSrcH = (rh * 0.14f * bh).toInt().coerceIn(1, img.height - botSrcY)
        drawImage(
            image = img,
            srcOffset = IntOffset(srcX, botSrcY),
            srcSize = IntSize(srcW, botSrcH),
            dstOffset = IntOffset(0, (hInt - rimPx).coerceAtLeast(0)),
            dstSize = IntSize(wInt, rimPx),
            alpha = 0.55f,
        )
        // Left refracted rim (pulled left/outward)
        val leftSrcX = (rx * bw - skewX).toInt().coerceIn(0, img.width - 2)
        val leftSrcW = (rw * 0.14f * bw).toInt().coerceIn(1, img.width - leftSrcX)
        drawImage(
            image = img,
            srcOffset = IntOffset(leftSrcX, srcY),
            srcSize = IntSize(leftSrcW, srcH),
            dstOffset = IntOffset(0, 0),
            dstSize = IntSize(rimPx, hInt),
            alpha = 0.50f,
        )
        // Right refracted rim (pulled right/outward)
        val rightSrcX = ((rx + rw * 0.86f) * bw + skewX).toInt().coerceIn(0, img.width - 2)
        val rightSrcW = (rw * 0.14f * bw).toInt().coerceIn(1, img.width - rightSrcX)
        drawImage(
            image = img,
            srcOffset = IntOffset(rightSrcX, srcY),
            srcSize = IntSize(rightSrcW, srcH),
            dstOffset = IntOffset((wInt - rimPx).coerceAtLeast(0), 0),
            dstSize = IntSize(rimPx, hInt),
            alpha = 0.50f,
        )
    }
}

@Composable
private fun AntiqueOsTitleBar(title: String, era: String, accent: Color? = null) {
    when (era) {
        // Windows 98 Solid: classic navy-to-blue title bar + beveled gray buttons
        "solid" -> {
            val barStart = accent ?: Color(0xFF000080)
            val barEnd = accent?.copy(alpha = 0.78f) ?: Color(0xFF1084D0)
            Column(modifier = Modifier.fillMaxWidth()) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(30.dp)
                        .background(Brush.horizontalGradient(listOf(barStart, barEnd)))
                        .padding(horizontal = 8.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = title.ifBlank { "Clere" },
                        color = Color.White,
                        fontSize = 12.5.sp,
                        fontWeight = FontWeight.ExtraBold,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f),
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(3.dp), verticalAlignment = Alignment.CenterVertically) {
                        AntiqueWindowBtn("_", Color(0xFFC0C0C0), Color.Black, radius = 0.dp)
                        AntiqueWindowBtn("□", Color(0xFFC0C0C0), Color.Black, radius = 0.dp)
                        AntiqueWindowBtn("×", Color(0xFFC0C0C0), Color.Black, radius = 0.dp)
                    }
                }
                HorizontalDivider(color = Color(0xFF808080), thickness = 1.dp)
            }
        }
        // Windows 10 Acrylic: flat dark bar + uppercase title + minimalist icons
        "scrim" -> {
            Column(modifier = Modifier.fillMaxWidth()) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(30.dp)
                        .background(Color(0xD815262E))
                        .padding(horizontal = 10.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = title.ifBlank { "Clere" }.uppercase(),
                        color = Color(0xFFE2E8F0),
                        fontSize = 11.5.sp,
                        fontWeight = FontWeight.Bold,
                        letterSpacing = 0.8.sp,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f),
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text("—", color = Color(0xCCFFFFFF), fontSize = 11.sp, fontWeight = FontWeight.Normal)
                        Text("□", color = Color(0xCCFFFFFF), fontSize = 11.sp, fontWeight = FontWeight.Normal)
                        Text("✕", color = Color(0xE6FFFFFF), fontSize = 11.5.sp, fontWeight = FontWeight.Normal)
                    }
                }
                HorizontalDivider(color = Color(0x28FFFFFF), thickness = 1.dp)
            }
        }
        // Windows Vista / 7 Aero Glass: icy-blue glossy bar + red close button
        else -> {
            Column(modifier = Modifier.fillMaxWidth()) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(30.dp)
                        .background(Brush.verticalGradient(listOf(Color(0xFFEAF6FD), Color(0xFFC5E1F2))))
                        .padding(horizontal = 10.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(
                        text = title.ifBlank { "Clere" },
                        color = Color(0xFF0A1F33),
                        fontSize = 12.5.sp,
                        fontWeight = FontWeight.ExtraBold,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f),
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(4.dp), verticalAlignment = Alignment.CenterVertically) {
                        AntiqueWindowBtn("_", Color(0xFFDDEBF4), Color(0xFF1E293B))
                        AntiqueWindowBtn("□", Color(0xFFDDEBF4), Color(0xFF1E293B))
                        AntiqueWindowBtn("×", Color(0xFFD94A38), Color.White, wide = true)
                    }
                }
                HorizontalDivider(color = Color(0x553A5A6E), thickness = 1.dp)
            }
        }
    }
}

@Composable
private fun AntiqueWindowBtn(
    symbol: String,
    bg: Color,
    fg: Color,
    wide: Boolean = false,
    radius: Dp = 3.dp,
) {
    val shape = RoundedCornerShape(radius)
    Box(
        modifier = Modifier
            .height(18.dp)
            .clip(shape)
            .background(bg)
            .border(1.dp, Color(0x773A5A6E), shape)
            .padding(horizontal = if (wide) 8.dp else 5.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(symbol, color = fg, fontSize = 10.5.sp, fontWeight = FontWeight.Black, lineHeight = 11.sp)
    }
}

@Composable
private fun OrchardOsTitleBar(title: String, era: String) {
    when (era) {
        // Classic System 7 / Mac OS 9 Platinum: horizontal pinstripes + square close box
        "solid" -> {
            Column(modifier = Modifier.fillMaxWidth()) {
                Box(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(30.dp)
                        .background(Color(0xFFE6E6E6))
                        .drawBehind {
                            var y = 5f
                            while (y < size.height - 4f) {
                                drawLine(
                                    color = Color(0xFF9E9E9E),
                                    start = Offset(6f, y),
                                    end = Offset(size.width - 6f, y),
                                    strokeWidth = 1.2f,
                                )
                                y += 4.5f
                            }
                        }
                        .padding(horizontal = 8.dp),
                ) {
                    // Classic square close box on left
                    Box(
                        modifier = Modifier
                            .align(Alignment.CenterStart)
                            .size(14.dp)
                            .background(Color(0xFFEAEAEA))
                            .border(1.5.dp, Color(0xFF222222))
                    )
                    // Right-aligned title with clean backing over pinstripes
                    Box(
                        modifier = Modifier
                            .align(Alignment.CenterEnd)
                            .background(Color(0xFFE6E6E6))
                            .padding(horizontal = 6.dp),
                    ) {
                        Text(
                            text = title.ifBlank { "Clere" },
                            color = Color(0xFF111111),
                            fontSize = 12.5.sp,
                            fontWeight = FontWeight.ExtraBold,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis,
                        )
                    }
                }
                HorizontalDivider(color = Color(0xFF222222), thickness = 1.2.dp)
            }
        }
        // macOS Dark Mode Vibrancy: dark slate title bar + traffic lights + light title
        "scrim" -> {
            Column(modifier = Modifier.fillMaxWidth()) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(30.dp)
                        .background(Brush.verticalGradient(listOf(Color(0xFF2A3548), Color(0xFF202A3C))))
                        .padding(horizontal = 10.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                        Box(modifier = Modifier.size(11.dp).clip(CircleShape).background(Color(0xFFFF5F56)))
                        Box(modifier = Modifier.size(11.dp).clip(CircleShape).background(Color(0xFFFFBD2E)))
                        Box(modifier = Modifier.size(11.dp).clip(CircleShape).background(Color(0xFF27C93F)))
                    }
                    Text(
                        text = title.ifBlank { "Clere" },
                        color = Color(0xFFE2E8F0),
                        fontSize = 12.5.sp,
                        fontWeight = FontWeight.Bold,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                HorizontalDivider(color = Color(0x28FFFFFF), thickness = 1.dp)
            }
        }
        // Mac OS X Aqua Glass: brushed silver title bar + candy traffic lights
        else -> {
            Column(modifier = Modifier.fillMaxWidth()) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(30.dp)
                        .background(Brush.verticalGradient(listOf(Color(0xFFEDF1F7), Color(0xFFD4DCE6))))
                        .padding(horizontal = 10.dp),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                        Box(modifier = Modifier.size(11.dp).clip(CircleShape).background(Color(0xFFFF5F56)).border(0.5.dp, Color(0x44000000), CircleShape))
                        Box(modifier = Modifier.size(11.dp).clip(CircleShape).background(Color(0xFFFFBD2E)).border(0.5.dp, Color(0x44000000), CircleShape))
                        Box(modifier = Modifier.size(11.dp).clip(CircleShape).background(Color(0xFF27C93F)).border(0.5.dp, Color(0x44000000), CircleShape))
                    }
                    Text(
                        text = title.ifBlank { "Clere" },
                        color = Color(0xFF1E293B),
                        fontSize = 12.5.sp,
                        fontWeight = FontWeight.Bold,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                    )
                }
                HorizontalDivider(color = Color(0x330F172A), thickness = 1.dp)
            }
        }
    }
}

/**
 * Full-parity status bar surface honoring Molten Silica Liquid Glass optical refraction,
 * Mid-Century Modern surfaces, all 4 Antique OS eras, all 4 Orchard OS eras, and per-bar
 * backdrop / accentColor / cardTint / tintOpacity / textColor overrides.
 */
@Composable
fun ClereStatusBarSurface(
    cfg: StatusBarCfg,
    palette: ClerePalette,
    isPill: Boolean,
    isBottom: Boolean,
    modifier: Modifier = Modifier,
    content: @Composable BoxScope.() -> Unit,
) {
    val mode = cfg.backdrop.ifBlank { "glass" }.lowercase()
    val isClear = mode in listOf("clear", "transparent", "halo")
    val isInverted = mode == "inverted"
    val isAntique = palette.chromeStyle == CardChromeStyle.ANTIQUE_OS
    val isOrchard = palette.chromeStyle == CardChromeStyle.ORCHARD_OS
    val customAccent = parseHexColorOrNull(cfg.accentColor)
    val tintMode = cfg.cardTint.lowercase()
    val op = cfg.tintOpacity.coerceIn(0.10f, 0.85f)
    val isSquaredTheme = (isAntique && (mode == "solid" || mode == "scrim")) || (isOrchard && mode == "solid")
    val barCornerRadius = if (isSquaredTheme) 0.dp else palette.cardRadius
    val shape = when {
        isPill -> RoundedCornerShape(999.dp)
        isBottom -> RoundedCornerShape(
            topStart = barCornerRadius,
            topEnd = barCornerRadius,
            bottomStart = 0.dp,
            bottomEnd = 0.dp,
        )
        else -> RoundedCornerShape(
            topStart = 0.dp,
            topEnd = 0.dp,
            bottomStart = barCornerRadius,
            bottomEnd = barCornerRadius,
        )
    }

    // 1. Molten Silica Liquid Glass optical refraction over active wallpaper strip
    val isMoltenSilicaGlass = !isClear &&
        !isInverted &&
        mode == "glass" &&
        palette.chromeStyle == CardChromeStyle.STANDARD &&
        palette.themeId in listOf("ambient_dark", "glass_light")

    if (isMoltenSilicaGlass) {
        val bgBmp = LocalBackdropBitmap.current
        val barRect = when {
            isPill && isBottom -> WidgetRectPct(24f, 94.5f, 52f, 4.5f)
            isPill -> WidgetRectPct(24f, 1.0f, 52f, 4.5f)
            isBottom -> WidgetRectPct(0f, 95.5f, 100f, 4.5f)
            else -> WidgetRectPct(0f, 0f, 100f, 4.5f)
        }
        val glassTintTop = if (customAccent != null && tintMode != "neutral") {
            customAccent.copy(alpha = (op * 0.72f).coerceIn(0.14f, 0.58f))
        } else if (palette.isDark) {
            Color(0x6E10192D)
        } else {
            Color(0x88FFFFFF)
        }
        val glassTintBottom = if (customAccent != null && tintMode == "tinted") {
            customAccent.copy(alpha = (op * 0.62f).coerceIn(0.12f, 0.52f))
        } else if (palette.isDark) {
            Color(0x820B1120)
        } else {
            Color(0x70EEF4FF)
        }
        val specularRim = Brush.linearGradient(
            colors = if (palette.isDark) {
                listOf(Color(0x80FFFFFF), Color(0x20FFFFFF), Color(0x4893C5FD))
            } else {
                listOf(Color(0xE6FFFFFF), Color(0x55FFFFFF), Color(0x400F172A))
            },
            start = Offset(0f, 0f),
            end = Offset(900f, 120f),
        )
        Box(
            modifier = modifier
                .clip(shape)
                .border(BorderStroke(1.25.dp, specularRim), shape)
        ) {
            if (bgBmp != null) {
                Box(modifier = Modifier.matchParentSize()) {
                    LiquidGlassRefractionLayer(
                        bitmap = bgBmp,
                        rect = barRect,
                        isDark = palette.isDark,
                    )
                }
            }
            Box(
                modifier = Modifier
                    .matchParentSize()
                    .background(Brush.verticalGradient(listOf(glassTintTop, glassTintBottom)))
            )
            // Subtle caustic specular highlight across the glass bar
            Box(
                modifier = Modifier
                    .matchParentSize()
                    .background(
                        Brush.linearGradient(
                            colors = if (palette.isDark) {
                                listOf(Color(0x28FFFFFF), Color.Transparent, Color(0x1493C5FD))
                            } else {
                                listOf(Color(0x45FFFFFF), Color.Transparent, Color(0x18FFFFFF))
                            },
                            start = Offset(0f, 0f),
                            end = Offset(800f, 120f),
                        )
                    )
            )
            Box(
                modifier = if (isPill) Modifier.wrapContentWidth().fillMaxHeight() else Modifier.fillMaxSize(),
                content = content,
            )
        }
        return
    }

    // 2. All other themes & OS Eras (Antique OS, Orchard OS, MCM, Solid/Scrim/Inverted/Transparent)
    val baseTop = when {
        isAntique && mode == "solid" -> Color(0xFFD0D0D0)
        isAntique && mode == "scrim" -> Color(0xEB10222A)
        isAntique && mode == "glass" -> Color(0xE8DCF0FB)
        isOrchard && mode == "solid" -> Color(0xFFEAEAEA)
        isOrchard && mode == "scrim" -> Color(0xEB1B2538)
        isOrchard && mode == "glass" -> Color(0xF0EDF1F7)
        mode == "solid" -> palette.cardSolidBg
        mode == "scrim" -> if (palette.isDark) Color(0xCC060912) else Color(0xD8FFFFFF)
        isClear -> Color.Transparent
        mode == "soft_veil" -> palette.cardBg.copy(alpha = 0.45f)
        isInverted -> if (palette.isDark) Color(0xF5F8FAFC) else Color(0xF20F172A)
        else -> palette.cardBg
    }
    val baseBottom = when {
        isAntique && mode == "solid" -> Color(0xFFC0C0C0)
        isAntique && mode == "scrim" -> Color(0xF00D1C24)
        isAntique && mode == "glass" -> Color(0xE8B8DCEF)
        isOrchard && mode == "solid" -> Color(0xFFE0E0E0)
        isOrchard && mode == "scrim" -> Color(0xF0151E2E)
        isOrchard && mode == "glass" -> Color(0xF0D2DCE8)
        mode == "solid" -> palette.cardSolidBg
        mode == "scrim" -> if (palette.isDark) Color(0xD9060912) else Color(0xE6F1F5F9)
        isClear -> Color.Transparent
        mode == "soft_veil" -> palette.cardBgBottom.copy(alpha = 0.45f)
        isInverted -> if (palette.isDark) Color(0xF0E2E8F0) else Color(0xF51E293B)
        else -> palette.cardBgBottom
    }
    val finalTop = when {
        isClear || customAccent == null -> baseTop
        tintMode == "tinted" || tintMode == "gradient" -> customAccent.copy(alpha = op)
        else -> baseTop
    }
    val finalBottom = when {
        isClear || customAccent == null -> baseBottom
        tintMode == "tinted" -> customAccent.copy(alpha = (op * 0.88f).coerceIn(0.08f, 0.80f))
        tintMode == "gradient" -> baseBottom
        else -> baseBottom
    }
    val borderColor = when {
        isClear -> Color.Transparent
        isAntique && mode == "solid" -> Color(0xFF404040)
        isAntique && mode == "scrim" -> customAccent?.copy(alpha = 0.65f) ?: Color(0x44FFFFFF)
        isAntique && mode == "glass" -> Color(0xFF3A5A6E)
        isOrchard && mode == "solid" -> Color(0xFF1A1A1A)
        isOrchard && mode == "scrim" -> Color(0x33FFFFFF)
        isOrchard && mode == "glass" -> Color(0x440F172A)
        isInverted -> if (palette.isDark) Color(0x440F172A) else Color(0x44FFFFFF)
        customAccent != null && tintMode != "neutral" -> customAccent.copy(alpha = 0.55f)
        else -> palette.cardBorder
    }

    // Classic OS 9 Platinum pinstripe modifier
    val platinumMod = if (!isClear && isOrchard && mode == "solid") {
        Modifier.drawBehind {
            var y = 4f
            while (y < size.height - 3f) {
                drawLine(
                    color = Color(0x558A8A8A),
                    start = Offset(0f, y),
                    end = Offset(size.width, y),
                    strokeWidth = 1f,
                )
                y += 4.5f
            }
        }
    } else Modifier

    // Classic Windows 98 3D bevel highlight modifier
    val win98BevelMod = if (!isClear && isAntique && mode == "solid") {
        Modifier.drawBehind {
            // Crisp white top/left highlight + dark gray bottom/right shadow
            drawLine(Color(0xFFFFFFFF), Offset(0f, 0.75f), Offset(size.width, 0.75f), 1.5f)
            drawLine(Color(0xFF555555), Offset(0f, size.height - 0.75f), Offset(size.width, size.height - 0.75f), 1.5f)
        }
    } else Modifier

    Box(
        modifier = modifier
            .clip(shape)
            .background(Brush.verticalGradient(listOf(finalTop, finalBottom)))
            .then(platinumMod)
            .then(win98BevelMod)
            .then(
                if (borderColor != Color.Transparent && (isPill || barCornerRadius > 0.dp)) {
                    Modifier.border(
                        BorderStroke(if (isAntique && mode == "solid") 1.5.dp else 1.dp, borderColor),
                        shape,
                    )
                } else Modifier
            )
    ) {
        // Aero Glass & Aqua Glass top glossy sheen (use matchParentSize so pill wrapContentWidth stays tight)
        if (!isClear && ((isAntique && mode == "glass") || (isOrchard && mode == "glass"))) {
            Box(
                modifier = Modifier
                    .matchParentSize()
                    .background(
                        Brush.verticalGradient(
                            0.0f to Color(0x66FFFFFF),
                            0.46f to Color(0x18FFFFFF),
                            0.47f to Color.Transparent,
                            1.0f to Color.Transparent,
                        )
                    )
            )
        }
        if (!isPill && barCornerRadius == 0.dp && borderColor != Color.Transparent) {
            Box(
                modifier = Modifier
                    .align(if (isBottom) Alignment.TopCenter else Alignment.BottomCenter)
                    .fillMaxWidth()
                    .height(if ((isAntique || isOrchard) && mode == "solid") 1.5.dp else 1.dp)
                    .background(borderColor)
            )
        }
        Box(
            modifier = if (isPill) Modifier.wrapContentWidth().fillMaxHeight() else Modifier.fillMaxSize(),
            content = content,
        )
    }
}
