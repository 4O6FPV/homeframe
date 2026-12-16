/**
 * Homeframe without Home Assistant (Sources.tsx, UnlockCard.tsx, the Features
 * page in a standalone house), against a stubbed API: a calendar link is tried
 * before it is saved and never shown back, the weather is found by town, and a
 * house without Home Assistant hides what needs it and lists it once. Another
 * weather service is chosen with its key; an account is signed in with a code
 * and its calendars picked, and no secret is ever shown back.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';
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
  setWeatherProvider: vi.fn(),
  setWeatherAlerts: vi.fn(),
  setMeteoAlarmRegion: vi.fn(),
  setHaWeatherAlerts: vi.fn(),
  startSignIn: vi.fn(),
  pollSignIn: vi.fn(),
  finishSignIn: vi.fn(),
  accountCalendars: vi.fn(),
  addAccountCalendar: vi.fn(),
  disconnectAccount: vi.fn(),
  changeCalendar: vi.fn(),
}));
vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});
// The entity picker asks the server for the house's entities: a stand-in that picks one.
vi.mock('../EntityPicker', () => ({
  EntityListPicker: ({ value, onChange, label }: { value: string[]; onChange: (ids: string[]) => void; label: string }) => (
    <button type="button" onClick={() => onChange([...value, 'sensor.nws_alerts'])}>{`${label}: ${value.join(', ') || 'none'}`}</button>
  ),
}));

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

const BERLIN_WEATHER = {
  name: 'Berlin', country_code: 'DE', latitude: 52.52, longitude: 13.41, timezone: 'Europe/Berlin',
  units: 'metric' as const, units_auto: false, refresh_minutes: 30, entity_id: 'weather.homeframe', error: '',
  provider: 'open_meteo' as const, has_key: false, provider_error: '', showing: 'open_meteo' as const, now: null,
};

describe('weather services', () => {
  it('chooses OpenWeatherMap with a key, which is sent once and never shown', async () => {
    mocks.standalone.mockResolvedValue({ ...EMPTY, weather: BERLIN_WEATHER });
    mocks.setWeatherProvider.mockResolvedValue({
      ...EMPTY, weather: { ...BERLIN_WEATHER, provider: 'openweathermap', has_key: true, showing: 'openweathermap' },
    });
    render(<StandaloneSources />);
    const service = await screen.findByRole('combobox', { name: /Forecast from/ });
    const use = screen.getByRole('button', { name: 'Use this service' }) as HTMLButtonElement;
    expect(use.disabled).toBe(true);
    fireEvent.change(service, { target: { value: 'openweathermap' } });
    // A key is needed before it can be used.
    expect(use.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(/Your OpenWeatherMap key/), { target: { value: 'k-123' } });
    expect(use.disabled).toBe(false);
    fireEvent.click(use);
    await waitFor(() => expect(mocks.setWeatherProvider).toHaveBeenCalledWith('openweathermap', 'k-123'));
    expect(await screen.findByText('The forecast now comes from OpenWeatherMap.')).toBeTruthy();
    expect((screen.getByLabelText(/Your OpenWeatherMap key/) as HTMLInputElement).value).toBe('');
    expect(screen.getByText(/A key is saved/)).toBeTruthy();
  });

  it('a national service needs no key', async () => {
    mocks.standalone.mockResolvedValue({ ...EMPTY, weather: BERLIN_WEATHER });
    mocks.setWeatherProvider.mockResolvedValue({ ...EMPTY, weather: { ...BERLIN_WEATHER, provider: 'bright_sky' } });
    render(<StandaloneSources />);
    fireEvent.change(await screen.findByRole('combobox', { name: /Forecast from/ }), { target: { value: 'bright_sky' } });
    expect(screen.queryByLabelText(/Your OpenWeatherMap key/)).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Use this service' }));
    await waitFor(() => expect(mocks.setWeatherProvider).toHaveBeenCalledWith('bright_sky', undefined));
  });

  it('official warnings in Europe: DWD and MeteoAlarm where they cover the town, off until turned on (#240)', async () => {
    const europe = {
      covers: { dwd: true, meteoalarm: true }, dwd_now: 1, dwd_error: '', meteoalarm_now: 0,
      meteoalarm_error: '', region: 'Stadt Berlin',
      levels: { uv: { today: 3, tomorrow: 4, near: 'Berlin' }, heat: { today: 'low', tomorrow: null, near: 'Berlin' }, sender: 'Deutscher Wetterdienst' },
    };
    const berlin = { ...BERLIN_WEATHER, alerts: true, alerts_announce: false, alerts_dwd: false, alerts_meteoalarm: false, europe };
    mocks.standalone.mockResolvedValue({ ...EMPTY, weather: berlin });
    mocks.setWeatherAlerts.mockResolvedValue({ ...EMPTY, weather: { ...berlin, alerts_dwd: true } });
    render(<StandaloneSources />);
    const dwd = await screen.findByLabelText(/Show warnings from Deutscher Wetterdienst/) as HTMLInputElement;
    expect(dwd.checked).toBe(false);
    expect(screen.queryByLabelText(/Show official alerts/)).toBeNull();
    expect(screen.queryByLabelText(/Also raise Severe and Extreme alerts/)).toBeNull();
    fireEvent.click(dwd);
    await waitFor(() => expect(mocks.setWeatherAlerts).toHaveBeenCalledWith(true, false, { dwd: true }));
    expect(await screen.findByText('1 alert in effect now. UV index today: 3 (near Berlin). Heat stress today: low.')).toBeTruthy();
    expect(screen.getByLabelText(/Also raise Severe and Extreme alerts/)).toBeTruthy();
    // MeteoAlarm in Germany with DWD on: DWD is its source, so it is not asked.
    mocks.setWeatherAlerts.mockResolvedValue({ ...EMPTY, weather: { ...berlin, alerts_dwd: true, alerts_meteoalarm: true } });
    fireEvent.click(screen.getByLabelText(/Show warnings from MeteoAlarm/));
    await waitFor(() => expect(mocks.setWeatherAlerts).toHaveBeenLastCalledWith(true, false, { meteoalarm: true }));
    expect(await screen.findByText(/MeteoAlarm gets its warnings for Germany from DWD/)).toBeTruthy();
  });

  it('the MeteoAlarm region can be picked by name when the town gave the wrong one', async () => {
    const europe = {
      covers: { dwd: false, meteoalarm: true }, dwd_now: 0, dwd_error: '', meteoalarm_now: 0,
      meteoalarm_error: '', region: 'Amstetten', region_chosen: false, region_code: 'AT305',
      regions: [{ code: 'AT305', name: 'Amstetten' }, { code: 'AT205', name: 'Sankt Veit an der Glan' },
        { code: 'AT999', name: 'Sankt Veit an der Glan' }],
    };
    const austria = { ...BERLIN_WEATHER, name: 'Amstetten', country_code: 'AT', alerts: true, alerts_announce: false,
      alerts_dwd: false, alerts_meteoalarm: true, europe };
    mocks.standalone.mockResolvedValue({ ...EMPTY, weather: austria });
    mocks.setMeteoAlarmRegion.mockResolvedValue({ ...EMPTY, weather: { ...austria,
      europe: { ...europe, region: 'Sankt Veit an der Glan', region_chosen: true, region_code: 'AT205' } } });
    render(<StandaloneSources />);
    const picker = await screen.findByLabelText(/MeteoAlarm region/) as HTMLSelectElement;
    const options = Array.from(picker.options).map((option) => option.textContent);
    expect(options).toEqual(['Found from your town (Amstetten)', 'Amstetten', 'Sankt Veit an der Glan',
      'Sankt Veit an der Glan (2)']);
    // Names only: no region code is on the page.
    expect(document.body.textContent).not.toMatch(/AT\d{3}/);
    fireEvent.change(picker, { target: { value: 'AT205' } });
    await waitFor(() => expect(mocks.setMeteoAlarmRegion).toHaveBeenCalledWith('AT205'));
    await waitFor(() => expect((screen.getByLabelText(/MeteoAlarm region/) as HTMLSelectElement).value).toBe('AT205'));
    expect(screen.getByText(/Your MeteoAlarm region: Sankt Veit an der Glan\./)).toBeTruthy();
  });

  it('official alerts: shown with NWS chosen, and the attention card is a choice (#62)', async () => {
    const nws = { ...BERLIN_WEATHER, name: 'Washington', provider: 'nws' as const, showing: 'nws' as const,
      alerts: true, alerts_announce: false, alerts_now: 2, alerts_error: '' };
    mocks.standalone.mockResolvedValue({ ...EMPTY, weather: nws });
    mocks.setWeatherAlerts.mockResolvedValue({ ...EMPTY, weather: { ...nws, alerts_announce: true } });
    render(<StandaloneSources />);
    const show = await screen.findByLabelText(/Show official alerts/) as HTMLInputElement;
    const announce = screen.getByLabelText(/Also raise Severe and Extreme alerts/) as HTMLInputElement;
    expect([show.checked, announce.checked]).toEqual([true, false]);
    expect(screen.getByText('2 alerts in effect now.')).toBeTruthy();
    fireEvent.click(announce);
    await waitFor(() => expect(mocks.setWeatherAlerts).toHaveBeenCalledWith(true, true));
    await waitFor(() => expect((screen.getByLabelText(/Also raise Severe and Extreme alerts/) as HTMLInputElement).checked).toBe(true));
    // Turned off: the attention card's choice goes with it.
    mocks.setWeatherAlerts.mockResolvedValue({ ...EMPTY, weather: { ...nws, alerts: false } });
    fireEvent.click(screen.getByLabelText(/Show official alerts/));
    await waitFor(() => expect(mocks.setWeatherAlerts).toHaveBeenLastCalledWith(false, true));
    await waitFor(() => expect(screen.queryByLabelText(/Also raise Severe and Extreme alerts/)).toBeNull());
  });

  it('alert entities from Home Assistant: offered with Home Assistant, none until picked (#240)', async () => {
    mocks.standalone.mockResolvedValue({ ...EMPTY });
    const { unmount } = render(<StandaloneSources />);
    await screen.findByRole('button', { name: 'Find' });
    expect(screen.queryByText('Official alerts from Home Assistant')).toBeNull();
    unmount();

    const full = { ...EMPTY, ha_configured: true, ha_alerts: { entities: [], announce: false, now: 0, unread: [] } };
    const picked = { ...full, ha_alerts: { entities: ['sensor.nws_alerts'], announce: false, now: 1, unread: [] } };
    mocks.standalone.mockResolvedValue(full);
    mocks.setHaWeatherAlerts.mockResolvedValue(picked);
    render(<StandaloneSources />);
    expect(screen.queryByLabelText(/Also raise Severe and Extreme alerts/)).toBeNull();
    fireEvent.click(await screen.findByRole('button', { name: 'Alert entities: none' }));
    await waitFor(() => expect(mocks.setHaWeatherAlerts).toHaveBeenCalledWith(['sensor.nws_alerts'], false));
    expect(await screen.findByText('1 alert in effect now.')).toBeTruthy();
    mocks.setHaWeatherAlerts.mockResolvedValue({ ...picked, ha_alerts: { ...picked.ha_alerts, announce: true, unread: ['sensor.nws_alerts'] } });
    fireEvent.click(screen.getByLabelText(/Also raise Severe and Extreme alerts/));
    await waitFor(() => expect(mocks.setHaWeatherAlerts).toHaveBeenLastCalledWith(['sensor.nws_alerts'], true));
    expect(await screen.findByText(/1 entity cannot be read right now\./)).toBeTruthy();
  });

  it('official alerts are not offered with another service, and a failed read is said', async () => {
    mocks.standalone.mockResolvedValue({ ...EMPTY, weather: BERLIN_WEATHER });
    const { unmount } = render(<StandaloneSources />);
    await screen.findByRole('combobox', { name: /Forecast from/ });
    expect(screen.queryByLabelText(/Show official alerts/)).toBeNull();
    unmount();
    mocks.standalone.mockResolvedValue({
      ...EMPTY,
      weather: { ...BERLIN_WEATHER, provider: 'nws', alerts: true, alerts_error: 'National Weather Service answered 503.' },
    });
    render(<StandaloneSources />);
    expect(await screen.findByText(/The alerts could not be read \(National Weather Service answered 503.\)/)).toBeTruthy();
  });

  it('says when Open-Meteo stands in for a service that is not answering', async () => {
    mocks.standalone.mockResolvedValue({
      ...EMPTY,
      weather: { ...BERLIN_WEATHER, provider: 'nws', showing: 'open_meteo', provider_error: 'The National Weather Service answered 503.' },
    });
    render(<StandaloneSources />);
    expect(await screen.findByText(/US National Weather Service is not answering \(The National Weather Service answered 503.\)/)).toBeTruthy();
    expect(screen.getByText(/Open-Meteo's forecast until it does/)).toBeTruthy();
  });
});

const ACCOUNT = {
  id: 'google_account', provider: 'google' as const, label: 'someone@example.com', tenant: 'common',
  connected_at: 1, calendars: 0, signed_out: false,
};

describe('calendars by signing in', () => {
  it('shows a code, waits for the sign-in, then picks calendars from the account', async () => {
    mocks.startSignIn.mockResolvedValue({
      flow: 'f1', method: 'device', user_code: 'GQVQ-JKEC', verification_url: 'https://www.google.com/device', interval: 1, expires_in: 1800,
    });
    mocks.pollSignIn
      .mockResolvedValueOnce({ state: 'pending', interval: 1 })
      .mockResolvedValueOnce({ state: 'done', account: 'google_account', standalone: { ...EMPTY, accounts: [ACCOUNT] } });
    mocks.accountCalendars.mockResolvedValue({ calendars: [
      { remote_id: 'someone@example.com', name: 'someone@example.com', colour: '#9fe1e7', primary: true, added: false, id: '' },
      { remote_id: 'fam@group.calendar.google.com', name: 'Family', colour: '#f83a22', primary: false, added: false, id: '' },
    ] });
    mocks.addAccountCalendar.mockResolvedValue({ ...EMPTY, accounts: [{ ...ACCOUNT, calendars: 1 }] });
    render(<StandaloneSources />);
    fireEvent.click(await screen.findByRole('button', { name: 'Sign in to an account' }));
    const getCode = screen.getByRole('button', { name: 'Get a code' }) as HTMLButtonElement;
    expect(getCode.disabled).toBe(true);
    fireEvent.change(screen.getByRole('textbox', { name: 'Client ID' }), { target: { value: '123-abc.apps.googleusercontent.com' } });
    fireEvent.change(screen.getByLabelText(/Client secret/), { target: { value: 'shh-secret' } });
    fireEvent.click(getCode);
    await waitFor(() => expect(mocks.startSignIn).toHaveBeenCalledWith({
      provider: 'google', client_id: '123-abc.apps.googleusercontent.com', client_secret: 'shh-secret', method: 'device',
    }));
    expect(await screen.findByText('GQVQ-JKEC')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'https://www.google.com/device' })).toBeTruthy();
    // Asked again until the person has signed in; then the account opens on its calendars.
    const family = await screen.findByRole('button', { name: 'Add Family' }, { timeout: 5000 });
    expect(mocks.pollSignIn).toHaveBeenCalledTimes(2);
    expect(screen.queryByText('GQVQ-JKEC')).toBeNull();
    fireEvent.click(family);
    await waitFor(() => expect(mocks.addAccountCalendar).toHaveBeenCalledWith('google_account', { remote_id: 'fam@group.calendar.google.com' }));
    expect(await screen.findByText('Family added.')).toBeTruthy();
    expect(document.body.textContent).not.toContain('shh-secret');
  });

  it('offers the link way when Google refuses the code way, and finishes with the pasted address', async () => {
    mocks.startSignIn
      .mockResolvedValueOnce({ flow: '', method: 'device', error: 'scope', code: 'scope_refused' })
      .mockResolvedValueOnce({ flow: 'f2', method: 'paste', auth_url: 'https://accounts.google.com/o/oauth2/v2/auth?x=1', expires_in: 600 });
    mocks.finishSignIn.mockResolvedValue({ state: 'done', account: 'google_account', standalone: { ...EMPTY, accounts: [ACCOUNT] } });
    mocks.accountCalendars.mockResolvedValue({ calendars: [] });
    render(<StandaloneSources />);
    fireEvent.click(await screen.findByRole('button', { name: 'Sign in to an account' }));
    fireEvent.change(screen.getByRole('textbox', { name: 'Client ID' }), { target: { value: '123-abc.apps.googleusercontent.com' } });
    fireEvent.change(screen.getByLabelText(/Client secret/), { target: { value: 's' } });
    fireEvent.click(screen.getByRole('button', { name: 'Get a code' }));
    expect(await screen.findByText(/Make a Desktop app client/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Get a link' }));
    await waitFor(() => expect(mocks.startSignIn).toHaveBeenLastCalledWith(expect.objectContaining({ method: 'paste' })));
    expect((await screen.findByRole('link', { name: 'Open the sign-in page' })).getAttribute('href')).toContain('accounts.google.com');
    fireEvent.change(screen.getByRole('textbox', { name: 'The address your browser landed on' }), { target: { value: 'http://x/?code=4/abc&state=s' } });
    fireEvent.click(screen.getByRole('button', { name: 'Finish' }));
    await waitFor(() => expect(mocks.finishSignIn).toHaveBeenCalledWith('f2', 'http://x/?code=4/abc&state=s'));
    expect(await screen.findByRole('list', { name: 'Signed-in accounts' })).toBeTruthy();
  });

  it('a Microsoft account asks no secret, and disconnecting says what is left to do', async () => {
    const microsoft = { ...ACCOUNT, id: 'microsoft_account', provider: 'microsoft' as const, label: 'Microsoft 365', calendars: 2 };
    mocks.standalone.mockResolvedValue({ ...EMPTY, accounts: [microsoft] });
    mocks.disconnectAccount.mockResolvedValue({ ...EMPTY, accounts: [], revoked: false });
    render(<StandaloneSources />);
    expect(await screen.findByText(/2 calendars shown/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Disconnect' }));
    await waitFor(() => expect(mocks.disconnectAccount).toHaveBeenCalledWith('microsoft_account'));
    fireEvent.click(screen.getByRole('button', { name: 'Sign in to an account' }));
    fireEvent.click(screen.getByRole('button', { name: 'Microsoft 365' }));
    expect(screen.queryByLabelText(/Client secret/)).toBeNull();
    expect(screen.getByRole('textbox', { name: /Organization/ })).toBeTruthy();
  });
});
