package app.homeframe.tablet.voice

import app.homeframe.esphomeproto.api.BluetoothLERawAdvertisementsResponse
import app.homeframe.esphomeproto.api.BluetoothProxyFeature
import app.homeframe.esphomeproto.api.bluetoothLERawAdvertisement
import app.homeframe.esphomeproto.api.bluetoothLERawAdvertisementsResponse
import com.google.protobuf.ByteString
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.buffer
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.flow.channelFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock

/** One advertisement the tablet heard: what Home Assistant gets of it. */
class BleAdvert(
    /** `AA:BB:CC:DD:EE:FF`, as Android gives it. */
    val address: String,
    val rssi: Int,
    /** ESPHome's: 0 public, 1 random. */
    val addressType: Int,
    /** The advertisement's bytes as heard (with the scan response, when there was one). */
    val data: ByteArray,
)

/** Why the proxy is not forwarding, or that it is: the report's `bluetooth_proxy`. */
enum class BleScanState(val wire: String) {
    /** Home Assistant has not asked for advertisements (not connected yet, or not subscribed). */
    WAITING("waiting"),
    SCANNING("scanning"),
    NO_PERMISSION("no_permission"),
    BLUETOOTH_OFF("bluetooth_off"),
    /** No Bluetooth LE on this tablet. */
    UNSUPPORTED("unsupported"),
    /** Android refused the scan (too many starts, or the stack failed); tried again soon. */
    FAILED("failed"),
}

/** The tablet's Bluetooth LE scanner (AndroidBleScanner.kt; a fake in tests). */
interface BleScanner {
    /** Starts scanning, every advertisement to [onAdvert]; what happened ([BleScanState.SCANNING] when it runs). */
    fun start(onAdvert: (BleAdvert) -> Unit, onFailed: () -> Unit): BleScanState

    fun stop()
}

/** The wire side of the proxy, apart from Android, so tests can check it byte for byte. */
object BluetoothProxyCodec {
    /** ESPHome's batch: at most this many advertisements a message (BLUETOOTH_PROXY_ADVERTISEMENT_BATCH_SIZE). */
    const val BATCH_SIZE = 16

    /** How long an advertisement waits for others to share its message. ESPHome flushes on a 100 ms timer. */
    const val BATCH_WINDOW_MS = 100L

    /** A legacy advertisement and its scan response: 31 bytes each, ESPHome's 62. */
    const val MAX_DATA = 62

    /** Passive scanning, sent raw: what the tablet offers. No GATT connections (yet). */
    val FEATURES = BluetoothProxyFeature.flags(BluetoothProxyFeature.PASSIVE_SCAN, BluetoothProxyFeature.RAW_ADVERTISEMENTS)

    /** `AA:BB:CC:DD:EE:FF` as ESPHome sends it: the six bytes, big end first, in a uint64. Null when it is not a MAC. */
    fun address(mac: String): Long? {
        val parts = mac.split(':')
        if (parts.size != 6) return null
        var out = 0L
        for (p in parts) {
            if (p.length != 2) return null
            val b = p.toIntOrNull(16) ?: return null
            out = (out shl 8) or b.toLong()
        }
        return out
    }

    /**
     * The advertising data as it was sent, without Android's zero padding: AD structures
     * (a length byte, then that many bytes) until a zero length or the end. At most [MAX_DATA].
     */
    fun trim(record: ByteArray): ByteArray {
        var i = 0
        val end = minOf(record.size, MAX_DATA)
        while (i < end) {
            val len = record[i].toInt() and 0xFF
            if (len == 0 || i + 1 + len > end) break
            i += 1 + len
        }
        return record.copyOf(i)
    }

    /** One message for a batch; advertisements without a usable address are left out. */
    fun response(batch: List<BleAdvert>): BluetoothLERawAdvertisementsResponse = bluetoothLERawAdvertisementsResponse {
        for (a in batch) {
            val addr = address(a.address) ?: continue
            advertisements += bluetoothLERawAdvertisement {
                address = addr
                rssi = a.rssi
                addressType = a.addressType.coerceIn(0, 4)
                data = ByteString.copyFrom(trim(a.data))
            }
        }
    }
}

/**
 * The tablet as an ESPHome Bluetooth proxy (#241): while Home Assistant is subscribed
 * ([advertisements] is collected), the scanner runs and what it hears goes to Home
 * Assistant in batches, raw, as an ESP32 proxy sends it. Not collected, the scanner
 * is off: no scanning while Home Assistant is away or the proxy is off.
 */
class BluetoothProxy(
    private val scanner: BleScanner,
    private val retryMs: Long = 30_000L,
) {
    private val _state = MutableStateFlow(BleScanState.WAITING)
    val state: StateFlow<BleScanState> = _state.asStateFlow()

    /** Batches of advertisements as messages, for as long as it is collected. */
    fun advertisements(): Flow<BluetoothLERawAdvertisementsResponse> = channelFlow {
        val pending = ArrayList<BleAdvert>(BluetoothProxyCodec.BATCH_SIZE)
        val lock = Mutex()
        suspend fun flush() {
            val batch = lock.withLock {
                if (pending.isEmpty()) return
                pending.toList().also { pending.clear() }
            }
            val msg = BluetoothProxyCodec.response(batch)
            if (msg.advertisementsCount > 0) send(msg)
        }
        launch {
            while (true) {
                delay(BluetoothProxyCodec.BATCH_WINDOW_MS)
                flush()
            }
        }
        heard().collect { advert ->
            val full = lock.withLock {
                pending.add(advert)
                pending.size >= BluetoothProxyCodec.BATCH_SIZE
            }
            if (full) flush()
        }
    }

    /** The scanner's advertisements; a scan that will not start is tried again every [retryMs]. */
    private fun heard(): Flow<BleAdvert> = callbackFlow {
        val failed = MutableStateFlow(0)
        val job = launch {
            while (true) {
                val seen = failed.value
                val s = scanner.start(onAdvert = { trySend(it) }, onFailed = { failed.value++ })
                _state.value = s
                if (s == BleScanState.SCANNING) {
                    // Until Android says the scan failed; then start again after the pause.
                    failed.first { it != seen }
                    _state.value = BleScanState.FAILED
                    scanner.stop()
                }
                if (s == BleScanState.UNSUPPORTED) break
                delay(retryMs)
            }
        }
        awaitClose {
            job.cancel()
            scanner.stop()
            _state.value = BleScanState.WAITING
        }
    }.buffer(256, BufferOverflow.DROP_OLDEST)
}
