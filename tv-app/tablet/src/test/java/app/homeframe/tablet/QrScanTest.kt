package app.homeframe.tablet

import com.google.zxing.BarcodeFormat
import com.google.zxing.qrcode.QRCodeWriter
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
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
}
