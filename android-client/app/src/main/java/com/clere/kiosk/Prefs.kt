package com.clere.kiosk

import android.content.Context
import android.content.SharedPreferences
import org.json.JSONArray
import org.json.JSONObject

class Prefs(context: Context) {
    private val sp: SharedPreferences =
        context.applicationContext.getSharedPreferences("clere_kiosk_prefs", Context.MODE_PRIVATE)

    var serverUrl: String
        get() = sp.getString("server_url", "")?.trim()?.trimEnd('/') ?: ""
        set(value) = sp.edit().putString("server_url", value.trim().trimEnd('/')).apply()

    var deviceId: String
        get() = sp.getString("device_id", "")?.trim() ?: ""
        set(value) = sp.edit().putString("device_id", value.trim()).apply()

    var agentToken: String
        get() = sp.getString("agent_token", "")?.trim() ?: ""
        set(value) = sp.edit().putString("agent_token", value.trim()).apply()

    var kioskUrl: String
        get() = sp.getString("kiosk_url", "")?.trim() ?: ""
        set(value) = sp.edit().putString("kiosk_url", value.trim()).apply()

    var serverCertSha256: String
        get() = sp.getString("server_cert_sha256", "")?.trim()?.lowercase() ?: ""
        set(value) = sp.edit().putString("server_cert_sha256", LocalTlsHelper.normalizeSha256(value)).apply()

    var kioskPin: String
        get() = sp.getString("kiosk_pin", "0000")?.ifBlank { "0000" } ?: "0000"
        set(value) = sp.edit().putString("kiosk_pin", value.ifBlank { "0000" }).apply()

    var lockTaskEnabled: Boolean
        get() = sp.getBoolean("lock_task_enabled", true)
        set(value) = sp.edit().putBoolean("lock_task_enabled", value).apply()

    var idleReturnSeconds: Int
        get() = sp.getInt("idle_return_seconds", 180)
        set(value) = sp.edit().putInt("idle_return_seconds", value.coerceAtLeast(0)).apply()

    var blackoutActive: Boolean
        get() = sp.getBoolean("blackout_active", false)
        set(value) = sp.edit().putBoolean("blackout_active", value).apply()

    var autoBrightness: Boolean
        get() = sp.getBoolean("auto_brightness", false)
        set(value) = sp.edit().putBoolean("auto_brightness", value).apply()

    var autoScreenOffEnabled: Boolean
        get() = sp.getBoolean("auto_screen_off_enabled", false)
        set(value) = sp.edit().putBoolean("auto_screen_off_enabled", value).apply()

    var autoScreenOffSeconds: Int
        get() = sp.getInt("auto_screen_off_seconds", 300)
        set(value) = sp.edit().putInt("auto_screen_off_seconds", value.coerceIn(15, 7200)).apply()

    var dayBrightness: Int
        get() = sp.getInt("day_brightness", 180)
        set(value) = sp.edit().putInt("day_brightness", value.coerceIn(1, 255)).apply()

    var quietMode: String
        get() = sp.getString("quiet_mode", "off") ?: "off"
        set(value) = sp.edit().putString("quiet_mode", value).apply()

    var motionWakeEnabled: Boolean
        get() = sp.getBoolean("motion_wake_enabled", false)
        set(value) = sp.edit().putBoolean("motion_wake_enabled", value).apply()

    var motionSensitivity: String
        get() = sp.getString("motion_sensitivity", "medium") ?: "medium"
        set(value) = sp.edit().putString("motion_sensitivity", value).apply()

    var motionWakeInQuietHours: Boolean
        get() = sp.getBoolean("motion_wake_in_quiet_hours", false)
        set(value) = sp.edit().putBoolean("motion_wake_in_quiet_hours", value).apply()

    var motionTimeoutSeconds: Int
        get() = sp.getInt("motion_timeout_seconds", 120)
        set(value) = sp.edit().putInt("motion_timeout_seconds", value.coerceAtLeast(0)).apply()

    var disallowVolumeKeys: Boolean
        get() = sp.getBoolean("disallow_volume_keys", false)
        set(value) = sp.edit().putBoolean("disallow_volume_keys", value).apply()

    var disallowUsbFileTransfer: Boolean
        get() = sp.getBoolean("disallow_usb_file_transfer", false)
        set(value) = sp.edit().putBoolean("disallow_usb_file_transfer", value).apply()

    var disallowFactoryReset: Boolean
        get() = sp.getBoolean("disallow_factory_reset", false)
        set(value) = sp.edit().putBoolean("disallow_factory_reset", value).apply()

    var disallowMountPhysicalMedia: Boolean
        get() = sp.getBoolean("disallow_mount_physical_media", false)
        set(value) = sp.edit().putBoolean("disallow_mount_physical_media", value).apply()

    var orientationLock: String
        get() = sp.getString("orientation_lock", "auto") ?: "auto"
        set(value) = sp.edit().putString("orientation_lock", value).apply()

    var allowedPackages: List<String>
        get() {
            val raw = sp.getString("allowed_packages", "[]") ?: "[]"
            return try {
                val arr = JSONArray(raw)
                List(arr.length()) { arr.optString(it, "") }.filter { it.isNotBlank() }
            } catch (_: Exception) {
                emptyList()
            }
        }
        set(value) {
            val arr = JSONArray()
            value.distinct().filter { it.isNotBlank() }.forEach { arr.put(it) }
            sp.edit().putString("allowed_packages", arr.toString()).apply()
        }

    fun isPaired(): Boolean =
        serverUrl.isNotBlank() && deviceId.isNotBlank() && agentToken.isNotBlank()

    fun effectiveKioskUrl(): String {
        if (kioskUrl.isNotBlank()) return kioskUrl
        if (serverUrl.isBlank()) return ""
        return "$serverUrl/kiosk/?device=$deviceId"
    }

    fun applyPolicy(policy: JSONObject) {
        val pin = policy.optString("kiosk_pin", "").trim()
        if (pin.length in 4..8) kioskPin = pin
        if (policy.has("lock_task_enabled")) {
            lockTaskEnabled = policy.optBoolean("lock_task_enabled", true)
        }
        if (policy.has("idle_return_seconds")) {
            idleReturnSeconds = policy.optInt("idle_return_seconds", 180)
        }
        val pkgs = policy.optJSONArray("allowed_packages")
        if (pkgs != null) {
            allowedPackages = List(pkgs.length()) { pkgs.optString(it, "") }.filter { it.isNotBlank() }
        }
        if (policy.has("auto_brightness")) {
            autoBrightness = policy.optBoolean("auto_brightness", false)
        }
        if (policy.has("auto_screen_off_enabled")) {
            autoScreenOffEnabled = policy.optBoolean("auto_screen_off_enabled", false)
        }
        if (policy.has("auto_screen_off_seconds")) {
            autoScreenOffSeconds = policy.optInt("auto_screen_off_seconds", 300)
        }
        if (policy.has("day_brightness")) {
            dayBrightness = policy.optInt("day_brightness", 180)
        }
        if (policy.has("quiet_mode")) {
            quietMode = policy.optString("quiet_mode", "off")
        }
        if (policy.has("motion_wake_enabled")) {
            motionWakeEnabled = policy.optBoolean("motion_wake_enabled", false)
        }
        if (policy.has("motion_sensitivity")) {
            motionSensitivity = policy.optString("motion_sensitivity", "medium")
        }
        if (policy.has("motion_wake_in_quiet_hours")) {
            motionWakeInQuietHours = policy.optBoolean("motion_wake_in_quiet_hours", false)
        }
        if (policy.has("motion_timeout_seconds")) {
            motionTimeoutSeconds = policy.optInt("motion_timeout_seconds", 120)
        }
        if (policy.has("disallow_volume_keys")) {
            disallowVolumeKeys = policy.optBoolean("disallow_volume_keys", false)
        }
        if (policy.has("disallow_usb_file_transfer")) {
            disallowUsbFileTransfer = policy.optBoolean("disallow_usb_file_transfer", false)
        }
        if (policy.has("disallow_factory_reset")) {
            disallowFactoryReset = policy.optBoolean("disallow_factory_reset", false)
        }
        if (policy.has("disallow_mount_physical_media")) {
            disallowMountPhysicalMedia = policy.optBoolean("disallow_mount_physical_media", false)
        }
        if (policy.has("orientation_lock")) {
            orientationLock = policy.optString("orientation_lock", "auto").trim().lowercase()
        }
        val path = policy.optString("kiosk_url_path", "").trim()
        if (path.isNotBlank() && serverUrl.isNotBlank()) {
            kioskUrl = if (path.startsWith("http://") || path.startsWith("https://")) {
                path
            } else {
                "$serverUrl/${path.trimStart('/')}"
            }
        }
    }

    fun clearPairing() {
        sp.edit()
            .remove("server_url")
            .remove("device_id")
            .remove("agent_token")
            .remove("kiosk_url")
            .remove("server_cert_sha256")
            .apply()
    }
}
