package app.homeframe.tv

import android.accessibilityservice.AccessibilityService
import android.view.KeyEvent
import android.view.accessibility.AccessibilityEvent

/**
 * Remote volume buttons, in any app: while this room's music speaker is playing, they set the
 * speaker's volume (and show it); otherwise they're left alone for the TV. Enabled over adb at
 * install (an accessibility service is the only way to see keys meant for other apps).
 */
class KeyService : AccessibilityService() {
    override fun onAccessibilityEvent(event: AccessibilityEvent?) = Unit
    override fun onInterrupt() = Unit

    override fun onServiceConnected() {
        super.onServiceConnected()
        serviceInfo = serviceInfo.apply {
            flags = flags or android.accessibilityservice.AccessibilityServiceInfo.FLAG_REQUEST_FILTER_KEY_EVENTS
        }
        android.util.Log.i("HFKeys", "key filter on")
        KeyKeeper.connected = true
    }

    override fun onUnbind(intent: android.content.Intent?): Boolean { KeyKeeper.connected = false; return super.onUnbind(intent) }
    override fun onDestroy() { KeyKeeper.connected = false; super.onDestroy() }

    override fun onKeyEvent(event: KeyEvent): Boolean {
        if (event.action == KeyEvent.ACTION_DOWN) {
            android.util.Log.i("HFKeys", "key ${KeyEvent.keyCodeToString(event.keyCode)} dev=${event.device?.name} src=${event.source}")
            // somebody is using the remote: a chip arriving now waits before it takes it (AlertOverlay)
            AlertOverlay.lastRemoteKeyAt = System.currentTimeMillis()
        }
        if (KeyEvent.keyCodeToString(event.keyCode) in Repo.bundle.value.config.sleep_keys) {
            if (event.action == KeyEvent.ACTION_UP) SleepMenu.toggle(this)
            return true
        }
        // Mute while this room is in music mode: this room's speaker (un)muted, never the whole
        // house (MusicModeLogic.muteKey); muting every room is the Rooms panel's "Mute all"
        if (event.keyCode == KeyEvent.KEYCODE_VOLUME_MUTE && MusicMode.routesVolume()) {
            if (event.action == KeyEvent.ACTION_DOWN && event.repeatCount == 0) {
                MusicModeLogic.muteKey(MusicMode.session.value, MusicMode.tvId())?.let { (room, muted) ->
                    MusicMode.mute(muted, room.id)
                    Repo.command(Command("", "show_alert", mapOf("key" to "volume", "kind" to "music",
                        "title" to "This room · ${room.name} ${if (muted) "muted" else "unmuted"}", "seconds" to 2)))
                }
            }
            return true
        }
        // CHANNEL +/-, PAGE +/- or ⏩/⏪ in music mode with Homeframe in front: the WHOLE session's level,
        // every room keeping its balance (the Rooms panel's "All"). Over another app (a live TV
        // app's channels, a film's ⏩) they stay that app's; outside music mode nothing changes.
        MusicModeLogic.channelKey(event.keyCode, Repo.bundle.value.config.music_ff_rew)?.let { up ->
            if (!MusicMode.routesVolume() || !Repo.homeVisible.value) return false
            if (event.action == KeyEvent.ACTION_DOWN) MusicMode.wholeHomeKey(up, event.repeatCount)?.let { level ->
                Repo.command(Command("", "show_alert", mapOf("key" to "volume", "kind" to "music",
                    "title" to MusicModeLogic.volumeHud(null, level), "seconds" to 2)))
            }
            return true
        }
        if (event.keyCode == KeyEvent.KEYCODE_VOLUME_MUTE) return tvVolume(event, null)
        val up = event.keyCode == KeyEvent.KEYCODE_VOLUME_UP
        if (!up && event.keyCode != KeyEvent.KEYCODE_VOLUME_DOWN) return false
        // Music mode on in this room: the keys step THIS room's speaker (never other rooms, never
        // the TV's own volume: the key is consumed here, so the system doesn't also send it on)
        if (MusicMode.routesVolume()) {
            if (event.action == KeyEvent.ACTION_DOWN) MusicMode.volumeKey(up, event.repeatCount)?.let { step ->
                Repo.command(Command("", "show_alert", mapOf("key" to "volume", "kind" to "music",
                    "title" to MusicModeLogic.volumeHud(step.room.name, step.level), "seconds" to 2)))
            }
            return true
        }
        // a guest's TV (#106): the keys are the TV's own volume, never the room's speaker
        if (!MusicMode.access().full) return tvVolume(event, up)
        val speaker = Repo.bundle.value.config.music_player.ifEmpty { return tvVolume(event, up) }
        val s = Repo.states.value[speaker] ?: return false
        if (s.state != "playing" || isTvAudio(s)) return tvVolume(event, up)   // TV sound or nothing playing: the TV's volume
        if (event.action == KeyEvent.ACTION_DOWN) {
            val cur = pending ?: (s.attrs["volume_level"] as? Number)?.toDouble() ?: 0.3
            val next = (cur + if (up) STEP else -STEP).coerceIn(0.0, 1.0)
            pending = next
            HubService.instance?.ha?.callService("media_player.volume_set", mapOf("entity_id" to speaker, "volume_level" to next))
            Repo.command(Command("", "show_alert", mapOf("key" to "volume", "kind" to "music",
                "title" to "${s.name.removeSuffix(" Speaker")} volume  ${(next * 100).toInt()}%", "seconds" to 2)))
            handler.removeCallbacksAndMessages(null)
            handler.postDelayed({ pending = null }, 1500)                // then trust HA's value again
        }
        return true
    }

    /**
     * The TV's own volume through a remote hub (TvConfig.tv_volume), for a box that can't set
     * it itself: the key is consumed (no "Dolby" toast, nothing sent twice) and the hub's IR
     * command goes out through Home Assistant. Held keys repeat no faster than one step every
     * 200 ms. Not configured: false, and the key goes on to the box as before.
     */
    private fun tvVolume(event: KeyEvent, up: Boolean?): Boolean {
        val tv = Repo.bundle.value.config.tv_volume
        if (!tv.enabled) return false
        if (event.action == KeyEvent.ACTION_DOWN) {
            val now = System.currentTimeMillis()
            val due = event.repeatCount == 0 || (up != null && now - tvStepAt >= 200)
            if (due) {
                tvStepAt = now
                val command = when (up) { true -> tv.up; false -> tv.down; null -> tv.mute }
                HubService.instance?.ha?.callService("remote.send_command",
                    mapOf("entity_id" to tv.entity_id, "device" to tv.device, "command" to command))
            }
        }
        return true
    }
    private var tvStepAt = 0L

    private var pending: Double? = null
    private val handler = android.os.Handler(android.os.Looper.getMainLooper())

    companion object { const val STEP = 0.03 }
}
