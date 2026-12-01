package app.homeframe.tv

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import okhttp3.Interceptor
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Protocol
import okhttp3.Response
import okhttp3.ResponseBody.Companion.toResponseBody
import okio.Buffer
import java.io.IOException

/**
 * Every HTTP client in the app goes through this (Demo.kt). Outside the demo it does nothing.
 * In the demo it answers the demo's own address ([Demo.HUB]) from the app itself, the way the
 * server answers a TV: the album's pictures, the Plex rows and their artwork (painted by
 * [DemoArt]), music covers and music mode ([DemoMusic]). Any other request is refused here,
 * before a name is looked up or a connection made: the demo makes no network call.
 */
object DemoNet : Interceptor {
    override fun intercept(chain: Interceptor.Chain): Response {
        if (!Demo.active) return chain.proceed(chain.request())
        val req = chain.request()
        if (req.url.host != Demo.HOST) throw IOException("The demo house makes no network requests")
        val ctx = Repo.appContext
        val path = req.url.encodedPath
        val body = req.body?.let { b -> Buffer().also { b.writeTo(it) }.readUtf8() }
        val answer: Pair<Int, Pair<String, ByteArray>> = runCatching { route(ctx, req.method, path, body) }
            .getOrElse { 500 to (JSON to """{"detail":"demo: ${it.javaClass.simpleName}"}""".toByteArray()) }
        val (code, typed) = answer
        return Response.Builder().request(req).protocol(Protocol.HTTP_1_1).code(code)
            .message(if (code < 400) "OK" else "Demo").body(typed.second.toResponseBody(typed.first.toMediaType()))
            .build()
    }

    private const val JSON = "application/json"
    private val NOT_HERE = 404 to (JSON to """{"detail":"Not in the demo house"}""".toByteArray())

    private fun route(ctx: android.content.Context, method: String, path: String, body: String?): Pair<Int, Pair<String, ByteArray>> {
        val house = Demo.house(ctx)
        fun json(text: String) = 200 to (JSON to text.toByteArray())
        return when {
            // the album: /img/b/<name> (imageUrl), any size
            path.startsWith("/img/b/") -> {
                val name = path.removePrefix("/img/b/").substringBefore('?')
                if (name !in house.pictures) NOT_HERE
                else 200 to ("image/jpeg" to ctx.assets.open("demo/pictures/$name").use { it.readBytes() })
            }
            // the Plex rows' feeds and artwork (PlexSource, seasons/plex_rows.py)
            path.startsWith("/api/tv/plex/feed/") -> house.plexFeed(path.removePrefix("/api/tv/plex/feed/"))?.let { json(it) } ?: NOT_HERE
            path.startsWith("/plex/image/") -> {
                val (key, kind) = path.removePrefix("/plex/image/").split('/').let { it[0] to it.getOrElse(1) { "poster" } }
                val art = house.plexArt(key) ?: return NOT_HERE
                200 to ("image/png" to if (kind == "art") DemoArt.backdrop(art) else DemoArt.poster(art))
            }
            path.startsWith("/demo/cover/") -> {
                val art = house.cover(path.removePrefix("/demo/cover/")) ?: return NOT_HERE
                200 to ("image/png" to DemoArt.cover(art))
            }
            path.startsWith("/api/music/mode") -> {
                val sub = path.removePrefix("/api/music/mode")
                val req = body?.let { runCatching { json.parseToJsonElement(it).jsonObject }.getOrNull() } ?: JsonObject(emptyMap())
                json(DemoMusic.call(house, method, sub, req).toString())
            }
            // the voice search: the demo house has no voice assistant
            path.startsWith("/api/voice/") -> 503 to (JSON to """{"detail":"The demo house has no voice assistant"}""".toByteArray())
            else -> NOT_HERE
        }
    }
}
