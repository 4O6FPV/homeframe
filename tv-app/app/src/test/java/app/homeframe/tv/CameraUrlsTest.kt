package app.homeframe.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class CameraUrlsTest {
    @Test fun addressesComeFromTheHubsFrigateConnection() {
        assertEquals("http://nvr.example:5000/api/porch/latest.webp?h=480",
            CameraUrls.snapshot("http://nvr.example:5000/api", "porch", 480))
        assertEquals("http://nvr.example:5000/api/porch/latest.webp?h=360",
            CameraUrls.snapshot("http://nvr.example:5000/api/", "porch", 360))
        assertEquals("rtsp://nvr.example:8554/porch_sub", CameraUrls.stream("rtsp://nvr.example:8554", "porch", "_sub"))
        assertEquals("http://nvr.example:5000/api/events?limit=60", CameraUrls.events("http://nvr.example:5000/api", 60))
    }

    @Test fun noAddressMeansNoCameraConnectionNotAGuess() {
        assertNull(CameraUrls.snapshot("", "porch", 480))
        assertNull(CameraUrls.snapshot("  ", "porch", 480))
        assertNull(CameraUrls.stream("", "porch", "_tv"))
        assertNull(CameraUrls.events("", 60))
    }

    @Test fun aRelativeBaseIsTheHubs() {
        // A Frigate that needs a sign-in is read through the hub, which sends its own path.
        val was = CameraUrls.hub
        CameraUrls.hub = { "http://hub.example:8520" }
        try {
            assertEquals("http://hub.example:8520/api/tv/frigate/porch/latest.webp?h=360",
                CameraUrls.snapshot("/api/tv/frigate", "porch", 360))
            assertEquals("http://hub.example:8520/api/tv/frigate/events?limit=60",
                CameraUrls.events("/api/tv/frigate", 60))
            CameraUrls.hub = { "" }
            assertNull(CameraUrls.snapshot("/api/tv/frigate", "porch", 360))
        } finally { CameraUrls.hub = was }
    }

    @Test fun theStreamCarriesGo2rtcsLogin() {
        assertEquals("rtsp://tv:p%40ss@nvr.example:18554/porch_tv",
            CameraUrls.stream("rtsp://tv:p%40ss@nvr.example:18554", "porch", "_tv"))
    }

    @Test fun aConfigCarriesWhyThereAreNoCameras() {
        val cfg = json.decodeFromString<Bundle>("""{"config":{"camera_message":"Cameras need Frigate"}}""").config
        assertEquals("Cameras need Frigate", cfg.camera_message)
    }

    @Test fun theHubsReasonIsWordedHereByItsKey() {
        val cfg = json.decodeFromString<Bundle>(
            """{"config":{"camera_message":"Cameras need Frigate","camera_message_key":"no_frigate"}}""").config
        assertEquals("no_frigate", cfg.camera_message_key)
        assertEquals(CameraReason.Pick.NEED_FRIGATE, CameraReason.pick(cfg.camera_message_key, cfg.camera_message))
        // an older hub: its words; a reason this app does not know: its words too; none: the TV's own
        assertEquals(CameraReason.Pick.HUBS_WORDS, CameraReason.pick("", "Cameras need Frigate"))
        assertEquals(CameraReason.Pick.HUBS_WORDS, CameraReason.pick("later_reason", "Something new"))
        assertEquals(CameraReason.Pick.NO_CONNECTION, CameraReason.pick("", ""))
    }

    @Test fun aConfigWithoutAddressesHasNone() {
        val cfg = json.decodeFromString<Bundle>("""{"config":{"cameras":["porch"]}}""").config
        assertEquals("", cfg.camera_snapshot_base)
        assertEquals("", cfg.camera_stream_base)
    }
}
