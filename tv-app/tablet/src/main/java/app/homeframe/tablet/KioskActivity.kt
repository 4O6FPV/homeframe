package app.homeframe.tablet

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.Bitmap
import android.graphics.Color
import android.net.ConnectivityManager
import android.net.Network
import android.os.BatteryManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.HandlerThread
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.provider.Settings
import android.text.InputType
import android.util.Log
import android.view.Gravity
import android.view.MotionEvent
import android.view.PixelCopy
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.WindowManager
import android.webkit.RenderProcessGoneDetail
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.webkit.WebViewRenderProcess
import android.webkit.WebViewRenderProcessClient
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextClock
import android.widget.TextView
import android.widget.Toast
import androidx.annotation.RequiresApi
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import androidx.webkit.WebSettingsCompat
import androidx.webkit.WebViewFeature
import java.io.ByteArrayOutputStream
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlinx.coroutines.launch

/**
 * The panel: a full-screen WebView on the server's `/panel` with the panel token, the
 * way a Pi's kiosk loads it. It is a HOME activity, so it can be the tablet's home app.
 *
 * Screen "off" without device owner is a black window over the page, window brightness
 * zero and the keep-screen-on flag cleared, so the screen also times out as normal.
 *
 * While it is in front, a half-second [tick] keeps the glass cared for (docs/TABLET-APP.md):
 * the front camera looks for a face while the screen rests ([FaceWakePolicy]),
 * brightness follows the room's light under the server's level ([AutoBrightness]), and
 * every few minutes the page moves one pixel ([PixelShift]) as a transform on the
 * WebView, never a reflow.
 */
class KioskActivity : Activity(), KioskHost {
    private lateinit var root: FrameLayout
    /** The offline face ([showOffline]): the clock, the next alarm, a calm line. */
    private lateinit var waiting: LinearLayout
    private lateinit var alarmLine: TextView
    private lateinit var overlay: View
    private var web: WebView? = null
    /** The demo house's board (Demo.kt), while the demo runs instead of a panel. */
    private var demoWeb: WebView? = null
    /** The after-pairing permissions screen while it shows. */
    private var access: AccessPanel? = null
    /** Who hears the answer to the camera question a call asked ([askCamera]). */
    private var cameraAsked: ((Boolean) -> Unit)? = null
    private var senses: Senses? = null
    private val ui = Handler(Looper.getMainLooper())
    private val exitTaps = ExitTapDetector()
    // A page that failed to load is tried again at most every 10 s: the server
    // restarting (a deploy) is back in ~15 s, and a minute's cap left the wall on
    // the waiting face up to 45 s after it answered (resilience drill 2026-11-30).
    // Jittered, so a house of tablets does not knock on the server in step.
    private val loadBackoff = Backoff(2_000, 10_000, Backoff.JITTER)
    /** A renderer dying again and again: new WebViews wait ([RecreateGate]). */
    private val recreateGate = RecreateGate()
    /**
     * Why we ended the renderer ourselves ([RestartKind.HANG] or [RestartKind.FROZEN]),
     * until onRenderProcessGone hears of it: that restart is already counted, and it is
     * not the renderer dying by itself.
     */
    private var endedBy: String? = null
    /** The default network, watched while the kiosk lives ([watchNetwork]). */
    private var netWatch: ConnectivityManager.NetworkCallback? = null
    private var mainFrameFailed = false
    /** What the WebView was last told to load; retried after a failed load. Never logged. */
    private var target: String? = null
    private var blackedOut = false
    private var swallowing = false
    /** On the charger, as the page was last told (`tellPower`); null before the first word. */
    private var plugged: Boolean? = null
    /** The server's brightness: the most auto brightness may show. */
    private var cap = ScreenController.DAY_BRIGHTNESS
    /** What the window was last given, so an unchanged level is not set again. */
    private var shownBrightness = -1
    private val auto = AutoBrightness()
    /** Presence rests in the dark with the screen asleep ([DarkPause]). */
    private val darkPause = DarkPause()
    private var shift = PixelShift(DisplayCare().burnInPx)
    private var shiftPx = DisplayCare().burnInPx
    private var shiftedAt = SystemClock.uptimeMillis()
    private var touchedAt = SystemClock.uptimeMillis()
    /** The server's level on its way to a new one ([BrightnessRamp]); [cap] walks with it. */
    private val ramp = BrightnessRamp()
    private val rampStep = object : Runnable {
        override fun run() {
            if (!ramp.running) return
            cap = ramp.at(SystemClock.uptimeMillis())
            applyBrightness()
            if (ramp.running) ui.postDelayed(this, RAMP_STEP_MS)
        }
    }
    /** What the proximity sensor reads, as the server is told it ([saidNear]). */
    private val nearDebounce = NearDebounce()
    private val nearSettle = Runnable {
        nearDebounce.settle(SystemClock.uptimeMillis())?.let { tellNear(it) }
    }
    private val tick = object : Runnable {
        override fun run() {
            care()
            ui.postDelayed(this, TICK_MS)
        }
    }
    private val power = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            val now = intent.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) != 0
            // ACTION_BATTERY_CHANGED comes with every percent; only a dock change is news.
            if (now != plugged) { plugged = now; tellPower() }
        }
    }

    /** Someone's personal app (#90): this activity only hands over to [PersonalActivity]. */
    private var handedOver = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        CrashLog.install(this)
        Prefs.init(this)
        // One app, two uses (#90): as someone's personal app none of the wall below runs,
        // not even for a frame (no keep-awake, no lock, no camera, no agent).
        val use = UsePolicy.current(Prefs.use, Prefs.provisioned, Demo.active(this))
        if (use == UsePolicy.PERSONAL) {
            handedOver = true
            Personal.open(this)
            finish()
            return
        }
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        window.attributes = window.attributes.apply {
            layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
        }
        setShowWhenLocked(true)
        root = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }
        overlay = View(this).apply { setBackgroundColor(Color.BLACK); visibility = View.GONE }
        // Over a main-frame load that failed (the server away as the page loads):
        // the WebView's own "Webpage not available" with the address in it is a raw
        // error on a wall. The offline face instead, in the board's dark look, until a
        // retry lands (resilience drill 2026-11-30): the tablet's own clock, the next
        // alarm it will ring by itself, and a calm line (#134). Dim gray on black, so it
        // is no lamp at night and kind to an OLED.
        waiting = offlineFace()
        setContentView(root)
        if (Prefs.provisioned) {
            web = newWebView()
            goHome()
        } else if (Demo.active(this)) {
            // the demo house (Demo.kt): its board from the APK, labeled, with Leave demo
            demoWeb = Demo.show(this, root)
        } else {
            // Nobody has set this device up: first what it is for (#90), then pair it by a
            // code (Pairing.kt). The ADB guide's ProvisionActivity still works over this
            // screen and brings the panel in.
            if (use == null) {
                root.addView(UsePanel(this) { chosen ->
                    Prefs.use = chosen
                    if (chosen == UsePolicy.PERSONAL) { handedOver = true; Personal.open(this); finish() } else recreate()
                }, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
            } else {
                root.addView(PairPanel(this, UsePolicy.ROOM) { showAccess() }, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
            }
        }
        root.addView(waiting, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
        root.addView(overlay, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
        FaceSense.init(this)
        // the demo house uses no sensor: no camera, no light, no proximity
        if (demoWeb == null) senses = Senses(this, FaceSense, onLight = { lux ->
            auto.sample(lux, SystemClock.elapsedRealtime())
            Panel.lightLux = auto.lux
        }, onNear = { near -> saidNear(near) }) { kind -> sensed(kind) }
        registerReceiver(power, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
        if (android.os.Build.VERSION.SDK_INT >= 33) {
            onBackInvokedDispatcher.registerOnBackInvokedCallback(
                android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT) { back() }
        }
        if (Prefs.provisioned) startForegroundService(Intent(this, AgentService::class.java))
        if (intent?.getBooleanExtra(EXTRA_ACCESS, false) == true && Prefs.provisioned) showAccess()
        if (Prefs.provisioned) watchNetwork()
    }

    /**
     * The offline face: a large clock (TextClock: the tablet's own time, ticking by itself
     * with the minute, 12 or 24 hours as the tablet is set), the next native alarm, and
     * "Reconnecting to Homeframe…". Built in code like the rest of the kiosk.
     */
    private fun offlineFace(): LinearLayout {
        val d = resources.displayMetrics.density
        val face = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER
            setBackgroundColor(Color.BLACK); visibility = View.GONE
            // Lines that wrap at a large text size stop short of the glass's edge.
            setPadding((24 * d).toInt(), 0, (24 * d).toInt(), 0)
        }
        val clock = TextClock(this).apply {
            // The system's choice of 12 or 24 hours; no seconds, no AM/PM beside a big clock.
            format12Hour = "h:mm"; format24Hour = "H:mm"
            // A display figure: it follows the device's text size only so far (LargeText).
            setTextColor(OFFLINE_CLOCK); setDisplaySize(96f); gravity = Gravity.CENTER
            includeFontPadding = false
        }
        alarmLine = TextView(this).apply {
            setTextColor(OFFLINE_SUB); textSize = 22f; gravity = Gravity.CENTER
            setPadding(0, (12 * d).toInt(), 0, 0); visibility = View.GONE
        }
        val line = TextView(this).apply {
            text = getString(R.string.reconnecting)
            setTextColor(OFFLINE_SUB); textSize = 18f; gravity = Gravity.CENTER
            setPadding(0, (32 * d).toInt(), 0, 0)
            // Said by a screen reader when the face comes up: the board under it has gone quiet.
            spokenWhenChanged()
        }
        face.addView(clock, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT))
        face.addView(alarmLine, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT))
        face.addView(line, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT))
        return face
    }

    /** The offline face up, its alarm line as the rings set here now stand. */
    private fun showOffline() {
        val now = System.currentTimeMillis()
        val next = OfflineFace.nextAlarm(AlarmScheduler.scheduled(this), now)
        if (next == null) {
            alarmLine.visibility = View.GONE
        } else {
            val time = android.text.format.DateFormat.getTimeFormat(this).format(Date(next.at))
            val whenText = if (OfflineFace.withDay(next.at, now)) {
                SimpleDateFormat("EEE", Locale.getDefault()).format(Date(next.at)) + " " + time
            } else time
            alarmLine.text = getString(R.string.offline_alarm, whenText)
            alarmLine.visibility = View.VISIBLE
        }
        waiting.visibility = View.VISIBLE
    }

    /**
     * The Wi-Fi back (or any network): a page that failed is tried again now, not at the
     * end of its backoff. Registering reports the current network at once; with the page
     * loaded that changes nothing.
     */
    private fun watchNetwork() {
        if (netWatch != null) return
        val cm = getSystemService(ConnectivityManager::class.java) ?: return
        val cb = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                ui.post { networkBack() }
            }
        }
        runCatching { cm.registerDefaultNetworkCallback(cb) }.onSuccess { netWatch = cb }
    }

    private fun networkBack() {
        if (!mainFrameFailed || web == null || isFinishing) return
        Log.i(TAG, "network back; loading the page again now")
        loadBackoff.reset()
        ui.removeCallbacks(retry)
        ui.post(retry)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        Lockdown.syncLockTask(this)
        if (intent.getBooleanExtra(EXTRA_HOME, false)) {
            if (web == null && Prefs.provisioned) recreate() else goHome()
        }
        // The access screen again on a set-up tablet (ProvisionActivity `--ez access true`)
        if (intent.getBooleanExtra(EXTRA_ACCESS, false) && Prefs.provisioned && access == null) showAccess()
    }

    override fun onResume() {
        super.onResume()
        Panel.host = this
        Panel.foreground = true
        access?.refresh()
        immersive()
        Lockdown.syncLockTask(this)
        blackout(!Panel.screen.powered)
        senses?.start()
        ui.removeCallbacks(tick)
        ui.post(tick)
        // A live call that shows the camera: the page is in front again to say so.
        CallCamera.refresh()
    }

    /** Just paired: what the tablet may use (AccessPanel), then the panel. */
    private fun showAccess() {
        root.removeAllViews()
        access = AccessPanel(this) {
            access = null
            startForegroundService(Intent(this, AgentService::class.java))
            recreate()
        }
        root.addView(access, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        access?.refresh()
        if (requestCode == REQUEST_CALL_CAMERA) {
            val done = cameraAsked
            cameraAsked = null
            done?.invoke(CameraStreamer.permitted(this))
        }
    }

    /** A call wants to show the camera and the app may not use it: Android's own question, once. */
    override fun askCamera(done: (Boolean) -> Unit) {
        if (CameraStreamer.permitted(this)) { done(true); return }
        cameraAsked?.invoke(false)
        cameraAsked = done
        runCatching { requestPermissions(arrayOf(Manifest.permission.CAMERA), REQUEST_CALL_CAMERA) }
            .onFailure { cameraAsked = null; done(false) }
    }

    @Deprecated("Only the home-role request comes back here")
    @Suppress("DEPRECATION")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        access?.refresh()
    }

    override fun onPause() {
        Panel.foreground = false
        // The page cannot say "Your camera is on" from behind: a call's camera closes.
        CallCamera.refresh()
        ui.removeCallbacks(tick)
        senses?.stop()
        endRamp()
        // The proximity sensor is not read from here on: not "near" for as long as that lasts.
        ui.removeCallbacks(nearSettle)
        if (Panel.proximityNear == true) tellNear(false)
        nearDebounce.reset()
        Panel.proximityNear = null
        // Behind another app, or the screen really off: presence stops (FaceSense.presence).
        FaceSense.presence(false)
        Panel.presencePaused = false
        Panel.lightLux = null
        super.onPause()
    }

    override fun onDestroy() {
        if (handedOver && !::root.isInitialized) { super.onDestroy(); return }
        if (Panel.host === this) Panel.host = null
        unregisterReceiver(power)
        netWatch?.let { cb -> runCatching { getSystemService(ConnectivityManager::class.java)?.unregisterNetworkCallback(cb) } }
        netWatch = null
        ui.removeCallbacksAndMessages(null)
        web?.destroy()
        web = null
        demoWeb?.destroy()
        demoWeb = null
        super.onDestroy()
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) immersive()
    }

    @Deprecated("Back stays inside the panel")
    @Suppress("DEPRECATION")
    override fun onBackPressed() = back()

    /**
     * Back, from either path: [onBackPressed] before Android 13, the back-invoked callback
     * from 13 on (the manifest opts in, so a build targeting 36, where onBackPressed is no
     * longer called, behaves as one targeting 35).
     */
    private fun back() {
        if (licences != null) { closeLicences(); return }
        // Choosing again on the pairing screen: what this device is for (#90).
        if (!Prefs.provisioned && !Demo.active(this) && Prefs.use.isNotEmpty()) { Prefs.use = ""; recreate(); return }
        // A home screen has nowhere to go back to; the page's own history is all there is.
        (web ?: demoWeb)?.takeIf { it.canGoBack() }?.goBack()
    }

    private fun immersive() {
        WindowCompat.getInsetsController(window, window.decorView).apply {
            hide(WindowInsetsCompat.Type.systemBars())
            systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        }
    }

    // --- touch -------------------------------------------------------------

    override fun dispatchTouchEvent(ev: MotionEvent): Boolean {
        if (ev.actionMasked == MotionEvent.ACTION_DOWN) {
            touchedAt = SystemClock.uptimeMillis()
            val corner = CORNER_DP * resources.displayMetrics.density
            if (exitTaps.onTap(ev.x, ev.y, SystemClock.uptimeMillis(), corner)) showExitPrompt()
            swallowing = blackedOut
            val wasOff = blackedOut
            Panel.localTouch(this)
            // The tap that wakes a black screen is not a press on whatever is under it.
            if (wasOff) sensed(Senses.KIND_TOUCH)
        }
        if (swallowing) {
            if (ev.actionMasked == MotionEvent.ACTION_UP || ev.actionMasked == MotionEvent.ACTION_CANCEL) swallowing = false
            return true
        }
        return super.dispatchTouchEvent(ev)
    }

    private fun showExitPrompt() {
        val pin = Panel.exitPin()
        if (pin == null) {
            // No way out, but the notices are still everyone's to read (docs/LICENSING.md, M3).
            AlertDialog.Builder(this)
                .setMessage(R.string.exit_disabled)
                .setNeutralButton(R.string.licences_title) { _, _ -> showLicences() }
                .setPositiveButton(android.R.string.ok, null)
                .show()
            return
        }
        val field = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_VARIATION_PASSWORD
            // The field's own name for a screen reader (the dialog's title is read once, then gone).
            hint = getString(R.string.exit_title)
        }
        AlertDialog.Builder(this)
            .setTitle(R.string.exit_title)
            .setView(field)
            .setPositiveButton(android.R.string.ok) { _, _ ->
                if (field.text.toString() == pin) showAdminChoices() else {
                    Toast.makeText(this, R.string.exit_wrong, Toast.LENGTH_SHORT).show()
                }
            }
            .setNegativeButton(android.R.string.cancel, null)
            .setNeutralButton(R.string.licences_title) { _, _ -> showLicences() }
            .show()
    }

    /**
     * Past the PIN: Android's settings, as always, or this device as someone's own app (#90).
     * A Kid or Guest screen's limited voice is said at the top (#109): here, never on the room's glass.
     */
    private fun showAdminChoices() {
        val note = when (VoiceNote.of(Panel.config.voice)) {
            VoiceNote.KID -> R.string.voice_note_kid
            VoiceNote.GUEST -> R.string.voice_note_guest
            VoiceNote.NOT_SET_UP -> R.string.voice_note_not_set_up
            VoiceNote.PROFILE_OFF -> R.string.voice_note_profile_off
            VoiceNote.ENDED -> R.string.voice_note_ended
            null -> null
        }
        AlertDialog.Builder(this)
            .apply { note?.let { setTitle(it) } }
            .setItems(arrayOf(getString(R.string.exit_android_settings), getString(R.string.exit_personal))) { _, which ->
                if (which == 0) {
                    Lockdown.beginMaintenance(this)
                    Lockdown.syncLockTask(this)
                    runCatching { startActivity(Intent(Settings.ACTION_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
                } else askPersonal()
            }
            .show()
    }

    /** A room's screen to someone's personal app: the server must know whose (the admin chose). */
    private fun askPersonal() {
        val client = AgentClient({ Prefs.panelToken }, Prefs.serverUrl)
        kotlinx.coroutines.CoroutineScope(kotlinx.coroutines.Dispatchers.Main).launch {
            val (status, answer) = client.setUse(UsePolicy.PERSONAL)
            if (status == 200) useChanged(UsePolicy.PERSONAL)
            else AlertDialog.Builder(this@KioskActivity)
                .setMessage(answer?.str("detail") ?: getString(R.string.personal_unreachable))
                .setPositiveButton(android.R.string.ok, null).show()
        }
    }

    /** The admin (or the PIN menu) made this someone's personal app: the wall lets go (#90). */
    override fun useChanged(use: String) {
        if (use != UsePolicy.PERSONAL || isFinishing) return
        Personal.becomePersonal(this)
        runCatching { stopLockTask() }
        handedOver = true
        Personal.open(this)
        finish()
    }

    // --- open-source licenses ---------------------------------------------------

    /** The "Open-source licenses" sheet over the page, while it is open. */
    private var licences: View? = null
    private val licencesIdle = object : Runnable {
        override fun run() {
            // Left open, the wall comes back by itself: a board, not a document reader.
            if (SystemClock.uptimeMillis() - touchedAt >= LICENCES_IDLE_MS) closeLicences()
            else ui.postDelayed(this, 10_000)
        }
    }

    /**
     * What this APK ships and under which licenses (assets/licences.json, Licences.kt),
     * in the board's dark look over the page. Inside this activity, so the kiosk stays
     * in front and the watchdog has nothing to reclaim. Closed by its button, Back,
     * the screen going off, or two minutes untouched.
     */
    private fun showLicences() {
        if (licences != null) return
        val rows = runCatching { assets.open(Licences.ASSET).bufferedReader().use { Licences.rows(it.readText()) } }
            .getOrElse { listOf(Licences.Row(Licences.Kind.TITLE, getString(R.string.licences_title))) }
        val d = resources.displayMetrics.density
        val pad = (24 * d).toInt()
        val list = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(pad, pad, pad, pad * 3) }
        val close = Button(this).apply {
            text = getString(R.string.licences_close)
            setOnClickListener { closeLicences() }
        }
        list.addView(close, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { gravity = Gravity.END })
        for (r in rows) {
            fun line(text: String, sp: Float, color: Int, top: Int = 0) = TextView(this).apply {
                this.text = text; textSize = sp; setTextColor(color); setPadding(0, (top * d).toInt(), 0, (4 * d).toInt())
            }
            when (r.kind) {
                Licences.Kind.TITLE -> list.addView(line(r.text, 30f, TEXT).asHeading())
                Licences.Kind.HEADING -> list.addView(line(r.text, 22f, TEXT, top = 20).asHeading())
                Licences.Kind.ITEM -> { list.addView(line(r.text, 17f, TEXT, top = 6)); list.addView(line(r.sub, 14f, SUB)) }
                Licences.Kind.BODY -> list.addView(line(r.text, 15f, SUB, top = 4))
            }
        }
        val sheet = ScrollView(this).apply { setBackgroundColor(Color.rgb(0x0E, 0x10, 0x14)); addView(list) }
        // Under the blackout overlay, so "screen off" still covers it.
        root.addView(sheet, root.indexOfChild(overlay), FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
        licences = sheet
        ui.removeCallbacks(licencesIdle)
        ui.postDelayed(licencesIdle, 10_000)
    }

    private fun closeLicences() {
        ui.removeCallbacks(licencesIdle)
        licences?.let { root.removeView(it) }
        licences = null
    }

    // --- the WebView ---------------------------------------------------------

    @SuppressLint("SetJavaScriptEnabled")
    private fun newWebView(): WebView {
        // Inspectable over adb only when asked for (Policy.webViewDebugging): a debug build,
        // or a release build the server turned it on for over ADB, for the frame probes
        // (probe/realdrops.py). Off otherwise (docs/TABLET-APP.md, Install and update).
        WebView.setWebContentsDebuggingEnabled(Policy.webViewDebugging(BuildConfig.DEBUG, Prefs.webViewDebug))
        val w = WebView(this)
        w.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            mediaPlaybackRequiresUserGesture = false
            // A LAN server over plain http, with the odd https asset: let it load.
            mixedContentMode = WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE
            useWideViewPort = true
            setSupportZoom(false)
        }
        if (WebViewFeature.isFeatureSupported(WebViewFeature.ALGORITHMIC_DARKENING)) {
            // The page draws its own themes; WebView's forced dark would repaint them.
            WebSettingsCompat.setAlgorithmicDarkeningAllowed(w.settings, false)
        }
        w.setBackgroundColor(Color.BLACK)
        w.webChromeClient = WebChromeClient()
        w.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) = false

            override fun onPageStarted(view: WebView, url: String?, favicon: Bitmap?) { mainFrameFailed = false }

            override fun onPageFinished(view: WebView, url: String?) {
                if (!mainFrameFailed) {
                    loadBackoff.reset()
                    waiting.visibility = View.GONE
                }
                // A fresh page knows nothing yet: tell it where the tablet stands.
                tellPower()
                // And which alarms were answered here with the press still on its way (#97).
                AlarmActions.tellPage()
                app.homeframe.tablet.voice.VoiceSatellite.pageScript()?.let { runScript(it) }
            }

            override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                if (request.isForMainFrame) { mainFrameFailed = true; retryLater() }
            }

            override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, response: WebResourceResponse) {
                // A server mid-restart answers 502/503 from whatever fronts it.
                if (request.isForMainFrame && response.statusCode >= 500) { mainFrameFailed = true; retryLater() }
            }

            override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
                Log.w(TAG, "WebView renderer gone (crashed=${detail.didCrash()}); recreating")
                val ended = endedBy
                endedBy = null
                when {
                    // Ended by us (a hang, a frozen page): counted when it was ended.
                    ended != null -> {}
                    detail.didCrash() -> {
                        CrashLog.record(this@KioskActivity, "WebView renderer crashed")
                        RestartLog.record(this@KioskActivity, RestartKind.RENDERER, "renderer crashed")
                    }
                    else -> RestartLog.record(
                        this@KioskActivity, RestartKind.RENDERER,
                        "renderer killed by the system (priority ${detail.rendererPriorityAtExit()})",
                    )
                }
                replaceWebView(view)
                return true
            }
        }
        // A page that stops answering is ended and loaded again (Logic.kt HangWatch):
        // onRenderProcessGone above makes the new WebView.
        // The renderer client is Android 10 (API 29) on: Android 9 keeps the frozen check below.
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) watchHang(w)
        root.addView(w, 0, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
        // A new WebView sits where the last one had wandered to.
        shift.offset.let { (x, y) -> w.translationX = x.toFloat(); w.translationY = y.toFloat() }
        return w
    }

    @RequiresApi(Build.VERSION_CODES.Q)
    private fun watchHang(w: WebView) {
        val hang = HangWatch()
        w.setWebViewRenderProcessClient(object : WebViewRenderProcessClient() {
            override fun onRenderProcessUnresponsive(view: WebView, renderer: WebViewRenderProcess?) {
                if (!hang.unresponsive(SystemClock.uptimeMillis())) return
                Log.w(TAG, "WebView renderer unresponsive for 20 s; ending it")
                hang.responsive()
                endedBy = RestartKind.HANG
                if (renderer?.terminate() == true) {
                    RestartLog.record(this@KioskActivity, RestartKind.HANG, "page unresponsive for 20 s")
                } else {
                    endedBy = null
                }
            }

            override fun onRenderProcessResponsive(view: WebView, renderer: WebViewRenderProcess?) {
                hang.responsive()
            }
        })
    }

    /**
     * The WebView whose renderer is gone, out; a new one in, now or, when renderers keep
     * dying ([RecreateGate]), after a wait with the offline face up meanwhile.
     */
    private fun replaceWebView(view: WebView) {
        root.removeView(view)
        view.destroy()
        if (web !== view) return
        web = null
        val wait = recreateGate.died(SystemClock.elapsedRealtime())
        if (wait <= 0L) {
            recreateWebView()
        } else {
            Log.w(TAG, "renderer keeps dying; next WebView in ${wait / 1000} s")
            showOffline()
            ui.removeCallbacks(recreateLater)
            ui.postDelayed(recreateLater, wait)
        }
    }

    private val recreateLater = Runnable { recreateWebView() }

    private fun recreateWebView() {
        if (web != null || isFinishing || isDestroyed || !Prefs.provisioned) return
        web = newWebView()
        target?.let { web?.loadUrl(it) } ?: goHome()
    }

    private val retry = Runnable { target?.let { web?.loadUrl(it) } }

    private fun retryLater() {
        showOffline()
        ui.removeCallbacks(retry)
        ui.postDelayed(retry, loadBackoff.next())
    }

    private fun load(url: String) {
        ui.removeCallbacks(retry)
        target = url
        web?.loadUrl(url)
    }

    private fun sensed(kind: String) {
        if (kind !in setOf(Senses.KIND_MOTION, Senses.KIND_MOVEMENT, Senses.KIND_PROXIMITY, Senses.KIND_TOUCH)) return
        web?.evaluateJavascript(
            "window.dispatchEvent(new CustomEvent('homeframe-sensed',{detail:{kind:'$kind'}}))", null,
        )
    }

    /**
     * The page's handheld mode (pages/window-tiles.js) follows the charger: a flag it
     * reads when it builds, and an event for the moment the tablet leaves or meets
     * its dock. Sooner than the 30 s report through the server and Home Assistant.
     */
    private fun tellPower() {
        val on = plugged ?: return
        web?.evaluateJavascript(
            "window.__hfPlugged=$on;window.dispatchEvent(new CustomEvent('homeframe-power',{detail:{plugged:$on}}))", null,
        )
    }

    // --- KioskHost -----------------------------------------------------------

    override fun runScript(js: String) {
        // Called from the voice satellite on the main thread; post in case it is not.
        ui.post { web?.evaluateJavascript(js, null) }
    }

    override fun goHome() {
        if (Prefs.provisioned) load(Panel.kioskUrl())
    }

    override fun navigate(url: String) {
        if (url.startsWith("http://") || url.startsWith("https://")) load(url)
        Log.i(TAG, "navigate ${Urls.bare(url)}")
    }

    override fun reload() {
        if (mainFrameFailed) target?.let { load(it) } else web?.reload()
    }

    override fun blackout(on: Boolean) {
        blackedOut = on
        if (on) closeLicences()
        overlay.visibility = if (on) View.VISIBLE else View.GONE
        if (on) window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        else window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        setTurnScreenOn(!on)
        endRamp()
        cap = Panel.screen.brightness
        if (on) {
            shownBrightness = 0
            window.attributes = window.attributes.apply { screenBrightness = 0f }
        } else {
            applyBrightness(force = true)
        }
    }

    override fun setBrightness(percent: Int, rampMs: Int) {
        endRamp()
        // A ramp only between two levels on a lit glass; anything else is at once.
        if (rampMs > 0 && !blackedOut && shownBrightness > 0) {
            ramp.start(cap, percent, rampMs.toLong(), SystemClock.uptimeMillis())
            if (ramp.running) {
                ui.post(rampStep)
                return
            }
        }
        cap = percent
        if (blackedOut) return
        applyBrightness()
    }

    private fun endRamp() {
        ui.removeCallbacks(rampStep)
        ramp.stop()
    }

    /**
     * The proximity sensor's reading changed. The server is told once the reading has held
     * ([NearDebounce]): a sensor flickering at its threshold is not a post per flicker.
     */
    private fun saidNear(near: Boolean) {
        val now = SystemClock.uptimeMillis()
        ui.removeCallbacks(nearSettle)
        nearDebounce.sample(near, now)?.let { tellNear(it) }
        nearDebounce.dueIn(now)?.let { ui.postDelayed(nearSettle, it) }
    }

    /** Kept for the report, and told to the server now. */
    private fun tellNear(near: Boolean) {
        Panel.proximityNear = near
        Panel.onProximity?.invoke(near)
    }

    private fun brightnessOf(percent: Int) = percent.coerceIn(1, 100) / 100f

    /** The server's level, or less in a dark room when auto brightness is on. */
    private fun applyBrightness(force: Boolean = false) {
        if (blackedOut) return
        val level = if (Panel.config.display.autoBrightness) {
            auto.step(cap, Panel.screen.applied == FaceWakePolicy.NIGHT)
        } else {
            cap.coerceIn(1, 100)
        }
        Panel.glassBrightness = level
        if (!force && level == shownBrightness) return
        shownBrightness = level
        window.attributes = window.attributes.apply { screenBrightness = brightnessOf(level) }
    }

    /** The glass's care, every [TICK_MS] while the kiosk is in front. */
    private fun care() {
        val cfg = Panel.config.display
        val screen = Panel.screen
        OrientationPolicy.requested(cfg.orientation).let { if (requestedOrientation != it) requestedOrientation = it }
        val interactive = getSystemService(PowerManager::class.java)?.isInteractive ?: true
        senses?.watchFaces(FaceWakePolicy.watch(cfg.faceWake, Panel.foreground, interactive, screen.applied, screen.powered))
        // People and dogs: whenever the kiosk is in front, the screen in use, resting or
        // black, except resting in the dark ([DarkPause]): then the camera is let go.
        val presence = Panel.config.presence
        val screenAwake = interactive && screen.powered && screen.applied == ScreenController.AWAKE
        val wouldRun = PresencePolicy.run(presence, Panel.foreground, CameraStreamer.permitted(this), Panel.cameraHot)
        // A sensor whose first reading since resume has not come yet: as it was.
        val lux = Panel.lightLux
        val dark = if (lux == null && senses?.hasLight == true && !screenAwake) darkPause.paused
            else darkPause.update(lux, screenAwake, SystemClock.elapsedRealtime())
        val paused = wouldRun && dark
        if (paused != Panel.presencePaused) {
            Panel.presencePaused = paused
            Log.i(TAG, if (paused) "presence paused: dark, screen asleep" else "presence resumed")
            // Tell the server now: paused is unknown, not the counts it last had.
            PresenceSense.onChange?.invoke()
        }
        FaceSense.presence(wouldRun && !paused, presence)
        applyBrightness()
        val w = web ?: return
        if (cfg.burnInPx != shiftPx) {
            shiftPx = cfg.burnInPx
            shift = PixelShift(shiftPx)
        }
        val now = SystemClock.uptimeMillis()
        val (x, y) = when {
            !cfg.burnInShift -> Pair(0, 0)
            now - shiftedAt < cfg.burnInMinutes * 60_000L -> shift.offset
            BurnInPolicy.shift(true, screen.powered, blackedOut, now - touchedAt) -> { shiftedAt = now; shift.next() }
            else -> shift.offset
        }
        if (w.translationX != x.toFloat() || w.translationY != y.toFloat()) {
            w.translationX = x.toFloat()
            w.translationY = y.toFloat()
        }
    }

    override fun capture(done: (ByteArray?) -> Unit) {
        val decor = window.decorView
        if (decor.width <= 0 || decor.height <= 0) return done(null)
        val bitmap = Bitmap.createBitmap(decor.width, decor.height, Bitmap.Config.ARGB_8888)
        val worker = HandlerThread("hf-capture").apply { start() }
        PixelCopy.request(window, bitmap, { result ->
            val jpeg = if (result == PixelCopy.SUCCESS) {
                ByteArrayOutputStream().use { out -> bitmap.compress(Bitmap.CompressFormat.JPEG, 70, out); out.toByteArray() }
            } else null
            bitmap.recycle()
            worker.quitSafely()
            done(jpeg)
        }, Handler(worker.looper))
    }

    @Suppress("DEPRECATION") // WebView.scale: CSS px → view px (density × zoom), what a remote tap needs
    override fun tap(x: Double, y: Double) {
        val w = web ?: return
        val (vx, vy) = Policy.cssToView(x, y, w.scale)
        val t = SystemClock.uptimeMillis()
        val down = MotionEvent.obtain(t, t, MotionEvent.ACTION_DOWN, vx, vy, 0)
        val up = MotionEvent.obtain(t, t + 50, MotionEvent.ACTION_UP, vx, vy, 0)
        w.dispatchTouchEvent(down); w.dispatchTouchEvent(up)
        down.recycle(); up.recycle()
    }

    /**
     * The glass check: ask the page for one animation frame and see whether it came.
     * One frame on demand, not a running counter: a counter would keep the page
     * drawing at 60 fps under a resting face, which is the very thing the rest gate stops.
     */
    override fun probePainting(done: (Boolean) -> Unit) {
        val w = web ?: return done(false)
        w.evaluateJavascript("window.__hfFrame=0;requestAnimationFrame(function(){window.__hfFrame=1});1") {
            ui.postDelayed({
                web?.evaluateJavascript("window.__hfFrame===1") { v -> done(v == "true") } ?: done(false)
            }, 1_500)
        }
    }

    override fun pageDown(): Boolean = web == null || mainFrameFailed || waiting.visibility == View.VISIBLE

    /**
     * The page stopped drawing ([FrozenPage], from the agent's heartbeat): loaded again;
     * with [recreate], its renderer ended so onRenderProcessGone makes a new WebView
     * (through [RecreateGate] like any renderer death).
     */
    override fun recoverFrozen(recreate: Boolean) {
        val w = web ?: return
        if (!recreate) {
            Log.w(TAG, "page not painting; reloading it")
            RestartLog.record(this, RestartKind.FROZEN, "page stopped painting; reloaded")
            w.reload()
            return
        }
        Log.w(TAG, "page still not painting after reloads; ending its renderer")
        RestartLog.record(this, RestartKind.FROZEN, "page stopped painting after reloads; renderer restarted")
        endedBy = RestartKind.FROZEN
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.Q || w.webViewRenderProcess?.terminate() != true) {
            // No renderer to end (or it would not go): a new WebView by hand.
            endedBy = null
            replaceWebView(w)
        }
    }

    /** The page's ringing alarms, for the native fallback (the alarms contract): JSON array or null. */
    override fun alarmRinging(done: (String?) -> Unit) {
        val w = web ?: return done(null)
        w.evaluateJavascript(AlarmPolicy.ASK_SCRIPT) { v -> done(v) }
    }

    /** The page's snoozes the server has not heard of, for the native alarm (#86): JSON array or null. */
    override fun alarmSnoozes(done: (String?) -> Unit) {
        val w = web ?: return done(null)
        w.evaluateJavascript(AlarmPolicy.SNOOZES_SCRIPT) { v -> done(v) }
    }

    companion object {
        private const val TAG = "HfKiosk"
        private const val CORNER_DP = 96f
        private const val TICK_MS = 500L
        private const val RAMP_STEP_MS = 50L
        private const val REQUEST_CALL_CAMERA = 4713
        const val EXTRA_HOME = "home"
        /** Show the access screen (what the tablet may use) over the panel. */
        const val EXTRA_ACCESS = "access"
        private const val LICENCES_IDLE_MS = 120_000L
        private val TEXT = Color.rgb(0xE6, 0xE8, 0xEC)
        private val SUB = Color.rgb(0x8A, 0x8F, 0x98)
        /** The offline face: dim, for a dark room and an OLED. */
        private val OFFLINE_CLOCK = Color.rgb(0x8A, 0x8F, 0x98)
        private val OFFLINE_SUB = Color.rgb(0x5E, 0x63, 0x6C)
    }
}
