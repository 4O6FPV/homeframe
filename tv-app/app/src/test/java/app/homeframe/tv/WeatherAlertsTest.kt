package app.homeframe.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.ZoneOffset
import java.time.ZonedDateTime

/** The official weather alert's line (#240, WeatherAlerts.kt): made-up alerts, in the server's shape. */
class WeatherAlertsTest {
    private val words = WeatherAlerts.Words(
        severity = mapOf("extreme" to "Extreme", "severe" to "Severe", "moderate" to "Moderate", "minor" to "Minor"),
        until = "until %1\$s", more = "+%1\$d more",
    )
    private val now = ZonedDateTime.of(2026, 12, 11, 10, 0, 0, 0, ZoneOffset.UTC)
    private val storm = WeatherAlert("Winter Storm Warning", "Winter Storm Warning issued by NWS Example Office", "severe", "2026-12-11T14:00:00+00:00")
    private val wind = WeatherAlert("Wind Advisory", "Wind Advisory issued by NWS Example Office", "minor", "")
    private fun line(vararg alerts: WeatherAlert) =
        WeatherAlerts.line(alerts.toList(), words, now, time = { "%d:%02d".format(it.hour, it.minute) }, weekday = { it.dayOfWeek.name.take(3) })

    @Test fun saysWhatHowSevereUntilWhenAndHowManyMore() {
        assertEquals("Winter Storm Warning · Severe · until 14:00 · +1 more", line(storm, wind))
        assertEquals("Wind Advisory · Minor", line(wind))
    }

    @Test fun namesTheDayWhenItEndsOnAnother() {
        assertEquals("Winter Storm Warning · Severe · until SAT 6:30", line(storm.copy(until = "2026-12-12T06:30:00+00:00")))
        // the end is said in this TV's zone, whatever zone the service wrote it in
        assertEquals("Winter Storm Warning · Severe · until 14:00", line(storm.copy(until = "2026-12-11T09:00:00-05:00")))
    }

    @Test fun noLineWithNoAlertAndNoneOnceItHasEnded() {
        assertNull(line())
        assertNull(line(storm.copy(until = "2026-12-11T09:59:00+00:00")))
        assertNull(line(WeatherAlert()))
        // the next one leads once the first has ended
        assertEquals("Wind Advisory · Minor", line(storm.copy(until = "2026-12-11T09:00:00+00:00"), wind))
    }

    @Test fun anUnknownSeverityAndAnUnreadableEndAreLeftOut() {
        assertEquals("Flood Watch", line(WeatherAlert("Flood Watch", "", "unknown", "soon")))
        assertEquals("Heat Advisory issued", line(WeatherAlert("", "Heat Advisory issued", "", "")))
    }

    @Test fun onlySevereAndExtremeAreDrawnAsAnAlert() {
        assertTrue(WeatherAlerts.loud(listOf(storm), now))
        assertTrue(WeatherAlerts.loud(listOf(storm.copy(severity = "extreme")), now))
        assertFalse(WeatherAlerts.loud(listOf(wind, storm), now))
        assertFalse(WeatherAlerts.loud(emptyList(), now))
        assertFalse(WeatherAlerts.loud(listOf(storm.copy(until = "2026-12-11T09:00:00+00:00")), now))
    }

    @Test fun aBundleCarriesThemAndAnOlderServersHasNone() {
        val b = json.decodeFromString<Bundle>("""{"weather_alerts":[{"event":"Winter Storm Warning","severity":"severe",
            "headline":"Snow","until":"2026-12-11T14:00:00+00:00","later_field":1}]}""")
        assertEquals(listOf(WeatherAlert("Winter Storm Warning", "Snow", "severe", "2026-12-11T14:00:00+00:00")), b.weather_alerts)
        assertTrue(json.decodeFromString<Bundle>("{}").weather_alerts.isEmpty())
    }

    // --- the full text the weather screen opens (WeatherAlertUi.kt) ---

    @Test fun theFullTextIsReadInParagraphsWithItsListsKept() {
        val text = "* WHAT...Heavy snow expected.\nTotal accumulations of 8 to 12 inches.\n\n" +
            "* WHERE...Example County.\r\n* WHEN...Until 2 PM.\n\n\n  Travel could be   very difficult.  "
        assertEquals(listOf(
            "* WHAT...Heavy snow expected. Total accumulations of 8 to 12 inches.",
            "* WHERE...Example County.", "* WHEN...Until 2 PM.", "Travel could be very difficult.",
        ), WeatherAlerts.paragraphs(text))
        assertEquals(emptyList<String>(), WeatherAlerts.paragraphs("  \n "))
    }

    @Test fun anAlertWithoutTextHasNothingToOpen() {
        assertFalse(WeatherAlerts.hasText(storm))
        assertTrue(WeatherAlerts.hasText(storm.copy(description = "Heavy snow.")))
        assertTrue(WeatherAlerts.hasText(storm.copy(instruction = "Stay home.")))
    }

    @Test fun theReaderSaysHowSevereUntilWhenAndWhoSentIt() {
        fun about(a: WeatherAlert) = WeatherAlerts.about(a, words, "From %1\$s", now,
            time = { "%d:%02d".format(it.hour, it.minute) }, weekday = { it.dayOfWeek.name.take(3) })
        assertEquals("Severe · until 14:00 · From NWS Example Office", about(storm.copy(sender = "NWS Example Office")))
        assertEquals("Minor", about(wind))
        assertEquals("", about(WeatherAlert("Fog", severity = "unknown")))
    }

    @Test fun theServicesWordsKeepTheirOwnDirectionOnAScreenInAnother() {
        val lrm = "\u200E"; val rlm = "\u200F"
        // English on an Arabic TV: held left to right, its list mark first and its full stop last
        assertEquals("$lrm* WHAT...Heavy snow.$lrm", WeatherAlerts.directed("* WHAT...Heavy snow."))
        assertEquals("${rlm}تحذير من عاصفة.$rlm", WeatherAlerts.directed("تحذير من عاصفة."))
        assertEquals("* 12.", WeatherAlerts.directed("* 12."))
        assertEquals(false, WeatherAlerts.rightToLeft("12 ... Snow تحذير"))
        assertEquals(true, WeatherAlerts.rightToLeft("(تحذير) Snow"))
        assertNull(WeatherAlerts.rightToLeft("* 12 ..."))
    }
}
