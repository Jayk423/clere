package com.clere.kiosk

import android.annotation.SuppressLint
import android.app.AlertDialog
import android.content.Intent
import android.content.res.Configuration
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.os.Bundle
import android.os.SystemClock
import android.provider.Settings
import android.text.InputType
import android.util.Base64
import android.view.Gravity
import android.view.View
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.WindowManager
import android.net.http.SslError
import android.webkit.JavascriptInterface
import android.webkit.SslErrorHandler
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.ActivityResultLauncher
import androidx.appcompat.app.AppCompatActivity
import androidx.appcompat.app.AppCompatDelegate
import androidx.webkit.WebSettingsCompat
import androidx.webkit.WebViewFeature
import com.journeyapps.barcodescanner.ScanContract
import com.journeyapps.barcodescanner.ScanOptions
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

class KioskActivity : AppCompatActivity() {
    private lateinit var prefs: Prefs
    private lateinit var controller: DeviceController
    private lateinit var rootLayout: FrameLayout
    private lateinit var webView: WebView
    private lateinit var blackoutView: View
    private lateinit var setupContainer: LinearLayout

    private var loadedUrl: String = ""
    private var cornerTapCount = 0
    private var lastCornerTapMs = 0L

    private val qrScanLauncher: ActivityResultLauncher<ScanOptions> =
        registerForActivityResult(ScanContract()) { result ->
            val contents = result.contents ?: return@registerForActivityResult
            handlePairingQr(contents)
        }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        AppCompatDelegate.setDefaultNightMode(AppCompatDelegate.MODE_NIGHT_FOLLOW_SYSTEM)
        super.onCreate(savedInstanceState)
        currentInstance = this
        prefs = Prefs(this)
        controller = DeviceController(this)

        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        selectHighestRefreshRate()

        rootLayout = FrameLayout(this).apply {
            setBackgroundColor(Color.parseColor("#090d16"))
        }

        webView = WebView(this).apply {
            setBackgroundColor(Color.parseColor("#090d16"))
            setInitialScale(100)
            setRendererPriorityPolicy(WebView.RENDERER_PRIORITY_IMPORTANT, false)
            overScrollMode = View.OVER_SCROLL_NEVER
            isVerticalScrollBarEnabled = false
            isHorizontalScrollBarEnabled = false
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.useWideViewPort = true
            settings.loadWithOverviewMode = false
            settings.textZoom = 100
            settings.mediaPlaybackRequiresUserGesture = false
            settings.mixedContentMode = WebSettings.MIXED_CONTENT_ALWAYS_ALLOW
            settings.cacheMode = WebSettings.LOAD_DEFAULT
            if (WebViewFeature.isFeatureSupported(WebViewFeature.ALGORITHMIC_DARKENING)) {
                WebSettingsCompat.setAlgorithmicDarkeningAllowed(settings, false)
            }
            syncWebViewDarkMode(settings)
            webChromeClient = WebChromeClient()
            webViewClient = object : WebViewClient() {
                override fun onReceivedSslError(
                    view: WebView?,
                    handler: SslErrorHandler?,
                    error: SslError?
                ) {
                    if (LocalTlsHelper.matchesPairedLocalServer(prefs, error?.url)) {
                        handler?.proceed()
                    } else {
                        handler?.cancel()
                    }
                }

                override fun onReceivedError(
                    view: WebView?,
                    request: WebResourceRequest?,
                    error: WebResourceError?
                ) {
                    if (request?.isForMainFrame == true) {
                        view?.postDelayed({
                            if (prefs.isPaired()) view.reload()
                        }, 8000L)
                    }
                }
            }
            addJavascriptInterface(ClereJsBridge(), "clereAndroid")
        }
        rootLayout.addView(
            webView,
            FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
        )

        // Quiet-hours blackout overlay (tap anywhere to temporarily wake)
        blackoutView = View(this).apply {
            setBackgroundColor(Color.BLACK)
            visibility = if (prefs.blackoutActive) View.VISIBLE else View.GONE
            setOnClickListener { setBlackout(false) }
        }
        rootLayout.addView(
            blackoutView,
            FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
        )

        // Initial Pairing Setup Overlay (shown only when unpaired)
        setupContainer = buildSetupView()
        rootLayout.addView(
            setupContainer,
            FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
        )

        // Hidden 5-tap top-right corner zone for Admin PIN unlock
        val cornerZone = View(this).apply {
            setBackgroundColor(Color.TRANSPARENT)
            setOnClickListener { onAdminCornerTap() }
        }
        val cornerPx = (72 * resources.displayMetrics.density).toInt()
        rootLayout.addView(
            cornerZone,
            FrameLayout.LayoutParams(cornerPx, cornerPx, Gravity.TOP or Gravity.END)
        )

        setContentView(rootLayout)
        window.decorView.post { applyImmersiveFullscreen() }

        if (prefs.isPaired()) {
            showDashboard()
        } else {
            showSetup()
        }
    }

    override fun onResume() {
        super.onResume()
        isForeground = true
        currentInstance = this
        applyImmersiveFullscreen()
        ClereAgentService.notifyKioskResumed()
        if (prefs.isPaired()) {
            ClereAgentService.start(this)
            controller.reconcileDeviceOwnerPolicies(this)
        }
    }

    override fun onPause() {
        isForeground = false
        super.onPause()
    }

    override fun dispatchTouchEvent(ev: android.view.MotionEvent?): Boolean {
        if (ev?.actionMasked == android.view.MotionEvent.ACTION_DOWN) {
            ClereAgentService.instance?.onUserInteraction()
        }
        return super.dispatchTouchEvent(ev)
    }

    private fun selectHighestRefreshRate() {
        try {
            val disp = if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.R) {
                display
            } else {
                @Suppress("DEPRECATION")
                windowManager.defaultDisplay
            } ?: return
            val best = disp.supportedModes.maxByOrNull { it.refreshRate } ?: return
            if (best.refreshRate > 60f) {
                val lp = window.attributes
                lp.preferredDisplayModeId = best.modeId
                window.attributes = lp
            }
        } catch (_: Exception) {
        }
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        if (::webView.isInitialized) {
            syncWebViewDarkMode(webView.settings, newConfig)
        }
    }

    @Suppress("DEPRECATION")
    private fun syncWebViewDarkMode(settings: WebSettings, cfg: Configuration = resources.configuration) {
        val isNight = (cfg.uiMode and Configuration.UI_MODE_NIGHT_MASK) == Configuration.UI_MODE_NIGHT_YES
        if (WebViewFeature.isFeatureSupported(WebViewFeature.FORCE_DARK_STRATEGY)) {
            WebSettingsCompat.setForceDarkStrategy(
                settings,
                WebSettingsCompat.DARK_STRATEGY_WEB_THEME_DARKENING_ONLY
            )
        }
        if (WebViewFeature.isFeatureSupported(WebViewFeature.FORCE_DARK)) {
            WebSettingsCompat.setForceDark(
                settings,
                if (isNight) WebSettingsCompat.FORCE_DARK_ON else WebSettingsCompat.FORCE_DARK_OFF
            )
        }
    }

    override fun onDestroy() {
        if (currentInstance === this) currentInstance = null
        super.onDestroy()
    }

    private fun applyImmersiveFullscreen() {
        if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.R) {
            window.setDecorFitsSystemWindows(false)
            window.insetsController?.let { ic ->
                ic.hide(WindowInsets.Type.statusBars() or WindowInsets.Type.navigationBars())
                ic.systemBarsBehavior = WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            }
        } else {
            @Suppress("DEPRECATION")
            window.decorView.systemUiVisibility = (
                View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY
                    or View.SYSTEM_UI_FLAG_FULLSCREEN
                    or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
                    or View.SYSTEM_UI_FLAG_LAYOUT_STABLE
                    or View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN
                    or View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
                )
        }
    }

    private fun buildSetupView(): LinearLayout {
        val pad = (32 * resources.displayMetrics.density).toInt()
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(Color.parseColor("#0b1220"))
            setPadding(pad, pad, pad, pad)
        }
        val title = TextView(this).apply {
            text = "Clere Kiosk Setup"
            textSize = 26f
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
        }
        val subtitle = TextView(this).apply {
            text = "Open Clere Studio → Devices & Settings → Clere App and scan the Pairing QR code."
            textSize = 15f
            setTextColor(Color.parseColor("#94a3b8"))
            gravity = Gravity.CENTER
            setPadding(0, 16, 0, 32)
        }
        val scanBtn = Button(this).apply {
            text = "Scan Pairing QR Code"
            setOnClickListener { launchQrScanner() }
        }
        val manualBtn = Button(this).apply {
            text = "Enter Server URL Manually"
            setOnClickListener { showManualPairDialog() }
        }
        box.addView(title)
        box.addView(subtitle)
        box.addView(scanBtn)
        box.addView(manualBtn)
        return box
    }

    private fun showSetup() {
        runOnUiThread {
            setupContainer.visibility = View.VISIBLE
            webView.visibility = View.GONE
        }
    }

    private fun showDashboard(forceReconnect: Boolean = false) {
        runOnUiThread {
            setupContainer.visibility = View.GONE
            webView.visibility = View.VISIBLE
            val target = prefs.effectiveKioskUrl()
            if (target.isNotBlank()) {
                loadedUrl = target
                webView.loadUrl(target)
            }
            ClereAgentService.start(this, reconnect = forceReconnect)
            controller.reconcileDeviceOwnerPolicies(this)
        }
    }

    fun loadConfiguredUrlIfChanged() {
        runOnUiThread {
            val target = prefs.effectiveKioskUrl()
            if (target.isNotBlank() && target != loadedUrl) {
                loadedUrl = target
                webView.loadUrl(target)
            }
        }
    }

    fun reloadDashboard() {
        runOnUiThread {
            val target = prefs.effectiveKioskUrl()
            if (target.isNotBlank()) {
                loadedUrl = target
                webView.loadUrl(target)
            } else {
                webView.reload()
            }
        }
    }

    fun currentWebUrl(): String = loadedUrl

    fun applyWindowBrightness(fraction: Float) {
        runOnUiThread {
            val lp = window.attributes
            lp.screenBrightness = fraction.coerceIn(0.01f, 1.0f)
            window.attributes = lp
        }
    }

    fun setBlackout(enabled: Boolean) {
        prefs.blackoutActive = enabled
        runOnUiThread {
            blackoutView.visibility = if (enabled) View.VISIBLE else View.GONE
            if (enabled) {
                window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            } else {
                window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            }
        }
        ClereAgentService.instance?.syncMotionDetector()
    }

    fun captureScreenshotBase64(): String {
        val latch = CountDownLatch(1)
        var encoded = ""
        runOnUiThread {
            try {
                val w = webView.width.coerceAtLeast(1)
                val h = webView.height.coerceAtLeast(1)
                val bmp = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
                val canvas = Canvas(bmp)
                rootLayout.draw(canvas)
                val baos = ByteArrayOutputStream()
                bmp.compress(Bitmap.CompressFormat.PNG, 90, baos)
                bmp.recycle()
                encoded = Base64.encodeToString(baos.toByteArray(), Base64.NO_WRAP)
            } finally {
                latch.countDown()
            }
        }
        latch.await(8, TimeUnit.SECONDS)
        return encoded
    }

    private fun launchQrScanner() {
        val opts = ScanOptions().apply {
            setDesiredBarcodeFormats(ScanOptions.QR_CODE)
            setPrompt("Scan Clere Studio Pairing QR")
            setBeepEnabled(false)
            setOrientationLocked(false)
        }
        qrScanLauncher.launch(opts)
    }

    private fun handlePairingQr(contents: String) {
        try {
            val obj = JSONObject(contents)
            if (obj.optInt("clere_enroll", 0) == 1) {
                val server = obj.optString("server_url", "").trim().trimEnd('/')
                val enrollToken = obj.optString("enroll_token", "").trim()
                if (server.isBlank() || enrollToken.isBlank()) {
                    Toast.makeText(this, "Invalid Clere Enrollment QR code", Toast.LENGTH_LONG).show()
                    return
                }
                enrollNewDevice(server, enrollToken)
                return
            }
            val server = obj.optString("server_url", "").trim()
            val devId = obj.optString("device_id", "").trim()
            val token = obj.optString("token", "").trim()
            val kioskUrl = obj.optString("kiosk_url", "").trim()
            if (server.isBlank() || devId.isBlank() || token.isBlank()) {
                Toast.makeText(this, "Invalid Clere Pairing QR code", Toast.LENGTH_LONG).show()
                return
            }
            prefs.serverUrl = server
            prefs.deviceId = devId
            prefs.agentToken = token
            if (kioskUrl.isNotBlank()) prefs.kioskUrl = kioskUrl
            Toast.makeText(this, "Paired with Clere!", Toast.LENGTH_SHORT).show()
            showDashboard(forceReconnect = true)
        } catch (_: Exception) {
            Toast.makeText(this, "Could not parse Pairing QR JSON", Toast.LENGTH_LONG).show()
        }
    }

    private fun enrollNewDevice(serverUrl: String, enrollToken: String) {
        Toast.makeText(this, "Enrolling tablet with Clere…", Toast.LENGTH_SHORT).show()
        prefs.serverUrl = serverUrl
        val (physW, physH) = getPhysicalDisplaySize()
        val orient = if (physH > physW) "portrait" else "landscape_cw"
        val rawModel = "${android.os.Build.MANUFACTURER} ${android.os.Build.MODEL}".trim()
        Thread {
            try {
                val client = LocalTlsHelper.buildClientForServer(prefs, connectTimeoutSec = 10, readTimeoutSec = 15)
                val payload = JSONObject().apply {
                    put("enroll_token", enrollToken)
                    put("device_model", rawModel)
                    put("screen_width", physW)
                    put("screen_height", physH)
                    put("orientation", orient)
                    put("is_device_owner", controller.isDeviceOwner())
                }
                val req = Request.Builder()
                    .url("$serverUrl/api/tablet/enroll")
                    .post(payload.toString().toRequestBody("application/json; charset=utf-8".toMediaType()))
                    .build()
                val resp = client.newCall(req).execute()
                val bodyStr = resp.body?.string() ?: ""
                if (!resp.isSuccessful) {
                    runOnUiThread {
                        Toast.makeText(this, "Enrollment failed (HTTP ${resp.code})", Toast.LENGTH_LONG).show()
                    }
                    return@Thread
                }
                val res = JSONObject(bodyStr)
                val devId = res.optString("device_id", "").trim()
                val token = res.optString("token", "").trim()
                val kioskPath = res.optString("kiosk_path", "/kiosk/?device=$devId").trim()
                if (devId.isBlank() || token.isBlank()) {
                    runOnUiThread {
                        Toast.makeText(this, "Invalid enrollment response", Toast.LENGTH_LONG).show()
                    }
                    return@Thread
                }
                prefs.serverUrl = serverUrl
                prefs.deviceId = devId
                prefs.agentToken = token
                prefs.kioskUrl = "$serverUrl/${kioskPath.trimStart('/')}"
                runOnUiThread {
                    Toast.makeText(this, "Enrolled as ${res.optString("device_name", devId)}!", Toast.LENGTH_SHORT).show()
                    showDashboard(forceReconnect = true)
                }
            } catch (exc: Exception) {
                runOnUiThread {
                    Toast.makeText(this, "Enrollment error: ${exc.message}", Toast.LENGTH_LONG).show()
                }
            }
        }.start()
    }

    private fun getPhysicalDisplaySize(): Pair<Int, Int> {
        return try {
            if (android.os.Build.VERSION.SDK_INT >= android.os.Build.VERSION_CODES.R) {
                val b = windowManager.currentWindowMetrics.bounds
                b.width() to b.height()
            } else {
                val dm = android.util.DisplayMetrics()
                @Suppress("DEPRECATION")
                windowManager.defaultDisplay.getRealMetrics(dm)
                dm.widthPixels to dm.heightPixels
            }
        } catch (_: Exception) {
            1920 to 1200
        }
    }

    private fun showManualPairDialog() {
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(48, 24, 48, 8)
        }
        val inUrl = EditText(this).apply {
            hint = "Server URL (e.g. http://192.168.1.10:8087)"
            setText(prefs.serverUrl)
        }
        val inDev = EditText(this).apply {
            hint = "Device ID (e.g. default-tablet)"
            setText(prefs.deviceId.ifBlank { "default-tablet" })
        }
        val inTok = EditText(this).apply {
            hint = "Agent Token"
            setText(prefs.agentToken)
        }
        box.addView(inUrl)
        box.addView(inDev)
        box.addView(inTok)
        AlertDialog.Builder(this)
            .setTitle("Pair with Clere Server")
            .setView(box)
            .setPositiveButton("Connect") { _, _ ->
                prefs.serverUrl = inUrl.text.toString()
                prefs.deviceId = inDev.text.toString()
                prefs.agentToken = inTok.text.toString()
                if (prefs.isPaired()) {
                    showDashboard(forceReconnect = true)
                } else {
                    Toast.makeText(this, "Server URL, Device ID, and Token are required", Toast.LENGTH_SHORT).show()
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun onAdminCornerTap() {
        val now = SystemClock.elapsedRealtime()
        if (now - lastCornerTapMs > 1800L) {
            cornerTapCount = 0
        }
        lastCornerTapMs = now
        cornerTapCount += 1
        if (cornerTapCount >= 5) {
            cornerTapCount = 0
            showAdminPinDialog()
        }
    }

    private fun showAdminPinDialog() {
        val input = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_VARIATION_PASSWORD
            hint = "Enter Admin PIN"
        }
        AlertDialog.Builder(this)
            .setTitle("Clere Kiosk Admin")
            .setView(input)
            .setPositiveButton("Unlock") { _, _ ->
                if (input.text.toString().trim() == prefs.kioskPin) {
                    showAdminMenuDialog()
                } else {
                    Toast.makeText(this, "Incorrect PIN", Toast.LENGTH_SHORT).show()
                    ClereAgentService.instance?.emitEvent("kiosk.pin_failed")
                }
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun showAdminMenuDialog() {
        val modeLabel = if (controller.isDeviceOwner()) "Device Owner MDM" else "Standard Mode"
        val items = mutableListOf(
            "Exit Kiosk Mode",
            "Open Android Settings",
            "Scan New Pairing QR",
            "Edit Server / Token Manually",
            "Reload Dashboard",
        )
        if (controller.isDeviceOwner()) {
            items.add("Unenroll Device Owner (Release MDM)")
        }
        AlertDialog.Builder(this)
            .setTitle("Clere Admin ($modeLabel)")
            .setItems(items.toTypedArray()) { _, which ->
                when (which) {
                    0 -> {
                        controller.exitKioskTemporarily(this)
                        moveTaskToBack(true)
                    }
                    1 -> {
                        controller.exitKioskTemporarily(this)
                        startActivity(Intent(Settings.ACTION_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                    }
                    2 -> {
                        controller.exitKioskTemporarily(this)
                        launchQrScanner()
                    }
                    3 -> showManualPairDialog()
                    4 -> reloadDashboard()
                    5 -> confirmUnenrollDeviceOwner()
                }
            }
            .setNegativeButton("Close", null)
            .show()
    }

    private fun confirmUnenrollDeviceOwner() {
        AlertDialog.Builder(this)
            .setTitle("Unenroll Device Owner?")
            .setMessage("This releases Lock Task Mode, silent OTA updates, and MDM privileges from Clere Kiosk.")
            .setPositiveButton("Unenroll") { _, _ ->
                controller.unenrollDeviceOwner(this)
                Toast.makeText(this, "Device Owner released", Toast.LENGTH_LONG).show()
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    inner class ClereJsBridge {
        @JavascriptInterface
        fun isNativeKiosk(): Boolean = true

        @JavascriptInterface
        fun isDeviceOwner(): Boolean = controller.isDeviceOwner()

        @JavascriptInterface
        fun launchApp(packageName: String): Boolean = controller.launchApp(packageName)

        @JavascriptInterface
        fun runAction(action: String): Boolean {
            return when (action.trim().lowercase()) {
                "screen_off", "screen.off" -> {
                    controller.screenOff()
                    true
                }
                "blackout", "blackout_on", "display.blackout" -> {
                    setBlackout(true)
                    true
                }
                "reload", "browser.reload" -> {
                    reloadDashboard()
                    true
                }
                else -> false
            }
        }
    }

    companion object {
        @Volatile
        var currentInstance: KioskActivity? = null

        @Volatile
        var isForeground: Boolean = false
    }
}
