package app.homeframe.tv

import kotlinx.serialization.Serializable

/*
 * A temporary grant to this TV (#126, #150, docs/PERMISSIONS.md "On a TV"): the config's
 * `access.granted`, sent only while one lasts. The TV says how long each one has left
 * (GrantUi.kt) and stops saying it at its end on its own clock, without waiting for the
 * server; the server refuses the press from that moment whatever is drawn. No Android in
 * here (unit-tested).
 */

/** One live grant to this TV: a kind of thing ([capability]) or things by name ([entities]). */
@Serializable data class AccessGrant(
    val id: String = "", val capability: String = "",
    val entities: List<String> = emptyList(), val names: Map<String, String> = emptyMap(),
    val rooms: List<String> = emptyList(), val until: String = "", val until_ms: Long = 0,
)

/** How long a grant has left: [minutes] while it is two hours or less, else the [untilMs] to say. */
data class GrantLeft(val minutes: Int?, val untilMs: Long)

object GrantLogic {
    /** Past this, "until 9:00 PM" reads better than a count of minutes. */
    const val MINUTES_MAX = 120

    /** The grants still running at [nowMs], soonest end first. */
    fun live(grants: List<AccessGrant>, nowMs: Long): List<AccessGrant> =
        grants.filter { it.until_ms > nowMs }.sortedBy { it.until_ms }

    /** Time left on [grant] at [nowMs]; null once it has ended. Minutes round up, so the
     *  last minute says "1 min left" and never "0". */
    fun left(grant: AccessGrant, nowMs: Long): GrantLeft? {
        val ms = grant.until_ms - nowMs
        if (ms <= 0) return null
        val minutes = ((ms + 59_999) / 60_000).toInt()
        return GrantLeft(if (minutes <= MINUTES_MAX) minutes else null, grant.until_ms)
    }

    /** The live grant that names [entityId] (the latest end, when several do). */
    fun forThing(grants: List<AccessGrant>, entityId: String, nowMs: Long): AccessGrant? =
        live(grants, nowMs).filter { it.capability == "things" && entityId in it.entities }.maxByOrNull { it.until_ms }

    /** What a things grant names, by the names the server sent (the id's tail without one). */
    fun thingNames(grant: AccessGrant): List<String> =
        grant.entities.map { e -> grant.names[e]?.takeIf { it.isNotBlank() } ?: e.substringAfter('.').replace('_', ' ') }

    /** The capabilities the TV has a word for; anything newer is said as "Extra access". */
    val KNOWN = setOf("lights", "switches", "fans", "covers", "climate", "media", "lists", "calendars",
        "vacuums", "cameras", "music", "things")
}
