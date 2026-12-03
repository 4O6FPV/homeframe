package app.homeframe.tablet

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.Locale
import java.util.TimeZone

/** One app, two uses (#90): the first screen's choice, the poll, the inbox. */
class PersonalTest {
    @Test fun `a phone is offered as somebody's own, a tablet as a room's screen`() {
        assertEquals(UsePolicy.PERSONAL, UsePolicy.suggested(411))
        assertEquals(UsePolicy.ROOM, UsePolicy.suggested(600))
        assertEquals(UsePolicy.ROOM, UsePolicy.suggested(800))
        // Android said nothing: a room's screen, as the app always was.
        assertEquals(UsePolicy.ROOM, UsePolicy.suggested(0))
    }

    @Test fun `a tablet set up before the choice stays a room's screen after the update`() {
        assertEquals(UsePolicy.ROOM, UsePolicy.current("", provisioned = true, demo = false))
        assertEquals(UsePolicy.ROOM, UsePolicy.current("", provisioned = false, demo = true))
        assertNull(UsePolicy.current("", provisioned = false, demo = false))
        assertEquals(UsePolicy.PERSONAL, UsePolicy.current("personal", provisioned = true, demo = false))
        assertNull(UsePolicy.current("wall", provisioned = false, demo = false))
    }

    @Test fun `the admin's switch arrives as a directive and in the config`() {
        assertEquals(Directive.Use("personal"), Directive.parse("""{"type":"use","use":"personal"}"""))
        assertEquals(Directive.Ignored("use"), Directive.parse("""{"type":"use","use":"wall"}"""))
        val cfg = AgentConfig().merge(Json.parseToJsonElement("""{"use":"room","person":null}""").jsonObject)
        assertEquals("room", cfg.use)
        assertEquals("room", cfg.merge(Json.parseToJsonElement("""{}""").jsonObject).use)
    }

    @Test fun `the poll's answer`() {
        val said = PersonalState.from(Json.parseToJsonElement("""
            {"use":"personal","person":{"name":"Sam","user_id":"sam"},
             "messages":[{"id":"a1","text":"Package is here","from":"Alex","urgent":false},{"text":"no id"}],
             "next_event":{"title":"Dentist","start_ms":1767436200000,"all_day":false,"location":"Clinic"}}
        """).jsonObject)
        assertEquals("personal", said.use)
        assertEquals("Sam", said.person)
        assertEquals(listOf(InboxMessage("a1", "Package is here", "Alex", false)), said.messages)
        assertEquals("Dentist", said.nextEvent?.title)
        val room = PersonalState.from(Json.parseToJsonElement("""{"use":"room","person":null}""").jsonObject)
        assertEquals("room", room.use)
        assertTrue(room.messages.isEmpty())
        assertNull(room.nextEvent)
    }

    @Test fun `an event's line`() {
        val utc = TimeZone.getTimeZone("UTC")
        val event = NextEvent("Dentist", 1767436200000, false, "Clinic") // 10:30 UTC
        assertTrue(event.line(Locale.US, utc).startsWith("10:30"))
        assertTrue(event.line(Locale.US, utc).endsWith(" · Clinic"))
        assertEquals("All day", NextEvent("Trip", 0, true, "").line(Locale.US, utc))
        assertNull(NextEvent.from(Json.parseToJsonElement("""{"title":" "}""").jsonObject))
    }

    @Test fun `each message is notified once, the newest last`() {
        val a = InboxMessage("a", "first", "", false)
        val b = InboxMessage("b", "second", "", false)
        // The inbox is newest first: b came after a.
        assertEquals(listOf(a, b), InboxPolicy.fresh(listOf(b, a), emptySet()))
        assertEquals(listOf(b), InboxPolicy.fresh(listOf(b, a), setOf("a")))
        val kept = InboxPolicy.remembered(listOf(b, a), setOf("old"))
        assertEquals(setOf("a", "b", "old"), kept)
        val many = (1..80).map { "m$it" }.toSet()
        assertEquals(InboxPolicy.REMEMBERED, InboxPolicy.remembered(listOf(a), many).size)
        assertTrue("a" in InboxPolicy.remembered(listOf(a), many))
    }
}
