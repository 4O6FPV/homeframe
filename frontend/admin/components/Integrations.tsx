/**
 * Settings → **Integrations** (#132, docs/INTEGRATIONS.md): every service
 * Homeframe connects to on one page. For each: working or not and since
 * when, the problem in plain words with a link to where it is fixed, the
 * version it reports and whether that is one Homeframe is tested with, what
 * it powers in this house, and a Test that asks it now.
 *
 * The server keeps the state (backend api/integrations.py); nothing here
 * polls. Problems come first, then what works, then what is not set up.
 */

import { useEffect, useState } from 'react';

import { api } from '../api';
import type { ApiError, DeliveryPerson, Integration, IntegrationsView } from '../api';
import { t } from '../../src/core/i18n.js';
import { compatWords, grouped, personProblem, powerWords, problemSentence, when } from '../lib/integrations';
import { formatRelative } from '../../src/core/format.js';
import { useAction } from './action';
import { HelpLink } from './help/HelpSheet';
import { Section } from './Shell';
import { Button, Chip, Status, StatusWord } from './ui/ad';

// A link sized as a small button: a touch target, not a word (the admin crawl's small-target).
const HOW = 'hda-btn hda-btn--sm hda-btn--quiet';

type Group = 'attention' | 'working' | 'unset';

const TONE = { ok: 'ok', problem: 'alert', unknown: 'idle', off: 'idle' } as const;

export function Integrations() {
  const [view, setView] = useState<IntegrationsView | null>(null);
  // Which group each row was in when the page opened: a row whose Test fixed
  // it stays where it is (with its answer) instead of jumping to another list.
  const [placed, setPlaced] = useState<Record<string, Group>>({});
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.resolve().then(() => api.integrations()).then((body) => {
      const groups = grouped(body.integrations);
      setPlaced(Object.fromEntries(
        (['attention', 'working', 'unset'] as const).flatMap((name) => groups[name].map((item) => [item.id, name])),
      ));
      setView(body);
      setError(null);
    }).catch((cause: ApiError) => setError(cause.message));
  }, []);

  if (error) {
    return (
      <Section id="integrations" title={t('admin.integrations.title')}>
        <Status status={{ tone: 'error', message: t('admin.integrations.loadFailed', { error }) }} />
      </Section>
    );
  }
  if (!view) return null;

  const tested = (next: Integration) => setView({
    ...view,
    integrations: view.integrations.map((item) => (item.id === next.id ? next : item)),
  });
  const now = grouped(view.integrations);
  const all = [...now.attention, ...now.working, ...now.unset];
  const naturally = (item: Integration): Group =>
    now.attention.includes(item) ? 'attention' : now.working.includes(item) ? 'working' : 'unset';
  const inGroup = (name: Group) => all.filter((item) => (placed[item.id] ?? naturally(item)) === name);
  const attention = inGroup('attention');
  const working = inGroup('working');
  const unset = inGroup('unset');

  return (
    <>
      <Section id="integrations" title={t('admin.integrations.title')} hint={t('admin.integrations.hint')}>
        {attention.length ? (
          <IntegrationList label={t('admin.integrations.group.attention')} items={attention} onTested={tested} />
        ) : null}
        {working.length ? (
          <IntegrationList label={t('admin.integrations.group.working')} items={working} onTested={tested} />
        ) : null}
      </Section>
      {unset.length ? (
        <Section id="integrations-unset" title={t('admin.integrations.group.unset')} hint={t('admin.integrations.group.unsetHint')}>
          <ul className="m-0 flex list-none flex-col p-0" data-integrations="unset">
            {unset.map((item) => (
              <li key={item.id} className="flex min-h-12 items-center gap-3 border-b border-rule py-2 last:border-b-0">
                <span className="min-w-0 grow font-semibold">{item.name}</span>
                <a className="hda-btn hda-btn--sm" href={item.fix}>{t('admin.integrations.setUp')}</a>
                {item.help ? <HelpLink article={item.help} className={HOW}>{t('admin.integrations.how')}</HelpLink> : null}
              </li>
            ))}
          </ul>
        </Section>
      ) : null}
    </>
  );
}

function IntegrationList({ label, items, onTested }: {
  label: string; items: Integration[]; onTested: (next: Integration) => void;
}) {
  return (
    <div className="flex flex-col gap-1">
      <h3 className="m-0 text-sm font-semibold text-ink-2">{label}</h3>
      <ul className="m-0 flex list-none flex-col p-0">
        {items.map((item) => <IntegrationRow key={item.id} item={item} onTested={onTested} />)}
      </ul>
    </div>
  );
}

export function IntegrationRow({ item, onTested }: { item: Integration; onTested: (next: Integration) => void }) {
  const { status, run, busy } = useAction();
  const test = () => {
    void run(t('admin.integrations.testing', { name: item.name }), async () => {
      const { integration } = await api.testIntegration(item.id);
      onTested(integration);
      if (integration.state === 'problem') throw new Error(t('admin.integrations.tested.problem', { name: item.name }));
      return integration.state === 'ok'
        ? t('admin.integrations.tested.ok', { name: item.name })
        : t('admin.integrations.tested.unknown', { name: item.name });
    });
  };
  const broken = item.state === 'problem';
  const verdict = compatWords(item);
  const sinceWords = item.since && (item.state === 'ok' || broken)
    ? t(`admin.integrations.since.${item.state}`, { when: when(item.since) })
    : null;
  return (
    <li className="flex flex-col gap-1 border-b border-rule py-3 last:border-b-0" data-integration={item.id}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <strong className="text-base">{item.provider && item.id === 'weather' ? `${item.name} · ${item.provider}` : item.name}</strong>
        <StatusWord tone={TONE[item.state]}>{t(`admin.integrations.state.${item.state}`)}</StatusWord>
        {sinceWords ? <span className="text-sm text-ink-2">{sinceWords}</span> : null}
      </div>
      {broken ? (
        <p className="m-0 text-sm" role="status">
          {problemSentence(item)}
          {item.id !== 'ntfy' && item.total > 1 && item.failing ? ` (${t('admin.integrations.failing', { failing: item.failing, total: item.total })})` : ''}
        </p>
      ) : null}
      {broken && item.id === 'ntfy' && item.failing ? (
        // Whose: one wrong token is not hidden behind someone else's success (#239).
        <p className="m-0 text-sm font-semibold" data-delivery-failing>
          {t('admin.integrations.person.failing', { count: item.failing })}
        </p>
      ) : null}
      {item.state === 'unknown' ? (
        <p className="m-0 text-sm text-ink-2">
          {t(item.id === 'ntfy' ? 'admin.integrations.unknownHintNtfy' : 'admin.integrations.unknownHint')}
        </p>
      ) : null}
      {item.delivery && (item.delivery.last_ok || item.delivery.last_failed) ? (
        <p className="m-0 flex flex-wrap gap-x-3 text-sm text-ink-2" data-delivery>
          {item.delivery.last_ok ? <span>{t('admin.integrations.delivery.ok', { ago: formatRelative(item.delivery.last_ok * 1000) })}</span> : null}
          {item.delivery.last_failed ? <span>{t('admin.integrations.delivery.failed', { ago: formatRelative(item.delivery.last_failed * 1000) })}</span> : null}
        </p>
      ) : null}
      {item.delivery?.people?.length ? <DeliveryPeople people={item.delivery.people} /> : null}
      <p className="m-0 flex flex-wrap items-center gap-2 text-sm text-ink-2">
        {item.version ? <span>{t('admin.integrations.version', { version: item.version })}</span>
          // Only for a service that reports one (the tested table names it): a calendar has none.
          : item.live && (item.compat.newest || item.compat.oldest)
            ? <span>{t('admin.integrations.versionNone')}</span> : null}
        {verdict ? (
          <Chip tone={item.compat.status === 'tested' ? 'ok' : item.compat.status === 'breaks' ? 'alert' : 'warn'}>
            {verdict}
          </Chip>
        ) : null}
        {item.checked_at ? <span>{t('admin.integrations.checked', { ago: formatRelative(item.checked_at * 1000) })}</span> : null}
      </p>
      {item.powers.length ? (
        <p className="m-0 text-sm">
          <span className="text-ink-2">{t('admin.integrations.powers.label')}: </span>
          {item.powers.map(powerWords).join(' · ')}
        </p>
      ) : null}
      <div className="flex flex-wrap items-center gap-2 pt-1">
        <Button size="sm" onClick={test} disabled={busy} aria-label={t('admin.integrations.testLabel', { name: item.name })}>
          {t('admin.integrations.test')}
        </Button>
        <a className={`hda-btn hda-btn--sm${broken ? ' hda-btn--primary' : ''}`} href={item.fix}>
          {broken ? t('admin.integrations.fix') : t('admin.integrations.settings')}
        </a>
        {item.help ? <HelpLink article={item.help} className={HOW}>{t('admin.integrations.how')}</HelpLink> : null}
        {status ? <Status status={status} className="hda-grow" /> : null}
      </div>
    </li>
  );
}

/** ntfy, person by person (#239): whose notifications are getting through.
 *  A name and a plain-words state; never a topic or a token. */
function DeliveryPeople({ people }: { people: DeliveryPerson[] }) {
  return (
    <div className="flex flex-col gap-1 pt-1" data-delivery-people>
      <h4 className="m-0 text-sm font-semibold text-ink-2">{t('admin.integrations.person.title')}</h4>
      <ul className="m-0 flex list-none flex-col gap-1 p-0">
        {people.map((person) => (
          <li key={person.id} className="flex flex-wrap items-center gap-x-2 text-sm" data-delivery-person={person.state}>
            <span className="font-semibold">{person.name}</span>
            <StatusWord tone={TONE[person.state]}>{t(`admin.integrations.person.state.${person.state}`)}</StatusWord>
            <span className="text-ink-2">{personWords(person)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Their state in words, with the last delivery and the last failure and why
 *  (#239): "Last delivered 2 hours ago. Last failed 3 days ago: the ntfy
 *  server rejected their token." */
function personWords(person: DeliveryPerson): string {
  const delivered = person.last_ok
    ? t('admin.integrations.delivery.ok', { ago: formatRelative(person.last_ok * 1000) })
    : '';
  if (person.state === 'problem') {
    const since = person.since ?? person.last_failed;
    return sentences([
      since ? t('admin.integrations.since.problem', { when: when(since) }) : '',
      personProblem(person),
      delivered,
    ]);
  }
  if (person.state === 'ok' && person.last_ok) {
    const failed = person.last_failed && person.last_problem
      ? t('admin.integrations.person.lastFailed', {
        ago: formatRelative(person.last_failed * 1000), why: personProblem(person, true),
      })
      : '';
    return sentences([delivered, failed]);
  }
  return t('admin.integrations.person.none');
}

/** Short sentences in a row, each ending in one full stop. */
function sentences(parts: string[]): string {
  return parts.filter(Boolean).map((part) => (/[.!?]$/.test(part) ? part : `${part}.`)).join(' ');
}
