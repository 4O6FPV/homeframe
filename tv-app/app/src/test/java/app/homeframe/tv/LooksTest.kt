package app.homeframe.tv

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

/** The screens' themes on the TV (Looks.kt): no world draws as before; each window takes what it should. */
class LooksTest {
    private val hex: (String) -> Color? = ThemeColor::parse
    private val night = legacyLook("night", "#FFFFFF", hex)

    // Bloom as the server sends it (themes/tv.py), trimmed to what the mapping reads.
    private val plum = WorldStage(bg = "#0d070e", bg2 = "#130b14", surface = "#1a1019", surface2 = "#241823",
        raised = "#1f141e", ink = "#f2ebf1", dim = "#ad9fab", accent = "#f08fb8", accent_ink = "#1c0c16",
        accent_text = "#f08fb8", alert = "#f78a7b", alert_ink = "#1c0c16", ok = "#7ed3a5", border = "#f2ebf11c",
        field1 = "#f08fb81a", hues = mapOf("light" to "#f2b54b"), dark = true)
    private val bloom = World(id = "bloom", stages = mapOf("day" to plum, "evening" to plum, "night" to plum, "resting" to plum),
        fonts = WorldFonts("geist", "geist", 300), radius = WorldRadius(tile = 20f), motion = "calm",
        axes = mapOf("window" to "photos", "surface" to "gradient"))
    private val paper = WorldStage(bg = "#fcfcfc", surface = "#ffffff", surface2 = "#f0f0f0", raised = "#fafafa",
        ink = "#0a0a0a", dim = "#4a4a4a", accent = "#1f3f8f", accent_ink = "#ffffff", accent_text = "#1f3f8f",
        alert = "#a3001b", ok = "#005c33", border = "#0a0a0a33", hues = mapOf("light" to "#7a4a00"), dark = false)
    private val clear = World(id = "clear", stages = mapOf("day" to paper, "evening" to plum.copy(accent = "#9fb6ff")),
        fonts = WorldFonts("atkinson-hyperlegible-next", "atkinson-hyperlegible-next", 600), radius = WorldRadius(tile = 12f),
        motion = "minimal", axes = mapOf("window" to "theme", "surface" to "solid"), tv = WorldTv(type_scale = 1.35f, focus_ring = 4f))

    @Test fun noWorldIsTodaysLookExactly() {
        val look = themedLook(night, null, "day")
        assertSame(night, look)
        assertEquals(Color(0xF2141820), look.sheet(Color(0xF2141820)))
        assertEquals(Color(0xFFFFC266), look.attention)
        assertEquals(Color.White, look.ink)
        assertEquals(Color.Black, look.onInk)
        assertEquals(Color.Black.copy(alpha = .6f), look.veil(.6f))
        assertEquals(Color.Black.copy(alpha = .3f), look.shade(.3f))
        assertEquals(2.dp, look.ring(2.dp))
        assertEquals(20.dp, look.r(20))
        assertEquals(320, look.ms(320))
        assertEquals(Inter, look.font)
        assertNull(look.ground)
        assertSame(look, look.media)
        // an empty world (no stages) is no world
        assertSame(night, themedLook(night, World(), "day"))
    }

    @Test fun theLegacyLooksAreUnchanged() {
        assertEquals(.55f, night.scrim)
        assertEquals(Color.White.copy(alpha = .9f), night.text)
        val warm = legacyLook("warm", "#FFFFFF", hex)
        assertEquals(Color(0xFFFFB86B), warm.accent)
        assertTrue(warm.warm)
        assertEquals(.35f, legacyLook("frost", "#FFFFFF", hex).scrim)
        assertEquals(.8f, legacyLook("mono", "#FFFFFF", hex).scrim)
    }

    @Test fun photosWindowKeepsThePhotoAndTodaysColours() {
        val look = themedLook(night, bloom, "day")
        // the photo, its scrims, the glass, today's text and attention colors stay
        assertNull(look.ground)
        assertFalse(look.themed)
        assertEquals(night.scrim, look.scrim)
        assertEquals(night.text, look.text)
        assertEquals(night.sub, look.sub)
        assertEquals(night.surface, look.surface)
        assertEquals(Color.White, look.ink)
        assertNull(look.card)
        assertEquals(Color(0xFFFFC266), look.attention)
        assertEquals(Color(0xE6141820), look.chip)
        assertEquals(Color.Black.copy(alpha = .6f), look.veil(.6f))
        assertEquals(2.dp, look.ring(2.dp))
        assertEquals(1f, look.typeScale)
        // the theme's accent (rose), its face and its card under the menus
        assertEquals(Color(0xFFF08FB8), look.accent)
        assertEquals(Color.Black, look.onAccent)            // rose reads black on it, as white did
        assertEquals(Faces.of("geist"), look.font)
        assertEquals(Color(0xFF1A1019).copy(alpha = Color(0xF2141820).alpha), look.sheet(Color(0xF2141820)))
        assertEquals(1f, look.motion)
    }

    @Test fun aDarkAccentNeverRingsTheDarkGlass() {
        val dull = bloom.copy(stages = bloom.stages.mapValues { it.value.copy(accent = "#202020") })
        assertEquals(night.accent, themedLook(night, dull, "day").accent)
    }

    @Test fun aLightThemeOverThePhotoTakesItsDarkStage() {
        val artifact = bloom.copy(stages = mapOf("day" to paper, "evening" to plum))
        val look = themedLook(night, artifact, "day")
        assertNull(look.ground)
        assertEquals(Color(0xFFF08FB8), look.accent)           // the evening's, not the day's navy
    }

    @Test fun themeWindowDrawsTheThemesGround() {
        val look = themedLook(night, clear, "day")
        assertTrue(look.themed)
        assertEquals(Color(0xFFFCFCFC), look.ground)
        assertNull(look.field)
        assertEquals(Color(0xFF0A0A0A), look.text)
        assertEquals(Color(0xFF0A0A0A), look.ink)
        assertEquals(Color(0xFFFCFCFC), look.onInk)
        assertEquals(Color(0xFF4A4A4A), look.sub)
        assertEquals(Color(0xFF1F3F8F), look.accent)
        assertEquals(Color.White, look.onAccent)
        assertEquals(Color(0xFFFFFFFF), look.card)
        assertEquals(Color(0xFFA3001B), look.attention)
        assertEquals(Color(0xFF005C33), look.ok)
        assertEquals(Color(0xFF7A4A00), look.lamp)
        assertEquals(0f, look.scrim)
        // Clear: a 4 px ring at least, fades only, type x1.35 over the TV's 1.25
        assertEquals(4.dp, look.ring(2.dp))
        assertEquals(4.dp, look.ring(3.dp))
        assertEquals(6.dp, look.ring(6.dp))
        assertFalse(look.lift)
        assertEquals(.75f, look.motion)
        assertEquals(1.08f, look.typeScale, .001f)
        assertEquals(12.dp, look.r(20))
        // veils and shades are the paper and the card, never black on a light theme
        assertEquals(Color(0xFFFCFCFC).copy(alpha = .94f), look.veil(.6f))
        assertEquals(Color(0xFFFFFFFF), look.shade(.3f))
        // over media of its own (a film's backdrop, music mode): white on dark, the theme's dark accent
        val media = look.media
        assertNull(media.ground)
        assertEquals(Color.White, media.ink)
        assertEquals(night.text, media.text)
        assertEquals(Color(0xFF9FB6FF), media.accent)
    }

    @Test fun themeWindowFollowsTheSun() {
        val day = themedLook(night, clear, "day")
        val evening = themedLook(night, clear, "evening")
        assertNotEquals(day.ground, evening.ground)
        assertEquals(Color(0xFF0D070E), evening.ground)
    }

    @Test fun aGradientSurfaceGetsItsField() {
        val look = themedLook(night, bloom.copy(axes = mapOf("window" to "theme", "surface" to "gradient")), "day")
        assertEquals(ThemeColor.parse("#f08fb81a"), look.field)
    }

    @Test fun cssHexHasItsAlphaLast() {
        assertEquals(Color(0xFF112233), ThemeColor.parse("#112233"))
        assertEquals(Color(0x44112233), ThemeColor.parse("#11223344"))
        assertNull(ThemeColor.parse("112233"))
        assertNull(ThemeColor.parse("#12345"))
        assertNull(ThemeColor.parse("#zzzzzz"))
        assertNull(ThemeColor.parse(""))
    }

    @Test fun motionPersonalities() {
        assertEquals(1f to true, motionOf("calm"))
        assertEquals(.6f to true, motionOf("snappy"))
        assertEquals(.75f to false, motionOf("minimal"))
        assertEquals(1f to true, motionOf("unknown"))
    }

    @Test fun everyShippedFaceIsBundledAndAnUnknownOneIsInter() {
        for (id in listOf("geist", "geist-mono", "plus-jakarta-sans", "newsreader", "atkinson-hyperlegible-next",
            "fredoka", "cormorant-garamond")) assertTrue(id, Faces.known(id) && Faces.of(id) != Inter)
        assertEquals(Inter, Faces.of("comic-sans"))
    }

    @Test fun theBundleCarriesTheWorld() {
        val b = json.decodeFromString<Bundle>("""{"config":{},"world":{"v":1,"id":"clear","season":null,
            "stages":{"day":{"bg":"#fcfcfc","ink":"#0a0a0a","hues":{"light":"#7a4a00"},"dark":false,"future":1}},
            "fonts":{"body":"atkinson-hyperlegible-next","display":"atkinson-hyperlegible-next","display_weight":600},
            "radius":{"tile":12,"large":14,"small":10,"chip":8},"motion":"minimal",
            "axes":{"window":"theme","chrome":"outlined"},"tv":{"type_scale":1.35,"focus_ring":4,"density":"spacious"}}}""")
        val w = b.world!!
        assertEquals("theme", w.window)
        assertEquals("#fcfcfc", w.stages["day"]!!.bg)
        assertEquals(4f, w.tv.focus_ring)
        assertNull(json.decodeFromString<Bundle>("{}").world)
    }

    @Test fun theThemesAccentWinsUnlessTheTvHasItsOwn() {
        // "#FFFFFF" (the default) is none: the theme's accent
        assertNull(ownAccent(TvConfig(accent = "#FFFFFF")))
        assertNull(ownAccent(TvConfig(accent = "#ffffff")))
        assertNull(ownAccent(TvConfig(accent = "")))
        assertEquals(Color(0xFF3366FF), ownAccent(TvConfig(accent = "#3366FF")))
        // any other color is the TV's own and wins over the photo theme's and the theme window's
        val own = Color(0xFF3366FF)
        assertEquals(own, themedLook(night, bloom, "day", own).accent)
        val onClear = themedLook(night, clear, "day", own)
        assertEquals(own, onClear.accent)
        assertEquals(Color.White, onClear.onAccent)            // white reads on that blue, black does not
        assertEquals(own, onClear.accentText)                  // and it reads on Clear's paper as text
        // a pale own accent is not used as text on a pale ground: the theme's accent text stays
        val pale = Color(0xFFFFF0A0)
        assertEquals(Color(0xFF1F3F8F), themedLook(night, clear, "day", pale).accentText)
        assertEquals(Color.Black, themedLook(night, clear, "day", pale).onAccent)
    }

    @Test fun everyDisplayWeightIsARealInstance() {
        assertEquals(androidx.compose.ui.text.font.FontWeight.Light, weightOf(300))
        assertEquals(androidx.compose.ui.text.font.FontWeight.Normal, weightOf(400))
        assertEquals(androidx.compose.ui.text.font.FontWeight.Medium, weightOf(500))
        assertEquals(androidx.compose.ui.text.font.FontWeight.SemiBold, weightOf(600))
        assertEquals(androidx.compose.ui.text.font.FontWeight.Bold, weightOf(700))
        assertEquals(androidx.compose.ui.text.font.FontWeight.Bold, weightOf(800))
        assertEquals(0, Faces.weightIndex(200))
        // the face's 600 and 700 are bundled (no faux bold)
        assertEquals(R.font.atkinson_700, Faces.res("atkinson-hyperlegible-next", 700))
        assertEquals(R.font.fredoka_600, Faces.res("fredoka", 600))
        assertNull(Faces.res("inter", 400))
        // the figures wear the theme's weight over the photo too (Artifact's 600), and on its own ground (Clear's)
        assertEquals(androidx.compose.ui.text.font.FontWeight.SemiBold,
            themedLook(night, bloom.copy(fonts = WorldFonts("plus-jakarta-sans", "plus-jakarta-sans", 600)), "day").figureWeight)
        assertEquals(androidx.compose.ui.text.font.FontWeight.SemiBold, themedLook(night, clear, "day").figureWeight)
    }

    @Test fun frameFollowsTheThemesLayoutAndTheTvsOwnLayoutsKeepTheirs() {
        assertEquals(TvArrangement(), TvArrangement.of("grid", "frame"))
        assertTrue(TvArrangement.of("hero", "frame").bigClock)
        assertEquals(8, TvArrangement.of("dense", "frame").people)
        assertEquals(1.25f, TvArrangement.of("shelf", "frame").tileScale)
        assertEquals(1.06f, TvArrangement.of("shelf", "frame").tileLift)
        assertEquals(3, TvArrangement.of("roomy", "frame").people)
        // Panel and Minimal are the TV's own choice: the theme does not rearrange them
        assertEquals(TvArrangement(people = 8), TvArrangement.of("hero", "panel"))
        assertEquals(TvArrangement(), TvArrangement.of("shelf", "minimal"))
        // the look carries the axis and the faces
        val look = themedLook(night, clear.copy(axes = clear.axes + mapOf("layout" to "roomy", "night_face" to "clock")), "night")
        assertEquals("roomy", look.layout)
        assertEquals("clock", look.nightFace)
        assertEquals("roomy", look.media.layout)
    }

    @Test fun aWorldTheAppCannotReadDropsOnlyTheWorld() {
        val raw = """{"config": {"layout": "panel"}, "world": {"stages": {"day": {"hues": {"light": null}}}}}"""
        val b = decodeBundle(raw)
        assertEquals("panel", b?.config?.layout)
        assertNull(b?.world)
    }
}

/** How big the TV draws its words (Looks.kt TextScale, #133). */
class TextScaleTest {
    @Test fun aDeviceLeftAloneChangesNothing() {
        assertEquals(1f, TextScale.of(1f, 1f, 1f))
        assertEquals(1.24f, TextScale.of(1.24f, 1f, 1f))
        assertEquals(1.2f * 1.08f, TextScale.of(1.2f, 1.08f, 1f))
    }

    @Test fun theDevicesLargerTextMultiplies() {
        assertEquals(1.3f, TextScale.of(1f, 1f, 1.3f))
        assertEquals(1.12f * 1.3f, TextScale.of(1.12f, 1f, 1.3f))
    }

    @Test fun theDeviceNeverMakesItSmaller() {
        assertEquals(1f, TextScale.of(1f, 1f, .85f))
        assertEquals(1f, TextScale.of(1f, 1f, Float.NaN))
    }

    @Test fun cappedAtWhatTheGridIsLaidOutFor() {
        assertEquals(TextScale.MAX, TextScale.of(1.4f, 1.25f, 2f))
        assertEquals(TextScale.MAX, TextScale.of(1f, 1f, 2f))
        // the TV's own setting keeps its old limits
        assertEquals(1.4f, TextScale.of(3f, 1f, 1f))
        assertEquals(.9f, TextScale.of(.1f, 1f, 1f))
    }
}
