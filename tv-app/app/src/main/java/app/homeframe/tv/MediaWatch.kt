package app.homeframe.tv

import android.content.ComponentName
import android.content.Context
import android.media.session.MediaSessionManager
import android.media.session.PlaybackState
import android.service.notification.NotificationListenerService

/**
 * Exists only so the app may read other apps' media sessions (enabled over adb with
 * `cmd notification allow_listener`): used to confirm a Plex link actually started playing.
 */
class MediaWatch : NotificationListenerService()

object Sessions {
    /** Playback state of [pkg]'s media session, or null if it has none / we lack access. */
    fun state(ctx: Context, pkg: String): Int? = runCatching {
        val msm = ctx.getSystemService(Context.MEDIA_SESSION_SERVICE) as MediaSessionManager
        msm.getActiveSessions(ComponentName(ctx, MediaWatch::class.java))
            .firstOrNull { it.packageName == pkg }?.playbackState?.state
    }.getOrNull()

    /** Title of what [pkg]'s session is playing (Plex: the episode title for episodes). */
    fun title(ctx: Context, pkg: String): String? = runCatching {
        val msm = ctx.getSystemService(Context.MEDIA_SESSION_SERVICE) as MediaSessionManager
        msm.getActiveSessions(ComponentName(ctx, MediaWatch::class.java))
            .firstOrNull { it.packageName == pkg }?.metadata?.description?.title?.toString()
    }.getOrNull()

    /** (state, lastPositionUpdateTime) of [pkg]'s session: tells a fresh error from a stale one. */
    fun snapshot(ctx: Context, pkg: String): Pair<Int?, Long> = runCatching {
        val msm = ctx.getSystemService(Context.MEDIA_SESSION_SERVICE) as MediaSessionManager
        val ps = msm.getActiveSessions(ComponentName(ctx, MediaWatch::class.java)).firstOrNull { it.packageName == pkg }?.playbackState
        (ps?.state) to (ps?.lastPositionUpdateTime ?: 0L)
    }.getOrDefault(null to 0L)

    fun canRead(ctx: Context) = runCatching {
        (ctx.getSystemService(Context.MEDIA_SESSION_SERVICE) as MediaSessionManager)
            .getActiveSessions(ComponentName(ctx, MediaWatch::class.java)); true
    }.getOrDefault(false)

    fun started(s: Int?) = s == PlaybackState.STATE_PLAYING || s == PlaybackState.STATE_BUFFERING ||
        s == PlaybackState.STATE_CONNECTING || s == PlaybackState.STATE_PAUSED
}
