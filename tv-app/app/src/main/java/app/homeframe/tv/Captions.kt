package app.homeframe.tv

import java.time.LocalDate
import java.time.Year
import java.time.YearMonth
import java.time.format.FormatStyle
import java.util.Locale
import kotlinx.serialization.Serializable

/**
 * What a screensaver picture's caption says, as the server sends it (backend pictures/captions.py,
 * #240): [kind] is "this_day" ([year]), "near" ([date], [years] ago), "week" ([year]), "birthday"
 * ([name]) or "drawing" ([by], [month] "2024-03" or empty).
 */
@Serializable data class CaptionParts(
    val kind: String = "",
    val year: Int = 0,
    val date: String = "",
    val years: Int = 0,
    val name: String = "",
    val by: String = "",
    val month: String = "",
)

/**
 * A slideshow caption in this TV's language (#240): the words from strings.xml ([Words]), the
 * dates in the locale's own patterns and digits (Dates.kt). No Android here (unit-tested): a kind
 * this app does not know, or facts it cannot read, give null, and the slideshow then shows the
 * server's English line as before.
 */
object Captions {
    /** Format strings: [thisDay] "On this day · %1$s", [near] "%1$s · %2$s" (date, how long ago),
     *  [lastYear] "last year", [yearsAgo] "2 years ago" (a plural), [week] "This week in %1$s",
     *  [birthday] "%1$s’s birthday", [drawing] "%1$s · %2$s" (whose, the month). */
    data class Words(
        val thisDay: String, val near: String, val lastYear: String, val yearsAgo: (Int) -> String,
        val week: String, val birthday: String, val drawing: String,
    )

    /** [n] in the locale's digits (Arabic-Indic in "ar-EG"), without grouping: a year is "2021". */
    fun number(n: Int, locale: Locale): String =
        if (n in 1..9999) Dates.formatter("u", locale).format(Year.of(n)) else n.toString()

    fun text(p: CaptionParts, w: Words, locale: Locale): String? = runCatching {
        when (p.kind) {
            "this_day" -> if (p.year > 0) w.thisDay.format(locale, number(p.year, locale)) else null
            "week" -> if (p.year > 0) w.week.format(locale, number(p.year, locale)) else null
            "birthday" -> p.name.takeIf { it.isNotBlank() }?.let { w.birthday.format(locale, it) }
            "near" -> {
                val day = LocalDate.parse(p.date)
                val date = Dates.formatter(Dates.mediumDatePattern(locale), locale).format(day)
                val ago = if (p.years == 1) w.lastYear else w.yearsAgo(p.years)
                if (p.years < 1) date else w.near.format(locale, date, ago)
            }
            "drawing" -> when {
                p.by.isBlank() -> null
                p.month.isEmpty() -> p.by
                else -> w.drawing.format(locale, p.by, Dates.formatter("LLLL y", locale).format(YearMonth.parse(p.month)))
            }
            else -> null
        }
    }.getOrNull()
}

/** The pattern of the locale's medium date ("Oct 26, 2024", "26 Oct 2024"). */
internal fun Dates.mediumDatePattern(locale: Locale): String =
    java.time.format.DateTimeFormatterBuilder.getLocalizedDateTimePattern(
        FormatStyle.MEDIUM, null, java.time.chrono.IsoChronology.INSTANCE, locale)
