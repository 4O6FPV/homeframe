package app.homeframe.tablet

import app.homeframe.esphomeproto.api.voiceAssistantSetConfiguration
import app.homeframe.tablet.voice.SettingState
import app.homeframe.tablet.voice.StubVoiceInput
import app.homeframe.tablet.voice.StubVoiceOutput
import app.homeframe.tablet.voice.VoiceAssistant
import app.homeframe.tablet.voice.WakeWordModel
import app.homeframe.tablet.voice.stubWakeWordWithId
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class VoiceTest {
    private fun obj(s: String) = Json.parseToJsonElement(s).jsonObject

    @Test
    fun voice_is_off_until_the_server_says() {
        val cfg = AgentConfig()
        assertNull(cfg.voice)
        assertFalse(VoiceConfig.effective(cfg.voice, trial = false).enabled)
        // A heartbeat reply has no `voice`: what the config said stands.
        val on = cfg.merge(obj("""{"voice":{"enabled":true,"wake_word":"okay_nabu","second_wake_word":"hey_jarvis","name":null,"device_name":"homeframe-bedside"}}"""))
        assertTrue(on.voice!!.enabled)
        assertEquals("homeframe-bedside", on.voice!!.deviceName)
        assertEquals(listOf("okay_nabu", "hey_jarvis"), on.voice!!.wakeWords)
        assertTrue(on.merge(obj("""{"heartbeat_seconds":30}""")).voice!!.enabled)
    }

    @Test
    fun the_adb_trial_is_heard_only_from_a_server_that_says_nothing_of_voice() {
        // A server from before voice: the trial switch decides.
        assertTrue(VoiceConfig.effective(null, trial = true).enabled)
        // A server that serves voice decides, whatever the switch says.
        val off = VoiceConfig.from(obj("""{"enabled":false}"""))
        assertFalse(VoiceConfig.effective(off, trial = true).enabled)
    }

    @Test
    fun a_null_second_wake_word_is_none_and_bad_values_are_the_defaults() {
        val v = VoiceConfig.from(obj("""{"enabled":true,"wake_word":"hey_jarvis","second_wake_word":null}"""))
        assertEquals(listOf("hey_jarvis"), v.wakeWords)
        val bad = VoiceConfig.from(obj("""{"enabled":true,"wake_word":"Bad Word!","device_name":"Not A Name"}"""))
        assertEquals("okay_nabu", bad.wakeWord)
        assertNull(bad.deviceName)
        // The same word twice is one word.
        assertEquals(listOf("okay_nabu"), VoiceConfig(wakeWord = "okay_nabu", secondWakeWord = "okay_nabu").wakeWords)
    }

    @Test
    fun a_kid_or_guest_voice_is_noted_from_scoped_and_held_why() {
        // The backend's shapes (panels/android.py _with_state).
        val kid = VoiceConfig.from(obj("""{"enabled":true,"scoped":"kid"}"""))
        assertEquals("kid", kid.scoped)
        assertEquals(VoiceNote.KID, VoiceNote.of(kid))
        assertEquals(VoiceNote.GUEST, VoiceNote.of(VoiceConfig.from(obj("""{"enabled":true,"scoped":"guest"}"""))))
        val routing = VoiceConfig.from(obj("""{"enabled":false,"held_by":"kid","held_why":"routing"}"""))
        assertFalse(routing.enabled)
        assertEquals(VoiceNote.NOT_SET_UP, VoiceNote.of(routing))
        assertEquals(VoiceNote.PROFILE_OFF, VoiceNote.of(VoiceConfig.from(obj("""{"enabled":false,"held_by":"kid","held_why":"profile_off"}"""))))
        assertEquals(VoiceNote.ENDED, VoiceNote.of(VoiceConfig.from(obj("""{"enabled":false,"held_by":"guest","held_why":"ended"}"""))))
        // The house's own voice, an unknown word, or no config: nothing to say.
        assertNull(VoiceNote.of(VoiceConfig.from(obj("""{"enabled":true}"""))))
        assertNull(VoiceNote.of(VoiceConfig.from(obj("""{"enabled":true,"scoped":"admin","held_why":"later"}"""))))
        assertNull(VoiceNote.of(null))
        // A heartbeat reply with no `voice` keeps what the config said.
        val cfg = AgentConfig().merge(obj("""{"voice":{"enabled":true,"scoped":"guest"}}"""))
        assertEquals("guest", cfg.merge(obj("""{"heartbeat_seconds":30}""")).voice!!.scoped)
    }

    @Test
    fun the_page_event_carries_a_known_scope_only() {
        assertTrue(VoiceEvents.script(VoiceEvents.LISTENING, null, "kid").contains("\"scope\":\"kid\""))
        assertFalse(VoiceEvents.script(VoiceEvents.LISTENING, null, null).contains("scope"))
        assertFalse(VoiceEvents.script(VoiceEvents.LISTENING, null, "x');alert(1)//").contains("scope"))
    }

    @Test
    fun the_default_name_is_an_esphome_name() {
        assertEquals("homeframe-bedside", VoiceConfig.defaultName("bedside"))
        assertEquals("homeframe-guest-room", VoiceConfig.defaultName("Guest_Room"))
        assertEquals("homeframe-tablet", VoiceConfig.defaultName(""))
        assertTrue(VoiceConfig.defaultName("a".repeat(80)).length <= 31)
    }

    @Test
    fun home_assistants_choice_holds_until_the_server_changes_its_own() {
        val available = setOf("okay_nabu", "hey_jarvis", "alexa")
        val served = listOf("okay_nabu", "hey_jarvis")
        // First time: the server's.
        assertEquals(served, WakeWordPolicy.active(served, null, emptyList(), available))
        // Home Assistant picked alexa; the server says the same as before: alexa stays.
        assertEquals(listOf("alexa"), WakeWordPolicy.active(served, served, listOf("alexa"), available))
        // The server changed its choice: the server's wins.
        assertEquals(listOf("hey_jarvis"), WakeWordPolicy.active(listOf("hey_jarvis"), served, listOf("alexa"), available))
        // A word the tablet has no model for is dropped, never leaving none.
        assertEquals(listOf("okay_nabu"), WakeWordPolicy.active(listOf("nope", "okay_nabu"), null, emptyList(), available))
        assertEquals(listOf("alexa"), WakeWordPolicy.active(listOf("nope"), null, emptyList(), available))
    }

    @Test
    fun the_page_event_is_quoted_safely() {
        val js = VoiceEvents.script(VoiceEvents.THINKING, "turn on the \"lamp\"</script>'")
        assertTrue(js.contains("new CustomEvent('homeframe-voice',{detail:{\"state\":\"thinking\",\"text\":\"turn on the \\\"lamp\\\"</script>'\"}})"))
        assertFalse(VoiceEvents.script(VoiceEvents.IDLE, null).contains("text"))
        val timers = VoiceEvents.timersScript(listOf(VoiceEvents.TimerView("t1", "pasta", "running", 61, 600)))
        assertTrue(timers.contains("\"seconds_left\":61"))
    }

    @Test
    fun the_report_carries_the_satellite_only_while_it_runs() {
        val base = DeviceState("on", 100, "1", null, false, null, true, 50, true, 30.0, "good", LockdownMode.HOME_APP, true)
        assertFalse(base.toJson().containsKey("voice"))
        val on = base.copy(voice = VoiceReport("listening", true, false, 40)).toJson()["voice"]!!.jsonObject
        assertEquals("listening", on["state"]!!.toString().trim('"'))
        assertEquals("40", on["media_volume"].toString())
    }

    @Test
    fun a_wake_word_json_is_read_as_the_detector_needs() {
        val m = WakeWordModel.parse(
            """{"type":"micro","wake_word":"Okay Nabu","model":"okay_nabu.tflite","trained_languages":["en","nl"],
               "micro":{"probability_cutoff":0.85,"sliding_window_size":5}}""",
        )!!
        assertEquals("Okay Nabu", m.wake_word)
        assertEquals(0.85f, m.micro.probability_cutoff)
        assertEquals(listOf("en", "nl"), m.trained_languages)
        assertNull(WakeWordModel.parse("""{"type":"openwakeword","wake_word":"x","model":"x","micro":{"probability_cutoff":1,"sliding_window_size":1}}"""))
        assertNull(WakeWordModel.parse("not json"))
    }

    @Test
    fun home_assistant_reads_and_sets_the_wake_words() = runTest {
        val input = object : StubVoiceInput() {
            override suspend fun getAvailableWakeWords() = listOf(
                stubWakeWordWithId("okay_nabu", "Okay Nabu"),
                stubWakeWordWithId("hey_jarvis", "Hey Jarvis"),
                stubWakeWordWithId("alexa", "Alexa"),
            )
            override val activeWakeWords = SettingState(listOf("okay_nabu", "hey_jarvis"))
        }
        val assistant = VoiceAssistant(coroutineContext, input, StubVoiceOutput())
        val config = assistant.configuration()
        assertEquals(listOf("okay_nabu", "hey_jarvis", "alexa"), config.availableWakeWordsList.map { it.id })
        assertEquals("Hey Jarvis", config.availableWakeWordsList[1].wakeWord)
        assertEquals(listOf("okay_nabu", "hey_jarvis"), config.activeWakeWordsList)
        assertEquals(2, config.maxActiveWakeWords)
        assistant.handleMessage(voiceAssistantSetConfiguration { activeWakeWords += listOf("alexa", "unknown") })
        assertEquals(listOf("alexa"), input.activeWakeWords.value)
        // Nothing usable: the words stay as they were, never none.
        assistant.handleMessage(voiceAssistantSetConfiguration { activeWakeWords += listOf("unknown") })
        assertEquals(listOf("alexa"), input.activeWakeWords.value)
        assistant.close()
    }
}
