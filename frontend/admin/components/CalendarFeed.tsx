/**
 * The calendar feed (#146, backend core/calendar_feed.py): the house's
 * calendar as a private link a phone's calendar app subscribes to, for the
 * whole household or one person. Off until it is turned on here.
 *
 * A link is a secret and the server keeps only its digest, so it is shown
 * once, when it is made or reset, with a button to copy it. A reset stops the
 * old link at once. A server without the feed (an older one, the demo) shows
 * nothing here.
 */

import { useEffect, useState } from 'react';

import { api } from '../api';
import type { ApiError, CalendarFeedStatus, PersonInfo } from '../api';
import { useServerOrigin } from '../lib/serverOrigin';
import { copyText } from '../lib/utils';
import { HelpLink } from './help/HelpSheet';
import { Section } from './Shell';
import { Button, Check, FieldGroup, Note, Status, Switch } from './ui/ad';
import { isolate } from '../../src/core/format.js';
import { t } from '../../src/core/i18n.js';

type Said = { tone: 'ok' | 'error'; message: string } | null;
/** The link just made: whose (`null` is the household's) and its address. */
type Shown = { person: string | null; url: string };

export function CalendarFeed() {
  const origin = useServerOrigin();
  const [feed, setFeed] = useState<CalendarFeedStatus | null>(null);
  const [people, setPeople] = useState<PersonInfo[]>([]);
  const [shown, setShown] = useState<Shown | null>(null);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState<Said>(null);

  useEffect(() => {
    let live = true;
    // Through a promise: an admin whose server has no feed keeps the page as it was.
    Promise.resolve().then(() => api.calendarFeed())
      .then((answer) => { if (live && answer) setFeed(answer); })
      .catch(() => undefined);
    Promise.resolve().then(() => api.listPeople())
      .then((answer) => { if (live) setPeople(answer?.people ?? []); })
      .catch(() => undefined);
    return () => { live = false; };
  }, []);

  if (!feed) return null;

  async function run(work: () => Promise<void>) {
    setBusy(true);
    try {
      await work();
    } catch (error) {
      setSaid({ tone: 'error', message: (error as ApiError).message });
    } finally {
      setBusy(false);
    }
  }

  const flip = (enabled: boolean) => run(async () => {
    setFeed(await api.setCalendarFeed(enabled));
    if (!enabled) setShown(null);
    setSaid({ tone: 'ok', message: t(enabled ? 'admin.feed.said.on' : 'admin.feed.said.off') });
  });

  const make = (person: string | null, had: boolean) => run(async () => {
    if (had && !window.confirm(t('admin.feed.reset.confirm'))) return;
    const { path, ...next } = await api.newCalendarFeedLink(person);
    setFeed(next);
    setShown({ person, url: `${origin}${path}` });
    setSaid(null);
  });

  const remove = (person: string | null) => run(async () => {
    if (!window.confirm(t('admin.feed.remove.confirm'))) return;
    setFeed(await api.removeCalendarFeedLink(person));
    if (shown?.person === person) setShown(null);
    setSaid({ tone: 'ok', message: t('admin.feed.said.removed') });
  });

  // The household link's calendars (#174): the admin's choice, else what the screens show.
  const choices = feed.choices ?? [];
  const chosen = feed.calendars ?? null;
  const shared = new Set(chosen ?? feed.default_calendars ?? []);

  const share = (calendar: string, on: boolean) => run(async () => {
    const next = choices.map((choice) => choice.id)
      .filter((id) => (id === calendar ? on : shared.has(id)));
    setFeed(await api.setCalendarFeedCalendars(next));
    setSaid({ tone: 'ok', message: t('admin.feed.said.calendars', { count: next.length }) });
  });

  const followScreens = () => run(async () => {
    setFeed(await api.setCalendarFeedCalendars(null));
    setSaid({ tone: 'ok', message: t('admin.feed.said.calendars.reset') });
  });

  const copy = async () => {
    const ok = shown ? await copyText(shown.url) : false;
    setSaid(ok ? { tone: 'ok', message: t('admin.feed.said.copied') } : { tone: 'error', message: t('admin.feed.said.nocopy') });
  };

  const rows: Array<{ id: string | null; name: string; has: boolean }> = [
    { id: null, name: t('admin.feed.house'), has: feed.house },
    ...people.map((person) => ({ id: person.id, name: person.name, has: feed.people.includes(person.id) })),
  ];

  return (
    <Section
      id="calendar-feed"
      title={t('admin.feed.title')}
      hint={<>{t('admin.feed.hint')} <HelpLink article="calendar-feed">{t('admin.feed.help')}</HelpLink></>}
      actions={<Switch checked={feed.enabled} disabled={busy} label={t('admin.feed.switch')} onChange={(next) => void flip(next)} />}
    >
      {feed.enabled ? (
        <div className="grid gap-sm">
          <div className="hda-rows" role="list" aria-label={t('admin.feed.links')}>
            {rows.map((row) => (
              <div className="hda-rowitem" role="listitem" key={row.id ?? 'house'} aria-label={row.name}>
                <span className="min-w-0">
                  <span className="hda-rowitem__title" dir="auto">{row.name}</span>
                  <span className="hda-rowitem__meta">
                    {row.id === null ? t('admin.feed.house.what') : t('admin.feed.person.what')}
                    {' · '}
                    {row.has ? t('admin.feed.has') : t('admin.feed.none')}
                  </span>
                </span>
                <span className="hda-rowitem__actions">
                  <Button size="sm" variant={row.has ? 'quiet' : undefined} disabled={busy} onClick={() => void make(row.id, row.has)}>
                    {row.has ? t('admin.feed.reset') : t('admin.feed.make')}
                  </Button>
                  {row.has && (
                    <Button size="sm" variant="quiet" disabled={busy} onClick={() => void remove(row.id)}>
                      {t('admin.feed.remove')}
                    </Button>
                  )}
                </span>
              </div>
            ))}
          </div>
          {choices.length > 0 && (
            <FieldGroup
              legend={t('admin.feed.calendars.title')}
              hint={t(chosen === null ? 'admin.feed.calendars.hint.default' : 'admin.feed.calendars.hint.chosen')}
            >
              <div className="grid gap-xs">
                {choices.map((choice) => (
                  <Check
                    key={choice.id}
                    checked={shared.has(choice.id)}
                    disabled={busy}
                    onChange={(event) => void share(choice.id, event.target.checked)}
                    label={(
                      <span dir="auto">
                        {choice.gone
                          ? t('admin.feed.calendars.gone', { calendar: isolate(choice.name) })
                          : choice.owner
                          ? t('admin.feed.calendars.own', { calendar: isolate(choice.name), name: isolate(choice.owner) })
                          : choice.name}
                      </span>
                    )}
                  />
                ))}
              </div>
              {choices.some((choice) => choice.gone && shared.has(choice.id)) && (
                <Note tone="alert">{t('admin.feed.calendars.gone.note')}</Note>
              )}
              {chosen !== null && (
                <div className="hda-row">
                  <Button size="sm" variant="quiet" disabled={busy} onClick={() => void followScreens()}>
                    {t('admin.feed.calendars.reset')}
                  </Button>
                </div>
              )}
            </FieldGroup>
          )}
          {shown && (
            <div className="hda-surface grid gap-sm" role="region" aria-label={t('admin.feed.link.label')}>
              <p className="m-0 max-w-(--measure) text-sm text-ink-2">
                {t('admin.feed.link.once', { name: isolate(rows.find((row) => row.id === shown.person)?.name ?? '') })}
              </p>
              <code className="block rounded-(--radius-chip) bg-paper-3 px-md py-sm font-mono text-sm leading-normal text-ink select-all [overflow-wrap:anywhere]" data-testid="calendar-feed-link">{shown.url}</code>
              <div className="hda-row">
                <Button size="sm" onClick={() => void copy()}>{t('admin.feed.copy')}</Button>
                <Button size="sm" variant="quiet" onClick={() => setShown(null)}>{t('admin.feed.done')}</Button>
              </div>
            </div>
          )}
        </div>
      ) : (
        <Note>{t('admin.feed.off')}</Note>
      )}
      <Status status={said} />
    </Section>
  );
}
