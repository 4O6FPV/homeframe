package app.homeframe.tablet.voice

import app.homeframe.esphomeproto.MESSAGE_PARSERS
import app.homeframe.esphomeproto.MESSAGE_TYPES
import app.homeframe.esphomeproto.api.BluetoothLERawAdvertisementsResponse
import app.homeframe.esphomeproto.api.BluetoothProxyFeature
import app.homeframe.esphomeproto.api.DeviceInfoResponse
import app.homeframe.esphomeproto.api.SubscribeBluetoothLEAdvertisementsRequest
import app.homeframe.esphomeproto.api.UnsubscribeBluetoothLEAdvertisementsRequest
import app.homeframe.esphomeproto.api.deviceInfoResponse
import app.homeframe.esphomeproto.api.disconnectRequest
import app.homeframe.esphomeproto.api.subscribeBluetoothLEAdvertisementsRequest
import app.homeframe.esphomeproto.api.unsubscribeBluetoothLEAdvertisementsRequest
import com.google.protobuf.MessageLite
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.launchIn
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** A scanner that hears what the test says ([hear]) and counts its starts and stops. */
class FakeScanner(var answers: MutableList<BleScanState> = mutableListOf()) : BleScanner {
    var starts = 0
    var stops = 0
    var scanning = false
    private var onAdvert: ((BleAdvert) -> Unit)? = null
    private var onFailed: (() -> Unit)? = null

    override fun start(onAdvert: (BleAdvert) -> Unit, onFailed: () -> Unit): BleScanState {
        starts++
        val s = answers.removeFirstOrNull() ?: BleScanState.SCANNING
        if (s == BleScanState.SCANNING) {
            scanning = true
            this.onAdvert = onAdvert
            this.onFailed = onFailed
        }
        return s
    }

    override fun stop() {
        stops++
        scanning = false
        onAdvert = null
    }

    fun hear(a: BleAdvert) = onAdvert?.invoke(a)
    fun fail() = onFailed?.invoke()
}

class StubServer : Server {
    val connected = MutableStateFlow(false)
    val incoming = MutableSharedFlow<MessageLite>()
    val sent = mutableListOf<MessageLite>()
    override val isConnected: Flow<Boolean> = connected
    override fun start(port: Int): Flow<MessageLite> = incoming
    override fun disconnectCurrentClient() { connected.value = false }
    override suspend fun sendMessage(message: MessageLite) { sent += message }
    override fun close() {}
}

private fun hex(s: String) = s.chunked(2).map { it.toInt(16).toByte() }.toByteArray()
private fun ByteArray.hex() = joinToString("") { "%02x".format(it) }

/** A sensor's advertisement: flags, then a 16-bit service UUID (Eddystone's), as Android pads it to 62. */
private val EDDYSTONE = hex("0201060303aafe")
private fun padded(b: ByteArray) = b.copyOf(62)
private fun advert(n: Int = 0) = BleAdvert("AA:BB:CC:DD:EE:%02X".format(0xFF - n), -60, 1, padded(EDDYSTONE))

class BluetoothProxyCodecTest {
    @Test fun the_feature_flags_are_passive_scanning_and_raw_advertisements_esphome_s_bits() {
        assertEquals(1, BluetoothProxyFeature.PASSIVE_SCAN.flag)
        assertEquals(2, BluetoothProxyFeature.ACTIVE_CONNECTIONS.flag)
        assertEquals(32, BluetoothProxyFeature.RAW_ADVERTISEMENTS.flag)
        assertEquals(64, BluetoothProxyFeature.STATE_AND_MODE.flag)
        assertEquals(33, BluetoothProxyCodec.FEATURES)
        // No GATT: Home Assistant never tries to connect through the tablet.
        assertEquals(0, BluetoothProxyCodec.FEATURES and BluetoothProxyFeature.ACTIVE_CONNECTIONS.flag)
    }

    @Test fun the_device_info_carries_the_flags_as_field_15() {
        val info = deviceInfoResponse { bluetoothProxyFeatureFlags = BluetoothProxyCodec.FEATURES }
        // Field 15, varint: tag 0x78, then 33.
        assertEquals("7821", info.toByteArray().hex())
        assertEquals(33, DeviceInfoResponse.parseFrom(info.toByteArray()).bluetoothProxyFeatureFlags)
    }

    @Test fun the_messages_have_esphome_s_ids() {
        assertEquals(93, MESSAGE_TYPES[BluetoothLERawAdvertisementsResponse::class.java])
        assertEquals(SubscribeBluetoothLEAdvertisementsRequest.parser(), MESSAGE_PARSERS[66])
        assertEquals(UnsubscribeBluetoothLEAdvertisementsRequest.parser(), MESSAGE_PARSERS[87])
    }

    @Test fun an_address_is_its_six_bytes_big_end_first() {
        assertEquals(0xAABBCCDDEEFFL, BluetoothProxyCodec.address("AA:BB:CC:DD:EE:FF"))
        assertEquals(0x000000000001L, BluetoothProxyCodec.address("00:00:00:00:00:01"))
        assertEquals(0xAABBCCDDEEFFL, BluetoothProxyCodec.address("aa:bb:cc:dd:ee:ff"))
        assertNull(BluetoothProxyCodec.address("AA:BB:CC:DD:EE"))
        assertNull(BluetoothProxyCodec.address("AA:BB:CC:DD:EE:GG"))
        assertNull(BluetoothProxyCodec.address("AABBCCDDEEFF"))
    }

    @Test fun the_padding_is_cut_and_a_broken_structure_ends_the_data() {
        assertArrayEquals(EDDYSTONE, BluetoothProxyCodec.trim(padded(EDDYSTONE)))
        assertArrayEquals(EDDYSTONE, BluetoothProxyCodec.trim(EDDYSTONE))
        // A length that runs past the end: the structures before it are kept.
        assertArrayEquals(hex("020106"), BluetoothProxyCodec.trim(hex("02010609ff4c00")))
        assertArrayEquals(ByteArray(0), BluetoothProxyCodec.trim(ByteArray(0)))
        // Never more than ESPHome's 62.
        val long = ByteArray(80) { if (it % 2 == 0) 1 else 0x55 }
        assertEquals(62, BluetoothProxyCodec.trim(long).size)
    }

    @Test fun a_batch_encodes_byte_for_byte_as_esphome_sends_it() {
        // Worked by hand from api.proto: advertisements=1 { address=1 0xAABBCCDDEEFF,
        // rssi=2 sint32 -60 (zigzag 119), address_type=3 1, data=4 the 7 bytes }.
        val msg = BluetoothProxyCodec.response(listOf(advert()))
        assertEquals("0a1508ffddf7e6bcd72a1077180122070201060303aafe", msg.toByteArray().hex())
    }

    @Test fun an_advertisement_without_an_address_is_left_out() {
        val msg = BluetoothProxyCodec.response(listOf(BleAdvert("nonsense", -50, 0, EDDYSTONE), advert()))
        assertEquals(1, msg.advertisementsCount)
    }
}

class BluetoothProxyTest {
    private fun TestScope.collect(proxy: BluetoothProxy, into: MutableList<BluetoothLERawAdvertisementsResponse>) =
        proxy.advertisements().onEach { into += it }.launchIn(this)

    @Test fun no_scanning_until_collected_and_none_after() = runTest {
        val scanner = FakeScanner()
        val proxy = BluetoothProxy(scanner)
        runCurrent()
        assertEquals(0, scanner.starts)
        assertEquals(BleScanState.WAITING, proxy.state.value)
        val got = mutableListOf<BluetoothLERawAdvertisementsResponse>()
        val job = collect(proxy, got)
        runCurrent()
        assertTrue(scanner.scanning)
        assertEquals(BleScanState.SCANNING, proxy.state.value)
        job.cancel()
        runCurrent()
        assertEquals(false, scanner.scanning)
        assertEquals(BleScanState.WAITING, proxy.state.value)
    }

    @Test fun sixteen_go_at_once_and_the_rest_within_the_window() = runTest {
        val scanner = FakeScanner()
        val got = mutableListOf<BluetoothLERawAdvertisementsResponse>()
        val job = collect(BluetoothProxy(scanner), got)
        runCurrent()
        repeat(20) { scanner.hear(advert(it)) }
        runCurrent()
        assertEquals(listOf(16), got.map { it.advertisementsCount })
        advanceTimeBy(BluetoothProxyCodec.BATCH_WINDOW_MS + 1)
        assertEquals(listOf(16, 4), got.map { it.advertisementsCount })
        // Quiet: nothing is sent.
        advanceTimeBy(1_000)
        assertEquals(2, got.size)
        job.cancel()
    }

    @Test fun a_scan_that_cannot_start_is_tried_again_later() = runTest {
        val scanner = FakeScanner(mutableListOf(BleScanState.NO_PERMISSION))
        val proxy = BluetoothProxy(scanner, retryMs = 30_000)
        val job = collect(proxy, mutableListOf())
        runCurrent()
        assertEquals(BleScanState.NO_PERMISSION, proxy.state.value)
        assertEquals(1, scanner.starts)
        advanceTimeBy(30_001)
        assertEquals(2, scanner.starts)
        assertEquals(BleScanState.SCANNING, proxy.state.value)
        // Android drops the scan: stopped, and started again after the pause.
        scanner.fail()
        runCurrent()
        assertEquals(BleScanState.FAILED, proxy.state.value)
        advanceTimeBy(30_001)
        assertEquals(3, scanner.starts)
        assertEquals(BleScanState.SCANNING, proxy.state.value)
        job.cancel()
    }

    @Test fun a_tablet_without_bluetooth_stops_trying() = runTest {
        val scanner = FakeScanner(mutableListOf(BleScanState.UNSUPPORTED))
        val proxy = BluetoothProxy(scanner, retryMs = 1_000)
        val job = collect(proxy, mutableListOf())
        advanceTimeBy(10_000)
        assertEquals(1, scanner.starts)
        assertEquals(BleScanState.UNSUPPORTED, proxy.state.value)
        job.cancel()
    }
}

class EspHomeBluetoothTest {
    private fun TestScope.device(server: StubServer, proxy: BluetoothProxy?) = EspHomeDevice(
        coroutineContext = coroutineContext,
        server = server,
        deviceInfo = deviceInfoResponse { name = "test" },
        voiceAssistant = VoiceAssistant(coroutineContext, StubVoiceInput(), StubVoiceOutput()),
        bluetoothProxy = proxy,
    ).also { it.start() }

    private val raw = subscribeBluetoothLEAdvertisementsRequest { flags = 1 }

    @Test fun home_assistant_s_subscription_starts_the_scanner_and_its_unsubscribe_stops_it() = runTest {
        val server = StubServer()
        val scanner = FakeScanner()
        val d = device(server, BluetoothProxy(scanner))
        server.connected.value = true
        runCurrent()
        assertEquals(0, scanner.starts)
        d.handleMessage(raw)
        runCurrent()
        assertTrue(scanner.scanning)
        scanner.hear(advert())
        advanceTimeBy(BluetoothProxyCodec.BATCH_WINDOW_MS + 1)
        val sent = server.sent.filterIsInstance<BluetoothLERawAdvertisementsResponse>()
        assertEquals(1, sent.size)
        assertEquals("0a1508ffddf7e6bcd72a1077180122070201060303aafe", sent[0].toByteArray().hex())
        d.handleMessage(unsubscribeBluetoothLEAdvertisementsRequest { })
        runCurrent()
        assertEquals(false, scanner.scanning)
        d.close()
    }

    @Test fun a_disconnect_stops_the_scanner() = runTest {
        val server = StubServer()
        val scanner = FakeScanner()
        val d = device(server, BluetoothProxy(scanner))
        server.connected.value = true
        runCurrent()
        d.handleMessage(raw)
        runCurrent()
        assertTrue(scanner.scanning)
        d.handleMessage(disconnectRequest { })
        runCurrent()
        assertEquals(false, scanner.scanning)
        d.close()
    }

    @Test fun parsed_advertisements_are_not_offered() = runTest {
        val server = StubServer()
        val scanner = FakeScanner()
        val d = device(server, BluetoothProxy(scanner))
        d.handleMessage(subscribeBluetoothLEAdvertisementsRequest { flags = 0 })
        runCurrent()
        assertEquals(0, scanner.starts)
        d.close()
    }

    @Test fun with_the_proxy_off_a_subscription_does_nothing() = runTest {
        val server = StubServer()
        val d = device(server, null)
        d.handleMessage(raw)
        runCurrent()
        assertTrue(server.sent.none { it is BluetoothLERawAdvertisementsResponse })
        d.close()
    }
}
