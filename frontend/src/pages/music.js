/**
 * Music — a surface, not a button.
 *
 * The v1 answer was a Search *action* inside a media detail screen: to put a
 * record on you tapped a speaker tile, waited for a screen, found the Search
 * button, waited for another screen, then typed. Five touches and two page
 * transitions before the keyboard, on hardware whose whole promise is "the
 * room's big three cost a single touch". Asked directly: "shouldn't our play
 * button really just be a static page on the media tab?"
 *
 * So this is a face. It renders as a card like anything else, and when a board
 * gives it the whole page it *is* the page — the Media tab on the desk is this
 * module full-bleed, with the search field standing, the room chips standing,
 * and results one tap from playing. Nothing is behind a sheet.
 *
 * ## Why a widget type and not a page kind
 *
 * A page kind would be a second way for a page to have content, and every
 * consumer of the first way — the packer, the band cap, the phase filter, the
 * room filter, the builder canvas, the layout audit — would need a branch for
 * it, in exchange for no expressive power the widget model does not already
 * have. "The whole Media tab can BE it" is, in the widget model, simply
 * authoring one `music` widget at the page's full width and height. That it
 * then drops its card chrome is a *presentation* fact this module works out for
 * itself (see `ownsPage`), so the renderer needs no concept of a full-bleed
 * widget either.
 *
 * ## Rooms: the board's, then the house's
 *
 * A board declares which players it is about (`media_players`). Those are the
 * chips that stand, in the order the board authored them, because that is the
 * room you are standing in. But grouping is deliberately NOT limited by the
 * scope: "from any room you can group speakers or ungroup speakers or play to
 * the whole house". So the rest of the house is one disclosure away, and
 * "Whole house" is a real button rather than a chore of pressing eight chips.
 */

import { createTile } from '../widgets/base.js';
import { isResting, onWake } from '../core/rest.js';
import { createMusicFace } from './music/face.js';
import { ownsPage } from './music/model.js';

export { createMusicFace } from './music/face.js';
export {
  FILTER_KINDS,
  KIND_LABELS,
  SEARCH_DEBOUNCE_MS,
  SHELF_LABELS,
  groupingNote,
  initialSelection,
  orderPlayers,
  ownsPage,
  partitionPlayers,
  subtitleFor,
} from './music/model.js';

/**
 * The widget. `system` rather than `entity`: it is about the board's speakers
 * rather than about one entity somebody picked, so it has no place in the
 * entity picker and no `supportedDomains` to declare.
 */
const musicWidget = {
  type: 'music',
  displayName: 'Music',
  category: 'system',
  description: 'Search the library and choose where it plays. Fills the page when it is alone on one.',
  // Wide and tall by default: this is a page, and authoring it at tile size is
  // almost never what somebody means.
  defaultSize: { w: 24, h: 14 },
  minSize: { w: 6, h: 6 },
  configSchema: [],
  /* Its subject is the board's speakers, which its config (empty) never
   * names — so the renderer's entity index had nothing to file it under and
   * it was never in a state flush. The chips' "Playing" marks and the hero's
   * eyebrow only ever moved on a remount. Same convention as the status
   * strip (`DashboardRenderer.sweepers`): flushed on every batch, and
   * `update` compares before it paints. */
  watchesEverything: true,

  render(ctx) {
    const face = createMusicFace(ctx);
    /* Through `createTile` (batch 2, D20): a page widget is still a tile, and
     * this one hand-rolled its root and so never got the tile's measurement —
     * the size container, the rung stamp, the fit pass, a composing
     * `_destroy`. `subject: 'none'` is what makes that possible: the music
     * face has no entity behind it, and the default path would have dressed
     * the whole page as a dead button. `header: false` and the face as the
     * body leave the DOM byte-for-byte what it was. */
    const { root } = createTile(ctx, {
      subject: 'none',
      header: false,
      /* `hd-tile--has-controls` because this card IS controls — seventy of
       * them, measured on the kitchen wall.
       *
       * USER-REPORTED: "click around in dead space on media and the media
       * container shouldn't shrink in and bounce". It did: `.hd-tile:active`
       * scales every card 0.97 under a finger, and this card never opted out.
       * Measured while tapping empty space inside it — 806x928 -> 782x900, a
       * 24px shrink and a 28px drift, springing back over ~600ms. 782/806 is
       * 0.970 exactly.
       *
       * The stylesheet already draws the distinction and says why: "scaling
       * the whole card because you pressed one button inside it says the card
       * was pressed, which it was not". `media-center.js` sets this; the music
       * page was simply missed, being a page widget rather than a tile built
       * by `base.js`. The buttons inside still press — feedback lands on the
       * thing that fired, and a press on nothing now does nothing. */
      extraClass: ['hd-tile--has-controls', 'hd-musiccard'],
      body: face.root,
    });
    // The whole point of the media tab being this: no card chrome, no second
    // frame, the search box at the top of the glass.
    root.dataset.ownPage = ownsPage(ctx.dashboard, ctx.pageId, ctx.widgetId) ? 'true' : 'false';
    // A page-shaped card sheds nothing: the face scrolls, and there is no
    // smaller honest form of a whole page. The pass still stamps the rung,
    // which is what it is here for.
    root._fitPlan = () => ({ regions: [], steps: [] });
    root._face = face;
    /* Flushed on every batch (`watchesEverything` below), and the Media tab
     * is the page a kitchen most often rests on. Under the saver each batch
     * repainted the chips' marks, the eyebrow and the group volume's pill
     * into a canvas nobody can see — a presented frame per batch on a panel
     * whose rest is measured in commits. The strip's minute takes the same
     * stand (widgets/status.js): a batch that arrives while resting is
     * remembered, not painted, and one update is repaid on wake from the
     * last batch handed over, so the first glance is current. Awake, nothing
     * here changes. */
    root._missed = false;
    const stopWake = onWake(() => {
      if (!root._missed) return;
      root._missed = false;
      face.update((root._ctx ?? ctx).states, []);
    });
    root._destroy = () => {
      stopWake();
      face.destroy();
    };
    return root;
  },

  update(root, ctx) {
    // Kept for the repayment on wake: the renderer hands a context per
    // batch, and the widget that skipped one has to know which to paint.
    root._ctx = ctx;
    if (isResting()) {
      root._missed = true;
      return;
    }
    root._face?.update(ctx.states, []);
  },
};

export default musicWidget;
