package app.homeframe.tv

/** HA weather conditions -> words and a simple glyph. */
object Weathers {
    fun label(c: String) = when (c) {
        "clear-night" -> "Clear"; "cloudy" -> "Cloudy"; "fog" -> "Fog"; "hail" -> "Hail"
        "lightning", "lightning-rainy" -> "Storms"; "partlycloudy" -> "Partly cloudy"; "pouring" -> "Heavy rain"
        "rainy" -> "Rain"; "snowy" -> "Snow"; "snowy-rainy" -> "Sleet"; "sunny" -> "Sunny"; "windy", "windy-variant" -> "Windy"
        else -> c.replaceFirstChar { it.uppercase() }
    }
    fun glyph(c: String) = when (c) {
        "sunny" -> "☀"; "clear-night" -> "☾"; "partlycloudy" -> "⛅"; "cloudy", "fog" -> "☁"
        "rainy", "pouring" -> "☂"; "lightning", "lightning-rainy" -> "⚡"; "snowy", "snowy-rainy", "hail" -> "❄"
        "windy", "windy-variant" -> "≋"; else -> "☁"
    }
}
