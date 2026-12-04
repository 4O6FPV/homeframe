package app.homeframe.tv

import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test

/** The TV's vitals in its heartbeat (#123): what the Device health page reads. */
class VitalsTest {
    @Test fun a_heartbeat_carries_the_vitals() {
        val r = buildJsonObject {
            Vitals(wifiRssiDbm = -70, network = "wifi", storageFreeMb = 2048.04, tempC = 61.5, uptimeS = 7200).putInto(this)
        }
        assertEquals(JsonPrimitive(-70), r["wifi_rssi_dbm"])
        assertEquals(JsonPrimitive("wifi"), r["network"])
        assertEquals(JsonPrimitive(2048.0), r["storage_free_mb"])
        assertEquals(JsonPrimitive(61.5), r["temp_c"])
        assertEquals(JsonPrimitive(7200L), r["uptime_s"])
    }

    @Test fun what_android_would_not_say_is_left_out() {
        val r = buildJsonObject { Vitals(wifiRssiDbm = -127, network = "vpn").putInto(this) }
        for (k in listOf("wifi_rssi_dbm", "network", "storage_free_mb", "temp_c", "uptime_s")) {
            assertFalse(k, r.containsKey(k))
        }
    }

    @Test fun a_thermal_zone_reads_in_degrees() {
        assertEquals(48.3, Vitals.celsius("48250\n")!!, 0.0)
        assertEquals(52.0, Vitals.celsius("52")!!, 0.0)
        assertNull(Vitals.celsius("255000"))
        assertNull(Vitals.celsius("n/a"))
        assertNull(Vitals.celsius(null))
    }

    @Test fun bytes_become_megabytes_to_a_tenth() {
        assertEquals(1.0, Vitals.megabytes(1_048_576L), 0.0)
    }
}
