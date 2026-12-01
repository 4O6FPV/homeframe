package app.homeframe.tv

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import org.json.JSONArray
import org.json.JSONObject

/** Continue watching / watchlist / downloads, from the JSON the house's publisher sends the hub (PlexSource). */
object PlexRows {
    data class Rows(val continueWatching: List<Map<String, Any?>> = emptyList(), val watchlist: List<Map<String, Any?>> = emptyList(),
                    val downloads: List<Map<String, Any?>> = emptyList(), val thisWeek: List<Map<String, Any?>> = emptyList(),
                    val leaving: List<Map<String, Any?>> = emptyList())
    val rows = MutableStateFlow(Rows())
    private val http = OkHttpClient.Builder().addInterceptor(DemoNet).build()
    private var loadedAt = 0L

    private fun list(a: JSONArray?): List<Map<String, Any?>> = (0 until (a?.length() ?: 0)).map { i ->
        val o = a!!.getJSONObject(i); o.keys().asSequence().associateWith { k -> o.get(k).takeIf { it != JSONObject.NULL } }
    }

    suspend fun load(force: Boolean = false) = withContext(Dispatchers.IO) {
        if (!force && System.currentTimeMillis() - loadedAt < 60_000) return@withContext
        runCatching {
            val body = PlexSource.feed(http, "rows", "/local/homeframe/plex_rows.json") ?: return@runCatching
            val o = JSONObject(body)
            rows.value = Rows(list(o.optJSONArray("continue")),
                // what's in the library first; the rest stay as reminders
                list(o.optJSONArray("watchlist")).sortedByDescending { it["in_library"] == true },
                list(o.optJSONArray("downloads")), list(o.optJSONArray("this_week")), list(o.optJSONArray("leaving")))
            loadedAt = System.currentTimeMillis()
        }
    }

    private val preloaded = HashSet<String>()

    /** Fetch posters ahead of time so the row draws instantly when you switch to it. */
    fun preload(items: List<Map<String, Any?>>) {
        val ctx = Repo.appContext
        for (it in items) {
            val p = it["poster"] as? String ?: continue
            if (p.isEmpty() || !preloaded.add(p)) continue
            Images.preloadPosters(ctx, listOf(plexPic(p)))
        }
    }
}
