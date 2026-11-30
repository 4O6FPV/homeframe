package app.homeframe.tv

import android.util.Log
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.util.concurrent.atomic.AtomicLong

/**
 * What this TV asks the server to do in the house (backend tv/actions.py): a one-press
 * button, the music card's join / leave / move, the sleep timer, and the search screen's
 * voice and Plex parts. The server does it over its own Home Assistant connection, from
 * this TV's own entities, or through the house's own script for it when the admin has
 * set one (`config.hooks`).
 *
 * The app used to call Home Assistant scripts by fixed names for all of this
 * (script.homeframe_action, ...), which only a house with the matching YAML had.
 */
object TvActions {
    private const val TAG = "TvActions"
    private val ids = AtomicLong()

    /** The house's hook for each action (backend ha/hooks.py). */
    val HOOKS = mapOf(
        "button" to "tv_action", "music_group" to "tv_music_group", "music_here" to "tv_music_here",
        "sleep" to "tv_sleep", "listen" to "tv_listen", "plex_search" to "tv_plex_search",
        "plex_action" to "tv_plex_action",
    )

    /** Only possible with the house's own script: the server has no built-in for these. */
    private val HOOK_ONLY = setOf("listen", "plex_search", "plex_action")

    /** Whether [action] can do anything on this TV. */
    fun available(cfg: TvConfig, action: String): Boolean =
        action !in HOOK_ONLY || !cfg.hooks[HOOKS[action]].isNullOrBlank()

    /** The socket message (pure, for the tests). */
    fun message(id: String, action: String, data: Map<String, Any?>): JsonObject = buildJsonObject {
        put("type", "tv_action"); put("id", id); put("action", action); put("data", data.toJson())
    }

    /** What the house's script takes, as the old scripts did: the room where they want it. */
    fun hookData(action: String, data: Map<String, Any?>, room: String): Map<String, String> {
        val plain = data.mapValues { (_, v) -> v?.toString() ?: "" }
        return when (action) {
            "button", "sleep", "listen" -> plain + ("room" to room)
            else -> plain
        }
    }

    /**
     * Ask the server. With the server away for the moment, the house's own script (when it
     * has one) is called on Home Assistant directly, as the app always did; with neither,
     * false.
     */
    fun run(action: String, data: Map<String, Any?> = emptyMap()): Boolean {
        val service = HubService.instance
        if (service?.hub?.send(message("a${ids.incrementAndGet()}", action, data)) == true) return true
        val hook = Repo.bundle.value.config.hooks[HOOKS[action]]
        if (hook.isNullOrBlank()) {
            Log.w(TAG, "$action: the server is not connected")
            return false
        }
        service?.ha?.callScript(hook, hookData(action, data, Prefs.room)) ?: return false
        return true
    }

    /** The server's answer: a failure is said on screen, briefly. */
    fun onResult(action: String, ok: Boolean, error: String) {
        if (ok) return
        Log.w(TAG, "$action failed: $error")
        Repo.command(Command("", "show_alert", mapOf("key" to "action-failed", "kind" to "info", "seconds" to 6,
            "title" to "That didn't work", "message" to error)))
    }
}
