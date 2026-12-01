package app.homeframe.tv

import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RadialGradient
import android.graphics.Shader
import android.graphics.Typeface
import android.text.Layout
import android.text.StaticLayout
import android.text.TextPaint
import java.io.ByteArrayOutputStream
import java.util.concurrent.ConcurrentHashMap

/**
 * The demo house's posters, backdrops and covers, painted by the app from a title, two
 * colours and a motif (DemoHouse.Art): the demo ships no artwork of any real film or record.
 * PNG bytes, as the server's image routes would send; each is painted once per demo.
 */
object DemoArt {
    private val made = ConcurrentHashMap<String, ByteArray>()

    fun poster(a: DemoHouse.Art): ByteArray = made.getOrPut("p:" + a.title) { png(paint(a, 400, 600, titled = true)) }
    fun backdrop(a: DemoHouse.Art): ByteArray = made.getOrPut("b:" + a.title) { png(paint(a, 1280, 720, titled = false)) }
    fun cover(a: DemoHouse.Art): ByteArray = made.getOrPut("c:" + a.title) { png(paint(a, 400, 400, titled = true, small = true)) }

    private fun color(s: String?, fallback: Int) = runCatching { Color.parseColor(s) }.getOrDefault(fallback)

    private fun paint(a: DemoHouse.Art, w: Int, h: Int, titled: Boolean, small: Boolean = false): Bitmap {
        val bmp = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888)
        val c = Canvas(bmp)
        val deep = color(a.colors.getOrNull(0), Color.rgb(0x1B, 0x26, 0x3B))
        val light = color(a.colors.getOrNull(1), Color.rgb(0xE9, 0xC4, 0x6A))
        val p = Paint(Paint.ANTI_ALIAS_FLAG)
        p.shader = LinearGradient(0f, 0f, 0f, h.toFloat(), deep, blend(deep, Color.BLACK, .45f), Shader.TileMode.CLAMP)
        c.drawRect(0f, 0f, w.toFloat(), h.toFloat(), p)
        p.shader = null
        motif(c, a.motif, w.toFloat(), h.toFloat(), light, deep)
        if (titled) {
            // the title, set like a poster's: big, light, at the foot
            val tp = TextPaint(Paint.ANTI_ALIAS_FLAG).apply {
                color = Color.WHITE
                typeface = Typeface.create(Typeface.SERIF, Typeface.BOLD)
                textSize = w * (if (small) .1f else .115f)
                setShadowLayer(w * .02f, 0f, w * .006f, Color.argb(160, 0, 0, 0))
            }
            // at the top: the row's badges (NEW, the episode, progress) sit on the foot
            val pad = w * .08f
            val layout = StaticLayout.Builder.obtain(a.title, 0, a.title.length, tp, (w - 2 * pad).toInt())
                .setAlignment(Layout.Alignment.ALIGN_NORMAL).setLineSpacing(0f, .92f).setMaxLines(3).build()
            val scrim = Paint().apply { shader = LinearGradient(0f, 0f, 0f, h * .45f, Color.argb(150, 0, 0, 0), Color.TRANSPARENT, Shader.TileMode.CLAMP) }
            c.drawRect(0f, 0f, w.toFloat(), h * .45f, scrim)
            c.save()
            c.translate(pad, pad)
            layout.draw(c)
            c.restore()
        }
        return bmp
    }

    private fun motif(c: Canvas, motif: String, w: Float, h: Float, light: Int, deep: Int) {
        val p = Paint(Paint.ANTI_ALIAS_FLAG)
        val m = minOf(w, h)
        when (motif) {
            "sun" -> {
                p.shader = RadialGradient(w * .6f, h * .56f, m * .34f, light, blend(light, deep, .7f), Shader.TileMode.CLAMP)
                c.drawCircle(w * .6f, h * .56f, m * .26f, p)
                p.shader = null; p.color = blend(deep, Color.BLACK, .25f)
                c.drawRect(0f, h * .7f, w, h, p)
            }
            "comet" -> {
                p.color = Color.argb(200, 255, 255, 255)
                repeat(40) { i -> c.drawCircle((i * 97 % 100) / 100f * w, (i * 61 % 100) / 100f * h, m * .006f, p) }
                p.shader = LinearGradient(w * .15f, h * .8f, w * .72f, h * .45f, Color.TRANSPARENT, light, Shader.TileMode.CLAMP)
                p.strokeWidth = m * .05f; p.strokeCap = Paint.Cap.ROUND
                c.drawLine(w * .15f, h * .8f, w * .72f, h * .45f, p)
                p.shader = null; p.color = light
                c.drawCircle(w * .72f, h * .45f, m * .05f, p)
            }
            "rails" -> {
                p.color = blend(light, deep, .3f); p.strokeWidth = m * .012f
                val vx = w * .5f; val vy = h * .48f
                c.drawLine(vx, vy, w * .1f, h, p); c.drawLine(vx, vy, w * .9f, h, p)
                for (i in 1..12) { val t = (i / 12f).let { it * it }; val y = vy + (h - vy) * t; val half = (w * .4f) * t
                    c.drawLine(vx - half, y, vx + half, y, p) }
                p.color = blend(light, Color.WHITE, .4f)
                c.drawRect(0f, 0f, w, vy, Paint().apply { shader = LinearGradient(0f, 0f, 0f, vy, Color.TRANSPARENT, Color.argb(60, 255, 255, 255), Shader.TileMode.CLAMP) })
            }
            "waves" -> {
                for (k in 0 until 5) {
                    p.color = blend(light, deep, .15f + k * .16f)
                    val path = Path(); val base = h * (.42f + k * .1f)
                    path.moveTo(0f, base)
                    var x = 0f
                    while (x <= w) { path.lineTo(x, base + kotlin.math.sin((x / w) * 6.283f * 2 + k) * m * .04f); x += w / 40 }
                    path.lineTo(w, h); path.lineTo(0f, h); path.close()
                    c.drawPath(path, p)
                }
            }
            "lanterns" -> {
                repeat(14) { i ->
                    val x = (i * 37 % 100) / 100f * w; val y = (i * 53 % 100) / 100f * h * .6f + h * .35f; val r = m * (.03f + (i % 4) * .012f)
                    p.shader = RadialGradient(x, y, r * 2.2f, light, Color.TRANSPARENT, Shader.TileMode.CLAMP)
                    c.drawCircle(x, y, r * 2.2f, p)
                    p.shader = null; p.color = blend(light, Color.WHITE, .3f)
                    c.drawRoundRect(x - r * .6f, y - r, x + r * .6f, y + r, r * .3f, r * .3f, p)
                }
            }
            else -> {
                p.color = blend(light, deep, .1f)
                c.drawCircle(w * .5f, h * .58f, m * .3f, p)
                p.color = blend(light, deep, .45f)
                c.drawCircle(w * .5f, h * .58f, m * .18f, p)
            }
        }
    }

    private fun blend(a: Int, b: Int, t: Float): Int = Color.rgb(
        (Color.red(a) + (Color.red(b) - Color.red(a)) * t).toInt(),
        (Color.green(a) + (Color.green(b) - Color.green(a)) * t).toInt(),
        (Color.blue(a) + (Color.blue(b) - Color.blue(a)) * t).toInt())

    private fun png(b: Bitmap): ByteArray = ByteArrayOutputStream().use { out ->
        b.compress(Bitmap.CompressFormat.PNG, 100, out); b.recycle(); out.toByteArray()
    }
}
