package com.clere.kiosk

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.util.Log
import com.clere.kiosk.nativeui.BundleRepository
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import org.json.JSONArray
import org.json.JSONObject
import java.net.URLEncoder
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

class ClereAgentService : Service() {
    private lateinit var prefs: Prefs
    private lateinit var controller: DeviceController
    private lateinit var commands: CommandRegistry
    private var motionDetector: MotionDetector? = null
    private var screenStreamManager: ScreenStreamManager? = null
    private val mainHandler = Handler(Looper.getMainLooper())
    private val worker = Executors.newSingleThreadExecutor()
    private var httpClient: OkHttpClient? = null

    @Volatile
    private var webSocket: WebSocket? = null

    @Volatile
    private var isStopped = false

    private var reconnectDelayMs = 1000L
    private var idleReturnRunnable: Runnable? = null
    private var motionSleepRunnable: Runnable? = null

    private val telemetryRunnable = object : Runnable {
        override fun run() {
            if (isStopped) return
            worker.execute { sendTelemetry() }
            mainHandler.postDelayed(this, 30_000L)
        }
    }

    private val systemEventReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            val action = intent?.action ?: return
            when (action) {
                Intent.ACTION_SCREEN_ON -> {
                    emitEvent("screen.changed", JSONObject().put("screen_on", true))
                    syncMotionDetector()
                    scheduleMotionSleep()
                }
                Intent.ACTION_SCREEN_OFF -> {
                    emitEvent("screen.changed", JSONObject().put("screen_on", false))
                    cancelMotionSleep()
                    syncMotionDetector()
                }
                Intent.ACTION_POWER_CONNECTED -> emitEvent("battery.charging_changed", JSONObject().put("charging", true))
                Intent.ACTION_POWER_DISCONNECTED -> emitEvent("battery.charging_changed", JSONObject().put("charging", false))
            }
            worker.execute { sendTelemetry() }
        }
    }

    override fun onCreate() {
        super.onCreate()
        instance = this
        prefs = Prefs(this)
        controller = DeviceController(this)
        commands = CommandRegistry(prefs, controller)
        motionDetector = MotionDetector(this) { score -> handleMotionDetected(score) }
        screenStreamManager = ScreenStreamManager(this)
        startForegroundNotification()
        registerEventReceivers()
        mainHandler.postDelayed(telemetryRunnable, 5_000L)
        syncMotionDetector()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_RECONNECT) {
            reconnectNow()
        } else if (webSocket == null) {
            connectIfPaired()
        }
        return START_STICKY
    }

    override fun onDestroy() {
        isStopped = true
        instance = null
        stopScreenStream()
        motionDetector?.stop()
        mainHandler.removeCallbacksAndMessages(null)
        try {
            unregisterReceiver(systemEventReceiver)
        } catch (_: Exception) {
        }
        webSocket?.close(1000, "Service stopped")
        webSocket = null
        worker.shutdownNow()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    private fun startForegroundNotification(includeMediaProjection: Boolean = false) {
        val channelId = "clere_kiosk_agent"
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val ch = NotificationChannel(
            channelId,
            "Clere Kiosk Agent",
            NotificationManager.IMPORTANCE_LOW
        ).apply {
            description = "Maintains live connection to Clere dashboard server"
        }
        nm.createNotificationChannel(ch)
        val notif = Notification.Builder(this, channelId)
            .setContentTitle("Clere Kiosk")
            .setContentText(
                if (includeMediaProjection) "Remote screen session active"
                else "Connected to dashboard server"
            )
            .setSmallIcon(android.R.drawable.ic_menu_manage)
            .setOngoing(true)
            .build()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val hasCam = androidx.core.content.ContextCompat.checkSelfPermission(
                this,
                android.Manifest.permission.CAMERA
            ) == android.content.pm.PackageManager.PERMISSION_GRANTED
            var fgsType = ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC
            if (hasCam && prefs.motionWakeEnabled) {
                fgsType = fgsType or ServiceInfo.FOREGROUND_SERVICE_TYPE_CAMERA
            }
            if (includeMediaProjection) {
                fgsType = fgsType or ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION
            }
            try {
                startForeground(NOTIF_ID, notif, fgsType)
            } catch (sec: SecurityException) {
                // On Android 12+, starting a CAMERA FGS from a background receiver (e.g. screen-off OTA)
                // throws SecurityException due to while-in-use rules; fall back to DATA_SYNC so WS connects.
                Log.w(TAG, "FGS type $fgsType rejected (${sec.message}); falling back to DATA_SYNC")
                val fallbackType = if (includeMediaProjection) {
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC or ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION
                } else {
                    ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC
                }
                startForeground(NOTIF_ID, notif, fallbackType)
            }
        } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            var fgsType = ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC
            if (includeMediaProjection) {
                fgsType = fgsType or ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION
            }
            startForeground(NOTIF_ID, notif, fgsType)
        } else {
            startForeground(NOTIF_ID, notif)
        }
    }

    fun isStreaming(): Boolean = screenStreamManager?.isStreaming == true

    private fun hasProjectMediaAllowed(): Boolean {
        return try {
            val aom = getSystemService(Context.APP_OPS_SERVICE) as android.app.AppOpsManager
            val mode = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                aom.unsafeCheckOpNoThrow("android:project_media", android.os.Process.myUid(), packageName)
            } else {
                @Suppress("DEPRECATION")
                aom.checkOpNoThrow("android:project_media", android.os.Process.myUid(), packageName)
            }
            mode == android.app.AppOpsManager.MODE_ALLOWED
        } catch (_: Exception) {
            false
        }
    }

    fun startScreenStream(
        fps: Int = 12,
        maxWidth: Int = 960,
        quality: Int = 70,
        mode: String = "auto",
    ): Triple<Int, Int, String> {
        val mgr = screenStreamManager ?: throw IllegalStateException("ScreenStreamManager unavailable")
        // Wake the screen so the window surface is active before capturing frames
        controller.screenOn()
        var act = KioskActivity.currentInstance
        if (act == null) {
            controller.bringToForeground()
            Thread.sleep(600L)
            act = KioskActivity.currentInstance
        }
        if (act == null) {
            throw IllegalStateException("KioskActivity must be active to start screen capture")
        }

        val sendFrame: (ByteArray) -> Unit = { jpegBytes ->
            val ws = webSocket
            if (ws == null) {
                stopScreenStream()
            } else if (ws.queueSize() < 256 * 1024L) {
                ws.send(ByteString.of(*jpegBytes))
            }
        }
        val onStreamStopped: () -> Unit = {
            KioskActivity.currentInstance?.setRemoteSessionActive(false)
            if (!isStopped) {
                startForegroundNotification(includeMediaProjection = false)
                worker.execute { sendTelemetry() }
            }
        }

        val reqMode = mode.trim().lowercase()
        val tryMediaProjection = reqMode == "media_projection" || (reqMode != "kiosk_window" && hasProjectMediaAllowed())
        if (tryMediaProjection) {
            val latch = CountDownLatch(1)
            var resCode = android.app.Activity.RESULT_CANCELED
            var resData: Intent? = null
            act.requestMediaProjection { code, data ->
                resCode = code
                resData = data
                latch.countDown()
            }
            if (latch.await(6, TimeUnit.SECONDS) && resCode == android.app.Activity.RESULT_OK && resData != null) {
                startForegroundNotification(includeMediaProjection = true)
                KioskActivity.currentInstance?.setRemoteSessionActive(true)
                try {
                    val (w, h) = mgr.start(
                        resultCode = resCode,
                        resultData = resData!!,
                        fps = fps,
                        maxWidth = maxWidth,
                        quality = quality,
                        onFrame = sendFrame,
                        onStopped = onStreamStopped
                    )
                    return Triple(w, h, "media_projection")
                } catch (exc: Exception) {
                    Log.w(TAG, "MediaProjection start failed, falling back to Kiosk PixelCopy: ${exc.message}")
                    startForegroundNotification(includeMediaProjection = false)
                }
            } else {
                Log.w(TAG, "MediaProjection prompt timed out or denied; falling back to Kiosk PixelCopy stream")
            }
        }

        // Seamless zero-prompt fallback: stream KioskActivity via GPU PixelCopy
        KioskActivity.currentInstance?.setRemoteSessionActive(true)
        return try {
            val (w, h) = mgr.startWindowStream(
                activity = act,
                fps = fps.coerceAtMost(12),
                maxWidth = maxWidth,
                quality = quality,
                onFrame = sendFrame,
                onStopped = onStreamStopped
            )
            Triple(w, h, "kiosk_window")
        } catch (exc: Exception) {
            KioskActivity.currentInstance?.setRemoteSessionActive(false)
            throw exc
        }
    }

    fun stopScreenStream() {
        screenStreamManager?.stop()
        KioskActivity.currentInstance?.setRemoteSessionActive(false)
        if (!isStopped) {
            try {
                startForegroundNotification(includeMediaProjection = false)
            } catch (_: Exception) {
            }
        }
    }

    private fun registerEventReceivers() {
        val filter = IntentFilter().apply {
            addAction(Intent.ACTION_SCREEN_ON)
            addAction(Intent.ACTION_SCREEN_OFF)
            addAction(Intent.ACTION_POWER_CONNECTED)
            addAction(Intent.ACTION_POWER_DISCONNECTED)
        }
        registerReceiver(systemEventReceiver, filter)
    }

    fun reconnectNow() {
        stopScreenStream()
        webSocket?.close(1000, "Reconnecting")
        webSocket = null
        reconnectDelayMs = 1500L
        connectIfPaired()
    }

    @Synchronized
    private fun connectIfPaired() {
        if (isStopped || !prefs.isPaired()) return
        if (webSocket != null) return
        val base = prefs.serverUrl
        val wsBase = when {
            base.startsWith("https://") -> "wss://${base.removePrefix("https://")}"
            base.startsWith("http://") -> "ws://${base.removePrefix("http://")}"
            else -> "ws://$base"
        }
        val devEnc = URLEncoder.encode(prefs.deviceId, "UTF-8")
        val url = "$wsBase/api/tablet/ws?device=$devEnc"
        val req = Request.Builder()
            .url(url)
            .header("Authorization", "Bearer ${prefs.agentToken}")
            .build()

        Log.i(TAG, "Connecting to Clere agent WebSocket: $url")
        val client = LocalTlsHelper.buildClientForServer(
            prefs,
            connectTimeoutSec = 6,
            readTimeoutSec = 0,
            pingIntervalSec = 8,
        )
        httpClient = client
        webSocket = client.newWebSocket(req, object : WebSocketListener() {
            override fun onOpen(ws: WebSocket, response: Response) {
                reconnectDelayMs = 1000L
                Log.i(TAG, "Connected to Clere server")
                worker.execute { sendHello(ws) }
            }

            override fun onMessage(ws: WebSocket, text: String) {
                worker.execute { handleServerMessage(ws, text) }
            }

            override fun onClosed(ws: WebSocket, code: Int, reason: String) {
                stopScreenStream()
                if (webSocket === ws) webSocket = null
                scheduleReconnect()
            }

            override fun onFailure(ws: WebSocket, t: Throwable, response: Response?) {
                Log.w(TAG, "WebSocket failure: ${t.message}")
                stopScreenStream()
                if (webSocket === ws) webSocket = null
                scheduleReconnect()
            }
        })
    }

    private fun scheduleReconnect() {
        if (isStopped || !prefs.isPaired()) return
        val delay = reconnectDelayMs
        reconnectDelayMs = (reconnectDelayMs * 2).coerceAtMost(5_000L)
        mainHandler.postDelayed({ connectIfPaired() }, delay)
    }

    private fun sendHello(ws: WebSocket) {
        val currentUrl = KioskActivity.currentInstance?.currentWebUrl() ?: prefs.effectiveKioskUrl()
        val hello = JSONObject().apply {
            put("type", "hello")
            put("protocol_version", 1)
            put("capabilities", JSONArray(controller.capabilities()))
            put("is_device_owner", controller.isDeviceOwner())
            put("device_model", "${Build.MANUFACTURER} ${Build.MODEL}".trim())
            put("android_version", Build.VERSION.RELEASE ?: "")
            put("app_version", BuildConfig.VERSION_NAME)
            put("app_version_code", BuildConfig.VERSION_CODE)
            put("telemetry", controller.collectTelemetry(currentUrl))
            put("apps", controller.listLaunchableApps())
        }
        ws.send(hello.toString())
    }

    private fun sendTelemetry() {
        val ws = webSocket ?: return
        val currentUrl = KioskActivity.currentInstance?.currentWebUrl() ?: prefs.effectiveKioskUrl()
        val frame = JSONObject().apply {
            put("type", "telemetry")
            put("data", controller.collectTelemetry(currentUrl))
        }
        ws.send(frame.toString())
    }

    fun pushInstalledAppsNow() {
        worker.execute {
            val ws = webSocket ?: return@execute
            val frame = JSONObject().apply {
                put("type", "apps")
                put("apps", controller.listLaunchableApps())
            }
            ws.send(frame.toString())
        }
    }

    fun emitEvent(eventName: String, data: JSONObject = JSONObject()) {
        val ws = webSocket ?: return
        val frame = JSONObject().apply {
            put("type", "event")
            put("event", eventName)
            put("data", data)
        }
        ws.send(frame.toString())
    }

    private fun handleServerMessage(ws: WebSocket, text: String) {
        try {
            val msg = JSONObject(text)
            when (msg.optString("type", "").lowercase()) {
                "welcome" -> {
                    val policy = msg.optJSONObject("policy")
                    if (policy != null) {
                        prefs.applyPolicy(policy)
                        controller.reconcileDeviceOwnerPolicies(KioskActivity.currentInstance)
                        syncMotionDetector()
                        KioskActivity.currentInstance?.syncIdleScreenOff()
                        KioskActivity.currentInstance?.loadConfiguredUrlIfChanged()
                    }
                }
                "rpc" -> {
                    val reqId = msg.optString("id", "")
                    val cmd = msg.optString("cmd", "")
                    val params = msg.optJSONObject("params") ?: JSONObject()
                    val reply = JSONObject().put("type", "rpc_result").put("id", reqId)
                    try {
                        val res = commands.dispatch(cmd, params)
                        if (cmd == "policy.sync") {
                            syncMotionDetector()
                            KioskActivity.currentInstance?.syncIdleScreenOff()
                            BundleRepository.activeInstance?.requestImmediateRefresh(fresh = true)
                        }
                        reply.put("ok", true)
                        if (res != null) reply.put("result", res)
                    } catch (exc: Exception) {
                        reply.put("ok", false)
                        reply.put("error", exc.message ?: exc.javaClass.simpleName)
                    }
                    ws.send(reply.toString())
                }
                "push" -> {
                    val ev = msg.optString("event", "")
                    if (ev.isNotBlank()) {
                        BundleRepository.activeInstance?.onPushEvent(ev)
                    }
                }
                "ping" -> {
                    ws.send(JSONObject().put("type", "pong").toString())
                }
            }
        } catch (exc: Exception) {
            Log.w(TAG, "Error handling server message", exc)
        }
    }

    private fun isScreenAsleepOrBlackout(): Boolean {
        val pm = getSystemService(Context.POWER_SERVICE) as android.os.PowerManager
        return !pm.isInteractive || prefs.blackoutActive
    }

    fun syncMotionDetector() {
        val md = motionDetector ?: return
        md.sensitivity = prefs.motionSensitivity
        if (prefs.motionWakeEnabled && isScreenAsleepOrBlackout()) {
            // Ensure foreground service includes camera type once CAMERA permission is granted
            startForegroundNotification()
            md.start()
        } else {
            md.stop()
            if (prefs.motionWakeEnabled && !isScreenAsleepOrBlackout()) {
                scheduleMotionSleep()
            } else {
                cancelMotionSleep()
            }
        }
    }

    private fun handleMotionDetected(score: Double) {
        Log.i(TAG, "Motion detected (score=${"%.3f".format(score)}) — waking screen and stopping camera")
        // Immediately turn off camera once motion wakes the screen
        motionDetector?.stop()
        emitEvent("motion.detected", JSONObject().put("score", score))
        controller.screenOn()
        controller.setBrightness(prefs.dayBrightness)
        scheduleMotionSleep()
    }

    private var lastInteractionMs = 0L

    fun onUserInteraction() {
        val now = android.os.SystemClock.elapsedRealtime()
        if (now - lastInteractionMs < 5000L) return
        lastInteractionMs = now
        if (prefs.motionWakeEnabled && !isScreenAsleepOrBlackout()) {
            scheduleMotionSleep()
        }
    }

    private fun scheduleMotionSleep() {
        cancelMotionSleep()
        val secs = prefs.motionTimeoutSeconds
        if (secs <= 0 || !prefs.motionWakeEnabled) return
        val r = Runnable {
            if (prefs.motionWakeEnabled && !isScreenAsleepOrBlackout()) {
                Log.i(TAG, "Motion inactivity timeout (${secs}s) — sleeping screen")
                if (prefs.quietMode == "blackout" || !controller.isDeviceOwner()) {
                    controller.setBlackout(true)
                } else {
                    controller.screenOff()
                }
                syncMotionDetector()
            }
        }
        motionSleepRunnable = r
        mainHandler.postDelayed(r, secs * 1000L)
    }

    private fun cancelMotionSleep() {
        motionSleepRunnable?.let { mainHandler.removeCallbacks(it) }
        motionSleepRunnable = null
    }

    fun scheduleIdleReturn(pkg: String) {
        cancelIdleReturn()
        val secs = prefs.idleReturnSeconds
        if (secs <= 0) return
        emitEvent("app.launched", JSONObject().put("package", pkg))
        val r = Runnable {
            if (!KioskActivity.isForeground) {
                Log.i(TAG, "Idle return timeout (${secs}s) elapsed — bringing Clere to foreground")
                controller.bringToForeground()
            }
        }
        idleReturnRunnable = r
        mainHandler.postDelayed(r, secs * 1000L)
    }

    fun cancelIdleReturn() {
        idleReturnRunnable?.let { mainHandler.removeCallbacks(it) }
        idleReturnRunnable = null
    }

    companion object {
        private const val TAG = "ClereAgentService"
        private const val NOTIF_ID = 4201
        const val ACTION_RECONNECT = "com.clere.kiosk.ACTION_RECONNECT"

        @Volatile
        var instance: ClereAgentService? = null

        fun start(context: Context, reconnect: Boolean = false) {
            val intent = Intent(context.applicationContext, ClereAgentService::class.java).apply {
                if (reconnect) action = ACTION_RECONNECT
            }
            context.applicationContext.startForegroundService(intent)
        }

        fun notifyThirdPartyAppLaunched(pkg: String) {
            instance?.scheduleIdleReturn(pkg)
        }

        fun notifyKioskResumed() {
            instance?.cancelIdleReturn()
        }
    }
}
