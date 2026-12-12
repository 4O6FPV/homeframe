package app.homeframe.tablet

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.ImageFormat
import android.graphics.Matrix
import android.graphics.SurfaceTexture
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureRequest
import android.hardware.display.DisplayManager
import android.media.Image
import android.media.ImageReader
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.HandlerThread
import android.util.Size
import android.view.Gravity
import android.view.Surface
import android.view.TextureView
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import com.google.zxing.BarcodeFormat
import com.google.zxing.BinaryBitmap
import com.google.zxing.DecodeHintType
import com.google.zxing.PlanarYUVLuminanceSource
import com.google.zxing.ReaderException
import com.google.zxing.common.HybridBinarizer
import com.google.zxing.qrcode.QRCodeReader
import kotlinx.coroutines.CompletableDeferred

/**
 * "Scan a code" on the setup screen (#108): the QR code on the admin's Add a screen, which
 * holds the server's address and a one-time invite (PairLogic.parseScan).
 *
 * The camera is for setup only. It is asked for when the person taps Scan a code, never
 * before and never in the background; [ScanActivity] holds it only while it is on screen,
 * looks at the pictures on the device for a QR code and keeps none of them; and a device
 * that is set up never opens it here (someone's own app never uses the camera,
 * docs/store/DECLARATIONS.md).
 */
object QrScan {
    sealed interface Result {
        data class Found(val scanned: PairLogic.Scanned) : Result
        data object NoCamera : Result
        data object Canceled : Result
        /** Only from a scan that read a code which is not Homeframe's ([ScanActivity] keeps looking instead). */
        data class NotOurs(val text: String) : Result
    }

    @Volatile private var pending: CompletableDeferred<Result>? = null

    /** A device with a camera, not set up yet: the only time Scan a code is offered. */
    fun available(ctx: Context): Boolean =
        ctx.packageManager.hasSystemFeature(PackageManager.FEATURE_CAMERA_ANY) && !Prefs.provisioned

    /** Opens the scanner and waits for what it read. */
    suspend fun scan(activity: Activity): Result {
        val answer = CompletableDeferred<Result>()
        pending?.complete(Result.Canceled)
        pending = answer
        activity.startActivity(Intent(activity, ScanActivity::class.java))
        return try { answer.await() } finally { if (pending === answer) pending = null }
    }

    internal fun done(result: Result) {
        pending?.complete(result)
        pending = null
    }

    /** How the preview lies on the screen: [scaleX] and [scaleY] about its center, then a turn of [degrees]. */
    data class Fit(val scaleX: Float, val scaleY: Float, val degrees: Float)

    /**
     * The TextureView transform that shows the camera's [width] × [height] picture upright,
     * at its own aspect ratio, filling a [viewW] × [viewH] view and cropped at the edges
     * (center fit), on a screen turned [rotation] (Surface.ROTATION_*) from its natural
     * orientation. Pure: a unit test feeds it.
     *
     * The camera hands a TextureView its picture upright for the device's natural
     * orientation (turned by the sensor's [sensor] degrees), stretched to the view. On a
     * turned screen it must turn back the other way, or it lies sideways and stretched:
     * what Android 16 showed on large screens, where the orientation lock is ignored (#110).
     */
    fun previewFit(width: Int, height: Int, sensor: Int, rotation: Int, viewW: Float, viewH: Float): Fit? {
        if (width <= 0 || height <= 0 || viewW <= 0f || viewH <= 0f) return null
        val quarter = ((rotation % 4) + 4) % 4
        // The picture's width over height, upright in the natural orientation, then on screen.
        val natural = if (((sensor % 180) + 180) % 180 == 90) height.toFloat() / width else width.toFloat() / height
        val onScreen = if (quarter % 2 == 1) 1f / natural else natural
        val view = viewW / viewH
        // The picture's size on screen: covers the view, cropped on the long side.
        val (shownW, shownH) = if (onScreen > view) viewH * onScreen to viewH else viewW to viewW / onScreen
        // Before the turn a quarter turn swaps its sides.
        val (preW, preH) = if (quarter % 2 == 1) shownH to shownW else shownW to shownH
        return Fit(preW / viewW, preH / viewH, -90f * quarter)
    }

    private val reader = QRCodeReader()
    private val hints = mapOf(
        DecodeHintType.POSSIBLE_FORMATS to listOf(BarcodeFormat.QR_CODE),
        DecodeHintType.TRY_HARDER to true,
    )

    /**
     * The QR code's text in a picture's brightness plane ([luma], [rowStride] bytes a row,
     * the picture [width] × [height]), or null when there is none. Pure: a unit test feeds it.
     */
    fun decode(luma: ByteArray, rowStride: Int, width: Int, height: Int): String? {
        if (width <= 0 || height <= 0 || rowStride < width || luma.size < rowStride * (height - 1) + width) return null
        val data = if (luma.size >= rowStride * height) luma else luma.copyOf(rowStride * height)
        val source = PlanarYUVLuminanceSource(data, rowStride, height, 0, 0, width, height, false)
        return try {
            synchronized(reader) { reader.decode(BinaryBitmap(HybridBinarizer(source)), hints).text }
        } catch (_: ReaderException) {
            null
        } finally {
            synchronized(reader) { reader.reset() }
        }
    }

    /** The brightness plane of a camera picture (YUV_420_888), for [decode]. */
    fun decode(image: Image): String? {
        val plane = image.planes.firstOrNull() ?: return null
        val buffer = plane.buffer
        val bytes = ByteArray(buffer.remaining())
        buffer.get(bytes)
        return decode(bytes, plane.rowStride, image.width, image.height)
    }
}

/**
 * The scanner's screen: the back camera's picture, "Point the camera at the code…", and
 * Cancel. The camera permission is asked for here, when this opens, and the camera is
 * closed as soon as this screen is not in front.
 */
class ScanActivity : Activity() {
    private lateinit var texture: TextureView
    private lateinit var note: TextView
    private var thread: HandlerThread? = null
    private var handler: Handler? = null
    private var camera: CameraDevice? = null
    private var session: CameraCaptureSession? = null
    private var frames: ImageReader? = null
    private var size: Size? = null
    private var sensor = 90
    /** This activity's display: [getDisplay] from Android 11, the window's before (Fire OS 7, Android 9). */
    private fun screen(): android.view.Display? =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) display
        else @Suppress("DEPRECATION") windowManager.defaultDisplay

    /** A half turn changes neither the size nor the configuration: only the display says. */
    private val turned = object : DisplayManager.DisplayListener {
        override fun onDisplayChanged(displayId: Int) { if (displayId == screen()?.displayId) fit() }
        override fun onDisplayAdded(displayId: Int) {}
        override fun onDisplayRemoved(displayId: Int) {}
    }
    private var asked = false
    @Volatile private var found = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Prefs.init(this)
        // Setup only: a device that is set up never opens the camera here.
        if (Prefs.provisioned) { finishWith(QrScan.Result.Canceled); return }
        // The camera's picture says nothing to a screen reader; the line under it does.
        texture = TextureView(this).apply { importantForAccessibility = android.view.View.IMPORTANT_FOR_ACCESSIBILITY_NO }
        note = TextView(this).apply {
            text = getString(R.string.scan_point)
            textSize = 20f; setTextColor(Color.WHITE); gravity = Gravity.CENTER
            setShadowLayer(6f, 0f, 0f, Color.BLACK)
            // "That code isn't from Homeframe" is said when it replaces the first line.
            spokenWhenChanged()
        }
        val cancel = Button(this).apply {
            text = getString(R.string.scan_cancel); isAllCaps = false; textSize = 18f
            setOnClickListener { finishWith(QrScan.Result.Canceled) }
        }
        val pad = (24 * resources.displayMetrics.density).toInt()
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER_HORIZONTAL
            setPadding(pad, pad, pad, pad)
            addView(note); addView(cancel)
        }
        setContentView(FrameLayout(this).apply {
            setBackgroundColor(Color.BLACK)
            addView(texture, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT))
            addView(bar, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.WRAP_CONTENT, Gravity.BOTTOM))
        })
    }

    override fun onResume() {
        super.onResume()
        if (isFinishing) return
        getSystemService(DisplayManager::class.java)?.registerDisplayListener(turned, Handler(mainLooper))
        if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) start()
        else if (!asked) { asked = true; requestPermissions(arrayOf(Manifest.permission.CAMERA), REQUEST) }
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode != REQUEST) return
        if (grantResults.firstOrNull() != PackageManager.PERMISSION_GRANTED) finishWith(QrScan.Result.NoCamera)
        // granted: onResume, which follows, opens the camera
    }

    override fun onPause() {
        runCatching { getSystemService(DisplayManager::class.java)?.unregisterDisplayListener(turned) }
        stop()
        super.onPause()
    }

    override fun onDestroy() {
        stop()
        // Left with Back, or closed by the system: nothing was read.
        QrScan.done(QrScan.Result.Canceled)
        super.onDestroy()
    }

    private fun finishWith(result: QrScan.Result) {
        QrScan.done(result)
        finish()
    }

    private fun start() {
        if (camera != null) return
        if (texture.isAvailable) open()
        else texture.surfaceTextureListener = object : TextureView.SurfaceTextureListener {
            override fun onSurfaceTextureAvailable(st: SurfaceTexture, w: Int, h: Int) = open()
            override fun onSurfaceTextureSizeChanged(st: SurfaceTexture, w: Int, h: Int) = fit()
            override fun onSurfaceTextureDestroyed(st: SurfaceTexture) = true
            override fun onSurfaceTextureUpdated(st: SurfaceTexture) {}
        }
    }

    @SuppressLint("MissingPermission") // checked in onResume, just before
    private fun open() {
        if (isFinishing || camera != null) return
        val mgr = getSystemService(CameraManager::class.java) ?: return finishWith(QrScan.Result.NoCamera)
        val id = runCatching {
            mgr.cameraIdList.firstOrNull { mgr.getCameraCharacteristics(it).get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_BACK }
                ?: mgr.cameraIdList.firstOrNull()
        }.getOrNull() ?: return finishWith(QrScan.Result.NoCamera)
        val sizes = runCatching {
            mgr.getCameraCharacteristics(id).get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)?.getOutputSizes(ImageFormat.YUV_420_888)
        }.getOrNull().orEmpty()
        // Enough to read a code across a room's screen, little enough to look at many a second.
        val chosen = sizes.filter { it.width * it.height <= 1280 * 720 }.maxByOrNull { it.width * it.height }
            ?: sizes.minByOrNull { it.width * it.height } ?: Size(640, 480)
        size = chosen
        sensor = runCatching { mgr.getCameraCharacteristics(id).get(CameraCharacteristics.SENSOR_ORIENTATION) }.getOrNull() ?: 90
        val t = HandlerThread("hf-scan").also { it.start() }
        thread = t
        val h = Handler(t.looper)
        handler = h
        val reader = ImageReader.newInstance(chosen.width, chosen.height, ImageFormat.YUV_420_888, 2)
        frames = reader
        reader.setOnImageAvailableListener({ r ->
            val image = runCatching { r.acquireLatestImage() }.getOrNull() ?: return@setOnImageAvailableListener
            val text = try { if (found) null else QrScan.decode(image) } finally { image.close() }
            if (text != null) read(text)
        }, h)
        texture.surfaceTexture?.setDefaultBufferSize(chosen.width, chosen.height)
        fit()
        val preview = Surface(texture.surfaceTexture)
        runCatching {
            mgr.openCamera(id, object : CameraDevice.StateCallback() {
                override fun onOpened(d: CameraDevice) {
                    camera = d
                    @Suppress("DEPRECATION") // the SessionConfiguration form needs an Executor; same thing
                    d.createCaptureSession(listOf(preview, reader.surface), object : CameraCaptureSession.StateCallback() {
                        override fun onConfigured(s: CameraCaptureSession) {
                            session = s
                            runCatching {
                                val req = d.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW).apply {
                                    addTarget(preview); addTarget(reader.surface)
                                    set(CaptureRequest.CONTROL_AF_MODE, CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE)
                                }
                                s.setRepeatingRequest(req.build(), null, h)
                            }
                        }
                        override fun onConfigureFailed(s: CameraCaptureSession) { runOnUiThread { finishWith(QrScan.Result.NoCamera) } }
                    }, h)
                }
                override fun onDisconnected(d: CameraDevice) { d.close(); camera = null }
                override fun onError(d: CameraDevice, error: Int) { d.close(); camera = null; runOnUiThread { finishWith(QrScan.Result.NoCamera) } }
            }, h)
        }.onFailure { finishWith(QrScan.Result.NoCamera) }
    }

    private fun read(text: String) {
        val scanned = PairLogic.parseScan(text)
        runOnUiThread {
            if (scanned == null) {
                note.text = getString(R.string.setup_scan_not_ours)
                return@runOnUiThread
            }
            if (found) return@runOnUiThread
            found = true
            finishWith(QrScan.Result.Found(scanned))
        }
    }

    /**
     * The picture fills the screen without being stretched, cropped at its edges, however
     * the screen is turned. `nosensor` keeps it still on a phone, but Android 16 ignores
     * an orientation lock on a large screen (#110), so the screen's turn is read each time.
     */
    private fun fit() {
        val s = size ?: return
        val rotation = runCatching { screen()?.rotation }.getOrNull() ?: Surface.ROTATION_0
        val t = QrScan.previewFit(s.width, s.height, sensor, rotation, texture.width.toFloat(), texture.height.toFloat()) ?: return
        val cx = texture.width / 2f; val cy = texture.height / 2f
        texture.setTransform(Matrix().apply {
            setScale(t.scaleX, t.scaleY, cx, cy)
            postRotate(t.degrees, cx, cy)
        })
    }

    private fun stop() {
        runCatching { session?.close() }; session = null
        runCatching { camera?.close() }; camera = null
        runCatching { frames?.close() }; frames = null
        thread?.quitSafely(); thread = null; handler = null
    }

    private companion object { const val REQUEST = 4712 }
}
