package app.homeframe.tv

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray

/*
 * Music mode (docs/MUSIC-MODE.md): one session for the house, kept by the server. This file
 * is the plain part: the session's shape, what the TV shows from it, what it sends back, and
 * when it takes the screen back from the Cast receiver. No Android in here (unit-tested).
 */

@Serializable data class MusicRoom(
    val id: String = "", val name: String = "",
    @SerialName("in") val inSession: Boolean = false,
    val available: Boolean = true, val audio: String = "speaker", val tv: String? = null,
    val volume: Int? = null, val muted: Boolean = false,
)

@Serializable data class MusicNowPlaying(
    val state: String = "idle", val uri: String = "", val title: String = "", val artist: String = "",
    val album: String = "", val image: String? = null,
    val duration: Double = 0.0, val position: Double = 0.0, val position_at: Double = 0.0,
)

@Serializable data class MusicQueueItem(
    val id: String = "", val uri: String = "", val title: String = "", val artist: String = "", val album: String = "",
    val image: String? = null, val duration: Double = 0.0,
)

/**
 * What this TV may use (the walls' `access`, #67), from its config. The music (#106): [music] is
 * "full", "queue" (a guest: see what plays and the queue, add songs, nothing else) or "none";
 * [play_next] is "queue"'s one option. What it may switch (#66): [profile] (null: Adult, as
 * before), [doors] "status" (locks, the alarm and the garage as status only) or "full",
 * [blocked] (the things in its config and its room the profile may never switch), [ask] (the
 * words a refusal uses) and [ended]. The server refuses the rest whatever is drawn: this is so
 * the TV doesn't draw what it may not do. An older hub sends only the music: everything is drawn.
 */
@Serializable data class MusicAccess(
    val music: String = "full", val play_next: Boolean = true,
    val profile: String? = null, val doors: String = "full", val blocked: List<String> = emptyList(),
    val ask: String = "", val ended: Boolean = false,
    /** May read the house's lists (#241): the home screen's Lists button and page. */
    val lists: Boolean = true,
    /** Live temporary grants to this TV (#126, #150), for the time left (GrantLogic.kt); empty: none. */
    val granted: List<AccessGrant> = emptyList(),
) {
    /** An unknown level (a newer hub) is full, as the walls read it. */
    val level: String get() = if (music in LEVELS) music else "full"
    /** Transport, volume, rooms, the queue's own options, End: the hosts'. */
    val full: Boolean get() = level == "full"
    /** Adds songs to the queue (a guest). */
    val canAdd: Boolean get() = level == "queue"
    val playNext: Boolean get() = full || play_next
    /** Locks, the alarm, the garage and doors as status only (a Kid or Guest TV, #66). */
    val doorsStatus: Boolean get() = profile != null && doors != "full"
    /** Whether the TV may offer to switch [entityId]: one the server did not say it may never
     *  switch, and while doors are status only, not a lock, the alarm or the garage. */
    fun maySwitch(entityId: String): Boolean {
        if (profile != null && ended) return false
        if (entityId in blocked) return false
        if (doorsStatus && (entityId.substringBefore('.') in DOOR_DOMAINS || "garage" in entityId)) return false
        return true
    }
    /** Whether an alert chip's button may be offered: its service's domain and every entity it names. */
    fun mayRun(service: String, data: Map<String, Any?>): Boolean {
        if (profile == null) return true
        if (ended) return false
        val domain = service.substringBefore('.')
        if (doorsStatus && (domain in DOOR_DOMAINS || "garage" in service)) return false
        val ids = when (val e = data["entity_id"]) { is String -> e.split(',').map { it.trim() }; is List<*> -> e.mapNotNull { it as? String }; else -> emptyList() }
        return ids.all(::maySwitch)
    }
    companion object {
        val LEVELS = setOf("full", "queue", "none")
        /** Never switched from a Kid or Guest TV; a garage door is judged by its name too. */
        val DOOR_DOMAINS = setOf("lock", "alarm_control_panel")
    }
}

/** Someone the music can follow (`signal`: the house can tell which room they are in). */
@Serializable data class FollowPerson(val id: String = "", val name: String = "", val signal: Boolean = false)

/** Why following is waiting or kept the music where it is (backend music/follow.py codes). */
@Serializable data class FollowNote(val code: String = "", val room: String? = null, val kept: String? = null)

/** One move of the music: from a room (null for the first) to another. */
@Serializable data class FollowMove(val at: Double = 0.0, val who: String = "", val from: String? = null, val to: String = "")

/**
 * "Music that follows a person" (docs/help/music-follow.md): the session's `follow` block, as
 * the walls get it. Null (absent) while the household has not turned the feature on.
 */
@Serializable data class MusicFollow(
    val available: Boolean = false, val people: List<FollowPerson> = emptyList(),
    val on: Boolean = false, val person: FollowPerson? = null, val status: String = "off",
    /** The music room playing for the person (an id of the session's rooms). */
    val room: String? = null, val note: FollowNote? = null,
    val paused: Boolean = false, val back: Boolean = false, val moves: List<FollowMove> = emptyList(),
)

/**
 * One sentence about following, without its words: [kind] names the string the screen
 * says it with (strings.xml `music_follow_<kind>`), [name] and [room] fill it.
 */
data class FollowLine(val kind: String, val name: String = "", val room: String = "")

/** A window of the queue: [index] is the playing item's place in [items] (null/-1 outside it). */
@Serializable data class MusicQueue(val index: Int? = -1, val offset: Int = 0, val total: Int = 0, val items: List<MusicQueueItem> = emptyList())

@Serializable data class MusicSession(
    val active: Boolean = false, val rooms: List<MusicRoom> = emptyList(), val volume: Int = 0,
    val now_playing: MusicNowPlaying? = null, val queue: MusicQueue = MusicQueue(),
    val shuffle: Boolean = false, val repeat: String = "off",
    val started_at: Double = 0.0, val updated_at: Double = 0.0,
    /** The server's clock (seconds) when this state was sent: see [MusicClock]. */
    val now: Double = 0.0,
    /** Music that follows a person; null while the house has it off (or an older server). */
    val follow: MusicFollow? = null,
)

/**
 * Where a playing track is, on one clock (docs/MUSIC-MODE.md, "Progress").
 *
 * The box's clock can be seconds off the server's (a Shield was 4.5 s behind on
 * 2026-11-26): every state carries the server's `now`, and the offset is the
 * largest `now - (this clock at receipt)` of the last few (the fastest trip).
 * A [Timeline] is a position at a time on this box's clock; a new report
 * replaces it only for another track, play/pause, another duration or a jump
 * past [CORRECT_S] — every push re-reads the speakers a little off, and drawn as
 * is the line jumped on every push.
 */
data class Timeline(val key: String, val position: Double, val atMs: Long, val playing: Boolean, val duration: Double) {
    fun positionAt(nowMs: Long): Double {
        val p = position + if (playing) (nowMs - atMs) / 1000.0 else 0.0
        return if (duration > 0) p.coerceIn(0.0, duration) else p.coerceAtLeast(0.0)
    }
}

class MusicClock(private val samples: Int = 8) {
    private val seen = ArrayDeque<Long>()
    /** Server clock minus this box's, in ms. */
    @Volatile var offsetMs: Long = 0L
        private set

    /** A state arrived at [receivedMs] (this box's clock) carrying the server's [serverNow] (seconds). */
    @Synchronized fun observe(serverNow: Double, receivedMs: Long) {
        if (serverNow <= 0) return
        seen.addLast((serverNow * 1000).toLong() - receivedMs)
        while (seen.size > samples) seen.removeFirst()
        offsetMs = seen.max()
    }

    /** The session's track as a timeline on this box's clock; null when nothing is loaded. */
    fun timeline(np: MusicNowPlaying?): Timeline? = np?.let {
        Timeline("${it.uri}|${it.title}", it.position,
            if (it.position_at > 0) (it.position_at * 1000).toLong() - offsetMs else System.currentTimeMillis(),
            it.state == "playing", it.duration)
    }

    companion object {
        const val CORRECT_S = 1.5

        /** The timeline to keep: [current] unless [next] changes what is drawn. */
        fun accept(current: Timeline?, next: Timeline?): Timeline? {
            if (next == null || current == null) return next
            if (current.key != next.key || current.playing != next.playing || current.duration != next.duration) return next
            if (!next.playing) return if (kotlin.math.abs(current.position - next.position) > 0.05) next else current
            return if (kotlin.math.abs(next.positionAt(next.atMs) - current.positionAt(next.atMs)) > CORRECT_S) next else current
        }
    }
}

/** What the server told this TV over its socket. */
sealed interface MusicDirective {
    data class State(val session: MusicSession) : MusicDirective
    data object Open : MusicDirective
    data class Close(val restore: String) : MusicDirective
}

object MusicModeLogic {
    /** The Cast receiver on Google TV / Android TV boxes: what takes the screen when Music Assistant casts here. */
    val CAST_RECEIVERS = setOf("com.google.android.apps.mediashell")
    const val VOLUME_STEP = 3
    /** No key for this long: music mode cross-fades into its ambient view (burn-in care, AMBIENT). */
    const val AMBIENT_AFTER_MS = 3 * 60_000L
    /** In the ambient view, the composition changes place this often (and on every new track). */
    const val AMBIENT_SWAP_MS = 4 * 60_000L

    fun parse(e: JsonElement?): MusicSession? =
        runCatching { json.decodeFromJsonElement(MusicSession.serializer(), e ?: return null) }.getOrNull()

    /**
     * A socket message as a music mode directive, or null when it is something else. The
     * contract's form is a message of its own type; the same three as a `command` action
     * (the way most of the server's TV commands travel) are taken too.
     */
    fun directive(obj: JsonObject): MusicDirective? {
        val type = obj["type"]?.jsonPrimitive?.contentOrNull
        val (kind, body) = if (type == "command")
            (obj["action"]?.jsonPrimitive?.contentOrNull to (runCatching { obj["data"]?.jsonObject }.getOrNull() ?: JsonObject(emptyMap())))
        else type to obj
        return when (kind) {
            "music_mode" -> parse(body["state"])?.let { MusicDirective.State(it) }
            "music_mode_open" -> MusicDirective.Open
            "music_mode_close" -> MusicDirective.Close(if (body["restore"]?.jsonPrimitive?.contentOrNull == "off") "off" else "home")
            else -> null
        }
    }

    /** Where the track is now (seconds): the last report plus the time since, while playing; never past the end. */
    fun livePosition(np: MusicNowPlaying, nowMs: Long): Double {
        val moved = if (np.state == "playing" && np.position_at > 0) (nowMs / 1000.0 - np.position_at).coerceAtLeast(0.0) else 0.0
        val p = np.position + moved
        return if (np.duration > 0) p.coerceIn(0.0, np.duration) else p.coerceAtLeast(0.0)
    }

    /** The next [n] in the queue after the one playing. */
    fun upNext(s: MusicSession, n: Int = 4): List<MusicQueueItem> {
        val items = s.queue.items
        val i = s.queue.index ?: -1
        return (if (i in items.indices) items.drop(i + 1) else items).take(n)
    }

    /**
     * The rooms the Home screen's now-playing card names: while music mode is on, the session's own
     * rooms (the ones music mode lists, a Cast-only room like the garage's included); otherwise the
     * speakers Music Assistant has grouped. The card named only the group before, so a room music
     * mode had added was missing from it (2026-11-27).
     */
    fun cardRooms(s: MusicSession?, grouped: List<String>): List<String> =
        if (s?.active == true) s.rooms.filter { it.inSession }.map { it.name }.ifEmpty { grouped } else grouped

    /** This TV's room in the session's registry (the room whose `tv` is this TV), or null. */
    fun myRoom(s: MusicSession?, tvId: String): MusicRoom? =
        if (tvId.isEmpty()) null else s?.rooms?.firstOrNull { it.tv == tvId }

    fun inSession(s: MusicSession?, tvId: String): Boolean = s?.active == true && myRoom(s, tvId)?.inSession == true

    /**
     * The remote's volume keys set the session's global level only while this TV's room is in
     * it; otherwise they are the TV's (or its speaker's) as always, music screen up or not.
     */
    fun routesVolume(s: MusicSession?, tvId: String, access: MusicAccess = MusicAccess()): Boolean =
        access.full && inSession(s, tvId)

    /** The media keys run the session (this room in it, and this TV may: a guest's keys stay the TV's, #106). */
    fun controlsSession(s: MusicSession?, tvId: String, access: MusicAccess): Boolean = access.full && inSession(s, tvId)

    /** The session is muted when every room in it is. */
    fun allMuted(s: MusicSession?): Boolean =
        s?.rooms?.filter { it.inSession }?.let { it.isNotEmpty() && it.all { r -> r.muted } } == true

    /**
     * The remote's MUTE key while this TV's room is in the session: that room's mute toggled
     * (the room, and what it becomes), never the whole house's. Every speaker once ended up
     * muted at once from one key (2026-11-26); "Mute all" is a control of its own.
     */
    /** How long a mute this TV asked for wins over the server's pushes (they can lag it by seconds). */
    const val MUTE_PENDING_MS = 4_000L

    /** [s] with this TV's recent mutes laid over it: room id -> (muted, when); "" = every room. */
    fun withPendingMutes(s: MusicSession, pending: Map<String, Pair<Boolean, Long>>, now: Long): MusicSession {
        val live = pending.filterValues { now - it.second in 0 until MUTE_PENDING_MS }
        if (live.isEmpty()) return s
        val all = live[""]
        return s.copy(rooms = s.rooms.map { r ->
            val mine = live[r.id]
            // the newer of "every room" and this room's own
            val m = listOfNotNull(all, mine).maxByOrNull { it.second }?.first
            if (m == null || !r.inSession) r else r.copy(muted = m)
        })
    }

    fun muteKey(s: MusicSession?, tvId: String): Pair<MusicRoom, Boolean>? =
        myRoom(s, tvId)?.takeIf { inSession(s, tvId) }?.let { it to !it.muted }

    fun stepVolume(level: Int, up: Boolean, step: Int = VOLUME_STEP): Int = (level + if (up) step else -step).coerceIn(0, 100)

    /** A remote volume key's step on this room's speaker: finer than the on-screen controls'. */
    const val KEY_VOLUME_STEP = 2
    /** A held volume key repeats about 20 times a second; this room's level moves at most this often. */
    const val KEY_REPEAT_MS = 150L

    /**
     * The remote's VOLUME keys while this TV's room is in the session: a step of THAT room's
     * speaker (2026-11-28: the office remote moves the office pair, never other rooms;
     * the whole session's level is the Rooms panel's "All"). Null: not this TV's to take (music
     * mode off, or its room not in the session), so the key is the TV's as always. Volume up on
     * a muted room unmutes it, as a speaker's own button does.
     */
    data class VolumeKeyStep(val room: MusicRoom, val level: Int, val unmute: Boolean)

    fun volumeKey(s: MusicSession?, tvId: String, up: Boolean, pendingLevel: Int? = null): VolumeKeyStep? {
        val room = myRoom(s, tvId)?.takeIf { inSession(s, tvId) } ?: return null
        val level = stepVolume(pendingLevel ?: room.volume ?: s?.volume ?: 0, up, KEY_VOLUME_STEP)
        return VolumeKeyStep(room, level, unmute = up && room.muted)
    }

    /**
     * The keys that step the WHOLE HOME's music level in music mode (with Homeframe in front):
     * CHANNEL / PAGE up and down, and FAST FORWARD / REWIND (2026-11-28: never used for
     * music; the office Harmony's CH+/CH- send them, the Sofabaton's and the Shield remote's
     * ⏩/⏪ are them). Up (true), down (false), or null for any other key. NEXT / PREVIOUS stay
     * track skips.
     */
    fun channelKey(keyCode: Int, ffRew: String = "volume"): Boolean? = when (keyCode) {
        android.view.KeyEvent.KEYCODE_CHANNEL_UP, android.view.KeyEvent.KEYCODE_PAGE_UP -> true
        android.view.KeyEvent.KEYCODE_CHANNEL_DOWN, android.view.KeyEvent.KEYCODE_PAGE_DOWN -> false
        android.view.KeyEvent.KEYCODE_MEDIA_FAST_FORWARD -> if (ffRew == "track") null else true
        android.view.KeyEvent.KEYCODE_MEDIA_REWIND -> if (ffRew == "track") null else false
        else -> null
    }

    /** A track key in music mode: "next", "previous", or null. ⏩ / ⏪ only where [ffRew] is "track". */
    fun trackKey(keyCode: Int, ffRew: String = "volume"): String? = when (keyCode) {
        android.view.KeyEvent.KEYCODE_MEDIA_NEXT, android.view.KeyEvent.KEYCODE_MEDIA_SKIP_FORWARD -> "next"
        android.view.KeyEvent.KEYCODE_MEDIA_PREVIOUS, android.view.KeyEvent.KEYCODE_MEDIA_SKIP_BACKWARD -> "previous"
        android.view.KeyEvent.KEYCODE_MEDIA_FAST_FORWARD -> if (ffRew == "track") "next" else null
        android.view.KeyEvent.KEYCODE_MEDIA_REWIND -> if (ffRew == "track") "previous" else null
        else -> null
    }

    /** What the volume chip says: which level moved ("This room" or "Whole home") and to what. */
    fun volumeHud(room: String?, level: Int): String =
        if (room != null) "This room · $room  $level%" else "Whole home · music  $level%"

    /** Whether a key-down (first press or a repeat) should step now: repeats no faster than [KEY_REPEAT_MS]. */
    fun keyStepDue(repeatCount: Int, now: Long, lastStepAt: Long): Boolean =
        repeatCount == 0 || now - lastStepAt >= KEY_REPEAT_MS

    fun nextRepeat(cur: String): String = when (cur) { "off" -> "all"; "all" -> "one"; else -> "off" }

    fun repeatLabel(r: String): String = when (r) { "all" -> "Repeat all"; "one" -> "Repeat one"; else -> "Repeat off" }

    /** The server's cover path (`/api/media/cover?...`) on the server; a full URL as it is. */
    fun coverUrl(hub: String, image: String?): String? = when {
        image.isNullOrBlank() -> null
        image.startsWith("http") -> image
        else -> hub.trimEnd('/') + (if (image.startsWith("/")) image else "/$image")
    }

    // --- burn-in care: the ambient view ------------------------------------------------------
    //
    // As Google TV / Apple TV / Fire TV do it: the content changes, nothing ever visibly nudges or
    // drifts. After [AMBIENT_AFTER_MS] without a key, the screen cross-fades into a dim, dark
    // now-playing view; its composition swaps sides every [AMBIENT_SWAP_MS] and on each new
    // track, by a slow cross-fade. Any key brings the full screen back (replacing the old 10-minute
    // dim and the 2 dp shift, 2026-11-26).

    fun isAmbient(lastKeyMs: Long, nowMs: Long, after: Long = AMBIENT_AFTER_MS) = nowMs - lastKeyMs >= after

    /** One placement of the ambient view: the art on the left or right, the block high or low. */
    data class AmbientPose(val artLeft: Boolean, val vertical: Float)

    /** The placements it cycles through: each next one on the other side and at another height. */
    val AMBIENT_POSES = listOf(AmbientPose(true, -.3f), AmbientPose(false, .2f), AmbientPose(true, -.15f), AmbientPose(false, .3f))

    fun ambientPose(step: Int): AmbientPose = AMBIENT_POSES[step.mod(AMBIENT_POSES.size)]

    /** "3 of 24": the playing item's place in the whole queue, or null when it isn't known. */
    fun queuePosition(s: MusicSession?): String? {
        val q = s?.queue ?: return null
        val i = q.index ?: -1
        if (i < 0 || q.total <= 0) return null
        return "${q.offset + i + 1} of ${q.total}"
    }

    // --- the remote on the music mode screen ---------------------------------------------------

    /**
     * The stage's focus map: rows of controls, top to bottom. The D-pad only ever moves
     * between these (it never skips, seeks or changes volume). Row 0: transport and the
     * global volume; row 1: this TV's room, the panels, end.
     */
    fun stageRows(s: MusicSession?, tvId: String, access: MusicAccess = MusicAccess()): List<List<String>> = when {
        access.full -> listOf(
            listOf("prev", "toggle", "next", "shuffle", "repeat", "volume"),
            listOfNotNull(if (myRoom(s, tvId) != null) "this_room" else null, "rooms",
                if (showsFollow(s, access)) "follow" else null, "queue", "search", "end"),
        )
        // a guest (#106): what plays, the queue and "Add songs", like the walls; nothing that changes the music
        access.canAdd -> listOf(listOf("queue", "search"))
        else -> listOf(listOf("queue"))
    }

    /** Where focus starts on the stage. */
    const val STAGE_START = "toggle"

    /** Where focus starts on [access]'s stage: play/pause, or a guest's Queue. */
    fun stageStart(access: MusicAccess): String = if (access.full) STAGE_START else "queue"

    /**
     * What a guest may do with a search result (#106, as the walls, #67): a song is added to the
     * end ("add") or, where the TV may, next ("next"); an album, playlist or artist is not (the
     * server takes songs one at a time). Empty: nothing.
     */
    fun guestAdds(type: String, access: MusicAccess): List<String> = when {
        !access.canAdd || type != "track" -> emptyList()
        access.playNext -> listOf("add", "next")
        else -> listOf("add")
    }

    /** A guest's add answered: "Added · 3rd in line" (the reply's `added.position`), else "Added". */
    fun addedWords(reply: String?): String {
        val pos = runCatching {
            kotlinx.serialization.json.Json.parseToJsonElement(reply ?: "").jsonObject["added"]?.jsonObject
                ?.get("position")?.jsonPrimitive?.contentOrNull?.toIntOrNull()
        }.getOrNull()
        return if (pos != null && pos > 0) "Added · ${ordinal(pos)} in line" else "Added"
    }

    /** 1st, 2nd, 3rd, 11th, 22nd. */
    fun ordinal(n: Int): String {
        val tens = n % 100
        if (tens in 10..20) return "${n}th"
        return n.toString() + when (n % 10) { 1 -> "st"; 2 -> "nd"; 3 -> "rd"; else -> "th" }
    }

    enum class Dir { UP, DOWN, LEFT, RIGHT }

    /**
     * The control focus moves to from [cur] in [rows] going [dir]; [cur] itself at an edge
     * (nothing wraps, nothing leaks out). An unknown [cur] goes to [STAGE_START] (or the first
     * control).
     *
     * Up/Down: [back] first, when given and in the row moved to (the screen passes the control
     * the last Up or Down came from, so Down undoes Up: from play/pause Down went to Join at the
     * far left and Up came back to previous, 2026-11-27 crawl); else the control in that row
     * whose center is nearest across ([centerX], the laid-out positions); else, before anything is
     * laid out, the same place in proportion.
     *
     * Left/Right: the nearest control that way on screen, by [centerX]. A right-to-left screen
     * mirrors the row but keeps previous / play / next left to right inside it (media transport
     * never mirrors), so the list's order is not the screen's. Before anything is laid out, the
     * list's order, run backwards when [rtl].
     */
    fun moveFocus(rows: List<List<String>>, cur: String?, dir: Dir, centerX: Map<String, Float> = emptyMap(), back: String? = null,
                  rtl: Boolean = false): String {
        val all = rows.flatten()
        val r = rows.indexOfFirst { cur in it }
        if (r < 0 || cur == null) return all.firstOrNull { it == STAGE_START } ?: all.first()
        val c = rows[r].indexOf(cur)
        return when (dir) {
            Dir.LEFT, Dir.RIGHT -> {
                val x = centerX[cur]
                if (x != null && rows[r].all { it in centerX }) {
                    val ahead = rows[r].filter { if (dir == Dir.RIGHT) centerX.getValue(it) > x else centerX.getValue(it) < x }
                    ahead.minByOrNull { kotlin.math.abs(centerX.getValue(it) - x) } ?: cur
                } else {
                    val step = if ((dir == Dir.RIGHT) != rtl) 1 else -1
                    rows[r][(c + step).coerceIn(0, rows[r].size - 1)]
                }
            }
            Dir.UP, Dir.DOWN -> {
                val to = r + if (dir == Dir.UP) -1 else 1
                if (to !in rows.indices || rows[to].isEmpty()) return cur
                if (back != null && back in rows[to]) return back
                val x = centerX[cur]
                if (x != null && rows[to].all { it in centerX }) rows[to].minBy { kotlin.math.abs(centerX.getValue(it) - x) }
                else rows[to][(c * rows[to].size / rows[r].size).coerceIn(0, rows[to].size - 1)]
            }
        }
    }

    /** What a key does to an on-screen volume control. */
    enum class VolumeKey { ENTER, LEAVE, STEP_UP, STEP_DOWN, PASS }

    /**
     * An on-screen volume: OK starts adjusting; while adjusting Left/Right step it and OK or
     * Back stop; Up/Down stop adjusting and move focus on as usual (they never change it).
     * Not adjusting, every key but OK is plain navigation. [key]: ok, back, up, down, left, right.
     */
    fun volumeKey(adjusting: Boolean, key: String): VolumeKey = when {
        key == "ok" -> if (adjusting) VolumeKey.LEAVE else VolumeKey.ENTER
        !adjusting -> VolumeKey.PASS
        key == "left" -> VolumeKey.STEP_DOWN
        key == "right" -> VolumeKey.STEP_UP
        key == "back" -> VolumeKey.LEAVE
        else -> VolumeKey.PASS
    }

    /** The button for this TV's own room: join it to the music or leave; null when this TV has no room. */
    fun thisRoomLabel(s: MusicSession?, tvId: String): String? {
        val r = myRoom(s, tvId) ?: return null
        return when {
            !r.available -> "${r.name} unavailable"
            r.inSession -> "Leave · ${r.name}"
            else -> "Join · ${r.name}"
        }
    }

    // --- music that follows a person ------------------------------------------------------------

    /** Why following kept the music where it was: the codes the server sends (as the walls' follow.js). */
    val FOLLOW_KEPT = setOf("no_speaker", "asleep", "busy", "not_allowed", "night", "excluded")
    /** The most moves the Follow panel lists, newest first. */
    const val FOLLOW_MOVES_SHOWN = 3

    /** Whether the stage offers Follow: the house has it on and this TV may run the music (not a guest's). */
    fun showsFollow(s: MusicSession?, access: MusicAccess): Boolean = access.full && s?.active == true && s.follow != null

    /** The people a Follow button is offered for (off): those the house can place. */
    fun followable(f: MusicFollow?): List<FollowPerson> = f?.people.orEmpty().filter { it.signal }

    /** The name of the room the music plays in for the followed person, or null. */
    fun followRoomName(s: MusicSession?): String? {
        if (s == null) return null
        val id = s.follow?.takeIf { it.on }?.room ?: return null
        return s.rooms.firstOrNull { it.id == id }?.name ?: id
    }

    /**
     * Music that follows a person just came into this TV's room: the walls' dock appears as their
     * room's speaker starts, and this TV says so with a short music chip ([MusicMode.apply]). The
     * person's name, or null. Only following's own move into a room that was not playing counts:
     * following switched on where the music already was, a room somebody added by hand, the
     * music moving to a room already in the session, or a TV that just connected say nothing.
     */
    fun followArrival(before: MusicSession?, after: MusicSession?, tvId: String): String? {
        val mine = myRoom(after, tvId)?.takeIf { it.inSession } ?: return null
        val now = after?.follow?.takeIf { after.active && it.on && !it.paused && it.room == mine.id } ?: return null
        val was = before?.follow?.takeIf { before.active && it.on } ?: return null
        if (was.person?.id != now.person?.id || was.room == mine.id) return null
        if (myRoom(before, tvId)?.inSession == true) return null
        return now.person?.name?.takeIf { it.isNotBlank() }
    }

    /** The chip's second line: the song and who sings it ("Song · Artist"), or "" with nothing playing. */
    fun arrivalSong(s: MusicSession?): String {
        val np = s?.now_playing ?: return ""
        return listOf(np.title, np.artist).filter { it.isNotBlank() }.joinToString("  ·  ")
    }

    /** The sentences under "Following <name>" (the walls' `followSentences`): what following is doing, or why not. */
    fun followLines(f: MusicFollow?): List<FollowLine> {
        if (f == null || !f.on) return emptyList()
        val name = f.person?.name.orEmpty()
        val note = f.note ?: FollowNote()
        return buildList {
            when {
                f.paused -> {
                    add(FollowLine(if (note.code == "paused_lost") "paused_lost" else "paused_away", name))
                    if (f.back) add(FollowLine("back", name))
                }
                note.code == "away" || note.code == "lost" -> add(FollowLine("waiting_${note.code}", name))
                note.code == "left" -> add(FollowLine("left", name, note.room.orEmpty()))
                note.code in FOLLOW_KEPT -> {
                    add(FollowLine("kept_${note.code}", name, note.room.orEmpty()))
                    note.kept?.let { add(FollowLine("still_in", room = it)) }
                }
            }
        }
    }

    /** The last moves, newest first. */
    fun followMoves(f: MusicFollow?): List<FollowMove> =
        if (f?.on == true) f.moves.takeLast(FOLLOW_MOVES_SHOWN).reversed() else emptyList()

    /** The Follow panel's buttons, in order: "resume", "stop", or "start:<person id>" per person. */
    fun followActions(f: MusicFollow?): List<String> = when {
        f == null -> emptyList()
        f.on -> listOfNotNull(if (f.paused) "resume" else null, "stop")
        else -> followable(f).map { "start:${it.id}" }
    }

    fun followBody(on: Boolean, person: String? = null) = buildJsonObject {
        put("on", on); if (on && person != null) put("person", person)
    }

    // --- the queue -----------------------------------------------------------------------------

    /** What can be done to the item at [i] of the queue's window (the menu OK opens on it). */
    fun queueActions(s: MusicSession, i: Int, access: MusicAccess = MusicAccess()): List<String> {
        val items = s.queue.items
        if (!access.full || i !in items.indices) return emptyList()
        val cur = s.queue.index ?: -1
        if (i == cur) return emptyList()
        return buildList {
            add("play")
            if (cur in items.indices && i != cur + 1) add("next")
            if (i > 0 && i - 1 != cur) add("up")
            if (i < items.size - 1) add("down")
            add("remove")
        }
    }

    /** Where `move` should put the item at [i] for [action] (`up`, `down`, `next`), within the window; null if nowhere. */
    fun moveTarget(s: MusicSession, i: Int, action: String): Int? {
        val n = s.queue.items.size
        val cur = s.queue.index ?: -1
        val to = when (action) {
            "up" -> i - 1
            "down" -> i + 1
            "next" -> if (cur in 0 until n) (if (i > cur) cur + 1 else cur) else return null
            else -> return null
        }
        return to.takeIf { it in 0 until n && it != i }
    }

    fun queueActionLabel(a: String) = when (a) {
        "play" -> "Play now"; "next" -> "Play next"; "up" -> "Move up"; "down" -> "Move down"
        "remove" -> "Remove from the queue"; else -> a
    }

    // --- what the TV sends (POST /api/music/mode/<path>) -------------------------------------

    fun transportBody(action: String, position: Double? = null) = buildJsonObject {
        put("action", action); if (position != null) put("position", position)
    }
    fun volumeBody(level: Int, room: String? = null) = buildJsonObject {
        put("level", level.coerceIn(0, 100)); if (room != null) put("room", room)
    }
    /** A room chip pressed: out if it is in, in if it is out. */
    fun roomsBody(room: MusicRoom) = buildJsonObject {
        putJsonArray(if (room.inSession) "remove" else "add") { add(JsonPrimitive(room.id)) }
    }
    fun startBody(room: String?) = buildJsonObject {
        if (room == null) put("rooms", "all") else putJsonArray("rooms") { add(JsonPrimitive(room)) }
    }
    fun muteBody(muted: Boolean, room: String? = null) = buildJsonObject {
        put("muted", muted); if (room != null) put("room", room)
    }
    fun queueBody(action: String, itemId: String? = null, to: Int? = null) = buildJsonObject {
        put("action", action); if (itemId != null) put("item_id", itemId); if (to != null) put("to", to)
    }
    fun playBody(uri: String, enqueue: String) = buildJsonObject { put("uri", uri); put("enqueue", enqueue) }
    fun shuffleBody(on: Boolean) = buildJsonObject { put("shuffle", on) }
    fun repeatBody(r: String) = buildJsonObject { put("repeat", r) }

    /**
     * How long a call may take, in seconds. Start, rooms and end group and
     * ungroup speakers and wake or sleep sets: a start took 10-18 s, and at the
     * one 8 s timeout the TV said "The server isn't answering" while the music
     * played (2026-11-27). Everything else is a quick command.
     */
    fun timeoutSeconds(path: String): Long = when (path) {
        "/start", "/rooms", "/end" -> 45L
        else -> 8L
    }

    /** The server's `{error, code}` (or FastAPI's `{detail}`), for the line on screen. */
    fun errorText(body: String?): String = runCatching {
        val o = json.parseToJsonElement(body ?: "").jsonObject
        (o["error"] ?: o["detail"])?.jsonPrimitive?.contentOrNull
    }.getOrNull() ?: "The server didn't take it"

    /** A reply that carries the new session (an `active` field), applied at once. */
    fun replySession(body: String?): MusicSession? = runCatching {
        val e = json.parseToJsonElement(body ?: return null)
        if (e.jsonObject["active"]?.jsonPrimitive?.booleanOrNull == null) null else parse(e)
    }.getOrNull()

    // --- the Cast receiver ---------------------------------------------------------------------

    /**
     * In a room whose sound is this TV, Music Assistant casts to it and the Cast receiver comes
     * to the front; its audio keeps playing with Homeframe back on top. Take the screen back
     * when: this TV's room is in an active session and plays through the TV, the receiver is in
     * front, the app before it was Homeframe (so somebody who opened another app keeps it),
     * the screen is on, and it hasn't been done in the last [gapMs] or more than [maxTries]
     * times in [windowMs] (never a fight with the receiver).
     */
    /**
     * The app in front: what usage events said, else (they said nothing, a box whose usage stats
     * are broken) ours while Home is resumed, else the Cast receiver while it has a media session.
     */
    fun foregroundGuess(fromEvents: String, homeResumed: Boolean, ownPkg: String, castSession: Boolean): String = when {
        fromEvents.isNotEmpty() -> fromEvents
        homeResumed -> ownPkg
        castSession -> CAST_RECEIVERS.first()
        else -> ""
    }

    fun shouldReclaim(
        s: MusicSession?, tvId: String, foreground: String, before: String, ownPkg: String,
        awake: Boolean, recent: List<Long>, nowMs: Long,
        gapMs: Long = 4_000, windowMs: Long = 120_000, maxTries: Int = 5,
    ): Boolean {
        if (!awake || foreground !in CAST_RECEIVERS) return false
        if (before != ownPkg && before.isNotEmpty()) return false
        if (!inSession(s, tvId) || myRoom(s, tvId)?.audio != "tv") return false
        val inWindow = recent.filter { nowMs - it < windowMs }
        if (inWindow.any { nowMs - it < gapMs }) return false
        return inWindow.size < maxTries
    }
}
