package app.homeframe.tablet

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The app's own update from the server (#111): the offer, and whether to take it. */
class UpdatePolicyTest {
    private val sha = "ab".repeat(32)
    private fun answer(build: String) = Json.parseToJsonElement("""{"kind":"tablet","build":$build}""").jsonObject
    private fun build(vararg extra: Pair<String, String>): String {
        val fields = linkedMapOf(
            "package" to "\"app.homeframe.tablet\"", "version_code" to "1000180009", "version_name" to "\"0.18.0\"",
            "size" to "50210087", "sha256" to "\"$sha\"", "download" to "\"/api/agent/app-update/apk\"",
        )
        extra.forEach { (k, v) -> fields[k] = v }
        return fields.entries.joinToString(",", "{", "}") { "\"${it.key}\":${it.value}" }
    }

    @Test fun `the server's offer is read`() {
        val offer = UpdateOffer.parse(answer(build()))
        assertEquals(UpdateOffer("app.homeframe.tablet", 1_000_180_009, "0.18.0", 50_210_087, sha, "/api/agent/app-update/apk"), offer)
    }

    @Test fun `no build, or one that does not hold together, is no offer`() {
        assertNull(UpdateOffer.parse(answer("null")))
        assertNull(UpdateOffer.parse(null))
        assertNull(UpdateOffer.parse(answer(build("sha256" to "\"nothex\""))))
        assertNull(UpdateOffer.parse(answer(build("size" to "0"))))
        assertNull(UpdateOffer.parse(answer(build("size" to "${UpdateOffer.MAX_BYTES + 1}"))))
        assertNull(UpdateOffer.parse(answer(build("version_code" to "\"1000180009\""))))
        assertNull(UpdateOffer.parse(answer(build("download" to "\"https://elsewhere.example/app.apk\""))))
        assertNotNull(UpdateOffer.parse(answer(build("sha256" to "\"${sha.uppercase()}\""))))
    }

    @Test fun `only a newer build of this app is an update`() {
        val offer = UpdateOffer.parse(answer(build()))
        assertTrue(UpdatePolicy.isUpdate(offer, "app.homeframe.tablet", 1_000_170_009))
        assertFalse("the same version", UpdatePolicy.isUpdate(offer, "app.homeframe.tablet", 1_000_180_009))
        assertFalse("an older one on the server", UpdatePolicy.isUpdate(offer, "app.homeframe.tablet", 1_000_190_009))
        assertFalse("another app's build", UpdatePolicy.isUpdate(offer, "app.homeframe.tv", 1))
        assertFalse(UpdatePolicy.isUpdate(null, "app.homeframe.tablet", 1))
    }

    @Test fun `the key goes only to the server that answered`() {
        assertEquals("http://192.0.2.10:8080/api/agent/app-update/apk",
            UpdatePolicy.downloadUrl("http://192.0.2.10:8080/", "/api/agent/app-update/apk"))
        assertNull(UpdatePolicy.downloadUrl("http://192.0.2.10:8080", "//evil.example/x.apk"))
        assertNull(UpdatePolicy.downloadUrl("http://192.0.2.10:8080", "https://evil.example/x.apk"))
        assertNull(UpdatePolicy.downloadUrl("http://192.0.2.10:8080", "api/agent/app-update/apk"))
        assertNull(UpdatePolicy.downloadUrl("http://192.0.2.10:8080", "/\\evil.example"))
        assertNull(UpdatePolicy.downloadUrl("", "/api/agent/app-update/apk"))
    }

    @Test fun `only a build signed by this app's key installs`() {
        val ours = setOf("11".repeat(32))
        assertTrue(UpdatePolicy.sameSigner(ours, ours))
        assertFalse("another key", UpdatePolicy.sameSigner(ours, setOf("22".repeat(32))))
        assertFalse("unknown is never the same", UpdatePolicy.sameSigner(emptySet(), emptySet()))
        assertFalse(UpdatePolicy.sameSigner(ours, emptySet()))
        // A rotated key whose lineage names ours is the same publisher.
        assertTrue(UpdatePolicy.sameSigner(ours, setOf("33".repeat(32)), listOf("11".repeat(32), "33".repeat(32))))
        assertFalse(UpdatePolicy.sameSigner(ours, setOf("33".repeat(32)), listOf("44".repeat(32), "33".repeat(32))))
    }

    @Test fun `the downloaded APK must be the offered version of this app`() {
        val offer = UpdateOffer.parse(answer(build()))!!
        assertTrue(UpdatePolicy.archiveMatches(offer, "app.homeframe.tablet", 1_000_180_009, "app.homeframe.tablet", 1_000_170_009))
        assertFalse(UpdatePolicy.archiveMatches(offer, "app.homeframe.tv", 1_000_180_009, "app.homeframe.tablet", 1_000_170_009))
        assertFalse(UpdatePolicy.archiveMatches(offer, "app.homeframe.tablet", 1_000_170_009, "app.homeframe.tablet", 1_000_170_009))
        assertFalse(UpdatePolicy.archiveMatches(offer, "app.homeframe.tablet", null, "app.homeframe.tablet", 1))
    }

    @Test fun `the closed app asks every few hours and says each version once`() {
        val now = 10 * UpdatePolicy.CHECK_EVERY_MS
        assertTrue(UpdatePolicy.due(now, 0))
        assertFalse(UpdatePolicy.due(now, now - 60_000))
        assertTrue(UpdatePolicy.due(now, now - UpdatePolicy.CHECK_EVERY_MS))
        assertTrue("the clock went back", UpdatePolicy.due(now, now + 60_000))
        val offer = UpdateOffer.parse(answer(build()))!!
        assertTrue(UpdatePolicy.shouldNotify(offer, 0))
        assertFalse(UpdatePolicy.shouldNotify(offer, 1_000_180_009))
    }

    @Test fun `what the person reads`() {
        assertEquals("48 MB", UpdatePolicy.megabytes(50_210_087))
        assertEquals("1 MB", UpdatePolicy.megabytes(10))
        assertEquals(50, UpdatePolicy.percent(50, 100))
        assertEquals(0, UpdatePolicy.percent(5, 0))
        assertEquals("The update was canceled.", UpdatePolicy.failure(UpdatePolicy.STATUS_FAILURE_ABORTED, null))
        assertEquals("The update did not install: INSTALL_FAILED_X", UpdatePolicy.failure(1, "INSTALL_FAILED_X"))
        assertEquals("The update did not install.", UpdatePolicy.failure(1, ""))
    }
}
