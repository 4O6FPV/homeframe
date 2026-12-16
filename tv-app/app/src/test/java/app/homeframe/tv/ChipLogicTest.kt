package app.homeframe.tv

import android.view.KeyEvent
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

/** A TV alert popup from the remote: OK does the obvious thing, Back dismisses, the D-pad reaches the rest. */
class ChipLogicTest {
    private val lock = mapOf(
        "key" to "screens-doors_unlocked-lock.front_door", "kind" to "lock", "title" to "Front door",
        "message" to "Front door is unlocked", "seconds" to 0L,
        "actions" to listOf(mapOf("label" to "Lock", "service" to "lock.lock",
            "data" to mapOf("entity_id" to "lock.front_door"), "resolves" to true, "working" to "Locking…")))

    @Test fun parsesTheHubsRemedyChip() {
        val a = ChipLogic.parse(lock, now = 1000L)
        assertEquals("lock", a.kind)
        assertEquals(Long.MAX_VALUE, a.until)
        assertEquals(1000L, a.shownAt)
        val act = a.actions.single()
        assertEquals("lock.lock", act.service)
        assertTrue(act.resolves)
        assertEquals("Locking…", ChipLogic.workingLabel(act))
    }

    private val bellWithSpeaker = mapOf("key" to "doorbell-front_door", "kind" to "doorbell",
        "title" to "Someone is at the front door", "camera" to "front_door", "pip" to true, "actions" to emptyList<Any>(),
        "replies" to listOf("Be right there", "Leave it at the door", "No thanks"))

    @Test fun aDoorWithASpeakerOffersItsQuickRepliesUnderTheChipsOwnButtons() {
        val a = ChipLogic.parse(bellWithSpeaker, now = 0L)
        assertEquals(listOf("Be right there", "Leave it at the door", "No thanks"), a.replies)
        // OK is still the chip's own first button: the replies are a walk Down from it, two to a row
        assertEquals(ChipButton.Does.CAMERA, ChipLogic.buttons(a)[0].does)
        assertTrue(ChipLogic.buttons(a).none { it.does == ChipButton.Does.REPLY })
        val rows = ChipLogic.replyRows(a)
        assertEquals(listOf(listOf(0, 1), listOf(2)), rows.map { row -> row.map { it.index } })
        assertEquals("Leave it at the door", rows[0][1].label)
        assertTrue(rows.flatten().all { it.does == ChipButton.Does.REPLY })
        assertEquals("""{"type":"door_reply","key":"doorbell-front_door","index":2}""",
            ChipLogic.replyMessage(a.key, rows[1][0].index).toString())
    }

    @Test fun noRepliesFromAnOlderHubADoorWithoutASpeakerOrAnotherKindOfChip() {
        // an older hub, a door with no speaker, a test ring: the chip as it always was
        val plain = ChipLogic.parse(bellWithSpeaker - "replies", now = 0L)
        assertTrue(plain.replies.isEmpty() && ChipLogic.replyRows(plain).isEmpty())
        assertEquals(ChipLogic.buttons(ChipLogic.parse(bellWithSpeaker, now = 0L)), ChipLogic.buttons(plain))
        assertTrue(ChipLogic.parse(bellWithSpeaker + ("replies" to "No thanks"), now = 0L).replies.isEmpty())
        assertTrue(ChipLogic.parse(bellWithSpeaker + ("replies" to emptyList<String>()), now = 0L).replies.isEmpty())
        // only the doorbell's chip: a lock alert that somehow carried some shows none
        assertTrue(ChipLogic.parse(lock + ("replies" to listOf("No thanks")), now = 0L).replies.isEmpty())
    }

    @Test fun sixRepliesAtMostAndEachKeepsTheHubsIndex() {
        val many = ChipLogic.parse(bellWithSpeaker + ("replies" to (1..9).map { "Reply $it" }), now = 0L)
        assertEquals(ChipLogic.MAX_REPLIES, many.replies.size)
        assertEquals(listOf(2, 2, 2), ChipLogic.replyRows(many).map { it.size })
        // something that is not words, or blank, is left out without moving the others' indexes
        val odd = ChipLogic.parse(bellWithSpeaker + ("replies" to listOf("  ", 7, " No thanks ")), now = 0L)
        assertEquals(listOf(ChipButton("No thanks", ChipButton.Does.REPLY, 2)), ChipLogic.replyRows(odd).flatten())
        // a long one is kept whole (80 characters upstream); the button cuts it short on screen
        val long = "x".repeat(80)
        assertEquals(long, ChipLogic.replyRows(ChipLogic.parse(bellWithSpeaker + ("replies" to listOf(long)), now = 0L))[0][0].label)
    }

    @Test fun oneReplyAtATimeUntilTheHubAnswersOrItTakesTooLong() {
        assertTrue(ChipLogic.mayReply(null, 1_000L))
        assertFalse(ChipLogic.mayReply(1_000L, 1_500L))
        assertTrue(ChipLogic.mayReply(1_000L, 1_000L + ChipLogic.REPLY_WAIT_MS))
    }

    @Test fun theDoorbellOpensItsCameraOverAFilmOnly() {
        val bell = ChipLogic.parse(mapOf("key" to "doorbell-front_door", "kind" to "doorbell",
            "title" to "Someone is at the front door", "camera" to "front_door", "pip" to true), now = 0L)
        assertTrue(bell.pip)
        assertTrue(ChipLogic.popsCamera(bell, playing = true, homeVisible = false, mode = "pip"))
        // On the home screen, nothing playing, or a TV set to pause and go full screen: the chip.
        assertFalse(ChipLogic.popsCamera(bell, playing = true, homeVisible = true, mode = "pip"))
        assertFalse(ChipLogic.popsCamera(bell, playing = false, homeVisible = false, mode = "pip"))
        assertFalse(ChipLogic.popsCamera(bell, playing = true, homeVisible = false, mode = "pause"))
        // Any other camera alert waits for OK; a re-send after a reconnect never pops.
        val motion = ChipLogic.parse(mapOf("key" to "camera-drive", "camera" to "drive"), now = 0L)
        assertFalse(ChipLogic.popsCamera(motion, playing = true, homeVisible = false, mode = "pip"))
        val again = ChipLogic.parse(mapOf("key" to "doorbell-front_door", "camera" to "front_door",
            "pip" to true, "resend" to true), now = 0L)
        assertFalse(ChipLogic.popsCamera(again, playing = true, homeVisible = false, mode = "pip"))
        // A doorbell with no camera (a Guest TV) is the chip alone.
        val words = ChipLogic.parse(mapOf("key" to "doorbell-front_door-words", "pip" to true), now = 0L)
        assertFalse(ChipLogic.popsCamera(words, playing = true, homeVisible = false, mode = "pip"))
    }

    @Test fun aChipWithoutKeyOrSecondsGetsTheOldDefaults() {
        val a = ChipLogic.parse(mapOf("kind" to "timer", "title" to "Tea"), now = 0L)
        assertEquals("timer-Tea", a.key)
        assertEquals(60_000L, a.until)
        assertFalse(a.resend)
        // a house_alert button from HA: runs and is done, it doesn't wait for anything
        val done = ChipLogic.parse(mapOf("key" to "washer", "actions" to listOf(
            mapOf("label" to "Got it", "service" to "script.reminder_act_ack", "data" to mapOf("room" to "tv")),
            mapOf("label" to "no service"))))
        assertEquals(1, done.actions.size)
        assertFalse(done.actions[0].resolves)
        assertEquals("Got it", ChipLogic.workingLabel(done.actions[0]).removeSuffix("…"))
    }

    @Test fun okIsTheFirstButtonAndEveryOtherIsOnTheDpad() {
        val remedy = ChipLogic.buttons(ChipLogic.parse(lock))
        assertEquals(listOf(ChipButton("Lock", ChipButton.Does.ACTION, 0)), remedy)

        val reminder = ChipLogic.parse(mapOf("key" to "r", "actions" to listOf(
            mapOf("label" to "Done", "service" to "script.reminder_act_done"),
            mapOf("label" to "Snooze 15 min", "service" to "script.reminder_act_snooze"))))
        assertEquals(listOf("Done", "Snooze 15 min"), ChipLogic.buttons(reminder).map { it.label })
        assertEquals(listOf(0, 1), ChipLogic.buttons(reminder).map { it.index })

        val info = ChipLogic.parse(mapOf("key" to "i", "title" to "Rain at 5"))
        assertEquals(listOf(ChipButton("OK", ChipButton.Does.DISMISS)), ChipLogic.buttons(info))
        assertEquals("OK or Back  dismiss", ChipLogic.hint(info, null))

        val camera = ChipLogic.parse(mapOf("key" to "c", "camera" to "porch"))
        assertEquals(ChipButton.Does.CAMERA, ChipLogic.buttons(camera)[0].does)

        val resume = Alert("resume", "resume", "Continue?", "", "", 0L, emptyList(), plex = mapOf("rating_key" to "1"))
        assertEquals(ChipButton.Does.PLEX, ChipLogic.buttons(resume)[0].does)
    }

    @Test fun theHintSaysWhatOkDoesThenWhatIsHappening() {
        val a = ChipLogic.parse(lock)
        assertEquals("OK  Lock  ·  Back  dismiss", ChipLogic.hint(a, null))
        assertEquals("Locking…", ChipLogic.hint(a, Working("Locking…", 0L)))
        val failed = ChipLogic.failed(a.actions[0], "Lock jammed")
        assertEquals("Lock didn't work (Lock jammed)  ·  OK to try again", ChipLogic.hint(a, Working("", 0L, failed)))
    }

    @Test fun keysRoute() {
        assertEquals(ChipLogic.Route.DISMISS, ChipLogic.route(KeyEvent.KEYCODE_BACK))
        assertEquals(ChipLogic.Route.DISMISS, ChipLogic.route(KeyEvent.KEYCODE_ESCAPE))
        assertEquals(ChipLogic.Route.PRESS, ChipLogic.route(KeyEvent.KEYCODE_DPAD_CENTER))
        assertEquals(ChipLogic.Route.PRESS, ChipLogic.route(KeyEvent.KEYCODE_ENTER))
        for (k in listOf(KeyEvent.KEYCODE_DPAD_UP, KeyEvent.KEYCODE_DPAD_DOWN, KeyEvent.KEYCODE_DPAD_LEFT, KeyEvent.KEYCODE_DPAD_RIGHT))
            assertEquals(ChipLogic.Route.NAVIGATE, ChipLogic.route(k))
        // meant for the film underneath: the chip hands the remote back
        for (k in listOf(KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE, KeyEvent.KEYCODE_MEDIA_FAST_FORWARD, KeyEvent.KEYCODE_CHANNEL_UP,
                KeyEvent.KEYCODE_MENU, KeyEvent.KEYCODE_5))
            assertEquals(ChipLogic.Route.RELEASE, ChipLogic.route(k))
    }

    @Test fun aChipWaitsForAStillRemoteAndAVolumeChipNeverTakesIt() {
        assertFalse(ChipLogic.mayTakeRemote("lock", now = 10_000L, lastKeyAt = 9_500L))
        assertTrue(ChipLogic.mayTakeRemote("lock", now = 10_000L, lastKeyAt = 8_000L))
        assertTrue(ChipLogic.mayTakeRemote("lock", now = 10_000L, lastKeyAt = 0L))
        assertFalse(ChipLogic.mayTakeRemote("music", now = 10_000L, lastKeyAt = 0L))
    }

    @Test fun aResendKeepsTheChipUpAsItWasAndOnePutAwayStaysAway() {
        val first = ChipLogic.parse(lock, now = 1000L)
        val list = listOf(first)
        val again = ChipLogic.parse(lock + ("resend" to true), now = 9000L)
        assertTrue(again.resend)
        assertEquals(0L, again.shownAt)   // not popped over what's playing
        assertSame(list, ChipLogic.merge(list, again, emptySet()))
        assertTrue(ChipLogic.merge(emptyList(), again, setOf(again.key)).isEmpty())
        // missed while away and not put away: back on the home screen
        assertEquals(listOf(again), ChipLogic.merge(emptyList(), again, emptySet()))
        // a fresh one (it went away and came back) always shows, and replaces the old
        val fresh = ChipLogic.parse(lock, now = 20_000L)
        assertEquals(listOf(fresh), ChipLogic.merge(list, fresh, setOf(fresh.key)))
    }

    @Test fun whatTheTvTellsTheHub() {
        assertEquals("""{"type":"alert_action","key":"k","index":1,"service":"lock.lock"}""",
            ChipLogic.actionMessage("k", 1, "lock.lock").toString())
        assertEquals("""{"type":"alert_dismiss","key":"k"}""", ChipLogic.dismissMessage("k").toString())
    }

    @Test fun aDirectCallMeansThisTvsRoom() {
        val act = AlertAction("Done", "script.reminder_act_done", mapOf("room" to "tv", "id" to "r1"))
        assertEquals(mapOf("room" to "living_room", "id" to "r1"), ChipLogic.callData(act, "living_room"))
    }

    // #240: the chip's own words in the TV's language, and the doorbell's replies on its camera

    private val arabic = ChipWords(watchLive = "مشاهدة مباشرة", continuePlex = "متابعة", ok = "حسنًا",
        hintDismiss = "OK أو رجوع  تجاهل", hintPress = "OK  %1\$s  ·  رجوع  تجاهل",
        failed = "لم ينجح «%1\$s»  ·  OK للمحاولة مجددًا", failedWhy = "لم ينجح «%1\$s» (%2\$s)  ·  OK للمحاولة مجددًا",
        that = "الأمر", someoneAt = "شخص ما عند %1\$s", test = "تجربة: %1\$s", doorbell = "جرس الباب",
        lang = "ar", rtl = true)

    /** The door's words as an RTL line holds them: isolated. */
    private fun iso(words: String) = "${ChipLogic.FSI}$words${ChipLogic.PDI}"

    @Test fun theChipsOwnWordsAreTheTvsLanguage() {
        val bell = ChipLogic.parse(bellWithSpeaker, now = 0L)
        assertEquals("مشاهدة مباشرة", ChipLogic.buttons(bell, arabic)[0].label)
        assertEquals("OK  مشاهدة مباشرة  ·  رجوع  تجاهل", ChipLogic.hint(bell, null, arabic))
        val info = ChipLogic.parse(mapOf("key" to "i", "kind" to "info", "title" to "Hi"))
        assertEquals("حسنًا", ChipLogic.buttons(info, arabic).single().label)
        assertEquals("OK أو رجوع  تجاهل", ChipLogic.hint(info, null, arabic))
        val lockChip = ChipLogic.parse(lock)
        assertEquals("لم ينجح «Lock» (jammed)  ·  OK للمحاولة مجددًا", ChipLogic.failed(lockChip.actions[0], "jammed", arabic))
        assertEquals("لم ينجح «الأمر»  ·  OK للمحاولة مجددًا", ChipLogic.failed(null, "", arabic))
        // the hub's own names for its buttons stay as it sent them
        assertEquals("Lock", ChipLogic.buttons(lockChip, arabic)[0].label)
    }

    @Test fun homeframesOwnRingIsTitledInTheTvsLanguageAndAHousesOwnAlertIsNot() {
        val ring = ChipLogic.parse(bellWithSpeaker + ("door" to mapOf("place" to "the front door", "test" to false)), now = 0L)
        assertEquals(DoorRing("the front door"), ring.door)
        assertEquals("Someone is at the front door", ChipLogic.title(ring))
        assertEquals("شخص ما عند ${iso("the front door")}", ChipLogic.title(ring, arabic))
        assertEquals("جرس الباب", ChipLogic.message(ring, arabic))
        val test = ChipLogic.parse(bellWithSpeaker + ("door" to mapOf("place" to "the front door", "test" to true)), now = 0L)
        assertEquals("تجربة: شخص ما عند ${iso("the front door")}", ChipLogic.title(test, arabic))
        // a hub from before #240, and a house's own doorbell alert: the title as sent
        val old = ChipLogic.parse(bellWithSpeaker, now = 0L)
        assertEquals(null, old.door)
        assertEquals("Someone is at the front door", ChipLogic.title(old, arabic))
        val notABell = ChipLogic.parse(lock + ("door" to mapOf("place" to "x")))
        assertEquals(null, notABell.door)
        assertEquals(null, ChipLogic.door(mapOf("kind" to "doorbell", "door" to mapOf("place" to " "))))
    }

    @Test fun theDoorIsTheHouseholdsOwnNameInItsLanguageElseTheHubsIsolated() {
        fun ring(name: String, lang: String) = ChipLogic.parse(bellWithSpeaker + ("door" to
            mapOf("place" to "the front door", "test" to false, "name" to name, "lang" to lang)), now = 0L)
        // an Arabic house named its door in Arabic: an Arabic TV says the name as it is
        val arabicHouse = ring("الباب الأمامي", "ar")
        assertEquals(DoorRing("the front door", false, "الباب الأمامي", "ar"), arabicHouse.door)
        assertEquals("شخص ما عند ${iso("الباب الأمامي")}", ChipLogic.title(arabicHouse, arabic))
        // an English house's name: kept as the hub's place, isolated in the Arabic line
        assertEquals("شخص ما عند ${iso("the front door")}", ChipLogic.title(ring("Front Door", "en"), arabic))
        // an Arabic name in a house set to English still is the TV's script: said as written
        assertEquals("شخص ما عند ${iso("الباب الأمامي")}", ChipLogic.title(ring("الباب الأمامي", "en"), arabic))
        // an English TV keeps the hub's English place; an Arabic one inside it is isolated
        assertEquals("Someone is at the front door", ChipLogic.title(ring("Front Door", "en")))
        val mixed = DoorRing("the الباب", name = "الباب", lang = "ar")
        assertEquals("${ChipLogic.FSI}the الباب${ChipLogic.PDI}", ChipLogic.doorPlace(mixed))
    }

    @Test fun thePictureInPictureKeepsTheRingsRepliesUntilTheRingIsOver() {
        val ring = ChipLogic.parse(bellWithSpeaker, now = 0L)
        // another chip arriving leaves it as it was
        val timer = ChipLogic.parse(mapOf("key" to "timer-Tea", "kind" to "timer", "title" to "Tea"))
        assertSame(ring, ChipLogic.pipDoor(ring, timer))
        // the same ring again takes its place; sent again without replies (rung out), they go
        val again = ChipLogic.parse(bellWithSpeaker + ("replies" to listOf("No thanks")), now = 5L)
        assertEquals(listOf("No thanks"), ChipLogic.pipDoor(ring, again)?.replies)
        assertEquals(null, ChipLogic.pipDoor(ring, ChipLogic.parse(bellWithSpeaker - "replies", now = 5L)))
        // nothing held: a chip does not put replies on a camera opened some other way
        assertEquals(null, ChipLogic.pipDoor(null, ring))
        // the hub cleared it, or Back put it away here
        assertEquals(null, ChipLogic.pipForget(ring, ring.key))
        assertSame(ring, ChipLogic.pipForget(ring, "timer-Tea"))
    }
}
