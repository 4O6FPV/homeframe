package app.homeframe.tablet

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.SharedPreferences
import android.content.pm.PackageInfo
import android.content.pm.PackageInstaller
import android.content.pm.PackageManager
import android.content.pm.Signature
import android.content.pm.SigningInfo
import android.net.Uri
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.util.Log
import android.webkit.CookieManager
import android.widget.LinearLayout
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import okhttp3.OkHttpClient
import okhttp3.Request
import java.io.File
import java.security.MessageDigest
import java.util.concurrent.TimeUnit

/**
 * The app updating itself from the server (#111, docs/TABLET-APP.md "Updates without
 * ADB"). The direct build only: the Play build has a stub with nothing in it, and no
 * `REQUEST_INSTALL_PACKAGES` (src/direct/AndroidManifest.xml adds it).
 *
 * A room's tablet is updated by the server over ADB and never asks. As someone's
 * personal app (a phone, or a tablet the server has no ADB to) the app asks the server,
 * with its own key, for the newest build (`GET /api/agent/app-update`): from the closed
 * app's poll every few hours ([PersonalJob], a quiet notification once per version), and
 * when its Settings open ("App updates"). Nothing installs until the person taps
 * **Install update** there. Then the build is downloaded with the same key, its SHA-256
 * checked against the server's, its package, version and signing certificate checked
 * against this app's ([UpdatePolicy]), and it is handed to Android's package installer
 * (a [PackageInstaller] session). Android asks the person to confirm; the first time it
 * also asks to allow installs from Homeframe ("Install unknown apps"), which Settings
 * explains before opening Android's page for it.
 */
object SelfUpdate {
    private const val TAG = "HfUpdate"
    const val CHANNEL = "updates"
    private const val NOTIFY_AVAILABLE = 11101
    private const val NOTIFY_CONFIRM = 11102

    sealed class State {
        object Idle : State()
        object Checking : State()
        /** The server has no tablet build (or none this app can take). */
        object NoBuild : State()
        object Current : State()
        data class Available(val offer: UpdateOffer) : State()
        data class NeedsPermission(val offer: UpdateOffer) : State()
        data class Downloading(val offer: UpdateOffer, val percent: Int) : State()
        data class Installing(val offer: UpdateOffer) : State()
        data class Failed(val message: String, val offer: UpdateOffer?) : State()
    }

    private class UpdateError(message: String) : Exception(message)

    @Volatile var state: State = State.Idle; private set
    /** Settings, while in front: told when [state] changes, and where Android's confirm opens. */
    @Volatile private var onChange: (() -> Unit)? = null
    @Volatile private var lastAsked = 0L
    private val main = Handler(Looper.getMainLooper())
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val http by lazy {
        OkHttpClient.Builder().connectTimeout(10, TimeUnit.SECONDS).readTimeout(30, TimeUnit.SECONDS).build()
    }

    private fun set(s: State) {
        state = s
        main.post { onChange?.invoke() }
    }

    private fun busy(): Boolean = state.let { it is State.Downloading || it is State.Installing || it is State.Checking }

    private fun prefs(ctx: Context): SharedPreferences =
        ctx.applicationContext.getSharedPreferences("homeframe_update", Context.MODE_PRIVATE)

    // --- asking -------------------------------------------------------------------

    /**
     * After the closed app's poll ([PersonalJob]): ask now and then, and say a new version
     * once, quietly. Someone's personal app only; a room's screen never asks.
     */
    suspend fun afterPoll(ctx: Context) {
        Prefs.init(ctx)
        if (!Prefs.provisioned || Prefs.use != UsePolicy.PERSONAL) return
        val p = prefs(ctx)
        if (!UpdatePolicy.due(System.currentTimeMillis(), p.getLong("last_check", 0))) return
        val s = check(ctx)
        if (s is State.Available && UpdatePolicy.shouldNotify(s.offer, p.getLong("notified_code", 0)) && Personal.mayNotify(ctx)) {
            notifyAvailable(ctx, s.offer)
            p.edit().putLong("notified_code", s.offer.versionCode).apply()
        }
    }

    /** Ask the server for its newest build; the new [state]. */
    private suspend fun check(ctx: Context): State = withContext(Dispatchers.IO) {
        if (busy()) return@withContext state
        set(State.Checking)
        lastAsked = System.currentTimeMillis()
        val base = Personal.currentUrl()
        val url = UpdatePolicy.downloadUrl(base, "/api/agent/app-update")
        val (code, answer) = if (url == null) null to null else runCatching {
            http.newCall(request(url).build()).execute().use { r ->
                r.code to runCatching { json.parseToJsonElement(r.body?.string().orEmpty()).jsonObject }.getOrNull()
            }
        }.getOrElse { null to null }
        if (code != null) prefs(ctx).edit().putLong("last_check", System.currentTimeMillis()).apply()
        val next = when (code) {
            200 -> {
                val offer = UpdateOffer.parse(answer)
                when {
                    offer == null -> State.NoBuild
                    UpdatePolicy.isUpdate(offer, ctx.packageName, installed(ctx).longVersionCode) -> State.Available(offer)
                    else -> State.Current
                }
            }
            404 -> State.NoBuild
            409 -> State.Failed(answer?.str("detail") ?: "This app is not updated from your Homeframe server.", null)
            401, 403 -> State.Failed("Your Homeframe server did not accept this app's key. Pair it again.", null)
            null -> State.Failed("Can't reach your Homeframe server. Try again in a moment.", null)
            else -> State.Failed("Your Homeframe server did not answer ($code). Try again in a moment.", null)
        }
        Log.i(TAG, "update check: ${next.javaClass.simpleName}")
        set(next)
        next
    }

    /** The app's key, and the board's cookies (a proxy's sign-in away from home), as [AgentClient] sends them. */
    private fun request(url: String): Request.Builder {
        val b = Request.Builder().url(url).header("X-Panel-Token", Prefs.panelToken)
        runCatching { CookieManager.getInstance().getCookie(url) }.getOrNull()?.takeIf { it.isNotBlank() }?.let { b.header("Cookie", it) }
        return b
    }

    // --- Settings -----------------------------------------------------------------

    /** Settings came to the front: told of changes, a check when the last is stale, a granted permission taken up. */
    fun resumed(a: PersonalSettingsActivity) {
        onChange = { a.refresh() }
        Prefs.init(a)
        if (!Prefs.provisioned || Prefs.use != UsePolicy.PERSONAL) return
        when (val s = state) {
            is State.NeedsPermission -> if (a.packageManager.canRequestPackageInstalls()) start(a, s.offer)
            is State.Downloading, is State.Installing, is State.Checking, is State.Available -> {}
            else -> if (System.currentTimeMillis() - lastAsked > UpdatePolicy.SETTINGS_FRESH_MS) checkNow(a)
        }
    }

    fun paused() { onChange = null }

    private fun checkNow(ctx: Context) {
        val app = ctx.applicationContext
        scope.launch { check(app) }
    }

    /** The "App updates" section of the personal app's Settings. */
    fun settings(a: PersonalSettingsActivity, box: LinearLayout) {
        if (!Prefs.provisioned) return
        box.addView(a.heading("App updates"))
        val mine = installed(a).versionName ?: "?"
        val s = state
        box.addView(a.text(when (s) {
            State.Idle, State.Checking -> "Version $mine. Checking for an update…"
            State.NoBuild -> "Version $mine. Your Homeframe server has no app update to offer."
            State.Current -> "Version $mine, the newest your Homeframe server has."
            is State.Available -> "Update available: version ${s.offer.versionName} (${UpdatePolicy.megabytes(s.offer.size)}). You have $mine."
            is State.NeedsPermission -> "Android installs an update only from an app you allow. Open the setting, turn on " +
                "Allow from this source for Homeframe, then come back here."
            is State.Downloading -> "Downloading version ${s.offer.versionName}… ${s.percent}%"
            is State.Installing -> "Installing version ${s.offer.versionName}. Android asks you to confirm."
            is State.Failed -> s.message
        }, 15f))
        when (s) {
            is State.Available -> box.addView(a.button("Install update") { start(a, s.offer) })
            is State.NeedsPermission -> {
                box.addView(a.button("Open the setting") { openInstallSetting(a) })
                box.addView(a.button("Not now") { set(State.Available(s.offer)) })
            }
            is State.Failed -> box.addView(if (s.offer != null) a.button("Try again") { start(a, s.offer) }
                else a.button("Check for updates") { checkNow(a) })
            State.Current, State.NoBuild -> box.addView(a.button("Check for updates") { checkNow(a) })
            else -> {}
        }
    }

    private fun openInstallSetting(a: PersonalSettingsActivity) {
        runCatching {
            a.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${a.packageName}")))
        }.onFailure { set(State.Failed("Android's setting did not open. Allow installs from Homeframe in Android's Settings → Apps → Special app access.", null)) }
    }

    // --- installing ---------------------------------------------------------------

    /** Install [offer]: allowed to install apps first, then download, check, install. */
    fun start(ctx: Context, offer: UpdateOffer) {
        if (busy()) return
        val app = ctx.applicationContext
        if (!app.packageManager.canRequestPackageInstalls()) { set(State.NeedsPermission(offer)); return }
        val base = Personal.currentUrl()
        set(State.Downloading(offer, 0))
        scope.launch {
            var file: File? = null
            try {
                file = download(app, offer, base)
                verify(app, offer, file)
                set(State.Installing(offer))
                install(app, file)
                app.getSystemService(NotificationManager::class.java)?.cancel(NOTIFY_AVAILABLE)
            } catch (e: UpdateError) {
                Log.w(TAG, "update refused: ${e.message}")
                set(State.Failed(e.message ?: "The update did not install.", offer))
            } catch (e: Exception) {
                Log.w(TAG, "update failed (${e.javaClass.simpleName})")
                set(State.Failed("The download stopped. Try again in a moment.", offer))
            } finally {
                // The installer session holds its own copy once written.
                file?.delete()
            }
        }
    }

    private fun download(ctx: Context, offer: UpdateOffer, base: String): File {
        val url = UpdatePolicy.downloadUrl(base, offer.download)
            ?: throw UpdateError("The server's download address is not its own, so nothing was downloaded.")
        val dir = File(ctx.cacheDir, "update").apply { mkdirs() }
        dir.listFiles()?.forEach { it.delete() }
        val file = File(dir, "homeframe-${offer.versionCode}.apk")
        http.newCall(request(url).build()).execute().use { r ->
            if (r.code == 401 || r.code == 403) throw UpdateError("Your Homeframe server did not accept this app's key.")
            if (!r.isSuccessful) throw UpdateError("The download failed (${r.code}). Try again in a moment.")
            val body = r.body ?: throw UpdateError("The download was empty.")
            val digest = MessageDigest.getInstance("SHA-256")
            var done = 0L
            var shown = -1
            body.byteStream().use { input ->
                file.outputStream().use { out ->
                    val buf = ByteArray(64 * 1024)
                    while (true) {
                        val n = input.read(buf)
                        if (n < 0) break
                        done += n
                        if (done > offer.size) throw UpdateError("The download is larger than the server said, so it was not installed.")
                        digest.update(buf, 0, n)
                        out.write(buf, 0, n)
                        val pct = UpdatePolicy.percent(done, offer.size)
                        if (pct != shown) { shown = pct; set(State.Downloading(offer, pct)) }
                    }
                }
            }
            if (done != offer.size) throw UpdateError("The download was cut short. Try again in a moment.")
            if (hex(digest.digest()) != offer.sha256) throw UpdateError("The download does not match the server's build, so it was not installed.")
        }
        return file
    }

    /** The APK is this app, the offered version, newer, and signed by this app's key. */
    private fun verify(ctx: Context, offer: UpdateOffer, file: File) {
        val mine = installed(ctx, PackageManager.GET_SIGNING_CERTIFICATES)
        val pm = ctx.packageManager
        val read: PackageInfo? = if (Build.VERSION.SDK_INT >= 33) {
            pm.getPackageArchiveInfo(file.path, PackageManager.PackageInfoFlags.of(PackageManager.GET_SIGNING_CERTIFICATES.toLong()))
        } else {
            @Suppress("DEPRECATION") pm.getPackageArchiveInfo(file.path, PackageManager.GET_SIGNING_CERTIFICATES)
        }
        val archive = read ?: throw UpdateError("The download is not an app Android can read.")
        if (!UpdatePolicy.archiveMatches(offer, archive.packageName, archive.longVersionCode, ctx.packageName, mine.longVersionCode)) {
            throw UpdateError("The download is not a newer Homeframe app, so it was not installed.")
        }
        if (!UpdatePolicy.sameSigner(certs(mine.signingInfo?.apkContentsSigners), certs(archive.signingInfo?.apkContentsSigners), history(archive.signingInfo))) {
            throw UpdateError("This update is not signed with the same key as the app installed now, so it was not installed.")
        }
    }

    private fun install(ctx: Context, file: File) {
        val installer = ctx.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL).apply {
            setAppPackageName(ctx.packageName)
            setSize(file.length())
            setInstallReason(PackageManager.INSTALL_REASON_USER)
            // Android still asks unless this app installed itself; never less than it would.
            if (Build.VERSION.SDK_INT >= 31) setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
            if (Build.VERSION.SDK_INT >= 33) setPackageSource(PackageInstaller.PACKAGE_SOURCE_OTHER)
        }
        val id = installer.createSession(params)
        try {
            installer.openSession(id).use { session ->
                file.inputStream().use { input ->
                    session.openWrite("base.apk", 0, file.length()).use { out ->
                        input.copyTo(out, 64 * 1024)
                        session.fsync(out)
                    }
                }
                // Mutable: the installer adds its status to it. Explicit, to our own receiver.
                val status = Intent(ctx, UpdateStatusReceiver::class.java).setPackage(ctx.packageName)
                val mutable = if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0
                val pending = PendingIntent.getBroadcast(ctx, id, status, PendingIntent.FLAG_UPDATE_CURRENT or mutable)
                session.commit(pending.intentSender)
            }
        } catch (e: Exception) {
            runCatching { installer.abandonSession(id) }
            throw e
        }
    }

    /** Android wants the person to confirm: its screen at once when Settings is in front, else a notification. */
    internal fun confirm(ctx: Context, confirm: Intent?) {
        if (confirm == null) { failed("Android did not ask to confirm the update. Try again."); return }
        confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        if (onChange != null && runCatching { ctx.startActivity(confirm) }.isSuccess) return
        if (!Personal.mayNotify(ctx)) return
        channel(ctx)
        val tap = PendingIntent.getActivity(ctx, NOTIFY_CONFIRM, confirm, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        ctx.getSystemService(NotificationManager::class.java)?.notify(NOTIFY_CONFIRM, Notification.Builder(ctx, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle("Finish updating Homeframe")
            .setContentText("Tap to confirm the update.")
            .setContentIntent(tap)
            .setAutoCancel(true)
            .build())
    }

    internal fun failed(message: String) {
        val s = state
        val offer = when (s) {
            is State.Installing -> s.offer
            is State.Downloading -> s.offer
            is State.Available -> s.offer
            else -> null
        }
        set(State.Failed(message, offer))
    }

    internal fun done(ctx: Context) {
        ctx.getSystemService(NotificationManager::class.java)?.let { it.cancel(NOTIFY_AVAILABLE); it.cancel(NOTIFY_CONFIRM) }
        set(State.Current)
    }

    // --- the notice ---------------------------------------------------------------

    private fun channel(ctx: Context) {
        ctx.getSystemService(NotificationManager::class.java)?.createNotificationChannel(
            NotificationChannel(CHANNEL, "App updates", NotificationManager.IMPORTANCE_LOW).apply {
                description = "A new version of the Homeframe app on your Homeframe server."
            },
        )
    }

    /** Quiet: no sound, no pop-up; a tap opens Settings, where the person chooses to install. */
    private fun notifyAvailable(ctx: Context, offer: UpdateOffer) {
        channel(ctx)
        val open = PendingIntent.getActivity(ctx, NOTIFY_AVAILABLE, Intent(ctx, PersonalSettingsActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        ctx.getSystemService(NotificationManager::class.java)?.notify(NOTIFY_AVAILABLE, Notification.Builder(ctx, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle("Homeframe update available")
            .setContentText("Version ${offer.versionName} is ready. Install it from the app's Settings.")
            .setContentIntent(open)
            .setOnlyAlertOnce(true)
            .setAutoCancel(true)
            .build())
    }

    // --- this app -----------------------------------------------------------------

    private fun installed(ctx: Context, flags: Int = 0): PackageInfo =
        if (Build.VERSION.SDK_INT >= 33) ctx.packageManager.getPackageInfo(ctx.packageName, PackageManager.PackageInfoFlags.of(flags.toLong()))
        else @Suppress("DEPRECATION") ctx.packageManager.getPackageInfo(ctx.packageName, flags)

    private fun certs(signers: Array<Signature>?): Set<String> =
        signers.orEmpty().map { hex(MessageDigest.getInstance("SHA-256").digest(it.toByteArray())) }.toSet()

    private fun history(info: SigningInfo?): List<String> =
        if (info == null || info.hasMultipleSigners()) emptyList()
        else info.signingCertificateHistory.orEmpty().map { hex(MessageDigest.getInstance("SHA-256").digest(it.toByteArray())) }

    private fun hex(bytes: ByteArray): String {
        val digits = "0123456789abcdef"
        val out = StringBuilder(bytes.size * 2)
        for (b in bytes) out.append(digits[(b.toInt() shr 4) and 0xf]).append(digits[b.toInt() and 0xf])
        return out.toString()
    }
}

/** The package installer's answer to a [SelfUpdate] session: confirm, done, or why not. */
class UpdateStatusReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        Prefs.init(ctx)
        when (val status = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> SelfUpdate.confirm(ctx,
                if (Build.VERSION.SDK_INT >= 33) intent.getParcelableExtra(Intent.EXTRA_INTENT, Intent::class.java)
                else @Suppress("DEPRECATION") intent.getParcelableExtra(Intent.EXTRA_INTENT))
            PackageInstaller.STATUS_SUCCESS -> SelfUpdate.done(ctx)
            else -> SelfUpdate.failed(UpdatePolicy.failure(status, intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE)))
        }
    }
}
