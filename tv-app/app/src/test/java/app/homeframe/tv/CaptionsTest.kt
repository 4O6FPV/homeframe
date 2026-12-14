package app.homeframe.tv

import kotlinx.serialization.json.Json
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.util.Locale

/** A slideshow caption in the TV's language (#240, Captions.kt), from the facts the server sends. */
class CaptionsTest {
    private val en = Captions.Words(
        thisDay = "On this day · %1\$s", near = "%1\$s · %2\$s", lastYear = "last year",
        yearsAgo = { n -> "$n years ago" }, week = "This week in %1\$s", birthday = "%1\$s’s birthday",
        drawing = "%1\$s · %2\$s",
    )
    private val ar = Captions.Words(
        thisDay = "في مثل هذا اليوم · %1\$s", near = "%1\$s · %2\$s", lastYear = "العام الماضي",
        yearsAgo = { n -> "قبل ${Captions.number(n, Locale.forLanguageTag("ar-EG"))} سنة" },
        week = "هذا الأسبوع في %1\$s", birthday = "عيد ميلاد %1\$s", drawing = "%1\$s · %2\$s",
    )
    private val us = Locale.forLanguageTag("en-US")
    private val gb = Locale.forLanguageTag("en-GB")
    private val egypt = Locale.forLanguageTag("ar-EG")

    @Test fun usEnglishSaysWhatTheServerUsedTo() {
        assertEquals("On this day · 2021", Captions.text(CaptionParts("this_day", year = 2021), en, us))
        assertEquals("Oct 26, 2024 · 2 years ago", Captions.text(CaptionParts("near", date = "2024-10-26", years = 2), en, us))
        assertEquals("Nov 2, 2025 · last year", Captions.text(CaptionParts("near", date = "2025-11-02", years = 1), en, us))
        assertEquals("This week in 2021", Captions.text(CaptionParts("week", year = 2021), en, us))
        assertEquals("Sam’s birthday", Captions.text(CaptionParts("birthday", name = "Sam"), en, us))
        assertEquals("Mia · March 2024", Captions.text(CaptionParts("drawing", by = "Mia", month = "2024-03"), en, us))
        assertEquals("Mia", Captions.text(CaptionParts("drawing", by = "Mia"), en, us))
    }

    @Test fun anotherLanguageHasItsOwnDateOrderNamesAndDigits() {
        assertEquals("26 Oct 2024 · 2 years ago", Captions.text(CaptionParts("near", date = "2024-10-26", years = 2), en, gb))
        val egyptDay = Captions.text(CaptionParts("this_day", year = 2021), ar, egypt)!!
        assertEquals("في مثل هذا اليوم · ٢٠٢١", egyptDay)
        val drawn = Captions.text(CaptionParts("drawing", by = "Mia", month = "2024-03"), ar, egypt)!!
        assertEquals("Mia · مارس ٢٠٢٤", drawn)
    }

    @Test fun whatThisAppCannotReadFallsBackToTheEnglishLine() {
        assertNull(Captions.text(CaptionParts("something_new", year = 2021), en, us))
        assertNull(Captions.text(CaptionParts("near", date = "not a date", years = 2), en, us))
        assertNull(Captions.text(CaptionParts("drawing", by = "Mia", month = "2024-13"), en, us))
        assertNull(Captions.text(CaptionParts("this_day"), en, us))
        assertNull(Captions.text(CaptionParts("birthday"), en, us))
    }

    @Test fun theBundleReadsTheFactsAndAnOlderHubSendsNone() {
        val json = Json { ignoreUnknownKeys = true }
        val b = json.decodeFromString(Bundle.serializer(),
            """{"screensaver_captions":{"u/a":"Mia · March 2024"},"screensaver_caption_parts":{"u/a":{"kind":"drawing","by":"Mia","month":"2024-03","new":1}}}""")
        assertEquals(CaptionParts("drawing", by = "Mia", month = "2024-03"), b.screensaver_caption_parts["u/a"])
        assertEquals(emptyMap<String, CaptionParts>(), json.decodeFromString(Bundle.serializer(), "{}").screensaver_caption_parts)
    }
}
