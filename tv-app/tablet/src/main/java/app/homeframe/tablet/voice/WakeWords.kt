/*
 * Ported from Ava (https://github.com/brownard/Ava), Copyright 2025 Brownard,
 * licensed under the Apache License, Version 2.0 (tv-app/third_party/ava/LICENSE).
 * Modified for Homeframe: the wake word model descriptions, the asset provider,
 * the microWakeWord detector, its TFLite model and its input tensor in one file;
 * the JSON is read with kotlinx's tree API (no serialization plugin here); no
 * custom wake word folders.
 */
package app.homeframe.tablet.voice

import android.content.res.AssetManager
import app.homeframe.microfeatures.MicroFrontend
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.floatOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import org.tensorflow.lite.DataType
import org.tensorflow.lite.Interpreter
import java.io.FileInputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.channels.FileChannel
import kotlin.math.roundToInt

/** A model's JSON (micro-wake-word-models' format), the parts the detector needs. */
data class WakeWordModel(
    val type: String,
    val wake_word: String,
    val model: String,
    val micro: Micro,
    val trained_languages: List<String> = listOf(),
) {
    data class Micro(val probability_cutoff: Float, val sliding_window_size: Int)

    companion object {
        /** Null when it is not a microWakeWord model this detector can run. */
        fun parse(text: String): WakeWordModel? = runCatching {
            val o = Json.parseToJsonElement(text).jsonObject
            fun JsonObject.s(k: String) = (this[k] as? JsonPrimitive)?.takeIf { it.isString }?.content
            val micro = o["micro"]?.jsonObject ?: return null
            WakeWordModel(
                type = o.s("type") ?: return null,
                wake_word = o.s("wake_word") ?: return null,
                model = o.s("model") ?: return null,
                micro = Micro(
                    probability_cutoff = (micro["probability_cutoff"] as? JsonPrimitive)?.floatOrNull ?: return null,
                    sliding_window_size = (micro["sliding_window_size"] as? JsonPrimitive)?.intOrNull ?: return null,
                ),
                trained_languages = (o["trained_languages"] as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.content } ?: listOf(),
            ).takeIf { it.type == "micro" }
        }.getOrNull()
    }
}

data class WakeWordWithId(
    val id: String,
    val wakeWord: WakeWordModel,
    val load: suspend () -> ByteBuffer,
)

/** The models in the APK's assets: `wakeWords/` (selectable) and `stopWords/`. */
class AssetWakeWordProvider(private val assets: AssetManager, private val path: String) {
    @Volatile private var cached: List<WakeWordWithId>? = null

    suspend fun get(): List<WakeWordWithId> = cached ?: withContext(Dispatchers.IO) {
        val names = assets.list(path)?.filter { it.endsWith(".json") }?.sorted() ?: emptyList()
        names.mapNotNull { name ->
            val model = runCatching { assets.open("$path/$name").use { it.readBytes().decodeToString() } }
                .getOrNull()?.let { WakeWordModel.parse(it) }
            if (model == null) { VLog.w("wake word $name is not a microWakeWord model"); return@mapNotNull null }
            WakeWordWithId(name.removeSuffix(".json"), model) { loadModel("$path/${model.model}") }
        }.also { cached = it }
    }

    /** Mapped straight from the APK (assets are stored uncompressed: see build.gradle.kts). */
    private suspend fun loadModel(modelPath: String): ByteBuffer = withContext(Dispatchers.IO) {
        assets.openFd(modelPath).use { fd ->
            FileInputStream(fd.fileDescriptor).use { stream ->
                stream.channel.map(FileChannel.MapMode.READ_ONLY, fd.startOffset, fd.declaredLength)
            }
        }
    }

    companion object {
        const val WAKE_WORDS = "wakeWords"
        const val STOP_WORDS = "stopWords"
    }
}

/** [WakeWord] with microWakeWord models: one front end, any number of models. */
class MicroWakeWord : WakeWord {
    private var detector: MicroWakeWordDetector? = null

    override suspend fun setWakeWords(wakeWords: List<WakeWordWithId>) {
        clearWakeWords()
        detector = MicroWakeWordDetector(wakeWords.mapNotNull { w ->
            runCatching {
                MicroWakeWordModel(w.id, w.load(), w.wakeWord.micro.probability_cutoff, w.wakeWord.micro.sliding_window_size)
            }.onFailure { VLog.e("wake word ${w.id} would not load", it) }.getOrNull()
        })
    }

    override fun clearWakeWords() {
        detector?.close()
        detector = null
    }

    override fun detect(audio: ByteBuffer) = detector?.detect(audio)?.map { it.id }?.toList() ?: emptyList()

    override fun close() = clearWakeWords()
}

private const val SAMPLES_PER_CHUNK = 160 // 10 ms at 16 kHz
private const val BYTES_PER_SAMPLE = 2
private const val BYTES_PER_CHUNK = SAMPLES_PER_CHUNK * BYTES_PER_SAMPLE

/** Copies as much of [src] as fits. */
fun ByteBuffer.fillFrom(src: ByteBuffer): Int {
    val remaining = remaining()
    if (remaining == 0) return 0
    val srcRemaining = src.remaining()
    return if (srcRemaining <= remaining) {
        put(src)
        srcRemaining
    } else {
        val limit = src.limit()
        src.limit(src.position() + remaining)
        put(src)
        src.limit(limit)
        remaining
    }
}

class MicroWakeWordDetector(private val wakeWords: List<MicroWakeWordModel>) : AutoCloseable {
    private val frontend = MicroFrontend()
    private val buffer = ByteBuffer.allocateDirect(BYTES_PER_CHUNK)

    fun detect(audio: ByteBuffer) = sequence {
        val detections = mutableSetOf<String>()
        buffer.fillFrom(audio)
        while (buffer.flip().remaining() == BYTES_PER_CHUNK) {
            val out = frontend.processSamples(buffer)
            buffer.position(buffer.position() + out.samplesRead * BYTES_PER_SAMPLE)
            buffer.compact()
            buffer.fillFrom(audio)
            if (out.features.isEmpty()) continue
            for (wakeWord in wakeWords) {
                if (wakeWord.processAudioFeatures(out.features) && detections.add(wakeWord.id)) yield(wakeWord)
            }
        }
        buffer.compact()
    }

    override fun close() {
        frontend.close()
        wakeWords.forEach { it.close() }
    }
}

class MicroWakeWordModel(
    val id: String,
    model: ByteBuffer,
    private val probabilityCutoff: Float,
    private val slidingWindowSize: Int,
) : AutoCloseable {
    private val interpreter = Interpreter(model)
    private val input: TensorBuffer
    private val outputScale: Float
    private val outputZeroPoint: Int
    private val probabilities = ArrayDeque<Float>(slidingWindowSize)

    init {
        interpreter.allocateTensors()
        val inputDetails = interpreter.getInputTensor(0)
        val q = inputDetails.quantizationParams()
        input = TensorBuffer.create(inputDetails.dataType(), inputDetails.shape(), q.scale, q.zeroPoint)
        val outputQ = interpreter.getOutputTensor(0).quantizationParams()
        outputScale = outputQ.scale
        outputZeroPoint = outputQ.zeroPoint
    }

    fun processAudioFeatures(features: FloatArray): Boolean {
        if (features.isEmpty()) return false
        input.put(features)
        if (!input.isComplete) return false
        val output = Array(1) { ByteArray(1) }
        interpreter.run(input.getTensor(), output)
        input.clear()
        val probability = (output[0][0].toUByte().toFloat() - outputZeroPoint) * outputScale
        if (probabilities.size == slidingWindowSize) probabilities.removeFirst()
        probabilities.add(probability)
        return probabilities.size == slidingWindowSize && probabilities.average() > probabilityCutoff
    }

    override fun close() = interpreter.close()
}

abstract class TensorBuffer(dataType: DataType, shape: IntArray, val scale: Float, val zeroPoint: Int) {
    private val flatSize: Int = shape.reduce { acc, i -> acc * i }
    protected val buffer: ByteBuffer = ByteBuffer.allocateDirect(flatSize * dataType.byteSize()).order(ByteOrder.nativeOrder())

    val isComplete get() = !buffer.hasRemaining()

    abstract fun put(src: FloatArray)

    fun getTensor(): ByteBuffer = buffer.duplicate().order(ByteOrder.nativeOrder()).apply { flip() }

    fun clear() { buffer.clear() }

    fun quantize(value: Float): Float = (value / scale) + zeroPoint

    companion object {
        fun create(dataType: DataType, shape: IntArray, scale: Float, zeroPoint: Int): TensorBuffer = when (dataType) {
            DataType.FLOAT32 -> TensorBufferFloat(shape, scale, zeroPoint)
            DataType.UINT8, DataType.INT8 -> TensorBufferUint8(shape, scale, zeroPoint)
            else -> throw IllegalArgumentException("Unsupported data type: $dataType")
        }
    }
}

class TensorBufferUint8(shape: IntArray, scale: Float, zeroPoint: Int) : TensorBuffer(DataType.UINT8, shape, scale, zeroPoint) {
    override fun put(src: FloatArray) { for (v in src) buffer.put(quantize(v).roundToInt().toByte()) }
}

class TensorBufferFloat(shape: IntArray, scale: Float, zeroPoint: Int) : TensorBuffer(DataType.FLOAT32, shape, scale, zeroPoint) {
    override fun put(src: FloatArray) { for (v in src) buffer.putFloat(quantize(v)) }
}
