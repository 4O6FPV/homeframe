package app.homeframe.tv

import android.util.Log
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.flow.map
import kotlinx.serialization.json.*
import okhttp3.*
import java.time.OffsetDateTime
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicInteger

/**
 * Live Home Assistant: one WebSocket as the non-admin "homeframe" user.
 * Subscribes only to the entities this TV shows (compressed subscribe_entities),
 * listens for homeframe_command events for this room, and calls services for
 * the quick-control tiles. Forecast every 30 min, calendar every 10 min.
 *
 * Two ways to reach HA, chosen per TV in the admin (`ha_transport`): "direct", with the
 * TV's own token, or "proxy", over the hub socket (ha_subscribe / ha_call / ha_calendar;
 * the hub answers ha_states in subscribe_entities' shape and ha_result). In proxy mode a
 * hub gone for a minute falls back to direct until it is back, except on a TV whose profile
 * restricts anything (`ha_direct` false, #113): that one is always through the hub, and has
 * no token of its own ([HaTransport]).
 */
class HaClient(private val scope: CoroutineScope) {
    private val http = OkHttpClient.Builder().pingInterval(25, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS).addInterceptor(DemoNet).build()
    private val rest = OkHttpClient.Builder().callTimeout(20, TimeUnit.SECONDS).addInterceptor(DemoNet).build()
    private var ws: WebSocket? = null
    private val ids = AtomicInteger(1)
    private val pending = ConcurrentHashMap<Int, CompletableDeferred<JsonObject>>()
    private var backoff = 2_000L
    private var subscribedTo: Set<String> = emptySet()

    /** "direct" or "proxy": which way HA is reached right now (reported in the heartbeat). */
    @Volatile var via = ""
        private set
    private val hubUsable = MutableStateFlow(true)

    fun start() {
        scope.launch {
            // a hub that has been gone for a minute is not a way to HA; back as soon as it is
            Repo.hubConnected.collectLatest { up -> if (up) hubUsable.value = true else { delay(60_000); hubUsable.value = false } }
        }
        scope.launch {
            // A Kid or Guest TV erases the Home Assistant token it was given (#113): its calls
            // go through the hub, where its profile is checked. Before the transport is chosen.
            Repo.bundle.map { it.config.ha_direct }.distinctUntilChanged().collect { direct ->
                if (!HaTransport.keepsToken(direct) && Prefs.haToken.isNotEmpty()) {
                    Log.i(TAG, "this TV's profile is restricted: its Home Assistant token is erased")
                    Prefs.haToken = ""
                }
            }
        }
        scope.launch {
            // No Home Assistant address or token of its own (a TV paired by code with a server
            // that did not hand one over, a restricted TV): through the hub, whatever the config
            // says; a restricted TV even with the hub gone (#113).
            combine(Repo.bundle, hubUsable) { b, hub ->
                HaTransport.proxy(b.config.ha_transport, b.config.ha_direct, Prefs.haUrl, Prefs.haToken, hub)
            }
                .distinctUntilChanged()
                .collectLatest { proxy -> if (proxy) proxyLoop() else connectLoop() }
        }
        scope.launch {
            // the room's lights come from sensor.room_lights_map: once it arrives (or changes),
            // subscribe to them too so the Lights menu shows live state
            Repo.states.map { roomLights() }.distinctUntilChanged().collect { lights ->
                if (Repo.haConnected.value && !subscribedTo.containsAll(lights)) resubscribe()
            }
        }
        scope.launch {
            Repo.bundle.collectLatest {
                if (Repo.haConnected.value && entities() != subscribedTo) resubscribe()
            }
        }
        // By the wall clock, checked each minute: delay() stops while the box sleeps, so a
        // 30-minute delay showed last night's hours at the 06:00 morning brief (2026-10-28).
        // A failed fetch is retried next minute instead of ending the loop.
        scope.launch { every(30 * 60_000L) { refreshForecast() } }
        scope.launch {
            // a new language may read the weather in other units (#95): read it again in them
            Repo.bundle.map { it.language }.distinctUntilChanged().drop(1).collect {
                try { refreshForecast() } catch (e: CancellationException) { throw e } catch (e: Exception) { Log.w(TAG, "refresh: ${e.message}") }
            }
        }
        scope.launch { every(10 * 60_000L) { refreshCalendar() } }
    }

    /** What this TV needs: its config's entities plus the house's (config.entities). */
    fun entities(): Set<String> = subscribedEntities(Repo.bundle.value.config, Prefs.room, roomLights())

    /** Provisioning changed the address or token: the direct socket starts over (proxy rides the hub's). */
    fun reconnect() { backoff = 500L; if (via == "direct") ws?.cancel() }

    private fun resubscribe() { if (via == "proxy") proxySubscribe() else ws?.close(1000, "resubscribe") }

    private fun dropPending() {
        pending.values.forEach { it.cancel() }
        pending.clear()
    }

    /** Through the hub: subscribe whenever its socket (re)opens; HA is "up" once the snapshot lands. */
    private suspend fun proxyLoop() {
        via = "proxy"
        Log.i(TAG, "Home Assistant through the hub")
        try {
            Repo.hubConnected.collectLatest { up ->
                if (up) proxySubscribe() else { Repo.haConnected.value = false; dropPending() }
            }
        } finally {
            Repo.haConnected.value = false
            dropPending()
        }
    }

    private fun proxySubscribe() {
        subscribedTo = entities()
        lastCommandId = null
        freshSnapshot = false
        HubService.instance?.hub?.send(buildJsonObject {
            put("type", "ha_subscribe"); put("entity_ids", JsonArray(subscribedTo.map { JsonPrimitive(it) }))
        })
    }

    /** ha_states / ha_result from the hub (proxy mode). */
    fun fromHub(msg: JsonObject) {
        if (via != "proxy") return
        when (msg["type"]?.jsonPrimitive?.content) {
            "ha_states" -> {
                onEvent(msg)
                if (!Repo.haConnected.value) {
                    Log.i(TAG, "connected through the hub")
                    Repo.haConnected.value = true
                    scope.launch { refreshNow() }
                }
            }
            "ha_result" -> pending.remove(msg["id"]?.jsonPrimitive?.intOrNull)?.complete(msg)
        }
    }

    private suspend fun connectLoop() {
        via = "direct"
        Log.i(TAG, "Home Assistant direct")
        backoff = 2_000L
        try { directLoop() } finally {
            ws?.close(1000, "transport")
            ws = null
            Repo.haConnected.value = false
            dropPending()
        }
    }

    private suspend fun directLoop() {
        while (scope.isActive) {
            val done = CompletableDeferred<Unit>()
            val url = Prefs.haUrl.replaceFirst("http", "ws") + "/api/websocket"
            // No address (or a broken one) is no reason to crash the home screen: wait for one.
            // OkHttp throws on a URL without a scheme (a paired TV with no ha_url, 2026-12-01).
            val request = runCatching { Request.Builder().url(url).build() }.getOrNull()
            if (request == null) { delay(30_000); continue }
            ws = http.newWebSocket(request, object : WebSocketListener() {
                override fun onMessage(webSocket: WebSocket, text: String) = handle(webSocket, text)
                override fun onClosing(webSocket: WebSocket, code: Int, reason: String) { webSocket.close(1000, null) }
                override fun onClosed(webSocket: WebSocket, code: Int, reason: String) { done.complete(Unit) }
                override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                    Log.w(TAG, "HA connection: ${t.message}")
                    done.complete(Unit)
                }
            })
            done.await()
            Repo.haConnected.value = false
            dropPending()
            delay(Reconnect.jittered(backoff))
            backoff = Reconnect.next(backoff)
        }
    }

    private fun handle(socket: WebSocket, text: String) {
        if (socket !== ws) return       // a socket being closed by a switch to the hub
        val msg = runCatching { json.parseToJsonElement(text).jsonObject }.getOrNull() ?: return
        when (msg["type"]?.jsonPrimitive?.content) {
            "auth_required" -> socket.send(buildJsonObject { put("type", "auth"); put("access_token", Prefs.haToken) }.toString())
            "auth_ok" -> {
                Log.i(TAG, "connected direct")
                Repo.haConnected.value = true
                backoff = 2_000L
                subscribe(socket)
                scope.launch { refreshNow() }
            }
            "auth_invalid" -> { Log.w(TAG, "HA rejected the token"); socket.close(1000, "auth") }
            "result" -> pending.remove(msg["id"]?.jsonPrimitive?.int)?.complete(msg)
            "event" -> onEvent(msg["event"]?.jsonObject ?: return)
        }
    }

    private var entitiesSubId = 0
    private var commandSubId = 0

    private fun subscribe(socket: WebSocket) {
        subscribedTo = entities()
        // (states are replaced as subscribe_entities sends its first full snapshot; keep the
        // cached ones on screen until then)
        entitiesSubId = ids.getAndIncrement()
        socket.send(buildJsonObject {
            put("id", entitiesSubId); put("type", "subscribe_entities")
            put("entity_ids", JsonArray(subscribedTo.map { JsonPrimitive(it) }))
        }.toString())
        // Commands from HA come from the server (its homeframe_command events and the
        // integration's services). A house may also mirror them into a sensor of its own
        // (entities.command_sensor, empty by default) for when the server is away.
        lastCommandId = null
        freshSnapshot = false
    }

    private var lastCommandId: String? = null
    private var freshSnapshot = false

    /** A new homeframe_command (sensor state = its id) for this room, sent in the last minute: run it. */
    private fun checkCommand(s: EntityState?) {
        s ?: return
        val first = lastCommandId == null
        if (s.state == lastCommandId) return
        lastCommandId = s.state
        val at = (s.attrs["at"] as? Number)?.toDouble() ?: (s.attrs["at"] as? String)?.toDoubleOrNull() ?: 0.0
        if (first && System.currentTimeMillis() / 1000.0 - at > 60) return     // old news on (re)connect
        if (System.currentTimeMillis() / 1000.0 - at > 120) return
        val room = s.attrs["room"] as? String ?: "all"
        if (room != "all" && room != Prefs.room && room != Repo.bundle.value.tv.id) return
        @Suppress("UNCHECKED_CAST")
        val data = (s.attrs["data"] as? Map<String, Any?>) ?: emptyMap()
        Repo.command(Command(s.state, s.attrs["action"] as? String ?: "", data))
    }

    private fun onEvent(ev: JsonObject) {
        // homeframe_command: {room: office|all, action, ...}
        ev["data"]?.jsonObject?.let { data ->
            if (ev["event_type"]?.jsonPrimitive?.content == "homeframe_command") {
                val room = data["room"]?.jsonPrimitive?.content ?: "all"
                if (room == "all" || room == Prefs.room || room == Repo.bundle.value.tv.id) {
                    val plain = data.toPlain()
                    Repo.command(Command((plain["id"] as? String) ?: "", (plain["action"] as? String) ?: "",
                        ((plain["data"] as? Map<*, *>)?.mapKeys { it.key.toString() }) ?: plain))
                }
                return
            }
        }
        // subscribe_entities compressed format: a = added (full), c = changed (diff), r = removed
        val current = Repo.states.value.toMutableMap()
        if (ev["a"] != null && !freshSnapshot) { current.clear(); freshSnapshot = true }   // first live snapshot replaces the cache
        ev["a"]?.jsonObject?.forEach { (id, s) ->
            val o = s.jsonObject
            current[id] = EntityState(id, o["s"]?.jsonPrimitive?.content ?: "", o["a"]?.jsonObject?.toPlain() ?: emptyMap(),
                o["lc"]?.jsonPrimitive?.doubleOrNull ?: 0.0)
        }
        ev["c"]?.jsonObject?.forEach { (id, diff) ->
            val old = current[id] ?: return@forEach
            val plus = diff.jsonObject["+"]?.jsonObject
            val minus = diff.jsonObject["-"]?.jsonObject?.get("a")?.jsonArray?.map { it.jsonPrimitive.content }.orEmpty()
            val attrs = old.attrs.toMutableMap()
            plus?.get("a")?.jsonObject?.toPlain()?.let { attrs.putAll(it) }
            minus.forEach { attrs.remove(it) }
            current[id] = EntityState(id, plus?.get("s")?.jsonPrimitive?.content ?: old.state, attrs,
                plus?.get("lc")?.jsonPrimitive?.doubleOrNull ?: old.changed)
        }
        ev["r"]?.jsonArray?.forEach { current.remove(it.jsonPrimitive.content) }
        Repo.states.value = current
        checkCommand(current[Repo.bundle.value.config.entities.commandSensor])
    }

    private suspend fun request(body: JsonObject): JsonObject? {
        if (via == "proxy") return proxyRequest(body)
        val socket = ws ?: return null
        if (!Repo.haConnected.value) return null
        val id = ids.getAndIncrement()
        val d = CompletableDeferred<JsonObject>()
        pending[id] = d
        socket.send(JsonObject(body + ("id" to JsonPrimitive(id))).toString())
        return withTimeoutOrNull(20_000) { d.await() }
    }

    /**
     * A call_service request over the hub, answered in HA's own result shape
     * ({success, result: {response}}) so callers don't care which way it went.
     */
    private suspend fun proxyRequest(body: JsonObject): JsonObject? {
        if (!Repo.haConnected.value) return null
        val id = ids.getAndIncrement()
        val d = CompletableDeferred<JsonObject>()
        pending[id] = d
        val sent = HubService.instance?.hub?.send(buildJsonObject {
            put("type", "ha_call"); put("id", id)
            body["domain"]?.let { put("domain", it) }
            body["service"]?.let { put("service", it) }
            body["service_data"]?.let { put("service_data", it) }
            body["target"]?.let { put("target", it) }
            body["return_response"]?.let { put("return_response", it) }
        }) == true
        if (!sent) { pending.remove(id); return null }
        val r = withTimeoutOrNull(20_000) { d.await() } ?: run { pending.remove(id); return null }
        val ok = r["ok"]?.jsonPrimitive?.booleanOrNull == true
        if (!ok) Log.w(TAG, "hub refused ${body["domain"]}.${body["service"]}: ${r["error"]}")
        // refused by the server's check (a Kid or Guest TV's profile, #113): said on screen, as
        // a refused one-press button is (TvActions.onResult)
        HaTransport.refusal(r)?.let { words ->
            Repo.command(Command("", "show_alert", mapOf("key" to "call-refused", "kind" to "info", "seconds" to 6,
                "title" to "That didn't work", "message" to words)))
        }
        return buildJsonObject {
            put("success", ok)
            put("result", buildJsonObject { r["response"]?.let { put("response", it) } })
        }
    }

    /** Quick-control tile: toggle lights/switches/fans, open/close covers, run scenes/scripts. */
    /** Any service call, "domain.service" with data (chip buttons, music, thermostat). */
    fun callService(service: String, data: Map<String, Any?>) {
        val (domain, svc) = service.split('.', limit = 2).let { it[0] to it.getOrElse(1) { "" } }
        scope.launch {
            request(buildJsonObject {
                put("type", "call_service"); put("domain", domain); put("service", svc)
                put("service_data", data.toJson())
            })
        }
    }

    /** A service call that returns data (Music Assistant search / library). */
    suspend fun serviceResponse(service: String, data: Map<String, Any?>): JsonObject? {
        val (domain, svc) = service.split('.', limit = 2).let { it[0] to it.getOrElse(1) { "" } }
        val r = request(buildJsonObject {
            put("type", "call_service"); put("domain", domain); put("service", svc)
            put("service_data", data.toJson()); put("return_response", true)
        }) ?: return null
        return r["result"]?.jsonObject?.get("response")?.jsonObject
    }

    /** Run one of the house's scripts (its hook, by entity id), when the server can't. */
    fun callScript(script: String, data: Map<String, String>) {
        scope.launch {
            request(buildJsonObject {
                put("type", "call_service"); put("domain", "script"); put("service", script.removePrefix("script."))
                put("service_data", buildJsonObject { data.forEach { (k, v) -> put(k, v) } })
            })
        }
    }

    fun press(entityId: String) {
        // a Kid or Guest TV (#66): what its profile may never switch is status only
        if (!Repo.bundle.value.access.maySwitch(entityId)) return
        val domain = entityId.substringBefore('.')
        val state = Repo.state(entityId)?.state
        val (svcDomain, service) = when (domain) {
            "scene", "script" -> domain to "turn_on"
            "cover" -> "cover" to (if (state == "open" || state == "opening") "close_cover" else "open_cover")
            "lock" -> "lock" to "lock"                        // never unlock from a TV
            "media_player" -> "media_player" to "media_play_pause"
            else -> "homeassistant" to "toggle"
        }
        if (domain == "cover" && entityId.contains("garage") && service == "open_cover") return   // close only
        scope.launch {
            request(buildJsonObject {
                put("type", "call_service"); put("domain", svcDomain); put("service", service)
                put("target", buildJsonObject { put("entity_id", entityId) })
            })
        }
    }

    private suspend fun forecast(entity: String, type: String): List<ForecastDay> {
        val r = request(buildJsonObject {
            put("type", "call_service"); put("domain", "weather"); put("service", "get_forecasts")
            put("target", buildJsonObject { put("entity_id", entity) })
            put("service_data", buildJsonObject { put("type", type) })
            put("return_response", true)
        }) ?: return emptyList()
        val list = r["result"]?.jsonObject?.get("response")?.jsonObject?.get(entity)?.jsonObject?.get("forecast")?.jsonArray
            ?: return emptyList()
        return list.map { it.jsonObject }.map {
            ForecastDay(it["condition"]?.jsonPrimitive?.content ?: "", it["temperature"]?.jsonPrimitive?.doubleOrNull,
                it["templow"]?.jsonPrimitive?.doubleOrNull, it["precipitation_probability"]?.jsonPrimitive?.intOrNull,
                it["datetime"]?.jsonPrimitive?.content ?: "")
        }
    }

    /**
     * On (re)connect. A failure here waits for the minute loops: refreshForecast throws when
     * nothing came back, and thrown from a bare launch that took the app down (2026-10-28).
     */
    private suspend fun refreshNow() {
        for (step in listOf(::refreshForecast, ::refreshCalendar)) {
            try { step() } catch (e: CancellationException) { throw e } catch (e: Exception) { Log.w(TAG, "refresh: ${e.message}") }
        }
    }

    private suspend fun every(periodMs: Long, block: suspend () -> Unit) {
        var last = 0L
        while (scope.isActive) {
            if (System.currentTimeMillis() - last >= periodMs && runCatching { block() }.isSuccess) last = System.currentTimeMillis()
            delay(60_000L)
        }
    }

    private suspend fun refreshForecast() {
        val entity = Repo.bundle.value.config.weather_entity
        val days = forecast(entity, "daily")
        check(days.isNotEmpty()) { "no forecast (HA not connected yet?)" }     // keep the last one; retried next minute
        val hours = runCatching { forecast(entity, "hourly") }.getOrDefault(emptyList())
        val now = Repo.state(entity)
        fun num(k: String) = (now?.attrs?.get(k) as? Number)?.toDouble()
        val read = Weather(
            condition = now?.state ?: days.firstOrNull()?.condition ?: "",
            temp = num("temperature"), today = days.firstOrNull(), days = days.take(7), hours = hours.take(24),
            feelsLike = num("apparent_temperature"), humidity = num("humidity"), wind = num("wind_speed"),
            windUnit = now?.attrs?.get("wind_speed_unit") as? String ?: "")
        // Homeframe's own weather in this TV's language's units, where the house left them to it (#95)
        Repo.weather.value = WeatherUnits.forScreen(read, now?.attrs, Fmt.units().weather)
    }

    private suspend fun refreshCalendar() = withContext(Dispatchers.IO) {
        val cals = Repo.bundle.value.config.calendars
        val start = OffsetDateTime.now()
        val end = start.plusDays(2).withHour(0).withMinute(0)
        val fmt = DateTimeFormatter.ISO_OFFSET_DATE_TIME
        if (via == "proxy") {
            if (cals.isEmpty()) { Repo.events.value = emptyList(); return@withContext }
            proxyEvents(cals, start.format(fmt), end.format(fmt))?.let { Repo.events.value = it.sortedBy { e -> e.start }.take(12) }
            return@withContext
        }
        if (cals.isEmpty() || Prefs.haUrl.isEmpty()) { Repo.events.value = emptyList(); return@withContext }
        // Only when HA actually answered: a failed fetch keeps what's on screen (or cached).
        // more calendars now (sports, travel, birthdays) and some events are hidden: keep a few more
        directEvents(cals, start.format(fmt), end.format(fmt))?.let { Repo.events.value = it.sortedBy { e -> e.start }.take(12) }
    }

    /**
     * The calendar page's events (#241): the TV's calendars from [start] to [end], the same
     * way the two-day summary reads them (its own token, or through the hub). Null: not read
     * (Home Assistant away), so the page says so rather than "nothing on".
     */
    suspend fun calendarRange(start: OffsetDateTime, end: OffsetDateTime): List<CalEvent>? = withContext(Dispatchers.IO) {
        val cals = Repo.bundle.value.config.calendars
        if (cals.isEmpty()) return@withContext emptyList()
        val fmt = DateTimeFormatter.ISO_OFFSET_DATE_TIME
        if (via == "proxy") proxyEvents(cals, start.format(fmt), end.format(fmt))
        else if (Prefs.haUrl.isEmpty()) null
        else directEvents(cals, start.format(fmt), end.format(fmt))
    }

    /** Home Assistant's REST calendar API with the TV's own token; null when no calendar answered. */
    private fun directEvents(cals: List<String>, start: String, end: String): List<CalEvent>? {
        val out = mutableListOf<CalEvent>()
        var answered = 0
        for (cal in cals) {
            val url = "${Prefs.haUrl}/api/calendars/$cal?start=${start.replace("+", "%2B")}&end=${end.replace("+", "%2B")}"
            val resp = runCatching {
                rest.newCall(Request.Builder().url(url).header("Authorization", "Bearer ${Prefs.haToken}").build()).execute()
            }.getOrNull() ?: continue
            resp.use { r ->
                if (!r.isSuccessful) return@use
                answered++
                val arr = runCatching { json.parseToJsonElement(r.body!!.string()).jsonArray }.getOrNull() ?: return@use
                for (e in arr) {
                    val o = e.jsonObject
                    val s = o["start"]?.jsonObject ?: continue
                    val dt = s["dateTime"]?.jsonPrimitive?.contentOrNull
                    val d = s["date"]?.jsonPrimitive?.contentOrNull
                    val epoch = when {
                        dt != null -> ZonedDateTime.parse(dt).toInstant().toEpochMilli()
                        d != null -> java.time.LocalDate.parse(d).atStartOfDay(java.time.ZoneId.systemDefault()).toInstant().toEpochMilli()
                        else -> continue
                    }
                    val e = o["end"] as? JsonObject
                    val endEpoch = runCatching {
                        e?.get("dateTime")?.jsonPrimitive?.contentOrNull?.let { ZonedDateTime.parse(it).toInstant().toEpochMilli() }
                            ?: e?.get("date")?.jsonPrimitive?.contentOrNull?.let { java.time.LocalDate.parse(it).atStartOfDay(java.time.ZoneId.systemDefault()).toInstant().toEpochMilli() }
                    }.getOrNull() ?: 0L
                    out += CalEvent(o["summary"]?.jsonPrimitive?.contentOrNull ?: "", epoch, dt == null,
                        cal.substringAfter('.'), endEpoch)
                }
            }
        }
        return if (answered > 0) out else null
    }

    /** calendar.get_events through the hub: start/end come as plain strings (a date for all-day).
     *  Null: no answer (the hub away, or Home Assistant behind it). */
    private suspend fun proxyEvents(cals: List<String>, start: String, end: String): List<CalEvent>? {
        if (!Repo.haConnected.value) return null
        val id = ids.getAndIncrement()
        val d = CompletableDeferred<JsonObject>()
        pending[id] = d
        val sent = HubService.instance?.hub?.send(buildJsonObject {
            put("type", "ha_calendar"); put("id", id); put("start", start); put("end", end)
            put("entity_ids", JsonArray(cals.map { JsonPrimitive(it) }))
        }) == true
        if (!sent) { pending.remove(id); return null }
        val r = withTimeoutOrNull(20_000) { d.await() } ?: run { pending.remove(id); return null }
        if (r["ok"]?.jsonPrimitive?.booleanOrNull != true) return null     // keep what's on screen
        return r["events"]?.jsonArray.orEmpty().mapNotNull { e ->
            val o = e.jsonObject
            val s = o["start"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null
            val allDay = s.length <= 10
            val epoch = CalendarTimes.epoch(s) ?: return@mapNotNull null
            CalEvent(o["summary"]?.jsonPrimitive?.contentOrNull ?: "", epoch, allDay,
                (o["entity_id"]?.jsonPrimitive?.contentOrNull ?: "").substringAfter('.'),
                (o["end"] as? JsonPrimitive)?.contentOrNull?.let(CalendarTimes::epoch) ?: 0L)
        }
    }

    companion object { const val TAG = "HaClient" }
}

@Suppress("UNCHECKED_CAST")
fun Any?.toJson(): JsonElement = when (this) {
    null -> JsonNull
    is JsonElement -> this
    is Map<*, *> -> JsonObject((this as Map<String, Any?>).mapValues { it.value.toJson() })
    is List<*> -> JsonArray(this.map { it.toJson() })
    is Number -> JsonPrimitive(this)
    is Boolean -> JsonPrimitive(this)
    else -> JsonPrimitive(this.toString())
}

/**
 * Everything a TV subscribes to: what its config shows, the house's entities by role (only
 * the roles set: an unset role is a hidden line, never a guessed id), and Homeframe's own.
 */
fun subscribedEntities(c: TvConfig, room: String, lights: List<String> = emptyList()): Set<String> {
    val e = c.entities
    val out = mutableSetOf(c.weather_entity, "sun.sun", c.sleep_entity)
    out += c.sensor_chips + c.quick_controls + c.calendars
    out += e.ids()
    if (!c.watchlist_card) out -= e.plex_watchlist
    if (c.climate_entity.isNotEmpty()) out += c.climate_entity
    out += lights
    out += c.music_players
    if (c.music_player.isNotEmpty()) out += c.music_player
    return out.filterTo(mutableSetOf()) { it.isNotBlank() }
}

/** This TV room's lights, from HA's room-lights map sensor (entities.room_lights_map; main light first). */
@Suppress("UNCHECKED_CAST")
fun roomLights(room: String = Prefs.room): List<String> {
    // a Kid or Guest TV (#66): only the lights its profile may switch
    val access = Repo.bundle.value.access
    return roomLightsAll(room).filter(access::maySwitch)
}

@Suppress("UNCHECKED_CAST")
private fun roomLightsAll(room: String): List<String> {
    val cfg = Repo.bundle.value.config
    cfg.room_lights.takeIf { it.isNotEmpty() }?.let { return it }
    val map = cfg.entities.room_lights_map.ifBlank { return emptyList() }
    val rooms = Repo.states.value[map]?.attrs?.get("rooms") as? Map<String, Any?> ?: return emptyList()
    val r = rooms[room] as? Map<String, Any?> ?: return emptyList()
    val main = r["main"] as? String
    val all = (r["all"] as? List<*>)?.mapNotNull { it as? String }.orEmpty()
    return (listOfNotNull(main) + all).distinct()
}
