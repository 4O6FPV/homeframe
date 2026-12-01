package app.homeframe.tv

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

/** Bumped whenever the TV is set up (by its code, or over ADB): the home screen looks again. */
object PairState {
    val changed = mutableIntStateOf(0)

    /** What the server handed over at pairing, kept as the ADB deploy keeps it (ProvisionActivity). */
    fun save(ctx: android.content.Context, d: PairLogic.Delivery, server: FoundServer) {
        Prefs.room = d.room
        Prefs.hubUrl = PairLogic.hubUrl(d.hubUrl, server.base, server.tvPort)
        if (d.haUrl.isNotEmpty()) Prefs.haUrl = d.haUrl
        if (d.haToken.isNotEmpty()) Prefs.haToken = d.haToken
        if (d.discoverySecret.isNotEmpty()) Prefs.discoverySecret = d.discoverySecret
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
    Column(Modifier.fillMaxSize().background(look.veil(.72f)).padding(horizontal = SAFE_X, vertical = SAFE_Y),
        verticalArrangement = Arrangement.Center) {
        T("Set up Homeframe", 44, look.text, FontWeight.Medium)
        Spacer(Modifier.height(20.dp))
        when (val s = step) {
            Step.Finding -> {
                LaunchedEffect(search) {
                    val found = PairFinder.browse(ctx)
                    step = when (found.size) {
                        0 -> Step.Typing("No Homeframe server answered on this network.")
                        1 -> Step.Code(found.first())
                        else -> Step.Choose(found)
                    }
                }
                T("Looking for your Homeframe server on this network…", 26, look.sub)
            }
            is Step.Choose -> {
                val first = remember { FocusRequester() }
                T("More than one Homeframe server answered. Which one is yours?", 26, look.sub, maxLines = 2)
                Spacer(Modifier.height(24.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                    s.servers.take(4).forEachIndexed { i, srv ->
                        HeroButton("${srv.name} · ${srv.base.removePrefix("http://")}", look,
                            if (i == 0) Modifier.focusRequester(first) else Modifier) { step = Step.Code(srv) }
                    }
                    HeroButton("Type an address", look) { step = Step.Typing() }
                }
                LaunchedEffect(Unit) { runCatching { first.requestFocus() } }
            }
            is Step.Typing -> TypeAddress(look, s.note, onSearch = { step = Step.Finding; search++ }) { base ->
                step = Step.Code(FoundServer(base.substringAfter("://"), base, null))
            }
            is Step.Code -> ShowCode(look, s.server, onOther = { step = Step.Typing() }) { d ->
                PairState.save(ctx, d, s.server)
            }
        }
    }
}

@Composable
private fun TypeAddress(look: Look, note: String, onSearch: () -> Unit, onGo: (String) -> Unit) {
    var text by remember { mutableStateOf("") }
    var error by remember { mutableStateOf("") }
    val field = remember { FocusRequester() }
    fun go() { PairLogic.normalise(text)?.let(onGo) ?: run { error = "That isn't an address. Try one like 192.168.0.20:8080." } }
    if (note.isNotEmpty()) { T(note, 24, look.sub); Spacer(Modifier.height(8.dp)) }
    T("Type the address you open the Homeframe admin at.", 24, look.sub)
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
        HeroButton("Connect", look, primary = true) { go() }
        Spacer(Modifier.width(16.dp))
        HeroButton("Search again", look) { onSearch() }
    }
    if (error.isNotEmpty()) { Spacer(Modifier.height(12.dp)); T(error, 22, look.accentText) }
    LaunchedEffect(Unit) { runCatching { field.requestFocus() } }
}

@Composable
private fun ShowCode(look: Look, server: FoundServer, onOther: () -> Unit, onPaired: (PairLogic.Delivery) -> Unit) {
    var code by remember { mutableStateOf("") }
    var note by remember { mutableStateOf("") }
    val other = remember { FocusRequester() }
    LaunchedEffect(server.base) {
        val client = PairClient(server.base)
        var backoff = 2_000L
        while (true) {
            val started = try { client.start(Build.MODEL ?: "Android TV") } catch (e: PairException) {
                note = e.message.orEmpty(); code = ""; delay(if (e.status == 429) 30_000 else 10_000); continue
            } catch (e: Exception) {
                note = "Can't reach ${server.base.removePrefix("http://")}. Trying again…"; code = ""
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
                // leaving the screen: let the code go now (this coroutine is already cancelled)
                kotlinx.coroutines.withContext(kotlinx.coroutines.NonCancellable) { client.cancel(started) }; throw e
            } catch (e: Exception) {
                note = "Lost the server for a moment. Asking for a new code…"; delay(backoff)
            }
        }
    }
    T("In the Homeframe admin, open Screens → Add a screen → Enter the code on the screen, and type:", 24, look.sub, maxLines = 2)
    Spacer(Modifier.height(24.dp))
    F(if (code.isEmpty()) "··· ···" else PairLogic.spaced(code), 120, look.text)
    Spacer(Modifier.height(12.dp))
    T("Server: ${server.base.removePrefix("http://")}", 20, look.sub)
    if (note.isNotEmpty()) { Spacer(Modifier.height(8.dp)); T(note, 22, look.accentText, maxLines = 2) }
    Spacer(Modifier.height(28.dp))
    HeroButton("Use another server", look, Modifier.focusRequester(other)) { onOther() }
    LaunchedEffect(Unit) { runCatching { other.requestFocus() } }
}
