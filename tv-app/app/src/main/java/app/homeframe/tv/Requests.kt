package app.homeframe.tv

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.util.concurrent.TimeUnit

/**
 * Request tiles at the end of a seasonal row, and the Coming soon tab (the hub's
 * seasons/requests.py): a suggested classic that isn't in Plex, to request through
 * the house's Overseerr/Seerr, or one already requested or on its way. The TV never
 * talks to Overseerr: OK asks "Request <title>?", and the hub sends the request.
 */
object Requests {
    const val REQUESTABLE = "requestable"
    const val REQUESTED = "requested"
    const val COMING_SOON = "coming_soon"

    /** Tiles this TV requested, flipped at once (tmdb id -> state) until the hub's new config says so too. */
    val local = MutableStateFlow<Map<Int, String>>(emptyMap())
    private val http = OkHttpClient.Builder().callTimeout(15, TimeUnit.SECONDS).addInterceptor(DemoNet).build()

    fun tmdbId(item: Map<String, Any?>): Int? = (item["tmdb_id"] as? Number)?.toInt()

    /** A tile's state: what the hub said, unless it still says "to request" and this TV already has. "" for a Plex title. */
    fun state(item: Map<String, Any?>, mine: Map<Int, String>): String {
        val hub = item["request"] as? String ?: return ""
        return if (hub == REQUESTABLE) tmdbId(item)?.let { mine[it] } ?: hub else hub
    }

    /** The words on a tile, or null for a Plex title. */
    fun label(state: String): String? = when (state) {
        REQUESTABLE -> "Request"
        REQUESTED -> "Requested"
        COMING_SOON -> "Coming soon"
        else -> null
    }

    /** One tile per title in a row: a Plex title by its key, a request tile by its TMDB id. */
    fun tileKey(item: Map<String, Any?>): String {
        val rk = item["rating_key"].let { (it as? Number)?.toLong()?.toString() ?: it?.toString().orEmpty() }   // plexKey()
        return rk.ifEmpty { tmdbId(item)?.let { "tmdb:$it" } ?: item["title"]?.toString().orEmpty() }
    }

    /** The hub's answer to a request: the tile's new state, or null when it didn't take. */
    fun parseReply(body: String?): String? = runCatching {
        val o = json.parseToJsonElement(body ?: return null).jsonObject
        if (o["ok"]?.jsonPrimitive?.content != "true") null else o["request"]?.jsonPrimitive?.content
    }.getOrNull()

    /** Ask the hub to request [tmdbId]; the tile's new state, or null (the hub or Overseerr said no). */
    suspend fun send(tmdbId: Int): String? = withContext(Dispatchers.IO) {
        runCatching {
            val body = buildJsonObject { put("tmdb_id", tmdbId) }.toString()
                .toRequestBody("application/json".toMediaType())
            val req = Request.Builder().url(Prefs.hubUrl + "/api/tv/request")
                .header("x-device-token", Prefs.tvToken).post(body).build()
            http.newCall(req).execute().use { r -> if (r.isSuccessful) parseReply(r.body?.string()) else null }
        }.getOrNull()?.also { s -> local.update { it + (tmdbId to s) } }
    }
}
