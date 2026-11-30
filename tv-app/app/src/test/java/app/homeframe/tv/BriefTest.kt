package app.homeframe.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.time.ZoneOffset

class BriefTest {
    private val zone = ZoneOffset.UTC
    // 2026-11-01 07:00 UTC
    private val now = 1_793_516_400_000L

    @Test fun parsesThePersonsBriefFromTheBundle() {
        val raw = """{"type":"config","brief":{"person":{"entity_id":"person.alex","id":"person_alex","name":"Alex Example"},
            "date":"2026-11-01","weather":{"condition":"rainy","high":12},
            "events":[{"title":"Dentist","start":"2026-11-01T09:00:00+00:00","start_ms":${now + 2 * 3_600_000L},"all_day":false,
                       "location":"Main St","calendar":"calendar.alex"}],
            "leave_by":[{"at":"x","at_ms":${now + 3_600_000L},"event":"Dentist","minutes":60}],
            "sleep":{"minutes":440},"notes":["Call the plumber"],"future":1}}"""
        val b = json.decodeFromString<Bundle>(raw).brief
        assertEquals("Alex", BriefText.firstName(b))
        assertEquals("Slept 7h 20m", BriefText.sleep(b))
        assertEquals(listOf("Call the plumber"), b?.notes)
        assertEquals(listOf("Leave by 8:00 AM · Dentist"), BriefText.leaves(b, now, zone))
    }

    @Test fun theHousesBriefHasNoNameAndMissingPiecesAreEmpty() {
        val b = json.decodeFromString<Bundle>("""{"brief":{"person":null,"date":"2026-11-01"}}""").brief
        assertNull(BriefText.firstName(b))
        assertNull(BriefText.sleep(b))
        assertEquals(emptyList<String>(), BriefText.leaves(b, now, zone))
        assertNull(json.decodeFromString<Bundle>("{}").brief)
    }

    @Test fun aSharedLeaveByIsNamedAndGoesQuarterOfAnHourAfter() {
        val b = Brief(leave_by = listOf(BriefLeave(at_ms = now + 20 * 60_000L, event = "Swim", name = "Sam")))
        assertEquals(listOf("Sam leaves in 20 min · 7:20 AM · Swim"), BriefText.leaves(b, now, zone))
        assertEquals(emptyList<String>(), BriefText.leaves(b, now + 36 * 60_000L, zone))
    }

    @Test fun everyoneInTheRoomIsGreetedAndGetsTheirOwnLinesNamed() {
        val raw = """{"brief":{"person":null,"date":"2026-11-01",
            "events":[{"title":"Bins","start_ms":$now,"all_day":true}],
            "leave_by":[{"at_ms":${now + 3_600_000L},"event":"Dentist","minutes":25,"name":"Alex"}],
            "people":[
              {"person":{"entity_id":"person.alex","id":"person_alex","name":"Alex Example"},
               "events":[{"title":"Dentist","start_ms":${now + 7_200_000L},"calendar":"calendar.alex"}],
               "leave_by":[{"at_ms":${now + 3_600_000L},"event":"Dentist","minutes":25,"name":"Alex"}],
               "sleep":{"minutes":440},"notes":["Call the plumber","Water the plants"]},
              {"person":{"entity_id":"person.sam","id":"person_sam","name":"Sam"},
               "events":[{"title":"Swim","start_ms":${now + 3_600_000L},"calendar":"calendar.sam"}],
               "notes":["Feed the cat"]}]}}"""
        val b = json.decodeFromString<Bundle>(raw).brief
        assertNull(BriefText.firstName(b))
        assertEquals(listOf("Alex", "Sam"), BriefText.names(b))
        assertEquals("Alex and Sam", BriefText.joinNames(BriefText.names(b)))
        assertEquals("Alex, Sam and Kim", BriefText.joinNames(listOf("Alex", "Sam", "Kim")))
        assertEquals("Alex", BriefText.joinNames(listOf("Alex")))
        // Two lines each at most, leave-by first; the top-level leave-by (for older apps) not said again.
        assertEquals(listOf(
            BriefText.Line("Alex leaves by 8:00 AM · Dentist", leave = true),
            BriefText.Line("Alex slept 7h 20m"),
            BriefText.Line("Sam · Feed the cat"),
        ), BriefText.lines(b, now, zone))
        assertEquals(listOf("Bins", "Swim", "Dentist"), BriefText.events(emptyList(), b).map { it.title })
    }

    @Test fun oneOrNobodyKeepsTheOldLines() {
        val one = Brief(person = BriefPerson(name = "Alex"), sleep = BriefSleep(480), notes = listOf("a", "b", "c"))
        assertEquals(listOf("Alex"), BriefText.names(one))
        assertEquals(listOf("Slept 8h", "a", "b"), BriefText.lines(one, now, zone).map { it.text })
        assertEquals(emptyList<String>(), BriefText.names(Brief()))
        assertEquals(emptyList<BriefText.Line>(), BriefText.lines(null, now, zone))
    }

    @Test fun theBriefsEventsJoinTheTvsOwnOnce() {
        val own = listOf(CalEvent("Dentist", now + 7_200_000L, false, "family"))
        val b = Brief(events = listOf(
            BriefEvent("Dentist", now + 7_200_000L, calendar = "calendar.alex"),
            BriefEvent("Gym", now + 3_600_000L, calendar = "calendar.alex"),
        ))
        val merged = BriefText.events(own, b)
        assertEquals(listOf("Gym", "Dentist"), merged.map { it.title })
        assertEquals("alex", merged.first().calendar)
        assertEquals(own, BriefText.events(own, null))
    }

    @Test fun theTripCountdownIsTheServersLineElseTheBriefsElseNone() {
        val raw = """{"type":"config","trip":{"text":"Vietnam in 4 days","name":"Vietnam","key":"2026-11-05",
            "first_day":"2026-11-05","last_day":"2026-11-19","days":15,"phase":"before","days_until":4},
            "brief":{"person":null,"date":"2026-11-01","trip":"Vietnam in 4 days"}}"""
        val bundle = json.decodeFromString<Bundle>(raw)
        assertEquals(15, bundle.trip?.days)
        assertEquals("Vietnam in 4 days", BriefText.trip(bundle.trip, bundle.brief))
        assertEquals("Las Vegas tomorrow", BriefText.trip(null, Brief(trip = "Las Vegas tomorrow")))
        assertNull(BriefText.trip(null, Brief()))
        assertNull(json.decodeFromString<Bundle>("{}").trip)
    }
}
