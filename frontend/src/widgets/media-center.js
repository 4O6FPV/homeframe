/**
 * The media command center — #111, the tablet's "what shall we watch" card.
 *
 * Three surfaces on one card, one origin behind all of them:
 *
 * - **Search** (Overseerr, proxied): poster cards with an honest status —
 *   on Plex already, requested, or a Request button. The button is optimistic
 *   and reverts on failure, like every other optimistic control here.
 * - **New on Plex**: the recently-added rail, so the card says something
 *   before anybody types.
 * - **On Plex** (Home Assistant, proxied): the Plex library browsed through a
 *   media_player entity HA already holds — no second Plex credential exists.
 *   A playable leaf opens the "play on…" picker over the board's
 *   `cast_targets`, and the pick is one `media_player.play_media` through the
 *   normal callService path.
 *
 * Deliberately NOT here: power. The office TV is Harmony-managed and turning
 * a TV's media_player on behind the hub's back strands the physical remote
 * (see the media widget's power_entity). Casting starts playback on a player;
 * waking a room stays the media tile's job.
 *
 * The exception that proves the rule: watching on a room's TV (#111
 * follow-on). An available title has one button, "Play", and it asks where:
 * this screen first, where it may play video itself (#234), then each
 * server-configured watch target. With one place it plays at once. For a TV
 * the *server* runs the whole power → app → wait → play chain — through the
 * room's Harmony activity, never `media_player.turn_on`. The card renders
 * the returned step log inline, so a failure says where the chain broke
 * ("TV woke but Plex never appeared"), not just "error". Targets live in
 * server config, not widget config: the panel needs no new subscriptions,
 * because everything it shows about the chain comes from the response.
 *
 * Posters are `<img>` tags pointing at our own poster proxy — a panel never
 * fetches the internet, and the CSP keeps it that way.
 */

// The card's own stylesheet, fetched with it: the start-up bundle carries
// neither (NFR-2, core/lazy.js).
import sheetUrl from './media-center.css?url';
import { createTile } from './base.js';
import { NAME, el, icon as iconEl } from '../core/dom.js';
import { revealWhenDecoded } from '../core/picture-bg.js';
import { playTitleHere, watchHere } from '../runtime/wall-watch.js';
import { friendlyName, firstChars, isolate } from '../core/format.js';
import { t } from '../core/i18n.js';
import { ICONS } from '../core/icons.js';
import { lazySheet } from '../core/lazy.js';
import { playerPhase } from '../core/playing.js';
import { openMusicSearch } from '../pages/music-lazy.js';
import { MEDIA_CENTER_WIDGET } from './media-center-lazy.js';
import { createFavoritesRow } from './favorites.js';
import { withBase } from '../core/base.js';

/** What each backend status string says on a card.
 *
 * Every status has words (§03: not-on-Plex titles say "Not requested" above
 * the Request button). A card with no status text at all was the banned
 * pattern — indistinguishable from a card whose status simply had not
 * loaded. */
const STATUS_LABELS = {
  available: 'On Plex',
  partial: 'Some seasons',
  requested: 'Requested',
  not_requested: 'Not requested',
};

/** How a chain step reads on the card's progress line. */
const STEP_LABELS = {
  check: 'TV',
  power: 'Power',
  app: 'Plex app',
  wait: 'Plex',
  play: 'Play',
};

/** "Power ✓ · Plex app ✓ · Plex ✕" — the step log as one compact line. */
export function stepTrail(steps) {
  return (Array.isArray(steps) ? steps : [])
    .map((step) => `${STEP_LABELS[step.step] ?? step.step} ${step.ok ? '✓' : '✕'}`)
    .join(' · ');
}

/* --- the animated chain (§02) ----------------------------------------------
 *
 * The artifact's watch flow is a ladder of steps that animate doing→done as
 * the server reports them — "each step reports honestly; a spinner is not."
 * The server's canonical order is check → power → app → wait → play, with
 * power/app/wait skipped entirely when the check finds Plex already up
 * ("If everything is already on, the chain skips straight to play").
 */

/** The server's step order, and the sentence each rung shows while doing. */
export const CHAIN_FLOW = ['check', 'power', 'app', 'wait', 'play'];
/** Through a Homeframe TV's own app (backend media/watch.py, tv_id targets). */
export const TV_CHAIN_FLOW = ['check', 'find', 'power', 'wake', 'wait', 'play', 'started'];
export const CHAIN_LABELS = {
  find: 'Finding it in Plex',
  wake: 'Waking the TV',
  started: 'Checking it started',
  check: 'Checking the TV',
  power: 'TV + Shield waking',
  app: 'Plex launching',
  wait: 'Waiting for the Plex client',
  play: 'Playing',
};

/**
 * The ladder's rungs from the reported steps so far.
 *
 * Pure, so the mid-flight states are testable: reported steps are done/fail;
 * while `running`, the next expected step is `doing`; the rest are pending.
 * When the check reported "skipping", the power/app/wait rungs leave the
 * ladder rather than sitting eternally pending — the chain the server runs
 * is the chain the card draws. A failed rung ends the ladder: nothing after
 * it will run, so nothing after it is drawn as coming.
 */
export function chainModel(steps, { running = false, title = '' } = {}) {
  const reported = Array.isArray(steps) ? steps : [];
  const byStep = new Map(reported.map((step) => [step.step, step]));
  const skipped = /skipping/i.test(byStep.get('check')?.detail ?? '');
  let flow = skipped ? ['check', 'play'] : CHAIN_FLOW;
  if (byStep.has('find')) {
    // The TV chain skips what it does not need (no Harmony, already connected):
    // the rungs are what it reported, then, while it runs, what may still come.
    const last = Math.max(...reported.map((step) => TV_CHAIN_FLOW.indexOf(step.step)));
    flow = TV_CHAIN_FLOW.filter((name, i) => byStep.has(name) || (running && i > last && name !== 'power' && name !== 'wait'));
  }

  const rungs = [];
  // The server appends steps strictly in flow order, so the first unreported
  // rung is the one in flight — `doing` while the chain runs, `pending` once
  // it has answered (a chain that stopped without failing reported nothing
  // more because nothing more ran).
  let nextIsDoing = running;
  for (const name of flow) {
    const report = byStep.get(name);
    const label =
      name === 'play' && title ? `Playing ${isolate(title)}` : CHAIN_LABELS[name] ?? name;
    if (report) {
      rungs.push({
        step: name,
        label,
        state: report.ok ? 'done' : 'fail',
        detail: report.ok ? '' : report.detail ?? '',
      });
      if (!report.ok) break; // nothing after a failed rung will run
    } else {
      rungs.push({ step: name, label, state: nextIsDoing ? 'doing' : 'pending' });
      nextIsDoing = false;
    }
  }
  return rungs;
}

/** Render (or re-render) the ladder into its container. */
export function renderChain(container, rungs) {
  container.replaceChildren(
    ...rungs.map((rung) =>
      el('div', {
        class: 'hd-mc__step',
        attrs: { 'data-state': rung.state, 'data-step': rung.step },
        children: [
          el('span', {
            class: 'hd-mc__step-mk',
            text: rung.state === 'done' ? '✓' : rung.state === 'fail' ? '✕' : '',
          }),
          el('span', { class: 'hd-mc__step-label', text: rung.label }),
          rung.detail
            ? el('span', { class: 'hd-mc__step-detail', text: rung.detail })
            : null,
        ],
      }),
    ),
  );
}

/** The recently-added rail, outliving the card that fetched it — a tab
 *  change rebuilds this widget, and the rail should not pop in late on every
 *  switch. WeakMap on the session's api object: one bucket per panel, and a
 *  test's mock api can never see another test's rows. */
const recentCache = new WeakMap();

/** Poster proxy URL for a TMDB poster path, or null for a missing poster. */
export function posterUrl(path) {
  if (typeof path !== 'string' || !path) return null;
  return withBase(`/api/media/poster?path=${encodeURIComponent(path)}`);
}

/**
 * The friendly name of a cast target, from the states the board already
 * subscribes to (`cast_targets` is in the entity scope on both sides).
 */
function targetName(states, entityId) {
  return states?.[entityId]?.attributes?.friendly_name ?? entityId.split('.').pop();
}

/** The card's stylesheet, linked once; settles when it applies (media-center-lazy.js waits for it). */
export const styles = () => lazySheet(sheetUrl);

// Its entry in the registry is in ./media-center-lazy.js, which stands in
// until this card is loaded (NFR-2: the card is a chunk of its own).
const mediaCenterWidget = {
  ...MEDIA_CENTER_WIDGET,

  render(ctx) {
    /* Through `createTile` (batch 2, D20): the card has no entity of its own
     * — it is a rail of other people's media — so it hand-rolled a root and
     * went without the tile's measurement. `subject: 'none'` keeps the DOM
     * exactly as it was (no header, no body wrapper; the rails are appended
     * to the root below, as they always were) and adds the size container,
     * the rung stamp, the fit pass and a composing `_destroy`. */
    const { root } = createTile(ctx, {
      subject: 'none',
      header: false,
      extraClass: ['hd-tile--has-controls', 'hd-mc'],
      domain: 'media_player',
    });
    /* A page-shaped card sheds nothing.
     *
     * The fit pass now reaches this root for the first time, which is the
     * point — `renderer.js`'s re-fit broadcast finally has something to talk
     * to, and the rung gets stamped. But the ladder has no business here: the
     * rails scroll, and a card that is the whole page has no "smallest honest
     * form" to fall back to. No regions to measure, no steps to give up. */
    root._fitPlan = () => ({ regions: [], steps: [] });
    root._ctx = ctx;
    const live = () => root._ctx ?? ctx;
    const notify = (message, tone) => live().notify?.(message, tone);

    // The orchestrated rooms, fetched once per mount. They are *server*
    // config, not widget config, so the panel needs no new subscriptions and
    // an unconfigured house simply grows no buttons.
    const watchTargets = Promise.resolve()
      .then(() => live().api?.mediaWatchTargets?.())
      .then((targets) => (Array.isArray(targets) ? targets : []))
      .catch(() => []);

    // --- search ------------------------------------------------------------

    const input = el('input', {
      class: ['hd-input', 'hd-mc__input'],
      attrs: {
        type: 'search',
        placeholder: 'Search movies & TV…',
        'aria-label': 'Search movies and TV',
        autocomplete: 'off',
      },
    });
    const searchForm = el('form', {
      class: 'hd-mc__search',
      children: [
        el('span', { class: 'hd-mc__search-icon', children: [iconEl(ICONS.search, { size: 20 })] }),
        input,
      ],
      on: {
        // The on-screen keyboard's Enter calls requestSubmit(); a USB keyboard
        // submits natively. Both land here.
        submit: (event) => {
          event.preventDefault();
          runSearch(input.value);
        },
        pointerdown: (event) => event.stopPropagation(),
      },
    });

    const title = el('div', { class: 'hd-mc__title', text: ctx.config?.name || 'Media', attrs: { ...NAME } });

    // The visible door into MUSIC search (§01) — the field above searches
    // Overseerr for video, and on a house without Overseerr it hides, which
    // left the desk's Media tab with no search entry at all (USER-REPORTED).
    // This chip opens the shared music sheet with this card's room already
    // pressed; gated on Music Assistant existing, like the favorites chips.
    const musicButton = el('button', {
      class: ['hd-btn', 'hd-mc__music'],
      attrs: { type: 'button' },
      children: [iconEl(ICONS.music, { size: 18 }), el('span', { text: 'Find music' })],
      on: {
        click: (event) => {
          event.stopPropagation();
          const now = live();
          const entityId = now.config?.entity_id;
          const preferName =
            now.config?.music_player
            || (entityId ? friendlyName(now.states?.[entityId] ?? null, {}, entityId) : '');
          // In the window, its own Find music page (one music screen everywhere).
          if (typeof now.openFindMusic === 'function') now.openFindMusic();
          else openMusicSearch(now, { origin: musicButton, preferName });
        },
        pointerdown: (event) => event.stopPropagation(),
      },
    });
    musicButton.hidden = true;
    Promise.resolve()
      .then(() => live().api?.musicStatus?.())
      .then((status) => {
        if (status?.available === true) musicButton.hidden = false;
      })
      .catch(() => {});

    const header = el('div', {
      class: 'hd-mc__header',
      children: [title, searchForm, musicButton],
    });

    const resultsLabel = el('div', { class: 'hd-mc__label', text: 'Results' });
    const resultsRail = el('div', { class: 'hd-mc__rail' });
    const resultsHost = el('section', {
      class: 'hd-mc__section',
      attrs: { hidden: '' },
      children: [resultsLabel, resultsRail],
    });

    const recentRail = el('div', { class: 'hd-mc__rail' });
    const recentHost = el('section', {
      class: 'hd-mc__section',
      attrs: { hidden: '' },
      children: [el('div', { class: 'hd-mc__label', text: 'New on Plex' }), recentRail],
    });

    const browseList = el('div', { class: 'hd-mc__list' });
    const crumbTitle = el('span', { class: 'hd-mc__crumb', text: 'On Plex', attrs: { ...NAME } });
    const backButton = el('button', {
      class: 'hd-mc__back',
      attrs: { type: 'button', 'aria-label': 'Back', hidden: '' },
      children: [iconEl(ICONS.chevronUp, { size: 20 })],
      on: {
        click: (event) => {
          event.stopPropagation();
          browseBack();
        },
        pointerdown: (event) => event.stopPropagation(),
      },
    });
    const browseHost = el('section', {
      class: 'hd-mc__section hd-mc__browse',
      attrs: { hidden: '' },
      children: [
        el('div', { class: 'hd-mc__label hd-mc__label--row', children: [backButton, crumbTitle] }),
        browseList,
      ],
    });

    const status = el('div', { class: 'hd-mc__status', attrs: { role: 'status' } });

    // Cold-start favorites: the card can *begin* music, not just find video.
    // Bound to the card's own player; suppressed while that player is active,
    // because a now-playing room does not need a "start" button.
    const favoritesHost = el('section', {
      class: 'hd-mc__section',
      attrs: { hidden: '' },
    });
    const favorites = createFavoritesRow({
      live,
      targetEntity: () => live().config?.entity_id,
      className: 'hd-mc__favs',
      // The section label has to leave with the chips — musicStatus answers
      // asynchronously, after this card has already painted.
      onShown: (shown) => { favoritesHost.hidden = !shown; },
    });
    favoritesHost.append(
      el('div', { class: 'hd-mc__label', text: 'Favorites' }), favorites.root,
    );
    const refreshFavorites = () => {
      const now = live();
      const entityId = now.config?.entity_id;
      const state = entityId ? now.states?.[entityId] : null;
      favorites.refresh(!['playing', 'paused'].includes(playerPhase(state)));
    };

    root.append(header, status, favoritesHost, resultsHost, recentHost, browseHost);

    // YouTube (#265): its part, and its code, only in a house that turned
    // "YouTube on wall screens" on. It sits under the house's own titles.
    let youtubePart = null;
    Promise.resolve()
      .then(() => live().api?.youtubeStatus?.())
      .then(async (found) => {
        if (!found?.on) return;
        const part = await import('./media-youtube.js');
        await part.styles();
        youtubePart = part.createYoutubePart({
          status: found,
          api: () => live().api,
          here: () => Boolean(watchHere()?.youtube),
          ask: (heading, choices) => openSheet(heading, choices),
        });
        recentHost.after(youtubePart);
      })
      .catch(() => {});
    refreshFavorites();

    // --- cards -------------------------------------------------------------

    const posterFor = (item) => {
      const url = posterUrl(item.poster);
      if (!url) {
        return el('div', {
          class: 'hd-mc__poster hd-mc__poster--empty',
          text: firstChars(item.title || '?'),
        });
      }
      const img = el('img', {
        class: 'hd-mc__poster',
        attrs: { src: url, alt: '', loading: 'lazy', decoding: 'async' },
      });
      // Whole once decoded (it loads as it scrolls in), never drawn in a few
      // frames over its reserved box (UI-STANDARDS MOT-9).
      revealWhenDecoded(img);
      // A broken poster becomes the lettered placeholder rather than the
      // browser's broken-image glyph.
      img.addEventListener('error', () => {
        img.replaceWith(el('div', {
          class: 'hd-mc__poster hd-mc__poster--empty',
          text: firstChars(item.title || '?'),
        }));
      });
      return img;
    };

    const card = (item, { requestable = true } = {}) => {
      const chip = el('span', {
        class: 'hd-mc__chip',
        attrs: { 'data-status': item.status },
        text: STATUS_LABELS[item.status] ?? '',
      });
      if (!STATUS_LABELS[item.status]) chip.hidden = true;

      const children = [
        posterFor(item),
        el('div', { class: 'hd-mc__card-title', text: item.title, attrs: { ...NAME } }),
        el('div', {
          class: 'hd-mc__card-year',
          text: [item.year, item.media_type === 'tv' ? 'Series' : null]
            .filter(Boolean).join(' · '),
        }),
        chip,
      ];

      // The two poster button states of §03: "Request" on a not-requested
      // title, and a *disabled* "Queued" on a requested one — requested means
      // the button refuses to double-fire, and the refusal is visible rather
      // than the button simply vanishing.
      const queuedButton = () => {
        const done = el('button', {
          class: ['hd-mc__request', 'hd-mc__request--queued'],
          attrs: { type: 'button', disabled: 'disabled' },
          text: 'Queued',
        });
        done.disabled = true;
        return done;
      };

      if (requestable && item.status === 'not_requested') {
        const button = el('button', {
          class: 'hd-mc__request',
          attrs: { type: 'button' },
          text: 'Request',
        });
        button.addEventListener('pointerdown', (event) => event.stopPropagation());
        button.addEventListener('click', async (event) => {
          event.stopPropagation();
          // Optimistic: the chip says Requested and the button becomes the
          // disabled Queued at once, reverting on failure — a failed request
          // showing "Requested" would be a lie that costs somebody their
          // film night.
          button.disabled = true;
          button.textContent = 'Queued';
          button.classList.add('hd-mc__request--queued');
          chip.hidden = false;
          chip.dataset.status = 'requested';
          chip.textContent = STATUS_LABELS.requested;
          try {
            await live().api?.mediaRequest?.(item.media_type, item.tmdb_id);
            notify(`Requested ${item.title}`, 'info');
          } catch (error) {
            if ((error?.status === 409 || String(error?.message ?? '').startsWith('409'))) {
              // Someone beat us to it; "Requested" is the truth after all.
              notify(`${item.title} was already requested`, 'info');
              return;
            }
            button.disabled = false;
            button.textContent = 'Request';
            button.classList.remove('hd-mc__request--queued');
            chip.dataset.status = item.status;
            chip.textContent = STATUS_LABELS[item.status] ?? '';
            // A Kid or Guest screen is refused (#103): the server's reason in the
            // screen's words ("Ask an adult", core/access.js), said calmly.
            notify(error?.message ?? 'Request failed',
              error?.code === 'not_permitted' ? 'info' : 'error');
          }
        });
        children.push(button);
      } else if (requestable && item.status === 'requested') {
        children.push(queuedButton());
      }

      const cardEl = el('div', { class: 'hd-mc__card', children });

      // "Play" — only titles actually on Plex ('partial' counts: some
      // seasons is still watchable tonight). One button; where it plays is
      // asked after the press, so a poster is not a column of rooms.
      if (item.status === 'available' || item.status === 'partial') {
        const progress = el('div', {
          class: 'hd-mc__watch-status',
          attrs: { role: 'status' },
        });
        // The ladder the chain climbs (§02). Empty until a press starts one;
        // it stays after the chain finishes — the log is the receipt.
        const chain = el('div', { class: 'hd-mc__chain', attrs: { role: 'status' } });
        const box = el('div', { class: 'hd-mc__watch' });
        watchTargets.then((targets) => {
          // This screen first, where it may play video itself (#234).
          const places = () => [...(watchHere() ? [null] : []), ...targets];
          const count = places().length;
          if (!count) return;
          const play = el('button', {
            class: 'hd-mc__watch-btn',
            attrs: { type: 'button', 'aria-label': t('watch.playTitle', { title: item.title }) },
            text: t('watch.play'),
          });
          if (count > 1) play.setAttribute('aria-haspopup', 'dialog');
          const go = (target) => (target
            ? watchOnTv(item, target, play, chain, progress)
            : playOnThisScreen(item, play, progress));
          play.addEventListener('pointerdown', (event) => event.stopPropagation());
          play.addEventListener('click', (event) => {
            event.stopPropagation();
            const now = places();
            // One place: it plays there. More: the same sheet "play on…" uses.
            if (now.length === 1) go(now[0]);
            else if (now.length) {
              openSheet(t('watch.where', { title: item.title }), now.map((target) => ({
                name: target ? target.name : t('watch.here'),
                run: () => go(target),
              })));
            }
          });
          box.append(play);
        });
        cardEl.append(box, chain, progress);
      }

      return cardEl;
    };

    /** How often the running chain's ladder repaints from the server. */
    const CHAIN_POLL_MS = 1000;

    /** On this screen itself (runtime/wall-watch.js): a failure is said on the card. */
    async function playOnThisScreen(item, play, progress) {
      play.disabled = true;
      play.setAttribute('aria-busy', 'true');
      try {
        await playTitleHere(item, { status: progress });
      } finally {
        play.disabled = false;
        play.removeAttribute('aria-busy');
      }
    }

    async function watchOnTv(item, target, play, chain, progress) {
      play.disabled = true;
      delete progress.dataset.tone;
      progress.textContent = '';

      // The ladder appears at once, first rung doing, and repaints from the
      // server's real steps while the POST is in flight. Every rung is the
      // orchestrator's own report — the poll only asks sooner than the
      // single answer would arrive (§02: "each step reports honestly — a
      // spinner is not").
      renderChain(chain, chainModel([], { running: true, title: item.title }));
      const poll = setInterval(async () => {
        const record = await live().api?.mediaWatchProgress?.(target.name);
        if (!record || !chain.isConnected) return;
        // Only a live chain repaints from the poll: the POST's final answer
        // below is the authority for the finished ladder, and a stale idle
        // poll must not blank a strip the response already painted.
        if (record.running) {
          renderChain(
            chain,
            chainModel(record.steps, { running: true, title: item.title }),
          );
        }
      }, CHAIN_POLL_MS);

      try {
        const year = Number.parseInt(item.year, 10);
        const body = await live().api?.mediaWatch?.(
          target.name, item.media_type, item.title,
          Number.isFinite(year) ? year : null,
        );
        const steps = body?.steps ?? [];
        // The finished ladder stays on the card: success keeps its ✓s (the
        // step log is the receipt, not debris), and failure shows exactly
        // which rung broke with the server's own sentence under it — "TV
        // woke but Plex never appeared" is actionable, an apology is not.
        renderChain(chain, chainModel(steps, { running: false, title: item.title }));
        if (body?.ok) {
          notify(`Playing ${isolate(item.title)} on ${isolate(target.name)}`, 'info');
        } else {
          progress.dataset.tone = 'error';
          progress.textContent = 'Could not start playback';
        }
      } catch (error) {
        renderChain(chain, []);
        if ((error?.status === 409 || String(error?.message ?? '').startsWith('409'))) {
          // The server refused because a chain is already running for that
          // room — someone else's press is mid-flight. Not a rollback.
          progress.textContent = `Already starting something on ${isolate(target.name)}`;
        } else {
          notify(error?.message ?? 'Could not start playback', 'error');
        }
      } finally {
        clearInterval(poll);
        play.disabled = false;
      }
    }

    // --- search flow -------------------------------------------------------

    // A stale response must never overwrite a newer one: only the latest
    // search's results are allowed to render.
    let searchSeq = 0;

    async function runSearch(raw) {
      const query = String(raw ?? '').trim();
      if (!query) return;
      const seq = ++searchSeq;
      status.textContent = 'Searching…';
      try {
        const body = await live().api?.mediaSearch?.(query);
        if (seq !== searchSeq) return;
        const results = body?.results ?? [];
        resultsRail.replaceChildren(...results.map((item) => card(item)));
        resultsHost.hidden = results.length === 0;
        status.textContent = results.length ? '' : `Nothing found for “${isolate(query)}”`;
      } catch (error) {
        if (seq !== searchSeq) return;
        resultsHost.hidden = true;
        status.textContent = '';
        notify(error?.message ?? 'Search failed', 'error');
      }
    }

    // --- recently added ----------------------------------------------------

    let loadRecent = () => {};
    if (ctx.config?.show_recent !== false) {
      // What the rail shows, so reading it again repaints only on a change: the
      // window keeps this page between opens (pages/window-keep.js), and the
      // same posters rebuilt on every open would load in again.
      let shown = '';
      const paintRecent = (items) => {
        if (!items.length) return;
        const signature = JSON.stringify(items);
        if (signature === shown) return;
        shown = signature;
        recentRail.replaceChildren(
          ...items.map((item) => card(item, { requestable: false })),
        );
        recentHost.hidden = false;
      };
      // The previous mount's rail, painted before the fetch answers — a tab
      // change remounts this card, and "New on Plex" used to pop in late on
      // every switch. Keyed by the session's api object, same isolation
      // reasoning as the calendar's warm cache.
      const cached = recentCache.get(live().api);
      if (cached) paintRecent(cached);
      loadRecent = () => Promise.resolve(live().api?.mediaRecent?.())
        .then((body) => {
          const items = body?.items ?? [];
          if (items.length && live().api) recentCache.set(live().api, items);
          paintRecent(items);
        })
        .catch(() => {}); // an empty rail, not an error banner
      loadRecent();
    }

    // A house without Overseerr keeps the browse surface and loses the rest.
    Promise.resolve(live().api?.mediaStatus?.())
      .then((body) => {
        if (body && body.available === false) {
          searchForm.hidden = true;
          status.textContent = ctx.mode === 'edit'
            ? 'Overseerr is not configured — Settings → Connections.'
            : '';
        }
      })
      .catch(() => {});

    // --- browsing Plex through HA ------------------------------------------

    // Breadcrumb stack of {title, id, type}; the root is entry zero.
    const crumbs = [];

    async function loadBrowse(node) {
      const entityId = live().config?.entity_id;
      if (!entityId) return;
      browseHost.hidden = false;
      browseList.replaceChildren(
        el('div', { class: 'hd-mc__hint', text: 'Loading…' }),
      );
      try {
        const body = await live().api?.mediaBrowse?.(
          entityId, node?.id ?? null, node?.type ?? null,
        );
        renderBrowse(body ?? { children: [] });
      } catch {
        browseList.replaceChildren(
          el('div', { class: 'hd-mc__hint', text: 'Could not browse the library.' }),
        );
      }
    }

    function renderBrowse(body) {
      crumbTitle.textContent = crumbs.length
        ? body.title || crumbs[crumbs.length - 1].title
        : body.title || 'On Plex';
      backButton.hidden = crumbs.length === 0;

      const rows = (body.children ?? []).map((child) => {
        const row = el('button', {
          class: 'hd-mc__row',
          attrs: { type: 'button' },
          children: [
            el('span', { class: 'hd-mc__row-title', text: child.title, attrs: { ...NAME } }),
            el('span', {
              // The chevron is drawn pointing down and rotated to point into
              // the level it opens; the play glyph stays upright.
              class: child.can_expand ? 'hd-mc__row-more' : 'hd-mc__row-play',
              children: [iconEl(child.can_expand ? ICONS.chevronDown : ICONS.play, { size: 20 })],
            }),
          ],
        });
        row.addEventListener('pointerdown', (event) => event.stopPropagation());
        row.addEventListener('click', (event) => {
          event.stopPropagation();
          if (child.can_expand) {
            crumbs.push({
              title: child.title,
              id: child.media_content_id,
              type: child.media_content_type,
            });
            loadBrowse(crumbs[crumbs.length - 1]);
          } else if (child.can_play) {
            openPicker(child);
          }
        });
        return row;
      });
      browseList.replaceChildren(
        ...(rows.length ? rows : [el('div', { class: 'hd-mc__hint', text: 'Nothing here.' })]),
      );
    }

    function browseBack() {
      crumbs.pop();
      loadBrowse(crumbs[crumbs.length - 1] ?? null);
    }

    if (ctx.config?.entity_id) loadBrowse(null);

    // --- the "play on…" sheet -----------------------------------------------
    // One sheet for both questions: where a title plays (a poster's Play),
    // and which player a browsed item is cast to.

    let picker = null;
    let pickerOrigin = null;
    const closePicker = () => {
      if (!picker) return;
      // The keyboard goes back to the button that asked.
      const back = picker.contains(document.activeElement) && pickerOrigin?.isConnected;
      picker.remove();
      picker = null;
      if (back) pickerOrigin.focus();
      pickerOrigin = null;
    };

    /** @param {string} heading the question; @param {{name, state?, run}[]} choices */
    function openSheet(heading, choices) {
      closePicker();
      pickerOrigin = document.activeElement;
      const press = (run) => ({
        click: (event) => {
          event.stopPropagation();
          closePicker();
          run?.();
        },
        pointerdown: (event) => event.stopPropagation(),
      });
      const rows = choices.map(({ name, state, run }) => el('button', {
        class: 'hd-mc__target',
        attrs: { type: 'button' },
        children: [
          el('span', { class: 'hd-mc__target-name', text: name, attrs: { ...NAME } }),
          state ? el('span', { class: 'hd-mc__target-state', text: state }) : null,
        ],
        on: press(run),
      }));
      picker = el('div', {
        class: 'hd-mc__picker',
        attrs: { role: 'dialog', 'aria-label': heading },
        children: [
          el('div', { class: 'hd-mc__picker-title', text: heading }),
          ...rows,
          el('button', {
            class: 'hd-mc__target hd-mc__target--cancel',
            attrs: { type: 'button' },
            text: t('watch.cancel'),
            on: press(),
          }),
        ],
        on: {
          keydown: (event) => {
            if (event.key !== 'Escape') return;
            event.stopPropagation();
            closePicker();
          },
        },
      });
      root.appendChild(picker);
      rows[0]?.focus();
    }

    function openPicker(item) {
      closePicker();
      const now = live();
      const targets = Array.isArray(now.config?.cast_targets)
        ? now.config.cast_targets.filter((id) => typeof id === 'string' && id)
        : [];
      if (!targets.length) {
        notify('No “play on” targets configured for this card', 'error');
        return;
      }
      openSheet(t('watch.where', { title: item.title }), targets.map((entityId) => ({
        name: targetName(now.states, entityId),
        state: now.states?.[entityId]?.state ?? 'unknown',
        run: async () => {
          try {
            // play_media only — never turn_on. A Harmony-managed TV is woken
            // by its hub (the media tile's power path), not by us.
            await live().callService('media_player', 'play_media', {
              target: { entity_id: entityId },
              serviceData: {
                media_content_id: item.media_content_id,
                media_content_type: item.media_content_type,
              },
            });
            notify(`Playing ${isolate(item.title)} on ${isolate(targetName(now.states, entityId))}`, 'info');
          } catch (error) {
            notify(error?.message ?? 'Could not start playback', 'error');
          }
        },
      })));
    }

    // Kept between opens by the window (pages/window-keep.js): "New on Plex"
    // read again under the rail it shows; a search on screen is left as it is.
    root._face = { refresh: () => { loadRecent(); youtubePart?._refs.refresh(); } };
    root._refs = {
      input, status, resultsHost, resultsRail, recentHost, recentRail,
      browseHost, browseList, crumbTitle, backButton, runSearch, openPicker,
      favoritesHost, favoritesRow: favorites.root, refreshFavorites, musicButton,
      getPicker: () => picker,
      getYoutube: () => youtubePart,
    };
    return root;
  },

  update(element, ctx) {
    // Everything here is service-backed; state changes only matter to the
    // handlers, which read the live context off the element at event time —
    // except the favorites row, whose whole face is "is this player idle".
    element._ctx = ctx;
    element._refs?.refreshFavorites?.();
  },
};

export default mediaCenterWidget;
