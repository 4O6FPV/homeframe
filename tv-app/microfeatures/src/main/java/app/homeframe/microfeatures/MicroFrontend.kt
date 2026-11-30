/*
 * Ported from Ava (https://github.com/brownard/Ava), Copyright 2025 Brownard,
 * licensed under the Apache License, Version 2.0 (tv-app/third_party/ava/LICENSE).
 * Modified for Homeframe: package renamed.
 */
package app.homeframe.microfeatures

import java.nio.ByteBuffer

class ProcessOutput(val features: FloatArray, val samplesRead: Int)

class MicroFrontend : AutoCloseable {
    private external fun newNativeFrontend(): Long
    private external fun deleteNativeFrontend(nativeFrontend: Long)
    private external fun processSamples(nativeFrontend: Long, audio: ByteBuffer): ProcessOutput

    private var nativeFrontend = newNativeFrontend()

    fun processSamples(audio: ByteBuffer): ProcessOutput {
        return processSamples(nativeFrontend, audio)
    }

    private fun delete() {
        if (nativeFrontend != -1L) {
            deleteNativeFrontend(nativeFrontend)
            nativeFrontend = -1L
        }
    }

    override fun close() {
        delete()
    }

    protected fun finalize() {
        delete()
    }

    companion object {
        external fun initJni(processOutputClass: Class<ProcessOutput>)

        init {
            System.loadLibrary("microfeatures")
            initJni(ProcessOutput::class.java)
        }
    }
}


