package app.homeframe.tv

import java.time.Duration
import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter

/**
 * The live "what's going on at home" lines, built from HA states. Which entities each line
 * reads is the house's, from the hub (config.entities): a role that is not set has no line.
 */
object InfoPanel {
    data class Line(val text: String, val alert: Boolean = false, val icon: String = "•")

    /** Trash day's line (#136) when the server sent one and this TV shows it; null otherwise. */
    fun trash(t: TrashLine?, shown: List<String>): Line? =
        t?.text?.trim()?.takeIf { it.isNotEmpty() && "trash" in shown }?.let { Line(it, icon = "🗑") }

    /** A leave-by that is still worth showing: whose (may be empty), the time, minutes until it. */
    data class Leave(val name: String, val time: String, val mins: Long)

    private fun ts(e: EntityState?): Long? = (e?.attrs?.get("timestamp") as? Number)?.toLong()?.takeIf { it > 0 }
    private fun ago(epoch: Long): String {
        val m = Duration.between(Instant.ofEpochSecond(epoch), Instant.now()).toMinutes()
        return when { m < 60 -> "${m}m ago"; m < 24 * 60 -> "${m / 60}h ago"; else -> "${m / 1440}d ago" }
    }
    private fun known(v: String?) = v?.takeIf { it !in listOf("unknown", "unavailable", "") }

    /**
     * Today's leave-bys, while still useful: one is hidden off a workday (its works-today sensor
     * is off), once its person has left (not home), or 30 minutes after the time.
     */
    fun leaveBys(e: HouseEntities, s: Map<String, EntityState>): List<Leave> = e.leave_by.mapNotNull { l ->
        if (l.sensor.isBlank()) return@mapNotNull null
        if (l.works_today.isNotBlank() && s[l.works_today]?.state !in listOf("on", "true")) return@mapNotNull null
        if (l.person.isNotBlank() && s[l.person]?.state.let { it != null && it != "home" }) return@mapNotNull null
        val raw = known(s[l.sensor]?.state) ?: return@mapNotNull null
        val at = runCatching { java.time.LocalTime.parse(raw.uppercase(), DateTimeFormatter.ofPattern("h:mm a", java.util.Locale.US)) }.getOrNull()
            ?: runCatching { OffsetDateTime.parse(raw).atZoneSameInstant(ZoneId.systemDefault()).toLocalTime() }.getOrNull() ?: return@mapNotNull null
        val mins = Duration.between(java.time.LocalTime.now(), at).toMinutes()
        if (mins < -30) return@mapNotNull null
        val name = l.name.ifBlank { e.names[l.sensor].orEmpty() }.ifBlank { if (l.person.isBlank()) "" else e.label(l.person, s) }
        Leave(name, Fmt.time(at), mins)
    }

    /** "Sam leaves by 8:10 AM", or without a name "Leave by 8:10 AM". */
    fun leaveText(l: Leave): String = when {
        l.mins < 0 -> if (l.name.isEmpty()) "Was leaving at ${l.time}" else "${l.name} was leaving at ${l.time}"
        l.mins <= 45 -> (if (l.name.isEmpty()) "Leaving in ${l.mins} min" else "${l.name} leaves in ${l.mins} min") + " · ${l.time}"
        else -> if (l.name.isEmpty()) "Leave by ${l.time}" else "${l.name} leaves by ${l.time}"
    }

    /** An alarm's owner: its short name, else its friendly name without the word "alarm". */
    private fun alarmWho(e: HouseEntities, id: String, s: Map<String, EntityState>): String =
        e.names[id]?.takeIf { it.isNotBlank() }
            ?: e.label(id, s).replace(Regex("(?i)\\balarm\\b"), "").replace(Regex("(?i)'s\\s*$"), "").trim(' ', '-', '·', ':')

    /** Pet meals: (breakfast|dinner, window start) right now, or null outside the windows (05-12, 16-24). */
    private fun mealWindow(): Pair<String, Long>? {
        val t = java.time.ZonedDateTime.now()
        val (name, h) = when (t.hour) { in 5..11 -> "breakfast" to 5; in 16..23 -> "dinner" to 16; else -> return null }
        return name to t.withHour(h).withMinute(0).withSecond(0).toEpochSecond()
    }

    fun lines(items: List<String>, s: Map<String, EntityState>, guest: Boolean, cfg: TvConfig, room: String = ""): List<Line> {
        val e = cfg.entities
        val hour = java.time.LocalTime.now().hour
        val out = mutableListOf<Line>()
        for (item in items) when (item) {
            "people" -> if (!guest) for (p in e.people) {
                val st = s[p]?.state ?: continue
                val where = e.person_rooms[p]?.let { known(s[it]?.state) }
                out += Line(e.label(p, s) + if (st == "home") " · ${where ?: "home"}" else " · away")
            }
            "doors" -> {
                val open = buildList {
                    if (e.front_lock.isNotBlank() && s[e.front_lock]?.state == "unlocked") add("${e.names[e.front_lock] ?: "Front door"} unlocked")
                    if (e.garage_door.isNotBlank() && s[e.garage_door]?.state == "open") add("${e.names[e.garage_door] ?: "Garage"} open")
                    for (d in e.door_sensors) if (s[d]?.state == "on") add("${e.label(d, s)} open")
                }
                // all secure: only worth saying in the evening and overnight; open/unlocked always shows
                if (open.isEmpty()) { if (e.front_lock.isNotBlank() && s.containsKey(e.front_lock) && (hour >= 20 || hour < 6)) out += Line("House locked up", icon = "✓") }
                else open.forEach { out += Line(it, alert = true, icon = "!") }
            }
            "dogs" -> if (e.pets_fed.isNotBlank()) {
                val fed = ts(s[e.pets_fed]) ?: 0L
                val meal = mealWindow()
                when {
                    // a meal is due and they haven't had it
                    meal != null && fed < meal.second -> out += Line(icon = "🐾", alert = hour >= (if (meal.first == "breakfast") 8 else 18),
                        text = "${e.pet_names.ifBlank { "Pets" }}: ${meal.first} due")
                    // recently fed: say so (and by whom) for a few hours, then drop it
                    fed > 0 && Instant.now().epochSecond - fed < 3 * 3600 -> out += Line(icon = "🐾", text = "${e.pet_names.ifBlank { "Pets" }} fed ${ago(fed)}" +
                        (s[e.pets_fed_by]?.state?.takeIf { it.isNotBlank() && it != "unknown" }?.let { " by $it" } ?: ""))
                }
            }
            "packages" -> (s[e.packages]?.state?.toDoubleOrNull() ?: 0.0).let {
                if (it >= 1) out += Line(icon = "▣", alert = true, text = if (it >= 2) "${it.toInt()} packages at the door" else "Package at the door")
            }
            "laundry" -> {
                val done = e.laundry.filter { s[it]?.state == "on" }
                if (done.any { "dryer" !in it }) out += Line("Washer is done", icon = "◎")
                if (done.any { "dryer" in it }) out += Line("Dryer is done", icon = "◎")
            }
            "timers" -> {
                e.timers.mapNotNull { s[it] }.filter { it.state == "active" }.forEach { t ->
                    val ends = (t.attrs["finishes_at"] as? String)?.let { OffsetDateTime.parse(it) }
                    val mins = ends?.let { Duration.between(OffsetDateTime.now(), it).toMinutes() }
                    out += Line("${t.name.removeSuffix(" Timer")} timer" + (mins?.let { " · ${it}m left" } ?: ""), icon = "◷")
                }
                // this TV's own sleep timer, kept by the server (TvActions "sleep")
                sleepLeft(Repo.sleepEnds.value, System.currentTimeMillis())?.let { out += Line("TV sleep timer · ${it / 60}m left", icon = "◷") }
            }
            "now_playing" -> cfg.music_players.mapNotNull { s[it] }.filter { it.state == "playing" && !isTvAudio(it) }
                .distinctBy { it.attrs["media_title"] }.forEach { p ->           // a speaker group plays one song
                val title = p.attrs["media_title"] as? String ?: return@forEach
                val artist = p.attrs["media_artist"] as? String
                out += Line("$title" + (artist?.let { " · $it" } ?: "") + " · ${p.name.removeSuffix(" Speaker")}", icon = "♪")
            }
            "alerts" -> ts(s[e.severe_weather])?.let {
                if (Instant.now().epochSecond - it < 3 * 3600) out += Line("Severe weather warning", alert = true, icon = "!")
            }
            "leave_by" -> if (!guest) leaveBys(e, s).forEach { l ->
                out += Line(leaveText(l), alert = l.mins <= 10, icon = "→")
            }
            "alarms" -> e.alarms.mapNotNull { id -> ts(s[id])?.let { it to alarmWho(e, id, s) } }
                .filter { (t, _) -> t > Instant.now().epochSecond && t - Instant.now().epochSecond < 24 * 3600 }
                .sortedBy { it.first }.forEach { (t, who) ->
                    out += Line("Alarm ${OffsetDateTime.ofInstant(Instant.ofEpochSecond(t), ZoneId.systemDefault()).let(Fmt::time)}" +
                        (if (who.isNotEmpty()) "  ·  $who" else ""), icon = "⏰")
                }
            // Sunrise from sunset until it happens (tomorrow's, in the evening); hidden through the day
            // except the last 90 minutes before sunset.
            "sun" -> s["sun.sun"]?.let { sun ->
                fun at(k: String) = (sun.attrs[k] as? String)?.let { runCatching { OffsetDateTime.parse(it) }.getOrNull() }
                val rise = at("next_rising"); val set = at("next_setting")
                val local = { t: OffsetDateTime -> t.atZoneSameInstant(ZoneId.systemDefault()) }
                if (sun.state == "below_horizon" && rise != null) {
                    val tomorrow = local(rise).toLocalDate() != java.time.LocalDate.now()
                    out += Line("Sunrise ${if (tomorrow) "tomorrow " else ""}${Fmt.time(local(rise))}", icon = "◑")
                } else if (set != null && Duration.between(OffsetDateTime.now(), set).toMinutes() in 0..90) {
                    out += Line("Sunset ${Fmt.time(local(set))}", icon = "◐")
                }
            }
        }
        return out
    }
}
