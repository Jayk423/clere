package com.clere.kiosk

import android.app.Activity
import android.app.ActivityManager
import android.app.PendingIntent
import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageInstaller
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.drawable.Drawable
import android.media.AudioManager
import android.net.wifi.WifiManager
import android.os.BatteryManager
import android.os.Build
import android.os.Environment
import android.os.PowerManager
import android.os.Process
import android.os.StatFs
import android.os.UserManager
import android.provider.Settings
import android.util.Base64
import android.util.Log
import android.view.KeyEvent
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.security.MessageDigest
import java.util.concurrent.TimeUnit

class DeviceController(private val context: Context) {
    private val appCtx = context.applicationContext
    private val dpm = appCtx.getSystemService(Context.DEVICE_POLICY_SERVICE) as DevicePolicyManager
    private val adminComponent = ClereDeviceAdminReceiver.componentName(appCtx)
    private val prefs = Prefs(appCtx)

    fun isDeviceOwner(): Boolean = try {
        dpm.isDeviceOwnerApp(appCtx.packageName)
    } catch (_: Exception) {
        false
    }

    fun isLockTaskActive(): Boolean {
        val am = appCtx.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager
        return am.lockTaskModeState != ActivityManager.LOCK_TASK_MODE_NONE
    }

    /** Advertised to Clere on WebSocket hello so Studio dynamically adapts UI controls. */
    fun capabilities(): List<String> {
        val caps = mutableListOf(
            "brightness",
            "blackout",
            "screenshot",
            "app_launch",
            "installed_apps",
            "browser_reload",
            "policy_sync",
            "motion_wake",
            "screen_stream",
            "audio_control",
            "diagnostics_logs",
        )
        if (ClereAccessibilityService.isRunning()) {
            caps.add("remote_control")
        }
        if (isDeviceOwner()) {
            caps.addAll(
                listOf(
                    "device_owner",
                    "lock_task",
                    "home_launcher",
                    "hard_screen_off",
                    "reboot",
                    "ota_install",
                    "wipe",
                )
            )
        }
        return caps
    }

    fun collectTelemetry(currentUrl: String = ""): JSONObject {
        val battIntent = appCtx.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        val level = battIntent?.getIntExtra(BatteryManager.EXTRA_LEVEL, -1) ?: -1
        val scale = battIntent?.getIntExtra(BatteryManager.EXTRA_SCALE, 100) ?: 100
        val battPct = if (level >= 0 && scale > 0) (level * 100) / scale else null
        val plugged = (battIntent?.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) ?: 0) != 0
        val tempTenths = battIntent?.getIntExtra(BatteryManager.EXTRA_TEMPERATURE, Int.MIN_VALUE)
        val tempC = if (tempTenths != null && tempTenths != Int.MIN_VALUE) tempTenths / 10.0 else null

        val pm = appCtx.getSystemService(Context.POWER_SERVICE) as PowerManager
        val screenOn = pm.isInteractive

        val brightness = try {
            Settings.System.getInt(appCtx.contentResolver, Settings.System.SCREEN_BRIGHTNESS)
        } catch (_: Exception) {
            null
        }

        var ssid = ""
        var rssi: Int? = null
        try {
            @Suppress("DEPRECATION")
            val wm = appCtx.getSystemService(Context.WIFI_SERVICE) as WifiManager
            @Suppress("DEPRECATION")
            val info = wm.connectionInfo
            if (info != null) {
                val rawSsid = info.ssid ?: ""
                if (rawSsid.isNotBlank() && rawSsid != "<unknown ssid>") {
                    ssid = rawSsid.trim('"')
                }
                if (info.rssi in -120..-1) {
                    rssi = info.rssi
                }
            }
        } catch (_: Exception) {
        }

        val am = appCtx.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager
        val memInfo = ActivityManager.MemoryInfo()
        am.getMemoryInfo(memInfo)

        val stat = StatFs(Environment.getDataDirectory().path)
        val freeMb = stat.availableBytes / (1024L * 1024L)
        val totalMb = stat.totalBytes / (1024L * 1024L)

        return JSONObject().apply {
            put("is_device_owner", isDeviceOwner())
            put("accessibility_enabled", ClereAccessibilityService.isRunning())
            put("stream_active", ClereAgentService.instance?.isStreaming() == true)
            put("lock_task_active", isLockTaskActive())
            put("device_model", "${Build.MANUFACTURER} ${Build.MODEL}".trim())
            put("android_version", Build.VERSION.RELEASE ?: "")
            put("app_version", BuildConfig.VERSION_NAME)
            put("app_version_code", BuildConfig.VERSION_CODE)
            if (battPct != null) put("battery_percent", battPct)
            put("charging", plugged)
            if (tempC != null) put("battery_temp_c", tempC)
            put("wifi_ssid", ssid)
            if (rssi != null) put("wifi_signal_dbm", rssi)
            put("screen_on", screenOn)
            if (brightness != null) put("screen_brightness", brightness)
            put("auto_brightness", isAutoBrightnessEnabled())
            put("media_volume_pct", getMediaVolumePercent())
            put("media_muted", isMediaMuted())
            put("blackout_active", prefs.blackoutActive)
            put("ram_free_mb", memInfo.availMem / (1024L * 1024L))
            put("ram_total_mb", memInfo.totalMem / (1024L * 1024L))
            put("storage_free_mb", freeMb)
            put("storage_total_mb", totalMb)
            put("current_url", currentUrl)
        }
    }

    private fun drawableToPngDataUri(drawable: Drawable?, sizePx: Int = 72): String {
        if (drawable == null) return ""
        return try {
            val bmp = Bitmap.createBitmap(sizePx, sizePx, Bitmap.Config.ARGB_8888)
            val canvas = Canvas(bmp)
            drawable.setBounds(0, 0, sizePx, sizePx)
            drawable.draw(canvas)
            val baos = ByteArrayOutputStream()
            bmp.compress(Bitmap.CompressFormat.PNG, 90, baos)
            bmp.recycle()
            val b64 = Base64.encodeToString(baos.toByteArray(), Base64.NO_WRAP)
            "data:image/png;base64,$b64"
        } catch (_: Exception) {
            ""
        }
    }

    fun listLaunchableApps(): JSONArray {
        val pm = appCtx.packageManager
        val intent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        val resolved = pm.queryIntentActivities(intent, 0)
        val seen = HashSet<String>()
        val items = mutableListOf<Triple<String, String, String>>()
        for (ri in resolved) {
            val pkg = ri.activityInfo?.packageName ?: continue
            if (pkg == appCtx.packageName || !seen.add(pkg)) continue
            val label = ri.loadLabel(pm)?.toString()?.trim().takeUnless { it.isNullOrBlank() } ?: pkg
            val iconUri = try {
                drawableToPngDataUri(ri.loadIcon(pm), 72)
            } catch (_: Exception) {
                ""
            }
            items.add(Triple(label, pkg, iconUri))
        }
        items.sortBy { it.first.lowercase() }
        val out = JSONArray()
        for ((label, pkg, iconUri) in items) {
            val obj = JSONObject().put("package", pkg).put("label", label)
            if (iconUri.isNotBlank()) obj.put("icon_data_uri", iconUri)
            out.put(obj)
        }
        return out
    }

    fun isAutoBrightnessEnabled(): Boolean = try {
        Settings.System.getInt(
            appCtx.contentResolver,
            Settings.System.SCREEN_BRIGHTNESS_MODE,
            Settings.System.SCREEN_BRIGHTNESS_MODE_MANUAL
        ) == Settings.System.SCREEN_BRIGHTNESS_MODE_AUTOMATIC
    } catch (_: Exception) {
        prefs.autoBrightness
    }

    fun setAutoBrightness(enabled: Boolean) {
        prefs.autoBrightness = enabled
        if (Settings.System.canWrite(appCtx) || isDeviceOwner()) {
            try {
                Settings.System.putInt(
                    appCtx.contentResolver,
                    Settings.System.SCREEN_BRIGHTNESS_MODE,
                    if (enabled) Settings.System.SCREEN_BRIGHTNESS_MODE_AUTOMATIC
                    else Settings.System.SCREEN_BRIGHTNESS_MODE_MANUAL
                )
            } catch (exc: Exception) {
                Log.w(TAG, "System auto-brightness mode write failed", exc)
            }
        }
        if (enabled) {
            KioskActivity.currentInstance?.clearWindowBrightnessOverride()
        }
    }

    fun setBrightness(value: Int) {
        val clamped = value.coerceIn(0, 255)
        prefs.autoBrightness = false
        if (Settings.System.canWrite(appCtx) || isDeviceOwner()) {
            try {
                Settings.System.putInt(
                    appCtx.contentResolver,
                    Settings.System.SCREEN_BRIGHTNESS_MODE,
                    Settings.System.SCREEN_BRIGHTNESS_MODE_MANUAL
                )
                Settings.System.putInt(
                    appCtx.contentResolver,
                    Settings.System.SCREEN_BRIGHTNESS,
                    clamped
                )
            } catch (exc: Exception) {
                Log.w(TAG, "System brightness write failed, falling back to window brightness", exc)
            }
        }
        KioskActivity.currentInstance?.applyWindowBrightness(clamped / 255.0f)
    }

    fun getMediaVolumePercent(): Int {
        return try {
            val am = appCtx.getSystemService(Context.AUDIO_SERVICE) as AudioManager
            val max = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC).coerceAtLeast(1)
            val cur = am.getStreamVolume(AudioManager.STREAM_MUSIC).coerceIn(0, max)
            ((cur * 100f) / max).toInt().coerceIn(0, 100)
        } catch (_: Exception) {
            0
        }
    }

    fun isMediaMuted(): Boolean {
        return try {
            val am = appCtx.getSystemService(Context.AUDIO_SERVICE) as AudioManager
            am.isStreamMute(AudioManager.STREAM_MUSIC) || am.getStreamVolume(AudioManager.STREAM_MUSIC) == 0
        } catch (_: Exception) {
            false
        }
    }

    fun setMediaVolumePercent(percent: Int): Int {
        val clamped = percent.coerceIn(0, 100)
        val am = appCtx.getSystemService(Context.AUDIO_SERVICE) as AudioManager
        val max = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC).coerceAtLeast(1)
        val target = Math.round((clamped / 100f) * max).coerceIn(0, max)
        am.setStreamVolume(AudioManager.STREAM_MUSIC, target, 0)
        if (target > 0) {
            try {
                am.adjustStreamVolume(AudioManager.STREAM_MUSIC, AudioManager.ADJUST_UNMUTE, 0)
            } catch (_: Exception) {
            }
        }
        return getMediaVolumePercent()
    }

    fun setMediaMuted(muted: Boolean): Boolean {
        val am = appCtx.getSystemService(Context.AUDIO_SERVICE) as AudioManager
        am.adjustStreamVolume(
            AudioManager.STREAM_MUSIC,
            if (muted) AudioManager.ADJUST_MUTE else AudioManager.ADJUST_UNMUTE,
            0
        )
        return isMediaMuted()
    }

    fun adjustMediaVolume(raise: Boolean): Int {
        val am = appCtx.getSystemService(Context.AUDIO_SERVICE) as AudioManager
        am.adjustStreamVolume(
            AudioManager.STREAM_MUSIC,
            if (raise) AudioManager.ADJUST_RAISE else AudioManager.ADJUST_LOWER,
            AudioManager.FLAG_SHOW_UI
        )
        return getMediaVolumePercent()
    }

    fun dispatchMediaControl(action: String) {
        val keyCode = when (action.trim().lowercase()) {
            "play_pause", "toggle" -> KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE
            "next" -> KeyEvent.KEYCODE_MEDIA_NEXT
            "previous", "prev" -> KeyEvent.KEYCODE_MEDIA_PREVIOUS
            else -> throw IllegalArgumentException("Unsupported media action: '$action'")
        }
        val am = appCtx.getSystemService(Context.AUDIO_SERVICE) as AudioManager
        am.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, keyCode))
        am.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_UP, keyCode))
    }

    fun collectRecentLogs(maxLines: Int = 200): JSONArray {
        val limit = maxLines.coerceIn(20, 500)
        val out = JSONArray()
        try {
            val pid = Process.myPid().toString()
            val proc = ProcessBuilder("logcat", "-d", "-t", limit.toString(), "-v", "time", "--pid=$pid")
                .redirectErrorStream(true)
                .start()
            proc.inputStream.bufferedReader().useLines { seq ->
                seq.forEach { line ->
                    if (line.isNotBlank()) out.put(line)
                }
            }
            proc.waitFor(3, TimeUnit.SECONDS)
        } catch (exc: Exception) {
            out.put("Logcat error: ${exc.message}")
        }
        return out
    }

    fun setBlackout(enabled: Boolean) {
        prefs.blackoutActive = enabled
        KioskActivity.currentInstance?.setBlackout(enabled)
        ClereAgentService.instance?.syncMotionDetector()
    }

    fun screenOff() {
        if (isDeviceOwner()) {
            dpm.lockNow()
        } else {
            // Standard mode fallback: drop keep-screen-on and enable pure-black overlay
            KioskActivity.currentInstance?.setBlackout(true)
        }
    }

    @Suppress("DEPRECATION")
    fun screenOn() {
        KioskActivity.currentInstance?.setBlackout(false)
        try {
            val pm = appCtx.getSystemService(Context.POWER_SERVICE) as PowerManager
            val wl = pm.newWakeLock(
                PowerManager.SCREEN_BRIGHT_WAKE_LOCK or PowerManager.ACQUIRE_CAUSES_WAKEUP,
                "clere:wake"
            )
            wl.acquire(4000L)
            wl.release()
        } catch (exc: Exception) {
            Log.w(TAG, "WakeLock failed", exc)
        }
    }

    fun launchApp(packageName: String): Boolean {
        val pkg = packageName.trim()
        if (pkg.isBlank()) return false
        val launchIntent = appCtx.packageManager.getLaunchIntentForPackage(pkg) ?: return false
        launchIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        appCtx.startActivity(launchIntent)
        ClereAgentService.notifyThirdPartyAppLaunched(pkg)
        return true
    }

    fun bringToForeground() {
        val intent = Intent(appCtx, KioskActivity::class.java).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_REORDER_TO_FRONT or Intent.FLAG_ACTIVITY_SINGLE_TOP)
        }
        appCtx.startActivity(intent)
    }

    fun reboot() {
        if (!isDeviceOwner()) {
            throw IllegalStateException("Reboot requires Device Owner mode.")
        }
        dpm.reboot(adminComponent)
    }

    fun factoryWipe(confirm: String) {
        if (!isDeviceOwner()) {
            throw IllegalStateException("Emergency factory wipe requires Device Owner mode.")
        }
        if (confirm != "WIPE") {
            throw IllegalArgumentException("Factory wipe requires confirm='WIPE'.")
        }
        dpm.wipeData(0)
    }

    fun reconcileDeviceOwnerPolicies(activity: Activity? = null) {
        if (!isDeviceOwner()) return
        try {
            val packages = (listOf(appCtx.packageName, "com.android.systemui") + prefs.allowedPackages)
                .map { it.trim() }
                .filter { it.isNotBlank() }
                .distinct()
                .toTypedArray()
            dpm.setLockTaskPackages(adminComponent, packages)

            // Register KioskActivity as persistent default Home launcher for native Home-button return
            val homeFilter = IntentFilter(Intent.ACTION_MAIN).apply {
                addCategory(Intent.CATEGORY_HOME)
                addCategory(Intent.CATEGORY_DEFAULT)
            }
            dpm.addPersistentPreferredActivity(
                adminComponent,
                homeFilter,
                ComponentName(appCtx, KioskActivity::class.java)
            )

            dpm.setKeyguardDisabled(adminComponent, prefs.lockTaskEnabled)
            dpm.setStatusBarDisabled(adminComponent, prefs.lockTaskEnabled)

            // Opt-in Kiosk Hardware Guardrails (never restricts ADB debugging)
            applyUserRestriction(UserManager.DISALLOW_ADJUST_VOLUME, prefs.disallowVolumeKeys)
            applyUserRestriction(UserManager.DISALLOW_USB_FILE_TRANSFER, prefs.disallowUsbFileTransfer)
            applyUserRestriction(UserManager.DISALLOW_FACTORY_RESET, prefs.disallowFactoryReset)
            applyUserRestriction(UserManager.DISALLOW_MOUNT_PHYSICAL_MEDIA, prefs.disallowMountPhysicalMedia)

            // Ensure Clere's bundled AccessibilityService is permitted under Device Owner mode
            try {
                dpm.setPermittedAccessibilityServices(adminComponent, null)
            } catch (_: Exception) {
            }

            // Auto-grant CAMERA permission silently when Device Owner so Motion Wake works zero-touch
            if (prefs.motionWakeEnabled) {
                try {
                    dpm.setPermissionGrantState(
                        adminComponent,
                        appCtx.packageName,
                        android.Manifest.permission.CAMERA,
                        DevicePolicyManager.PERMISSION_GRANT_STATE_GRANTED
                    )
                } catch (_: Exception) {
                }
            }

            // Apply desired auto-brightness mode on policy sync when not blacked out
            if (!prefs.blackoutActive && prefs.autoBrightness && !isAutoBrightnessEnabled()) {
                setAutoBrightness(true)
            }

            if (activity != null) {
                activity.runOnUiThread {
                    if (prefs.lockTaskEnabled && !isLockTaskActive()) {
                        try {
                            activity.startLockTask()
                        } catch (exc: Exception) {
                            Log.w(TAG, "startLockTask failed", exc)
                        }
                    } else if (!prefs.lockTaskEnabled && isLockTaskActive()) {
                        try {
                            activity.stopLockTask()
                        } catch (_: Exception) {
                        }
                    }
                }
            }
        } catch (exc: Exception) {
            Log.e(TAG, "Failed reconciling Device Owner policies", exc)
        }
    }

    fun exitKioskTemporarily(activity: Activity) {
        if (isDeviceOwner()) {
            try {
                dpm.setStatusBarDisabled(adminComponent, false)
                dpm.setKeyguardDisabled(adminComponent, false)
            } catch (_: Exception) {
            }
        }
        if (isLockTaskActive()) {
            try {
                activity.stopLockTask()
            } catch (_: Exception) {
            }
        }
    }

    @Suppress("DEPRECATION")
    fun unenrollDeviceOwner(activity: Activity) {
        exitKioskTemporarily(activity)
        if (isDeviceOwner()) {
            applyUserRestriction(UserManager.DISALLOW_ADJUST_VOLUME, false)
            applyUserRestriction(UserManager.DISALLOW_USB_FILE_TRANSFER, false)
            applyUserRestriction(UserManager.DISALLOW_FACTORY_RESET, false)
            applyUserRestriction(UserManager.DISALLOW_MOUNT_PHYSICAL_MEDIA, false)
            dpm.clearPackagePersistentPreferredActivities(adminComponent, appCtx.packageName)
            dpm.clearDeviceOwnerApp(appCtx.packageName)
        }
    }

    private fun applyUserRestriction(restriction: String, enabled: Boolean) {
        try {
            if (enabled) {
                dpm.addUserRestriction(adminComponent, restriction)
            } else {
                dpm.clearUserRestriction(adminComponent, restriction)
            }
        } catch (exc: Exception) {
            Log.w(TAG, "User restriction $restriction=$enabled failed: ${exc.message}")
        }
    }

    fun startSilentOtaUpdate(apkUrl: String, expectedSha256: String?, relaunchKiosk: Boolean = true) {
        if (!isDeviceOwner()) {
            throw IllegalStateException("Silent APK installs require Device Owner mode.")
        }
        val client = LocalTlsHelper.buildClientForServer(
            prefs,
            connectTimeoutSec = 15,
            readTimeoutSec = 180,
        )
        val req = Request.Builder().url(apkUrl).build()
        val resp = client.newCall(req).execute()
        if (!resp.isSuccessful) {
            throw IllegalStateException("APK download failed with HTTP ${resp.code}")
        }
        val apkBytes = resp.body?.bytes() ?: throw IllegalStateException("Empty APK response")
        if (!expectedSha256.isNullOrBlank()) {
            val actual = MessageDigest.getInstance("SHA-256")
                .digest(apkBytes)
                .joinToString("") { "%02x".format(it) }
            if (!actual.equals(expectedSha256.trim(), ignoreCase = true)) {
                throw IllegalStateException("APK SHA-256 mismatch (expected $expectedSha256, got $actual)")
            }
        }

        val installer = appCtx.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
        val sessionId = installer.createSession(params)
        installer.openSession(sessionId).use { session ->
            session.openWrite("install.apk", 0, apkBytes.size.toLong()).use { out ->
                out.write(apkBytes)
                session.fsync(out)
            }
            val cbIntent = Intent(appCtx, OtaInstallReceiver::class.java).apply {
                putExtra("relaunch_kiosk", relaunchKiosk)
            }
            val flags = PendingIntent.FLAG_UPDATE_CURRENT or
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) PendingIntent.FLAG_MUTABLE else 0
            val pi = PendingIntent.getBroadcast(appCtx, sessionId, cbIntent, flags)
            session.commit(pi.intentSender)
        }
    }

    companion object {
        private const val TAG = "ClereDeviceCtrl"
    }
}
