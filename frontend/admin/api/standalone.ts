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
  /** Google or Microsoft 365, or a CalDAV account: the account it is read through. */
  account?: string;
  /** Events can be added and changed from Homeframe: CalDAV, or a Google or
   *  Microsoft calendar of an account signed in with changes allowed. */
  writable?: boolean;
  colour: string;
  person: string;
  refresh_minutes: number;
  username: string;
  on_screens: boolean;
  countdown: boolean;
  /** Nobody's: shown in its own name and color on the screens (a school or team feed). */
  own_lane?: boolean;
  entity_id: string;
  has_link: boolean;
  /** Only the link's website (or the account's name): the link itself is a secret and never comes back. */
  link_host: string;
  has_password: boolean;
  status: {
    state: FeedState; fetched_at: number | null; error: string; code?: string;
    /** Google or Microsoft: changes waiting for the service to answer again. */
    waiting?: number;
  };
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
  /** Official alerts (National Weather Service only): shown, also on the attention card, how many now, why the last read failed. */
  alerts?: boolean;
  alerts_announce?: boolean;
  alerts_now?: number;
  alerts_error?: string;
  /** Warnings read directly in Europe (#240): DWD in Germany (with its UV and heat levels), MeteoAlarm in its member countries. Off unless turned on. */
  alerts_dwd?: boolean;
  alerts_meteoalarm?: boolean;
  europe?: EuropeAlerts;
  now: null | {
    condition: string;
    temperature: number | null;
    unit: string;
    rain_soon: null | { at: string; probability: number };
    notices: { kind: string; day: string; value: number | null }[];
  };
}

/** DWD and MeteoAlarm for the place: which cover it, the MeteoAlarm region found for it, how it is going. */
export interface EuropeAlerts {
  covers: { dwd: boolean; meteoalarm: boolean };
  dwd_now: number;
  dwd_error: string;
  meteoalarm_now: number;
  meteoalarm_error: string;
  /** The MeteoAlarm region the place is in ('' when none was found). */
  region: string;
  /** Picked by an admin rather than found from the town's coordinates. */
  region_chosen?: boolean;
  /** The region's code: the picker's value, never shown. */
  region_code?: string;
  /** What can be picked (only while MeteoAlarm is on), by name. */
  regions?: { code: string; name: string }[];
  /** DWD's UV index and heat stress near the place, today and tomorrow. */
  levels: null | {
    uv: null | { today: number | null; tomorrow: number | null; near: string };
    heat: null | { today: string | null; tomorrow: string | null; near: string };
    sender: string;
  };
}

export interface LocalList {
  id: string;
  name: string;
  kind: 'shopping' | 'todo';
  entity_id: string;
  open: number;
  /** Also kept in a task manager: which one (absent for a list that is Homeframe's alone). */
  source?: 'todoist' | 'microsoft_todo' | 'caldav';
  account?: string;
  /** How its last sync with the task manager went. */
  /** `waiting`: changes made here that the service has not taken yet (#239). */
  status?: { state: FeedState; fetched_at: number | null; error: string; code?: string; waiting?: number; retry_at?: number | null };
}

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
  /** Microsoft: signed in for Microsoft To Do too. */
  tasks?: boolean;
  /** Signed in with changes allowed: its calendars can be made writable. */
  writes?: boolean;
}

/** An Apple iCloud, Nextcloud or other CalDAV account (its app password never comes back). */
export interface DavAccountInfo {
  id: string;
  provider: 'icloud' | 'nextcloud' | 'caldav';
  label: string;
  username: string;
  /** Only the server's website. */
  server: string;
  connected_at: number;
  calendars: number;
  /** Why its calendars could not be listed last time ('' when they could). */
  error: string;
  /** Nextcloud: the folder documents from the household inbox are stored in ('' for none). */
  folder?: string;
}

export interface AccountCalendar {
  remote_id: string;
  name: string;
  colour: string;
  primary: boolean;
  /** The account may change it (a holiday calendar may not). */
  writable?: boolean;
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
  /** Official alerts read from Home Assistant's alert entities: which, also on the attention card, how many now, which cannot be read. */
  ha_alerts?: { entities: string[]; announce: boolean; now?: number; unread?: string[] };
  lists: LocalList[];
  countdowns: CountdownItem[];
  trash?: TrashDayState;
  /** Google and Microsoft 365 accounts signed in for their calendars. */
  accounts?: CalendarAccountInfo[];
  /** Apple iCloud, Nextcloud and other CalDAV accounts. */
  dav_accounts?: DavAccountInfo[];
  /** Todoist, when connected (its token never comes back). */
  todoist?: { label: string; connected_at: number; error: string } | null;
  /** Paperless-ngx, when connected (its token never comes back). */
  paperless?: { url: string; tags: string[]; inbox_tag: string; connected_at: number; has_token: boolean; error: string } | null;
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
  writable?: boolean;
  own_lane?: boolean;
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

/** Trash day (backend standalone/trash.py): off while `weekday` is null. */
export interface TrashDayInput {
  /** 0 Monday to 6 Sunday. */
  weekday: number | null;
  recycling: 'never' | 'every' | 'alternate';
  /** YYYY-MM-DD: a day in a week recycling goes out, for every other week. */
  recycling_starts: string | null;
  /** HH:MM: the evening before, the screens say it from this time. */
  evening_from: string;
  /** YYYY-MM-DD days with no pickup: a holiday on or before the pickup day
   *  in its week moves that week's pickup a day later (#136). */
  holidays?: string[];
  /** Look the hauler's usual days off up for this country; null: off (#136). */
  holiday_country?: HolidayCountry | null;
  /** Looked-up days off the hauler works anyway, by key ("labor_day"). */
  skip_holidays?: string[];
}

export type HolidayCountry = 'US' | 'CA' | 'GB';

export interface LookedUpHoliday {
  /** Stable, e.g. "thanksgiving": what a skip is saved by. */
  key: string;
  /** YYYY-MM-DD, moved off a weekend the country's way. */
  date: string;
  skipped: boolean;
}

export interface TrashDayState extends TrashDayInput {
  /** The next pickup (YYYY-MM-DD), and whether recycling goes with it. */
  next: string | null;
  next_recycling: boolean;
  /** A holiday moved the next pickup a day later. */
  next_moved?: boolean;
  /** The looked-up days off for about a year, while looking up is on. */
  looked_up?: LookedUpHoliday[];
}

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
  setWeatherAlerts: (alerts: boolean, announce: boolean, europe?: { dwd?: boolean; meteoalarm?: boolean }) =>
    request<StandaloneState>('PUT', `${base}/weather/alerts`, { alerts, announce, ...europe }),
  /** '' goes back to the region found from the town. */
  setMeteoAlarmRegion: (region: string) =>
    request<StandaloneState>('PUT', `${base}/weather/meteoalarm-region`, { region }),
  setHaWeatherAlerts: (entities: string[], announce: boolean) =>
    request<StandaloneState>('PUT', `${base}/weather/ha-alerts`, { entities, announce }),
  /** With `account`: that account again (its own client), for wider permissions. */
  startSignIn: (body: {
    provider: AccountProvider; client_id?: string; client_secret?: string; tenant?: string;
    method?: 'device' | 'paste'; tasks?: boolean; writes?: boolean; account?: string;
  }) =>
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
  setTrashDay: (body: TrashDayInput) => request<StandaloneState>('PUT', `${base}/trash`, body),
};
