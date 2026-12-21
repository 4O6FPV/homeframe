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
class DemoHub(private val house: DemoHouse, private val guest: Boolean = false, private val deliver: (String) -> Unit) {
    private var subscribed: Set<String> = emptySet()
    private val lists = DemoLists()

    /** The socket "opened": the TV's config, as the server sends it on connect. */
    fun open() = deliver(config().toString())

    /** The TV's config; as a Guest TV (ADB `demo_guest`), with a Guest's access: no lists (#241). */
    fun config(): JsonObject {
        val msg = house.configMessage()
        if (!guest) return msg
        return JsonObject(msg + ("access" to buildJsonObject {
            put("profile", "guest"); put("doors", "status"); put("ask", "not_here"); put("music", "queue"); put("lists", false)
            put("granted", grants())
        }))
    }

    /** When the demo began: its grants end at a fixed time after it, however often the TV reconnects. */
    private val began = System.currentTimeMillis()

    /** A Guest TV's temporary grants (#150), as backend tv/access.py `granted` sends them: the TV
     *  and music for 45 minutes (a count of minutes) and a lamp for three hours (an end time). */
    private fun grants(): JsonArray = JsonArray(listOf(
        grant("demo-media", "media", emptyMap(), began + 45 * 60_000L),
        grant("demo-lamp", "things", mapOf("light.reading_lamp" to "Reading lamp"), began + 3 * 3_600_000L),
    ))

    private fun grant(id: String, capability: String, things: Map<String, String>, untilMs: Long) = buildJsonObject {
        put("id", id); put("capability", capability)
        put("entities", JsonArray(things.keys.map { JsonPrimitive(it) }))
        put("names", JsonObject(things.mapValues { JsonPrimitive(it.value) }))
        put("rooms", JsonArray(emptyList()))
        put("until", Instant.ofEpochMilli(untilMs).toString()); put("until_ms", untilMs)
    }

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
            // the lists page (#241): the demo house's own lists, as backend tv/ha_proxy.py sends them
            "tv_lists" -> {
                val id = msg["id"]?.jsonPrimitive?.intOrNull ?: return
                // a Guest TV is sent no lists, as the server sends it none (tv/ha_proxy.py)
                deliver(buildJsonObject { put("type", "tv_answer"); put("id", id); put("ok", true); put("lists", if (guest) JsonArray(emptyList()) else lists.json()) }.toString())
            }
            "tv_list_check" -> {
                val id = msg["id"]?.jsonPrimitive?.intOrNull ?: return
                val ok = !guest && lists.tick(msg.str("list") ?: "", msg.str("uid") ?: "", msg["done"]?.jsonPrimitive?.booleanOrNull != false)
                deliver(buildJsonObject { put("type", "tv_answer"); put("id", id); put("ok", ok) }.toString())
            }
            "tv_list_update" -> {
                val id = msg["id"]?.jsonPrimitive?.intOrNull ?: return
                val ok = !guest && lists.update(msg.str("list") ?: "", msg.str("uid") ?: "", msg)
                deliver(buildJsonObject { put("type", "tv_answer"); put("id", id); put("ok", ok) }.toString())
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

/** The demo house's lists (#241): a shopping list and a to-do list, ticked off in memory. The
 *  to-do list is Homeframe's own, so its tasks take a due date, a priority and a parent (#239). */
class DemoLists {
    private data class Item(val uid: String, val summary: String, var done: Boolean = false,
                            var due: String = "", var priority: String = "", var parent: String = "")
    private val lists = linkedMapOf(
        "todo.shopping_list" to ("Shopping" to mutableListOf(Item("s1", "Milk"), Item("s2", "Eggs"),
            Item("s3", "Coffee beans"), Item("s4", "Basil"), Item("s5", "Lemons", true))),
        "todo.chores" to ("Chores" to mutableListOf(Item("c1", "Water the plants"), Item("c2", "Take out recycling"))),
    )

    @Synchronized fun json(): JsonArray = JsonArray(lists.map { (id, l) ->
        buildJsonObject {
            put("id", id); put("name", l.first); put("may_check", true); put("read", true)
            if (id == CHORES) put("fields", buildJsonObject {
                put("due", true); put("due_time", true); put("parent", true)
                put("priorities", JsonArray(TaskDetails.PRIORITIES.map { JsonPrimitive(it) }))
            })
            put("items", JsonArray(l.second.map {
                buildJsonObject {
                    put("uid", it.uid); put("summary", it.summary); put("done", it.done)
                    if (it.due.isNotEmpty()) put("due", it.due)
                    if (it.priority.isNotEmpty()) put("priority", it.priority)
                    if (it.parent.isNotEmpty()) put("parent", it.parent)
                }
            }))
        }
    })

    /** A task's details, as backend tv/ha_proxy.py `list_update` takes them. */
    @Synchronized fun update(list: String, uid: String, msg: JsonObject): Boolean {
        if (list != CHORES) return false
        val item = lists[list]?.second?.firstOrNull { it.uid == uid } ?: return false
        fun value(k: String) = (msg[k] as? JsonPrimitive)?.takeIf { it.isString }?.content
        if ("due_date" in msg) item.due = value("due_date").orEmpty()
        if ("due_datetime" in msg) item.due = value("due_datetime").orEmpty()
        if ("priority" in msg) item.priority = value("priority").orEmpty()
        if ("parent" in msg) item.parent = value("parent").orEmpty()
        return true
    }

    private companion object { const val CHORES = "todo.chores" }

    @Synchronized fun tick(list: String, uid: String, done: Boolean): Boolean {
        val item = lists[list]?.second?.firstOrNull { it.uid == uid } ?: return false
        item.done = done
        return true
    }
}
