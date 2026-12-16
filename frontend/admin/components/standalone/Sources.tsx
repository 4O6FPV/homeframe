/**
 * Settings → Calendars & weather: Homeframe's own sources (docs/STANDALONE.md).
 *
 * Without Home Assistant these are the house's calendars, weather and lists;
 * with it they sit beside Home Assistant's own. Each is a paste-a-link or
 * type-a-town form with the steps for each provider, and nothing here needs an
 * account. The links are secrets: the server keeps them and sends back only
 * the website they point at.
 */

import { useEffect, useMemo, useState } from 'react';

import { api, ApiError } from '../../api';
import type {
  CalendarAccountInfo, CalendarInput, CalendarTry, LocalCalendar, LocalWeather, StandaloneState, WeatherPlace,
  WeatherProviderId,
} from '../../api/standalone';
import type { PersonInfo } from '../../api';
import { t } from '../../../src/core/i18n.js';
import { useAction, StatusLine } from '../action';
import { EntityListPicker } from '../EntityPicker';
import { HelpLink } from '../help/HelpSheet';
import { Section } from '../Shell';
import { refreshFeatures } from '../features/useFeatures';
import { Button, Check, Field, Input, Note, Segmented, Select } from '../ui/ad';
import { AccountRow, SignIn } from './Accounts';
import { ConnectDav, DavAccountRow } from './DavAccounts';
import { DocumentsSection } from './Documents';
import { ServiceHealth } from './ServiceHealth';
import { LinkedListActions, sourceName, TaskManagers } from './TaskLinks';

type Provider = 'google' | 'icloud' | 'outlook' | 'other' | 'caldav';
const PROVIDERS: Provider[] = ['google', 'icloud', 'outlook', 'other', 'caldav'];
/** How many steps each provider's help has in the catalog (admin.solo.cal.<provider>.step.<n>). */
const STEPS: Record<Provider, number> = { google: 4, icloud: 3, outlook: 3, other: 1, caldav: 2 };
const REFRESH = [5, 15, 30, 60, 180, 720];
/** The weather services a house without Home Assistant can choose (docs/help/weather-providers.md). */
const WEATHER_SERVICES: WeatherProviderId[] = ['open_meteo', 'nws', 'met_norway', 'bright_sky', 'openweathermap'];

export function useStandalone(): [StandaloneState | null, (next: StandaloneState) => void, () => Promise<void>] {
  const [state, setState] = useState<StandaloneState | null>(null);
  const load = async () => {
    try {
      setState(await api.standalone());
    } catch {
      setState(null);
    }
  };
  useEffect(() => { void load(); }, []);
  const set = (next: StandaloneState) => {
    setState(next);
    void refreshFeatures();
  };
  return [state, set, load];
}

export function StandaloneSources() {
  const [state, setState] = useStandalone();
  const [people, setPeople] = useState<PersonInfo[]>([]);
  useEffect(() => {
    api.listPeople().then((answer) => setPeople(answer.people)).catch(() => setPeople([]));
  }, []);
  if (!state) return null;
  return (
    <>
      <ModeSection state={state} onChange={setState} />
      <ServiceHealth state={state} />
      <WeatherSection state={state} onChange={setState} />
      <CalendarsSection state={state} onChange={setState} people={people} />
      <ListsSection state={state} onChange={setState} />
      <DocumentsSection state={state} onChange={setState} />
    </>
  );
}

// --- mode ---------------------------------------------------------------------

function ModeSection({ state, onChange }: { state: StandaloneState; onChange: (next: StandaloneState) => void }) {
  const { status, run } = useAction();
  if (state.ha_configured) {
    return (
      <Section id="standalone-mode" title={t('admin.solo.mode.title')} hint={t('admin.solo.mode.full')} />
    );
  }
  const standalone = state.effective_mode === 'standalone';
  const flip = () => run(t('admin.solo.saving'), async () => {
    onChange(await api.setStandaloneMode(standalone ? 'full' : 'standalone'));
    return standalone ? t('admin.solo.mode.nowFull') : t('admin.solo.mode.nowStandalone');
  });
  return (
    <Section
      id="standalone-mode"
      title={t('admin.solo.mode.title')}
      hint={<>{standalone ? t('admin.solo.mode.standalone') : t('admin.solo.mode.unset')}{' '}
        <HelpLink article="without-home-assistant">{t('admin.solo.mode.help')}</HelpLink></>}
    >
      <div className="hda-actions">
        <Button onClick={flip}>{standalone ? t('admin.solo.mode.showAll') : t('admin.solo.mode.useWithout')}</Button>
        <a className="hda-btn hda-btn--quiet" href="#/settings">{t('admin.solo.mode.connect')}</a>
      </div>
      <StatusLine status={status} />
    </Section>
  );
}

// --- weather ------------------------------------------------------------------

function WeatherSection({ state, onChange }: { state: StandaloneState; onChange: (next: StandaloneState) => void }) {
  const [query, setQuery] = useState('');
  const [places, setPlaces] = useState<WeatherPlace[] | null>(null);
  const { status, run } = useAction();
  const weather = state.weather;

  const search = () => run(t('admin.solo.weather.searching'), async () => {
    const found = await api.searchTowns(query, navigator.language?.slice(0, 2) || 'en');
    setPlaces(found.places);
    return found.places.length ? '' : t('admin.solo.weather.none');
  });
  const pick = (place: WeatherPlace) => run(t('admin.solo.saving'), async () => {
    // A new town keeps units someone chose; otherwise they follow the house's
    // language and units (no units sent), not a guess from the town's country.
    const chosen = weather && !weather.units_auto ? weather.units : undefined;
    onChange(await api.setWeatherPlace({ ...place, name: place.name, units: chosen }));
    setPlaces(null);
    setQuery('');
    return t('admin.solo.weather.saved', { place: place.label ?? place.name });
  });
  const units = (next: 'metric' | 'imperial') => weather && run(t('admin.solo.saving'), async () => {
    onChange(await api.setWeatherPlace({ ...weather, units: next }));
    return '';
  });
  const clear = () => run(t('admin.solo.saving'), async () => {
    onChange(await api.clearWeatherPlace());
    return t('admin.solo.weather.cleared');
  });

  return (
    <Section
      id="standalone-weather"
      title={t('admin.solo.weather.title')}
      hint={<>{t('admin.solo.weather.hint')} <HelpLink article="weather-open-meteo">{t('admin.solo.howItWorks')}</HelpLink></>}
    >
      {weather ? (
        <div className="hda-fields">
          <p className="m-0">
            <strong>{weather.name}</strong>
            {weather.now?.temperature != null
              ? ` · ${t('admin.solo.weather.now', { temperature: Math.round(weather.now.temperature), unit: weather.now.unit, condition: t(`admin.solo.condition.${weather.now.condition}`) })}`
              : ''}
          </p>
          {weather.error ? <Note tone="alert">{t('admin.solo.weather.failing')}</Note> : null}
          {weather.provider_error && weather.provider && weather.provider !== 'open_meteo' ? (
            <Note tone="alert">{t('admin.solo.weather.provider.fallback', {
              provider: t(`admin.solo.weather.provider.${weather.provider}`), reason: weather.provider_error,
            })}</Note>
          ) : null}
          {weather.now?.notices?.length ? (
            <Note tone="accent">{weather.now.notices.map((notice) => t(`admin.solo.notice.${notice.kind}`, { day: notice.day })).join(' ')}</Note>
          ) : null}
          <Field as="div" label={t('admin.solo.weather.units')}>
            <Segmented
              label={t('admin.solo.weather.units')}
              value={weather.units}
              onChange={(next) => void units(next as 'metric' | 'imperial')}
              options={[
                { value: 'metric', label: t('admin.solo.weather.metric') },
                { value: 'imperial', label: t('admin.solo.weather.imperial') },
              ]}
            />
          </Field>
          <WeatherService weather={weather} onChange={onChange} />
        </div>
      ) : null}
      {state.ha_configured ? <HaWeatherAlerts state={state} onChange={onChange} /> : null}
      <div className="hda-fields hda-fields--pair">
        <Field label={weather ? t('admin.solo.weather.change') : t('admin.solo.weather.town')}>
          <Input
            value={query}
            placeholder={t('admin.solo.weather.placeholder')}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => { if (event.key === 'Enter' && query.trim().length >= 2) void search(); }}
          />
        </Field>
      </div>
      <div className="hda-actions">
        <Button variant={weather ? 'default' : 'primary'} disabled={query.trim().length < 2} onClick={search}>
          {t('admin.solo.weather.find')}
        </Button>
        {weather ? <Button variant="quiet" onClick={clear}>{t('admin.solo.weather.remove')}</Button> : null}
      </div>
      {places?.length ? (
        <ul className="hda-list" aria-label={t('admin.solo.weather.results')}>
          {places.map((place) => (
            <li key={`${place.latitude},${place.longitude}`} className="hda-list__row">
              <span>{place.label}</span>
              <Button size="sm" onClick={() => pick(place)}>{t('admin.solo.weather.use')}</Button>
            </li>
          ))}
        </ul>
      ) : null}
      <StatusLine status={status} />
    </Section>
  );
}

/** Which service forecasts the town: Open-Meteo, a national one, or OpenWeatherMap with a key. */
function WeatherService({ weather, onChange }: { weather: LocalWeather; onChange: (next: StandaloneState) => void }) {
  const current = weather.provider ?? 'open_meteo';
  const [choice, setChoice] = useState<WeatherProviderId>(current);
  // The choice follows the service in use when that changes (a save, a reload),
  // adjusted while rendering, not in an effect: an effect still pending from the
  // first render ran after the first pick under a loaded CI host and put the
  // select back on the service in use (vitest-clock, "a national service needs
  // no key", issue 94). Only a change of `current` resets the pick.
  const [seen, setSeen] = useState<WeatherProviderId>(current);
  if (seen !== current) {
    setSeen(current);
    setChoice(current);
  }
  const [key, setKey] = useState('');
  const { status, run } = useAction();
  const needsKey = choice === 'openweathermap';
  const canUse = needsKey ? Boolean(key.trim() || (weather.has_key && choice !== current)) : choice !== current;
  const use = () => run(t('admin.solo.saving'), async () => {
    onChange(await api.setWeatherProvider(choice, needsKey ? key.trim() || undefined : undefined));
    setKey('');
    return t('admin.solo.weather.provider.saved', { provider: t(`admin.solo.weather.provider.${choice}`) });
  });
  return (
    <>
      <div className="hda-fields hda-fields--pair">
        <Field label={t('admin.solo.weather.provider.label')} hint={t(`admin.solo.weather.provider.${choice}.hint`)}>
          <Select value={choice} onChange={(event) => setChoice(event.target.value as WeatherProviderId)}>
            {WEATHER_SERVICES.map((id) => <option key={id} value={id}>{t(`admin.solo.weather.provider.${id}`)}</option>)}
          </Select>
        </Field>
        {needsKey ? (
          <Field
            label={t('admin.solo.weather.provider.key')}
            hint={weather.has_key ? t('admin.solo.weather.provider.keyKept') : t('admin.solo.weather.provider.keyHint')}
          >
            <Input type="password" value={key} autoComplete="off" spellCheck={false} onChange={(event) => setKey(event.target.value)} />
          </Field>
        ) : null}
      </div>
      <div className="hda-actions">
        <Button disabled={!canUse} onClick={use}>{t('admin.solo.weather.provider.use')}</Button>
        <HelpLink article="weather-providers">{t('admin.solo.weather.provider.help')}</HelpLink>
      </div>
      <StatusLine status={status} />
      {current === 'nws' || weather.europe?.covers.dwd || weather.europe?.covers.meteoalarm
        ? <WeatherAlerts weather={weather} nws={current === 'nws'} onChange={onChange} /> : null}
    </>
  );
}

/** The MeteoAlarm region by hand, when the one found from the town is wrong
 *  or none was found: picked by name from the country's list; the code is
 *  only the choice's value. Names that repeat get a number. */
function MeteoAlarmRegion({ europe, onChange }: {
  europe: NonNullable<LocalWeather['europe']>; onChange: (next: StandaloneState) => void;
}) {
  const { status, run } = useAction();
  const regions = europe.regions ?? [];
  const chosen = europe.region_chosen ? europe.region_code ?? '' : '';
  const labels = useMemo(() => {
    const seen = new Map<string, number>();
    return regions.map((region) => {
      const count = (seen.get(region.name) ?? 0) + 1;
      seen.set(region.name, count);
      return count > 1 ? `${region.name} (${count})` : region.name;
    });
  }, [regions]);
  if (!regions.length && !chosen) return <p className="m-0">{t('admin.solo.weather.alerts.regionNone')}</p>;
  const pick = (code: string) =>
    run(t('admin.solo.saving'), async () => {
      onChange(await api.setMeteoAlarmRegion(code));
      return t('admin.solo.saved');
    });
  const automatic = europe.region_chosen
    ? t('admin.solo.weather.alerts.regionAutoPlain')
    : europe.region
      ? t('admin.solo.weather.alerts.regionAuto', { region: europe.region })
      : t('admin.solo.weather.alerts.regionAutoNone');
  return (
    <>
      <Field className="max-w-[32rem]" label={t('admin.solo.weather.alerts.regionPick')} hint={t('admin.solo.weather.alerts.regionPickHint')}>
        <Select value={chosen} onChange={(event) => void pick(event.target.value)}>
          <option value="">{automatic}</option>
          {regions.map((region, index) => <option key={region.code} value={region.code}>{labels[index]}</option>)}
        </Select>
      </Field>
      <StatusLine status={status} />
    </>
  );
}

/** Official alerts read directly: the National Weather Service's with it chosen
 *  (#62, shown unless turned off), and in Europe DWD's and MeteoAlarm's where
 *  they cover the town (#240, off unless turned on). The attention card only
 *  when asked for. */
function WeatherAlerts({ weather, nws, onChange }: {
  weather: LocalWeather; nws: boolean; onChange: (next: StandaloneState) => void;
}) {
  const { status, run } = useAction();
  const shown = weather.alerts !== false;
  const europe = weather.europe;
  const dwd = Boolean(europe?.covers.dwd && weather.alerts_dwd);
  const meteoalarm = Boolean(europe?.covers.meteoalarm && weather.alerts_meteoalarm);
  const any = (nws && shown) || dwd || meteoalarm;
  const save = (alerts: boolean, announce: boolean, sources?: { dwd?: boolean; meteoalarm?: boolean }) =>
    run(t('admin.solo.saving'), async () => {
      onChange(await (sources ? api.setWeatherAlerts(alerts, announce, sources) : api.setWeatherAlerts(alerts, announce)));
      return t('admin.solo.saved');
    });
  const announce = Boolean(weather.alerts_announce);
  return (
    <Field
      as="div"
      label={t('admin.solo.weather.alerts.label')}
      hint={nws ? t('admin.solo.weather.alerts.hint') : t('admin.solo.weather.alerts.europeHint')}
    >
      {nws ? (
        <Check
          label={t('admin.solo.weather.alerts.show')}
          checked={shown}
          onChange={(event) => void save(event.target.checked, announce)}
        />
      ) : null}
      {nws && shown ? (weather.alerts_error
        ? <Note tone="alert">{t('admin.solo.weather.alerts.failing', { reason: weather.alerts_error })}</Note>
        : <p className="m-0">{t('admin.solo.weather.alerts.now', { count: weather.alerts_now ?? 0 })}</p>) : null}
      {europe?.covers.dwd ? (
        <>
          <Check
            label={t('admin.solo.weather.alerts.dwd')}
            checked={dwd}
            onChange={(event) => void save(shown, announce, { dwd: event.target.checked })}
          />
          {dwd ? (europe.dwd_error
            ? <Note tone="alert">{t('admin.solo.weather.alerts.failing', { reason: europe.dwd_error })}</Note>
            : <p className="m-0">{[
              t('admin.solo.weather.alerts.now', { count: europe.dwd_now }),
              europe.levels?.uv?.today != null
                ? t('admin.solo.weather.alerts.uvToday', { value: europe.levels.uv.today, near: europe.levels.uv.near }) : '',
              europe.levels?.heat?.today
                ? t('admin.solo.weather.alerts.heatToday', { level: t(`admin.solo.weather.alerts.heat.${europe.levels.heat.today}`) }) : '',
            ].filter(Boolean).join(' ')}</p>) : null}
        </>
      ) : null}
      {europe?.covers.meteoalarm ? (
        <>
          <Check
            label={t('admin.solo.weather.alerts.meteoalarm')}
            checked={meteoalarm}
            onChange={(event) => void save(shown, announce, { meteoalarm: event.target.checked })}
          />
          {meteoalarm && dwd && europe.covers.dwd
            ? <p className="m-0">{t('admin.solo.weather.alerts.meteoalarmViaDwd')}</p>
            : null}
          {meteoalarm && !(dwd && europe.covers.dwd) ? (europe.meteoalarm_error
            ? <Note tone="alert">{t('admin.solo.weather.alerts.failing', { reason: europe.meteoalarm_error })}</Note>
            : <p className="m-0">{[
              europe.region ? t('admin.solo.weather.alerts.region', { region: europe.region }) : '',
              t('admin.solo.weather.alerts.now', { count: europe.meteoalarm_now }),
            ].filter(Boolean).join(' ')}</p>) : null}
          {meteoalarm && !(dwd && europe.covers.dwd) ? <MeteoAlarmRegion europe={europe} onChange={onChange} /> : null}
        </>
      ) : null}
      {any ? (
        <>
          <Check
            label={t('admin.solo.weather.alerts.announce')}
            checked={announce}
            onChange={(event) => void save(shown, event.target.checked)}
          />
          <p className="m-0">{t('admin.solo.weather.alerts.announceHint')}</p>
        </>
      ) : null}
      <StatusLine status={status} />
    </Field>
  );
}

/** Official alerts read from Home Assistant's alert entities (#240): none
 *  unless some are picked; the attention card only when asked for. */
function HaWeatherAlerts({ state, onChange }: { state: StandaloneState; onChange: (next: StandaloneState) => void }) {
  const { status, run } = useAction();
  const chosen: NonNullable<StandaloneState['ha_alerts']> = state.ha_alerts ?? { entities: [], announce: false };
  const save = (entities: string[], announce: boolean) => run(t('admin.solo.saving'), async () => {
    onChange(await api.setHaWeatherAlerts(entities, announce));
    return t('admin.solo.saved');
  });
  return (
    <div className="hda-fields">
      <Field
        as="div"
        label={t('admin.solo.weather.haAlerts.label')}
        hint={<>{t('admin.solo.weather.haAlerts.hint')} <HelpLink article="weather">{t('admin.solo.howItWorks')}</HelpLink></>}
      >
        <EntityListPicker
          label={t('admin.solo.weather.haAlerts.picker')}
          domains={['sensor', 'binary_sensor']}
          value={chosen.entities}
          onChange={(ids) => void save(ids, chosen.announce)}
        />
        {chosen.entities.length ? (
          <>
            <Check
              label={t('admin.solo.weather.alerts.announce')}
              checked={chosen.announce}
              onChange={(event) => void save(chosen.entities, event.target.checked)}
            />
            <p className="m-0">{t('admin.solo.weather.alerts.announceHint')}</p>
            {chosen.unread?.length
              ? <Note tone="alert">{t('admin.solo.weather.haAlerts.unread', { count: chosen.unread.length })}</Note>
              : <p className="m-0">{t('admin.solo.weather.alerts.now', { count: chosen.now ?? 0 })}</p>}
          </>
        ) : null}
        <StatusLine status={status} />
      </Field>
    </div>
  );
}

// --- calendars ------------------------------------------------------------------

function CalendarsSection({ state, onChange, people }: {
  state: StandaloneState; onChange: (next: StandaloneState) => void; people: PersonInfo[];
}) {
  const accounts = state.accounts ?? [];
  const davAccounts = state.dav_accounts ?? [];
  const [adding, setAdding] = useState(state.calendars.length === 0 && accounts.length === 0 && davAccounts.length === 0);
  const [signingIn, setSigningIn] = useState(false);
  const [connecting, setConnecting] = useState(false);
  const [justConnected, setJustConnected] = useState('');
  return (
    <Section
      id="standalone-calendars"
      title={t('admin.solo.cal.title')}
      hint={<>{t('admin.solo.cal.hint')} <HelpLink article="calendar-links">{t('admin.solo.howItWorks')}</HelpLink></>}
      actions={(
        <>
          {adding ? null : <Button onClick={() => setAdding(true)}>{t('admin.solo.cal.add')}</Button>}
          {signingIn ? null : <Button onClick={() => { setSigningIn(true); setAdding(false); setConnecting(false); }}>{t('admin.solo.acct.signIn')}</Button>}
          {connecting ? null : <Button onClick={() => { setConnecting(true); setAdding(false); setSigningIn(false); }}>{t('admin.solo.dav.connect')}</Button>}
        </>
      )}
    >
      {accounts.length ? (
        <ul className="hda-list" aria-label={t('admin.solo.acct.title')}>
          {accounts.map((account) => (
            <AccountRow key={account.id} account={account} open={account.id === justConnected} onChange={onChange} />
          ))}
        </ul>
      ) : null}
      {davAccounts.length ? (
        <ul className="hda-list" aria-label={t('admin.solo.dav.title')}>
          {davAccounts.map((account) => (
            <DavAccountRow key={account.id} account={account} open={account.id === justConnected} onChange={onChange} />
          ))}
        </ul>
      ) : null}
      {connecting ? (
        <ConnectDav
          onDone={(next, accountId) => { onChange(next); setJustConnected(accountId); setConnecting(false); }}
          onCancel={() => setConnecting(false)}
        />
      ) : null}
      {signingIn ? (
        <SignIn
          onDone={(next, accountId) => { onChange(next); setJustConnected(accountId); setSigningIn(false); }}
          onCancel={() => setSigningIn(false)}
        />
      ) : null}
      {state.calendars.length ? (
        <ul className="hda-list" aria-label={t('admin.solo.cal.title')}>
          {state.calendars.map((calendar) => (
            <CalendarRow
              key={calendar.id}
              calendar={calendar}
              people={people}
              account={accounts.find((account) => account.id === calendar.account)}
              onChange={onChange}
            />
          ))}
        </ul>
      ) : null}
      {adding ? <AddCalendar people={people} onDone={(next) => { if (next) onChange(next); setAdding(false); }} /> : null}
    </Section>
  );
}

/* "Its own": a school's or a team's feed, nobody's, in its own name and color on
 * the screens' legend rather than under Family (#129). Not a person's id. */
const OWN_LANE = '*own';

function whoseFields(value: string): Pick<CalendarInput, 'person' | 'own_lane'> {
  return value === OWN_LANE ? { person: '', own_lane: true } : { person: value, own_lane: false };
}

function personName(people: PersonInfo[], id: string): string {
  if (!id) return t('admin.solo.cal.everyone');
  return people.find((person) => person.id === id)?.name ?? id;
}

function CalendarRow({ calendar, people, account, onChange }: {
  calendar: LocalCalendar; people: PersonInfo[]; onChange: (next: StandaloneState) => void;
  /** Google or Microsoft: the signed-in account it is read through. */
  account?: CalendarAccountInfo;
}) {
  const { status, run } = useAction();
  const [editing, setEditing] = useState(false);
  const word = t(`admin.solo.cal.state.${calendar.status.state}`);
  const save = (patch: Partial<CalendarInput>) => run(t('admin.solo.saving'), async () => {
    onChange(await api.changeCalendar(calendar.id, {
      name: calendar.name, kind: calendar.kind, colour: calendar.colour, person: calendar.person,
      refresh_minutes: calendar.refresh_minutes, username: calendar.username,
      on_screens: calendar.on_screens, countdown: calendar.countdown, own_lane: calendar.own_lane ?? false, ...patch,
    }));
    return t('admin.solo.saved');
  });
  return (
    <li className="hda-list__row hda-solo-cal">
      <span className="hda-solo-swatch" style={{ background: calendar.colour }} aria-hidden="true" />
      <span className="hda-solo-cal__lead">
        <strong>{calendar.name}</strong>
        <span className="hda-hint">
          {calendar.own_lane ? t('admin.solo.cal.ownLane') : personName(people, calendar.person)} · {calendar.link_host} · {word}
          {calendar.writable ? ` · ${t('admin.solo.dav.writes')}` : ''}
          {calendar.status.waiting ? ` · ${t('admin.solo.cal.waiting', { count: calendar.status.waiting })}` : ''}
          {calendar.status.error ? ` · ${calendar.status.error}` : ''}
        </span>
      </span>
      <Button size="sm" variant="quiet" onClick={() => run(t('admin.solo.cal.reading'), async () => {
        onChange(await api.readCalendarNow(calendar.id));
        return t('admin.solo.cal.read');
      })}>{t('admin.solo.cal.readNow')}</Button>
      <Button size="sm" variant="quiet" aria-expanded={editing} onClick={() => setEditing((open) => !open)}>
        {t('admin.solo.edit')}
      </Button>
      {editing ? (
        <div className="hda-fields hda-fields--pair hda-solo-cal__edit">
          <Field label={t('admin.solo.cal.name')}>
            <Input defaultValue={calendar.name} maxLength={60} onBlur={(event) => {
              const name = event.target.value.trim();
              if (name && name !== calendar.name) void save({ name });
            }} />
          </Field>
          <Field label={t('admin.solo.cal.colour')}>
            {/* Saved when the picker closes, not on every step of a drag. */}
            <Input key={calendar.colour} type="color" defaultValue={calendar.colour} onBlur={(event) => {
              if (event.target.value.toLowerCase() !== calendar.colour) void save({ colour: event.target.value });
            }} />
          </Field>
          <Field label={t('admin.solo.cal.whose')}>
            {/* Someone's calendar takes their color from People, when they have one. */}
            <Select value={calendar.own_lane ? OWN_LANE : calendar.person} onChange={(event) => {
              const whose = people.find((person) => person.id === event.target.value);
              void save({ ...whoseFields(event.target.value), ...(whose?.colour ? { colour: whose.colour } : {}) });
            }}>
              <option value="">{t('admin.solo.cal.everyone')}</option>
              <option value={OWN_LANE}>{t('admin.solo.cal.ownLane')}</option>
              {people.map((person) => <option key={person.id} value={person.id}>{person.name}</option>)}
            </Select>
          </Field>
          <Field label={t('admin.solo.cal.refresh')}>
            <Select value={String(calendar.refresh_minutes)} onChange={(event) => void save({ refresh_minutes: Number(event.target.value) })}>
              {REFRESH.map((minutes) => <option key={minutes} value={minutes}>{refreshWords(minutes)}</option>)}
            </Select>
          </Field>
          {calendar.kind === 'caldav' ? (
            <Field as="div" label={t('admin.solo.dav.writing')} hint={t('admin.solo.dav.writingHint')}>
              <Check
                label={t('admin.solo.dav.writable')}
                checked={Boolean(calendar.writable)}
                onChange={(event) => void save({ writable: event.target.checked })}
              />
            </Field>
          ) : null}
          {account ? (
            <Field as="div" label={t('admin.solo.dav.writing')}
              hint={account.writes ? t('admin.solo.dav.writingHint') : t('admin.solo.acct.writesFirst')}>
              <Check
                label={t('admin.solo.dav.writable')}
                checked={Boolean(calendar.writable)}
                disabled={!account.writes && !calendar.writable}
                onChange={(event) => void save({ writable: event.target.checked })}
              />
            </Field>
          ) : null}
          <div className="hda-actions">
            <Button variant="danger" onClick={() => run(t('admin.solo.saving'), async () => {
              onChange(await api.removeCalendar(calendar.id));
              return t('admin.solo.cal.removed', { name: calendar.name });
            })}>{t('admin.solo.cal.remove')}</Button>
          </div>
        </div>
      ) : null}
      <StatusLine status={status} />
    </li>
  );
}

function refreshWords(minutes: number): string {
  return minutes < 60
    ? t('admin.solo.cal.everyMinutes', { count: minutes })
    : t('admin.solo.cal.everyHours', { count: minutes / 60 });
}

function AddCalendar({ people, onDone }: { people: PersonInfo[]; onDone: (next: StandaloneState | null) => void }) {
  const [provider, setProvider] = useState<Provider>('google');
  const [url, setUrl] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [name, setName] = useState('');
  const [person, setPerson] = useState('');
  const [tried, setTried] = useState<CalendarTry | null>(null);
  const { status, run } = useAction();
  const kind = provider === 'caldav' ? 'caldav' : 'ics';
  const steps = useMemo(
    () => Array.from({ length: STEPS[provider] }, (_, index) => t(`admin.solo.cal.${provider}.step.${index + 1}`)),
    [provider],
  );

  const tryIt = () => run(t('admin.solo.cal.trying'), async () => {
    const answer = await api.tryCalendar({ url, kind, username, password });
    setTried(answer);
    if (!answer.ok) throw new ApiError(answer.error ?? t('admin.solo.cal.failed'), 422);
    if (answer.name && !name) setName(answer.name);
    return t('admin.solo.cal.found', { count: answer.upcoming ?? 0 });
  });
  const add = () => run(t('admin.solo.saving'), async () => {
    const next = await api.addCalendar({ url, kind, username, password: password || undefined, name, ...whoseFields(person) });
    onDone(next);
    return t('admin.solo.cal.added');
  });

  return (
    <div className="hda-solo-add" aria-label={t('admin.solo.cal.add')}>
      <Field as="div" label={t('admin.solo.cal.where')}>
        <Segmented
          label={t('admin.solo.cal.where')}
          value={provider}
          onChange={(next) => { setProvider(next as Provider); setTried(null); }}
          options={PROVIDERS.map((value) => ({ value, label: t(`admin.solo.cal.${value}.label`) }))}
        />
      </Field>
      <ol className="hda-solo-steps">
        {steps.map((step) => <li key={step}>{step}</li>)}
      </ol>
      <div className="hda-fields hda-fields--pair">
        <Field label={kind === 'caldav' ? t('admin.solo.cal.caldavUrl') : t('admin.solo.cal.link')}>
          <Input mono value={url} autoComplete="off" spellCheck={false}
            placeholder={t('admin.solo.cal.paste')}
            onChange={(event) => { setUrl(event.target.value); setTried(null); }} />
        </Field>
        {kind === 'caldav' ? (
          <>
            <Field label={t('admin.solo.cal.username')}>
              <Input value={username} autoComplete="off" onChange={(event) => setUsername(event.target.value)} />
            </Field>
            <Field label={t('admin.solo.cal.appPassword')} hint={t('admin.solo.cal.appPasswordHint')}>
              <Input type="password" value={password} autoComplete="off" onChange={(event) => setPassword(event.target.value)} />
            </Field>
          </>
        ) : null}
      </div>
      {tried?.ok ? (
        <>
          {tried.next?.length ? (
            <ul className="hda-solo-preview" aria-label={t('admin.solo.cal.next')}>
              {tried.next.map((event) => <li key={`${event.start}${event.summary}`}>{event.summary} · {event.start.slice(0, 16).replace('T', ' ')}</li>)}
            </ul>
          ) : <Note>{t('admin.solo.cal.empty')}</Note>}
          <div className="hda-fields hda-fields--pair">
            <Field label={t('admin.solo.cal.name')}>
              <Input value={name} maxLength={60} onChange={(event) => setName(event.target.value)} />
            </Field>
            <Field label={t('admin.solo.cal.whose')}>
              <Select value={person} onChange={(event) => setPerson(event.target.value)}>
                <option value="">{t('admin.solo.cal.everyone')}</option>
                <option value={OWN_LANE}>{t('admin.solo.cal.ownLane')}</option>
                {people.map((entry) => <option key={entry.id} value={entry.id}>{entry.name}</option>)}
              </Select>
            </Field>
          </div>
        </>
      ) : null}
      <div className="hda-actions">
        {tried?.ok
          ? <Button variant="primary" onClick={add}>{t('admin.solo.cal.save')}</Button>
          : <Button variant="primary" disabled={!url.trim()} onClick={tryIt}>{t('admin.solo.cal.try')}</Button>}
        <Button variant="quiet" onClick={() => onDone(null)}>{t('admin.solo.cancel')}</Button>
      </div>
      <Note>{t('admin.solo.cal.secret')}</Note>
      <StatusLine status={status} />
    </div>
  );
}

// --- lists ----------------------------------------------------------------------

function ListsSection({ state, onChange }: { state: StandaloneState; onChange: (next: StandaloneState) => void }) {
  const [name, setName] = useState('');
  const [linking, setLinking] = useState(false);
  const { status, run } = useAction();
  return (
    <Section
      id="standalone-lists"
      title={t('admin.solo.lists.title')}
      hint={t('admin.solo.lists.hint')}
      actions={<Button aria-expanded={linking} onClick={() => setLinking((open) => !open)}>{t('admin.solo.tasks.open')}</Button>}
    >
      <ul className="hda-list" aria-label={t('admin.solo.lists.title')}>
        {state.lists.map((list) => (
          <li key={list.id} className="hda-list__row">
            <span>
              <strong>{list.name}</strong>{' '}
              <span className="hda-hint">
                {t('admin.solo.lists.open', { count: list.open })}
                {list.source ? ` · ${t('admin.solo.tasks.keptIn', { service: sourceName(list.source) })}` : ''}
                {list.status?.waiting ? ` · ${t('admin.solo.tasks.waiting', { count: list.status.waiting })}` : ''}
                {list.status?.error ? ` · ${list.status.error}` : ''}
              </span>
            </span>
            <LinkedListActions list={list} onChange={onChange} />
            {list.id !== 'shopping' && list.id !== 'todo' ? (
              <Button size="sm" variant="quiet" onClick={() => run(t('admin.solo.saving'), async () => {
                onChange(await api.removeLocalList(list.id));
                return t('admin.solo.lists.removed', { name: list.name });
              })}>{t('admin.solo.lists.remove')}</Button>
            ) : null}
          </li>
        ))}
      </ul>
      <div className="hda-fields hda-fields--pair">
        <Field label={t('admin.solo.lists.new')}>
          <Input value={name} maxLength={60} placeholder={t('admin.solo.lists.placeholder')} onChange={(event) => setName(event.target.value)} />
        </Field>
      </div>
      <div className="hda-actions">
        <Button disabled={!name.trim()} onClick={() => run(t('admin.solo.saving'), async () => {
          onChange(await api.addLocalList(name.trim(), 'todo'));
          setName('');
          return t('admin.solo.lists.added');
        })}>{t('admin.solo.lists.add')}</Button>
      </div>
      <StatusLine status={status} />
      {linking ? <TaskManagers state={state} onChange={onChange} /> : null}
    </Section>
  );
}
