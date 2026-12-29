package com.clere.kiosk.nativeui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp

data class ClerePalette(
    val isDark: Boolean,
    val bgTop: Color,
    val bgBottom: Color,
    val cardBg: Color,
    val cardSolidBg: Color,
    val cardBorder: Color,
    val textPrimary: Color,
    val textSecondary: Color,
    val accent: Color,
    val positive: Color,
    val negative: Color,
    val cardRadius: Dp,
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
            isDark = false,
            bgTop = Color(0xFFEFF3F9),
            bgBottom = Color(0xFFDFE7F2),
            cardBg = Color(0xCCFFFFFF),
            cardSolidBg = Color(0xF5FFFFFF),
            cardBorder = Color(0x330F172A),
            textPrimary = Color(0xFF0F172A),
            textSecondary = Color(0xFF475569),
            accent = Color(0xFF2563EB),
            positive = Color(0xFF059669),
            negative = Color(0xFFDC2626),
            cardRadius = 20.dp,
        )
        "mcm_light" -> ClerePalette(
            isDark = false,
            bgTop = Color(0xFFF4EFE6),
            bgBottom = Color(0xFFE8DFCE),
            cardBg = Color(0xE8FBF8F1),
            cardSolidBg = Color(0xFFFDFBF6),
            cardBorder = Color(0x333B2F23),
            textPrimary = Color(0xFF231D17),
            textSecondary = Color(0xFF6B5D4D),
            accent = Color(0xFFD96B27),
            positive = Color(0xFF3E7A58),
            negative = Color(0xFFC0422A),
            cardRadius = 14.dp,
        )
        "mcm_dark" -> ClerePalette(
            isDark = true,
            bgTop = Color(0xFF1D1A16),
            bgBottom = Color(0xFF13110E),
            cardBg = Color(0xCC29241E),
            cardSolidBg = Color(0xF229241E),
            cardBorder = Color(0x33F3E8D2),
            textPrimary = Color(0xFFF5EFE3),
            textSecondary = Color(0xFFB5A894),
            accent = Color(0xFFE68A3E),
            positive = Color(0xFF63B382),
            negative = Color(0xFFE06652),
            cardRadius = 14.dp,
        )
        "mcm_auto" -> if (sysDark) resolveClerePalette("mcm_dark") else resolveClerePalette("mcm_light")
        "antique_os" -> ClerePalette(
            isDark = false,
            bgTop = Color(0xFF008080),
            bgBottom = Color(0xFF006666),
            cardBg = Color(0xF0DFDFDF),
            cardSolidBg = Color(0xFFC0C0C0),
            cardBorder = Color(0xFF404040),
            textPrimary = Color(0xFF000000),
            textSecondary = Color(0xFF3A3A3A),
            accent = Color(0xFF000080),
            positive = Color(0xFF006400),
            negative = Color(0xFF990000),
            cardRadius = 4.dp,
        )
        "orchard_os" -> ClerePalette(
            isDark = sysDark,
            bgTop = if (sysDark) Color(0xFF161B26) else Color(0xFFE8EEF5),
            bgBottom = if (sysDark) Color(0xFF0D1119) else Color(0xFFD2DCE8),
            cardBg = if (sysDark) Color(0xB81E2534) else Color(0xCCF7F9FC),
            cardSolidBg = if (sysDark) Color(0xF01E2534) else Color(0xF5FFFFFF),
            cardBorder = if (sysDark) Color(0x33FFFFFF) else Color(0x2E0F172A),
            textPrimary = if (sysDark) Color(0xFFF8FAFC) else Color(0xFF0F172A),
            textSecondary = if (sysDark) Color(0xFF94A3B8) else Color(0xFF475569),
            accent = Color(0xFF007AFF),
            positive = Color(0xFF34C759),
            negative = Color(0xFFFF3B30),
            cardRadius = 16.dp,
        )
        "ambient_auto" -> if (sysDark) resolveClerePalette("ambient_dark") else resolveClerePalette("glass_light")
        else -> ClerePalette(
            isDark = true,
            bgTop = Color(0xFF0E1525),
            bgBottom = Color(0xFF070B14),
            cardBg = Color(0xA6141C2E),
            cardSolidBg = Color(0xEE141C2E),
            cardBorder = Color(0x2EFFFFFF),
            textPrimary = Color(0xFFF8FAFC),
            textSecondary = Color(0xFF94A3B8),
            accent = Color(0xFF60A5FA),
            positive = Color(0xFF34D399),
            negative = Color(0xFFF87171),
            cardRadius = 20.dp,
        )
    }
}

@Composable
fun ClereCard(
    style: WidgetStyle,
    palette: ClerePalette,
    modifier: Modifier = Modifier,
    contentPadding: Dp = 14.dp,
    content: @Composable BoxScope.() -> Unit,
) {
    val shape = RoundedCornerShape(palette.cardRadius)
    val customAccent = parseHexColorOrNull(style.accentColor)
    val baseBg = when (style.cardStyle.lowercase()) {
        "solid" -> palette.cardSolidBg
        "clear", "transparent" -> Color.Transparent
        "soft_veil" -> palette.cardBg.copy(alpha = 0.45f)
        else -> palette.cardBg
    }
    val finalBg = if (style.cardTint == "tinted" && customAccent != null && style.cardStyle != "clear") {
        customAccent.copy(alpha = style.tintOpacity.coerceIn(0.14f, 0.72f))
    } else {
        baseBg
    }

    val borderMod = if (style.borderless || style.cardStyle.lowercase() == "clear") {
        Modifier
    } else {
        Modifier.border(
            BorderStroke(1.dp, customAccent?.copy(alpha = 0.35f) ?: palette.cardBorder),
            shape = shape,
        )
    }

    Box(
        modifier = modifier
            .clip(shape)
            .background(
                if (style.cardStyle.lowercase() == "glass" && style.cardTint != "tinted") {
                    Brush.verticalGradient(
                        listOf(
                            finalBg.copy(alpha = (finalBg.alpha + 0.08f).coerceAtMost(0.95f)),
                            finalBg,
                        )
                    )
                } else {
                    Brush.verticalGradient(listOf(finalBg, finalBg))
                }
            )
            .then(borderMod)
            .padding(contentPadding),
        content = content,
    )
}
