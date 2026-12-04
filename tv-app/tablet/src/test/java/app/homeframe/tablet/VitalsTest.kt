package app.homeframe.tablet

import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test

/** The tablet's vitals in its report (#123): what the Device health page reads. */
class VitalsTest {
    private fun report(vitals: Vitals?) = DeviceState(
        "on", 50, "0.20.0", null, false, null, true, null, null, null, null,
        LockdownMode.HOME_APP, true, vitals = vitals,
    ).toJson()

    @Test fun a_report_carries_wifi_storage_and_uptime() {
        val r = report(Vitals(wifiRssiDbm = -63, network = "wifi", storageFreeMb = 5123.456, uptimeS = 3600))
        assertEquals(JsonPrimitive(-63), r["wifi_rssi_dbm"])
        assertEquals(JsonPrimitive("wifi"), r["network"])
        assertEquals(JsonPrimitive(5123.5), r["disk_free_mb"])
        assertEquals(JsonPrimitive(3600L), r["uptime_s"])
    }

    @Test fun what_android_would_not_say_is_left_out() {
        val r = report(Vitals(wifiRssiDbm = -127, network = "cellular", storageFreeMb = null, uptimeS = null))
        for (k in listOf("wifi_rssi_dbm", "network", "disk_free_mb", "uptime_s")) assertFalse(k, r.containsKey(k))
        val none = report(null)
        assertFalse(none.containsKey("wifi_rssi_dbm"))
    }

    @Test fun a_signal_level_is_only_one_android_can_mean() {
        assertNull(Vitals.rssi(-127))
        assertNull(Vitals.rssi(0))
        assertNull(Vitals.rssi(null))
        assertEquals(-40, Vitals.rssi(-40))
    }

    @Test fun bytes_become_megabytes_to_a_tenth() {
        assertEquals(1.0, Vitals.megabytes(1_048_576L), 0.0)
        assertEquals(1536.0, Vitals.megabytes(1_610_612_736L), 0.0)
    }
}
