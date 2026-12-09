/**
 * The media tile — FR-W-2.
 *
 * Five hundred lines that were `widgets/tier1.js` until C2-core, moved
 * verbatim: the same five exported names, the same rendered DOM. `tier1.js`
 * still forwards every name so no importer moves in this commit; the widget
 * batches repoint them one at a time and each forward names the batch that
 * removes it.
 *
 * The tile's stylesheet is still `runtime/css/widgets/media.css`, which also
 * carries the global `[hidden]` rule and the camera's color — two things that
 * are not the media tile, and that a split of that file must re-home first.
 */

import { NAME, el, icon as iconEl, resolvePicture, setText } from '../core/dom.js';
import { friendlyName } from '../core/format.js';
import { ICONS } from '../core/icons.js';
import { playerPhase } from '../core/playing.js';
import { openMediaDetail, progressOf } from '../detail/media.js';
import { openMusicSearch } from '../pages/music-lazy.js';
import { createTile, trackPress, updateTile } from './base.js';
import { createFavoritesRow } from './favorites.js';
import { setBackground } from '../core/picture-bg.js';
import { iconButton } from '../parts/icon-button.js';
import { Measure } from '../parts/viz.js';

// --- Media -----------------------------------------------------------------

/**
 * Which of a tile's players it should drive right now.
 *
 * "How do we pick which speakers or group of speakers a media widget drives" —
 * this is the answer for the tile. A tile configured with several players is a
 * *set*, and the one to control is whichever of them is doing something: the
 * playing one, else the paused one, else the first, so an idle pair still shows
 * a tile you can start. Sonos moves the "playing" state between members as
 * groups form and break, which is why this is resolved on every update rather
 * than bound once at render.
 */
export function activePlayerOf(config, states) {
  const configured = Array.isArray(config?.entity_ids) && config.entity_ids.length
    ? config.entity_ids
    : config?.entity_id ? [config.entity_id] : [];
  if (!configured.length) return null;
  const byState = (wanted) => configured.find((id) => states?.[id]?.state === wanted);
  return byState('playing') ?? byState('paused') ?? configured[0];
}

// media_player supported_features bits (Home Assistant's own constants).
const SUPPORT_TURN_ON = 128;
const SUPPORT_TURN_OFF = 256;

/** Whether this player has real power states, i.e. is a TV and not a speaker. */
export function supportsPower(state) {
  const features = state?.attributes?.supported_features ?? 0;
  return (features & (SUPPORT_TURN_ON | SUPPORT_TURN_OFF)) !== 0;
}

/**
 * The authored app shortcuts for a media card.
 *
 * Authored, not discovered: an Android TV hides its source list while it is
 * off, which is exactly when "turn on straight into Plex" is wanted — so the
 * board says which apps this card offers. Written as "Plex, YouTube", or
 * "Name=Source" where the launcher's source id differs from the label.
 */
export function parseApps(config) {
  const raw = config?.apps;
  const entries = Array.isArray(raw)
    ? raw.map((app) => (typeof app === 'string' ? { name: app, source: app } : app))
    : typeof raw === 'string'
      ? raw.split(',').map((token) => {
          const [name, source] = token.split('=').map((part) => part.trim());
          return { name, source: source || name };
        })
      : [];
  return entries.filter((app) => app?.name && app?.source);
}

export const mediaWidget = {
  type: 'media',
  displayName: 'Media player',
  category: 'entity',
  defaultSize: { w: 6, h: 4 },
  minSize: { w: 3, h: 2 },
  supportedDomains: ['media_player'],
  configSchema: [
    { key: 'entity_id', type: 'entity', label: 'Media player', required: true,
      domains: ['media_player'] },
    // Several players as one tile — "this tile is the office pair". The tile
    // drives whichever of them is active, and its detail screen offers exactly
    // these rooms to join and leave rather than every speaker in the house.
    { key: 'entity_ids', type: 'entity-list', label: 'Speakers (optional set)',
      domains: ['media_player'] },
    { key: 'name', type: 'text', label: 'Name override' },
    { key: 'show_artwork', type: 'boolean', label: 'Show artwork', default: true },
    // "Plex, YouTube" — or "Name=Source" when the launcher id differs. See
    // parseApps for why these are authored rather than read off the TV.
    { key: 'apps', type: 'text', label: 'App shortcuts (comma-separated)' },
    // Power routed through the room's Harmony rather than at the TV directly:
    // forcing the panel on behind the hub's back leaves the physical remote
    // convinced everything is off, and its buttons dead until someone presses
    // its ON. A remote entity or the hub's activities select both work.
    { key: 'power_entity', type: 'entity', label: 'Power via (a universal remote, e.g. Harmony)',
      domains: ['remote', 'select'] },
    { key: 'power_activity', type: 'text', label: 'Power-on activity' },
    // Where app launches go. An Android TV that hides select_source still
    // opens apps through its remote entity's activity deep-link.
    { key: 'app_entity', type: 'entity', label: 'Launch apps via',
      domains: ['remote'] },
    // The idle face: favorites that *start* music through Music Assistant.
    // "Morning jazz=library://playlist/5, …" in the admin's text field; boards
    // may also author the canonical [{name, uri}] form. See widgets/favorites.js.
    { key: 'favorites', type: 'text', label: 'Favorites (Name=MA uri, comma-separated)' },
    // Only for the house whose Music Assistant player is not simply wearing
    // the entity's friendly name — matching is by name and never fuzzy.
    { key: 'music_player', type: 'text', label: 'Music Assistant player (override)' },
  ],
  render(ctx) {
    // Resolved per call rather than captured: on a tile that is a *set* of
    // players, "the player" is whichever member is active right now, and Sonos
    // moves that between members as groups form and break. A captured id would
    // pause the wrong room an hour after the group changed. `root` is assigned
    // below; these closures only run from event handlers, after it exists.
    const live = () => root?._ctx ?? ctx;
    const target = () =>
      activePlayerOf(live().config, live().states) ?? live().config?.entity_id ?? '';
    // `control` is the button that fired, so it wears the round trip and how
    // it ended (trackPress) — the transport, the power pair and the app chips
    // all route through here.
    const call = (service, data = {}, control = null) =>
      trackPress(control, live().callService('media_player', service, {
        target: { entity_id: target() },
        serviceData: data,
      })).catch((error) => live().notify?.(error?.message ?? 'Media command failed', 'error'));

    const artwork = el('div', { class: 'hd-media__art' });
    const title = el('div', { class: 'hd-media__title', attrs: { ...NAME } });
    const artist = el('div', { class: 'hd-media__artist', attrs: { ...NAME } });
    const playPause = iconButton('Play/pause', ICONS.play, (event) => call('media_play_pause', {}, event.currentTarget));
    // The one control you should never hunt for, drawn the way the artifact's
    // now-playing bar draws it: a round accent button, not a gray glyph
    // hiding between prev and next.
    playPause.classList.add('hd-media__playpause');
    // The artifact's thin progress line — the accent strip riding the card's
    // own foot (the dock draws it at `inset: auto 0 0 0`), not a pill floating
    // mid-card. Only a track with a real duration earns one — live TV and
    // radio have no 42%.
    const progressFill = el('i');
    const progress = el('div', { class: 'hd-media__progress', children: [progressFill] });
    const volume = Measure();

    // No volume on the board face. The artifact's dock carries art, title and
    // transport and nothing else; per-room volume lives one hold away in the
    // media detail, labeled and next to the room it belongs to. The unlabelled
    // amber bar on the kitchen card — indistinguishable from the progress
    // line above it — is exactly what this face must not grow back.

    // The player the card is describing *right now* — handlers need the same
    // resolution update() uses, or a power tap would consult a stale state.
    const shownState = () => {
      const now = live();
      const active = activePlayerOf(now.config, now.states);
      return (active && now.states?.[active]) ?? now.state;
    };
    const isOff = (state) => playerPhase(state) === 'off';

    const callTo = (domain, service, entityId, data = {}, control = null) =>
      trackPress(control, live().callService(domain, service, {
        target: { entity_id: entityId },
        serviceData: data,
      })).catch((error) => live().notify?.(error?.message ?? 'Media command failed', 'error'));

    // Power goes through the room's Harmony when the board names one, so the
    // physical remote and the TV agree about whether the room is on. The plain
    // media_player pair stays as the fallback for a TV with no hub.
    const powerOn = (control = null) => {
      const entityId = live().config?.power_entity;
      const activity = live().config?.power_activity;
      if (entityId?.startsWith('remote.')) {
        return callTo('remote', 'turn_on', entityId, activity ? { activity } : {}, control);
      }
      if (entityId?.startsWith('select.')) {
        return callTo('select', 'select_option', entityId, { option: activity }, control);
      }
      return call('turn_on', {}, control);
    };
    const powerOff = (control = null) => {
      const entityId = live().config?.power_entity;
      if (entityId?.startsWith('remote.')) return callTo('remote', 'turn_off', entityId, {}, control);
      // The Harmony select's own idle option; the hub names it, not the board.
      if (entityId?.startsWith('select.')) {
        return callTo('select', 'select_option', entityId, { option: 'power_off' }, control);
      }
      return call('turn_off', {}, control);
    };

    // Power, as the state-aware pair a remote has: an off TV offers one big
    // "Turn on"; a running one offers a small standby button beside the
    // transport. A select saying "power_off" is neither.
    const powerButton = iconButton('Turn off', ICONS.powerStandby, (event) => powerOff(event.currentTarget));
    powerButton.classList.add('hd-media__power');
    const turnOn = el('button', {
      class: 'hd-media__turnon',
      attrs: { type: 'button' },
      children: [
        iconEl(ICONS.powerStandby, { size: 26 }),
        el('span', { text: 'Turn on' }),
      ],
      on: {
        click: (event) => {
          event.stopPropagation();
          powerOn(event.currentTarget);
        },
        pointerdown: (event) => event.stopPropagation(),
      },
    });

    // Launch chips. From off this is the two-step the remote in the drawer
    // cannot do: wake the room and land in the app. The launch itself goes
    // through the Android TV's remote entity where the board names one — its
    // activity deep-link opens apps on TVs whose media_player hides
    // select_source entirely (this one does).
    const launch = (app, control = null) => {
      const wake = isOff(shownState()) ? powerOn() : Promise.resolve();
      const appEntity = live().config?.app_entity;
      const open = () =>
        appEntity?.startsWith('remote.')
          ? callTo('remote', 'turn_on', appEntity, { activity: app.source }, control)
          : call('select_source', { source: app.source }, control);
      return wake.then(open);
    };
    const apps = el('div', { class: 'hd-media__apps' });

    // The idle face's favorite chips — one tap from rest starts music. The
    // target resolves per tap like every other control here, so a set tile
    // plays at whichever member is active.
    const favorites = createFavoritesRow({
      live,
      targetEntity: () => target(),
      // The row shows and hides on Music Assistant's own schedule, not only
      // on state batches — a wall card can sit static for minutes while the
      // async answer lands. Blankness and the fit are both derived from what
      // is visible, so both are re-taken whenever that changes.
      onShown: () => { paintBlank(); root._fit?.reflow(); },
    });

    // Search is the music face's front door (§01) and it must be VISIBLE —
    // the desk's Media tab had no way into search at all (USER-REPORTED).
    // The chip opens the shared music sheet with THIS card's room already
    // pressed, resolved per tap like every other control here. Gated on
    // Music Assistant actually existing, same rule as the favorites chips:
    // a house without it never grows a button that faults when pressed.
    const searchChip = el('button', {
      class: ['hd-btn', 'hd-media__search'],
      attrs: { type: 'button' },
      children: [iconEl(ICONS.search, { size: 18 }), el('span', { text: 'Find music' })],
      on: {
        click: (event) => {
          event.stopPropagation();
          const now = live();
          const entityId = target();
          const preferName =
            now.config?.music_player
            || friendlyName((entityId && now.states?.[entityId]) ?? now.state, {}, entityId);
          openMusicSearch(now, { origin: root, preferName });
        },
        pointerdown: (event) => event.stopPropagation(),
      },
    });
    searchChip.hidden = true;
    Promise.resolve()
      .then(() => live().api?.musicStatus?.())
      .then((status) => {
        if (status?.available !== true) return;
        searchChip.hidden = false;
        // The chip arriving changes the face's blankness and how much the
        // rows below want; both are derived, so both are re-taken.
        paintBlank();
        root._fit?.reflow();
      })
      .catch(() => {});

    // The artifact's dock, as the face: one horizontal band — art on the
    // left, the words in the middle, the transport on the right. The chip
    // rows (apps, favorites, search) stack *below* the band, so a narrow card
    // folds chips and never crams the band into a portrait pile.
    const dock = el('div', {
      class: 'hd-media__dock',
      children: [
        artwork,
        el('div', { class: 'hd-media__titles', children: [title, artist] }),
        el('div', {
          class: 'hd-media__transport',
          children: [
            iconButton('Previous', ICONS.previous, (event) => call('media_previous_track', {}, event.currentTarget)),
            playPause,
            iconButton('Next', ICONS.next, (event) => call('media_next_track', {}, event.currentTarget)),
            powerButton,
          ],
        }),
      ],
    });
    const body = el('div', {
      class: 'hd-media',
      children: [
        dock,
        turnOn,
        apps,
        favorites.root,
        searchChip,
        progress,
      ],
    });

    const { root, refs } = createTile(ctx, { extraClass: 'hd-tile--media', body });
    // The tile's child, outside the measured body (see entity-group.js).
    root.append(volume.root);

    // Whether the idle face has anything at all to say. A card with no
    // favorites authored, no app shortcuts and no Music Assistant idles as a
    // header floating over a void — the bedroom wall's tall media card
    // measured 385px of it. The class hands the stylesheet that fact so the
    // empty-art glyph can stand in for the silence. Derived from what is
    // visible rather than set piecemeal, because four different writers
    // (state batches, the two Music Assistant answers, the off face) each
    // change one input and none of them knows about the others.
    const paintBlank = () => {
      root.classList.toggle('is-blank',
        root.classList.contains('is-idle')
        && favorites.root.hidden && apps.hidden && searchChip.hidden && turnOn.hidden);
    };

    // What a media card gives up, in order.
    //
    // The dock is the card: art, what is playing, and the transport. Under it
    // sit as many as four chip rows, and a card carrying all of them was the
    // census's 68px spill — app shortcuts, favorites, the search door and the
    // progress line stacked below a band that had already taken its room.
    //
    // App shortcuts go first: they are a convenience for starting something,
    // and the card is usually looked at while something is already on.
    // Favorites next, for the same reason. The search chip is last of the
    // rows, because a card with no way into search is the exact complaint that
    // put it there — and the progress line survives everything, because it is
    // one thin rule and it is the only thing on the card that answers "how far
    // through".
    root._fitPlan = () => ({
      // `.hd-media` clips, so the rows below the dock overflow *it* and never
      // reach the card's own scrollHeight: the tile measured as fitting with
      // the search chip laid out 110px past its bottom edge.
      regions: [body],
      steps: [
        { tier: 'decorative', node: apps },
        { tier: 'preferred', node: favorites.root },
        { tier: 'preferred', node: searchChip },
        { tier: 'preferred', node: progress },
      ],
    });

    // Hold opens the full screen: the artwork at size, transport, and — the
    // part every other dashboard leaves out — which rooms it is playing in.
    root._openMedia = () => {
      const now = live();
      const configured = Array.isArray(now.config?.entity_ids) && now.config.entity_ids.length
        ? now.config.entity_ids
        : null;
      // A tile with a named set offers exactly those rooms to join and leave.
      // A single-player tile passes null and the sheet derives its own rooms
      // from the board — `speakersIn` handed it every media_player the panel
      // was subscribed to, which is the whole house and is the "1 of 9".
      openMediaDetail(target(), now, { speakers: configured, origin: root });
    };
    root._refs = { ...refs, artwork, title, artist, playPause, powerButton, dock,
      turnOn, apps, favorites, launch, progress, progressFill, searchChip, paintBlank, volume };
    this.update(root, ctx);
    return root;
  },
  update(root, ctx) {
    const refs = root._refs;
    if (!refs) return;
    // Only a hold the author actually set wins: a widget arrives from the
    // server with `hold: null`, and spreading that over the default would
    // write the null on top of it.
    updateTile(root, refs, {
      ...ctx,
      openMediaDetail: root._openMedia,
      actions: ctx.actions?.hold
        ? ctx.actions
        : { ...ctx.actions, hold: { action: 'media-detail' } },
    });

    // The *active* member's state, not the configured anchor's. A set tile that
    // showed the anchor's metadata while controlling the active member would
    // display the kitchen's silence over the office's song — two rooms on one
    // card, each described by the other.
    const active = activePlayerOf(ctx.config, ctx.states);
    const shown = (active && ctx.states?.[active]) ?? ctx.state;
    const attributes = shown?.attributes ?? {};
    const appList = parseApps(ctx.config);
    // The app by the name a person knows it by. An Android TV reports the
    // package id ("com.plexapp.android"); the authored chip list is also the
    // dictionary for reading it back. An unmatched package id shows nothing —
    // a database key is not a subtitle.
    const rawApp = String(attributes.app_name ?? '');
    const appLabel =
      appList.find((app) => app.source === rawApp || app.name === rawApp)?.name ??
      (rawApp.includes('.') ? '' : rawApp);
    // Only a real title goes in the title slot. The header's value line
    // already says "Idle"/"Off"; repeating it at display size was the card
    // agreeing with itself out loud.
    setText(refs.title, attributes.media_title ?? '');
    setText(refs.artist, attributes.media_artist ?? appLabel);

    // Artwork URLs come from HA and are rendered as a background image only
    // after scheme validation (FR-SEC-6) — and through the backend's picture
    // proxy, because HA's host-relative art paths 404 against the panel's own
    // origin. The proxy URL's query is already component-encoded, so it is not
    // wrapped in encodeURI, which would double-encode every % escape.
    if (ctx.config?.show_artwork !== false) {
      // The active member's picture belongs to the active member's id — the
      // proxy asks HA by entity, and asking with the anchor's id would fetch
      // the kitchen's silence instead of the office's cover.
      const shownId = (active && ctx.states?.[active])
        ? active
        : (ctx.config?.entity_id ?? ctx.config?.entity ?? '');
      const url = resolvePicture(shownId, attributes.entity_picture);
      // Decoded before it goes on (core/picture-bg.js): no frame of empty art.
      setBackground(refs.artwork, url);
      refs.artwork.classList.toggle('is-empty', !url);
      // Nothing playing, or a source with no artwork: show the speaker rather
      // than an empty gray rectangle that reads as a broken image.
      refs.artwork.replaceChildren(
        ...(url ? [] : [iconEl(ICONS.speaker, { size: 28 })]),
      );
    }

    // The idle face's favorite chips: shown only while nothing is on. An
    // active player — playing, paused, buffering — keeps the normal
    // now-playing face, and the chips leave rather than crowd it.
    const activeFace = ['playing', 'paused'].includes(playerPhase(shown));
    refs.favorites?.refresh(!activeFace);
    // The artifact's idle face is "one quiet Play… chip when the house is
    // silent" — favorites and the search door, not a transport for nothing.
    // The dock (art, track, prev/play/next) belongs to a player with a track;
    // idle, it stands down and the chips are the whole voice.
    root.classList.toggle('is-idle', !activeFace);

    const playing = playerPhase(shown) === 'playing';
    refs.playPause.replaceChildren(iconEl(playing ? ICONS.pause : ICONS.play, { size: 24 }));
    root.classList.toggle('is-on', playing);
    // Empty is one quiet sentence where the value goes. "Idle" is the
    // integration's word; the person looking at a silent speaker is asking
    // whether anything is on, and the answer is set under the name — not a
    // speaker glyph floating mid-card (the `is-blank` dock, retired: the
    // stylesheet no longer brings it back). A TV that is off still says Off.
    // The strict `'idle'` string stays (D-f): `playerPhase` folds `'on'` and
    // `'unknown'` into `idle`, and a player that says only "On" saying
    // "Nothing playing" is a text change with no defect behind it.
    if (shown?.state === 'idle') setText(refs.valueNode, 'Nothing playing');

    // The artifact's thin progress line. Null means no honest fraction to
    // draw (live TV, radio), and the line leaves rather than sitting empty.
    const fraction = progressOf(shown);
    if (refs.progress) {
      refs.progress.hidden = fraction === null;
      // scaleX, not width: the stylesheet glides it between updates on the
      // compositor, where a width transition would relayout per frame (#113).
      if (fraction !== null) refs.progressFill.style.transform = `scaleX(${fraction.toFixed(4)})`;
    }
    // The volume as the theme draws it (parts/viz.js): hidden with no theme.
    if (refs.volume) {
      const level = Number(shown?.attributes?.volume_level);
      const on = Number.isFinite(level) && !['off', 'unavailable', 'standby'].includes(shown?.state);
      refs.volume.root.hidden = !on;
      refs.volume.set(on ? level : null);
    }

    // The remote face. Only a player with real power states (a TV, not a
    // speaker) swaps between "one big Turn on" and "transport with a standby
    // button" — a Sonos card is exactly what it was before.
    const powered = supportsPower(shown);
    const off = playerPhase(shown) === 'off';
    root.classList.toggle('is-off', powered && off);
    refs.turnOn.hidden = !(powered && off);
    refs.powerButton.hidden = !powered || off;
    // The dock stands down on the idle and off faces as an attribute, not
    // only by class rule: the stylesheet anchors these faces' chips to the
    // card's foot by the first *visible* child, and "visible" has to be
    // something a selector can read.
    if (refs.dock) refs.dock.hidden = !activeFace || (powered && off);

    refs.apps.hidden = !appList.length;
    if (appList.length) {
      // app_name is what an Android TV reports while running; source is what
      // select_source set. Either one lights the matching chip.
      const current = String(attributes.app_name ?? attributes.source ?? '');
      const signature = current + '|' + appList.map((app) => `${app.name}=${app.source}`).join(',');
      if (refs.apps.dataset.signature !== signature) {
        refs.apps.dataset.signature = signature;
        refs.apps.replaceChildren(
          ...appList.map((app) =>
            el('button', {
              class: ['hd-btn', 'hd-btn--sm',
                current === app.name || current === app.source ? 'hd-btn--primary' : null],
              attrs: { type: 'button' },
              children: [el('span', { text: app.name, attrs: { ...NAME } })],
              on: {
                click: (event) => {
                  event.stopPropagation();
                  refs.launch(app, event.currentTarget);
                },
                pointerdown: (event) => event.stopPropagation(),
              },
            }),
          ),
        );
      }
    }
    // Which chip rows are on the card is decided above, per state — the idle
    // face grows favorites, a TV that is off grows a Turn on button. That
    // changes how much room the rows below want, so the fit is re-taken after
    // it rather than before — and blankness is re-derived first, since it is
    // a fact about exactly those visibility decisions.
    refs.paintBlank?.();
    root._fit?.reflow();
  },
};

