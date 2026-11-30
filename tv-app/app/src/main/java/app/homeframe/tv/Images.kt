package app.homeframe.tv

import android.content.Context
import coil.imageLoader
import coil.request.ImageRequest
import coil.size.Precision
import kotlin.math.roundToInt

/**
 * Posters and covers, requested at the size they are drawn (MOT-9: at most ~1.1x, the focus
 * zoom). Preloading and drawing build the same request, so a preloaded picture is a memory-cache
 * hit when its row or pane appears: drawn in the first frame, no fade, no decode.
 *
 * Before (2026-11-26) the preloads had no size, so Coil decoded and kept every poster at its
 * full size and the rows drew those big bitmaps scaled down; and the Playlists pane's covers
 * were fetched only when the pane opened, then faded in over the app-wide 1.5 s crossfade.
 */
object Images {
    /** Design units (the 1920x1080 canvas, DesignCanvas) to pixels on this TV. */
    private fun px(ctx: Context, units: Int): Int {
        val m = ctx.resources.displayMetrics
        return (units * maxOf(m.widthPixels, m.heightPixels) / 1920f).roundToInt().coerceAtLeast(1)
    }

    /** A Plex row's poster (112 x 168 units, zoomed 1.1x when highlighted). */
    fun poster(ctx: Context, url: String): ImageRequest = ImageRequest.Builder(ctx).data(url)
        .size(px(ctx, POSTER_W), px(ctx, POSTER_H)).precision(Precision.INEXACT).build()

    /** A playlist / album cover (up to 190 units square, zoomed 1.06x when highlighted). */
    fun cover(ctx: Context, url: String): ImageRequest = ImageRequest.Builder(ctx).data(url)
        .size(px(ctx, COVER), px(ctx, COVER)).precision(Precision.INEXACT).build()

    fun preloadPosters(ctx: Context, urls: Collection<String>) = urls.forEach { ctx.imageLoader.enqueue(poster(ctx, it)) }
    fun preloadCovers(ctx: Context, urls: Collection<String>) = urls.forEach { ctx.imageLoader.enqueue(cover(ctx, it)) }

    const val POSTER_W = 124
    const val POSTER_H = 186
    const val COVER = 204
}
