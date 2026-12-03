package app.homeframe.tv

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.util.concurrent.TimeUnit

/** One of Seerr's results as the hub sends it (backend overseerr/requesting.py `tile`). */
@Serializable data class SeerrTitle(
    val media_type: String = "movie",
    val type: String = "movie",
    val tmdb_id: Int = 0,
    val title: String = "",
    val year: Int? = null,
    val poster: String = "",
    /** requestable, requested, coming_soon, partial (some seasons in Plex), available. */
    val status: String = "requestable",
    /** Its Plex key when Seerr knows it is in Plex: OK opens it there. */
    val plex_key: String = "",
) {
    val isShow get() = media_type == "tv"
    val key get() = "$media_type:$tmdb_id"
}

@Serializable data class SeerrFound(val results: List<SeerrTitle> = emptyList(), val search: Boolean = false,
                                    val request: Boolean = false, val why: String = "")

@Serializable data class SeerrSeason(val number: Int = 0, val name: String = "", val episodes: Int = 0,
                                     val state: String = "requestable")
@Serializable private data class SeerrSeasons(val seasons: List<SeerrSeason> = emptyList())

/**
 * Search's third section, "Not in your library · Request it": Seerr's movies and shows for the
 * words searched, without the ones the Plex section already shows. The TV never talks to Seerr:
 * the hub searches it and sends the request (backend tv_api.py, the /api/tv/seerr routes), and only for a
 * title one of its searches showed. A Kid or Guest TV sees the section and is told why it cannot
 * ask ([SeerrInfo.why]).
 */
object SeerrSearch {
    const val REQUESTABLE = "requestable"
    const val REQUESTED = "requested"
    const val COMING_SOON = "coming_soon"
    const val PARTIAL = "partial"
    const val AVAILABLE = "available"
    const val SECTION = "Not in your library · Request it"

    /** Titles this TV requested since (key -> "requested"), so a tile says "Requested ✓" at once. */
    val local = MutableStateFlow<Map<String, String>>(emptyMap())
    private val http = OkHttpClient.Builder().callTimeout(15, TimeUnit.SECONDS).addInterceptor(DemoNet).build()

    /** Comparable titles: "Dune: Part Two" and "dune part two" are one. */
    fun norm(t: String): String = t.lowercase().replace("&", " and ").replace(Regex("[^\\p{L}\\p{N}]+"), " ").trim()
        .removePrefix("the ").trim()

    /** Seerr's results without the ones already in [plex] (same title, years within one). */
    fun notInPlex(found: List<SeerrTitle>, plex: List<Map<String, Any?>>): List<SeerrTitle> {
        val have = plex.map { norm(it["title"] as? String ?: "") to (it["year"] as? Number)?.toInt() }
        return found.filterNot { s ->
            have.any { (t, y) -> t == norm(s.title) && (y == null || s.year == null || kotlin.math.abs(y - s.year) <= 1) }
        }.distinctBy { it.key }
    }

    /** A tile's state: what the hub said, unless this TV requested it since. */
    fun state(t: SeerrTitle, mine: Map<String, String>): String = mine[t.key] ?: t.status

    /** The words along a tile's foot. */
    fun label(state: String): String = when (state) {
        REQUESTED -> "Requested ✓"
        COMING_SOON -> "Coming soon"
        AVAILABLE -> "In Plex"
        PARTIAL -> "Some seasons in Plex"
        else -> "Request"
    }

    /** What OK on a tile does. */
    sealed interface Ok {
        data class OpenPlex(val key: String) : Ok
        data class Ask(val title: String) : Ok
        data class PickSeasons(val title: String) : Ok
        data class Say(val words: String) : Ok
    }

    fun onOk(t: SeerrTitle, state: String, info: SeerrInfo): Ok {
        if (state == AVAILABLE) return if (t.plex_key.isNotEmpty()) Ok.OpenPlex(t.plex_key) else Ok.Say("Already in Plex")
        if (state == REQUESTED) return Ok.Say("Already requested")
        if (state == COMING_SOON) return Ok.Say("Already on its way")
        if (!info.request) return Ok.Say(info.why.ifEmpty { "Not available on this screen" })
        val name = listOfNotNull(t.title, t.year?.let { "($it)" }).joinToString(" ")
        return if (t.isShow) Ok.PickSeasons(name) else Ok.Ask(name)
    }

    /** The choices for a show: "All seasons", then each season still to ask for. */
    fun seasonChoices(seasons: List<SeerrSeason>): List<Pair<String, List<Int>?>> {
        val open = seasons.filter { it.state == REQUESTABLE || it.state == PARTIAL }
        if (open.isEmpty()) return emptyList()
        // one season left: just that one, not "All seasons (1)" above it
        if (open.size == 1) return open.map { it.name.ifEmpty { "Season ${it.number}" } to listOf(it.number) }
        val all = if (open.size == seasons.size) "All seasons" else "All seasons not in Plex (${open.size})"
        return listOf(all to null) + open.map { it.name.ifEmpty { "Season ${it.number}" } to listOf(it.number) }
    }

    fun parseFound(body: String?): SeerrFound? = runCatching { json.decodeFromString<SeerrFound>(body ?: return null) }.getOrNull()

    fun parseSeasons(body: String?): List<SeerrSeason> =
        runCatching { json.decodeFromString<SeerrSeasons>(body ?: return emptyList()).seasons }.getOrDefault(emptyList())

    /** The hub's answer to a request: the tile's new state, or null when it didn't take. */
    fun parseReply(body: String?): String? = runCatching {
        val o = json.parseToJsonElement(body ?: return null) as kotlinx.serialization.json.JsonObject
        val ok = (o["ok"] as? JsonPrimitive)?.content == "true"
        if (!ok) null else (o["request"] as? JsonPrimitive)?.content ?: REQUESTED
    }.getOrNull()

    /** The words of a refusal (403 {"detail":{"error":"Ask an adult"}}). */
    fun parseRefusal(body: String?): String? = runCatching {
        val o = json.parseToJsonElement(body ?: return null) as kotlinx.serialization.json.JsonObject
        val detail = o["detail"] as? kotlinx.serialization.json.JsonObject
        (detail?.get("error") as? JsonPrimitive)?.content
    }.getOrNull()

    private fun get(path: String, query: Map<String, String> = emptyMap()): String? {
        val url = (Prefs.hubUrl + path).toHttpUrlOrNull()?.newBuilder()?.apply { query.forEach { (k, v) -> addQueryParameter(k, v) } }?.build()
            ?: return null
        val req = Request.Builder().url(url).header("x-device-token", Prefs.tvToken).build()
        return http.newCall(req).execute().use { r -> if (r.isSuccessful) r.body?.string() else null }
    }

    /** Seerr's results for [q], or null (no Seerr on the hub, or it didn't answer). */
    suspend fun search(q: String): SeerrFound? = withContext(Dispatchers.IO) {
        runCatching { parseFound(get("/api/tv/seerr/search", mapOf("q" to q))) }.getOrNull()
    }

    suspend fun seasons(tmdbId: Int): List<SeerrSeason> = withContext(Dispatchers.IO) {
        runCatching { parseSeasons(get("/api/tv/seerr/show/$tmdbId")) }.getOrDefault(emptyList())
    }

    /** The outcome of a request: the new state, or the words of a refusal / failure. */
    sealed interface Sent { data class Done(val state: String) : Sent; data class No(val words: String) : Sent }

    suspend fun request(t: SeerrTitle, seasons: List<Int>?): Sent = withContext(Dispatchers.IO) {
        runCatching {
            val body = buildJsonObject {
                put("media_type", t.media_type); put("tmdb_id", t.tmdb_id)
                if (seasons != null) put("seasons", JsonArray(seasons.map { JsonPrimitive(it) }))
            }.toString().toRequestBody("application/json".toMediaType())
            val req = Request.Builder().url(Prefs.hubUrl + "/api/tv/seerr/request")
                .header("x-device-token", Prefs.tvToken).post(body).build()
            http.newCall(req).execute().use { r ->
                val text = r.body?.string()
                when {
                    r.isSuccessful -> parseReply(text)?.let { Sent.Done(it) } ?: Sent.No("Couldn't request it right now")
                    r.code == 403 -> Sent.No(parseRefusal(text) ?: "Not available on this screen")
                    else -> Sent.No("Couldn't request it right now")
                }
            }
        }.getOrElse { Sent.No("Couldn't request it right now") }.also { s ->
            if (s is Sent.Done) local.update { it + (t.key to if (s.state == AVAILABLE) AVAILABLE else REQUESTED) }
        }
    }
}
