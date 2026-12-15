package app.homeframe.tv

import android.annotation.SuppressLint
import android.content.Intent
import android.os.Bundle
import android.provider.Settings
import android.view.KeyEvent
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.activity.compose.setContent
import androidx.compose.runtime.mutableStateOf
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.launch

/** The home screen (registered as HOME). Back does nothing here; Menu opens settings. */
class HomeActivity : ComponentActivity() {
    // The TV's language before Android 13, which has no per-app language (Language.kt)
    override fun attachBaseContext(base: android.content.Context) = super.attachBaseContext(AppLanguage.wrap(base))

    val screen = mutableStateOf("home")     // home | apps | settings

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // Crash-looping as the home screen would leave the TV stuck: hand Home to the stock
        // launcher for a while instead (Watchdog). Opening Homeframe from the app list resets it.
        if (Watchdog.safeMode(this) && intent?.hasCategory(android.content.Intent.CATEGORY_HOME) == true) {
            // Only if the stock launcher really opens: when it's disabled (Homeframe is the
            // default), finishing here made the system relaunch Home ~20x/s (2026-10-27).
            if (openStockHome()) {
                android.widget.Toast.makeText(this, "Homeframe had a problem; showing the Google TV home for now.", android.widget.Toast.LENGTH_LONG).show()
                finish(); return
            }
            Watchdog.reset(this)
        }
        if (intent?.hasCategory(android.content.Intent.CATEGORY_LAUNCHER) == true || intent?.hasCategory(android.content.Intent.CATEGORY_LEANBACK_LAUNCHER) == true) Watchdog.reset(this)
        // One home screen. Android keeps a Home launch and any other launch of this activity
        // in different kinds of task, so an app-list or explicit start made a second copy
        // behind the visible one: the 06:00 morning brief drew there, unseen, and its
        // keep-awake never held (screensaver at 6:10, asleep at 6:20, 2026-10-28).
        // Android 9 and 10 (Fire OS 7) put that Home launch in the default home's task when
        // Homeframe is not the default home, and it never showed: there this copy is the one.
        if (intent?.hasCategory(Intent.CATEGORY_HOME) != true && viaHome(this)) {
            startActivity(open(this, intent?.getStringExtra("screen"))); finish(); return
        }
        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (screen.value != "home") screen.value = "home" else PlexDetails.clear()
            }
        })
        if (Prefs.provisioned) startForegroundService(Intent(this, HubService::class.java))
        askNotifications()
        lifecycleScope.launch {
            Repo.commands.collect { c ->
                if (c.action == "go_home") screen.value = "home"
                // music mode closed by the server (its room left, or the session ended)
                if (c.action == "music_mode_leave" && screen.value == "music_mode") screen.value = "home"
            }
        }
        // The screen it was on survives a rebuild: the TV switching on changes the Shield's
        // output (720p -> 4K) and Android recreates the activity, which dropped the morning
        // brief back to the home screen (2026-10-28 07:25).
        savedInstanceState?.getString("screen")?.let { screen.value = it }
        intent?.getStringExtra("screen")?.takeIf { savedInstanceState == null }?.let { if (!fromServer(intent)) { screen.value = it; wake() } }
        // Started again while the morning brief is still due (the app was killed under it; Android may
        // hand back an older saved screen): back to it. Leaving the brief clears it, so this only
        // brings back a brief nobody closed.
        if (intent?.getStringExtra("screen") == null) {
            Morning.restore()
            Night.restore()
            if (Morning.showing()) screen.value = "morning"
            else if (Night.showing()) screen.value = "night"
        }
        // a new home screen (first start, an update, a second instance from Home) starts at the first app
        HomeFocus.last = null
        setContent { HomeRoot(this) }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        // a test build's pretend music mode session (adb: am start -c android.intent.category.HOME --ez music_fake true)
        if (BuildConfig.MUSIC_FAKE && intent.hasExtra("music_fake")) {
            val on = intent.getBooleanExtra("music_fake", false)
            MusicMode.startFake(this, on, show = false)
            if (on) { screen.value = "music_mode"; wake() }
            return
        }
        // ... and the followed person walking into this TV's room (--ez music_fake_walk_in true): the screen stays as it is
        if (BuildConfig.MUSIC_FAKE && intent.hasExtra("music_fake_walk_in")) { MusicMode.fakeWalkIn(); return }
        intent.getStringExtra("screen")?.let { if (!fromServer(intent)) { screen.value = it; wake() }; return }     // a command opened a screen
        screen.value = "home"                // Home key while already home
        PlexDetails.clear()
        Repo.homePressed.value++
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putString("screen", screen.value)
    }

    override fun onResume() {
        super.onResume(); Repo.homeVisible.value = true
        window.decorView.post { A11yQuiet.apply(this) }       // no semantics work for our own key service
    }

    // Focus asked for before the window had input focus (just woken / started) gets replaced
    // when it arrives, so the home screen re-applies it then.
    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) Repo.windowFocused.value++
    }
    override fun onPause() { Repo.homeVisible.value = false; super.onPause() }

    // Activity.dispatchKeyEvent is public framework API; lint trips on androidx.core's @RestrictTo override of it.
    @SuppressLint("RestrictedApi")
    override fun dispatchKeyEvent(event: KeyEvent): Boolean {
        if (event.action == KeyEvent.ACTION_DOWN && event.keyCode in KeyEvent.KEYCODE_DPAD_UP..KeyEvent.KEYCODE_DPAD_RIGHT)
            HomeFocus.lastKeyAt = System.currentTimeMillis()
        return super.dispatchKeyEvent(event)
    }

    override fun onKeyDown(keyCode: Int, event: KeyEvent?): Boolean {
        val keys = Repo.bundle.value.config.color_keys
        val color = when (keyCode) {
            KeyEvent.KEYCODE_PROG_RED -> "red"; KeyEvent.KEYCODE_PROG_GREEN -> "green"
            KeyEvent.KEYCODE_PROG_YELLOW -> "yellow"; KeyEvent.KEYCODE_PROG_BLUE -> "blue"; else -> null
        }
        if (color != null) {
            keys[color]?.takeIf { it.isNotEmpty() }?.let { Repo.command(Command("", it, emptyMap())) }
            return true
        }
        if (keyCode == KeyEvent.KEYCODE_MENU) { screen.value = "settings"; return true }
        // A remote's Search key (where it sends one to the app) is the music search's mic while
        // one is open; otherwise it does what it always did. The Assistant / voice keys
        // (KEYCODE_ASSIST, KEYCODE_VOICE_ASSIST) are never taken: they stay Google's.
        if (keyCode == KeyEvent.KEYCODE_SEARCH && VoiceSearch.panesOpen > 0) {
            if (event?.repeatCount == 0) VoiceSearch.keyPresses.tryEmit(Unit)
            return true
        }
        // the media keys are music mode's while this room is in it (the music mode screen takes them itself)
        if (keyCode == KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE) {
            if (MusicMode.controlsSession()) MusicMode.transport("toggle")
            return true
        }
        if (MusicMode.controlsSession()) when (keyCode) {
            KeyEvent.KEYCODE_MEDIA_NEXT, KeyEvent.KEYCODE_MEDIA_SKIP_FORWARD, KeyEvent.KEYCODE_MEDIA_PREVIOUS,
            KeyEvent.KEYCODE_MEDIA_SKIP_BACKWARD, KeyEvent.KEYCODE_MEDIA_FAST_FORWARD, KeyEvent.KEYCODE_MEDIA_REWIND,
            KeyEvent.KEYCODE_CHANNEL_UP, KeyEvent.KEYCODE_CHANNEL_DOWN, KeyEvent.KEYCODE_PAGE_UP, KeyEvent.KEYCODE_PAGE_DOWN -> {
                val ffRew = Repo.bundle.value.config.music_ff_rew
                // ⏭ ⏮ (and ⏩ ⏪ where they are this remote's track keys): a track skip
                MusicModeLogic.trackKey(keyCode, ffRew)?.let { if (event?.repeatCount == 0) MusicMode.transport(it); return true }
                // CHANNEL / PAGE (and ⏩ ⏪ where they are): the whole home's level (the key service takes them first when it's on)
                MusicModeLogic.channelKey(keyCode, ffRew)?.let { up ->
                    MusicMode.wholeHomeKey(up, event?.repeatCount ?: 0)?.let { level ->
                        Repo.command(Command("", "show_alert", mapOf("key" to "volume", "kind" to "music",
                            "title" to MusicModeLogic.volumeHud(null, level), "seconds" to 2)))
                    }
                }
                return true
            }
            KeyEvent.KEYCODE_MEDIA_PLAY -> { MusicMode.transport("play"); return true }
            KeyEvent.KEYCODE_MEDIA_PAUSE -> { MusicMode.transport("pause"); return true }
        }
        return super.onKeyDown(keyCode, event)
    }

    /**
     * The server bringing a screen up over ADB when the app itself could not (backend
     * tv/acks.py: `am start -c HOME -n .../.HomeActivity --es screen morning --el minutes 200`).
     * The brief's and the night board's minutes; cameras and the slideshow are activities of
     * their own, started from here, in front. True when the screen was one of those.
     */
    private fun fromServer(i: Intent): Boolean {
        val minutes = i.getLongExtra("minutes", 0L)
        val until = System.currentTimeMillis() + minutes * 60_000
        when (i.getStringExtra("screen")) {
            "morning" -> if (minutes > 0 && until > Morning.until) Morning.until = until
            "night" -> if (minutes > 0 && until > Night.until) Night.until = until
            "cameras" -> { startActivity(Intent(this, CamerasActivity::class.java).putExtra("camera", i.getStringExtra("camera"))); return true }
            "screensaver" -> { startActivity(Intent(this, SlideshowActivity::class.java)); return true }
        }
        return false
    }

    /** Morning brief etc.: light the screen even if the box had gone to sleep. */
    private fun wake() {
        setTurnScreenOn(true); setShowWhenLocked(true)
        runCatching {
            @Suppress("DEPRECATION")
            (getSystemService(POWER_SERVICE) as android.os.PowerManager).newWakeLock(
                android.os.PowerManager.SCREEN_BRIGHT_WAKE_LOCK or android.os.PowerManager.ACQUIRE_CAUSES_WAKEUP, "homeframe:wake").acquire(3000)
        }
    }

    companion object {
        /** Home, through the Home intent so it lands in the one home task; [screen] opens a
         *  screen inside it (morning, weather, search). */
        fun open(ctx: android.content.Context, screen: String? = null): Intent =
            (if (viaHome(ctx)) Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME).setPackage(ctx.packageName)
            else Intent(ctx, HomeActivity::class.java))
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK).apply { if (screen != null) putExtra("screen", screen) }

        /** Whether Home goes through the Home intent ([homeIntentWorks]) on this TV. */
        fun viaHome(ctx: android.content.Context): Boolean = homeIntentWorks(
            android.os.Build.VERSION.SDK_INT,
            runCatching {
                ctx.packageManager.resolveActivity(Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME),
                    android.content.pm.PackageManager.MATCH_DEFAULT_ONLY)?.activityInfo?.packageName == ctx.packageName
            }.getOrDefault(false),
        )

        /**
         * A Home intent kept to this app opens Homeframe's own home task from Android 11 (API 30),
         * whichever app is the default home; on Android 9 and 10 only when Homeframe is the
         * default home. Otherwise (a Fire OS 7 TV: Amazon's launcher is always the home) the
         * activity is opened by name, and a launch from the app list stays where it is.
         */
        fun homeIntentWorks(sdk: Int, defaultHome: Boolean): Boolean = sdk >= 30 || defaultHome
    }

    /**
     * Android 13+ shows an app's notifications, the connection's own among them (HubService,
     * #88), only once the app may post them: asked once, on a TV that is set up (a deploy over
     * ADB grants it with pm grant, and then this asks nothing).
     */
    fun askNotifications() {
        if (android.os.Build.VERSION.SDK_INT < 33 || !Prefs.provisioned || Demo.active) return
        if (checkSelfPermission(android.Manifest.permission.POST_NOTIFICATIONS) == android.content.pm.PackageManager.PERMISSION_GRANTED) return
        val p = getSharedPreferences("homeframe", MODE_PRIVATE)
        if (p.getBoolean("asked_notifications", false)) return
        p.edit().putBoolean("asked_notifications", true).apply()
        requestPermissions(arrayOf(android.Manifest.permission.POST_NOTIFICATIONS), 88)
    }

    fun openAndroidSettings() = startActivity(Intent(Settings.ACTION_SETTINGS))
    fun openStockLauncherPage() {
        val pkg = listOf("com.google.android.apps.tv.launcherx", "com.google.android.tvlauncher", "com.google.android.leanbacklauncher")
            .firstOrNull { runCatching { packageManager.getApplicationInfo(it, android.content.pm.PackageManager.MATCH_DISABLED_COMPONENTS) }.isSuccess }
            ?: return openAndroidSettings()
        runCatching { startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, android.net.Uri.parse("package:$pkg"))) }
            .onFailure { openAndroidSettings() }
    }
    fun openStockHome(): Boolean = Apps.stockHome(this)?.let {
        runCatching { startActivity(Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME).setComponent(it)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }.isSuccess
    } ?: false
}
