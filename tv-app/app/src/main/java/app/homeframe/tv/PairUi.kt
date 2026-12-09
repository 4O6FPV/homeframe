package app.homeframe.tv

import androidx.compose.ui.res.stringResource
import android.content.Intent
import android.os.Build
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull

/** Bumped whenever the TV is set up (by its code, or over ADB): the home screen looks again. */
object PairState {
    val changed = mutableIntStateOf(0)
    /** A code being let go (ShowCode leaving): the demo waits for it, so the server drops it now. */
    @Volatile var lettingGo: kotlinx.coroutines.Job? = null

    /** What the server handed over at pairing, kept as the ADB deploy keeps it (ProvisionActivity). */
    fun save(ctx: android.content.Context, d: PairLogic.Delivery, server: FoundServer) {
        Prefs.demo = false
        Prefs.room = d.room
        Prefs.hubUrl = PairLogic.hubUrl(d.hubUrl, server.base, server.tvPort)
        Prefs.pairServer = server.base
        if (d.haUrl.isNotEmpty()) Prefs.haUrl = d.haUrl
        if (d.haToken.isNotEmpty()) Prefs.haToken = d.haToken
        if (d.discoverySecret.isNotEmpty()) Prefs.discoverySecret = d.discoverySecret
        // Alerts over other apps need a permission only the TV's settings give a store app (#88):
        // Home explains it once, right after pairing
        Prefs.overlayPrompt = !OverlayAccess.granted(ctx)
        Prefs.tvToken = d.token     // last: `provisioned` turns true with it
        ctx.startForegroundService(Intent(ctx, HubService::class.java).setAction(HubService.RECONNECT))
        changed.intValue++
    }
}

private sealed interface Step {
    data object Finding : Step
    data class Choose(val servers: List<FoundServer>) : Step
    data class Typing(val note: String = "") : Step
    data class Code(val server: FoundServer) : Step
}

/**
 * The first-run screen of a TV nobody has set up: find the server, show a code, wait for
 * the admin to adopt it (Pairing.kt). Everything is reachable with the D-pad; typing is
 * only needed when the server cannot be found on the network.
 */
@Composable
fun PairScreen(look: Look) {
    val ctx = LocalContext.current
    var step by remember { mutableStateOf<Step>(Step.Finding) }
    var search by remember { mutableIntStateOf(0) }
    val demoButton = remember { FocusRequester() }
    val hasDemo = remember { Demo.available(ctx) }
    val nothingAnswered = stringResource(R.string.pair_nothing_answered)
    // Try a demo house: the step goes first (a code on show is let go on the server), then the demo.
    var toDemo by remember { mutableStateOf(false) }
    if (toDemo) LaunchedEffect(Unit) {
        delay(200)  // ShowCode has left and started letting its code go
        withTimeoutOrNull(5_000) { PairState.lettingGo?.join() }
        Demo.start(ctx)
    }
    Column(Modifier.fillMaxSize().background(look.veil(.72f)).padding(horizontal = SAFE_X, vertical = SAFE_Y),
        verticalArrangement = Arrangement.Center) {
        T(stringResource(R.string.pair_title), 44, look.text, FontWeight.Medium)
        Spacer(Modifier.height(20.dp))
        if (!toDemo) when (val s = step) {
            Step.Finding -> {
                LaunchedEffect(search) {
                    val found = PairFinder.browse(ctx)
                    step = when (found.size) {
                        // Nothing announced itself: a server on another network never does (#108).
                        0 -> PairFinder.fallback(ctx)?.let { Step.Code(it) } ?: Step.Typing(nothingAnswered)
                        1 -> Step.Code(found.first())
                        else -> Step.Choose(found)
                    }
                }
                T(stringResource(R.string.pair_looking), 26, look.sub)
            }
            is Step.Choose -> {
                val first = remember { FocusRequester() }
                T(stringResource(R.string.pair_which_server), 26, look.sub, maxLines = 2)
                Spacer(Modifier.height(24.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                    s.servers.take(4).forEachIndexed { i, srv ->
                        HeroButton(stringResource(R.string.pair_server_choice, srv.name, srv.base.removePrefix("http://")), look,
                            if (i == 0) Modifier.focusRequester(first) else Modifier) { step = Step.Code(srv) }
                    }
                    HeroButton(stringResource(R.string.pair_type_address), look) { step = Step.Typing() }
                }
                LaunchedEffect(Unit) { runCatching { first.requestFocus() } }
            }
            // Nothing answered (a note says so): the demo has the highlight, not the keyboard; one
            // press up is the address. Asked for ("Type an address"): the field.
            is Step.Typing -> TypeAddress(look, s.note, focusField = s.note.isEmpty() || !hasDemo,
                onSearch = { step = Step.Finding; search++ }) { base ->
                step = Step.Code(FoundServer(base.substringAfter("://"), base, null))
            }
            is Step.Code -> ShowCode(look, s.server, onOther = { step = Step.Typing() }) { d ->
                PairState.save(ctx, d, s.server)
            }
        }
        // The other way in, without a server: the demo house (Demo.kt), on every step.
        if (hasDemo) {
            Spacer(Modifier.height(40.dp))
            T(stringResource(R.string.pair_no_server_yet), 22, look.sub)
            Spacer(Modifier.height(12.dp))
            HeroButton(stringResource(R.string.pair_try_demo), look, Modifier.focusRequester(demoButton)) { toDemo = true }
            // While it looks for a server there is nothing else to press: the demo has the highlight.
            val noServer = (step as? Step.Typing)?.note?.isNotEmpty() == true
            if (step == Step.Finding || noServer) LaunchedEffect(step) { runCatching { demoButton.requestFocus() } }
        }
    }
}

@Composable
private fun TypeAddress(look: Look, note: String, focusField: Boolean = true, onSearch: () -> Unit, onGo: (String) -> Unit) {
    var text by remember { mutableStateOf("") }
    var error by remember { mutableStateOf("") }
    val field = remember { FocusRequester() }
    val badAddress = stringResource(R.string.pair_bad_address)
    fun go() { PairLogic.normalise(text)?.let(onGo) ?: run { error = badAddress } }
    if (note.isNotEmpty()) { T(note, 24, look.sub); Spacer(Modifier.height(8.dp)) }
    T(stringResource(R.string.pair_address), 24, look.sub)
    Spacer(Modifier.height(20.dp))
    Row(verticalAlignment = Alignment.CenterVertically) {
        BasicTextField(text, { text = it; error = "" }, singleLine = true,
            textStyle = TextStyle(color = look.text, fontSize = 28.sp, fontFamily = LocalLook.current.font),
            cursorBrush = SolidColor(look.accent),
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Go),
            keyboardActions = KeyboardActions(onGo = { go() }),
            modifier = Modifier.width(560.dp).focusRequester(field).clip(RoundedCornerShape(16.dp))
                .background(Color(0xFF22252B)).padding(22.dp, 16.dp),
            decorationBox = { inner -> Box { if (text.isEmpty()) T("192.168.0.20:8080", 28, look.sub); inner() } })
        Spacer(Modifier.width(16.dp))
        HeroButton(stringResource(R.string.pair_connect), look, primary = true) { go() }
        Spacer(Modifier.width(16.dp))
        HeroButton(stringResource(R.string.pair_search_again), look) { onSearch() }
    }
    if (error.isNotEmpty()) { Spacer(Modifier.height(12.dp)); T(error, 22, look.accentText) }
    if (focusField) LaunchedEffect(Unit) { runCatching { field.requestFocus() } }
}

@Composable
private fun ShowCode(look: Look, server: FoundServer, onOther: () -> Unit, onPaired: (PairLogic.Delivery) -> Unit) {
    var code by remember { mutableStateOf("") }
    var note by remember { mutableStateOf("") }
    val other = remember { FocusRequester() }
    val cantReach = stringResource(R.string.pair_cant_reach, server.base.removePrefix("http://"))
    val lostServer = stringResource(R.string.pair_lost_server)
    LaunchedEffect(server.base) {
        val client = PairClient(server.base)
        var backoff = 2_000L
        while (true) {
            val started = try { client.start(Build.MODEL ?: "Android TV") } catch (e: PairException) {
                note = e.message.orEmpty(); code = ""; delay(if (e.status == 429) 30_000 else 10_000); continue
            } catch (e: Exception) {
                note = cantReach; code = ""
                delay(backoff); backoff = minOf(backoff * 2, 30_000); continue
            }
            backoff = 2_000L; code = started.code; note = ""
            try {
                while (true) {
                    when (val w = client.wait(started)) {
                        PairLogic.Wait.Waiting -> Unit
                        PairLogic.Wait.Expired -> break
                        is PairLogic.Wait.Paired -> { onPaired(w.delivery); return@LaunchedEffect }
                    }
                }
            } catch (e: kotlinx.coroutines.CancellationException) {
                // leaving the screen: let the code go now (this coroutine is already canceled)
                val letGo = kotlinx.coroutines.CoroutineScope(kotlinx.coroutines.Dispatchers.IO).launch {
                    withTimeoutOrNull(4_000) { runCatching { client.cancel(started) } }
                }
                PairState.lettingGo = letGo
                throw e
            } catch (e: Exception) {
                note = lostServer; delay(backoff)
            }
        }
    }
    T(stringResource(R.string.pair_code_how), 24, look.sub, maxLines = 2)
    Spacer(Modifier.height(24.dp))
    F(if (code.isEmpty()) "··· ···" else PairLogic.spaced(code), 120, look.text)
    Spacer(Modifier.height(12.dp))
    T(stringResource(R.string.pair_server, server.base.removePrefix("http://")), 20, look.sub)
    if (note.isNotEmpty()) { Spacer(Modifier.height(8.dp)); T(note, 22, look.accentText, maxLines = 2) }
    Spacer(Modifier.height(28.dp))
    HeroButton(stringResource(R.string.pair_other_server), look, Modifier.focusRequester(other)) { onOther() }
    LaunchedEffect(Unit) { runCatching { other.requestFocus() } }
}
