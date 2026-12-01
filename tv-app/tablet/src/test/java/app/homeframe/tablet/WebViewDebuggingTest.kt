package app.homeframe.tablet

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * WebView debugging (Chrome DevTools on the board) is off in a release build unless the
 * server turned it on over ADB (docs/TABLET-APP.md, Install and update).
 */
class WebViewDebuggingTest {
    @Test fun a_release_build_is_inspectable_only_when_the_server_said_so() {
        assertFalse(Policy.webViewDebugging(debugBuild = false, enabledOverAdb = false))
        assertTrue(Policy.webViewDebugging(debugBuild = false, enabledOverAdb = true))
        assertTrue(Policy.webViewDebugging(debugBuild = true, enabledOverAdb = false))
    }

    /** A lint of the sources: every switch goes through the policy, none is a bare `true`. */
    @Test fun every_switch_of_webview_debugging_goes_through_the_policy() {
        // Every source set (main and the flavors), not the tests.
        val calls = File("src").walk()
            .filter { it.isFile && (it.extension == "kt" || it.extension == "java") }
            .filterNot { it.path.startsWith("src${File.separator}test") }
            .flatMap { file ->
                Regex("""setWebContentsDebuggingEnabled\s*\(([^)]*\))""").findAll(file.readText())
                    .map { file.name to it.groupValues[1].replace(Regex("""\s+"""), "") }
            }
            .toList()
        assertTrue("no call found: is this test still looking in the right place?", calls.isNotEmpty())
        for ((file, argument) in calls) {
            assertEquals(
                "$file switches WebView debugging without the policy",
                "Policy.webViewDebugging(BuildConfig.DEBUG,Prefs.webViewDebug)",
                argument,
            )
        }
    }
}
