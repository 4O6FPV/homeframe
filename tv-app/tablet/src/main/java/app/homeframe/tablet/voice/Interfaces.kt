/*
 * Ported from Ava (https://github.com/brownard/Ava), Copyright 2025 Brownard,
 * licensed under the Apache License, Version 2.0 (tv-app/third_party/ava/LICENSE).
 * Modified for Homeframe: Ava's MediaPlayer, Microphone, WakeWord and SettingState
 * interfaces in one file; SettingState is backed by a StateFlow and a save callback.
 */
package app.homeframe.tablet.voice

import app.homeframe.esphomeproto.api.MediaPlayerState
import kotlinx.coroutines.flow.FlowCollector
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import java.nio.ByteBuffer

interface MediaPlayer {
    /** Called before capture or playback begins; may duck others (ours does nothing). */
    fun requestFocus()

    val state: StateFlow<MediaPlayerState>

    fun play(mediaUrl: String, onCompletion: () -> Unit = {}) = play(listOf(mediaUrl), onCompletion)

    fun play(mediaUris: Iterable<String>, onCompletion: () -> Unit = {})

    fun setPaused(paused: Boolean)

    fun stop()

    /** The player's own gain (0..1), under the stream's volume: ducking uses it. */
    var volume: Float

    var muted: Boolean
}

/** 16 kHz, 16-bit mono PCM. */
interface Microphone : AutoCloseable {
    fun start()

    /** Blocks until audio is read; the buffer is valid until the next call. */
    fun read(): ByteBuffer

    fun stop()
}

interface WakeWord : AutoCloseable {
    suspend fun setWakeWords(wakeWords: List<WakeWordWithId>)
    fun clearWakeWords()
    /** The ids of the wake words heard in this audio. */
    fun detect(audio: ByteBuffer): List<String>
}

/** A setting: a value to watch, read and change; [save] keeps it (Prefs on the tablet). */
class SettingState<T>(initial: T, private val save: (T) -> Unit = {}) : kotlinx.coroutines.flow.Flow<T> {
    private val flow = MutableStateFlow(initial)
    val value: T get() = flow.value
    fun get() = flow.value
    fun set(value: T) {
        flow.value = value
        save(value)
    }
    override suspend fun collect(collector: FlowCollector<T>) = flow.collect(collector)
}
