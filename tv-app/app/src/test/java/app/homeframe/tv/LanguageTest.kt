package app.homeframe.tv

import java.util.Locale
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

/** A TV follows its screen's language (#95): which locale it applies, and the units that gives. */
class LanguageTest {
    private val us = Locale.US

    @Test fun theChosenLanguageIsTheAppsOwn() {
        assertEquals("ar", Lang.tag(ScreenLanguage(locale = "ar")))
        assertEquals(Locale.forLanguageTag("en-GB"), Lang.locale(ScreenLanguage(locale = "en-GB"), device = us))
        assertEquals("ar-EG", Lang.locale(ScreenLanguage(locale = "ar-EG"), device = us).toLanguageTag())
    }

    @Test fun autoAndAnOlderServerFollowTheDevice() {
        assertEquals("", Lang.tag(ScreenLanguage(locale = "auto")))
        assertEquals("", Lang.tag(ScreenLanguage()))      // a server too old to send one
        val device = Locale.forLanguageTag("fr-FR")
        assertSame(device, Lang.locale(ScreenLanguage(locale = "auto"), device))
        assertSame(device, Lang.locale(ScreenLanguage(), device))
    }

    @Test fun arabicIsRightToLeft() {
        assertTrue(Lang.rtl(Locale.forLanguageTag("ar")))
        assertTrue(Lang.rtl(Locale.forLanguageTag("ar-u-nu-latn")))
        assertTrue(Lang.rtl(Locale.forLanguageTag("he-IL")))
        assertFalse(Lang.rtl(Locale.forLanguageTag("en-GB")))
    }

    @Test fun unitsFollowTheLanguageWhereTheHouseLeftThem() {
        val follow = ScreenLanguage()
        assertEquals(Units("F", "mi", true), Lang.units(follow, us))
        assertEquals("imperial", Lang.units(follow, us).weather)
        assertEquals(Units("C", "km", false), Lang.units(follow, Locale.forLanguageTag("en-GB")))
        assertEquals("metric", Lang.units(follow, Locale.forLanguageTag("en-GB")).weather)
        // Arabic: Celsius and kilometers, and Intl's 12-hour clock
        assertEquals(Units("C", "km", true), Lang.units(follow, Locale.forLanguageTag("ar")))
        assertEquals(Units("C", "km", false), Lang.units(follow, Locale.forLanguageTag("de-DE")))
        // a bare "en" reads as the US
        assertEquals(Units("F", "mi", true), Lang.units(follow, Locale.forLanguageTag("en")))
    }

    @Test fun unitsTheHouseChoseWin() {
        val chosen = ScreenLanguage(locale = "en-GB", temperature_unit = "F", units_follow_language = false,
            distance_unit = "mi", distance_follows_language = false, hour12 = true, hour12_follows_language = false)
        assertEquals(Units("F", "mi", true), Lang.units(chosen, Locale.forLanguageTag("en-GB")))
    }

    private val usWeather = Weather("sunny", temp = 68.0, today = ForecastDay("sunny", 77.0, 59.0, 10),
        days = listOf(ForecastDay("sunny", 77.0, 59.0, 10)), hours = listOf(ForecastDay("sunny", 50.0, null, 0)),
        feelsLike = 32.0, wind = 10.0, windUnit = "mph")

    @Test fun weatherThatFollowsTheLanguageIsConverted() {
        val attrs = mapOf<String, Any?>("temperature_unit" to "°F", "units_follow_language" to true)
        val w = WeatherUnits.forScreen(usWeather, attrs, "metric")
        assertEquals(20.0, w.temp!!, 0.01)
        assertEquals(0.0, w.feelsLike!!, 0.01)
        assertEquals(25.0, w.today!!.high!!, 0.01)
        assertEquals(15.0, w.days[0].low!!, 0.01)
        assertEquals(10.0, w.hours[0].high!!, 0.01)
        assertEquals(16.1, w.wind!!, 0.01)
        assertEquals("km/h", w.windUnit)
        // and back
        val back = WeatherUnits.convert(w, "metric", "imperial")
        assertEquals(68.0, back.temp!!, 0.01)
        assertEquals("mph", back.windUnit)
    }

    @Test fun weatherTheHouseChoseOrHomeAssistantsIsLeftAlone() {
        assertSame(usWeather, WeatherUnits.forScreen(usWeather, mapOf("temperature_unit" to "°F"), "metric"))
        assertSame(usWeather, WeatherUnits.forScreen(usWeather,
            mapOf("temperature_unit" to "°F", "units_follow_language" to false), "metric"))
        assertSame(usWeather, WeatherUnits.forScreen(usWeather,
            mapOf("temperature_unit" to "°F", "units_follow_language" to true), "imperial"))
        assertSame(usWeather, WeatherUnits.forScreen(usWeather, null, "metric"))
    }
}
