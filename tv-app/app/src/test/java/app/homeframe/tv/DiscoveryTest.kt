package app.homeframe.tv

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Test

class DiscoveryTest {
    // The server's side (backend/homeframe/core/discovery.py `proof`) computed in Python:
    // hmac.new(b"s3cret", b"ab" * 16 + b"\n192.0.2.10:8520", sha256).hexdigest()
    private val serverSays = "4b391144a1f42ee9efeffcc246d08c69ddf212b8f426be736ceaf41b51a43b9f"

    @Test fun the_proof_matches_the_servers() {
        assertEquals(serverSays, Discovery.expectedProof("s3cret", "ab".repeat(16), "192.0.2.10:8520"))
    }

    @Test fun a_proof_for_another_address_does_not_match() {
        assertNotEquals(serverSays, Discovery.expectedProof("s3cret", "ab".repeat(16), "192.0.2.11:8520"))
    }

    @Test fun the_tv_port_from_the_announcement_wins() {
        assertEquals("http://192.0.2.10:8520", Discovery.baseUrl("192.0.2.10", 8080, "8520"))
        assertEquals("http://192.0.2.10:8080", Discovery.baseUrl("192.0.2.10", 8080, null))
    }

    @Test fun nonces_are_32_hex_characters() {
        val n = Discovery.newNonce()
        assertEquals(32, n.length)
        assert(n.all { it in '0'..'9' || it in 'a'..'f' })
    }
}
