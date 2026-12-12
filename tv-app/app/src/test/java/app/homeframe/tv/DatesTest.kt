package app.homeframe.tv

import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime
import java.util.Locale
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Dates and times in the TV's language (#95), not US English's patterns everywhere. */
class DatesTest {
    private val thursday = LocalDate.of(2026, 12, 3)
    private val afternoon = LocalTime.of(15, 5)
    private fun loc(tag: String) = Locale.forLanguageTag(tag)

    @Test fun theDayAndDateIsTheLanguagesWithoutTheYear() {
        assertEquals("Thursday, December 3", Dates.dayDate(loc("en-US")).format(thursday))
        // day before month; the comma after the weekday is the CLDR version's (JDK 17 has one, newer ones not)
        assertEquals("Thursday 3 December", Dates.dayDate(loc("en-GB")).format(thursday).replace(",", ""))
        assertEquals("Donnerstag, 3. Dezember", Dates.dayDate(loc("de-DE")).format(thursday))
        assertEquals("jeudi 3 décembre", Dates.dayDate(loc("fr-FR")).format(thursday))
        for (tag in listOf("en-US", "en-GB", "de-DE", "fr-FR", "es-ES", "ru-RU", "ja-JP", "ar", "ar-EG")) {
            val text = Dates.dayDate(loc(tag)).format(thursday)
            assertFalse("$tag: $text", text.contains("2026") || text.contains("٢٠٢٦"))
            assertFalse("$tag: ${Dates.dayDatePattern(loc(tag))}", Dates.dayDatePattern(loc(tag)).contains('y'))
        }
        // Spanish keeps its "de" between day and month, and drops the one before the year
        assertEquals("jueves, 3 de diciembre", Dates.dayDate(loc("es-ES")).format(thursday))
        assertEquals("12月3日木曜日", Dates.dayDate(loc("ja-JP")).format(thursday))
    }

    @Test fun theDayAndMonthAloneSitUnderAWeekday() {
        assertEquals("December 3", Dates.monthDay(loc("en-US")).format(thursday))
        assertEquals("3. Dezember", Dates.monthDay(loc("de-DE")).format(thursday))
        assertEquals("3 de diciembre", Dates.monthDay(loc("es-ES")).format(thursday))
        for (tag in listOf("en-US", "en-GB", "fr-FR", "ja-JP", "ar")) {
            val p = Dates.monthDayPattern(loc(tag))
            assertFalse("$tag: $p", p.contains('E') || p.contains('y'))
        }
    }

    @Test fun arabicHasItsOwnWordsAndDigits() {
        val text = Dates.dayDate(loc("ar")).format(thursday)
        assertTrue(text, text.startsWith("الخميس"))
        assertTrue(text, text.contains("ديسمبر"))
        // Western digits where the tag asks for them
        assertTrue(Dates.dayDate(loc("ar-u-nu-latn")).format(thursday).contains("3"))
    }

    @Test fun theClockIsTwelveOrTwentyFourHourAsTheTvSays() {
        assertEquals("3:05", Dates.clock(loc("en-US"), true).format(afternoon))
        assertEquals("15:05", Dates.clock(loc("en-GB"), false).format(afternoon))
        assertEquals("3:05 PM", Dates.time(loc("en-US"), true).format(afternoon).replace(' ', ' '))
        assertEquals("15:05", Dates.time(loc("en-GB"), false).format(afternoon))
        // the house's choice over the language's: a 24-hour US TV, a 12-hour British one
        assertEquals("15:05", Dates.time(loc("en-US"), false).format(afternoon))
        assertEquals("3:05 pm", Dates.time(loc("en-GB"), true).format(afternoon).replace(' ', ' ').lowercase())
        assertEquals("HH:mm", Dates.timePattern(loc("de-DE"), false))
    }

    @Test fun aForecastHourIsShort() {
        assertEquals("3 PM", Dates.hour(loc("en-US"), true).format(afternoon).replace(' ', ' '))
        assertEquals("15:05", Dates.hour(loc("en-GB"), false).format(afternoon))
        assertFalse(Dates.hourPattern(loc("ar"), true).contains('m'))
    }

    @Test fun theWeekdayIsInTheLanguage() {
        val at = LocalDateTime.of(2026, 12, 3, 9, 0)
        assertEquals("Thursday", Dates.weekday(loc("en-GB")).format(at))
        assertEquals("Donnerstag", Dates.weekday(loc("de")).format(at))
        assertEquals("الخميس", Dates.weekday(loc("ar")).format(at))
    }

    @Test fun patternsSplitIntoFieldsAndLiterals() {
        assertEquals(listOf("EEEE", ", ", "d", " ", "'de'", " ", "MMMM"), Dates.tokens("EEEE, d 'de' MMMM"))
        assertEquals(listOf("y", "年", "M", "月", "d", "日", "EEEE"), Dates.tokens("y年M月d日EEEE"))
    }
}
