package app.homeframe.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ModelTest {
    @Test fun parsesHubBundleAndIgnoresUnknownFields() {
        val raw = """{"type":"config","tv":{"id":"office","room":"office","name":"Office"},
            "config":{"layout":"panel","theme":"warm","favorites":[{"package":"com.plexapp.android","icon":"glyph"}],
                      "future_field":123,"screensaver":{"interval_seconds":30}},
            "wallpapers":["b/dusk.webp"],"screensaver":["u/abc"],"notes":[{"id":"n1","text":"Hi"}]}"""
        val b = json.decodeFromString<Bundle>(raw)
        assertEquals("panel", b.config.layout)
        assertEquals("glyph", b.config.favorites.first().icon)
        assertEquals(30, b.config.screensaver.interval_seconds)
        assertEquals(10, b.config.screensaver.timeout_minutes)
        assertEquals(listOf("b/dusk.webp"), b.wallpapers)
        assertTrue(b.config.new_in_plex)
    }

    @Test fun trashDayIsALineOnlyWhenSentAndShown() {
        val b = json.decodeFromString<Bundle>(
            """{"trash":{"when":"tomorrow","date":"2026-12-26","recycling":false,"moved":true,
                "text":"Trash goes out tomorrow, moved for a holiday"}}""")
        assertEquals("Trash goes out tomorrow, moved for a holiday", InfoPanel.trash(b.trash, listOf("trash"))?.text)
        assertEquals(null, InfoPanel.trash(b.trash, listOf("alerts")))
        assertEquals(null, InfoPanel.trash(json.decodeFromString<Bundle>("{}").trash, listOf("trash")))
    }

    @Test fun emptyBundleHasSafeDefaults() {
        val b = json.decodeFromString<Bundle>("{}")
        assertEquals("frame", b.config.layout)
        assertEquals("night", b.config.theme)
    }

    @Test fun morningAndNightNotesAreTheTvsOwnElseBuiltIn() {
        val b = json.decodeFromString<Bundle>("""{"config":{"morning_notes":["Have a good day, {pets}."]}}""")
        assertEquals(listOf("Have a good day, Rex."), notesFor(b.config.morning_notes, Morning.NOTES, "Rex"))
        assertEquals(emptyList<String>(), b.config.night_notes)
        assertEquals(withPets(Night.NOTES, "Rex"), notesFor(b.config.night_notes, Night.NOTES, "Rex"))
        // Every one of the TV's own needs pet names it doesn't have: the built-in ones, never none.
        assertEquals(withPets(Morning.NOTES, ""), notesFor(b.config.morning_notes, Morning.NOTES, ""))
    }
}
