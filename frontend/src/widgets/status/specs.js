/**
 * What the strip has to say, as chip specs — a spec per chip, in consequence
 * order, before any DOM. Split out of `statusWidget.update` (`widget.js`);
 * `root` and `ctx` are the update's own, and every `open` still reads the
 * live context off `root._ctx` at tap time, exactly as it did there.
 */

import { friendlyName, isolate } from '../../core/format.js';
import { ICONS } from '../../core/icons.js';
import { withoutIgnored } from '../../core/ignored.js';
import { playerPhase } from '../../core/playing.js';
import { panelPhrase, partitionAlerts, worstSeverity } from './alerts.js';
import { openAlertSheet, openCategorySheet, openPanelHealthSheet } from './sheets.js';
import { alertPhrase, phrase, singularName, tidyName } from './summary.js';
import { UNRESPONSIVE, unresponsiveLabel } from './unresponsive.js';

export function buildChipSpecs(root, ctx, {
  houseOffline, panelDown, alerts, dead, entries, categories, exclude, people,
}) {
  // First, always. Ordering here is by consequence and nothing the house is
  // merely doing outranks something the server says has been wrong for
  // twenty minutes. The order also feeds the overflow fold: when the strip
  // cannot hold everything, the tail folds and the head survives, so the
  // consequence ordering is what guarantees an open gate outlives a lamp.
  const specs = [];
  if (houseOffline) {
    specs.push({
      tone: 'alert',
      critical: true,
      // Names the thing that is wrong, like every other chip here. "Offline"
      // alone would be read as this panel's own socket, which is the failure
      // it is NOT — and the two are fixed in different rooms.
      label: 'Home Assistant unreachable',
      icon: ICONS.alert,
      category: 'ha-offline',
      // Nothing to drill into: there is no entity behind it and no service
      // that fixes it from here. A chip that opened an empty sheet would be
      // worse than one that simply states the fact.
      open: null,
    });
  }
  /* Its own chip rather than a line in the generic alert count: "3 alerts"
   * on the one screen still lit is how a wall sat dark for six and a half
   * hours while the server knew within a minute. Second in the list because
   * the house being unreachable outranks one of its panels — and because
   * this ordering IS the overflow fold (the fold eats from the tail), so a
   * dark wall survives a strip that also has an open door.
   *
   * And it is paid for at the tail, which the matrix measured rather than
   * predicted: on the 1280x720 desk wall with the bar up, all four pages
   * went from ["Office playing", "ALAlex", "SASam"] to ["2 panels
   * offline", "Office playing", "+2 more"]. A fourth chip at the head folds
   * two faces at the end. That is the decision, not a surprise — the people
   * chips sit at the tail deliberately, because a face must fold before an
   * open gate does — but it is a decision somebody should be able to find,
   * so `status.test.js` pins the panel chip ahead of the faces and this
   * paragraph says what that costs. No invariant asserts that a person chip
   * stays visible, so the gate could not have told anyone. */
  if (panelDown.length) {
    specs.push({
      tone: 'alert',
      /* Not `critical`. That colour is reserved for the house being unsafe
       * (`worstSeverity`), and the rule's own severity is `warning`
       * (backend/homeframe/models/alert.py). A dark panel is urgent, not
       * dangerous, and borrowing the loudest colour is how the loudest
       * colour stops meaning anything. */
      critical: false,
      label: panelPhrase(panelDown),
      icon: ICONS.alert,
      category: 'panel-health',
      /* Re-derived at click time rather than closed over, for the reason
       * `openAlertSheet` is: the chip outlives any number of updates that
       * left its count alone, and a sheet showing ages from ten minutes ago
       * is worse than no ages. */
      open: () => {
        const live = root._ctx ?? ctx;
        openPanelHealthSheet(partitionAlerts(live, live.config?.exclude ?? exclude).panelDown, live);
      },
    });
  }
  if (alerts.length) {
    specs.push({
      tone: 'alert',
      critical: worstSeverity(alerts) === 'critical',
      label: alertPhrase(alerts),
      icon: ICONS.alert,
      category: 'alerts',
      /* Read at click time rather than closed over: the chip outlives any
       * number of updates that left its count alone, and a sheet listing
       * ages from ten minutes ago would be worse than no ages at all.
       *
       * The FILTERED, panel-less set, not `currentAlerts()`. The label was
       * already computed from `visibleAlerts()`, so a board scoped to two
       * rules said "1 alert" and then listed the whole house — the same bug
       * class as the fleet carve-out, from the other side. */
      open: () => {
        const live = root._ctx ?? ctx;
        openAlertSheet(partitionAlerts(live, live.config?.exclude ?? exclude).alerts, live);
      },
    });
  }
  if (dead.length) {
    const entry = { category: UNRESPONSIVE, entityIds: dead };
    specs.push({
      tone: 'alert',
      critical: false,
      label:
        unresponsiveLabel(dead)
        ?? phrase(UNRESPONSIVE, dead.length, singularName(entry, ctx.states)),
      icon: UNRESPONSIVE.icon,
      category: UNRESPONSIVE.key,
      // The same sheet every other chip opens, so "which one is it" is one
      // tap away. There is no bulk action — the category has no `off`,
      // because nothing on this panel can revive a device.
      open: () => openCategorySheet(entry, root._ctx ?? ctx),
    });
  }
  for (const entry of entries) {
    /* Actionable, or a report — and the chip has to say which before it is
     * touched.
     *
     * USER-REPORTED: "clicking 7 lights on should take us to a light area
     * etc ... DOOR OPEN isnt actionable it just is an alert." The two kinds
     * were identical: same shape, same press, both opening a sheet. Worse,
     * the doors sheet offered rows that called turn_on/turn_off at contact
     * sensors — the same nonsense as the tappable front door tile, one level
     * deeper.
     *
     * `off` is the honest test and it was already in the data: a category
     * with a service behind it can be acted on, and one without cannot. A
     * door is not a thing you close from a chip; it is a thing you are being
     * told about. So it keeps its words and its colour and loses the
     * affordance, and the sheet that could not have worked never opens. */
    const actionable = Boolean(entry.category.off);
    specs.push({
      tone: entry.category.tone,
      critical: false,
      label: phrase(entry.category, entry.entityIds.length, singularName(entry, ctx.states)),
      icon: entry.category.icon,
      category: entry.category.key,
      report: !actionable,
      /* The media chip is the dismissed bar's way back (D1). There is no
       * pill any more — a target floating over the last row of live
       * controls was measured closing six covers — so the chip that
       * already says "3 playing" takes the job: while the bar is folded
       * away a tap re-opens it, and only when it is up does the tap open
       * the pause sheet. Read at TAP time from the live context, so a chip
       * rendered before the dismissal still does the right thing. */
      open: actionable ? () => {
        const live = root._ctx ?? ctx;
        // The MEDIA chip only: every other category opens its own sheet
        // whatever the bar is doing.
        if (entry.category.key === 'media' && live.dock?.collapsed) live.dock.show();
        else openCategorySheet(entry, live);
      } : null,
      folded: entry.category.key === 'media' && Boolean((root._ctx ?? ctx).dock?.collapsed),
    });
  }

  /* A bar folded over a player this board does not scope — the dock's
   * out-of-scope fallback (nowplaying.js:139-147) — would otherwise have
   * no chip to come back through, and D1 gave the pill away. This names
   * the player and its phase; it is never a count, and it opens the bar
   * rather than a pause sheet, so nothing out of scope can be acted on. */
  if (categories.includes('media')
    && !entries.some((entry) => entry.category.key === 'media')) {
    const live = root._ctx ?? ctx;
    /* The same three filters the count answered to before it could fall
     * silent: this board asked for a media chip (above), the strip does
     * not `exclude` this player, and the house-wide ignore list does not
     * name it. `summarise` applies all three before `select` ever runs,
     * and a handle that answered past them would be a media chip on a
     * strip that said no. The ignore list cannot actually be reached
     * through the dock — `nowplaying.js` picks over `withoutIgnored` — but
     * "never mention this anywhere" is the one rule here with no
     * exceptions, and the handle is the newest way to break it. */
    const dockPlayer = live.dock?.collapsed ? live.dock.player : null;
    const held = dockPlayer
      && !exclude.includes(dockPlayer)
      && withoutIgnored(live.states ?? {})[dockPlayer]
      ? dockPlayer
      : null;
    const phase = held ? playerPhase(live.states?.[held]) : null;
    if (phase === 'playing' || phase === 'paused') {
      specs.push({
        tone: 'active',
        critical: false,
        label: `${isolate(tidyName(friendlyName(live.states?.[held], {}, held)))} ${phase}`,
        icon: ICONS.play,
        category: 'media',
        report: false,
        open: () => live.dock.show(),
        folded: true,
      });
    }
  }

  /* At the tail, deliberately: the fold eats from the end, and a face must
   * fold before an open gate does. Up to three people ride as their own
   * chips; a bigger household folds into one counting chip. */
  if (people.length && people.length <= 3) {
    for (const person of people) {
      specs.push({
        kind: 'person',
        person,
        category: `person-${person.entityId}`,
        open: () => (root._ctx ?? ctx).openMoreInfo?.(person.entityId, {
          config: { name: person.fullName },
        }),
      });
    }
  } else if (people.length) {
    const home = people.filter((p) => p.home);
    specs.push({
      kind: 'people',
      people,
      label: `${home.length} of ${people.length} home`,
      category: 'people',
      open: () => (root._ctx ?? ctx).openMoreInfo?.((home[0] ?? people[0]).entityId, {
        config: { name: (home[0] ?? people[0]).fullName },
      }),
    });
  }
  return specs;
}
