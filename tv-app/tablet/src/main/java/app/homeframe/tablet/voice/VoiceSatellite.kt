package app.homeframe.tablet.voice

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.media.AudioManager
import android.net.wifi.WifiManager
import android.os.Build
import android.os.PowerManager
import androidx.media3.common.C
import app.homeframe.esphomeproto.api.MediaPlayerState
import app.homeframe.esphomeproto.api.VoiceAssistantFeature
import app.homeframe.esphomeproto.api.deviceInfoResponse
import app.homeframe.tablet.BuildConfig
import app.homeframe.tablet.MediaVolume
import app.homeframe.tablet.Panel
import app.homeframe.tablet.Prefs
import app.homeframe.tablet.SleepPlayer
import app.homeframe.tablet.VoiceConfig
import app.homeframe.tablet.VoiceEvents
import app.homeframe.tablet.VoiceReport
import app.homeframe.tablet.WakeWordPolicy
import app.homeframe.tablet.speaker.SpeakerFocus
import kotlinx.coroutines.CoroutineExceptionHandler
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.launchIn
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlin.math.roundToInt
import kotlin.random.Random

/**
 * The tablet as a Home Assistant voice satellite (docs/TABLET-APP.md, Voice
 * satellite): an ESPHome native API device on port 6053, the way a Voice PE is one,
 * built from Ava's satellite (third_party/ava). Off unless the server's `voice`
 * says on, or its `speaker` does (#85): then the device runs for its media player
 * alone, with no voice assistant and no microphone, so Home Assistant can play
 * announcements, chimes and links on the tablet. Or for the Bluetooth proxy alone
 * (#241, the served `bluetooth_proxy`), with neither. The agent service drives it
 * ([follow], [micAllowed]); all of it runs on the main thread except the
 * microphone loop.
 *
 * Around Ava's satellite, the tablet's part: the page hears the state as a
 * `homeframe-voice` event and the wake word as a `homeframe-sensed` wake, the
 * screen wakes on the wake word, the sleep sound is ducked while it listens or
 * speaks, and the media player's volume is the tablet's media stream.
 */
@SuppressLint("StaticFieldLeak") // only the application context is held
object VoiceSatellite {
    private val scope = CoroutineScope(
        SupervisorJob() + Dispatchers.Main.immediate + CoroutineExceptionHandler { _, e -> VLog.e("voice satellite failed", e) },
    )
    private var app: Context? = null
    private var device: EspHomeDevice? = null
    private var output: VoiceOutputImpl? = null
    private var deviceJob: Job? = null
    private var nsd: EspHomeNsd? = null
    private var runningName: String? = null
    private var wakeLock: PowerManager.WakeLock? = null
    private var wifiLock: WifiManager.WifiLock? = null

    private var activeWakeWords: SettingState<List<String>>? = null
    private val micAllowed = MutableStateFlow(false)
    private val volume = MutableStateFlow(0f)
    private val streamMuted = MutableStateFlow(false)

    /** Mic mute (Home Assistant's switch); kept across restarts. */
    private val micMuted by lazy { SettingState(Prefs.voiceMicMuted) { Prefs.voiceMicMuted = it; onMicChange?.invoke() } }
    private val wakeSound by lazy { SettingState(Prefs.voiceWakeSound) { Prefs.voiceWakeSound = it } }

    /** The service's: the microphone's foreground-service type may have to change. */
    @Volatile var onMicChange: (() -> Unit)? = null

    @Volatile private var pageState: String = VoiceEvents.IDLE
    @Volatile private var pageText: String? = null
    /** `kid` or `guest` while the served voice is scoped: the pill's tag (#109). */
    @Volatile private var pageScope: String? = null
    @Volatile private var connected = false

    val running: Boolean get() = device != null

    /**
     * What the ESPHome device is for: the voice satellite (its media player too), or the
     * media player alone, for a tablet used as a speaker with its voice off (#85).
     */
    private enum class Mode { VOICE, MEDIA, PROXY }
    private var runningMode: Mode? = null
    private var runningProxy = false
    private var proxy: BluetoothProxy? = null

    /** Whether the microphone should be open now (on, not muted, allowed to record). */
    fun wantsMic(ctx: Context): Boolean = running && runningMode == Mode.VOICE && !micMuted.value && permitted(ctx)

    fun permitted(ctx: Context) = ctx.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED

    /** Android lets the microphone run off screen: the service holds the microphone type. */
    fun micAllowed(allowed: Boolean) { micAllowed.value = allowed }

    /** An intercom call has the microphone: no wake word until it ends. */
    private val intercomHolds = MutableStateFlow(false)
    fun intercomHolds(on: Boolean) { intercomHolds.value = on }

    /**
     * The served `voice`, after every config read; [speaker]: the tablet is a speaker
     * (the served `speaker`), so the device runs for its media player even with the
     * voice off.
     */
    fun follow(ctx: Context, cfg: VoiceConfig, speaker: Boolean = false, bluetoothProxy: Boolean = false) {
        app = ctx.applicationContext
        pageScope = cfg.scoped
        // Read by the detector on every window: a change applies to the next one (#275).
        WakeSensitivity.level = cfg.sensitivity
        scope.launch { apply(ctx.applicationContext, cfg, speaker, bluetoothProxy) }
    }

    fun stop() { scope.launch { shutdown() } }

    /** The served levels changed (MediaVolume.follow): a playing announcement takes its new gain. */
    fun levelsChanged() { scope.launch { output?.levelsChanged() } }

    private suspend fun apply(ctx: Context, cfg: VoiceConfig, speaker: Boolean, bluetoothProxy: Boolean) {
        val mode = when {
            cfg.enabled -> Mode.VOICE
            speaker -> Mode.MEDIA
            bluetoothProxy -> Mode.PROXY
            else -> { shutdown(); return }
        }
        val name = cfg.deviceName ?: VoiceConfig.defaultName(Prefs.panelId)
        // Home Assistant reads what a device offers when it connects: a new mode is a new start.
        if (device != null && (name != runningName || mode != runningMode || bluetoothProxy != runningProxy)) shutdown()
        if (device == null) start(ctx, name, mode, bluetoothProxy)
        if (mode != Mode.VOICE) return
        // The server's wake words, unless Home Assistant chose since the server last did.
        val words = activeWakeWords ?: return
        val available = wakeWords(ctx).get().map { it.id }.toSet()
        val lastServed = Prefs.voiceServedWakeWords.takeIf { it.isNotEmpty() }?.split(',')
        val active = WakeWordPolicy.active(cfg.wakeWords, lastServed, words.value, available)
        Prefs.voiceServedWakeWords = cfg.wakeWords.joinToString(",")
        if (active != words.value) words.set(active)
    }

    private var wakeProvider: AssetWakeWordProvider? = null
    private var stopProvider: AssetWakeWordProvider? = null
    private fun wakeWords(ctx: Context) = wakeProvider ?: AssetWakeWordProvider(ctx.assets, AssetWakeWordProvider.WAKE_WORDS).also { wakeProvider = it }
    private fun stopWords(ctx: Context) = stopProvider ?: AssetWakeWordProvider(ctx.assets, AssetWakeWordProvider.STOP_WORDS).also { stopProvider = it }

    private fun start(ctx: Context, name: String, mode: Mode, bluetoothProxy: Boolean) {
        val voice = mode == Mode.VOICE
        val bt = if (bluetoothProxy) BluetoothProxy(AndroidBleScanner(ctx)) else null
        proxy = bt
        val mac = Prefs.voiceMac.ifEmpty { randomMac().also { Prefs.voiceMac = it } }
        val am = ctx.getSystemService(AudioManager::class.java)
        readStream(am)
        val tts = ctx.media3MediaPlayer(C.USAGE_ASSISTANT, C.AUDIO_CONTENT_TYPE_SPEECH)
        val media = ctx.media3MediaPlayer(C.USAGE_MEDIA, C.AUDIO_CONTENT_TYPE_MUSIC)
        val output = VoiceOutputImpl(
            ttsPlayer = tts,
            mediaPlayer = media,
            enableWakeSound = { wakeSound.value },
            duckChanged = { SleepPlayer.duck(it); SpeakerFocus.hold(SpeakerFocus.Hold.VOICE, it) },
            // Each under the media stream, at its own level (SoundLevels).
            repliesGain = { MediaVolume.levels.repliesGain() },
            announcementsGain = { MediaVolume.levels.announcementsGain() },
            wakeChime = runCatching { SoundPoolChime(ctx, VoiceSounds.WAKE_ASSET) }
                .onFailure { VLog.w("wake sound not preloaded", it) }.getOrNull(),
        )
        this.output = output
        val words = SettingState(Prefs.voiceWakeWords.split(',').filter { it.isNotEmpty() }) { Prefs.voiceWakeWords = it.joinToString(",") }
        activeWakeWords = words
        val input = VoiceInputImpl(
            microphone = { AudioRecordMicrophone() },
            wakeWord = MicroWakeWord(),
            availableWakeWords = { wakeWords(ctx).get() },
            availableStopWords = { stopWords(ctx).get() },
            activeWakeWords = words,
            activeStopWords = SettingState(listOf("stop")),
            muted = micMuted,
            // Not while an intercom call holds the microphone (IntercomCall.kt).
            // As a speaker only, never: the microphone is not this device's.
            allowed = combine(micAllowed, intercomHolds) { allowed, held -> allowed && !held }.map { it && voice && permitted(ctx) },
        )
        val assistant = VoiceAssistant(
            coroutineContext = scope.coroutineContext,
            voiceInput = input,
            voiceOutput = output,
            wakeDetected = { wake(ctx) },
        )
        val friendly = "Homeframe ${Prefs.panelId.ifEmpty { "tablet" }}"
        val d = EspHomeDevice(
            coroutineContext = scope.coroutineContext,
            deviceInfo = deviceInfoResponse {
                this.name = name
                friendlyName = friendly
                macAddress = mac
                manufacturer = "Homeframe"
                model = "${Build.MANUFACTURER} ${Build.MODEL}".trim().take(64)
                projectName = "homeframe.tablet"
                projectVersion = BuildConfig.VERSION_NAME
                esphomeVersion = ESPHOME_VERSION
                // As a speaker only, no voice assistant: Home Assistant makes no satellite of it.
                voiceAssistantFeatureFlags = if (!voice) 0 else VoiceAssistantFeature.VOICE_ASSISTANT.flag or
                    VoiceAssistantFeature.API_AUDIO.flag or
                    VoiceAssistantFeature.TIMERS.flag or
                    VoiceAssistantFeature.ANNOUNCE.flag or
                    VoiceAssistantFeature.START_CONVERSATION.flag
                // Passive scanning, raw advertisements: Home Assistant adds the tablet as a
                // Bluetooth adapter; the scanner's address is the device's own (no real
                // adapter address is readable on Android).
                if (bt != null) {
                    bluetoothProxyFeatureFlags = BluetoothProxyCodec.FEATURES
                    bluetoothMacAddress = mac
                }
            },
            voiceAssistant = assistant,
            bluetoothProxy = bt,
            entities = if (mode == Mode.PROXY) emptyList() else listOf(
                MediaPlayerEntity(
                    key = 0, name = "Media Player", objectId = "media_player", mediaPlayer = output,
                    getVolumeState = volume, setVolume = { setVolume(am, it) },
                    getMutedState = streamMuted, setMuted = { setStreamMuted(am, it) },
                    currentVolume = { volume.value },
                ),
            ) + if (!voice) emptyList() else listOf(
                SwitchEntity(key = 1, name = "Mute Microphone", objectId = "mute_microphone", icon = "mdi:microphone-off",
                    getState = micMuted, setState = { micMuted.set(it) }),
                SwitchEntity(key = 2, name = "Enable Wake Sound", objectId = "enable_wake_sound", icon = "mdi:bullhorn",
                    getState = wakeSound, setState = { wakeSound.set(it) }),
            ),
        )
        device = d
        runningName = name
        runningMode = mode
        runningProxy = bluetoothProxy
        d.start()
        deviceJob = scope.launch {
            launch { d.state.collect { connected = it == Connected } }
            combine(assistant.state, assistant.text) { s, t -> s to t }
                .onEach { (s, t) -> tellPage(stateName(s), t) }
                .launchIn(this)
            assistant.allTimers.onEach { timers -> tellTimers(timers) }.launchIn(this)
            // Home Assistant playing on the media player (an announcement, a chime, a link):
            // the speaker's music gives way while it does.
            output.state.onEach {
                SpeakerFocus.hold(SpeakerFocus.Hold.MEDIA, it == MediaPlayerState.MEDIA_PLAYER_STATE_PLAYING ||
                    it == MediaPlayerState.MEDIA_PLAYER_STATE_ANNOUNCING)
            }.launchIn(this)
            // The stream's volume changes under us (volume keys, the page): Home Assistant sees it.
            while (isActive) {
                readStream(am)
                delay(2_000)
            }
        }
        nsd = EspHomeNsd(name, DEFAULT_SERVER_PORT, mac, friendly).also { it.register(ctx) }
        holdLocks(ctx, true)
        val what = when (mode) { Mode.VOICE -> "voice satellite"; Mode.MEDIA -> "media player"; Mode.PROXY -> "Bluetooth proxy" }
        VLog.i("$what $name on :$DEFAULT_SERVER_PORT${if (bt != null && mode != Mode.PROXY) " with the Bluetooth proxy" else ""}")
        onMicChange?.invoke()
    }

    private fun shutdown() {
        val d = device ?: return
        VLog.i(when (runningMode) { Mode.VOICE -> "voice satellite off"; Mode.PROXY -> "Bluetooth proxy off"; else -> "media player off" })
        deviceJob?.cancel()
        deviceJob = null
        d.close()
        device = null
        output = null
        runningName = null
        runningMode = null
        runningProxy = false
        proxy = null
        SpeakerFocus.hold(SpeakerFocus.Hold.VOICE, false)
        SpeakerFocus.hold(SpeakerFocus.Hold.MEDIA, false)
        activeWakeWords = null
        app?.let { ctx -> nsd?.unregister(ctx); holdLocks(ctx, false) }
        nsd = null
        SleepPlayer.duck(false)
        connected = false
        tellPage(VoiceEvents.IDLE, null)
        onMicChange?.invoke()
    }

    private fun stateName(s: EspHomeState): String = when (s) {
        Listening -> VoiceEvents.LISTENING
        Processing -> VoiceEvents.THINKING
        Responding -> VoiceEvents.REPLYING
        is VoiceError -> VoiceEvents.ERROR
        else -> VoiceEvents.IDLE
    }

    /** An error stays on the page this long before idle takes it away (the page's own 4 s). */
    private const val ERROR_HOLD_MS = 4_000L
    private var idleAfterError: Job? = null

    private fun tellPage(state: String, text: String?) {
        idleAfterError?.cancel()
        idleAfterError = null
        // A run that failed ends at once; idle straight after would wipe the error before
        // it could be read ("Sorry, I didn't catch that"). Anything but idle shows at once.
        if (state == VoiceEvents.IDLE && pageState == VoiceEvents.ERROR && device != null) {
            idleAfterError = scope.launch {
                delay(ERROR_HOLD_MS)
                idleAfterError = null
                showPage(state, text)
            }
            return
        }
        showPage(state, text)
    }

    private fun showPage(state: String, text: String?) {
        val shown = if (state == VoiceEvents.IDLE) null else text
        if (state == pageState && shown == pageText) return
        pageState = state
        pageText = shown
        Panel.host?.runScript(VoiceEvents.script(state, shown, pageScope))
    }

    private fun tellTimers(timers: List<VoiceTimer>) {
        val now = System.currentTimeMillis()
        Panel.host?.runScript(VoiceEvents.timersScript(timers.map {
            VoiceEvents.TimerView(
                id = it.id, name = it.name, totalSeconds = it.totalSeconds, secondsLeft = it.remainingSeconds(now),
                state = when (it) { is VoiceTimer.Ringing -> "ringing"; is VoiceTimer.Running -> "running"; is VoiceTimer.Paused -> "paused" },
            )
        }))
    }

    /** The page's current state, for a page that just loaded (null while idle). */
    fun pageScript(): String? = pageState.takeIf { it != VoiceEvents.IDLE }?.let { VoiceEvents.script(it, pageText, pageScope) }

    /** The wake word: light the screen as a touch does, and wake the page from its rest. */
    private fun wake(ctx: Context) {
        Panel.localTouch(ctx)
        Panel.host?.runScript("window.dispatchEvent(new CustomEvent('homeframe-sensed',{detail:{kind:'voice'}}))")
    }

    private fun readStream(am: AudioManager?) {
        am ?: return
        val max = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC).coerceAtLeast(1)
        volume.value = am.getStreamVolume(AudioManager.STREAM_MUSIC).toFloat() / max
        streamMuted.value = am.isStreamMute(AudioManager.STREAM_MUSIC)
    }

    private fun setVolume(am: AudioManager?, v: Float) {
        am ?: return
        val max = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC)
        runCatching { am.setStreamVolume(AudioManager.STREAM_MUSIC, (v * max).roundToInt().coerceIn(0, max), 0) }
            .onFailure { VLog.w("media volume refused", it) }
        readStream(am)
    }

    private fun setStreamMuted(am: AudioManager?, muted: Boolean) {
        am ?: return
        runCatching { am.adjustStreamVolume(AudioManager.STREAM_MUSIC, if (muted) AudioManager.ADJUST_MUTE else AudioManager.ADJUST_UNMUTE, 0) }
        readStream(am)
    }

    /** The CPU and Wi-Fi stay up with the screen off: the wake word listens all night. */
    // Held for as long as the satellite is on, by design (no timeout), and released by shutdown().
    @SuppressLint("Wakelock", "WakelockTimeout")
    @Suppress("DEPRECATION") // WIFI_MODE_FULL_HIGH_PERF: what keeps a listening socket reachable before Android 14
    private fun holdLocks(ctx: Context, on: Boolean) {
        if (on) {
            if (wakeLock == null) wakeLock = ctx.getSystemService(PowerManager::class.java)
                ?.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "homeframe:voice")?.apply { setReferenceCounted(false); acquire() }
            if (wifiLock == null) {
                val mode = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) WifiManager.WIFI_MODE_FULL_LOW_LATENCY
                else WifiManager.WIFI_MODE_FULL_HIGH_PERF
                wifiLock = ctx.getSystemService(WifiManager::class.java)?.createWifiLock(mode, "homeframe:voice")
                    ?.apply { setReferenceCounted(false); acquire() }
            }
        } else {
            wakeLock?.let { if (it.isHeld) it.release() }
            wakeLock = null
            wifiLock?.let { if (it.isHeld) it.release() }
            wifiLock = null
        }
    }

    /** What the report says of the satellite; null while it is off. */
    fun report(ctx: Context): VoiceReport? {
        if (!running || runningMode != Mode.VOICE) return null
        val am = ctx.getSystemService(AudioManager::class.java)
        val mediaVolume = am?.let { (it.getStreamVolume(AudioManager.STREAM_MUSIC) * 100f / it.getStreamMaxVolume(AudioManager.STREAM_MUSIC).coerceAtLeast(1)).roundToInt() }
        val error = when {
            !permitted(ctx) -> "no microphone permission"
            !micMuted.value && !micAllowed.value -> "microphone not allowed in the background"
            else -> null
        }
        return VoiceReport(state = pageState, connected = connected, muted = micMuted.value, mediaVolume = mediaVolume, error = error)
    }

    /** What the report says of the Bluetooth proxy (`bluetooth_proxy`); null while it is off. */
    fun bluetoothReport(): String? = proxy?.state?.value?.wire

    /** A locally administered unicast MAC: Home Assistant's id for this satellite, kept for good. */
    private fun randomMac(): String {
        val b = Random.nextBytes(6)
        b[0] = ((b[0].toInt() and 0xFC) or 0x02).toByte()
        return b.joinToString(":") { "%02X".format(it) }
    }
}
