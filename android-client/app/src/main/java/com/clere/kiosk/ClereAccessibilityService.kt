package com.clere.kiosk

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.graphics.Path
import android.os.Build
import android.os.Bundle
import android.util.DisplayMetrics
import android.util.Log
import android.view.WindowManager
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo

/**
 * Bundled AccessibilityService for Clere MDM remote touch, swipe, navigation keys, and text input.
 * Activated on demand via ADB or Android Accessibility Settings; performs zero background logging.
 */
class ClereAccessibilityService : AccessibilityService() {

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
        Log.i(TAG, "ClereAccessibilityService connected")
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        // Intentionally no-op: we only use this service for explicit remote input commands.
    }

    override fun onInterrupt() {
        // No-op
    }

    override fun onUnbind(intent: android.content.Intent?): Boolean {
        if (instance === this) instance = null
        return super.onUnbind(intent)
    }

    override fun onDestroy() {
        if (instance === this) instance = null
        super.onDestroy()
    }

    private fun getScreenDimensions(): Pair<Int, Int> {
        val wm = getSystemService(Context.WINDOW_SERVICE) as WindowManager
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val bounds = wm.currentWindowMetrics.bounds
            bounds.width().coerceAtLeast(1) to bounds.height().coerceAtLeast(1)
        } else {
            val dm = DisplayMetrics()
            @Suppress("DEPRECATION")
            wm.defaultDisplay.getRealMetrics(dm)
            dm.widthPixels.coerceAtLeast(1) to dm.heightPixels.coerceAtLeast(1)
        }
    }

    fun tap(xNorm: Float, yNorm: Float): Boolean {
        val (w, h) = getScreenDimensions()
        val x = (xNorm.coerceIn(0f, 1f) * (w - 1)).coerceIn(0f, (w - 1).toFloat())
        val y = (yNorm.coerceIn(0f, 1f) * (h - 1)).coerceIn(0f, (h - 1).toFloat())
        val path = Path().apply { moveTo(x, y) }
        val gesture = GestureDescription.Builder()
            .addStroke(GestureDescription.StrokeDescription(path, 0L, 45L))
            .build()
        return dispatchGesture(gesture, null, null)
    }

    fun swipe(x1Norm: Float, y1Norm: Float, x2Norm: Float, y2Norm: Float, durationMs: Long = 220L): Boolean {
        val (w, h) = getScreenDimensions()
        val x1 = (x1Norm.coerceIn(0f, 1f) * (w - 1)).coerceIn(0f, (w - 1).toFloat())
        val y1 = (y1Norm.coerceIn(0f, 1f) * (h - 1)).coerceIn(0f, (h - 1).toFloat())
        val x2 = (x2Norm.coerceIn(0f, 1f) * (w - 1)).coerceIn(0f, (w - 1).toFloat())
        val y2 = (y2Norm.coerceIn(0f, 1f) * (h - 1)).coerceIn(0f, (h - 1).toFloat())
        val dur = durationMs.coerceIn(50L, 2000L)
        val path = Path().apply {
            moveTo(x1, y1)
            lineTo(x2, y2)
        }
        val gesture = GestureDescription.Builder()
            .addStroke(GestureDescription.StrokeDescription(path, 0L, dur))
            .build()
        return dispatchGesture(gesture, null, null)
    }

    fun pressKey(key: String): Boolean {
        return when (key.trim().lowercase()) {
            "back" -> performGlobalAction(GLOBAL_ACTION_BACK)
            "home" -> performGlobalAction(GLOBAL_ACTION_HOME)
            "recents", "overview" -> performGlobalAction(GLOBAL_ACTION_RECENTS)
            "enter" -> sendImeEnter()
            "backspace" -> sendBackspace()
            "tab" -> moveFocusNext()
            else -> throw IllegalArgumentException(
                "Unsupported key: '$key' (expected back, home, recents, enter, backspace, or tab)"
            )
        }
    }

    private fun sendImeEnter(): Boolean {
        val focused = findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
            ?: rootInActiveWindow?.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
            ?: return false
        return try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                focused.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.id)
            } else {
                val existing = focused.text?.toString() ?: ""
                val args = Bundle().apply {
                    putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, "$existing\n")
                }
                focused.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)
            }
        } finally {
            @Suppress("DEPRECATION")
            focused.recycle()
        }
    }

    private fun sendBackspace(): Boolean {
        val focused = findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
            ?: rootInActiveWindow?.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
            ?: return false
        return try {
            val existing = focused.text?.toString() ?: ""
            if (existing.isEmpty()) return true
            val args = Bundle().apply {
                putCharSequence(
                    AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE,
                    existing.dropLast(1)
                )
            }
            focused.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)
        } finally {
            @Suppress("DEPRECATION")
            focused.recycle()
        }
    }

    private fun moveFocusNext(): Boolean {
        val focused = findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
            ?: rootInActiveWindow?.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
            ?: return false
        return try {
            val next = focused.focusSearch(android.view.View.FOCUS_FORWARD)
            if (next != null) {
                val ok = next.performAction(AccessibilityNodeInfo.ACTION_FOCUS)
                @Suppress("DEPRECATION")
                next.recycle()
                ok
            } else {
                false
            }
        } finally {
            @Suppress("DEPRECATION")
            focused.recycle()
        }
    }

    fun inputText(text: String): Boolean {
        val focused = findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
            ?: rootInActiveWindow?.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
            ?: throw IllegalStateException("No focused text input field on screen")
        return try {
            val existing = focused.text?.toString() ?: ""
            val args = Bundle().apply {
                putCharSequence(
                    AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE,
                    existing + text
                )
            }
            if (focused.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)) {
                true
            } else {
                // Fallback: copy to clipboard and paste into focused field
                val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
                cm.setPrimaryClip(ClipData.newPlainText("clere_input", text))
                focused.performAction(AccessibilityNodeInfo.ACTION_PASTE)
            }
        } finally {
            @Suppress("DEPRECATION")
            focused.recycle()
        }
    }

    companion object {
        private const val TAG = "ClereA11y"

        @Volatile
        var instance: ClereAccessibilityService? = null

        fun isRunning(): Boolean = instance != null

        fun requireInstance(): ClereAccessibilityService =
            instance ?: throw IllegalStateException(
                "Clere Accessibility Service is not enabled. Enable it via ADB or Android Settings → Accessibility."
            )
    }
}
