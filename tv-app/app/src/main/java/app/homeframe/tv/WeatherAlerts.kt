package app.homeframe.tv

import java.time.OffsetDateTime
import java.time.ZonedDateTime

/**
 * Official weather alerts on this TV (#240): the one line the home screen's "Weather and house
 * alerts" and the weather screen say, from the alerts the server sent in the config
 * ([Bundle.weather_alerts]; none unless this TV's editor turned them on).
 *
 * "Winter Storm Warning · Severe · until 2:00 PM · +1 more": the first alert in effect (the
 * server sends the most severe first), how severe, until when (with the weekday when that is
 * another day), and how many more. An alert whose end has passed since the config came is left
 * out, so the line goes at its end without a new config. No Android here: the words come in as
 * [Words] (strings.xml), and the tests give their own.
 */
object WeatherAlerts {
    /** [severity]: the word for each of extreme, severe, moderate and minor; [until] and [more]
     *  are format strings ("until %1\$s", "+%1\$d more"). */
    data class Words(val severity: Map<String, String>, val until: String, val more: String)

    private val LOUD = setOf("severe", "extreme")

    private fun end(a: WeatherAlert, now: ZonedDateTime): ZonedDateTime? =
        runCatching { OffsetDateTime.parse(a.until).atZoneSameInstant(now.zone) }.getOrNull()

    /** The alerts still in effect at [now]: one with no name is no alert, one with no end stays. */
    fun inEffect(alerts: List<WeatherAlert>, now: ZonedDateTime = ZonedDateTime.now()): List<WeatherAlert> =
        alerts.filter { a -> (a.event.isNotBlank() || a.headline.isNotBlank()) && end(a, now)?.isAfter(now) != false }

    /** Whether the first alert in effect is Severe or Extreme: the line is then drawn as an alert. */
    fun loud(alerts: List<WeatherAlert>, now: ZonedDateTime = ZonedDateTime.now()): Boolean =
        inEffect(alerts, now).firstOrNull()?.severity in LOUD

    /** The line, or null with no alert in effect. [time] and [weekday] say a moment as this TV does. */
    fun line(
        alerts: List<WeatherAlert>, words: Words, now: ZonedDateTime = ZonedDateTime.now(),
        time: (ZonedDateTime) -> String = { Fmt.time(it) }, weekday: (ZonedDateTime) -> String = { Fmt.weekday(it) },
    ): String? {
        val live = inEffect(alerts, now)
        val lead = live.firstOrNull() ?: return null
        val at = end(lead, now)
        val day = if (at != null && at.toLocalDate() != now.toLocalDate()) weekday(at) + " " else ""
        return listOfNotNull(
            lead.event.ifBlank { lead.headline },
            words.severity[lead.severity],
            at?.let { words.until.format(day + time(it)) },
            if (live.size > 1) words.more.format(live.size - 1) else null,
        ).joinToString(" · ")
    }

    /** Whether [a] has more to read than its line says: its full text, or what to do. */
    fun hasText(a: WeatherAlert): Boolean = a.description.isNotBlank() || a.instruction.isNotBlank()

    /**
     * [text] as paragraphs to read at TV distance: the service's blank lines part them, and a
     * line that starts a list ("* WHAT...", "- ") starts one too. Lines inside a paragraph are
     * joined (the server already joins those it wrapped), spaces are made single.
     */
    fun paragraphs(text: String): List<String> {
        val out = mutableListOf<String>()
        val now = StringBuilder()
        fun end() { if (now.isNotBlank()) out += now.toString().trim(); now.clear() }
        for (raw in text.replace("\r\n", "\n").split('\n')) {
            val line = raw.trim().replace(Regex("\\s+"), " ")
            if (line.isEmpty()) { end(); continue }
            if (line.startsWith("* ") || line.startsWith("- ")) end()
            if (now.isNotEmpty()) now.append(' ')
            now.append(line)
        }
        end()
        return out
    }

    /** The reader's line under the alert's name: how severe, until when and who sent it. */
    fun about(
        a: WeatherAlert, words: Words, from: String, now: ZonedDateTime = ZonedDateTime.now(),
        time: (ZonedDateTime) -> String = { Fmt.time(it) }, weekday: (ZonedDateTime) -> String = { Fmt.weekday(it) },
    ): String {
        val at = end(a, now)
        val day = if (at != null && at.toLocalDate() != now.toLocalDate()) weekday(at) + " " else ""
        return listOfNotNull(
            words.severity[a.severity],
            at?.let { words.until.format(day + time(it)) },
            a.sender.takeIf { it.isNotBlank() }?.let { from.format(it) },
        ).joinToString(" · ")
    }

    /** Whether [text] is written right to left, by its first strong letter; null with none. */
    fun rightToLeft(text: String): Boolean? {
        for (c in text) when (Character.getDirectionality(c)) {
            Character.DIRECTIONALITY_LEFT_TO_RIGHT -> return false
            Character.DIRECTIONALITY_RIGHT_TO_LEFT, Character.DIRECTIONALITY_RIGHT_TO_LEFT_ARABIC -> return true
        }
        return null
    }

    /**
     * [text] held to its own direction on a screen in another: a left-to-right or right-to-left
     * mark at both ends, so a sentence in English on an Arabic TV keeps "* WHAT..." first and its
     * full stop last instead of flipped to the other end. Text with no letters is left as it is.
     */
    fun directed(text: String): String {
        val mark = when (rightToLeft(text)) { true -> "\u200F"; false -> "\u200E"; null -> return text }
        return mark + text + mark
    }
}
