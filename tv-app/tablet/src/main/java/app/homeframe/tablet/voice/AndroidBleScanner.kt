package app.homeframe.tablet.voice

import android.Manifest
import android.annotation.SuppressLint
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothManager
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build

/**
 * Bluetooth LE scanning for the proxy (BluetoothProxy.kt), on Android's scanner. Low
 * power mode: Android listens in short windows, which misses some advertisements but
 * barely touches the battery; sensors repeat theirs every few seconds. Results come one
 * by one (no report delay) and the proxy batches them itself.
 */
class AndroidBleScanner(context: Context) : BleScanner {
    private val ctx = context.applicationContext
    private var callback: ScanCallback? = null

    @SuppressLint("MissingPermission") // permitted() is checked first
    override fun start(onAdvert: (BleAdvert) -> Unit, onFailed: () -> Unit): BleScanState {
        stop()
        if (!ctx.packageManager.hasSystemFeature(PackageManager.FEATURE_BLUETOOTH_LE)) return BleScanState.UNSUPPORTED
        if (!permitted(ctx)) return BleScanState.NO_PERMISSION
        val adapter = ctx.getSystemService(BluetoothManager::class.java)?.adapter ?: return BleScanState.UNSUPPORTED
        if (!adapter.isEnabled) return BleScanState.BLUETOOTH_OFF
        val scanner = adapter.bluetoothLeScanner ?: return BleScanState.BLUETOOTH_OFF
        val cb = object : ScanCallback() {
            override fun onScanResult(callbackType: Int, result: ScanResult) = forward(result, onAdvert)
            override fun onBatchScanResults(results: MutableList<ScanResult>) = results.forEach { forward(it, onAdvert) }
            override fun onScanFailed(errorCode: Int) {
                VLog.w("Bluetooth scan failed: $errorCode")
                onFailed()
            }
        }
        val settings = ScanSettings.Builder()
            .setScanMode(ScanSettings.SCAN_MODE_LOW_POWER)
            .setCallbackType(ScanSettings.CALLBACK_TYPE_ALL_MATCHES)
            .setReportDelay(0)
            .build()
        return try {
            scanner.startScan(null, settings, cb)
            callback = cb
            VLog.i("Bluetooth proxy scanning")
            BleScanState.SCANNING
        } catch (e: SecurityException) {
            VLog.w("Bluetooth scan refused", e)
            BleScanState.NO_PERMISSION
        } catch (e: IllegalStateException) {
            // The adapter went off between the check and the start.
            BleScanState.BLUETOOTH_OFF
        }
    }

    @SuppressLint("MissingPermission")
    override fun stop() {
        val cb = callback ?: return
        callback = null
        runCatching {
            ctx.getSystemService(BluetoothManager::class.java)?.adapter?.bluetoothLeScanner?.stopScan(cb)
        }.onFailure { VLog.w("Bluetooth scan did not stop cleanly", it) }
        VLog.i("Bluetooth proxy stopped scanning")
    }

    private fun forward(result: ScanResult, onAdvert: (BleAdvert) -> Unit) {
        val bytes = result.scanRecord?.bytes ?: return
        onAdvert(BleAdvert(result.device.address, result.rssi, addressType(result.device), bytes))
    }

    private fun addressType(device: BluetoothDevice): Int =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.VANILLA_ICE_CREAM &&
            device.addressType == BluetoothDevice.ADDRESS_TYPE_RANDOM) 1 else 0

    companion object {
        /**
         * Android 12 and later: Nearby devices (BLUETOOTH_SCAN, declared never for
         * location). Before 12, scanning needs the location permission instead.
         */
        val PERMISSION: String = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) Manifest.permission.BLUETOOTH_SCAN
        else Manifest.permission.ACCESS_FINE_LOCATION

        fun permitted(ctx: Context): Boolean = ctx.checkSelfPermission(PERMISSION) == PackageManager.PERMISSION_GRANTED
    }
}
