package app.homeframe.tv

import androidx.compose.ui.res.stringResource
import android.content.Context
import android.content.Intent
import android.net.Uri
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.core.*
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.tv.material3.*
import coil.compose.AsyncImage
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import org.json.JSONObject

data class Rating(val source: String, val value: String, val good: Boolean)
data class PlexDetail(
    val ratingKey: String, val type: String, val title: String, val year: Int?, val art: String, val summary: String,
    val tagline: String, val contentRating: String, val minutes: Int?, val genres: List<String>, val studio: String,
    val ratings: List<Rating>, val episode: String, val episodeTitle: String, val seasons: Int?,
    /** Plex's own trailer (an extra in the library), if it has one. */
    val trailerKey: String = "", val trailerTitle: String = "",
)

/** Details for the "New in Plex" preview, from the JSON the plex_cast AppDaemon app writes to /local. */
object PlexDetails {
    val all = kotlinx.coroutines.flow.MutableStateFlow<Map<String, PlexDetail>>(emptyMap())
    /** The poster that has focus (its rating key) — drives the preview and the backdrop. */
    val focused = kotlinx.coroutines.flow.MutableStateFlow<String?>(null)
    private val http = OkHttpClient.Builder().addInterceptor(DemoNet).build()
    private val scope = kotlinx.coroutines.MainScope()
    private var pending: kotlinx.coroutines.Job? = null

    /** The poster that has the highlight right now (null once focus leaves the posters). */
    private var highlighted: String? = null

    /** A poster got focus: show its preview after a short rest (quicker once a preview is already up). */
    fun hover(rk: String) {
        highlighted = rk
        pending?.cancel()
        pending = scope.launch {
            kotlinx.coroutines.delay(if (focused.value == null) 1500 else 350)
            // Only if it's still highlighted: passing through the row on the way up shouldn't
            // open a preview a moment later.
            if (highlighted == rk) focused.value = rk
        }
    }

    /** A poster lost focus: forget it, and drop a preview that hasn't appeared yet. */
    fun unhover(rk: String) {
        if (highlighted == rk) { highlighted = null; pending?.cancel() }
    }

    fun clear() { pending?.cancel(); highlighted = null; focused.value = null }

    suspend fun load(path: String) = withContext(Dispatchers.IO) {
        runCatching {
            val body = http.newCall(PlexSource.request(path)).execute().use { if (it.isSuccessful) it.body?.string() else null } ?: return@runCatching
            val root = JSONObject(body)
            all.value = root.keys().asSequence().associateWith { k ->
                val o = root.getJSONObject(k)
                fun list(n: String) = o.optJSONArray(n)?.let { a -> (0 until a.length()).map { a.get(it) } }.orEmpty()
                PlexDetail(k, o.optString("type"), o.optString("title"), o.optInt("year").takeIf { it > 0 }, o.optString("art"),
                    o.optString("summary"), o.optString("tagline"), o.optString("content_rating"),
                    o.optInt("minutes").takeIf { it > 0 }, list("genres").map { it.toString() }, o.optString("studio"),
                    list("ratings").map { it as JSONObject }.map { Rating(it.optString("source"), it.optString("value"), it.optBoolean("good")) },
                    o.optString("episode"), o.optString("episode_title"), o.optInt("seasons").takeIf { it > 0 },
                    o.optJSONObject("trailer")?.optString("rating_key").orEmpty(), o.optJSONObject("trailer")?.optString("title").orEmpty())
            }
        }
    }

    fun trailer(ctx: Context, d: PlexDetail) {
        // Plex's own trailer plays in Plex, like any library item (verified 2026-10-27);
        // YouTube search only when Plex has none. The demo house leaves the app for neither.
        if (Demo.active) { Demo.wouldNow("the trailer for ${d.title} would start now"); return }
        val machine = Repo.state(Repo.bundle.value.config.entities.plex_new)?.attrs?.get("machine_id") as? String
        if (d.trailerKey.isNotEmpty() && machine != null) { Apps.openPlex(ctx, machine, d.trailerKey, d.trailerTitle, retry = false); return }
        val q = "${d.title} ${d.year ?: ""} official trailer".trim()
        val yt = Intent(Intent.ACTION_SEARCH).setPackage("com.google.android.youtube.tv").putExtra("query", q)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        runCatching { ctx.startActivity(yt) }.onFailure {
            runCatching { ctx.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse("https://www.youtube.com/results?search_query=" + Uri.encode(q)))
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
        }
    }
}

/** The backdrop behind the home screen while a poster has focus: slow push-in, fades between titles. */
@Composable
fun PlexBackdrop() {
    val key by PlexDetails.focused.collectAsState()
    val all by PlexDetails.all.collectAsState()
    val art = key?.let { all[it]?.art }?.takeIf { it.isNotEmpty() }
    androidx.compose.animation.Crossfade(art, animationSpec = tween(700), label = "backdrop") { a ->
        if (a == null) return@Crossfade
        // still: backgrounds never pan or zoom (it used to push in 8 % over 20 s)
        Box(Modifier.fillMaxSize()) {
            AsyncImage(plexPic(a), null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
            Box(Modifier.fillMaxSize().background(Brush.horizontalGradient(0f to Color.Black.copy(alpha = .92f), .55f to Color.Black.copy(alpha = .55f), 1f to Color.Transparent)))
            Box(Modifier.fillMaxSize().background(Brush.verticalGradient(.45f to Color.Transparent, 1f to Color.Black.copy(alpha = .9f))))
            // the weather, the chips and Now playing stay on the top right over the film's art: a bright
            // backdrop left their small text unreadable (TXT-1, 2026-11-27)
            Box(Modifier.fillMaxSize().background(Brush.radialGradient(0f to Color.Black.copy(alpha = .62f), .6f to Color.Black.copy(alpha = .35f),
                1f to Color.Transparent, center = androidx.compose.ui.geometry.Offset(Float.POSITIVE_INFINITY, 0f), radius = 1400f)))
        }
    }
}

@Composable
fun RatingPill(r: Rating, look: Look) {
    val (label, color) = when (r.source) {
        "tomatoes" -> "Rotten Tomatoes" to (if (r.good) Color(0xFFFA4D3C) else Color(0xFF8BC34A))
        "audience" -> "Audience" to (if (r.good) Color(0xFFFFC266) else Color(0xFF9E9E9E))
        "imdb" -> "IMDb" to Color(0xFFF5C518)
        else -> "TMDB" to Color(0xFF01B4E4)
    }
    Row(Modifier.glass(look, 8).padding(10.dp, 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Box(Modifier.size(8.dp).clip(RoundedCornerShape(50)).background(color))
        Spacer(Modifier.width(8.dp))
        T("$label  ", 15, look.sub)
        T(r.value, 16, look.text, FontWeight.Medium)
    }
}

/** Title, ratings, runtime, genres and summary for the focused poster, with Play and Trailer. */
@Composable
fun PlexHero(look: Look, machine: String) {
    val ctx = LocalContext.current
    val key by PlexDetails.focused.collectAsState()
    val all by PlexDetails.all.collectAsState()
    val bundle by Repo.bundle.collectAsState()
    val d = key?.let { all[it] } ?: return
    val fromStart = if (isRtl()) 1 else -1   // a nudge in from the start side (the right, mirrored)
    AnimatedContent(d, transitionSpec = {
        // with the device's animations off (ReduceMotion) the preview only appears: no nudge
        (if (ReduceMotion.on) fadeIn(tween(ReduceMotion.fade(350))) else fadeIn(tween(350)) + slideInHorizontally(tween(400)) { fromStart * it / 24 }) togetherWith fadeOut(tween(150))
    }, label = "hero") { dd ->
        Column(Modifier.widthIn(max = 980.dp)) {
            T(if (dd.type == "episode") "TV SERIES" + (dd.seasons?.let { "  ·  $it season" + if (it > 1) "s" else "" } ?: "") else "MOVIE",
                15, look.accent.copy(alpha = .95f), FontWeight.Medium)
            Spacer(Modifier.height(6.dp))
            T(dd.title, if (dd.title.length > 28) 52 else 64, look.text, FontWeight.Light, maxLines = 2)
            if (dd.type == "episode" && dd.episode.isNotEmpty())
                T("${dd.episode}  ·  ${dd.episodeTitle}", 24, look.text, modifier = Modifier.padding(top = 2.dp))
            Spacer(Modifier.height(14.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
                dd.ratings.forEach { RatingPill(it, look) }
                if (dd.contentRating.isNotEmpty()) T(dd.contentRating, 15, look.text, FontWeight.Medium,
                    Modifier.border(1.dp, look.sub, RoundedCornerShape(4.dp)).padding(6.dp, 1.dp))
                T(listOfNotNull(dd.year?.toString(), dd.minutes?.let { if (it >= 60) "${it / 60}h ${it % 60}m" else "${it}m" },
                    dd.genres.joinToString(", ").takeIf { it.isNotEmpty() }).joinToString("   ·   "), 18, look.sub)
            }
            if (dd.tagline.isNotEmpty()) T(dd.tagline, 20, look.text.copy(alpha = .85f), modifier = Modifier.padding(top = 16.dp), maxLines = 1)
            T(dd.summary, 19, look.sub, maxLines = 3, modifier = Modifier.padding(top = 10.dp).widthIn(max = 900.dp))
            Spacer(Modifier.height(20.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                val item = (Repo.state(bundle.config.entities.plex_new)?.attrs?.get("items") as? List<*>)
                    ?.filterIsInstance<Map<String, Any?>>()?.firstOrNull { plexKey(it["rating_key"]) == dd.ratingKey }
                val left = (item?.get("left_min") as? Number)?.toInt()
                HeroButton(if (left != null) stringResource(R.string.plex_resume_left, left.toString()) else stringResource(R.string.plex_play), look, primary = true) {
                    Apps.openPlex(ctx, machine, dd.ratingKey, if (dd.type == "episode" && dd.episodeTitle.isNotEmpty()) dd.episodeTitle else dd.title)
                }
                HeroButton(stringResource(R.string.plex_trailer), look) { PlexDetails.trailer(ctx, dd) }
            }
        }
    }
}

@Composable
fun HeroButton(label: String, look: Look, modifier: Modifier = Modifier, primary: Boolean = false,
               maxLines: Int = Int.MAX_VALUE, onClick: () -> Unit) {
    Surface(onClick = onClick, modifier = modifier.spokenButton(spoken(label)), shape = ClickableSurfaceDefaults.shape(RoundedCornerShape(50)),
        // Primary is stronger glass with an edge, never a white fill: a white Resume button on the
        // preview looked highlighted while the highlight was on a poster below it, two highlights
        // on screen (DPAD-2, bedroom 2026-11-27). White fill means focus, and only focus.
        colors = ClickableSurfaceDefaults.colors(
            containerColor = if (primary) look.text.copy(alpha = .26f) else look.ink.copy(alpha = .14f),
            focusedContainerColor = look.accent, contentColor = look.text,
            focusedContentColor = look.onAccent),
        border = ClickableSurfaceDefaults.border(
            border = Border(BorderStroke(1.dp, if (primary) look.text.copy(alpha = .55f) else Color.Transparent)),
            focusedBorder = Border(BorderStroke(look.ring(2.dp), look.accent))),
        scale = ClickableSurfaceDefaults.scale(focusedScale = 1.06f, pressedScale = 1.06f * PRESSED)) {
        Text(label, Modifier.padding(26.dp, 10.dp), fontFamily = LocalLook.current.font, fontWeight = FontWeight.Medium,
            fontSize = androidx.compose.ui.unit.TextUnit(19f, androidx.compose.ui.unit.TextUnitType.Sp),
            maxLines = maxLines, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
    }
}
