import { describe, expect, it, vi, afterEach } from 'vitest';
import { attachGestures, confirmDialog, runAction, toggleEntity, withPinRetry } from './actions.js';
import { attachDragLevel, DRAG_THRESHOLD_PX } from './dragcontrol.js';

function ctx(overrides = {}) {
  return {
    callService: vi.fn().mockResolvedValue({}),
    openMoreInfo: vi.fn(),
    navigate: vi.fn(),
    confirm: vi.fn().mockResolvedValue(true),
    states: {},
    ...overrides,
  };
}

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

// --- dispatch ---------------------------------------------------------------

describe('runAction', () => {
  it('does nothing for none, null or a missing action', async () => {
    const c = ctx();
    await runAction(null, c, 'light.a');
    await runAction({}, c, 'light.a');
    await runAction({ action: 'none' }, c, 'light.a');
    expect(c.callService).not.toHaveBeenCalled();
  });

  it('toggles through the domain-specific service', async () => {
    const c = ctx({ states: { 'light.a': { state: 'off' } } });
    await runAction({ action: 'toggle' }, c, 'light.a');
    const [domain, service, payload] = c.callService.mock.calls[0];
    expect(domain).toBe('light');
    // `light.toggle`, not `homeassistant.toggle`: the domain service is what
    // HA's own frontend calls, so it reads normally in the logbook and in
    // automation traces rather than as an oddity when you are debugging why a
    // light changed.
    expect(service).toBe('toggle');
    expect(payload.target.entity_id).toBe('light.a');
  });

  it('opens more-info', async () => {
    const c = ctx();
    await runAction({ action: 'more-info' }, c, 'light.a');
    // The card's config travels with it, so the screen can wear the name the
    // card wears rather than the entity id's.
    expect(c.openMoreInfo).toHaveBeenCalledWith('light.a', { config: c.config });
  });

  it('navigates', async () => {
    const c = ctx();
    await runAction({ action: 'navigate', navigation_path: 'second' }, c, null);
    expect(c.navigate).toHaveBeenCalledWith('second');
  });

  it('ignores a navigate with no target rather than going nowhere loudly', async () => {
    const c = ctx();
    await runAction({ action: 'navigate' }, c, null);
    expect(c.navigate).not.toHaveBeenCalled();
  });

  it('calls an explicit service with its data', async () => {
    const c = ctx();
    await runAction(
      { action: 'call-service', service: 'script.movie_night', service_data: { x: 1 } },
      c,
      null,
    );
    const [domain, service, payload] = c.callService.mock.calls[0];
    expect([domain, service]).toEqual(['script', 'movie_night']);
    expect(payload.serviceData).toEqual({ x: 1 });
  });

  it('prefers an explicit target over the widget entity', async () => {
    const c = ctx();
    await runAction(
      { action: 'call-service', service: 'light.turn_on', target: { area_id: 'kitchen' } },
      c,
      'light.a',
    );
    expect(c.callService.mock.calls[0][2].target).toEqual({ area_id: 'kitchen' });
  });

  it('prefers the action entity over the widget entity', async () => {
    const c = ctx();
    await runAction({ action: 'toggle', entity_id: 'switch.b' }, c, 'light.a');
    expect(c.callService.mock.calls[0][2].target.entity_id).toBe('switch.b');
  });

  it('ignores a malformed service string rather than calling a bare domain', async () => {
    const c = ctx();
    await runAction({ action: 'call-service', service: 'notaservice' }, c, 'light.a');
    await runAction({ action: 'call-service' }, c, 'light.a');
    expect(c.callService).not.toHaveBeenCalled();
  });
});

// --- confirmation (FR-W-5) --------------------------------------------------

describe('confirmation', () => {
  it('does not act when the user cancels', async () => {
    const c = ctx({ confirm: vi.fn().mockResolvedValue(false) });
    await runAction({ action: 'toggle', confirm: true }, c, 'lock.front_door');
    expect(c.callService).not.toHaveBeenCalled();
  });

  it('acts when the user confirms', async () => {
    const c = ctx();
    await runAction({ action: 'toggle', confirm: true }, c, 'lock.front_door');
    expect(c.callService).toHaveBeenCalled();
  });

  it('uses the configured confirmation text', async () => {
    const c = ctx();
    await runAction(
      { action: 'toggle', confirm: true, confirm_text: 'Unlock the front door?' },
      c,
      'lock.front_door',
    );
    // With the dialog options: a wrapper that dropped them is how no board
    // could ever show a PIN field (security-2).
    expect(c.confirm).toHaveBeenCalledWith('Unlock the front door?', { requirePin: false });
  });

  it('treats a missing confirm handler as a refusal, not a pass', async () => {
    // A widget wired without one must not silently become unguarded — that
    // would turn "confirm before unlocking" into "unlock".
    const c = ctx({ confirm: undefined });
    await runAction({ action: 'toggle', confirm: true }, c, 'lock.front_door');
    expect(c.callService).not.toHaveBeenCalled();
  });
});

// --- FR-SEC-5: the PIN, collected here and verified on the server ----------

describe('require_pin', () => {
  it('asks for a PIN without needing a confirm flag, and sends what was typed', async () => {
    // The shape of security-2: a lock marked "needs a PIN" fired on a bare
    // tap because nobody also ticked "confirm". `require_pin` is its own
    // reason to prompt, and the answer rides the toggle's frame.
    const c = ctx({
      confirm: vi.fn().mockResolvedValue('1234'),
      states: { 'lock.front_door': { state: 'locked' } },
    });
    await runAction({ action: 'toggle', require_pin: true }, c, 'lock.front_door');
    expect(c.confirm).toHaveBeenCalledWith('Enter the PIN to continue', { requirePin: true });
    const [domain, service, payload] = c.callService.mock.calls[0];
    expect([domain, service]).toEqual(['lock', 'unlock']);
    expect(payload).toEqual({
      target: { entity_id: 'lock.front_door' }, pin: '1234', requirePin: true,
    });
  });

  it('carries the PIN on an explicit service call, under the configured text', async () => {
    const c = ctx({ confirm: vi.fn().mockResolvedValue('1234') });
    await runAction(
      { action: 'call-service', service: 'lock.unlock', require_pin: true, confirm_text: 'Unlock?' },
      c,
      'lock.front_door',
    );
    expect(c.confirm).toHaveBeenCalledWith('Unlock?', { requirePin: true });
    expect(c.callService.mock.calls[0][2]).toMatchObject({ pin: '1234', requirePin: true });
  });

  it('a cancelled or empty PIN prompt does nothing', async () => {
    for (const answer of [false, '']) {
      const c = ctx({ confirm: vi.fn().mockResolvedValue(answer) });
      await runAction({ action: 'toggle', require_pin: true }, c, 'lock.front_door');
      expect(c.callService).not.toHaveBeenCalled();
    }
  });

  it('a PIN the server refuses is told to the person, not thrown at the tile', async () => {
    // A lock is not an optimistic domain, and `wireActions` does nothing with
    // a rejection: without this a wrong PIN was a tap that did nothing.
    const refusal = Object.assign(new Error('This action requires a PIN'), { code: 'pin_required' });
    const c = ctx({
      confirm: vi.fn().mockResolvedValue('0000'),
      callService: vi.fn().mockRejectedValue(refusal),
      notify: vi.fn(),
      states: { 'lock.front_door': { state: 'locked' } },
    });
    await expect(runAction({ action: 'toggle', require_pin: true }, c, 'lock.front_door'))
      .resolves.toBeUndefined();
    expect(c.notify).toHaveBeenCalledWith('This action requires a PIN', 'error');

    // Every other refusal still propagates, as it always did.
    const other = ctx({
      callService: vi.fn().mockRejectedValue(new Error('HA said no')),
      states: { 'lock.front_door': { state: 'locked' } },
    });
    await expect(runAction({ action: 'toggle' }, other, 'lock.front_door'))
      .rejects.toThrow('HA said no');
  });

  it('a plain confirm asks without a PIN field and sends no PIN keys', async () => {
    const c = ctx();
    await runAction({ action: 'toggle', confirm: true }, c, 'lock.front_door');
    expect(c.confirm).toHaveBeenCalledWith('Are you sure?', { requirePin: false });
    const payload = c.callService.mock.calls[0][2];
    expect(payload).not.toHaveProperty('pin');
    expect(payload).not.toHaveProperty('requirePin');
  });
});

describe('withPinRetry', () => {
  const refusal = () =>
    Object.assign(new Error('This action requires a PIN'), { code: 'pin_required' });

  it('passes a plain call straight through', async () => {
    const call = vi.fn().mockResolvedValue({ success: true });
    const prompt = vi.fn();
    const wrapped = withPinRetry(call, { prompt });
    await expect(wrapped('light', 'toggle', { target: { entity_id: 'light.a' } }))
      .resolves.toEqual({ success: true });
    expect(call).toHaveBeenCalledTimes(1);
    expect(prompt).not.toHaveBeenCalled();
  });

  it('prompts once on pin_required and retries with the PIN', async () => {
    // The server derives which entities are guarded from the published board,
    // so a caller that never asked can still be refused — one prompt, one
    // retry, for every surface the runtime hands the wrapper to.
    const call = vi.fn().mockRejectedValueOnce(refusal()).mockResolvedValueOnce({ success: true });
    const prompt = vi.fn().mockResolvedValue('2468');
    const wrapped = withPinRetry(call, { prompt });
    await expect(wrapped('lock', 'unlock', { target: { entity_id: 'lock.a' } }))
      .resolves.toEqual({ success: true });
    expect(prompt).toHaveBeenCalledWith('This action requires a PIN', { requirePin: true });
    expect(call).toHaveBeenCalledTimes(2);
    expect(call.mock.calls[1][2]).toEqual({
      target: { entity_id: 'lock.a' }, pin: '2468', requirePin: true,
    });
  });

  it('does not loop on a second refusal', async () => {
    const call = vi.fn().mockRejectedValue(refusal());
    const prompt = vi.fn().mockResolvedValue('0000');
    const wrapped = withPinRetry(call, { prompt });
    await expect(wrapped('lock', 'unlock', {})).rejects.toMatchObject({ code: 'pin_required' });
    expect(prompt).toHaveBeenCalledTimes(1);
    expect(call).toHaveBeenCalledTimes(2);
  });

  it('a cancelled prompt rethrows the original refusal', async () => {
    const call = vi.fn().mockRejectedValue(refusal());
    const prompt = vi.fn().mockResolvedValue(false);
    const wrapped = withPinRetry(call, { prompt });
    await expect(wrapped('lock', 'unlock', {})).rejects.toMatchObject({ code: 'pin_required' });
    expect(call).toHaveBeenCalledTimes(1);
  });

  it('never re-prompts a call that already carried a PIN', async () => {
    const call = vi.fn().mockRejectedValue(refusal());
    const prompt = vi.fn();
    const wrapped = withPinRetry(call, { prompt });
    await expect(wrapped('lock', 'unlock', { pin: '1111' }))
      .rejects.toMatchObject({ code: 'pin_required' });
    expect(prompt).not.toHaveBeenCalled();
    expect(call).toHaveBeenCalledTimes(1);
  });

  it('leaves every other refusal alone', async () => {
    const call = vi.fn().mockRejectedValue(
      Object.assign(new Error('Not allowed on this panel'), { code: 'not_allowed' }),
    );
    const prompt = vi.fn();
    await expect(withPinRetry(call, { prompt })('lock', 'unlock', {})).rejects.toThrow('Not allowed');
    expect(prompt).not.toHaveBeenCalled();
  });

  it('uses the real PIN dialog by default', async () => {
    const call = vi.fn().mockRejectedValueOnce(refusal()).mockResolvedValueOnce({ success: true });
    const promise = withPinRetry(call)('lock', 'unlock', {});
    await vi.waitFor(() => expect(document.querySelector('.hd-confirm__pin')).not.toBeNull());
    document.querySelector('.hd-confirm__pin').value = '2468';
    document.querySelector('.hd-confirm .hd-btn--primary').click();
    await expect(promise).resolves.toEqual({ success: true });
    expect(call.mock.calls[1][2]).toMatchObject({ pin: '2468', requirePin: true });
  });
});

// --- FR-SEC-6: URLs ---------------------------------------------------------

describe('the url action', () => {
  it('opens an http(s) url in a new tab with noopener', async () => {
    const open = vi.spyOn(window, 'open').mockImplementation(() => null);
    await runAction({ action: 'url', url: 'https://example.test/x' }, ctx(), null);
    expect(open).toHaveBeenCalledWith(
      'https://example.test/x', '_blank', 'noopener,noreferrer',
    );
  });

  it.each([
    'javascript:alert(1)',
    'data:text/html,<script>alert(1)</script>',
    'file:///etc/passwd',
    'vbscript:msgbox(1)',
    '  javascript:alert(1)',
    'JaVaScRiPt:alert(1)',
  ])('refuses %s', async (url) => {
    const open = vi.spyOn(window, 'open').mockImplementation(() => null);
    await runAction({ action: 'url', url }, ctx(), null);
    expect(open).not.toHaveBeenCalled();
  });
});

// --- toggle semantics -------------------------------------------------------

describe('toggleEntity', () => {
  it.each([
    // Stateless where HA is stateless...
    ['light.a', 'on', 'light', 'toggle'],
    ['switch.a', 'off', 'switch', 'toggle'],
    ['fan.a', 'on', 'fan', 'toggle'],
    // ...and state-dependent where it has to be, because these domains have no
    // toggle service and guessing wrong opens a lock or a garage door.
    ['cover.a', 'closed', 'cover', 'open_cover'],
    ['cover.a', 'open', 'cover', 'close_cover'],
    ['cover.a', 'opening', 'cover', 'close_cover'],
    ['lock.a', 'locked', 'lock', 'unlock'],
    ['lock.a', 'unlocked', 'lock', 'lock'],
    ['media_player.a', 'playing', 'media_player', 'media_play_pause'],
    ['vacuum.a', 'cleaning', 'vacuum', 'return_to_base'],
    ['vacuum.a', 'docked', 'vacuum', 'start'],
    ['button.a', 'unknown', 'button', 'press'],
    ['scene.a', 'unknown', 'scene', 'turn_on'],
    ['script.a', 'off', 'script', 'turn_on'],
  ])('%s in %s calls %s.%s', async (entityId, state, domain, service) => {
    const c = ctx({ states: { [entityId]: { state } } });
    await toggleEntity(c, entityId);
    expect(c.callService.mock.calls[0].slice(0, 2)).toEqual([domain, service]);
  });

  it('falls back to homeassistant.toggle for an unknown domain', async () => {
    // What keeps a new HA domain working without a code change here.
    const c = ctx({ states: { 'newthing.a': { state: 'off' } } });
    await toggleEntity(c, 'newthing.a');
    expect(c.callService.mock.calls[0].slice(0, 2)).toEqual(['homeassistant', 'toggle']);
  });

  it('does nothing without an entity', async () => {
    const c = ctx();
    await toggleEntity(c, '');
    expect(c.callService).not.toHaveBeenCalled();
  });
});

// --- the optimistic tap (FR-HA-4) -------------------------------------------

describe('the optimistic tap', () => {
  const tile = () => {
    const element = document.createElement('div');
    element.className = 'hd-tile';
    document.body.append(element);
    return element;
  };

  it('flips the tile before the house answers', async () => {
    // The whole point: tap → backend → HA → state push → 50ms flush is the
    // slow path, and the tile must not sit inert through it.
    let resolve;
    const element = tile();
    const c = ctx({
      element,
      config: { entity_id: 'light.a' },
      states: { 'light.a': { state: 'off' } },
      callService: vi.fn().mockReturnValue(new Promise((r) => { resolve = r; })),
    });

    const settled = runAction({ action: 'toggle' }, c, 'light.a');
    // Synchronously — the service promise has not resolved.
    expect(element.classList.contains('is-on')).toBe(true);
    expect(element.classList.contains('is-optimistic')).toBe(true);
    expect(c.callService.mock.calls[0].slice(0, 2)).toEqual(['light', 'toggle']);

    resolve({});
    await settled;
    // The flip stands; the real state push is what reconciles from here.
    expect(element.classList.contains('is-on')).toBe(true);
  });

  it('reverts the flip when the call is refused', async () => {
    const element = tile();
    element.classList.add('is-on'); // the light is on, and stays on
    const requestUpdate = vi.fn();
    const notify = vi.fn();
    const c = ctx({
      element,
      notify,
      requestUpdate,
      config: { entity_id: 'light.a' },
      states: { 'light.a': { state: 'on' } },
      callService: vi.fn().mockRejectedValue(new Error('nope')),
    });

    await runAction({ action: 'toggle' }, c, 'light.a');
    // A guess that outlives its refusal is worse than no optimism at all.
    expect(element.classList.contains('is-on')).toBe(true);
    expect(element.classList.contains('is-optimistic')).toBe(false);
    expect(element.classList.contains('is-error')).toBe(true);
    expect(notify).toHaveBeenCalledWith('nope', 'error');
    expect(requestUpdate).toHaveBeenCalled();
  });

  it('never flips the group card for a roster member, and lets the refusal propagate', async () => {
    // The roster is already optimistic at the row (entity-group.js), flips its
    // own text, and relies on toggleEntity rejecting to snap back. Flipping
    // `is-on` on the card here would be the right value on the wrong subject.
    const element = tile();
    const c = ctx({
      element,
      config: { entities: ['light.member'] },
      states: { 'light.member': { state: 'on' } },
      callService: vi.fn().mockRejectedValue(new Error('nope')),
    });
    await expect(toggleEntity(c, 'light.member')).rejects.toThrow('nope');
    expect(element.classList.contains('is-on')).toBe(false);
    expect(element.classList.contains('is-optimistic')).toBe(false);
  });

  it('leaves a travelling domain alone — a cover is not a flip', async () => {
    // "Open" while it reads "opening" would be a lie twice over; the cover
    // tile's own position paint is the honest feedback there.
    const element = tile();
    const c = ctx({
      element,
      config: { entity_id: 'cover.blind' },
      states: { 'cover.blind': { state: 'open' } },
    });
    await runAction({ action: 'toggle' }, c, 'cover.blind');
    expect(element.classList.contains('is-on')).toBe(false);
    expect(element.classList.contains('is-optimistic')).toBe(false);
    expect(c.callService.mock.calls[0].slice(0, 2)).toEqual(['cover', 'close_cover']);
  });
});

// --- the confirm dialog itself ---------------------------------------------

describe('confirmDialog', () => {
  const dialog = () => document.querySelector('.hd-confirm');

  it('resolves true on confirm', async () => {
    const promise = confirmDialog('Sure?');
    dialog().querySelectorAll('button')[1].click();
    await expect(promise).resolves.toBe(true);
  });

  it('resolves false on cancel', async () => {
    const promise = confirmDialog('Sure?');
    dialog().querySelectorAll('button')[0].click();
    await expect(promise).resolves.toBe(false);
  });

  it('closes on Escape', async () => {
    const promise = confirmDialog('Sure?');
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    await expect(promise).resolves.toBe(false);
    expect(dialog()).toBeNull();
  });

  it('confirms on Enter', async () => {
    const promise = confirmDialog('Sure?');
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' }));
    await expect(promise).resolves.toBe(true);
  });

  it('announces itself as a modal alert dialog', () => {
    confirmDialog('Sure?');
    expect(dialog().getAttribute('role')).toBe('alertdialog');
    expect(dialog().getAttribute('aria-modal')).toBe('true');
    dialog().querySelectorAll('button')[0].click();
  });

  it('renders the message as text, never as markup', () => {
    confirmDialog('<img src=x onerror=alert(1)>');
    expect(dialog().querySelector('img')).toBeNull();
    expect(dialog().textContent).toContain('<img');
    dialog().querySelectorAll('button')[0].click();
  });

  it('returns the PIN itself when one is required (FR-SEC-5)', async () => {
    // Returned for the *server* to verify. Comparing it here would make the
    // PIN a decoration.
    const promise = confirmDialog('Unlock?', { requirePin: true });
    const input = dialog().querySelector('.hd-confirm__pin');
    expect(input.type).toBe('password');
    input.value = '1234';
    dialog().querySelectorAll('button')[1].click();
    await expect(promise).resolves.toBe('1234');
  });

  it('cancelling a PIN prompt yields false, not an empty PIN', async () => {
    const promise = confirmDialog('Unlock?', { requirePin: true });
    dialog().querySelectorAll('button')[0].click();
    await expect(promise).resolves.toBe(false);
  });

  it('leaves no listener behind after closing', async () => {
    const promise = confirmDialog('Sure?');
    dialog().querySelectorAll('button')[0].click();
    await promise;
    // A second Escape must not throw or resolve anything.
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    expect(document.querySelector('.hd-confirm')).toBeNull();
  });
});

// --- the gesture layer: one gesture, one meaning -----------------------------

/** A pointer event jsdom can carry coordinates on. */
function pointer(element, type, { x = 100, y = 100 } = {}) {
  const event = new MouseEvent(type, { bubbles: true, cancelable: true });
  Object.defineProperty(event, 'clientX', { value: x });
  Object.defineProperty(event, 'clientY', { value: y });
  Object.defineProperty(event, 'pointerId', { value: 1 });
  element.dispatchEvent(event);
}

function surface() {
  const element = document.createElement('div');
  element.getBoundingClientRect = () => ({
    left: 0, top: 0, width: 200, height: 200, right: 200, bottom: 200, x: 0, y: 0,
  });
  document.body.append(element);
  return element;
}

describe('attachGestures: the tap/drag boundary (v2)', () => {
  // interactions.tap_hold_semantics: tap acts, hold explains — and a drag is a
  // drag. The boundary is DRAG_THRESHOLD_PX, shared with attachDragLevel so an
  // 8-10px move can never fire the drag commit AND the tap toggle.

  it('fires the tap when the finger stays under the threshold', () => {
    const onTap = vi.fn();
    const element = surface();
    attachGestures(element, { onTap });
    pointer(element, 'pointerdown', { y: 100 });
    pointer(element, 'pointermove', { y: 100 - (DRAG_THRESHOLD_PX - 1) });
    pointer(element, 'pointerup', { y: 100 - (DRAG_THRESHOLD_PX - 1) });
    expect(onTap).toHaveBeenCalledTimes(1);
  });

  it('a move of exactly the threshold is a drag, not a tap', () => {
    // The boundary case that used to double-fire: attachDragLevel engages at
    // >= DRAG_THRESHOLD_PX, so the tap must refuse the very same pixel.
    const onTap = vi.fn();
    const element = surface();
    attachGestures(element, { onTap });
    pointer(element, 'pointerdown', { y: 100 });
    pointer(element, 'pointermove', { y: 100 - DRAG_THRESHOLD_PX });
    pointer(element, 'pointerup', { y: 100 - DRAG_THRESHOLD_PX });
    expect(onTap).not.toHaveBeenCalled();
  });

  it('a drag that wanders out and comes home is still a drag', () => {
    // The peak excursion decides, not the release position: a dim that ends
    // where it began must not also toggle the light.
    const onTap = vi.fn();
    const element = surface();
    attachGestures(element, { onTap });
    pointer(element, 'pointerdown', { y: 100 });
    pointer(element, 'pointermove', { y: 60 });
    pointer(element, 'pointermove', { y: 100 });
    pointer(element, 'pointerup', { y: 100 });
    expect(onTap).not.toHaveBeenCalled();
  });

  it('never fires both the drag commit and the tap on one gesture', () => {
    // The dim-also-toggles hazard, end to end: both layers on one element,
    // the way a light or group tile wires them.
    const onTap = vi.fn();
    const onCommit = vi.fn();
    const element = surface();
    attachGestures(element, { onTap });
    attachDragLevel(element, { read: () => 50, onPreview: () => {}, onCommit });
    const y = 100 - (DRAG_THRESHOLD_PX + 1); // 9px — inside the old 10px slop
    pointer(element, 'pointerdown', { y: 100 });
    pointer(element, 'pointermove', { y });
    pointer(element, 'pointerup', { y });
    expect(onCommit).toHaveBeenCalled();
    expect(onTap).not.toHaveBeenCalled();
  });

  it('a hold suppresses the tap, at the artifact’s 450ms', () => {
    vi.useFakeTimers();
    try {
      const onTap = vi.fn();
      const onHold = vi.fn();
      const element = surface();
      attachGestures(element, { onTap, onHold });
      pointer(element, 'pointerdown', {});
      vi.advanceTimersByTime(449);
      expect(onHold).not.toHaveBeenCalled();
      vi.advanceTimersByTime(1);
      expect(onHold).toHaveBeenCalledTimes(1);
      pointer(element, 'pointerup', {});
      expect(onTap).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });

  it('Enter and Space act on a role=button div — the keyboard contract', () => {
    // interactions.keyboard: "tiles have role=button tabindex=0; Enter/Space
    // trigger click". The browser synthesizes no click for a div, so the
    // gesture layer answers the keys itself.
    const onTap = vi.fn();
    const element = surface();
    element.setAttribute('role', 'button');
    element.setAttribute('tabindex', '0');
    attachGestures(element, { onTap });

    element.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }));
    expect(onTap).toHaveBeenCalledTimes(1);

    const space = new KeyboardEvent('keydown', { key: ' ', bubbles: true, cancelable: true });
    element.dispatchEvent(space);
    expect(onTap).toHaveBeenCalledTimes(2);
    // Space on a control must not also scroll the board.
    expect(space.defaultPrevented).toBe(true);
  });

  it('a nested role=button activator answers through the gesture host', () => {
    // base.js narrows the accessible role to an inner labels div while the
    // gestures stay on the whole card — the keydown bubbles up and still acts.
    const onTap = vi.fn();
    const element = surface();
    const activator = document.createElement('div');
    activator.setAttribute('role', 'button');
    activator.setAttribute('tabindex', '0');
    element.append(activator);
    attachGestures(element, { onTap });

    activator.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }));
    expect(onTap).toHaveBeenCalledTimes(1);
  });

  it('leaves native buttons to their own synthetic click', () => {
    // A real <button> inside the card fires its own click on Enter; the
    // gesture layer answering too would run the tile action on top of it.
    const onTap = vi.fn();
    const element = surface();
    const button = document.createElement('button');
    element.append(button);
    attachGestures(element, { onTap });

    button.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true }));
    expect(onTap).not.toHaveBeenCalled();
  });

  it('other keys pass through untouched', () => {
    const onTap = vi.fn();
    const element = surface();
    element.setAttribute('role', 'button');
    attachGestures(element, { onTap });
    element.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true }));
    expect(onTap).not.toHaveBeenCalled();
  });

  it('crossing the threshold cancels a pending hold', () => {
    vi.useFakeTimers();
    try {
      const onHold = vi.fn();
      const element = surface();
      attachGestures(element, { onTap: () => {}, onHold });
      pointer(element, 'pointerdown', { y: 100 });
      pointer(element, 'pointermove', { y: 100 - DRAG_THRESHOLD_PX });
      vi.advanceTimersByTime(1000);
      expect(onHold).not.toHaveBeenCalled();
    } finally {
      vi.useRealTimers();
    }
  });
});
