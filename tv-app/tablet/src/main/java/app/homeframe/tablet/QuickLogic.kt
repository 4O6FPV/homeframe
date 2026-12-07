package app.homeframe.tablet

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put
import java.time.LocalDate
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit

/**
 * The personal app's quick add, share, widgets and offline queue (#127,
 * docs/TABLET-APP.md "Quick add"). The pure parts, for the JVM tests; Quick.kt has
 * the Android ones. The server is backend panels/quick.py and panels/inbox.py.
 */

/** What can be added in two taps: an event, a task (a to-do with a due date), a list item, a meal. */
enum class QuickKind(val wire: String) {
    EVENT("event"), TASK("task"), TODO("todo"), MEAL("meal");

    companion object {
        /** From a shortcut's or the app's extra; a list item when it says nothing. */
        fun of(said: String?): QuickKind = entries.firstOrNull { it.wire == said } ?: TODO
    }
}

/** One choice in a list: a calendar, a list or a screen. */
data class Choice(val id: String, val name: String, val detail: String = "", val online: Boolean = true, val night: Boolean = false)

/** What Quick add and Share offer (`GET /api/agent/personal/quick`), with the defaults. */
data class QuickChoices(
    val calendars: List<Choice> = emptyList(),
    val calendar: String? = null,
    val lists: List<Choice> = emptyList(),
    val list: String? = null,
    /** The lists a task can go to, those that keep a due date first ([Choice.night] unused). */
    val taskLists: List<Choice> = emptyList(),
    val taskList: String? = null,
    /** Ids of [taskLists] that keep a due date. */
    val dueLists: Set<String> = emptySet(),
    val meals: Boolean = false,
    val slots: List<String> = listOf("breakfast", "lunch", "dinner", "side"),
    val slot: String = "dinner",
    val screens: List<Choice> = emptyList(),
    val inbox: Boolean = true,
    val showShort: Int = 60,
    val showLong: Int = 600,
    val message: MessageChoices = MessageChoices(),
) {
    /** The kinds this person may add: a Kid's phone has no calendar to add to. */
    fun kinds(known: Boolean): List<QuickKind> = if (!known) QuickKind.entries.toList() else buildList {
        if (calendars.isNotEmpty()) add(QuickKind.EVENT)
        if (taskLists.isNotEmpty()) add(QuickKind.TASK)
        if (lists.isNotEmpty()) add(QuickKind.TODO)
        if (meals) add(QuickKind.MEAL)
    }

    fun calendarName(id: String?): String? = calendars.firstOrNull { it.id == (id ?: calendar) }?.name
    fun listName(id: String?): String? = lists.firstOrNull { it.id == (id ?: list) }?.name
    fun taskListName(id: String?): String? = taskLists.firstOrNull { it.id == (id ?: taskList) }?.name
    /** Whether a task's due date reaches the list (one that keeps none adds the item alone). */
    fun keepsDue(id: String?): Boolean = (id ?: taskList) in dueLists

    companion object {
        fun from(o: JsonObject): QuickChoices {
            fun choices(key: String) = (o[key] as? JsonArray).orEmpty().mapNotNull { e ->
                val c = runCatching { e.jsonObject }.getOrNull() ?: return@mapNotNull null
                val id = c.str("id")?.takeIf { it.isNotBlank() } ?: return@mapNotNull null
                Choice(id, c.str("name") ?: id, c.str("room").orEmpty(), c.bool("online") != false, c.bool("night") == true)
            }
            val show = o.obj("show_seconds")
            val tasks = (o["task_lists"] as? JsonArray).orEmpty().mapNotNull { runCatching { it.jsonObject }.getOrNull() }
            return QuickChoices(
                calendars = choices("calendars"),
                calendar = o.str("calendar"),
                lists = choices("lists"),
                list = o.str("list"),
                taskLists = choices("task_lists"),
                taskList = o.str("task_list"),
                dueLists = tasks.filter { it.bool("due") == true }.mapNotNull { it.str("id") }.toSet(),
                meals = o.bool("meals") == true,
                slots = (o["slots"] as? JsonArray).orEmpty().mapNotNull { (it as? JsonPrimitive)?.content }.ifEmpty { listOf("breakfast", "lunch", "dinner", "side") },
                slot = o.str("slot") ?: "dinner",
                screens = choices("screens"),
                inbox = o.bool("inbox") != false,
                showShort = show?.num("short")?.toInt() ?: 60,
                showLong = show?.num("long")?.toInt() ?: 600,
                message = MessageChoices.from(o.obj("message")),
            )
        }
    }
}

/** The smart defaults: today, the next half hour, an hour long. */
object QuickDefaults {
    private val ISO = DateTimeFormatter.ISO_OFFSET_DATE_TIME

    /** The next whole half hour at least 15 minutes away (2:10 → 2:30, 2:20 → 3:00). */
    fun start(now: ZonedDateTime): ZonedDateTime {
        val floor = now.truncatedTo(ChronoUnit.HOURS).plusMinutes(if (now.minute < 30) 30 else 60)
        return if (ChronoUnit.MINUTES.between(now, floor) < 15) floor.plusMinutes(30) else floor
    }

    /** An event's `start` and `end` as the server takes them: with the phone's offset. */
    fun timed(start: ZonedDateTime, minutes: Long = 60): Pair<String, String> =
        start.withSecond(0).withNano(0).format(ISO) to start.plusMinutes(minutes).withSecond(0).withNano(0).format(ISO)

    /** An all-day event: the day, and the next (the end is exclusive). */
    fun allDay(day: LocalDate): Pair<String, String> = day.toString() to day.plusDays(1).toString()
}

/** What the server's answer to an action means for the queue. */
enum class Outcome { SENT, DROP, RETRY }

/**
 * The offline queue: what was added with no connection, sent in order when there is
 * one. Each item carries its own id (`client_id`), so the server does it once however
 * often it is sent (backend panels/quick.py `_Done`).
 */
object OutboxPolicy {
    /** A file shared to the inbox, the most kept waiting at once. */
    const val MAX_ITEMS = 100
    /** After this many failed tries over days, an item is given up (and said). */
    const val MAX_TRIES = 200

    /**
     * Sent (2xx); never as sent (a refusal or a bad request: dropped, and the person is
     * told); or later (no answer, the server busy or away, a proxy's sign-in page).
     */
    fun outcome(status: Int?): Outcome = when {
        status == null -> Outcome.RETRY
        status in 200..299 -> Outcome.SENT
        status == 408 || status == 429 -> Outcome.RETRY
        // 401: the key was revoked or a sign-in page answered; kept for when it is fixed.
        status == 401 -> Outcome.RETRY
        status in 400..499 -> Outcome.DROP
        else -> Outcome.RETRY
    }
}

/** One thing waiting to be sent. `body` is the action as `POST /api/agent/personal/do` takes it. */
data class Pending(
    val id: String,
    val kind: String,
    val label: String,
    val body: JsonObject,
    val addedAt: Long,
    val tries: Int = 0,
    /** For a share to the inbox: the copy kept in the app's files until it is sent. */
    val file: String = "",
    val mime: String = "",
) {
    fun toJson(): JsonObject = buildJsonObject {
        put("id", id); put("kind", kind); put("label", label); put("body", body)
        put("added_at", addedAt); put("tries", tries); put("file", file); put("mime", mime)
    }

    companion object {
        fun from(o: JsonObject): Pending? {
            val id = o.str("id")?.takeIf { it.isNotBlank() } ?: return null
            return Pending(id, o.str("kind").orEmpty(), o.str("label").orEmpty(), o.obj("body") ?: JsonObject(emptyMap()),
                o.num("added_at")?.toLong() ?: 0L, o.num("tries")?.toInt() ?: 0, o.str("file").orEmpty(), o.str("mime").orEmpty())
        }

        fun parseAll(text: String): List<Pending> = runCatching {
            (json.parseToJsonElement(text) as? JsonArray).orEmpty().mapNotNull { e -> (e as? JsonObject)?.let { from(it) } }
        }.getOrDefault(emptyList())

        fun writeAll(items: List<Pending>): String = buildJsonArray { items.forEach { add(it.toJson()) } }.toString()
    }
}

/** One of their chores today, for the widget. */
data class ChoreItem(val id: String, val name: String, val points: Int, val done: Boolean) {
    companion object {
        fun parseAll(e: JsonElement?): List<ChoreItem> = (e as? JsonArray).orEmpty().mapNotNull { x ->
            val o = x as? JsonObject ?: return@mapNotNull null
            val id = o.str("id")?.takeIf { it.isNotBlank() } ?: return@mapNotNull null
            ChoreItem(id, o.str("name") ?: id, o.num("points")?.toInt() ?: 0, o.bool("done") == true)
        }

        fun writeAll(items: List<ChoreItem>): String = buildJsonArray {
            items.forEach { c -> add(buildJsonObject { put("id", c.id); put("name", c.name); put("points", c.points); put("done", c.done) }) }
        }.toString()
    }
}

object ChoresView {
    /**
     * What the widget shows: the server's chores, with every tick still waiting in the
     * queue already applied, so a tick shows at once and stays until the server has it.
     * Still to do first, then the done ones.
     */
    fun shown(chores: List<ChoreItem>, queue: List<Pending>): List<ChoreItem> {
        val waiting = queue.filter { it.kind == "chore" }.associate { it.body.str("chore_id").orEmpty() to (it.body.bool("done") != false) }
        return chores.map { c -> waiting[c.id]?.let { c.copy(done = it) } ?: c }.sortedBy { it.done }
    }

    fun left(items: List<ChoreItem>): Int = items.count { !it.done }
}

/** Who is home, what is open, for the household widget. */
data class Household(val home: List<String>, val away: List<String>, val open: List<String>?, val openCount: Int) {
    companion object {
        fun from(o: JsonObject?): Household? {
            o ?: return null
            fun names(key: String) = (o[key] as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.takeIf { p -> p.isString }?.content }
            return Household(names("home").orEmpty(), names("away").orEmpty(), names("open"), o.num("open_count")?.toInt() ?: names("open")?.size ?: 0)
        }
    }
}

/** What a shared file is to Homeframe. */
enum class ShareKind { PHOTO, PDF, TEXT, OTHER;

    companion object {
        fun of(mime: String?): ShareKind = when {
            mime == null -> OTHER
            mime.lowercase().startsWith("image/") -> PHOTO
            mime.lowercase() == "application/pdf" -> PDF
            mime.lowercase().startsWith("text/") -> TEXT
            else -> OTHER
        }

        /** Shared words worth keeping: the subject (when the app sent one) above the text, trimmed. */
        fun words(subject: String?, text: String?, max: Int = 20_000): String {
            val body = text.orEmpty().trim()
            val head = subject.orEmpty().trim().takeIf { it.isNotEmpty() && !body.startsWith(it) }
            return listOfNotNull(head, body.takeIf { it.isNotEmpty() }).joinToString("\n\n").take(max)
        }
    }
}


/** Someone in the household a message can go to, as the server offers them. */
data class MessagePerson(val id: String, val name: String, val phone: Boolean, val me: Boolean)

/** A screen a message can be sent to by choice (#127): a wall, a tablet, a Frame or a TV. */
data class MessageScreen(val id: String, val name: String, val room: String, val roomName: String, val online: Boolean) {
    /** "Kitchen wall · Kitchen", or the name alone when the room says it already. */
    val label: String get() = listOf(name, roomName).filter { it.isNotBlank() }.distinct().joinToString(" · ")
}

/**
 * What a message from this phone may do (backend panels/quick.py `_message_choices`):
 * a Kid's phone sends to a person, never to a room, and does not choose the screens;
 * a Guest's sends nothing.
 */
data class MessageChoices(
    val send: Boolean = false,
    val toRooms: Boolean = false,
    val chooseScreens: Boolean = false,
    val people: List<MessagePerson> = emptyList(),
    val rooms: List<Choice> = emptyList(),
    val screens: List<MessageScreen> = emptyList(),
) {
    /** The screens offered for a message to [to]: a room's own, or any for a person. */
    fun screensFor(to: MessageTo?): List<MessageScreen> = when {
        !chooseScreens || to == null -> emptyList()
        to.room -> screens.filter { it.room == to.id }
        else -> screens
    }

    companion object {
        fun from(o: JsonObject?): MessageChoices {
            o ?: return MessageChoices()
            fun objects(key: String) = (o[key] as? JsonArray).orEmpty().mapNotNull { runCatching { it.jsonObject }.getOrNull() }
            return MessageChoices(
                send = o.bool("send") == true,
                toRooms = o.bool("to_rooms") == true,
                chooseScreens = o.bool("choose_screens") == true,
                people = objects("people").mapNotNull { p ->
                    val id = p.str("id")?.takeIf { it.isNotBlank() } ?: return@mapNotNull null
                    MessagePerson(id, p.str("name") ?: id, p.bool("phone") == true, p.bool("me") == true)
                },
                rooms = objects("rooms").mapNotNull { r ->
                    val id = r.str("id")?.takeIf { it.isNotBlank() } ?: return@mapNotNull null
                    Choice(id, r.str("name") ?: id)
                },
                screens = objects("screens").mapNotNull { x ->
                    val id = x.str("id")?.takeIf { it.isNotBlank() } ?: return@mapNotNull null
                    MessageScreen(id, x.str("name") ?: id, x.str("room").orEmpty(), x.str("room_name").orEmpty(), x.bool("online") != false)
                },
            )
        }
    }
}

/** Who a message is for: a person (`person.*`) or a room. */
data class MessageTo(val id: String, val name: String, val room: Boolean)

/** Where a message to a person goes (backend messages/route.py `Deliver`). */
enum class MessageWhere(val wire: String) { AUTO("auto"), PHONE("phone"), BOTH("both") }

/** A message being written on the phone, and the action it becomes (`POST /api/agent/personal/do`). */
data class MessageDraft(
    val to: MessageTo? = null,
    val text: String = "",
    val where: MessageWhere = MessageWhere.AUTO,
    val screens: List<String> = emptyList(),
    val urgent: Boolean = false,
) {
    /** "Their phone" has no screens, and a room has no phone: what the choices allow. */
    fun tidy(choices: MessageChoices): MessageDraft {
        val offered = choices.screensFor(to).map { it.id }.toSet()
        val how = if (to == null || to.room) MessageWhere.AUTO else where
        val on = if (how == MessageWhere.PHONE) emptyList() else screens.filter { it in offered }
        return copy(where = how, screens = on)
    }

    fun ready(): Boolean = to != null && text.isNotBlank()

    fun body(): JsonObject = buildJsonObject {
        put("kind", "message")
        put("text", text.trim().take(300))
        val t = to ?: return@buildJsonObject
        if (t.room) put("room", t.id) else {
            put("person", t.id)
            if (where != MessageWhere.AUTO) put("deliver", where.wire)
        }
        if (screens.isNotEmpty()) put("screens", buildJsonArray { screens.forEach { add(JsonPrimitive(it)) } })
        if (urgent) put("urgent", true)
    }
}

/** An album "Show a photo from the library" picks from (#122): the house's picture library's. */
data class PhotoAlbum(val id: String, val name: String, val kind: String)

/** One photo of an album: its ref, and where its small picture is (a path on the server). */
data class LibraryPhoto(val ref: String, val url: String, val taken: String)

/** A page of an album, newest first. */
data class PhotoPage(val photos: List<LibraryPhoto>, val total: Int, val offset: Int) {
    val earlier: Boolean get() = offset > 0
    val later: Boolean get() = offset + photos.size < total
}

/**
 * A photo already in the house's library, shown on a screen now (#122; backend
 * api/agent.py `agent_personal_photos`, `agent_personal_show`). Nothing is uploaded:
 * the phone names the photo and the server shows its own copy.
 */
object LibraryPhotos {
    /** One sheet of small pictures: what is decoded and held at once. */
    const val PAGE = 30
    const val NOTE_MAX = 140
    private val ALBUM = Regex("^[a-z0-9][a-z0-9_-]{0,63}$")
    private val REF = Regex("^[iubr]/[A-Za-z0-9._-]{1,128}$")

    fun albums(o: JsonObject?): List<PhotoAlbum> = (o?.get("albums") as? JsonArray).orEmpty().mapNotNull { e ->
        val a = e as? JsonObject ?: return@mapNotNull null
        val id = a.str("id")?.takeIf { ALBUM.matches(it) } ?: return@mapNotNull null
        PhotoAlbum(id, a.str("name")?.takeIf { it.isNotBlank() } ?: id, a.str("kind").orEmpty())
    }

    /** Only pictures the server's own picture route serves: never an address elsewhere. */
    fun page(o: JsonObject?): PhotoPage {
        val photos = (o?.get("photos") as? JsonArray).orEmpty().mapNotNull { e ->
            val p = e as? JsonObject ?: return@mapNotNull null
            val ref = p.str("ref")?.takeIf { REF.matches(it) } ?: return@mapNotNull null
            val url = p.str("url")?.takeIf { it.startsWith("/api/wallpapers/img/") } ?: return@mapNotNull null
            LibraryPhoto(ref, url, p.str("taken").orEmpty())
        }
        return PhotoPage(photos, maxOf(o?.num("total")?.toInt() ?: photos.size, photos.size), maxOf(o?.num("offset")?.toInt() ?: 0, 0))
    }

    /** `GET /api/agent/personal/photos/{album}`; null for an id that is not an album's. */
    fun albumPath(album: String, offset: Int, limit: Int = PAGE): String? =
        if (ALBUM.matches(album)) "/api/agent/personal/photos/$album?offset=${maxOf(offset, 0)}&limit=${limit.coerceIn(1, 120)}" else null

    /** `POST /api/agent/personal/show`, as the server takes it. */
    fun showBody(ref: String, album: String, screen: String, seconds: Int, note: String): JsonObject = buildJsonObject {
        put("ref", ref); put("album", album); put("target", "screen:$screen")
        put("seconds", seconds.coerceIn(10, 600)); put("note", note.trim().take(NOTE_MAX))
    }

    /** The screens it waits for because it is night there. */
    fun held(answer: JsonObject?): List<String> =
        (answer?.get("held") as? JsonArray).orEmpty().mapNotNull { (it as? JsonPrimitive)?.takeIf { p -> p.isString }?.content }
}
