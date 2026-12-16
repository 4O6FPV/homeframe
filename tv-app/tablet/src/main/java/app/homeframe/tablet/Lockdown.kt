package app.homeframe.tablet

import android.Manifest
import android.app.Activity
import android.app.ActivityManager
import android.app.admin.DeviceAdminReceiver
import android.app.admin.DevicePolicyManager
import android.app.role.RoleManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.os.Build
import android.util.Log

/**
 * Lockdown (docs/TABLET-APP.md): device owner when `dpm set-device-owner
 * app.homeframe.tablet/.AdminReceiver` was run on a tablet with no accounts, else home
 * app when the tablet's default home is us, else none.
 */
object Lockdown {
    private const val TAG = "HfLockdown"
    /** How long the hidden exit stands lockdown and the watchdog down. */
    const val MAINTENANCE_MS = 15 * 60_000L

    fun admin(ctx: Context) = ComponentName(ctx, AdminReceiver::class.java)
    private fun dpm(ctx: Context) = ctx.getSystemService(DevicePolicyManager::class.java)

    fun isDeviceOwner(ctx: Context): Boolean = dpm(ctx)?.isDeviceOwnerApp(ctx.packageName) == true

    fun mode(ctx: Context): LockdownMode = Policy.lockdown(isDeviceOwner(ctx), isHome(ctx))

    /** Whether Homeframe holds the home role ([Policy.isHome], #87). */
    fun isHome(ctx: Context): Boolean {
        // The home role is Android 10 (API 29) on; Android 9 has only the default home activity.
        val rm = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) ctx.getSystemService(RoleManager::class.java) else null
        val available = Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q && rm?.isRoleAvailable(RoleManager.ROLE_HOME) == true
        val home = if (available) null else ctx.packageManager.resolveActivity(
            Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME), PackageManager.MATCH_DEFAULT_ONLY,
        )?.activityInfo?.packageName
        val held = available && Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q && rm!!.isRoleHeld(RoleManager.ROLE_HOME)
        return Policy.isHome(available, held, home, ctx.packageName)
    }

    /**
     * As device owner: allow lock task for us, make us the home app for good, no
     * keyguard (a screen woken by the server must land on the panel, not a lock
     * screen) and no status bar. Idempotent; called at every service start.
     */
    fun applyDeviceOwnerPolicy(ctx: Context) {
        if (!isDeviceOwner(ctx)) return
        val dpm = dpm(ctx) ?: return
        val admin = admin(ctx)
        runCatching {
            dpm.setLockTaskPackages(admin, arrayOf(ctx.packageName))
            val home = IntentFilter(Intent.ACTION_MAIN).apply {
                addCategory(Intent.CATEGORY_HOME); addCategory(Intent.CATEGORY_DEFAULT)
            }
            dpm.addPersistentPreferredActivity(admin, home, ComponentName(ctx, KioskActivity::class.java))
            dpm.setKeyguardDisabled(admin, true)
            dpm.setStatusBarDisabled(admin, !Prefs.inMaintenance)
        }.onFailure { Log.w(TAG, "device owner policy: ${it.message}") }
        grantCamera(ctx)
    }

    /**
     * As device owner, the app grants itself the camera (#242): a room's screen in a
     * call, its security camera stream and face wake need it, and nobody is there to
     * answer Android's question (the install's `pm grant` is lost when the permission
     * is reset, and a tablet set up by hand never had it). Granted by policy, so it
     * cannot be switched off in Android's settings while the tablet is a room's
     * screen; [release] hands the choice back. True when the app holds it now.
     */
    fun grantCamera(ctx: Context): Boolean {
        val permission = Manifest.permission.CAMERA
        if (!isDeviceOwner(ctx)) return ctx.checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED
        val dpm = dpm(ctx) ?: return false
        runCatching {
            dpm.setPermissionGrantState(admin(ctx), ctx.packageName, permission,
                DevicePolicyManager.PERMISSION_GRANT_STATE_GRANTED)
        }.onFailure { Log.w(TAG, "camera grant: ${it.message}") }
        return ctx.checkSelfPermission(permission) == PackageManager.PERMISSION_GRANTED
    }

    /**
     * Someone's personal app now (#90): as device owner, let go of the glass for good.
     * No package may lock its task (so the kiosk's `if_whitelisted` no longer locks
     * it), Homeframe is no longer the home app by policy, and the keyguard and the
     * status bar are the phone's again. [applyDeviceOwnerPolicy] puts it all back when
     * it becomes a room's screen. A tablet that is only the home app keeps that role:
     * a person changes it in Android's settings.
     */
    fun release(ctx: Context) {
        if (!isDeviceOwner(ctx)) return
        val dpm = dpm(ctx) ?: return
        val admin = admin(ctx)
        runCatching {
            dpm.setLockTaskPackages(admin, emptyArray())
            dpm.clearPackagePersistentPreferredActivities(admin, ctx.packageName)
            dpm.setKeyguardDisabled(admin, false)
            dpm.setStatusBarDisabled(admin, false)
            // Still granted, but the person's own to switch off again.
            dpm.setPermissionGrantState(admin, ctx.packageName, Manifest.permission.CAMERA,
                DevicePolicyManager.PERMISSION_GRANT_STATE_DEFAULT)
        }.onFailure { Log.w(TAG, "release: ${it.message}") }
    }

    /**
     * Lock task follows maintenance: on as device owner, off while the hidden exit's
     * window is open. Called by the kiosk on every resume.
     */
    fun syncLockTask(activity: Activity) {
        if (!isDeviceOwner(activity)) return
        val am = activity.getSystemService(ActivityManager::class.java)
        val locked = am?.lockTaskModeState != ActivityManager.LOCK_TASK_MODE_NONE
        runCatching {
            if (Prefs.inMaintenance && locked) activity.stopLockTask()
            else if (!Prefs.inMaintenance && !locked) activity.startLockTask()
            dpm(activity)?.setStatusBarDisabled(admin(activity), !Prefs.inMaintenance)
        }.onFailure { Log.w(TAG, "lock task: ${it.message}") }
    }

    /** The hidden exit (or ADB): lockdown and the watchdog stand down for [MAINTENANCE_MS]. */
    fun beginMaintenance(ctx: Context) {
        Prefs.init(ctx)
        Prefs.maintenanceUntil = System.currentTimeMillis() + MAINTENANCE_MS
        Log.i(TAG, "maintenance for ${MAINTENANCE_MS / 60_000} min")
    }

    /** Real screen-off: device owner only. False means the caller must fake it. */
    fun lockNow(ctx: Context): Boolean {
        if (!isDeviceOwner(ctx)) return false
        return runCatching { dpm(ctx)?.lockNow(); true }.getOrDefault(false)
    }

    /**
     * Seam: silent self-update as device owner (PackageInstaller session, no prompt).
     * Not implemented; updates go over ADB from the server like the TV app's.
     */
    @Suppress("UNUSED_PARAMETER")
    fun selfUpdate(ctx: Context, apkUrl: String): Boolean = false
}

/** Makes `dpm set-device-owner app.homeframe.tablet/.AdminReceiver` possible. */
class AdminReceiver : DeviceAdminReceiver()
