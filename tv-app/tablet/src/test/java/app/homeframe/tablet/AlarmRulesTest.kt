package app.homeframe.tablet

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.ZoneOffset

/**
 * The rings an offline tablet works out from the alarms' rules (#151): the same times
 * the server would ring (backend alarms/schedule.py and its tests), for weeks, with
 * the server's word winning the moment it is heard again. All of it is arithmetic on
 * times: nothing here rings, and no sound is played.
 */
class AlarmRulesTest {
    private fun obj(s: String) = Json.parseToJsonElement(s).jsonObject
    private val zoneName = "America/Los_Angeles"
    private val zone = ZoneId.of(zoneName)
    private val hour = 60 * 60_000L
    private val day = 24 * hour
    private val covered = AlarmsConfig.DEFAULT_COVERED_MS

    /** A wall-clock time at a stated offset from UTC (-8 winter, -7 summer in this zone), epoch ms. */
    private fun at(y: Int, mo: Int, d: Int, h: Int, mi: Int, offset: Int): Long =
        OffsetDateTime.of(y, mo, d, h, mi, 0, 0, ZoneOffset.ofHours(offset)).toInstant().toEpochMilli()

    private val everyDay = listOf(0, 1, 2, 3, 4, 5, 6)
    private fun rule(id: String = "a", h: Int = 6, m: Int = 30, days: List<Int> = everyDay) =
        AlarmRule(id, hour = h, minute = m, days = days)
    private fun config(vararg rules: AlarmRule, upcoming: List<AlarmRing> = emptyList(), revision: Int = 1) =
        AlarmsConfig(revision, upcoming, emptyList(), rules.toList(), zoneName)

    // --- the wire -----------------------------------------------------------------

    @Test fun the_rules_are_parsed_beside_the_served_rings() {
        val t = at(2026, 11, 2, 6, 30, -8)
        val c = AlarmsConfig.from(obj("""{"revision":3,"upcoming":[{"id":"a","at":$t}],"ringing":[],
            "zone":"America/Los_Angeles","covered_ms":172800000,"rules":[
            {"id":"a","label":"Work","enabled":true,"time":"06:30","days":[4,0,1,1],"once_at":null,"skip_at":$t,
             "snooze_minutes":5,"sound":"classic","sounds":["classic","../x","gentle"],"rise_seconds":30,"volume":70},
            {"id":"b","label":"","enabled":false,"time":"23:05","days":[],"once_at":${t + day},"skip_at":null,
             "snooze_minutes":9,"sound":"gentle","sounds":[],"rise_seconds":60,"volume":80}]}"""))
        assertEquals(zoneName, c.zone)
        assertEquals(covered, c.coveredMs)
        assertEquals(
            listOf(
                AlarmRule("a", true, 6, 30, listOf(0, 1, 4), null, t, "Work", 5, "classic", listOf("classic", "gentle"), 30, 70),
                AlarmRule("b", false, 23, 5, emptyList(), t + day, null, "", 9, "gentle", emptyList(), 60, 80),
            ),
            c.rules,
        )
        assertEquals(listOf(AlarmRing("a", t)), c.upcoming)
        // Kept across a reboot as it came.
        assertEquals(c, AlarmsConfig.parse(c.toJson().toString()))
    }

    @Test fun an_older_server_sends_no_rules_and_the_served_rings_are_all_there_is() {
        val t = at(2026, 11, 2, 6, 30, -8)
        val c = AlarmsConfig.from(obj("""{"revision":3,"upcoming":[{"id":"a","at":$t}],"ringing":[]}"""))
        assertNull(c.rules)
        assertNull(c.zone)
        assertEquals(emptyList<AlarmRing>(), AlarmRules.rings(c, t - hour, t - hour))
        assertEquals(listOf(AlarmRing("a", t)), AlarmRules.expected(c, t - hour, t - hour))
        // Weeks later nothing is made up: as before the rules.
        assertEquals(emptyList<AlarmRing>(), AlarmRules.rings(c, t - hour, t + 30 * day))
        assertEquals(emptyList<AlarmRing>(), AlarmRules.rings(null, 0, t))
        // The stored block of an older server has no rules key at all.
        assertTrue("rules" !in c.toJson())
    }

    @Test fun rules_in_a_zone_the_tablet_does_not_know_are_not_used() {
        val c = AlarmsConfig.from(obj("""{"revision":1,"upcoming":[],"zone":"Mars/Olympus",
            "rules":[{"id":"a","time":"06:30","days":[0]}]}"""))
        assertNull(c.rules)
        assertNull(AlarmsConfig.from(obj("""{"revision":1,"rules":[{"id":"a","time":"06:30","days":[0]}]}""")).rules)
    }

    @Test fun a_bad_rule_is_dropped_and_the_rest_kept() {
        val c = AlarmsConfig.from(obj("""{"revision":1,"zone":"UTC","covered_ms":5,"rules":[
            {"id":"","time":"06:30"}, {"id":"x","time":"6:30"}, {"id":"y","time":"24:00"}, "junk",
            {"id":"z","time":"06:30","days":[7]}, {"id":"w","time":"06:30","days":["1"]},
            {"id":"ok","time":"00:00","days":[6],"once_at":-4,"skip_at":"soon","snooze_minutes":99,"sound":"../siren","volume":3},
            {"id":"ok","time":"01:00"}]}"""))
        assertEquals(listOf(AlarmRule("ok", true, 0, 0, listOf(6), null, null, "", 30, "gentle", emptyList(), 60, 10)), c.rules)
        // A window that is no window is not believed.
        assertEquals(hour, c.coveredMs)
    }

    // --- the times ------------------------------------------------------------------

    @Test fun a_weekly_pattern_rings_on_its_days_only() {
        val weekdays = rule(days = listOf(0, 1, 2, 3, 4))
        // Friday 2026-11-06 07:00: today's has gone; Monday, Tuesday, Wednesday follow.
        assertEquals(
            listOf(at(2026, 11, 9, 6, 30, -8), at(2026, 11, 10, 6, 30, -8), at(2026, 11, 11, 6, 30, -8)),
            AlarmRules.occurrences(weekdays, at(2026, 11, 6, 7, 0, -8), zone),
        )
        val sundays = rule(h = 9, m = 0, days = listOf(6))
        assertEquals(
            listOf(at(2026, 11, 8, 9, 0, -8), at(2026, 11, 15, 9, 0, -8)),
            AlarmRules.occurrences(sundays, at(2026, 11, 6, 7, 0, -8), zone, count = 2),
        )
    }

    @Test fun strictly_after_so_a_ring_that_went_off_is_not_made_again() {
        val t = at(2026, 11, 2, 6, 30, -8)
        assertEquals(listOf(t), AlarmRules.occurrences(rule(), t - 1, zone, count = 1))
        assertEquals(listOf(t + day), AlarmRules.occurrences(rule(), t, zone, count = 1))
    }

    @Test fun near_midnight_the_houses_date_counts_not_utc_or_the_tablets() {
        // 23:45 on Monday in the house is already Tuesday in UTC.
        val late = rule(h = 23, m = 45, days = listOf(0))
        assertEquals(
            listOf(at(2026, 11, 2, 23, 45, -8)),
            AlarmRules.occurrences(late, at(2026, 11, 2, 23, 30, -8), zone, count = 1),
        )
        // The same rule in another house's zone is another instant: the tablet's own zone plays no part.
        val tokyo = AlarmRules.occurrences(late, at(2026, 11, 2, 23, 30, -8), ZoneId.of("Asia/Tokyo"), count = 1)
        assertEquals(listOf(at(2026, 11, 9, 23, 45, 9)), tokyo)
    }

    @Test fun spring_forward_keeps_the_wall_clock_time_and_a_skipped_time_rings_an_hour_later() {
        // The clock goes from 02:00 to 03:00 on Sunday 2026-03-08.
        val daily = AlarmRules.occurrences(rule(), at(2026, 3, 7, 6, 0, -8), zone)
        assertEquals(listOf(at(2026, 3, 7, 6, 30, -8), at(2026, 3, 8, 6, 30, -7), at(2026, 3, 9, 6, 30, -7)), daily)
        assertEquals(23 * hour, daily[1] - daily[0])
        // 02:30 does not exist that night: it rings when the clock passes it (03:30), once.
        val early = AlarmRules.occurrences(rule(h = 2, m = 30), at(2026, 3, 8, 0, 0, -8), zone, count = 2)
        assertEquals(listOf(at(2026, 3, 8, 3, 30, -7), at(2026, 3, 9, 2, 30, -7)), early)
    }

    @Test fun fall_back_rings_once_on_the_first_pass_of_a_repeated_time() {
        // The clock goes from 02:00 back to 01:00 on Sunday 2026-11-01.
        val daily = AlarmRules.occurrences(rule(), at(2026, 10, 31, 6, 0, -7), zone)
        assertEquals(listOf(at(2026, 10, 31, 6, 30, -7), at(2026, 11, 1, 6, 30, -8), at(2026, 11, 2, 6, 30, -8)), daily)
        assertEquals(25 * hour, daily[1] - daily[0])
        val night = AlarmRules.occurrences(rule(h = 1, m = 30), at(2026, 10, 31, 12, 0, -7), zone, count = 2)
        assertEquals(listOf(at(2026, 11, 1, 1, 30, -7), at(2026, 11, 2, 1, 30, -8)), night)
        // Asked again between the two 01:30s, the second is not rung.
        assertEquals(
            listOf(at(2026, 11, 2, 1, 30, -8)),
            AlarmRules.occurrences(rule(h = 1, m = 30), at(2026, 11, 1, 1, 45, -7), zone, count = 1),
        )
    }

    @Test fun months_and_years_roll_over() {
        assertEquals(
            listOf(at(2026, 12, 31, 6, 30, -8), at(2027, 1, 1, 6, 30, -8), at(2027, 1, 2, 6, 30, -8)),
            AlarmRules.occurrences(rule(), at(2026, 12, 30, 7, 0, -8), zone),
        )
        // 2027 has no February 29; 2028 has.
        assertEquals(
            listOf(at(2027, 2, 28, 6, 30, -8), at(2027, 3, 1, 6, 30, -8)),
            AlarmRules.occurrences(rule(), at(2027, 2, 27, 7, 0, -8), zone, count = 2),
        )
        assertEquals(
            listOf(at(2028, 2, 29, 6, 30, -8), at(2028, 3, 1, 6, 30, -8)),
            AlarmRules.occurrences(rule(), at(2028, 2, 28, 7, 0, -8), zone, count = 2),
        )
        // Thursdays over the new year: December 31, then January 7.
        assertEquals(
            listOf(at(2026, 12, 31, 6, 30, -8), at(2027, 1, 7, 6, 30, -8)),
            AlarmRules.occurrences(rule(days = listOf(3)), at(2026, 12, 25, 7, 0, -8), zone, count = 2),
        )
    }

    @Test fun skip_next_passes_one_occurrence_and_no_more() {
        val now = at(2026, 11, 2, 7, 0, -8)
        val skipped = rule().copy(skipAt = at(2026, 11, 3, 6, 30, -8))
        assertEquals(
            listOf(at(2026, 11, 4, 6, 30, -8), at(2026, 11, 5, 6, 30, -8)),
            AlarmRules.occurrences(skipped, now, zone, count = 2),
        )
        // A weekly alarm with its next one skipped rings in two weeks; it is still found.
        val sundays = rule(h = 9, m = 0, days = listOf(6)).copy(skipAt = at(2026, 11, 8, 9, 0, -8))
        assertEquals(listOf(at(2026, 11, 15, 9, 0, -8)), AlarmRules.occurrences(sundays, now, zone, count = 1))
    }

    @Test fun a_disabled_alarm_never_rings() {
        val off = rule().copy(enabled = false)
        assertEquals(emptyList<Long>(), AlarmRules.occurrences(off, at(2026, 11, 2, 5, 0, -8), zone))
        val offOnce = AlarmRule("o", enabled = false, hour = 8, onceAt = at(2026, 12, 24, 8, 0, -8))
        assertEquals(emptyList<Long>(), AlarmRules.occurrences(offOnce, at(2026, 11, 2, 5, 0, -8), zone))
    }

    @Test fun a_one_off_rings_once_at_its_time_however_far_off() {
        val eve = at(2026, 12, 24, 8, 0, -8)
        val once = AlarmRule("o", hour = 8, onceAt = eve, label = "Flight")
        assertEquals(listOf(eve), AlarmRules.occurrences(once, at(2026, 11, 2, 5, 0, -8), zone))
        assertEquals(emptyList<Long>(), AlarmRules.occurrences(once, eve, zone))
        // Skipped, its one occurrence is the one passed; with no time left it has rung.
        assertEquals(emptyList<Long>(), AlarmRules.occurrences(once.copy(skipAt = eve), at(2026, 11, 2, 5, 0, -8), zone))
        assertEquals(emptyList<Long>(), AlarmRules.occurrences(once.copy(onceAt = null), at(2026, 11, 2, 5, 0, -8), zone))
        // Seven weeks ahead of the last reply it is set all the same.
        val synced = at(2026, 11, 2, 5, 0, -8)
        assertEquals(listOf(AlarmRing("o", eve, "Flight")), AlarmRules.rings(config(once), synced, synced))
    }

    @Test fun each_ring_takes_the_sound_the_server_would_give_it() {
        val turns = rule().copy(sound = "classic", sounds = listOf("gentle", "classic", "birds"), snoozeMinutes = 5,
            riseSeconds = 30, volume = 70, label = "Work")
        val t = at(2026, 11, 20, 6, 30, -8)
        // alarms/model.py sound_at: sounds[(at // one day) % how many].
        assertEquals(listOf("gentle", "classic", "birds")[((t / day) % 3).toInt()], turns.soundAt(t))
        assertEquals(setOf("gentle", "classic", "birds"), (0L..2L).map { turns.soundAt(t + it * day) }.toSet())
        assertEquals(AlarmRing("a", t, "Work", 5, turns.soundAt(t), 30, 70), turns.ringAt(t))
        assertEquals("classic", rule().copy(sound = "classic").soundAt(t))
    }

    // --- served rings first, then the rules --------------------------------------------

    @Test fun within_what_the_server_covered_only_its_rings_count() {
        val synced = at(2026, 11, 2, 5, 0, -8)
        // The server listed nothing for these two days (the person is away, say): the
        // rule's first rings are not made up inside them.
        val rings = AlarmRules.rings(config(rule()), synced, synced)
        assertEquals(
            listOf(at(2026, 11, 4, 6, 30, -8), at(2026, 11, 5, 6, 30, -8), at(2026, 11, 6, 6, 30, -8)),
            rings.map { it.at },
        )
        assertTrue(rings.all { it.at > synced + covered - AlarmRules.EDGE_MS })
    }

    @Test fun at_the_line_a_ring_both_sides_claim_is_set_once() {
        val synced = at(2026, 11, 2, 6, 32, -8)
        // 06:30 in two days is two minutes inside the served list and inside the rules' edge.
        val edge = AlarmRing("a", at(2026, 11, 4, 6, 30, -8))
        val served = listOf(AlarmRing("a", at(2026, 11, 3, 6, 30, -8)), edge)
        val expected = AlarmRules.expected(config(rule(), upcoming = served), synced, synced)
        assertEquals(1, expected.count { it.at == edge.at })
        assertEquals(expected.map { it.key }.distinct(), expected.map { it.key })
        assertEquals((3..6).map { at(2026, 11, it, 6, 30, -8) }, expected.map { it.at }.sorted())
        // And a ring just past the list, which a tablet a few minutes ahead of the
        // server would otherwise leave to it, is set from the rule.
        val before = at(2026, 11, 2, 6, 28, -8)
        assertTrue(AlarmRules.rings(config(rule()), before, before).any { it.at == edge.at })
    }

    @Test fun a_clock_set_back_does_not_push_the_line_out() {
        val synced = at(2026, 11, 20, 5, 0, -8)
        val now = at(2026, 11, 2, 5, 0, -8)
        assertEquals(at(2026, 11, 4, 6, 30, -8), AlarmRules.rings(config(rule()), synced, now).first().at)
    }

    /**
     * The tablet as AlarmScheduler runs it, with no server: plan, let the next ring go
     * off, plan again. Returns every ring that went off until [until].
     */
    private fun offline(cfg: AlarmsConfig, syncedAt: Long, from: Long, until: Long): List<AlarmRing> {
        var now = from
        var fired = emptySet<String>()
        var scheduled = emptyList<AlarmRing>()
        val rung = mutableListOf<AlarmRing>()
        while (true) {
            fired = AlarmPlan.pruneFired(fired, now)
            val wanted = AlarmPlan.wanted(AlarmRules.expected(cfg, syncedAt, now), emptyList(), fired, now)
            val diff = AlarmPlan.diff(scheduled, wanted)
            // Nothing that is set and still to come is ever taken out again offline.
            assertEquals(emptyList<String>(), diff.cancel.filter { AlarmPlan.atOf(it)!! > now })
            scheduled = wanted
            val next = scheduled.filter { it.key !in fired }.minByOrNull { it.at } ?: break
            if (next.at > until) break
            now = maxOf(now, next.at)
            fired = fired + next.key
            rung.add(next)
        }
        return rung
    }

    @Test fun offline_for_two_months_it_rings_every_day_once_across_the_clock_change() {
        // Last heard on Thursday 2026-10-01; the clock goes back on November 1.
        val synced = at(2026, 10, 1, 5, 0, -7)
        val served = listOf(AlarmRing("a", at(2026, 10, 1, 6, 30, -7)), AlarmRing("a", at(2026, 10, 2, 6, 30, -7)))
        val gym = rule("g", 17, 15, listOf(1, 3))
        val rung = offline(config(rule(), gym, upcoming = served), synced, synced, at(2026, 12, 1, 0, 0, -8))
        val daily = rung.filter { it.id == "a" }.map { it.at }
        val expected = (1..31).map { at(2026, 10, it, 6, 30, -7) } + (1..30).map { at(2026, 11, it, 6, 30, -8) }
        assertEquals(expected, daily)
        // Tuesdays and Thursdays from past the served two days: Oct 6 to Nov 26.
        val evenings = rung.filter { it.id == "g" }.map { it.at }
        assertEquals(16, evenings.size)
        assertEquals(at(2026, 10, 6, 17, 15, -7), evenings.first())
        assertEquals(at(2026, 11, 26, 17, 15, -8), evenings.last())
        assertEquals(rung.map { it.key }.distinct(), rung.map { it.key })
    }

    @Test fun offline_a_reboot_plans_the_same_rings_again() {
        val synced = at(2026, 11, 2, 5, 0, -8)
        val cfg = AlarmsConfig.parse(config(rule()).toJson().toString())!!  // what a reboot reads back
        val later = at(2026, 11, 20, 12, 0, -8)
        val fired = setOf("a@${at(2026, 11, 20, 6, 30, -8)}")
        val wanted = AlarmPlan.wanted(AlarmRules.expected(cfg, synced, later), emptyList(), fired, later)
        assertEquals((21..23).map { at(2026, 11, it, 6, 30, -8) }, wanted.map { it.at })
        // AlarmManager is empty after a boot: everything is set again.
        assertEquals(wanted, AlarmPlan.diff(wanted, wanted, everything = true).schedule)
    }

    @Test fun offline_a_ring_missed_by_minutes_still_rings_and_an_older_one_does_not() {
        val synced = at(2026, 11, 2, 5, 0, -8)
        val cfg = config(rule())
        // Booted three minutes after the alarm: it is set in the past and goes off at once.
        val justAfter = at(2026, 11, 20, 6, 33, -8)
        assertEquals(at(2026, 11, 20, 6, 30, -8), AlarmRules.rings(cfg, synced, justAfter).first().at)
        val longAfter = at(2026, 11, 20, 9, 0, -8)
        assertEquals(at(2026, 11, 21, 6, 30, -8), AlarmRules.rings(cfg, synced, longAfter).first().at)
    }

    @Test fun offline_a_skipped_ring_a_disabled_alarm_and_a_one_off_do_as_the_server_would() {
        val synced = at(2026, 11, 2, 5, 0, -8)
        val skipped = rule("s", 9, 0, listOf(6)).copy(skipAt = at(2026, 11, 8, 9, 0, -8))
        val off = rule("x").copy(enabled = false)
        val once = AlarmRule("o", hour = 8, onceAt = at(2026, 11, 20, 8, 0, -8))
        val rung = offline(config(skipped, off, once), synced, synced, at(2026, 12, 1, 0, 0, -8))
        assertEquals(
            listOf(
                "s" to at(2026, 11, 15, 9, 0, -8), "o" to at(2026, 11, 20, 8, 0, -8),
                "s" to at(2026, 11, 22, 9, 0, -8), "s" to at(2026, 11, 29, 9, 0, -8),
            ),
            rung.map { it.id to it.at },
        )
    }

    // --- the server heard again ------------------------------------------------------------

    @Test fun on_reconnect_the_servers_alarms_replace_the_ones_planned_offline() {
        val synced = at(2026, 11, 2, 5, 0, -8)
        val offlineNow = at(2026, 11, 20, 12, 0, -8)
        val old = config(rule(), rule("gone", 8, 0))
        val scheduled = AlarmPlan.wanted(AlarmRules.expected(old, synced, offlineNow), emptyList(), emptySet(), offlineNow)
        assertEquals(6, scheduled.size)
        // Meanwhile, elsewhere: the first alarm moved to 07:00 on weekdays, the second deleted.
        val back = at(2026, 11, 20, 13, 0, -8)
        val moved = rule(h = 7, m = 0, days = listOf(0, 1, 2, 3, 4))
        val served = listOf(AlarmRing("a", at(2026, 11, 23, 7, 0, -8)))  // Monday; nothing at the weekend
        val now = config(moved, upcoming = served, revision = 9)
        val wanted = AlarmPlan.wanted(AlarmRules.expected(now, back, back), emptyList(), emptySet(), back)
        val diff = AlarmPlan.diff(scheduled, wanted)
        // Every ring planned from the old rules is taken out; none of them rings.
        assertEquals(scheduled.map { it.key }.sorted(), diff.cancel)
        assertEquals(wanted, diff.schedule)
        assertEquals(
            listOf(at(2026, 11, 23, 7, 0, -8), at(2026, 11, 24, 7, 0, -8), at(2026, 11, 25, 7, 0, -8)),
            wanted.map { it.at },
        )
        assertTrue(wanted.none { it.id == "gone" })
    }

    @Test fun on_reconnect_a_ring_already_rung_here_is_not_rung_again_and_the_next_is_not_lost() {
        val synced = at(2026, 11, 2, 5, 0, -8)
        val cfg = config(rule())
        val rungAt = at(2026, 11, 20, 6, 30, -8)
        // It went off here a minute ago, from the rule; the server, back, still lists it
        // (it has not rung it yet) with tomorrow's. Same occurrence, same key.
        val back = rungAt + 60_000
        val served = listOf(AlarmRing("a", rungAt), AlarmRing("a", rungAt + day))
        val now = cfg.copy(revision = 2, upcoming = served)
        val wanted = AlarmPlan.wanted(AlarmRules.expected(now, back, back), emptyList(), setOf("a@$rungAt"), back)
        assertEquals((1..4).map { rungAt + it * day }, wanted.map { it.at })
        // The rings set from the rule for the next two days and the served ones are the
        // same alarms: nothing is taken out, and only the later ones are new.
        val before = AlarmPlan.wanted(AlarmRules.expected(cfg, synced, back), emptyList(), setOf("a@$rungAt"), back)
        assertEquals(listOf(rungAt + day, rungAt + 2 * day), before.map { it.at })
        val diff = AlarmPlan.diff(before, wanted)
        assertEquals(emptyList<String>(), diff.cancel)
        assertEquals(wanted.drop(2), diff.schedule)
    }

    @Test fun on_reconnect_with_an_older_server_the_rule_rings_go_and_the_served_ones_stay() {
        val synced = at(2026, 11, 2, 5, 0, -8)
        val back = at(2026, 11, 20, 12, 0, -8)
        val scheduled = AlarmPlan.wanted(AlarmRules.expected(config(rule()), synced, back), emptyList(), emptySet(), back)
        val served = listOf(AlarmRing("a", at(2026, 11, 21, 6, 30, -8)), AlarmRing("a", at(2026, 11, 22, 6, 30, -8)))
        val older = AlarmsConfig(4, served, emptyList())
        val wanted = AlarmPlan.wanted(AlarmRules.expected(older, back, back), emptyList(), emptySet(), back)
        assertEquals(served, wanted)
        assertEquals(listOf("a@${at(2026, 11, 23, 6, 30, -8)}"), AlarmPlan.diff(scheduled, wanted).cancel)
    }
}
