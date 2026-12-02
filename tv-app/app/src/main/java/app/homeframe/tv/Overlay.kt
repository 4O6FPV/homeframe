package app.homeframe.tv

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.PixelFormat
import android.graphics.drawable.GradientDrawable
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.util.TypedValue
import android.view.Gravity
import android.view.WindowManager
import android.widget.LinearLayout
import android.widget.TextView

/** A message banner over whatever app is on screen (needs SYSTEM_ALERT_WINDOW, granted at deploy). */
@SuppressLint("StaticFieldLeak") // holds only the banner on screen, cleared when it comes down; built on HubService
object Overlay {
    private val main = Handler(Looper.getMainLooper())
    private var current: LinearLayout? = null

    fun show(ctx: Context, m: Message?) {
        if (m == null || !Settings.canDrawOverlays(ctx)) return
        main.post {
            val wm = ctx.getSystemService(WindowManager::class.java)
            current?.let { runCatching { wm.removeView(it) } }
            val dp = { v: Float -> TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, ctx.resources.displayMetrics).toInt() }
            val box = LinearLayout(ctx).apply {
                orientation = LinearLayout.VERTICAL
                setPadding(dp(28f), dp(18f), dp(28f), dp(18f))
                background = GradientDrawable().apply { cornerRadius = dp(16f).toFloat(); setColor(0xE6141820.toInt()) }
                if (m.title.isNotEmpty()) addView(TextView(ctx).apply { text = m.title; textSize = 22f; setTextColor(0xFFFFFFFF.toInt()) })
                addView(TextView(ctx).apply { text = m.text; textSize = 26f; setTextColor(0xE6FFFFFF.toInt()) })
            }
            val lp = WindowManager.LayoutParams(WindowManager.LayoutParams.WRAP_CONTENT, WindowManager.LayoutParams.WRAP_CONTENT,
                WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE,
                PixelFormat.TRANSLUCENT).apply { gravity = windowGravity(ctx, Gravity.TOP or Gravity.END); x = dp(48f); y = dp(27f) }
            runCatching { wm.addView(box, lp); current = box }
            main.postDelayed({ runCatching { wm.removeView(box) }; if (current === box) current = null },
                (m.until - System.currentTimeMillis()).coerceIn(3_000, 60_000))
        }
    }
}
