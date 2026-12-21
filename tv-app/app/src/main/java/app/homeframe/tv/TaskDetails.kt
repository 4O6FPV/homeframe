package app.homeframe.tv

import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.temporal.ChronoUnit

/**
 * A task's details on the lists page (#239): when it is due, how much it matters, and which
 * task it sits under, set with the remote. The screens' own editor's rules (frontend
 * widgets/tier2/todo-details.js), without Android in the way (unit-tested).
 *
 * Only what the list keeps is offered: the server reads it from the list's own state and sends
 * it as the list's `fields` (backend tv/ha_proxy.py `task_fields`). A list with none of them
 * has no Details button. The server still checks every change, and a service's refusal comes
 * back in its own words. The day and the time move by steps and choices, never typed.
 */
data class TaskFields(val due: Boolean = false, val dueTime: Boolean = false,
                      val priorities: List<String> = emptyList(), val parent: Boolean = false) {
    /** Has the list any detail to set? */
    val any get() = due || priorities.isNotEmpty() || parent

    companion object {
        val NONE = TaskFields()

        /** The list's `fields` from `tv_lists`; none when the TV may not change the list. */
        fun parse(o: JsonObject?): TaskFields {
            if (o == null) return NONE
            fun flag(k: String) = (o[k] as? JsonPrimitive)?.booleanOrNull == true
            val kept = runCatching { o["priorities"]?.jsonArray }.getOrNull().orEmpty()
                .mapNotNull { (it as? JsonPrimitive)?.contentOrNull }
            return TaskFields(flag("due"), flag("due") && flag("due_time"),
                TaskDetails.PRIORITIES.filter { it in kept }, flag("parent"))
        }
    }
}

/** A task as the editor holds it: no [day] is no due date; [time] only with a day. */
data class TaskDraft(val day: LocalDate? = null, val time: LocalTime? = null,
                     val priority: String = "", val parent: String = "")

object TaskDetails {
    val PRIORITIES = listOf("high", "medium", "low")
    /** How far one press of the time's − or + moves it. */
    const val TIME_STEP_MINUTES = 30L
    /** The time a due time starts at when one is first given. */
    val FIRST_TIME: LocalTime = LocalTime.of(9, 0)

    /** A due date or time as the server sends it ("2026-12-24", or a date and time). */
    fun dueOf(due: String, zone: ZoneId = ZoneId.systemDefault()): Pair<LocalDate, LocalTime?>? {
        if (due.length < 10) return null
        if (due.length == 10) return runCatching { LocalDate.parse(due) to null }.getOrNull()
        val at = runCatching { OffsetDateTime.parse(due).atZoneSameInstant(zone).toLocalDateTime() }.getOrNull()
            ?: runCatching { LocalDateTime.parse(due) }.getOrNull() ?: return null
        return at.toLocalDate() to at.toLocalTime().withSecond(0).withNano(0)
    }

    fun draftOf(item: ListItem, zone: ZoneId = ZoneId.systemDefault()): TaskDraft {
        val due = dueOf(item.due, zone)
        return TaskDraft(due?.first, due?.second, item.priority.takeIf { it in PRIORITIES }.orEmpty(), item.parent)
    }

    /** The day moved by [days]; from [today] when there was none. */
    fun shiftDay(day: LocalDate?, days: Long, today: LocalDate): LocalDate = (day ?: today).plusDays(days)

    /** The time moved by [minutes], kept within the day; the first press gives [FIRST_TIME]. */
    fun shiftTime(time: LocalTime?, minutes: Long): LocalTime {
        if (time == null) return FIRST_TIME
        val total = (time.hour * 60L + time.minute + minutes).coerceIn(0L, 24 * 60 - TIME_STEP_MINUTES)
        return LocalTime.of((total / 60).toInt(), (total % 60).toInt())
    }

    /**
     * What to send for the change (`tv_list_update`): only the details that changed and only
     * those the list keeps; Home Assistant's `due_date` or `due_datetime` (JSON null clears),
     * Homeframe's `priority` and `parent` ("" clears). Null when nothing changed.
     */
    fun patch(draft: TaskDraft, first: TaskDraft, fields: TaskFields): Map<String, JsonElement>? {
        val out = LinkedHashMap<String, JsonElement>()
        val dueChanged = draft.day != first.day || (draft.day != null && draft.time != first.time)
        if (fields.due && dueChanged) {
            val day = draft.day
            when {
                day == null -> out["due_date"] = JsonNull
                draft.time != null && fields.dueTime -> out["due_datetime"] = JsonPrimitive("${day}T${draft.time}:00")
                else -> out["due_date"] = JsonPrimitive(day.toString())
            }
        }
        if (fields.priorities.isNotEmpty() && draft.priority != first.priority) out["priority"] = JsonPrimitive(draft.priority)
        if (fields.parent && draft.parent != first.parent) out["parent"] = JsonPrimitive(draft.parent)
        return out.ifEmpty { null }
    }

    /** The tasks this one could sit under: open ones, not itself, not its own sub-tasks. */
    fun parentChoices(item: ListItem, items: List<ListItem>): List<ListItem> =
        items.filter { it.uid != item.uid && !it.done && it.parent != item.uid }

    /** The open tasks in order, each sub-task (one level deep) under its parent, with whether it
     *  is one: the screens' nesting (todo.js). A loop of parents still shows every task. */
    fun nested(items: List<ListItem>): List<Pair<ListItem, Boolean>> {
        val shown = items.map { it.uid }.toSet()
        val under = items.filter { it.parent in shown && it.parent != it.uid }.groupBy { it.parent }
        val placed = HashSet<String>()
        val out = mutableListOf<Pair<ListItem, Boolean>>()
        fun place(item: ListItem, sub: Boolean) {
            if (!placed.add(item.uid)) return
            out += item to sub
            for (child in under[item.uid].orEmpty()) place(child, true)
        }
        for (item in items) if (item.parent !in shown || item.parent == item.uid) place(item, false)
        for (item in items) place(item, true)
        return out
    }

    /** When a task is due, for its line on the list: the screens' "Overdue", "Due today". */
    sealed interface Due {
        data object Overdue : Due
        data class Today(val time: LocalTime?) : Due
        data class Tomorrow(val time: LocalTime?) : Due
        data class On(val day: LocalDate) : Due
    }

    /** Null when the task has no due date, or is done. */
    fun due(item: ListItem, now: LocalDateTime, zone: ZoneId = ZoneId.systemDefault()): Due? {
        if (item.done) return null
        val (day, time) = dueOf(item.due, zone) ?: return null
        val late = if (time == null) day < now.toLocalDate() else day.atTime(time) < now
        if (late) return Due.Overdue
        return when (ChronoUnit.DAYS.between(now.toLocalDate(), day)) {
            0L -> Due.Today(time)
            1L -> Due.Tomorrow(time)
            else -> Due.On(day)
        }
    }

    /** [lists] with one task's details as saved, as the page shows it before reading again. */
    fun applied(lists: List<HouseList>, listId: String, uid: String, draft: TaskDraft, fields: TaskFields): List<HouseList> =
        lists.map { l ->
            if (l.id != listId) l else l.copy(items = l.items.map { i ->
                if (i.uid != uid) i else i.copy(
                    due = when {
                        draft.day == null -> ""
                        draft.time != null && fields.dueTime -> "${draft.day}T${draft.time}:00"
                        else -> draft.day.toString()
                    },
                    priority = draft.priority, parent = draft.parent)
            })
        }
}
