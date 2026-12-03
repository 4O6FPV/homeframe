package app.homeframe.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PairLogicTest {
    @Test fun `a typed address becomes a base URL on the admin port`() {
        assertEquals("http://192.168.0.5:8080", PairLogic.normalise(" 192.168.0.5 "))
        assertEquals("http://homeframe.local:9000", PairLogic.normalise("homeframe.local:9000/"))
        assertEquals("http://10.0.0.2:8080", PairLogic.normalise("http://10.0.0.2:8080/admin"))
        assertEquals("https://hf.example.org", PairLogic.normalise("https://hf.example.org"))
    }

    @Test fun `nonsense is not an address`() {
        assertNull(PairLogic.normalise(""))
        assertNull(PairLogic.normalise("two words"))
        assertNull(PairLogic.normalise("ftp://x"))
        assertNull(PairLogic.normalise(":8080"))
        assertNull(PairLogic.normalise("host:99999"))
        assertNull(PairLogic.normalise("ho\$t"))
    }

    @Test fun `the hub is the server's answer, else the paired host on the TV port`() {
        assertEquals("http://192.168.0.5:8520", PairLogic.hubUrl("http://192.168.0.5:8520/", "http://x:8080", 1))
        assertEquals("http://192.168.0.5:8521", PairLogic.hubUrl("", "http://192.168.0.5:8080", 8521))
        assertEquals("http://192.168.0.5:8520", PairLogic.hubUrl("", "http://192.168.0.5:8080", null))
        assertEquals("https://hf.example.org:8520", PairLogic.hubUrl("", "https://hf.example.org", null))
    }

    @Test fun `the wait's three answers`() {
        assertEquals(PairLogic.Wait.Waiting, PairLogic.parseWait("""{"status":"waiting"}"""))
        assertEquals(PairLogic.Wait.Expired, PairLogic.parseWait("""{"status":"expired"}"""))
        val paired = PairLogic.parseWait(
            """{"status":"paired","kind":"tv","tv_id":"den-tv","room":"den","token":"k","hub_url":"",""" +
                """"ha_url":"http://ha:8123","ha_token":"h","discovery_secret":"d"}""")
        assertTrue(paired is PairLogic.Wait.Paired)
        val d = (paired as PairLogic.Wait.Paired).delivery
        assertEquals("den", d.room); assertEquals("k", d.token); assertEquals("d", d.discoverySecret)
    }

    @Test(expected = IllegalStateException::class)
    fun `paired without a key is refused`() { PairLogic.parseWait("""{"status":"paired","room":"den"}""") }

    @Test fun `the code is shown in two halves`() {
        assertEquals("ABC DEF", PairLogic.spaced("ABCDEF"))
        assertEquals("ABC DEF", PairLogic.spaced("ABC DEF"))
    }

    // --- finding the server across networks (#108) ---

    @Test fun `after the announcements, the last server, the well-known names, then the search domains`() {
        assertEquals(
            listOf("http://192.0.2.10:8080", "http://homeframe.local:8080", "http://homeframe:8080", "http://homeframe.lan:8080"),
            PairLogic.candidates("http://192.0.2.10:8080/", PairLogic.searchDomains("lan. local")))
        assertEquals(listOf("http://homeframe.local:8080", "http://homeframe:8080"), PairLogic.candidates("", emptyList()))
    }

    @Test fun `only a Homeframe server's health counts`() {
        assertEquals(true, PairLogic.isHomeframe("""{"status":"ok","version":"0.15.0","setup_complete":true}"""))
        assertEquals(false, PairLogic.isHomeframe("""{"status":"ok"}"""))
        assertEquals(false, PairLogic.isHomeframe("not json"))
    }
}

