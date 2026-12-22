package app.homeframe.tablet

import android.Manifest
import android.app.Activity
import android.app.AppOpsManager
import android.app.role.RoleManager
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.net.Uri
import android.os.Build
import android.os.PowerManager
import android.os.Process
import android.provider.Settings
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.inputmethod.EditorInfo
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import app.homeframe.tablet.voice.AndroidBleScanner
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private val TEXT = Color.rgb(0xE8, 0xEA, 0xED)
private val SUB = Color.rgb(0x9A, 0xA0, 0xA6)

private fun Activity.dp(v: Int) = (v * resources.displayMetrics.density).toInt()

private fun Activity.label(text: String, size: Float, color: Int = SUB, bold: Boolean = false) = TextView(this).apply {
    this.text = text; textSize = size; setTextColor(color)
    if (bold) typeface = Typeface.DEFAULT_BOLD
    setPadding(0, dp(6), 0, dp(6))
}

private fun Activity.button(text: String, onClick: () -> Unit) = Button(this).apply {
    this.text = text; isAllCaps = false; textSize = 18f; setOnClickListener { onClick() }
}

/**
 * The very first screen (#90): what this device is for. A screen for a room is the wall
 * panel this app always was; my personal app is the person's own board on their phone.
 * The device's own kind is offered first ([UsePolicy.suggested]); either can be changed
 * later, from the app's settings or the admin, without pairing again. [onChosen] runs
 * with [UsePolicy.ROOM] or [UsePolicy.PERSONAL].
 */
class UsePanel(private val activity: Activity, private val onChosen: (String) -> Unit) : ScrollView(activity) {
    init {
        setBackgroundColor(Color.BLACK); isFillViewport = true
        val box = LinearLayout(activity).apply {
            orientation = LinearLayout.VERTICAL
            val pad = activity.dp(32); setPadding(pad, pad, pad, pad)
        }
        addView(box, LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        val first = UsePolicy.suggested(activity.resources.configuration.smallestScreenWidthDp)
        box.addView(activity.label(activity.getString(R.string.use_title), 28f, TEXT, bold = true).asHeading())
        box.addView(activity.label(activity.getString(R.string.use_change_later), 17f))
        val choices = listOf(
            Triple(UsePolicy.PERSONAL, activity.getString(R.string.use_personal), activity.getString(R.string.use_personal_why)),
            Triple(UsePolicy.ROOM, activity.getString(R.string.use_room), activity.getString(R.string.use_room_why)),
        ).sortedBy { if (it.first == first) 0 else 1 }
        for ((use, title, why) in choices) {
            val button = activity.button(title) { onChosen(use) }.apply {
                contentDescription = activity.getString(R.string.use_choice_spoken, title, why)
                if (use == first) {
                    setTextColor(Color.BLACK)
                    backgroundTintList = android.content.res.ColorStateList.valueOf(Color.rgb(0xE8, 0xEA, 0xED))
                }
            }
            box.addView(button, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = activity.dp(24) })
            // The button says it already (its contentDescription): not read a second time.
            box.addView(activity.label(why, 16f).apply { importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO })
        }
        // The other way in, without a server: the demo house (Demo.kt), as on every setup step.
        if (Demo.available(activity)) {
            box.addView(activity.label(activity.getString(R.string.demo_none_yet), 18f).apply { setPadding(0, activity.dp(32), 0, activity.dp(6)) })
            box.addView(activity.button(activity.getString(R.string.demo_try)) { Demo.start(activity) })
        }
    }
}

/**
 * The first-run screen of a device nobody has set up (Pairing.kt): find the server or
 * take its address, show a code, wait for the admin to adopt it. [onPaired] runs on
 * the main thread once the key is kept. [use]: what the first screen chose (#90),
 * said to the admin beside the code.
 */
class PairPanel(
    private val activity: Activity,
    private val use: String = UsePolicy.ROOM,
    private val onPaired: () -> Unit,
) : ScrollView(activity) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private var job: Job? = null
    private val box = LinearLayout(activity).apply {
        orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER_HORIZONTAL
        val pad = activity.dp(40); setPadding(pad, pad, pad, pad)
    }

    init {
        setBackgroundColor(Color.BLACK); isFillViewport = true
        addView(box, LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        find()
    }

    override fun onDetachedFromWindow() { scope.cancel(); super.onDetachedFromWindow() }

    private fun screen(title: String, vararg views: View) {
        box.removeAllViews()
        box.addView(activity.label(title, 30f, TEXT, bold = true).asHeading())
        views.forEach { box.addView(it) }
        // The other way in, without a server: the demo house (Demo.kt), on every step.
        if (Demo.available(activity)) {
            box.addView(activity.label(activity.getString(R.string.demo_none_yet), 18f).apply { setPadding(0, activity.dp(32), 0, activity.dp(6)) })
            box.addView(activity.button(activity.getString(R.string.demo_try)) { job?.cancel(); Demo.start(activity) })
        }
    }

    private fun find() {
        job?.cancel()
        screen(activity.getString(R.string.setup_title), activity.label(activity.getString(R.string.setup_looking), 20f))
        job = scope.launch {
            val found = PairFinder.browse(activity)
            when (found.size) {
                0 -> {
                    // Nothing announced itself: a server on another network never does (#108).
                    screen(activity.getString(R.string.setup_title), activity.label(activity.getString(R.string.setup_trying_known), 20f))
                    PairFinder.fallback(activity)?.let { code(it) } ?: /* what to do when nothing answered (#108) */ type(activity.getString(R.string.setup_nothing_answered))
                }
                1 -> code(found.first())
                else -> choose(found)
            }
        }
    }

    private fun choose(servers: List<FoundServer>) {
        val views = mutableListOf<View>(activity.label(activity.getString(R.string.setup_which_server), 20f))
        servers.take(6).forEach { s -> views += activity.button(activity.getString(R.string.setup_server_choice, s.name, s.base.removePrefix("http://"))) { code(s) } }
        views += activity.button(activity.getString(R.string.setup_type_address)) { type("") }
        scanButton()?.let { views += it }
        screen(activity.getString(R.string.setup_title), *views.toTypedArray())
    }

    /** "Scan a code": only on a device with a camera, and the camera only while scanning (QrScan). */
    private fun scanButton(): View? {
        if (!QrScan.available(activity)) return null
        return activity.button(activity.getString(R.string.setup_scan)) { scan() }
    }

    private fun scan() {
        job?.cancel()
        job = scope.launch {
            when (val r = QrScan.scan(activity)) {
                is QrScan.Result.Found -> code(FoundServer(r.scanned.base.substringAfter("://"), r.scanned.base), r.scanned.invite)
                is QrScan.Result.NotOurs -> type(activity.getString(R.string.setup_scan_not_ours))
                QrScan.Result.NoCamera -> type(activity.getString(R.string.setup_scan_no_camera))
                QrScan.Result.Canceled -> type("")
            }
        }
    }

    private fun type(note: String) {
        job?.cancel()
        val error = activity.label("", 18f, Color.rgb(0xF2, 0x8B, 0x82)).spokenWhenChanged()
        val field = EditText(activity).apply {
            id = View.generateViewId()
            hint = "192.168.0.20:8080"; textSize = 22f; setTextColor(TEXT); setHintTextColor(SUB); isSingleLine = true
            // An address reads left to right in every language (digits alone would follow the layout).
            textDirection = View.TEXT_DIRECTION_LTR
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            imeOptions = EditorInfo.IME_ACTION_GO
        }
        fun go() {
            val base = PairLogic.normalise(field.text.toString())
            if (base == null) error.text = activity.getString(R.string.setup_bad_address)
            else code(FoundServer(base.substringAfter("://"), base))
        }
        // Once per press: a hardware Enter sends a down and an up
        field.setOnEditorActionListener { _, actionId, event ->
            if (actionId == EditorInfo.IME_ACTION_GO || event?.action == android.view.KeyEvent.ACTION_DOWN) go()
            true
        }
        val scan = scanButton()
        val views = mutableListOf<View>()
        if (note.isNotEmpty()) views += activity.label(note, 20f)
        // The field's name for a screen reader: its hint is only an example, and gone once typed in.
        views += activity.label(
            activity.getString(if (scan != null) R.string.setup_address_or_scan else R.string.setup_address), 20f).apply { labelFor = field.id }
        views += field
        views += error
        views += activity.button(activity.getString(R.string.setup_connect)) { go() }
        scan?.let { views += it }
        views += activity.button(activity.getString(R.string.setup_search_again)) { find() }
        screen(activity.getString(R.string.setup_title), *views.toTypedArray())
    }

    /** [invite]: from the admin's QR code, sent with the first code asked for only (#108). */
    private fun code(server: FoundServer, invite: String? = null) {
        job?.cancel()
        val codeView = activity.label("··· ···", 72f, TEXT, bold = true).apply {
            gravity = Gravity.CENTER; letterSpacing = .08f
            // A display figure: it grows with the device's text size only so far (LargeText).
            setDisplaySize(72f)
            // Two groups of digits: left to right, or a right-to-left layout swaps the halves.
            textDirection = View.TEXT_DIRECTION_LTR
            contentDescription = activity.getString(R.string.pair_code_waiting)
        }.spokenWhenChanged()
        val note = activity.label("", 18f).spokenWhenChanged()
        screen(activity.getString(R.string.setup_title),
            activity.label(activity.getString(
                if (invite != null) R.string.setup_code_invited
                else if (use == UsePolicy.PERSONAL) R.string.setup_code_personal
                else R.string.setup_code_room), 20f),
            codeView,
            activity.label(activity.getString(R.string.setup_server, server.base.removePrefix("http://")), 16f),
            note,
            activity.button(activity.getString(R.string.setup_other_server)) { type("") })
        job = scope.launch {
            val client = PairClient(server.base)
            val form = PairLogic.formFor(activity.resources.configuration.smallestScreenWidthDp)
            var backoff = 2_000L
            var invited = invite
            while (true) {
                val started = try { client.start(Build.MODEL ?: "Android device", use, form, invited) } catch (e: PairException) {
                    note.text = e.message; delay(if (e.status == 429) 30_000 else 10_000); continue
                } catch (e: CancellationException) { throw e } catch (e: Exception) {
                    note.text = activity.getString(R.string.setup_cant_reach, server.base.removePrefix("http://"))
                    delay(backoff); backoff = minOf(backoff * 2, 30_000); continue
                }
                // One time: a code asked for again (this one ran out) comes without it.
                invited = null
                backoff = 2_000L; codeView.text = PairLogic.spaced(started.code); note.text = ""
                codeView.contentDescription = activity.getString(R.string.pair_code_spoken, PairLogic.spoken(started.code))
                try {
                    while (true) {
                        when (val w = client.wait(started)) {
                            PairLogic.Wait.Waiting -> Unit
                            PairLogic.Wait.Expired -> break
                            is PairLogic.Wait.Paired -> { PairLogic.save(server.base, w); onPaired(); return@launch }
                        }
                    }
                } catch (e: CancellationException) {
                    // leaving the screen: let the code go at once (never on the main thread's way out)
                    CoroutineScope(Dispatchers.IO).launch { client.cancel(started) }; throw e
                } catch (e: Exception) {
                    note.text = activity.getString(R.string.setup_lost_server); delay(backoff)
                }
            }
        }
    }
}

/**
 * After pairing: what the tablet may use, each with what it is for, before Android's own
 * question (Google Play's prominent disclosure: in the app, in normal use, saying what is
 * accessed and where it goes, and asking for a tap). Everything is optional; the panel
 * works without any of it and the server only uses what it has turned on.
 */
class AccessPanel(private val activity: Activity, private val onDone: () -> Unit) : ScrollView(activity) {
    private val box = LinearLayout(activity).apply {
        orientation = LinearLayout.VERTICAL
        val pad = activity.dp(40); setPadding(pad, pad, pad, pad)
    }

    init {
        setBackgroundColor(Color.BLACK); isFillViewport = true
        addView(box, LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        refresh()
    }

    /** [missing] is said, in amber, while it is not allowed: what goes wrong without it. */
    private class Item(
        val title: String, val why: String, val granted: Boolean, val action: String,
        val missing: String? = null, val go: (() -> Unit)?,
    )

    private fun items(): List<Item> = buildList {
        val a = activity
        // First while it is refused: without it an alarm set on this panel rings late (#86).
        val alarms = if (Build.VERSION.SDK_INT >= 31) Item(a.getString(R.string.access_alarms), a.getString(R.string.access_alarms_why),
            AlarmScheduler.exactAllowed(a), a.getString(R.string.access_alarms_allow),
            missing = a.getString(R.string.access_alarms_missing)) {
            open(Intent(Settings.ACTION_REQUEST_SCHEDULE_EXACT_ALARM, Uri.parse("package:${a.packageName}")))
        } else null
        if (alarms != null && !alarms.granted) add(alarms)
        add(Item(a.getString(R.string.access_camera), a.getString(R.string.access_camera_why),
            a.checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED, a.getString(R.string.access_camera_allow)) {
            a.requestPermissions(arrayOf(Manifest.permission.CAMERA), REQUEST)
        })
        add(Item(a.getString(R.string.access_mic), a.getString(R.string.access_mic_why),
            a.checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED, a.getString(R.string.access_mic_allow)) {
            a.requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), REQUEST)
        })
        // The Bluetooth proxy (#241): Nearby devices from Android 12, location before it.
        if (a.packageManager.hasSystemFeature(PackageManager.FEATURE_BLUETOOTH_LE)) add(Item(a.getString(R.string.access_bluetooth),
            a.getString(R.string.access_bluetooth_why), AndroidBleScanner.permitted(a), a.getString(R.string.access_bluetooth_allow)) {
            a.requestPermissions(arrayOf(AndroidBleScanner.PERMISSION), REQUEST)
        })
        if (Build.VERSION.SDK_INT >= 33) add(Item(a.getString(R.string.access_notifications), a.getString(R.string.access_notifications_why),
            a.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) == PackageManager.PERMISSION_GRANTED, a.getString(R.string.access_notifications_allow)) {
            a.requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQUEST)
        })
        if (alarms != null && alarms.granted) add(alarms)
        // A Fire tablet keeps Amazon's home screen (#91): said, where the switch may do nothing.
        // The Amazon Appstore's fallback build (BuildConfig.HOME_APP, OVERLAY: docs/store/AMAZON.md)
        // has neither the home intent nor the overlay: said, and no button that goes nowhere.
        add(Item(a.getString(R.string.access_home), a.getString(R.string.access_home_why),
            homeIsUs(), a.getString(R.string.access_home_allow),
            missing = when {
                !BuildConfig.HOME_APP -> a.getString(R.string.access_home_not_in_build)
                FireOs.isFireOs(a) -> a.getString(R.string.access_home_fire)
                else -> null
            }, go = if (BuildConfig.HOME_APP) ({ askHome() }) else null))
        add(Item(a.getString(R.string.access_overlay), a.getString(R.string.access_overlay_why),
            BuildConfig.OVERLAY && Settings.canDrawOverlays(a), a.getString(R.string.access_open_settings),
            missing = if (BuildConfig.OVERLAY) null else a.getString(R.string.access_overlay_not_in_build),
            go = if (BuildConfig.OVERLAY) ({
                open(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:${a.packageName}")))
            }) else null))
        add(Item(a.getString(R.string.access_usage), a.getString(R.string.access_usage_why),
            usageAccess(), a.getString(R.string.access_open_settings)) { open(Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS)) })
        val pm = a.getSystemService(PowerManager::class.java)
        add(Item(a.getString(R.string.access_battery), a.getString(R.string.access_battery_why),
            pm?.isIgnoringBatteryOptimizations(a.packageName) == true, a.getString(R.string.access_open_settings)) {
            open(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
        })
    }

    private fun open(i: Intent) { runCatching { activity.startActivity(i) } }

    /** The home role (#87); a device owner is the home app by its own policy. */
    private fun homeIsUs(): Boolean = Lockdown.isHome(activity) || Lockdown.isDeviceOwner(activity)

    private fun askHome() {
        // The home role is Android 10 (API 29) on; Android 9 goes to the home settings.
        val rm = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) activity.getSystemService(RoleManager::class.java) else null
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q && rm != null && rm.isRoleAvailable(RoleManager.ROLE_HOME)) {
            runCatching { activity.startActivityForResult(rm.createRequestRoleIntent(RoleManager.ROLE_HOME), REQUEST) }
                .onFailure { open(Intent(Settings.ACTION_HOME_SETTINGS)) }
        } else open(Intent(Settings.ACTION_HOME_SETTINGS))
    }

    @Suppress("DEPRECATION")
    private fun usageAccess(): Boolean {
        val ops = activity.getSystemService(AppOpsManager::class.java) ?: return false
        return ops.checkOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), activity.packageName) == AppOpsManager.MODE_ALLOWED
    }

    /** Called on resume and after each answer: the rows show what is allowed now. */
    fun refresh() {
        val a = activity
        box.removeAllViews()
        box.addView(a.label(a.getString(R.string.access_title), 30f, TEXT, bold = true).asHeading())
        box.addView(a.label(a.getString(R.string.access_optional), 18f))
        for (it in items()) {
            box.addView(a.label(it.title, 22f, TEXT, bold = true).asHeading().apply { setPadding(0, a.dp(20), 0, 0) })
            box.addView(a.label(it.why, 17f))
            if (it.granted) box.addView(a.label(a.getString(R.string.access_allowed), 17f, Color.rgb(0x81, 0xC9, 0x95)))
            else {
                it.missing?.let { m -> box.addView(a.label(m, 17f, Color.rgb(0xF2, 0xB3, 0x4E), bold = true)) }
                it.go?.let { go -> box.addView(a.button(it.action, go), LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT)) }
            }
        }
        box.addView(a.button(a.getString(R.string.access_continue)) { onDone() }, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = a.dp(28) })
    }

    companion object { const val REQUEST = 4711 }
}
