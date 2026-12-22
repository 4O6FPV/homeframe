/*
 * Ported from Ava (https://github.com/brownard/Ava), Copyright 2025 Brownard,
 * licensed under the Apache License, Version 2.0 (tv-app/third_party/ava/LICENSE).
 * Modified for Homeframe: no log forwarding to Home Assistant; both state
 * subscriptions start entity updates; messages are logged by type only (never the
 * audio or a URL's query); the Bluetooth proxy (#241).
 */
package app.homeframe.tablet.voice

import app.homeframe.esphomeproto.api.BluetoothLERawAdvertisementsResponse
import app.homeframe.esphomeproto.api.BluetoothProxySubscriptionFlag
import app.homeframe.esphomeproto.api.DeviceInfoRequest
import app.homeframe.esphomeproto.api.DeviceInfoResponse
import app.homeframe.esphomeproto.api.DisconnectRequest
import app.homeframe.esphomeproto.api.HelloRequest
import app.homeframe.esphomeproto.api.ListEntitiesRequest
import app.homeframe.esphomeproto.api.PingRequest
import app.homeframe.esphomeproto.api.SubscribeBluetoothLEAdvertisementsRequest
import app.homeframe.esphomeproto.api.SubscribeHomeAssistantStatesRequest
import app.homeframe.esphomeproto.api.SubscribeStatesRequest
import app.homeframe.esphomeproto.api.SubscribeVoiceAssistantRequest
import app.homeframe.esphomeproto.api.UnsubscribeBluetoothLEAdvertisementsRequest
import app.homeframe.esphomeproto.api.VoiceAssistantAnnounceRequest
import app.homeframe.esphomeproto.api.VoiceAssistantAudio
import app.homeframe.esphomeproto.api.VoiceAssistantConfigurationRequest
import app.homeframe.esphomeproto.api.VoiceAssistantEventResponse
import app.homeframe.esphomeproto.api.VoiceAssistantSetConfiguration
import app.homeframe.esphomeproto.api.VoiceAssistantTimerEventResponse
import app.homeframe.esphomeproto.api.disconnectResponse
import app.homeframe.esphomeproto.api.helloResponse
import app.homeframe.esphomeproto.api.listEntitiesDoneResponse
import app.homeframe.esphomeproto.api.pingResponse
import com.google.protobuf.MessageLite
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.FlowPreview
import kotlinx.coroutines.Job
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.catch
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.flow.flatMapLatest
import kotlinx.coroutines.flow.flattenConcat
import kotlinx.coroutines.flow.launchIn
import kotlinx.coroutines.flow.merge
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.job
import kotlin.coroutines.CoroutineContext

interface EspHomeState
data object Connected : EspHomeState
data object Disconnected : EspHomeState
data object Stopped : EspHomeState
data class ServerError(val message: String) : EspHomeState

/** The ESPHome API version we speak (Ava's): Home Assistant's esphome integration accepts it. */
const val API_VERSION_MAJOR = 1
const val API_VERSION_MINOR = 10

@OptIn(ExperimentalCoroutinesApi::class, FlowPreview::class)
class EspHomeDevice(
    coroutineContext: CoroutineContext,
    private val port: Int = DEFAULT_SERVER_PORT,
    private val server: Server = ServerImpl(),
    private val deviceInfo: DeviceInfoResponse,
    val voiceAssistant: VoiceAssistant,
    entities: Iterable<Entity> = emptyList(),
    /** The Bluetooth proxy, when it is on: the device info's feature flags say so too. */
    private val bluetoothProxy: BluetoothProxy? = null,
) : AutoCloseable {
    private val entities = entities.toList()
    private val _state = MutableStateFlow<EspHomeState>(Disconnected)
    val state = _state.asStateFlow()
    private val isSubscribedToVoiceAssistant = MutableStateFlow(false)
    private val isSubscribedToEntityState = MutableStateFlow(false)
    private val isSubscribedToBluetooth = MutableStateFlow(false)

    private val scope = CoroutineScope(coroutineContext + Job(coroutineContext.job))

    fun start() {
        startServer()
        voiceAssistant.start()
        server.isConnected.onEach { if (it) onConnected() else onDisconnected() }.launchIn(scope)
        isSubscribedToEntityState
            .flatMapLatest { if (!it) emptyFlow() else entities.map { e -> e.subscribe() }.merge() }
            .onEach { sendMessage(it) }
            .launchIn(scope)
        isSubscribedToVoiceAssistant
            .flatMapLatest { if (!it) emptyFlow() else voiceAssistant.subscribe() }
            .onEach { sendMessage(it) }
            .launchIn(scope)
        // The scanner runs only while Home Assistant is subscribed (BluetoothProxy).
        val proxy = bluetoothProxy ?: return
        isSubscribedToBluetooth
            .flatMapLatest { if (!it) emptyFlow() else proxy.advertisements() }
            .onEach { sendMessage(it) }
            .launchIn(scope)
    }

    private fun startServer() {
        server.start(port)
            .onEach { handleMessage(it) }
            .catch { e ->
                if (e !is ServerException) throw e
                VLog.e("ESPHome server stopped: ${e.message}")
                _state.value = ServerError(e.message ?: "Unknown error")
            }
            .launchIn(scope)
    }

    internal suspend fun handleMessage(message: MessageLite) {
        if (message !is VoiceAssistantAudio) VLog.d("received ${message.javaClass.simpleName}")
        when (message) {
            is HelloRequest -> sendMessage(helloResponse {
                name = deviceInfo.name
                apiVersionMajor = API_VERSION_MAJOR
                apiVersionMinor = API_VERSION_MINOR
            })

            is DisconnectRequest -> {
                sendMessage(disconnectResponse { })
                server.disconnectCurrentClient()
            }

            is DeviceInfoRequest -> sendMessage(deviceInfo)

            is PingRequest -> sendMessage(pingResponse { })

            is SubscribeStatesRequest, is SubscribeHomeAssistantStatesRequest -> isSubscribedToEntityState.value = true

            is ListEntitiesRequest -> {
                entities.map { it.handleMessage(message) }.asFlow().flattenConcat().collect { sendMessage(it) }
                sendMessage(listEntitiesDoneResponse { })
            }

            is SubscribeVoiceAssistantRequest -> isSubscribedToVoiceAssistant.value = message.subscribe

            // Raw advertisements only: the feature flags offer nothing else, so Home
            // Assistant always asks for them that way.
            is SubscribeBluetoothLEAdvertisementsRequest -> if (bluetoothProxy != null) {
                if ((message.flags and BluetoothProxySubscriptionFlag.RAW_ADVERTISEMENTS) != 0) isSubscribedToBluetooth.value = true
                else VLog.w("parsed Bluetooth advertisements asked for; only raw ones are sent")
            }

            is UnsubscribeBluetoothLEAdvertisementsRequest -> isSubscribedToBluetooth.value = false

            is VoiceAssistantConfigurationRequest,
            is VoiceAssistantSetConfiguration,
            is VoiceAssistantAnnounceRequest,
            is VoiceAssistantEventResponse,
            is VoiceAssistantTimerEventResponse -> voiceAssistant.handleMessage(message)

            else -> entities.map { it.handleMessage(message) }.asFlow().flattenConcat().collect { sendMessage(it) }
        }
    }

    private suspend fun sendMessage(message: MessageLite) {
        // Neither the audio nor the advertisements: several a second.
        if (message !is VoiceAssistantAudio && message !is BluetoothLERawAdvertisementsResponse) VLog.d("sending ${message.javaClass.simpleName}")
        server.sendMessage(message)
    }

    private suspend fun onConnected() {
        _state.value = Connected
        voiceAssistant.onConnected()
    }

    private suspend fun onDisconnected() {
        isSubscribedToEntityState.value = false
        isSubscribedToVoiceAssistant.value = false
        isSubscribedToBluetooth.value = false
        _state.value = Disconnected
        voiceAssistant.onDisconnected()
    }

    override fun close() {
        scope.cancel()
        voiceAssistant.close()
        server.close()
    }
}
