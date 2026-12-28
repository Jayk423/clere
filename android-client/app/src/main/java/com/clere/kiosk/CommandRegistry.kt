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
            KioskActivity.currentInstance?.loadConfiguredUrlIfChanged()
            JSONObject().put("policy_applied", true)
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
