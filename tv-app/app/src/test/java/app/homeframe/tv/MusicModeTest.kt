package app.homeframe.tv

import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertSame
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Music mode on the TV against docs/MUSIC-MODE.md, with a fake session as the server sends it. */
class MusicModeTest {
    private val sessionJson = """
        {"active": true,
         "rooms": [
           {"id": "kitchen", "name": "Kitchen", "in": true, "available": true, "audio": "speaker", "tv": null, "volume": 32, "muted": false},
           {"id": "den", "name": "Den", "in": true, "available": true, "audio": "tv", "tv": "tv-den", "volume": 30, "muted": false},
           {"id": "study", "name": "Study", "in": false, "available": true, "audio": "speaker", "tv": "tv-study", "volume": 20, "muted": false}
         ],
         "volume": 30,
         "now_playing": {"state": "playing", "uri": "spotify://track/1", "title": "Song", "artist": "Band", "album": "Record",
           "image": "/api/media/cover?w=1024&url=x", "duration": 215.0, "position": 42.3, "position_at": 1795716000.123},
         "queue": {"index": 1, "items": [
           {"id": "a", "title": "Before"}, {"id": "b", "title": "Now"}, {"id": "c", "title": "Next"},
           {"id": "d", "title": "Then"}, {"id": "e", "title": "Later"}, {"id": "f", "title": "Much later"}, {"id": "g", "title": "Last"}]},
         "shuffle": false, "repeat": "off", "started_at": 1795715000.0, "updated_at": 1795716000.2, "something_new": 1}
    """
    private val session = MusicModeLogic.parse(json.parseToJsonElement(sessionJson))!!

    @Test fun theSessionParsesAsTheContractShowsIt() {
        assertTrue(session.active)
        assertEquals(3, session.rooms.size)
        assertTrue(session.rooms[0].inSession)
        assertNull(session.rooms[0].tv)
        assertEquals("Song", session.now_playing!!.title)
        assertEquals(30, session.volume)
        assertNull(MusicModeLogic.parse(json.parseToJsonElement("[1]")))
    }

    @Test fun theDirectivesAndTheirCommandForm() {
        val state = MusicModeLogic.directive(json.parseToJsonElement("""{"type":"music_mode","state":$sessionJson}""").jsonObject)
        assertTrue(state is MusicDirective.State && state.session.active)
        assertEquals(MusicDirective.Open, MusicModeLogic.directive(json.parseToJsonElement("""{"type":"music_mode_open"}""").jsonObject))
        assertEquals(MusicDirective.Close("off"),
            MusicModeLogic.directive(json.parseToJsonElement("""{"type":"music_mode_close","restore":"off"}""").jsonObject))
        assertEquals(MusicDirective.Close("home"),
            MusicModeLogic.directive(json.parseToJsonElement("""{"type":"music_mode_close"}""").jsonObject))
        assertEquals(MusicDirective.Close("off"), MusicModeLogic.directive(json.parseToJsonElement(
            """{"type":"command","id":"x","action":"music_mode_close","data":{"restore":"off"}}""").jsonObject))
        // anything else is left to the rest of the socket handler
        assertNull(MusicModeLogic.directive(json.parseToJsonElement("""{"type":"command","action":"go_home"}""").jsonObject))
        assertNull(MusicModeLogic.directive(json.parseToJsonElement("""{"type":"config"}""").jsonObject))
    }

    @Test fun theProgressRunsOnFromTheLastReportOnlyWhilePlaying() {
        val np = session.now_playing!!
        val at = (np.position_at * 1000).toLong()
        assertEquals(52.3, MusicModeLogic.livePosition(np, at + 10_000), 0.01)
        assertEquals(42.3, MusicModeLogic.livePosition(np.copy(state = "paused"), at + 10_000), 0.01)
        assertEquals(215.0, MusicModeLogic.livePosition(np, at + 3_600_000), 0.01)        // never past the end
        assertEquals(42.3, MusicModeLogic.livePosition(np, at - 5_000), 0.01)            // a clock behind the server's
    }

    @Test fun theClockIsTheServersByTheFastestTrip() {
        // this box 4.5 s behind the server (the bedroom Shield, 2026-11-26); trips of 300, 40 and 120 ms
        val clock = MusicClock()
        clock.observe(1000.0, 995_800)
        clock.observe(1001.0, 996_540)
        clock.observe(1002.0, 997_620)
        assertEquals(4_460L, clock.offsetMs)
        val tl = clock.timeline(MusicNowPlaying(state = "playing", uri = "u", title = "t", duration = 200.0, position = 10.0, position_at = 1000.0))!!
        assertEquals(995_540L, tl.atMs)
        assertEquals(12.0, tl.positionAt(997_540), 0.001)
    }

    @Test fun aPushThatOnlyRereadsTheSpeakersDoesNotMoveTheLine() {
        val now = Timeline("a", 10.0, 0, true, 200.0)
        assertSame(now, MusicClock.accept(now, Timeline("a", 15.9, 5_000, true, 200.0)))     // 0.9 s ahead
        assertSame(now, MusicClock.accept(now, Timeline("a", 14.2, 5_000, true, 200.0)))     // 0.8 s behind
        assertEquals(17.0, MusicClock.accept(now, Timeline("a", 17.0, 5_000, true, 200.0))!!.position, 0.0)   // a seek
        assertEquals("b", MusicClock.accept(now, Timeline("b", 0.1, 5_000, true, 200.0))!!.key)
        assertEquals(false, MusicClock.accept(now, Timeline("a", 15.0, 5_000, false, 200.0))!!.playing)
        assertEquals(200.0, now.positionAt(10_000_000), 0.0)
    }

    @Test fun volumeKeysStepThisRoomOnlyAndChannelKeysTheWholeHome() {
        val den = session.rooms.first { it.id == "den" }
        // VOLUME: this TV's room's speaker, 2 at a time, from its own level (not the session's)
        val step = MusicModeLogic.volumeKey(session, "tv-den", up = true)!!
        assertEquals("den", step.room.id)
        assertEquals((den.volume ?: session.volume) + 2, step.level)
        assertFalse(step.unmute)
        // a held key goes on from what it last asked for, not the (lagging) pushed level
        assertEquals(41, MusicModeLogic.volumeKey(session, "tv-den", up = true, pendingLevel = 39)!!.level)
        assertEquals(0, MusicModeLogic.volumeKey(session, "tv-den", up = false, pendingLevel = 1)!!.level)
        // up on a muted room unmutes it; down leaves it muted
        val denMuted = session.copy(rooms = session.rooms.map { if (it.id == "den") it.copy(muted = true) else it })
        assertTrue(MusicModeLogic.volumeKey(denMuted, "tv-den", up = true)!!.unmute)
        assertFalse(MusicModeLogic.volumeKey(denMuted, "tv-den", up = false)!!.unmute)
        // not this TV's: its room out of the session, music mode off, no session: the TV's volume as always
        assertNull(MusicModeLogic.volumeKey(session, "tv-study", up = true))
        assertNull(MusicModeLogic.volumeKey(session.copy(active = false), "tv-den", up = true))
        assertNull(MusicModeLogic.volumeKey(null, "tv-den", up = true))
        // held keys repeat ~20/s: a step at most every 150 ms; a fresh press always steps
        assertTrue(MusicModeLogic.keyStepDue(0, 1_000, 990))
        assertFalse(MusicModeLogic.keyStepDue(3, 1_100, 1_000))
        assertTrue(MusicModeLogic.keyStepDue(3, 1_150, 1_000))
        // CHANNEL / PAGE keys: the whole home's level
        assertEquals(true, MusicModeLogic.channelKey(android.view.KeyEvent.KEYCODE_CHANNEL_UP))
        assertEquals(false, MusicModeLogic.channelKey(android.view.KeyEvent.KEYCODE_PAGE_DOWN))
        assertNull(MusicModeLogic.channelKey(android.view.KeyEvent.KEYCODE_VOLUME_UP))
        // ⏩ / ⏪ too (2026-11-28; the office Harmony's CH+/CH- send them); ⏭ / ⏮ stay track skips
        assertEquals(true, MusicModeLogic.channelKey(android.view.KeyEvent.KEYCODE_MEDIA_FAST_FORWARD))
        assertEquals(false, MusicModeLogic.channelKey(android.view.KeyEvent.KEYCODE_MEDIA_REWIND))
        assertNull(MusicModeLogic.channelKey(android.view.KeyEvent.KEYCODE_MEDIA_NEXT))
        // per TV: where ⏩ / ⏪ are the remote's physical ⏩ / ⏪ (bedroom Harmony, Sofabaton) they skip tracks
        assertNull(MusicModeLogic.channelKey(android.view.KeyEvent.KEYCODE_MEDIA_FAST_FORWARD, "track"))
        assertEquals("next", MusicModeLogic.trackKey(android.view.KeyEvent.KEYCODE_MEDIA_FAST_FORWARD, "track"))
        assertEquals("previous", MusicModeLogic.trackKey(android.view.KeyEvent.KEYCODE_MEDIA_REWIND, "track"))
        assertNull(MusicModeLogic.trackKey(android.view.KeyEvent.KEYCODE_MEDIA_FAST_FORWARD, "volume"))
        assertEquals("next", MusicModeLogic.trackKey(android.view.KeyEvent.KEYCODE_MEDIA_NEXT, "volume"))
        assertEquals(true, MusicModeLogic.channelKey(android.view.KeyEvent.KEYCODE_CHANNEL_UP, "track"))
        assertEquals("This room · Den  42%", MusicModeLogic.volumeHud("Den", 42))
        assertEquals("Whole home · music  30%", MusicModeLogic.volumeHud(null, 30))
    }

    @Test fun upNextIsWhatFollowsTheOnePlaying() {
        assertEquals(listOf("Next", "Then", "Later", "Much later"), MusicModeLogic.upNext(session).map { it.title })
        assertEquals(listOf("Before", "Now"), MusicModeLogic.upNext(session.copy(queue = session.queue.copy(index = -1)), 2).map { it.title })
        assertTrue(MusicModeLogic.upNext(session.copy(queue = MusicQueue())).isEmpty())
    }

    @Test fun thisTvsRoomDecidesWhereTheVolumeKeysGo() {
        assertEquals("den", MusicModeLogic.myRoom(session, "tv-den")?.id)
        assertNull(MusicModeLogic.myRoom(session, ""))
        assertTrue(MusicModeLogic.routesVolume(session, "tv-den"))
        // a TV whose room is out: its keys stay the room's, music mode on its screen or not
        assertFalse(MusicModeLogic.routesVolume(session, "tv-study"))
        assertFalse(MusicModeLogic.routesVolume(session.copy(active = false), "tv-den"))
        assertFalse(MusicModeLogic.routesVolume(null, "tv-den"))
        assertFalse(MusicModeLogic.allMuted(session))
        assertTrue(MusicModeLogic.allMuted(session.copy(rooms = session.rooms.map { if (it.inSession) it.copy(muted = true) else it })))
        // the MUTE key: this TV's room toggled, never every room (2026-11-26)
        assertEquals("den" to true, MusicModeLogic.muteKey(session, "tv-den")?.let { it.first.id to it.second })
        val denMuted = session.copy(rooms = session.rooms.map { if (it.id == "den") it.copy(muted = true) else it })
        assertEquals("den" to false, MusicModeLogic.muteKey(denMuted, "tv-den")?.let { it.first.id to it.second })
        assertNull(MusicModeLogic.muteKey(session, "tv-study"))       // its room is not in the session
        assertNull(MusicModeLogic.muteKey(session.copy(active = false), "tv-den"))
        assertEquals("""{"muted":true,"room":"den"}""", MusicModeLogic.muteBody(true, MusicModeLogic.muteKey(session, "tv-den")!!.first.id).toString())
        assertEquals(33, MusicModeLogic.stepVolume(30, up = true))
        assertEquals(0, MusicModeLogic.stepVolume(1, up = false))
        assertEquals(100, MusicModeLogic.stepVolume(99, up = true))
    }

    @Test fun whatTheTvSends() {
        val add = MusicModeLogic.roomsBody(session.rooms[2])
        assertEquals("study", add["add"]!!.jsonArray[0].jsonPrimitive.content)
        assertNull(add["remove"])
        assertEquals("kitchen", MusicModeLogic.roomsBody(session.rooms[0])["remove"]!!.jsonArray[0].jsonPrimitive.content)
        assertEquals(100, MusicModeLogic.volumeBody(140)["level"]!!.jsonPrimitive.content.toInt())
        assertNull(MusicModeLogic.volumeBody(40)["room"])
        assertEquals("den", MusicModeLogic.volumeBody(40, "den")["room"]!!.jsonPrimitive.content)
        assertEquals("""{"action":"toggle"}""", MusicModeLogic.transportBody("toggle").toString())
        assertEquals("""{"uri":"x://1","enqueue":"next"}""", MusicModeLogic.playBody("x://1", "next").toString())
        assertEquals("""{"repeat":"all"}""", MusicModeLogic.repeatBody(MusicModeLogic.nextRepeat("off")).toString())
        assertEquals("one", MusicModeLogic.nextRepeat("all"))
        assertEquals("off", MusicModeLogic.nextRepeat("one"))
    }

    @Test fun repliesAndErrors() {
        assertEquals("Room is unknown", MusicModeLogic.errorText("""{"error":"Room is unknown","code":"unknown_room"}"""))
        assertEquals("The server didn't take it", MusicModeLogic.errorText("nope"))
        assertEquals(30, MusicModeLogic.replySession(sessionJson)?.volume)
        assertNull(MusicModeLogic.replySession("""{"ok":true}"""))
    }

    @Test fun coversComeFromTheServer() {
        assertEquals("http://hub:8520/api/media/cover?w=1", MusicModeLogic.coverUrl("http://hub:8520/", "/api/media/cover?w=1"))
        assertEquals("https://cdn/x.jpg", MusicModeLogic.coverUrl("http://hub:8520", "https://cdn/x.jpg"))
        assertNull(MusicModeLogic.coverUrl("http://hub:8520", ""))
    }

    @Test fun theAmbientViewComesAfterMinutesWithoutAKey() {
        assertFalse(MusicModeLogic.isAmbient(0, MusicModeLogic.AMBIENT_AFTER_MS - 1))
        assertTrue(MusicModeLogic.isAmbient(0, MusicModeLogic.AMBIENT_AFTER_MS))
        assertTrue(MusicModeLogic.AMBIENT_AFTER_MS in 2 * 60_000L..3 * 60_000L)
    }

    @Test fun eachAmbientPlacementIsOnTheOtherSideAndAtAnotherHeight() {
        val poses = (0 until MusicModeLogic.AMBIENT_POSES.size + 1).map { MusicModeLogic.ambientPose(it) }
        for ((a, b) in poses.zipWithNext()) {
            assertTrue(a.artLeft != b.artLeft)
            assertTrue(kotlin.math.abs(a.vertical - b.vertical) >= .3f)
        }
        assertEquals(MusicModeLogic.ambientPose(0), MusicModeLogic.ambientPose(MusicModeLogic.AMBIENT_POSES.size))
    }

    @Test fun theQueuePositionCountsTheWholeQueue() {
        val q = MusicQueue(index = 1, offset = 10, total = 24, items = listOf(MusicQueueItem("a"), MusicQueueItem("b")))
        assertEquals("12 of 24", MusicModeLogic.queuePosition(MusicSession(active = true, queue = q)))
        assertNull(MusicModeLogic.queuePosition(MusicSession(active = true, queue = q.copy(index = -1))))
        assertNull(MusicModeLogic.queuePosition(null))
    }

    @Test fun theDpadWalksTheStageRowsAndNeverLeavesThem() {
        val rows = MusicModeLogic.stageRows(session, "tv-study")
        assertEquals(listOf("prev", "toggle", "next", "shuffle", "repeat", "volume"), rows[0])
        assertEquals(listOf("this_room", "rooms", "queue", "search", "end"), rows[1])
        // a TV with no room in the registry has no join button
        assertEquals(listOf("rooms", "queue", "search", "end"), MusicModeLogic.stageRows(session, "tv-unknown")[1])
        fun mv(cur: String?, d: MusicModeLogic.Dir) = MusicModeLogic.moveFocus(rows, cur, d)
        val (U, D, L, R) = listOf(MusicModeLogic.Dir.UP, MusicModeLogic.Dir.DOWN, MusicModeLogic.Dir.LEFT, MusicModeLogic.Dir.RIGHT)
        assertEquals("toggle", mv(null, D))                                // start: play/pause
        assertEquals("prev", mv("prev", L))                                // edges hold
        assertEquals("volume", mv("volume", R))
        assertEquals("toggle", mv("toggle", U))                            // nothing above the top row
        assertEquals("end", mv("end", D))                                  // nor below the bottom one
        assertEquals("next", mv("toggle", R))                              // Left/Right never skip: they move
        assertEquals("this_room", mv("prev", D))
        assertEquals("end", mv("volume", D))
        assertEquals("prev", mv("this_room", U))
        // every control is reachable from every other with arrows alone
        val all = rows.flatten().toSet()
        for (from in all) {
            val seen = mutableSetOf(from); var frontier = listOf(from)
            while (frontier.isNotEmpty()) frontier = frontier.flatMap { c -> listOf(U, D, L, R).map { mv(c, it) } }.filter { seen.add(it) }
            assertEquals("from $from", all, seen)
        }
    }

    @Test fun upAndDownOnTheStageGoToTheNearestAcrossAndUndoEachOther() {
        val rows = MusicModeLogic.stageRows(session, "tv-study")
        val (U, D) = listOf(MusicModeLogic.Dir.UP, MusicModeLogic.Dir.DOWN)
        // centers as laid out on the bedroom Shield (2026-11-27): the transport sits to the right
        // of the art, the bottom row starts at the left edge
        val cx = mapOf("prev" to 697f, "toggle" to 786f, "next" to 875f, "shuffle" to 1028f, "repeat" to 1205f, "volume" to 1449f,
            "this_room" to 170f, "rooms" to 377f, "queue" to 551f, "search" to 678f, "end" to 853f)
        fun mv(cur: String, d: MusicModeLogic.Dir, back: String? = null) = MusicModeLogic.moveFocus(rows, cur, d, cx, back)
        assertEquals("end", mv("toggle", D))              // straight down, not Join at the far left
        assertEquals("end", mv("volume", D))
        assertEquals("prev", mv("rooms", U))               // nothing above Rooms: the nearest across
        assertEquals("prev", mv("this_room", U))
        // Down after an Up goes back where the Up came from
        assertEquals("search", mv("prev", D, back = "search"))
        // a back that isn't in the row moved to is ignored
        assertEquals("end", mv("toggle", D, back = "next"))
        // before layout (no centers yet): the proportional place, as before
        assertEquals("this_room", MusicModeLogic.moveFocus(rows, "prev", D))
    }

    @Test fun leftAndRightOnTheStageGoTheWayTheyPointOnARightToLeftScreen() {
        val rows = MusicModeLogic.stageRows(session, "tv-study")
        val (L, R) = listOf(MusicModeLogic.Dir.LEFT, MusicModeLogic.Dir.RIGHT)
        // mirrored (an Arabic TV): the row runs right to left, but previous / play / next keep
        // their left-to-right order inside it, so volume is leftmost and next rightmost
        val cx = mapOf("volume" to 470f, "repeat" to 715f, "shuffle" to 890f, "prev" to 1045f, "toggle" to 1134f, "next" to 1223f,
            "this_room" to 1750f, "rooms" to 1543f, "queue" to 1369f, "search" to 1242f, "end" to 1067f)
        fun mv(cur: String, d: MusicModeLogic.Dir) = MusicModeLogic.moveFocus(rows, cur, d, cx, rtl = true)
        assertEquals("next", mv("toggle", R))             // the transport still reads left to right
        assertEquals("prev", mv("toggle", L))
        assertEquals("shuffle", mv("prev", L))            // and the rest of the row is mirrored
        assertEquals("volume", mv("repeat", L))
        assertEquals("volume", mv("volume", L))            // edges hold, by what is on screen
        assertEquals("next", mv("next", R))
        assertEquals("rooms", mv("queue", R))
        // left to right, the laid-out positions agree with the list's order
        val ltr = mapOf("prev" to 697f, "toggle" to 786f, "next" to 875f, "shuffle" to 1028f, "repeat" to 1205f, "volume" to 1449f,
            "this_room" to 170f, "rooms" to 377f, "queue" to 551f, "search" to 678f, "end" to 853f)
        assertEquals("shuffle", MusicModeLogic.moveFocus(rows, "next", R, ltr))
        assertEquals("prev", MusicModeLogic.moveFocus(rows, "prev", L, ltr))
        // before layout: the list's order, backwards when mirrored
        assertEquals("prev", MusicModeLogic.moveFocus(rows, "toggle", R, rtl = true))
        assertEquals("next", MusicModeLogic.moveFocus(rows, "toggle", L, rtl = true))
    }

    @Test fun theVolumeControlChangesOnlyAfterOkAndOnlyWithLeftRight() {

        assertEquals(MusicModeLogic.VolumeKey.ENTER, MusicModeLogic.volumeKey(false, "ok"))
        for (k in listOf("up", "down", "left", "right", "back")) assertEquals(k, MusicModeLogic.VolumeKey.PASS, MusicModeLogic.volumeKey(false, k))
        assertEquals(MusicModeLogic.VolumeKey.STEP_UP, MusicModeLogic.volumeKey(true, "right"))
        assertEquals(MusicModeLogic.VolumeKey.STEP_DOWN, MusicModeLogic.volumeKey(true, "left"))
        assertEquals(MusicModeLogic.VolumeKey.LEAVE, MusicModeLogic.volumeKey(true, "ok"))
        assertEquals(MusicModeLogic.VolumeKey.LEAVE, MusicModeLogic.volumeKey(true, "back"))
        assertEquals(MusicModeLogic.VolumeKey.PASS, MusicModeLogic.volumeKey(true, "up"))          // Up/Down still navigate, never change it
        assertEquals(MusicModeLogic.VolumeKey.PASS, MusicModeLogic.volumeKey(true, "down"))
    }

    @Test fun thisRoomsButtonSaysJoinOrLeave() {
        assertEquals("Leave · Den", MusicModeLogic.thisRoomLabel(session, "tv-den"))
        assertEquals("Join · Study", MusicModeLogic.thisRoomLabel(session, "tv-study"))
        assertNull(MusicModeLogic.thisRoomLabel(session, "tv-unknown"))
    }

    @Test fun theQueueMenuOffersWhatMakesSense() {
        // index 1 ("Now") is playing
        assertTrue(MusicModeLogic.queueActions(session, 1).isEmpty())
        assertEquals(listOf("play", "down", "remove"), MusicModeLogic.queueActions(session, 2))           // already next: no "next", no "up" past the one playing
        assertEquals(listOf("play", "next", "up", "down", "remove"), MusicModeLogic.queueActions(session, 4))
        assertEquals(listOf("play", "next", "up", "remove"), MusicModeLogic.queueActions(session, 6))     // the last can't go down
        assertEquals(listOf("play", "next", "down", "remove"), MusicModeLogic.queueActions(session, 0))
        assertTrue(MusicModeLogic.queueActions(session, 9).isEmpty())
        assertEquals(3, MusicModeLogic.moveTarget(session, 4, "up"))
        assertEquals(5, MusicModeLogic.moveTarget(session, 4, "down"))
        assertEquals(2, MusicModeLogic.moveTarget(session, 4, "next"))
        assertEquals(1, MusicModeLogic.moveTarget(session, 0, "next"))      // before the one playing: lands just after it once moved
        assertNull(MusicModeLogic.moveTarget(session, 6, "down"))
        assertEquals("""{"action":"move","item_id":"e","to":2}""", MusicModeLogic.queueBody("move", "e", 2).toString())
        assertEquals("""{"muted":true,"room":"den"}""", MusicModeLogic.muteBody(true, "den").toString())
        assertEquals("""{"rooms":"all"}""", MusicModeLogic.startBody(null).toString())
        assertEquals("""{"rooms":["den"]}""", MusicModeLogic.startBody("den").toString())
    }

    @Test fun thePretendSessionAnswersLikeTheServer() {
        val s = MusicModeFake.session("tv-x", 1_000_000)
        assertFalse(MusicModeLogic.inSession(s, "tv-x"))
        val joined = MusicModeFake.apply(s, "/rooms", MusicModeLogic.roomsBody(s.rooms[0]), 1_000_000)
        assertTrue(MusicModeLogic.inSession(joined, "tv-x"))
        val next = MusicModeFake.apply(s, "/transport", MusicModeLogic.transportBody("next"), 1_000_000)
        assertEquals(3, next.queue.index)
        val moved = MusicModeFake.apply(s, "/queue", MusicModeLogic.queueBody("move", "q8", 3), 1_000_000)
        assertEquals("q8", moved.queue.items[3].id)
        assertEquals(2, moved.queue.index)
        val removed = MusicModeFake.apply(s, "/queue", MusicModeLogic.queueBody("remove", "q1"), 1_000_000)
        assertEquals(1, removed.queue.index)
        assertFalse(MusicModeFake.apply(s, "/end", MusicModeLogic.transportBody("x"), 0).active)
    }

    @Test fun homeframeTakesTheScreenBackFromTheCastReceiverWithoutAFight() {
        val cast = MusicModeLogic.CAST_RECEIVERS.first()
        val own = "app.homeframe.tv"
        val now = 1_000_000L
        fun reclaim(tv: String = "tv-den", fg: String = cast, before: String = own, awake: Boolean = true,
                    recent: List<Long> = emptyList(), s: MusicSession? = session) =
            MusicModeLogic.shouldReclaim(s, tv, fg, before, own, awake, recent, now)
        assertTrue(reclaim())
        assertTrue(reclaim(before = ""))                              // nothing known before it
        assertFalse(reclaim(fg = "com.example.video"))               // somebody opened an app
        assertFalse(reclaim(before = "com.example.video"))           // the receiver came over an app they chose
        assertFalse(reclaim(tv = "tv-study"))                        // this room isn't in the session
        assertFalse(reclaim(s = session.copy(rooms = session.rooms.map { it.copy(audio = "speaker") })))  // a speaker plays it
        assertFalse(reclaim(s = session.copy(active = false)))
        assertFalse(reclaim(awake = false))
        assertFalse(reclaim(recent = listOf(now - 1_000)))           // just did
        assertTrue(reclaim(recent = listOf(now - 10_000)))
        assertFalse(reclaim(recent = List(5) { now - 10_000L - it * 10_000L }))   // five in two minutes: stop
        assertTrue(reclaim(recent = List(5) { now - 200_000L - it * 1_000L }))    // long ago
    }

    @Test fun aBoxWhoseUsageEventsSayNothingStillSeesTheCastReceiverInFront() {
        // The garage Streamer's usage interval is stamped 2027: its queries came back empty, the app
        // in front was "" and the Cast receiver stayed over music mode for 5 minutes (2026-11-26).
        val cast = MusicModeLogic.CAST_RECEIVERS.first()
        val own = "app.homeframe.tv"
        assertEquals("com.example.video", MusicModeLogic.foregroundGuess("com.example.video", false, own, true))
        assertEquals(own, MusicModeLogic.foregroundGuess("", true, own, true))
        assertEquals(cast, MusicModeLogic.foregroundGuess("", false, own, true))
        assertEquals("", MusicModeLogic.foregroundGuess("", false, own, false))
        // Home, then the receiver over it: that is a reclaim.
        val fg = MusicModeLogic.foregroundGuess("", false, own, true)
        assertTrue(MusicModeLogic.shouldReclaim(session, "tv-den", fg, own, own, true, emptyList(), 1_000_000L))
    }

    @Test fun theHomeCardNamesTheSessionsRoomsWhileMusicModeIsOn() {
        val s = MusicSession(active = true, rooms = listOf(
            MusicRoom("den", "Den", inSession = true), MusicRoom("garage", "Garage", inSession = true, audio = "tv"),
            MusicRoom("office", "Office", inSession = false)))
        assertEquals(listOf("Den", "Garage"), MusicModeLogic.cardRooms(s, listOf("Den")))
        // off: Music Assistant's group, as before
        assertEquals(listOf("Den"), MusicModeLogic.cardRooms(s.copy(active = false), listOf("Den")))
        assertEquals(listOf("Den"), MusicModeLogic.cardRooms(null, listOf("Den")))
    }

    @Test fun startRoomsAndEndMayTakeLongerThanACommand() {
        // A start took 18 s; the 8 s timeout said "The server isn't answering" (2026-11-27).
        assertTrue(MusicModeLogic.timeoutSeconds("/start") >= 30)
        assertTrue(MusicModeLogic.timeoutSeconds("/rooms") >= 30)
        assertTrue(MusicModeLogic.timeoutSeconds("/end") >= 30)
        assertEquals(8L, MusicModeLogic.timeoutSeconds("/transport"))
        assertEquals(8L, MusicModeLogic.timeoutSeconds("/volume"))
    }
}
