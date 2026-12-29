package com.clere.kiosk

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.PixelFormat
import android.hardware.display.DisplayManager
import android.hardware.display.VirtualDisplay
import android.media.ImageReader
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.os.SystemClock
import android.util.DisplayMetrics
import android.util.Log
import android.view.PixelCopy
import android.view.WindowManager
import java.io.ByteArrayOutputStream
import java.util.concurrent.atomic.AtomicBoolean

/**
 * On-demand MediaProjection -> ImageReader -> in-memory JPEG screen streamer.
 * Zero background capture when idle and never writes frames to disk.
 */
class ScreenStreamManager(private val context: Context) {
    private val appCtx = context.applicationContext
    private val active = AtomicBoolean(false)

    private var projection: MediaProjection? = null
    private var virtualDisplay: VirtualDisplay? = null
    private var imageReader: ImageReader? = null
    private var streamThread: HandlerThread? = null
    private var streamHandler: Handler? = null
    private var onStoppedCb: (() -> Unit)? = null

    @Volatile
    private var lastFrameSentMs = 0L

    val isStreaming: Boolean
        get() = active.get()

    @Synchronized
    fun start(
        resultCode: Int,
        resultData: Intent,
        fps: Int = 12,
        maxWidth: Int = 960,
        quality: Int = 70,
        onFrame: (ByteArray) -> Unit,
        onStopped: () -> Unit,
    ): Pair<Int, Int> {
        stop()

        val mpm = appCtx.getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        val mp = mpm.getMediaProjection(resultCode, resultData)
            ?: throw IllegalStateException("Failed to acquire MediaProjection")

        val (physW, physH, densityDpi) = getDisplayMetrics()
        val clampedMaxW = maxWidth.coerceIn(360, 1600)
        val scale = if (physW > clampedMaxW) clampedMaxW.toFloat() / physW.toFloat() else 1f
        val targetW = ((physW * scale).toInt() and 0x7FFFFFFE).coerceAtLeast(240)
        val targetH = ((physH * scale).toInt() and 0x7FFFFFFE).coerceAtLeast(240)
        val minIntervalMs = (1000L / fps.coerceIn(2, 24)).coerceAtLeast(40L)
        val jpegQuality = quality.coerceIn(30, 95)

        val thread = HandlerThread("clere-screen-stream").apply { start() }
        val handler = Handler(thread.looper)

        val reader = ImageReader.newInstance(targetW, targetH, PixelFormat.RGBA_8888, 2)
        val baos = ByteArrayOutputStream(64 * 1024)

        val callback = object : MediaProjection.Callback() {
            override fun onStop() {
                Log.i(TAG, "MediaProjection stopped by system")
                stop()
            }
        }
        mp.registerCallback(callback, handler)

        reader.setOnImageAvailableListener({ r ->
            if (!active.get()) return@setOnImageAvailableListener
            val img = try {
                r.acquireLatestImage()
            } catch (_: Exception) {
                null
            } ?: return@setOnImageAvailableListener

            try {
                val now = SystemClock.elapsedRealtime()
                if (now - lastFrameSentMs < minIntervalMs) {
                    return@setOnImageAvailableListener
                }
                val plane = img.planes.firstOrNull() ?: return@setOnImageAvailableListener
                val buf = plane.buffer ?: return@setOnImageAvailableListener
                val pixelStride = plane.pixelStride
                val rowStride = plane.rowStride
                val rowPadding = rowStride - pixelStride * targetW
                val paddedW = targetW + if (pixelStride > 0) rowPadding / pixelStride else 0

                val fullBmp = Bitmap.createBitmap(paddedW, targetH, Bitmap.Config.ARGB_8888)
                fullBmp.copyPixelsFromBuffer(buf)
                val finalBmp = if (paddedW != targetW) {
                    val cropped = Bitmap.createBitmap(fullBmp, 0, 0, targetW, targetH)
                    fullBmp.recycle()
                    cropped
                } else {
                    fullBmp
                }

                baos.reset()
                finalBmp.compress(Bitmap.CompressFormat.JPEG, jpegQuality, baos)
                finalBmp.recycle()

                lastFrameSentMs = now
                onFrame(baos.toByteArray())
            } catch (exc: Exception) {
                Log.w(TAG, "Frame encode error: ${exc.message}")
            } finally {
                try {
                    img.close()
                } catch (_: Exception) {
                }
            }
        }, handler)

        val vd = mp.createVirtualDisplay(
            "ClereRemoteStream",
            targetW,
            targetH,
            densityDpi,
            DisplayManager.VIRTUAL_DISPLAY_FLAG_AUTO_MIRROR,
            reader.surface,
            null,
            handler
        )

        projection = mp
        virtualDisplay = vd
        imageReader = reader
        streamThread = thread
        streamHandler = handler
        onStoppedCb = onStopped
        lastFrameSentMs = 0L
        active.set(true)

        Log.i(TAG, "Started live screen stream ${targetW}x${targetH} @ ${fps}fps (q=$jpegQuality)")
        return targetW to targetH
    }

    /**
     * Zero-prompt in-app live stream using GPU PixelCopy (API 26+).
     * Captures KioskActivity smoothly even before ADB `PROJECT_MEDIA allow` is configured.
     */
    @Synchronized
    fun startWindowStream(
        activity: Activity,
        fps: Int = 10,
        maxWidth: Int = 960,
        quality: Int = 70,
        onFrame: (ByteArray) -> Unit,
        onStopped: () -> Unit,
    ): Pair<Int, Int> {
        stop()

        val (physW, physH, _) = getDisplayMetrics()
        val clampedMaxW = maxWidth.coerceIn(360, 1600)
        val scale = if (physW > clampedMaxW) clampedMaxW.toFloat() / physW.toFloat() else 1f
        val targetW = ((physW * scale).toInt() and 0x7FFFFFFE).coerceAtLeast(240)
        val targetH = ((physH * scale).toInt() and 0x7FFFFFFE).coerceAtLeast(240)
        val intervalMs = (1000L / fps.coerceIn(2, 15)).coerceAtLeast(66L)
        val jpegQuality = quality.coerceIn(30, 95)

        val thread = HandlerThread("clere-window-stream").apply { start() }
        val handler = Handler(thread.looper)
        val baos = ByteArrayOutputStream(64 * 1024)
        val copyBmp = Bitmap.createBitmap(targetW, targetH, Bitmap.Config.ARGB_8888)

        streamThread = thread
        streamHandler = handler
        onStoppedCb = onStopped
        active.set(true)

        val frameTick = object : Runnable {
            private var consecutivePixelCopyFailures = 0

            private fun encodeAndSend(bmp: Bitmap) {
                try {
                    baos.reset()
                    bmp.compress(Bitmap.CompressFormat.JPEG, jpegQuality, baos)
                    onFrame(baos.toByteArray())
                } catch (exc: Exception) {
                    Log.w(TAG, "Window frame encode error: ${exc.message}")
                }
            }

            private fun scheduleNext(startedAt: Long) {
                if (active.get()) {
                    val elapsed = SystemClock.elapsedRealtime() - startedAt
                    val delay = (intervalMs - elapsed).coerceAtLeast(16L)
                    handler.postDelayed(this, delay)
                } else {
                    try {
                        copyBmp.recycle()
                    } catch (_: Exception) {
                    }
                }
            }

            private fun fallbackCanvasCapture(startedAt: Long) {
                activity.runOnUiThread {
                    if (!active.get()) return@runOnUiThread
                    var drawn = false
                    try {
                        val root = activity.window?.decorView?.rootView
                        if (root != null && root.width > 0 && root.height > 0) {
                            val c = Canvas(copyBmp)
                            c.save()
                            c.scale(targetW.toFloat() / root.width.toFloat(), targetH.toFloat() / root.height.toFloat())
                            root.draw(c)
                            c.restore()
                            drawn = true
                        }
                    } catch (exc: Exception) {
                        Log.w(TAG, "Fallback canvas draw failed: ${exc.message}")
                    }
                    handler.post {
                        if (active.get() && drawn) {
                            encodeAndSend(copyBmp)
                        }
                        scheduleNext(startedAt)
                    }
                }
            }

            override fun run() {
                if (!active.get()) {
                    try {
                        copyBmp.recycle()
                    } catch (_: Exception) {
                    }
                    return
                }
                val win = activity.window
                if (activity.isFinishing || activity.isDestroyed || win == null) {
                    stop()
                    return
                }
                val startedAt = SystemClock.elapsedRealtime()
                if (consecutivePixelCopyFailures >= 3) {
                    fallbackCanvasCapture(startedAt)
                    return
                }
                try {
                    PixelCopy.request(win, copyBmp, { result ->
                        if (active.get() && result == PixelCopy.SUCCESS) {
                            consecutivePixelCopyFailures = 0
                            encodeAndSend(copyBmp)
                            scheduleNext(startedAt)
                        } else if (active.get()) {
                            consecutivePixelCopyFailures += 1
                            Log.w(TAG, "PixelCopy result=$result (fail #$consecutivePixelCopyFailures), using canvas fallback")
                            fallbackCanvasCapture(startedAt)
                        } else {
                            try {
                                copyBmp.recycle()
                            } catch (_: Exception) {
                            }
                        }
                    }, handler)
                } catch (exc: Exception) {
                    consecutivePixelCopyFailures += 1
                    Log.w(TAG, "PixelCopy request failed: ${exc.message}, using canvas fallback")
                    fallbackCanvasCapture(startedAt)
                }
            }
        }
        handler.post(frameTick)
        Log.i(TAG, "Started live Kiosk window stream ${targetW}x${targetH} @ ${fps}fps (q=$jpegQuality)")
        return targetW to targetH
    }

    @Synchronized
    fun stop() {
        val wasActive = active.getAndSet(false)
        try {
            imageReader?.setOnImageAvailableListener(null, null)
        } catch (_: Exception) {
        }
        try {
            virtualDisplay?.release()
        } catch (_: Exception) {
        }
        virtualDisplay = null
        try {
            imageReader?.close()
        } catch (_: Exception) {
        }
        imageReader = null
        try {
            projection?.stop()
        } catch (_: Exception) {
        }
        projection = null
        try {
            streamThread?.quitSafely()
        } catch (_: Exception) {
        }
        streamThread = null
        streamHandler = null

        val cb = onStoppedCb
        onStoppedCb = null
        if (wasActive) {
            Log.i(TAG, "Stopped live screen stream")
            try {
                cb?.invoke()
            } catch (_: Exception) {
            }
        }
    }

    private fun getDisplayMetrics(): Triple<Int, Int, Int> {
        val wm = appCtx.getSystemService(Context.WINDOW_SERVICE) as WindowManager
        val density = appCtx.resources.displayMetrics.densityDpi.coerceAtLeast(160)
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val bounds = wm.currentWindowMetrics.bounds
            Triple(bounds.width().coerceAtLeast(320), bounds.height().coerceAtLeast(240), density)
        } else {
            val dm = DisplayMetrics()
            @Suppress("DEPRECATION")
            wm.defaultDisplay.getRealMetrics(dm)
            Triple(dm.widthPixels.coerceAtLeast(320), dm.heightPixels.coerceAtLeast(240), dm.densityDpi.coerceAtLeast(160))
        }
    }

    companion object {
        private const val TAG = "ClereStream"
    }
}
