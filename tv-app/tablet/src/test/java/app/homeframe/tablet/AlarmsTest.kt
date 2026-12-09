package app.homeframe.tablet

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AlarmsTest {
    private fun obj(s: String) = Json.parseToJsonElement(s).jsonObject
    private val t0 = 1_800_000_000_000L
    private fun ring(id: String, at: Long, label: String = "") = AlarmRing(id, at, label)

    // --- config ---------------------------------------------------------------

    @Test fun the_alarms_block_is_parsed_sorted_and_kept_when_absent() {
        val c = AgentConfig().merge(obj("""{"alarms":{"revision":4,"upcoming":[
            {"id":"b","at":${t0 + 60_000},"label":"Late","snooze_minutes":5,"sound":"classic"},
            {"id":"a","at":$t0,"label":"Work","snooze_minutes":9,"sound":"gentle"}]}}"""))
        assertEquals(
            AlarmsConfig(4, listOf(AlarmRing("a", t0, "Work", 9, "gentle"), AlarmRing("b", t0 + 60_000, "Late", 5, "classic"))),
            c.alarms,
        )
        assertEquals(c.alarms, c.merge(obj("""{"heartbeat_seconds":30}""")).alarms)
        assertNull(AgentConfig().merge(obj("""{"ok":true}""")).alarms)
        assertEquals(AlarmsConfig(5, emptyList()), c.merge(obj("""{"alarms":{"revision":5,"upcoming":[]}}""")).alarms)
    }

    /**
     * #186: a server that cannot work out the alarms (or the sleep sound) leaves the key
     * out of its reply. The tablet keeps what it had; only a block that is there, however
     * empty, changes anything.
     */
    @Test fun a_reply_without_the_alarms_keeps_them_and_an_empty_block_clears_them() {
        val had = AgentConfig().merge(obj("""{"alarms":{"revision":4,"ringing":["a"],"upcoming":[
            {"id":"a","at":$t0,"label":"Work"}],"zone":"UTC","rules":[{"id":"a","time":"06:30","days":[0]}]},
            "sleep_sound":{"playing":true,"sound":"rain-light","volume":35}}"""))
        assertEquals(listOf(ring("a", t0, "Work")), had.alarms!!.upcoming)
        for (reply in listOf("""{"ok":true}""", """{"alarms":null,"sleep_sound":null}""", """{"alarms":"error","sleep_sound":[]}""")) {
            val after = had.merge(obj(reply))
            assertEquals(had.alarms, after.alarms)
            assertEquals(had.sleepSound, after.sleepSound)
            // Nothing for the scheduler to take out, and the ring going on is not ended.
            val plan = AlarmPlan.diff(had.alarms!!.upcoming, AlarmRules.expected(after.alarms, t0, t0).filter { it.at == t0 })
            assertEquals(emptyList<String>(), plan.cancel)
            assertFalse(AlarmPolicy.serverEnded("a", obj(reply)))
        }
        // Every alarm deleted: the server says so with an empty block, even at revision 0.
        val cleared = had.merge(obj("""{"alarms":{"revision":0,"upcoming":[],"ringing":[],"zone":"UTC","rules":[]},
            "sleep_sound":{"playing":false}}"""))
        assertEquals(AlarmsConfig(0, emptyList(), emptyList(), emptyList(), "UTC"), cleared.alarms)
        assertEquals(emptyList<AlarmRing>(), AlarmRules.expected(cleared.alarms, t0, t0))
        assertEquals(listOf("a@$t0"), AlarmPlan.diff(had.alarms!!.upcoming, emptyList()).cancel)
        assertFalse(cleared.sleepSound!!.playing)
        assertTrue(AlarmPolicy.serverEnded("a", obj("""{"alarms":{"revision":0,"upcoming":[],"ringing":[]}}""")))
    }

    @Test fun bad_rings_are_dropped_and_fields_clamped() {
        val c = AlarmsConfig.from(obj("""{"revision":1,"upcoming":[
            {"id":"","at":$t0}, {"id":"x"}, {"id":"y","at":-5}, "junk",
            {"id":"ok","at":$t0,"snooze_minutes":99,"sound":"../siren","rise_seconds":99999,"volume":3}]}"""))
        // A sound id that could name a path elsewhere is not a sound id.
        assertEquals(listOf(AlarmRing("ok", t0, "", 30, "gentle", 1800, 10)), c.upcoming)
        assertEquals(9, AlarmRing.from(obj("""{"id":"d","at":$t0}"""))!!.snoozeMinutes)
    }

    @Test fun the_stored_config_round_trips() {
        val c = AlarmsConfig(7, listOf(AlarmRing("a", t0, "Work", 5, "classic")))
        assertEquals(c, AlarmsConfig.parse(c.toJson().toString()))
        assertNull(AlarmsConfig.parse(""))
        assertEquals(c.upcoming, AlarmRing.parseList(AlarmRing.listToJson(c.upcoming)))
        assertEquals(emptyList<AlarmRing>(), AlarmRing.parseList(null))
    }

    // --- schedule ---------------------------------------------------------------

    @Test fun the_diff_sets_new_rings_and_cancels_removed_ones() {
        val a = ring("a", t0); val b = ring("b", t0 + 1); val b2 = ring("b", t0 + 2)
        val d = AlarmPlan.diff(scheduled = listOf(a, b), wanted = listOf(a, b2))
        assertEquals(listOf(b2), d.schedule)
        assertEquals(listOf(b.key), d.cancel)
    }

    @Test fun a_changed_label_is_set_again_and_everything_sets_all() {
        val a = ring("a", t0, "Work")
        assertEquals(listOf(a), AlarmPlan.diff(listOf(ring("a", t0, "Gym")), listOf(a)).schedule)
        assertEquals(emptyList<String>(), AlarmPlan.diff(listOf(ring("a", t0, "Gym")), listOf(a)).cancel)
        assertEquals(emptyList<AlarmRing>(), AlarmPlan.diff(listOf(a), listOf(a)).schedule)
        assertEquals(listOf(a), AlarmPlan.diff(listOf(a), listOf(a), everything = true).schedule)
    }

    @Test fun fired_and_old_rings_are_not_wanted_but_a_just_missed_one_is() {
        val now = t0
        val fired = ring("f", now + 60_000)
        val old = ring("o", now - AlarmPlan.LATE_MS - 1)
        val missed = ring("m", now - 60_000)
        val w = AlarmPlan.wanted(listOf(fired, old, missed), emptyList(), setOf(fired.key), now)
        assertEquals(listOf(missed), w)
    }

    @Test fun a_local_snooze_is_set_until_the_server_lists_the_same_ring() {
        val now = t0
        val snooze = AlarmPlan.snoozed(AlarmRing("a", now - 1000, "Work", 9), now)
        assertEquals(now + 9 * 60_000, snooze.at)
        val tomorrow = ring("a", now + 86_400_000)
        // Offline: the server still only knows tomorrow's ring.
        assertEquals(listOf(snooze, tomorrow), AlarmPlan.wanted(listOf(tomorrow), listOf(snooze), emptySet(), now))
        // It heard the snooze: its own ring (a second off ours) replaces ours.
        val served = ring("a", snooze.at + 1000)
        assertEquals(listOf(served, tomorrow), AlarmPlan.wanted(listOf(served, tomorrow), listOf(snooze), emptySet(), now))
    }

    @Test fun a_one_minute_snooze_is_not_mistaken_for_the_ring_it_snoozed() {
        // The ring at t0 went off, rang 30 s, and was snoozed for a minute offline (#86):
        // the served list still names t0, within SAME_RING_MS of the snooze.
        val first = AlarmRing("a", t0, "Work", 1)
        val now = t0 + 30_000
        val snooze = AlarmPlan.snoozed(first, now)
        assertEquals(listOf(snooze), AlarmPlan.wanted(listOf(first), listOf(snooze), setOf(first.key), now))
        // The server's own snooze of it (heard later, from the press) still stands in for ours,
        // and once that has rung, ours does not ring a second time.
        val heard = first.copy(at = snooze.at + 500)
        assertEquals(listOf(heard), AlarmPlan.wanted(listOf(first, heard), listOf(snooze), setOf(first.key), now))
        assertEquals(emptyList<AlarmRing>(), AlarmPlan.wanted(listOf(first, heard), listOf(snooze), setOf(first.key, heard.key), now))
    }

    @Test fun a_ring_the_server_already_rings_stays_set_until_it_goes_off_here() {
        val now = t0
        val due = ring("a", now + 500)
        // The server's clock is a second ahead: it rings "a" and drops it from upcoming.
        assertEquals(listOf(due), AlarmPlan.stillDue(listOf(due), listOf("a"), emptySet(), now))
        // Once it went off here, or when the server does not ring it, or it is far off: not kept.
        assertEquals(emptyList<AlarmRing>(), AlarmPlan.stillDue(listOf(due), listOf("a"), setOf(due.key), now))
        assertEquals(emptyList<AlarmRing>(), AlarmPlan.stillDue(listOf(due), listOf("b"), emptySet(), now))
        assertEquals(emptyList<AlarmRing>(), AlarmPlan.stillDue(listOf(due), null, emptySet(), now))
        assertEquals(emptyList<AlarmRing>(), AlarmPlan.stillDue(listOf(ring("a", now + 3_600_000)), listOf("a"), emptySet(), now))
    }

    @Test fun pruning_forgets_fired_keys_of_rings_still_ahead() {
        // The clock ran three days ahead, tomorrow's ring was "delivered too late" and marked
        // fired; the clock is right again, and the ring must be set again.
        val now = t0
        val early = "a@${now + AlarmTiming.WINDOW_MS}"  // rung from its window: stays
        val ahead = "a@${now + 14 * 3_600_000L}"
        assertEquals(setOf(early), AlarmPlan.pruneFired(setOf(early, ahead), now))
        val tomorrow = ring("a", now + 14 * 3_600_000L)
        assertEquals(listOf(tomorrow), AlarmPlan.wanted(listOf(tomorrow), emptyList(), AlarmPlan.pruneFired(setOf(ahead), now), now))
    }

    @Test fun pruning_forgets_old_fired_keys_and_rung_snoozes() {
        val now = t0
        val keep = "a@${now - 1000}"
        val drop = "b@${now - AlarmPlan.FIRED_MEMORY_MS - 1}"
        assertEquals(setOf(keep), AlarmPlan.pruneFired(setOf(keep, drop, "junk"), now))
        val s = ring("a", now + 1000)
        assertEquals(emptyList<AlarmRing>(), AlarmPlan.pruneSnoozes(listOf(s), setOf(s.key), now))
        assertEquals(listOf(s), AlarmPlan.pruneSnoozes(listOf(s), emptySet(), now))
    }

    // --- page or native ---------------------------------------------------------

    @Test fun native_rings_unless_the_page_says_it_rings_this_alarm() {
        assertFalse(AlarmPolicy.nativeShouldRing("a", """["a","b"]"""))
        assertTrue(AlarmPolicy.nativeShouldRing("a", """["b"]"""))
        assertTrue(AlarmPolicy.nativeShouldRing("a", "[]"))
        // No kiosk, no answer, the global unset, or something odd: the page is not ringing.
        assertTrue(AlarmPolicy.nativeShouldRing("a", null))
        assertTrue(AlarmPolicy.nativeShouldRing("a", "null"))
        assertTrue(AlarmPolicy.nativeShouldRing("a", "\"a\""))
        assertTrue(AlarmPolicy.nativeShouldRing("a", "garbage"))
        assertTrue(AlarmPolicy.pageWins("a", """["a"]"""))
        assertFalse(AlarmPolicy.pageWins("a", null))
    }

    @Test fun with_the_server_away_the_tablet_rings_at_once() {
        val who = AlarmPolicy::who
        // No recent heartbeat: the page cannot ring it (it rings what the server says), so no wait (#86).
        assertEquals(AlarmPolicy.Who.NATIVE, who(false, 0, false, null))
        // The probe at the alarm time failed, or has not answered in time.
        assertEquals(AlarmPolicy.Who.NATIVE, who(false, 0, true, false))
        assertEquals(AlarmPolicy.Who.WAIT, who(false, AlarmPolicy.PROBE_MS - 1, true, null))
        assertEquals(AlarmPolicy.Who.NATIVE, who(false, AlarmPolicy.PROBE_MS, true, null))
        // The page says it rings it: always the page, server or not.
        assertEquals(AlarmPolicy.Who.PAGE, who(true, 0, false, false))
    }

    @Test fun with_the_server_there_the_page_gets_a_few_seconds_not_twenty() {
        val who = AlarmPolicy::who
        assertEquals(AlarmPolicy.Who.WAIT, who(false, 0, true, true))
        assertEquals(AlarmPolicy.Who.WAIT, who(false, AlarmPolicy.PAGE_GRACE_MS - 1, true, true))
        assertEquals(AlarmPolicy.Who.PAGE, who(true, 3_000, true, true))
        assertEquals(AlarmPolicy.Who.NATIVE, who(false, AlarmPolicy.PAGE_GRACE_MS, true, true))
        assertTrue(AlarmPolicy.PAGE_GRACE_MS < 20_000)
        assertFalse(AlarmPolicy.tooLate(t0, t0 + 60_000))
        assertTrue(AlarmPolicy.tooLate(t0, t0 + AlarmPolicy.STALE_MS + 1))
    }

    @Test fun the_server_is_there_only_if_it_answered_lately_and_since_failing() {
        val now = t0
        assertTrue(AlarmPolicy.recentlyUp(now - 30_000, 0, now))
        assertTrue(AlarmPolicy.recentlyUp(now - 30_000, now - 60_000, now))
        assertFalse(AlarmPolicy.recentlyUp(now - 30_000, now - 1_000, now))
        assertFalse(AlarmPolicy.recentlyUp(now - AlarmPolicy.REACH_FRESH_MS - 1, 0, now))
        // A fresh process has heard nothing yet.
        assertFalse(AlarmPolicy.recentlyUp(0, 0, now))
    }

    @Test fun without_exact_alarms_the_window_ends_at_the_ring_and_the_app_waits_for_the_minute() {
        val now = t0
        assertEquals(t0 + 3_600_000 - AlarmTiming.WINDOW_MS, AlarmTiming.windowStart(t0 + 3_600_000, now))
        // Sooner than the window: from now.
        assertEquals(now, AlarmTiming.windowStart(t0 + 60_000, now))
        assertEquals(9 * 60_000L, AlarmTiming.waitMs(t0 + 10 * 60_000, t0 + 60_000))
        assertEquals(0L, AlarmTiming.waitMs(t0, t0 + 500))
        assertEquals(0L, AlarmTiming.waitMs(t0, t0 - AlarmTiming.ON_TIME_MS))
        assertEquals(0L, AlarmTiming.waitMs(t0, t0 + 60_000))
    }

    @Test fun an_alarm_newly_ringing_on_the_server_wakes_the_glass_once() {
        assertEquals(setOf("a"), AlarmPolicy.newlyRinging(emptySet(), listOf("a")))
        assertEquals(emptySet<String>(), AlarmPolicy.newlyRinging(setOf("a"), listOf("a")))
        assertEquals(setOf("b"), AlarmPolicy.newlyRinging(setOf("a"), listOf("a", "b")))
        assertEquals(emptySet<String>(), AlarmPolicy.newlyRinging(setOf("a"), null))
    }

    @Test fun the_pages_offline_snoozes_become_rings_with_the_served_alarms_sound() {
        val served = listOf(AlarmRing("a", t0, "Work", 9, "birdsong"))
        assertEquals(
            listOf(AlarmRing("a", t0 + 540_000, "Work", 9, "birdsong"), AlarmRing("b", t0 + 60_000)),
            AlarmPolicy.pageSnoozes("""[{"id":"a","at":${t0 + 540_000}},{"id":"b","at":${t0 + 60_000}},{"id":"","at":1},{"id":"c"},7]""", served),
        )
        assertEquals(emptyList<AlarmRing>(), AlarmPolicy.pageSnoozes("[]", served))
        // No page, or one that does not say: keep what we had.
        assertNull(AlarmPolicy.pageSnoozes(null, served))
        assertNull(AlarmPolicy.pageSnoozes("null", served))
    }

    @Test fun the_page_is_told_the_presses_still_on_their_way() {
        assertEquals(
            "window.__homeframeAlarmAnswered=[\"a\",\"b\\\"x\"];" +
                "window.dispatchEvent(new CustomEvent('homeframe-alarm-answered'))",
            AlarmPolicy.answeredScript(setOf("b\"x", "a")),
        )
        // Nothing on its way clears what the page held.
        assertEquals(
            "window.__homeframeAlarmAnswered=[];window.dispatchEvent(new CustomEvent('homeframe-alarm-answered'))",
            AlarmPolicy.answeredScript(emptySet()),
        )
    }

    @Test fun the_ringing_set_is_parsed_and_absent_means_unknown() {
        assertEquals(listOf("a", "b"), AlarmsConfig.from(obj("""{"revision":1,"upcoming":[],"ringing":["a","b","a",3]}""")).ringing)
        assertNull(AlarmsConfig.from(obj("""{"revision":1,"upcoming":[]}""")).ringing)
        val c = AlarmsConfig(2, emptyList(), listOf("a"))
        assertEquals(c, AlarmsConfig.parse(c.toJson().toString()))
    }

    @Test fun native_stops_only_when_the_server_answers_without_the_alarm() {
        assertTrue(AlarmPolicy.serverEnded("a", obj("""{"alarms":{"revision":3,"upcoming":[],"ringing":["b"]}}""")))
        assertTrue(AlarmPolicy.serverEnded("a", obj("""{"alarms":{"revision":3,"upcoming":[],"ringing":[]}}""")))
        assertFalse(AlarmPolicy.serverEnded("a", obj("""{"alarms":{"revision":3,"upcoming":[],"ringing":["a"]}}""")))
        // Offline, no alarms block, or a server that does not say: keep ringing.
        assertFalse(AlarmPolicy.serverEnded("a", null))
        assertFalse(AlarmPolicy.serverEnded("a", obj("""{"heartbeat_seconds":30}""")))
        assertFalse(AlarmPolicy.serverEnded("a", obj("""{"alarms":{"revision":3,"upcoming":[]}}""")))
    }

    @Test fun a_second_alarm_waits_for_the_first() {
        val a = ring("a", t0); val b = ring("b", t0 + 1000); val c = ring("c", t0 + 2000)
        assertEquals(a to emptyList<AlarmRing>(), AlarmPolicy.arrive(null, emptyList(), a))
        assertEquals(a to listOf(b), AlarmPolicy.arrive(a, emptyList(), b))
        assertEquals(a to listOf(b, c), AlarmPolicy.arrive(a, listOf(b), c))
        // The same alarm again is neither a new ring nor queued twice.
        assertEquals(a to listOf(b), AlarmPolicy.arrive(a, listOf(b), ring("a", t0 + 5)))
        assertEquals(a to listOf(b), AlarmPolicy.arrive(a, listOf(b), ring("b", t0 + 5)))
    }

    @Test fun the_next_waiting_ring_follows_unless_it_waited_too_long() {
        val b = ring("b", t0); val c = ring("c", t0 + AlarmPolicy.RING_LIMIT_MS)
        assertEquals(b to listOf(c), AlarmPolicy.next(listOf(b, c), t0 + 60_000))
        assertEquals(c to emptyList<AlarmRing>(), AlarmPolicy.next(listOf(b, c), t0 + AlarmPolicy.RING_LIMIT_MS + 1))
        assertEquals(null to emptyList<AlarmRing>(), AlarmPolicy.next(emptyList(), t0))
    }

    @Test fun a_ring_snoozed_offline_gets_its_own_thirty_minutes() {
        // As on the page (#151, #213): rung at t0, snoozed 25 minutes in with the server away.
        // The ring that comes back is timed from its own minute, not from t0.
        val pressed = t0 + 25 * 60_000L
        val again = AlarmPlan.snoozed(AlarmRing("a", t0, "Work", 9), pressed)
        assertEquals(pressed + 9 * 60_000L, again.at)
        // Due 34 minutes after the first ring: still set, and not too late to ring.
        assertEquals(listOf(again), AlarmPlan.wanted(emptyList(), listOf(again), setOf("a@$t0"), again.at))
        assertEquals(listOf(again), AlarmPlan.pruneSnoozes(listOf(again), setOf("a@$t0"), again.at))
        assertFalse(AlarmPolicy.tooLate(again.at, again.at + 1000))
        // Waiting behind another ring, it is live until 30 minutes after its own time.
        val late = again.at + AlarmPolicy.RING_LIMIT_MS
        assertEquals(again to emptyList<AlarmRing>(), AlarmPolicy.next(listOf(again), late - 1))
        assertEquals(null to emptyList<AlarmRing>(), AlarmPolicy.next(listOf(again), late))
    }

    // --- sound --------------------------------------------------------------------

    @Test fun volume_rises_from_quiet_to_full_over_a_minute() {
        assertEquals(AlarmVolume.START, AlarmVolume.at(0), 0f)
        assertEquals(1f, AlarmVolume.at(60_000), 0f)
        assertEquals(1f, AlarmVolume.at(10 * 60_000), 0f)
        val half = AlarmVolume.at(30_000)
        assertTrue(half > AlarmVolume.START && half < 0.5f)
        var last = 0f
        for (ms in 0..60_000L step 1_000) { val v = AlarmVolume.at(ms); assertTrue(v >= last); last = v }
    }

    @Test fun the_rise_and_the_volume_are_the_alarms_own() {
        val ring = AlarmRing.from(obj("""{"id":"a","at":$t0,"sound":"dawn-chorus","rise_seconds":300,"volume":60}"""))!!
        assertEquals(Triple("dawn-chorus", 300, 60), Triple(ring.sound, ring.riseSeconds, ring.volume))
        assertEquals(0.6f, AlarmVolume.at(300_000, 300_000, 0.6f), 0.0001f)
        assertTrue(AlarmVolume.at(150_000, 300_000, 0.6f) < 0.6f)
        // No rise: the alarm's volume at once.
        assertEquals(0.6f, AlarmVolume.at(0, 0, 0.6f), 0.0001f)
        assertEquals(ring, AlarmRing.from(ring.toJson()))
    }

    @Test fun only_a_muted_alarm_stream_is_raised() {
        assertEquals(4, AlarmVolume.streamFloor(0, 7))
        assertNull(AlarmVolume.streamFloor(1, 7))
        assertNull(AlarmVolume.streamFloor(0, 0))
    }

    @Test fun the_fallback_tone_is_a_second_of_two_beeps() {
        val s = AlarmTone.samples(8_000)
        assertEquals(8_000, s.size)
        assertTrue(s.copyOfRange(0, 1_200).any { it > 10_000 })
        assertTrue(s.copyOfRange(1_300, 2_000).all { it.toInt() == 0 })
        assertTrue(s.copyOfRange(2_000, 3_200).any { it > 10_000 })
        assertTrue(s.copyOfRange(3_300, 8_000).all { it.toInt() == 0 })
    }

    // --- offline queue --------------------------------------------------------------

    @Test fun a_dismiss_supersedes_queued_presses_for_that_alarm() {
        var q = AlarmQueue.add(emptyList(), AlarmAction("a", AlarmQueue.SNOOZE, 1))
        q = AlarmQueue.add(q, AlarmAction("b", AlarmQueue.SNOOZE, 2))
        q = AlarmQueue.add(q, AlarmAction("a", AlarmQueue.SNOOZE, 3))
        assertEquals(listOf(AlarmAction("b", "snooze", 2), AlarmAction("a", "snooze", 3)), q)
        q = AlarmQueue.add(q, AlarmAction("a", AlarmQueue.DISMISS, 4))
        assertEquals(listOf(AlarmAction("b", "snooze", 2), AlarmAction("a", "dismiss", 4)), q)
        assertEquals(listOf(AlarmAction("a", "dismiss", 4)), AlarmQueue.remove(q, AlarmAction("b", "snooze", 2)))
    }

    @Test fun the_queue_round_trips_and_drops_old_presses() {
        val q = listOf(AlarmAction("a", "dismiss", t0), AlarmAction("b", "snooze", t0 - AlarmQueue.MAX_AGE_MS - 1))
        assertEquals(q, AlarmQueue.parse(AlarmQueue.toJson(q)))
        assertEquals(listOf(q[0]), AlarmQueue.prune(q, t0))
        assertEquals(emptyList<AlarmAction>(), AlarmQueue.parse("""[{"id":"a","kind":"explode","at":1}]"""))
        assertEquals(emptyList<AlarmAction>(), AlarmQueue.parse(""))
    }

    @Test fun only_an_answer_that_settles_it_leaves_the_queue() {
        assertTrue(AlarmQueue.settled(200))
        assertTrue(AlarmQueue.settled(404))
        assertTrue(AlarmQueue.settled(409))
        assertFalse(AlarmQueue.settled(null))
        assertFalse(AlarmQueue.settled(401))
        assertFalse(AlarmQueue.settled(429))
        assertFalse(AlarmQueue.settled(502))
    }
}
