package app.homeframe.tv

import android.content.Context
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/**
 * Resume anywhere: when the TV is turned on, offer whatever was stopped part-way through
 * (in any room) in the last few hours, as a chip: "Continue Severance? · S2E4 · 23 min left ·
 * in the bedroom". OK plays it here. Each title is offered once per day per TV.
 */
object ResumePrompt {
    private const val WINDOW_S = 4 * 3600

    fun onScreenOn(ctx: Context, scope: CoroutineScope) = scope.launch {
        if (!Repo.bundle.value.config.resume_prompt) return@launch
        delay(8_000)                                       // let the TV settle (and HA's morning screen arrive)
        if (Morning.until > System.currentTimeMillis()) return@launch
        if (MediaControl.playing(ctx) != null) return@launch
        PlexRows.load(force = true)
        val now = System.currentTimeMillis() / 1000.0
        val prefs = ctx.getSharedPreferences("resume", Context.MODE_PRIVATE)
        val day = java.time.LocalDate.now().toString()
        val item = PlexRows.rows.value.continueWatching.firstOrNull { it ->
            val at = (it["viewed_at"] as? Number)?.toDouble() ?: return@firstOrNull false
            val p = (it["progress"] as? Number)?.toDouble() ?: 0.0
            now - at < WINDOW_S && p in .02..0.95 && prefs.getString("offered:${plexKey(it["rating_key"])}", "") != day
        } ?: return@launch
        val machine = Repo.state(Repo.bundle.value.config.entities.plex_new)?.attrs?.get("machine_id") as? String ?: return@launch
        prefs.edit().putString("offered:${plexKey(item["rating_key"])}", day).apply()
        val left = (item["left_min"] as? Number)?.toInt()
        val where = whereItWasOn(expectTitle(item))
        val detail = listOfNotNull(item["episode"] as? String, left?.let { "$it min left" }, where?.let { "in the $it" }).joinToString("  ·  ")
        Alerts.show(ctx, Alert("resume", "resume", "Continue ${item["title"]}?", detail, "",
            System.currentTimeMillis() + 45_000, emptyList(), plex = item + ("machine_id" to machine)))
    }

    /** The room whose TV last reported this title (the server passes each TV's activity on), if another one. */
    private fun whereItWasOn(title: String): String? = whereItWasOn(title, Repo.otherTvs.value.values, Prefs.room)

    fun whereItWasOn(title: String, others: Collection<OtherTv>, here: String): String? {
        if (title.isBlank()) return null
        return others.firstOrNull { it.room.isNotEmpty() && it.room != here && it.title.equals(title, ignoreCase = true) }
            ?.room?.replace('_', ' ')
    }

    fun open(ctx: Context, item: Map<String, Any?>) {
        val machine = item["machine_id"] as? String ?: return
        Apps.openPlex(ctx, machine, plexKey(item["rating_key"]), expectTitle(item))
    }
}
