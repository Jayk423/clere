package com.clere.kiosk.nativeui

import android.view.LayoutInflater
import android.graphics.BitmapFactory
import android.net.Uri
import android.util.Base64
import android.util.Log
import androidx.annotation.OptIn
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.ColorFilter
import androidx.compose.ui.graphics.ColorMatrix
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import androidx.media3.common.MediaItem
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.ui.AspectRatioFrameLayout
import androidx.media3.ui.PlayerView
import com.clere.kiosk.R
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.Request
import java.io.File

@OptIn(UnstableApi::class)
@Composable
fun PageBackgroundLayer(
    bg: PageBg,
    palette: ClerePalette,
    isActivePage: Boolean,
    repo: BundleRepository,
    modifier: Modifier = Modifier,
) {
    Box(
        modifier = modifier
            .fillMaxSize()
            .background(Brush.verticalGradient(listOf(palette.bgTop, palette.bgBottom)))
    ) {
        if (bg.kind == "video" && bg.videoId.isNotBlank() && bg.videoPath.isNotBlank()) {
            ExoVideoWallpaper(
                videoId = bg.videoId,
                videoUrl = repo.resolveServerUrl(bg.videoPath),
                opacity = bg.opacity,
                isActive = isActivePage,
                repo = repo,
            )
        } else if (bg.imageDataUri.isNotBlank()) {
            DataUriBackgroundImage(
                dataUri = bg.imageDataUri,
                opacity = bg.opacity,
                brightness = bg.brightness,
                fit = bg.fit,
            )
        }
    }
}

@OptIn(UnstableApi::class)
@Composable
private fun ExoVideoWallpaper(
    videoId: String,
    videoUrl: String,
    opacity: Float,
    isActive: Boolean,
    repo: BundleRepository,
) {
    val context = LocalContext.current
    var localVideoFile by remember(videoId) { mutableStateOf<File?>(null) }

    // Download & disk-cache video once via pinned OkHttpClient so ExoPlayer plays offline with zero TLS quirks
    LaunchedEffect(videoId, videoUrl) {
        val dir = File(context.cacheDir, "clere_videos").apply { mkdirs() }
        val target = File(dir, "$videoId.mp4")
        if (target.isFile && target.length() > 1024L) {
            localVideoFile = target
            return@LaunchedEffect
        }
        withContext(Dispatchers.IO) {
            try {
                val req = Request.Builder().url(videoUrl).get().build()
                repo.getOkHttpClient().newCall(req).execute().use { resp ->
                    if (resp.isSuccessful) {
                        val tmp = File(dir, "$videoId.mp4.tmp")
                        resp.body?.byteStream()?.use { input ->
                            tmp.outputStream().use { out -> input.copyTo(out) }
                        }
                        if (tmp.length() > 1024L) {
                            tmp.renameTo(target)
                            localVideoFile = target
                        }
                    }
                }
            } catch (e: Exception) {
                Log.w("ExoVideoWallpaper", "Video cache download failed: ${e.message}")
            }
        }
    }

    val file = localVideoFile ?: return
    val exoPlayer = remember(file.absolutePath) {
        ExoPlayer.Builder(context).build().apply {
            repeatMode = Player.REPEAT_MODE_ALL
            volume = 0f
            setMediaItem(MediaItem.fromUri(Uri.fromFile(file)))
            prepare()
        }
    }

    LaunchedEffect(exoPlayer, isActive) {
        exoPlayer.playWhenReady = isActive
    }

    DisposableEffect(exoPlayer) {
        onDispose {
            exoPlayer.release()
        }
    }

    AndroidView(
        factory = { ctx ->
            (LayoutInflater.from(ctx).inflate(R.layout.exo_texture_player, null) as PlayerView).apply {
                useController = false
                resizeMode = AspectRatioFrameLayout.RESIZE_MODE_ZOOM
                player = exoPlayer
            }
        },
        update = { view ->
            if (view.player !== exoPlayer) view.player = exoPlayer
        },
        modifier = Modifier
            .fillMaxSize()
            .alpha(opacity.coerceIn(0.05f, 1.0f)),
    )
}

@Composable
private fun DataUriBackgroundImage(
    dataUri: String,
    opacity: Float,
    brightness: Float,
    fit: String,
) {
    val bmp = remember(dataUri) { decodeDataUriBitmap(dataUri) } ?: return
    val cm = remember(brightness) {
        ColorMatrix().apply {
            setToScale(brightness, brightness, brightness, 1f)
        }
    }
    Image(
        bitmap = bmp.asImageBitmap(),
        contentDescription = null,
        contentScale = if (fit == "contain") ContentScale.Fit else ContentScale.Crop,
        colorFilter = ColorFilter.colorMatrix(cm),
        modifier = Modifier
            .fillMaxSize()
            .alpha(opacity.coerceIn(0.05f, 1.0f)),
    )
}

fun decodeDataUriBitmap(dataUri: String): android.graphics.Bitmap? {
    val idx = dataUri.indexOf("base64,")
    if (idx < 0) return null
    return try {
        val b64 = dataUri.substring(idx + 7)
        val bytes = Base64.decode(b64, Base64.DEFAULT)
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
    } catch (_: Exception) {
        null
    }
}
