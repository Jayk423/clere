package com.clere.kiosk

import android.annotation.SuppressLint
import android.app.AlertDialog
import android.content.Intent
import android.content.pm.ActivityInfo
import android.content.res.Configuration
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.os.SystemClock
import android.provider.Settings
import android.text.InputType
import android.util.Base64
import android.view.Gravity
import android.view.MotionEvent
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
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.ActivityResultLauncher
import androidx.activity.result.contract.ActivityResultContracts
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
    private lateinit var remoteIndicatorPill: TextView
    private val idleHandler = android.os.Handler(android.os.Looper.getMainLooper())
    private val idleScreenOffRunnable = Runnable {
        if (prefs.autoScreenOffEnabled && !prefs.blackoutActive && isForeground) {
            controller.screenOff()
        }
    }

    private var loadedUrl: String = ""
    private var cornerTapCount = 0
    private var lastCornerTapMs = 0L
    private var pendingProjectionCb: ((Int, Intent?) -> Unit)? = null

    private val qrScanLauncher: ActivityResultLauncher<ScanOptions> =
        registerForActivityResult(ScanContract()) { result ->
            val contents = result.contents ?: return@registerForActivityResult
            handlePairingQr(contents)
        }

    private val mediaProjectionLauncher: ActivityResultLauncher<Intent> =
        registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { res ->
            val cb = pendingProjectionCb
            pendingProjectionCb = null
            cb?.invoke(res.resultCode, res.data)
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
        applyOrientationLock()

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
                    if (LocalTlsHelper.matchesPinnedWebViewCert(prefs, error)) {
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

        // Subtle, non-blocking on-tablet indicator pill shown only while live remote stream is active
        remoteIndicatorPill = TextView(this).apply {
            text = "● Remote session active"
            textSize = 11.5f
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            setTextColor(Color.parseColor("#E2E8F0"))
            background = GradientDrawable().apply {
                setColor(Color.parseColor("#CC0F172A"))
                cornerRadius = dp(999).toFloat()
                setStroke(dp(1), Color.parseColor("#6634D399"))
            }
            setPadding(dp(12), dp(5), dp(12), dp(5))
            isClickable = false
            isFocusable = false
            visibility = View.GONE
        }
        rootLayout.addView(
            remoteIndicatorPill,
            FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.TOP or Gravity.CENTER_HORIZONTAL
            ).apply {
                topMargin = dp(10)
            }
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
        applyOrientationLock()
        syncIdleScreenOff()
        ClereAgentService.notifyKioskResumed()
        if (prefs.isPaired()) {
            ClereAgentService.start(this)
            controller.reconcileDeviceOwnerPolicies(this)
        }
    }

    fun syncIdleScreenOff() {
        runOnUiThread {
            idleHandler.removeCallbacks(idleScreenOffRunnable)
            if (prefs.autoScreenOffEnabled && !prefs.blackoutActive) {
                val delayMs = prefs.autoScreenOffSeconds.coerceIn(15, 7200) * 1000L
                idleHandler.postDelayed(idleScreenOffRunnable, delayMs)
            }
        }
    }

    private fun resetIdleScreenOffTimer() {
        if (!prefs.autoScreenOffEnabled || prefs.blackoutActive) return
        idleHandler.removeCallbacks(idleScreenOffRunnable)
        val delayMs = prefs.autoScreenOffSeconds.coerceIn(15, 7200) * 1000L
        idleHandler.postDelayed(idleScreenOffRunnable, delayMs)
    }

    override fun onPause() {
        isForeground = false
        idleHandler.removeCallbacks(idleScreenOffRunnable)
        super.onPause()
    }

    override fun dispatchTouchEvent(ev: android.view.MotionEvent?): Boolean {
        if (ev?.actionMasked == android.view.MotionEvent.ACTION_DOWN) {
            resetIdleScreenOffTimer()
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

    private fun dp(value: Int): Int = (value * resources.displayMetrics.density).toInt()

    private fun styledButton(label: String, bgRes: Int, textColorHex: String): Button {
        return Button(this).apply {
            text = label
            isAllCaps = false
            textSize = 15f
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            setTextColor(Color.parseColor(textColorHex))
            setBackgroundResource(bgRes)
            setPadding(dp(20), dp(12), dp(20), dp(12))
            minimumHeight = dp(48)
            stateListAnimator = null
        }
    }

    private fun styledInput(hintText: String, initial: String = "", inputTypeFlags: Int = InputType.TYPE_CLASS_TEXT): EditText {
        return EditText(this).apply {
            hint = hintText
            setText(initial)
            inputType = inputTypeFlags
            setTextColor(Color.parseColor("#F8FAFC"))
            setHintTextColor(Color.parseColor("#64748B"))
            textSize = 15f
            setBackgroundResource(R.drawable.clere_input_bg)
            setPadding(dp(14), dp(12), dp(14), dp(12))
        }
    }

    private fun buildSetupView(): LinearLayout {
        val outer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(Color.parseColor("#070B14"))
            setPadding(dp(28), dp(28), dp(28), dp(28))
        }

        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setBackgroundResource(R.drawable.clere_card_bg)
            setPadding(dp(32), dp(32), dp(32), dp(28))
        }

        val logoWrap = FrameLayout(this).apply {
            background = GradientDrawable().apply {
                setColor(Color.parseColor("#0B1324"))
                cornerRadius = dp(18).toFloat()
                setStroke(dp(1), Color.parseColor("#1E293B"))
            }
        }
        val logo = ImageView(this).apply {
            setImageResource(R.drawable.ic_launcher_foreground)
            scaleType = ImageView.ScaleType.CENTER_INSIDE
        }
        logoWrap.addView(logo, FrameLayout.LayoutParams(dp(56), dp(56), Gravity.CENTER))
        card.addView(logoWrap, LinearLayout.LayoutParams(dp(68), dp(68)).apply { bottomMargin = dp(18) })

        val title = TextView(this).apply {
            text = "Clere Kiosk"
            textSize = 26f
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            setTextColor(Color.parseColor("#F8FAFC"))
            gravity = Gravity.CENTER
        }
        card.addView(title)

        val verBadge = TextView(this).apply {
            text = "v${BuildConfig.VERSION_NAME} · Android Display Client"
            textSize = 12f
            setTextColor(Color.parseColor("#38BDF8"))
            background = GradientDrawable().apply {
                setColor(Color.parseColor("#16283B"))
                cornerRadius = dp(999).toFloat()
            }
            setPadding(dp(12), dp(4), dp(12), dp(4))
        }
        card.addView(
            verBadge,
            LinearLayout.LayoutParams(LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                topMargin = dp(8)
                bottomMargin = dp(16)
            }
        )

        val subtitle = TextView(this).apply {
            text = "Open Clere Studio → Devices & Settings → Devices & Profiles (or Clere App) and scan the QR code to pair automatically."
            textSize = 14f
            setLineSpacing(dp(3).toFloat(), 1f)
            setTextColor(Color.parseColor("#94A3B8"))
            gravity = Gravity.CENTER
        }
        card.addView(
            subtitle,
            LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = dp(26)
            }
        )

        val scanBtn = styledButton("Scan Pairing or Enrollment QR", R.drawable.clere_btn_primary, "#090D16").apply {
            setOnClickListener { launchQrScanner() }
        }
        card.addView(
            scanBtn,
            LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
                bottomMargin = dp(10)
            }
        )

        val manualBtn = styledButton("Enter Server URL Manually", R.drawable.clere_btn_secondary, "#E2E8F0").apply {
            setOnClickListener { showManualPairDialog() }
        }
        card.addView(
            manualBtn,
            LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT)
        )

        val cardW = dp(440).coerceAtMost((resources.displayMetrics.widthPixels * 0.9f).toInt())
        outer.addView(card, LinearLayout.LayoutParams(cardW, LinearLayout.LayoutParams.WRAP_CONTENT))
        return outer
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

    fun applyOrientationLock() {
        runOnUiThread {
            requestedOrientation = when (prefs.orientationLock.lowercase()) {
                "landscape" -> ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
                "portrait" -> ActivityInfo.SCREEN_ORIENTATION_SENSOR_PORTRAIT
                else -> ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
            }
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

    fun goBackIfPossible(): Boolean {
        val latch = CountDownLatch(1)
        var wentBack = false
        runOnUiThread {
            try {
                if (::webView.isInitialized && webView.canGoBack()) {
                    webView.goBack()
                    wentBack = true
                }
            } finally {
                latch.countDown()
            }
        }
        latch.await(1, TimeUnit.SECONDS)
        return wentBack
    }

    fun currentWebUrl(): String = loadedUrl

    fun applyWindowBrightness(fraction: Float) {
        runOnUiThread {
            val lp = window.attributes
            lp.screenBrightness = fraction.coerceIn(0.01f, 1.0f)
            window.attributes = lp
        }
    }

    fun clearWindowBrightnessOverride() {
        runOnUiThread {
            val lp = window.attributes
            lp.screenBrightness = WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE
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

    fun setRemoteSessionActive(active: Boolean) {
        runOnUiThread {
            if (::remoteIndicatorPill.isInitialized) {
                remoteIndicatorPill.visibility = if (active) View.VISIBLE else View.GONE
            }
        }
    }

    fun requestMediaProjection(callback: (Int, Intent?) -> Unit) {
        runOnUiThread {
            try {
                pendingProjectionCb = callback
                val mpm = getSystemService(android.content.Context.MEDIA_PROJECTION_SERVICE)
                    as android.media.projection.MediaProjectionManager
                mediaProjectionLauncher.launch(mpm.createScreenCaptureIntent())
            } catch (_: Exception) {
                pendingProjectionCb = null
                callback(RESULT_CANCELED, null)
            }
        }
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
                val certPin = obj.optString("cert_sha256", "").trim()
                if (server.isBlank() || enrollToken.isBlank()) {
                    Toast.makeText(this, "Invalid Clere Enrollment QR code", Toast.LENGTH_LONG).show()
                    return
                }
                prefs.serverCertSha256 = certPin
                enrollNewDevice(server, enrollToken)
                return
            }
            val server = obj.optString("server_url", "").trim()
            val devId = obj.optString("device_id", "").trim()
            val token = obj.optString("token", "").trim()
            val kioskUrl = obj.optString("kiosk_url", "").trim()
            val certPin = obj.optString("cert_sha256", "").trim()
            if (server.isBlank() || devId.isBlank() || token.isBlank()) {
                Toast.makeText(this, "Invalid Clere Pairing QR code", Toast.LENGTH_LONG).show()
                return
            }
            prefs.serverUrl = server
            prefs.deviceId = devId
            prefs.agentToken = token
            prefs.serverCertSha256 = certPin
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
            setPadding(dp(24), dp(16), dp(24), dp(8))
        }
        val inUrl = styledInput("Server URL (e.g. https://apps.home.lan/dashboards)", prefs.serverUrl, InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI)
        val inDev = styledInput("Device ID (e.g. default-tablet)", prefs.deviceId.ifBlank { "default-tablet" })
        val inTok = styledInput("Agent Token", prefs.agentToken)
        box.addView(inUrl, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { bottomMargin = dp(10) })
        box.addView(inDev, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { bottomMargin = dp(10) })
        box.addView(inTok, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
        AlertDialog.Builder(this, R.style.Theme_ClereKiosk_Dialog)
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
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(24), dp(12), dp(24), dp(4))
        }
        val helper = TextView(this).apply {
            text = "Enter your Clere Studio Admin PIN to unlock local tablet controls."
            textSize = 13f
            setTextColor(Color.parseColor("#94A3B8"))
        }
        val input = styledInput(
            "Admin PIN",
            "",
            InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_VARIATION_PASSWORD
        ).apply {
            gravity = Gravity.CENTER
            textSize = 20f
            letterSpacing = 0.25f
        }
        box.addView(helper, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { bottomMargin = dp(12) })
        box.addView(input, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
        AlertDialog.Builder(this, R.style.Theme_ClereKiosk_Dialog)
            .setTitle("Clere Kiosk Admin")
            .setView(box)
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
        val isDo = controller.isDeviceOwner()
        var dlg: AlertDialog? = null

        val scroll = ScrollView(this)
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(22), dp(20), dp(22), dp(18))
        }
        scroll.addView(box)

        val headRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        val heading = TextView(this).apply {
            text = "Clere Admin"
            textSize = 20f
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            setTextColor(Color.parseColor("#F8FAFC"))
        }
        val badge = TextView(this).apply {
            text = if (isDo) "Device Owner MDM" else "Standard Mode"
            textSize = 11.5f
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            setTextColor(Color.parseColor(if (isDo) "#34D399" else "#38BDF8"))
            background = GradientDrawable().apply {
                setColor(Color.parseColor(if (isDo) "#0D2B24" else "#16283B"))
                cornerRadius = dp(999).toFloat()
            }
            setPadding(dp(10), dp(4), dp(10), dp(4))
        }
        headRow.addView(heading, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        headRow.addView(badge)
        box.addView(headRow, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { bottomMargin = dp(6) })

        val meta = TextView(this).apply {
            text = "v${BuildConfig.VERSION_NAME} · ${prefs.deviceId.ifBlank { "unpaired" }}\n${prefs.serverUrl}"
            textSize = 12f
            setTextColor(Color.parseColor("#94A3B8"))
        }
        box.addView(meta, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { bottomMargin = dp(16) })

        fun addAction(label: String, bgRes: Int, colorHex: String, onClick: () -> Unit) {
            val b = styledButton(label, bgRes, colorHex).apply {
                setOnClickListener {
                    dlg?.dismiss()
                    onClick()
                }
            }
            box.addView(b, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { bottomMargin = dp(8) })
        }

        addAction("Reload Dashboard", R.drawable.clere_btn_primary, "#090D16") { reloadDashboard() }
        addAction("Scan New Pairing / Enrollment QR", R.drawable.clere_btn_secondary, "#E2E8F0") {
            controller.exitKioskTemporarily(this)
            launchQrScanner()
        }
        addAction("Edit Server & Token Manually", R.drawable.clere_btn_secondary, "#E2E8F0") { showManualPairDialog() }
        addAction("Open Android Settings", R.drawable.clere_btn_secondary, "#E2E8F0") {
            controller.exitKioskTemporarily(this)
            startActivity(Intent(Settings.ACTION_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        }
        addAction("Exit Kiosk Mode", R.drawable.clere_btn_secondary, "#E2E8F0") {
            controller.exitKioskTemporarily(this)
            moveTaskToBack(true)
        }
        if (isDo) {
            addAction("Unenroll Device Owner (Release MDM)", R.drawable.clere_btn_danger, "#FDA4AF") {
                confirmUnenrollDeviceOwner()
            }
        }

        dlg = AlertDialog.Builder(this, R.style.Theme_ClereKiosk_Dialog)
            .setView(scroll)
            .setNegativeButton("Close", null)
            .create()
        dlg.show()
    }

    private fun confirmUnenrollDeviceOwner() {
        AlertDialog.Builder(this, R.style.Theme_ClereKiosk_Dialog)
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
