package app.homeframe.tablet

import android.content.Context
import android.content.SharedPreferences

/**
 * What provisioning hands over, plus the last served config. App-private storage:
 * nothing else on the tablet can read it, and nothing here is ever logged.
 */
object Prefs {
    private lateinit var p: SharedPreferences

    fun init(ctx: Context) {
        if (!::p.isInitialized) p = ctx.applicationContext.getSharedPreferences("homeframe_tablet", Context.MODE_PRIVATE)
    }

    /** The current server address; discovery moves it when the server's address changes. */
    var serverUrl: String
        get() = p.getString("server_url", "") ?: ""
        set(v) = p.edit().putString("server_url", v.trimEnd('/')).apply()
    /** The address provisioning gave: where to go back to when an adopted one rejects the token. */
    var homeUrl: String
        get() = p.getString("home_url", "") ?: ""
        set(v) = p.edit().putString("home_url", v.trimEnd('/')).apply()
    /**
     * The server this device was last paired to, kept through Unpair: the first place the
     * setup screen looks when nothing announces itself (#108, PairFinder.fallback).
     */
    var lastServer: String
        get() = p.getString("last_server", "").orEmpty().ifEmpty { p.getString("server_url", "").orEmpty() }
        set(v) = p.edit().putString("last_server", v.trimEnd('/')).apply()
    var panelToken: String
        get() = p.getString("panel_token", "") ?: ""
        set(v) = p.edit().putString("panel_token", v).apply()
    var discoverySecret: String
        get() = p.getString("discovery_secret", "") ?: ""
        set(v) = p.edit().putString("discovery_secret", v).apply()
    var panelId: String
        get() = p.getString("panel_id", "") ?: ""
        set(v) = p.edit().putString("panel_id", v).apply()
    /** A PIN given at provisioning; the served `exit_pin` wins when there is one. */
    var exitPin: String
        get() = p.getString("exit_pin", "") ?: ""
        set(v) = p.edit().putString("exit_pin", v).apply()
    var kioskPath: String
        get() = p.getString("kiosk_path", "/panel") ?: "/panel"
        set(v) = p.edit().putString("kiosk_path", v).apply()
    /** Until when the hidden exit has lockdown and the watchdog stood down (epoch ms). */
    var maintenanceUntil: Long
        get() = p.getLong("maintenance_until", 0)
        set(v) = p.edit().putLong("maintenance_until", v).apply()

    /** The last `alarms` block served, so a reboot without network still has its rings (AlarmScheduler). */
    var alarms: String
        get() = p.getString("alarms", "") ?: ""
        set(v) = p.edit().putString("alarms", v).apply()
    /**
     * When the server last sent its alarms (epoch ms, this tablet's clock): the served
     * rings cover two days from then, and the alarms' rules ring after that (AlarmRules).
     */
    var alarmsSyncedAt: Long
        get() = p.getLong("alarms_synced_at", 0)
        set(v) = p.edit().putLong("alarms_synced_at", v).apply()
    /** The rings set in AlarmManager now (JSON), so a removed one can be taken out after a restart. */
    var alarmsScheduled: String
        get() = p.getString("alarms_scheduled", "") ?: ""
        set(v) = p.edit().putString("alarms_scheduled", v).apply()
    /** Snoozes pressed here that the server may not know of yet (JSON rings). */
    var alarmSnoozes: String
        get() = p.getString("alarm_snoozes", "") ?: ""
        set(v) = p.edit().putString("alarm_snoozes", v).apply()
    /** Rings that already went off (`id@at`), so a stale list never rings one twice. */
    var alarmsFired: Set<String>
        get() = p.getStringSet("alarms_fired", emptySet())?.toSet() ?: emptySet()
        set(v) = p.edit().putStringSet("alarms_fired", v).apply()
    /** The page's snoozes the server has not heard of (AlarmRing JSON), set as our own (AlarmScheduler.pageSnoozes). */
    var alarmPageSnoozes: String
        get() = p.getString("alarm_page_snoozes", "") ?: ""
        set(v) = p.edit().putString("alarm_page_snoozes", v).apply()
    /** Snooze and Dismiss presses not yet taken by the server (AlarmQueue JSON). */
    var alarmQueue: String
        get() = p.getString("alarm_queue", "") ?: ""
        set(v) = p.edit().putString("alarm_queue", v).apply()

    // --- the voice satellite (voice/VoiceSatellite.kt) ---
    /** The satellite's MAC, made up once: Home Assistant knows the device by it. */
    var voiceMac: String
        get() = p.getString("voice_mac", "") ?: ""
        set(v) = p.edit().putString("voice_mac", v).apply()
    /** The wake words listening now (comma-separated ids). */
    var voiceWakeWords: String
        get() = p.getString("voice_wake_words", "") ?: ""
        set(v) = p.edit().putString("voice_wake_words", v).apply()
    /** The server's wake words when [voiceWakeWords] was last decided (WakeWordPolicy). */
    var voiceServedWakeWords: String
        get() = p.getString("voice_served_wake_words", "") ?: ""
        set(v) = p.edit().putString("voice_served_wake_words", v).apply()
    var voiceMicMuted: Boolean
        get() = p.getBoolean("voice_mic_muted", false)
        set(v) = p.edit().putBoolean("voice_mic_muted", v).apply()
    /** The ADB trial switch, heard only while the server says nothing of voice (VoiceConfig.effective). */
    var voiceTrial: Boolean
        get() = p.getBoolean("voice_trial", false)
        set(v) = p.edit().putBoolean("voice_trial", v).apply()
    var voiceWakeSound: Boolean
        get() = p.getBoolean("voice_wake_sound", true)
        set(v) = p.edit().putBoolean("voice_wake_sound", v).apply()

    // --- the tablet as a speaker (speaker/Speaker.kt, PrefsSendspinStore) ---
    /** The ADB trial switch for the speaker: "" off, "on", or a Sendspin address (SpeakerConfig.effective). */
    var speakerTrial: String
        get() = p.getString("speaker_trial", "") ?: ""
        set(v) = p.edit().putString("speaker_trial", v).apply()
    /** The Sendspin client's own values (identity, pairing records, player settings), by name. */
    fun speakerString(key: String): String = p.getString("speaker_$key", "") ?: ""
    fun setSpeakerString(key: String, value: String) { p.edit().putString("speaker_$key", value).commit() }

    /**
     * Chrome DevTools may inspect the board's WebView (Policy.webViewDebugging). Set only by
     * the server over ADB (ProvisionActivity `--es webview_debug on|off`); off unless it is.
     */
    var webViewDebug: Boolean
        get() = p.getBoolean("webview_debug", false)
        set(v) { p.edit().putBoolean("webview_debug", v).commit() }

    /** "Try a demo house" was chosen on the pairing screen (Demo.kt); nothing else is set by it. */
    var demo: Boolean
        get() = p.getBoolean("demo", false)
        set(v) { p.edit().putBoolean("demo", v).commit() }

    // --- one app, two uses (#90, PersonalLogic.kt UsePolicy) ---
    /** "room" or "personal" as chosen on the first screen, the app's settings or the admin; "" before. */
    var use: String
        get() = p.getString("use", "") ?: ""
        set(v) { p.edit().putString("use", v).commit() }
    /** Whose app it is, by name, as the server last said (the settings screen's line). */
    var personName: String
        get() = p.getString("person_name", "") ?: ""
        set(v) = p.edit().putString("person_name", v).apply()
    /** The quick-settings tile's scene or script (GoodnightTile), and its name. */
    var tileEntity: String
        get() = p.getString("tile_entity", "") ?: ""
        set(v) = p.edit().putString("tile_entity", v).apply()
    var tileName: String
        get() = p.getString("tile_name", "") ?: ""
        set(v) = p.edit().putString("tile_name", v).apply()
    /** Message ids already shown as a notification ([InboxPolicy]). */
    var notified: Set<String>
        get() = p.getStringSet("notified", emptySet())?.toSet() ?: emptySet()
        set(v) = p.edit().putStringSet("notified", v).apply()
    /** The widget's next event, as last polled (JSON), "" for none. */
    var nextEvent: String
        get() = p.getString("next_event", "") ?: ""
        set(v) = p.edit().putString("next_event", v).apply()

    /** The house's public address (https), as the server last said; "" for none. */
    var publicUrl: String
        get() = p.getString("public_url", "") ?: ""
        set(v) = p.edit().putString("public_url", v).apply()
    /** The address that answered last ([ServerChoice]): the home one or the public one. */
    var activeUrl: String
        get() = p.getString("active_url", "") ?: ""
        set(v) = p.edit().putString("active_url", v).apply()
    /** When the personal app was last opened or left (wall clock), for [FollowUpPolicy]. */
    var lastUsedAt: Long
        get() = p.getLong("last_used_at", 0L)
        set(v) = p.edit().putLong("last_used_at", v).apply()
    /** A check away from home met a sign-in page ([SignInWall]): sign in once in the board. */
    var signInNeeded: Boolean
        get() = p.getBoolean("sign_in_needed", false)
        set(v) = p.edit().putBoolean("sign_in_needed", v).apply()

    // --- quick add, share and the widgets (#127, Quick.kt) ---
    /** What Quick add and Share last were offered (`GET /api/agent/personal/quick`, JSON). */
    var quickChoices: String
        get() = p.getString("quick_choices", "") ?: ""
        set(v) = p.edit().putString("quick_choices", v).apply()
    /** The offline queue: what was added and not sent yet ([Pending] JSON, oldest first). */
    var outbox: String
        get() = p.getString("outbox", "") ?: ""
        set(v) { p.edit().putString("outbox", v).commit() }
    /** The chores widget's chores, as last polled ([ChoreItem] JSON). */
    var chores: String
        get() = p.getString("chores", "") ?: ""
        set(v) = p.edit().putString("chores", v).apply()
    /** The chores widget's chores up for grabs, as last polled ([GrabItem] JSON, #136). */
    var grabs: String
        get() = p.getString("grabs", "") ?: ""
        set(v) = p.edit().putString("grabs", v).apply()
    /** The chores widget's pets and today's feedings, as last polled ([PetItem] JSON, #136). */
    var pets: String
        get() = p.getString("pets", "") ?: ""
        set(v) = p.edit().putString("pets", v).apply()
    /** The messages widget's messages, as last polled (`recent_messages` JSON), "" for none (#241). */
    var recentMessages: String
        get() = p.getString("recent_messages", "") ?: ""
        set(v) = p.edit().putString("recent_messages", v).apply()
    /** The household widget's answer, as last polled (JSON), "" for none. */
    var household: String
        get() = p.getString("household", "") ?: ""
        set(v) = p.edit().putString("household", v).apply()
    /** The household inbox's items already notified, as "id=count" (#52, InboxReview.kt). */
    var inboxNotified: Set<String>
        get() = p.getStringSet("inbox_notified", emptySet())?.toSet() ?: emptySet()
        set(v) = p.edit().putStringSet("inbox_notified", v).apply()
    /** Quick add's last choices: the kind, calendar and list the person picked. */
    var quickKind: String
        get() = p.getString("quick_kind", "") ?: ""
        set(v) = p.edit().putString("quick_kind", v).apply()
    var quickCalendar: String
        get() = p.getString("quick_calendar", "") ?: ""
        set(v) = p.edit().putString("quick_calendar", v).apply()
    var quickList: String
        get() = p.getString("quick_list", "") ?: ""
        set(v) = p.edit().putString("quick_list", v).apply()
    /** The list a task last went to (#127). */
    var quickTaskList: String
        get() = p.getString("quick_task_list", "") ?: ""
        set(v) = p.edit().putString("quick_task_list", v).apply()
    /** The message sheet's last "who" and "where", as the server named them (#127, MessageActivity). */
    var messageTo: String
        get() = p.getString("message_to", "") ?: ""
        set(v) = p.edit().putString("message_to", v).apply()

    /** Forget the server and the key (Unpair in the personal app's settings). */
    fun forgetPairing() {
        val last = lastServer
        p.edit().putString("last_server", last).remove("server_url").remove("home_url").remove("panel_token").remove("panel_id")
            .remove("person_name").remove("notified").remove("next_event")
            .remove("public_url").remove("active_url").remove("last_used_at").remove("sign_in_needed")
            .remove("quick_choices").remove("outbox").remove("chores").remove("grabs").remove("pets").remove("household").remove("recent_messages")
            .remove("quick_kind").remove("quick_calendar").remove("quick_list").remove("inbox_notified")
            .remove("quick_task_list").remove("message_to").commit()
    }

    val provisioned get() = serverUrl.isNotEmpty() && panelToken.isNotEmpty()
    val inMaintenance get() = System.currentTimeMillis() < maintenanceUntil
}
