package app.homeframe.tablet

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.job.JobInfo
import android.app.job.JobParameters
import android.app.job.JobScheduler
import android.app.job.JobService
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.Icon
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.provider.Settings
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService
import android.util.Log
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.RemoteViews
import android.widget.ScrollView
import android.widget.TextView
import androidx.webkit.WebSettingsCompat
import androidx.webkit.WebViewFeature
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.jsonObject
import java.util.concurrent.TimeUnit

/**
 * The app as someone's personal app (#90, docs/TABLET-APP.md "Phone mode"; PersonalLogic.kt).
 *
 * As a screen for a room the app is the wall panel it always was ([KioskActivity],
 * [AgentService]). As my personal app it is none of that: [PersonalActivity] is an
 * ordinary app the person opens when they want it, on their own board (the server
 * gives the panel's key its person's board: backend panels/personal.py). No kiosk lock,
 * no keep-awake, no foreground service, no camera, no microphone, no wake word, no
 * alarms: none of them is started, and neither permission is ever asked for.
 *
 * While it is closed, [PersonalJob] (Android's job scheduler, no Google services) asks
 * the server every 15 minutes or so for the messages routed to this phone and shows each
 * new one as a notification, and keeps the home-screen widget's next event current.
 * The quick-settings tile ([GoodnightTile]) runs one scene or script the person chose;
 * the server refuses anything that locks, opens the garage or sets the alarm.
 */
object Personal {
    private const val TAG = "HfPersonal"
    const val CHANNEL = "messages"
    /** Back after this long away: the board is asked for again (home or away may have changed). */
    const val RELOAD_AFTER_MS = 5 * 60_000L

    fun client(): AgentClient = AgentClient({ Prefs.panelToken }, Prefs.serverUrl)

    /** Open the personal app from an activity that is in front, and let that one go. */
    fun open(from: Activity) {
        from.startActivity(Intent(from, PersonalActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        @Suppress("DEPRECATION") from.overridePendingTransition(0, 0)
    }

    /**
     * Become someone's personal app (the first screen, the room's PIN menu, or the admin):
     * the wall's machinery stops and lets go of the glass, the polling starts.
     */
    fun becomePersonal(ctx: Context) {
        Prefs.init(ctx)
        Prefs.use = UsePolicy.PERSONAL
        ctx.stopService(Intent(ctx, AgentService::class.java))
        AlarmScheduler.clear(ctx)
        Lockdown.release(ctx)
        if (Prefs.provisioned) PersonalJob.schedule(ctx)
    }

    /** Become a screen for a room again, from the personal app's settings or the admin. */
    fun becomeRoom(ctx: Context) {
        Prefs.init(ctx)
        Prefs.use = UsePolicy.ROOM
        PersonalJob.cancel(ctx)
        ctx.getSystemService(NotificationManager::class.java)?.cancelAll()
        NextEventWidget.update(ctx)
    }

    /**
     * One poll (the job's, and each open's): follow a use the admin changed, show the
     * new messages, keep the widget's event. Returns what the server said, or null.
     */
    suspend fun poll(ctx: Context): PersonalState? {
        Prefs.init(ctx)
        if (!Prefs.provisioned || Prefs.use != UsePolicy.PERSONAL) return null
        val said = client().personal()?.let { PersonalState.from(it) } ?: return null
        if (said.use == UsePolicy.ROOM) {
            // The admin made it a room's screen: the next open is the wall's.
            Log.i(TAG, "made a room's screen by the admin")
            becomeRoom(ctx)
            return said
        }
        Prefs.personName = said.person.orEmpty()
        notify(ctx, said.messages)
        Prefs.nextEvent = said.nextEvent?.let {
            """{"title":${quote(it.title)},"start_ms":${it.startMs},"all_day":${it.allDay},"location":${quote(it.location)}}"""
        }.orEmpty()
        NextEventWidget.update(ctx)
        return said
    }

    private fun quote(s: String) = kotlinx.serialization.json.JsonPrimitive(s).toString()

    fun channel(ctx: Context) {
        ctx.getSystemService(NotificationManager::class.java)?.createNotificationChannel(
            NotificationChannel(CHANNEL, "Messages for you", NotificationManager.IMPORTANCE_HIGH).apply {
                description = "A message sent to you in Homeframe, when it comes to this phone."
            },
        )
    }

    fun mayNotify(ctx: Context): Boolean = Build.VERSION.SDK_INT < 33 ||
        ctx.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED

    private fun notify(ctx: Context, messages: List<InboxMessage>) {
        val known = Prefs.notified
        val fresh = InboxPolicy.fresh(messages, known)
        if (fresh.isNotEmpty() && mayNotify(ctx)) {
            channel(ctx)
            val nm = ctx.getSystemService(NotificationManager::class.java) ?: return
            val open = PendingIntent.getActivity(ctx, 0, Intent(ctx, PersonalActivity::class.java),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
            for (m in fresh) {
                nm.notify(m.id.hashCode(), Notification.Builder(ctx, CHANNEL)
                    .setSmallIcon(R.drawable.ic_notification)
                    .setContentTitle(if (m.from.isNotBlank()) "From ${m.from}" else "Homeframe")
                    .setContentText(m.text)
                    .setStyle(Notification.BigTextStyle().bigText(m.text))
                    .setCategory(Notification.CATEGORY_MESSAGE)
                    .setContentIntent(open)
                    .setAutoCancel(true)
                    .build())
            }
        } else if (fresh.isNotEmpty()) return // kept for when notifications are allowed
        Prefs.notified = InboxPolicy.remembered(messages, known)
    }
}

/**
 * The personal app's one screen: the person's board in a WebView, with the phone's own
 * bars, rotation and sleep. Before pairing, the pairing screen (as someone's own: the
 * admin chooses whose); right after, whether it may notify.
 */
class PersonalActivity : Activity() {
    private lateinit var root: FrameLayout
    private var web: WebView? = null
    private lateinit var waiting: LinearLayout
    private val ui = Handler(Looper.getMainLooper())
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private val backoff = Backoff(2_000, 30_000)
    private var failed = false
    private var leftAt = 0L
    private var target: String? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        CrashLog.install(this)
        Prefs.init(this)
        // The demo house (Demo.kt, from the pairing screen) is a room's board: the wall shows it.
        if (Demo.active(this)) Prefs.use = UsePolicy.ROOM
        if (Prefs.use == UsePolicy.ROOM) { toRoom(); return }
        root = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }
        // The phone's bars stay; the page sits between them.
        root.setOnApplyWindowInsetsListener { v, insets ->
            val bars = insets.getInsets(android.view.WindowInsets.Type.systemBars() or android.view.WindowInsets.Type.displayCutout())
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            insets
        }
        waiting = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER; visibility = View.GONE
            setBackgroundColor(Color.BLACK)
            addView(TextView(context).apply {
                text = getString(R.string.personal_unreachable); setTextColor(SUB); textSize = 18f; gravity = Gravity.CENTER
                setPadding(dp(32), 0, dp(32), dp(16))
            })
            addView(Button(context).apply { text = getString(R.string.personal_settings); isAllCaps = false; setOnClickListener { openSettings() } })
        }
        setContentView(root)
        if (Build.VERSION.SDK_INT >= 33) {
            onBackInvokedDispatcher.registerOnBackInvokedCallback(android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT) { back() }
        }
        if (Prefs.provisioned) showBoard() else showPairing()
    }

    @Deprecated("Back within the page first")
    @Suppress("DEPRECATION")
    override fun onBackPressed() = back()

    private fun back() {
        val w = web
        if (w != null && w.canGoBack()) w.goBack() else finish()
    }

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    private fun showPairing() {
        root.removeAllViews()
        root.addView(PairPanel(this, UsePolicy.PERSONAL) { paired() }, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
    }

    private fun paired() {
        if (Prefs.use == UsePolicy.ROOM) { toRoom(); return }
        Personal.becomePersonal(this)
        if (Build.VERSION.SDK_INT >= 33 && !Personal.mayNotify(this)) showNotifyAsk() else showBoard()
    }

    /** Whether messages for them may show as notifications: said, then Android's question. */
    private fun showNotifyAsk() {
        root.removeAllViews()
        val box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(32), dp(48), dp(32), dp(32)) }
        fun line(t: String, sp: Float, color: Int, bold: Boolean = false) = TextView(this).apply {
            text = t; textSize = sp; setTextColor(color); setPadding(0, dp(6), 0, dp(6)); if (bold) typeface = Typeface.DEFAULT_BOLD
        }
        box.addView(line(getString(R.string.personal_notify_title), 26f, TEXT, bold = true))
        box.addView(line(getString(R.string.personal_notify_why), 17f, SUB))
        box.addView(Button(this).apply {
            text = getString(R.string.personal_notify_allow); isAllCaps = false
            setOnClickListener { if (Build.VERSION.SDK_INT >= 33) requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), ASK) }
        }, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(24) })
        box.addView(Button(this).apply { text = getString(R.string.personal_notify_later); isAllCaps = false; setOnClickListener { showBoard() } },
            LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        root.addView(ScrollView(this).apply { addView(box) }, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == ASK) showBoard()
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun showBoard() {
        root.removeAllViews()
        WebView.setWebContentsDebuggingEnabled(Policy.webViewDebugging(BuildConfig.DEBUG, Prefs.webViewDebug))
        val w = WebView(this)
        w.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            mixedContentMode = WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE
            useWideViewPort = true
            setSupportZoom(false)
        }
        if (WebViewFeature.isFeatureSupported(WebViewFeature.ALGORITHMIC_DARKENING)) {
            WebSettingsCompat.setAlgorithmicDarkeningAllowed(w.settings, false)
        }
        w.setBackgroundColor(Color.BLACK)
        w.webChromeClient = WebChromeClient()
        w.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                // The board's own pages stay here; anything else opens in the phone's browser.
                val url = request.url
                val ours = Uri.parse(Prefs.serverUrl).let { it.host == url.host && it.port == url.port }
                if (ours) return false
                runCatching { startActivity(Intent(Intent.ACTION_VIEW, url)) }
                return true
            }
            override fun onPageStarted(view: WebView, url: String?, favicon: Bitmap?) { failed = false }
            override fun onPageFinished(view: WebView, url: String?) {
                if (!failed) { backoff.reset(); waiting.visibility = View.GONE }
            }
            override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                if (request.isForMainFrame) { failed = true; retryLater() }
            }
            override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, response: WebResourceResponse) {
                if (request.isForMainFrame && (response.statusCode >= 500 || response.statusCode == 401)) {
                    failed = true; retryLater()
                }
            }
        }
        root.addView(w, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
        root.addView(waiting, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))
        web = w
        load()
    }

    private fun load() {
        ui.removeCallbacks(retry)
        target = Urls.kiosk(Prefs.serverUrl, "/panel", Prefs.panelToken)
        web?.loadUrl(target!!)
    }

    private val retry = Runnable { load() }

    private fun retryLater() {
        waiting.visibility = View.VISIBLE
        ui.removeCallbacks(retry)
        ui.postDelayed(retry, backoff.next())
    }

    override fun onResume() {
        super.onResume()
        if (!::root.isInitialized) return
        // What it showed is on the glass now: its notifications have done their job.
        getSystemService(NotificationManager::class.java)?.cancelAll()
        if (Prefs.provisioned && web != null && leftAt > 0 && SystemClock.elapsedRealtime() - leftAt > Personal.RELOAD_AFTER_MS) load()
        if (Prefs.provisioned) scope.launch {
            Personal.poll(this@PersonalActivity)
            if (Prefs.use == UsePolicy.ROOM) toRoom()
        }
    }

    override fun onPause() {
        leftAt = SystemClock.elapsedRealtime()
        super.onPause()
    }

    override fun onDestroy() {
        scope.cancel()
        ui.removeCallbacksAndMessages(null)
        web?.destroy()
        web = null
        super.onDestroy()
    }

    private fun openSettings() = startActivity(Intent(this, PersonalSettingsActivity::class.java))

    /** A screen for a room: the wall's activity, its agent and its lock take over. */
    private fun toRoom() {
        startActivity(Intent(this, KioskActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
        finish()
    }

    companion object {
        private const val ASK = 4712
        val TEXT = Color.rgb(0xE8, 0xEA, 0xED)
        val SUB = Color.rgb(0x9A, 0xA0, 0xA6)
    }
}

/**
 * The personal app's settings: whose app it is and where, a room's screen instead,
 * the tile's scene, notifications, the licenses, and unpairing. Reached from the
 * launcher icon's long press (Settings) and the tile's long press. On a room's screen
 * it is not for anyone walking by: it sends them back to the wall.
 */
class PersonalSettingsActivity : Activity() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private lateinit var box: LinearLayout
    private lateinit var note: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Prefs.init(this)
        if (Prefs.use == UsePolicy.ROOM && Prefs.provisioned) { finish(); return }
        box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(24), dp(24), dp(24), dp(48)) }
        val scroll = ScrollView(this).apply { setBackgroundColor(Color.BLACK); addView(box) }
        scroll.setOnApplyWindowInsetsListener { v, insets ->
            val bars = insets.getInsets(android.view.WindowInsets.Type.systemBars() or android.view.WindowInsets.Type.displayCutout())
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom); insets
        }
        setContentView(scroll)
        note = text("", 16f, Color.rgb(0x81, 0xC9, 0x95))
        render()
    }

    override fun onResume() {
        super.onResume()
        if (::box.isInitialized) render()
    }

    override fun onDestroy() { scope.cancel(); super.onDestroy() }

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
    private fun text(t: String, sp: Float, color: Int = PersonalActivity.SUB, bold: Boolean = false) = TextView(this).apply {
        text = t; textSize = sp; setTextColor(color); setPadding(0, dp(6), 0, dp(6)); if (bold) typeface = Typeface.DEFAULT_BOLD
    }
    private fun heading(t: String) = text(t, 20f, PersonalActivity.TEXT, bold = true).apply { setPadding(0, dp(24), 0, dp(4)) }
    private fun button(t: String, go: () -> Unit) = Button(this).apply { text = t; isAllCaps = false; setOnClickListener { go() } }

    private fun render() {
        box.removeAllViews()
        (note.parent as? LinearLayout)?.removeView(note)
        box.addView(text(getString(R.string.personal_settings), 28f, PersonalActivity.TEXT, bold = true))
        box.addView(note)
        if (Prefs.provisioned) {
            val who = Prefs.personName.ifBlank { null }
            box.addView(text(
                (if (who != null) "$who's personal app" else "Someone's personal app") +
                    " · " + Prefs.serverUrl.removePrefix("http://").removePrefix("https://"), 16f))
        }

        box.addView(heading("Use"))
        box.addView(text("As my personal app: your own board, opened when you want it, notifications for your messages. " +
            "As a screen for a room: always on, the room's board, alarms, night mode and the wake word.", 15f))
        box.addView(button("Use as a screen for a room instead") { confirmRoom() })

        box.addView(heading("Quick settings tile"))
        val tile = Prefs.tileName.ifBlank { null }
        box.addView(text(if (tile != null) "The tile runs: $tile" else
            "Add the Homeframe tile to quick settings, then choose the scene or script it runs (for example Goodnight). " +
                "Never a lock, the garage or the alarm.", 15f))
        if (Prefs.provisioned) box.addView(button(if (tile != null) "Choose another" else "Choose a scene or script") { chooseTile() })

        box.addView(heading("Notifications"))
        box.addView(text(if (Personal.mayNotify(this)) "Messages sent to you show here as notifications, about every 15 minutes while the app is closed."
            else "Notifications are off, so messages to you show only when you open the app.", 15f))
        box.addView(button("Notification settings") {
            runCatching { startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, packageName)) }
        })

        box.addView(heading(getString(R.string.licences_title)))
        box.addView(button(getString(R.string.licences_title)) { showLicences() })

        if (Prefs.provisioned) {
            box.addView(heading("This device"))
            box.addView(button("Unpair") { confirmUnpair() })
        }
    }

    private fun say(t: String, ok: Boolean = true) {
        note.text = t
        note.setTextColor(if (ok) Color.rgb(0x81, 0xC9, 0x95) else Color.rgb(0xF2, 0x8B, 0x82))
    }

    private fun confirmRoom() {
        AlertDialog.Builder(this)
            .setTitle("Use as a screen for a room?")
            .setMessage("This device becomes a wall screen: always on, the room's board, kiosk lock and alarms. Pick its room in the Homeframe admin. You can switch back from the admin.")
            .setPositiveButton("Use for a room") { _, _ -> toRoom() }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    private fun toRoom() {
        if (!Prefs.provisioned) {
            // Not paired yet: the wall's own pairing screen.
            Personal.becomeRoom(this)
            startActivity(Intent(this, KioskActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
            finish(); return
        }
        scope.launch {
            val (status, answer) = Personal.client().setUse(UsePolicy.ROOM)
            if (status == 200) {
                Personal.becomeRoom(this@PersonalSettingsActivity)
                startActivity(Intent(this@PersonalSettingsActivity, KioskActivity::class.java)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
                finish()
            } else say(answer?.str("detail") ?: "Can't reach your Homeframe server. Try again in a moment.", ok = false)
        }
    }

    private fun chooseTile() {
        scope.launch {
            val list = (Personal.client().tileChoices()?.get("choices") as? JsonArray).orEmpty().mapNotNull {
                val o = runCatching { it.jsonObject }.getOrNull() ?: return@mapNotNull null
                val id = o.str("entity_id") ?: return@mapNotNull null
                id to (o.str("name") ?: id)
            }
            if (list.isEmpty()) { say("No scene or script to choose. Make one in Home Assistant first.", ok = false); return@launch }
            AlertDialog.Builder(this@PersonalSettingsActivity)
                .setTitle("The tile runs")
                .setItems(list.map { it.second }.toTypedArray()) { _, i ->
                    Prefs.tileEntity = list[i].first
                    Prefs.tileName = list[i].second
                    TileService.requestListeningState(this@PersonalSettingsActivity, ComponentName(this@PersonalSettingsActivity, GoodnightTile::class.java))
                    say("The tile runs ${list[i].second} now.")
                    render()
                }
                .setNegativeButton(android.R.string.cancel, null)
                .show()
        }
    }

    private fun confirmUnpair() {
        AlertDialog.Builder(this)
            .setTitle("Unpair this device?")
            .setMessage("The app forgets your Homeframe server and asks for a new code. Remove it in the admin too, under Accounts.")
            .setPositiveButton("Unpair") { _, _ ->
                PersonalJob.cancel(this)
                Prefs.forgetPairing()
                Prefs.use = ""
                Prefs.tileEntity = ""; Prefs.tileName = ""
                NextEventWidget.update(this)
                startActivity(Intent(this, KioskActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
                finish()
            }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    private fun showLicences() {
        val rows = runCatching { assets.open(Licences.ASSET).bufferedReader().use { Licences.rows(it.readText()) } }.getOrElse { emptyList() }
        val list = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(8), dp(8), dp(8), dp(8)) }
        for (r in rows) when (r.kind) {
            Licences.Kind.TITLE -> {}
            Licences.Kind.HEADING -> list.addView(text(r.text, 18f, PersonalActivity.TEXT, bold = true))
            Licences.Kind.ITEM -> { list.addView(text(r.text, 15f, PersonalActivity.TEXT)); list.addView(text(r.sub, 13f)) }
            Licences.Kind.BODY -> list.addView(text(r.text, 13f))
        }
        AlertDialog.Builder(this).setTitle(R.string.licences_title)
            .setView(ScrollView(this).apply { addView(list) })
            .setPositiveButton(R.string.licences_close, null).show()
    }
}

/** The poll while the personal app is closed: Android's job scheduler, every 15 minutes at most. */
class PersonalJob : JobService() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    override fun onStartJob(params: JobParameters): Boolean {
        scope.launch {
            runCatching { Personal.poll(applicationContext) }
            jobFinished(params, false)
        }
        return true
    }

    override fun onStopJob(params: JobParameters): Boolean = true

    override fun onDestroy() { scope.cancel(); super.onDestroy() }

    companion object {
        private const val ID = 9090

        fun schedule(ctx: Context) {
            val js = ctx.getSystemService(JobScheduler::class.java) ?: return
            if (js.getPendingJob(ID) != null) return
            js.schedule(JobInfo.Builder(ID, ComponentName(ctx, PersonalJob::class.java))
                .setPeriodic(TimeUnit.MINUTES.toMillis(15))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setPersisted(true)
                .build())
        }

        fun cancel(ctx: Context) { ctx.getSystemService(JobScheduler::class.java)?.cancel(ID) }
    }
}

/** The home-screen widget: their next event today, from their own calendars. */
class NextEventWidget : AppWidgetProvider() {
    override fun onUpdate(ctx: Context, manager: AppWidgetManager, ids: IntArray) {
        Prefs.init(ctx)
        ids.forEach { manager.updateAppWidget(it, views(ctx)) }
    }

    companion object {
        fun update(ctx: Context) {
            val manager = AppWidgetManager.getInstance(ctx) ?: return
            val ids = manager.getAppWidgetIds(ComponentName(ctx, NextEventWidget::class.java))
            if (ids.isEmpty()) return
            Prefs.init(ctx)
            ids.forEach { manager.updateAppWidget(it, views(ctx)) }
        }

        private fun views(ctx: Context): RemoteViews {
            val v = RemoteViews(ctx.packageName, R.layout.widget_next_event)
            val event = Prefs.nextEvent.takeIf { it.isNotEmpty() }
                ?.let { runCatching { NextEvent.from(json.parseToJsonElement(it).jsonObject) }.getOrNull() }
            val personal = Prefs.provisioned && Prefs.use == UsePolicy.PERSONAL
            v.setTextViewText(R.id.widget_title, when {
                !personal -> ctx.getString(R.string.widget_setup)
                event == null -> ctx.getString(R.string.widget_nothing)
                else -> event.title
            })
            v.setTextViewText(R.id.widget_line, event?.line().orEmpty())
            v.setViewVisibility(R.id.widget_line, if (event == null) View.GONE else View.VISIBLE)
            v.setOnClickPendingIntent(R.id.widget_root, PendingIntent.getActivity(ctx, 1,
                Intent(ctx, if (personal) PersonalActivity::class.java else KioskActivity::class.java),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
            return v
        }
    }
}

/**
 * The quick-settings tile: one tap runs the scene or script the person chose in the
 * app's settings ("Goodnight"). The server runs it, and refuses anything that locks,
 * opens the garage or sets the alarm (backend panels/personal.py `tile_refusal`).
 */
class GoodnightTile : TileService() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    override fun onStartListening() {
        super.onStartListening()
        Prefs.init(this)
        paint(null)
    }

    override fun onDestroy() { scope.cancel(); super.onDestroy() }

    private fun usable() = Prefs.provisioned && Prefs.use == UsePolicy.PERSONAL

    private fun paint(said: String?, active: Boolean = false) {
        val tile = qsTile ?: return
        tile.label = Prefs.tileName.ifBlank { getString(R.string.tile_label) }
        tile.icon = Icon.createWithResource(this, R.drawable.ic_tile_night)
        tile.state = when {
            !usable() -> Tile.STATE_UNAVAILABLE
            active -> Tile.STATE_ACTIVE
            else -> Tile.STATE_INACTIVE
        }
        if (Build.VERSION.SDK_INT >= 29) tile.subtitle = said ?: when {
            !usable() -> "Personal app only"
            Prefs.tileEntity.isBlank() -> "Choose in settings"
            else -> null
        }
        tile.updateTile()
    }

    override fun onClick() {
        super.onClick()
        Prefs.init(this)
        if (!usable()) return
        if (Prefs.tileEntity.isBlank()) { openSettings(); return }
        paint("Running…", active = true)
        scope.launch {
            val (status, answer) = withContext(Dispatchers.IO) { Personal.client().runTile(Prefs.tileEntity) }
            paint(when (status) {
                200 -> "Done"
                null -> "Server away"
                else -> answer?.str("detail")?.take(40) ?: "Didn't run"
            })
        }
    }

    @SuppressLint("StartActivityAndCollapseDeprecated")
    private fun openSettings() {
        val intent = Intent(this, PersonalSettingsActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        if (Build.VERSION.SDK_INT >= 34) {
            startActivityAndCollapse(PendingIntent.getActivity(this, 2, intent, PendingIntent.FLAG_IMMUTABLE))
        } else {
            @Suppress("DEPRECATION") startActivityAndCollapse(intent)
        }
    }
}
