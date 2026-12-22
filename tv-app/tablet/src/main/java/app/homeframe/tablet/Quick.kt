package app.homeframe.tablet

import android.app.Activity
import android.app.AlertDialog
import android.app.DatePickerDialog
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.TimePickerDialog
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.ShortcutManager
import android.content.res.ColorStateList
import android.graphics.Typeface
import android.os.Bundle
import android.text.InputType
import android.text.format.DateFormat
import android.util.Log
import android.view.Gravity
import android.view.KeyEvent
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.WindowManager
import android.view.inputmethod.EditorInfo
import android.widget.Button
import android.widget.CompoundButton
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.RadioButton
import android.widget.RadioGroup
import android.widget.RemoteViews
import android.widget.RemoteViewsService
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import java.io.File
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZonedDateTime
import java.util.Date
import java.util.UUID
import java.util.concurrent.ConcurrentHashMap
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.async
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put

/**
 * Quick add, Share to Homeframe, the chores and household widgets, and the offline
 * queue (#127, docs/TABLET-APP.md "Quick add"; the pure parts are QuickLogic.kt).
 *
 * Everything the phone adds is one [Pending] item in the [Outbox] first, with its own
 * id, and is sent from there: at once when there is a connection, else when there is
 * one again (a one-shot job that waits for the network, [PersonalJob.whenOnline]).
 * The server does each id once (backend panels/quick.py), so a retry after a lost
 * answer adds nothing twice, and the next poll brings the phone back to what the
 * server holds: the wall and the phone show the same.
 */
object Quick {
    private const val TAG = "HfQuick"
    const val EXTRA_KIND = "kind"
    const val EXTRA_TEXT = "text"
    private val QUICK_SHORTCUTS = listOf("add_item", "add_event", "add_task", "add_meal")

    /** What can be pinned to the home screen as its own icon (Settings → Home screen shortcuts). */
    enum class Pin(val id: String, val label: Int, val icon: Int) {
        EVENT("pin_event", R.string.shortcut_add_event, R.drawable.ic_shortcut_event),
        TASK("pin_task", R.string.shortcut_add_task, R.drawable.ic_shortcut_task),
        TODO("pin_item", R.string.shortcut_add_item, R.drawable.ic_shortcut_list),
        MEAL("pin_meal", R.string.shortcut_add_meal, R.drawable.ic_shortcut_meal),
        MESSAGE("pin_message", R.string.shortcut_message, R.drawable.ic_shortcut_message),
    }

    /** Work that outlives the sheet that started it (a send after the sheet closed). */
    val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    fun usable(ctx: Context): Boolean {
        Prefs.init(ctx)
        return Prefs.provisioned && Prefs.use == UsePolicy.PERSONAL
    }

    /** What was last offered, or the defaults (offline before the first open). */
    fun choices(): QuickChoices = Prefs.quickChoices.takeIf { it.isNotEmpty() }
        ?.let { runCatching { QuickChoices.from(json.parseToJsonElement(it).jsonObject) }.getOrNull() } ?: QuickChoices()

    fun choicesKnown(): Boolean = Prefs.quickChoices.isNotEmpty()

    /** Ask the server again what Quick add and Share offer; the new answer, or null. */
    suspend fun refreshChoices(ctx: Context): QuickChoices? {
        if (!usable(ctx)) return null
        val said = Personal.client().quickChoices() ?: return null
        Prefs.quickChoices = said.toString()
        return QuickChoices.from(said)
    }

    /** Quick add's launcher shortcuts: on for someone's own app, off on a room's screen. */
    fun shortcuts(ctx: Context, on: Boolean) {
        val sm = ctx.getSystemService(ShortcutManager::class.java) ?: return
        // Pinned ones (Settings → Home screen shortcuts) stay on the home screen, grayed
        // out with the same words; each set on its own, so one refusal leaves the other.
        val pinned = Pin.entries.map { it.id }
        for (ids in listOf(QUICK_SHORTCUTS, pinned)) runCatching {
            if (on) sm.enableShortcuts(ids) else sm.disableShortcuts(ids, ctx.getString(R.string.shortcut_needs_personal))
        }.onFailure { Log.w(TAG, "shortcuts not changed (${it.javaClass.simpleName})") }
    }

    /** The intent a launcher shortcut opens: Quick add on a kind, or the message sheet. */
    fun intentFor(ctx: Context, pin: Pin): Intent = when (pin) {
        Pin.MESSAGE -> Intent(ctx, MessageActivity::class.java).setAction(MessageActivity.ACTION)
        else -> Intent(ctx, QuickAddActivity::class.java).setAction("app.homeframe.tablet.QUICK_ADD")
            .putExtra(EXTRA_KIND, when (pin) {
                Pin.EVENT -> QuickKind.EVENT.wire
                Pin.TASK -> QuickKind.TASK.wire
                Pin.MEAL -> QuickKind.MEAL.wire
                else -> QuickKind.TODO.wire
            })
    }

    /** Whether the launcher takes a pinned shortcut. */
    fun canPin(ctx: Context): Boolean =
        runCatching { ctx.getSystemService(ShortcutManager::class.java)?.isRequestPinShortcutSupported == true }.getOrDefault(false)

    /** Ask the launcher to put [pin] on the home screen; false when it cannot. */
    fun pin(ctx: Context, pin: Pin): Boolean {
        val sm = ctx.getSystemService(ShortcutManager::class.java) ?: return false
        if (!canPin(ctx)) return false
        val info = android.content.pm.ShortcutInfo.Builder(ctx, pin.id)
            .setShortLabel(ctx.getString(pin.label))
            .setIcon(android.graphics.drawable.Icon.createWithResource(ctx, pin.icon))
            .setIntent(intentFor(ctx, pin))
            .build()
        return runCatching { sm.requestPinShortcut(info, null) }.onFailure { Log.w(TAG, "pin refused (${it.javaClass.simpleName})") }.getOrDefault(false)
    }

    /** A chore ticked on the widget: shown at once, sent through the queue. */
    fun tick(ctx: Context, choreId: String, name: String, done: Boolean) {
        val body = buildJsonObject { put("kind", "chore"); put("chore_id", choreId); put("done", done) }
        Outbox.add(ctx, Pending(Outbox.newId(), "chore", name, body, System.currentTimeMillis()))
        ChoresWidget.update(ctx)
        scope.launch { Outbox.flush(ctx) }
    }

    /** A chore up for grabs claimed on the widget (#136): theirs at once, sent through the queue. */
    fun claim(ctx: Context, choreId: String, name: String) {
        val body = buildJsonObject { put("kind", "claim"); put("chore_id", choreId) }
        Outbox.add(ctx, Pending(Outbox.newId(), "claim", name, body, System.currentTimeMillis()))
        ChoresWidget.update(ctx)
        scope.launch { Outbox.flush(ctx) }
    }

    /** A pet fed from the widget (#136): shown at once, sent through the queue. */
    fun feed(ctx: Context, petId: String, name: String) {
        val body = buildJsonObject { put("kind", "fed"); put("pet_id", petId) }
        Outbox.add(ctx, Pending(Outbox.newId(), "fed", name, body, System.currentTimeMillis()))
        ChoresWidget.update(ctx)
        scope.launch { Outbox.flush(ctx) }
    }

    /** The widgets placed on the home screen, for the poll to bring their data. */
    fun widgetsPlaced(ctx: Context): List<String> {
        val manager = AppWidgetManager.getInstance(ctx) ?: return emptyList()
        return buildList {
            if (manager.getAppWidgetIds(ComponentName(ctx, ChoresWidget::class.java)).isNotEmpty()) add("chores")
            if (manager.getAppWidgetIds(ComponentName(ctx, HouseholdWidget::class.java)).isNotEmpty()) add("household")
            if (manager.getAppWidgetIds(ComponentName(ctx, MessagesWidget::class.java)).isNotEmpty()) add("messages")
        }
    }

    /** What the poll brought for the widgets (backend api/agent.py `agent_personal`). */
    fun fromPoll(ctx: Context, answer: JsonObject) {
        answer["grabs"]?.let { Prefs.grabs = GrabItem.writeAll(GrabItem.parseAll(it)) }
        answer["pets"]?.let { Prefs.pets = PetItem.writeAll(PetItem.parseAll(it)) }
        answer["chores"]?.let { Prefs.chores = ChoreItem.writeAll(ChoreItem.parseAll(it)) }
        if (answer["chores"] != null || answer["grabs"] != null || answer["pets"] != null) ChoresWidget.update(ctx)
        (answer["household"] as? JsonObject)?.let { Prefs.household = it.toString() }
        HouseholdWidget.update(ctx)
        answer["recent_messages"]?.let { Prefs.recentMessages = it.toString() }
        MessagesWidget.update(ctx)
    }
}

/** The offline queue ([Pending], [OutboxPolicy]): kept in the app's own preferences. */
object Outbox {
    private const val TAG = "HfOutbox"
    private const val CHANNEL = "outbox"
    private val sending = Mutex()
    /** What the chores widget queues: its answer is the widget's fresh state. */
    private val CHORE_KINDS = setOf("chore", "claim", "fed")
    /** Items whose outcome a sheet in front says itself: no notification for those. */
    val watched: MutableSet<String> = ConcurrentHashMap.newKeySet()

    fun newId(): String = UUID.randomUUID().toString()

    fun items(): List<Pending> = Pending.parseAll(Prefs.outbox)

    @Synchronized fun add(ctx: Context, item: Pending) {
        Prefs.init(ctx)
        val all = items() + item
        // The oldest give way past the cap (never silently: a dropped file is said).
        val over = all.size - OutboxPolicy.MAX_ITEMS
        if (over > 0) all.take(over).forEach { dropped(ctx, it, null) }
        Prefs.outbox = Pending.writeAll(all.drop(maxOf(0, over)))
    }

    @Synchronized private fun change(transform: (List<Pending>) -> List<Pending>) {
        Prefs.outbox = Pending.writeAll(transform(items()))
    }

    /** A copy of a shared file kept until it is sent. */
    fun fileDir(ctx: Context): File = File(ctx.filesDir, "outbox").apply { mkdirs() }

    /**
     * Send what waits, oldest first, stopping at the first that cannot go now (it and
     * the rest wait for the next try, in order). The outcome of each item tried, with
     * the server's words for a refusal.
     */
    suspend fun flush(ctx: Context): Map<String, Pair<Outcome, String?>> = sending.withLock {
        Prefs.init(ctx)
        val out = mutableMapOf<String, Pair<Outcome, String?>>()
        if (!Quick.usable(ctx)) return@withLock out
        for (item in items()) {
            val (status, answer) = send(item)
            val outcome = OutboxPolicy.outcome(status)
            val said = detail(answer)
            out[item.id] = outcome to said
            when (outcome) {
                Outcome.SENT -> {
                    change { list -> list.filter { it.id != item.id } }
                    if (item.file.isNotEmpty()) File(item.file).delete()
                    if (item.kind in CHORE_KINDS && answer != null) Quick.fromPoll(ctx, answer)
                }
                Outcome.DROP -> {
                    change { list -> list.filter { it.id != item.id } }
                    dropped(ctx, item, said)
                }
                Outcome.RETRY -> {
                    val tries = item.tries + 1
                    if (tries >= OutboxPolicy.MAX_TRIES) {
                        change { list -> list.filter { it.id != item.id } }
                        dropped(ctx, item, null)
                    } else {
                        change { list -> list.map { if (it.id == item.id) it.copy(tries = tries) else it } }
                    }
                    break
                }
            }
        }
        val left = items()
        if (left.isNotEmpty()) PersonalJob.whenOnline(ctx, retry = out.values.any { it.first == Outcome.RETRY })
        if (out.isNotEmpty()) ChoresWidget.update(ctx)
        Log.i(TAG, "flushed ${out.size}, ${left.size} waiting")
        out
    }

    /** One item, to the address that answers (home first on a change, else the last that did). */
    private suspend fun send(item: Pending): Pair<Int?, JsonObject?> {
        var last: Pair<Int?, JsonObject?> = null to null
        for (base in ServerChoice.order(Prefs.serverUrl, Prefs.publicUrl, Prefs.activeUrl, recheckLan = false)) {
            val c = Personal.clientFor(base)
            last = if (item.kind == "share_text") {
                c.shareText(buildMap {
                    put("to", "inbox"); put("client_id", item.id)
                    put("text", item.body.str("text").orEmpty())
                    item.body.str("note")?.takeIf { it.isNotBlank() }?.let { put("note", it) }
                })
            } else if (item.kind == "share") {
                val file = File(item.file)
                if (!file.exists()) return 410 to null // the copy is gone: nothing left to send
                val fields = buildMap {
                    put("to", "inbox"); put("client_id", item.id)
                    item.body.str("note")?.let { put("note", it) }
                }
                c.share(file, item.mime, item.body.str("name").orEmpty(), fields)
            } else {
                c.act(JsonObject(item.body + ("client_id" to JsonPrimitive(item.id))))
            }
            if (last.first != null) { Prefs.activeUrl = base; return last }
        }
        return last
    }

    /** The server's words for a refusal: `detail`, or its `error`. */
    fun detail(answer: JsonObject?): String? {
        val d = answer?.get("detail") ?: return null
        return (d as? JsonPrimitive)?.takeIf { it.isString }?.content ?: (d as? JsonObject)?.str("error")
    }

    /** An item that will never be added: said once, as a notification, unless a sheet says it. */
    private fun dropped(ctx: Context, item: Pending, said: String?) {
        if (item.file.isNotEmpty()) File(item.file).delete()
        if (watched.remove(item.id)) return
        if (!Personal.mayNotify(ctx)) return
        val nm = ctx.getSystemService(NotificationManager::class.java) ?: return
        nm.createNotificationChannel(NotificationChannel(CHANNEL, ctx.getString(R.string.outbox_channel), NotificationManager.IMPORTANCE_DEFAULT)
            .apply { description = ctx.getString(R.string.outbox_channel_description) })
        nm.notify(item.id.hashCode(), Notification.Builder(ctx, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(ctx.getString(when (item.kind) {
                "message" -> R.string.outbox_dropped_message
                "fed" -> R.string.outbox_dropped_fed
                "claim" -> R.string.outbox_dropped_claim
                else -> R.string.outbox_dropped
            }, item.label))
            .setContentText(said.orEmpty())
            .setStyle(Notification.BigTextStyle().bigText(said.orEmpty()))
            .setAutoCancel(true)
            .build())
    }

    /**
     * Queue it and try to send it now. Waits [waitMs] at most for the first answer: the
     * outcome ([Outcome.RETRY] when it waits in the queue) and the server's words.
     */
    suspend fun submit(ctx: Context, item: Pending, waitMs: Long = 8_000): Pair<Outcome, String?> {
        add(ctx, item)
        watched.add(item.id)
        val tried = Quick.scope.async { flush(ctx)[item.id] }
        val said = withTimeoutOrNull(waitMs) { tried.await() }
        watched.remove(item.id)
        return said ?: (Outcome.RETRY to null)
    }
}

/** The pieces the sheets are built from: the board's tokens, Material's shapes. */
abstract class SheetActivity : Activity() {
    protected val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    protected lateinit var sheet: LinearLayout
    protected val ink by lazy { getColor(R.color.hf_ink) }
    protected val dim by lazy { getColor(R.color.hf_dim) }
    /** The device's "Remove animations", watched while the sheet is up ([still]). */
    private var motionWatch: AutoCloseable? = null

    protected fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    /**
     * The sheet slides up and away (the theme's window animation, run by the system at its
     * own window scales). With the animator scale at 0 it only appears and goes, also on a
     * device where just that one scale was turned off (ReduceMotion).
     */
    private fun still(reduced: Boolean) =
        window.setWindowAnimations(if (reduced) R.style.HomeframeStill else android.R.style.Animation_InputMethod)

    /** A sheet at the bottom, over a dimmed screen; a tap outside it closes it. */
    protected fun makeSheet() {
        still(ReduceMotion.on(this))
        if (motionWatch == null) motionWatch = ReduceMotion.observe(this) { still(it) }
        val root = FrameLayout(this).apply {
            setOnClickListener { finish() }
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        }
        sheet = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = getDrawable(R.drawable.hf_sheet)
            setPadding(dp(24), dp(20), dp(24), dp(16))
            isClickable = true // a tap on the sheet is not a tap outside
            // Not a thing to press: left as one, TalkBack reads the whole sheet as a single
            // button. Its title, lines and buttons are still each their own.
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
        }
        val scroll = ScrollView(this).apply { addView(sheet); isFillViewport = false }
        root.addView(scroll, FrameLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT, Gravity.BOTTOM))
        ViewCompat.setOnApplyWindowInsetsListener(root) { _, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.ime())
            sheet.setPadding(dp(24), dp(20), dp(24), dp(16) + bars.bottom)
            insets
        }
        setContentView(root)
    }

    protected fun title(text: String) = TextView(this).apply {
        this.text = text; textSize = 22f; setTextColor(ink); typeface = Typeface.DEFAULT_BOLD
        isAccessibilityHeading = true
        setPadding(0, 0, 0, dp(12))
    }

    protected fun line(text: String, sp: Float = 14f, color: Int = dim) = TextView(this).apply {
        this.text = text; textSize = sp; setTextColor(color); setPadding(0, dp(2), 0, dp(2))
    }

    /** A choice chip (a RadioButton without its dot): 48dp tall at least. */
    protected fun chip(text: String, icon: Int? = null) = RadioButton(this).apply {
        id = View.generateViewId()
        this.text = text; textSize = 15f; setTextColor(ink); isAllCaps = false
        buttonDrawable = null
        background = getDrawable(R.drawable.hf_chip)
        minHeight = dp(48); minimumHeight = dp(48)
        setPaddingRelative(dp(14), 0, dp(16), 0)
        gravity = Gravity.CENTER_VERTICAL
        if (icon != null) { setCompoundDrawablesRelativeWithIntrinsicBounds(icon, 0, 0, 0); compoundDrawablePadding = dp(8) }
    }

    /** A tonal button for a default that can be changed ("Today · 3:30 PM"). */
    protected fun detail(text: String, go: () -> Unit) = Button(this).apply {
        this.text = text; textSize = 14f; setTextColor(ink); isAllCaps = false
        background = getDrawable(R.drawable.hf_chip)
        backgroundTintList = null
        minHeight = dp(48); minimumHeight = dp(48)
        setPadding(dp(14), 0, dp(14), 0)
        setOnClickListener { go() }
    }

    protected fun primary(text: String, go: () -> Unit) = Button(this).apply {
        this.text = text; textSize = 16f; isAllCaps = false; typeface = Typeface.DEFAULT_BOLD
        setTextColor(ColorStateList(arrayOf(intArrayOf(-android.R.attr.state_enabled), intArrayOf()),
            intArrayOf(getColor(R.color.hf_dim), getColor(R.color.hf_on_accent))))
        background = getDrawable(R.drawable.hf_button_filled)
        minHeight = dp(48); minimumHeight = dp(48)
        setPadding(dp(24), 0, dp(24), 0)
        stateListAnimator = null
        setOnClickListener { go() }
    }

    protected fun quiet(text: String, go: () -> Unit) = Button(this).apply {
        this.text = text; textSize = 16f; isAllCaps = false; setTextColor(getColor(R.color.hf_accent))
        background = getDrawable(R.drawable.hf_button_text)
        minHeight = dp(48); minimumHeight = dp(48)
        setPadding(dp(16), 0, dp(16), 0)
        stateListAnimator = null
        setOnClickListener { go() }
    }

    /**
     * Views side by side. [stack]: one above the other instead, at a text size where a row
     * of buttons no longer fits a phone's width ([LargeText]) and the last one would be
     * squeezed to a letter a line.
     */
    protected fun row(vararg views: View, gap: Int = 8, stack: Boolean = LargeText.large(resources.configuration.fontScale)) = LinearLayout(this).apply {
        orientation = if (stack) LinearLayout.VERTICAL else LinearLayout.HORIZONTAL
        gravity = if (stack) Gravity.START else Gravity.CENTER_VERTICAL
        views.forEachIndexed { i, v ->
            addView(v, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply {
                if (i > 0) { if (stack) topMargin = dp(gap) else marginStart = dp(gap) }
            })
        }
    }

    /** Chips side by side that scroll sideways when large text makes them too wide. */
    protected fun chips(group: RadioGroup) = HorizontalScrollView(this).apply {
        isHorizontalScrollBarEnabled = false
        addView(group)
    }

    /**
     * Which screen, and for how long: Share to Homeframe's and the library picker's
     * "Show on a screen" (#127, #122). Fills [into]; the screen chosen to start with
     * ([chosen] when it is still offered, else the first one online).
     */
    protected fun showChooser(
        into: LinearLayout, screens: List<Choice>, chosen: String?, long: Boolean,
        onScreen: (String) -> Unit, onLong: (Boolean) -> Unit,
    ): String {
        val first = chosen?.takeIf { id -> screens.any { it.id == id } } ?: (screens.firstOrNull { it.online } ?: screens.first()).id
        val group = RadioGroup(this).apply { orientation = RadioGroup.HORIZONTAL; contentDescription = getString(R.string.share_group_screen) }
        for (s in screens) {
            val label = listOf(s.name, s.detail).filter { it.isNotBlank() }.distinct().joinToString(" · ")
            val words = when {
                !s.online -> getString(R.string.share_screen_offline, label)
                s.night -> getString(R.string.share_screen_night, label)
                else -> label
            }
            val c = chip(words)
            group.addView(c, RadioGroup.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { marginEnd = dp(8) })
            if (s.id == first) c.isChecked = true
            c.setOnCheckedChangeListener { _, on -> if (on) onScreen(s.id) }
        }
        into.addView(chips(group), LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(8) })
        val how = RadioGroup(this).apply { orientation = RadioGroup.HORIZONTAL; contentDescription = getString(R.string.share_group_how_long) }
        val short = chip(getString(R.string.share_for_minute)).apply { isChecked = !long; setOnCheckedChangeListener { _, on -> if (on) onLong(false) } }
        val longer = chip(getString(R.string.share_until_dismissed)).apply { isChecked = long; setOnCheckedChangeListener { _, on -> if (on) onLong(true) } }
        how.addView(short, RadioGroup.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { marginEnd = dp(8) })
        how.addView(longer)
        into.addView(chips(how), LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(8) })
        return first
    }

    /** A picture's bytes as a bitmap about [want] pixels on its shorter side: small, and light on memory. */
    protected fun smallBitmap(bytes: ByteArray, want: Int): android.graphics.Bitmap? = runCatching {
        val bounds = android.graphics.BitmapFactory.Options().apply { inJustDecodeBounds = true }
        android.graphics.BitmapFactory.decodeByteArray(bytes, 0, bytes.size, bounds)
        var sample = 1
        while (bounds.outWidth / (sample * 2) >= want && bounds.outHeight / (sample * 2) >= want) sample *= 2
        android.graphics.BitmapFactory.decodeByteArray(bytes, 0, bytes.size, android.graphics.BitmapFactory.Options().apply {
            inSampleSize = sample; inPreferredConfig = android.graphics.Bitmap.Config.RGB_565
        })
    }.getOrNull()

    protected fun say(text: String) = Toast.makeText(this, text, Toast.LENGTH_LONG).show()

    override fun onDestroy() {
        scope.cancel()
        runCatching { motionWatch?.close() }; motionWatch = null
        super.onDestroy()
    }
}

/**
 * Quick add (#127): an event, a list item or a meal in two taps, from the board's
 * + button or a launcher shortcut. Today, their own calendar, the shopping list and
 * dinner are the defaults; each is a tap to change.
 */
class QuickAddActivity : SheetActivity() {
    private var kind = QuickKind.TODO
    private var choices = QuickChoices()
    private var day: LocalDate = LocalDate.now()
    private var start: ZonedDateTime = QuickDefaults.start(ZonedDateTime.now())
    private var allDay = false
    private var calendar: String? = null
    private var list: String? = null
    private var taskList: String? = null
    /** A task's due date; null is none. */
    private var due: LocalDate? = LocalDate.now()
    private var slot = "dinner"
    private lateinit var field: EditText
    private lateinit var details: LinearLayout
    private lateinit var kinds: RadioGroup
    private lateinit var add: Button
    private var busy = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Prefs.init(this)
        if (!Quick.usable(this)) { say(getString(R.string.quick_not_personal)); finish(); return }
        window.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_STATE_ALWAYS_VISIBLE or WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE)
        choices = Quick.choices()
        calendar = Prefs.quickCalendar.ifEmpty { null }?.takeIf { id -> choices.calendars.any { it.id == id } } ?: choices.calendar
        list = Prefs.quickList.ifEmpty { null }?.takeIf { id -> choices.lists.any { it.id == id } } ?: choices.list
        taskList = Prefs.quickTaskList.ifEmpty { null }?.takeIf { id -> choices.taskLists.any { it.id == id } } ?: choices.taskList
        slot = choices.slot
        kind = QuickKind.of(intent.getStringExtra(Quick.EXTRA_KIND) ?: Prefs.quickKind.ifEmpty { null })
        makeSheet()
        build()
        // Fresh choices in the background: a calendar added since, a new profile.
        scope.launch {
            val fresh = Quick.refreshChoices(this@QuickAddActivity) ?: return@launch
            choices = fresh
            if (calendar == null || fresh.calendars.none { it.id == calendar }) calendar = fresh.calendar
            if (list == null || fresh.lists.none { it.id == list }) list = fresh.list
            if (taskList == null || fresh.taskLists.none { it.id == taskList }) taskList = fresh.taskList
            val text = field.text.toString()
            build()
            field.setText(text); field.setSelection(text.length)
        }
    }

    private fun build() {
        sheet.removeAllViews()
        sheet.addView(title(getString(R.string.quick_title)))
        val allowed = choices.kinds(Quick.choicesKnown())
        if (allowed.isEmpty() && choices.message.send) {
            // Nothing to add, but a message to send: that sheet instead.
            startActivity(Intent(this, MessageActivity::class.java)); finish(); return
        }
        if (allowed.isEmpty()) {
            sheet.addView(line(getString(R.string.quick_nothing_allowed), 16f, ink))
            showPhotoButton()?.let { sheet.addView(it, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { topMargin = dp(8) }) }
            sheet.addView(row(quiet(getString(R.string.quick_cancel)) { finish() }), LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { gravity = Gravity.END; topMargin = dp(16) })
            return
        }
        if (kind !in allowed) kind = allowed.first()
        kinds = RadioGroup(this).apply {
            orientation = RadioGroup.HORIZONTAL
            contentDescription = getString(R.string.quick_kinds)
        }
        for (k in allowed) {
            val c = chip(kindName(k), kindIcon(k))
            kinds.addView(c, RadioGroup.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { marginEnd = dp(8) })
            if (k == kind) c.isChecked = true
            c.setOnCheckedChangeListener { _: CompoundButton, on: Boolean ->
                if (on && kind != k) { kind = k; Prefs.quickKind = k.wire; field.hint = hint(); paintDetails() }
            }
        }
        // A message is its own sheet (MessageActivity): the chip opens it with what was typed.
        if (choices.message.send || !Quick.choicesKnown()) {
            val m = chip(getString(R.string.quick_kind_message), R.drawable.ic_message)
            kinds.addView(m, RadioGroup.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { marginEnd = dp(8) })
            m.setOnCheckedChangeListener { _: CompoundButton, on: Boolean ->
                if (!on) return@setOnCheckedChangeListener
                startActivity(Intent(this, MessageActivity::class.java).putExtra(Quick.EXTRA_TEXT, field.text.toString()))
                finish()
            }
        }
        if (kinds.childCount > 1) sheet.addView(chips(kinds))

        field = EditText(this).apply {
            hint = hint(); textSize = 18f; setTextColor(ink); setHintTextColor(dim)
            background = getDrawable(R.drawable.hf_field)
            setPadding(dp(16), dp(12), dp(16), dp(12))
            minHeight = dp(56)
            isSingleLine = true
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES or InputType.TYPE_TEXT_FLAG_AUTO_CORRECT
            imeOptions = EditorInfo.IME_ACTION_DONE
            setOnEditorActionListener { _, action, event ->
                if (action == EditorInfo.IME_ACTION_DONE || event?.keyCode == KeyEvent.KEYCODE_ENTER) { submit(); true } else false
            }
        }
        sheet.addView(field, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(12) })
        details = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        sheet.addView(HorizontalScrollView(this).apply { isHorizontalScrollBarEnabled = false; addView(details) },
            LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(12) })
        paintDetails()

        showPhotoButton()?.let { sheet.addView(it, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { topMargin = dp(8) }) }
        add = primary(getString(R.string.quick_add)) { submit() }
        val buttons = row(quiet(getString(R.string.quick_cancel)) { finish() }, add)
        sheet.addView(buttons, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { gravity = Gravity.END; topMargin = dp(16) })
        field.requestFocus()
    }

    /** "Show a photo on a screen" (#122): to the library picker, where there is a screen to show it on. */
    private fun showPhotoButton(): Button? {
        if (Quick.choicesKnown() && choices.screens.isEmpty()) return null
        return quiet(getString(R.string.pick_open)) {
            startActivity(Intent(this, PickPhotoActivity::class.java))
            finish()
        }
    }

    private fun kindName(k: QuickKind) = getString(when (k) {
        QuickKind.EVENT -> R.string.quick_kind_event
        QuickKind.TASK -> R.string.quick_kind_task
        QuickKind.TODO -> R.string.quick_kind_todo
        QuickKind.MEAL -> R.string.quick_kind_meal
    })

    private fun kindIcon(k: QuickKind) = when (k) {
        QuickKind.EVENT -> R.drawable.ic_event
        QuickKind.TASK -> R.drawable.ic_task
        QuickKind.TODO -> R.drawable.ic_list
        QuickKind.MEAL -> R.drawable.ic_meal
    }

    private fun hint() = getString(when (kind) {
        QuickKind.EVENT -> R.string.quick_hint_event
        QuickKind.TASK -> R.string.quick_hint_task
        QuickKind.TODO -> R.string.quick_hint_todo
        QuickKind.MEAL -> R.string.quick_hint_meal
    })

    private fun dayWords(d: LocalDate): String = when (d) {
        LocalDate.now() -> getString(R.string.quick_today)
        LocalDate.now().plusDays(1) -> getString(R.string.quick_tomorrow)
        else -> DateFormat.getMediumDateFormat(this).format(Date.from(d.atStartOfDay(ZoneId.systemDefault()).toInstant()))
    }

    private fun whenWords(): String = if (allDay) "${dayWords(day)} · ${getString(R.string.quick_all_day)}"
        else "${dayWords(start.toLocalDate())} · ${DateFormat.getTimeFormat(this).format(Date.from(start.toInstant()))}"

    private fun slotWords(s: String) = when (s) {
        "breakfast" -> getString(R.string.quick_slot_breakfast)
        "lunch" -> getString(R.string.quick_slot_lunch)
        "dinner" -> getString(R.string.quick_slot_dinner)
        "side" -> getString(R.string.quick_slot_side)
        else -> s.replaceFirstChar { it.uppercase() }
    }

    private fun paintDetails() {
        details.removeAllViews()
        fun put(v: View) = details.addView(v, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { marginEnd = dp(8) })
        when (kind) {
            QuickKind.EVENT -> {
                val words = whenWords()
                put(detail(words) { pickWhen() }.apply { contentDescription = getString(R.string.quick_change_when, words) })
                val cal = choices.calendarName(calendar) ?: getString(R.string.quick_your_calendar)
                put(detail(cal) { pickFrom(choices.calendars, getString(R.string.quick_choose_calendar)) { calendar = it; Prefs.quickCalendar = it } }
                    .apply { contentDescription = getString(R.string.quick_change_calendar, cal); isEnabled = choices.calendars.size > 1 })
            }
            QuickKind.TASK -> {
                if (choices.keepsDue(taskList) || !Quick.choicesKnown()) {
                    val words = due?.let { getString(R.string.quick_due, dayWords(it)) } ?: getString(R.string.quick_no_due)
                    put(detail(words) { pickDue() }.apply { contentDescription = getString(R.string.quick_change_due, words) })
                }
                val name = choices.taskListName(taskList) ?: getString(R.string.quick_tasks_list)
                put(detail(name) { pickFrom(choices.taskLists, getString(R.string.quick_choose_list)) { taskList = it; Prefs.quickTaskList = it } }
                    .apply { contentDescription = getString(R.string.quick_change_list, name); isEnabled = choices.taskLists.size > 1 })
            }
            QuickKind.TODO -> {
                val name = choices.listName(list) ?: getString(R.string.quick_shopping_list)
                put(detail(name) { pickFrom(choices.lists, getString(R.string.quick_choose_list)) { list = it; Prefs.quickList = it } }
                    .apply { contentDescription = getString(R.string.quick_change_list, name); isEnabled = choices.lists.size > 1 })
            }
            QuickKind.MEAL -> {
                val words = dayWords(day)
                put(detail(words) { pickDay() }.apply { contentDescription = getString(R.string.quick_change_day, words) })
                val s = slotWords(slot)
                put(detail(s) { pickSlot() }.apply { contentDescription = getString(R.string.quick_change_slot, s) })
            }
        }
    }

    private fun pickFrom(options: List<Choice>, heading: String, chosen: (String) -> Unit) {
        if (options.size < 2) return
        AlertDialog.Builder(this).setTitle(heading)
            .setItems(options.map { it.name }.toTypedArray()) { _, i -> chosen(options[i].id); paintDetails() }
            .setNegativeButton(R.string.quick_cancel, null).show()
    }

    private fun pickSlot() {
        AlertDialog.Builder(this).setTitle(R.string.quick_choose_slot)
            .setItems(choices.slots.map { slotWords(it) }.toTypedArray()) { _, i -> slot = choices.slots[i]; paintDetails() }
            .setNegativeButton(R.string.quick_cancel, null).show()
    }

    /** A task's due date, or none (the picker's neutral button). */
    private fun pickDue() {
        val from = due ?: LocalDate.now()
        DatePickerDialog(this, { _, y, m, d -> due = LocalDate.of(y, m + 1, d); paintDetails() }, from.year, from.monthValue - 1, from.dayOfMonth).apply {
            setButton(android.content.DialogInterface.BUTTON_NEUTRAL, getString(R.string.quick_no_due)) { _, _ -> due = null; paintDetails() }
        }.show()
    }

    private fun pickDay() {
        DatePickerDialog(this, { _, y, m, d -> day = LocalDate.of(y, m + 1, d); paintDetails() }, day.year, day.monthValue - 1, day.dayOfMonth).show()
    }

    /** The day, then the time (or All day). */
    private fun pickWhen() {
        val from = if (allDay) day else start.toLocalDate()
        DatePickerDialog(this, { _, y, m, d ->
            val picked = LocalDate.of(y, m + 1, d)
            val time = TimePickerDialog(this, { _, h, min ->
                allDay = false
                start = picked.atTime(h, min).atZone(ZoneId.systemDefault())
                paintDetails()
            }, start.hour, start.minute, DateFormat.is24HourFormat(this))
            time.setButton(android.content.DialogInterface.BUTTON_NEUTRAL, getString(R.string.quick_all_day)) { _, _ ->
                allDay = true; day = picked; paintDetails()
            }
            time.show()
        }, from.year, from.monthValue - 1, from.dayOfMonth).show()
    }

    private fun submit() {
        if (busy) return
        val text = field.text.toString().trim()
        if (text.isEmpty()) { field.error = getString(R.string.quick_empty); return }
        val body = buildJsonObject {
            put("kind", kind.wire)
            put("title", text)
            when (kind) {
                QuickKind.EVENT -> {
                    calendar?.let { put("calendar", it) }
                    val (s, e) = if (allDay) QuickDefaults.allDay(day) else QuickDefaults.timed(start)
                    put("all_day", allDay); put("start", s); put("end", e)
                }
                QuickKind.TASK -> { taskList?.let { put("list", it) }; due?.let { put("due", it.toString()) } }
                QuickKind.TODO -> list?.let { put("list", it) }
                QuickKind.MEAL -> { put("date", day.toString()); put("slot", slot) }
            }
        }
        val where = when (kind) {
            QuickKind.EVENT -> choices.calendarName(calendar) ?: getString(R.string.quick_your_calendar)
            QuickKind.TASK -> choices.taskListName(taskList) ?: getString(R.string.quick_tasks_list)
            QuickKind.TODO -> choices.listName(list) ?: getString(R.string.quick_shopping_list)
            QuickKind.MEAL -> ""
        }
        busy = true
        add.isEnabled = false
        val item = Pending(Outbox.newId(), kind.wire, text, body, System.currentTimeMillis())
        val app = applicationContext
        scope.launch {
            val (outcome, said) = Outbox.submit(app, item)
            when (outcome) {
                Outcome.SENT -> Toast.makeText(app, if (kind == QuickKind.MEAL) getString(R.string.quick_added_meal)
                    else getString(R.string.quick_added, where), Toast.LENGTH_SHORT).show()
                Outcome.RETRY -> Toast.makeText(app, R.string.quick_queued, Toast.LENGTH_LONG).show()
                Outcome.DROP -> {
                    // Said here, and the sheet stays so the words can be fixed.
                    busy = false; add.isEnabled = true
                    field.error = getString(R.string.quick_failed, text, said ?: "")
                    return@launch
                }
            }
            finish()
        }
    }
}

/**
 * Share to Homeframe (#127): a photo, a PDF or words from any app's share sheet, to
 * the household inbox (read for things to approve: #52), or a photo on a chosen
 * screen now, for a minute or until dismissed.
 */
class ShareActivity : SheetActivity() {
    private var file: File? = null
    /** Shared words (a link, an email's text), when that is what came. */
    private var words = ""
    private var mime = ""
    private var name = ""
    private var choices = QuickChoices()
    private var toScreen = false
    private var screen: String? = null
    private var long = false
    private lateinit var note: EditText
    private lateinit var body: LinearLayout
    private lateinit var go: Button
    private var busy = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Prefs.init(this)
        if (!Quick.usable(this)) { say(getString(R.string.quick_not_personal)); finish(); return }
        @Suppress("DEPRECATION")
        val uri = intent.getParcelableExtra<android.net.Uri>(Intent.EXTRA_STREAM)
        mime = (intent.type ?: uri?.let { contentResolver.getType(it) }).orEmpty()
        choices = Quick.choices()
        if (uri == null && ShareKind.of(mime) == ShareKind.TEXT) {
            // Words, not a file: nothing to copy, and they go to the inbox only.
            words = ShareKind.words(intent.getStringExtra(Intent.EXTRA_SUBJECT), intent.getCharSequenceExtra(Intent.EXTRA_TEXT)?.toString())
            if (words.isEmpty()) { say(getString(R.string.share_unsupported)); finish(); return }
            // A YouTube or YouTube Music link: played on a screen or the speakers ([SendActivity]).
            if (YouTubeShare.link(words) != null) {
                startActivity(Intent(this, SendActivity::class.java).putExtra(SendActivity.TEXT, words))
                finish(); return
            }
            if (!choices.inbox) { say(getString(R.string.share_no_inbox)); finish(); return }
            makeSheet()
            build()
            scope.launch { Quick.refreshChoices(this@ShareActivity)?.let { fresh -> choices = fresh; if (!busy) build() } }
            return
        }
        if (uri == null || ShareKind.of(mime) !in setOf(ShareKind.PHOTO, ShareKind.PDF)) { say(getString(R.string.share_unsupported)); finish(); return }
        makeSheet()
        sheet.addView(title(getString(R.string.share_title)))
        sheet.addView(line(getString(R.string.share_sending), 15f))
        scope.launch {
            val copied = kotlinx.coroutines.withContext(Dispatchers.IO) { copy(uri) }
            if (copied == null) return@launch
            file = copied
            build()
            Quick.refreshChoices(this@ShareActivity)?.let { fresh -> choices = fresh; if (!busy) build() }
        }
    }

    /** The shared file, copied into the app's own files (it outlives the share). */
    private fun copy(uri: android.net.Uri): File? {
        name = runCatching {
            contentResolver.query(uri, arrayOf(android.provider.OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
                if (c.moveToFirst()) c.getString(0) else null
            }
        }.getOrNull().orEmpty()
        val out = File(Outbox.fileDir(this), Outbox.newId())
        val max = 25L * 1024 * 1024
        val ok = runCatching {
            contentResolver.openInputStream(uri)?.use { input ->
                out.outputStream().use { output ->
                    val buf = ByteArray(64 * 1024)
                    var total = 0L
                    while (true) {
                        val n = input.read(buf)
                        if (n < 0) break
                        total += n
                        if (total > max) { runOnUiThread { say(getString(R.string.share_too_large)); finish() }; return null }
                        output.write(buf, 0, n)
                    }
                }
            } ?: return@runCatching false
            true
        }.getOrDefault(false)
        if (!ok || out.length() == 0L) {
            out.delete()
            runOnUiThread { say(getString(R.string.share_unreadable)); finish() }
            return null
        }
        return out
    }

    private fun build() {
        val keptNote = if (::note.isInitialized) note.text.toString() else ""
        sheet.removeAllViews()
        sheet.addView(title(getString(R.string.share_title)))
        val photo = ShareKind.of(mime) == ShareKind.PHOTO && words.isEmpty()
        val preview: View = if (words.isNotEmpty()) TextView(this).apply {
            text = words; textSize = 15f; setTextColor(ink)
            maxLines = 6; ellipsize = android.text.TextUtils.TruncateAt.END
            background = getDrawable(R.drawable.hf_field)
            setPadding(dp(16), dp(12), dp(16), dp(12))
            contentDescription = getString(R.string.share_text_preview, words.take(200))
        } else if (photo) android.widget.ImageView(this).apply {
            contentDescription = getString(R.string.share_photo_preview)
            scaleType = android.widget.ImageView.ScaleType.CENTER_CROP
            clipToOutline = true
            outlineProvider = object : android.view.ViewOutlineProvider() {
                override fun getOutline(view: View, outline: android.graphics.Outline) =
                    outline.setRoundRect(0, 0, view.width, view.height, dp(16).toFloat())
            }
            file?.let { f -> scope.launch { setImageBitmap(kotlinx.coroutines.withContext(Dispatchers.IO) { thumb(f) }) } }
        } else row(android.widget.ImageView(this).apply { setImageResource(R.drawable.ic_doc); importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO },
            line(name.ifBlank { getString(R.string.share_pdf) }, 16f, ink), stack = false)
        sheet.addView(preview, LinearLayout.LayoutParams(MATCH_PARENT, if (photo) dp(160) else WRAP_CONTENT))

        note = EditText(this).apply {
            hint = getString(R.string.share_note_hint); textSize = 16f; setTextColor(ink); setHintTextColor(dim)
            background = getDrawable(R.drawable.hf_field)
            setPadding(dp(16), dp(12), dp(16), dp(12)); minHeight = dp(48)
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
            setText(keptNote)
        }
        sheet.addView(note, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(12) })

        val where = RadioGroup(this).apply { orientation = RadioGroup.VERTICAL }
        fun option(titleRes: Int, detailRes: Int, on: Boolean, enabled: Boolean, pick: () -> Unit) = RadioButton(this).apply {
            id = View.generateViewId()
            // The choice, and under it in the dim ink what it does.
            text = android.text.SpannableStringBuilder().apply {
                append(getString(titleRes), android.text.style.StyleSpan(Typeface.BOLD), 0)
                append("\n")
                append(getString(detailRes), android.text.style.ForegroundColorSpan(dim), 0)
            }
            textSize = 15f; setTextColor(ink); isEnabled = enabled
            buttonTintList = ColorStateList(arrayOf(intArrayOf(-android.R.attr.state_enabled), intArrayOf()),
                intArrayOf(getColor(R.color.hf_rule), getColor(R.color.hf_accent)))
            minHeight = dp(56); setPadding(dp(8), dp(8), dp(8), dp(8))
            isChecked = on
            setOnCheckedChangeListener { _, checked -> if (checked) { pick(); paintBody() } }
        }
        if (choices.inbox) where.addView(option(R.string.share_inbox, R.string.share_inbox_detail, !toScreen, true) { toScreen = false })
        where.addView(option(R.string.share_show, if (photo) R.string.share_show_detail else R.string.share_show_photo_only, toScreen, photo) { toScreen = true })
        if (!choices.inbox && photo) toScreen = true
        sheet.addView(where, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(12) })

        body = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        sheet.addView(body)
        go = primary("") { send() }
        sheet.addView(row(quiet(getString(R.string.quick_cancel)) { finish() }, go),
            LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { gravity = Gravity.END; topMargin = dp(16) })
        paintBody()
    }

    /** The screens and how long, while "Show on a screen now" is chosen. */
    private fun paintBody() {
        body.removeAllViews()
        go.text = getString(if (toScreen) R.string.share_show_button else R.string.share_send)
        go.isEnabled = !toScreen || choices.screens.isNotEmpty()
        if (!toScreen) return
        if (choices.screens.isEmpty()) { body.addView(line(getString(R.string.share_no_screens), 15f)); return }
        screen = showChooser(body, choices.screens, screen, long, { screen = it }, { long = it })
    }

    private fun thumb(f: File): android.graphics.Bitmap? = runCatching {
        val bounds = android.graphics.BitmapFactory.Options().apply { inJustDecodeBounds = true }
        android.graphics.BitmapFactory.decodeFile(f.path, bounds)
        var sample = 1
        while (bounds.outWidth / (sample * 2) >= 720 && bounds.outHeight / (sample * 2) >= 360) sample *= 2
        android.graphics.BitmapFactory.decodeFile(f.path, android.graphics.BitmapFactory.Options().apply { inSampleSize = sample })
    }.getOrNull()

    private fun send() {
        if (busy) return
        val app = applicationContext
        if (this.words.isNotEmpty()) { sendWords(app); return }
        val f = file ?: return
        busy = true; go.isEnabled = false
        val words = note.text.toString().trim()
        if (toScreen) {
            val target = "screen:${screen.orEmpty()}"
            scope.launch {
                val seconds = if (long) choices.showLong else choices.showShort
                val (status, answer) = Personal.client().share(f, mime, name, mapOf(
                    "to" to "show", "target" to target, "seconds" to seconds.toString(), "note" to words))
                when (OutboxPolicy.outcome(status)) {
                    Outcome.SENT -> {
                        f.delete()
                        val held = (answer?.get("held") as? kotlinx.serialization.json.JsonArray).orEmpty()
                            .mapNotNull { (it as? JsonPrimitive)?.content }
                        Toast.makeText(app, if (held.isEmpty()) getString(R.string.share_shown)
                            else getString(R.string.share_held, held.joinToString(", ")), Toast.LENGTH_LONG).show()
                        finish()
                    }
                    Outcome.DROP -> { busy = false; go.isEnabled = true; say(getString(R.string.share_failed, Outbox.detail(answer).orEmpty())) }
                    Outcome.RETRY -> {
                        busy = false; go.isEnabled = true
                        // "Now" cannot wait for a connection: the inbox can.
                        AlertDialog.Builder(this@ShareActivity).setMessage(R.string.share_offline_show)
                            .setPositiveButton(R.string.share_send) { _, _ -> toScreen = false; paintBody(); send() }
                            .setNegativeButton(R.string.quick_cancel, null).show()
                    }
                }
            }
            return
        }
        val item = Pending(Outbox.newId(), "share", name.ifBlank { getString(if (ShareKind.of(mime) == ShareKind.PDF) R.string.share_pdf else R.string.share_photo_preview) },
            buildJsonObject { put("to", "inbox"); put("note", words); put("name", name) },
            System.currentTimeMillis(), file = f.path, mime = mime)
        file = null // the queue owns it now
        scope.launch {
            val (outcome, said) = Outbox.submit(app, item, waitMs = 30_000)
            when (outcome) {
                Outcome.SENT -> Toast.makeText(app, R.string.share_sent_inbox, Toast.LENGTH_SHORT).show()
                Outcome.RETRY -> Toast.makeText(app, R.string.share_queued_inbox, Toast.LENGTH_LONG).show()
                Outcome.DROP -> Toast.makeText(app, getString(R.string.share_failed, said.orEmpty()), Toast.LENGTH_LONG).show()
            }
            finish()
        }
    }

    /** Shared words: through the queue to the inbox, as a file share would go. */
    private fun sendWords(app: Context) {
        busy = true; go.isEnabled = false
        val label = words.lineSequence().firstOrNull { it.isNotBlank() }.orEmpty().trim().take(60)
            .ifEmpty { getString(R.string.share_text) }
        val item = Pending(Outbox.newId(), "share_text", label,
            buildJsonObject { put("text", words); put("note", note.text.toString().trim()) }, System.currentTimeMillis())
        scope.launch {
            val (outcome, said) = Outbox.submit(app, item)
            when (outcome) {
                Outcome.SENT -> Toast.makeText(app, R.string.share_sent_inbox, Toast.LENGTH_SHORT).show()
                Outcome.RETRY -> Toast.makeText(app, R.string.share_queued_inbox, Toast.LENGTH_LONG).show()
                Outcome.DROP -> {
                    busy = false; go.isEnabled = true
                    say(getString(R.string.share_failed, said.orEmpty())); return@launch
                }
            }
            finish()
        }
    }

    override fun onDestroy() {
        // Not sent and not queued: the copy goes with the sheet.
        if (!isChangingConfigurations) file?.delete()
        super.onDestroy()
    }
}

/**
 * Show a photo from the library (#122): an album of the house's picture library, one
 * of its photos, then which screen and for how long, as Share to Homeframe's "Show on
 * a screen now" does with a photo from the phone. Nothing is uploaded: the server
 * shows its own copy. "Now" cannot wait for a connection, so nothing is queued.
 */
class PickPhotoActivity : SheetActivity() {
    private val client by lazy { Personal.client() }
    private var choices = QuickChoices()
    private var albums: List<PhotoAlbum> = emptyList()
    private var album: PhotoAlbum? = null
    private var page = PhotoPage(emptyList(), 0, 0)
    private var photo: LibraryPhoto? = null
    private var screen: String? = null
    private var long = false
    private var busy = false
    /** The small pictures being fetched for the sheet in front: stopped when it changes. */
    private var loading: kotlinx.coroutines.Job? = null
    /** A few at a time: a page is thirty requests, and the phone may be on mobile data. */
    private val gate = kotlinx.coroutines.sync.Semaphore(4)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Prefs.init(this)
        if (!Quick.usable(this)) { say(getString(R.string.quick_not_personal)); finish(); return }
        choices = Quick.choices()
        makeSheet()
        waiting(getString(R.string.pick_title))
        scope.launch {
            Quick.refreshChoices(this@PickPhotoActivity)?.let { choices = it }
            val (status, answer) = client.photoAlbums()
            if (!answered(status, answer)) return@launch
            albums = LibraryPhotos.albums(answer)
            paintAlbums()
        }
    }

    /** A sheet that says it is fetching. */
    private fun waiting(heading: String) {
        loading?.cancel()
        sheet.removeAllViews()
        sheet.addView(title(heading))
        sheet.addView(line(getString(R.string.pick_loading), 15f))
        sheet.addView(row(quiet(getString(R.string.quick_cancel)) { finish() }),
            LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { gravity = Gravity.END; topMargin = dp(16) })
    }

    /** Whether the server answered with what was asked; says why not, and closes, when it did not. */
    private fun answered(status: Int?, answer: JsonObject?): Boolean {
        if (status != null && status in 200..299 && answer != null) return true
        say(if (OutboxPolicy.outcome(status) == Outcome.RETRY) getString(R.string.pick_offline)
            else getString(R.string.pick_failed, Outbox.detail(answer).orEmpty()))
        finish()
        return false
    }

    private fun paintAlbums() {
        loading?.cancel()
        sheet.removeAllViews()
        sheet.addView(title(getString(R.string.pick_title)))
        if (albums.isEmpty()) sheet.addView(line(getString(R.string.pick_no_albums), 15f))
        else sheet.addView(line(getString(R.string.pick_choose_album), 15f))
        for (a in albums) {
            sheet.addView(detail(a.name) { open(a, 0) }.apply { gravity = Gravity.START or Gravity.CENTER_VERTICAL },
                LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(8) })
        }
        sheet.addView(row(quiet(getString(R.string.quick_cancel)) { finish() }),
            LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { gravity = Gravity.END; topMargin = dp(16) })
    }

    private fun open(a: PhotoAlbum, offset: Int) {
        album = a
        waiting(a.name)
        scope.launch {
            val (status, answer) = client.albumPhotos(a.id, offset)
            if (!answered(status, answer)) return@launch
            page = LibraryPhotos.page(answer)
            paintPhotos()
        }
    }

    /** One page of the album as a grid, three across; only this page's pictures are held. */
    private fun paintPhotos() {
        val a = album ?: return
        loading?.cancel()
        sheet.removeAllViews()
        sheet.addView(title(a.name))
        if (page.photos.isEmpty()) sheet.addView(line(getString(R.string.pick_no_photos), 15f))
        val job = SupervisorJob()
        loading = job
        for (three in page.photos.chunked(3)) {
            val cells = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
            for (p in three) cells.addView(cell(p, job), LinearLayout.LayoutParams(0, dp(104), 1f).apply { setMargins(dp(2), dp(2), dp(2), dp(2)) })
            // A short last row keeps its cells the size of the others.
            repeat(3 - three.size) { cells.addView(View(this), LinearLayout.LayoutParams(0, dp(104), 1f).apply { setMargins(dp(2), dp(2), dp(2), dp(2)) }) }
            sheet.addView(cells, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        }
        val turn = mutableListOf<View>()
        if (page.earlier) turn += quiet(getString(R.string.pick_newer)) { open(a, maxOf(0, page.offset - LibraryPhotos.PAGE)) }
        if (page.later) turn += quiet(getString(R.string.pick_older)) { open(a, page.offset + page.photos.size) }
        if (turn.isNotEmpty()) sheet.addView(row(*turn.toTypedArray()), LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { topMargin = dp(8) })
        sheet.addView(row(quiet(getString(R.string.pick_albums)) { paintAlbums() }, quiet(getString(R.string.quick_cancel)) { finish() }),
            LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { gravity = Gravity.END; topMargin = dp(8) })
    }

    /** One photo to choose: a plain tile until its small picture has come. */
    private fun cell(p: LibraryPhoto, job: kotlinx.coroutines.Job) = android.widget.ImageView(this).apply {
        scaleType = android.widget.ImageView.ScaleType.CENTER_CROP
        setBackgroundColor(getColor(R.color.hf_rule))
        contentDescription = if (p.taken.isBlank()) getString(R.string.pick_photo) else getString(R.string.pick_photo_taken, p.taken)
        isClickable = true; isFocusable = true
        spokenAsButton()
        setOnClickListener { photo = p; paintShow() }
        scope.launch(job) {
            val bitmap = gate.withPermit {
                val bytes = client.picture(p.url) ?: return@withPermit null
                kotlinx.coroutines.withContext(Dispatchers.Default) { smallBitmap(bytes, dp(104)) }
            }
            if (bitmap != null) setImageBitmap(bitmap)
        }
    }

    /** The photo chosen, a note, which screen and for how long. */
    private fun paintShow() {
        val p = photo ?: return
        loading?.cancel()
        sheet.removeAllViews()
        sheet.addView(title(getString(R.string.pick_title)))
        val job = SupervisorJob()
        loading = job
        val preview = android.widget.ImageView(this).apply {
            contentDescription = if (p.taken.isBlank()) getString(R.string.pick_photo) else getString(R.string.pick_photo_taken, p.taken)
            scaleType = android.widget.ImageView.ScaleType.CENTER_CROP
            setBackgroundColor(getColor(R.color.hf_rule))
            clipToOutline = true
            outlineProvider = object : android.view.ViewOutlineProvider() {
                override fun getOutline(view: View, outline: android.graphics.Outline) =
                    outline.setRoundRect(0, 0, view.width, view.height, dp(16).toFloat())
            }
        }
        scope.launch(job) {
            val bytes = client.picture(p.url) ?: return@launch
            kotlinx.coroutines.withContext(Dispatchers.Default) { smallBitmap(bytes, dp(160)) }?.let { preview.setImageBitmap(it) }
        }
        sheet.addView(preview, LinearLayout.LayoutParams(MATCH_PARENT, dp(160)))
        val note = EditText(this).apply {
            hint = getString(R.string.share_note_hint); textSize = 16f; setTextColor(ink); setHintTextColor(dim)
            background = getDrawable(R.drawable.hf_field)
            setPadding(dp(16), dp(12), dp(16), dp(12)); minHeight = dp(48)
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
            filters = arrayOf(android.text.InputFilter.LengthFilter(LibraryPhotos.NOTE_MAX))
        }
        sheet.addView(note, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(12) })
        val go = primary(getString(R.string.share_show_button)) {}
        if (choices.screens.isEmpty()) {
            sheet.addView(line(getString(R.string.share_no_screens), 15f))
            go.isEnabled = false
        } else {
            val body = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
            screen = showChooser(body, choices.screens, screen, long, { screen = it }, { long = it })
            sheet.addView(body)
        }
        go.setOnClickListener { show(p, note.text.toString(), go) }
        sheet.addView(row(quiet(getString(R.string.pick_back)) { paintPhotos() }, go),
            LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { gravity = Gravity.END; topMargin = dp(16) })
    }

    private fun show(p: LibraryPhoto, note: String, go: Button) {
        val a = album ?: return
        val to = screen ?: return
        if (busy) return
        busy = true; go.isEnabled = false
        val app = applicationContext
        scope.launch {
            val seconds = if (long) choices.showLong else choices.showShort
            val (status, answer) = client.showPhoto(LibraryPhotos.showBody(p.ref, a.id, to, seconds, note))
            when (OutboxPolicy.outcome(status)) {
                Outcome.SENT -> {
                    val held = LibraryPhotos.held(answer)
                    Toast.makeText(app, if (held.isEmpty()) getString(R.string.share_shown)
                        else getString(R.string.share_held, held.joinToString(", ")), Toast.LENGTH_LONG).show()
                    finish()
                }
                Outcome.DROP -> { busy = false; go.isEnabled = true; say(getString(R.string.pick_failed, Outbox.detail(answer).orEmpty())) }
                // "Now" cannot wait for a connection, and there is nothing to keep for later.
                Outcome.RETRY -> { busy = false; go.isEnabled = true; say(getString(R.string.pick_offline)) }
            }
        }
    }
}

/** The chores widget (#127): their chores today, each ticked from the home screen. */
class ChoresWidget : AppWidgetProvider() {
    override fun onUpdate(ctx: Context, manager: AppWidgetManager, ids: IntArray) {
        Prefs.init(ctx)
        ids.forEach { manager.updateAppWidget(it, views(ctx, it)) }
        // Placed just now: the next poll brings its chores.
        if (Quick.usable(ctx) && Prefs.chores.isEmpty()) PersonalJob.followUp(ctx, soon = true)
    }

    override fun onReceive(ctx: Context, intent: Intent) {
        if (intent.action == TICK) {
            Prefs.init(ctx)
            // A heading, or a pet fed already: its row says so, and a tap does nothing.
            val id = intent.getStringExtra(EXTRA_ID) ?: return
            if (!Quick.usable(ctx)) return
            val name = intent.getStringExtra(EXTRA_NAME).orEmpty()
            when (intent.getStringExtra(EXTRA_KIND)) {
                KIND_CLAIM -> Quick.claim(ctx, id, name)
                KIND_FED -> Quick.feed(ctx, id, name)
                else -> Quick.tick(ctx, id, name, intent.getBooleanExtra(EXTRA_DONE, true))
            }
            return
        }
        super.onReceive(ctx, intent)
    }

    companion object {
        const val TICK = "app.homeframe.tablet.CHORE_TICK"
        const val EXTRA_ID = "chore_id"
        const val EXTRA_DONE = "done"
        const val EXTRA_NAME = "name"
        /** What a row's tap is (#136): a tick (none said), a claim, a pet fed. */
        const val EXTRA_KIND = "kind"
        const val KIND_CLAIM = "claim"
        const val KIND_FED = "fed"

        fun update(ctx: Context) {
            val manager = AppWidgetManager.getInstance(ctx) ?: return
            val ids = manager.getAppWidgetIds(ComponentName(ctx, ChoresWidget::class.java))
            if (ids.isEmpty()) return
            Prefs.init(ctx)
            ids.forEach { manager.updateAppWidget(it, views(ctx, it)) }
            manager.notifyAppWidgetViewDataChanged(ids, R.id.chores_list)
        }

        private fun chores() = runCatching { ChoreItem.parseAll(json.parseToJsonElement(Prefs.chores)) }.getOrDefault(emptyList())
        private fun grabs() = runCatching { GrabItem.parseAll(json.parseToJsonElement(Prefs.grabs)) }.getOrDefault(emptyList())

        /** Their own chores, as shown (claims waiting in the queue included). */
        fun shown(): List<ChoreItem> = ChoresView.mine(chores(), grabs(), Outbox.items())

        /** Every row: theirs, then up for grabs, then the pets (#136). */
        fun rows(): List<ChoresRow> = ChoresRow.of(chores(), grabs(),
            runCatching { PetItem.parseAll(json.parseToJsonElement(Prefs.pets)) }.getOrDefault(emptyList()),
            Outbox.items(), java.time.ZonedDateTime.now())

        private fun views(ctx: Context, widgetId: Int): RemoteViews {
            val v = RemoteViews(ctx.packageName, R.layout.widget_chores)
            val personal = Quick.usable(ctx)
            val items = if (personal) shown() else emptyList()
            val left = ChoresView.left(items)
            v.setTextViewText(R.id.chores_left, if (items.isEmpty()) "" else ctx.resources.getQuantityString(R.plurals.chores_widget_left, left, left))
            v.setTextViewText(R.id.chores_empty, ctx.getString(if (personal) R.string.chores_widget_none else R.string.widget_setup))
            val adapter = Intent(ctx, ChoresWidgetService::class.java)
                .putExtra(AppWidgetManager.EXTRA_APPWIDGET_ID, widgetId)
                .setData(android.net.Uri.parse("homeframe-widget://chores/$widgetId"))
            v.setRemoteAdapter(R.id.chores_list, adapter)
            v.setEmptyView(R.id.chores_list, R.id.chores_empty)
            // Each row fills in its own chore: the template must be mutable for that.
            v.setPendingIntentTemplate(R.id.chores_list, PendingIntent.getBroadcast(ctx, 3,
                Intent(ctx, ChoresWidget::class.java).setAction(TICK),
                PendingIntent.FLAG_MUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
            v.setOnClickPendingIntent(R.id.chores_head, PendingIntent.getActivity(ctx, 4,
                Intent(ctx, if (personal) PersonalActivity::class.java else KioskActivity::class.java),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
            return v
        }
    }
}

/** The chores widget's rows. */
class ChoresWidgetService : RemoteViewsService() {
    override fun onGetViewFactory(intent: Intent): RemoteViewsFactory = Rows(applicationContext)

    private class Rows(private val ctx: Context) : RemoteViewsFactory {
        private var items: List<ChoresRow> = emptyList()

        override fun onCreate() { Prefs.init(ctx) }
        override fun onDataSetChanged() { Prefs.init(ctx); items = if (Quick.usable(ctx)) ChoresWidget.rows() else emptyList() }
        override fun onDestroy() {}
        override fun getCount() = items.size
        override fun getLoadingView(): RemoteViews? = null
        override fun getViewTypeCount() = 2
        override fun getItemId(position: Int) = when (val r = items.getOrNull(position)) {
            is ChoresRow.Mine -> "c:${r.chore.id}"
            is ChoresRow.Head -> "h:${r.section}"
            is ChoresRow.Grab -> "g:${r.grab.id}"
            is ChoresRow.Pet -> "p:${r.pet.id}"
            null -> "$position"
        }.hashCode().toLong()
        override fun hasStableIds() = true

        private fun points(n: Int) = if (n > 0) ctx.resources.getQuantityString(R.plurals.chores_widget_points, n, n) else ""

        private fun clock(at: String): String {
            val t = PetMeal.local(at, java.time.ZonedDateTime.now()) ?: return ""
            return android.text.format.DateFormat.getTimeFormat(ctx).format(java.util.Date.from(t.toInstant()))
        }

        private fun mealClock(hhmm: String): String {
            val (h, m) = hhmm.split(":").map { it.toIntOrNull() ?: 0 }
            val t = java.time.LocalDate.now().atTime(h, m).atZone(java.time.ZoneId.systemDefault())
            return android.text.format.DateFormat.getTimeFormat(ctx).format(java.util.Date.from(t.toInstant()))
        }

        /** "Fed 7:12 · Sam", "Next meal 6:00 PM", "Not fed yet". */
        private fun fedWords(meal: PetMeal): String = when {
            meal.fed && meal.last != null -> meal.last.byName?.let { ctx.getString(R.string.chores_widget_pet_fed_by, clock(meal.last.at), it) }
                ?: ctx.getString(R.string.chores_widget_pet_fed, clock(meal.last.at))
            meal.waiting && meal.next != null -> ctx.getString(R.string.chores_widget_pet_next, mealClock(meal.next))
            else -> ctx.getString(R.string.chores_widget_pet_not_fed)
        }

        override fun getViewAt(position: Int): RemoteViews {
            val row = items.getOrNull(position) ?: return RemoteViews(ctx.packageName, R.layout.widget_chore_row)
            if (row is ChoresRow.Head) {
                return RemoteViews(ctx.packageName, R.layout.widget_chores_section).apply {
                    setTextViewText(R.id.chores_section, ctx.getString(
                        if (row.section == ChoresRow.Section.GRABS) R.string.chores_widget_grabs else R.string.chores_widget_pets))
                }
            }
            val v = RemoteViews(ctx.packageName, R.layout.widget_chore_row)
            val tap = Intent()
            when (row) {
                is ChoresRow.Mine -> {
                    val c = row.chore
                    v.setTextViewText(R.id.chore_name, c.name)
                    v.setTextColor(R.id.chore_name, ctx.getColor(if (c.done) R.color.hf_dim else R.color.hf_ink))
                    v.setImageViewResource(R.id.chore_check, if (c.done) R.drawable.ic_check_on else R.drawable.ic_check_off)
                    v.setTextViewText(R.id.chore_points, points(c.points))
                    v.setContentDescription(R.id.chore_row, ctx.getString(if (c.done) R.string.chores_widget_row_done else R.string.chores_widget_row_todo, c.name))
                    tap.putExtra(ChoresWidget.EXTRA_ID, c.id).putExtra(ChoresWidget.EXTRA_NAME, c.name).putExtra(ChoresWidget.EXTRA_DONE, !c.done)
                }
                is ChoresRow.Grab -> {
                    val g = row.grab
                    v.setTextViewText(R.id.chore_name, g.name)
                    v.setTextColor(R.id.chore_name, ctx.getColor(R.color.hf_ink))
                    v.setImageViewResource(R.id.chore_check, R.drawable.ic_check_off)
                    v.setTextViewText(R.id.chore_points, points(g.points))
                    v.setContentDescription(R.id.chore_row, g.fromName?.let { ctx.getString(R.string.chores_widget_grab_row_from, g.name, it) }
                        ?: ctx.getString(R.string.chores_widget_grab_row, g.name))
                    tap.putExtra(ChoresWidget.EXTRA_ID, g.id).putExtra(ChoresWidget.EXTRA_NAME, g.name)
                        .putExtra(ChoresWidget.EXTRA_KIND, ChoresWidget.KIND_CLAIM)
                }
                is ChoresRow.Pet -> {
                    val words = fedWords(row.meal)
                    v.setTextViewText(R.id.chore_name, row.pet.name)
                    v.setTextColor(R.id.chore_name, ctx.getColor(R.color.hf_ink))
                    v.setImageViewResource(R.id.chore_check, if (row.meal.fed) R.drawable.ic_check_on else R.drawable.ic_check_off)
                    v.setTextViewText(R.id.chore_points, words)
                    v.setContentDescription(R.id.chore_row, ctx.getString(
                        if (row.meal.fed) R.string.chores_widget_pet_row_done else R.string.chores_widget_pet_row_todo, row.pet.name, words))
                    // Fed for this meal: the row says when and by whom, and a tap does nothing
                    // (feeding twice, or taking it back, is the board's: it asks first).
                    if (!row.meal.fed) tap.putExtra(ChoresWidget.EXTRA_ID, row.pet.id).putExtra(ChoresWidget.EXTRA_NAME, row.pet.name)
                        .putExtra(ChoresWidget.EXTRA_KIND, ChoresWidget.KIND_FED)
                }
                is ChoresRow.Head -> Unit
            }
            v.setOnClickFillInIntent(R.id.chore_row, tap)
            return v
        }
    }
}

/** The household widget (#127): who's home, anything open, their next event. */
class HouseholdWidget : AppWidgetProvider() {
    override fun onUpdate(ctx: Context, manager: AppWidgetManager, ids: IntArray) {
        Prefs.init(ctx)
        ids.forEach { manager.updateAppWidget(it, views(ctx)) }
        if (Quick.usable(ctx) && Prefs.household.isEmpty()) PersonalJob.followUp(ctx, soon = true)
    }

    companion object {
        fun update(ctx: Context) {
            val manager = AppWidgetManager.getInstance(ctx) ?: return
            val ids = manager.getAppWidgetIds(ComponentName(ctx, HouseholdWidget::class.java))
            if (ids.isEmpty()) return
            Prefs.init(ctx)
            ids.forEach { manager.updateAppWidget(it, views(ctx)) }
        }

        private fun views(ctx: Context): RemoteViews {
            val v = RemoteViews(ctx.packageName, R.layout.widget_household)
            val personal = Quick.usable(ctx)
            val house = if (personal) Prefs.household.takeIf { it.isNotEmpty() }
                ?.let { runCatching { Household.from(json.parseToJsonElement(it).jsonObject) }.getOrNull() } else null
            val event = if (personal) Prefs.nextEvent.takeIf { it.isNotEmpty() }
                ?.let { runCatching { NextEvent.from(json.parseToJsonElement(it).jsonObject) }.getOrNull() } else null
            v.setTextViewText(R.id.household_home, when {
                !personal -> ctx.getString(R.string.widget_setup)
                house == null -> ctx.getString(R.string.widget_setup)
                house.home.isEmpty() -> ctx.getString(R.string.household_nobody)
                else -> ctx.getString(R.string.household_home, house.home.joinToString(", "))
            })
            val open = house?.open
            v.setViewVisibility(R.id.household_open, if (open == null) View.GONE else View.VISIBLE)
            if (open != null) v.setTextViewText(R.id.household_open, when {
                house.openCount == 0 -> ctx.getString(R.string.household_all_closed)
                house.openCount > open.size -> ctx.resources.getQuantityString(R.plurals.household_open_more,
                    house.openCount - open.size, open.joinToString(", "), house.openCount - open.size)
                else -> ctx.getString(R.string.household_open, open.joinToString(", "))
            })
            v.setTextColor(R.id.household_open, ctx.getColor(if ((house?.openCount ?: 0) > 0) R.color.hf_accent else R.color.hf_dim))
            v.setViewVisibility(R.id.household_next, if (personal && house != null) View.VISIBLE else View.GONE)
            // A widget cannot scroll: at a large text size its caption gives way to the lines that say something.
            v.setViewVisibility(R.id.household_title, if (LargeText.large(ctx.resources.configuration.fontScale)) View.GONE else View.VISIBLE)
            v.setTextViewText(R.id.household_next, if (event != null)
                ctx.getString(R.string.household_next, listOf(event.title, event.line()).filter { it.isNotBlank() }.joinToString(" · "))
                else ctx.getString(R.string.household_no_event))
            v.setOnClickPendingIntent(R.id.household_root, PendingIntent.getActivity(ctx, 5,
                Intent(ctx, if (personal) PersonalActivity::class.java else KioskActivity::class.java),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
            return v
        }
    }
}

/**
 * Play a shared YouTube link (a video, a playlist, YouTube Music's) on a screen or the
 * speakers: the server's "Send to a screen" page (`/send`, backend api/send.py) in a sheet,
 * opened with the app's token, so the screens, the rooms, the music that is playing and
 * every refusal (a Kid's hours, a guest's "queue only") are the server's, as in a phone's
 * browser. Its own links open in the phone's browser.
 */
class SendActivity : SheetActivity() {
    companion object { const val TEXT = "text" }

    private var web: android.webkit.WebView? = null

    @android.annotation.SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Prefs.init(this)
        if (!Quick.usable(this)) { say(getString(R.string.quick_not_personal)); finish(); return }
        val text = intent.getStringExtra(TEXT).orEmpty()
        makeSheet()
        // The page says its own title ("Send to a screen"): the sheet adds none.
        val w = android.webkit.WebView(this)
        w.contentDescription = getString(R.string.send_title)
        w.settings.apply { javaScriptEnabled = true; domStorageEnabled = true }
        w.setBackgroundColor(getColor(R.color.hf_card))
        w.webViewClient = object : android.webkit.WebViewClient() {
            override fun shouldOverrideUrlLoading(view: android.webkit.WebView, request: android.webkit.WebResourceRequest): Boolean {
                if (LinkPolicy.staysInApp(request.url.toString(), Personal.servers(), request.isRedirect)) return false
                runCatching { startActivity(Intent(Intent.ACTION_VIEW, request.url)) }
                return true
            }
        }
        val tall = (resources.displayMetrics.heightPixels * 0.7).toInt()
        sheet.addView(w, LinearLayout.LayoutParams(MATCH_PARENT, tall))
        sheet.addView(row(quiet(getString(R.string.quick_cancel)) { finish() }),
            LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { gravity = Gravity.END; topMargin = dp(12) })
        web = w
        w.loadUrl(Urls.kiosk(Personal.currentUrl(), YouTubeShare.sendPath(text), Prefs.panelToken))
    }

    override fun onDestroy() { web?.destroy(); web = null; super.onDestroy() }
}
