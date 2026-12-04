package app.homeframe.tablet

import com.google.zxing.BarcodeFormat
import com.google.zxing.qrcode.QRCodeWriter
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** "Scan a code" (#108): the decoder reads a camera picture's brightness plane, row padding and all. */
class QrScanTest {
    /** A QR code drawn the way a camera hands over its Y plane: [stride] bytes a row, dark on light. */
    private fun picture(text: String, size: Int, stride: Int): ByteArray {
        val matrix = QRCodeWriter().encode(text, BarcodeFormat.QR_CODE, size, size)
        val out = ByteArray(stride * size) { 0x55 } // padding past each row's end
        for (y in 0 until size) for (x in 0 until size) out[y * stride + x] = if (matrix[x, y]) 20 else (230).toByte()
        return out
    }

    @Test fun `reads the admin's code from a padded picture`() {
        val url = "http://192.0.2.10:8080/pair?invite=AbCdEfGh_ij-KLmnopQRstuv"
        val luma = picture(url, 320, 384)
        assertEquals(url, QrScan.decode(luma, 384, 320, 320))
        assertEquals(PairLogic.Scanned("http://192.0.2.10:8080", "AbCdEfGh_ij-KLmnopQRstuv"),
            PairLogic.parseScan(QrScan.decode(luma, 384, 320, 320)!!))
    }

    @Test fun `the last row may stop at the picture's edge`() {
        val luma = picture("http://homeframe.local:8080/pair", 240, 256)
        val trimmed = luma.copyOf(256 * 239 + 240)
        assertEquals("http://homeframe.local:8080/pair", QrScan.decode(trimmed, 256, 240, 240))
    }

    @Test fun `nothing in the picture is nothing`() {
        assertNull(QrScan.decode(ByteArray(200 * 200) { 120 }, 200, 200, 200))
        assertNull(QrScan.decode(ByteArray(10), 200, 200, 200))
    }

    /** The picture's width and height on screen once [fit] is applied to a [vw] × [vh] view. */
    private fun shown(fit: QrScan.Fit, vw: Float, vh: Float): Pair<Float, Float> {
        val w = fit.scaleX * vw; val h = fit.scaleY * vh
        return if ((fit.degrees / 90f).toInt() % 2 != 0) h to w else w to h
    }

    private fun assertFills(fit: QrScan.Fit, vw: Float, vh: Float, aspect: Float) {
        val (w, h) = shown(fit, vw, vh)
        assertEquals("not stretched", aspect, w / h, 0.001f)
        assertTrue("covers the view", w >= vw - 0.5f && h >= vh - 0.5f)
        assertTrue("cropped on one side only", kotlin.math.abs(w - vw) < 0.5f || kotlin.math.abs(h - vh) < 0.5f)
    }

    @Test fun `a phone held upright gets the sensor's quarter turn, cropped at the sides`() {
        val fit = QrScan.previewFit(1280, 720, sensor = 90, rotation = 0, viewW = 1080f, viewH = 2340f)!!
        assertEquals(0f, fit.degrees, 0f)
        assertFills(fit, 1080f, 2340f, 720f / 1280f)
    }

    @Test fun `a large screen turned against its natural orientation is turned back, not stretched (#110)`() {
        // A tablet whose natural orientation is landscape, shown in portrait: Android 16 ignores the lock.
        val portrait = QrScan.previewFit(1280, 720, sensor = 0, rotation = 1, viewW = 1600f, viewH = 2560f)!!
        assertEquals(-90f, portrait.degrees, 0f)
        assertFills(portrait, 1600f, 2560f, 720f / 1280f)
        val other = QrScan.previewFit(1280, 720, sensor = 0, rotation = 3, viewW = 1600f, viewH = 2560f)!!
        assertEquals(-270f, other.degrees, 0f)
        assertFills(other, 1600f, 2560f, 720f / 1280f)
        // Upside down: a half turn, the same shape.
        val half = QrScan.previewFit(1280, 720, sensor = 0, rotation = 2, viewW = 2560f, viewH = 1600f)!!
        assertEquals(-180f, half.degrees, 0f)
        assertFills(half, 2560f, 1600f, 1280f / 720f)
        // A phone turned on its side.
        val side = QrScan.previewFit(1280, 720, sensor = 90, rotation = 1, viewW = 2340f, viewH = 1080f)!!
        assertFills(side, 2340f, 1080f, 1280f / 720f)
    }

    @Test fun `no picture or no view yet means no transform`() {
        assertNull(QrScan.previewFit(0, 720, 90, 0, 100f, 100f))
        assertNull(QrScan.previewFit(1280, 720, 90, 0, 0f, 100f))
    }
}
