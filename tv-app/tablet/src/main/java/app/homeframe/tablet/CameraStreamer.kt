package app.homeframe.tablet

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.ImageFormat
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureRequest
import android.hardware.camera2.params.OutputConfiguration
import android.hardware.camera2.params.SessionConfiguration
import android.media.MediaCodec
import android.media.MediaCodecInfo
import android.media.ImageReader
import android.media.MediaFormat
import android.os.Bundle
import android.os.Handler
import android.os.HandlerThread
import android.os.SystemClock
import android.util.Log
import android.util.Range
import android.view.Surface
import androidx.core.content.ContextCompat
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit

/**
 * The front camera as a security camera: Camera2 into the hardware H.264 encoder
 * (MediaCodec, surface input), pushed over RTSP ([RtspPublisher]) to go2rtc, which
 * Frigate takes as a camera. Nothing is recorded or kept on the tablet: encoded frames
 * go to the socket or nowhere.
 *
 * One worker thread per wanted config: camera and encoder up, the stream's SPS/PPS
 * from the encoder, then the RTSP handshake and frames until something breaks; then
 * everything down and again after a [Backoff]. [want] with a new config restarts it,
 * [stop] ends it. [AgentService] decides when (CameraPolicy) and holds the camera
 * foreground-service type while it runs.
 *
 * Face wake shares the camera: each session also feeds a small YUV output to
 * [FaceSense] (see [FrontCamera]), so the camera is never opened twice.
 */
class CameraStreamer(private val ctx: Context) {
    @Volatile var streaming = false; private set
    /** Why the last session ended, for `camera_error`; null while streaming. */
    @Volatile var error: String? = null; private set

    private var current: CameraConfig? = null
    private var worker: Thread? = null
    @Volatile private var running = false
    @Volatile private var publisher: RtspPublisher? = null

    /** An intercom call has the camera ([CallCamera]): the stream is stopped and does not start. */
    @Volatile var held = false; private set

    /**
     * A call takes the camera (the stream ends before this returns), or gives it back
     * (the service's next look starts the stream again, if it should run).
     */
    @Synchronized fun hold(on: Boolean) {
        if (on == held) return
        held = on
        if (on) stop()
        Log.i(TAG, if (on) "camera stream paused for a call" else "camera stream free again")
    }

    @Synchronized fun want(cfg: CameraConfig) {
        if (!CameraOwners.stream(wanted = true, callHolds = held)) return
        if (cfg == current && worker?.isAlive == true) return
        stop()
        // The camera is the stream's from here: face wake closes its own and takes
        // frames from the stream's session instead (FaceSense).
        FaceSense.streamerHolds(true)
        current = cfg
        running = true
        worker = Thread({ loop(cfg) }, "hf-camera").also { it.start() }
        Log.i(TAG, "camera stream starting: $cfg")
    }

    @Synchronized fun stop() {
        val w = worker ?: return
        running = false
        publisher?.close()
        w.interrupt()
        w.join(5_000)
        worker = null
        current = null
        streaming = false
        FaceSense.streamerHolds(false)
        Log.i(TAG, "camera stream stopped")
    }

    private fun loop(cfg: CameraConfig) {
        val backoff = Backoff()
        while (running) {
            var startedAt = 0L
            try {
                session(cfg) { startedAt = SystemClock.elapsedRealtime() }
            } catch (e: InterruptedException) {
                break
            } catch (e: RtspException) {
                error = e.reason
            } catch (e: Exception) {
                // Never e.message: an exception from the network may name the address.
                error = "camera failed (${e.javaClass.simpleName})"
            }
            streaming = false
            if (!running) break
            // A session that ran a while was a working setup that dropped: start the wait over.
            if (startedAt != 0L && SystemClock.elapsedRealtime() - startedAt > 30_000) backoff.reset()
            Log.w(TAG, "camera stream down: $error")
            try { Thread.sleep(backoff.next()) } catch (e: InterruptedException) { break }
        }
        streaming = false
    }

    private fun session(cfg: CameraConfig, onStreaming: () -> Unit) {
        val url = RtspUrl.parse(cfg.url) ?: throw RtspException("bad stream URL")
        val cam = FrontCamera.open(ctx, cfg)
        try {
            val enc = cam.encoder
            val info = MediaCodec.BufferInfo()
            var sps: ByteArray? = null
            var pps: ByteArray? = null
            val headerBy = SystemClock.elapsedRealtime() + 10_000
            while (sps == null || pps == null) {
                checkRunning(cam)
                if (SystemClock.elapsedRealtime() > headerBy) throw RtspException("encoder gave no stream header")
                val i = enc.dequeueOutputBuffer(info, 100_000)
                if (i == MediaCodec.INFO_OUTPUT_FORMAT_CHANGED) {
                    val f = enc.outputFormat
                    f.getByteBuffer("csd-0")?.let { b -> H264.split(ByteArray(b.remaining()).also { b.get(it) }).forEach { if (H264.type(it) == H264.NAL_SPS) sps = it } }
                    f.getByteBuffer("csd-1")?.let { b -> H264.split(ByteArray(b.remaining()).also { b.get(it) }).forEach { if (H264.type(it) == H264.NAL_PPS) pps = it } }
                } else if (i >= 0) {
                    for (nal in nalsOf(enc, i, info)) when (H264.type(nal)) {
                        H264.NAL_SPS -> sps = nal
                        H264.NAL_PPS -> pps = nal
                    }
                    enc.releaseOutputBuffer(i, false)
                }
            }
            val pub = RtspPublisher(url)
            publisher = pub
            try {
                pub.start(sps!!, pps!!)
                enc.setParameters(Bundle().apply { putInt(MediaCodec.PARAMETER_KEY_REQUEST_SYNC_FRAME, 0) })
                streaming = true
                error = null
                onStreaming()
                Log.i(TAG, "camera streaming to ${RtspUrl.mask(cfg.url)}")
                var keyed = false
                var lastFrame = SystemClock.elapsedRealtime()
                while (true) {
                    checkRunning(cam)
                    val i = enc.dequeueOutputBuffer(info, 100_000)
                    if (i >= 0) {
                        val nals = nalsOf(enc, i, info)
                        val config = info.flags and MediaCodec.BUFFER_FLAG_CODEC_CONFIG != 0
                        enc.releaseOutputBuffer(i, false)
                        if (config) {
                            nals.forEach { if (H264.type(it) == H264.NAL_SPS) sps = it else if (H264.type(it) == H264.NAL_PPS) pps = it }
                            continue
                        }
                        val idr = nals.any { H264.type(it) == H264.NAL_IDR }
                        if (!keyed && !idr) continue // a viewer can start from nothing but a key frame
                        keyed = true
                        // Parameter sets before every key frame, so go2rtc can pick the stream up anywhere.
                        val unit = if (idr && nals.none { H264.type(it) == H264.NAL_SPS }) listOf(sps!!, pps!!) + nals else nals
                        pub.send(unit, info.presentationTimeUs)
                        lastFrame = SystemClock.elapsedRealtime()
                    }
                    if (SystemClock.elapsedRealtime() - lastFrame > 10_000) throw RtspException("camera stalled")
                }
            } finally {
                publisher = null
                pub.close()
            }
        } finally {
            cam.close()
        }
    }

    private fun checkRunning(cam: FrontCamera) {
        if (!running || Thread.currentThread().isInterrupted) throw InterruptedException()
        cam.failed?.let { throw RtspException(it) }
    }

    private fun nalsOf(enc: MediaCodec, index: Int, info: MediaCodec.BufferInfo): List<ByteArray> {
        val buf = enc.getOutputBuffer(index) ?: return emptyList()
        if (info.size <= 0) return emptyList()
        buf.position(info.offset)
        buf.limit(info.offset + info.size)
        val bytes = ByteArray(info.size).also { buf.get(it) }
        return H264.split(bytes)
    }

    companion object {
        private const val TAG = "HfCamera"

        fun permitted(ctx: Context): Boolean =
            ContextCompat.checkSelfPermission(ctx, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED
    }
}

/**
 * The front camera feeding a started H.264 encoder's input surface, and beside it a
 * small YUV output for face wake ([FaceSense.streamFrame]). Camera2 guarantees a
 * private stream up to preview size with a preview-sized YUV one on every hardware
 * level (LEGACY included), and the frames are only looked at while the screen rests.
 * A camera that will not take the pair streams without it.
 */
internal class FrontCamera private constructor(
    val encoder: MediaCodec,
    private val surface: Surface,
    private val thread: HandlerThread,
) {
    private var faces: ImageReader? = null
    @Volatile var failed: String? = null
    private var device: CameraDevice? = null
    private var session: CameraCaptureSession? = null

    fun close() {
        runCatching { session?.close() }
        runCatching { device?.close() }
        runCatching { encoder.stop() }
        runCatching { encoder.release() }
        runCatching { surface.release() }
        if (faces != null) FaceSense.streamTap(false)
        runCatching { faces?.close() }
        thread.quitSafely()
    }

    companion object {
        private const val TAG = "HfCamera"

        /** A capture session on [outputs], or null when the camera will not take them. */
        private fun configure(device: CameraDevice, outputs: List<Surface>, handler: Handler): CameraCaptureSession? {
            val configured = LinkedBlockingQueue<Any>()
            device.createCaptureSession(
                SessionConfiguration(
                    SessionConfiguration.SESSION_REGULAR, outputs.map { OutputConfiguration(it) },
                    { r -> handler.post(r) },
                    object : CameraCaptureSession.StateCallback() {
                        override fun onConfigured(s: CameraCaptureSession) { configured.offer(s) }
                        override fun onConfigureFailed(s: CameraCaptureSession) { configured.offer(Unit) }
                    },
                ),
            )
            return configured.poll(10, TimeUnit.SECONDS) as? CameraCaptureSession
        }

        @SuppressLint("MissingPermission") // checked first: CameraStreamer.permitted
        fun open(ctx: Context, cfg: CameraConfig): FrontCamera {
            if (!CameraStreamer.permitted(ctx)) throw RtspException("no camera permission")
            val mgr = ctx.getSystemService(CameraManager::class.java) ?: throw RtspException("no camera")
            val id = FaceSense.frontId(mgr) ?: throw RtspException("no front camera")
            val chars = mgr.getCameraCharacteristics(id)
            val map = chars.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP) ?: throw RtspException("no camera sizes")
            val sizes = map.getOutputSizes(MediaCodec::class.java)?.map { it.width to it.height }.orEmpty()
            val (w, h) = CameraChoice.size(sizes, cfg.width to cfg.height) ?: throw RtspException("no camera sizes")
            val range = CameraChoice.fpsRange(
                chars.get(CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES)?.map { it.lower to it.upper }.orEmpty(), cfg.fps,
            )

            val format = MediaFormat.createVideoFormat(MediaFormat.MIMETYPE_VIDEO_AVC, w, h).apply {
                setInteger(MediaFormat.KEY_COLOR_FORMAT, MediaCodecInfo.CodecCapabilities.COLOR_FormatSurface)
                setInteger(MediaFormat.KEY_BIT_RATE, cfg.bitrateKbps * 1000)
                setInteger(MediaFormat.KEY_FRAME_RATE, cfg.fps)
                setInteger(MediaFormat.KEY_I_FRAME_INTERVAL, 2)
                // The camera may run faster than asked; the encoder drops the rest.
                setFloat(MediaFormat.KEY_MAX_FPS_TO_ENCODER, cfg.fps.toFloat())
                setInteger(MediaFormat.KEY_PREPEND_HEADER_TO_SYNC_FRAMES, 1)
            }
            val encoder = try {
                MediaCodec.createEncoderByType(MediaFormat.MIMETYPE_VIDEO_AVC).apply {
                    configure(format, null, null, MediaCodec.CONFIGURE_FLAG_ENCODE)
                }
            } catch (e: Exception) {
                throw RtspException("no H.264 encoder for ${w}x$h")
            }
            val surface = encoder.createInputSurface()
            encoder.start()
            val thread = HandlerThread("hf-camera-io").apply { start() }
            val cam = FrontCamera(encoder, surface, thread)
            try {
                val handler = Handler(thread.looper)
                val opened = LinkedBlockingQueue<Any>()
                mgr.openCamera(id, object : CameraDevice.StateCallback() {
                    override fun onOpened(d: CameraDevice) { opened.offer(d) }
                    override fun onDisconnected(d: CameraDevice) {
                        cam.failed = "camera taken by another app"; d.close(); opened.offer(Unit)
                    }
                    override fun onError(d: CameraDevice, error: Int) {
                        cam.failed = "camera error $error"; d.close(); opened.offer(Unit)
                    }
                }, handler)
                val device = opened.poll(10, TimeUnit.SECONDS) as? CameraDevice
                    ?: throw RtspException(cam.failed ?: "camera did not open")
                cam.device = device
                val orientation = chars.get(CameraCharacteristics.SENSOR_ORIENTATION) ?: 0
                val yuv = map.getOutputSizes(ImageFormat.YUV_420_888)?.map { it.width to it.height }.orEmpty()
                var faces = CameraChoice.faceSize(yuv, w, h)?.let { (fw, fh) ->
                    ImageReader.newInstance(fw, fh, ImageFormat.YUV_420_888, 2).apply {
                        setOnImageAvailableListener({ r -> FaceSense.streamFrame(r, orientation) }, FaceSense.handler)
                    }
                }
                cam.faces = faces // closed with the camera, whatever happens next
                var session = configure(device, listOfNotNull(surface, faces?.surface), handler)
                if (session == null && faces != null) {
                    // No room for the pair on this camera: the stream comes first.
                    Log.w(TAG, "camera will not add the face output; streaming without face wake")
                    faces.close()
                    faces = null
                    cam.faces = null
                    session = configure(device, listOf(surface), handler)
                }
                if (session == null) throw RtspException("camera would not start")
                cam.session = session
                if (faces != null) FaceSense.streamTap(true)
                val request = device.createCaptureRequest(CameraDevice.TEMPLATE_RECORD).apply {
                    addTarget(surface)
                    faces?.let { addTarget(it.surface) }
                    range?.let { set(CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE, Range(it.first, it.second)) }
                }.build()
                session.setRepeatingRequest(request, null, handler)
                return cam
            } catch (e: Exception) {
                cam.close()
                throw e
            }
        }
    }
}
