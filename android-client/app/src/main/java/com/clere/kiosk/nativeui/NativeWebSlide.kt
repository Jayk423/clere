package com.clere.kiosk.nativeui

import android.annotation.SuppressLint
import android.graphics.Color as AndroidColor
import android.net.Uri
import android.net.http.SslError
import android.util.Log
import android.view.View
import android.webkit.JavascriptInterface
import android.webkit.SslErrorHandler
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import com.clere.kiosk.DeviceController
import com.clere.kiosk.LocalTlsHelper
import com.clere.kiosk.Prefs
import com.clere.kiosk.nativeui.widgets.WebOverlaySpec

/**
 * Lightweight, transparent single-page WebView layer hosted inside Native Compose HorizontalPager.
 * Renders the exact html_builder.py output (100% pixel-identical to Studio WYSIWYG) + all
 * interactive detail modals (News AI TL;DR + QR, Stocks charts, Weather/Solar Arc, Local Events,
 * Hue Room color/scene pickers, HA sliders, Games) transparently over hardware-decoded Media3
 * ExoPlayer video wallpapers.
 */
@SuppressLint("SetJavaScriptEnabled")
@Composable
fun NativeWebSlide(
    pageId: String,
    configVer: String,
    repo: BundleRepository,
    controller: DeviceController,
    onRunTabletAction: (String) -> Unit,
    onOpenWebOverlay: (WebOverlaySpec) -> Unit,
    modifier: Modifier = Modifier,
) {
    val context = LocalContext.current
    val prefs = remember(context) { Prefs(context) }
    val latestOpenOverlay by rememberUpdatedState(onOpenWebOverlay)
    val latestRunAction by rememberUpdatedState(onRunTabletAction)

    val slideUrl = remember(pageId, prefs.kioskUrl, prefs.serverUrl, prefs.deviceId) {
        val base = prefs.effectiveKioskUrl().ifBlank { repo.resolveServerUrl("/kiosk/") }
        Uri.parse(base).buildUpon()
            .appendQueryParameter("single_page", pageId)
            .appendQueryParameter("native_shell", "1")
            .build()
            .toString()
    }

    AndroidView(
        factory = { ctx ->
            WebView(ctx).apply {
                setBackgroundColor(AndroidColor.TRANSPARENT)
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
                webChromeClient = WebChromeClient()
                webViewClient = object : WebViewClient() {
                    override fun onReceivedSslError(
                        view: WebView?,
                        handler: SslErrorHandler?,
                        error: SslError?,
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
                        error: WebResourceError?,
                    ) {
                        if (request?.isForMainFrame == true) {
                            Log.w("NativeWebSlide", "Main frame error (${error?.errorCode}): ${error?.description} for ${request.url}")
                            view?.postDelayed({ view.reload() }, 6000L)
                        }
                    }
                }
                addJavascriptInterface(
                    object {
                        @JavascriptInterface
                        fun isNativeKiosk(): Boolean = true

                        @JavascriptInterface
                        fun isDeviceOwner(): Boolean = controller.isDeviceOwner()

                        @JavascriptInterface
                        fun launchApp(packageName: String): Boolean = controller.launchApp(packageName)

                        @JavascriptInterface
                        fun runAction(action: String): Boolean {
                            post { latestRunAction(action) }
                            return true
                        }

                        @JavascriptInterface
                        fun openUrl(title: String, url: String) {
                            post {
                                latestOpenOverlay(
                                    WebOverlaySpec(
                                        title = title.ifBlank { "Web App" },
                                        url = url,
                                    )
                                )
                            }
                        }
                    },
                    "clereAndroid",
                )
                setTag(com.clere.kiosk.R.id.clere_webview_url_tag, slideUrl)
                setTag(com.clere.kiosk.R.id.clere_webview_ver_tag, configVer)
                Log.i("NativeWebSlide", "Loading slide $pageId -> $slideUrl")
                loadUrl(slideUrl)
            }
        },
        update = { wv ->
            val prevUrl = wv.getTag(com.clere.kiosk.R.id.clere_webview_url_tag) as? String
            val prevVer = wv.getTag(com.clere.kiosk.R.id.clere_webview_ver_tag) as? String
            if (prevUrl != slideUrl) {
                wv.setTag(com.clere.kiosk.R.id.clere_webview_url_tag, slideUrl)
                wv.setTag(com.clere.kiosk.R.id.clere_webview_ver_tag, configVer)
                wv.loadUrl(slideUrl)
            } else if (prevVer != configVer && configVer.isNotBlank()) {
                wv.setTag(com.clere.kiosk.R.id.clere_webview_ver_tag, configVer)
                wv.evaluateJavascript("window.clereNativeRefresh && window.clereNativeRefresh();", null)
            }
        },
        modifier = modifier.fillMaxSize(),
    )
}
