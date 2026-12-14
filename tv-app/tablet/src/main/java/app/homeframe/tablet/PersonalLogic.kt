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
    /** The house's address away from home, "" for none (backend core/public_url.py). */
    val publicUrl: String = "",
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
            publicUrl = o.str("public_url")?.takeIf { it.startsWith("https://") }.orEmpty(),
        )
    }
}

/**
 * One of the person's latest messages, for the messages widget (#241): the poll's
 * `recent_messages` with `widgets=messages` (backend panels/personal.py `recent_messages`).
 * [live]: not seen yet anywhere, so a tap opens it and marks it seen, as its notification
 * does; a seen one only opens the app.
 */
data class RecentMessage(
    val id: String,
    val text: String,
    val from: String,
    val urgent: Boolean,
    val sentMs: Long,
    val live: Boolean,
) {
    /** "9:30 AM" today, else "Mon" within the week, else a short date. */
    fun time(nowMs: Long, locale: Locale = Locale.getDefault(), zone: TimeZone = TimeZone.getDefault()): String {
        if (sentMs <= 0L) return ""
        fun day(ms: Long) = java.util.Calendar.getInstance(zone, locale).apply { timeInMillis = ms }
            .let { it.get(java.util.Calendar.YEAR) * 1000 + it.get(java.util.Calendar.DAY_OF_YEAR) }
        val format = when {
            day(sentMs) == day(nowMs) -> DateFormat.getTimeInstance(DateFormat.SHORT, locale)
            nowMs - sentMs < 6 * 86_400_000L -> java.text.SimpleDateFormat("EEE", locale)
            else -> DateFormat.getDateInstance(DateFormat.SHORT, locale)
        }
        return format.apply { timeZone = zone }.format(Date(sentMs))
    }

    companion object {
        /** How many rows the widget has. */
        const val SHOWN = 3

        /**
         * The kept `recent_messages` JSON with this message seen (opened from its link):
         * no longer new on the widget before the next poll says so. Anything else as it was.
         */
        fun markSeen(kept: String, id: String): String {
            val rows = runCatching { json.parseToJsonElement(kept) as? JsonArray }.getOrNull() ?: return kept
            return JsonArray(rows.map { el ->
                val o = el as? JsonObject
                if (o != null && o.str("id") == id) JsonObject(o + ("live" to kotlinx.serialization.json.JsonPrimitive(false))) else el
            }).toString()
        }

        fun parseAll(e: kotlinx.serialization.json.JsonElement?): List<RecentMessage> =
            (e as? JsonArray).orEmpty().mapNotNull { el ->
                val m = runCatching { el.jsonObject }.getOrNull() ?: return@mapNotNull null
                val id = m.str("id")?.takeIf { it.isNotEmpty() } ?: return@mapNotNull null
                val text = m.str("text")?.takeIf { it.isNotBlank() } ?: return@mapNotNull null
                RecentMessage(id, text, m.str("from").orEmpty(), m.bool("urgent") == true,
                    ((m.num("sent_at") ?: 0.0) * 1000).toLong(), m.bool("live") == true)
            }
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

/**
 * Checks for messages soon after the app was used, without a push service: Android's
 * job scheduler runs the periodic check every 15 minutes at best, so for a while after
 * the person opened or left the app a one-shot check is set again and again, each a
 * short wait after the last ([PersonalJob.followUp]). Then only the periodic one is left.
 */
object FollowUpPolicy {
    /** Every minute for the first ten minutes after use... */
    const val FAST_MS = 60_000L
    const val FAST_FOR_MS = 10 * 60_000L
    /** ...then every three minutes until half an hour after use. */
    const val SLOW_MS = 3 * 60_000L
    const val WINDOW_MS = 30 * 60_000L

    /** How long until the next check, or null: long enough since use, the periodic one will do. */
    fun nextDelayMs(nowMs: Long, lastUsedMs: Long): Long? {
        if (lastUsedMs <= 0L) return null
        val since = nowMs - lastUsedMs
        return when {
            since < 0L -> FAST_MS // the clock went back: start again
            since >= WINDOW_MS -> null
            since < FAST_FOR_MS -> FAST_MS
            else -> SLOW_MS
        }
    }
}

/**
 * A link to one message: `homeframe://message/<id>`. A notification from Home Assistant's
 * app or ntfy opens it (as an `intent://` link for Home Assistant's), and so does a tap
 * on this app's own notification: the board opens and the message is marked seen.
 */
object MessageLink {
    const val SCHEME = "homeframe"
    const val HOST = "message"
    private val ID = Regex("^[a-f0-9]{12}$")

    fun uri(id: String): String = "$SCHEME://$HOST/$id"

    /** The same link as Home Assistant's Android app takes it in `clickAction`. */
    fun intentUri(id: String, pkg: String): String = "intent://$HOST/$id#Intent;scheme=$SCHEME;package=$pkg;end"

    /** The message id in a link's parts, or null when it is not one of ours. */
    fun id(scheme: String?, host: String?, path: String?): String? {
        if (scheme?.lowercase() != SCHEME || host?.lowercase() != HOST) return null
        return path.orEmpty().trim('/').takeIf { ID.matches(it) }
    }
}

/**
 * Which address reaches the server: the one on the home network (paired with), or the
 * house's public one (`public_url`, the first domain name the server answers to) when
 * the phone is away. Both get the same device token.
 */
object ServerChoice {
    /**
     * The addresses to try, in order. On an open or a network change ([recheckLan]) the
     * home one first, so a phone that came home uses it again; otherwise the one that
     * answered last, so a check away from home does not wait for the home one each time.
     */
    fun order(lan: String, public: String, lastGood: String, recheckLan: Boolean): List<String> {
        val all = listOf(lan, public).map { it.trim().trimEnd('/') }.filter { it.isNotEmpty() }.distinct()
        val good = lastGood.trim().trimEnd('/')
        if (recheckLan || good !in all) return all
        return listOf(good) + all.filter { it != good }
    }

    /** The address the board loads from: the last that answered, else the home one. */
    fun current(lan: String, public: String, lastGood: String): String =
        order(lan, public, lastGood, recheckLan = false).firstOrNull() ?: lan
}

/**
 * A sign-in page in front of the server (a proxy's single sign-on such as Authelia), not
 * the server: the answer came from another host after a redirect, or is a web page where
 * JSON was asked for. Not a revoked token: the person signs in once in the app's board.
 */
object SignInWall {
    fun detect(code: Int, contentType: String?, askedHost: String, answeredHost: String): Boolean {
        if (!askedHost.equals(answeredHost, ignoreCase = true)) return true
        if (code in 300..399) return true
        return contentType?.lowercase()?.contains("text/html") == true
    }
}

/**
 * What the board may ask of the app around it: one thing, its Settings screen (the board's
 * menu has "App settings", frontend core/app-bridge.js). The app puts an object named
 * [NAME] in the personal board's page and nowhere else: a room's screen ([KioskActivity])
 * never has it, so its board never offers the entry and the wall keeps its hidden exit.
 *
 * The object is a web message listener (androidx.webkit `addWebMessageListener`), put only
 * in frames whose origin is one of the servers' ([originRules]): not in a custom tile's
 * frames (an opaque origin), a proxy's sign-in page, or any other site (#269). The board
 * calls `HomeframeApp.postMessage("openSettings")` ([OPEN_SETTINGS]).
 *
 * The message carries nothing and changes nothing: it opens a screen of this app in
 * which every change asks first. It is still only taken from the server's own pages,
 * from the page itself (never a frame in it), and only while the app is someone's own:
 * anything else asks in vain ([mayMessage]).
 */
object AppBridge {
    const val NAME = "HomeframeApp"
    const val OPEN_SETTINGS = "openSettings"

    /**
     * The WebView's allowed-origin rules for [NAME]: each server's scheme://host, its port
     * only when it is not the scheme's default. http and https only; anything else is no rule.
     */
    fun originRules(servers: List<String>): Set<String> = servers.mapNotNull { url ->
        val u = runCatching { java.net.URI(url.trim()) }.getOrNull() ?: return@mapNotNull null
        val scheme = u.scheme?.lowercase()?.takeIf { it == "http" || it == "https" } ?: return@mapNotNull null
        val host = u.host?.lowercase()?.takeIf { it.isNotEmpty() } ?: return@mapNotNull null
        val port = u.port.takeIf { it >= 0 && it != (if (scheme == "https") 443 else 80) }
        "$scheme://$host" + (port?.let { ":$it" } ?: "")
    }.toSortedSet()

    /** Whether a message the listener got opens Settings: the ask, from a server's own page itself. */
    fun mayMessage(use: String, message: String?, sourceOrigin: String?, isMainFrame: Boolean, servers: List<String>): Boolean =
        isMainFrame && message == OPEN_SETTINGS && maySettings(use, sourceOrigin, servers)

    /** Whether the page showing now may open Settings. */
    fun maySettings(use: String, page: String?, servers: List<String>): Boolean {
        if (use != UsePolicy.PERSONAL) return false
        val from = LinkPolicy.origin(page ?: return false) ?: return false
        return servers.any { LinkPolicy.origin(it) == from }
    }

    /**
     * Where the Settings bar's back arrow goes: the board beneath it when there is one,
     * else (opened from the launcher icon or the tile) the board is opened first. Only
     * as someone's own app: a room's screen, or an app not yet set up, has no such board.
     */
    fun backOpensBoard(use: String, taskRoot: Boolean): Boolean = taskRoot && use == UsePolicy.PERSONAL
}

/** Whether a page the board opens stays in the app (rather than the phone's browser). */
object LinkPolicy {
    /**
     * The server's own pages, at home or away, stay. So does a redirect (a proxy sending
     * the person to its sign-in page, and back): signed in here, the board's cookies hold it.
     */
    fun staysInApp(url: String, servers: List<String>, isRedirect: Boolean): Boolean {
        if (isRedirect) return true
        val to = origin(url) ?: return false
        return servers.any { origin(it) == to }
    }

    /** scheme://host:port with the default port said, or null. */
    fun origin(url: String): String? {
        val u = runCatching { java.net.URI(url.trim()) }.getOrNull() ?: return null
        val scheme = u.scheme?.lowercase() ?: return null
        val host = u.host?.lowercase() ?: return null
        val port = if (u.port >= 0) u.port else if (scheme == "https") 443 else 80
        return "$scheme://$host:$port"
    }
}
