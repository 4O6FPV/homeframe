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
import adminWords from '../../src/i18n/en/admin.json';
import type { Arrange, ArrangeContext, Dashboard } from '../types';
import { BoardArrange, arrangedRows, ruleSummary, windowTiles } from './BoardArrange';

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

describe('Arrange mode helpers', () => {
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
