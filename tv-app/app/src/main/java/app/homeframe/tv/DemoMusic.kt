package app.homeframe.tv

import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/**
 * Music mode in the demo house (docs/MUSIC-MODE.md): the server's `/api/music/mode` played by
 * the app (DemoNet), on the house's speakers and its made-up queue. Nothing plays anywhere:
 * the demo makes no sound. The calls change the session as the server would (the same rules
 * as a test build's [MusicModeFake]). No Android in here.
 */
object DemoMusic {
    @Volatile private var session: MusicSession? = null
    /** Every field said, `active: false` included: the app reads a reply without it as no session. */
    private val out = kotlinx.serialization.json.Json(json) { encodeDefaults = true }

    /** Forget the session (a new demo starts with music mode off). */
    fun reset() { session = null }

    private fun idle(house: DemoHouse): MusicSession = MusicSession(
        active = false, volume = 30,
        rooms = house.musicRooms().mapNotNull { runCatching { json.decodeFromJsonElement(MusicRoom.serializer(), it) }.getOrNull() },
    )

    private fun queue(house: DemoHouse): List<MusicQueueItem> = house.tracks().mapNotNull {
        runCatching { json.decodeFromJsonElement(MusicQueueItem.serializer(), it) }.getOrNull()
    }

    private fun playAt(s: MusicSession, i: Int, nowMs: Long): MusicSession {
        val item = s.queue.items.getOrNull(i) ?: return s
        return s.copy(queue = s.queue.copy(index = i), now_playing = playing(item, nowMs))
    }

    private fun playing(item: MusicQueueItem, nowMs: Long) =
        MusicNowPlaying("playing", item.uri, item.title, item.artist, item.album, item.image, item.duration, 0.0, nowMs / 1000.0)

    /** `METHOD /api/music/mode[path]` with [body]: the session as the server answers it. */
    @Synchronized fun call(house: DemoHouse, method: String, path: String, body: JsonObject, nowMs: Long = System.currentTimeMillis()): JsonElement {
        val s = session ?: idle(house)
        val next = if (method != "POST") s else when (path) {
            "/start" -> {
                val wanted = body["rooms"]
                val all = wanted is JsonPrimitive && wanted.contentOrNull == "all"
                val ids = if (all) s.rooms.map { it.id } else wanted?.let { runCatching { it.jsonArray.mapNotNull { r -> r.jsonPrimitive.contentOrNull } }.getOrNull() }.orEmpty()
                val items = if (s.queue.items.isEmpty()) queue(house) else s.queue.items
                s.copy(active = true, rooms = s.rooms.map { if (it.id in ids && it.available) it.copy(inSession = true) else it },
                    queue = if (s.queue.items.isEmpty()) MusicQueue(index = 0, total = items.size, items = items) else s.queue,
                    now_playing = s.now_playing ?: items.firstOrNull()?.let { playing(it, nowMs) })
            }
            "/play" -> {
                val uri = body["uri"]?.jsonPrimitive?.contentOrNull ?: ""
                if (uri.contains("playlist") && (body["enqueue"]?.jsonPrimitive?.contentOrNull ?: "replace") == "replace") {
                    val items = queue(house)
                    s.copy(queue = MusicQueue(index = 0, total = items.size, items = items), now_playing = items.firstOrNull()?.let { playing(it, nowMs) })
                } else MusicModeFake.apply(s, path, body, nowMs)
            }
            "/end" -> idle(house)
            // a skip plays the queue's own track (MusicModeFake's are a test build's)
            "/transport" -> when (body["action"]?.jsonPrimitive?.contentOrNull) {
                "next" -> playAt(s, (s.queue.index ?: -1) + 1, nowMs)
                "previous" -> playAt(s, ((s.queue.index ?: 0) - 1).coerceAtLeast(0), nowMs)
                else -> MusicModeFake.apply(s, path, body, nowMs)
            }
            "/queue" -> if (body["action"]?.jsonPrimitive?.contentOrNull == "play_index")
                playAt(s, s.queue.items.indexOfFirst { it.id == body["item_id"]?.jsonPrimitive?.contentOrNull }, nowMs)
                else MusicModeFake.apply(s, path, body, nowMs)
            else -> MusicModeFake.apply(s, path, body, nowMs).let { if (!it.active) idle(house) else it }
        }
        session = next
        return out.encodeToJsonElement(MusicSession.serializer(), next.copy(now = nowMs / 1000.0)).jsonObject
    }
}
