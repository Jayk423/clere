package com.clere.kiosk

import org.json.JSONObject

typealias CommandHandler = (params: JSONObject) -> Any?

/**
 * Namespaced RPC command registry.
 * Adding new MDM or kiosk capabilities (e.g. audio.tts, media.play, sensors.configure)
 * only requires registering a new handler here — no protocol changes needed.
 */
class CommandRegistry(
    private val prefs: Prefs,
    private val controller: DeviceController,
) {
    private val handlers = LinkedHashMap<String, CommandHandler>()

    init {
        register("screen.on") {
            controller.screenOn()
            JSONObject().put("screen_on", true)
        }
        register("screen.off") {
            controller.screenOff()
            JSONObject().put("screen_on", false)
        }
        register("display.brightness") { params ->
            val v = params.optInt("value", 180).coerceIn(0, 255)
            controller.setBrightness(v)
            JSONObject().put("screen_brightness", v).put("auto_brightness", false)
        }
        register("display.auto_brightness") { params ->
            val enabled = params.optBoolean("enabled", true)
            controller.setAutoBrightness(enabled)
            JSONObject().put("auto_brightness", controller.isAutoBrightnessEnabled())
        }
        register("display.blackout") { params ->
            val enabled = params.optBoolean("enabled", true)
            prefs.blackoutActive = enabled
            KioskActivity.currentInstance?.setBlackout(enabled)
            JSONObject().put("blackout_active", enabled)
        }
        register("app.launch") { params ->
            val pkg = params.optString("package", "").trim()
            if (pkg.isBlank()) throw IllegalArgumentException("Missing 'package' parameter")
            val ok = controller.launchApp(pkg)
            if (!ok) throw IllegalStateException("App '$pkg' is not installed or has no launcher activity")
            JSONObject().put("launched", pkg)
        }
        register("app.list") {
            controller.listLaunchableApps()
        }
        register("app.foreground") {
            controller.bringToForeground()
            JSONObject().put("foreground", true)
        }
        register("browser.reload") {
            KioskActivity.currentInstance?.reloadDashboard()
            JSONObject().put("reloaded", true)
        }
        register("device.screenshot") {
            val act = KioskActivity.currentInstance
                ?: throw IllegalStateException("KioskActivity is not active for screenshot capture")
            val b64 = act.captureScreenshotBase64()
            JSONObject().put("png_base64", b64)
        }
        register("system.reboot") {
            controller.reboot()
            JSONObject().put("rebooting", true)
        }
        register("system.wipe") { params ->
            val confirm = params.optString("confirm", "").trim()
            controller.factoryWipe(confirm)
            JSONObject().put("wiping", true)
        }
        register("system.ota") { params ->
            val rawUrl = params.optString("apk_url", "").trim()
            val apkPath = params.optString("apk_path", "/api/tablet/apk").trim()
            val url = if (rawUrl.isNotBlank()) rawUrl else "${prefs.serverUrl}$apkPath"
            val sha = params.optString("apk_sha256", "").trim().ifBlank { null }
            // Wake screen right before self-OTA so Doze doesn't defer relaunch after install
            controller.screenOn()
            controller.startSilentOtaUpdate(url, sha, relaunchKiosk = true)
            JSONObject().put("ota_started", true)
        }
        register("app.install") { params ->
            val rawUrl = params.optString("apk_url", "").trim()
            val apkPath = params.optString("apk_path", "").trim()
            val url = if (rawUrl.isNotBlank()) rawUrl else "${prefs.serverUrl}$apkPath"
            val sha = params.optString("apk_sha256", "").trim().ifBlank { null }
            controller.startSilentOtaUpdate(url, sha, relaunchKiosk = false)
            JSONObject().put("install_started", true)
        }
        register("policy.sync") { params ->
            prefs.applyPolicy(params)
            controller.reconcileDeviceOwnerPolicies(KioskActivity.currentInstance)
            KioskActivity.currentInstance?.applyOrientationLock()
            KioskActivity.currentInstance?.loadConfiguredUrlIfChanged()
            JSONObject().put("policy_applied", true)
        }
        register("audio.volume") { params ->
            val pct = params.optInt("percent", 50).coerceIn(0, 100)
            val actual = controller.setMediaVolumePercent(pct)
            JSONObject().put("media_volume_pct", actual).put("media_muted", actual == 0)
        }
        register("audio.mute") { params ->
            val muted = params.optBoolean("muted", true)
            val actual = controller.setMediaMuted(muted)
            JSONObject().put("media_muted", actual).put("media_volume_pct", controller.getMediaVolumePercent())
        }
        register("media.control") { params ->
            val act = params.optString("action", "play_pause")
            controller.dispatchMediaControl(act)
            JSONObject().put("action", act).put("dispatched", true)
        }
        register("device.logs") { params ->
            val lines = params.optInt("lines", 200).coerceIn(20, 500)
            JSONObject().put("lines", controller.collectRecentLogs(lines))
        }
        register("input.tap") { params ->
            val x = params.optDouble("x_norm", -1.0).toFloat()
            val y = params.optDouble("y_norm", -1.0).toFloat()
            if (x !in 0f..1f || y !in 0f..1f) {
                throw IllegalArgumentException("x_norm and y_norm must be between 0.0 and 1.0")
            }
            val ok = ClereAccessibilityService.requireInstance().tap(x, y)
            JSONObject().put("dispatched", ok)
        }
        register("input.swipe") { params ->
            val x1 = params.optDouble("x1", -1.0).toFloat()
            val y1 = params.optDouble("y1", -1.0).toFloat()
            val x2 = params.optDouble("x2", -1.0).toFloat()
            val y2 = params.optDouble("y2", -1.0).toFloat()
            val dur = params.optLong("duration_ms", 220L)
            if (x1 !in 0f..1f || y1 !in 0f..1f || x2 !in 0f..1f || y2 !in 0f..1f) {
                throw IllegalArgumentException("Swipe coordinates must be normalized in 0.0..1.0")
            }
            val ok = ClereAccessibilityService.requireInstance().swipe(x1, y1, x2, y2, dur)
            JSONObject().put("dispatched", ok)
        }
        register("input.key") { params ->
            val key = params.optString("key", "").trim().lowercase()
            if (key.isBlank()) throw IllegalArgumentException("Missing 'key' parameter")
            when (key) {
                "vol_up", "vol_down" -> {
                    val vol = controller.adjustMediaVolume(raise = key == "vol_up")
                    JSONObject().put("key", key).put("media_volume_pct", vol).put("dispatched", true)
                }
                "recents", "overview" -> {
                    if (controller.isLockTaskActive()) {
                        throw IllegalStateException("Recents is blocked by Android while Lock Task Mode is active")
                    }
                    val ok = ClereAccessibilityService.requireInstance().pressKey("recents")
                    JSONObject().put("key", key).put("dispatched", ok)
                }
                "back" -> {
                    if (KioskActivity.isForeground && KioskActivity.currentInstance?.goBackIfPossible() == true) {
                        JSONObject().put("key", key).put("dispatched", true).put("source", "webview")
                    } else {
                        val ok = ClereAccessibilityService.requireInstance().pressKey("back")
                        JSONObject().put("key", key).put("dispatched", ok)
                    }
                }
                "home" -> {
                    val ok = ClereAccessibilityService.requireInstance().pressKey("home")
                    if (!KioskActivity.isForeground) {
                        controller.bringToForeground()
                    }
                    JSONObject().put("key", key).put("dispatched", ok)
                }
                else -> {
                    val ok = ClereAccessibilityService.requireInstance().pressKey(key)
                    JSONObject().put("key", key).put("dispatched", ok)
                }
            }
        }
        register("input.text") { params ->
            val text = params.optString("text", "")
            if (text.isEmpty()) throw IllegalArgumentException("Missing 'text' parameter")
            val ok = ClereAccessibilityService.requireInstance().inputText(text)
            JSONObject().put("dispatched", ok)
        }
        register("stream.start") { params ->
            val svc = ClereAgentService.instance
                ?: throw IllegalStateException("ClereAgentService is not running")
            val fps = params.optInt("fps", 12)
            val maxW = params.optInt("max_width", 960)
            val quality = params.optInt("quality", 70)
            val mode = params.optString("mode", "auto")
            val (w, h, activeMode) = svc.startScreenStream(fps = fps, maxWidth = maxW, quality = quality, mode = mode)
            JSONObject().put("streaming", true).put("width", w).put("height", h).put("mode", activeMode)
        }
        register("stream.stop") {
            ClereAgentService.instance?.stopScreenStream()
            JSONObject().put("streaming", false)
        }
    }

    fun register(command: String, handler: CommandHandler) {
        handlers[command] = handler
    }

    fun dispatch(command: String, params: JSONObject): Any? {
        val handler = handlers[command]
            ?: throw IllegalArgumentException("Unsupported command: '$command'")
        return handler(params)
    }
}
