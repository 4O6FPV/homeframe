/*
 * Ported from Ava (https://github.com/brownard/Ava), Copyright 2025 Brownard,
 * licensed under the Apache License, Version 2.0 (tv-app/third_party/ava/LICENSE).
 * Modified for Homeframe: the media player's volume is the tablet's media stream
 * (set and read through callbacks), not a gain on the player; toggle, volume up
 * and down are handled; Media3 annotations dropped.
 */
package app.homeframe.tablet.voice

import app.homeframe.esphomeproto.api.EntityCategory
import app.homeframe.esphomeproto.api.ListEntitiesRequest
import app.homeframe.esphomeproto.api.MediaPlayerCommand
import app.homeframe.esphomeproto.api.MediaPlayerCommandRequest
import app.homeframe.esphomeproto.api.SwitchCommandRequest
import app.homeframe.esphomeproto.api.listEntitiesMediaPlayerResponse
import app.homeframe.esphomeproto.api.listEntitiesSwitchResponse
import app.homeframe.esphomeproto.api.mediaPlayerStateResponse
import app.homeframe.esphomeproto.api.switchStateResponse
import com.google.protobuf.MessageLite
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.map

interface Entity {
    fun handleMessage(message: MessageLite): Flow<MessageLite>
    fun subscribe(): Flow<MessageLite>
}

/**
 * `media_player.<device>_media_player`: plays a URL (media or an announcement),
 * pause, stop; its volume and mute are the tablet's media stream's, so what Home
 * Assistant sets is what the tablet's own volume keys show.
 */
class MediaPlayerEntity(
    val key: Int,
    val name: String,
    val objectId: String,
    val mediaPlayer: MediaPlayer,
    val getVolumeState: Flow<Float>,
    val setVolume: suspend (Float) -> Unit,
    val getMutedState: Flow<Boolean>,
    val setMuted: suspend (Boolean) -> Unit,
    val currentVolume: () -> Float = { 1f },
) : Entity {

    override fun handleMessage(message: MessageLite) = flow {
        when (message) {
            is ListEntitiesRequest -> emit(listEntitiesMediaPlayerResponse {
                key = this@MediaPlayerEntity.key
                name = this@MediaPlayerEntity.name
                objectId = this@MediaPlayerEntity.objectId
                supportsPause = true
            })

            is MediaPlayerCommandRequest -> if (message.key == key) {
                if (message.hasMediaUrl) {
                    mediaPlayer.play(message.mediaUrl)
                } else if (message.hasCommand) {
                    when (message.command) {
                        MediaPlayerCommand.MEDIA_PLAYER_COMMAND_PAUSE -> mediaPlayer.setPaused(true)
                        MediaPlayerCommand.MEDIA_PLAYER_COMMAND_PLAY -> mediaPlayer.setPaused(false)
                        MediaPlayerCommand.MEDIA_PLAYER_COMMAND_STOP -> mediaPlayer.stop()
                        MediaPlayerCommand.MEDIA_PLAYER_COMMAND_MUTE -> setMuted(true)
                        MediaPlayerCommand.MEDIA_PLAYER_COMMAND_UNMUTE -> setMuted(false)
                        MediaPlayerCommand.MEDIA_PLAYER_COMMAND_VOLUME_UP -> setVolume((currentVolume() + 0.1f).coerceAtMost(1f))
                        MediaPlayerCommand.MEDIA_PLAYER_COMMAND_VOLUME_DOWN -> setVolume((currentVolume() - 0.1f).coerceAtLeast(0f))
                        else -> {}
                    }
                } else if (message.hasVolume) {
                    setVolume(message.volume.coerceIn(0f, 1f))
                }
            }
        }
    }

    override fun subscribe() = combine(mediaPlayer.state, getVolumeState, getMutedState) { state, volume, muted ->
        mediaPlayerStateResponse {
            key = this@MediaPlayerEntity.key
            this.state = state
            this.volume = volume
            this.muted = muted
        }
    }
}

class SwitchEntity(
    val key: Int,
    val name: String,
    val objectId: String,
    val entityCategory: EntityCategory = EntityCategory.ENTITY_CATEGORY_CONFIG,
    val icon: String = "",
    val getState: Flow<Boolean>,
    val setState: suspend (Boolean) -> Unit,
) : Entity {
    override fun handleMessage(message: MessageLite) = flow {
        when (message) {
            is ListEntitiesRequest -> emit(listEntitiesSwitchResponse {
                key = this@SwitchEntity.key
                name = this@SwitchEntity.name
                objectId = this@SwitchEntity.objectId
                entityCategory = this@SwitchEntity.entityCategory
                if (this@SwitchEntity.icon.isNotEmpty()) icon = this@SwitchEntity.icon
            })

            is SwitchCommandRequest -> if (message.key == key) setState(message.state)
        }
    }

    override fun subscribe() = getState.map {
        switchStateResponse {
            key = this@SwitchEntity.key
            this.state = it
        }
    }
}
