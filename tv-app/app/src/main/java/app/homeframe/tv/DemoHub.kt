package app.homeframe.tv

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import java.time.Instant
import java.time.OffsetDateTime

/**
 * The server's end of the TV's socket, played inside the app for the demo house (Demo.kt):
 * the TV's config, Home Assistant through the hub (`ha_subscribe` → `ha_states`, `ha_call`
 * and `ha_calendar` → `ha_result`, as backend tv/ha_proxy.py answers them), the TV's own
 * changes (`config_patch`) and its one-press buttons (`tv_action`). Everything else the TV
 * sends (hello, heartbeats, events, its app list) the demo has no use for.
 *
 * [deliver] hands a message to the TV as if it came over the socket (HubClient.handle).
 * No Android in here.
 */
class DemoHub(private val house: DemoHouse, private val deliver: (String) -> Unit) {
    private var subscribed: Set<String> = emptySet()

    /** The socket "opened": the TV's config, as the server sends it on connect. */
    fun open() = deliver(house.configMessage().toString())

    /** A message from the TV. */
    fun receive(msg: JsonObject) {
        when (msg.str("type")) {
            "ha_subscribe" -> {
                subscribed = msg["entity_ids"]?.jsonArray?.mapNotNull { it.jsonPrimitive.contentOrNull }?.toSet().orEmpty()
                states(subscribed)
            }
            "ha_call" -> {
                val id = msg["id"]?.jsonPrimitive?.intOrNull ?: return
                val called = house.call(msg.str("domain") ?: "", msg.str("service") ?: "",
                    msg["service_data"] as? JsonObject ?: JsonObject(emptyMap()), msg["target"] as? JsonObject)
                deliver(buildJsonObject {
                    put("type", "ha_result"); put("id", id); put("ok", true)
                    if (msg["return_response"]?.jsonPrimitive?.booleanOrNull == true) called.response?.let { put("response", it) }
                }.toString())
                changed(called.changed)
            }
            "ha_calendar" -> {
                val id = msg["id"]?.jsonPrimitive?.intOrNull ?: return
                val cals = msg["entity_ids"]?.jsonArray?.mapNotNull { it.jsonPrimitive.contentOrNull }.orEmpty()
                val start = instant(msg.str("start")) ?: Instant.EPOCH
                val end = instant(msg.str("end")) ?: start.plusSeconds(2 * 86_400)
                deliver(buildJsonObject {
                    put("type", "ha_result"); put("id", id); put("ok", true); put("events", house.events(cals, start, end))
                }.toString())
            }
            "get_config" -> open()
            "config_patch" -> {
                (msg["patch"] as? JsonObject)?.let { house.patchConfig(it) }
                open()
            }
            "tv_action" -> {
                val action = msg.str("action") ?: ""
                val data = msg["data"] as? JsonObject ?: JsonObject(emptyMap())
                val known = action == "button" && data.str("action") in BUTTONS
                changed(button(action, data))
                deliver(buildJsonObject {
                    put("type", "action_result"); put("action", action); put("ok", known)
                    if (!known) put("error", "The demo house doesn't do this one: in a real home, the server would.")
                }.toString())
            }
        }
    }

    /** The server's built-in buttons that change the house (backend tv/actions.py), the demo's way. */
    private fun button(action: String, data: JsonObject): List<String> {
        if (action != "button") return emptyList()
        val lights = house.ids().filter { it.startsWith("light.") && it.contains(house.room) }
        return when (data.str("action")) {
            "lights_toggle" -> {
                val anyOn = lights.any { house.state(it)?.first == "on" }
                house.call("light", if (anyOn) "turn_off" else "turn_on", JsonObject(emptyMap()),
                    buildJsonObject { put("entity_id", JsonArray(lights.map { JsonPrimitive(it) })) }).changed
            }
            "lock_up" -> house.ids().filter { it.startsWith("lock.") }.flatMap {
                house.call("lock", "lock", JsonObject(emptyMap()), buildJsonObject { put("entity_id", it) }).changed
            }
            else -> emptyList()
        }
    }

    /** The full snapshot for [ids] (subscribe_entities' first event, which replaces the TV's cache). */
    private fun states(ids: Set<String>) = deliver(buildJsonObject {
        put("type", "ha_states"); put("a", house.compressed(ids))
    }.toString())

    /** What a call changed, to a TV that shows it: whole states, which HaClient takes as they are. */
    private fun changed(ids: List<String>) {
        val shown = ids.filter { it in subscribed }
        if (shown.isEmpty()) return
        deliver(buildJsonObject { put("type", "ha_states"); put("a", house.compressed(shown)) }.toString())
    }

    private fun instant(s: String?): Instant? = s?.let { runCatching { OffsetDateTime.parse(it).toInstant() }.getOrNull() }

    private fun JsonObject.str(k: String): String? = (this[k] as? JsonPrimitive)?.contentOrNull

    companion object {
        /** The one-press buttons the demo house carries out. */
        val BUTTONS = setOf("lights_toggle", "lock_up")
    }
}
