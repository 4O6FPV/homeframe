package app.homeframe.tv

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.focusable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.tv.material3.*
import kotlinx.coroutines.launch
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.jsonPrimitive
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZonedDateTime

/**
 * The calendar page and the lists page (#241; their data: Pages.kt). Opened by the server
 * ("show the calendar on the TV", `show_calendar`; "show the shopping list on the TV",
 * `show_lists`), drawn over Home like Weather; Back returns home.
 *
 * Remote: on the calendar, the three buttons on top (Earlier, This week, Later) page a week at
 * a time and the highlight starts on This week. On the lists, Up and Down walk the lists on
 * the start side and the items on the other; OK on a list opens it, OK on an item ticks it off
 * (or back on) where the TV's profile may change the list. Every stop is a button.
 */
@Composable
fun CalendarScreen(look: Look) {
    val cfg = Repo.bundle.collectAsState().value.config
    val zone = ZoneId.systemDefault()
    var page by remember { mutableIntStateOf(0) }
    var events by remember { mutableStateOf<List<CalEvent>?>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    val today = remember { LocalDate.now() }
    val start = CalendarWeek.start(today, page)
    LaunchedEffect(page) {
        loading = true
        val from = start.atStartOfDay(zone).toOffsetDateTime()
        val ha = runCatching { HubService.instance?.ha }.getOrNull()     // not wired yet: not read
        events = ha?.calendarRange(from, from.plusDays(CalendarWeek.DAYS.toLong()))
        loading = false
    }
    val here = remember { FocusRequester() }
    Column(Modifier.fillMaxSize().background(look.veil(.6f)).padding(horizontal = SAFE_X, vertical = SAFE_Y)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            T(stringResource(R.string.calendar_title), 34, look.text, FontWeight.Medium)
            Spacer(Modifier.width(24.dp))
            T(stringResource(R.string.calendar_range, Fmt.dayDate(start), Fmt.dayDate(start.plusDays(CalendarWeek.DAYS - 1L))), 22, look.sub)
            Spacer(Modifier.weight(1f))
            PageButton(stringResource(R.string.calendar_earlier), look, enabled = page > -52) { page-- }
            PageButton(stringResource(R.string.calendar_this_week), look, Modifier.focusRequester(here)) { page = 0 }
            PageButton(stringResource(R.string.calendar_later), look, enabled = page < 52) { page++ }
        }
        Spacer(Modifier.height(24.dp))
        val read = events
        when {
            cfg.calendars.isEmpty() -> T(stringResource(R.string.calendar_none), 24, look.sub)
            read == null && !loading -> T(stringResource(R.string.calendar_unavailable), 24, look.sub)
            else -> Row(Modifier.fillMaxSize(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                for ((day, list) in CalendarWeek.days(start, read.orEmpty(), cfg.calendar_hide, zone)) {
                    DayColumn(day, day == today, list, cfg, look, Modifier.weight(1f))
                }
            }
        }
    }
    // after the page's first frame: asked during it, the highlight Home handed over landed on Earlier
    LaunchedEffect(Unit) { kotlinx.coroutines.android.awaitFrame(); runCatching { here.requestFocus() } }
}

@Composable
private fun DayColumn(day: LocalDate, isToday: Boolean, events: List<CalEvent>, cfg: TvConfig, look: Look, modifier: Modifier) {
    Column(modifier.fillMaxHeight().glass(look).padding(14.dp)) {
        T(if (isToday) stringResource(R.string.weather_today) else Fmt.weekday(day), 20,
            if (isToday) look.accent else look.text, FontWeight.Medium)
        T(Fmt.monthDay(day), 15, look.sub)
        Spacer(Modifier.height(10.dp))
        if (events.isEmpty()) T(stringResource(R.string.calendar_free), 16, look.sub)
        // As many as fit a TV's column; the rest are counted.
        val shown = events.take(MAX_PER_DAY)
        for (e in shown) {
            val (color, icon) = calStyle(cfg, e.calendar, look.text)
            Row(Modifier.padding(vertical = 4.dp), verticalAlignment = Alignment.Top) {
                Box(Modifier.padding(top = 7.dp).size(8.dp).clip(RoundedCornerShape(50)).background(color))
                Spacer(Modifier.width(8.dp))
                Column {
                    T(if (e.allDay) stringResource(R.string.brief_all_day)
                      else Fmt.time(ZonedDateTime.ofInstant(Instant.ofEpochMilli(e.start), ZoneId.systemDefault())), 14, look.sub)
                    T((if (icon.isNotEmpty()) "$icon " else "") + e.title, 17, look.text, maxLines = 2)
                }
            }
        }
        if (events.size > shown.size) T(stringResource(R.string.calendar_more, events.size - shown.size), 15, look.sub)
    }
}

private const val MAX_PER_DAY = 7

@Composable
private fun PageButton(label: String, look: Look, modifier: Modifier = Modifier, enabled: Boolean = true, onClick: () -> Unit) {
    Surface(onClick = onClick, enabled = enabled, modifier = modifier.padding(start = 10.dp).spokenButton(),
        shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(12.dp)),
        colors = ClickableSurfaceDefaults.colors(containerColor = look.surface.copy(alpha = .2f), focusedContainerColor = look.surface.copy(alpha = .45f)),
        border = ClickableSurfaceDefaults.border(focusedBorder = Border(BorderStroke(look.ring(2.dp), look.accent))),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.04f, pressedScale = 1.04f * PRESSED)) {
        T(label, 20, if (enabled) look.text else look.sub, modifier = Modifier.padding(18.dp, 10.dp))
    }
}

@Composable
fun ListsScreen(look: Look) {
    val scope = rememberCoroutineScope()
    var lists by remember { mutableStateOf<List<HouseList>?>(null) }
    var loaded by remember { mutableStateOf(false) }
    var chosen by remember { mutableIntStateOf(0) }
    // the task whose details are open (#239): its list and uid
    var editing by remember { mutableStateOf<Pair<String, String>?>(null) }
    // the task whose details were last open, so the highlight returns to its Details button
    var lastEdited by remember { mutableStateOf<String?>(null) }
    val first = remember { FocusRequester() }
    val back = remember { FocusRequester() }
    // read again each time the server asks for it, though the page is already open
    val asked by Lists.asked.collectAsState()
    LaunchedEffect(asked) {
        lists = Lists.parse(HubAsk.ask("tv_lists"))
        chosen = Lists.pick(lists.orEmpty(), Lists.wanted)
        Lists.wanted = null
        editing = null
        loaded = true
    }
    androidx.activity.compose.BackHandler(enabled = editing != null) { editing = null }
    Column(Modifier.fillMaxSize().background(look.veil(.6f)).padding(horizontal = SAFE_X, vertical = SAFE_Y)) {
        T(stringResource(R.string.lists_title), 34, look.text, FontWeight.Medium)
        Spacer(Modifier.height(20.dp))
        val all = lists
        when {
            // nothing to press: the words hold the highlight, as Weather's page does with none
            !loaded -> T(stringResource(R.string.lists_loading), 24, look.sub, modifier = Modifier.focusRequester(first).focusable())
            all == null -> T(stringResource(R.string.lists_unavailable), 24, look.sub, modifier = Modifier.focusRequester(first).focusable())
            all.isEmpty() -> T(stringResource(R.string.lists_none), 24, look.sub, modifier = Modifier.focusRequester(first).focusable())
            else -> Row(Modifier.fillMaxSize()) {
                LazyColumn(Modifier.width(300.dp).fillMaxHeight()) {
                    itemsIndexed(all, key = { _, l -> l.id }) { i, l ->
                        ListTab(l.name, look, selected = i == chosen, count = l.open.size,
                            modifier = if (i == chosen) Modifier.focusRequester(first) else Modifier) { chosen = i; editing = null }
                    }
                }
                Spacer(Modifier.width(28.dp))
                val list = all[chosen.coerceIn(0, all.size - 1)]
                val open = editing?.takeIf { it.first == list.id }?.let { (_, uid) -> list.items.firstOrNull { it.uid == uid } }
                Column(Modifier.weight(1f).fillMaxHeight()) {
                    if (!list.mayCheck) T(stringResource(R.string.lists_read_only), 18, look.sub)
                    when {
                        open != null -> TaskEditor(open, list, look, onDone = { saved ->
                            if (saved != null) lists = TaskDetails.applied(lists.orEmpty(), list.id, open.uid, saved, list.fields)
                            editing = null
                            // read again: the server's copy (and "Waiting to sync") is the truth
                            if (saved != null) scope.launch { Lists.parse(HubAsk.ask("tv_lists"))?.let { lists = it } }
                        })
                        !list.read -> T(stringResource(R.string.lists_unavailable), 22, look.sub)
                        list.items.isEmpty() -> T(stringResource(R.string.lists_empty), 22, look.sub)
                        else -> LazyColumn(Modifier.fillMaxSize()) {
                            val details = list.mayCheck && list.fields.any
                            items(TaskDetails.nested(list.open) + list.done.map { it to false }, key = { it.first.uid }) { (item, sub) ->
                                ItemRow(item, look, list.mayCheck, sub = sub,
                                    onDetails = if (details && !item.done) ({ editing = list.id to item.uid }) else null,
                                    detailsModifier = if (item.uid == lastEdited) Modifier.focusRequester(back) else Modifier) {
                                    val done = !item.done
                                    lists = Lists.ticked(all, list.id, item.uid, done)
                                    scope.launch {
                                        val answer = HubAsk.ask("tv_list_check", mapOf("list" to list.id, "uid" to item.uid, "done" to done))
                                        // refused or lost: put it back as it was
                                        if (answer?.get("ok")?.jsonPrimitive?.booleanOrNull != true) lists = Lists.ticked(lists.orEmpty(), list.id, item.uid, !done)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    LaunchedEffect(loaded, lists?.size) { kotlinx.coroutines.android.awaitFrame(); runCatching { first.requestFocus() } }
    // the editor closed: the highlight goes back to the task's Details button
    LaunchedEffect(editing) {
        if (editing != null) { lastEdited = editing?.second; return@LaunchedEffect }
        if (lastEdited == null) return@LaunchedEffect
        kotlinx.coroutines.android.awaitFrame()
        runCatching { back.requestFocus() }
    }
}

/** A task's details (#239): rows of buttons the remote walks, Save and Cancel at the end. */
@Composable
private fun TaskEditor(item: ListItem, list: HouseList, look: Look, onDone: (TaskDraft?) -> Unit) {
    val scope = rememberCoroutineScope()
    val fields = list.fields
    val zone = ZoneId.systemDefault()
    val today = remember { LocalDate.now(zone) }
    val first = remember(item.uid) { TaskDetails.draftOf(item, zone) }
    var draft by remember(item.uid) { mutableStateOf(first) }
    var busy by remember { mutableStateOf(false) }
    var said by remember { mutableStateOf("") }
    val top = remember { FocusRequester() }
    val failed = stringResource(R.string.lists_details_failed)
    val saving = stringResource(R.string.lists_details_saving)
    val choices = remember(item.uid, list.items) { TaskDetails.parentChoices(item, list.items) }
    fun setDay(day: LocalDate?) { draft = draft.copy(day = day, time = if (day == null) null else draft.time) }
    LazyColumn(Modifier.fillMaxSize()) {
        item { T(item.summary, 28, look.text, FontWeight.Medium, maxLines = 2); Spacer(Modifier.height(14.dp)) }
        if (fields.due) item {
            DetailRow(stringResource(R.string.lists_details_due), look) {
                Chip("−", look, Modifier.focusRequester(top), says = stringResource(R.string.lists_details_day_earlier)) { setDay(TaskDetails.shiftDay(draft.day, -1, today)) }
                T(dayWords(draft.day, today), 22, look.text, modifier = Modifier.padding(horizontal = 12.dp).widthIn(min = 150.dp))
                Chip("+", look, says = stringResource(R.string.lists_details_day_later)) { setDay(TaskDetails.shiftDay(draft.day, 1, today)) }
                Chip(stringResource(R.string.lists_details_today), look, on = draft.day == today) { setDay(today) }
                Chip(stringResource(R.string.lists_details_tomorrow), look, on = draft.day == today.plusDays(1)) { setDay(today.plusDays(1)) }
                Chip(stringResource(R.string.lists_details_no_date), look, on = draft.day == null) { setDay(null) }
            }
        }
        if (fields.due && fields.dueTime && draft.day != null) item {
            DetailRow(stringResource(R.string.lists_details_time), look) {
                Chip("−", look, says = stringResource(R.string.lists_details_time_earlier)) { draft = draft.copy(time = TaskDetails.shiftTime(draft.time, -TaskDetails.TIME_STEP_MINUTES)) }
                T(draft.time?.let { Fmt.time(it) } ?: stringResource(R.string.lists_details_no_time), 22, look.text,
                    modifier = Modifier.padding(horizontal = 12.dp).widthIn(min = 120.dp))
                Chip("+", look, says = stringResource(R.string.lists_details_time_later)) { draft = draft.copy(time = TaskDetails.shiftTime(draft.time, TaskDetails.TIME_STEP_MINUTES)) }
                Chip(stringResource(R.string.lists_details_no_time), look, on = draft.time == null) { draft = draft.copy(time = null) }
            }
        }
        if (fields.priorities.isNotEmpty()) item {
            DetailRow(stringResource(R.string.lists_details_priority), look) {
                Chip(stringResource(R.string.lists_details_no_priority), look, if (!fields.due) Modifier.focusRequester(top) else Modifier,
                    on = draft.priority.isEmpty()) { draft = draft.copy(priority = "") }
                for (p in fields.priorities) Chip(stringResource(priorityChoice(p)), look, on = draft.priority == p) { draft = draft.copy(priority = p) }
            }
        }
        if (fields.parent) item {
            DetailRow(stringResource(R.string.lists_details_parent), look) {
                androidx.compose.foundation.lazy.LazyRow {
                    item {
                        Chip(stringResource(R.string.lists_details_no_parent), look,
                            if (!fields.due && fields.priorities.isEmpty()) Modifier.focusRequester(top) else Modifier,
                            on = draft.parent.isEmpty()) { draft = draft.copy(parent = "") }
                    }
                    // a parent the list no longer shows (ticked off) stays chosen
                    if (draft.parent.isNotEmpty() && choices.none { it.uid == draft.parent }) item {
                        Chip(stringResource(R.string.lists_details_hidden_parent), look, on = true) {}
                    }
                    items(choices, key = { it.uid }) { other ->
                        Chip(other.summary, look, on = draft.parent == other.uid) { draft = draft.copy(parent = other.uid) }
                    }
                }
            }
        }
        item {
            Spacer(Modifier.height(10.dp))
            if (said.isNotEmpty()) T(said, 20, look.sub, maxLines = 3)
            Row(Modifier.padding(top = 10.dp)) {
                val patch = TaskDetails.patch(draft, first, fields)
                Chip(stringResource(R.string.lists_details_save), look, enabled = !busy && patch != null) {
                    if (busy || patch == null) return@Chip
                    busy = true; said = saving
                    scope.launch {
                        val answer = HubAsk.ask("tv_list_update", mapOf("list" to list.id, "uid" to item.uid) + patch)
                        if (answer?.get("ok")?.jsonPrimitive?.booleanOrNull == true) onDone(draft)
                        else {
                            busy = false
                            // the server's own words: what this list's service can't keep
                            said = (answer?.get("error") as? kotlinx.serialization.json.JsonPrimitive)?.content?.takeIf { it.isNotBlank() } ?: failed
                        }
                    }
                }
                Chip(stringResource(R.string.lists_details_cancel), look, enabled = !busy) { onDone(null) }
            }
        }
    }
    LaunchedEffect(item.uid) { kotlinx.coroutines.android.awaitFrame(); runCatching { top.requestFocus() } }
}

private fun priorityChoice(p: String) = when (p) {
    "high" -> R.string.lists_details_high; "medium" -> R.string.lists_details_medium; else -> R.string.lists_details_low
}

@Composable
private fun dayWords(day: LocalDate?, today: LocalDate): String = when (day) {
    null -> stringResource(R.string.lists_details_no_date)
    today -> stringResource(R.string.lists_details_today)
    today.plusDays(1) -> stringResource(R.string.lists_details_tomorrow)
    else -> "${Fmt.weekday(day)}, ${Fmt.monthDay(day)}"
}

@Composable
private fun DetailRow(label: String, look: Look, content: @Composable RowScope.() -> Unit) {
    Column(Modifier.padding(vertical = 6.dp)) {
        T(label, 18, look.sub)
        Row(Modifier.padding(top = 4.dp), verticalAlignment = Alignment.CenterVertically, content = content)
    }
}

@Composable
private fun Chip(label: String, look: Look, modifier: Modifier = Modifier, on: Boolean = false, enabled: Boolean = true,
                 says: String? = null, onClick: () -> Unit) {
    Surface(onClick = onClick, enabled = enabled, modifier = modifier.padding(end = 10.dp).spokenButton(says = says, on = on.takeIf { says == null }),
        shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(12.dp)),
        colors = ClickableSurfaceDefaults.colors(containerColor = if (on) look.accent.copy(alpha = .35f) else look.surface.copy(alpha = .2f),
            focusedContainerColor = if (on) look.accent.copy(alpha = .55f) else look.surface.copy(alpha = .45f)),
        border = ClickableSurfaceDefaults.border(focusedBorder = Border(BorderStroke(look.ring(2.dp), look.accent))),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.04f, pressedScale = 1.04f * PRESSED)) {
        T(label, 20, if (enabled) look.text else look.sub, if (on) FontWeight.Medium else FontWeight.Normal,
            modifier = Modifier.padding(18.dp, 10.dp))
    }
}

@Composable
private fun ListTab(label: String, look: Look, selected: Boolean, count: Int, modifier: Modifier, onClick: () -> Unit) {
    Surface(onClick = onClick, modifier = modifier.fillMaxWidth().padding(vertical = 3.dp).spokenTab(selected),
        shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(12.dp)),
        colors = ClickableSurfaceDefaults.colors(containerColor = if (selected) look.surface.copy(alpha = .3f) else Color.Transparent,
            focusedContainerColor = look.surface.copy(alpha = .45f)),
        border = ClickableSurfaceDefaults.border(focusedBorder = Border(BorderStroke(look.ring(2.dp), look.accent))),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.02f, pressedScale = 1.02f * PRESSED)) {
        Row(Modifier.padding(18.dp, 12.dp), verticalAlignment = Alignment.CenterVertically) {
            T(label, 22, look.text, if (selected) FontWeight.Medium else FontWeight.Normal, modifier = Modifier.weight(1f))
            if (count > 0) T("$count", 20, look.sub)
        }
    }
}

/** The line under a task: when it is due, how much it matters, and "Waiting to sync". */
@Composable
private fun metaWords(item: ListItem): String {
    val parts = mutableListOf<String>()
    when (val due = TaskDetails.due(item, java.time.LocalDateTime.now())) {
        TaskDetails.Due.Overdue -> parts += stringResource(R.string.lists_due_overdue)
        is TaskDetails.Due.Today -> parts += due.time?.let { stringResource(R.string.lists_due_today_at, Fmt.time(it)) } ?: stringResource(R.string.lists_due_today)
        is TaskDetails.Due.Tomorrow -> parts += due.time?.let { stringResource(R.string.lists_due_tomorrow_at, Fmt.time(it)) } ?: stringResource(R.string.lists_due_tomorrow)
        is TaskDetails.Due.On -> parts += stringResource(R.string.lists_due_on, Fmt.monthDay(due.day))
        null -> Unit
    }
    when (item.priority) {
        "high" -> parts += stringResource(R.string.lists_priority_high)
        "medium" -> parts += stringResource(R.string.lists_priority_medium)
        "low" -> parts += stringResource(R.string.lists_priority_low)
    }
    if (item.waiting) parts += stringResource(R.string.lists_waiting)
    return parts.joinToString(" · ")
}

@Composable
private fun ItemRow(item: ListItem, look: Look, mayCheck: Boolean, sub: Boolean = false, onDetails: (() -> Unit)? = null,
                    detailsModifier: Modifier = Modifier, onClick: () -> Unit) {
    val meta = metaWords(item)
    val says = if (meta.isEmpty()) item.summary else "${item.summary}, $meta"
    Row(Modifier.fillMaxWidth().padding(start = if (sub) 40.dp else 0.dp), verticalAlignment = Alignment.CenterVertically) {
        Surface(onClick = { if (mayCheck) onClick() }, modifier = Modifier.weight(1f).padding(vertical = 2.dp)
            .spokenButton(says = says, on = if (mayCheck) item.done else null),
            shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(12.dp)),
            colors = ClickableSurfaceDefaults.colors(containerColor = Color.Transparent, focusedContainerColor = look.surface.copy(alpha = .35f)),
            border = ClickableSurfaceDefaults.border(focusedBorder = Border(BorderStroke(look.ring(2.dp), look.accent))),
            scale = ClickableSurfaceDefaults.scale(focusedScale = 1.01f, pressedScale = 1.01f * PRESSED)) {
            Row(Modifier.padding(18.dp, 10.dp), verticalAlignment = Alignment.CenterVertically) {
                T(if (item.done) "☑" else "☐", 24, if (item.done) look.sub else look.text)
                Spacer(Modifier.width(14.dp))
                Column {
                    T(item.summary, 22, if (item.done) look.sub else look.text)
                    if (meta.isNotEmpty()) T(meta, 16, if (TaskDetails.due(item, java.time.LocalDateTime.now()) == TaskDetails.Due.Overdue) look.accent else look.sub)
                }
            }
        }
        // Right from the task: its details, where the list keeps any (#239)
        if (onDetails != null) Chip(stringResource(R.string.lists_details), look,
            detailsModifier.padding(start = 10.dp), says = stringResource(R.string.lists_details_of, item.summary)) { onDetails() }
    }
}
