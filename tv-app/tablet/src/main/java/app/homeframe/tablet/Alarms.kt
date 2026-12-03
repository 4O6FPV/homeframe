package app.homeframe.tablet

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.longOrNull
import kotlinx.serialization.json.put
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.sin

/*
 * Alarms, the native fallback (docs: the alarms contract, "Device (tablet agent) side").
 * The page rings alarms itself; the tablet keeps its own copy of the next rings so that
 * an alarm still sounds when the page is dead, the network is down or the tablet has
 * just rebooted. Everything here is pure, so the decisions are unit-tested; the Android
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
 * The `alarms` block of the agent config: the rings due on this panel in the next 48 h,
 * and (contract v1.1) the alarms ringing on it right now. [ringing] is null when the
 * server does not say, which is not the same as "nothing rings": an older server must
 * never silence a native ring.
 */
data class AlarmsConfig(
    val revision: Int = 0,
    val upcoming: List<AlarmRing> = emptyList(),
    val ringing: List<String>? = null,
) {
    fun toJson(): JsonObject = buildJsonObject {
        put("revision", revision)
        put("upcoming", buildJsonArray { upcoming.forEach { add(it.toJson()) } })
        ringing?.let { r -> put("ringing", buildJsonArray { r.forEach { add(JsonPrimitive(it)) } }) }
    }

    override fun toString(): String = "AlarmsConfig(revision=$revision, upcoming=${upcoming.size}, ringing=${ringing?.size})"

    companion object {
        /** The server sends at most a couple of days of rings; a cap keeps a bad reply from scheduling hundreds. */
        const val MAX_RINGS = 50

        fun from(o: JsonObject): AlarmsConfig = AlarmsConfig(
            revision = o.int("revision") ?: 0,
            upcoming = (o["upcoming"] as? JsonArray).orEmpty()
                .mapNotNull { (it as? JsonObject)?.let(AlarmRing::from) }
                .distinctBy { it.key }.sortedBy { it.at }.take(MAX_RINGS),
            ringing = (o["ringing"] as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.takeIf { p -> p.isString }?.content }?.distinct(),
        )

        fun parse(text: String?): AlarmsConfig? = runCatching { from(json.parseToJsonElement(text!!).jsonObject) }.getOrNull()
    }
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

    fun pruneFired(fired: Set<String>, now: Long): Set<String> =
        fired.filter { k -> atOf(k)?.let { it > now - FIRED_MEMORY_MS } ?: false }.toSet()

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
