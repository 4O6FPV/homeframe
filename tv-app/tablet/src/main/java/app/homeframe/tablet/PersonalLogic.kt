package app.homeframe.tablet

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import java.text.DateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone

/**
 * One app, two uses (#90, docs/TABLET-APP.md "Phone mode"): a screen for a room (the
 * wall panel this app always was) or someone's personal app on their phone. The pure
 * parts, for the JVM tests; Personal.kt has the Android ones.
 */
object UsePolicy {
    const val ROOM = "room"
    const val PERSONAL = "personal"

    /** A served or stored use, or null for anything else. */
    fun parse(said: String?): String? = said?.takeIf { it == ROOM || it == PERSONAL }

    /**
     * What the first screen offers first: a phone is somebody's own, a tablet a room's
     * screen. Android's own line between the two is a smallest width of 600 dp.
     */
    fun suggested(smallestWidthDp: Int): String = if (smallestWidthDp in 1 until 600) PERSONAL else ROOM

    /**
     * The use this install runs as. A tablet set up before there was a choice (paired,
     * nothing stored) is a room's screen, as it always was: an update never asks again.
     * Null: nobody has chosen yet (the first screen asks).
     */
    fun current(stored: String, provisioned: Boolean, demo: Boolean): String? =
        parse(stored) ?: if (provisioned || demo) ROOM else null
}

/** A message for this phone's person, as `GET /api/agent/personal` lists it. */
data class InboxMessage(val id: String, val text: String, val from: String, val urgent: Boolean)

/** What the personal app polls for while it is closed (backend api/agent.py `agent_personal`). */
data class PersonalState(
    val use: String?,
    val person: String?,
    val messages: List<InboxMessage>,
    val nextEvent: NextEvent?,
) {
    companion object {
        fun from(o: JsonObject): PersonalState = PersonalState(
            use = UsePolicy.parse(o.str("use")),
            person = o.obj("person")?.str("name"),
            messages = (o["messages"] as? JsonArray).orEmpty().mapNotNull { e ->
                val m = runCatching { e.jsonObject }.getOrNull() ?: return@mapNotNull null
                val id = m.str("id")?.takeIf { it.isNotEmpty() } ?: return@mapNotNull null
                InboxMessage(id, m.str("text").orEmpty(), m.str("from").orEmpty(), m.bool("urgent") == true)
            },
            nextEvent = o.obj("next_event")?.let { NextEvent.from(it) },
        )
    }
}

/** The person's next event today, for the home-screen widget. */
data class NextEvent(val title: String, val startMs: Long, val allDay: Boolean, val location: String) {
    /** "9:30 AM · Clinic", "All day", or the title's time alone. */
    fun line(locale: Locale = Locale.getDefault(), zone: TimeZone = TimeZone.getDefault()): String {
        val time = if (allDay) "All day" else DateFormat.getTimeInstance(DateFormat.SHORT, locale)
            .apply { timeZone = zone }.format(Date(startMs))
        return listOf(time, location).filter { it.isNotBlank() }.joinToString(" · ")
    }

    companion object {
        fun from(o: JsonObject): NextEvent? {
            val title = o.str("title")?.takeIf { it.isNotBlank() } ?: return null
            return NextEvent(title, o.num("start_ms")?.toLong() ?: 0L, o.bool("all_day") == true, o.str("location").orEmpty())
        }
    }
}

object InboxPolicy {
    /** The most message ids remembered as already shown. */
    const val REMEMBERED = 50

    /** The messages not notified yet, oldest first (so the newest ends on top). */
    fun fresh(messages: List<InboxMessage>, notified: Set<String>): List<InboxMessage> =
        messages.filter { it.id !in notified }.reversed()

    /**
     * What to remember after notifying: every id still live (so it is never shown
     * twice), plus the newest of the rest, capped. A message that left the inbox and
     * came back is not news.
     */
    fun remembered(messages: List<InboxMessage>, notified: Set<String>): Set<String> {
        val live = messages.map { it.id }
        return (live + notified.filter { it !in live }).take(REMEMBERED).toSet()
    }
}
