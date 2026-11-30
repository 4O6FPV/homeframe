package app.homeframe.tablet.voice

import android.util.Log

/**
 * The voice satellite's log, in place of Ava's Timber: android.util.Log, which in a
 * plain JVM unit test is a stub that throws; there it says nothing.
 */
internal object VLog {
    private const val TAG = "HfVoice"

    fun d(msg: String) = quiet { Log.d(TAG, msg) }
    fun i(msg: String) = quiet { Log.i(TAG, msg) }
    fun w(msg: String, t: Throwable? = null) = quiet { if (t == null) Log.w(TAG, msg) else Log.w(TAG, "$msg (${t.javaClass.simpleName}: ${t.message})") }
    fun e(msg: String, t: Throwable? = null) = quiet { if (t == null) Log.e(TAG, msg) else Log.e(TAG, msg, t) }

    private inline fun quiet(block: () -> Unit) {
        try { block() } catch (_: RuntimeException) { }
    }
}
