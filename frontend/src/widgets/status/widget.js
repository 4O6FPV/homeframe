/**
 * The status strip widget itself — render, the live subscriptions, and the
 * update that turns state into chips. See `status.js` for the strip's rules.
 */

import { onAlerts } from '../../core/alerts.js';
import { el, setText } from '../../core/dom.js';
import { friendlyName } from '../../core/format.js';
import { haConnected, onHaConnected } from '../../core/health.js';
import { loadIgnored } from '../../core/ignored.js';
import { everyMinute } from '../../core/minute.js';
import { playerPhase, scopeOf } from '../../core/playing.js';
import { isResting, onWake } from '../../core/rest.js';
import { describePresence, pictureFor, sinceText as presenceSince } from '../people.js';
import { loadPeople, onPeopleLoaded } from '../../core/people.js';
import { panelPhrase, partitionAlerts, worstSeverity } from './alerts.js';
import { DEFAULT_CATEGORIES } from './categories.js';
import { buildChipEls, buildMoreChip } from './chips.js';
import { buildSceneChips, paintClock, paintContext } from './chrome.js';
import { ClockFace } from '../../parts/clock-face.js';
import { fitChips } from './fold.js';
import { statusConfigSchema } from './schema.js';
import { buildChipSpecs } from './specs.js';
import { summarise } from './summary.js';
import { unresponsiveAfter, unresponsiveEnabled, unresponsiveEntities, unresponsiveSkipDomains } from './unresponsive.js';

export const statusWidget = {
  type: 'status',
  displayName: 'Status summary',
  category: 'system',
  defaultSize: { w: 10, h: 1 },
  minSize: { w: 4, h: 1 },
  /**
   * This one sweeps the whole state map, so it needs the whole state map.
   *
   * The entity index is what makes FR-HA-3 true — one sensor ticking does one
   * widget's work rather than forty — and it starved the one widget that has no
   * entities to declare. The strip derives its own contents from every state,
   * which is the design ("it reports exceptions, not inventory"), so it indexed
   * under nothing and was never in a flush: it repainted on its own minute tick
   * and when an alert arrived, and otherwise a door could open and the strip
   * would say so up to sixty seconds later. A strip that is a minute behind is
   * the lie the chrome doctrine exists to forbid. See `DashboardRenderer.sweepers`.
   */
  watchesEverything: true,
  configSchema: statusConfigSchema,
  render(ctx) {
    loadIgnored();
    // The glance layer's anchor: a wall panel that is awake for a whole
    // mid-cook stretch had no time anywhere on it, while "is it 6 yet" is the
    // most-glanced datum in the house. The clock holds the strip's left edge in
    // every phase — the strip has the spare width, and the chips keep the
    // right edge they always had.
    const clock = el('div', { class: 'hd-summary__clock' });
    paintClock(clock);
    // The clockchrome's date/weather context, beside the clock and outside
    // the live region — the date changing at midnight is not news to
    // announce.
    const context = el('div', { class: 'hd-summary__context' });
    paintContext(context, ctx.states, ctx.config);
    const chips = el('div', { class: 'hd-summary__chips' });
    const quiet = el('div', { class: 'hd-summary__quiet' });
    // The live region wraps only what changes on its own. The clock stays
    // outside it: a region that announced the time to a screen reader every
    // minute would be the chattiest thing in the house.
    const live = el('div', {
      class: 'hd-summary__live',
      // Polite: a light coming on is not worth interrupting a screen reader
      // mid-sentence.
      attrs: { role: 'status', 'aria-live': 'polite' },
      children: [chips, quiet],
    });
    // The scene row sits under the clock line rather than inside it: the chips
    // are controls, and a control sharing a row with the clock is a control at
    // half the touch minimum. The band takes a second row for them — see
    // `chromeStripRows`.
    const scenes = buildSceneChips(ctx.config?.scenes, ctx);
    // The time as hands, for the analog and instrument faces (themes/board.css
    // shows it by data-th-clock; hidden otherwise, so the strip is as it was).
    const face = ClockFace();
    face.root.classList.add('hd-summary__face');
    face.set();
    const bar = el('div', { class: 'hd-summary__bar', children: [face.root, clock, context, live] });
    const root = el('div', {
      class: 'hd-summary',
      children: scenes ? [bar, scenes] : [bar],
    });
    root._refs = {
      chips, quiet, context, signature: null, chipEls: [], chipSpecs: [], more: null,
      // Per strip, not per module: two boards showing at once must not share a
      // clock, and a strip that leaves the page must take its memory with it.
      deadSince: new Map(),
    };
    this.update(root, ctx);

    // Re-fold on any width change: the fit is a property of the strip's box,
    // not of the state, and a summary that was honest at 1920px must stay
    // honest when a profile change narrows it.
    if (typeof ResizeObserver !== 'undefined') {
      root._fitObserver = new ResizeObserver(() => fitChips(root._refs));
      root._fitObserver.observe(root);
    }
    // A kept page being shown again (renderer `_display`): fold now, before
    // the first frame, rather than when the observer gets round to it.
    root._onShown = () => fitChips(root._refs);

    // One timeout, re-armed onto each minute boundary — no per-second churn
    // (core/minute.js, shared with the idle clocks so the wall's minute turns
    // in one place). The context repaints on the same boundary so the date
    // rolls at midnight without waiting for a state batch.
    //
    // Not while the panel rests. The strip sits under the opaque saver, and
    // its boundary repaint there was a presented frame for nobody — the one
    // that carried the resting clock's stale minute back onto the kitchen's
    // glass (MEASURED 2026-09-15). A missed minute is repaid once on wake.
    let missedMinute = false;
    const repaint = () => {
      paintClock(clock);
      face.set();
      const current = root._ctx ?? ctx;
      paintContext(context, current.states, current.config);
    };
    const stopClock = everyMinute(() => {
      if (isResting()) {
        missedMinute = true;
        return;
      }
      repaint();
    });
    const stopWake = onWake(() => {
      if (!missedMinute) return;
      missedMinute = false;
      repaint();
    });

    // `_destroy` on the element, not a widget method: that is the hook the
    // renderer calls when a tile leaves the page, and a subscription that
    // outlives its strip repaints a detached node on every page change.
    //
    // Subscribed rather than left to the state tick, because alerts arrive on
    // their own message. A door unlocking in a house where nothing else is
    // happening produces no state batch, and the strip would sit silent.
    const stopAlerts = onAlerts(() => {
      if (root.isConnected) this.update(root, root._ctx ?? ctx);
    });
    // Home Assistant dropping produces no state batch and no alert — the house
    // simply stops speaking — so the strip has to be told directly or it would
    // learn about the outage on its next minute tick at the earliest, and on a
    // quiet house never.
    const stopHealth = onHaConnected(() => {
      if (root.isConnected) this.update(root, root._ctx ?? ctx);
    });
    /* The face chips resolve photos through the shared people store, and the
     * strip must load it itself: the desk's board has no people widget, so
     * nobody else ever fetches /api/people there and every face sat on its
     * initials forever (seen in use: "AL Alex"). Kicked here rather than
     * in update() so a strip with show_people off costs nothing, and
     * subscribed so the faces arrive when the fetch lands — the fetch races
     * the first paint and loses on a Pi. */
    let stopPeople = null;
    if (ctx.config?.show_people !== false) {
      loadPeople();
      stopPeople = onPeopleLoaded(() => {
        if (root.isConnected) this.update(root, root._ctx ?? ctx);
      });
    }
    /* The bar's edge repaints the strip, because the media chip wears the
     * bar's state (D1): folded, it is the way back and its chevron points
     * up. Nothing else on the strip changes, and a full `renderer.refresh()`
     * on every pause would repaint fifty widgets for one chevron. */
    const stopDock = ctx.dock?.onChange?.(() => {
      if (root.isConnected) this.update(root, root._ctx ?? ctx);
    }) ?? null;
    root._destroy = () => {
      stopAlerts?.();
      stopHealth?.();
      stopPeople?.();
      stopDock?.();
      stopClock();
      stopWake();
      root._fitObserver?.disconnect();
    };
    return root;
  },
  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    // The live context on the element, so the alert subscription updates
    // against current state rather than the state as it was at mount.
    root._ctx = ctx;
    paintContext(refs.context, ctx.states, ctx.config);
    /* Hoisted, because the folded-bar handle (`specs.js`) is a media chip on this
     * same strip and has to answer to the same two authored filters the
     * count answers to. */
    const categories = ctx.config?.categories ?? DEFAULT_CATEGORIES;
    const exclude = ctx.config?.exclude ?? [];
    const entries = summarise(ctx.states, {
      categories,
      exclude,
      // The board's own players. `ctx.dashboard` is on every widget context
      // (runtime/index.js:473) AND on the admin builder's (Canvas.tsx:436),
      // so the preview and the wall now answer this the same way. No
      // dashboard gives [], which means the house.
      scope: scopeOf(ctx.dashboard),
      registry: ctx.registry ?? null,
    });
    // The widget's own switch, then the dashboard's selection. Both exist:
    // one turns the chip off on a board that has its own alert card, the
    // other decides which alerts this room cares about at all.
    const { panelDown, alerts } = partitionAlerts(ctx, exclude);

    /* Whether the house is answering at all.
     *
     * This outranks everything below it and is not a category: when Home
     * Assistant is unreachable every *other* chip on the strip is derived from
     * state that stopped moving, so "3 lights on" is not a fact, it is a
     * memory. Saying so first, and saying it in the strip rather than in the
     * corner pill, is the difference between a panel that is quiet and a panel
     * that is stale.
     *
     * Distinct wording from the socket-offline pill on purpose: "offline" means
     * this panel cannot reach its server; this means the server cannot reach the
     * house. They fail differently and are fixed in different rooms. */
    const houseOffline = !haConnected();

    // Long unavailability, at last. See `UNRESPONSIVE` for why this is a
    // duration rather than a state, and why it is not one of `CATEGORIES`;
    // `RESTING_UNAVAILABLE_DOMAINS` for the domains where being unavailable is
    // the thing being off rather than the thing being broken.
    // Suppressed during an outage: an unreachable Home Assistant makes
    // everything unavailable at once, and a strip that then listed forty dead
    // sensors would be burying the one fact that explains all of them.
    //
    // Opt-in, by the owner's instruction — see the overrule in `UNRESPONSIVE`.
    // Off, the check does not run at all rather than running and being filtered
    // afterwards, and any clocks a previously-enabled strip left behind are
    // dropped: an empty map is what makes switching the chip on start every
    // clock at that moment instead of claiming the house has been dead for
    // hours. Late, never invented — the same rule the domain skip follows.
    const reportUnresponsive = unresponsiveEnabled(ctx.config);
    if (!reportUnresponsive) refs.deadSince.clear();
    const dead =
      houseOffline || !reportUnresponsive
        ? []
        : unresponsiveEntities(ctx.states, refs.deadSince, {
            exclude: ctx.config?.exclude ?? [],
            after: unresponsiveAfter(ctx.config),
            skipDomains: unresponsiveSkipDomains(ctx.config),
          });

    /* The people, as faces. Derived like every other chip — the strip sweeps
     * the whole state map already — and capped at three photo chips before
     * folding into one "N of M home" chip, because a strip is a strip. */
    const people = ctx.config?.show_people === false
      ? []
      : Object.keys(ctx.states ?? {})
          .filter((id) => id.startsWith('person.'))
          .sort()
          .map((id) => {
            const state = ctx.states[id];
            const presence = describePresence(state);
            return {
              entityId: id,
              name: friendlyName(state, {}, id).split(/\s+/)[0],
              fullName: friendlyName(state, {}, id),
              home: presence.home,
              label: presence.label,
              since: presenceSince(state?.last_changed),
              picture: pictureFor(id, state),
            };
          });

    const quietText = ctx.config?.quiet_text ?? 'All quiet';
    setText(refs.quiet, quietText);
    // Silence means *nothing wrong and nothing on* — an alert with no category
    // behind it (a window a sensor reports but no category claims) must still
    // stop the strip saying "All quiet" next to it. And a house that is not
    // answering is never quiet: that is the loudest thing the strip can say.
    const silent =
      entries.length === 0 && alerts.length === 0 && dead.length === 0 && !houseOffline;
    refs.quiet.hidden = !silent;
    root.dataset.quiet = silent ? 'true' : 'false';

    // Rebuild only when the *shape* changes. Counts move constantly on a house
    // with motion sensors in it, and replacing the chips on every state batch
    // would restart their entry animation several times a minute — which is
    // exactly the flicker that makes a UI feel cheap.
    const signature = [
      houseOffline ? 'house:offline' : null,
      // The bar being folded away changes what the media chip DOES (D1: the
      // tap re-opens it) and how it draws its chevron, so it is part of the
      // shape. Without this the strip's own repaint on the dock edge would
      // return here and the chip would keep the affordance it was born with.
      /* The handle names its player and its phase, so the shape has to
       * carry both: a bar that changes player behind a folded strip would
       * otherwise keep the label it was born with. */
      (root._ctx ?? ctx).dock?.collapsed
        ? `dock:folded:${(root._ctx ?? ctx).dock.player ?? ''}:`
          + `${playerPhase((root._ctx ?? ctx).states?.[(root._ctx ?? ctx).dock.player])}`
        : null,
      // The alert's own text, not just the count: a single alert now wears its
      // sentence, so the chip must rebuild when one door's alert is replaced by
      // another's even though the count never moved.
      /* The RENDERED label plus the identities behind it, and neither term
       * ticks: the chip rebuilds when its words change and not once every
       * scan, which is the discipline `setAlerts` already applies when it
       * compares text rather than seconds.
       *
       * The label, not the parts. `panelPhrase` renders a duration only for a
       * single panel — with two down it is "2 panels offline" and says no
       * clock at all — so a term built from each panel's own `sinceShort`
       * changed every minute under a label that did not, and rebuilt the
       * whole chip row (this signature guards all of it) several times an
       * hour in exactly the case the chip was written for: one switch dies
       * and several walls go with it. Two panels down is also the fixture's
       * steady state, so it was the common case and not the corner.
       *
       * The ids stay alongside it, because the label can go stale about
       * WHICH: bedroom-and-desk and bedroom-and-kitchen both read "2 panels
       * offline". An id does not tick, so keeping it costs no repaint, and
       * the strip's other chips key on identity for the same reason. */
      panelDown.length
        ? `panels:${panelPhrase(panelDown)}:${panelDown.map((a) => a.entity_id).sort().join(',')}`
        : null,
      alerts.length
        ? `alerts:${alerts.length}:${worstSeverity(alerts)}:${alerts[0]?.text ?? ''}`
        : null,
      dead.length ? `dead:${dead.length}:${dead[0]}` : null,
      ...people.map((p) => `person:${p.entityId}:${p.home}:${p.picture ?? ''}:${p.name}`),
      // The single entity's id is part of the shape: a chip that names its one
      // entity must rebuild when the one door open becomes a *different* door
      // open, even though the count never moved.
      ...entries.map(
        (e) =>
          `${e.category.key}:${e.entityIds.length}` +
          (e.entityIds.length === 1 ? `:${e.entityIds[0]}` : ''),
      ),
    ]
      .filter(Boolean)
      .join('|');
    if (signature === refs.signature) return;
    refs.signature = signature;

    const specs = buildChipSpecs(root, ctx, {
      houseOffline, panelDown, alerts, dead, entries, categories, exclude, people,
    });

    refs.chipSpecs = specs;
    refs.chipEls = buildChipEls(specs);
    refs.more = buildMoreChip(refs);
    refs.chips.replaceChildren(...refs.chipEls, refs.more);
    fitChips(refs);
  },
};
