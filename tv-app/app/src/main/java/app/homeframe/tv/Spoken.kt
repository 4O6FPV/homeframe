package app.homeframe.tv

import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.ProgressBarRangeInfo
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.onClick
import androidx.compose.ui.semantics.onLongClick
import androidx.compose.ui.semantics.progressBarRangeInfo
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.setProgress
import androidx.compose.ui.semantics.stateDescription

/**
 * What a screen reader (TalkBack) says for the app's controls (#133).
 *
 * The buttons are drawn for a room: many carry a glyph, not a word ("⏮", "+", "⌫"), or a
 * glyph before their words ("▶  Play"). Read aloud, a glyph is silence or its Unicode name.
 * [Spoken] finds the word for each, and the modifiers below put it, the control's role and
 * its state where TalkBack looks. On a TV the D-pad moves TalkBack's cursor with the
 * highlight, so what must be right is what each highlighted thing says: its name, that it
 * is a button, a tab or a level, and whether it is on.
 */
enum class Glyph { PREVIOUS, NEXT, PLAY, PAUSE, VOLUME_UP, VOLUME_DOWN, SHUFFLE, DELETE }

object Spoken {
    /** The control a glyph-only label stands for; null for a label of words. */
    fun glyph(label: String): Glyph? = when (label.trim()) {
        "⏮" -> Glyph.PREVIOUS
        "⏭" -> Glyph.NEXT
        "▶" -> Glyph.PLAY
        "⏸", "❚❚" -> Glyph.PAUSE
        "+" -> Glyph.VOLUME_UP
        "−", "-" -> Glyph.VOLUME_DOWN
        "⤮" -> Glyph.SHUFFLE
        "⌫" -> Glyph.DELETE
        else -> null
    }

    /**
     * The words of a label that leads with a glyph ("▶  Play" is "Play", "🎤  Ask the speaker"
     * is "Ask the speaker"); null when the label is already only words, or has none.
     */
    fun words(label: String): String? {
        val at = label.indexOfFirst { it.isLetterOrDigit() }
        if (at <= 0) return null
        val lead = label.substring(0, at)
        val glyphs = lead.all { it.isWhitespace() || it.isSurrogate() || it == '️' ||
            it.category == CharCategory.OTHER_SYMBOL || it.category == CharCategory.MATH_SYMBOL }
        return if (glyphs && lead.any { !it.isWhitespace() }) label.substring(at) else null
    }
}

private fun Glyph.res(): Int = when (this) {
    Glyph.PREVIOUS -> R.string.a11y_previous
    Glyph.NEXT -> R.string.a11y_next
    Glyph.PLAY -> R.string.a11y_play
    Glyph.PAUSE -> R.string.a11y_pause
    Glyph.VOLUME_UP -> R.string.a11y_volume_up
    Glyph.VOLUME_DOWN -> R.string.a11y_volume_down
    Glyph.SHUFFLE -> R.string.a11y_shuffle
    Glyph.DELETE -> R.string.a11y_delete
}

/** What to say for a button drawn as [label]; null when its own text already says it. */
@Composable
fun spoken(label: String): String? = Spoken.glyph(label)?.let { stringResource(it.res()) } ?: Spoken.words(label)

/** A button, said as one: [says] in place of its drawn text when given, and whether it is [on] (a toggle that shows it by color). */
fun Modifier.spokenButton(says: String? = null, on: Boolean? = null): Modifier = semantics {
    role = Role.Button
    if (says != null) contentDescription = says
    if (on != null) selected = on
}

/** One of a row of tabs, and whether it is the one showing. */
fun Modifier.spokenTab(showing: Boolean): Modifier = semantics { role = Role.Tab; selected = showing }

/** A row that reads as its [name] and the [value] it holds now (a setting, a light's state). */
fun Modifier.spokenChoice(name: String, value: String): Modifier = semantics {
    role = Role.Button
    contentDescription = name
    if (value.isNotEmpty()) stateDescription = value
}

/**
 * A hand-made focus target (a camera tile, a card that takes keys itself): one thing to a
 * screen reader, named [says] (else by the text inside it), with OK and hold-OK as its actions.
 */
fun Modifier.spokenTarget(says: String? = null, button: Boolean = false, press: (() -> Unit)? = null, hold: (() -> Unit)? = null): Modifier =
    semantics(mergeDescendants = true) {
        if (button) role = Role.Button
        if (says != null) contentDescription = says
        if (press != null) onClick(action = { press(); true })
        if (hold != null) onLongClick(action = { hold(); true })
    }

/** A level (a volume, a brightness) from 0 to 100: its [name], "[percent]%" or [state], and, when [set] is given, a way to change it. */
fun Modifier.spokenLevel(name: String, percent: Int?, state: String? = null, set: ((Int) -> Unit)? = null): Modifier =
    semantics(mergeDescendants = true) {
        contentDescription = name
        stateDescription = state ?: percent?.let { "$it%" } ?: ""
        if (percent != null) progressBarRangeInfo = ProgressBarRangeInfo(percent.coerceIn(0, 100) / 100f, 0f..1f)
        if (set != null) setProgress { v -> set((v * 100).toInt().coerceIn(0, 100)); true }
    }
