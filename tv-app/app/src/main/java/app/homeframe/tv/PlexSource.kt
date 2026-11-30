package app.homeframe.tv

import okhttp3.OkHttpClient
import okhttp3.Request

/**
 * Where the house publisher's Plex rows and artwork are.
 *
 * They were files in Home Assistant's `www/` (`/local/homeframe/...`), which Home Assistant
 * serves to anyone, no login. Now the publisher sends them to the hub, and a TV reads them
 * there with its token: the rows at `/api/tv/plex/feed/<name>`, artwork at
 * `/plex/image/<rating key>/<poster|art>`. While a publisher still writes the old files, a
 * path that isn't the hub's is Home Assistant's, and a feed the hub doesn't have yet is read
 * from Home Assistant.
 */
object PlexSource {
    fun onHub(p: String) = p.startsWith("/plex/") || p.startsWith("/api/tv/")

    /** A path the publisher named, as a URL: a full URL as is, a hub path on the hub, else Home Assistant. */
    fun url(p: String, hub: String = Prefs.hubUrl, ha: String = Prefs.haUrl): String = when {
        p.startsWith("http") -> p
        onHub(p) -> hub + p
        else -> ha + p
    }

    /** A request for [path] (see [url]), with the TV's token when it goes to the hub. */
    fun request(path: String, hub: String = Prefs.hubUrl, ha: String = Prefs.haUrl, token: String = Prefs.tvToken): Request =
        Request.Builder().url(url(path, hub, ha)).apply { if (onHub(path)) header("x-device-token", token) }.build()

    /** A feed's JSON: the hub's copy, else the old file on Home Assistant; null when neither has it. */
    fun feed(http: OkHttpClient, name: String, oldFile: String): String? {
        val t = System.currentTimeMillis()
        for (path in listOf("/api/tv/plex/feed/$name?t=$t", "$oldFile?t=$t")) {
            val body = runCatching {
                http.newCall(request(path)).execute().use { if (it.isSuccessful) it.body?.string() else null }
            }.getOrNull()
            if (body != null) return body
        }
        return null
    }
}
