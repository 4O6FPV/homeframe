package app.homeframe.tablet

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.longOrNull
import kotlinx.serialization.json.put
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZonedDateTime
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.sin

/*
 * Alarms, the native fallback (docs: the alarms contract, "Device (tablet agent) side").
 * The page rings alarms itself; the tablet keeps its own copy of the next rings so that
 * an alarm still sounds when the page is dead, the network is down or the tablet has
 * just rebooted, and each alarm's rule so that it keeps ringing however long the server
 * stays away ([AlarmRules]). Everything here is pure, so the decisions are unit-tested; the Android
 * side (AlarmScheduler, AlarmReceiver, AlarmRinging, AlarmActivity) only carries them out.
 */

/** One ring the server expects on this panel: an alarm's next occurrence (or its snoozed ring). */
data class AlarmRing(
    val id: String,
    val at: Long,
    val label: String = "",
    val snoozeMinutes: Int = 9,
    /** A sound's id in the server's library; the tablet keeps a copy of its file ([SoundCache]). */
    val sound: String = "gentle",
    /** How long it takes to rise from a whisper to [volume]. */
    val riseSeconds: Int = 60,
    /**
     * Where it ends up, 10..100 percent of the alarm stream; null when the alarm came
     * without one, which rings at this screen's alarms level ([SoundMix.alarmPeak]).
     */
    val volume: Int? = null,
) {
    /** One occurrence of one alarm. Also the scheduled PendingIntent's identity, so two rings never replace each other. */
    val key: String get() = "$id@$at"

    fun toJson(): JsonObject = buildJsonObject {
        put("id", id); put("at", at); put("label", label); put("snooze_minutes", snoozeMinutes); put("sound", sound)
        put("rise_seconds", riseSeconds); volume?.let { put("volume", it) }
    }

    companion object {
        /** A sound id as the server writes them (alarms/model.py SOUND_PATTERN); it names a cached file. */
        val SOUND_ID = Regex("^[a-z0-9][a-z0-9_-]{0,47}$")

        /** A ring off the wire; null when it has no usable id or time, so one bad entry never drops the rest. */
        fun from(o: JsonObject): AlarmRing? {
            val id = o.str("id")?.takeIf { it.isNotBlank() && it.length <= 64 } ?: return null
            val at = ((o["at"] as? JsonPrimitive)?.longOrNull ?: o.num("at")?.toLong())?.takeIf { it > 0 } ?: return null
            return AlarmRing(
                id = id,
                at = at,
                label = o.str("label").orEmpty().take(80),
                snoozeMinutes = o.int("snooze_minutes")?.coerceIn(1, 30) ?: 9,
                sound = o.str("sound")?.takeIf { SOUND_ID.matches(it) } ?: "gentle",
                riseSeconds = o.int("rise_seconds")?.coerceIn(0, 1800) ?: 60,
                volume = o.int("volume")?.coerceIn(10, 100),
            )
        }

        fun parse(text: String?): AlarmRing? =
            runCatching { from(json.parseToJsonElement(text!!).jsonObject) }.getOrNull()

        fun listToJson(rings: List<AlarmRing>): String = buildJsonArray { rings.forEach { add(it.toJson()) } }.toString()

        fun parseList(text: String?): List<AlarmRing> = runCatching {
            (json.parseToJsonElement(text!!) as JsonArray).mapNotNull { (it as? JsonObject)?.let(::from) }
        }.getOrDefault(emptyList())
    }
}

/**
 * One alarm as the server set it (#151): what the tablet needs to work out its rings
 * by itself once the served ones ([AlarmsConfig.upcoming]) have run out, for as long
 * as it stays offline. [time] ("06:30") and [days] (0 = Monday) are in the house's
 * time zone ([AlarmsConfig.zone]), not the tablet's.
 */
data class AlarmRule(
    val id: String,
    /** False for an alarm that is off, and for a one-off that has had its ring. */
    val enabled: Boolean = true,
    val hour: Int = 0,
    val minute: Int = 0,
    /** The weekdays it repeats on, 0 = Monday to 6 = Sunday; none is a one-off, which rings at [onceAt]. */
    val days: List<Int> = emptyList(),
    /** A one-off's one ring (epoch ms), worked out by the server; null when it has passed. */
    val onceAt: Long? = null,
    /** The occurrence "skip next" passes (epoch ms); null when nothing is skipped. */
    val skipAt: Long? = null,
    val label: String = "",
    val snoozeMinutes: Int = 9,
    val sound: String = "gentle",
    /** Several sounds taken in turn, a different one each day ([soundAt]); [sound] when empty. */
    val sounds: List<String> = emptyList(),
    val riseSeconds: Int = 60,
    val volume: Int? = null,
) {
    /** The sound of the ring at [at], as the server picks it (alarms/model.py sound_at). */
    fun soundAt(at: Long): String =
        if (sounds.isEmpty()) sound else sounds[Math.floorMod(Math.floorDiv(at, AlarmRules.DAY_MS), sounds.size.toLong()).toInt()]

    fun ringAt(at: Long): AlarmRing = AlarmRing(id, at, label, snoozeMinutes, soundAt(at), riseSeconds, volume)

    fun toJson(): JsonObject = buildJsonObject {
        put("id", id); put("enabled", enabled); put("time", "${hour.toString().padStart(2, '0')}:${minute.toString().padStart(2, '0')}")
        put("days", buildJsonArray { days.forEach { add(JsonPrimitive(it)) } })
        onceAt?.let { put("once_at", it) }; skipAt?.let { put("skip_at", it) }
        put("label", label); put("snooze_minutes", snoozeMinutes); put("sound", sound)
        put("sounds", buildJsonArray { sounds.forEach { add(JsonPrimitive(it)) } })
        put("rise_seconds", riseSeconds); volume?.let { put("volume", it) }
    }

    companion object {
        private val TIME = Regex("^([01]\\d|2[0-3]):([0-5]\\d)$")

        private fun ms(o: JsonObject, key: String): Long? =
            ((o[key] as? JsonPrimitive)?.takeIf { !it.isString }?.longOrNull)?.takeIf { it > 0 }

        /** A rule off the wire; null when it has no usable id or time, so one bad rule never drops the rest. */
        fun from(o: JsonObject): AlarmRule? {
            val id = o.str("id")?.takeIf { it.isNotBlank() && it.length <= 64 } ?: return null
            val time = TIME.matchEntire(o.str("time").orEmpty()) ?: return null
            val days = (o["days"] as? JsonArray).orEmpty().map { (it as? JsonPrimitive)?.takeIf { p -> !p.isString }?.intOrNull }
            // A day that is not a day makes the pattern unknown: better no rule than a wrong one.
            if (days.any { it == null || it !in 0..6 }) return null
            return AlarmRule(
                id = id,
                enabled = o.bool("enabled") ?: true,
                hour = time.groupValues[1].toInt(),
                minute = time.groupValues[2].toInt(),
                days = days.filterNotNull().distinct().sorted(),
                onceAt = ms(o, "once_at"),
                skipAt = ms(o, "skip_at"),
                label = o.str("label").orEmpty().take(80),
                snoozeMinutes = o.int("snooze_minutes")?.coerceIn(1, 30) ?: 9,
                sound = o.str("sound")?.takeIf { AlarmRing.SOUND_ID.matches(it) } ?: "gentle",
                sounds = (o["sounds"] as? JsonArray).orEmpty()
                    .mapNotNull { (it as? JsonPrimitive)?.takeIf { p -> p.isString }?.content }
                    .filter { AlarmRing.SOUND_ID.matches(it) }.take(20),
                riseSeconds = o.int("rise_seconds")?.coerceIn(0, 1800) ?: 60,
                volume = o.int("volume")?.coerceIn(10, 100),
            )
        }
    }
}

/**
 * The `alarms` block of the agent config: the rings due on this panel in the next 48 h,
 * and (contract v1.1) the alarms ringing on it right now. [ringing] is null when the
 * server does not say, which is not the same as "nothing rings": an older server must
 * never silence a native ring.
 *
 * Since #151 the server also sends each alarm's rule ([rules], in the house's [zone]),
 * and says how far ahead [upcoming] reaches ([coveredMs]). [rules] is null from a
 * server that does not send them: then [upcoming] is all the tablet has, as before.
 */
data class AlarmsConfig(
    val revision: Int = 0,
    val upcoming: List<AlarmRing> = emptyList(),
    val ringing: List<String>? = null,
    val rules: List<AlarmRule>? = null,
    /** The house's time zone, an IANA name ("America/Chicago"); the rules' times are in it. */
    val zone: String? = null,
    /** How far past a reply [upcoming] reaches: within it the served rings are the whole truth. */
    val coveredMs: Long = DEFAULT_COVERED_MS,
) {
    fun toJson(): JsonObject = buildJsonObject {
        put("revision", revision)
        put("upcoming", buildJsonArray { upcoming.forEach { add(it.toJson()) } })
        ringing?.let { r -> put("ringing", buildJsonArray { r.forEach { add(JsonPrimitive(it)) } }) }
        rules?.let { r ->
            put("rules", buildJsonArray { r.forEach { add(it.toJson()) } })
            zone?.let { put("zone", it) }
            put("covered_ms", coveredMs)
        }
    }

    override fun toString(): String =
        "AlarmsConfig(revision=$revision, upcoming=${upcoming.size}, ringing=${ringing?.size}, rules=${rules?.size})"

    companion object {
        /** The server sends at most a couple of days of rings; a cap keeps a bad reply from scheduling hundreds. */
        const val MAX_RINGS = 50
        /** The server has at most 50 alarms (alarms/model.py MAX_ALARMS). */
        const val MAX_RULES = 50
        const val DEFAULT_COVERED_MS = 48 * 60 * 60_000L

        fun from(o: JsonObject): AlarmsConfig {
            // Rules whose zone this tablet cannot look up are no use: without them it
            // keeps to the served rings, which is what an older server gives it anyway.
            val zone = o.str("zone")?.takeIf { AlarmRules.zoneOf(it) != null }
            val rules = (o["rules"] as? JsonArray)?.takeIf { zone != null }
                ?.mapNotNull { (it as? JsonObject)?.let(AlarmRule::from) }
                ?.distinctBy { it.id }?.take(MAX_RULES)
            return AlarmsConfig(
                revision = o.int("revision") ?: 0,
                upcoming = (o["upcoming"] as? JsonArray).orEmpty()
                    .mapNotNull { (it as? JsonObject)?.let(AlarmRing::from) }
                    .distinctBy { it.key }.sortedBy { it.at }.take(MAX_RINGS),
                ringing = (o["ringing"] as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.takeIf { p -> p.isString }?.content }?.distinct(),
                rules = rules,
                zone = zone.takeIf { rules != null },
                coveredMs = (o.num("covered_ms")?.toLong() ?: DEFAULT_COVERED_MS)
                    .coerceIn(60 * 60_000L, 7 * 24 * 60 * 60_000L).takeIf { rules != null } ?: DEFAULT_COVERED_MS,
            )
        }

        fun parse(text: String?): AlarmsConfig? = runCatching { from(json.parseToJsonElement(text!!).jsonObject) }.getOrNull()
    }
}

/**
 * The rings an offline tablet works out from the alarms' rules (#151), so it keeps
 * ringing after the served 48 hours have run out, for as long as the server is away.
 *
 * The line between the two is in time. Up to [AlarmsConfig.coveredMs] after the last
 * reply, the served rings are the whole truth: the server knows who is away, what was
 * snoozed and which occurrence it has already dealt with, and the tablet does not. Past
 * that line the rules ring. With the server answering the line moves ahead with every
 * reply, so a ring from a rule is always replaced by the served one (the same key, the
 * same alarm in AlarmManager) two days before it goes off. What the server cannot say
 * that far ahead is who will be home: a "skip when away" alarm rings past the line.
 *
 * The times match the server's (alarms/schedule.py): a wall-clock time on a date in
 * the house's zone, the time the clock skips in spring taken an hour later, and the
 * first of the two when the clock goes back, so the tablet's key for an occurrence is
 * the server's and a ring is never set, or rung, twice.
 */
object AlarmRules {
    const val DAY_MS = 24 * 60 * 60_000L
    /**
     * How many rings ahead are set for each repeating alarm. Every ring that goes off
     * (and every boot or clock change) plans again, so a few are enough to never run
     * out; more would only fill AlarmManager.
     */
    const val PER_ALARM = 3
    /** A skipped occurrence can put the next one two weeks off; the walk gives up well past that. */
    const val WALK_DAYS = 28L
    /**
     * The rules start this much before the line: the tablet's clock and the server's
     * differ a little, and a ring neither side claims would be lost if the network
     * went right then. One both claim has one key, so it is set once.
     */
    const val EDGE_MS = 5 * 60_000L

    fun zoneOf(name: String?): ZoneId? = runCatching { ZoneId.of(name!!) }.getOrNull()

    /**
     * [hour]:[minute] on [day] in [zone], epoch ms. `ofLocal` without a preferred offset
     * moves a time in the spring gap later by the gap and takes the earlier offset in
     * the autumn overlap, which is what the server's `fold=0` does.
     */
    fun atOn(day: LocalDate, hour: Int, minute: Int, zone: ZoneId): Long =
        ZonedDateTime.ofLocal(day.atTime(hour, minute), zone, null).toInstant().toEpochMilli()

    /** The next [count] times [rule] rings strictly after [after], the skipped one left out. */
    fun occurrences(rule: AlarmRule, after: Long, zone: ZoneId, count: Int = PER_ALARM): List<Long> {
        if (!rule.enabled || count <= 0) return emptyList()
        if (rule.days.isEmpty()) return listOfNotNull(rule.onceAt?.takeIf { it > after && it != rule.skipAt })
        // From the day before: near midnight the house's date and the instant's can differ.
        val start = Instant.ofEpochMilli(after).atZone(zone).toLocalDate().minusDays(1)
        val out = ArrayList<Long>(count)
        for (offset in 0L..WALK_DAYS) {
            val day = start.plusDays(offset)
            if (day.dayOfWeek.value - 1 !in rule.days) continue
            val at = atOn(day, rule.hour, rule.minute, zone)
            if (at <= after || at == rule.skipAt) continue
            out.add(at)
            if (out.size == count) break
        }
        return out
    }

    /**
     * The rings worked out from [cfg]'s rules: those past what the server's list covered
     * when it was last heard ([syncedAt], on this tablet's clock). None without rules or
     * a zone (an older server): then the served rings are all there is.
     */
    fun rings(cfg: AlarmsConfig?, syncedAt: Long, now: Long): List<AlarmRing> {
        val rules = cfg?.rules ?: return emptyList()
        val zone = zoneOf(cfg.zone) ?: return emptyList()
        // A reply "heard" in the future is a clock that was set back since: count it as now.
        val line = minOf(syncedAt, now) + cfg.coveredMs - EDGE_MS
        val after = maxOf(line, now - AlarmPlan.LATE_MS)
        return rules.flatMap { rule -> occurrences(rule, after, zone).map(rule::ringAt) }
            .sortedBy { it.at }.take(AlarmsConfig.MAX_RINGS)
    }

    /** Everything the tablet should ring as far as the server's word goes: its list, then the rules. */
    fun expected(cfg: AlarmsConfig?, syncedAt: Long, now: Long): List<AlarmRing> =
        (cfg?.upcoming.orEmpty() + rings(cfg, syncedAt, now)).distinctBy { it.key }
}

/** Which rings to put in AlarmManager, and which to take out. */
object AlarmPlan {
    /**
     * A ring this far in the past is still rung: AlarmManager fires a past time at once,
     * which covers a tablet that boots (or gets its config) a minute after the alarm.
     */
    const val LATE_MS = 5 * 60_000L
    /** A local snooze and the server's snoozed ring this close together are the same ring. */
    const val SAME_RING_MS = 2 * 60_000L
    /** Fired keys are remembered this long: longer than any ring the server still lists. */
    const val FIRED_MEMORY_MS = 3 * 24 * 60 * 60_000L
    /** Past the window, how far ahead a ring may be and still count as gone off (delivery and clock jitter). */
    const val FIRED_AHEAD_SLACK_MS = 60_000L

    /**
     * What should be set: the server's rings, plus our own snoozes the server has not
     * confirmed yet (it may not have heard of them: offline), minus anything that already
     * fired (a stale list from before the ring must not ring it twice) and anything too old.
     */
    fun wanted(server: List<AlarmRing>, snoozes: List<AlarmRing>, fired: Set<String>, now: Long): List<AlarmRing> {
        val own = snoozes.filter { s -> server.none { confirms(it, s) } }
        return (server + own)
            .filter { it.key !in fired && it.at >= now - LATE_MS }
            .distinctBy { it.key }
            .sortedBy { it.at }
    }

    /**
     * Whether a served ring is the server's copy of our snooze [s]: the same alarm, about
     * the same time, and after the press. The ring that was snoozed is never its own
     * snooze: with a one-minute snooze it lies within [SAME_RING_MS] of it, and taking it
     * for the snooze dropped the snooze, so it never rang again (#86).
     */
    fun confirms(served: AlarmRing, s: AlarmRing): Boolean =
        served.id == s.id && abs(served.at - s.at) <= SAME_RING_MS &&
            served.at > s.at - s.snoozeMinutes * 60_000L

    /**
     * Rings set here that the server's list dropped because it now rings them itself
     * (ringing rings leave `upcoming`): still due here. A server a second ahead of the
     * tablet took them out before they went off, and then nothing on the tablet asked
     * whether the page was ringing, or woke the screen for it (#86).
     */
    fun stillDue(scheduled: List<AlarmRing>, ringing: List<String>?, fired: Set<String>, now: Long): List<AlarmRing> =
        scheduled.filter { it.id in ringing.orEmpty() && it.key !in fired && it.at in (now - LATE_MS)..(now + SAME_RING_MS) }

    data class Diff(val schedule: List<AlarmRing>, val cancel: List<String>)

    /**
     * From what is set to what is wanted. A ring whose label or snooze changed is set
     * again (its extras change); [everything] sets all of them again, after a boot or an
     * update, when AlarmManager has forgotten what we had.
     */
    fun diff(scheduled: List<AlarmRing>, wanted: List<AlarmRing>, everything: Boolean = false): Diff {
        val wantedKeys = wanted.map { it.key }.toSet()
        return Diff(
            schedule = if (everything) wanted else wanted.filter { it !in scheduled },
            cancel = scheduled.map { it.key }.filter { it !in wantedKeys }.distinct().sorted(),
        )
    }

    /**
     * Old keys go, and so do keys of rings still ahead: a ring goes off at most a window
     * before its time ([AlarmTiming.WINDOW_MS]), so one further ahead was marked under a
     * clock that has since been set back (a wrong date at boot, then the right one). Kept,
     * it would never be set again and the alarm would stay silent.
     */
    fun pruneFired(fired: Set<String>, now: Long): Set<String> =
        fired.filter { k ->
            atOf(k)?.let { it > now - FIRED_MEMORY_MS && it <= now + AlarmTiming.WINDOW_MS + FIRED_AHEAD_SLACK_MS } ?: false
        }.toSet()

    /** Our snoozes, once rung or long past, are done with. */
    fun pruneSnoozes(snoozes: List<AlarmRing>, fired: Set<String>, now: Long): List<AlarmRing> =
        snoozes.filter { it.key !in fired && it.at >= now - LATE_MS }

    fun snoozed(ring: AlarmRing, now: Long): AlarmRing = ring.copy(at = now + ring.snoozeMinutes * 60_000L)

    fun atOf(key: String): Long? = key.substringAfterLast('@', "").toLongOrNull()
}

/** The page and the native ring: only one of them sounds, and the page wins. */
object AlarmPolicy {
    /**
     * With the server answering, the page gets this long past the alarm time to start
     * ringing before the tablet rings itself: the server rings within a second and the
     * page's sound starts a moment later. It used to be 20 s for every ring, which kept a
     * tablet with no server silent for 20 s (#86).
     */
    const val PAGE_GRACE_MS = 8_000L
    /** How often the page is asked during that grace. */
    const val PAGE_ASK_EVERY_MS = 1_000L
    /**
     * At the alarm time the tablet asks the server whether it is there; no answer in this
     * long is a server that is not going to ring the page either.
     */
    const val PROBE_MS = 2_500L
    /** A heartbeat answered this recently says the server is there; older says nothing. */
    const val REACH_FRESH_MS = 2 * 60_000L
    /** How long to wait for the page to answer; a hung renderer never does. */
    const val ASK_TIMEOUT_MS = 3_000L
    /** While native rings, how often to look whether the page has started (network back). */
    const val POLL_MS = 3_000L
    /** The server auto-dismisses after 30 minutes; native gives up at the same point. */
    const val RING_LIMIT_MS = 30 * 60_000L
    /** A ring delivered this late (the tablet was off) is not worth waking anyone for. */
    const val STALE_MS = 10 * 60_000L

    /**
     * What the page says is ringing, from evaluateJavascript's answer (JSON of the
     * value): the ids, or null when there was no page, no answer or no array.
     */
    fun pageRinging(answer: String?): Set<String>? = runCatching {
        (json.parseToJsonElement(answer!!) as JsonArray).mapNotNull { (it as? JsonPrimitive)?.content }.toSet()
    }.getOrNull()

    /** Ring natively unless the page says it is ringing this alarm. Silence from the page is not ringing. */
    fun nativeShouldRing(id: String, answer: String?): Boolean = id !in pageRinging(answer).orEmpty()

    /** While native rings: stop once the page rings the same alarm. */
    fun pageWins(id: String, answer: String?): Boolean = !nativeShouldRing(id, answer)

    /** While native rings, how often to ask the server whether the alarm still rings (contract v1.1). */
    const val SERVER_POLL_MS = 10_000L

    /**
     * The server's config reply says this alarm no longer rings here: dismissed or snoozed
     * on another panel or the page. Only a reply that names its ringing set counts; no
     * reply (offline) or a server that does not say keeps the ring going.
     */
    fun serverEnded(id: String, config: JsonObject?): Boolean {
        val ringing = config?.obj("alarms")?.let { AlarmsConfig.from(it).ringing } ?: return false
        return id !in ringing
    }

    /**
     * A ring arriving while [current] rings: it waits its turn rather than cutting the first
     * one off. The same alarm again (a re-delivered ring) is not queued twice.
     * Returns what rings now and what waits.
     */
    fun arrive(current: AlarmRing?, waiting: List<AlarmRing>, incoming: AlarmRing): Pair<AlarmRing, List<AlarmRing>> = when {
        current == null -> incoming to waiting
        incoming.id == current.id || waiting.any { it.id == incoming.id } -> current to waiting
        else -> current to waiting + incoming
    }

    /**
     * After a ring ends, the next one waiting, skipping any that waited past the ring limit
     * (the server has timed them out by then). Returns it (or null) and what still waits.
     */
    fun next(waiting: List<AlarmRing>, now: Long): Pair<AlarmRing?, List<AlarmRing>> {
        val live = waiting.filter { now - it.at < RING_LIMIT_MS }
        return live.firstOrNull() to live.drop(1)
    }

    enum class Who { PAGE, NATIVE, WAIT }

    /**
     * Who rings an alarm that is due, asked every [PAGE_ASK_EVERY_MS] from the alarm time:
     * the page once it says it rings it; the tablet at once when the server is away (no
     * recent heartbeat, or the probe at the alarm time failed or took longer than
     * [PROBE_MS]: with no server the page never rings); else the tablet once the page has
     * had [PAGE_GRACE_MS]. [probe] is null while the probe has not answered.
     */
    fun who(pageRings: Boolean, waitedMs: Long, recentlyUp: Boolean, probe: Boolean?): Who = when {
        pageRings -> Who.PAGE
        !recentlyUp || probe == false -> Who.NATIVE
        probe == null && waitedMs >= PROBE_MS -> Who.NATIVE
        waitedMs >= PAGE_GRACE_MS -> Who.NATIVE
        else -> Who.WAIT
    }

    /** Whether the server answered recently, from the client's last answer and last failure. */
    fun recentlyUp(lastOk: Long, lastFail: Long, now: Long): Boolean =
        lastOk > 0 && lastOk >= lastFail && now - lastOk <= REACH_FRESH_MS

    /** Alarms the server says ring here that it did not say last time: the glass wakes for them. */
    fun newlyRinging(before: Set<String>, ringing: List<String>?): Set<String> =
        ringing.orEmpty().toSet() - before

    fun tooLate(at: Long, now: Long): Boolean = now - at > STALE_MS

    /**
     * The page's offline snoozes (`[{id, at}]`, `at` on the tablet's clock) as rings the
     * tablet sets itself, so a snooze pressed on the board with the server away still rings
     * with the screen asleep (#86). Each takes the label and sound of the served ring of the
     * same alarm. Null when the page did not say (no page, an older page): keep what we had.
     */
    fun pageSnoozes(answer: String?, served: List<AlarmRing>): List<AlarmRing>? = runCatching {
        (json.parseToJsonElement(answer!!) as JsonArray).mapNotNull { e ->
            val o = e as? JsonObject ?: return@mapNotNull null
            val id = o.str("id")?.takeIf { it.isNotBlank() && it.length <= 64 } ?: return@mapNotNull null
            val at = o.num("at")?.toLong()?.takeIf { it > 0 } ?: return@mapNotNull null
            (served.firstOrNull { it.id == id } ?: AlarmRing(id, at)).copy(at = at)
        }.take(AlarmsConfig.MAX_RINGS)
    }.getOrNull()

    /** The script that reads the page's offline snoozes; an array, or null. */
    const val SNOOZES_SCRIPT =
        "(function(){var s=window.__homeframeAlarmSnoozed;return Array.isArray(s)?s:null})()"

    /**
     * The script that tells the page which alarms the tablet answered with a press still
     * on its way (`window.__homeframeAlarmAnswered`, and a `homeframe-alarm-answered`
     * event): the page does not ring them while the server has not heard yet, so a
     * dismiss taken here offline does not ring on the board for a second on reconnect
     * until the queued press lands (#97).
     */
    fun answeredScript(ids: Collection<String>): String {
        val list = buildJsonArray { ids.sorted().forEach { add(JsonPrimitive(it)) } }
        return "window.__homeframeAlarmAnswered=$list;" +
            "window.dispatchEvent(new CustomEvent('homeframe-alarm-answered'))"
    }

    /** The script that reads the page's ringing set; an array of strings, or null. */
    const val ASK_SCRIPT =
        "(function(){var r=window.__homeframeAlarmRinging;return Array.isArray(r)?r.map(String):null})()"
}

/**
 * When the tablet may not set exact alarms (the Play build on Android 14 and later until
 * "Alarms and reminders" is allowed), Android delivers an inexact alarm up to minutes
 * late: a ring 64 s late on the Android 16 emulator (#86). Then each ring is two alarms:
 * one in a window that ends at the ring, after which the app waits for the minute itself
 * under a wake lock ([AlarmWait]), and an allow-while-idle one at the ring as the backup
 * if the app was killed meanwhile. The first to ring it marks it fired; the other is
 * ignored.
 */
object AlarmTiming {
    /** Android's shortest window for an app without exact alarms (AlarmManager.setWindow). */
    const val WINDOW_MS = 10 * 60_000L
    /** An early delivery this close to the ring is rung at once rather than waited for. */
    const val ON_TIME_MS = 1_000L

    /** The window's start: [WINDOW_MS] before the ring, or now for a ring sooner than that. */
    fun windowStart(at: Long, now: Long): Long = maxOf(now, at - WINDOW_MS)

    /** How long an early delivery waits for the ring; 0 rings it now. */
    fun waitMs(at: Long, now: Long): Long = (at - now).takeIf { it > ON_TIME_MS } ?: 0L
}

/** The native ring's loudness: from a whisper to full over a minute, so nobody is blasted awake. */
object AlarmVolume {
    const val RAMP_MS = 60_000L
    const val START = 0.05f

    /**
     * The player's volume (0..1, on top of the alarm stream's) [elapsedMs] into the ring.
     * Squared, because loudness is heard roughly logarithmically: a linear ramp sounds
     * loud almost at once and then barely changes.
     */
    fun at(elapsedMs: Long, rampMs: Long = RAMP_MS, peak: Float = 1f): Float {
        val top = peak.coerceIn(START, 1f)
        if (rampMs <= 0 || elapsedMs >= rampMs) return top
        if (elapsedMs <= 0) return START
        val t = elapsedMs.toFloat() / rampMs
        return START + (top - START) * t * t
    }

    /**
     * A muted alarm stream would make the fallback silent, which is worse than no
     * fallback: raise it to half for the ring (restored afterwards). Any level somebody
     * chose on purpose is left alone. Null means leave it.
     */
    fun streamFloor(current: Int, max: Int): Int? = if (max > 0 && current <= 0) (max + 1) / 2 else null
}

/** The fallback sound when the tablet has no alarm sound: two short beeps a second, as a PCM loop. */
object AlarmTone {
    const val HZ = 880.0

    fun samples(rate: Int = 44_100): ShortArray {
        val out = ShortArray(rate)
        val beep = (rate * 0.15).toInt()
        val fade = rate / 200
        for (start in listOf(0, (rate * 0.25).toInt())) {
            for (i in 0 until beep) {
                // A few milliseconds of fade at both ends, so the beeps do not click.
                val env = minOf(1.0, i.toDouble() / fade, (beep - i).toDouble() / fade)
                out[start + i] = (sin(2 * PI * HZ * i / rate) * env * 0.8 * Short.MAX_VALUE).toInt().toShort()
            }
        }
        return out
    }
}

/** A Snooze or Dismiss pressed on the native ring, waiting to reach the server. */
data class AlarmAction(val id: String, val kind: String, val atMs: Long) {
    fun toJson(): JsonObject = buildJsonObject { put("id", id); put("kind", kind); put("at", atMs) }
}

/**
 * The offline queue: presses are kept until the server has taken them, and sent again
 * after the next heartbeat that reached it.
 */
object AlarmQueue {
    const val SNOOZE = "snooze"
    const val DISMISS = "dismiss"
    /** The server auto-dismisses a ring after 30 minutes; a press much older than that means nothing. */
    const val MAX_AGE_MS = 6 * 60 * 60_000L

    /** A dismiss supersedes anything queued for the same alarm; a second snooze replaces the first. */
    fun add(queue: List<AlarmAction>, a: AlarmAction): List<AlarmAction> =
        queue.filterNot { it.id == a.id && (a.kind == DISMISS || it.kind == a.kind) } + a

    fun prune(queue: List<AlarmAction>, now: Long): List<AlarmAction> = queue.filter { now - it.atMs in 0..MAX_AGE_MS }

    fun remove(queue: List<AlarmAction>, a: AlarmAction): List<AlarmAction> = queue.filterNot { it == a }

    /**
     * Whether a reply ends the matter. A success does; so does a 404 or 409 (the alarm is
     * gone, or no longer ringing: retrying cannot change that). No answer, a rejected
     * token or a busy server is worth another try.
     */
    fun settled(code: Int?): Boolean =
        code != null && (code in 200..299 || (code in 400..499 && code !in setOf(401, 403, 408, 429)))

    fun toJson(queue: List<AlarmAction>): String = buildJsonArray { queue.forEach { add(it.toJson()) } }.toString()

    fun parse(text: String?): List<AlarmAction> = runCatching {
        (json.parseToJsonElement(text!!) as JsonArray).mapNotNull { e ->
            val o = e as? JsonObject ?: return@mapNotNull null
            val id = o.str("id") ?: return@mapNotNull null
            val kind = o.str("kind")?.takeIf { it == SNOOZE || it == DISMISS } ?: return@mapNotNull null
            AlarmAction(id, kind, (o["at"] as? JsonPrimitive)?.longOrNull ?: return@mapNotNull null)
        }
    }.getOrDefault(emptyList())
}
