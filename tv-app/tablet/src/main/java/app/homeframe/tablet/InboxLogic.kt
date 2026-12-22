package app.homeframe.tablet

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.util.Locale

/**
 * The household inbox on the phone (#52, docs/TABLET-APP.md "Household inbox"): the pure
 * parts, for the JVM tests; InboxReview.kt has the Android ones. The server is backend
 * api/inbox_phone.py and inbox/decide.py: it decides what this person may approve, and
 * says so per proposal (`may`), so the phone never offers a Kid a calendar event.
 */

/** What the server gave to link this person's Signal or Telegram (#136): the code, the number to send it to, a link that opens it. */
data class ChatLink(val code: String, val number: String, val link: String) {
    companion object {
        fun parse(o: JsonObject?, site: String = "https://signal.me/"): ChatLink? {
            if (o == null) return null
            val code = o.str("code")?.takeIf { it.isNotBlank() } ?: return null
            val number = o.str("bot").orEmpty()
            val link = o.str("link").orEmpty().takeIf { it.startsWith(site) }.orEmpty()
            return ChatLink(code, number, link)
        }
    }
}

/** An item with proposals waiting, from the poll: "3 things from the school flyer". */
data class InboxWaiting(val id: String, val count: Int, val headline: String) {
    companion object {
        fun parseAll(e: JsonElement?): List<InboxWaiting> = (e as? JsonArray).orEmpty().mapNotNull {
            val o = it as? JsonObject ?: return@mapNotNull null
            val id = o.str("id") ?: return@mapNotNull null
            InboxWaiting(id, o.int("count") ?: 0, o.str("headline").orEmpty())
        }
    }
}

/** When to notify: an item that is new, or that was read again and proposes more. */
object InboxNotifyPolicy {
    /** `known` is what was notified, as "id=count" entries. */
    fun fresh(waiting: List<InboxWaiting>, known: Set<String>): List<InboxWaiting> {
        val told = counts(known)
        return waiting.filter { it.count > 0 && it.count > (told[it.id] ?: 0) }
    }

    /** What to remember: the items still waiting, at the most they were notified for. */
    fun remembered(waiting: List<InboxWaiting>, known: Set<String>): Set<String> {
        val told = counts(known)
        return waiting.map { "${it.id}=${maxOf(it.count, told[it.id] ?: 0)}" }.toSet()
    }

    private fun counts(known: Set<String>): Map<String, Int> = known.mapNotNull { entry ->
        val (id, count) = entry.split("=", limit = 2).takeIf { it.size == 2 } ?: return@mapNotNull null
        count.toIntOrNull()?.let { id to it }
    }.toMap()
}

/** One proposal, as the phone shows it. */
data class InboxProposal(
    val id: String,
    val kind: String,
    val status: String,
    val title: String,
    val confidence: Double,
    val source: String,
    val who: List<String>,
    val allDay: Boolean,
    val start: String,
    val end: String,
    val location: String,
    val repeat: String,
    val due: String,
    val date: String,
    val slot: String,
    val warnings: List<String>,
    val error: String,
    /** Whether this person may approve it (a Kid: not an event). */
    val may: Boolean,
    /** Where it goes: an event's calendar, a list item's list (entity ids). */
    val calendar: String = "",
    val list: String = "",
) {
    val waiting get() = status == "proposed"

    companion object {
        fun from(o: JsonObject) = InboxProposal(
            id = o.str("id").orEmpty(), kind = o.str("kind") ?: "event", status = o.str("status") ?: "proposed",
            title = o.str("title").orEmpty(), confidence = o.num("confidence") ?: 0.6,
            source = o.str("source").orEmpty(),
            who = (o["who"] as? JsonArray).orEmpty().mapNotNull { (it as? JsonObject)?.str("name") },
            allDay = o.bool("all_day") ?: false, start = o.str("start").orEmpty(), end = o.str("end").orEmpty(),
            location = o.str("location").orEmpty(), repeat = o.str("repeat").orEmpty(),
            due = o.str("due").orEmpty(), date = o.str("date").orEmpty(), slot = o.str("slot").orEmpty(),
            warnings = (o["warnings"] as? JsonArray).orEmpty().mapNotNull { (it as? kotlinx.serialization.json.JsonPrimitive)?.content },
            error = o.str("error").orEmpty(), may = o.bool("may") ?: false,
            calendar = o.str("calendar").orEmpty(), list = o.str("list").orEmpty(),
        )
    }
}

/** One item in the inbox, with its proposals. */
data class InboxEntry(val id: String, val title: String, val note: String, val byName: String, val reading: String,
                      val proposals: List<InboxProposal>) {
    companion object {
        fun parseAll(answer: JsonObject?): List<InboxEntry> = (answer?.get("items") as? JsonArray).orEmpty().mapNotNull {
            val o = it as? JsonObject ?: return@mapNotNull null
            InboxEntry(
                id = o.str("id") ?: return@mapNotNull null, title = o.str("title").orEmpty(), note = o.str("note").orEmpty(),
                byName = o.str("by_name").orEmpty(), reading = o.str("reading") ?: "none",
                proposals = (o["proposals"] as? JsonArray).orEmpty().mapNotNull { p -> (p as? JsonObject)?.let(InboxProposal::from) },
            )
        }
    }
}

/** What the fuller edit changes beyond the title, the day and the time; null: left as it was. */
data class InboxMore(
    val location: String? = null,
    val calendar: String? = null,
    val list: String? = null,
    val slot: String? = null,
    val once: Boolean = false,
)

/** The proposals in words, and the edits the phone sends. */
object InboxWords {
    private val day = DateTimeFormatter.ofPattern("EEE, MMM d", Locale.US)
    private val clock = DateTimeFormatter.ofPattern("h:mm a", Locale.US)

    /** "Thu, Mar 12 · 6:30 PM", "Mon, Mar 9 (all day)", "Due Fri, Mar 6", "Thu, Mar 12 · dinner". */
    fun whenText(p: InboxProposal): String = runCatching {
        when (p.kind) {
            "todo" -> if (p.due.isEmpty()) "" else "Due " + LocalDate.parse(p.due).format(day)
            "meal" -> if (p.date.isEmpty()) "" else LocalDate.parse(p.date).format(day) + " · " + p.slot
            else -> if (p.allDay) LocalDate.parse(p.start.take(10)).format(day) + " (all day)"
            else OffsetDateTime.parse(p.start).let { it.format(day) + " · " + it.format(clock) }
        }
    }.getOrDefault("")

    /** How sure the reader was, in a word. */
    fun sureness(confidence: Double): String = when {
        confidence >= 0.85 -> "Sure"
        confidence >= 0.6 -> "Likely"
        else -> "Check this"
    }

    /**
     * An edit from the phone: a new title, and for an event a new day and start time
     * (wall clock; the server puts it in the house's zone), keeping its length.
     */
    fun edits(p: InboxProposal, title: String, date: LocalDate?, time: String?): JsonObject = buildJsonObject {
        put("title", title.trim())
        if (p.kind == "event" && date != null) {
            if (p.allDay) {
                val days = runCatching { ChronoUnit.DAYS.between(LocalDate.parse(p.start.take(10)), LocalDate.parse(p.end.take(10))) }
                    .getOrDefault(1L).coerceAtLeast(1L)
                put("start", date.toString())
                put("end", date.plusDays(days).toString())
            } else {
                val was = runCatching { OffsetDateTime.parse(p.start) }.getOrNull()
                val length = runCatching { ChronoUnit.MINUTES.between(was, OffsetDateTime.parse(p.end)) }.getOrDefault(60L)
                val startsAt = time ?: was?.toLocalTime()?.toString()?.take(5) ?: "09:00"
                val start = LocalDateTime.parse("${date}T$startsAt")
                put("start", start.toString())
                put("end", start.plusMinutes(length.coerceAtLeast(1L)).toString())
            }
        }
        if (p.kind == "meal" && date != null) put("date", date.toString())
        if (p.kind == "todo" && date != null) put("due", date.toString())
    }

    /**
     * The fuller edit (#136): [edits], and what else the person changed. An event's
     * place and calendar, a list item's list, a meal's slot; `once` turns an event that
     * repeats into a single one. Only what differs from the proposal is sent, so the
     * server's history says what was edited.
     */
    fun fullEdits(p: InboxProposal, title: String, date: LocalDate?, time: String?, more: InboxMore): JsonObject = buildJsonObject {
        edits(p, title, date, time).forEach { (key, value) -> put(key, value) }
        when (p.kind) {
            "event" -> {
                more.location?.trim()?.takeIf { it != p.location }?.let { put("location", it.take(255)) }
                more.calendar?.takeIf { it.isNotBlank() && it != p.calendar }?.let { put("calendar", it) }
                if (more.once && p.repeat.isNotBlank()) put("rrule", "")
            }
            "todo" -> more.list?.takeIf { it.isNotBlank() && it != p.list }?.let { put("list", it) }
            "meal" -> more.slot?.takeIf { it.isNotBlank() && it != p.slot }?.let { put("slot", it) }
        }
    }

    /** What a picker's button says: the chosen one's name, else the id made readable. */
    fun nameOf(id: String, choices: List<Choice>): String =
        choices.firstOrNull { it.id == id }?.name
            ?: id.substringAfter('.').replace('_', ' ').replaceFirstChar { it.uppercase() }

    /** The day an edit starts from: the proposal's own. */
    fun dayOf(p: InboxProposal): LocalDate? = runCatching {
        LocalDate.parse((if (p.kind == "event") p.start else if (p.kind == "meal") p.date else p.due).take(10))
    }.getOrNull()

    fun parseObject(text: String): JsonObject? = runCatching {
        kotlinx.serialization.json.Json.parseToJsonElement(text).jsonObject
    }.getOrNull()
}
