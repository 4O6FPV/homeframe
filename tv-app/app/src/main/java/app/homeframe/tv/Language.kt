package app.homeframe.tv

import android.app.Activity
import android.app.Application
import android.app.LocaleManager
import android.content.Context
import android.content.res.Configuration
import android.content.res.Resources
import android.os.Build
import android.os.Bundle as OsBundle
import android.os.LocaleList
import java.util.Locale
import kotlinx.serialization.Serializable

/**
 * The language this TV says its words in (#95), as the server sends it with the config
 * (backend core/locale.py `screen_language`): the TV's own "Language on this screen", else
 * the house's. [locale] "auto" is the device's own language; empty, a server too old to say.
 * The units are those the language gives where the house leaves them to it; where the house
 * chose one, its `*_follows_language` is false and the unit is the house's.
 */
@Serializable data class ScreenLanguage(
    val locale: String = "",
    val own: String? = null,
    /** "ltr" or "rtl"; null with "auto" (the device's language says). */
    val direction: String? = null,
    val temperature_unit: String = "F",
    val distance_unit: String = "mi",
    val hour12: Boolean = true,
    val weather_units: String = "imperial",
    val units_follow_language: Boolean = true,
    val distance_follows_language: Boolean = true,
    val hour12_follows_language: Boolean = true,
)

/** What a TV reads its numbers in: °F or °C, miles or kilometers, a 12- or 24-hour clock. */
data class Units(val temperature: String, val distance: String, val hour12: Boolean) {
    /** Homeframe's own weather's units (backend standalone/weather.py): imperial where it is °F. */
    val weather: String get() = if (temperature == "F") "imperial" else "metric"
}

/**
 * Which language and units, worked out without Android (unit-tested). The rules are the
 * server's (backend core/locale.py), so a TV left to its device's language ("auto") gives the
 * units the walls would: Fahrenheit in the US, a 24-hour clock in Britain.
 */
object Lang {
    private val FAHRENHEIT_REGIONS = setOf("US", "LR", "MM", "BS", "BZ", "KY", "PW", "FM", "MH", "PR", "GU", "VI", "AS")
    private val TWELVE_HOUR_REGIONS = setOf("US", "CA", "AU", "NZ", "PH", "IN", "EG", "SA", "PK", "BD", "MX", "CO")
    private val MILES_REGIONS = setOf("US", "GB", "LR", "MM", "PR", "GU", "VI", "AS")
    private val TWELVE_HOUR_LANGUAGES = setOf("ar")
    /** The languages written right to left (backend core/languages.py RTL_LANGUAGES). */
    private val RTL_LANGUAGES = setOf("ar", "he", "iw", "fa", "ur", "ps", "sd", "ug", "yi", "ckb", "dv")

    /** The language tag this TV applies as its own; "" follows the device ("auto", or a server too old to say). */
    fun tag(lang: ScreenLanguage): String = lang.locale.trim().takeUnless { it.isEmpty() || it == "auto" } ?: ""

    /** The locale its words, dates and numbers are in: the chosen one, else the device's. */
    fun locale(lang: ScreenLanguage, device: Locale = Locale.getDefault()): Locale =
        tag(lang).takeIf { it.isNotEmpty() }?.let { Locale.forLanguageTag(it) } ?: device

    /** Whether [locale] is written right to left. */
    fun rtl(locale: Locale): Boolean = locale.language in RTL_LANGUAGES

    /** The tag's region; null for a bare "en" (read as the US), "XX" for another bare language (core/locale.py `_region`). */
    fun region(locale: Locale): String? = locale.country.takeIf { it.length == 2 }?.uppercase()
        ?: if (locale.language == "en") null else "XX"

    /** The units this TV reads in [locale]: the house's where it chose them, else the language's. */
    fun units(lang: ScreenLanguage, locale: Locale): Units {
        val region = region(locale)
        val temperature = if (!lang.units_follow_language) lang.temperature_unit
            else if (region == null || region in FAHRENHEIT_REGIONS) "F" else "C"
        val distance = if (!lang.distance_follows_language) lang.distance_unit
            else if (region == "GB") "km" else if (region == null || region in MILES_REGIONS) "mi" else "km"
        val hour12 = if (!lang.hour12_follows_language) lang.hour12
            else if (region == "XX") locale.language in TWELVE_HOUR_LANGUAGES
            else region == null || region in TWELVE_HOUR_REGIONS
        return Units(temperature, distance, hour12)
    }
}

/**
 * Homeframe's own weather in this TV's units (#95): the server fetches it once in the house's
 * units, and when neither the weather's place nor the house chose them the state says so
 * (`units_follow_language`); a TV in another language converts it here, as the walls do
 * (frontend core/weather-units.js). Home Assistant's own weather never carries the flag.
 */
object WeatherUnits {
    const val FOLLOWS = "units_follow_language"
    private const val MPH = 1.609344

    /** "metric" or "imperial" from a state's temperature unit label, else null. */
    fun unitsOf(label: Any?): String? = when (label) { "°F" -> "imperial"; "°C" -> "metric"; else -> null }

    private fun round1(v: Double) = Math.round(v * 10) / 10.0

    fun temperature(v: Double?, from: String, to: String): Double? = when {
        v == null || from == to -> v
        to == "imperial" -> round1(v * 9 / 5 + 32)
        else -> round1((v - 32) * 5 / 9)
    }

    fun speed(v: Double?, from: String, to: String): Double? = when {
        v == null || from == to -> v
        to == "imperial" -> round1(v / MPH)
        else -> round1(v * MPH)
    }

    fun speedLabel(units: String) = if (units == "imperial") "mph" else "km/h"

    private fun day(d: ForecastDay, from: String, to: String) =
        d.copy(high = temperature(d.high, from, to), low = temperature(d.low, from, to))

    /** [w] (read in [from] units) in [to] units; the same weather when they match. */
    fun convert(w: Weather, from: String, to: String): Weather {
        if (from == to || from !in setOf("metric", "imperial") || to !in setOf("metric", "imperial")) return w
        return w.copy(
            temp = temperature(w.temp, from, to), feelsLike = temperature(w.feelsLike, from, to),
            wind = speed(w.wind, from, to), windUnit = if (w.windUnit.isEmpty()) "" else speedLabel(to),
            today = w.today?.let { day(it, from, to) }, days = w.days.map { day(it, from, to) },
            hours = w.hours.map { day(it, from, to) },
        )
    }

    /** The weather as this TV reads it: converted when the state's units follow the language. */
    fun forScreen(w: Weather, attrs: Map<String, Any?>?, to: String): Weather {
        val follows = attrs?.get(FOLLOWS).let { it == true || it?.toString() == "true" }
        val from = unitsOf(attrs?.get("temperature_unit")) ?: return w
        return if (follows) convert(w, from, to) else w
    }
}

/**
 * The app's own language, applied on Android's terms.
 *
 * Android 13 and later: a per-app language ([LocaleManager], with the catalogs listed in
 * res/xml/locales_config.xml), which the system keeps, applies to every activity, service and
 * window of the app, and recreates the activities for. "auto" clears it: the device's language.
 *
 * Android 11 and 12 (the Shields): no per-app language, so each activity and service is made
 * in a configuration context with the language ([wrap], from their attachBaseContext), and a
 * change recreates the activities that are open. The tag is kept in the app's preferences,
 * read before anything else starts.
 */
object AppLanguage {
    private const val PREFS = "homeframe"
    private const val KEY = "app_language"

    /** The tag last applied: "" follows the device. */
    fun saved(ctx: Context): String =
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(KEY, "") ?: ""

    /** Applies the language the server sent; true when it changed. */
    fun apply(ctx: Context, lang: ScreenLanguage): Boolean {
        val tag = Lang.tag(lang)
        val app = ctx.applicationContext
        val prefs = app.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val first = !prefs.contains(KEY)
        val changed = tag != saved(app)
        if (changed || first) prefs.edit().putString(KEY, tag).apply()
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            // Only when the server's choice changes: a language set on the TV meanwhile (a
            // pseudo-locale over ADB, docs/TRANSLATING.md) holds until then.
            if (!changed && !first) return false
            val manager = app.getSystemService(LocaleManager::class.java) ?: return changed
            val want = if (tag.isEmpty()) LocaleList.getEmptyLocaleList() else LocaleList.forLanguageTags(tag)
            // the system recreates the activities in the new language
            if (manager.applicationLocales != want) manager.applicationLocales = want
            return changed
        }
        if (changed) {
            Locale.setDefault(if (tag.isEmpty()) Resources.getSystem().configuration.locales[0] else Locale.forLanguageTag(tag))
            for (a in open.toList()) a.recreate()
        }
        return changed
    }

    /** [base] in the app's language (Android 12 and older; later ones need nothing). */
    fun wrap(base: Context): Context {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) return base
        val tag = saved(base).takeIf { it.isNotEmpty() } ?: return base
        val locale = Locale.forLanguageTag(tag)
        Locale.setDefault(locale)
        val cfg = Configuration(base.resources.configuration)
        cfg.setLocale(locale)
        cfg.setLayoutDirection(locale)
        return base.createConfigurationContext(cfg)
    }

    /** The activities open now, recreated on a change before Android 13. */
    private val open = mutableSetOf<Activity>()

    fun track(app: Application) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) return
        app.registerActivityLifecycleCallbacks(object : Application.ActivityLifecycleCallbacks {
            override fun onActivityCreated(a: Activity, b: OsBundle?) { open += a }
            override fun onActivityDestroyed(a: Activity) { open -= a }
            override fun onActivityStarted(a: Activity) = Unit
            override fun onActivityResumed(a: Activity) = Unit
            override fun onActivityPaused(a: Activity) = Unit
            override fun onActivityStopped(a: Activity) = Unit
            override fun onActivitySaveInstanceState(a: Activity, b: OsBundle) = Unit
        })
    }
}
