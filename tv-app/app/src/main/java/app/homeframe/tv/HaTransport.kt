package app.homeframe.tv

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive

/**
 * Which way this TV reaches Home Assistant, and what it says when the server refuses a call
 * (#113). Pure, for the tests; [HaClient] acts on it.
 *
 * A TV whose profile restricts anything (Kid, Guest, Simple) is sent `ha_direct` false: the
 * server checks its profile only on the calls that come through it, so such a TV always goes
 * through the hub, even with the hub gone (no Home Assistant then, rather than an unchecked
 * one), and erases any Home Assistant token it holds.
 */
object HaTransport {
    /** Through the hub (true) or direct with the TV's own token (false). */
    fun proxy(transport: String, directAllowed: Boolean, haUrl: String, haToken: String, hubUsable: Boolean): Boolean {
        if (!directAllowed) return true
        // no address or no token of its own: there is no direct way, whatever the config says
        val wantsHub = transport == "proxy" || haUrl.isEmpty() || haToken.isEmpty()
        return wantsHub && hubUsable
    }

    /** Whether the stored Home Assistant token is kept: a restricted TV erases its own. */
    fun keepsToken(directAllowed: Boolean): Boolean = directAllowed

    /**
     * The words to show for the hub's answer to a call (ha_result), or null: only a refusal by the
     * server's check (it carries a `code`: "not_permitted" with the profile's words, "Ask an
     * adult"), not Home Assistant being slow or away.
     */
    fun refusal(result: JsonObject): String? {
        if (result["ok"]?.jsonPrimitive?.booleanOrNull == true) return null
        if (result["code"]?.jsonPrimitive?.contentOrNull.isNullOrBlank()) return null
        return result["error"]?.jsonPrimitive?.contentOrNull?.takeIf { it.isNotBlank() } ?: "Not available on this screen"
    }
}
