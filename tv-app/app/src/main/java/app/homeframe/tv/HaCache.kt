package app.homeframe.tv

import android.content.Context
import kotlinx.coroutines.delay
import kotlinx.serialization.json.*
import java.io.File

/**
 * The last HA states, weather and calendar on disk, so a TV that starts while HA is down still
 * shows the house as it was last seen (marked "HA offline · as of <time>"), not empty cards.
 */
object HaCache {
    val savedAt = kotlinx.coroutines.flow.MutableStateFlow(0L)
    private fun file(ctx: Context) = File(ctx.filesDir, "ha-cache.json")

    fun load(ctx: Context) = runCatching {
        val o = json.parseToJsonElement(file(ctx).readText()).jsonObject
        savedAt.value = o["at"]?.jsonPrimitive?.longOrNull ?: 0L
        Repo.states.value = o["states"]?.jsonObject?.mapValues { (id, v) ->
            val e = v.jsonObject
            EntityState(id, e["s"]?.jsonPrimitive?.content ?: "", e["a"]?.jsonObject?.toPlain() ?: emptyMap())
        } ?: emptyMap()
        Repo.events.value = o["events"]?.jsonArray?.map { it.jsonObject }?.map {
            CalEvent(it["t"]!!.jsonPrimitive.content, it["s"]!!.jsonPrimitive.long, it["d"]!!.jsonPrimitive.boolean, it["c"]?.jsonPrimitive?.content ?: "")
        } ?: emptyList()
        o["weather"]?.jsonObject?.let { w ->
            fun day(d: JsonObject) = ForecastDay(d["c"]?.jsonPrimitive?.content ?: "", d["h"]?.jsonPrimitive?.doubleOrNull,
                d["l"]?.jsonPrimitive?.doubleOrNull, d["p"]?.jsonPrimitive?.intOrNull, d["t"]?.jsonPrimitive?.content ?: "")
            val days = w["days"]?.jsonArray?.map { day(it.jsonObject) }.orEmpty()
            Repo.weather.value = Weather(w["c"]?.jsonPrimitive?.content ?: "", w["temp"]?.jsonPrimitive?.doubleOrNull,
                days.firstOrNull(), days, w["hours"]?.jsonArray?.map { day(it.jsonObject) }.orEmpty())
        }
    }

    private fun save(ctx: Context) = runCatching {
        fun day(d: ForecastDay) = buildJsonObject { put("c", d.condition); put("h", d.high); put("l", d.low); put("p", d.precip); put("t", d.time) }
        val now = System.currentTimeMillis()
        val body = buildJsonObject {
            put("at", now)
            put("states", buildJsonObject {
                Repo.states.value.forEach { (id, e) -> put(id, buildJsonObject { put("s", e.state); put("a", e.attrs.toJson()) }) }
            })
            put("events", JsonArray(Repo.events.value.map { buildJsonObject { put("t", it.title); put("s", it.start); put("d", it.allDay); put("c", it.calendar) } }))
            Repo.weather.value?.let { w -> put("weather", buildJsonObject {
                put("c", w.condition); put("temp", w.temp)
                put("days", JsonArray(w.days.map { day(it) })); put("hours", JsonArray(w.hours.take(12).map { day(it) }))
            }) }
        }
        val f = file(ctx); val tmp = File(f.path + ".tmp")
        tmp.writeText(body.toString()); tmp.renameTo(f)
    }

    /** Save every couple of minutes while HA is connected (the live view is what's cached). */
    suspend fun saveLoop(ctx: Context) {
        while (true) {
            delay(120_000)
            if (Repo.haConnected.value && Repo.states.value.isNotEmpty()) save(ctx)
        }
    }
}
