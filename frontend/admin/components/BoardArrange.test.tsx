/**
 * Arrange mode (#121): reorder by drag, keys or buttons; size, pin and hide;
 * "only show when…"; every change one arrangement through the editor's commit.
 */

import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => ({
  ApiError: class extends Error {},
  api: new Proxy({} as Record<string, unknown>, { get: () => () => new Promise(() => undefined) }),
}));

import { registerCatalog } from '../../src/core/i18n.js';
import adminWords from '../../src/i18n/en/admin';
import type { Arrange, ArrangeContext, Dashboard } from '../types';
import { BoardArrange, arrangedRows, restoreScope, ruleSummary, scopeArranged, windowTiles } from './BoardArrange';

// The admin's words, as the Shell registers them in the app.
registerCatalog('en', adminWords);

const TILES = [
  { kind: 'timer', entity: 'timer.oven', label: 'Timer' },
  { kind: 'light', entity: 'light.k', label: 'Lights' },
  { kind: 'media', entity: 'media_player.k', label: 'Speaker' },
];

function board(arrange: Arrange | null = null): Dashboard {
  return {
    id: 'kitchen', name: 'Kitchen', profile_id: 'p', revision: 1, version: 1, arrange,
    pages: [{ id: 'home', name: 'Home', widgets: [{ id: 'window', type: 'window', config: { tiles: TILES } }] }],
  } as unknown as Dashboard;
}

const CONTEXT: ArrangeContext = {
  people: [{ entity_id: 'person.alex', name: 'Alex' }],
  rooms: [{ id: 'kitchen', name: 'Kitchen', sensors: ['binary_sensor.kitchen_occupancy'] }],
};

/** The component as the editor holds it: each change becomes the board's arrangement. */
function Harness({ start = null, spy }: { start?: Arrange | null; spy: (a: Arrange | null) => void }) {
  const [dashboard, setDashboard] = useState(board(start));
  return (
    <BoardArrange
      dashboard={dashboard}
      context={CONTEXT}
      onChange={(arrange) => {
        spy(arrange);
        setDashboard((d) => ({ ...d, arrange }));
      }}
    />
  );
}

const order = () => within(screen.getByRole('list', { name: /Tiles, in the order/ })).getAllByRole('listitem')
  .map((li) => li.getAttribute('data-key'));

describe('Arrange mode', () => {
  it('lists the tiles as generated when nothing is arranged', () => {
    render(<Harness spy={() => undefined} />);
    expect(order()).toEqual(['timer:timer.oven', 'light', 'media:media_player.k']);
  });

  it('moves a tile with its buttons, and says so', () => {
    const spy = vi.fn();
    render(<Harness spy={spy} />);
    fireEvent.click(screen.getByRole('button', { name: 'Move Timer down' }));
    expect(order()).toEqual(['light', 'timer:timer.oven', 'media:media_player.k']);
    expect(spy).toHaveBeenLastCalledWith({ order: ['light', 'timer:timer.oven', 'media:media_player.k'], tiles: {} });
    expect(screen.getByRole('status').textContent).toBe('Timer moved to position 2 of 3.');
    // Back where it was: the arrangement says nothing, so it is none at all.
    fireEvent.click(screen.getByRole('button', { name: 'Move Timer up' }));
    expect(spy).toHaveBeenLastCalledWith(null);
  });

  it('moves a tile with its handle and the arrow keys', () => {
    render(<Harness spy={() => undefined} />);
    const handle = screen.getByRole('button', { name: 'Move Speaker' });
    fireEvent.keyDown(handle, { key: ' ' });
    expect(handle.getAttribute('aria-pressed')).toBe('true');
    fireEvent.keyDown(handle, { key: 'ArrowUp' });
    fireEvent.keyDown(handle, { key: 'ArrowUp' });
    fireEvent.keyDown(handle, { key: ' ' });
    expect(order()).toEqual(['media:media_player.k', 'timer:timer.oven', 'light']);
  });

  it('moves a tile by dragging its handle, one step when it is put down', () => {
    const spy = vi.fn();
    render(<Harness spy={spy} />);
    const items = within(screen.getByRole('list', { name: /Tiles, in the order/ })).getAllByRole('listitem');
    items.forEach((li, i) => {
      li.getBoundingClientRect = () => ({ top: i * 60, height: 56, bottom: i * 60 + 56, left: 0, right: 300, width: 300, x: 0, y: i * 60, toJSON: () => ({}) });
    });
    const handle = screen.getByRole('button', { name: 'Move Timer' });
    // jsdom has no PointerEvent: a MouseEvent with the pointer's fields stamped on.
    const pointer = (type: string, clientY: number) => {
      const event = new MouseEvent(type, { bubbles: true, cancelable: true, button: 0 });
      for (const [key, value] of Object.entries({ clientY, pointerId: 1 })) Object.defineProperty(event, key, { value });
      act(() => { handle.dispatchEvent(event); });
    };
    pointer('pointerdown', 10);
    pointer('pointermove', 135);
    expect(spy).not.toHaveBeenCalled();
    pointer('pointerup', 135);
    expect(order()).toEqual(['light', 'media:media_player.k', 'timer:timer.oven']);
    expect(spy).toHaveBeenCalledTimes(1);
  });

  it('sizes, pins and hides', () => {
    const spy = vi.fn();
    render(<Harness spy={spy} />);
    const speaker = screen.getByRole('group', { name: 'Size of Speaker' });
    fireEvent.click(within(speaker).getByRole('button', { name: 'L' }));
    expect(spy).toHaveBeenLastCalledWith({ order: [], tiles: { 'media:media_player.k': { size: 'l' } } });
    fireEvent.click(screen.getByRole('button', { name: 'Pin Speaker' }));
    // Pinned leads.
    expect(order()[0]).toBe('media:media_player.k');
    fireEvent.click(screen.getByRole('button', { name: 'Hide Timer' }));
    expect(screen.getByRole('button', { name: 'Hide Timer' }).getAttribute('aria-pressed')).toBe('true');
    const last = spy.mock.lastCall?.[0] as Arrange;
    expect(last.tiles['timer:timer.oven']).toEqual({ hidden: true });
    expect(last.tiles['media:media_player.k']).toEqual({ size: 'l', pinned: true });
  });

  it('keeps a pinned tile among the pinned and the rest among the rest', () => {
    render(<Harness start={{ order: [], tiles: { 'media:media_player.k': { pinned: true } } }} spy={() => undefined} />);
    expect(order()).toEqual(['media:media_player.k', 'timer:timer.oven', 'light']);
    expect((screen.getByRole('button', { name: 'Move Timer up' }) as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByRole('button', { name: 'Move Speaker down' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('sets "only show when…" a time and who is home', () => {
    const spy = vi.fn();
    render(<Harness spy={spy} />);
    const [, lights] = screen.getAllByRole('button', { name: 'Only show when…' });
    fireEvent.click(lights!);
    fireEvent.click(screen.getByLabelText('Between'));
    fireEvent.change(screen.getByLabelText('Who'), { target: { value: 'home' } });
    const when = (spy.mock.lastCall?.[0] as Arrange).tiles.light?.when;
    expect(when).toEqual({ after: '18:00', before: '23:00', presence: 'home', people: ['person.alex'] });
    fireEvent.change(screen.getByLabelText('Who'), { target: { value: 'room' } });
    expect((spy.mock.lastCall?.[0] as Arrange).tiles.light?.when).toEqual({
      after: '18:00', before: '23:00', presence: 'room', room: 'kitchen', sensors: ['binary_sensor.kitchen_occupancy'],
    });
    fireEvent.click(screen.getByRole('button', { name: 'Always show it' }));
    expect(spy).toHaveBeenLastCalledWith(null);
  });

  it('keeps settings for tiles the board no longer has, until asked to forget them', () => {
    const spy = vi.fn();
    render(<Harness start={{ order: [], tiles: { 'fan:fan.gone': { size: 's' } } }} spy={spy} />);
    expect(screen.getByText(/Settings for 1 tile this board no longer has/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Forget them' }));
    expect(spy).toHaveBeenLastCalledWith(null);
  });
});

describe('Duplicate a tile (#149)', () => {
  const COPY = { 'light~2': 'light' };

  it('puts a copy right after the tile, under its own key, and says so', () => {
    const spy = vi.fn();
    render(<Harness spy={spy} />);
    fireEvent.click(screen.getByRole('button', { name: 'Duplicate Lights' }));
    expect(order()).toEqual(['timer:timer.oven', 'light', 'light~2', 'media:media_player.k']);
    expect(spy).toHaveBeenLastCalledWith({ order: [], tiles: {}, copies: COPY });
    expect(screen.getByRole('status').textContent).toBe('Made Lights (copy), at position 3 of 4. Its size and rule are its own.');
    // Every control of the copy says it is the copy; the tile's own keep its name.
    for (const name of ['Move Lights (copy)', 'Pin Lights (copy)', 'Hide Lights (copy)', 'Move Lights (copy) up', 'Duplicate Lights (copy)', 'Remove Lights (copy)']) {
      expect(screen.getByRole('button', { name })).toBeTruthy();
    }
    expect(screen.getByRole('button', { name: 'Pin Lights' })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Remove Lights' })).toBeNull();
  });

  it('is reached and pressed with the keyboard like the tile\'s other buttons', () => {
    render(<Harness spy={() => undefined} />);
    const button = screen.getByRole('button', { name: 'Duplicate Speaker' }) as HTMLButtonElement;
    expect(button.tagName).toBe('BUTTON');
    expect(button.tabIndex).toBe(0);
    expect(button.disabled).toBe(false);
  });

  it('sizes and rules the copy on its own: the tile is not touched', () => {
    const spy = vi.fn();
    render(<Harness spy={spy} />);
    fireEvent.click(screen.getByRole('button', { name: 'Duplicate Lights' }));
    fireEvent.click(within(screen.getByRole('group', { name: 'Size of Lights (copy)' })).getByRole('button', { name: 'L' }));
    expect(spy).toHaveBeenLastCalledWith({ order: [], tiles: { 'light~2': { size: 'l' } }, copies: COPY });
    fireEvent.click(within(screen.getByRole('group', { name: 'Size of Lights' })).getByRole('button', { name: 'S' }));
    expect((spy.mock.lastCall?.[0] as Arrange).tiles).toEqual({ light: { size: 's' }, 'light~2': { size: 'l' } });
    // The copy's rule: the third "Only show when…" in the list.
    fireEvent.click(screen.getAllByRole('button', { name: 'Only show when…' })[2]!);
    fireEvent.click(screen.getByLabelText('Between'));
    const last = spy.mock.lastCall?.[0] as Arrange;
    expect(last.tiles['light~2']).toEqual({ size: 'l', when: { after: '18:00', before: '23:00' } });
    expect(last.tiles.light).toEqual({ size: 's' });
    expect(last.copies).toEqual(COPY);
  });

  it('starts the copy from the tile\'s size, pin and rule, shown even when the tile is hidden', () => {
    const spy = vi.fn();
    const own = { size: 's' as const, hidden: true, when: { after: '21:00', before: '06:00' } };
    render(<Harness start={{ order: [], tiles: { light: own } }} spy={spy} />);
    fireEvent.click(screen.getByRole('button', { name: 'Duplicate Lights' }));
    const last = spy.mock.lastCall?.[0] as Arrange;
    expect(last.tiles['light~2']).toEqual({ size: 's', when: { after: '21:00', before: '06:00' } });
    expect(last.tiles.light).toEqual(own);
  });

  it('copies the tile itself when a copy is duplicated', () => {
    const spy = vi.fn();
    render(<Harness start={{ order: [], tiles: {}, copies: COPY }} spy={spy} />);
    fireEvent.click(screen.getByRole('button', { name: 'Duplicate Lights (copy)' }));
    expect((spy.mock.lastCall?.[0] as Arrange).copies).toEqual({ 'light~2': 'light', 'light~3': 'light' });
    expect(order()).toEqual(['timer:timer.oven', 'light', 'light~2', 'light~3', 'media:media_player.k']);
    expect(screen.getByRole('button', { name: 'Remove Lights (copy 2)' })).toBeTruthy();
  });

  it('removes a copy and leaves the tile as it was', () => {
    const spy = vi.fn();
    render(<Harness start={{ order: [], tiles: { light: { size: 's' }, 'light~2': { size: 'l' } }, copies: COPY }} spy={spy} />);
    fireEvent.click(screen.getByRole('button', { name: 'Remove Lights (copy)' }));
    expect(spy).toHaveBeenLastCalledWith({ order: [], tiles: { light: { size: 's' } } });
    expect(order()).toEqual(['timer:timer.oven', 'light', 'media:media_player.k']);
    expect(screen.getByRole('status').textContent).toBe('Removed Lights (copy).');
  });

  it('hides the tile and leaves its copy showing', () => {
    const spy = vi.fn();
    render(<Harness start={{ order: [], tiles: {}, copies: COPY }} spy={spy} />);
    fireEvent.click(screen.getByRole('button', { name: 'Hide Lights' }));
    expect(spy).toHaveBeenLastCalledWith({ order: [], tiles: { light: { hidden: true } }, copies: COPY });
    expect(screen.getByRole('button', { name: 'Hide Lights (copy)' }).getAttribute('aria-pressed')).toBe('false');
  });

  it('moves a copy on its own', () => {
    const spy = vi.fn();
    render(<Harness start={{ order: [], tiles: {}, copies: COPY }} spy={spy} />);
    fireEvent.click(screen.getByRole('button', { name: 'Move Lights (copy) down' }));
    expect(order()).toEqual(['timer:timer.oven', 'light', 'media:media_player.k', 'light~2']);
    expect((spy.mock.lastCall?.[0] as Arrange).copies).toEqual(COPY);
  });

  it('stops at as many copies as a board may have', () => {
    const copies = Object.fromEntries([2, 3, 4, 5, 6, 7, 8, 9].map((n) => [`light~${n}`, 'light']));
    render(<Harness start={{ order: [], tiles: {}, copies }} spy={() => undefined} />);
    const buttons = screen.getAllByRole('button', { name: /^Duplicate / }) as HTMLButtonElement[];
    expect(buttons).toHaveLength(11);
    expect(buttons.every((button) => button.disabled)).toBe(true);
    expect(buttons[0]!.title).toBe('A board can show 8 copies. Remove one to make another.');
  });

  it('keeps a copy of a tile the board no longer has, until asked to forget it', () => {
    const spy = vi.fn();
    render(<Harness start={{ order: [], tiles: {}, copies: { 'fan:fan.gone~2': 'fan:fan.gone' } }} spy={spy} />);
    expect(order()).toEqual(['timer:timer.oven', 'light', 'media:media_player.k']);
    expect(screen.getByText(/Settings for 1 tile this board no longer has/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Forget them' }));
    expect(spy).toHaveBeenLastCalledWith(null);
  });
});

describe('An arrangement for one shape of screen (#149)', () => {
  const BASE = ['light', 'timer:timer.oven', 'media:media_player.k'];
  const scopes = () => screen.getByRole('group', { name: 'Arrange for' });
  const pick = (name: string) => fireEvent.click(within(scopes()).getByRole('button', { name }));
  const list = () => screen.queryByRole('list', { name: /Tiles, in the order/ });

  it('arranges for all screens until a shape is picked', () => {
    render(<Harness spy={() => undefined} />);
    expect(within(scopes()).getAllByRole('button').map((b) => [b.textContent, b.getAttribute('aria-pressed')]))
      .toEqual([['All screens', 'true'], ['Phones', 'false'], ['Tablets', 'false'], ['TVs', 'false']]);
  });

  it('gives tablets an arrangement of their own, beside the others (#240)', () => {
    const spy = vi.fn();
    const start = { order: BASE, tiles: { light: { size: 'l' as const } }, shapes: { phone: { order: [], tiles: {} } } };
    render(<Harness start={start} spy={spy} />);
    pick('Tablets');
    expect(screen.getByText(/Tablets show the arrangement for all screens/)).toBeTruthy();
    expect(list()).toBeNull();
    expect(spy).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Arrange tablets separately' }));
    const made = spy.mock.calls.at(-1)![0] as Arrange;
    expect(made.shapes!.tablet).toEqual({ order: BASE, tiles: { light: { size: 'l' } } });
    expect(made.shapes!.phone).toEqual({ order: [], tiles: {} });
    expect(screen.getByRole('status').textContent).toBe('Tablets now have their own arrangement, started from the one for all screens.');
    fireEvent.click(screen.getByRole('button', { name: /Remove the tablets/ }));
    expect((spy.mock.calls.at(-1)![0] as Arrange).shapes).toEqual({ phone: { order: [], tiles: {} } });
  });

  it('shows that a shape follows all screens, and changes nothing by looking', () => {
    const spy = vi.fn();
    render(<Harness start={{ order: BASE, tiles: {} }} spy={spy} />);
    pick('Phones');
    expect(screen.getByText(/Phones show the arrangement for all screens/)).toBeTruthy();
    expect(list()).toBeNull();
    pick('TVs');
    expect(screen.getByText(/TVs show the arrangement for all screens/)).toBeTruthy();
    pick('All screens');
    expect(order()).toEqual(BASE);
    expect(spy).not.toHaveBeenCalled();
  });

  it('starts a shape from the arrangement all screens have now, copies and all, and says so', () => {
    const spy = vi.fn();
    const start = { order: [], tiles: { 'light~2': { size: 'l' as const } }, copies: { 'light~2': 'light' } };
    render(<Harness start={start} spy={spy} />);
    pick('TVs');
    fireEvent.click(screen.getByRole('button', { name: 'Arrange TVs separately' }));
    expect(spy).toHaveBeenLastCalledWith({ ...start, shapes: { tv: start } });
    // Its own from here: not the same objects as the board's.
    const made = spy.mock.calls.at(-1)![0] as Arrange;
    expect(made.shapes!.tv!.tiles).not.toBe(made.tiles);
    expect(order()).toEqual(['timer:timer.oven', 'light', 'light~2', 'media:media_player.k']);
    expect(screen.getByText(/TVs have their own arrangement/)).toBeTruthy();
    expect(screen.getByRole('status').textContent).toBe('TVs now have their own arrangement, started from the one for all screens.');
  });

  it('changes the shape and leaves all screens as they were', () => {
    const spy = vi.fn();
    render(<Harness start={{ order: BASE, tiles: {}, shapes: { phone: { order: BASE, tiles: {} } } }} spy={spy} />);
    pick('Phones');
    fireEvent.click(screen.getByRole('button', { name: 'Hide Timer' }));
    expect(spy).toHaveBeenLastCalledWith({
      order: BASE, tiles: {}, shapes: { phone: { order: BASE, tiles: { 'timer:timer.oven': { hidden: true } } } },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Move Lights down' }));
    expect(order()).toEqual(['timer:timer.oven', 'light', 'media:media_player.k']);
    pick('All screens');
    expect(order()).toEqual(BASE);
    // TVs have none of their own: still what all screens have.
    pick('TVs');
    expect(list()).toBeNull();
  });

  it('changes all screens and leaves the shape as it was', () => {
    const spy = vi.fn();
    const phone = { order: BASE, tiles: { light: { pinned: true } } };
    render(<Harness start={{ order: BASE, tiles: {}, shapes: { phone } }} spy={spy} />);
    fireEvent.click(screen.getByRole('button', { name: 'Move Timer down' }));
    expect(spy).toHaveBeenLastCalledWith({ order: ['light', 'media:media_player.k', 'timer:timer.oven'], tiles: {}, shapes: { phone } });
    // All screens back as generated: the board's layer says nothing, the phones' stays.
    fireEvent.click(screen.getByRole('button', { name: 'Move Timer up' }));
    fireEvent.click(screen.getByRole('button', { name: 'Move Timer up' }));
    expect(spy).toHaveBeenLastCalledWith({ order: [], tiles: {}, shapes: { phone } });
  });

  it('keeps a shape its own when its arrangement says nothing: the tiles as generated there', () => {
    const spy = vi.fn();
    render(<Harness start={{ order: BASE, tiles: {}, shapes: { tv: { order: BASE, tiles: {} } } }} spy={spy} />);
    pick('TVs');
    fireEvent.click(screen.getByRole('button', { name: 'Move Lights down' }));
    expect(spy).toHaveBeenLastCalledWith({ order: BASE, tiles: {}, shapes: { tv: { order: [], tiles: {} } } });
    expect(screen.getByText(/TVs have their own arrangement/)).toBeTruthy();
    expect(order()).toEqual(['timer:timer.oven', 'light', 'media:media_player.k']);
  });

  it('removes a shape\'s arrangement: it shows all screens\' again, stored as before there was one', () => {
    const spy = vi.fn();
    render(<Harness start={{ order: BASE, tiles: {}, shapes: { phone: { order: [], tiles: { light: { hidden: true } } } } }} spy={spy} />);
    pick('Phones');
    fireEvent.click(screen.getByRole('button', { name: /Remove the phones/ }));
    expect(spy).toHaveBeenLastCalledWith({ order: BASE, tiles: {} });
    expect(screen.getByText(/Arrange them separately to give phones their own/)).toBeTruthy();
    expect(screen.getByRole('status').textContent).toBe('Phones show the arrangement for all screens again.');
  });

  it('removes the last thing an arrangement said: none at all', () => {
    const spy = vi.fn();
    render(<Harness start={{ order: [], tiles: {}, shapes: { tv: { order: [], tiles: {} } } }} spy={spy} />);
    pick('TVs');
    fireEvent.click(screen.getByRole('button', { name: /Remove the TVs/ }));
    expect(spy).toHaveBeenLastCalledWith(null);
  });

  it('follows the editor\'s scope when it holds it, and tells it what was picked', () => {
    const onScope = vi.fn();
    render(<BoardArrange dashboard={board({ order: BASE, tiles: {} })} context={CONTEXT} onChange={() => undefined} scope="tv" onScope={onScope} />);
    expect(within(scopes()).getByRole('button', { name: 'TVs' }).getAttribute('aria-pressed')).toBe('true');
    pick('Phones');
    expect(onScope).toHaveBeenLastCalledWith('phone');
    expect(within(scopes()).getByRole('button', { name: 'TVs' }).getAttribute('aria-pressed')).toBe('true');
  });
});

describe('Arrange mode helpers', () => {
  it('warns when copies push the last tile off a wall\'s row of six', () => {
    const copies = { 'light#2': 'light', 'light#3': 'light', 'light#4': 'light' };
    const { unmount } = render(<Harness start={{ order: [], tiles: {}, copies }} spy={vi.fn()} />);
    expect(screen.queryByText(/row holds six tiles/)).toBeNull();
    unmount();
    render(<Harness start={{ order: [], tiles: {}, copies: { ...copies, 'light#5': 'light' } }} spy={vi.fn()} />);
    expect(screen.getByText(/this one is not shown there/)).toBeTruthy();
    // Hiding a tile makes room again; phones have their own row.
    fireEvent.click(screen.getByRole('button', { name: 'Hide Timer' }));
    expect(screen.queryByText(/row holds six tiles/)).toBeNull();
  });

  it('reads the window tiles and orders them as the screens do', () => {
    const tiles = windowTiles(board());
    expect(arrangedRows(tiles, { order: ['light'], tiles: { 'media:media_player.k': { pinned: true } } }).map((r) => r.key))
      .toEqual(['media:media_player.k', 'light', 'timer:timer.oven']);
  });
  it('says a rule in a line', () => {
    expect(ruleSummary({ after: '22:00', before: '06:00', presence: 'room', room: 'kitchen' }, CONTEXT)).toBe('22:00–06:00 · someone in Kitchen');
    expect(ruleSummary({ entity: 'input_boolean.guests', state: 'on', invert: true }, null)).toBe('input_boolean.guests is not on');
    expect(ruleSummary(null, null)).toBe('');
  });
});

describe('restoring one scope (#200)', () => {
  const ALL = { order: ['light', 'timer:timer.oven'], tiles: { light: { size: 'l' as const } } };
  const PHONE = { order: ['timer:timer.oven'], tiles: {}, copies: { 'light~2': 'light' } };

  it('clears the board’s own layer and keeps each shape’s', () => {
    expect(restoreScope({ ...ALL, shapes: { phone: PHONE } }, 'all')).toEqual({ order: [], tiles: {}, shapes: { phone: PHONE } });
    expect(restoreScope(ALL, 'all')).toBeNull();
    expect(restoreScope(null, 'all')).toBeNull();
  });

  it('empties one shape’s layer, which stays its own, and keeps the rest', () => {
    const whole = { ...ALL, shapes: { phone: PHONE, tv: { order: ['light'], tiles: {} } } };
    expect(restoreScope(whole, 'phone')).toEqual({ ...ALL, shapes: { phone: { order: [], tiles: {} }, tv: { order: ['light'], tiles: {} } } });
    // A shape that follows all screens has nothing of its own to restore.
    expect(restoreScope(ALL, 'tv')).toEqual(ALL);
  });

  it('says whether a scope has anything to put back', () => {
    const whole = { ...ALL, shapes: { phone: { order: [], tiles: {} } } };
    expect(scopeArranged(whole, 'all')).toBe(true);
    expect(scopeArranged(whole, 'phone')).toBe(false);
    expect(scopeArranged(whole, 'tv')).toBe(false);
    expect(scopeArranged({ order: [], tiles: {}, shapes: { phone: PHONE } }, 'all')).toBe(false);
    expect(scopeArranged(null, 'all')).toBe(false);
  });
});
