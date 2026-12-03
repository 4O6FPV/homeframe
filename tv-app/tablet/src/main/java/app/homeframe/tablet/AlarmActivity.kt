package app.homeframe.tablet

import android.app.Activity
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.WindowInsets
import android.view.WindowInsetsController
import android.view.WindowManager
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextClock
import android.widget.TextView

/**
 * The native ring's screen: the time now, the label, and two buttons big enough to hit
 * half asleep. Over the kiosk and over a locked screen; it lights the screen itself.
 * It only shows [AlarmRinging]'s state: closing it does not stop the ring.
 */
class AlarmActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Prefs.init(this)
        // Back does not silence an alarm, on either path (KioskActivity.back).
        if (android.os.Build.VERSION.SDK_INT >= 33) {
            onBackInvokedDispatcher.registerOnBackInvokedCallback(
                android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT) { }
        }
        val ring = AlarmRinging.current ?: return finish()
        // The same way up as the kiosk: a tablet in a case cannot turn.
        requestedOrientation = OrientationPolicy.requested(Panel.config.display.orientation)
        setShowWhenLocked(true)
        setTurnScreenOn(true)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        // The kiosk may have set its own window to its night brightness; this window
        // must be readable, but not glaring at night.
        window.attributes = window.attributes.apply { screenBrightness = 0.7f }
        setContentView(layout(ring))
        AlarmRinging.onChanged = { runOnUiThread { show() } }
    }

    override fun onResume() {
        super.onResume()
        if (!AlarmRinging.active) return finish()
        window.insetsController?.let {
            it.hide(WindowInsets.Type.systemBars())
            it.systemBarsBehavior = WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        }
    }

    /** The ring ended: close, or show the alarm that was waiting behind it. */
    private fun show() {
        val ring = AlarmRinging.current ?: return finish()
        setContentView(layout(ring))
    }

    override fun onDestroy() {
        if (isFinishing) AlarmRinging.onChanged = null
        super.onDestroy()
    }

    @Deprecated("Back does not silence an alarm")
    @Suppress("DEPRECATION", "MissingSuperCall")
    override fun onBackPressed() {
        // Only Snooze or Dismiss end the ring.
    }

    private fun layout(ring: AlarmRing): View {
        val dp = resources.displayMetrics.density
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(Color.BLACK)
            setPadding((32 * dp).toInt(), (32 * dp).toInt(), (32 * dp).toInt(), (32 * dp).toInt())
        }
        // The time now, kept current: the ring's own time was stale on a snoozed or late
        // ring (#86), and an alarm screen is read as a clock.
        col.addView(TextClock(this).apply {
            textSize = 96f; setTextColor(Color.WHITE); gravity = Gravity.CENTER
        })
        col.addView(text(ring.label.ifBlank { getString(R.string.alarm_title) }, 36f, Color.LTGRAY))
        val buttons = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            setPadding(0, (48 * dp).toInt(), 0, 0)
        }
        buttons.addView(
            button(getString(R.string.alarm_snooze, ring.snoozeMinutes), 0xFF3A3F58.toInt()) { AlarmRinging.snooze(this) },
            LinearLayout.LayoutParams(0, (140 * dp).toInt(), 1f).apply { marginEnd = (24 * dp).toInt() },
        )
        buttons.addView(
            button(getString(R.string.alarm_dismiss), 0xFF8A2E2E.toInt()) { AlarmRinging.dismiss(this) },
            LinearLayout.LayoutParams(0, (140 * dp).toInt(), 1f),
        )
        col.addView(buttons, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        return col
    }

    private fun text(s: String, size: Float, color: Int) = TextView(this).apply {
        text = s; textSize = size; setTextColor(color); gravity = Gravity.CENTER
    }

    private fun button(label: String, color: Int, onClick: () -> Unit) = Button(this).apply {
        text = label
        textSize = 32f
        isAllCaps = false
        setTextColor(Color.WHITE)
        background = GradientDrawable().apply { setColor(color); cornerRadius = 24 * resources.displayMetrics.density }
        setOnClickListener { onClick() }
    }
}
