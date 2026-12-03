package app.homeframe.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Search's "Not in your library · Request it" (SeerrSearch.kt) and the D-pad keyboard (Keyboard.kt). */
class SeerrSearchTest {
    private val found = SeerrSearch.parseFound("""{"search":true,"request":true,"why":"","results":[
        {"media_type":"movie","type":"movie","tmdb_id":693134,"title":"Dune: Part Two","year":2024,
         "poster":"/seerr/poster/m1.jpg","status":"requestable","plex_key":""},
        {"media_type":"movie","type":"movie","tmdb_id":438631,"title":"Dune","year":2021,
         "poster":"","status":"available","plex_key":"4242"},
        {"media_type":"tv","type":"show","tmdb_id":136315,"title":"The Bear","year":2022,
         "poster":"","status":"partial","plex_key":"","extra":"ignored"}]}""")!!
    private val adult = SeerrInfo(search = true, request = true)

    @Test fun parsesTheHubsResults() {
        assertEquals(3, found.results.size)
        assertTrue(found.results[2].isShow)
        assertEquals("tv:136315", found.results[2].key)
        assertNull(SeerrSearch.parseFound("not json"))
    }

    @Test fun leavesOutWhatThePlexSectionShows() {
        val plex = listOf(mapOf<String, Any?>("title" to "Dune", "year" to 2021), mapOf("title" to "Bear", "year" to 1988))
        val shown = SeerrSearch.notInPlex(found.results, plex)
        assertEquals(listOf("Dune: Part Two", "The Bear"), shown.map { it.title })
        // "The Bear" (2022) is not the 1988 film in Plex: years more than one apart
        assertEquals(SeerrSearch.norm("The Bear"), SeerrSearch.norm("bear"))
    }

    @Test fun okDependsOnWhereItStands() {
        val (dune2, dune, bear) = found.results
        assertEquals(SeerrSearch.Ok.Ask("Dune: Part Two (2024)"), SeerrSearch.onOk(dune2, dune2.status, adult))
        assertEquals(SeerrSearch.Ok.OpenPlex("4242"), SeerrSearch.onOk(dune, dune.status, adult))
        assertEquals(SeerrSearch.Ok.PickSeasons("The Bear (2022)"), SeerrSearch.onOk(bear, bear.status, adult))
        assertEquals(SeerrSearch.Ok.Say("Already requested"), SeerrSearch.onOk(dune2, SeerrSearch.REQUESTED, adult))
    }

    @Test fun aKidOrGuestTvSeesButIsToldWhy() {
        val kid = SeerrInfo(search = true, request = false, why = "Ask an adult")
        assertEquals(SeerrSearch.Ok.Say("Ask an adult"), SeerrSearch.onOk(found.results[0], "requestable", kid))
        // what is in Plex still opens
        assertEquals(SeerrSearch.Ok.OpenPlex("4242"), SeerrSearch.onOk(found.results[1], "available", kid))
    }

    @Test fun aRequestFlipsTheTileAtOnce() {
        val t = found.results[0]
        assertEquals("Request", SeerrSearch.label(SeerrSearch.state(t, emptyMap())))
        assertEquals("Requested ✓", SeerrSearch.label(SeerrSearch.state(t, mapOf(t.key to SeerrSearch.REQUESTED))))
        assertEquals("requested", SeerrSearch.parseReply("""{"ok":true,"request":"requested","outcome":"requested"}"""))
        assertNull(SeerrSearch.parseReply("""{"ok":false,"refused":true}"""))
        assertEquals("Ask an adult", SeerrSearch.parseRefusal("""{"detail":{"error":"Ask an adult","code":"not_permitted"}}"""))
    }

    @Test fun seasonChoicesOfferAllThenEachOpenOne() {
        val seasons = SeerrSearch.parseSeasons("""{"seasons":[{"number":1,"name":"Season 1","episodes":8,"state":"available"},
            {"number":2,"name":"Season 2","episodes":10,"state":"requestable"},{"number":3,"name":"Season 3","episodes":10,"state":"requestable"}]}""")
        val choices = SeerrSearch.seasonChoices(seasons)
        assertEquals(listOf("All seasons not in Plex (2)", "Season 2", "Season 3"), choices.map { it.first })
        assertNull(choices[0].second)
        assertEquals(listOf(3), choices[2].second)
        assertTrue(SeerrSearch.seasonChoices(seasons.map { it.copy(state = "available") }).isEmpty())
        val one = seasons.mapIndexed { i, s -> if (i == 2) s.copy(state = "available") else s }
        assertEquals(listOf("Season 2" to listOf(2)), SeerrSearch.seasonChoices(one))
    }

    @Test fun anOlderHubHidesTheSection() {
        assertFalse(json.decodeFromString<Bundle>("{}").seerr.search)
        val b = json.decodeFromString<Bundle>("""{"seerr":{"search":true,"request":false,"why":"Ask an adult"}}""")
        assertTrue(b.seerr.search); assertFalse(b.seerr.request); assertEquals("Ask an adult", b.seerr.why)
    }

    @Test fun onlyAnIMEThatDrawsAKeyboardIsTrusted() {
        assertTrue(Keyboards.drawsOnScreen("com.google.android.inputmethod.latin/com.android.inputmethod.latin.LatinIME"))
        assertTrue(Keyboards.drawsOnScreen("com.google.android.leanback.ime/com.google.leanback.ime.LeanbackImeService"))
        // the living room Shield's default on 2026-12-03: Google TV's phone-keyboard bridge
        assertFalse(Keyboards.drawsOnScreen("com.google.android.tv.remote.service/.ImeBridgeService"))
        assertFalse(Keyboards.drawsOnScreen("com.nvidia.shield.remote.server/com.nvidia.beyonder.services.inputmethodmonitor.BeyonderIME"))
        assertFalse(Keyboards.drawsOnScreen("com.google.android.tts/com.google.android.apps.speech.tts.googletts.settings.asr.voiceime.VoiceInputMethodService"))
        assertFalse(Keyboards.drawsOnScreen(null))
        assertFalse(Keyboards.drawsOnScreen(""))
    }

    @Test fun theDpadKeyboardEdits() {
        var text = ""
        for (k in listOf("d", "u", "n", "e", DpadKeys.SPACE, DpadKeys.SPACE, "2")) text = DpadKeys.apply(text, k)
        assertEquals("dune 2", text)
        assertEquals("dune ", DpadKeys.apply(text, DpadKeys.DELETE))
        assertEquals("", DpadKeys.apply(text, DpadKeys.CLEAR))
        assertEquals("", DpadKeys.apply("", DpadKeys.SPACE))
        assertEquals(DpadKeys.MAX, (1..100).fold("") { acc, _ -> DpadKeys.apply(acc, "a") }.length)
    }
}
