package app.homeframe.tv

import org.junit.Assert.assertEquals
import org.junit.Test

/** Voice search's answers from the server (backend api/voice.py), as the TV reads them. */
class VoiceSearchTest {
    @Test fun theWordsComeBackTrimmed() {
        assertEquals(VoiceSearch.Heard.Words("blue in green"),
            VoiceSearch.parse(200, """{"text": "  blue in green ", "room": "den"}"""))
    }

    @Test fun emptyWordsAreNothingHeard() {
        assertEquals("nothing_heard", (VoiceSearch.parse(200, """{"text": ""}""") as VoiceSearch.Heard.Failed).code)
    }

    @Test fun theServersReasonIsWhatTheScreenSays() {
        val busy = VoiceSearch.parse(409, """{"detail": {"error": "The speaker is busy. Try again in a moment", "code": "busy"}}""")
        assertEquals(VoiceSearch.Heard.Failed("The speaker is busy. Try again in a moment", "busy"), busy)
        val none = VoiceSearch.parse(422, """{"detail": {"error": "Didn't catch that", "code": "nothing_heard"}}""")
        assertEquals("Didn't catch that", (none as VoiceSearch.Heard.Failed).message)
    }

    @Test fun aCancelledListenIsStoppedNotAnError() {
        assertEquals(VoiceSearch.Heard.Stopped, VoiceSearch.parse(409, """{"detail": {"error": "Stopped listening", "code": "cancelled"}}""")) // the server's code; us-spelling: ignore
    }

    @Test fun aBodyThatIsNotJsonIsAPlainFailure() {
        assertEquals("failed", (VoiceSearch.parse(502, "Bad Gateway") as VoiceSearch.Heard.Failed).code)
        assertEquals("failed", (VoiceSearch.parse(200, null) as VoiceSearch.Heard.Failed).code)
    }
}
