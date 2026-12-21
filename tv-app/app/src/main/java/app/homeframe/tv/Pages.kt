package app.homeframe.tv

import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.atomic.AtomicInteger

/**
 * The calendar page and the lists page (#241): what they show, without Android in the way
 * (unit-tested), and how the lists are asked of the server.
 *
 * The calendar page reads the same calendars as the home screen's two-day summary, the same
 * two ways ([HaClient.calendarRange]: the TV's own token, or through the server), a week at a
 * time. The lists page always asks the server (`tv_lists`, `tv_list_check`, `tv_list_update`, backend
 * tv/ha_proxy.py), in either mode: Homeframe's own lists live there, and the server holds the
 * TV's profile (a Guest TV is sent no lists; a list the profile may not change is read only).
 */
object Pages {
    /** What this app's hello says it has: the server sends its calendar and lists here. */
    val HAS = listOf("calendar", "lists")
}

/** One week of the calendar page, from [start] (a day), its events by day. */
object CalendarWeek {
    const val DAYS = 7

    /** The first day shown, [page] weeks from [today] (0: this week, starting today). */
    fun start(today: LocalDate, page: Int): LocalDate = today.plusDays(page.toLong() * DAYS)

    /** The [DAYS] days from [start], each with its events in time order, all-day ones first,
     *  without the ones whose title holds a word in [hide] (the TV's `calendar_hide`). */
    fun days(start: LocalDate, events: List<CalEvent>, hide: List<String>, zone: ZoneId = ZoneId.systemDefault()):
        List<Pair<LocalDate, List<CalEvent>>> {
        val words = hide.map { it.lowercase() }.filter { it.isNotBlank() }
        val shown = HashMap<LocalDate, MutableList<CalEvent>>()
        for (e in events) {
            if (words.any { e.title.lowercase().contains(it) }) continue
            // on each day it covers: a trip from Friday to Sunday is on all three
            for (day in covers(e, zone)) shown.getOrPut(day) { mutableListOf() } += e
        }
        return (0 until DAYS).map { i ->
            val day = start.plusDays(i.toLong())
            day to shown[day].orEmpty().sortedWith(compareBy({ !it.allDay }, { it.start }, { it.title }))
        }
    }
}

/** The days [e] is on: from its start's day to its end's (an end at midnight, and an all-day
 *  one's end, is the day before), at most [MAX_SPAN] days. */
fun covers(e: CalEvent, zone: ZoneId = ZoneId.systemDefault()): List<LocalDate> {
    val first = Instant.ofEpochMilli(e.start).atZone(zone)
    if (e.end <= e.start) return listOf(first.toLocalDate())
    val end = Instant.ofEpochMilli(e.end).atZone(zone)
    val last = if (e.allDay || end.toLocalTime() == java.time.LocalTime.MIDNIGHT) end.toLocalDate().minusDays(1) else end.toLocalDate()
    val days = mutableListOf(first.toLocalDate())
    while (days.size < MAX_SPAN && days.last() < last) days += days.last().plusDays(1)
    return days
}

const val MAX_SPAN = 62

/** A start or end as the server sends it: a date (all day) or an ISO moment. */
object CalendarTimes {
    fun epoch(s: String, zone: ZoneId = ZoneId.systemDefault()): Long? = runCatching {
        if (s.length <= 10) LocalDate.parse(s).atStartOfDay(zone).toInstant().toEpochMilli()
        else java.time.OffsetDateTime.parse(s).toInstant().toEpochMilli()
    }.getOrNull()
}

/** One item; a task manager's [due] ("2026-12-24" or a date and time), [priority] and [parent]
 *  (another item's uid) only where its list has them (#239), and [waiting] while the change made
 *  here has not reached the task manager yet ("Waiting to sync"). */
data class ListItem(val uid: String, val summary: String, val done: Boolean, val due: String = "",
                    val priority: String = "", val parent: String = "", val waiting: Boolean = false)
/** A list; [fields] are the details its tasks can be given here (none: no Details button). */
data class HouseList(val id: String, val name: String, val mayCheck: Boolean, val read: Boolean, val items: List<ListItem>,
                     val fields: TaskFields = TaskFields.NONE) {
    val open get() = items.filterNot { it.done }
    val done get() = items.filter { it.done }
}

/** The lists page's data: the server's `tv_answer` read, the list asked for found. */
object Lists {
    /** The lists in a `tv_answer` to `tv_lists`; null when the server said no. */
    fun parse(answer: JsonObject?): List<HouseList>? {
        if (answer?.get("ok")?.jsonPrimitive?.booleanOrNull != true) return null
        return answer["lists"]?.jsonArray.orEmpty().mapNotNull { e ->
            val o = e as? JsonObject ?: return@mapNotNull null
            val id = o.str("id") ?: return@mapNotNull null
            HouseList(id, o.str("name") ?: id.substringAfter('.'),
                o["may_check"]?.jsonPrimitive?.booleanOrNull == true,
                o["read"]?.jsonPrimitive?.booleanOrNull != false,
                o["items"]?.jsonArray.orEmpty().mapNotNull { i ->
                    val io = i as? JsonObject ?: return@mapNotNull null
                    ListItem(io.str("uid") ?: return@mapNotNull null, io.str("summary") ?: "",
                        io["done"]?.jsonPrimitive?.booleanOrNull == true, io.str("due").orEmpty(),
                        io.str("priority").orEmpty(), io.str("parent").orEmpty(),
                        (io["waiting"] as? JsonPrimitive)?.booleanOrNull == true)
                },
                TaskFields.parse(o["fields"] as? JsonObject))
        }
    }

    /** Which list to open for [wanted] as said ("shopping"): by its id, then its name; else the first. */
    fun pick(lists: List<HouseList>, wanted: String?): Int {
        val w = wanted?.trim()?.lowercase()?.removeSuffix(" list").orEmpty()
        if (w.isEmpty() || lists.isEmpty()) return 0
        val i = lists.indexOfFirst { it.id.lowercase().removePrefix("todo.").let { id -> id == w || id.endsWith("_$w") || id.startsWith("${w}_") } }
            .takeIf { it >= 0 } ?: lists.indexOfFirst { it.name.lowercase().removeSuffix(" list").contains(w) }
        return i.coerceAtLeast(0)
    }

    /** [lists] with one item ticked off (or back on), as the page shows it before the server answers. */
    fun ticked(lists: List<HouseList>, listId: String, uid: String, done: Boolean): List<HouseList> =
        lists.map { l -> if (l.id != listId) l else l.copy(items = l.items.map { if (it.uid == uid) it.copy(done = done) else it }) }

    /** The list the next "show the shopping list" asks for (HubService), taken by the page. */
    @Volatile var wanted: String? = null
    /** Counts each `show_lists`: an open page reads its lists again and opens the one asked for. */
    val asked = MutableStateFlow(0)

    /** `show_lists` from the server: [list] is the one to open ("shopping"), or none said. */
    fun ask(list: String?) { wanted = list; asked.value++ }

    private fun JsonObject.str(k: String): String? = (this[k] as? JsonPrimitive)?.contentOrNull
}

/** Questions to the server over the TV's socket that wait for a `tv_answer` (the lists page). */
object HubAsk {
    private val ids = AtomicInteger(1)
    private val pending = ConcurrentHashMap<Int, CompletableDeferred<JsonObject>>()

    /** [type] with [body], answered within [timeoutMs]; null: no socket, or no answer in time. */
    suspend fun ask(type: String, body: Map<String, Any?> = emptyMap(), timeoutMs: Long = 15_000,
                    send: (JsonObject) -> Boolean = { HubService.instance?.hub?.send(it) == true }): JsonObject? {
        val id = ids.getAndIncrement()
        val d = CompletableDeferred<JsonObject>()
        pending[id] = d
        val msg = buildJsonObject {
            put("type", type); put("id", id)
            for ((k, v) in body) when (v) {
                is String -> put(k, v); is Boolean -> put(k, v); is Number -> put(k, v)
                is kotlinx.serialization.json.JsonElement -> put(k, v)   // JsonNull: clear it
                null -> Unit; else -> put(k, v.toString())
            }
        }
        if (!send(msg)) { pending.remove(id); return null }
        return withTimeoutOrNull(timeoutMs) { d.await() }.also { pending.remove(id) }
    }

    /** A `tv_answer` from the server (HubClient). */
    fun answer(msg: JsonObject) {
        pending.remove(msg["id"]?.jsonPrimitive?.intOrNull)?.complete(msg)
    }
}
