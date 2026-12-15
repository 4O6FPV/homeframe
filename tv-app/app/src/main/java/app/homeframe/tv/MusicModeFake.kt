package app.homeframe.tv

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonPrimitive

/**
 * A pretend music mode session kept on this TV alone, for walking the music mode screen with
 * the remote without touching the house (only in builds made with HF_MUSIC_FAKE=1; see
 * [BuildConfig.MUSIC_FAKE]). The calls the screen makes change this copy instead of going to
 * the server. No Android in here.
 */
object MusicModeFake {
    fun session(tvId: String, nowMs: Long): MusicSession {
        val items = (1..14).map { MusicQueueItem(id = "q$it", uri = "fake://track/$it", title = "Test song $it", artist = "Test artist ${'A' + it % 5}", duration = 180.0 + it) }
        return MusicSession(
            active = true, volume = 30,
            rooms = listOf(
                MusicRoom("room_a", "Room A", inSession = false, audio = "speaker", tv = tvId, volume = 25),
                MusicRoom("room_b", "Room B", inSession = true, audio = "speaker", volume = 30),
                MusicRoom("room_c", "Room C", inSession = true, audio = "speaker", volume = 20),
                MusicRoom("room_d", "Room D (TV sound)", inSession = false, audio = "tv", tv = "other-tv", volume = 15),
                MusicRoom("room_e", "Room E", available = false),
            ),
            now_playing = MusicNowPlaying("playing", items[2].uri, items[2].title, items[2].artist, "Test album", null, 245.0, 12.0, nowMs / 1000.0),
            queue = MusicQueue(index = 2, offset = 0, total = items.size, items = items),
            follow = MusicFollow(available = true, people = listOf(FollowPerson("person_a", "Person A", signal = true),
                FollowPerson("person_b", "Person B", signal = false))),
        )
    }

    /**
     * The followed person walks into this TV's room ([tvId]'s): it joins the session and following's
     * room becomes it, the way the server's push says a move (music/follow.py); the room left stays a
     * moment, as it does on the server for the overlap. [s] unchanged when nobody is followed.
     */
    fun walkIn(s: MusicSession, tvId: String, nowMs: Long): MusicSession {
        val f = s.follow?.takeIf { it.on && !it.paused } ?: return s
        val mine = MusicModeLogic.myRoom(s, tvId) ?: return s
        if (f.room == mine.id) return s
        val from = s.rooms.firstOrNull { it.id == f.room }?.name
        return s.copy(rooms = s.rooms.map { if (it.id == mine.id) it.copy(inSession = true) else it },
            follow = f.copy(room = mine.id, note = null,
                moves = f.moves + FollowMove(nowMs / 1000.0, f.person?.name.orEmpty(), from, mine.name)))
    }

    private fun JsonObject.str(k: String) = this[k]?.jsonPrimitive?.contentOrNull
    private fun JsonObject.int(k: String) = this[k]?.jsonPrimitive?.intOrNull

    private fun playAt(s: MusicSession, i: Int, nowMs: Long): MusicSession {
        val it = s.queue.items.getOrNull(i) ?: return s
        return s.copy(queue = s.queue.copy(index = i),
            now_playing = MusicNowPlaying("playing", it.uri, it.title, it.artist, "Test album", null, it.duration, 0.0, nowMs / 1000.0))
    }

    /** [s] after the call `POST /api/music/mode[path]` with [body]. */
    fun apply(s: MusicSession, path: String, body: JsonObject, nowMs: Long): MusicSession {
        val np = s.now_playing ?: MusicNowPlaying()
        val cur = s.queue.index ?: -1
        return when (path) {
            "/transport" -> when (body.str("action")) {
                "toggle", "play", "pause" -> {
                    val playing = when (body.str("action")) { "play" -> true; "pause" -> false; else -> np.state != "playing" }
                    s.copy(now_playing = np.copy(state = if (playing) "playing" else "paused",
                        position = MusicModeLogic.livePosition(np, nowMs), position_at = nowMs / 1000.0))
                }
                "next" -> playAt(s, cur + 1, nowMs)
                "previous" -> playAt(s, (cur - 1).coerceAtLeast(0), nowMs)
                else -> s
            }
            "/mode" -> s.copy(shuffle = body["shuffle"]?.jsonPrimitive?.booleanOrNull ?: s.shuffle, repeat = body.str("repeat") ?: s.repeat)
            "/volume" -> {
                val level = body.int("level") ?: return s
                val room = body.str("room")
                if (room != null) s.copy(rooms = s.rooms.map { if (it.id == room) it.copy(volume = level) else it })
                    .let { n -> n.copy(volume = n.rooms.filter { it.inSession }.maxOfOrNull { it.volume ?: 0 } ?: 0) }
                else s.copy(volume = level, rooms = s.rooms.map {
                    if (!it.inSession || s.volume == 0) it else it.copy(volume = ((it.volume ?: 0) * level / s.volume).coerceIn(0, 100))
                })
            }
            "/mute" -> {
                val m = body["muted"]?.jsonPrimitive?.booleanOrNull ?: return s
                val room = body.str("room")
                s.copy(rooms = s.rooms.map { if (it.inSession && (room == null || it.id == room)) it.copy(muted = m) else it })
            }
            "/rooms" -> {
                val add = body["add"]?.jsonArray?.mapNotNull { it.jsonPrimitive.contentOrNull }.orEmpty()
                val remove = body["remove"]?.jsonArray?.mapNotNull { it.jsonPrimitive.contentOrNull }.orEmpty()
                val n = s.copy(rooms = s.rooms.map {
                    when { it.id in add && it.available -> it.copy(inSession = true); it.id in remove -> it.copy(inSession = false); else -> it }
                })
                if (n.rooms.none { it.inSession }) n.copy(active = false) else n
            }
            "/queue" -> {
                val items = s.queue.items.toMutableList()
                val i = items.indexOfFirst { it.id == body.str("item_id") }
                when (body.str("action")) {
                    "play_index" -> playAt(s, i, nowMs)
                    "remove" -> if (i < 0 || i == cur) s else {
                        items.removeAt(i); s.copy(queue = s.queue.copy(items = items, total = items.size, index = if (i < cur) cur - 1 else cur))
                    }
                    "move" -> {
                        val to = body.int("to") ?: return s
                        if (i < 0 || to !in items.indices) return s
                        val playingId = items.getOrNull(cur)?.id
                        items.add(to, items.removeAt(i))
                        s.copy(queue = s.queue.copy(items = items, index = items.indexOfFirst { it.id == playingId }))
                    }
                    "clear" -> s.copy(queue = s.queue.copy(items = listOfNotNull(items.getOrNull(cur)), index = 0, total = 1))
                    else -> s
                }
            }
            "/play" -> {
                val uri = body.str("uri") ?: return s
                val item = MusicQueueItem(id = "p${nowMs}", uri = uri, title = uri.substringAfterLast('/'), artist = "Added from search")
                val items = s.queue.items.toMutableList()
                when (body.str("enqueue")) {
                    "add" -> { items.add(item); s.copy(queue = s.queue.copy(items = items, total = items.size)) }
                    "next" -> { items.add((cur + 1).coerceIn(0, items.size), item); s.copy(queue = s.queue.copy(items = items, total = items.size)) }
                    else -> { items.add((cur + 1).coerceIn(0, items.size), item); playAt(s.copy(queue = s.queue.copy(items = items, total = items.size)), cur + 1, nowMs) }
                }
            }
            "/follow" -> {
                val f = s.follow ?: return s
                val on = body["on"]?.jsonPrimitive?.booleanOrNull ?: return s
                val who = f.people.firstOrNull { it.id == body.str("person") } ?: f.people.firstOrNull { it.signal }
                if (!on || who == null) s.copy(follow = f.copy(on = false, person = null, status = "off", room = null, note = null, paused = false, back = false, moves = emptyList()))
                else {
                    val room = s.rooms.firstOrNull { it.inSession }
                    s.copy(follow = f.copy(on = true, person = who, status = "following", room = room?.id,
                        moves = listOfNotNull(room?.let { FollowMove(nowMs / 1000.0, who.name, null, it.name) })))
                }
            }
            "/follow/resume" -> s.follow?.let { s.copy(follow = it.copy(paused = false, back = false, note = null, status = "following")) } ?: s
            "/end" -> s.copy(active = false)
            else -> s
        }
    }
}
