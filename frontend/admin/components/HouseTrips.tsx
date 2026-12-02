/**
 * The trip countdown's settings (Setup → Look → Trips), part of the house's
 * appearance: which calendars hold the house's travel, how far ahead a trip is
 * counted down to, and a name for any trip whose worked-out one is wrong.
 *
 * The countdown is the trip as a whole — "Vietnam in 4 days", "Las Vegas ·
 * day 2 of 4" — never each flight and hotel, so the list under the settings
 * shows what the server made of the saved calendars: each trip, the name it
 * worked out, and the events it grouped. A rename is kept under the trip's
 * first day and saved with the rest of the appearance.
 */

import { useEffect, useState } from 'react';

import { api } from '../api';
import type { Appearance, TripList } from '../types';
import { EntityPicker } from './EntityPicker';
import { Button, Field, Input, Note, Status } from './ui/ad';
import { Section } from './Shell';
import { formatLocale } from '../../src/core/i18n.js';

export const HORIZON = { min: 7, max: 366, fallback: 120 } as const;

/** A horizon the server will take: a whole number of days within its bounds. */
export function horizonError(value: number | undefined): string | undefined {
  if (value === undefined) return undefined;
  if (!Number.isInteger(value) || value < HORIZON.min || value > HORIZON.max) {
    return `A whole number of days from ${HORIZON.min} to ${HORIZON.max}.`;
  }
  return undefined;
}

/** "Thu, Nov 5" from "2026-11-05", in the admin's own language. */
function dayWords(day: string): string {
  const date = new Date(`${day}T00:00`);
  return Number.isNaN(date.getTime()) ? day : date.toLocaleDateString(formatLocale(), { weekday: 'short', month: 'short', day: 'numeric' });
}

function sameList(a: string[] = [], b: string[] = []): boolean {
  return a.length === b.length && a.every((value, i) => value === b[i]);
}

export function HouseTrips({
  settings,
  saved,
  patch,
}: {
  settings: Appearance;
  /** The settings as the server has them: the trip list is of these. */
  saved: Appearance;
  patch: (change: Partial<Appearance>) => void;
}) {
  const calendars = settings.trip_calendars ?? [];
  const names = settings.trip_names ?? {};
  const savedCalendars = saved.trip_calendars ?? [];
  const [list, setList] = useState<TripList | null>(null);
  const [loading, setLoading] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  // The horizon as typed, so a field being cleared to retype is not snapped back.
  const [horizonText, setHorizonText] = useState(String(settings.trip_horizon_days ?? HORIZON.fallback));
  const horizon = settings.trip_horizon_days;

  // The list follows what the server has saved: re-read after each save.
  const savedKey = JSON.stringify([savedCalendars, saved.trip_horizon_days, saved.trip_names, saved.revision]);
  useEffect(() => {
    if (!savedCalendars.length) {
      setList(null);
      return;
    }
    let cancelled = false;
    setLoading(true);
    api
      .listTrips()
      .then((body) => { if (!cancelled) { setList(body); setFailure(null); } })
      .catch((cause: Error) => { if (!cancelled) setFailure(cause?.message ?? 'Could not read the trips'); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- savedKey is the dependency
  }, [savedKey]);

  const refresh = async () => {
    setLoading(true);
    try {
      setList(await api.refreshTrips());
      setFailure(null);
    } catch (cause) {
      setFailure((cause as Error)?.message ?? 'Could not read the calendars');
    } finally {
      setLoading(false);
    }
  };

  const rename = (key: string, value: string) => {
    const next = { ...names };
    if (value.trim()) next[key] = value;
    else delete next[key];
    patch({ trip_names: next });
  };

  const unsaved = !sameList(calendars, savedCalendars) || horizon !== saved.trip_horizon_days;

  return (
    <Section
      id="trips"
      title="Trips"
      hint="A countdown to the house's next trip on every wall, TV, e-ink display and morning brief: “Vietnam in 4 days”, then “Vietnam · day 3 of 15” while you are away. The trip as a whole — its flights and hotel are grouped into one."
    >
      <Field
        as="div"
        label="Trip calendars (shown as a countdown on every screen)"
        hint="The calendars your travel is on. Events that overlap or sit within a day of each other are one trip. None: no countdown."
      >
        <div className="grid gap-xs">
          {calendars.length ? (
            <div className="hda-chips">
              {calendars.map((id) => (
                <button
                  key={id}
                  type="button"
                  className="hda-chip hda-chip--plain hda-chip--mono group"
                  aria-label={`Stop counting down trips from ${id}`}
                  title="Remove"
                  onClick={() => patch({ trip_calendars: calendars.filter((other) => other !== id) })}
                >
                  {id}
                  <span aria-hidden="true" className="ms-0.5 text-ink-2 group-hover:text-alert">×</span>
                </button>
              ))}
            </div>
          ) : null}
          <EntityPicker
            label="Add a trip calendar"
            domains={['calendar']}
            value={null}
            allowClear={false}
            onChange={(id) => {
              if (id && !calendars.includes(id)) patch({ trip_calendars: [...calendars, id] });
            }}
          />
        </div>
      </Field>

      <Field
        label="Count down from"
        hint={`How many days before a trip it appears on the screens (${HORIZON.min}–${HORIZON.max}). A trip under way is always shown.`}
        error={horizonError(horizon)}
      >
        <span className="flex items-center gap-xs">
          <Input
            type="number"
            inputMode="numeric"
            min={HORIZON.min}
            max={HORIZON.max}
            className="w-24 flex-none"
            value={horizonText}
            aria-invalid={Boolean(horizonError(horizon)) || undefined}
            onChange={(event) => {
              setHorizonText(event.target.value);
              patch({ trip_horizon_days: event.target.value === '' ? Number.NaN : Number(event.target.value) });
            }}
          />
          <span className="text-ink-2">days ahead</span>
        </span>
      </Field>

      {savedCalendars.length > 0 || calendars.length > 0 ? (
        <div className="grid gap-xs">
          <div className="hda-row gap-sm">
            <span className="hda-cap">Upcoming trips</span>
            {savedCalendars.length > 0 && (
              <Button size="sm" variant="quiet" state={loading ? 'loading' : 'idle'} disabled={loading} onClick={() => void refresh()}>
                Read the calendars again
              </Button>
            )}
          </div>
          {unsaved && <Note>Save to look for trips in the calendars and horizon you chose.</Note>}
          {failure && <Status status={{ tone: 'error', message: failure }} />}
          {list?.error && (
            <Note tone="alert">The calendars could not be read just now ({list.error}); this is the last list that was.</Note>
          )}
          {list && !unsaved && (
            list.trips.length ? (
              <div className="hda-rows" role="list" aria-label="Upcoming trips">
                {list.trips.map((trip) => (
                  <div className="hda-rowitem" role="listitem" key={trip.key}>
                    <span className="min-w-0">
                      <span className="hda-rowitem__title" dir="auto">{names[trip.key]?.trim() || trip.computed}</span>
                      <span className="hda-rowitem__meta">
                        {dayWords(trip.first_day)}
                        {trip.days > 1 ? ` – ${dayWords(trip.last_day)} · ${trip.days} days` : ''}
                        {' · '}
                        {trip.events.join(' · ')}
                      </span>
                    </span>
                    <span className="hda-rowitem__actions">
                      <Input
                        size="sm"
                        className="w-48"
                        value={names[trip.key] ?? ''}
                        placeholder={trip.computed}
                        aria-label={`Name for the trip from ${trip.first_day}`}
                        onChange={(event) => rename(trip.key, event.target.value)}
                      />
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <p className="hda-empty" data-nothing-to-do="">No trips in the next {saved.trip_horizon_days ?? HORIZON.fallback} days.</p>
            )
          )}
          {list?.countdown && !unsaved && (
            <p className="hda-field__hint">On the screens now: <strong>{list.countdown}</strong></p>
          )}
        </div>
      ) : null}
    </Section>
  );
}
