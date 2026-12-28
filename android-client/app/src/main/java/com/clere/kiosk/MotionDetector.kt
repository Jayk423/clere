package com.clere.kiosk

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.ImageFormat
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureRequest
import android.media.ImageReader
import android.os.Handler
import android.os.HandlerThread
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log
import android.util.Size
import androidx.core.content.ContextCompat
import kotlin.math.abs

/**
 * Lightweight front-camera motion detector using Camera2 Y-plane luma diffs (~2 fps).
 * Runs ONLY while the tablet screen is asleep or blacked out, and stops immediately on wake.
 */
class MotionDetector(
    private val context: Context,
    private val onMotion: (score: Double) -> Unit,
) {
    private val appCtx = context.applicationContext
    private var thread: HandlerThread? = null
    private var handler: Handler? = null
    private var cameraDevice: CameraDevice? = null
    private var captureSession: CameraCaptureSession? = null
    private var imageReader: ImageReader? = null
    private var partialWakeLock: PowerManager.WakeLock? = null

    private var prevSample: ByteArray? = null
    private var lastAnalyzeMs = 0L
    private var lastTriggerMs = 0L
    private var warmupFrames = 0

    @Volatile
    var sensitivity: String = "medium"

    @Volatile
    private var running = false

    fun isRunning(): Boolean = running

    @SuppressLint("MissingPermission")
    fun start() {
        if (running) return
        if (ContextCompat.checkSelfPermission(appCtx, Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            Log.w(TAG, "CAMERA permission not granted — cannot start motion detection")
            return
        }
        val camMgr = appCtx.getSystemService(Context.CAMERA_SERVICE) as? CameraManager ?: return
        val cameraId = findFrontCameraId(camMgr) ?: return
        val size = pickSmallestYuvSize(camMgr, cameraId)

        running = true
        prevSample = null
        warmupFrames = 0

        // Keep CPU awake enough for Camera2 frames while screen is off
        try {
            val pm = appCtx.getSystemService(Context.POWER_SERVICE) as PowerManager
            partialWakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "clere:motion").apply {
                setReferenceCounted(false)
                acquire(12 * 60 * 60 * 1000L)
            }
        } catch (_: Exception) {
        }

        val ht = HandlerThread("clere-motion").apply { start() }
        thread = ht
        val h = Handler(ht.looper)
        handler = h

        val reader = ImageReader.newInstance(size.width, size.height, ImageFormat.YUV_420_888, 2)
        reader.setOnImageAvailableListener({ ir ->
            val img = try {
                ir.acquireLatestImage()
            } catch (_: Exception) {
                null
            } ?: return@setOnImageAvailableListener
            try {
                val now = SystemClock.elapsedRealtime()
                if (now - lastAnalyzeMs >= 450L) {
                    lastAnalyzeMs = now
                    analyzeLuma(img.planes[0].buffer, now)
                }
            } finally {
                img.close()
            }
        }, h)
        imageReader = reader

        try {
            camMgr.openCamera(cameraId, object : CameraDevice.StateCallback() {
                override fun onOpened(camera: CameraDevice) {
                    if (!running) {
                        camera.close()
                        return
                    }
                    cameraDevice = camera
                    startCaptureSession(camera, reader, h)
                }

                override fun onDisconnected(camera: CameraDevice) {
                    camera.close()
                    stop()
                }

                override fun onError(camera: CameraDevice, error: Int) {
                    Log.w(TAG, "Camera error=$error")
                    camera.close()
                    stop()
                }
            }, h)
            Log.i(TAG, "MotionDetector started camera=$cameraId size=${size.width}x${size.height} sensitivity=$sensitivity")
        } catch (exc: Exception) {
            Log.w(TAG, "Failed to open front camera for motion detection", exc)
            stop()
        }
    }

    @Suppress("DEPRECATION")
    private fun startCaptureSession(camera: CameraDevice, reader: ImageReader, h: Handler) {
        try {
            val surface = reader.surface
            val reqBuilder = camera.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW).apply {
                addTarget(surface)
                set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_OFF)
                set(CaptureRequest.CONTROL_AE_MODE, CaptureRequest.CONTROL_AE_MODE_ON)
            }
            camera.createCaptureSession(
                listOf(surface),
                object : CameraCaptureSession.StateCallback() {
                    override fun onConfigured(session: CameraCaptureSession) {
                        if (!running) {
                            session.close()
                            return
                        }
                        captureSession = session
                        try {
                            session.setRepeatingRequest(reqBuilder.build(), null, h)
                        } catch (exc: Exception) {
                            Log.w(TAG, "Failed starting motion preview request", exc)
                        }
                    }

                    override fun onConfigureFailed(session: CameraCaptureSession) {
                        Log.w(TAG, "Motion capture session configure failed")
                    }
                },
                h
            )
        } catch (exc: Exception) {
            Log.w(TAG, "startCaptureSession failed", exc)
        }
    }

    private fun analyzeLuma(buf: java.nio.ByteBuffer, nowMs: Long) {
        val len = buf.remaining()
        if (len <= 0) return
        // Skip first 2 frames while auto-exposure settles after camera open
        if (warmupFrames < 2) {
            warmupFrames++
            return
        }
        val targetSamples = 1200
        val stride = (len / targetSamples).coerceAtLeast(8)
        val sampleLen = len / stride
        if (sampleLen < 32) return

        val sample = ByteArray(sampleLen)
        var idx = 0
        var pos = 0
        while (idx < sampleLen && pos < len) {
            sample[idx] = buf.get(pos)
            idx++
            pos += stride
        }

        val prev = prevSample
        prevSample = sample
        if (prev == null || prev.size != sample.size) return

        val (deltaThresh, ratioThresh) = when (sensitivity.lowercase()) {
            "high" -> 16 to 0.025
            "low" -> 30 to 0.09
            else -> 22 to 0.05
        }

        var changed = 0
        for (i in sample.indices) {
            val a = sample[i].toInt() and 0xFF
            val b = prev[i].toInt() and 0xFF
            if (abs(a - b) > deltaThresh) changed++
        }
        val ratio = changed.toDouble() / sample.size.toDouble()
        if (ratio >= ratioThresh && (nowMs - lastTriggerMs) >= 2500L) {
            lastTriggerMs = nowMs
            onMotion(ratio)
        }
    }

    fun stop() {
        val wasRunning = running
        running = false
        try {
            captureSession?.close()
        } catch (_: Exception) {
        }
        captureSession = null
        try {
            cameraDevice?.close()
        } catch (_: Exception) {
        }
        cameraDevice = null
        try {
            imageReader?.close()
        } catch (_: Exception) {
        }
        imageReader = null
        try {
            thread?.quitSafely()
        } catch (_: Exception) {
        }
        thread = null
        handler = null
        prevSample = null
        try {
            partialWakeLock?.let { if (it.isHeld) it.release() }
        } catch (_: Exception) {
        }
        partialWakeLock = null
        if (wasRunning) {
            Log.i(TAG, "MotionDetector stopped (camera off)")
        }
    }

    private fun pickSmallestYuvSize(camMgr: CameraManager, cameraId: String): Size {
        return try {
            val chars = camMgr.getCameraCharacteristics(cameraId)
            val map = chars.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)
            val sizes = map?.getOutputSizes(ImageFormat.YUV_420_888)
            sizes?.filter { it.width >= 160 && it.height >= 120 }
                ?.minByOrNull { it.width * it.height }
                ?: sizes?.minByOrNull { it.width * it.height }
                ?: Size(320, 240)
        } catch (_: Exception) {
            Size(320, 240)
        }
    }

    private fun findFrontCameraId(camMgr: CameraManager): String? {
        return try {
            val ids = camMgr.cameraIdList
            ids.firstOrNull { id ->
                camMgr.getCameraCharacteristics(id)
                    .get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_FRONT
            } ?: ids.firstOrNull()
        } catch (_: Exception) {
            null
        }
    }

    companion object {
        private const val TAG = "ClereMotion"
    }
}
