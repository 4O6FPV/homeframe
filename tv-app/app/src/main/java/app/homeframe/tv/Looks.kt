package app.homeframe.tv

import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.text.font.Font
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import kotlinx.serialization.Serializable

/*
 * The screens' themes (the server's themes/tv.py `world`) as this app wears them.
 *
 * One object, [Look], carries every color, face and rhythm the screens draw with. Its
 * defaults are today's literals, so with no `world` in the bundle (an older server, or no
 * theme library) [lookFor] returns exactly the look the app always had: nothing moves.
 *
 * With a world, the theme's `window` axis decides how much of it the TV takes:
 *  - "photos" (Artifact, Bloom, Cinema: the house's own look): the photo, its scrims, the
 *    glass and today's text and attention colors stay. The theme gives the accent (focus
 *    rings, active fills), the faces, the menus' sheet color and the motion, each only when
 *    it reads on the dark glass (a light theme's day accent is taken from its dark stage).
 *  - "theme": no photo; the theme's ground, cards, ink, accent, alert and ok, its radius,
 *    type scale, focus ring and motion. Screens that draw over media of their own (the film
 *    backdrop, cameras, music mode, the morning sky, the night board) wear [Look.media]:
 *    on-media white over their dark grounds, with the theme's accent and faces.
 */

@Serializable data class WorldStage(
    val bg: String = "", val bg2: String = "", val surface: String = "", val surface2: String = "",
    val raised: String = "", val ink: String = "", val dim: String = "", val accent: String = "",
    val accent_ink: String = "", val accent_text: String = "", val alert: String = "", val alert_ink: String = "",
    val ok: String = "", val border: String = "", val field1: String = "", val field2: String = "",
    val hues: Map<String, String> = emptyMap(), val dark: Boolean = true,
)
@Serializable data class WorldFonts(val body: String = "", val display: String = "", val display_weight: Int = 400)
@Serializable data class WorldRadius(val tile: Float = 20f, val large: Float = 22f, val small: Float = 16f, val chip: Float = 12f)
@Serializable data class WorldTv(val type_scale: Float = 1.25f, val focus_ring: Float = 3f, val density: String = "spacious")
@Serializable data class World(
    val v: Int = 1, val id: String = "", val name: String = "", val season: String? = null,
    val stages: Map<String, WorldStage> = emptyMap(), val fonts: WorldFonts = WorldFonts(),
    val radius: WorldRadius = WorldRadius(), val motion: String = "calm",
    val axes: Map<String, String> = emptyMap(), val tv: WorldTv = WorldTv(),
) {
    val window get() = axes["window"] ?: "photos"
}

val Inter = FontFamily(Font(R.font.inter_300, FontWeight.Light), Font(R.font.inter_400, FontWeight.Normal),
    Font(R.font.inter_500, FontWeight.Medium))

/**
 * The themes' faces (frontend/runtime/fonts, instanced to static TTFs at 300-700): every
 * weight a theme asks for is a real instance, never a weight Android fakes by smearing the
 * outline (Clear's 700 figures, Artifact's and Playroom's 600).
 */
object Faces {
    private val WEIGHTS = listOf(FontWeight.Light, FontWeight.Normal, FontWeight.Medium, FontWeight.SemiBold, FontWeight.Bold)
    private val RES: Map<String, IntArray> = mapOf(
        "geist" to intArrayOf(R.font.geist_300, R.font.geist_400, R.font.geist_500, R.font.geist_600, R.font.geist_700),
        "geist-mono" to intArrayOf(R.font.geist_mono_300, R.font.geist_mono_400, R.font.geist_mono_500, R.font.geist_mono_600, R.font.geist_mono_700),
        "plus-jakarta-sans" to intArrayOf(R.font.plus_jakarta_300, R.font.plus_jakarta_400, R.font.plus_jakarta_500, R.font.plus_jakarta_600, R.font.plus_jakarta_700),
        "newsreader" to intArrayOf(R.font.newsreader_300, R.font.newsreader_400, R.font.newsreader_500, R.font.newsreader_600, R.font.newsreader_700),
        "atkinson-hyperlegible-next" to intArrayOf(R.font.atkinson_300, R.font.atkinson_400, R.font.atkinson_500, R.font.atkinson_600, R.font.atkinson_700),
        "fredoka" to intArrayOf(R.font.fredoka_300, R.font.fredoka_400, R.font.fredoka_500, R.font.fredoka_600, R.font.fredoka_700),
        "cormorant-garamond" to intArrayOf(R.font.cormorant_300, R.font.cormorant_400, R.font.cormorant_500, R.font.cormorant_600, R.font.cormorant_700),
    )
    private val byId: Map<String, FontFamily> by lazy {
        RES.mapValues { (_, ids) -> FontFamily(ids.mapIndexed { i, id -> Font(id, WEIGHTS[i]) }) }
    }
    /** A face the app has, else Inter (a face added to the server before the app knows it). */
    fun of(id: String): FontFamily = byId[id] ?: Inter
    fun known(id: String) = id in KNOWN
    val KNOWN: Set<String> get() = RES.keys
    /** The font resource of [id] nearest [weight] (300-700), for the plain Views (the slideshow); null: Inter's. */
    fun res(id: String, weight: Int): Int? = RES[id]?.let { it[weightIndex(weight)] }
    /** 300 -> 0 ... 700 -> 4, to the nearest instance. */
    fun weightIndex(w: Int): Int = ((w - 300 + 50) / 100).coerceIn(0, 4)
}

/**
 * Everything the screens draw with. The first six are the app's original theme (scrim
 * strength, text, accent, the light fill, the warm cast); every other field defaults to the
 * literal it replaced, so a Look built the old way draws exactly as before.
 */
data class Look(
    val scrim: Float, val text: Color, val sub: Color, val accent: Color, val surface: Color, val warm: Boolean,
    /** window "theme": the theme's paper instead of the photo (null: the photo). */
    val ground: Color? = null,
    /** A soft field of color over the ground (gradient surfaces), null: none. */
    val field: Color? = null,
    /** Text that was pure white (over the glass and the sheets). */
    val ink: Color = Color.White,
    /** Text and glyphs on a fill of [ink] or [text] (a focused pill). */
    val onInk: Color = Color.Black,
    /** Text on an [accent] fill. */
    val onAccent: Color = Color.Black,
    /** The accent as small text. */
    val accentText: Color = accent,
    /** The glass under the cards over the photo; the theme's card on its own ground. */
    val card: Color? = null,
    val cardFocused: Color = Color.Black.copy(alpha = .45f),
    val edge: Color? = null,
    /** Menus and dialogs (Lights, Sleep, the editor's pickers, Announce) in the theme's card
     *  color (null: each keeps its own literal); see [sheet]. */
    val sheetTint: Color? = null,
    /** Banners and the alert chips, and a focused chip. */
    val chip: Color = Color(0xE6141820),
    val chipFocused: Color = Color(0xF21C2230),
    /** "Needs a look" (hub offline, a low car, packages): the app's amber. */
    val attention: Color = Color(0xFFFFC266),
    val ok: Color = Color(0xFF7BD88F),
    /** An alarm, weather, smoke or leak chip. */
    val alarm: Color = Color(0xFFFF8A65),
    /** Lights that are on (the Lights button's glow, a lit row, a brightness bar). */
    val lamp: Color = Color(0xFFFFD27A),
    val lampGlow: Color = Color(0xFFFFC870),
    /** Rain chances on the weather screen. */
    val rain: Color = Color(0xFF8CC8FF),
    /** The theme's own ground: veils and shades are drawn in its paper, not black. */
    val themed: Boolean = false,
    /** The focus ring's least width in dp (0: each ring keeps its own width). */
    val ringMin: Float = 0f,
    val font: FontFamily = Inter,
    val display: FontFamily = Inter,
    val figureWeight: FontWeight = FontWeight.Light,
    /** Durations multiply by this; [lift] false: fades only, nothing slides or grows. */
    val motion: Float = 1f,
    val lift: Boolean = true,
    /** Corner radii multiply by this (the theme's tile radius over the app's 20). */
    val radius: Float = 1f,
    /** Text sizes multiply by this (the theme's TV type scale over the default 1.25). */
    val typeScale: Float = 1f,
    /** The same look for a screen over media of its own (see the file's note). */
    val mediaLook: Look? = null,
    /** The theme's TV arrangement for the Frame layout (grid, hero, dense, shelf, roomy); see [TvArrangement]. */
    val layout: String = "grid",
    /** The resting and night faces the theme asks for (dimmed, clock, photo, ambient). */
    val restFace: String = "clock",
    val nightFace: String = "dimmed",
) {
    /** For screens and pieces that draw over their own dark media. */
    val media: Look get() = mediaLook ?: this
    /** A menu's or dialog's ground: [literal] (today's), or the theme's card at the literal's opacity. */
    fun sheet(literal: Color): Color = sheetTint?.copy(alpha = literal.alpha) ?: literal
    /** A focus ring: the theme's width when it is wider than this ring's own. */
    fun ring(width: Dp): Dp = if (ringMin > width.value) ringMin.dp else width
    /** A full-screen veil under a screen's content: black over the photo, paper on the theme's ground. */
    fun veil(alpha: Float): Color = if (themed && ground != null) ground.copy(alpha = maxOf(alpha, .94f)) else Color.Black.copy(alpha = alpha)
    /** A dark wash behind a control over the photo; the theme's card on its own ground. */
    fun shade(alpha: Float): Color = if (themed) (card ?: surface) else Color.Black.copy(alpha = alpha)
    /** A corner radius, scaled to the theme's. */
    fun r(dp: Int): Dp = (dp * radius).dp
    /** A duration, at the theme's pace. */
    fun ms(millis: Int): Int = (millis * motion).toInt()
    /** This look holding still (the device's "Remove animations", [ReduceMotion]): nothing slides,
     *  lifts or grows, and its own durations are nothing. */
    fun still(): Look = copy(lift = false, motion = 0f, mediaLook = mediaLook?.copy(lift = false, motion = 0f, mediaLook = null))
}

/** The app's original four looks, unchanged (frost, warm, mono, night). */
fun legacyLook(theme: String, accentHex: String, parse: (String) -> Color?): Look {
    val accent = parse(accentHex) ?: Color.White
    return when (theme) {
        "frost" -> Look(0.35f, Color.White.copy(alpha = .95f), Color.White.copy(alpha = .75f), accent, Color.White.copy(alpha = .22f), false)
        "warm" -> Look(0.55f, Color(0xFFFFF4E6).copy(alpha = .92f), Color(0xFFFFE2C2).copy(alpha = .7f),
            if (accentHex.equals("#FFFFFF", true)) Color(0xFFFFB86B) else accent, Color(0xFFFFD9B0).copy(alpha = .14f), true)
        "mono" -> Look(0.8f, Color.White, Color.White.copy(alpha = .6f), accent, Color.White.copy(alpha = .12f), false)
        else -> Look(0.55f, Color.White.copy(alpha = .9f), Color.White.copy(alpha = .65f), accent, Color.White.copy(alpha = .14f), false)
    }
}

/** The Android color parser the app always used for the TV's own accent ("#RRGGBB", names). */
private fun androidColor(s: String): Color? = runCatching { Color(android.graphics.Color.parseColor(s)) }.getOrNull()

/**
 * The TV's own accent, when it has one. "#FFFFFF" (the default) means none: the theme's
 * accent wins. Any other color is the TV's explicit choice and wins over the theme's
 * (the admin's TV editor says which is in use).
 */
fun ownAccent(cfg: TvConfig): Color? =
    cfg.accent.takeUnless { it.isBlank() || it.equals("#FFFFFF", true) || it.equals("white", true) }
        ?.let { ThemeColor.parse(it).takeIf { _ -> it.length == 7 } ?: androidColor(it) }

fun lookFor(cfg: TvConfig, world: World?, stage: String = "day"): Look =
    themedLook(legacyLook(cfg.theme, cfg.accent, ::androidColor), world, stage, ownAccent(cfg))

object ThemeColor {
    /** The server's CSS hex: #rrggbb or #rrggbbaa (alpha last, unlike Android's). */
    fun parse(s: String?): Color? {
        if (s == null || !s.startsWith("#")) return null
        val h = s.substring(1)
        if (h.length != 6 && h.length != 8) return null
        val v = h.toLongOrNull(16) ?: return null
        val rgb = if (h.length == 6) v else v shr 8
        val a = if (h.length == 6) 0xFF else (v and 0xFF)
        return Color(((a shl 24) or rgb).toInt())
    }
    fun contrast(a: Color, b: Color): Float {
        val la = a.luminance() + .05f; val lb = b.luminance() + .05f
        return maxOf(la, lb) / minOf(la, lb)
    }
}

/** The pace of each motion personality, against the app's own (calm) durations. */
fun motionOf(m: String): Pair<Float, Boolean> = when (m) {
    "snappy" -> .6f to true
    "minimal" -> .75f to false
    else -> 1f to true
}

/** A theme's display weight as the nearest instance the app bundles (Faces: 300-700). */
fun weightOf(w: Int): FontWeight = listOf(FontWeight.Light, FontWeight.Normal, FontWeight.Medium, FontWeight.SemiBold, FontWeight.Bold)[Faces.weightIndex(w)]

/**
 * [base] (the TV's legacy look) as the theme [world] has it at [stage] ("day" or "evening":
 * the TV follows the sun). See the file's note for what each window takes.
 */
fun themedLook(base: Look, world: World?, stage: String, own: Color? = null): Look {
    if (world == null || world.stages.isEmpty()) return base
    val (pace, lift) = motionOf(world.motion)
    val font = Faces.of(world.fonts.body)
    val display = Faces.of(world.fonts.display.ifEmpty { world.fonts.body })
    val p = ThemeColor::parse
    // Over the photo: the stage now if its ground is dark, else the theme's dark stage.
    val darkStage = listOf(stage, "evening", "night", "day", "resting").map { world.stages[it] }
        .firstOrNull { it != null && it.dark }
    val figure = weightOf(world.fonts.display_weight)
    val layout = world.axes["layout"] ?: "grid"
    val faces = { l: Look -> l.copy(layout = layout, restFace = world.axes["rest_face"] ?: "clock", nightFace = world.axes["night_face"] ?: "dimmed") }
    val media = darkStage?.let { s ->
        val accent = own ?: p(s.accent)?.takeIf { ThemeColor.contrast(it, Color.Black) >= 3f } ?: base.accent
        val onAccent = if (ThemeColor.contrast(Color.Black, accent) >= 4.5f) Color.Black else p(s.accent_ink) ?: Color.Black
        val surface = p(s.surface)
        base.copy(
            accent = accent, accentText = accent, onAccent = onAccent,
            sheetTint = surface,
            font = font, display = display, figureWeight = figure, motion = pace, lift = lift,
        ).let(faces)
    } ?: faces(base.copy(font = font, display = display, figureWeight = figure, motion = pace, lift = lift,
        accent = own ?: base.accent, accentText = own ?: base.accentText))
    if (world.window != "theme") return media.copy(mediaLook = media)
    val s = world.stages[stage] ?: world.stages["day"] ?: return media.copy(mediaLook = media)
    val ground = p(s.bg) ?: return media.copy(mediaLook = media)
    val ink = p(s.ink) ?: return media.copy(mediaLook = media)
    val card = p(s.surface) ?: ground
    val raised = p(s.raised) ?: card
    val accent = own ?: p(s.accent) ?: media.accent
    // The TV's own accent on the theme's ground: its own ink, and as text only where it reads.
    val ownInk = own?.let { if (ThemeColor.contrast(Color.Black, it) >= ThemeColor.contrast(Color.White, it)) Color.Black else Color.White }
    val ownText = own?.takeIf { ThemeColor.contrast(it, ground) >= 4.5f }
    val dim = p(s.dim) ?: ink.copy(alpha = .7f)
    return Look(
        scrim = 0f, text = ink, sub = dim, accent = accent, surface = p(s.surface2) ?: card, warm = false,
        ground = ground,
        field = if (world.axes["surface"] == "gradient") p(s.field1) else null,
        ink = ink, onInk = ground, onAccent = ownInk ?: p(s.accent_ink) ?: ground,
        accentText = ownText ?: p(s.accent_text) ?: accent,
        card = card, cardFocused = raised, edge = p(s.border) ?: ink.copy(alpha = .12f),
        sheetTint = raised, chip = card.copy(alpha = .97f), chipFocused = raised,
        attention = p(s.alert) ?: base.attention, ok = p(s.ok) ?: base.ok, alarm = p(s.alert) ?: base.alarm,
        lamp = p(s.hues["light"]) ?: base.lamp, lampGlow = p(s.hues["light"]) ?: base.lampGlow,
        rain = p(s.accent_text) ?: accent,
        themed = true,
        ringMin = world.tv.focus_ring,
        font = font, display = display, figureWeight = figure,
        motion = pace, lift = lift,
        radius = (world.radius.tile / 20f).coerceIn(0f, 1.6f),
        typeScale = (world.tv.type_scale / 1.25f).coerceIn(.9f, 1.25f),
        mediaLook = media,
        layout = layout, restFace = media.restFace, nightFace = media.nightFace,
    )
}

/**
 * How the Frame layout arranges Home for the theme's TV layout. Panel and Minimal are a TV's
 * own explicit choice and keep their arrangement; Frame (the default) follows the theme.
 *  - grid: as the app always was.
 *  - hero: the clock is the headline (the big clock), fewer people cards, more air.
 *  - dense: more on screen (eight people, tighter gaps).
 *  - shelf: the app row is the shelf: bigger tiles, a gentler 6 % lift, a 3 dp ring.
 *  - roomy: fewer, larger things (three people, wider gaps).
 */
data class TvArrangement(
    val bigClock: Boolean = false, val people: Int = 5, val gap: Int = 28, val gapSmall: Int = 14,
    val tileScale: Float = 1f, val tileLift: Float = 1.1f, val tileRing: Float = 2f, val rowGap: Int = 14,
) {
    companion object {
        fun of(layout: String, tvLayout: String): TvArrangement = if (tvLayout != "frame") TvArrangement(people = if (tvLayout == "panel") 8 else 5)
        else when (layout) {
            "hero" -> TvArrangement(bigClock = true, people = 4, gap = 36, gapSmall = 18)
            "dense" -> TvArrangement(people = 8, gap = 18, gapSmall = 10)
            "shelf" -> TvArrangement(tileScale = 1.25f, tileLift = 1.06f, tileRing = 3f, rowGap = 20)
            "roomy" -> TvArrangement(people = 3, gap = 40, gapSmall = 22, rowGap = 24)
            else -> TvArrangement()
        }
    }
}

/**
 * How big this TV draws its words (#133): the TV's own "Text size" (its config's `text_scale`,
 * from its Settings screen or the admin), times the theme's TV type scale, times the text
 * size the device itself asks for (Android's font scale: Settings, Accessibility, Text
 * scaling on Google TV), so somebody who made the TV's text bigger does not have to ask twice,
 * as a phone's board does (frontend runtime/text-size.js). The device can only make it
 * bigger: a TV's words never go under its own standard. Capped at [MAX], the most the app's
 * own two settings could already reach, which the 1920x1080 grid is laid out for: past it
 * one-line labels would mostly be ellipses.
 */
object TextScale {
    const val MAX = 1.75f
    fun of(own: Float, theme: Float, device: Float): Float {
        val os = if (device.isNaN()) 1f else device.coerceIn(1f, 2f)
        return (own.coerceIn(.9f, 1.4f) * theme * os).coerceAtMost(MAX)
    }
}

/** The look the screens below were given, for pieces that take no `look` (T, Enter). */
val LocalLook = staticCompositionLocalOf { legacyLook("night", "#FFFFFF") { null } }
