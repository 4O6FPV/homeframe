package app.homeframe.tablet

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.longOrNull

/**
 * The app's own update (#111, [SelfUpdate]): what the server offers and whether to take
 * it. Plain Kotlin, so the JVM tests reach every rule. The direct build only: the Play
 * build has none of this (Play updates it).
 */

/** The newest build on the server (`GET /api/agent/app-update`'s `build`). */
data class UpdateOffer(
    val packageName: String,
    val versionCode: Long,
    val versionName: String,
    val size: Long,
    val sha256: String,
    /** A path on the server that answered, never another host. */
    val download: String,
) {
    companion object {
        /** The largest build the app will download (the server's store takes 500 MB). */
        const val MAX_BYTES = 500L * 1024 * 1024
        private val SHA256 = Regex("^[0-9a-f]{64}$")

        /** The answer's build, or null: none on the server, or one that does not hold together. */
        fun parse(answer: JsonObject?): UpdateOffer? {
            val b = answer?.get("build") as? JsonObject ?: return null
            fun long(key: String) = (b[key] as? JsonPrimitive)?.takeIf { !it.isString }?.longOrNull
            val offer = UpdateOffer(
                packageName = b.str("package") ?: return null,
                versionCode = long("version_code") ?: return null,
                versionName = b.str("version_name") ?: return null,
                size = long("size") ?: return null,
                sha256 = b.str("sha256")?.lowercase() ?: return null,
                download = b.str("download") ?: return null,
            )
            return offer.takeIf {
                it.versionCode > 0 && it.size in 1..MAX_BYTES && SHA256.matches(it.sha256) &&
                    UpdatePolicy.downloadUrl("http://x", it.download) != null
            }
        }
    }
}

object UpdatePolicy {
    /** How often the closed app asks (after a poll that reached the server). */
    const val CHECK_EVERY_MS = 6 * 60 * 60_000L

    /** Settings ask again when opened, unless they asked this recently. */
    const val SETTINGS_FRESH_MS = 60_000L

    /** Whether a check is due: never checked, the clock went back, or long enough ago. */
    fun due(now: Long, lastCheck: Long, every: Long = CHECK_EVERY_MS): Boolean =
        lastCheck <= 0 || now < lastCheck || now - lastCheck >= every

    /** An update for this app: its own package, and newer than what is installed. */
    fun isUpdate(offer: UpdateOffer?, packageName: String, installedCode: Long): Boolean =
        offer != null && offer.packageName == packageName && offer.versionCode > installedCode

    /** The notice is shown once per version, never again for one already said. */
    fun shouldNotify(offer: UpdateOffer, notifiedCode: Long): Boolean = offer.versionCode > notifiedCode

    /**
     * The download's address: a path on [base] (the server that answered, with the app's
     * key). Anything else (another host, a scheme, `//host`) is refused: the key goes only
     * to the server it belongs to.
     */
    fun downloadUrl(base: String, path: String): String? {
        if (!path.startsWith("/") || path.startsWith("//") || path.contains('\\') || path.contains("://")) return null
        if (base.isBlank()) return null
        return base.trimEnd('/') + path
    }

    /**
     * The downloaded APK is signed by whoever signed this app. [installed]: this app's
     * current signing certificates (SHA-256, hex); [apk] the APK's; [apkHistory] the APK's
     * certificate lineage when it has one signer (key rotation: an APK signed with a newer
     * key that names the installed one as its past is the same publisher). Anything empty
     * is no match: unknown is never "the same".
     */
    fun sameSigner(installed: Set<String>, apk: Set<String>, apkHistory: List<String> = emptyList()): Boolean {
        if (installed.isEmpty() || apk.isEmpty()) return false
        if (installed == apk) return true
        return installed.size == 1 && apk.size == 1 && installed.single() in apkHistory
    }

    /** What the downloaded APK says it is, checked against the offer and the installed app. */
    fun archiveMatches(offer: UpdateOffer, archivePackage: String?, archiveCode: Long?, packageName: String, installedCode: Long): Boolean =
        archivePackage == packageName && archiveCode != null && archiveCode == offer.versionCode && archiveCode > installedCode

    /** "48 MB": the download's size, for the settings line. */
    fun megabytes(bytes: Long): String = "${maxOf(1L, (bytes + 512 * 1024) / (1024 * 1024))} MB"

    /** Percent downloaded, 0-100. */
    fun percent(done: Long, total: Long): Int = if (total <= 0) 0 else ((done * 100) / total).toInt().coerceIn(0, 100)

    /** What the installer's failure says to a person (PackageInstaller's status). */
    fun failure(status: Int, message: String?): String = when (status) {
        STATUS_FAILURE_ABORTED -> "The update was canceled."
        STATUS_FAILURE_BLOCKED -> "Android blocked the update."
        STATUS_FAILURE_CONFLICT -> "The update conflicts with the app installed now (a different signing key?)."
        STATUS_FAILURE_INCOMPATIBLE -> "This update does not work on this device."
        STATUS_FAILURE_STORAGE -> "Not enough space for the update."
        else -> "The update did not install" + (message?.takeIf { it.isNotBlank() }?.let { ": $it" } ?: ".")
    }

    // PackageInstaller.STATUS_*: the same numbers, here so the tests need no Android.
    const val STATUS_FAILURE_ABORTED = 3
    const val STATUS_FAILURE_BLOCKED = 2
    const val STATUS_FAILURE_CONFLICT = 5
    const val STATUS_FAILURE_INCOMPATIBLE = 7
    const val STATUS_FAILURE_STORAGE = 6
}
