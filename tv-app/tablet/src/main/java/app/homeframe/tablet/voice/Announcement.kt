/*
 * Ported from Ava (https://github.com/brownard/Ava), Copyright 2025 Brownard,
 * licensed under the Apache License, Version 2.0 (tv-app/third_party/ava/LICENSE).
 * Modified for Homeframe: an announcement played to its end is finished with
 * success (Home Assistant's announce otherwise reads it as failed); VoiceTimer keeps epoch milliseconds (kotlin.time's Clock
 * and Instant are not stable in this Kotlin).
 */
package app.homeframe.tablet.voice

import app.homeframe.esphomeproto.api.VoiceAssistantTimerEvent
import app.homeframe.esphomeproto.api.VoiceAssistantTimerEventResponse
import app.homeframe.esphomeproto.api.voiceAssistantAnnounceFinished
import com.google.protobuf.MessageLite
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch

/** An announcement Home Assistant sent (`assist_satellite.announce`), played as a reply is. */
class Announcement(
    private val scope: CoroutineScope,
    private val voiceOutput: VoiceOutput,
    private val sendMessage: suspend (MessageLite) -> Unit,
    private val stateChanged: (state: EspHomeState) -> Unit,
    private val ended: suspend (continueConversation: Boolean) -> Unit,
) {
    private var _state: EspHomeState = Connected
    val state get() = _state

    fun announce(mediaUrl: String, preannounceUrl: String, continueConversation: Boolean) {
        updateState(Responding)
        voiceOutput.playAnnouncement(preannounceUrl, mediaUrl) {
            scope.launch {
                stop(success = true)
                ended(continueConversation)
            }
        }
    }

    /** [success]: played to the end, rather than cut off (a wake word, a new announcement). */
    suspend fun stop(success: Boolean = false) {
        if (_state == Responding) {
            voiceOutput.stopTTS()
            updateState(Connected)
            sendMessage(voiceAssistantAnnounceFinished { this.success = success })
        }
    }

    private fun updateState(state: EspHomeState) {
        if (state != _state) {
            _state = state
            stateChanged(state)
        }
    }
}

/** A timer Home Assistant keeps for this satellite ("set a timer for ten minutes"). */
sealed class VoiceTimer(open val id: String, open val name: String, open val totalSeconds: Long) : Comparable<VoiceTimer> {
    data class Ringing(override val id: String, override val name: String, override val totalSeconds: Long) :
        VoiceTimer(id, name, totalSeconds)

    data class Running(override val id: String, override val name: String, override val totalSeconds: Long, val endsAtMs: Long) :
        VoiceTimer(id, name, totalSeconds)

    data class Paused(override val id: String, override val name: String, override val totalSeconds: Long, val remainingSeconds: Long) :
        VoiceTimer(id, name, totalSeconds)

    companion object {
        fun timerFromEvent(timer: VoiceAssistantTimerEventResponse, nowMs: Long): VoiceTimer {
            val total = timer.totalSeconds.toLong()
            val remaining = timer.secondsLeft.toLong()
            return when {
                timer.eventType == VoiceAssistantTimerEvent.VOICE_ASSISTANT_TIMER_FINISHED -> Ringing(timer.timerId, timer.name, total)
                !timer.isActive -> Paused(timer.timerId, timer.name, total, remaining)
                else -> Running(timer.timerId, timer.name, total, nowMs + remaining * 1_000)
            }
        }
    }

    fun remainingSeconds(nowMs: Long): Long = when (this) {
        is Ringing -> 0
        is Running -> ((endsAtMs - nowMs + 999) / 1_000).coerceAtLeast(0)
        is Paused -> remainingSeconds
    }

    private val sortingRank: Int
        get() = when (this) {
            is Ringing -> 0
            is Running -> 1
            is Paused -> 2
        }

    override fun compareTo(other: VoiceTimer): Int {
        if (this.javaClass != other.javaClass) return sortingRank.compareTo(other.sortingRank)
        return when (this) {
            is Ringing -> 0
            is Running -> endsAtMs.compareTo((other as Running).endsAtMs)
            is Paused -> remainingSeconds.compareTo((other as Paused).remainingSeconds)
        }
    }
}
