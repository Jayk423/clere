package com.clere.kiosk.nativeui

import android.content.Context
import android.util.Log
import com.clere.kiosk.LocalTlsHelper
import com.clere.kiosk.Prefs
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.io.File
import java.net.URLEncoder

data class KioskUiState(
    val bundle: KioskBundle? = null,
    val isOffline: Boolean = false,
    val isRefreshing: Boolean = false,
    val error: String? = null,
    val lastUpdatedMs: Long = 0L,
    val reloadNonce: Long = 0L,
)

class BundleRepository(
    context: Context,
    private val prefs: Prefs,
) {
    private val appContext = context.applicationContext
    private val cacheFile = File(appContext.filesDir, "clere_bundle_cache_v2.json")
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    private val _state = MutableStateFlow(KioskUiState())
    val state: StateFlow<KioskUiState> = _state.asStateFlow()

    private var pollJob: Job? = null
    private var cachedClientUrl: String = ""
    private var cachedClientPin: String = ""
    private var httpClient: OkHttpClient? = null

    init {
        loadFromDiskCache()
        activeInstance = this
    }

    private fun getClient(): OkHttpClient {
        val url = prefs.serverUrl
        val pin = prefs.serverCertSha256
        val existing = httpClient
        if (existing != null && cachedClientUrl == url && cachedClientPin == pin) {
            return existing
        }
        val built = LocalTlsHelper.buildClientForServer(prefs, connectTimeoutSec = 10, readTimeoutSec = 20)
        httpClient = built
        cachedClientUrl = url
        cachedClientPin = pin
        return built
    }

    fun getOkHttpClient(): OkHttpClient = getClient()

    fun resolveServerUrl(path: String): String {
        if (path.isBlank()) return ""
        if (path.startsWith("http://") || path.startsWith("https://") || path.startsWith("data:")) {
            return path
        }
        val base = prefs.serverUrl.trimEnd('/')
        if (base.isBlank()) return path
        val rel = if (path.startsWith("/")) path else "/$path"
        return "$base$rel"
    }

    private fun loadFromDiskCache() {
        if (!cacheFile.isFile) return
        try {
            val raw = cacheFile.readText(Charsets.UTF_8)
            if (raw.isNotBlank()) {
                val parsed = BundleParser.parse(raw)
                _state.value = _state.value.copy(
                    bundle = parsed,
                    lastUpdatedMs = cacheFile.lastModified(),
                )
            }
        } catch (e: Exception) {
            Log.w(TAG, "Failed reading disk bundle cache: ${e.message}")
        }
    }

    fun startPolling(vw: Int = 2000, vh: Int = 1200) {
        pollJob?.cancel()
        pollJob = scope.launch {
            while (isActive) {
                refreshNow(fresh = false, vw = vw, vh = vh)
                val intervalSec = _state.value.bundle?.display?.refreshSeconds ?: 60
                delay(intervalSec.coerceIn(15, 300) * 1000L)
            }
        }
    }

    fun stopPolling() {
        pollJob?.cancel()
        pollJob = null
    }

    fun requestImmediateRefresh(fresh: Boolean = true) {
        if (fresh) {
            _state.value = _state.value.copy(reloadNonce = _state.value.reloadNonce + 1L)
        }
        scope.launch {
            refreshNow(fresh = fresh)
        }
    }

    private fun refreshNow(fresh: Boolean = false, vw: Int = 2000, vh: Int = 1200) {
        val base = prefs.serverUrl.trimEnd('/')
        val devId = prefs.deviceId
        if (base.isBlank()) return

        _state.value = _state.value.copy(isRefreshing = true)
        val qs = buildString {
            append("?vw=").append(vw.coerceIn(320, 3840))
            append("&vh=").append(vh.coerceIn(320, 2160))
            if (devId.isNotBlank()) {
                append("&device=").append(URLEncoder.encode(devId, "UTF-8"))
            }
            if (fresh) append("&fresh=true")
        }
        val url = "$base/api/kiosk/v2/bundle$qs"
        val req = Request.Builder()
            .url(url)
            .header("Accept", "application/json")
            .get()
            .build()

        try {
            getClient().newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) {
                    throw IllegalStateException("HTTP ${resp.code}")
                }
                val body = resp.body?.string() ?: throw IllegalStateException("Empty body")
                val parsed = BundleParser.parse(body)
                try {
                    val tmp = File(appContext.filesDir, "clere_bundle_cache_v2.json.tmp")
                    tmp.writeText(body, Charsets.UTF_8)
                    tmp.renameTo(cacheFile)
                } catch (_: Exception) {
                }
                _state.value = KioskUiState(
                    bundle = parsed,
                    isOffline = false,
                    isRefreshing = false,
                    error = null,
                    lastUpdatedMs = System.currentTimeMillis(),
                )
            }
        } catch (e: Exception) {
            Log.w(TAG, "Bundle fetch failed ($url): ${e.message}")
            _state.value = _state.value.copy(
                isOffline = true,
                isRefreshing = false,
                error = e.message ?: "Connection failed",
            )
        }
    }

    fun toggleHaEntity(entityId: String) {
        postJson("/api/kiosk/ha/toggle", JSONObject().put("entity_id", entityId))
    }

    fun controlHaEntity(entityId: String, action: String, value: Any? = null) {
        val body = JSONObject().put("entity_id", entityId)
        when (action) {
            "brightness", "set_brightness" -> {
                body.put("action", "set_brightness")
                if (value is Number) body.put("brightness_pct", value.toInt())
            }
            "percentage", "set_percentage" -> {
                body.put("action", "set_percentage")
                if (value is Number) body.put("percentage", value.toInt())
            }
            "position", "set_position" -> {
                body.put("action", "set_position")
                if (value is Number) body.put("position", value.toInt())
            }
            else -> {
                body.put("action", action)
                if (value != null) body.put("value", value)
            }
        }
        postJson("/api/kiosk/ha/control", body)
    }

    fun toggleHueItem(itemId: String) {
        postJson("/api/kiosk/hue/toggle", JSONObject().put("item_id", itemId))
    }

    fun controlHueItem(itemId: String, action: String, value: Any? = null) {
        val body = JSONObject().put("item_id", itemId)
        when (action) {
            "brightness", "set_brightness" -> {
                body.put("action", "set_brightness")
                if (value is Number) body.put("brightness_pct", value.toInt())
            }
            "activate_scene" -> {
                body.put("action", "activate_scene")
                if (value != null) body.put("scene_id", value.toString())
            }
            else -> {
                body.put("action", action)
                if (value != null) body.put("value", value)
            }
        }
        postJson("/api/kiosk/hue/control", body)
    }

    fun interactWidget(pageId: String, widgetId: String, action: String, extra: Map<String, Any?> = emptyMap()) {
        val itemIdx = (extra["item_index"] as? Number)?.toInt()
            ?: (extra["index"] as? Number)?.toInt()
            ?: 0
        val body = JSONObject()
            .put("page_id", pageId)
            .put("widget_id", widgetId)
            .put("item_index", itemIdx)
            .put("fresh", true)
        postJson("/api/kiosk/interact", body)
    }

    suspend fun fetchInteract(pageId: String, widgetId: String, itemIndex: Int = 0, fresh: Boolean = false): JSONObject? =
        kotlinx.coroutines.withContext(Dispatchers.IO) {
            val url = resolveServerUrl("/api/kiosk/interact")
            if (url.isBlank()) return@withContext null
            try {
                val payload = JSONObject()
                    .put("page_id", pageId)
                    .put("widget_id", widgetId)
                    .put("item_index", itemIndex)
                    .put("fresh", fresh)
                val req = Request.Builder()
                    .url(url)
                    .post(payload.toString().toRequestBody("application/json; charset=utf-8".toMediaType()))
                    .build()
                getClient().newCall(req).execute().use { resp ->
                    val raw = resp.body?.string().orEmpty()
                    if (!resp.isSuccessful || raw.isBlank()) null else JSONObject(raw)
                }
            } catch (e: Exception) {
                Log.w(TAG, "fetchInteract failed: ${e.message}")
                null
            }
        }

    suspend fun fetchAiTldr(payload: JSONObject): JSONObject? =
        kotlinx.coroutines.withContext(Dispatchers.IO) {
            val url = resolveServerUrl("/api/kiosk/ai-tldr")
            if (url.isBlank()) return@withContext null
            try {
                val req = Request.Builder()
                    .url(url)
                    .post(payload.toString().toRequestBody("application/json; charset=utf-8".toMediaType()))
                    .build()
                getClient().newCall(req).execute().use { resp ->
                    val raw = resp.body?.string().orEmpty()
                    if (!resp.isSuccessful || raw.isBlank()) null else JSONObject(raw)
                }
            } catch (e: Exception) {
                Log.w(TAG, "fetchAiTldr failed: ${e.message}")
                null
            }
        }

    suspend fun fetchHueDetail(itemId: String): JSONObject? =
        kotlinx.coroutines.withContext(Dispatchers.IO) {
            val url = resolveServerUrl("/api/kiosk/hue/detail?item_id=${URLEncoder.encode(itemId, "UTF-8")}")
            if (url.isBlank()) return@withContext null
            try {
                val req = Request.Builder().url(url).get().build()
                getClient().newCall(req).execute().use { resp ->
                    val raw = resp.body?.string().orEmpty()
                    if (!resp.isSuccessful || raw.isBlank()) null else JSONObject(raw)
                }
            } catch (e: Exception) {
                Log.w(TAG, "fetchHueDetail failed: ${e.message}")
                null
            }
        }

    private fun postJson(path: String, payload: JSONObject) {
        scope.launch {
            val url = resolveServerUrl(path)
            if (url.isBlank()) return@launch
            try {
                val req = Request.Builder()
                    .url(url)
                    .post(payload.toString().toRequestBody("application/json; charset=utf-8".toMediaType()))
                    .build()
                getClient().newCall(req).execute().use { resp ->
                    if (!resp.isSuccessful) {
                        Log.w(TAG, "POST $path -> HTTP ${resp.code}: ${resp.body?.string()?.take(180)}")
                    }
                }
                delay(300L)
                refreshNow(fresh = true)
            } catch (e: Exception) {
                Log.w(TAG, "POST $path failed: ${e.message}")
            }
        }
    }

    fun downloadBytes(url: String): ByteArray? {
        if (url.isBlank()) return null
        return try {
            val req = Request.Builder().url(url).get().build()
            getClient().newCall(req).execute().use { resp ->
                if (resp.isSuccessful) resp.body?.bytes() else null
            }
        } catch (e: Exception) {
            Log.w(TAG, "downloadBytes($url) failed: ${e.message}")
            null
        }
    }

    fun onPushEvent(eventType: String) {
        if (eventType == "bundle.invalidated" || eventType == "ha.state" || eventType == "hue.state") {
            requestImmediateRefresh(fresh = true)
        }
    }

    companion object {
        private const val TAG = "ClereBundleRepo"

        @Volatile
        var activeInstance: BundleRepository? = null
    }
}
