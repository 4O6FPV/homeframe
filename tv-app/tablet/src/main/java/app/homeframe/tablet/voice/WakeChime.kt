package app.homeframe.tablet.voice

import android.content.Context
import android.media.AudioAttributes
import android.media.MediaMetadataRetriever
import android.media.SoundPool
import android.os.Handler
import android.os.Looper
import java.io.File

/**
 * The wake sound, decoded once when the satellite starts and played at once on a wake: a
 * Media3 player is built and prepared at each play, which starts the sound late. Its own
 * player, too: Home Assistant's run start rebuilds the reply player, which would cut the
 * sound off if it were playing there. [play] answers when the sound has been heard (its
 * length and a little for the speaker), and the microphone opens then.
 */
class SoundPoolChime(ctx: Context, asset: String) : Chime {
    private val pool = SoundPool.Builder()
        .setMaxStreams(1)
        .setAudioAttributes(
            AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_ASSISTANT)
                .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                .build(),
        )
        .build()
    private val handler = Handler(Looper.getMainLooper())
    @Volatile private var ready = false
    private val soundId: Int
    private val lengthMs: Long

    init {
        // SoundPool reads a file; an asset compressed in the APK has no descriptor of its own.
        val file = File(ctx.cacheDir, asset.substringAfterLast('/'))
        ctx.assets.open(asset).use { input -> file.outputStream().use { input.copyTo(it) } }
        lengthMs = runCatching {
            // Not `use`: MediaMetadataRetriever is AutoCloseable only from Android 10.
            val r = MediaMetadataRetriever()
            try {
                r.setDataSource(file.path)
                r.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DURATION)?.toLong()
            } finally {
                r.release()
            }
        }.getOrNull() ?: DEFAULT_LENGTH_MS
        pool.setOnLoadCompleteListener { _, _, status -> ready = status == 0 }
        soundId = pool.load(file.path, 1)
    }

    override fun play(gain: Float, onCompletion: () -> Unit): Boolean {
        if (!ready) return false
        if (gain <= 0f) {
            handler.post(onCompletion)
            return true
        }
        if (pool.play(soundId, gain, gain, 1, 0, 1f) == 0) return false
        handler.postDelayed(onCompletion, lengthMs + SPEAKER_MS)
        return true
    }

    override fun close() {
        handler.removeCallbacksAndMessages(null)
        pool.release()
    }

    private companion object {
        const val DEFAULT_LENGTH_MS = 800L
        /** The speaker's output delay: the end of the sound is still playing this long after. */
        const val SPEAKER_MS = 60L
    }
}
