package app.homeframe.tv

import android.accessibilityservice.AccessibilityServiceInfo
import android.app.Activity
import android.view.View
import android.view.ViewGroup
import android.view.accessibility.AccessibilityManager
import androidx.core.view.ViewCompat

/**
 * Compose keeps its semantics tree in step with every layout while *any* accessibility service is
 * on, and the TV app always has one on: its own KeyService (remote volume keys in other apps),
 * which never reads a screen. That cost 15-28 ms of the Streamer's main thread after every
 * focus move (checkForSemanticsChanges between the key and its frame, 2026-11-27 atrace).
 *
 * While the only enabled services are this app's own and touch exploration is off, this tells
 * Compose's accessibility delegate that no service is listening (its list of enabled services,
 * the one thing its isEnabled reads besides the system switch). Any other service (TalkBack, a
 * UI test's UiAutomation, a remote-control app) turns it back to the normal behaviour at once.
 *
 * Found by value, not by name (the field is private and R8 may rename it): the List field of the
 * view's accessibility delegate that equals the system's list of enabled services. If Compose
 * changes how it does this, nothing is found and nothing changes.
 */
object A11yQuiet {
    @Volatile var active = false; private set
    private var listening = false

    fun apply(activity: Activity) {
        val am = activity.getSystemService(AccessibilityManager::class.java) ?: return
        current = java.lang.ref.WeakReference(activity)
        if (!listening) {
            listening = true
            // posted: Compose's own listeners refill the list on the same change; ours runs after them
            val again = { current.get()?.let { a -> a.window?.decorView?.post { if (!a.isDestroyed) apply(a) } }; Unit }
            am.addAccessibilityStateChangeListener { again() }
            am.addTouchExplorationStateChangeListener { again() }
        }
        val services = runCatching { am.getEnabledAccessibilityServiceList(AccessibilityServiceInfo.FEEDBACK_ALL_MASK) }.getOrNull() ?: return
        val onlyOurs = am.isEnabled && !am.isTouchExplorationEnabled && services.isNotEmpty() &&
            services.all { it.resolveInfo?.serviceInfo?.packageName == activity.packageName }
        val root = activity.window?.decorView ?: return
        var done = false
        forEachView(root) { v ->
            val d = ViewCompat.getAccessibilityDelegate(v) ?: return@forEachView
            var c: Class<*>? = d.javaClass
            while (c != null && c != Any::class.java) {
                for (f in c.declaredFields) {
                    if (!List::class.java.isAssignableFrom(f.type)) continue
                    runCatching {
                        f.isAccessible = true
                        val cur = f.get(d) as? List<*> ?: return@runCatching
                        // the delegate's copy of the enabled services: what the system reports, or our earlier empty one
                        val isServices = (cur.isNotEmpty() && cur.all { it is AccessibilityServiceInfo }) ||
                            (cur.isEmpty() && active && f.name == fieldName)
                        if (!isServices) return@runCatching
                        fieldName = f.name
                        f.set(d, if (onlyOurs) emptyList<AccessibilityServiceInfo>() else services)
                        done = true
                    }
                }
                c = c.superclass
            }
        }
        active = done && onlyOurs
        android.util.Log.i("HFA11y", "semantics ${if (active) "quiet (only our key service)" else "normal"}; found=$done")
    }

    private var fieldName: String? = null
    private var current = java.lang.ref.WeakReference<Activity>(null)

    private fun forEachView(v: View, f: (View) -> Unit) {
        f(v)
        if (v is ViewGroup) for (i in 0 until v.childCount) forEachView(v.getChildAt(i), f)
    }
}
