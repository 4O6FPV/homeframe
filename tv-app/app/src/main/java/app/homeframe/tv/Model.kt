package app.homeframe.tv

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.time.ZoneId

val json = Json { ignoreUnknownKeys = true; isLenient = true; coerceInputValues = true; explicitNulls = false }

/** The bundle; a theme (`world`) the app cannot read is dropped, never the TV's whole config with it. */
fun decodeBundle(raw: String): Bundle? = runCatching { json.decodeFromString<Bundle>(raw) }.getOrNull()
    ?: runCatching {
        val o = json.parseToJsonElement(raw) as kotlinx.serialization.json.JsonObject
        json.decodeFromJsonElement(Bundle.serializer(), kotlinx.serialization.json.JsonObject(o - "world"))
    }.getOrNull()

@Serializable data class Favorite(val `package`: String, val icon: String = "glyph")
/** [evening_albums]: photos for after sunset (empty = the same ones); [evening_dim]: darken the photo a little after sunset. */
@Serializable data class Rotation(val albums: List<String> = listOf("bundled"), val rotate_minutes: Int = 30,
                                  val evening_albums: List<String> = emptyList(), val evening_dim: Boolean = true)
@Serializable data class Screensaver(
    val albums: List<String> = listOf("bundled"), val interval_seconds: Int = 20, val effect: String = "crossfade_pan",
    val timeout_minutes: Int = 10, val show_weather: Boolean = true, val show_next_event: Boolean = true,
    val memories: Boolean = false,
)
/**
 * The photo rules a TV's slideshow follows (#240): [no_repeats] (no picture again until each has had its turn),
 * [ordered] (the list's order is the server's: start at the top), [whole] (the kids' drawings, shown uncropped).
 */
@Serializable data class SaverShow(val no_repeats: Boolean = false, val ordered: Boolean = false, val whole: List<String> = emptyList())
/** Bedtime: after [after] the home screen dims; [warm] also shifts it amber (wind-down). */
@Serializable data class Bedtime(val enabled: Boolean = false, val after: String = "22:00", val until: String = "06:00", val warm: Boolean = true)

@Serializable
data class TvConfig(
    val layout: String = "frame",
    val theme: String = "night",
    val accent: String = "#FFFFFF",
    /** The house's weather, as the hub found or the editor chose it; empty: no weather. */
    val weather_entity: String = "",
    val calendars: List<String> = emptyList(),
    val favorites: List<Favorite> = emptyList(),
    val hidden_apps: List<String> = emptyList(),
    val info_panel: List<String> = emptyList(),
    val sensor_chips: List<String> = emptyList(),
    val quick_controls: List<String> = emptyList(),
    /** The cameras this TV shows, in order: its favorites first, then Frigate's (the hub works it out). */
    val cameras: List<String> = emptyList(),
    /** Favourited on this TV (hold OK on a camera tile), in the order they were. */
    val camera_favorites: List<String> = emptyList(),
    /** Where Frigate's streams and snapshots are, from the hub's Frigate connection; empty: none (CameraUrls). */
    val camera_stream_base: String = "",
    val camera_snapshot_base: String = "",
    /** Why there is no camera connection ("Cameras need Frigate: ..."), from the hub; empty: no reason given. */
    val camera_message: String = "",
    /** The same reason as a key, worded here in the TV's language ("no_frigate"); empty: none (#240). */
    val camera_message_key: String = "",
    val wallpaper: Rotation = Rotation(),
    val screensaver: Screensaver = Screensaver(),
    val bedtime: Bedtime = Bedtime(),
    val guest_hide_personal: Boolean = true,
    val watchlist_card: Boolean = false,
    val new_in_plex: Boolean = true,
    /** A "Coming soon" tab in the Plex row: what was requested in Overseerr/Seerr and isn't in Plex yet. */
    val coming_soon: Boolean = false,
    val color_keys: Map<String, String> = emptyMap(),
    val notes: Boolean = true,
    /** The morning brief's rotating notes ("{pets}" names the pets); empty = the app's own (Morning.NOTES). */
    val morning_notes: List<String> = emptyList(),
    /** The night board's rotating notes, the same way; empty = the app's own (Night.NOTES). */
    val night_notes: List<String> = emptyList(),
    /** One-press buttons on the home screen: [{label, action, icon}]; the server runs them (TvActions). */
    val quick_actions: List<QuickAction> = emptyList(),
    val climate_entity: String = "",
    /** The Lights button's lights; empty = from the entities.room_lights_map role, if the house has one. */
    val room_lights: List<String> = emptyList(),
    /** Calendar events whose title contains any of these (any case) aren't shown on the TV. */
    val calendar_hide: List<String> = emptyList(),
    /** Whose calendar, shown after an Up Next event ("· Alex"); shared calendars aren't listed. */
    val calendar_names: Map<String, String> = emptyMap(),
    /** Color + icon per calendar, so events read at a glance (sports green ⚽, birthdays 🎂, ...). */
    val calendar_styles: Map<String, CalStyle> = emptyMap(),
    /** Remote buttons (KEYCODE_ names) that open the sleep-timer menu over any app. */
    val sleep_keys: List<String> = emptyList(),
    /** This room's Music Assistant player ("bring the music here"); empty if none. */
    val music_player: String = "",
    /**
     * Where this TV's remote volume keys go outside music mode, when the box itself can't
     * reach the TV's volume (a Shield passing Dolby through refuses its own volume and sends
     * nothing over HDMI-CEC): a remote hub's IR, as Home Assistant's remote.send_command.
     * Empty: the keys are left to the box, as before.
     */
    val tv_volume: TvVolume = TvVolume(),
    /**
     * In music mode, what this remote's ⏩ / ⏪ (MEDIA_FAST_FORWARD / REWIND) do: "volume" =
     * the whole home's level (the office Harmony's CH± send them), "track" = next / previous
     * (the bedroom Harmony's and the Sofabaton's ⏩ / ⏪ send them). CHANNEL / PAGE keys are
     * always the whole home's level, NEXT / PREVIOUS always a track skip.
     */
    val music_ff_rew: String = "volume",
    /** Music Assistant's config entry in HA (search / library on the TV); the hub finds it. */
    val ma_entry: String = "",
    /** The music card's speakers (the hub sends Music Assistant's players unless the TV has its own). */
    val music_players: List<String> = emptyList(),
    /** The room has a voice assistant: the search screen offers "Ask the speaker". */
    val voice_search: Boolean = false,
    /** Goodnight from this room happens at once (the house's script), so the button asks first. */
    val goodnight_now: Boolean = false,
    /** The house's sleep entity (awake / drowsy / asleep), for the bedtime dim; empty: the clock. */
    val sleep_entity: String = "",
    /** The sleep entity's words for asleep and drowsy (Design → Look → Night). */
    val asleep_states: List<String> = listOf("asleep"),
    val drowsy_states: List<String> = listOf("drowsy"),
    /** The household's camera names (Frigate camera -> "Front door"). */
    val camera_names: Map<String, String> = emptyMap(),
    /** Opening a camera chip while something plays: "pip" = camera big over the show, "pause" = pause it and go full screen. */
    val camera_alert_mode: String = "pip",
    /** How this TV reaches Home Assistant: "direct" (its own token) or "proxy" (through the hub's socket). */
    val ha_transport: String = "direct",
    /**
     * False on a TV whose profile restricts anything (Kid, Guest, Simple; #113): it reaches Home
     * Assistant only through the hub, never falls back to direct, and erases its own token.
     */
    val ha_direct: Boolean = true,
    val alerts: Boolean = true,
    /** Text size multiplier (1.0 normal, 1.12 large, 1.24 larger) for TVs watched from further away. */
    val text_scale: Float = 1f,
    /** This TV's own language ("Language on this screen"); null: the house's. What it applies is [Bundle.language]. */
    val locale: String? = null,
    /** Very quiet focus / confirm clicks on the home screen. */
    val sounds: Boolean = false,
    /** Turning the TV on offers "Continue X?" for something stopped (anywhere) in the last few hours. */
    val resume_prompt: Boolean = true,
    /** Optional: an HA webhook this TV also posts its activity to (a house's own YAML; filled in by the hub). */
    val activity_webhook: String = "",
    /** The house's own scripts for this TV's actions, hook -> script entity id (backend ha/hooks.py). */
    val hooks: Map<String, String> = emptyMap(),
    /** Which of the house's entities the info lines, briefs and buttons read (see [HouseEntities]). */
    val entities: HouseEntities = HouseEntities(),
)

/** A workday leave-by line: the time [sensor], shown when [works_today] is on and [person] is home. */
@Serializable data class LeaveBy(val sensor: String = "", val works_today: String = "", val person: String = "", val name: String = "")
@Serializable data class Car(val name: String = "", val range: String = "", val level: String = "", val cable: String = "", val charging: String = "")
/** The house's Goodnight countdowns (the Goodnight and lights-off buttons start them). */
@Serializable data class BedtimeIds(val timer: String = "", val lights_off_timer: String = "", val room: String = "")

/**
 * The household's own entity ids, by role, as the hub sends them (it fills roles a TV has not
 * set from what Home Assistant has). Nothing here has a default: a role left empty hides its
 * line or button.
 */
@Serializable
data class HouseEntities(
    val people: List<String> = emptyList(),
    /** person.x -> a sensor saying which room they're in. */
    val person_rooms: Map<String, String> = emptyMap(),
    val alarms: List<String> = emptyList(),
    val leave_by: List<LeaveBy> = emptyList(),
    /** Drive-time sensors (minutes); the morning brief shows the slowest under a leave-by. */
    val travel: List<String> = emptyList(),
    val car: Car = Car(),
    val packages: String = "",
    val pets_fed: String = "",
    val pets_fed_by: String = "",
    /** "Rex and Bella": the pets in the morning and night notes; empty leaves those notes out. */
    val pet_names: String = "",
    val front_lock: String = "",
    val garage_door: String = "",
    /** Doors and gates whose "on" means open. */
    val door_sensors: List<String> = emptyList(),
    val timers: List<String> = emptyList(),
    /** The timer the "10-minute timer" button starts, as the editor picked it. */
    val quick_timer: String = "",
    /** Washer / dryer done flags (input_boolean "on" = done; the id says which machine). */
    val laundry: List<String> = emptyList(),
    /** An input_datetime set when a severe-weather warning went out. */
    val severe_weather: String = "",
    val guest_mode: String = "",
    val plex_new: String = "",
    val plex_watchlist: String = "",
    val room_lights_map: String = "",
    val bedtime: BedtimeIds = BedtimeIds(),
    /** Short names for entities ("Both" for a shared alarm, "Front gate"); else HA's friendly name. */
    val names: Map<String, String> = emptyMap(),
    /** Optional: a sensor the house's own YAML mirrors HA's TV commands into (none by default). */
    val command_sensor: String = "",
) {
    val commandSensor: String get() = command_sensor

    /** What to call [id] on screen. */
    fun label(id: String, s: Map<String, EntityState>, fallback: String = ""): String =
        names[id]?.takeIf { it.isNotBlank() } ?: s[id]?.attrs?.get("friendly_name") as? String ?: fallback.ifEmpty { id.substringAfter('.') }

    /** Every configured id, for the subscription. */
    fun ids(): Set<String> = buildSet {
        addAll(people); addAll(person_rooms.values); addAll(alarms)
        for (l in leave_by) { add(l.sensor); add(l.works_today); add(l.person) }
        addAll(travel)
        with(car) { add(range); add(level); add(cable); add(charging) }
        add(packages); add(pets_fed); add(pets_fed_by); add(front_lock); add(garage_door)
        addAll(door_sensors); addAll(timers); addAll(laundry); add(severe_weather)
        add(guest_mode); add(plex_new); add(plex_watchlist); add(room_lights_map)
        with(bedtime) { add(timer); add(lights_off_timer); add(room) }
        add(commandSensor)
    }.filterTo(mutableSetOf()) { '.' in it }

    /** The people at home, by name, for the morning and night greetings. */
    fun homeNames(s: Map<String, EntityState>): List<String> =
        people.filter { s[it]?.state == "home" }.map { label(it, s) }

    /** The "10-minute timer" button's timer: the one picked in the editor, else one named for the
     *  room, else the house's only one (the server's actions.room_timer, the same order). */
    fun roomTimer(room: String): String? =
        quick_timer.takeIf { it.isNotBlank() }
            ?: timers.firstOrNull { room.isNotEmpty() && room in it }
            ?: timers.singleOrNull()

}

@Serializable data class CalStyle(val color: String = "", val icon: String = "")

/** An event's calendar color (falls back to [fallback]) and icon. */
fun calStyle(cfg: TvConfig, calendar: String, fallback: androidx.compose.ui.graphics.Color): Pair<androidx.compose.ui.graphics.Color, String> {
    val st = cfg.calendar_styles["calendar.$calendar"]
    val c = st?.color?.takeIf { it.isNotBlank() }?.let { runCatching { androidx.compose.ui.graphics.Color(android.graphics.Color.parseColor(it)) }.getOrNull() }
    return (c ?: fallback) to (st?.icon ?: "")
}

@Serializable data class QuickAction(val label: String, val action: String, val icon: String = "")

@Serializable data class TvIdentity(val id: String = "", val room: String = "", val name: String = "")
@Serializable data class Note(val id: String, val text: String, val created: Double = 0.0)

@Serializable
data class Bundle(
    val tv: TvIdentity = TvIdentity(),
    val config: TvConfig = TvConfig(),
    val wallpapers: List<String> = emptyList(),
    /** After-sunset wallpapers (config.wallpaper.evening_albums), if any. */
    val wallpapers_evening: List<String> = emptyList(),
    val screensaver: List<String> = emptyList(),
    val custom_icons: List<String> = emptyList(),
    val notes: List<Note> = emptyList(),
    /** Screensaver photos with a caption, e.g. Immich "On this day · 2022", in English. */
    val screensaver_captions: Map<String, String> = emptyMap(),
    /** What those captions say, for this TV to word in its own language (Captions.kt, #240);
     *  absent (an older hub): the English line above. */
    val screensaver_caption_parts: Map<String, CaptionParts> = emptyMap(),
    /** How to walk the screensaver's photos by the house's photo rules (#240, PhotoRound); absent: as always. */
    val screensaver_show: SaverShow = SaverShow(),
    /** The morning brief for whoever is in this room (the hub's brief/); absent: the house's own. */
    val brief: Brief? = null,
    /** Seasonal Plex rows ("For Halloween"), only while a season is on; a tab beside New in Plex. */
    val seasonal: List<SeasonalRow> = emptyList(),
    /** Requested in Overseerr/Seerr, not in Plex yet; only when [TvConfig.coming_soon] is on. */
    val coming_soon: List<SeasonalItem> = emptyList(),
    /** When this TV's sleep timer runs out (epoch seconds; 0: none), kept by the server. */
    val sleep_timer_ends: Double = 0.0,
    /** What the other TVs are doing (the server's tv/activity.py), for "Continue X? · in the bedroom". */
    val tv_activity: List<OtherTv> = emptyList(),
    /** The house's next trip (the server's trips/), absent when there is none within its horizon. */
    val trip: TripCountdown? = null,
    /** Trash day as the server says it now (its tv/trash.py), for a TV whose info card shows it;
     *  absent outside the evening before and the day, and for every other TV. */
    val trash: TrashLine? = null,
    /** Official weather alerts in effect (the server's tv/weather_alerts.py, #240), most severe first;
     *  only for a TV whose editor turned them on. Absent: none, and no line. */
    val weather_alerts: List<WeatherAlert> = emptyList(),
    /** The theme this TV wears (the server's themes/tv.py, Looks.kt); absent: the app's own look. */
    val world: World? = null,
    /** Search's "Not in your library · Request it" (SeerrSearch.kt); absent (an older hub): hidden. */
    val seerr: SeerrInfo = SeerrInfo(),
    /** The music this TV may use (#106, the walls' hello `access`, #67); absent (an older hub): full. */
    val access: MusicAccess = MusicAccess(),
    /** The language this TV says its words in and the units it gives (Language.kt); absent (an older hub): the device's. */
    val language: ScreenLanguage = ScreenLanguage(),
)

/** Whether Search shows Seerr's results ([search]: Seerr is set up on the hub) and whether this TV
 *  may request ([request]); a Kid or Guest TV may not, and [why] is what it says instead. */
@Serializable data class SeerrInfo(val search: Boolean = false, val request: Boolean = false, val why: String = "")

/**
 * The trip countdown as the server says it: [text] is the whole line ("Vietnam in 4 days",
 * "Vietnam · day 3 of 15"); the rest is the facts behind it. The server pushes a new config
 * when the line changes, at midnight included, so the TV never works the words out itself.
 */
@Serializable data class TripCountdown(val text: String = "", val name: String = "", val first_day: String = "",
                                       val last_day: String = "", val days: Int = 0, val phase: String = "",
                                       val days_until: Int = 0)

/**
 * Trash day as the server says it (#136): [when] is "today" or "tomorrow", [text] the whole line
 * in this TV's language ("Trash goes out tomorrow, moved for a holiday"). The server sends a new
 * config when the line changes, so the TV never works the day out itself.
 */
@Serializable data class TrashLine(val text: String = "", val `when`: String = "", val date: String = "",
                                   val recycling: Boolean = false, val moved: Boolean = false)

/**
 * One official weather alert as the server sends it: what ([event], the service's own word for it),
 * its [headline], how severe (extreme, severe, moderate, minor or unknown) and [until] when (ISO
 * 8601; empty: no end named), and its full text, which the weather screen opens (WeatherAlertUi.kt):
 * who sent it ([sender]), what it says ([description]) and what to do ([instruction]); empty from
 * an older server. The words are the weather service's, shown as given.
 */
@Serializable data class WeatherAlert(val event: String = "", val headline: String = "", val severity: String = "",
                                      val until: String = "", val sender: String = "", val description: String = "",
                                      val instruction: String = "")

/** Another TV's latest activity, as the server passes it on. */
@Serializable data class OtherTv(val tv: String = "", val room: String = "", val state: String = "",
                                 val title: String = "", val app_name: String = "")

/**
 * The morning brief as the hub shapes it (backend brief/assemble.py): one person's day when
 * [person] is set (they are in this TV's room), else the house's. A piece the hub had nothing
 * for is simply missing. The TV reads its weather and house calendars itself as before; the
 * brief adds the person's own events, when to leave, how they slept and notes for them.
 * Several people in the room (both in bed in the bedroom): [person] is null and [people] has
 * each one's brief; the top level keeps the house's events and everyone's leave-by, named,
 * which is what an older app (no [people]) shows.
 */
@Serializable data class Brief(
    val person: BriefPerson? = null,
    val events: List<BriefEvent> = emptyList(),
    val leave_by: List<BriefLeave> = emptyList(),
    val sleep: BriefSleep? = null,
    val notes: List<String> = emptyList(),
    val people: List<Brief> = emptyList(),
    /** The house's trip countdown, the same line as [Bundle.trip]. */
    val trip: String = "",
)
@Serializable data class BriefPerson(val entity_id: String = "", val id: String = "", val name: String = "")
@Serializable data class BriefEvent(val title: String = "", val start_ms: Long = 0, val all_day: Boolean = false,
                                    val location: String = "", val calendar: String = "")
@Serializable data class BriefLeave(val at_ms: Long = 0, val event: String = "", val minutes: Int = 0, val name: String = "")
@Serializable data class BriefSleep(val minutes: Int = 0)

/** The brief's lines in words (pure, so the unit tests can read them). */
object BriefText {

    /** Their first name for the greeting, or null for the house's brief. */
    fun firstName(b: Brief?): String? = b?.person?.name?.trim()?.split(" ")?.firstOrNull()?.takeIf { it.isNotEmpty() }

    /** Everyone whose brief it is, by first name: the room's people, the one person, or none (the house's). */
    fun names(b: Brief?): List<String> =
        b?.people?.takeIf { it.isNotEmpty() }?.mapNotNull { firstName(it) } ?: listOfNotNull(firstName(b))

    /** "Alex", "Alex and Sam", "Alex, Sam and Kim". */
    fun joinNames(names: List<String>): String =
        if (names.size < 2) names.joinToString("") else names.dropLast(1).joinToString(", ") + " and " + names.last()

    /** One line of the brief under the calendar; [leave] ones are drawn in the leave-by color. */
    data class Line(val text: String, val leave: Boolean = false)

    /**
     * The brief's own lines: when to leave, how they slept, notes for them. With several people,
     * each one's, named, at most [perPerson] each (leave-bys first) so the card does not overflow.
     */
    fun lines(b: Brief?, now: Long = System.currentTimeMillis(), zone: ZoneId = ZoneId.systemDefault(),
              perPerson: Int = 2): List<Line> {
        if (b == null) return emptyList()
        if (b.people.isEmpty()) return leaves(b, now, zone).map { Line(it, leave = true) } +
            listOfNotNull(sleep(b)).map { Line(it) } + b.notes.take(2).map { Line(it) }
        return b.people.flatMap { p ->
            val name = firstName(p) ?: ""
            val named = p.copy(leave_by = p.leave_by.map { if (it.name.isBlank()) it.copy(name = name) else it })
            val label = if (name.isEmpty()) "" else "$name · "
            (leaves(named, now, zone).map { Line(it, leave = true) } +
                listOfNotNull(sleep(p)?.let { if (name.isEmpty()) it else it.replaceFirst("Slept", "$name slept") }).map { Line(it) } +
                p.notes.map { Line(label + it) }).take(perPerson)
        }
    }

    /** The trip countdown's line: the bundle's own, else the brief's; null with no trip. */
    fun trip(t: TripCountdown?, b: Brief?): String? =
        t?.text?.trim()?.takeIf { it.isNotEmpty() } ?: b?.trip?.trim()?.takeIf { it.isNotEmpty() }

    /** "Slept 7h 20m". */
    fun sleep(b: Brief?): String? = b?.sleep?.minutes?.takeIf { it > 0 }?.let { m ->
        if (m % 60 == 0) "Slept ${m / 60}h" else if (m < 60) "Slept ${m}m" else "Slept ${m / 60}h ${m % 60}m"
    }

    /** The leave-bys still useful at [now] (until 15 minutes past), in the home screen's words. */
    fun leaves(b: Brief?, now: Long = System.currentTimeMillis(), zone: ZoneId = ZoneId.systemDefault()): List<String> =
        b?.leave_by.orEmpty().filter { it.at_ms > 0 && now - it.at_ms <= 15 * 60_000L }.map { l ->
            val time = java.time.Instant.ofEpochMilli(l.at_ms).atZone(zone).let(Fmt::time)
            val base = InfoPanel.leaveText(InfoPanel.Leave(l.name, time, (l.at_ms - now) / 60_000L))
            base + if (l.event.isNotBlank()) " · ${l.event}" else ""
        }

    /** The TV's own events and the brief's (everyone's, with several people), once each (same title, same start). */
    fun events(own: List<CalEvent>, b: Brief?): List<CalEvent> {
        val seen = own.map { it.title to it.start }.toMutableSet()
        val extra = (b?.events.orEmpty() + b?.people.orEmpty().flatMap { it.events }).filter { it.title.isNotBlank() && seen.add(it.title to it.start_ms) }
            .map { CalEvent(it.title, it.start_ms, it.all_day, it.calendar.removePrefix("calendar.")) }
        return (own + extra).sortedBy { it.start }
    }
}


/** [poster] is a path on the hub (its image loader adds the TV's token). A request tile (Requests.kt)
 *  has no [rating_key] but a [tmdb_id] and its [request] state. */
@Serializable data class SeasonalItem(val rating_key: String = "", val title: String = "", val year: Int? = null,
                                      val type: String = "movie", val poster: String = "",
                                      val tmdb_id: Int? = null, val request: String = "") {
    /** In the shape of the other Plex rows (a map), the poster as a full hub URL. */
    fun asPlexItem(hub: String = Prefs.hubUrl): Map<String, Any?> = buildMap {
        put("rating_key", rating_key); put("title", title); put("year", year); put("type", type)
        put("poster", poster.takeIf { p -> p.isNotEmpty() }?.let { p -> hub + p })
        if (request.isNotEmpty()) { put("tmdb_id", tmdb_id); put("request", request) }
    }
}
@Serializable data class SeasonalRow(val id: String = "", val title: String = "", val items: List<SeasonalItem> = emptyList()) {
    fun asPlexItems(): List<Map<String, Any?>> = items.map { it.asPlexItem() }
}

/** One HA entity as the TV sees it. */
/** [changed] = when the state last changed (epoch seconds, from HA's "lc"; 0 if unknown). */
data class EntityState(val id: String, val state: String, val attrs: Map<String, Any?>, val changed: Double = 0.0) {
    val name: String get() = (attrs["friendly_name"] as? String) ?: id
}

data class ForecastDay(val condition: String, val high: Double?, val low: Double?, val precip: Int?, val time: String = "")
data class Weather(val condition: String, val temp: Double?, val today: ForecastDay?, val days: List<ForecastDay> = emptyList(),
                   val hours: List<ForecastDay> = emptyList(), val feelsLike: Double? = null, val humidity: Double? = null,
                   val wind: Double? = null, val windUnit: String = "") {
    /** From the current hour on: a forecast fetched earlier still lists the hours gone by. */
    fun hoursAhead(now: Long = System.currentTimeMillis()): List<ForecastDay> = hours.filter {
        val at = runCatching { java.time.OffsetDateTime.parse(it.time).toInstant().toEpochMilli() }.getOrNull()
        at == null || at > now - 3_600_000L
    }
}
/** [end]: when it ends (an all-day one: the day after its last, as Home Assistant says it); 0: not known. */
data class CalEvent(val title: String, val start: Long, val allDay: Boolean, val calendar: String, val end: Long = 0L)
data class Message(val title: String, val text: String, val until: Long)
data class Command(val id: String, val action: String, val data: Map<String, Any?>)

/** Image refs from the hub: u/<id>, i/<immich>, b/<bundled>. */
fun imageUrl(ref: String, hd: Boolean = false): String =
    "${Prefs.hubUrl}/img/$ref" + if (hd) "?size=hd" else ""

/** The briefs' notes, with the household's pets named in the ones about them (left out with no names set). */
fun withPets(notes: List<String>, pets: String): List<String> =
    notes.mapNotNull { n -> if ("{pets}" !in n) n else pets.takeIf { it.isNotBlank() }?.let { n.replace("{pets}", it) } }

/** A screen's notes: the TV's own when it has any (and any are left with the pets filled in), else the built-in ones. */
fun notesFor(configured: List<String>, builtIn: List<String>, pets: String): List<String> =
    withPets(configured.filter { it.isNotBlank() }, pets).ifEmpty { withPets(builtIn, pets) }

/** A remote hub's commands for the TV's volume (TvConfig.tv_volume): remote.send_command on [entity_id] to [device]. */
@kotlinx.serialization.Serializable
data class TvVolume(
    val entity_id: String = "",
    val device: String = "",
    val up: String = "VolumeUp",
    val down: String = "VolumeDown",
    val mute: String = "Mute",
) {
    val enabled get() = entity_id.startsWith("remote.") && device.isNotBlank()
}
