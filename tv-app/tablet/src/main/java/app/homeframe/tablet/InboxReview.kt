package app.homeframe.tablet

import android.app.AlertDialog
import android.app.DatePickerDialog
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.TimePickerDialog
import android.content.Context
import android.content.Intent
import android.graphics.Typeface
import android.os.Bundle
import android.text.InputType
import android.view.Gravity
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.EditText
import android.widget.LinearLayout
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.time.LocalDate
import java.util.Locale

/**
 * The household inbox on the phone (#52, docs/TABLET-APP.md "Household inbox";
 * InboxLogic.kt has the pure parts).
 *
 * When the server has read something shared into the inbox, the poll says so
 * ("3 things from the school flyer", backend api/inbox_phone.py `waiting`) and the
 * phone notifies once per item (again only when reading it again proposes more). The
 * tap opens [InboxActivity]: each proposal with how sure the reader was and the words
 * it came from, to approve, edit or reject. Nothing is added until someone approves;
 * the server decides who may (a Kid's phone approves a list item, never an event).
 */
object InboxNotify {
    const val CHANNEL = "inbox"

    /** What the poll brought: notify what is new. */
    fun fromPoll(ctx: Context, answer: JsonObject) {
        val waiting = InboxWaiting.parseAll(answer["inbox"])
        val known = Prefs.inboxNotified
        val fresh = InboxNotifyPolicy.fresh(waiting, known)
        if (fresh.isNotEmpty()) {
            if (!Personal.mayNotify(ctx)) return // kept for when notifications are allowed
            val nm = ctx.getSystemService(NotificationManager::class.java) ?: return
            nm.createNotificationChannel(NotificationChannel(CHANNEL, ctx.getString(R.string.inbox_channel), NotificationManager.IMPORTANCE_DEFAULT)
                .apply { description = ctx.getString(R.string.inbox_channel_description) })
            for (w in fresh) {
                val open = PendingIntent.getActivity(ctx, ("inbox" + w.id).hashCode(),
                    Intent(ctx, InboxActivity::class.java).putExtra(InboxActivity.EXTRA_ITEM, w.id).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                    PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
                nm.notify(("inbox" + w.id).hashCode(), Notification.Builder(ctx, CHANNEL)
                    .setSmallIcon(R.drawable.ic_notification)
                    .setContentTitle(w.headline.ifBlank { ctx.getString(R.string.inbox_title) })
                    .setContentText(ctx.getString(R.string.inbox_notify_text))
                    .setContentIntent(open)
                    .setAutoCancel(true)
                    .build())
            }
        }
        Prefs.inboxNotified = InboxNotifyPolicy.remembered(waiting, known)
    }
}

/** The inbox's proposals, to approve, edit or reject one by one. */
class InboxActivity : SheetActivity() {
    private var entries: List<InboxEntry> = emptyList()
    private var busy = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Prefs.init(this)
        if (!Quick.usable(this)) { say(getString(R.string.quick_not_personal)); finish(); return }
        makeSheet()
        sheet.addView(title(getString(R.string.inbox_title)))
        sheet.addView(line(getString(R.string.inbox_loading), 16f, ink))
        load()
    }

    private fun load() = scope.launch {
        val answer = Personal.client().inbox()
        if (answer == null) {
            say(getString(R.string.inbox_offline)); finish(); return@launch
        }
        val wanted = intent.getStringExtra(EXTRA_ITEM)
        entries = InboxEntry.parseAll(answer).sortedBy { if (it.id == wanted) 0 else 1 }
        build()
    }

    private fun build() {
        sheet.removeAllViews()
        sheet.addView(title(getString(R.string.inbox_title)))
        val open = entries.filter { e -> e.proposals.any { it.waiting } }
        if (open.isEmpty()) {
            sheet.addView(line(getString(R.string.inbox_nothing), 16f, ink))
        }
        for (entry in open) {
            val name = entry.title.ifBlank { entry.note }.ifBlank { getString(R.string.inbox_shared) }
            sheet.addView(line(if (entry.byName.isNotBlank()) getString(R.string.inbox_from, name, entry.byName) else name, 17f, ink).apply {
                typeface = Typeface.DEFAULT_BOLD; setPadding(0, dp(12), 0, dp(4)); isAccessibilityHeading = true
            })
            for (p in entry.proposals.filter { it.waiting }) sheet.addView(card(entry, p))
        }
        sheet.addView(row(quiet(getString(R.string.inbox_close)) { finish() }),
            LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { gravity = Gravity.END; topMargin = dp(12) })
    }

    private fun card(entry: InboxEntry, p: InboxProposal) = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        setPadding(0, dp(8), 0, dp(12))
        val kind = getString(when (p.kind) { "todo" -> R.string.inbox_kind_todo; "meal" -> R.string.inbox_kind_meal; else -> R.string.inbox_kind_event })
        addView(line("$kind · ${InboxWords.sureness(p.confidence)}", 13f))
        addView(line(p.title, 17f, ink).apply { typeface = Typeface.DEFAULT_BOLD })
        val details = listOf(InboxWords.whenText(p), p.location, p.repeat).filter { it.isNotBlank() }.joinToString(" · ")
        if (details.isNotBlank()) addView(line(details, 15f, ink))
        if (p.who.isNotEmpty()) addView(line(getString(R.string.inbox_for, p.who.joinToString(", "))))
        if (p.source.isNotBlank()) addView(line("“${p.source}”").apply { setTypeface(typeface, Typeface.ITALIC) })
        p.warnings.forEach { addView(line(it)) }
        if (p.error.isNotBlank()) addView(line(p.error, 14f, getColor(R.color.hf_accent)))
        if (p.may) {
            addView(row(
                primary(getString(R.string.inbox_approve)) { decide(entry, p, "approve", null) },
                quiet(getString(R.string.inbox_edit)) { edit(entry, p) },
                quiet(getString(R.string.inbox_reject)) { decide(entry, p, "reject", null) },
            ).apply { setPadding(0, dp(8), 0, 0) })
        } else {
            addView(line(getString(R.string.inbox_ask_adult), 14f, ink))
            addView(row(quiet(getString(R.string.inbox_reject)) { decide(entry, p, "reject", null) }))
        }
    }

    private fun edit(entry: InboxEntry, p: InboxProposal) {
        var day: LocalDate? = InboxWords.dayOf(p)
        var time: String? = null
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(20), dp(8), dp(20), 0) }
        val field = EditText(this).apply {
            setText(p.title); inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES
            // Its name for a screen reader, and for anyone who cleared it.
            hint = getString(R.string.inbox_edit_name)
            setSelection(p.title.length)
        }
        box.addView(field, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        val pickDay = detail(day?.toString() ?: getString(R.string.inbox_pick_day)) {}
        pickDay.setOnClickListener {
            val d = day ?: LocalDate.now()
            DatePickerDialog(this, { _, y, m, dd -> day = LocalDate.of(y, m + 1, dd); pickDay.text = day.toString() },
                d.year, d.monthValue - 1, d.dayOfMonth).show()
        }
        box.addView(pickDay)
        if (p.kind == "event" && !p.allDay) {
            val was = p.start.drop(11).take(5)
            val pickTime = detail(was.ifBlank { getString(R.string.inbox_pick_time) }) {}
            pickTime.setOnClickListener {
                val (h, m) = (time ?: was).split(":").map { it.toIntOrNull() ?: 0 }.let { (it.getOrElse(0) { 9 }) to (it.getOrElse(1) { 0 }) }
                TimePickerDialog(this, { _, hh, mm -> time = String.format(Locale.US, "%02d:%02d", hh, mm); pickTime.text = time }, h, m,
                    android.text.format.DateFormat.is24HourFormat(this)).show()
            }
            box.addView(pickTime)
        }
        AlertDialog.Builder(this)
            .setTitle(R.string.inbox_edit_title)
            .setView(box)
            .setPositiveButton(R.string.inbox_approve) { _, _ ->
                if (field.text.isNotBlank()) decide(entry, p, "approve", InboxWords.edits(p, field.text.toString(), day, time))
            }
            .setNegativeButton(R.string.quick_cancel, null)
            .show()
    }

    private fun decide(entry: InboxEntry, p: InboxProposal, action: String, edits: JsonObject?) {
        if (busy) return
        busy = true
        scope.launch {
            val body = buildJsonObject { put("action", action); edits?.let { put("edits", it) } }
            val (code, answer) = Personal.client().decide(entry.id, p.id, body)
            busy = false
            when {
                code == null -> say(getString(R.string.inbox_offline))
                code !in 200..299 -> say(Outbox.detail(answer) ?: getString(R.string.inbox_failed))
                else -> say(getString(if (action == "approve") R.string.inbox_added else R.string.inbox_rejected, p.title))
            }
            load()
        }
    }

    companion object {
        const val EXTRA_ITEM = "item"
    }
}
