/** Admin API: Homeframe without Home Assistant (backend api/standalone.py). */

import { request } from './http';

export type StandaloneMode = 'unset' | 'standalone' | 'full';
export type FeedState = 'pending' | 'ok' | 'stale' | 'failed';

export type CalendarKind = 'ics' | 'caldav' | 'google' | 'microsoft';
export type AccountProvider = 'google' | 'microsoft';
export type WeatherProviderId = 'open_meteo' | 'nws' | 'met_norway' | 'bright_sky' | 'openweathermap';

export interface LocalCalendar {
  id: string;
  name: string;
  kind: CalendarKind;
  /** Google or Microsoft 365: the account it is read through. */
  account?: string;
  colour: string;
  person: string;
  refresh_minutes: number;
  username: string;
  on_screens: boolean;
  countdown: boolean;
  entity_id: string;
  has_link: boolean;
  /** Only the link's website (or the account's name): the link itself is a secret and never comes back. */
  link_host: string;
  has_password: boolean;
  status: { state: FeedState; fetched_at: number | null; error: string; code?: string };
}

export interface WeatherPlace {
  name: string;
  region?: string;
  country?: string;
  country_code: string;
  latitude: number;
  longitude: number;
  timezone: string;
  label?: string;
  units?: 'metric' | 'imperial';
}

export interface LocalWeather extends WeatherPlace {
  /** The units in use: the place's choice, else the house's language and units. */
  units: 'metric' | 'imperial';
  /** No units chosen for the place: they follow the house. */
  units_auto?: boolean;
  refresh_minutes: number;
  entity_id: string;
  error: string;
  /** Which service forecasts it (Open-Meteo unless another was chosen). */
  provider?: WeatherProviderId;
  /** A key is stored for the chosen service (the key itself never comes back). */
  has_key?: boolean;
  /** The chosen service failed and Open-Meteo stands in: why. */
  provider_error?: string;
  provider_error_code?: string;
  /** The service the forecast showing now came from. */
  showing?: WeatherProviderId | '';
  now: null | {
    condition: string;
    temperature: number | null;
    unit: string;
    rain_soon: null | { at: string; probability: number };
    notices: { kind: string; day: string; value: number | null }[];
  };
}

export interface LocalList { id: string; name: string; kind: 'shopping' | 'todo'; entity_id: string; open: number }

export interface CountdownItem {
  id: string;
  title: string;
  date: string;
  yearly: boolean;
  show_days: number;
  emoji: string;
  person: string;
}

export interface CalendarAccountInfo {
  id: string;
  provider: AccountProvider;
  /** The account's main calendar name, usually its address. */
  label: string;
  tenant: string;
  connected_at: number;
  calendars: number;
  /** Its sign-in has ended: sign in again. */
  signed_out: boolean;
}

export interface AccountCalendar {
  remote_id: string;
  name: string;
  colour: string;
  primary: boolean;
  added: boolean;
  id: string;
}

export interface SignInStarted {
  flow: string;
  method: 'device' | 'paste';
  user_code?: string;
  verification_url?: string;
  auth_url?: string;
  interval?: number;
  expires_in?: number;
  /** Google would not give the calendar to this kind of client (code `scope_refused`). */
  error?: string;
  code?: string;
}

export interface SignInPoll {
  state: 'pending' | 'done' | 'failed' | 'expired';
  interval?: number;
  error?: string;
  code?: string;
  account?: string;
  standalone?: StandaloneState;
}

export interface StandaloneState {
  mode: StandaloneMode;
  effective_mode: 'standalone' | 'full';
  ha_configured: boolean;
  calendars: LocalCalendar[];
  weather: LocalWeather | null;
  lists: LocalList[];
  countdowns: CountdownItem[];
  /** Google and Microsoft 365 accounts signed in for their calendars. */
  accounts?: CalendarAccountInfo[];
}

export interface CalendarInput {
  name?: string;
  url?: string;
  kind: CalendarKind;
  username?: string;
  password?: string;
  colour?: string;
  person?: string;
  refresh_minutes?: number;
  on_screens?: boolean;
  countdown?: boolean;
}

export interface CalendarTry {
  ok: boolean;
  name?: string;
  upcoming?: number;
  next?: { summary: string; start: string }[];
  error?: string;
  code?: string;
}

export type CountdownInput = Omit<CountdownItem, 'id'>;

const base = '/api/standalone';
const id = (value: string) => encodeURIComponent(value);

export const standaloneApi = {
  standalone: () => request<StandaloneState>('GET', base),
  setStandaloneMode: (mode: 'standalone' | 'full') => request<StandaloneState>('PUT', `${base}/mode`, { mode }),
  tryCalendar: (body: { url: string; kind: 'ics' | 'caldav'; username?: string; password?: string }) =>
    request<CalendarTry>('POST', `${base}/calendars/test`, body),
  addCalendar: (body: CalendarInput) => request<StandaloneState>('POST', `${base}/calendars`, body),
  changeCalendar: (calendarId: string, body: CalendarInput) =>
    request<StandaloneState>('PUT', `${base}/calendars/${id(calendarId)}`, body),
  removeCalendar: (calendarId: string) => request<StandaloneState>('DELETE', `${base}/calendars/${id(calendarId)}`),
  readCalendarNow: (calendarId: string) => request<StandaloneState>('POST', `${base}/calendars/${id(calendarId)}/refresh`),
  searchTowns: (q: string, language = 'en') =>
    request<{ places: WeatherPlace[] }>('GET', `${base}/weather/search?q=${encodeURIComponent(q)}&language=${encodeURIComponent(language)}`),
  setWeatherPlace: (place: WeatherPlace & { units?: 'metric' | 'imperial' }) => request<StandaloneState>('PUT', `${base}/weather`, place),
  clearWeatherPlace: () => request<StandaloneState>('DELETE', `${base}/weather`),
  setWeatherProvider: (provider: WeatherProviderId, apiKey?: string) =>
    request<StandaloneState>('PUT', `${base}/weather/provider`, { provider, ...(apiKey ? { api_key: apiKey } : {}) }),
  startSignIn: (body: { provider: AccountProvider; client_id: string; client_secret?: string; tenant?: string; method?: 'device' | 'paste' }) =>
    request<SignInStarted>('POST', `${base}/accounts/start`, body),
  pollSignIn: (flow: string) => request<SignInPoll>('POST', `${base}/accounts/poll`, { flow }),
  finishSignIn: (flow: string, pasted: string) => request<SignInPoll>('POST', `${base}/accounts/finish`, { flow, pasted }),
  accountCalendars: (accountId: string) =>
    request<{ calendars: AccountCalendar[] }>('GET', `${base}/accounts/${id(accountId)}/calendars`),
  addAccountCalendar: (accountId: string, body: { remote_id: string; name?: string; person?: string }) =>
    request<StandaloneState>('POST', `${base}/accounts/${id(accountId)}/calendars`, body),
  disconnectAccount: (accountId: string) =>
    request<StandaloneState & { revoked: boolean }>('DELETE', `${base}/accounts/${id(accountId)}`),
  addLocalList: (name: string, kind: 'shopping' | 'todo') => request<StandaloneState>('POST', `${base}/lists`, { name, kind }),
  renameLocalList: (listId: string, name: string, kind: 'shopping' | 'todo') =>
    request<StandaloneState>('PUT', `${base}/lists/${id(listId)}`, { name, kind }),
  removeLocalList: (listId: string) => request<StandaloneState>('DELETE', `${base}/lists/${id(listId)}`),
  addCountdown: (body: CountdownInput) => request<StandaloneState>('POST', `${base}/countdowns`, body),
  changeCountdown: (countdownId: string, body: CountdownInput) =>
    request<StandaloneState>('PUT', `${base}/countdowns/${id(countdownId)}`, body),
  removeCountdown: (countdownId: string) => request<StandaloneState>('DELETE', `${base}/countdowns/${id(countdownId)}`),
};
