package app.homeframe.tv

import android.content.Context
import android.media.MediaMetadata
import android.media.session.MediaSession
import android.media.session.PlaybackState
import android.util.Log
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch

/*
 * What Homeframe tells Android it is playing (#107).
 *
 * Home Assistant's Android TV (ADB) integration reads the TV's state from the media session of
 * the app in front (`dumpsys media_session`, the first `state=PlaybackState` after that app's
 * name). Homeframe used to hold no session at all, so with its home screen or photos in front
 * the integration fell back to the LAST player event in `dumpsys audio`, from any app on the
 * box (a click sound, a background app's player, a camera's sound), and the TV flipped between
 * playing and paused every few minutes in an empty house (living room, 2026-12-02 18:33: the
 * arrival lights stayed off). It also falls back when the session's state is NONE (0).
 *
 * So Homeframe always holds one session, and it says exactly what plays:
 *  - PLAYING, active: only media the person chose: music mode (this room in it, or its screen
 *    up) while it plays, or a camera with its sound on;
 *  - PAUSED: music mode's screen up with the music paused (not active: it holds no keys);
 *  - STOPPED, not active: everything else (home, photos, the morning and night screens).
 *    STOPPED (1), not NONE (0): the integration reads 1 as idle and 0 as "ask the audio log".
 * An inactive session gets no media keys and is not the "now playing" one; the activity's own
 * key handling (music mode, HomeActivity) is unchanged.
 */

/** The plain part (unit-tested): what the session says for what is on. */
object OwnPlaybackLogic {
    // android.media.session.PlaybackState's values, so this needs no Android
    const val STATE_STOPPED = 1
    const val STATE_PAUSED = 2
    const val STATE_PLAYING = 3

    data class Report(val state: Int, val active: Boolean, val reason: String = "")

    val IDLE = Report(STATE_STOPPED, active = false)

    /**
     * [music]: music mode's session; [musicScreen]: its screen is up on this TV; [cameraSound]:
     * a camera is playing with its sound on (full screen unmuted, or the picture-in-picture).
     */
    fun report(music: MusicSession?, tvId: String, musicScreen: Boolean, cameraSound: Boolean): Report {
        if (cameraSound) return Report(STATE_PLAYING, active = true, reason = "camera")
        if (music?.active != true || !(musicScreen || MusicModeLogic.inSession(music, tvId))) return IDLE
        return when (music.now_playing?.state) {
            "playing" -> Report(STATE_PLAYING, active = true, reason = "music")
            "paused" -> if (musicScreen) Report(STATE_PAUSED, active = false, reason = "music") else IDLE
            else -> IDLE
        }
    }

    /** The words a session shows for music: title, artist, album (empty when not music). */
    fun metadata(report: Report, music: MusicSession?): Triple<String, String, String> {
        val np = music?.now_playing
        return if (report.reason != "music" || np == null) Triple("", "", "") else Triple(np.title, np.artist, np.album)
    }
}

/** The one media session (see above), kept in step with music mode and the cameras. */
object OwnSession {
    private const val TAG = "OwnSession"
    private var session: MediaSession? = null
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    /** Cameras playing with their sound on right now (CameraStream's sound player). */
    val cameraSounds = MutableStateFlow(0)

    /** What it says now (for logs and tests on a box). */
    @Volatile var current: OwnPlaybackLogic.Report = OwnPlaybackLogic.IDLE
        private set

    fun start(ctx: Context) {
        if (session != null) return
        val s = runCatching { MediaSession(ctx.applicationContext, "homeframe") }
            .onFailure { Log.w(TAG, "no media session: ${it.message}") }.getOrNull() ?: return
        s.setCallback(object : MediaSession.Callback() {
            // Only while it is music mode's and this TV may run it: then a key that reached the
            // session (not the screen) does what the screen's would.
            private fun music(action: String) { if (current.reason == "music" && MusicMode.controlsSession()) MusicMode.transport(action) }
            override fun onPlay() = music("play")
            override fun onPause() = music("pause")
            override fun onSkipToNext() = music("next")
            override fun onSkipToPrevious() = music("previous")
        })
        session = s
        apply(OwnPlaybackLogic.IDLE, null)
        scope.launch {
            combine(MusicMode.session, MusicMode.screenShowing, cameraSounds, Repo.bundle.map { it.tv.id }) { m, screen, cams, tv ->
                OwnPlaybackLogic.report(m, tv, screen, cams > 0) to m
            }.distinctUntilChanged { a, b ->
                a.first == b.first && OwnPlaybackLogic.metadata(a.first, a.second) == OwnPlaybackLogic.metadata(b.first, b.second)
            }.collect { (r, m) -> apply(r, m) }
        }
    }

    private fun apply(r: OwnPlaybackLogic.Report, music: MusicSession?) {
        val s = session ?: return
        val actions = if (r.reason == "music" && MusicMode.access().full)
            PlaybackState.ACTION_PLAY or PlaybackState.ACTION_PAUSE or PlaybackState.ACTION_PLAY_PAUSE or
                PlaybackState.ACTION_SKIP_TO_NEXT or PlaybackState.ACTION_SKIP_TO_PREVIOUS
        else 0L
        runCatching {
            s.setPlaybackState(PlaybackState.Builder().setActions(actions)
                .setState(r.state, PlaybackState.PLAYBACK_POSITION_UNKNOWN, if (r.state == PlaybackState.STATE_PLAYING) 1f else 0f).build())
            val (title, artist, album) = OwnPlaybackLogic.metadata(r, music)
            s.setMetadata(if (title.isEmpty() && r.reason != "camera") null else MediaMetadata.Builder()
                .putString(MediaMetadata.METADATA_KEY_TITLE, if (r.reason == "camera") "Camera" else title)
                .putString(MediaMetadata.METADATA_KEY_ARTIST, artist)
                .putString(MediaMetadata.METADATA_KEY_ALBUM, album).build())
            s.isActive = r.active
        }.onFailure { Log.w(TAG, "update: ${it.message}") }
        if (r != current) Log.i(TAG, "state ${r.state} active ${r.active} ${r.reason.ifEmpty { "idle" }}")
        current = r
    }
}
