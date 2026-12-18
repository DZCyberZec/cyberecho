package it.cyberzec.cybertick.ui

import android.view.LayoutInflater
import androidx.annotation.OptIn
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.viewinterop.AndroidView
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.ui.PlayerView
import it.cyberzec.cybertick.App
import it.cyberzec.cybertick.R
import it.cyberzec.cybertick.RecipeVideo

/**
 * The recipe's video (mp4 or hls; never YouTube) from [startMs]; the position goes back through [onPosition] when it
 * leaves. Media3 in a TextureView PlayerView: controls hide after 3 s, ±10 s buttons, volume .2 while the assistant talks, released when the composable leaves.
 * A relative url is the recipe server's own and gets its base and Bearer token.
 */
@OptIn(UnstableApi::class)
@Composable
fun RecipePlayer(app: App, video: RecipeVideo, startMs: Long, modifier: Modifier = Modifier, onPosition: (Long) -> Unit) {
    val ctx = LocalContext.current
    val player = remember(video) {
        val relative = !video.url.startsWith("http://") && !video.url.startsWith("https://")
        val http = DefaultHttpDataSource.Factory().setUserAgent("CyberTick")
        if (relative) http.setDefaultRequestProperties(mapOf("Authorization" to "Bearer ${app.hub.token}"))
        val url = if (relative) app.hub.server.trimEnd('/') + "/" + video.url.trimStart('/') else video.url
        ExoPlayer.Builder(ctx).setMediaSourceFactory(DefaultMediaSourceFactory(http))
            .setSeekBackIncrementMs(10_000).setSeekForwardIncrementMs(10_000).build().apply {
                setMediaItem(MediaItem.Builder().setUri(url).setMimeType(if (video.kind == "hls") MimeTypes.APPLICATION_M3U8 else MimeTypes.VIDEO_MP4).build(), startMs)
                prepare()
                playWhenReady = true
            }
    }
    DisposableEffect(player) { onDispose { onPosition(player.currentPosition); player.release() } }
    val busy by app.voice.busy.collectAsState()
    LaunchedEffect(busy) { player.volume = if (busy) 0.2f else 1f }
    AndroidView(
        factory = { c -> (LayoutInflater.from(c).inflate(R.layout.recipe_player, null) as PlayerView).also { it.player = player } },
        modifier = modifier,
    )
}
