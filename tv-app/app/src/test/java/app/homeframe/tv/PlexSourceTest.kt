package app.homeframe.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** The publisher's Plex rows and artwork moved from Home Assistant's public www to the hub. */
class PlexSourceTest {
    private val hub = "http://hub.example:8520"
    private val ha = "http://ha.example:8123"

    @Test fun `hub paths go to the hub`() {
        assertEquals("$hub/plex/image/12/poster", PlexSource.url("/plex/image/12/poster", hub, ha))
        assertEquals("$hub/api/tv/plex/feed/new", PlexSource.url("/api/tv/plex/feed/new", hub, ha))
    }

    @Test fun `the old files are still Home Assistant's`() {
        assertEquals("$ha/local/homeframe/posters/12.jpg", PlexSource.url("/local/homeframe/posters/12.jpg", hub, ha))
    }

    @Test fun `a full url is left alone`() {
        assertEquals("$hub/plex/poster/3", PlexSource.url("$hub/plex/poster/3", hub, ha))
    }

    @Test fun `only a hub request carries the tv token`() {
        assertEquals("tok", PlexSource.request("/api/tv/plex/feed/rows", hub, ha, "tok").header("x-device-token"))
        assertNull(PlexSource.request("/local/homeframe/plex_rows.json", hub, ha, "tok").header("x-device-token"))
    }
}
