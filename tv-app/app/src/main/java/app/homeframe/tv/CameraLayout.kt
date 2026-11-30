package app.homeframe.tv

import kotlin.math.floor

/*
 * How the camera screen lays out its tiles, without Compose so it can be tested: which
 * tiles go on which page, how many columns and rows a page's tiles take to be as big as
 * the screen allows, and where the D-pad goes from each tile.
 */

/** The most tiles on one page: past this the tiles get too small to read across a room. */
const val CAMS_PER_PAGE = 6

/** One tile of the camera grid: a camera, or the recent-activity summary. */
sealed interface CamTile {
    val key: String
    data class Camera(val name: String) : CamTile { override val key get() = name }
    data object Activity : CamTile { override val key get() = "\u0000activity" }
}

/**
 * The pages of the grid: the cameras in order (favourites first: the hub sends them so),
 * at most [perPage] tiles a page, and the recent-activity tile last, on the last page.
 *
 * Last, not first: the cameras are what the screen is opened for, so they take the first
 * and biggest places and a TV's favourites are all on page 1; the activity tile is a
 * summary of the same cameras, read after them. It also keeps every camera where it was
 * whether or not Frigate has seen anything lately.
 */
fun camPages(cams: List<String>, perPage: Int = CAMS_PER_PAGE, activity: Boolean = true): List<List<CamTile>> {
    val tiles = cams.map { CamTile.Camera(it) } + if (activity && cams.isNotEmpty()) listOf(CamTile.Activity) else emptyList()
    return tiles.chunked(perPage.coerceAtLeast(1)).ifEmpty { listOf(emptyList()) }
}

/** [cols] x [rows] tiles, each [tileW] x [tileH], in the units the space was given in. */
data class CamGrid(val cols: Int, val rows: Int, val tileW: Float, val tileH: Float)

/**
 * The columns and rows that make [count] tiles of [aspect] (width / height) as big as
 * they can be in [w] x [h], with [gap] between them. Every candidate fits both ways by
 * construction, so nothing is ever clipped; a tie goes to fewer columns.
 */
fun gridFor(count: Int, w: Float, h: Float, gap: Float, aspect: Float = 16f / 9f): CamGrid {
    if (count <= 0 || w <= 0f || h <= 0f) return CamGrid(1, 1, 0f, 0f)
    var best = CamGrid(1, count, 0f, 0f)
    for (cols in 1..count) {
        val rows = (count + cols - 1) / cols
        // A column count that leaves a whole row empty is the same grid with a hole in it.
        if (rows * cols - count >= cols) continue
        val byWidth = (w - gap * (cols - 1)) / cols
        val byHeight = (h - gap * (rows - 1)) / rows * aspect
        val tileW = floor(minOf(byWidth, byHeight))
        if (tileW > best.tileW) best = CamGrid(cols, rows, tileW, floor(tileW / aspect))
    }
    return best
}

/** Where focus is: tile [index] of page [page]. */
data class CamSpot(val page: Int, val index: Int)

enum class CamMove { LEFT, RIGHT, UP, DOWN }

/**
 * Where a D-pad press goes from [at], given each page's tile count [sizes] and column
 * count [cols]. Inside a page it moves to the next tile that way (onto the last tile of a
 * shorter row). Past the last column or row it turns to the next page, at the same row
 * or column; past the first, the previous page. At the very first and last tile it holds,
 * as Android TV's own grids do: wrapping round would lose your place.
 */
fun moveFocus(at: CamSpot, dir: CamMove, sizes: List<Int>, cols: List<Int>): CamSpot {
    val p = at.page
    val n = sizes.getOrElse(p) { 0 }
    if (n == 0) return at
    val c = cols[p].coerceAtLeast(1)
    val i = at.index.coerceIn(0, n - 1)
    val row = i / c
    val col = i % c
    val rows = (n + c - 1) / c
    fun rowsOf(q: Int) = (sizes[q] + cols[q].coerceAtLeast(1) - 1) / cols[q].coerceAtLeast(1)
    fun cell(q: Int, r: Int, k: Int): Int {
        val cq = cols[q].coerceAtLeast(1)
        val rr = r.coerceIn(0, rowsOf(q) - 1)
        return minOf(rr * cq + k.coerceIn(0, cq - 1), sizes[q] - 1)
    }
    val next = p + 1 < sizes.size && sizes[p + 1] > 0
    val prev = p > 0 && sizes[p - 1] > 0
    return when (dir) {
        CamMove.RIGHT -> when {
            col < c - 1 && i + 1 < n -> CamSpot(p, i + 1)
            next -> CamSpot(p + 1, cell(p + 1, row, 0))
            else -> CamSpot(p, i)
        }
        CamMove.LEFT -> when {
            col > 0 -> CamSpot(p, i - 1)
            prev -> CamSpot(p - 1, cell(p - 1, row, cols[p - 1] - 1))
            else -> CamSpot(p, i)
        }
        CamMove.DOWN -> when {
            row + 1 < rows -> CamSpot(p, cell(p, row + 1, col))
            next -> CamSpot(p + 1, cell(p + 1, 0, col))
            else -> CamSpot(p, i)
        }
        CamMove.UP -> when {
            row > 0 -> CamSpot(p, i - c)
            prev -> CamSpot(p - 1, cell(p - 1, rowsOf(p - 1) - 1, col))
            else -> CamSpot(p, i)
        }
    }
}

/** A TV's favourite cameras after OK is held on [camera]: added last, or taken out. */
/** Up from the top row of the first page has no tile to go to: it leaves the grid for the
 *  header above (the favourite button), instead of doing nothing. */
fun upLeavesGrid(at: CamSpot, sizes: List<Int>, cols: List<Int>): Boolean =
    sizes.getOrElse(at.page) { 0 } > 0 && moveFocus(at, CamMove.UP, sizes, cols) == at

/** The header's favourite button, naming the camera it acts on (CMP-5: a verb and its object). */
fun favoriteLabel(camera: String, favorite: Boolean): String =
    if (favorite) "★  Remove $camera from favourites" else "☆  Add $camera to favourites"

fun toggleFavorite(favorites: List<String>, camera: String): List<String> =
    if (camera in favorites) favorites - camera else favorites + camera
