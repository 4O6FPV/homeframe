package app.homeframe.tv

import android.content.Context
import android.util.Log
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.util.concurrent.TimeUnit

/**
 * Music mode on this TV (docs/MUSIC-MODE.md): the house's session as the server pushes it,
 * the server's /api/music/mode calls with this TV's token, and the screen opening and closing
 * when the server says so. The TV makes no sound of its own: a room with a speaker plays on
 * the speaker, and a room whose sound is this TV is cast to by Music Assistant (the Cast
 * receiver plays it; Homeframe takes the screen back over it, [onForeground]).
 */
object MusicMode {
    private const val TAG = "MusicMode"
    private const val SCREEN = "music_mode"

    /** The session as last pushed (null: none heard of yet). */
    val session = MutableStateFlow<MusicSession?>(null)
    /** The music mode screen is up on this TV (set by the screen itself). */
    val screenShowing = MutableStateFlow(false)
    /** Somebody pressed Back on it: a Cast takeover brings back Home, not the music screen. */
    @Volatile var dismissed = false
    /** A volume key's level until the server's push catches up (repeated presses add up). */
    @Volatile private var pendingVolume: Int? = null
    @Volatile private var pendingAt = 0L

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val http = OkHttpClient.Builder().callTimeout(8, TimeUnit.SECONDS).addInterceptor(DemoNet).build()

    fun tvId() = Repo.bundle.value.tv.id
    fun active() = session.value?.active == true
    fun inSession() = MusicModeLogic.inSession(session.value, tvId())
    fun routesVolume() = MusicModeLogic.routesVolume(session.value, tvId(), access())
    /** The music this TV may use (#106): a Guest TV's keys and screens leave the music alone. */
    fun access(): MusicAccess = Repo.bundle.value.access
    /** The media keys are the session's (this room in it, and this TV may run it). */
    fun controlsSession() = MusicModeLogic.controlsSession(session.value, tvId(), access())

    /** A test build's pretend session is up: calls change it here and the server's pushes wait (MusicModeFake). */
    @Volatile var fake = false
        private set

    /** [show]: open the screen with a new activity intent; false when the caller (HomeActivity's own
     *  intent) shows it itself. A second intent from here could land after a quick Back on a busy
     *  box and bring music mode back (1 in 50 Back presses on the garage, 2026-11-28). */
    fun startFake(ctx: Context, on: Boolean, show: Boolean = true) {
        if (!BuildConfig.MUSIC_FAKE) return
        fake = on
        if (on) {
            session.value = MusicModeFake.session(tvId(), System.currentTimeMillis())
            dismissed = false
            if (show) open(ctx)
        } else { session.value = null; refresh() }
    }

    /** A test build's pretend session: the followed person walks into this TV's room (MusicModeFake.walkIn). */
    fun fakeWalkIn() {
        if (!BuildConfig.MUSIC_FAKE || !fake) return
        session.value?.let { apply(MusicModeFake.walkIn(it, tvId(), System.currentTimeMillis())) }
    }

    /** The server's clock as this box can tell it (the progress line draws on it). */
    val clock = MusicClock()

    fun apply(s: MusicSession) {
        val now = System.currentTimeMillis()
        clock.observe(s.now, now)
        val before = session.value
        // a push sent before our mute reached the server must not undo it on screen (or for the next press)
        session.value = MusicModeLogic.withPendingMutes(s, mutePending, now)
        MusicModeLogic.followArrival(before, s, tvId())?.let { followedHere(it, s) }
        if (!s.active) { dismissed = false; pendingVolume = null; roomPending.clear(); mutePending.clear() }
    }

    /**
     * The music followed [name] into this TV's room: a short music chip says so and what is
     * playing, as a wall's dock appears when its room's speaker starts. Nothing is woken or
     * opened (following never turns a TV on), and nothing pops over a film playing in another app.
     */
    private fun followedHere(name: String, s: MusicSession) {
        val ctx = runCatching { Repo.appContext }.getOrNull() ?: return
        val film = runCatching { MediaControl.playing(ctx) }.getOrNull()
        if (film != null && film.packageName !in MusicModeLogic.CAST_RECEIVERS) return
        Repo.command(Command("", "show_alert", mapOf("key" to "music-follow-here", "kind" to "music", "seconds" to 6,
            "title" to ctx.getString(R.string.music_follow_here, name), "message" to MusicModeLogic.arrivalSong(s))))
    }

    /** Mutes this TV asked for, by room id ("" = every room), and when: they win over pushes for
     *  [MusicModeLogic.MUTE_PENDING_MS]. Two quick presses of the mute key both sent "unmute": the
     *  second toggled from a pushed copy still stale 1.6 s later (bedroom, 2026-11-27). */
    private val mutePending = java.util.concurrent.ConcurrentHashMap<String, Pair<Boolean, Long>>()

    /** From the socket (HubClient): true when it was one of ours. */
    fun onMessage(ctx: Context, obj: JsonObject): Boolean {
        when (val d = MusicModeLogic.directive(obj) ?: return false) {
            is MusicDirective.State -> if (!fake) apply(d.session)
            MusicDirective.Open -> if (!fake) main { open(ctx) }
            is MusicDirective.Close -> if (!fake) main { close(ctx, d.restore) }
        }
        return true
    }

    /** Wake the TV and bring Homeframe forward on the music mode screen. */
    fun open(ctx: Context) {
        dismissed = false
        refresh()
        runCatching { ctx.startActivity(HomeActivity.open(ctx, SCREEN)) }.onFailure { Log.w(TAG, "open: ${it.message}") }
    }

    /**
     * The room left or the session ended: off the screen. "off" puts the TV back to sleep the
     * way the app already does (the server's `tv_off`, an ADB KEYCODE_SLEEP, harmless if the
     * server has already done it); "home" goes back to the home screen.
     */
    fun close(ctx: Context, restore: String) {
        dismissed = false
        if (screenShowing.value) Repo.command(Command("", "music_mode_leave", emptyMap()))
        if (restore == "off") {
            val awake = (ctx.getSystemService(Context.POWER_SERVICE) as android.os.PowerManager).isInteractive
            if (awake) TvActions.run("button", mapOf("action" to "tv_off"))
        }
    }

    /**
     * Every look at the app in front (TvActivity, every 1.5 s): the Cast receiver took the
     * screen in a room whose sound is this TV; put Homeframe back (the cast keeps playing).
     */
    private var before = ""
    private var lastSeen = ""
    private val reclaims = ArrayDeque<Long>()
    fun onForeground(ctx: Context, app: String) {
        if (app.isEmpty()) return
        if (app != lastSeen) { if (lastSeen !in MusicModeLogic.CAST_RECEIVERS) before = lastSeen; lastSeen = app }
        val now = System.currentTimeMillis()
        val awake = (ctx.getSystemService(Context.POWER_SERVICE) as android.os.PowerManager).isInteractive
        // Only an app somebody opens from a home screen counts as "they chose something
        // else": the screensaver, System UI or a setup screen in front while the server
        // woke the TV must not stop the music screen coming back (garage, 2026-11-26).
        val chosen = if (app in MusicModeLogic.CAST_RECEIVERS && before.isNotEmpty() && before != ctx.packageName &&
            runCatching { Apps.list(ctx).none { it.pkg == before } }.getOrDefault(false)) "" else before
        if (!MusicModeLogic.shouldReclaim(session.value, tvId(), app, chosen, ctx.packageName, awake, reclaims.toList(), now)) return
        reclaims.addLast(now); while (reclaims.size > 10) reclaims.removeFirst()
        Log.i(TAG, "the Cast receiver took the screen; Homeframe back in front")
        HubService.instance?.hub?.event("music_mode_reclaim", app)
        main { runCatching { ctx.startActivity(HomeActivity.open(ctx, if (dismissed) null else SCREEN)) } }
    }

    // --- the server's API ----------------------------------------------------------------

    /** GET the session (on connect, on opening the screen). */
    fun refresh() = scope.launch {
        if (fake) return@launch
        val body = call("GET", "", null) ?: return@launch
        MusicModeLogic.parse(runCatching { json.parseToJsonElement(body) }.getOrNull())?.let { apply(it) }
    }

    fun transport(action: String, position: Double? = null) = post("/transport", MusicModeLogic.transportBody(action, position))
    fun play(uri: String, enqueue: String) = post("/play", MusicModeLogic.playBody(uri, enqueue))
    fun toggleRoom(room: MusicRoom) = post("/rooms", MusicModeLogic.roomsBody(room))
    fun shuffle(on: Boolean) = post("/mode", MusicModeLogic.shuffleBody(on))
    fun repeat(r: String) = post("/mode", MusicModeLogic.repeatBody(r))
    fun end() = post("/end", JsonObject(emptyMap()))
    /** Start music mode (or add rooms to the one on): [room] alone, or everywhere when null; what is playing carries on. */
    fun start(room: String?) = post("/start", MusicModeLogic.startBody(room))
    fun mute(muted: Boolean, room: String? = null): kotlinx.coroutines.Job {
        val now = System.currentTimeMillis()
        if (room == null) mutePending.clear()
        mutePending[room ?: ""] = muted to now
        session.value?.let { session.value = MusicModeLogic.withPendingMutes(it, mutePending, now) }   // shown at once
        return post("/mute", MusicModeLogic.muteBody(muted, room))
    }
    fun queue(action: String, itemId: String? = null, to: Int? = null) = post("/queue", MusicModeLogic.queueBody(action, itemId, to))
    /** Follow [person] from room to room (on), or stop following (off): docs/help/music-follow.md. */
    fun setFollow(on: Boolean, person: String? = null) = post("/follow", MusicModeLogic.followBody(on, person))
    /** Play again after following paused for someone who left. */
    fun resumeFollow() = post("/follow/resume", JsonObject(emptyMap()))

    /** One step of the global volume (a volume key, or Left/Right on the adjusting volume control); the level it asked for. */
    fun stepVolume(up: Boolean): Int? {
        val s = session.value?.takeIf { it.active } ?: return null
        val now = System.currentTimeMillis()
        val base = pendingVolume?.takeIf { now - pendingAt < 2_000 } ?: s.volume
        val next = MusicModeLogic.stepVolume(base, up)
        pendingVolume = next; pendingAt = now
        session.value = s.copy(volume = next)            // shown at once; the push confirms it
        post("/volume", MusicModeLogic.volumeBody(next))
        return next
    }

    private val roomPending = HashMap<String, Pair<Int, Long>>()
    @Volatile private var keyStepAt = 0L

    @Volatile private var wholeStepAt = 0L

    /** A remote CHANNEL / PAGE key: the whole session's level one step (every room keeps its
     *  balance), held keys no faster than KEY_REPEAT_MS. The level, or null when not in the session. */
    fun wholeHomeKey(up: Boolean, repeatCount: Int): Int? {
        if (!routesVolume()) return null
        val now = System.currentTimeMillis()
        if (!MusicModeLogic.keyStepDue(repeatCount, now, wholeStepAt)) return session.value?.volume
        wholeStepAt = now
        return stepVolume(up)
    }

    /**
     * A remote VOLUME key (the key service, or the music mode screen when that isn't bound):
     * this TV's room's speaker one step, never other rooms. Returns the step taken, or null when
     * the key isn't music mode's (the caller leaves it to the TV). [repeatCount] > 0 is a held key.
     */
    fun volumeKey(up: Boolean, repeatCount: Int): MusicModeLogic.VolumeKeyStep? {
        val s = session.value
        val now = System.currentTimeMillis()
        val mine = MusicModeLogic.myRoom(s, tvId())
        val pending = mine?.let { roomPending[it.id] }?.takeIf { now - it.second < 2_000 }?.first
        val step = MusicModeLogic.volumeKey(s, tvId(), up, pending) ?: return null
        if (!MusicModeLogic.keyStepDue(repeatCount, now, keyStepAt)) return step.copy(level = pending ?: step.level)
        keyStepAt = now
        roomPending[step.room.id] = step.level to now
        session.value = s!!.copy(rooms = s.rooms.map { if (it.id == step.room.id) it.copy(volume = step.level) else it })
        post("/volume", MusicModeLogic.volumeBody(step.level, step.room.id))
        if (step.unmute) mute(false, step.room.id)
        return step
    }

    /** One step of one room's volume (its control in the Rooms panel, adjusting). */
    fun stepRoomVolume(roomId: String, up: Boolean): Int? {
        val s = session.value?.takeIf { it.active } ?: return null
        val room = s.rooms.firstOrNull { it.id == roomId } ?: return null
        val now = System.currentTimeMillis()
        val base = roomPending[roomId]?.takeIf { now - it.second < 2_000 }?.first ?: room.volume ?: 0
        val next = MusicModeLogic.stepVolume(base, up)
        roomPending[roomId] = next to now
        session.value = s.copy(rooms = s.rooms.map { if (it.id == roomId) it.copy(volume = next) else it })
        post("/volume", MusicModeLogic.volumeBody(next, roomId))
        return next
    }

    private fun post(path: String, body: JsonObject) = scope.launch {
        // a guest's TV only adds songs (#106): nothing else is sent (the server would refuse it)
        if (path != "/play" && !access().full) { Log.i(TAG, "$path: not this TV's to change"); return@launch }
        if (fake) {
            session.value?.let { apply(MusicModeFake.apply(it, path, body, System.currentTimeMillis())) }
            if (session.value?.active != true) { fake = false; main { Repo.command(Command("", "music_mode_leave", emptyMap())) } }
            return@launch
        }
        val reply = call("POST", path, body.toString()) ?: return@launch
        MusicModeLogic.replySession(reply)?.let { apply(it) }
        // a guest's add: where the song is in line ("Added · 3rd in line", as the walls say it)
        if (path == "/play" && access().canAdd) Repo.command(Command("", "show_alert", mapOf("key" to "music-mode-added",
            "kind" to "music", "seconds" to 4, "title" to MusicModeLogic.addedWords(reply))))
    }

    /** The reply's body, or null (said on screen when the server refused). */
    private suspend fun call(method: String, path: String, body: String?): String? = withContext(Dispatchers.IO) {
        if (Prefs.hubUrl.isEmpty()) return@withContext null
        runCatching {
            val req = Request.Builder().url(Prefs.hubUrl + "/api/music/mode" + path).header("x-device-token", Prefs.tvToken)
                .apply { if (method == "POST") post((body ?: "{}").toRequestBody("application/json".toMediaType())) }.build()
            val seconds = MusicModeLogic.timeoutSeconds(path)
            val client = if (seconds == 8L) http else http.newBuilder().callTimeout(seconds, TimeUnit.SECONDS).build()
            client.newCall(req).execute().use { r ->
                val text = r.body?.string()
                if (r.isSuccessful) text else {
                    Log.w(TAG, "$method $path: ${r.code}")
                    if (method == "POST") failed(MusicModeLogic.errorText(text))
                    null
                }
            }
        }.getOrElse { Log.w(TAG, "$method $path: ${it.message}"); if (method == "POST") failed("The server isn't answering"); null }
    }

    private fun failed(msg: String) = Repo.command(Command("", "show_alert", mapOf("key" to "music-mode-failed", "kind" to "info",
        "seconds" to 6, "title" to "Music mode", "message" to msg)))

    private fun main(block: () -> Unit) { android.os.Handler(android.os.Looper.getMainLooper()).post(block) }
}
