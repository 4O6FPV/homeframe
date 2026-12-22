package app.homeframe.tablet

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate

/** The household inbox on the phone (#52, InboxLogic.kt). */
class InboxTest {
    private fun waiting(vararg pairs: Pair<String, Int>) = pairs.map { (id, n) -> InboxWaiting(id, n, "$n things") }

    @Test fun `a new item is notified once, and again only when it proposes more`() {
        val first = waiting("a" to 3)
        assertEquals(listOf("a"), InboxNotifyPolicy.fresh(first, emptySet()).map { it.id })
        val known = InboxNotifyPolicy.remembered(first, emptySet())
        assertEquals(setOf("a=3"), known)
        // One approved: two left, nothing new to say.
        assertTrue(InboxNotifyPolicy.fresh(waiting("a" to 2), known).isEmpty())
        assertEquals(setOf("a=3"), InboxNotifyPolicy.remembered(waiting("a" to 2), known))
        // Read again with more in it, and a second item.
        val more = waiting("a" to 4, "b" to 1)
        assertEquals(listOf("a", "b"), InboxNotifyPolicy.fresh(more, known).map { it.id })
        // Gone from the poll: forgotten.
        assertEquals(emptySet<String>(), InboxNotifyPolicy.remembered(emptyList(), known))
    }

    @Test fun `the poll and the inbox are read as the server says them`() {
        val poll = Json.parseToJsonElement("""{"inbox":[{"id":"f1","count":3,"headline":"3 things from the school flyer"},{"nope":1}]}""").jsonObject
        assertEquals(listOf(InboxWaiting("f1", 3, "3 things from the school flyer")), InboxWaiting.parseAll(poll["inbox"]))
        val box = Json.parseToJsonElement("""{"items":[{"id":"f1","title":"the school flyer","by_name":"Mia","reading":"read",
            "proposals":[{"id":"p1","kind":"event","status":"proposed","title":"Spring concert","confidence":0.95,
              "source":"Thursday 6:30 PM","who":[{"id":"local_mia","name":"Mia"}],"all_day":false,
              "start":"2026-03-12T18:30:00-07:00","end":"2026-03-12T19:30:00-07:00","warnings":["No end time was given: one hour."],
              "may":false},
             {"id":"p2","kind":"todo","status":"approved","title":"Slip","confidence":0.5,"may":true}]}]}""").jsonObject
        val (entry) = InboxEntry.parseAll(box)
        assertEquals("Mia", entry.byName)
        val (concert, slip) = entry.proposals
        assertFalse("a Kid's phone is told it may not", concert.may)
        assertEquals(listOf("Mia"), concert.who)
        assertTrue(concert.waiting)
        assertFalse(slip.waiting)
        assertEquals("Thu, Mar 12 · 6:30 PM", InboxWords.whenText(concert))
        assertEquals("Sure", InboxWords.sureness(concert.confidence))
        assertEquals("Check this", InboxWords.sureness(slip.confidence))
    }

    private fun event(allDay: Boolean, start: String, end: String) = InboxProposal(
        id = "p1", kind = "event", status = "proposed", title = "Concert", confidence = 0.9, source = "", who = emptyList(),
        allDay = allDay, start = start, end = end, location = "", repeat = "", due = "", date = "", slot = "",
        warnings = emptyList(), error = "", may = true,
    )

    @Test fun `an edit moves the event and keeps its length, in wall-clock time`() {
        val p = event(false, "2026-03-12T18:30:00-07:00", "2026-03-12T19:45:00-07:00")
        val edits = InboxWords.edits(p, " Concert (Mia) ", LocalDate.of(2026, 3, 13), "19:00")
        assertEquals(JsonPrimitive("Concert (Mia)"), edits["title"])
        assertEquals(JsonPrimitive("2026-03-13T19:00"), edits["start"])
        assertEquals(JsonPrimitive("2026-03-13T20:15"), edits["end"])
        val kept = InboxWords.edits(p, "Concert", LocalDate.of(2026, 3, 14), null)
        assertEquals(JsonPrimitive("2026-03-14T18:30"), kept["start"])
        val allDay = InboxWords.edits(event(true, "2026-03-09", "2026-03-12"), "Fair", LocalDate.of(2026, 3, 10), null)
        assertEquals(JsonPrimitive("2026-03-13"), allDay["end"])
        assertEquals(LocalDate.of(2026, 3, 9), InboxWords.dayOf(event(true, "2026-03-09", "2026-03-12")))
    }

    @Test fun `a fuller edit sends only what was changed`() {
        val p = event(false, "2026-03-12T18:30:00-07:00", "2026-03-12T19:30:00-07:00")
            .copy(location = "School hall", repeat = "every Thursday", calendar = "calendar.family")
        val same = InboxWords.fullEdits(p, "Concert", null, null,
            InboxMore(location = "School hall", calendar = "calendar.family"))
        assertEquals(setOf("title"), same.keys)
        val moved = InboxWords.fullEdits(p, "Concert", LocalDate.of(2026, 3, 13), null,
            InboxMore(location = " Gym ", calendar = "calendar.sam", once = true))
        assertEquals(JsonPrimitive("Gym"), moved["location"])
        assertEquals(JsonPrimitive("calendar.sam"), moved["calendar"])
        assertEquals(JsonPrimitive(""), moved["rrule"])
        assertEquals(JsonPrimitive("2026-03-13T18:30"), moved["start"])
        // A place cleared is sent as empty; an event that never repeated has no rule to drop.
        val cleared = InboxWords.fullEdits(p.copy(repeat = ""), "Concert", null, null, InboxMore(location = "", once = true))
        assertEquals(JsonPrimitive(""), cleared["location"])
        assertFalse("rrule" in cleared)
    }

    @Test fun `a list item changes its list and a meal its slot`() {
        val slip = event(false, "", "").copy(kind = "todo", list = "todo.shopping")
        assertEquals(JsonPrimitive("todo.school"),
            InboxWords.fullEdits(slip, "Slip", null, null, InboxMore(list = "todo.school", calendar = "calendar.x"))["list"])
        assertFalse("calendar" in InboxWords.fullEdits(slip, "Slip", null, null, InboxMore(calendar = "calendar.x")))
        val chili = event(false, "", "").copy(kind = "meal", date = "2026-03-12", slot = "dinner")
        assertEquals(JsonPrimitive("lunch"), InboxWords.fullEdits(chili, "Chili", null, null, InboxMore(slot = "lunch"))["slot"])
        assertFalse("slot" in InboxWords.fullEdits(chili, "Chili", null, null, InboxMore(slot = "dinner")))
    }

    @Test fun `a picker names what is chosen, or makes the id readable`() {
        val choices = listOf(Choice("calendar.family", "Family"))
        assertEquals("Family", InboxWords.nameOf("calendar.family", choices))
        assertEquals("School runs", InboxWords.nameOf("calendar.school_runs", choices))
    }

    @Test fun `a signal link code is read, and only a signal address is opened`() {
        val ok = Json.parseToJsonElement("""{"code":"K7MQ2X","bot":"+15550100","expires":1.0,"link":"https://signal.me/#p/+15550100"}""").jsonObject
        assertEquals(ChatLink("K7MQ2X", "+15550100", "https://signal.me/#p/+15550100"), ChatLink.parse(ok))
        val odd = Json.parseToJsonElement("""{"code":"K7MQ2X","bot":"+15550100","link":"https://evil.example/x"}""").jsonObject
        assertEquals("", ChatLink.parse(odd)?.link)
        assertEquals(null, ChatLink.parse(Json.parseToJsonElement("""{"detail":"Turn on Signal"}""").jsonObject))
        assertEquals(null, ChatLink.parse(null))
        val tg = Json.parseToJsonElement("""{"code":"K7MQ2X","bot":"homeframe_bot","link":"https://t.me/homeframe_bot?start=K7MQ2X"}""").jsonObject
        assertEquals("https://t.me/homeframe_bot?start=K7MQ2X", ChatLink.parse(tg, "https://t.me/")?.link)
        assertEquals("", ChatLink.parse(tg)?.link)
    }
}
