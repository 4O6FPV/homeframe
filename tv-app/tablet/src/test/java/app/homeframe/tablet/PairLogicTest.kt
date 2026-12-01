package app.homeframe.tablet

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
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
}
