package app.homeframe.tv

import android.view.KeyEvent
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** One pop-up chip: laundry done, a timer, a reminder, someone at the door, the front door unlocked, ... */
data class AlertAction(val label: String, val service: String, val data: Map<String, Any?>,
                       /** A remedy (Lock, Close): the chip stays up, saying [working], until the hub
                        *  clears it, which it does when the door has actually locked. */
                       val resolves: Boolean = false, val working: String = "")
data class Alert(val key: String, val kind: String, val title: String, val message: String, val camera: String,
                 val until: Long, val actions: List<AlertAction>, val shownAt: Long = System.currentTimeMillis(),
                 /** A Plex item to play on OK ("Continue X?"). */
                 val plex: Map<String, Any?>? = null,
                 /** Re-sent on reconnect: shown on the home screen, not popped over what's playing. */
                 val resend: Boolean = false,
                 /** The doorbell (#142): its camera opens picture-in-picture over what's playing. */
                 val pip: Boolean = false,
                 /** The doorbell's quick replies (#261), for a door with a speaker: as the hub sent
                  *  them, so a reply's place here is the index the hub is told. Empty: none shown. */
                 val replies: List<String> = emptyList(),
                 /** Homeframe's own doorbell ring: the door in the household's words, so the TV
                  *  says "Someone is at …" in its own language. Null: the hub's title as sent. */
                 val door: DoorRing? = null)

/** What the hub says of its own doorbell ring (`door` on the chip): where ("the front door"), and
 *  whether a test; [name] is the door as the household named it ("Front Door", "الباب الأمامي")
 *  and [lang] the house's language, the one that name is written in (#240). */
data class DoorRing(val place: String, val test: Boolean = false, val name: String = "", val lang: String = "")

/**
 * A chip's own words, in the TV's language (strings.xml `chip_*`, `door_*`); these defaults are
 * the US English ones, for the unit tests. The hub's words (titles, its buttons' names) are its own.
 */
data class ChipWords(
    val watchLive: String = "Watch live",
    val continuePlex: String = "Continue",
    val ok: String = "OK",
    val hintDismiss: String = "OK or Back  dismiss",
    /** %1$s: what OK does. */
    val hintPress: String = "OK  %1\$s  ·  Back  dismiss",
    val working: String = "%1\$s…",
    val failed: String = "%1\$s didn't work  ·  OK to try again",
    val failedWhy: String = "%1\$s didn't work (%2\$s)  ·  OK to try again",
    val that: String = "That",
    val someoneAt: String = "Someone is at %1\$s",
    val test: String = "Test: %1\$s",
    val doorbell: String = "Doorbell",
    /** The language these words are in ("en", "ar"), and whether it reads right to left. */
    val lang: String = "en",
    val rtl: Boolean = false,
)

/** A chip's button, left to right; the first one is under OK when the chip pops up. */
data class ChipButton(val label: String, val does: Does, val index: Int = -1) {
    enum class Does { ACTION, CAMERA, PLEX, DISMISS, REPLY }
}

/** Under a doorbell chip after a quick reply: what was [said] at the door, or why not ([code]). */
data class DoorNote(val said: String = "", val code: String = "")

/** A remedy on its way (the hub ran it; the alert hasn't cleared yet), or one that didn't work. */
data class Working(val label: String, val since: Long, val error: String = "")

/**
 * What a chip does with the remote, without Android in the way (unit-tested): its buttons,
 * which keys mean what, when a chip may take the remote, and what it tells the hub.
 */
object ChipLogic {
    /** How long a remedy may take before the chip says it didn't work (a lock can take 10 s). */
    const val WORKING_MS = 45_000L
    /** The remote counts as in use for this long after a press (in any app). */
    const val REMOTE_IDLE_MS = 1_500L

    /** A doorbell chip shows this many quick replies at most (the hub keeps no more). */
    const val MAX_REPLIES = 6
    /** Two to a row under the chip's own buttons, each cut short with an ellipsis. */
    const val REPLIES_PER_ROW = 2
    /** What was said at the door, or why not, stays under the chip this long. */
    const val SAID_MS = 6_000L
    /** No answer from the hub to a reply in this long: it didn't work, and the buttons work again. */
    const val REPLY_WAIT_MS = 10_000L

    /**
     * The quick replies of a doorbell's chip: only the doorbell's, only text, six at most. A
     * hub from before #261, a door with no speaker and a test ring send none.
     */
    fun replies(d: Map<String, Any?>): List<String> =
        if (d["kind"] != "doorbell") emptyList()
        else (d["replies"] as? List<*>).orEmpty().take(MAX_REPLIES).map { (it as? String)?.trim().orEmpty() }

    /**
     * The reply buttons as the remote walks them: rows of two under the chip's own buttons, so
     * Down from the button under OK reaches the first reply and the chip's first button keeps
     * the highlight when it pops up. Each keeps the hub's index for it.
     */
    fun replyRows(a: Alert): List<List<ChipButton>> =
        a.replies.mapIndexedNotNull { i, words -> if (words.isEmpty()) null else ChipButton(words, ChipButton.Does.REPLY, i) }
            .chunked(REPLIES_PER_ROW)

    /**
     * The ring a picture-in-picture camera offers replies for, after [incoming] arrives: the
     * same ring sent again takes its place (sent again without replies when the ring is over, so
     * they go); any other chip leaves it as it was.
     */
    fun pipDoor(held: Alert?, incoming: Alert): Alert? =
        if (held == null || held.key != incoming.key) held
        else incoming.takeIf { it.replies.isNotEmpty() && it.camera == held.camera }

    /** Chip [key] gone from this TV (the hub cleared it, or it was put away): no replies for it. */
    fun pipForget(held: Alert?, key: String): Alert? = if (held?.key == key) null else held

    /** One reply at a time: not while the last one waits for the hub's answer. */
    fun mayReply(sentAt: Long?, now: Long): Boolean = sentAt == null || now - sentAt >= REPLY_WAIT_MS

    fun replyMessage(key: String, index: Int): JsonObject = buildJsonObject {
        put("type", "door_reply"); put("key", key); put("index", index)
    }

    @Suppress("UNCHECKED_CAST")
    fun parse(d: Map<String, Any?>, now: Long = System.currentTimeMillis(), access: MusicAccess = MusicAccess()): Alert {
        val secs = (d["seconds"] as? Number)?.toLong() ?: (d["seconds"] as? String)?.toLongOrNull() ?: 60L
        val acts = (d["actions"] as? List<*>).orEmpty().mapNotNull { a ->
            val m = a as? Map<String, Any?> ?: return@mapNotNull null
            AlertAction(m["label"] as? String ?: return@mapNotNull null, m["service"] as? String ?: return@mapNotNull null,
                (m["data"] as? Map<String, Any?>).orEmpty(), m["resolves"] == true || m["resolves"] == "true",
                m["working"] as? String ?: "")
        }
            // a Kid or Guest TV (#66): the server sends only the buttons it may press; the house's
            // own command sensor may not, so the TV leaves the rest off as well
            .filter { access.mayRun(it.service, it.data) }
        val title = d["title"] as? String ?: ""
        val kind = d["kind"] as? String ?: "info"
        val resend = d["resend"] == true || d["resend"] == "true"
        return Alert((d["key"] as? String)?.takeIf { it.isNotEmpty() } ?: "$kind-$title", kind, title,
            d["message"] as? String ?: "", d["camera"] as? String ?: "",
            if (secs <= 0) Long.MAX_VALUE else now + secs * 1000, acts, shownAt = if (resend) 0L else now,
            resend = resend, pip = d["pip"] == true || d["pip"] == "true", replies = replies(d), door = door(d))
    }

    /** Homeframe's own ring (`door: {place, test}`); a house's own doorbell alert has none. */
    fun door(d: Map<String, Any?>): DoorRing? {
        if (d["kind"] != "doorbell") return null
        val m = d["door"] as? Map<*, *> ?: return null
        val place = (m["place"] as? String)?.trim().orEmpty().ifEmpty { return null }
        return DoorRing(place, m["test"] == true || m["test"] == "true",
            (m["name"] as? String)?.trim().orEmpty(), (m["lang"] as? String)?.trim()?.lowercase().orEmpty())
    }

    /** The chip's title: a ring of Homeframe's own in the TV's words, else the hub's. */
    fun title(a: Alert, w: ChipWords = ChipWords()): String {
        val door = a.door ?: return a.title
        val words = w.someoneAt.format(doorPlace(door, w))
        return if (door.test) w.test.format(words) else words
    }

    /**
     * The door inside "Someone is at …" (#240). A TV in another language than English says the
     * door's own name when the household wrote it in that language (the house speaks it, or the
     * name is in the TV's right-to-left script); anything else is the hub's English place, as it
     * is. In a right-to-left line, or when the words are right-to-left in a left-to-right line,
     * they are isolated (FSI…PDI) so "the front door" keeps its order inside Arabic.
     */
    fun doorPlace(door: DoorRing, w: ChipWords = ChipWords()): String {
        val lang = w.lang.substringBefore('-').lowercase()
        val own = door.name.takeIf {
            it.isNotEmpty() && lang != "en" &&
                (door.lang.substringBefore('-') == lang || (w.rtl && it.any(::rightToLeft)))
        }
        val words = own ?: door.place
        return if (w.rtl || words.any(::rightToLeft)) "$FSI$words$PDI" else words
    }

    /** First-strong isolate and pop directional isolate (Unicode 6.3). */
    const val FSI = "\u2068"
    const val PDI = "\u2069"

    private fun rightToLeft(c: Char): Boolean = when (Character.getDirectionality(c)) {
        Character.DIRECTIONALITY_RIGHT_TO_LEFT, Character.DIRECTIONALITY_RIGHT_TO_LEFT_ARABIC -> true
        else -> false
    }

    /** The line under the title: a ring of Homeframe's own says "Doorbell" in the TV's words. */
    fun message(a: Alert, w: ChipWords = ChipWords()): String = if (a.door != null) w.doorbell else a.message

    /**
     * Whether [a]'s camera opens by itself, picture-in-picture: the doorbell (`pip`) over a film
     * or a show playing in another app, when this TV opens cameras that way. On the home screen,
     * or with nothing playing, the chip with its picture is enough; a re-send never pops.
     */
    fun popsCamera(a: Alert, playing: Boolean, homeVisible: Boolean, mode: String): Boolean =
        a.pip && a.camera.isNotEmpty() && !a.resend && playing && !homeVisible && mode == "pip"

    /**
     * The list after [a] arrives. A chip already up keeps its place and age (a re-send after a
     * reconnect doesn't pop it over the film again); a re-send of one put away here stays away.
     */
    fun merge(list: List<Alert>, a: Alert, putAway: Set<String>): List<Alert> {
        val old = list.firstOrNull { it.key == a.key }
        if (a.resend && (old != null || a.key in putAway)) return list
        return list.filter { it.key != a.key } + a
    }

    fun buttons(a: Alert, words: ChipWords = ChipWords()): List<ChipButton> = when {
        a.plex != null -> listOf(ChipButton(words.continuePlex, ChipButton.Does.PLEX))
        a.camera.isNotEmpty() -> listOf(ChipButton(words.watchLive, ChipButton.Does.CAMERA)) +
            a.actions.mapIndexed { i, act -> ChipButton(act.label, ChipButton.Does.ACTION, i) }
        a.actions.isNotEmpty() -> a.actions.mapIndexed { i, act -> ChipButton(act.label, ChipButton.Does.ACTION, i) }
        else -> listOf(ChipButton(words.ok, ChipButton.Does.DISMISS))
    }

    /** The line under the message. */
    fun hint(a: Alert, w: Working?, words: ChipWords = ChipWords()): String = when {
        w != null && w.error.isNotEmpty() -> w.error
        w != null -> w.label
        else -> {
            val b = buttons(a, words)
            if (b.size == 1 && b[0].does == ChipButton.Does.DISMISS) words.hintDismiss
            else words.hintPress.format(b[0].label)
        }
    }

    /** What a button is called while it works: the hub's word for it, else a generic one. */
    fun workingLabel(act: AlertAction, words: ChipWords = ChipWords()) = act.working.ifEmpty { words.working.format(act.label) }

    /** A remedy that didn't land in time, or that HA refused. */
    fun failed(act: AlertAction?, error: String, words: ChipWords = ChipWords()): String {
        val name = act?.label ?: words.that
        return if (error.isNotEmpty()) words.failedWhy.format(name, error) else words.failed.format(name)
    }

    enum class Route { DISMISS, NAVIGATE, PRESS, RELEASE }

    /**
     * A key while a chip has the remote. Back dismisses; the D-pad moves between buttons and
     * chips; OK presses. Anything else (play/pause, channel, numbers, Menu) is meant for what's
     * playing underneath: the chip hands the remote back so the next press reaches it.
     */
    fun route(keyCode: Int): Route = when (keyCode) {
        KeyEvent.KEYCODE_BACK, KeyEvent.KEYCODE_ESCAPE -> Route.DISMISS
        KeyEvent.KEYCODE_DPAD_UP, KeyEvent.KEYCODE_DPAD_DOWN, KeyEvent.KEYCODE_DPAD_LEFT,
        KeyEvent.KEYCODE_DPAD_RIGHT -> Route.NAVIGATE
        KeyEvent.KEYCODE_DPAD_CENTER, KeyEvent.KEYCODE_ENTER, KeyEvent.KEYCODE_NUMPAD_ENTER,
        KeyEvent.KEYCODE_BUTTON_A -> Route.PRESS
        else -> Route.RELEASE
    }

    /**
     * May a new chip over another app take the remote now? Not a volume chip, ever; and not
     * while somebody is pressing buttons (seeking, scrolling a menu): their next press is for
     * the app they're using. It takes it once the remote has been still for a moment.
     */
    fun mayTakeRemote(kind: String, now: Long, lastKeyAt: Long): Boolean =
        kind != "music" && now - lastKeyAt >= REMOTE_IDLE_MS

    fun actionMessage(key: String, index: Int, service: String): JsonObject = buildJsonObject {
        put("type", "alert_action"); put("key", key); put("index", index); put("service", service)
    }

    fun dismissMessage(key: String): JsonObject = buildJsonObject { put("type", "alert_dismiss"); put("key", key) }

    /** A chip button's data for a direct call (no hub): room "tv" is this TV's room. */
    fun callData(act: AlertAction, room: String): Map<String, Any?> =
        act.data.mapValues { (k, v) -> if (k == "room" && v == "tv") room else v }
}
