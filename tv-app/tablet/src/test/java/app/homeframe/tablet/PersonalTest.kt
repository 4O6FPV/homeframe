package app.homeframe.tablet

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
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
            {"use":"personal","person":{"name":"Sam","user_id":"sam"},"public_url":"https://home.example.com",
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
        // Only an https address is one to send the key to away from home.
        assertEquals("https://home.example.com", said.publicUrl)
        assertEquals("", room.publicUrl)
        assertEquals("", PersonalState.from(Json.parseToJsonElement("""{"public_url":"http://x.example.com"}""").jsonObject).publicUrl)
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

    @Test fun `checks come often for half an hour after use, then stop`() {
        val used = 1_000_000L
        assertEquals(FollowUpPolicy.FAST_MS, FollowUpPolicy.nextDelayMs(used, used))
        assertEquals(FollowUpPolicy.FAST_MS, FollowUpPolicy.nextDelayMs(used + 9 * 60_000L, used))
        assertEquals(FollowUpPolicy.SLOW_MS, FollowUpPolicy.nextDelayMs(used + 10 * 60_000L, used))
        assertEquals(FollowUpPolicy.SLOW_MS, FollowUpPolicy.nextDelayMs(used + 29 * 60_000L, used))
        assertNull(FollowUpPolicy.nextDelayMs(used + 30 * 60_000L, used))
        // Never used: only the periodic check.
        assertNull(FollowUpPolicy.nextDelayMs(used, 0L))
        // The clock went back: start again rather than stop.
        assertEquals(FollowUpPolicy.FAST_MS, FollowUpPolicy.nextDelayMs(used - 5_000L, used))
    }

    @Test fun `a message's link opens it, and nothing else is one`() {
        assertEquals("homeframe://message/0123456789ab", MessageLink.uri("0123456789ab"))
        assertEquals(
            "intent://message/0123456789ab#Intent;scheme=homeframe;package=app.homeframe.tablet;end",
            MessageLink.intentUri("0123456789ab", "app.homeframe.tablet"),
        )
        assertEquals("0123456789ab", MessageLink.id("homeframe", "message", "/0123456789ab"))
        assertEquals("0123456789ab", MessageLink.id("HOMEFRAME", "message", "/0123456789ab/"))
        assertNull(MessageLink.id("https", "message", "/0123456789ab"))
        assertNull(MessageLink.id("homeframe", "board", "/0123456789ab"))
        assertNull(MessageLink.id("homeframe", "message", "/../admin"))
        assertNull(MessageLink.id("homeframe", "message", "/0123456789AB"))
        assertNull(MessageLink.id("homeframe", "message", null))
    }

    @Test fun `home address first on an open, the last good one otherwise`() {
        val lan = "http://10.0.0.5:8080"
        val pub = "https://home.example.com"
        assertEquals(listOf(lan, pub), ServerChoice.order(lan, pub, pub, recheckLan = true))
        assertEquals(listOf(pub, lan), ServerChoice.order(lan, pub, pub, recheckLan = false))
        assertEquals(listOf(lan, pub), ServerChoice.order(lan, pub, "", recheckLan = false))
        // No public address: only home, whatever was last.
        assertEquals(listOf(lan), ServerChoice.order(lan, "", pub, recheckLan = false))
        assertEquals(listOf(lan), ServerChoice.order("$lan/", lan, "", recheckLan = true))
        assertEquals(pub, ServerChoice.current(lan, pub, "$pub/"))
        assertEquals(lan, ServerChoice.current(lan, pub, "https://old.example.com"))
    }

    @Test fun `a sign-in page in front of the server is told from the server`() {
        // Redirected to Authelia's host: a sign-in page.
        assertTrue(SignInWall.detect(200, "text/html; charset=utf-8", "home.example.com", "auth.example.com"))
        // A web page where JSON was asked for.
        assertTrue(SignInWall.detect(401, "text/html", "home.example.com", "home.example.com"))
        assertTrue(SignInWall.detect(302, null, "home.example.com", "home.example.com"))
        // The server itself, refusing the key or answering: not a wall.
        assertFalse(SignInWall.detect(401, "application/json", "home.example.com", "home.example.com"))
        assertFalse(SignInWall.detect(200, "application/json", "HOME.example.com", "home.example.com"))
    }

    @Test fun `the board's own pages and a sign-in redirect stay in the app`() {
        val servers = listOf("http://10.0.0.5:8080", "https://home.example.com")
        assertTrue(LinkPolicy.staysInApp("http://10.0.0.5:8080/dashboards/sam", servers, isRedirect = false))
        assertTrue(LinkPolicy.staysInApp("https://home.example.com:443/panel", servers, isRedirect = false))
        assertTrue(LinkPolicy.staysInApp("https://auth.example.com/?rd=x", servers, isRedirect = true))
        assertFalse(LinkPolicy.staysInApp("https://auth.example.com/", servers, isRedirect = false))
        assertFalse(LinkPolicy.staysInApp("http://home.example.com/panel", servers, isRedirect = false))
        assertFalse(LinkPolicy.staysInApp("not a url", servers, isRedirect = false))
    }

    @Test fun `the board's App settings message is taken from someone's own app only`() {
        val servers = listOf("http://10.0.0.5:8080", "https://home.example.com")
        assertEquals("HomeframeApp", AppBridge.NAME)
        assertTrue(AppBridge.maySettings(UsePolicy.PERSONAL, "http://10.0.0.5:8080/panel?token=x", servers))
        assertTrue(AppBridge.maySettings(UsePolicy.PERSONAL, "https://home.example.com/dashboards/sam", servers))
        // A room's screen never: it keeps its hidden exit and its PIN.
        assertFalse(AppBridge.maySettings(UsePolicy.ROOM, "http://10.0.0.5:8080/panel", servers))
        assertFalse(AppBridge.maySettings("", "http://10.0.0.5:8080/panel", servers))
    }

    @Test fun `a page that is not the server's asks for Settings in vain`() {
        val servers = listOf("http://10.0.0.5:8080", "https://home.example.com")
        // A proxy's sign-in page, another site, another scheme or port, no page at all.
        assertFalse(AppBridge.maySettings(UsePolicy.PERSONAL, "https://auth.example.com/?rd=x", servers))
        assertFalse(AppBridge.maySettings(UsePolicy.PERSONAL, "http://home.example.com/panel", servers))
        assertFalse(AppBridge.maySettings(UsePolicy.PERSONAL, "http://10.0.0.5:9000/panel", servers))
        assertFalse(AppBridge.maySettings(UsePolicy.PERSONAL, "about:blank", servers))
        assertFalse(AppBridge.maySettings(UsePolicy.PERSONAL, "data:text/html,<p>hi</p>", servers))
        assertFalse(AppBridge.maySettings(UsePolicy.PERSONAL, null, servers))
        assertFalse(AppBridge.maySettings(UsePolicy.PERSONAL, "http://10.0.0.5:8080/panel", emptyList()))
    }

    @Test fun `the bridge is put only in frames of the servers' own origins`() {
        assertEquals(
            setOf("http://10.0.0.5:8080", "https://home.example.com"),
            AppBridge.originRules(listOf("http://10.0.0.5:8080/", "https://Home.Example.com:443/x")),
        )
        assertEquals(setOf("http://board.example.com", "https://board.example.com:8443"),
            AppBridge.originRules(listOf("http://board.example.com:80", "https://board.example.com:8443")))
        // Nothing that is not a web origin: no rule, so no object anywhere for it.
        assertEquals(emptySet<String>(), AppBridge.originRules(listOf("", "file:///sdcard/x.html", "not a url", "data:text/html,x")))
    }

    @Test fun `only the board's own page itself opens Settings through the listener`() {
        val servers = listOf("http://10.0.0.5:8080", "https://home.example.com")
        val ask = AppBridge.OPEN_SETTINGS
        assertTrue(AppBridge.mayMessage(UsePolicy.PERSONAL, ask, "http://10.0.0.5:8080", true, servers))
        assertTrue(AppBridge.mayMessage(UsePolicy.PERSONAL, ask, "https://home.example.com", true, servers))
        // A frame in the board (a custom tile's frames are opaque: "null"), even one of the
        // server's own origin, never.
        assertFalse(AppBridge.mayMessage(UsePolicy.PERSONAL, ask, "http://10.0.0.5:8080", false, servers))
        assertFalse(AppBridge.mayMessage(UsePolicy.PERSONAL, ask, "null", true, servers))
        assertFalse(AppBridge.mayMessage(UsePolicy.PERSONAL, ask, "https://auth.example.com", true, servers))
        // Any other message, or a room's screen.
        assertFalse(AppBridge.mayMessage(UsePolicy.PERSONAL, "unpair", "http://10.0.0.5:8080", true, servers))
        assertFalse(AppBridge.mayMessage(UsePolicy.PERSONAL, null, "http://10.0.0.5:8080", true, servers))
        assertFalse(AppBridge.mayMessage(UsePolicy.ROOM, ask, "http://10.0.0.5:8080", true, servers))
    }

    @Test fun `the Settings arrow goes back to the board, opening it when Settings was opened alone`() {
        // From the board's menu: the board is beneath, closing Settings shows it.
        assertFalse(AppBridge.backOpensBoard(UsePolicy.PERSONAL, taskRoot = false))
        // From the launcher icon's long press or the tile: no board beneath yet.
        assertTrue(AppBridge.backOpensBoard(UsePolicy.PERSONAL, taskRoot = true))
        // Not set up yet, or a room's screen: it just closes.
        assertFalse(AppBridge.backOpensBoard("", taskRoot = true))
        assertFalse(AppBridge.backOpensBoard(UsePolicy.ROOM, taskRoot = true))
    }

    @Test fun `the messages widget reads the poll's latest messages`() {
        val said = RecentMessage.parseAll(Json.parseToJsonElement("""[
            {"id":"aaaaaaaaaaaa","text":"Dinner's ready","from":"Alex","urgent":true,"sent_at":1765900800.5,"live":true},
            {"id":"bbbbbbbbbbbb","text":"Back at six","from":"","sent_at":1765800000,"live":false},
            {"id":"","text":"no id"},
            {"id":"cccccccccccc","text":"  "},
            "not a message"
        ]"""))
        assertEquals(listOf("aaaaaaaaaaaa", "bbbbbbbbbbbb"), said.map { it.id })
        assertTrue(said[0].live && said[0].urgent)
        assertEquals(1765900800500L, said[0].sentMs)
        assertFalse(said[1].live || said[1].urgent)
        assertEquals("", said[1].from)
        assertEquals(emptyList<RecentMessage>(), RecentMessage.parseAll(null))
    }

    @Test fun `a widget message says today's time, a weekday this week, else a date`() {
        val utc = TimeZone.getTimeZone("UTC")
        val now = 1765900800000L // a Tuesday, 16:00 UTC
        fun at(ms: Long) = RecentMessage("aaaaaaaaaaaa", "Hi", "", false, ms, true).time(now, Locale.US, utc)
        assertTrue(at(now - 3_600_000L).startsWith("3:00"))
        assertEquals("Sun", at(now - 2 * 86_400_000L))
        assertTrue(at(now - 15 * 86_400_000L).startsWith("12/1/"))
        assertEquals("", at(0L))
    }

    @Test fun `a message opened from the widget is no longer new there`() {
        val kept = """[{"id":"aaaaaaaaaaaa","text":"Hi","live":true},{"id":"bbbbbbbbbbbb","text":"Yo","live":true}]"""
        val after = RecentMessage.parseAll(Json.parseToJsonElement(RecentMessage.markSeen(kept, "aaaaaaaaaaaa")))
        assertEquals(listOf(false, true), after.map { it.live })
        assertEquals("not json", RecentMessage.markSeen("not json", "aaaaaaaaaaaa"))
    }
}
