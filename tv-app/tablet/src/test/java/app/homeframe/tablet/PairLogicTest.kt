package app.homeframe.tablet

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PairLogicTest {
    @Test fun `a typed address becomes a base URL on the admin port`() {
        assertEquals("http://192.168.0.5:8080", PairLogic.normalise(" 192.168.0.5 "))
        assertEquals("http://homeframe.local:9000", PairLogic.normalise("homeframe.local:9000/"))
        assertEquals("https://hf.example.org", PairLogic.normalise("https://hf.example.org/panel"))
    }

    @Test fun `nonsense is not an address`() {
        assertNull(PairLogic.normalise(""))
        assertNull(PairLogic.normalise("a b"))
        assertNull(PairLogic.normalise("ftp://x"))
        assertNull(PairLogic.normalise("host:0"))
        assertNull(PairLogic.normalise("ho_st"))
    }

    @Test fun `the wait's answers`() {
        assertEquals(PairLogic.Wait.Waiting, PairLogic.parseWait("""{"status":"waiting"}"""))
        assertEquals(PairLogic.Wait.Expired, PairLogic.parseWait("""{"status":"expired"}"""))
        assertEquals(PairLogic.Wait.Paired("hall", "k", "d"),
            PairLogic.parseWait("""{"status":"paired","kind":"tablet","panel_id":"hall","token":"k","discovery_secret":"d"}"""))
    }

    @Test(expected = IllegalStateException::class)
    fun `paired without a key is refused`() { PairLogic.parseWait("""{"status":"paired","panel_id":"hall"}""") }

    @Test fun `the code is shown in two halves`() = assertEquals("XYZ KMN", PairLogic.spaced("XYZKMN"))

    // --- finding the server across networks, and the admin's QR code (#108) ---

    @Test fun `after the announcements the last server, the well-known names, then the search domains`() {
        assertEquals(
            listOf("http://192.0.2.10:8080", "http://homeframe.local:8080", "http://homeframe:8080",
                "http://homeframe.lan:8080", "http://homeframe.home.arpa:8080"),
            PairLogic.candidates("192.0.2.10:8080", listOf("lan", "home.arpa", "local", "lan")))
        assertEquals(listOf("http://homeframe.local:8080", "http://homeframe:8080"), PairLogic.candidates("", emptyList()))
        // Each once: a last server that is a well-known name is not asked twice
        assertEquals(2, PairLogic.candidates("http://homeframe.local:8080/", emptyList()).size)
    }

    @Test fun `search domains as Android gives them`() {
        assertEquals(listOf("lan", "home.arpa"), PairLogic.searchDomains("lan home.arpa. LAN"))
        assertEquals(emptyList<String>(), PairLogic.searchDomains(null))
        assertEquals(listOf("ok.example"), PairLogic.searchDomains("ok.example bad/name"))
    }

    @Test fun `only a Homeframe server's health counts`() {
        assertTrue(PairLogic.isHomeframe("""{"status":"ok","version":"0.15.0","build":"x","setup_complete":true,"ha":{}}"""))
        assertFalse(PairLogic.isHomeframe("""{"status":"ok"}"""))
        assertFalse(PairLogic.isHomeframe("<html>router login</html>"))
    }

    @Test fun `the admin's QR code is an address and an invite`() {
        val token = "AbCdEfGh_ij-KLmnopQRstuv"
        assertEquals(PairLogic.Scanned("http://192.0.2.10:8080", token),
            PairLogic.parseScan("http://192.0.2.10:8080/pair?invite=$token"))
        assertEquals(PairLogic.Scanned("https://home.example", token),
            PairLogic.parseScan(" https://home.example/pair?x=1&invite=$token#top "))
        // Just the address: still somewhere to ask for a code
        assertEquals(PairLogic.Scanned("http://homeframe.local:8080", null), PairLogic.parseScan("http://homeframe.local:8080/"))
        // A short or odd invite is dropped, the address kept
        assertEquals(PairLogic.Scanned("http://10.0.0.2:8080", null), PairLogic.parseScan("http://10.0.0.2:8080/pair?invite=short"))
    }

    @Test fun `codes that are not Homeframe's are refused`() {
        assertNull(PairLogic.parseScan("WIFI:S:home;T:WPA;P:secret;;"))
        assertNull(PairLogic.parseScan("https://example.com/some/page"))
        assertNull(PairLogic.parseScan("intent://pair#Intent;end"))
        assertNull(PairLogic.parseScan("http://bad host/pair"))
    }

    @Test fun `a phone is a phone`() {
        assertEquals("phone", PairLogic.formFor(411))
        assertEquals("tablet", PairLogic.formFor(800))
    }
}

