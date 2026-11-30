package app.homeframe.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class TvVolumeTest {
    @Test fun aRouteNeedsAHubRemoteAndADevice() {
        assertFalse(TvVolume().enabled)                                         // not set: the box's own volume, as before
        assertFalse(TvVolume(entity_id = "media_player.bedroom_tv_2", device = "TCL TV").enabled)   // not a hub
        assertFalse(TvVolume(entity_id = "remote.bedroom_harmony_hub").enabled)
        val tv = TvVolume(entity_id = "remote.bedroom_harmony_hub", device = "TCL TV")
        assertTrue(tv.enabled)
        assertEquals(listOf("VolumeUp", "VolumeDown", "Mute"), listOf(tv.up, tv.down, tv.mute))
    }

    @Test fun theConfigReadsIt() {
        val json = kotlinx.serialization.json.Json { ignoreUnknownKeys = true }
        val cfg = json.decodeFromString(TvConfig.serializer(),
            """{"tv_volume": {"entity_id": "remote.bedroom_harmony_hub", "device": "TCL TV"}}""")
        assertTrue(cfg.tv_volume.enabled)
        assertFalse(json.decodeFromString(TvConfig.serializer(), "{}").tv_volume.enabled)
    }
}
