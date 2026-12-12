package app.homeframe.tv

import java.time.chrono.IsoChronology
import java.time.format.DateTimeFormatter
import java.time.format.DateTimeFormatterBuilder
import java.time.format.DecimalStyle
import java.time.format.FormatStyle
import java.time.temporal.TemporalAccessor
import java.util.Locale
import java.util.concurrent.ConcurrentHashMap

/**
 * Dates and times in the TV's language (#95), from the locale's own patterns rather than US
 * ones: "Thursday, December 3" in US English, "Thursday 3 December" in British English,
 * "الخميس، ٣ ديسمبر" in Arabic, with the locale's digits. The clock is 12- or 24-hour as the
 * house set it, else as the language has it (Lang.units).
 *
 * Pure java.time (unit-tested on the JVM); the screens use [Fmt], which reads the TV's language.
 */
object Dates {
    private fun localized(date: FormatStyle?, time: FormatStyle?, locale: Locale): String =
        DateTimeFormatterBuilder.getLocalizedDateTimePattern(date, time, IsoChronology.INSTANCE, locale)

    /** A pattern's fields (runs of one letter) and the literals between them, quotes kept. */
    internal fun tokens(pattern: String): List<String> {
        val out = mutableListOf<String>()
        var i = 0
        while (i < pattern.length) {
            val c = pattern[i]
            val end = when {
                c == '\'' -> {
                    var j = i + 1
                    while (j < pattern.length) { if (pattern[j] == '\'') { if (j + 1 < pattern.length && pattern[j + 1] == '\'') j += 2 else break } else j++ }
                    minOf(j + 1, pattern.length)
                }
                c.isLetter() && c.code < 128 -> { var j = i; while (j < pattern.length && pattern[j] == c) j++; j }
                else -> { var j = i; while (j < pattern.length && pattern[j] != '\'' && !(pattern[j].isLetter() && pattern[j].code < 128)) j++; j }
            }
            out += pattern.substring(i, end)
            i = end
        }
        return out
    }

    private fun isField(t: String) = t.isNotEmpty() && t[0].isLetter() && t[0].code < 128
    private fun isSpace(t: String) = !isField(t) && t.all { it.isWhitespace() || it == ' ' || it == ' ' }

    /** [pattern] without the fields [drop] says, and the literals that only joined them to the rest. */
    private fun without(pattern: String, drop: (Char) -> Boolean, spacesOnly: Boolean): String {
        val t = tokens(pattern).toMutableList()
        var i = 0
        while (i < t.size) {
            if (!isField(t[i]) || !drop(t[i][0])) { i++; continue }
            val joins = { s: String -> if (spacesOnly) isSpace(s) else !isField(s) }
            val before = i > 0 && t.subList(0, i).any { isField(it) }
            val after = t.subList(i + 1, t.size).any { isField(it) }
            t.removeAt(i)
            if (before) {
                // the literals between it and the field before it (", " in "MMMM d, y")
                while (i > 0 && joins(t[i - 1])) { t.removeAt(i - 1); i-- }
                if (!after) while (i < t.size && !isField(t[i])) t.removeAt(i)     // and what trailed it ("y 'г'.")
            } else {
                // first: the literals before the next field ("年" in "y年M月d日")
                while (i < t.size && joins(t[i])) t.removeAt(i)
            }
        }
        return t.joinToString("")
    }

    /** The weekday, day and month without the year: the locale's full date with its year taken out. */
    fun dayDatePattern(locale: Locale): String =
        without(localized(FormatStyle.FULL, null, locale), { it == 'y' || it == 'u' || it == 'G' }, spacesOnly = false)

    /** The day and month alone ("December 13"): under a weekday that is already said. */
    fun monthDayPattern(locale: Locale): String =
        without(dayDatePattern(locale), { it == 'E' || it == 'c' }, spacesOnly = false)

    /** A time of day: the locale's short time, made 12- or 24-hour as [hour12] says, with or without its am/pm. */
    fun timePattern(locale: Locale, hour12: Boolean, marker: Boolean = true): String {
        var p = localized(null, FormatStyle.SHORT, locale)
        val twelve = tokens(p).any { isField(it) && (it[0] == 'h' || it[0] == 'K') }
        if (twelve && !hour12) {
            p = tokens(without(p, { it == 'a' || it == 'b' || it == 'B' }, spacesOnly = true))
                .joinToString("") { if (isField(it) && (it[0] == 'h' || it[0] == 'K')) "HH" else it }
        } else if (!twelve && hour12) {
            p = tokens(p).joinToString("") { if (isField(it) && (it[0] == 'H' || it[0] == 'k')) "h" else it } + " a"
        }
        return if (marker) p else without(p, { it == 'a' || it == 'b' || it == 'B' }, spacesOnly = true)
    }

    /** An hour on a forecast: "3 PM" on a 12-hour clock, "15:00" on a 24-hour one. */
    fun hourPattern(locale: Locale, hour12: Boolean): String {
        val p = timePattern(locale, hour12)
        return if (hour12) without(p, { it == 'm' }, spacesOnly = false) else p
    }

    private val cache = ConcurrentHashMap<String, DateTimeFormatter>()

    /** [pattern] in [locale], with the locale's digits (Arabic-Indic in Arabic, Western with "-u-nu-latn"). */
    fun formatter(pattern: String, locale: Locale): DateTimeFormatter = cache.getOrPut("${locale.toLanguageTag()}|$pattern") {
        DateTimeFormatter.ofPattern(pattern, locale).withDecimalStyle(DecimalStyle.of(locale))
    }

    fun dayDate(locale: Locale): DateTimeFormatter = formatter(dayDatePattern(locale), locale)
    fun clock(locale: Locale, hour12: Boolean): DateTimeFormatter = formatter(timePattern(locale, hour12, marker = false), locale)
    fun time(locale: Locale, hour12: Boolean): DateTimeFormatter = formatter(timePattern(locale, hour12), locale)
    fun hour(locale: Locale, hour12: Boolean): DateTimeFormatter = formatter(hourPattern(locale, hour12), locale)
    fun weekday(locale: Locale): DateTimeFormatter = formatter("EEEE", locale)
    fun monthDay(locale: Locale): DateTimeFormatter = formatter(monthDayPattern(locale), locale)
}

/** The TV's dates and times in its language and clock now (the config's [ScreenLanguage]). */
object Fmt {
    private val lang get() = Repo.bundle.value.language
    fun locale(): Locale = Lang.locale(lang)
    fun units(): Units = Lang.units(lang, locale())
    private fun h12() = units().hour12

    /** The big clock: "3:05" or "15:05", without am/pm. */
    fun clock(t: TemporalAccessor): String = Dates.clock(locale(), h12()).format(t)
    /** A time in a sentence: "3:05 PM" or "15:05". */
    fun time(t: TemporalAccessor): String = Dates.time(locale(), h12()).format(t)
    /** A forecast's hour: "3 PM" or "15:00". */
    fun hour(t: TemporalAccessor): String = Dates.hour(locale(), h12()).format(t)
    /** "Thursday, December 3" in the TV's language. */
    fun dayDate(t: TemporalAccessor): String = Dates.dayDate(locale()).format(t)
    fun weekday(t: TemporalAccessor): String = Dates.weekday(locale()).format(t)
    /** "December 3": a day under its weekday (the calendar page's columns). */
    fun monthDay(t: TemporalAccessor): String = Dates.monthDay(locale()).format(t)
}
