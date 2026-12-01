/**
 * Homeframe without Home Assistant (Sources.tsx, UnlockCard.tsx, the Features
 * page in a standalone house), against a stubbed API: a calendar link is tried
 * before it is saved and never shown back, the weather is found by town, and a
 * house without Home Assistant hides what needs it and lists it once.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin.json';
import type { FeatureCatalog, FeatureInfo } from '../../api/features';
import type { StandaloneState } from '../../api/standalone';

registerCatalog('en', adminWords);

const mocks = vi.hoisted(() => ({
  standalone: vi.fn(),
  listPeople: vi.fn(),
  tryCalendar: vi.fn(),
  addCalendar: vi.fn(),
  searchTowns: vi.fn(),
  setWeatherPlace: vi.fn(),
  setStandaloneMode: vi.fn(),
  features: vi.fn(),
}));
vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});

import { _setFeatures, isOn } from '../features/useFeatures';
import { Features } from '../features/Features';
import { StandaloneSources } from './Sources';
import { UnlockCard } from './UnlockCard';

const EMPTY: StandaloneState = {
  mode: 'standalone',
  effective_mode: 'standalone',
  ha_configured: false,
  calendars: [],
  weather: null,
  lists: [
    { id: 'shopping', name: 'Shopping', kind: 'shopping', entity_id: 'todo.homeframe_shopping', open: 2 },
    { id: 'todo', name: 'To do', kind: 'todo', entity_id: 'todo.homeframe_todo', open: 0 },
  ],
  countdowns: [],
};

const ADDED: StandaloneState = {
  ...EMPTY,
  calendars: [{
    id: 'family', name: 'Family', kind: 'ics', colour: '#4f8ef7', person: '', refresh_minutes: 30, username: '',
    on_screens: true, countdown: false, entity_id: 'calendar.homeframe_family', has_link: true,
    link_host: 'https://calendar.google.com/…', has_password: false,
    status: { state: 'ok', fetched_at: 1, error: '' },
  }],
};

function feature(id: string, standalone: FeatureInfo['standalone'], extra: Partial<FeatureInfo> = {}): FeatureInfo {
  return {
    id, name: id.replace(/_/g, ' '), tier: 'core', maturity: 'stable', maturity_note: '', summary: `${id} summary`,
    devices: ['wall'], where: '', help: '', enabled: true, state: 'ready', builds_on: [], needs: [],
    standalone, standalone_note: standalone === 'limited' ? 'Only the clock and photos.' : '', ...extra,
  };
}

const CATALOG: FeatureCatalog = {
  mode: 'standalone',
  migrated: 'fresh',
  features: [feature('boards', 'limited'), feature('alerts', 'no'), feature('calendar', 'full', { tier: 'recommended' }),
    feature('rules', 'no', { tier: 'recommended' })],
  dependencies: [],
  attention: [],
};

beforeEach(() => {
  mocks.standalone.mockResolvedValue(EMPTY);
  mocks.listPeople.mockResolvedValue({ people: [] });
  mocks.features.mockResolvedValue(CATALOG);
});
afterEach(() => {
  vi.clearAllMocks();
  _setFeatures(null);
});

describe('calendars by link', () => {
  it('tries the link, shows what is coming, then adds it without ever showing the link back', async () => {
    mocks.tryCalendar.mockResolvedValue({ ok: true, name: 'Family', upcoming: 3, next: [{ summary: 'Swim lessons', start: '2026-12-02T16:00:00-05:00' }] });
    mocks.addCalendar.mockResolvedValue(ADDED);
    render(<StandaloneSources />);
    // A first calendar: the form is open, with Google's steps.
    expect(await screen.findByText(/Secret address in iCal format/)).toBeTruthy();
    const link = 'https://calendar.google.com/calendar/ical/x/private-abc/basic.ics';
    fireEvent.change(screen.getByRole('textbox', { name: "The calendar's link" }), { target: { value: link } });
    fireEvent.click(screen.getByRole('button', { name: 'Try it' }));
    await waitFor(() => expect(mocks.tryCalendar).toHaveBeenCalledWith({ url: link, kind: 'ics', username: '', password: '' }));
    expect(await screen.findByText(/Swim lessons/)).toBeTruthy();
    expect((screen.getByRole('textbox', { name: 'Name' }) as HTMLInputElement).value).toBe('Family');
    fireEvent.click(screen.getByRole('button', { name: 'Add this calendar' }));
    await waitFor(() => expect(mocks.addCalendar).toHaveBeenCalled());
    // Only the link's website is shown: a part of the line that reads as a URL on that host, no path.
    const onlyTheSite = (text: string) => text.split(' · ').some((part) => {
      try {
        const shown = new URL(part);
        return shown.hostname === 'calendar.google.com' && decodeURIComponent(shown.pathname) === '/…';
      } catch {
        return false;
      }
    });
    expect(await screen.findByText(onlyTheSite)).toBeTruthy();
    expect(document.body.textContent).not.toContain('private-abc');
  });

  it('shows each provider its own steps, and CalDAV asks for an app password', async () => {
    render(<StandaloneSources />);
    fireEvent.click(await screen.findByRole('button', { name: 'iCloud' }));
    expect(screen.getByText(/Turn on Public Calendar/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'CalDAV' }));
    expect(screen.getByLabelText(/App password/)).toBeTruthy();
  });

  it('says why a link failed', async () => {
    mocks.tryCalendar.mockResolvedValue({ ok: false, error: 'That link did not return a calendar.', code: 'not_a_calendar' });
    render(<StandaloneSources />);
    fireEvent.change(await screen.findByRole('textbox', { name: "The calendar's link" }), { target: { value: 'https://x.example/y' } });
    fireEvent.click(screen.getByRole('button', { name: 'Try it' }));
    expect(await screen.findByText('That link did not return a calendar.')).toBeTruthy();
    expect(mocks.addCalendar).not.toHaveBeenCalled();
  });
});

describe('weather by town', () => {
  it('finds the town and uses it', async () => {
    const place = { name: 'Berlin', region: 'Land Berlin', country: 'Germany', country_code: 'DE', latitude: 52.52, longitude: 13.41, timezone: 'Europe/Berlin', label: 'Berlin, Land Berlin, Germany', units: 'metric' as const };
    mocks.searchTowns.mockResolvedValue({ places: [place] });
    mocks.setWeatherPlace.mockResolvedValue({ ...EMPTY, weather: { ...place, units: 'metric', refresh_minutes: 30, entity_id: 'weather.homeframe', error: '', now: null } });
    render(<StandaloneSources />);
    fireEvent.change(await screen.findByRole('textbox', { name: 'Your town' }), { target: { value: 'Berlin' } });
    fireEvent.click(screen.getByRole('button', { name: 'Find' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Use this' }));
    await waitFor(() => expect(mocks.setWeatherPlace).toHaveBeenCalledWith(expect.objectContaining({ name: 'Berlin', latitude: 52.52 })));
    // No units chosen yet: none are sent, and the place follows the house's.
    expect(mocks.setWeatherPlace.mock.calls[0]?.[0]?.units).toBeUndefined();
    expect(await screen.findByText('The weather is now for Berlin, Land Berlin, Germany.')).toBeTruthy();
  });

  it('a new town keeps units someone chose', async () => {
    const place = { name: 'Leeds', country_code: 'GB', latitude: 53.8, longitude: -1.55, timezone: 'Europe/London', label: 'Leeds, England, United Kingdom', units: 'metric' as const };
    const now = { ...place, name: 'York', units: 'imperial' as const, units_auto: false, refresh_minutes: 30, entity_id: 'weather.homeframe', error: '', now: null };
    mocks.standalone.mockResolvedValue({ ...EMPTY, weather: now });
    mocks.searchTowns.mockResolvedValue({ places: [place] });
    mocks.setWeatherPlace.mockResolvedValue({ ...EMPTY, weather: { ...now, name: 'Leeds' } });
    render(<StandaloneSources />);
    fireEvent.change(await screen.findByRole('textbox', { name: 'Another town' }), { target: { value: 'Leeds' } });
    fireEvent.click(screen.getByRole('button', { name: 'Find' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Use this' }));
    await waitFor(() => expect(mocks.setWeatherPlace).toHaveBeenCalledWith(expect.objectContaining({ name: 'Leeds', units: 'imperial' })));
  });
});

describe('a house without Home Assistant', () => {
  it('hides what needs Home Assistant and lists it once, on the unlock card', async () => {
    _setFeatures(CATALOG);
    expect(isOn(CATALOG, 'alerts')).toBe(false);
    expect(isOn(CATALOG, 'boards')).toBe(true);
    render(<><UnlockCard /><Features /></>);
    expect(screen.getByRole('heading', { name: 'More with Home Assistant' })).toBeTruthy();
    const card = document.getElementById('unlock-home-assistant')!;
    expect(card.textContent).toContain('alerts');
    expect(card.textContent).toContain('rules');
    // Not on the Features list itself.
    expect(screen.queryByRole('listitem', { name: 'alerts' })).toBeNull();
    expect(screen.getByRole('listitem', { name: 'boards' }).textContent).toContain('Without Home Assistant: Only the clock and photos.');
  });

  it('shows everything, and no card, in a house with Home Assistant', () => {
    const full = { ...CATALOG, mode: 'full' as const };
    _setFeatures(full);
    render(<><UnlockCard /><Features /></>);
    expect(screen.queryByRole('heading', { name: 'More with Home Assistant' })).toBeNull();
    expect(screen.getByRole('listitem', { name: 'alerts' })).toBeTruthy();
    expect(isOn(full, 'alerts')).toBe(true);
  });
});
