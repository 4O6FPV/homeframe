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

/** What can be added in two taps: an event, a list item, a meal. */
enum class QuickKind(val wire: String) {
    EVENT("event"), TODO("todo"), MEAL("meal");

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
    val meals: Boolean = false,
    val slots: List<String> = listOf("breakfast", "lunch", "dinner", "side"),
    val slot: String = "dinner",
    val screens: List<Choice> = emptyList(),
    val inbox: Boolean = true,
    val showShort: Int = 60,
    val showLong: Int = 600,
) {
    /** The kinds this person may add: a Kid's phone has no calendar to add to. */
    fun kinds(known: Boolean): List<QuickKind> = if (!known) QuickKind.entries.toList() else buildList {
        if (calendars.isNotEmpty()) add(QuickKind.EVENT)
        if (lists.isNotEmpty()) add(QuickKind.TODO)
        if (meals) add(QuickKind.MEAL)
    }

    fun calendarName(id: String?): String? = calendars.firstOrNull { it.id == (id ?: calendar) }?.name
    fun listName(id: String?): String? = lists.firstOrNull { it.id == (id ?: list) }?.name

    companion object {
        fun from(o: JsonObject): QuickChoices {
            fun choices(key: String) = (o[key] as? JsonArray).orEmpty().mapNotNull { e ->
                val c = runCatching { e.jsonObject }.getOrNull() ?: return@mapNotNull null
                val id = c.str("id")?.takeIf { it.isNotBlank() } ?: return@mapNotNull null
                Choice(id, c.str("name") ?: id, c.str("room").orEmpty(), c.bool("online") != false, c.bool("night") == true)
            }
            val show = o.obj("show_seconds")
            return QuickChoices(
                calendars = choices("calendars"),
                calendar = o.str("calendar"),
                lists = choices("lists"),
                list = o.str("list"),
                meals = o.bool("meals") == true,
                slots = (o["slots"] as? JsonArray).orEmpty().mapNotNull { (it as? JsonPrimitive)?.content }.ifEmpty { listOf("breakfast", "lunch", "dinner", "side") },
                slot = o.str("slot") ?: "dinner",
                screens = choices("screens"),
                inbox = o.bool("inbox") != false,
                showShort = show?.num("short")?.toInt() ?: 60,
                showLong = show?.num("long")?.toInt() ?: 600,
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
enum class ShareKind { PHOTO, PDF, OTHER;

    companion object {
        fun of(mime: String?): ShareKind = when {
            mime == null -> OTHER
            mime.lowercase().startsWith("image/") -> PHOTO
            mime.lowercase() == "application/pdf" -> PDF
            else -> OTHER
        }
    }
}
