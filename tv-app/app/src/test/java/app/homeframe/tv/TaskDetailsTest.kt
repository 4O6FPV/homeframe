package app.homeframe.tv

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.time.ZoneId

/** A task's details on the TV's lists page (#239, TaskDetails.kt): the screens' editor's rules. */
class TaskDetailsTest {
    private val zone = ZoneId.of("America/Los_Angeles")
    private val today = LocalDate.of(2026, 12, 20)
    private val all = TaskFields(due = true, dueTime = true, priorities = listOf("high", "medium", "low"), parent = true)

    private fun answer(text: String) = Json.parseToJsonElement(text).jsonObject

    @Test fun onlyWhatTheListKeepsIsOffered() {
        val lists = Lists.parse(answer("""{"ok":true,"lists":[
            {"id":"todo.ha","name":"HA","may_check":true,"fields":{"due":true,"due_time":false,"priorities":[],"parent":false},"items":[]},
            {"id":"todo.mine","name":"Mine","may_check":true,"fields":{"due":true,"due_time":true,"priorities":["low","high"],"parent":true},"items":[]},
            {"id":"todo.read","name":"Read","may_check":false,"items":[]}]}"""))!!
        assertEquals(TaskFields(due = true), lists[0].fields)
        // in the screens' order, whatever order the server sent
        assertEquals(listOf("high", "low"), lists[1].fields.priorities)
        assertTrue(lists[1].fields.parent && lists[1].fields.dueTime)
        assertFalse(lists[2].fields.any)
        // a due time without a due date is no due time
        assertFalse(TaskFields.parse(answer("""{"due":false,"due_time":true}""")).dueTime)
    }

    @Test fun anItemReadsItsDetailsAndWhetherItWaits() {
        val list = Lists.parse(answer("""{"ok":true,"lists":[{"id":"todo.mine","name":"Mine","may_check":true,"items":[
            {"uid":"a","summary":"Plumber","done":false,"due":"2026-12-24","priority":"high","waiting":true},
            {"uid":"b","summary":"Receipt","done":false,"parent":"a"}]}]}"""))!![0]
        assertEquals(ListItem("a", "Plumber", false, "2026-12-24", "high", "", true), list.items[0])
        assertEquals("a", list.items[1].parent)
        assertFalse(list.items[1].waiting)
    }

    @Test fun theDraftReadsADayOrADayAndATime() {
        val day = TaskDetails.draftOf(ListItem("a", "x", false, due = "2026-12-24"), zone)
        assertEquals(TaskDraft(LocalDate.of(2026, 12, 24), null), day)
        val timed = TaskDetails.draftOf(ListItem("a", "x", false, due = "2026-12-24T17:30:00+00:00", priority = "urgent"), zone)
        assertEquals(TaskDraft(LocalDate.of(2026, 12, 24), LocalTime.of(9, 30), ""), timed)
        assertEquals(TaskDraft(), TaskDetails.draftOf(ListItem("a", "x", false, due = "soon"), zone))
    }

    @Test fun theDayAndTheTimeMoveBySteps() {
        assertEquals(today.plusDays(1), TaskDetails.shiftDay(null, 1, today))
        assertEquals(LocalDate.of(2026, 12, 31), TaskDetails.shiftDay(LocalDate.of(2027, 1, 1), -1, today))
        assertEquals(LocalTime.of(9, 0), TaskDetails.shiftTime(null, 30))
        assertEquals(LocalTime.of(10, 0), TaskDetails.shiftTime(LocalTime.of(9, 30), 30))
        assertEquals(LocalTime.of(23, 30), TaskDetails.shiftTime(LocalTime.of(23, 30), 30))
        assertEquals(LocalTime.of(0, 0), TaskDetails.shiftTime(LocalTime.of(0, 0), -30))
    }

    @Test fun onlyWhatChangedIsSentAndOnlyWhatTheListKeeps() {
        val first = TaskDraft(LocalDate.of(2026, 12, 24), null, "low", "")
        assertNull(TaskDetails.patch(first, first, all))
        assertEquals(mapOf("priority" to JsonPrimitive("high")), TaskDetails.patch(first.copy(priority = "high"), first, all))
        assertEquals(mapOf("due_date" to JsonNull), TaskDetails.patch(first.copy(day = null), first, all))
        assertEquals(mapOf("due_datetime" to JsonPrimitive("2026-12-24T09:30:00")),
            TaskDetails.patch(first.copy(time = LocalTime.of(9, 30)), first, all))
        // a list that keeps no time: the day alone
        val dayOnly = TaskFields(due = true)
        assertEquals(mapOf("due_date" to JsonPrimitive("2026-12-25")),
            TaskDetails.patch(first.copy(day = LocalDate.of(2026, 12, 25), time = LocalTime.of(9, 0)), first, dayOnly))
        // a list that keeps no priority or parent: those are never sent
        assertNull(TaskDetails.patch(first.copy(priority = "high", parent = "b"), first, dayOnly))
        assertEquals(mapOf("parent" to JsonPrimitive("")), TaskDetails.patch(first, first.copy(parent = "b"), all))
    }

    @Test fun aTaskSitsUnderAnOpenTaskNotItselfNorItsOwnSubTask() {
        val a = ListItem("a", "A", false)
        val items = listOf(a, ListItem("b", "B", false, parent = "a"), ListItem("c", "C", true), ListItem("d", "D", false))
        assertEquals(listOf("d"), TaskDetails.parentChoices(a, items).map { it.uid })
    }

    @Test fun subTasksSitUnderTheirParentOneLevelDeep() {
        val items = listOf(ListItem("b", "B", false, parent = "a"), ListItem("a", "A", false), ListItem("c", "C", false),
            ListItem("x", "X", false, parent = "y"), ListItem("y", "Y", false, parent = "x"))
        assertEquals(listOf("a" to false, "b" to true, "c" to false, "x" to true, "y" to true),
            TaskDetails.nested(items).map { it.first.uid to it.second })
    }

    @Test fun theLineUnderATaskSaysWhenItIsDue() {
        val now = LocalDateTime.of(2026, 12, 20, 12, 0)
        fun due(s: String, done: Boolean = false) = TaskDetails.due(ListItem("a", "x", done, due = s), now, zone)
        assertEquals(TaskDetails.Due.Overdue, due("2026-12-19"))
        assertEquals(TaskDetails.Due.Today(null), due("2026-12-20"))
        assertEquals(TaskDetails.Due.Overdue, due("2026-12-20T11:00:00"))
        assertEquals(TaskDetails.Due.Today(LocalTime.of(15, 0)), due("2026-12-20T15:00:00"))
        assertEquals(TaskDetails.Due.Tomorrow(null), due("2026-12-21"))
        assertEquals(TaskDetails.Due.On(LocalDate.of(2026, 12, 24)), due("2026-12-24"))
        assertNull(due("2026-12-19", done = true))
        assertNull(due(""))
    }

    @Test fun aSavedChangeShowsAtOnce() {
        val lists = listOf(HouseList("todo.mine", "Mine", true, true, listOf(ListItem("a", "A", false, due = "2026-12-24"))))
        val draft = TaskDraft(LocalDate.of(2026, 12, 25), LocalTime.of(9, 0), "high", "")
        val item = TaskDetails.applied(lists, "todo.mine", "a", draft, all)[0].items[0]
        assertEquals("2026-12-25T09:00:00", item.due)
        assertEquals("high", item.priority)
        assertEquals("2026-12-25", TaskDetails.applied(lists, "todo.mine", "a", draft, TaskFields(due = true))[0].items[0].due)
    }

    @Test fun aClearedDueDateGoesAsJsonNull() {
        var sent: JsonObject? = null
        kotlinx.coroutines.runBlocking {
            HubAsk.ask("tv_list_update", mapOf("list" to "todo.mine", "due_date" to JsonNull), timeoutMs = 10) { sent = it; true }
        }
        assertEquals(JsonNull, sent!!["due_date"])
    }

    @Test fun theDemoHouseKeepsDetailsOnItsOwnList() {
        val demo = DemoLists()
        assertTrue(demo.update("todo.chores", "c1", answer("""{"due_date":"2026-12-24","priority":"high"}""")))
        assertFalse(demo.update("todo.shopping_list", "s1", answer("""{"priority":"high"}""")))
        val lists = Lists.parse(answer("""{"ok":true,"lists":${demo.json()}}"""))!!
        val chores = lists.first { it.id == "todo.chores" }
        assertTrue(chores.fields.parent)
        assertEquals("high", chores.items.first { it.uid == "c1" }.priority)
        assertFalse(lists.first { it.id == "todo.shopping_list" }.fields.any)
    }
}
