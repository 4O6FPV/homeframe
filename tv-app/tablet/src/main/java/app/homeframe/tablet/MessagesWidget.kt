package app.homeframe.tablet

import android.annotation.SuppressLint
import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.Typeface
import android.graphics.drawable.Icon
import android.os.Build
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService
import android.text.SpannableString
import android.text.Spanned
import android.text.style.StyleSpan
import android.view.View
import android.widget.RemoteViews

/**
 * The messages widget (#241): the person's latest messages from the last week, newest
 * first, wherever they went (a screen, this phone, both). Brought by the poll only while
 * it is placed (`widgets=messages`, backend panels/personal.py `recent_messages`). A tap
 * on one not seen yet opens the board and marks it seen everywhere, as its notification
 * does; any other tap opens the app.
 */
class MessagesWidget : AppWidgetProvider() {
    override fun onUpdate(ctx: Context, manager: AppWidgetManager, ids: IntArray) {
        Prefs.init(ctx)
        ids.forEach { manager.updateAppWidget(it, views(ctx)) }
        // Placed just now: the next poll brings its messages.
        if (Quick.usable(ctx) && Prefs.recentMessages.isEmpty()) PersonalJob.followUp(ctx, soon = true)
    }

    companion object {
        private val ROWS = listOf(
            Triple(R.id.msg_row1, R.id.msg_text1, R.id.msg_meta1),
            Triple(R.id.msg_row2, R.id.msg_text2, R.id.msg_meta2),
            Triple(R.id.msg_row3, R.id.msg_text3, R.id.msg_meta3),
        )

        fun update(ctx: Context) {
            val manager = AppWidgetManager.getInstance(ctx) ?: return
            val ids = manager.getAppWidgetIds(ComponentName(ctx, MessagesWidget::class.java))
            if (ids.isEmpty()) return
            Prefs.init(ctx)
            ids.forEach { manager.updateAppWidget(it, views(ctx)) }
        }

        fun shown(): List<RecentMessage> = Prefs.recentMessages.takeIf { it.isNotEmpty() }
            ?.let { runCatching { RecentMessage.parseAll(json.parseToJsonElement(it)) }.getOrNull() }
            .orEmpty().take(RecentMessage.SHOWN)

        private fun views(ctx: Context): RemoteViews {
            val v = RemoteViews(ctx.packageName, R.layout.widget_messages)
            val personal = Quick.usable(ctx)
            val items = if (personal) shown() else emptyList()
            v.setViewVisibility(R.id.messages_empty, if (items.isEmpty()) View.VISIBLE else View.GONE)
            v.setTextViewText(R.id.messages_empty, ctx.getString(when {
                !personal -> R.string.widget_setup
                Prefs.recentMessages.isEmpty() -> R.string.messages_widget_waiting
                else -> R.string.messages_widget_none
            }))
            // A widget cannot scroll: at a large text size the caption gives way, and one
            // message is shown.
            val large = LargeText.large(ctx.resources.configuration.fontScale)
            v.setViewVisibility(R.id.messages_title, if (large) View.GONE else View.VISIBLE)
            val now = System.currentTimeMillis()
            val open = Intent(ctx, if (personal) PersonalActivity::class.java else KioskActivity::class.java)
            ROWS.forEachIndexed { i, (row, text, meta) ->
                val m = items.getOrNull(i)?.takeIf { !large || i == 0 }
                v.setViewVisibility(row, if (m == null) View.GONE else View.VISIBLE)
                if (m == null) return@forEachIndexed
                // Not seen yet: bold, as an unread one is in any messages app.
                v.setTextViewText(text, if (m.live) SpannableString(m.text).apply {
                    setSpan(StyleSpan(Typeface.BOLD), 0, length, Spanned.SPAN_EXCLUSIVE_EXCLUSIVE)
                } else m.text)
                val from = if (m.from.isNotBlank()) ctx.getString(R.string.personal_message_from, m.from) else ""
                val said = listOf(from, m.time(now), if (m.urgent) ctx.getString(R.string.messages_widget_urgent) else "")
                    .filter { it.isNotBlank() }.joinToString(" · ")
                v.setTextViewText(meta, said)
                v.setContentDescription(row, ctx.getString(
                    if (m.live) R.string.messages_widget_row_new else R.string.messages_widget_row_seen, m.text, said))
                v.setOnClickPendingIntent(row, PendingIntent.getActivity(ctx, 20 + i,
                    if (m.live) Personal.openMessage(ctx, m.id) else open,
                    PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
            }
            v.setOnClickPendingIntent(R.id.messages_root, PendingIntent.getActivity(ctx, 19, open,
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
            return v
        }
    }
}

/**
 * The Quick add tile (#241): one tap from the notification shade opens Quick add (an
 * event, a task, a list item, a meal, or a message) over whatever is in front, as the
 * board's + does. Beside the Goodnight tile, which runs a scene.
 */
class QuickAddTile : TileService() {
    override fun onStartListening() {
        super.onStartListening()
        val tile = qsTile ?: return
        val usable = Quick.usable(this)
        tile.label = getString(R.string.quick_tile_label)
        tile.icon = Icon.createWithResource(this, R.drawable.ic_tile_quick)
        tile.state = if (usable) Tile.STATE_INACTIVE else Tile.STATE_UNAVAILABLE
        if (Build.VERSION.SDK_INT >= 29) tile.subtitle = if (usable) null else getString(R.string.tile_personal_only)
        tile.updateTile()
    }

    @SuppressLint("StartActivityAndCollapseDeprecated")
    override fun onClick() {
        super.onClick()
        if (!Quick.usable(this)) return
        val intent = Intent(this, QuickAddActivity::class.java).setAction("app.homeframe.tablet.QUICK_ADD")
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        // A locked phone asks to unlock first: Quick add writes to the house.
        unlockAndRun {
            if (Build.VERSION.SDK_INT >= 34) {
                startActivityAndCollapse(PendingIntent.getActivity(this, 6, intent, PendingIntent.FLAG_IMMUTABLE))
            } else {
                @Suppress("DEPRECATION") startActivityAndCollapse(intent)
            }
        }
    }
}
