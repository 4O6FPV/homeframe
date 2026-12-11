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
}
