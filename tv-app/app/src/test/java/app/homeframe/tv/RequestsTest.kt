package app.homeframe.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class RequestsTest {
    private val hub = "http://hub.example:8520"

    @Test fun parsesRequestTilesAndComingSoon() {
        val raw = """{"config":{"coming_soon":true},
            "seasonal":[{"id":"halloween","title":"For Halloween","items":[
              {"rating_key":"11","title":"The Haunted Mill","year":1990,"type":"movie","poster":"/plex/poster/11"},
              {"rating_key":"","title":"Hocus Pocus","year":1993,"type":"movie","poster":"/seerr/poster/hp.jpg",
               "tmdb_id":10,"request":"requestable"}]}],
            "coming_soon":[{"rating_key":"","title":"Severance","year":2022,"type":"show","poster":"",
               "tmdb_id":200,"request":"coming_soon"}]}"""
        val b = json.decodeFromString<Bundle>(raw)
        assertTrue(b.config.coming_soon)
        val (plex, tile) = b.seasonal.first().items.map { it.asPlexItem(hub) }
        // a Plex title keeps its old shape: no request keys
        assertEquals(setOf("rating_key", "title", "year", "type", "poster"), plex.keys)
        assertEquals("$hub/plex/poster/11", plex["poster"])
        assertEquals(10, Requests.tmdbId(tile))
        assertEquals("requestable", tile["request"])
        assertEquals("$hub/seerr/poster/hp.jpg", tile["poster"])
        val soon = b.coming_soon.single().asPlexItem(hub)
        assertNull(soon["poster"])
        assertEquals("Coming soon", Requests.label(Requests.state(soon, emptyMap())))
    }

    @Test fun anOlderHubMeansNoTilesAndComingSoonOff() {
        val b = json.decodeFromString<Bundle>("""{"seasonal":[{"id":"x","title":"X","items":[{"rating_key":"1","title":"A"}]}]}""")
        assertFalse(b.config.coming_soon)
        assertTrue(b.coming_soon.isEmpty())
        assertEquals("", Requests.state(b.seasonal.first().items.first().asPlexItem(hub), emptyMap()))
    }

    @Test fun aTileFlipsWhenThisTvRequestedIt() {
        val tile = mapOf<String, Any?>("rating_key" to "", "tmdb_id" to 10, "request" to "requestable")
        assertEquals("requestable", Requests.state(tile, emptyMap()))
        assertEquals("requested", Requests.state(tile, mapOf(10 to "requested")))
        // the hub's newer word wins over what this TV remembers
        val approved = tile + ("request" to "coming_soon")
        assertEquals("coming_soon", Requests.state(approved, mapOf(10 to "requested")))
        assertEquals("", Requests.state(mapOf("rating_key" to "11"), mapOf(10 to "requested")))
    }

    @Test fun labels() {
        assertEquals("Request", Requests.label("requestable"))
        assertEquals("Requested", Requests.label("requested"))
        assertEquals("Coming soon", Requests.label("coming_soon"))
        assertNull(Requests.label(""))
        assertNull(Requests.label("available"))
    }

    @Test fun eachRequestTileIsItsOwnTile() {
        val a = mapOf<String, Any?>("rating_key" to "", "tmdb_id" to 10, "title" to "Hocus Pocus")
        val b = mapOf<String, Any?>("rating_key" to "", "tmdb_id" to 20, "title" to "Casper")
        val plex = mapOf<String, Any?>("rating_key" to 11.0, "title" to "The Haunted Mill")
        assertEquals(listOf("tmdb:10", "tmdb:20", "11"), listOf(a, b, plex).map { Requests.tileKey(it) })
        assertEquals("Leaving", Requests.tileKey(mapOf("title" to "Leaving")))
    }

    @Test fun readsTheHubsAnswer() {
        assertEquals("requested", Requests.parseReply("""{"ok":true,"request":"requested"}"""))
        assertNull(Requests.parseReply("""{"ok":false}"""))
        assertNull(Requests.parseReply("""{"detail":"not a title the TVs were offered"}"""))
        assertNull(Requests.parseReply("not json"))
        assertNull(Requests.parseReply(null))
    }
}
