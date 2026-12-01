/** Admin API: Homeframe without Home Assistant (backend api/standalone.py). */

import { request } from './http';

export type StandaloneMode = 'unset' | 'standalone' | 'full';
export type FeedState = 'pending' | 'ok' | 'stale' | 'failed';

export interface LocalCalendar {
  id: string;
  name: string;
  kind: 'ics' | 'caldav';
  colour: string;
  person: string;
  refresh_minutes: number;
  username: string;
  on_screens: boolean;
  countdown: boolean;
  entity_id: string;
  has_link: boolean;
  /** Only the link's website: the link itself is a secret and never comes back. */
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

export interface StandaloneState {
  mode: StandaloneMode;
  effective_mode: 'standalone' | 'full';
  ha_configured: boolean;
  calendars: LocalCalendar[];
  weather: LocalWeather | null;
  lists: LocalList[];
  countdowns: CountdownItem[];
}

export interface CalendarInput {
  name?: string;
  url?: string;
  kind: 'ics' | 'caldav';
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
  addLocalList: (name: string, kind: 'shopping' | 'todo') => request<StandaloneState>('POST', `${base}/lists`, { name, kind }),
  renameLocalList: (listId: string, name: string, kind: 'shopping' | 'todo') =>
    request<StandaloneState>('PUT', `${base}/lists/${id(listId)}`, { name, kind }),
  removeLocalList: (listId: string) => request<StandaloneState>('DELETE', `${base}/lists/${id(listId)}`),
  addCountdown: (body: CountdownInput) => request<StandaloneState>('POST', `${base}/countdowns`, body),
  changeCountdown: (countdownId: string, body: CountdownInput) =>
    request<StandaloneState>('PUT', `${base}/countdowns/${id(countdownId)}`, body),
  removeCountdown: (countdownId: string) => request<StandaloneState>('DELETE', `${base}/countdowns/${id(countdownId)}`),
};
