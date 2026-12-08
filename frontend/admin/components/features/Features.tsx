/**
 * Features (ADMIN-UX-PLAN §16.2): everything Homeframe can do, opt in.
 *
 * The core is always on. Recommended and optional features are off until
 * somebody turns them on, and each says what it needs: every dependency with
 * its state, one plain sentence and its help article. Turning one off takes
 * it out of the admin's nav and the screens; turning it back on restores it.
 * The data is the registry (backend/homeframe/features/registry.yaml), read
 * through /api/features; this page holds no list of its own.
 */

import { useEffect, useMemo, useRef, useState } from 'react';

import { api, ApiError } from '../../api';
import type { FeatureInfo, Tier } from '../../api/features';
import { HelpLink } from '../help/HelpSheet';
import { Section } from '../Shell';
import { ChipButton, Empty, Input, Status, Switch } from '../ui/ad';
import { BetaBadge, BetaNote } from './BetaBadge';
import { inSentence, NeedLine } from './DependencyBadge';
import { TurnOn } from './TurnOn';
import { hiddenStandalone, isStandalone, refreshFeatures, useFeatures } from './useFeatures';
import { t } from '../../../src/core/i18n.js';

type Filter = 'all' | 'on' | 'off';
type Feedback = { tone: 'ok' | 'error' | 'busy'; message: string } | null;

const TIER_TITLE: Record<Tier, { title: string; hint: string }> = {
  core: { title: 'Always on', hint: 'What every Homeframe does. Nothing to turn on.' },
  recommended: { title: 'Recommended', hint: 'Most homes want these. Each needs only what most homes have.' },
  optional: { title: 'Optional', hint: 'Turn on what fits your home. Each says what it needs first.' },
};

/** Three answers, none of them amber for an optional extra the house does not
 * use: it works, it needs something first, or something it needs is broken. */
const STATE_WORD: Record<FeatureInfo['state'], { word: string; tone: string }> = {
  ready: { word: 'Working', tone: 'ok' },
  unavailable: { word: 'Needs something', tone: 'idle' },
  problem: { word: 'Problem', tone: 'alert' },
};
const READY_OFF = { word: 'Ready', tone: 'ok' };
/** Off and not set up: the house chose not to use it, so nothing to fix. */
const offWord = () => ({ word: t('admin.features.off'), tone: 'idle' });

function FeatureRow({ feature, onStatus, focused, standalone = false }: {
  feature: FeatureInfo; onStatus: (status: Feedback) => void; focused: boolean;
  /** A house without Home Assistant: a feature that works with less says what is left. */
  standalone?: boolean;
}) {
  const [open, setOpen] = useState(focused);
  const panelId = `feature-${feature.id}-needs`;
  const rowRef = useRef<HTMLLIElement | null>(null);
  useEffect(() => {
    if (!focused) return;
    rowRef.current?.scrollIntoView?.({ block: 'center' });
    // The needs button (its panel is what a link opens), not the Beta badge before it.
    const row = rowRef.current;
    (row?.querySelector<HTMLElement>(`[aria-controls="${panelId}"]`)
      ?? row?.querySelector<HTMLElement>('button:not(.hda-beta)'))?.focus();
  }, [focused, panelId]);
  const [busy, setBusy] = useState(false);
  const [betaOpen, setBetaOpen] = useState(false);
  /** Turned on with something still missing: its walk-through is open. */
  const [walking, setWalking] = useState(false);
  const required = feature.needs.filter((need) => need.required);
  const wanted = feature.needs.filter((need) => !need.required);
  const unmet = required.find((need) => !need.satisfied);
  const state = feature.enabled
    ? (STATE_WORD[feature.state] ?? STATE_WORD.unavailable)
    : feature.state === 'ready' ? READY_OFF : offWord();

  async function flip(next: boolean) {
    setBusy(true);
    onStatus({ tone: 'busy', message: next ? `Turning on ${feature.name}…` : `Turning off ${feature.name}…` });
    try {
      await api.switchFeature(feature.id, next);
      await refreshFeatures();
      if (next && unmet) { setWalking(true); setOpen(false); }
      if (!next) setWalking(false);
      onStatus({
        tone: 'ok',
        message: !next
          ? `${feature.name} is off. Screens and this admin no longer show it.`
          : unmet
            ? `${feature.name} is on. Set up ${inSentence(unmet.dependency)} below so it can work.`
            : `${feature.name} is on.`,
      });
    } catch (error) {
      onStatus({ tone: 'error', message: (error as ApiError).message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <li ref={rowRef} className="hda-feature" aria-label={feature.name}>
      <div className="hda-feature__row">
        <div className="hda-feature__lead">
          <span className="hda-feature__title">
            <span className="hda-feature__name">{feature.name}</span>
            <BetaBadge feature={feature} open={betaOpen} onToggle={() => setBetaOpen((current) => !current)} />
          </span>
          <span className="hda-feature__summary">{feature.summary}</span>
          {standalone && feature.standalone === 'limited' && feature.standalone_note ? (
            <span className="hda-feature__summary hda-feature__limited">
              {t('admin.solo.feature.limited', { note: feature.standalone_note })}
            </span>
          ) : null}
          <BetaNote feature={feature} open={betaOpen} />
        </div>
        {feature.tier !== 'core' || feature.state !== 'ready' ? (
          <span className={`hda-depstate hda-depstate--${state.tone}`}>{state.word}</span>
        ) : null}
        {feature.needs.length > 0 ? (
          <button
            type="button"
            className="hda-btn hda-btn--quiet hda-btn--sm"
            aria-expanded={open}
            aria-controls={panelId}
            onClick={() => setOpen((current) => !current)}
          >
            {open ? 'Hide what it needs' : 'What it needs'}
          </button>
        ) : <span />}
        {feature.tier === 'core' ? (
          <span className="hda-feature__always">Always on</span>
        ) : (
          <Switch
            checked={feature.enabled}
            disabled={busy}
            label={`${feature.name}: ${feature.enabled ? 'on' : 'off'}`}
            onChange={(next) => void flip(next)}
          />
        )}
      </div>
      {walking ? <TurnOn feature={feature} onClose={() => setWalking(false)} /> : null}
      {open ? (
        <div className="hda-feature__needs" id={panelId}>
          {required.length > 0 ? (
            <>
              <h3>What you need</h3>
              <ul>{required.map((need) => <NeedLine key={need.ids.join('|')} need={need} />)}</ul>
            </>
          ) : null}
          {wanted.length > 0 ? (
            <>
              <h3>Could also use</h3>
              <ul>{wanted.map((need) => <NeedLine key={need.ids.join('|')} need={need} />)}</ul>
            </>
          ) : null}
          <p className="hda-feature__where">
            {feature.where ? <>{t('admin.features.setUpIn', { where: feature.where })}{' '}</> : null}
            {feature.help ? <HelpLink article={feature.help}>{t('admin.features.about', { name: feature.name })}</HelpLink> : null}
          </p>
        </div>
      ) : null}
    </li>
  );
}

/** `focus`: a feature's id from its link (`#/features/<id>`, as Home writes it). */
export function Features({ focus }: { focus?: string } = {}) {
  const catalog = useFeatures();
  const [filter, setFilter] = useState<Filter>('all');
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState<Feedback>(null);

  const shown = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return (catalog?.features ?? []).filter((feature) => (
      !hiddenStandalone(catalog, feature)
      && (filter === 'all' || (filter === 'on') === feature.enabled)
      && (!needle || `${feature.name} ${feature.summary}`.toLowerCase().includes(needle))
    ));
  }, [catalog, filter, query]);

  const counts = useMemo(() => {
    const optional = (catalog?.features ?? []).filter((f) => f.tier !== 'core' && !hiddenStandalone(catalog, f));
    return { on: optional.filter((f) => f.enabled).length, total: optional.length };
  }, [catalog]);

  return (
    <>
      {/* The page head names the page; the tools need no heading of their own. */}
      <div className="hda-feature__tools-wrap">
        {catalog === null ? <Empty nothingToDo>Loading…</Empty> : (
          <>
            <div className="hda-feature__tools">
              <div className="hda-chips" role="group" aria-label="Show">
                {(['all', 'on', 'off'] as Filter[]).map((value) => (
                  <ChipButton key={value} pressed={filter === value} tone={filter === value ? 'accent' : 'idle'} onClick={() => setFilter(value)}>
                    {value === 'all' ? 'All' : value === 'on' ? `On (${counts.on})` : `Off (${counts.total - counts.on})`}
                  </ChipButton>
                ))}
              </div>
              <Input
                type="search"
                className="hda-feature__search"
                value={query}
                aria-label="Find a feature"
                placeholder="Find a feature"
                onChange={(event) => setQuery(event.target.value)}
              />
            </div>
            <Status status={status} />
            {shown.length === 0 ? (
              <Empty nothingToDo>No feature matches. Try another word, or show all.</Empty>
            ) : null}
          </>
        )}
      </div>
      {catalog !== null && (['recommended', 'optional', 'core'] as Tier[]).map((tier) => {
        const list = shown.filter((feature) => feature.tier === tier);
        if (!list.length) return null;
        return (
          <Section key={tier} id={`features-${tier}`} title={TIER_TITLE[tier].title} hint={TIER_TITLE[tier].hint}>
            <ul className="hda-features">
              {list.map((feature) => <FeatureRow key={feature.id} feature={feature} onStatus={setStatus} focused={feature.id === focus} standalone={isStandalone(catalog)} />)}
            </ul>
          </Section>
        );
      })}
    </>
  );
}
