package app.homeframe.tv

import androidx.compose.ui.res.stringResource
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.tv.material3.*

/**
 * Which keyboard Search's box brings up (reported 2026-12-03: "it says to use the keyboard on
 * a mobile device"). The TV's own on-screen keyboard comes up for a focused text field only
 * when the TV's *default* input method draws one. The living room Shield's default had become
 * Google TV's remote-keyboard bridge (`com.google.android.tv.remote.service/.ImeBridgeService`,
 * set when someone typed from the Google TV app on a phone, and never put back): it draws
 * nothing and only offers the phone's keyboard. Gboard and the Leanback keyboard were installed
 * and enabled, just not the default. An app cannot change the default input method, so on such
 * a TV Search uses its own D-pad keyboard ([DpadKeyboard]), with the phone as an extra.
 */
object Keyboards {
    /** Input methods that draw no keyboard on the TV: phone bridges and voice-only ones. */
    private val NOT_ON_SCREEN = listOf(
        "com.google.android.tv.remote.service/",       // Google TV's phone-keyboard bridge
        "com.nvidia.shield.remote.server/",            // NVIDIA's Shield TV app bridge
        "com.amazon.tv.ime.remote",                    // Fire TV's phone keyboard
        "VoiceInputMethodService", "voiceime", "voicesearch.ime",
    )

    fun drawsOnScreen(imeId: String?): Boolean =
        !imeId.isNullOrBlank() && NOT_ON_SCREEN.none { imeId.contains(it, ignoreCase = true) }

    fun current(ctx: android.content.Context): String? = runCatching {
        android.provider.Settings.Secure.getString(ctx.contentResolver, android.provider.Settings.Secure.DEFAULT_INPUT_METHOD)
    }.getOrNull()

    /** Search's own keyboard rather than the TV's: the TV's default draws none (or can't be read). */
    fun useBuiltIn(ctx: android.content.Context): Boolean = !drawsOnScreen(current(ctx))
}

/** The built-in keyboard's keys and what each does to the text: pure, for the tests. */
object DpadKeys {
    val ROWS = listOf("abcdefg", "hijklmn", "opqrstu", "vwxyz'&", "1234567", "890-:.!")
    const val SPACE = "Space"
    const val DELETE = "⌫"
    const val CLEAR = "Clear"
    const val MAX = 80

    fun apply(text: String, key: String): String = when (key) {
        SPACE -> if (text.isEmpty() || text.endsWith(" ")) text else (text + " ").take(MAX)
        DELETE -> text.dropLast(1)
        CLEAR -> ""
        else -> (text + key).take(MAX)
    }
}

/**
 * Search's own on-screen keyboard, for a TV whose default input method draws none: letters,
 * numbers, Space, ⌫, Clear and Search, all reached with the D-pad. "Type on your phone" still
 * offers the phone (the TV's own way), as an extra.
 */
@Composable
fun DpadKeyboard(text: String, look: Look, onText: (String) -> Unit, onSearch: () -> Unit, onPhone: (() -> Unit)?) {
    val first = remember { FocusRequester() }
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        DpadKeys.ROWS.forEachIndexed { r, row ->
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                row.forEachIndexed { c, ch ->
                    Key(ch.toString(), look, Modifier.width(64.dp).then(if (r == 0 && c == 0) Modifier.focusRequester(first) else Modifier)) {
                        onText(DpadKeys.apply(text, ch.toString()))
                    }
                }
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Key(stringResource(R.string.key_space), look, Modifier.width(200.dp)) { onText(DpadKeys.apply(text, DpadKeys.SPACE)) }
            Key(DpadKeys.DELETE, look, Modifier.width(96.dp)) { onText(DpadKeys.apply(text, DpadKeys.DELETE)) }
            Key(stringResource(R.string.key_clear), look, Modifier.width(120.dp)) { onText(DpadKeys.apply(text, DpadKeys.CLEAR)) }
            Key(stringResource(R.string.key_search), look, Modifier.width(152.dp), primary = true) { onSearch() }
        }
        if (onPhone != null) Key(stringResource(R.string.key_on_phone), look, Modifier.width(400.dp)) { onPhone() }
    }
    LaunchedEffect(Unit) { runCatching { first.requestFocus() } }
}

@Composable
private fun Key(label: String, look: Look, modifier: Modifier, primary: Boolean = false, onClick: () -> Unit) {
    Surface(onClick = onClick, modifier = modifier.height(56.dp).spokenButton(spoken(label)),
        shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(12.dp)),
        colors = ClickableSurfaceDefaults.colors(
            containerColor = if (primary) look.accent else look.ink.copy(alpha = .10f),
            contentColor = if (primary) look.onAccent else look.text,
            focusedContainerColor = look.ink, focusedContentColor = look.onInk),
        border = ClickableSurfaceDefaults.border(focusedBorder = Border(BorderStroke(look.ring(3.dp), look.accent))),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.06f, pressedScale = 1.06f * PRESSED)) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            T(label, 24, LocalContentColor.current, FontWeight.Medium)
        }
    }
}
