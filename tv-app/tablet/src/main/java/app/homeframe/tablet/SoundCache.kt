package app.homeframe.tablet

import android.content.Context
import android.util.Log
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/**
 * The tablet's own copies of the alarm sounds its next rings use (and the sleep sound
 * playing, [SleepPlayer]), fetched from
 * `/api/alarms/sounds/<id>/file` whenever the served rings change. The native ring
 * plays from here, so it rings with the chosen sound even when the server cannot be
 * reached at the moment it goes off. A sound no ring names any more is deleted.
 */
object SoundCache {
    private const val TAG = "HfAlarm"
    /** Enough for a week of a sound a day, and then some. */
    private const val KEEP = 12
    private val io = Executors.newSingleThreadExecutor()
    private val http = OkHttpClient.Builder()
        .connectTimeout(10, TimeUnit.SECONDS)
        .readTimeout(60, TimeUnit.SECONDS)
        .build()

    private fun dir(ctx: Context) = File(ctx.filesDir, "alarm-sounds").apply { mkdirs() }

    /** The cached file for [sound], or null when there is none yet. */
    fun file(ctx: Context, sound: String): File? {
        if (!AlarmRing.SOUND_ID.matches(sound)) return null
        return File(dir(ctx), sound).takeIf { it.isFile && it.length() > 0 }
    }

    /** Fetch what [rings] need and drop what nothing needs; in the background. */
    fun keep(ctx: Context, rings: List<AlarmRing>) {
        val app = ctx.applicationContext
        val wanted = rings.map { it.sound }.filter { AlarmRing.SOUND_ID.matches(it) }.distinct().take(KEEP)
        io.execute {
            Prefs.init(app)
            val base = Prefs.serverUrl
            for (sound in wanted) {
                if (file(app, sound) != null || base.isEmpty()) continue
                fetch(app, base, sound)
            }
            val inUse = wanted + listOfNotNull(SleepPlayer.current())
            dir(app).listFiles()?.forEach { f ->
                if (f.name !in inUse && !f.name.endsWith(".part")) f.delete()
            }
        }
    }

    /** [sound]'s file, fetched first when the tablet has none; [done] with null when it cannot be had. */
    fun ensure(ctx: Context, sound: String, done: (File?) -> Unit) {
        val app = ctx.applicationContext
        io.execute {
            Prefs.init(app)
            if (file(app, sound) == null && Prefs.serverUrl.isNotEmpty()) fetch(app, Prefs.serverUrl, sound)
            done(file(app, sound))
        }
    }

    private fun fetch(ctx: Context, base: String, sound: String) {
        val part = File(dir(ctx), "$sound.part")
        try {
            http.newCall(Request.Builder().url("$base/api/alarms/sounds/$sound/file").build()).execute().use { r ->
                if (!r.isSuccessful) { Log.w(TAG, "sound $sound: HTTP ${r.code}"); return }
                r.body?.byteStream()?.use { input -> part.outputStream().use { input.copyTo(it) } } ?: return
            }
            if (!part.renameTo(File(dir(ctx), sound))) part.delete()
            Log.i(TAG, "sound $sound kept for the native ring")
        } catch (e: Exception) {
            part.delete()
            Log.w(TAG, "sound $sound not fetched (${e.javaClass.simpleName}); the next served rings try again")
        }
    }
}
