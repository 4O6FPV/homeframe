/**
 * The media command center — #111.
 *
 * What matters here, in order: a request button that cannot lie (optimistic,
 * reverts on failure, and treats "someone beat you to it" as the truth it is);
 * a search whose stale responses can never overwrite newer ones; a cast path
 * that is exactly one `play_media` — never `turn_on`, because the office TV
 * is Harmony-managed and waking rooms is the media tile's job; and the
 * `cast_targets` config key being in the entity-collection mirror, so the
 * picker's states are actually subscribed.
 */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import mediaCenterWidget, {
  chainModel, posterUrl, stepTrail,
} from './media-center.js';
import { collectEntityIds } from '../runtime/renderer.js';

// Whether this screen may play video itself (#234), and its "This screen" play.
const wall = vi.hoisted(() => ({ may: false, play: null }));
vi.mock('../runtime/wall-watch.js', async (importOriginal) => ({
  ...(await importOriginal()),
  watchHere: () => (wall.may ? { youtube: false, volume: 40 } : null),
  playTitleHere: (...args) => wall.play(...args),
}));

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

const AVAILABLE = {
  media_type: 'movie', tmdb_id: 693134, title: 'Dune: Part Two', year: '2024',
  overview: '', poster: '/dune2poster.jpg', status: 'available',
};
const UNREQUESTED = {
  media_type: 'movie', tmdb_id: 929590, title: 'Civil War', year: '2024',
  overview: '', poster: '/civilwarposter.jpg', status: 'not_requested',
};

function makeCtx(overrides = {}) {
  return {
    config: {
      entity_id: 'media_player.plex_office_tv',
      cast_targets: ['media_player.office_tv', 'media_player.living_room_tv'],
    },
    actions: {},
    state: null,
    states: {
      'media_player.office_tv': {
        state: 'off',
        attributes: { friendly_name: 'Office TV' },
      },
      'media_player.living_room_tv': {
        state: 'playing',
        attributes: { friendly_name: 'Living Room TV' },
      },
    },
    mode: 'runtime',
    callService: vi.fn().mockResolvedValue({}),
    notify: vi.fn(),
    api: {
      mediaStatus: vi.fn().mockResolvedValue({ available: true, version: '1.33.2' }),
      mediaSearch: vi.fn().mockResolvedValue({ results: [] }),
      mediaRecent: vi.fn().mockResolvedValue({ items: [] }),
      mediaRequest: vi.fn().mockResolvedValue({ ok: true }),
      mediaBrowse: vi.fn().mockResolvedValue({ title: 'Plex', children: [] }),
    },
    widgetId: 'w1',
    ...overrides,
  };
}

async function mount(overrides = {}) {
  const ctx = makeCtx(overrides);
  const root = mediaCenterWidget.render(ctx);
  await flush();
  return { ctx, root, refs: root._refs };
}

function search(root, refs, query) {
  refs.input.value = query;
  refs.input.closest('form').dispatchEvent(
    new Event('submit', { bubbles: true, cancelable: true }),
  );
}

describe('the visible music door (USER-REPORTED: no search entry on the desk)', () => {
  it('shows Find music when Music Assistant exists', async () => {
    const ctx = makeCtx();
    ctx.api.musicStatus = vi.fn().mockResolvedValue({ available: true });
    const root = mediaCenterWidget.render(ctx);
    await flush();
    const button = root.querySelector('.hd-mc__music');
    expect(button).not.toBeNull();
    expect(button.hidden).toBe(false);
    expect(button.textContent).toContain('Find music');
  });

  it('stays hidden in a house without Music Assistant', async () => {
    const ctx = makeCtx();
    ctx.api.musicStatus = vi.fn().mockResolvedValue({ available: false });
    const root = mediaCenterWidget.render(ctx);
    await flush();
    expect(root.querySelector('.hd-mc__music').hidden).toBe(true);
  });

  it('is present even when Overseerr is absent and its field hides', async () => {
    // The reported hole: no Overseerr meant no search affordance AT ALL.
    const ctx = makeCtx();
    ctx.api.mediaStatus = vi.fn().mockResolvedValue({ available: false, version: '' });
    ctx.api.musicStatus = vi.fn().mockResolvedValue({ available: true });
    const root = mediaCenterWidget.render(ctx);
    await flush();
    expect(root.querySelector('.hd-mc__search').hidden).toBe(true);
    expect(root.querySelector('.hd-mc__music').hidden).toBe(false);
  });
});

describe('search', () => {
  it('renders result cards with poster, title, and an honest status chip', async () => {
    const { ctx, root, refs } = await mount();
    ctx.api.mediaSearch.mockResolvedValue({ results: [AVAILABLE] });

    search(root, refs, 'dune');
    await flush();

    expect(ctx.api.mediaSearch).toHaveBeenCalledWith('dune');
    const card = refs.resultsRail.querySelector('.hd-mc__card');
    expect(card.textContent).toContain('Dune: Part Two');
    expect(card.querySelector('.hd-mc__chip').textContent).toBe('On Plex');
    // The poster is our proxy, never TMDB: a panel must not fetch the internet.
    expect(card.querySelector('img').getAttribute('src')).toBe(
      '/api/media/poster?path=%2Fdune2poster.jpg',
    );
    // On Plex already: nothing to request.
    expect(card.querySelector('.hd-mc__request')).toBeNull();
  });

  it('says so when nothing is found', async () => {
    const { root, refs } = await mount();
    search(root, refs, 'zzz');
    await flush();
    expect(refs.resultsHost.hidden).toBe(true);
    expect(refs.status.textContent).toContain('Nothing found');
  });

  it('never lets a stale response overwrite a newer search', async () => {
    const { ctx, root, refs } = await mount();
    let resolveSlow;
    ctx.api.mediaSearch
      .mockImplementationOnce(
        () => new Promise((resolve) => { resolveSlow = resolve; }),
      )
      .mockResolvedValueOnce({ results: [AVAILABLE] });

    search(root, refs, 'slow query');
    search(root, refs, 'dune');
    await flush();
    expect(refs.resultsRail.textContent).toContain('Dune: Part Two');

    // The first search answers late, with something else entirely.
    resolveSlow({ results: [UNREQUESTED] });
    await flush();
    expect(refs.resultsRail.textContent).toContain('Dune: Part Two');
    expect(refs.resultsRail.textContent).not.toContain('Civil War');
  });

  it('hides the search box when Overseerr is not configured', async () => {
    const { root } = await mount({
      api: {
        ...makeCtx().api,
        mediaStatus: vi.fn().mockResolvedValue({ available: false, version: '' }),
      },
    });
    await flush();
    expect(root.querySelector('.hd-mc__search').hidden).toBe(true);
  });
});

describe('the request button', () => {
  async function cardFor(item, ctx, root, refs) {
    ctx.api.mediaSearch.mockResolvedValue({ results: [item] });
    search(root, refs, item.title);
    await flush();
    return refs.resultsRail.querySelector('.hd-mc__card');
  }

  it('a not-requested title says so — dim words, not a blank (v2 §03)', async () => {
    const { ctx, root, refs } = await mount();
    const card = await cardFor(UNREQUESTED, ctx, root, refs);
    const chip = card.querySelector('.hd-mc__chip');
    expect(chip.hidden).toBe(false);
    expect(chip.textContent).toBe('Not requested');
    expect(chip.dataset.status).toBe('not_requested');
  });

  it('is optimistic: the chip says Requested and the button queues at once', async () => {
    const { ctx, root, refs } = await mount();
    const card = await cardFor(UNREQUESTED, ctx, root, refs);

    card.querySelector('.hd-mc__request').click();
    const chip = card.querySelector('.hd-mc__chip');
    expect(chip.hidden).toBe(false);
    expect(chip.textContent).toBe('Requested');
    // The button refuses to double-fire, visibly: disabled Queued, not gone.
    const button = card.querySelector('.hd-mc__request');
    expect(button.disabled).toBe(true);
    expect(button.textContent).toBe('Queued');

    await flush();
    expect(ctx.api.mediaRequest).toHaveBeenCalledWith('movie', 929590);
    expect(ctx.notify).toHaveBeenCalledWith('Requested Civil War', 'info');
  });

  it('reverts when the request fails — a failed request must not read as requested', async () => {
    const { ctx, root, refs } = await mount();
    ctx.api.mediaRequest.mockRejectedValue(new Error('502 Bad Gateway'));
    const card = await cardFor(UNREQUESTED, ctx, root, refs);

    card.querySelector('.hd-mc__request').click();
    await flush();

    const button = card.querySelector('.hd-mc__request');
    expect(button.disabled).toBe(false);
    expect(button.textContent).toBe('Request');
    expect(card.querySelector('.hd-mc__chip').textContent).toBe('Not requested');
    expect(ctx.notify).toHaveBeenCalledWith('502 Bad Gateway', 'error');
  });

  it('a Kid screen is told to ask an adult (#103), calmly, and the title stays requestable', async () => {
    const { ctx, root, refs } = await mount();
    ctx.api.mediaRequest.mockRejectedValue(
      Object.assign(new Error('Ask an adult'), { code: 'not_permitted', status: 403 }),
    );
    const card = await cardFor(UNREQUESTED, ctx, root, refs);

    card.querySelector('.hd-mc__request').click();
    await flush();

    expect(card.querySelector('.hd-mc__request').textContent).toBe('Request');
    expect(card.querySelector('.hd-mc__chip').textContent).toBe('Not requested');
    expect(ctx.notify).toHaveBeenCalledWith('Ask an adult', 'info');
  });

  it('treats a 409 as the truth: someone already requested it', async () => {
    const { ctx, root, refs } = await mount();
    ctx.api.mediaRequest.mockRejectedValue(new Error('409 Conflict'));
    const card = await cardFor(UNREQUESTED, ctx, root, refs);

    card.querySelector('.hd-mc__request').click();
    await flush();

    // "Requested" stands — that is the actual state of the world — and the
    // button stays in its refused-double-fire form.
    expect(card.querySelector('.hd-mc__chip').textContent).toBe('Requested');
    expect(card.querySelector('.hd-mc__request').disabled).toBe(true);
    expect(card.querySelector('.hd-mc__request').textContent).toBe('Queued');
    expect(ctx.notify).toHaveBeenCalledWith('Civil War was already requested', 'info');
  });

  it('a title already requested renders the disabled Queued button', async () => {
    const { ctx, root, refs } = await mount();
    const card = await cardFor(
      { ...UNREQUESTED, status: 'requested' }, ctx, root, refs,
    );
    const button = card.querySelector('.hd-mc__request');
    expect(button).not.toBeNull();
    expect(button.disabled).toBe(true);
    expect(button.textContent).toBe('Queued');
    expect(card.querySelector('.hd-mc__chip').textContent).toBe('Requested');
  });
});

describe('the recently-added rail', () => {
  it('renders without request buttons — it is already on Plex', async () => {
    const { refs } = await mount({
      api: {
        ...makeCtx().api,
        mediaRecent: vi.fn().mockResolvedValue({ items: [AVAILABLE] }),
      },
    });
    await flush();
    expect(refs.recentHost.hidden).toBe(false);
    expect(refs.recentRail.textContent).toContain('Dune: Part Two');
    expect(refs.recentRail.querySelector('.hd-mc__request')).toBeNull();
  });

  it('stays hidden when the rail is empty or errors', async () => {
    const { refs } = await mount({
      api: {
        ...makeCtx().api,
        mediaRecent: vi.fn().mockRejectedValue(new Error('503')),
      },
    });
    await flush();
    expect(refs.recentHost.hidden).toBe(true);
  });
});

describe('browsing Plex through Home Assistant', () => {
  const ROOT = {
    title: 'Plex',
    children: [
      { title: 'Movies', media_content_id: 'plex://movies',
        media_content_type: 'library', can_play: false, can_expand: true },
    ],
  };
  const MOVIES = {
    title: 'Movies',
    children: [
      { title: 'Dune: Part Two', media_content_id: 'plex://key/12345',
        media_content_type: 'movie', can_play: true, can_expand: false },
    ],
  };

  async function mountBrowsable() {
    const mounted = await mount({
      api: {
        ...makeCtx().api,
        mediaBrowse: vi.fn().mockImplementation((entity, contentId) =>
          Promise.resolve(contentId === 'plex://movies' ? MOVIES : ROOT),
        ),
      },
    });
    await flush();
    return mounted;
  }

  it('loads the root through the configured player and drills on tap', async () => {
    const { ctx, refs } = await mountBrowsable();
    expect(ctx.api.mediaBrowse).toHaveBeenCalledWith(
      'media_player.plex_office_tv', null, null,
    );

    refs.browseList.querySelector('.hd-mc__row').click();
    await flush();
    expect(ctx.api.mediaBrowse).toHaveBeenLastCalledWith(
      'media_player.plex_office_tv', 'plex://movies', 'library',
    );
    expect(refs.browseList.textContent).toContain('Dune: Part Two');
    expect(refs.backButton.hidden).toBe(false);
  });

  it('the back button climbs to the parent level', async () => {
    const { refs } = await mountBrowsable();
    refs.browseList.querySelector('.hd-mc__row').click();
    await flush();
    refs.backButton.click();
    await flush();
    expect(refs.browseList.textContent).toContain('Movies');
    expect(refs.backButton.hidden).toBe(true);
  });

  it('does not browse at all without a configured player', async () => {
    const { ctx, refs } = await mount({
      config: { cast_targets: ['media_player.office_tv'] },
    });
    expect(ctx.api.mediaBrowse).not.toHaveBeenCalled();
    expect(refs.browseHost.hidden).toBe(true);
  });

  describe('the "play on…" picker', () => {
    it('lists the cast targets by friendly name with live state', async () => {
      const { root, refs } = await mountBrowsable();
      refs.browseList.querySelector('.hd-mc__row').click();
      await flush();
      refs.browseList.querySelector('.hd-mc__row').click(); // the playable leaf

      const picker = root.querySelector('.hd-mc__picker');
      expect(picker.textContent).toContain('Office TV');
      expect(picker.textContent).toContain('Living Room TV');
      expect(picker.textContent).toContain('playing');
    });

    it('casting is exactly one play_media — never turn_on', async () => {
      const { ctx, root, refs } = await mountBrowsable();
      refs.browseList.querySelector('.hd-mc__row').click();
      await flush();
      refs.browseList.querySelector('.hd-mc__row').click();

      root.querySelector('.hd-mc__target').click();
      await flush();

      expect(ctx.callService).toHaveBeenCalledTimes(1);
      expect(ctx.callService).toHaveBeenCalledWith('media_player', 'play_media', {
        target: { entity_id: 'media_player.office_tv' },
        serviceData: {
          media_content_id: 'plex://key/12345',
          media_content_type: 'movie',
        },
      });
      // The Harmony rule: waking the office TV is the hub's job, not ours.
      const services = ctx.callService.mock.calls.map(([, service]) => service);
      expect(services).not.toContain('turn_on');
      expect(root.querySelector('.hd-mc__picker')).toBeNull();
      expect(ctx.notify).toHaveBeenCalledWith(
        'Playing Dune: Part Two on Office TV', 'info',
      );
    });

    it('cancel closes the picker without casting anything', async () => {
      const { ctx, root, refs } = await mountBrowsable();
      refs.browseList.querySelector('.hd-mc__row').click();
      await flush();
      refs.browseList.querySelector('.hd-mc__row').click();

      root.querySelector('.hd-mc__target--cancel').click();
      expect(root.querySelector('.hd-mc__picker')).toBeNull();
      expect(ctx.callService).not.toHaveBeenCalled();
    });

    it('with no targets configured it says so instead of a dead sheet', async () => {
      const { ctx, root, refs } = await mountBrowsable();
      root._ctx = { ...ctx, config: { ...ctx.config, cast_targets: [] } };
      refs.browseList.querySelector('.hd-mc__row').click();
      await flush();
      refs.browseList.querySelector('.hd-mc__row').click();

      expect(root.querySelector('.hd-mc__picker')).toBeNull();
      expect(ctx.notify).toHaveBeenCalledWith(
        'No “play on” targets configured for this card', 'error',
      );
    });
  });
});

describe('watch on TV (the orchestrated chain)', () => {
  const OK_STEPS = [
    { step: 'check', ok: true, detail: 'Plex on Living Room TV is unavailable' },
    { step: 'power', ok: true, detail: 'Harmony activity “Watch NVIDIA SHIELD”' },
    { step: 'app', ok: true, detail: 'Launched com.plexapp.android' },
    { step: 'wait', ok: true, detail: 'Plex appeared (idle) after 8s' },
    { step: 'play', ok: true, detail: 'Asked Plex to play “Dune: Part Two”' },
  ];
  const TIMEOUT_STEPS = [
    ...OK_STEPS.slice(0, 3),
    { step: 'wait', ok: false,
      detail: 'TV woke but Plex never appeared (still unavailable after 25s)' },
  ];

  async function mountWatchable({ mediaWatch, targets } = {}) {
    const mounted = await mount({
      api: {
        ...makeCtx().api,
        mediaWatchTargets: vi.fn().mockResolvedValue(
          targets ?? [{ name: 'Living Room TV' }, { name: 'Office TV' }],
        ),
        mediaWatch: mediaWatch
          ?? vi.fn().mockResolvedValue({ ok: true, steps: OK_STEPS }),
      },
    });
    mounted.ctx.api.mediaSearch.mockResolvedValue({ results: [AVAILABLE, UNREQUESTED] });
    search(mounted.root, mounted.refs, 'dune');
    await flush();
    await flush(); // the targets promise fills the buttons in
    return mounted;
  }

  const cards = (refs) => [...refs.resultsRail.querySelectorAll('.hd-mc__card')];
  /** Press a poster's Play, then a place in the sheet it opens. */
  const playOn = (root, card, index = 0) => {
    card.querySelector('.hd-mc__watch-btn').click();
    root.querySelectorAll('.hd-mc__picker .hd-mc__target')[index].click();
  };
  const places = (root) =>
    [...root.querySelectorAll('.hd-mc__picker .hd-mc__target-name')].map((n) => n.textContent);

  beforeEach(() => {
    wall.may = false;
    wall.play = vi.fn(() => Promise.resolve(true));
  });

  it('an available title has one Play button, however many TVs there are', async () => {
    const { root, refs } = await mountWatchable();
    const [available, unrequested] = cards(refs);
    const buttons = [...available.querySelectorAll('.hd-mc__watch-btn')];
    expect(buttons.map((b) => b.textContent)).toEqual(['Play']);
    // Named for its title, and said to open a choice.
    expect(buttons[0].getAttribute('aria-label')).toBe('Play Dune: Part Two');
    expect(buttons[0].getAttribute('aria-haspopup')).toBe('dialog');
    // A title that is not on Plex has nothing to watch.
    expect(unrequested.querySelector('.hd-mc__watch-btn')).toBeNull();

    buttons[0].click();
    expect(root.querySelector('.hd-mc__picker').getAttribute('role')).toBe('dialog');
    expect(root.querySelector('.hd-mc__picker-title').textContent).toBe('Play “Dune: Part Two” on…');
    expect(places(root)).toEqual(['Living Room TV', 'Office TV']);
  });

  it('with one place it plays there at once, with no question', async () => {
    const { ctx, root, refs } = await mountWatchable({ targets: [{ name: 'Living Room TV' }] });
    const button = cards(refs)[0].querySelector('.hd-mc__watch-btn');
    expect(button.hasAttribute('aria-haspopup')).toBe(false);
    button.click();
    await flush();
    expect(root.querySelector('.hd-mc__picker')).toBeNull();
    expect(ctx.api.mediaWatch).toHaveBeenCalledWith('Living Room TV', 'movie', 'Dune: Part Two', 2024);
  });

  it('offers this screen first where it may play video itself', async () => {
    wall.may = true;
    let done;
    wall.play = vi.fn(() => new Promise((resolve) => { done = resolve; }));
    const { ctx, root, refs } = await mountWatchable();
    const card = cards(refs)[0];
    const button = card.querySelector('.hd-mc__watch-btn');
    button.click();
    expect(places(root)).toEqual(['This screen', 'Living Room TV', 'Office TV']);

    playOn(root, card, 0);
    expect(root.querySelector('.hd-mc__picker')).toBeNull();
    expect(wall.play).toHaveBeenCalledWith(AVAILABLE, { status: card.querySelector('.hd-mc__watch-status') });
    // Busy until it is on the glass: no second press.
    expect(button.disabled).toBe(true);
    expect(button.getAttribute('aria-busy')).toBe('true');
    done(true);
    await flush();
    expect(button.disabled).toBe(false);
    expect(button.hasAttribute('aria-busy')).toBe(false);
    expect(ctx.api.mediaWatch).not.toHaveBeenCalled();
  });

  it('a screen that may watch, in a house with no TVs set up, plays here at once', async () => {
    wall.may = true;
    const { root, refs } = await mountWatchable({ targets: [] });
    cards(refs)[0].querySelector('.hd-mc__watch-btn').click();
    await flush();
    expect(root.querySelector('.hd-mc__picker')).toBeNull();
    expect(wall.play).toHaveBeenCalledTimes(1);
  });

  it('the sheet takes the keyboard, and Escape gives it back to Play', async () => {
    const { root, refs } = await mountWatchable();
    document.body.append(root);
    try {
      const button = cards(refs)[0].querySelector('.hd-mc__watch-btn');
      button.focus();
      button.click();
      const first = root.querySelector('.hd-mc__picker .hd-mc__target');
      expect(document.activeElement).toBe(first);
      first.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
      expect(root.querySelector('.hd-mc__picker')).toBeNull();
      expect(document.activeElement).toBe(button);
    } finally {
      root.remove();
    }
  });

  it('a house with no TVs set up, on a screen that may not watch, grows no button', async () => {
    const { refs } = await mountWatchable({ targets: [] });
    expect(cards(refs)[0].querySelector('.hd-mc__watch-btn')).toBeNull();
  });

  const rungs = (card) =>
    [...card.querySelectorAll('.hd-mc__step')].map((step) => [
      step.dataset.step, step.dataset.state,
    ]);

  it('pressing runs the server chain — target, type, title, numeric year', async () => {
    const { ctx, root, refs } = await mountWatchable();
    const card = cards(refs)[0];

    playOn(root, card);
    // The ladder appears at once, first rung doing — the §02 chain, not a
    // spinner and not a sentence.
    expect(rungs(card)).toEqual([
      ['check', 'doing'], ['power', 'pending'], ['app', 'pending'],
      ['wait', 'pending'], ['play', 'pending'],
    ]);
    await flush();

    expect(ctx.api.mediaWatch).toHaveBeenCalledWith(
      'Living Room TV', 'movie', 'Dune: Part Two', 2024,
    );
    // Success keeps the finished ladder — the step log is the receipt.
    expect(rungs(card)).toEqual([
      ['check', 'done'], ['power', 'done'], ['app', 'done'],
      ['wait', 'done'], ['play', 'done'],
    ]);
    expect(card.querySelector('[data-step="play"]').textContent)
      .toContain('Playing Dune: Part Two');
    expect(ctx.notify).toHaveBeenCalledWith(
      'Playing Dune: Part Two on Living Room TV', 'info',
    );
    // The chain is entirely server-side: the panel itself calls no HA
    // service — and therefore cannot even spell media_player.turn_on.
    expect(ctx.callService).not.toHaveBeenCalled();
  });

  it('the ladder repaints from live progress while the chain runs', async () => {
    // Mounted on REAL timers (the harness flushes with setTimeout); the
    // clock goes fake only for the poll itself, and is restored whatever
    // happens — a leaked fake clock strands every later test.
    let resolveWatch;
    const { ctx, root, refs } = await mountWatchable({
      mediaWatch: vi.fn(() => new Promise((resolve) => { resolveWatch = resolve; })),
    });
    ctx.api.mediaWatchProgress = vi.fn().mockResolvedValue({
      running: true, ok: null, steps: OK_STEPS.slice(0, 2),
    });
    const card = cards(refs)[0];
    document.body.append(refs.resultsRail); // isConnected for the poll guard

    vi.useFakeTimers();
    try {
      playOn(root, card);
      await vi.advanceTimersByTimeAsync(1100);

      expect(ctx.api.mediaWatchProgress).toHaveBeenCalledWith('Living Room TV');
      // check and power reported done; app is the rung in flight.
      expect(rungs(card)).toEqual([
        ['check', 'done'], ['power', 'done'], ['app', 'doing'],
        ['wait', 'pending'], ['play', 'pending'],
      ]);

      resolveWatch({ ok: true, steps: OK_STEPS });
      await vi.advanceTimersByTimeAsync(0);
      expect(rungs(card).every(([, state]) => state === 'done')).toBe(true);
    } finally {
      vi.useRealTimers();
      refs.resultsRail.remove();
    }
  });

  it('a failed chain shows WHERE it broke, and re-enables the buttons', async () => {
    const { root, refs } = await mountWatchable({
      mediaWatch: vi.fn().mockResolvedValue({ ok: false, steps: TIMEOUT_STEPS }),
    });
    const card = cards(refs)[0];
    const button = card.querySelector('.hd-mc__watch-btn');

    playOn(root, card);
    expect(button.disabled).toBe(true); // no double-press from this side either
    await flush();

    // The rung that broke wears the failure and the server's own sentence;
    // nothing after it is drawn as coming, because nothing after it ran.
    expect(rungs(card)).toEqual([
      ['check', 'done'], ['power', 'done'], ['app', 'done'], ['wait', 'fail'],
    ]);
    expect(card.querySelector('[data-state="fail"]').textContent)
      .toContain('TV woke but Plex never appeared');
    expect(card.querySelector('.hd-mc__watch-status').dataset.tone).toBe('error');
    expect(button.disabled).toBe(false);
  });

  it('a transport failure clears the ladder and notifies', async () => {
    const { ctx, root, refs } = await mountWatchable({
      mediaWatch: vi.fn().mockRejectedValue(new Error('502 Bad Gateway')),
    });
    const card = cards(refs)[0];
    playOn(root, card);
    await flush();

    expect(card.querySelector('.hd-mc__watch-status').textContent).toBe('');
    expect(rungs(card)).toEqual([]); // no chain ran, so no ladder claims one did
    expect(ctx.notify).toHaveBeenCalledWith('502 Bad Gateway', 'error');
    expect(card.querySelector('.hd-mc__watch-btn').disabled).toBe(false);
  });

  it('a 409 means a chain is already running — say so, do not roll back', async () => {
    const { root, refs } = await mountWatchable({
      mediaWatch: vi.fn().mockRejectedValue(new Error('409 Conflict')),
    });
    const card = cards(refs)[0];
    playOn(root, card);
    await flush();
    expect(card.querySelector('.hd-mc__watch-status').textContent)
      .toBe('Already starting something on Living Room TV');
  });

  it('partial series are watchable — some seasons is still tonight', async () => {
    const mounted = await mount({
      api: {
        ...makeCtx().api,
        mediaWatchTargets: vi.fn().mockResolvedValue([{ name: 'Living Room TV' }]),
      },
    });
    mounted.ctx.api.mediaSearch.mockResolvedValue({
      results: [{ ...AVAILABLE, media_type: 'tv', status: 'partial', title: 'From' }],
    });
    search(mounted.root, mounted.refs, 'from');
    await flush();
    await flush();
    expect(
      mounted.refs.resultsRail.querySelector('.hd-mc__watch-btn'),
    ).not.toBeNull();
  });

  it('stepTrail renders the log as one compact line', () => {
    expect(stepTrail(TIMEOUT_STEPS)).toBe('TV ✓ · Power ✓ · Plex app ✓ · Plex ✕');
    expect(stepTrail(null)).toBe('');
  });

  describe('chainModel — the ladder from the reported steps (§02)', () => {
    it('draws a Homeframe TV chain, and a TV that never started playing fails its last rung', () => {
      const steps = [
        { step: 'check', ok: true, detail: "Bedroom's TV app is connected" },
        { step: 'find', ok: true, detail: 'Found' },
        { step: 'wake', ok: true, detail: 'Woke the TV' },
        { step: 'play', ok: true, detail: 'Asked' },
        { step: 'started', ok: false, detail: "Plex on Bedroom didn't start" },
      ];
      expect(chainModel(steps).map((r) => [r.step, r.state])).toEqual([
        ['check', 'done'], ['find', 'done'], ['wake', 'done'], ['play', 'done'], ['started', 'fail'],
      ]);
      expect(chainModel(steps.slice(0, 2), { running: true }).map((r) => r.step))
        .toEqual(['check', 'find', 'wake', 'play', 'started']);
    });

    it('an unstarted running chain: check doing, the rest pending', () => {
      expect(chainModel([], { running: true }).map((r) => [r.step, r.state])).toEqual([
        ['check', 'doing'], ['power', 'pending'], ['app', 'pending'],
        ['wait', 'pending'], ['play', 'pending'],
      ]);
    });

    it('mid-flight: reported rungs done, the next one doing', () => {
      const model = chainModel(OK_STEPS.slice(0, 3), { running: true });
      expect(model.map((r) => [r.step, r.state])).toEqual([
        ['check', 'done'], ['power', 'done'], ['app', 'done'],
        ['wait', 'doing'], ['play', 'pending'],
      ]);
    });

    it('a skipping check collapses the ladder to check → play', () => {
      // "If everything is already on, the chain skips straight to play" —
      // the power/app/wait rungs must not sit eternally pending.
      const skipped = [{ step: 'check', ok: true,
        detail: 'Plex on Living Room TV is idle — skipping power and app' }];
      expect(chainModel(skipped, { running: true }).map((r) => [r.step, r.state]))
        .toEqual([['check', 'done'], ['play', 'doing']]);
    });

    it('a failed rung ends the ladder and carries the server sentence', () => {
      const model = chainModel(TIMEOUT_STEPS, { running: false });
      expect(model.at(-1)).toMatchObject({
        step: 'wait', state: 'fail',
        detail: expect.stringContaining('Plex never appeared'),
      });
      expect(model).toHaveLength(4); // nothing after a failed rung is "coming"
    });

    it('finished and not running: unreported rungs are pending, never doing', () => {
      const model = chainModel(OK_STEPS.slice(0, 2), { running: false });
      expect(model.map((r) => r.state)).toEqual([
        'done', 'done', 'pending', 'pending', 'pending',
      ]);
    });

    it('the play rung names the title', () => {
      const model = chainModel([], { running: true, title: 'Dune' });
      expect(model.at(-1).label).toBe('Playing Dune');
    });
  });
});

describe('plumbing', () => {
  it('posterUrl proxies through the backend and encodes the path', () => {
    expect(posterUrl('/dune2poster.jpg')).toBe(
      '/api/media/poster?path=%2Fdune2poster.jpg',
    );
    expect(posterUrl(null)).toBeNull();
    expect(posterUrl('')).toBeNull();
  });

  it('cast_targets are in the entity-collection mirror, so the picker updates live', () => {
    // The frontend mirror of the backend's _ENTITY_KEYS. If this fails, the
    // picker would show each TV's state as it was at mount, forever.
    const ids = collectEntityIds({
      config: {
        entity_id: 'media_player.plex_office_tv',
        cast_targets: ['media_player.office_tv', 'media_player.living_room_tv'],
      },
      actions: {},
      visibility: [],
    });
    expect(ids).toEqual(expect.arrayContaining([
      'media_player.plex_office_tv',
      'media_player.office_tv',
      'media_player.living_room_tv',
    ]));
  });

  it('update keeps the element and swaps the live context', () => {
    const ctx = makeCtx();
    const root = mediaCenterWidget.render(ctx);
    const next = makeCtx();
    mediaCenterWidget.update(root, next);
    expect(root._ctx).toBe(next);
  });
});

// --- the cold-start favorites row (v2 #2) ------------------------------------

describe('favorites on the media center', () => {
  function musicCtx(overrides = {}) {
    const ctx = makeCtx();
    ctx.config = {
      ...ctx.config,
      entity_id: 'media_player.kitchen',
      favorites: [{ name: 'Morning jazz', uri: 'library://playlist/5' }],
      ...overrides.config,
    };
    ctx.states = {
      ...ctx.states,
      'media_player.kitchen': {
        state: 'idle',
        attributes: { friendly_name: 'Kitchen' },
      },
      ...overrides.states,
    };
    ctx.api = {
      ...ctx.api,
      musicStatus: vi.fn(() => Promise.resolve({ available: true })),
      musicPlayers: vi.fn(() => Promise.resolve({
        players: [{ id: 'ma_kitchen', name: 'Kitchen', available: true, playing: false }],
      })),
      musicPlay: vi.fn(() => Promise.resolve({ ok: true })),
      ...overrides.api,
    };
    return ctx;
  }

  it('offers the favorites while the bound player is idle, and plays at it', async () => {
    const ctx = musicCtx();
    const root = mediaCenterWidget.render(ctx);
    await flush();

    expect(root._refs.favoritesHost.hidden).toBe(false);
    const chip = root.querySelector('.hd-fav');
    expect(chip.textContent).toBe('Morning jazz');

    chip.click();
    await flush();
    expect(ctx.api.musicPlay).toHaveBeenCalledWith('library://playlist/5', 'ma_kitchen');
  });

  it('cedes the card to the now-playing state on update', async () => {
    const ctx = musicCtx();
    const root = mediaCenterWidget.render(ctx);
    await flush();
    expect(root._refs.favoritesHost.hidden).toBe(false);

    mediaCenterWidget.update(root, musicCtx({
      states: { 'media_player.kitchen': { state: 'playing', attributes: {} } },
    }));
    expect(root._refs.favoritesHost.hidden).toBe(true);
  });

  it('stands the favorites row down while the player is buffering', async () => {
    // Batch 1a: the row asks for a phase. Before it, `MEDIA_ACTIVE_STATES`
    // already held 'buffering', so this is the pin that the switch changed
    // nothing here rather than a widening.
    const ctx = musicCtx();
    const root = mediaCenterWidget.render(ctx);
    await flush();
    expect(root._refs.favoritesHost.hidden).toBe(false);

    mediaCenterWidget.update(root, musicCtx({
      states: { 'media_player.kitchen': { state: 'buffering', attributes: {} } },
    }));
    expect(root._refs.favoritesHost.hidden).toBe(true);
  });

  it('grows no row at all without authored favorites', async () => {
    const ctx = musicCtx({ config: { favorites: undefined } });
    const root = mediaCenterWidget.render(ctx);
    await flush();

    expect(root._refs.favoritesHost.hidden).toBe(true);
    expect(root.querySelectorAll('.hd-fav')).toHaveLength(0);
  });

  it('grows no row in a house without Music Assistant', async () => {
    const ctx = musicCtx({
      api: { musicStatus: vi.fn(() => Promise.resolve({ available: false })) },
    });
    const root = mediaCenterWidget.render(ctx);
    await flush();

    expect(root._refs.favoritesHost.hidden).toBe(true);
  });
});

describe('the command center comes through createTile (batch 2)', () => {
  it('is a tile the measurement can reach', async () => {
    const { root } = await mount();
    expect(root.style.getPropertyValue('container-type')).toBe('size');
    expect(root.style.getPropertyValue('container-name')).toBe('');
    expect(typeof root._fit?.reflow).toBe('function');
    expect(root.classList.contains('hd-mc')).toBe(true);
    expect(root.classList.contains('hd-tile--has-controls')).toBe(true);
    expect(root.dataset.domain).toBe('media_player');
  });

  it('wears none of the entity treatment, having no entity', async () => {
    const { root } = await mount();
    expect(root.getAttribute('role')).toBeNull();
    expect(root.getAttribute('tabindex')).toBeNull();
    expect(root.getAttribute('aria-disabled')).toBeNull();
    expect(root.classList.contains('is-unavailable')).toBe(false);
  });

  it('keeps the rails as direct children — no header, no body wrapper', async () => {
    const { root } = await mount();
    expect(root.querySelector('.hd-tile__header')).toBeNull();
    expect(root.querySelector('.hd-tile__body')).toBeNull();
    expect(root.firstElementChild.classList.contains('hd-mc__header')).toBe(true);
  });

  it('sheds nothing: a page-shaped card has no smaller honest form', async () => {
    const { root } = await mount();
    const plan = root._fitPlan();
    expect(plan.regions).toEqual([]);
    expect(plan.steps).toEqual([]);
  });
});

describe('YouTube on the Watch page (#265)', () => {
  // The YouTube part is a dynamic import: on a slow runner that takes real
  // time, not a fixed number of ticks, so wait on a clock (up to 5 s).
  const settle = async (check) => {
    const until = Date.now() + 5000;
    while (!check() && Date.now() < until) await flush();
  };

  it('has no YouTube part, and fetches none, while the household has it off', async () => {
    const ctx = makeCtx();
    ctx.api.youtubeStatus = vi.fn().mockResolvedValue({ on: false, search: false, screens: [], recent: [] });
    const root = mediaCenterWidget.render(ctx);
    await flush();
    await flush();
    expect(ctx.api.youtubeStatus).toHaveBeenCalledTimes(1);
    expect(root._refs.getYoutube()).toBeNull();
    expect(root.querySelector('.hd-yt')).toBeNull();
  });

  it('grows the part under the house’s own titles once it is on, and asks where through the card’s sheet', async () => {
    const ctx = makeCtx();
    ctx.api.youtubeStatus = vi.fn().mockResolvedValue({
      on: true, search: false, here: false, recent: [],
      screens: [{ id: 'desk', name: 'Desk', here: false }, { id: 'den', name: 'Den', here: false }],
    });
    ctx.api.youtubePlay = vi.fn().mockResolvedValue({ ok: true });
    const root = mediaCenterWidget.render(ctx);
    document.body.append(root);
    await settle(() => root._refs.getYoutube());
    const part = root._refs.getYoutube();
    expect(part).not.toBeNull();
    expect(root._refs.recentHost.nextElementSibling).toBe(part);
    part._refs.input.value = 'https://youtu.be/dQw4w9WgXcQ';
    part._refs.form.dispatchEvent(new Event('submit', { cancelable: true }));
    const picker = root._refs.getPicker();
    expect([...picker.querySelectorAll('.hd-mc__target-name')].map((n) => n.textContent)).toEqual(['Desk', 'Den']);
    picker.querySelector('.hd-mc__target').click();
    await flush();
    expect(ctx.api.youtubePlay).toHaveBeenCalledWith(expect.objectContaining({ screen: 'desk' }));
    root.remove();
  });
});
