package app.homeframe.esphomeproto.api

/**
 * What a Bluetooth proxy can do, as `DeviceInfoResponse.bluetooth_proxy_feature_flags`
 * says it (ESPHome's `bluetooth_proxy.h` `BluetoothProxyFeature`, aioesphomeapi's
 * `BluetoothProxyFeature`): Home Assistant reads these bits to decide what to ask.
 */
enum class BluetoothProxyFeature(val flag: Int) {
    PASSIVE_SCAN(1 shl 0),
    ACTIVE_CONNECTIONS(1 shl 1),
    REMOTE_CACHING(1 shl 2),
    PAIRING(1 shl 3),
    CACHE_CLEARING(1 shl 4),
    RAW_ADVERTISEMENTS(1 shl 5),
    STATE_AND_MODE(1 shl 6),
    ;

    companion object {
        fun flags(vararg features: BluetoothProxyFeature): Int = features.fold(0) { acc, f -> acc or f.flag }
    }
}

/** `SubscribeBluetoothLEAdvertisementsRequest.flags` (ESPHome's `BluetoothProxySubscriptionFlag`). */
object BluetoothProxySubscriptionFlag {
    /** Raw advertisements (`BluetoothLERawAdvertisementsResponse`), not parsed ones. */
    const val RAW_ADVERTISEMENTS = 1 shl 0
}
