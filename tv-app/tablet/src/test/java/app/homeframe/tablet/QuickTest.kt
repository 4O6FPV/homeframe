package app.homeframe.tablet

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZonedDateTime

/** Quick add, share, the widgets and the offline queue (#127, QuickLogic.kt). */
class QuickTest {
    private val la = ZoneId.of("America/Los_Angeles")

    @Test fun `an event starts at the next half hour at least a quarter of an hour away`() {
        fun at(h: Int, m: Int) = ZonedDateTime.of(2026, 12, 4, h, m, 0, 0, la)
        assertEquals(at(14, 30), QuickDefaults.start(at(14, 10)))
        assertEquals(at(15, 0), QuickDefaults.start(at(14, 20)))
        assertEquals(at(15, 0), QuickDefaults.start(at(14, 30)))
        assertEquals(at(15, 30), QuickDefaults.start(at(14, 50)))
        // Late in the evening it runs into tomorrow, which the sheet then says.
        assertEquals(ZonedDateTime.of(2026, 12, 5, 0, 0, 0, 0, la), QuickDefaults.start(at(23, 40)))
    }

    @Test fun `times go out with the phone's own offset, an all-day event ends the next day`() {
        val (start, end) = QuickDefaults.timed(ZonedDateTime.of(2026, 12, 4, 15, 30, 12, 5, la))
        assertEquals("2026-12-04T15:30:00-08:00", start)
        assertEquals("2026-12-04T16:30:00-08:00", end)
        assertEquals("2026-12-04" to "2026-12-05", QuickDefaults.allDay(LocalDate.of(2026, 12, 4)))
    }

    @Test fun `the choices and what a Kid's phone may add`() {
        val said = QuickChoices.from(Json.parseToJsonElement("""
            {"calendars":[],"calendar":null,
             "lists":[{"id":"todo.shopping","name":"Shopping"},{"id":"todo.chores","name":"Chores"}],"list":"todo.shopping",
             "meals":false,"slots":["breakfast","lunch","dinner","side"],"slot":"dinner",
             "screens":[{"id":"kitchen","name":"Kitchen wall","room":"Kitchen","online":true,"night":false},
                        {"id":"tv:office","name":"Office TV","online":false}],
             "inbox":true,"show_seconds":{"short":60,"long":600}}
        """).jsonObject)
        assertEquals(listOf(QuickKind.TODO), said.kinds(known = true))
        assertEquals(QuickKind.entries.toList(), QuickChoices().kinds(known = false))
        assertEquals("Shopping", said.listName(null))
        assertEquals("Chores", said.listName("todo.chores"))
        assertNull(said.calendarName(null))
        assertEquals("Kitchen", said.screens[0].detail)
        assertFalse(said.screens[1].online)
        assertEquals(600, said.showLong)
        assertEquals(QuickKind.EVENT, QuickKind.of("event"))
        assertEquals(QuickKind.TODO, QuickKind.of(null))
        assertEquals(QuickKind.TODO, QuickKind.of("nonsense"))
    }

    @Test fun `what an answer means for the queue`() {
        assertEquals(Outcome.SENT, OutboxPolicy.outcome(200))
        assertEquals(Outcome.RETRY, OutboxPolicy.outcome(null))
        assertEquals(Outcome.RETRY, OutboxPolicy.outcome(503))
        assertEquals(Outcome.RETRY, OutboxPolicy.outcome(429))
        assertEquals(Outcome.RETRY, OutboxPolicy.outcome(401))
        assertEquals(Outcome.DROP, OutboxPolicy.outcome(403))
        assertEquals(Outcome.DROP, OutboxPolicy.outcome(422))
        assertEquals(Outcome.DROP, OutboxPolicy.outcome(409))
    }

    @Test fun `the queue survives being written and read back, in order`() {
        val a = Pending("id-1", "todo", "Eggs", buildJsonObject { put("kind", "todo"); put("title", "Eggs") }, 1L)
        val b = Pending("id-2", "share", "trip.pdf", buildJsonObject { put("to", "inbox") }, 2L, tries = 3, file = "/x/y", mime = "application/pdf")
        val back = Pending.parseAll(Pending.writeAll(listOf(a, b)))
        assertEquals(listOf(a, b), back)
        assertEquals(emptyList<Pending>(), Pending.parseAll("not json"))
        assertEquals(emptyList<Pending>(), Pending.parseAll(""))
    }

    @Test fun `a tick shows at once and stays until the server has it`() {
        val chores = ChoreItem.parseAll(Json.parseToJsonElement("""
            [{"id":"feed","name":"Feed the cat","points":2,"done":false},
             {"id":"bins","name":"Bins out","points":0,"done":true},
             {"id":"bed","name":"Make the bed","done":false}]
        """))
        val tick = Pending("q1", "chore", "Feed the cat", buildJsonObject { put("kind", "chore"); put("chore_id", "feed"); put("done", true) }, 1L)
        val shown = ChoresView.shown(chores, listOf(tick))
        assertEquals(listOf("bed", "feed", "bins"), shown.map { it.id })
        assertTrue(shown.first { it.id == "feed" }.done)
        assertEquals(1, ChoresView.left(shown))
        val untick = tick.copy(body = buildJsonObject { put("kind", "chore"); put("chore_id", "bins"); put("done", false) })
        assertFalse(ChoresView.shown(chores, listOf(untick)).first { it.id == "bins" }.done)
        assertEquals(chores, ChoreItem.parseAll(Json.parseToJsonElement(ChoreItem.writeAll(chores))))
    }

    @Test fun `the household's answer`() {
        val h = Household.from(Json.parseToJsonElement("""{"home":["Sam"],"away":["Alex"],"open":["Back door"],"open_count":3}""").jsonObject)!!
        assertEquals(listOf("Sam"), h.home)
        assertEquals(3, h.openCount)
        // A Kid's phone is not told what is open: no line at all, not "all closed".
        val kid = Household.from(Json.parseToJsonElement("""{"home":[],"away":[]}""").jsonObject)!!
        assertNull(kid.open)
        assertNull(Household.from(null))
    }

    @Test fun `what can be shared`() {
        assertEquals(ShareKind.PHOTO, ShareKind.of("image/jpeg"))
        assertEquals(ShareKind.PHOTO, ShareKind.of("IMAGE/HEIC"))
        assertEquals(ShareKind.PDF, ShareKind.of("application/pdf"))
        assertEquals(ShareKind.TEXT, ShareKind.of("text/plain"))
        assertEquals(ShareKind.OTHER, ShareKind.of("application/zip"))
        assertEquals(ShareKind.OTHER, ShareKind.of(null))
    }

    @Test fun `shared words keep a subject the text does not already start with`() {
        assertEquals("Bake sale\n\nFriday 3 PM", ShareKind.words("Bake sale", "  Friday 3 PM "))
        assertEquals("Bake sale Friday", ShareKind.words("Bake sale", "Bake sale Friday"))
        assertEquals("https://example.com/flyer", ShareKind.words(null, "https://example.com/flyer"))
        assertEquals("", ShareKind.words(" ", null))
        assertEquals(5, ShareKind.words(null, "abcdefgh", max = 5).length)
    }

    @Test fun `a task goes to a list that keeps due dates, and a Kid's phone may add one`() {
        val said = QuickChoices.from(Json.parseToJsonElement("""
            {"calendars":[],"lists":[{"id":"todo.shopping","name":"Shopping"},{"id":"todo.home","name":"Home"}],
             "task_lists":[{"id":"todo.home","name":"Home","due":true},{"id":"todo.shopping","name":"Shopping","due":false}],
             "task_list":"todo.home","meals":true}
        """).jsonObject)
        assertEquals(listOf(QuickKind.TASK, QuickKind.TODO, QuickKind.MEAL), said.kinds(known = true))
        assertEquals("Home", said.taskListName(null))
        assertTrue(said.keepsDue(null))
        assertFalse(said.keepsDue("todo.shopping"))
        assertEquals(QuickKind.TASK, QuickKind.of("task"))
        // An older server says nothing of tasks: no Task chip.
        val old = QuickChoices.from(Json.parseToJsonElement("""{"lists":[{"id":"todo.a","name":"A"}]}""").jsonObject)
        assertEquals(listOf(QuickKind.TODO), old.kinds(known = true))
    }

    private val messageChoices = MessageChoices.from(Json.parseToJsonElement("""
        {"send":true,"to_rooms":true,"choose_screens":true,
         "people":[{"id":"person.alex","name":"Alex","phone":false,"me":false},{"id":"person.sam","name":"Sam","phone":true,"me":true}],
         "rooms":[{"id":"kitchen","name":"Kitchen"}],
         "screens":[{"id":"kitchen-wall","name":"Kitchen wall","room":"kitchen","room_name":"Kitchen","online":true},
                    {"id":"office-tab","name":"Office tablet","room":"office","room_name":"Office","online":false}]}
    """).jsonObject)

    @Test fun `what a message may go to`() {
        assertTrue(messageChoices.send && messageChoices.toRooms && messageChoices.chooseScreens)
        assertEquals(listOf("Alex", "Sam"), messageChoices.people.map { it.name })
        assertTrue(messageChoices.people[1].me)
        assertFalse(messageChoices.screens[1].online)
        assertEquals("Kitchen wall · Kitchen", messageChoices.screens[0].label)
        val kitchen = MessageTo("kitchen", "Kitchen", room = true)
        assertEquals(listOf("kitchen-wall"), messageChoices.screensFor(kitchen).map { it.id })
        assertEquals(2, messageChoices.screensFor(MessageTo("person.alex", "Alex", room = false)).size)
        assertEquals(emptyList<MessageScreen>(), messageChoices.screensFor(null))
        // A Kid's phone: no rooms, no screens to choose, whatever the lists say.
        val kid = messageChoices.copy(toRooms = false, chooseScreens = false)
        assertEquals(emptyList<MessageScreen>(), kid.screensFor(kitchen))
        assertFalse(MessageChoices.from(null).send)
    }

    @Test fun `a message's action says only what was chosen`() {
        val alex = MessageTo("person.alex", "Alex", room = false)
        val plain = MessageDraft(alex, "  Dinner's ready  ").tidy(messageChoices).body()
        assertEquals("""{"kind":"message","text":"Dinner's ready","person":"person.alex"}""", plain.toString())
        val both = MessageDraft(alex, "Look", MessageWhere.BOTH, listOf("office-tab", "gone"), urgent = true).tidy(messageChoices).body()
        assertEquals("""{"kind":"message","text":"Look","person":"person.alex","deliver":"both","screens":["office-tab"],"urgent":true}""", both.toString())
        // Their phone only: no screens. A room: no "where".
        val phone = MessageDraft(alex, "Hi", MessageWhere.PHONE, listOf("office-tab")).tidy(messageChoices)
        assertEquals(emptyList<String>(), phone.screens)
        val room = MessageDraft(MessageTo("kitchen", "Kitchen", room = true), "Hi", MessageWhere.BOTH, listOf("kitchen-wall", "office-tab")).tidy(messageChoices)
        assertEquals(MessageWhere.AUTO, room.where)
        assertEquals(listOf("kitchen-wall"), room.screens)
        assertEquals("""{"kind":"message","text":"Hi","room":"kitchen","screens":["kitchen-wall"]}""", room.body().toString())
        assertFalse(MessageDraft(null, "Hi").ready())
        assertFalse(MessageDraft(alex, "  ").ready())
        assertTrue(MessageDraft(alex, "Hi").ready())
        assertEquals(300, MessageDraft(alex, "x".repeat(400)).body()["text"].toString().length - 2)
    }

    @Test fun `the library's albums and a page of photos, only from the server's own picture route`() {
        val albums = LibraryPhotos.albums(Json.parseToJsonElement("""
            {"albums":[{"id":"trips","name":"Trips","kind":"immich"},{"id":"phones","kind":"upload"},
                       {"id":"../etc","name":"Nope"},{"name":"No id"},"junk"]}
        """).jsonObject)
        assertEquals(listOf(PhotoAlbum("trips", "Trips", "immich"), PhotoAlbum("phones", "phones", "upload")), albums)
        assertTrue(LibraryPhotos.albums(null).isEmpty())

        val page = LibraryPhotos.page(Json.parseToJsonElement("""
            {"album":"trips","total":64,"offset":30,"photos":[
              {"ref":"i/abc-123","url":"/api/wallpapers/img/i/abc-123?size=sd","taken":"2025-05-01"},
              {"ref":"u/9f","url":"/api/wallpapers/img/u/9f?size=sd","taken":null},
              {"ref":"i/elsewhere","url":"https://example.com/x.jpg"},
              {"ref":"v/clip","url":"/api/wallpapers/img/v/clip?size=sd"}]}
        """).jsonObject)
        assertEquals(listOf("i/abc-123", "u/9f"), page.photos.map { it.ref })
        assertEquals("2025-05-01", page.photos[0].taken)
        assertEquals("", page.photos[1].taken)
        assertTrue(page.earlier)
        assertTrue(page.later)
        val last = PhotoPage(page.photos, total = 32, offset = 30)
        assertFalse(last.later)
        assertFalse(LibraryPhotos.page(null).earlier)

        assertEquals("/api/agent/personal/photos/trips?offset=30&limit=30", LibraryPhotos.albumPath("trips", 30))
        assertEquals("/api/agent/personal/photos/trips?offset=0&limit=120", LibraryPhotos.albumPath("trips", -5, 500))
        assertNull(LibraryPhotos.albumPath("../quick", 0))
    }

    @Test fun `showing a library photo names the photo, the screen and how long`() {
        val body = LibraryPhotos.showBody("i/abc-123", "trips", "tv:living", 9000, "  Remember this?  ")
        assertEquals("""{"ref":"i/abc-123","album":"trips","target":"screen:tv:living","seconds":600,"note":"Remember this?"}""", body.toString())
        assertEquals(140, LibraryPhotos.showBody("u/9f", "phones", "kitchen", 5, "x".repeat(300)).str("note")!!.length)
        assertEquals(10.0, LibraryPhotos.showBody("u/9f", "phones", "kitchen", 5, "").num("seconds"))
        // Night there: the server says which screens wait.
        assertEquals(listOf("Bedroom wall"), LibraryPhotos.held(Json.parseToJsonElement(
            """{"ok":true,"walls":[],"tvs":[],"held":["Bedroom wall"],"shown":0}""").jsonObject))
        assertTrue(LibraryPhotos.held(null).isEmpty())
        // Offline or rate limited is "not now"; a photo that is not in the album is never.
        assertEquals(Outcome.RETRY, OutboxPolicy.outcome(null))
        assertEquals(Outcome.RETRY, OutboxPolicy.outcome(429))
        assertEquals(Outcome.DROP, OutboxPolicy.outcome(404))
    }
}
