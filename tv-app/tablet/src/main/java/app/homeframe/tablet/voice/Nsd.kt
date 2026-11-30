/*
 * Ported from Ava (https://github.com/brownard/Ava), Copyright 2025 Brownard,
 * licensed under the Apache License, Version 2.0 (tv-app/third_party/ava/LICENSE).
 * Modified for Homeframe: one file; ESPHome's TXT records as a real device sends
 * them (mac without colons, friendly_name); Timber replaced by VLog.
 */
package app.homeframe.tablet.voice

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo

/** The ESPHome version a satellite claims in mDNS (Ava's); Home Assistant reads it for display. */
const val ESPHOME_VERSION = "2025.9.0"

/**
 * `_esphomelib._tcp` on [port], so Home Assistant's ESPHome integration discovers the
 * tablet. No `api_encryption` record: plaintext, so Home Assistant asks for no key.
 */
class EspHomeNsd(name: String, port: Int, mac: String, friendlyName: String) {
    private val info = NsdServiceInfo().apply {
        serviceName = name
        serviceType = "_esphomelib._tcp"
        this.port = port
        setAttribute("version", ESPHOME_VERSION)
        setAttribute("mac", mac.replace(":", "").lowercase())
        setAttribute("friendly_name", friendlyName)
        setAttribute("platform", "HOST")
        setAttribute("board", "host")
        setAttribute("network", "wifi")
    }
    private var registered = false

    private val listener = object : NsdManager.RegistrationListener {
        override fun onServiceRegistered(info: NsdServiceInfo) {
            registered = true
            VLog.i("advertised as ${info.serviceName}._esphomelib._tcp")
        }
        override fun onRegistrationFailed(info: NsdServiceInfo, errorCode: Int) = VLog.w("mDNS registration failed ($errorCode)")
        override fun onServiceUnregistered(info: NsdServiceInfo) { registered = false }
        override fun onUnregistrationFailed(info: NsdServiceInfo, errorCode: Int) = VLog.w("mDNS unregistration failed ($errorCode)")
    }

    fun register(ctx: Context) {
        runCatching { ctx.getSystemService(NsdManager::class.java)?.registerService(info, NsdManager.PROTOCOL_DNS_SD, listener) }
            .onFailure { VLog.w("mDNS registration failed", it) }
    }

    fun unregister(ctx: Context) {
        runCatching { ctx.getSystemService(NsdManager::class.java)?.unregisterService(listener) }
    }
}
