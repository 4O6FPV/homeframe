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
import android.net.ConnectivityManager
import android.net.Network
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
import android.webkit.CookieManager
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.FrameLayout
import android.widget.ImageButton
import android.widget.LinearLayout
import android.widget.RemoteViews
import android.widget.ScrollView
import android.widget.TextView
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.webkit.WebSettingsCompat
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.jsonObject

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
 * new one as a notification, and keeps the home-screen widget's next event current. For
 * half an hour after the app was opened or left it asks far more often ([FollowUpPolicy]).
 * A notification's tap (`homeframe://message/<id>`, [MessageLink]: this app's own, or
 * one from Home Assistant's app or ntfy) opens the board and marks the message seen.
 *
 * Away from home it reaches the server through the house's public address
 * ([ServerChoice]), with the same device token and the board's cookies, so a proxy's
 * sign-in (Authelia) made once in the board covers the checks too.
 * The quick-settings tile ([GoodnightTile]) runs one scene or script the person chose;
 * the server refuses anything that locks, opens the garage or sets the alarm.
 */
object Personal {
    private const val TAG = "HfPersonal"
    const val CHANNEL = "messages"
    /** Back after this long away: the board is asked for again (home or away may have changed). */
    const val RELOAD_AFTER_MS = 5 * 60_000L

    fun client(): AgentClient = client(currentUrl())

    private fun client(base: String, connectSeconds: Long = 10): AgentClient =
        AgentClient({ Prefs.panelToken }, base, ::cookiesFor, connectSeconds)

    /** A client for one of the server's addresses (the offline queue tries each, Quick.kt). */
    fun clientFor(base: String): AgentClient = client(base, connectSeconds = if (base == Prefs.serverUrl.trimEnd('/')) 4 else 10)

    /** The board's cookies for a URL (a proxy's sign-in), or null. */
    private fun cookiesFor(url: String): String? = runCatching { CookieManager.getInstance().getCookie(url) }.getOrNull()

    /** The address the board and the app's calls use now: the last that answered. */
    fun currentUrl(): String = ServerChoice.current(Prefs.serverUrl, Prefs.publicUrl, Prefs.activeUrl)

    /** Every address that is the server's (home and public), for the board's links. */
    fun servers(): List<String> = listOf(Prefs.serverUrl, Prefs.publicUrl).filter { it.isNotBlank() }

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
        Quick.shortcuts(ctx, on = true)
    }

    /** Become a screen for a room again, from the personal app's settings or the admin. */
    fun becomeRoom(ctx: Context) {
        Prefs.init(ctx)
        Prefs.use = UsePolicy.ROOM
        PersonalJob.cancel(ctx)
        ctx.getSystemService(NotificationManager::class.java)?.cancelAll()
        Quick.shortcuts(ctx, on = false)
        NextEventWidget.update(ctx)
        ChoresWidget.update(ctx)
        HouseholdWidget.update(ctx)
    }

    /**
     * One poll (the job's, and each open's): follow a use the admin changed, show the
     * new messages, keep the widget's event. Returns what the server said, or null.
     */
    suspend fun poll(ctx: Context, recheckLan: Boolean = false): PersonalState? {
        Prefs.init(ctx)
        if (!Prefs.provisioned || Prefs.use != UsePolicy.PERSONAL) return null
        var said: PersonalState? = null
        var raw: kotlinx.serialization.json.JsonObject? = null
        var wall = false
        // The widgets on the home screen say what else to bring (#127).
        val widgets = Quick.widgetsPlaced(ctx)
        // At home first on an open or a network change, else the address that answered last.
        for (base in ServerChoice.order(Prefs.serverUrl, Prefs.publicUrl, Prefs.activeUrl, recheckLan)) {
            // The home address answers at once when it answers at all.
            val c = client(base, connectSeconds = if (base == Prefs.serverUrl.trimEnd('/')) 4 else 10)
            val answer = c.personal(widgets)
            if (answer != null) {
                said = PersonalState.from(answer)
                raw = answer
                Prefs.activeUrl = base
                break
            }
            wall = wall || c.signInWall
        }
        Prefs.signInNeeded = said == null && wall
        if (said == null) return null
        if (said.publicUrl.isNotEmpty()) Prefs.publicUrl = said.publicUrl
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
        raw?.let { Quick.fromPoll(ctx, it); InboxNotify.fromPoll(ctx, it) }
        return said
    }

    private fun quote(s: String) = kotlinx.serialization.json.JsonPrimitive(s).toString()

    fun channel(ctx: Context) {
        ctx.getSystemService(NotificationManager::class.java)?.createNotificationChannel(
            NotificationChannel(CHANNEL, ctx.getString(R.string.personal_notify_title), NotificationManager.IMPORTANCE_HIGH).apply {
                description = ctx.getString(R.string.personal_channel_description)
            },
        )
    }

    fun openMessage(ctx: Context, id: String): Intent =
        Intent(Intent.ACTION_VIEW, Uri.parse(MessageLink.uri(id)), ctx, PersonalActivity::class.java)

    /** Opened from a message's link: seen everywhere, and its notification put away. */
    suspend fun seen(ctx: Context, id: String) {
        ctx.getSystemService(NotificationManager::class.java)?.cancel(id.hashCode())
        // No longer new on the messages widget (#241), before the next poll says so; again
        // once the server has it, as a poll that crossed the call may have brought it back.
        Prefs.init(ctx)
        fun unmark() {
            if (Prefs.recentMessages.isEmpty()) return
            Prefs.recentMessages = RecentMessage.markSeen(Prefs.recentMessages, id)
            MessagesWidget.update(ctx)
        }
        unmark()
        val code = client().messageSeen(id)
        unmark()
        Log.i(TAG, "message opened from its link: seen ($code)")
    }

    fun mayNotify(ctx: Context): Boolean = Build.VERSION.SDK_INT < 33 ||
        ctx.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED

    private fun notify(ctx: Context, messages: List<InboxMessage>) {
        val known = Prefs.notified
        val fresh = InboxPolicy.fresh(messages, known)
        if (fresh.isNotEmpty() && mayNotify(ctx)) {
            channel(ctx)
            val nm = ctx.getSystemService(NotificationManager::class.java) ?: return
            for (m in fresh) {
                // A tap opens the board and marks it seen, as a link from elsewhere does.
                val open = PendingIntent.getActivity(ctx, m.id.hashCode(), openMessage(ctx, m.id),
                    PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
                nm.notify(m.id.hashCode(), Notification.Builder(ctx, CHANNEL)
                    .setSmallIcon(R.drawable.ic_notification)
                    .setContentTitle(if (m.from.isNotBlank()) ctx.getString(R.string.personal_message_from, m.from) else ctx.getString(R.string.app_name))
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
    /** The origin rules [AppBridge]'s listener is set with on [web], or null: none yet. */
    private var bridgeRules: Set<String>? = null
    private lateinit var waiting: LinearLayout
    private val ui = Handler(Looper.getMainLooper())
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private val backoff = Backoff(2_000, 30_000)
    private var failed = false
    private var leftAt = 0L
    private var target: String? = null
    /** The address the board was loaded from ([ServerChoice]). */
    private var loadedFrom = ""
    private var watching: ConnectivityManager.NetworkCallback? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        CrashLog.install(this)
        Prefs.init(this)
        // The demo house (Demo.kt, from the pairing screen) is a room's board: the wall shows it.
        if (Demo.active(this)) Prefs.use = UsePolicy.ROOM
        if (Prefs.use == UsePolicy.ROOM) { toRoom(); return }
        root = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }
        // The phone's bars stay; the page sits between them. Left and right as the device
        // has them (a cutout, a side bar): physical edges, not the reading direction's.
        ViewCompat.setOnApplyWindowInsetsListener(root) { v, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout())
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            insets
        }
        waiting = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER; visibility = View.GONE
            setBackgroundColor(Color.BLACK)
            addView(TextView(context).apply {
                text = getString(R.string.personal_unreachable); setTextColor(SUB); textSize = 18f; gravity = Gravity.CENTER
                setPadding(dp(32), 0, dp(32), dp(16))
                // Said by a screen reader when it comes up over the board.
                spokenWhenChanged()
            })
            addView(Button(context).apply { text = getString(R.string.personal_settings); isAllCaps = false; setOnClickListener { openSettings() } })
        }
        setContentView(root)
        if (Build.VERSION.SDK_INT >= 33) {
            onBackInvokedDispatcher.registerOnBackInvokedCallback(android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT) { back() }
        }
        if (Prefs.provisioned) showBoard() else showPairing()
        handleLink(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleLink(intent)
    }

    /** `homeframe://message/<id>`: a notification's tap. The board is open; mark it seen. */
    private fun handleLink(intent: Intent?) {
        val data = intent?.data ?: return
        val id = MessageLink.id(data.scheme, data.host, data.path) ?: return
        if (!Prefs.provisioned) return
        scope.launch { Personal.seen(this@PersonalActivity, id) }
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
        box.addView(line(getString(R.string.personal_notify_title), 26f, TEXT, bold = true).asHeading())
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
        // The board's menu can ask for the app's Settings ([AppBridge]): here only, never a
        // wall, and only the servers' own pages (bindBridge, at each load).
        bridgeRules = null
        w.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
                // The board's own pages stay here; anything else opens in the phone's browser.
                val url = request.url
                // A proxy's sign-in page (a redirect) stays too: signed in here, the cookies hold.
                if (LinkPolicy.staysInApp(url.toString(), Personal.servers(), request.isRedirect)) return false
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
        root.addView(quickButton(), FrameLayout.LayoutParams(dp(56), dp(56), Gravity.BOTTOM or Gravity.END).apply {
            marginEnd = dp(16); bottomMargin = dp(16)
        })
        web = w
        load()
    }

    /** Quick add (#127): an event, a list item or a meal without leaving the board. */
    private fun quickButton() = android.widget.ImageButton(this).apply {
        setImageResource(R.drawable.ic_add_dark)
        background = getDrawable(R.drawable.hf_fab)
        contentDescription = getString(R.string.quick_open)
        tooltipText = getString(R.string.quick_open)
        elevation = dp(6).toFloat()
        setOnClickListener { startActivity(Intent(this@PersonalActivity, QuickAddActivity::class.java)) }
    }

    private fun load() {
        ui.removeCallbacks(retry)
        loadedFrom = Personal.currentUrl()
        target = Urls.kiosk(loadedFrom, "/panel", Prefs.panelToken)
        web?.let { bindBridge(it) }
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
        Prefs.lastUsedAt = System.currentTimeMillis()
        if (Prefs.provisioned) recheck()
        watchNetwork()
    }

    /** Home or away again: which address answers, and the board from it if that moved. */
    private fun recheck() {
        scope.launch {
            Personal.poll(this@PersonalActivity, recheckLan = true)
            if (Prefs.use == UsePolicy.ROOM) { toRoom(); return@launch }
            if (web != null && Personal.currentUrl() != loadedFrom) load()
            // Quick add opens with what is current, and anything queued goes now (#127).
            launch(Dispatchers.IO) { runCatching { Quick.refreshChoices(applicationContext); Outbox.flush(applicationContext) } }
            if (Prefs.signInNeeded && web != null) {
                // Away, behind the house's sign-in: the board from there shows its page.
                android.widget.Toast.makeText(this@PersonalActivity, R.string.personal_sign_in, android.widget.Toast.LENGTH_LONG).show()
                if (Prefs.publicUrl.isNotEmpty() && loadedFrom != Prefs.publicUrl.trimEnd('/')) {
                    Prefs.activeUrl = Prefs.publicUrl.trimEnd('/'); load()
                }
            }
        }
    }

    /** A network change (Wi-Fi at home, mobile data out) is a moment to look again. */
    private fun watchNetwork() {
        if (watching != null) return
        val cm = getSystemService(ConnectivityManager::class.java) ?: return
        val initial = cm.activeNetwork
        val cb = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                // Registering reports the current network at once: that is not a change.
                if (network == initial) return
                ui.post { if (Prefs.provisioned) recheck() }
            }
        }
        runCatching { cm.registerDefaultNetworkCallback(cb) }.onSuccess { watching = cb }
    }

    override fun onPause() {
        leftAt = SystemClock.elapsedRealtime()
        // Just used: look for messages often for a while ([FollowUpPolicy]).
        Prefs.lastUsedAt = System.currentTimeMillis()
        if (Prefs.provisioned && Prefs.use == UsePolicy.PERSONAL) PersonalJob.followUp(this)
        watching?.let { cb -> runCatching { getSystemService(ConnectivityManager::class.java)?.unregisterNetworkCallback(cb) } }
        watching = null
        super.onPause()
    }

    override fun onDestroy() {
        scope.cancel()
        ui.removeCallbacksAndMessages(null)
        web?.destroy()
        web = null
        super.onDestroy()
    }

    private fun openSettings() =
        startActivity(Intent(this, PersonalSettingsActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP))

    /**
     * What the board's page may ask ([AppBridge]): one message, no answer. The object is put
     * only in frames of the servers' origins, so a tile's frame or another site never has it;
     * the rules follow the servers (set again when they change, for the next page). A WebView
     * without the listener (older than about 2020) gets no object: Settings stays on the
     * launcher icon's long press and the tile.
     */
    private fun bindBridge(w: WebView) {
        if (!WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) return
        val rules = AppBridge.originRules(Personal.servers())
        if (rules == bridgeRules) return
        if (bridgeRules != null) runCatching { WebViewCompat.removeWebMessageListener(w, AppBridge.NAME) }
        bridgeRules = rules
        if (rules.isEmpty()) return
        runCatching {
            // Called on the main thread, with the asking frame's own origin.
            WebViewCompat.addWebMessageListener(w, AppBridge.NAME, rules) { _, message, sourceOrigin, isMainFrame, _ ->
                if (isFinishing || isDestroyed) return@addWebMessageListener
                val text = runCatching { message.data }.getOrNull()
                if (AppBridge.mayMessage(Prefs.use, text, sourceOrigin.toString(), isMainFrame, Personal.servers())) openSettings()
            }
        }.onFailure { Log.w("Personal", "no board bridge: ${it.message}") }
    }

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
 * board's menu (App settings, [AppBridge]), the launcher icon's long press (Settings) and
 * the tile's long press. Its bar's arrow goes back to the board, as the system's back
 * does. On a room's screen it is not for anyone walking by: it sends them back to the wall.
 */
class PersonalSettingsActivity : Activity() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private lateinit var box: LinearLayout
    private lateinit var note: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Prefs.init(this)
        if (Prefs.use == UsePolicy.ROOM && Prefs.provisioned) { finish(); return }
        box = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(24), dp(8), dp(24), dp(48)) }
        val scroll = ScrollView(this).apply { addView(box) }
        val page = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; setBackgroundColor(Color.BLACK)
            addView(topBar(), LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
            addView(scroll, LinearLayout.LayoutParams(MATCH_PARENT, 0, 1f))
        }
        // Physical edges, as the board's (PersonalActivity).
        ViewCompat.setOnApplyWindowInsetsListener(page) { v, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout())
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom); insets
        }
        setContentView(page)
        // What a tap led to ("The tile runs Goodnight now", the server away): said as it changes.
        note = text("", 16f, Color.rgb(0x81, 0xC9, 0x95)).spokenWhenChanged()
        render()
    }

    override fun onResume() {
        super.onResume()
        if (::box.isInitialized) {
            render()
            // The app's own update (#111): the direct build's; the Play build's does nothing.
            SelfUpdate.resumed(this)
        }
    }

    override fun onPause() { SelfUpdate.paused(); super.onPause() }

    override fun onDestroy() { scope.cancel(); super.onDestroy() }

    /**
     * The bar that stays at the top: an arrow back to the board (a 48 dp target, named
     * for a screen reader) and the screen's title, as any app's settings have. 56 dp tall
     * at least: taller when the device's text size makes the title so.
     */
    private fun topBar() = LinearLayout(this).apply {
        orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL
        minimumHeight = dp(56)
        setPaddingRelative(dp(4), 0, dp(16), 0)
        addView(ImageButton(context).apply {
            setImageResource(R.drawable.ic_arrow_back)
            val ripple = android.util.TypedValue()
            context.theme.resolveAttribute(android.R.attr.selectableItemBackgroundBorderless, ripple, true)
            setBackgroundResource(ripple.resourceId)
            contentDescription = getString(R.string.personal_settings_back)
            tooltipText = getString(R.string.personal_settings_back)
            setOnClickListener { backToBoard() }
        }, LinearLayout.LayoutParams(dp(48), dp(48)))
        addView(TextView(context).apply {
            text = getString(R.string.personal_settings); textSize = 20f; setTextColor(PersonalActivity.TEXT)
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            maxLines = 1; ellipsize = android.text.TextUtils.TruncateAt.END
            isAccessibilityHeading = true
            setPaddingRelative(dp(12), 0, 0, 0)
        }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
    }

    /** The arrow: the board beneath, or (opened from the icon or the tile) the board opened. */
    private fun backToBoard() {
        if (AppBridge.backOpensBoard(Prefs.use, isTaskRoot)) startActivity(Intent(this, PersonalActivity::class.java))
        finish()
    }

    /** Drawn again: something it shows changed while it is open ([SelfUpdate]). */
    internal fun refresh() { if (::box.isInitialized && !isFinishing && !isDestroyed) render() }

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
    internal fun text(t: String, sp: Float, color: Int = PersonalActivity.SUB, bold: Boolean = false) = TextView(this).apply {
        text = t; textSize = sp; setTextColor(color); setPadding(0, dp(6), 0, dp(6)); if (bold) typeface = Typeface.DEFAULT_BOLD
    }
    internal fun heading(t: String) = text(t, 20f, PersonalActivity.TEXT, bold = true).asHeading().apply { setPadding(0, dp(24), 0, dp(4)) }
    internal fun button(t: String, go: () -> Unit) = Button(this).apply { text = t; isAllCaps = false; setOnClickListener { go() } }

    private fun render() {
        box.removeAllViews()
        (note.parent as? LinearLayout)?.removeView(note)
        box.addView(note)
        if (Prefs.provisioned) {
            val who = Prefs.personName.ifBlank { null }
            val server = Prefs.serverUrl.removePrefix("http://").removePrefix("https://")
            box.addView(text(if (who != null) getString(R.string.settings_whose, who, server)
                else getString(R.string.settings_someones, server), 16f))
        }

        box.addView(heading(getString(R.string.settings_use)))
        box.addView(text(getString(R.string.settings_use_detail), 15f))
        box.addView(button(getString(R.string.settings_use_room)) { confirmRoom() })

        // Quick add and Send a message as icons of their own (#127, Quick.pin).
        if (Prefs.provisioned && Prefs.use == UsePolicy.PERSONAL) {
            box.addView(heading(getString(R.string.settings_shortcuts)))
            box.addView(text(getString(if (Quick.canPin(this)) R.string.settings_shortcuts_detail else R.string.settings_shortcuts_unsupported), 15f))
            if (Quick.canPin(this)) box.addView(button(getString(R.string.settings_shortcuts_add)) { choosePin() })
        }

        box.addView(heading(getString(R.string.settings_tile)))
        val tile = Prefs.tileName.ifBlank { null }
        box.addView(text(if (tile != null) getString(R.string.settings_tile_runs, tile) else getString(R.string.settings_tile_detail), 15f))
        if (Prefs.provisioned) box.addView(button(getString(if (tile != null) R.string.settings_tile_another else R.string.settings_tile_choose)) { chooseTile() })

        box.addView(heading(getString(R.string.settings_notifications)))
        box.addView(text(getString(if (Personal.mayNotify(this)) R.string.settings_notifications_on else R.string.settings_notifications_off), 15f))
        box.addView(button(getString(R.string.settings_notifications_open)) {
            runCatching { startActivity(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS).putExtra(Settings.EXTRA_APP_PACKAGE, packageName)) }
        })

        SelfUpdate.settings(this, box)

        box.addView(heading(getString(R.string.licences_title)))
        box.addView(button(getString(R.string.licences_title)) { showLicences() })

        if (Prefs.provisioned) {
            box.addView(heading(getString(R.string.settings_device)))
            box.addView(button(getString(R.string.settings_unpair)) { confirmUnpair() })
        }
    }

    private fun say(t: String, ok: Boolean = true) {
        note.text = t
        note.setTextColor(if (ok) Color.rgb(0x81, 0xC9, 0x95) else Color.rgb(0xF2, 0x8B, 0x82))
    }

    private fun confirmRoom() {
        AlertDialog.Builder(this)
            .setTitle(R.string.settings_room_title)
            .setMessage(R.string.settings_room_message)
            .setPositiveButton(R.string.settings_room_confirm) { _, _ -> toRoom() }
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
            } else say(answer?.str("detail") ?: getString(R.string.settings_unreachable), ok = false)
        }
    }

    private fun chooseTile() {
        scope.launch {
            val list = (Personal.client().tileChoices()?.get("choices") as? JsonArray).orEmpty().mapNotNull {
                val o = runCatching { it.jsonObject }.getOrNull() ?: return@mapNotNull null
                val id = o.str("entity_id") ?: return@mapNotNull null
                id to (o.str("name") ?: id)
            }
            if (list.isEmpty()) { say(getString(R.string.settings_tile_none), ok = false); return@launch }
            AlertDialog.Builder(this@PersonalSettingsActivity)
                .setTitle(R.string.settings_tile_dialog)
                .setItems(list.map { it.second }.toTypedArray()) { _, i ->
                    Prefs.tileEntity = list[i].first
                    Prefs.tileName = list[i].second
                    TileService.requestListeningState(this@PersonalSettingsActivity, ComponentName(this@PersonalSettingsActivity, GoodnightTile::class.java))
                    say(getString(R.string.settings_tile_now, list[i].second))
                    render()
                }
                .setNegativeButton(android.R.string.cancel, null)
                .show()
        }
    }

    private fun confirmUnpair() {
        AlertDialog.Builder(this)
            .setTitle(R.string.settings_unpair_title)
            .setMessage(R.string.settings_unpair_message)
            .setPositiveButton(R.string.settings_unpair) { _, _ ->
                PersonalJob.cancel(this)
                Prefs.forgetPairing()
                Prefs.use = ""
                Prefs.tileEntity = ""; Prefs.tileName = ""
                Outbox.fileDir(this).deleteRecursively()
                Quick.shortcuts(this, on = false)
                NextEventWidget.update(this)
                ChoresWidget.update(this)
                HouseholdWidget.update(this)
                startActivity(Intent(this, KioskActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
                finish()
            }
            .setNegativeButton(android.R.string.cancel, null)
            .show()
    }

    /** Which Quick add kind, or Send a message, goes on the home screen as its own icon. */
    private fun choosePin() {
        val pins = Quick.Pin.entries
        AlertDialog.Builder(this).setTitle(R.string.settings_shortcuts_pick)
            .setItems(pins.map { getString(it.label) }.toTypedArray()) { _, i ->
                if (!Quick.pin(this, pins[i])) say(getString(R.string.settings_shortcuts_unsupported), ok = false)
            }
            .setNegativeButton(android.R.string.cancel, null).show()
    }

    private fun showLicences() {
        val rows = runCatching { assets.open(Licences.ASSET).bufferedReader().use { Licences.rows(it.readText()) } }.getOrElse { emptyList() }
        val list = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(dp(8), dp(8), dp(8), dp(8)) }
        for (r in rows) when (r.kind) {
            Licences.Kind.TITLE -> {}
            Licences.Kind.HEADING -> list.addView(text(r.text, 18f, PersonalActivity.TEXT, bold = true).asHeading())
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
            // What was added with no connection goes now (#127, Outbox).
            runCatching { Outbox.flush(applicationContext) }
            // A new version of the app on the server, said quietly once (#111; direct build only).
            runCatching { SelfUpdate.afterPoll(applicationContext) }
            // A follow-up sets the next one while the app was used recently enough.
            if (params.jobId == FOLLOW_UP_ID) followUp(applicationContext)
            jobFinished(params, false)
        }
        return true
    }

    override fun onStopJob(params: JobParameters): Boolean = true

    override fun onDestroy() { scope.cancel(); super.onDestroy() }

    companion object {
        private const val ID = 9090
        private const val FOLLOW_UP_ID = 9091
        private const val ONLINE_ID = 9092

        /**
         * The offline queue waits for a connection (#127): a one-shot job Android runs
         * once there is a network. [retry]: the network was there and the server was not,
         * so wait a few minutes first.
         */
        fun whenOnline(ctx: Context, retry: Boolean = false) {
            val js = ctx.getSystemService(JobScheduler::class.java) ?: return
            val builder = JobInfo.Builder(ONLINE_ID, ComponentName(ctx, PersonalJob::class.java))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setPersisted(true)
            if (retry) builder.setMinimumLatency(5 * 60_000L)
            js.schedule(builder.build())
        }

        /**
         * The next check soon after use ([FollowUpPolicy]): a one-shot job, a minute or a few
         * from now, replacing any one already set. None once half an hour has passed.
         */
        fun followUp(ctx: Context, soon: Boolean = false) {
            Prefs.init(ctx)
            val js = ctx.getSystemService(JobScheduler::class.java) ?: return
            // A widget placed just now: its data at once, not at the next periodic check.
            val delay = if (soon) 1_000L else FollowUpPolicy.nextDelayMs(System.currentTimeMillis(), Prefs.lastUsedAt)
            if (delay == null || !Prefs.provisioned || Prefs.use != UsePolicy.PERSONAL) { js.cancel(FOLLOW_UP_ID); return }
            js.schedule(JobInfo.Builder(FOLLOW_UP_ID, ComponentName(ctx, PersonalJob::class.java))
                .setMinimumLatency(delay)
                .setOverrideDeadline(delay + 60_000L)
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .build())
        }

        fun schedule(ctx: Context) {
            val js = ctx.getSystemService(JobScheduler::class.java) ?: return
            if (js.getPendingJob(ID) != null) return
            js.schedule(JobInfo.Builder(ID, ComponentName(ctx, PersonalJob::class.java))
                .setPeriodic(TimeUnit.MINUTES.toMillis(15))
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setPersisted(true)
                .build())
        }

        fun cancel(ctx: Context) {
            ctx.getSystemService(JobScheduler::class.java)?.let { it.cancel(ID); it.cancel(FOLLOW_UP_ID); it.cancel(ONLINE_ID) }
        }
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
            // A widget cannot scroll: at a large text size "Next" gives way to the event itself.
            v.setViewVisibility(R.id.widget_caption, if (LargeText.large(ctx.resources.configuration.fontScale)) View.GONE else View.VISIBLE)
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
            !usable() -> getString(R.string.tile_personal_only)
            Prefs.tileEntity.isBlank() -> getString(R.string.tile_choose)
            else -> null
        }
        tile.updateTile()
    }

    override fun onClick() {
        super.onClick()
        Prefs.init(this)
        if (!usable()) return
        if (Prefs.tileEntity.isBlank()) { openSettings(); return }
        paint(getString(R.string.tile_running), active = true)
        scope.launch {
            val (status, answer) = withContext(Dispatchers.IO) { Personal.client().runTile(Prefs.tileEntity) }
            paint(when (status) {
                200 -> getString(R.string.tile_done)
                null -> getString(R.string.tile_away)
                else -> answer?.str("detail")?.take(40) ?: getString(R.string.tile_failed)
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
