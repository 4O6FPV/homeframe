package app.homeframe.tablet

import android.app.AlertDialog
import android.content.res.ColorStateList
import android.os.Bundle
import android.text.InputFilter
import android.text.InputType
import android.view.Gravity
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.RadioGroup
import android.widget.Toast
import kotlinx.coroutines.launch

/**
 * Send a message from the phone (#127, docs/TABLET-APP.md "Messages from your phone"):
 * to someone in the household or a room, where they are, on their phone or both, and
 * on the screens chosen, if any. Through the offline queue like Quick add, so with no
 * connection it is sent when there is one, once.
 *
 * What the person may do is the server's answer ([MessageChoices], backend
 * panels/quick.py `_message_choices`), kept from the last time the app was online:
 * a Kid's phone messages people, not rooms, and does not choose screens; a Guest's
 * sends nothing. The server checks again when it arrives.
 */
class MessageActivity : SheetActivity() {
    private var choices = QuickChoices()
    private var draft = MessageDraft()
    private lateinit var field: EditText
    private lateinit var options: LinearLayout
    private lateinit var send: Button
    private var busy = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Prefs.init(this)
        if (!Quick.usable(this)) { say(getString(R.string.message_not_personal)); finish(); return }
        choices = Quick.choices()
        draft = MessageDraft(text = intent.getStringExtra(Quick.EXTRA_TEXT).orEmpty(), to = lastTo())
        makeSheet()
        build()
        scope.launch {
            val fresh = Quick.refreshChoices(this@MessageActivity) ?: return@launch
            if (busy) return@launch
            choices = fresh
            val typed = if (::field.isInitialized) field.text.toString() else draft.text
            draft = draft.copy(text = typed, to = draft.to?.takeIf { known(it) } ?: lastTo()).tidy(fresh.message)
            build()
        }
    }

    /** The person or room last messaged, while it is still offered. */
    private fun lastTo(): MessageTo? {
        val id = Prefs.messageTo.ifEmpty { null } ?: return null
        val m = choices.message
        m.people.firstOrNull { it.id == id }?.let { return MessageTo(it.id, it.name, room = false) }
        m.rooms.firstOrNull { it.id == id && m.toRooms }?.let { return MessageTo(it.id, it.name, room = true) }
        return null
    }

    private fun known(to: MessageTo): Boolean =
        if (to.room) choices.message.toRooms && choices.message.rooms.any { it.id == to.id }
        else choices.message.people.any { it.id == to.id }

    private fun build() {
        sheet.removeAllViews()
        sheet.addView(title(getString(R.string.message_title)))
        val m = choices.message
        if (Quick.choicesKnown() && !m.send) {
            sheet.addView(line(getString(R.string.message_not_allowed), 16f, ink))
            sheet.addView(row(quiet(getString(R.string.quick_cancel)) { finish() }),
                LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { gravity = Gravity.END; topMargin = dp(16) })
            return
        }
        if (m.people.isEmpty() && m.rooms.isEmpty()) {
            // Never online since pairing (or nobody in the household yet): say how to get there.
            sheet.addView(line(getString(if (Quick.choicesKnown()) R.string.message_nobody else R.string.message_no_choices), 16f, ink))
            sheet.addView(row(quiet(getString(R.string.quick_cancel)) { finish() }),
                LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { gravity = Gravity.END; topMargin = dp(16) })
            return
        }

        sheet.addView(line(getString(R.string.message_to), 14f))
        val who = RadioGroup(this).apply { orientation = RadioGroup.HORIZONTAL; contentDescription = getString(R.string.message_to) }
        fun target(to: MessageTo, label: String) {
            val c = chip(label, if (to.room) R.drawable.ic_room else null)
            who.addView(c, RadioGroup.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { marginEnd = dp(8) })
            if (draft.to == to) c.isChecked = true
            c.setOnCheckedChangeListener { _, on ->
                if (on && draft.to != to) { draft = draft.copy(to = to).tidy(m); paintOptions() }
            }
        }
        for (p in m.people) target(MessageTo(p.id, p.name, room = false), if (p.me) getString(R.string.message_me, p.name) else p.name)
        if (m.toRooms) for (r in m.rooms) target(MessageTo(r.id, r.name, room = true), r.name)
        sheet.addView(chips(who))

        field = EditText(this).apply {
            hint = getString(R.string.message_hint); textSize = 18f; setTextColor(ink); setHintTextColor(dim)
            background = getDrawable(R.drawable.hf_field)
            setPadding(dp(16), dp(12), dp(16), dp(12))
            minHeight = dp(56)
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_CAP_SENTENCES or
                InputType.TYPE_TEXT_FLAG_AUTO_CORRECT or InputType.TYPE_TEXT_FLAG_MULTI_LINE
            maxLines = 4
            filters = arrayOf(InputFilter.LengthFilter(300))
            setText(draft.text); setSelection(draft.text.length)
        }
        sheet.addView(field, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(12) })

        options = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        sheet.addView(options)

        send = primary(getString(R.string.message_send)) { submit() }
        sheet.addView(row(quiet(getString(R.string.quick_cancel)) { finish() }, send),
            LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { gravity = Gravity.END; topMargin = dp(16) })
        paintOptions()
        field.requestFocus()
    }

    /** Where (for a person), the screens (when it may choose them) and Urgent. */
    private fun paintOptions() {
        options.removeAllViews()
        val m = choices.message
        val to = draft.to
        if (to != null && !to.room) {
            val person = m.people.firstOrNull { it.id == to.id }
            val noPhone = person?.phone == false
            val group = RadioGroup(this).apply { orientation = RadioGroup.HORIZONTAL; contentDescription = getString(R.string.message_where) }
            for (w in MessageWhere.entries) {
                val c = chip(getString(when (w) {
                    MessageWhere.AUTO -> R.string.message_where_auto
                    MessageWhere.PHONE -> R.string.message_where_phone
                    MessageWhere.BOTH -> R.string.message_where_both
                }))
                c.isEnabled = !(noPhone && w == MessageWhere.PHONE)
                group.addView(c, RadioGroup.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { marginEnd = dp(8) })
                if (draft.where == w) c.isChecked = true
                c.setOnCheckedChangeListener { _, on -> if (on && draft.where != w) { draft = draft.copy(where = w).tidy(m); paintOptions() } }
            }
            options.addView(line(getString(R.string.message_where), 14f), LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(12) })
            options.addView(chips(group))
            if (noPhone) options.addView(line(getString(R.string.message_no_phone, to.name), 13f))
        }
        val offered = m.screensFor(to)
        if (offered.isNotEmpty() && draft.where != MessageWhere.PHONE) {
            val picked = offered.filter { it.id in draft.screens }
            val words = if (picked.isEmpty()) getString(R.string.message_screens_usual) else picked.joinToString(", ") { it.name }
            options.addView(line(getString(R.string.message_screens), 14f), LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(12) })
            options.addView(detail(words) { pickScreens(offered) }.apply {
                contentDescription = getString(R.string.message_change_screens, words)
                maxLines = 2; ellipsize = android.text.TextUtils.TruncateAt.END
            }, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT))
        }
        options.addView(CheckBox(this).apply {
            text = getString(R.string.message_urgent); textSize = 15f; setTextColor(ink)
            buttonTintList = ColorStateList.valueOf(getColor(R.color.hf_accent))
            minHeight = dp(48)
            isChecked = draft.urgent
            setOnCheckedChangeListener { _, on -> draft = draft.copy(urgent = on) }
        }, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { topMargin = dp(8) })
    }

    private fun pickScreens(offered: List<MessageScreen>) {
        val checked = BooleanArray(offered.size) { offered[it].id in draft.screens }
        val labels = offered.map { if (it.online) it.label else getString(R.string.message_screen_closed, it.label) }.toTypedArray()
        AlertDialog.Builder(this).setTitle(R.string.message_screens_choose)
            .setMultiChoiceItems(labels, checked) { _, i, on -> checked[i] = on }
            .setPositiveButton(R.string.message_screens_done) { _, _ ->
                draft = draft.copy(screens = offered.filterIndexed { i, _ -> checked[i] }.map { it.id }).tidy(choices.message)
                paintOptions()
            }
            .setNeutralButton(R.string.message_screens_usual) { _, _ -> draft = draft.copy(screens = emptyList()); paintOptions() }
            .setNegativeButton(R.string.quick_cancel, null).show()
    }

    private fun submit() {
        if (busy) return
        draft = draft.copy(text = field.text.toString()).tidy(choices.message)
        val to = draft.to
        if (to == null) { say(getString(R.string.message_pick_to)); return }
        if (draft.text.isBlank()) { field.error = getString(R.string.quick_empty); return }
        busy = true
        send.isEnabled = false
        Prefs.messageTo = to.id
        val item = Pending(Outbox.newId(), "message", draft.text.trim().take(60), draft.body(), System.currentTimeMillis())
        val app = applicationContext
        scope.launch {
            val (outcome, said) = Outbox.submit(app, item)
            when (outcome) {
                Outcome.SENT -> Toast.makeText(app, getString(R.string.message_sent, to.name), Toast.LENGTH_SHORT).show()
                Outcome.RETRY -> Toast.makeText(app, R.string.message_queued, Toast.LENGTH_LONG).show()
                Outcome.DROP -> {
                    busy = false; send.isEnabled = true
                    field.error = getString(R.string.message_failed, said.orEmpty())
                    return@launch
                }
            }
            finish()
        }
    }

    companion object {
        /** The launcher shortcut's and the pinned shortcut's action. */
        const val ACTION = "app.homeframe.tablet.SEND_MESSAGE"
    }
}
