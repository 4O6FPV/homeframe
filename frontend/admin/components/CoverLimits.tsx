/**
 * How far the blinds are allowed to go.
 *
 * The Big Main Window sits at 83% and calls itself open. Driving it to 100 is
 * not more open, it is wrong — and "open all" did exactly that, because
 * `cover.open_cover` takes no argument and means *fully*.
 *
 * One default and a list of covers that disagree, because most houses have one
 * answer for every blind and one blind with its own opinion. The panel then maps
 * the visible 0-100 onto whatever range a cover has, so a card reading 100% is a
 * blind at its own maximum rather than at somebody else's.
 *
 * Edits are a draft until "Save limits": a limit is typed as two numbers, and
 * saving every keystroke meant a half-typed "8" reached the panels as an 8%
 * ceiling for the half-second before the "3" landed.
 */

import { useEffect, useState } from 'react';

import { api, ApiError, type CoverLimits as Limits, type PositionRange } from '../api';
import { Button, Input, Status, Table } from './ui/ad';
import { Section } from './Shell';
import { EntityPicker } from './EntityPicker';
import { isolate } from '../../src/core/format.js';

type Feedback = { tone: 'ok' | 'error'; message: string } | null;

/** One row: the two bounds as inputs, the span drawn so a typo is visible before it is saved. */
function RangeCells({
  value,
  onChange,
  label,
}: {
  value: PositionRange;
  onChange: (next: PositionRange) => void;
  label: string;
}) {
  const invalid = value.min >= value.max;
  const clamp = (raw: string) => Math.min(100, Math.max(0, Number(raw) || 0));
  return (
    <>
      <td className="hda-num">
        <Input
          className="hda-input--sm w-22 text-end tabular-nums"
          type="number"
          inputMode="numeric"
          min={0}
          max={100}
          aria-label={`${isolate(label)} — closed at`}
          aria-invalid={invalid || undefined}
          value={value.min}
          onChange={(event) => onChange({ ...value, min: clamp(event.target.value) })}
        />
      </td>
      <td className="hda-num">
        <Input
          className="hda-input--sm w-22 text-end tabular-nums"
          type="number"
          inputMode="numeric"
          min={0}
          max={100}
          aria-label={`${isolate(label)} — open at`}
          aria-invalid={invalid || undefined}
          value={value.max}
          onChange={(event) => onChange({ ...value, max: clamp(event.target.value) })}
        />
      </td>
      <td>
        {/* The range drawn as the span it is, so a typo shows before it is saved. */}
        <div className="relative h-2 min-w-30 rounded-[4px] bg-paper-3" aria-hidden="true">
          <i className={`absolute inset-y-0 rounded-[4px] ${invalid ? 'bg-alert' : 'bg-accent'}`} style={{ insetInlineStart: `${Math.min(value.min, value.max)}%`, insetInlineEnd: `${100 - Math.max(value.min, value.max)}%` }} />
        </div>
      </td>
    </>
  );
}

function sameLimits(a: Limits, b: Limits): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

export function CoverLimits() {
  const [saved, setSaved] = useState<Limits | null>(null);
  const [draft, setDraft] = useState<Limits | null>(null);
  const [status, setStatus] = useState<Feedback>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    api
      .coverLimits()
      .then((body) => {
        setSaved(body);
        setDraft(body);
      })
      .catch((error) => setStatus({ tone: 'error', message: (error as ApiError).message }));
  }, []);

  const save = async () => {
    if (!draft) return;
    setSaving(true);
    try {
      const next = await api.saveCoverLimits(draft);
      setSaved(next);
      setDraft(next);
      setStatus({ tone: 'ok', message: 'Saved' });
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    } finally {
      setSaving(false);
    }
  };

  const dirty = draft !== null && saved !== null && !sameLimits(draft, saved);
  const invalid = draft !== null && (
    draft.default.min >= draft.default.max
    || Object.values(draft.per_entity).some((range) => range.min >= range.max)
  );

  const overrides = draft ? Object.entries(draft.per_entity) : [];

  return (
    <Section
      id="travel-limits"
      title="Travel limits"
      hint="How far each blind may open and close. Screens never move a blind past these limits, not even for “Open all”."
      actions={
        <Button
          variant="primary"
          state={saving ? 'loading' : 'idle'}
          disabled={!dirty || invalid || saving}
          onClick={() => void save()}
        >
          {saving ? 'Saving…' : 'Save limits'}
        </Button>
      }
    >
      {draft === null && !status && <p className="hda-empty">Loading…</p>}

      {draft !== null && (
        <Table className="min-[641px]:[&_td:nth-child(4)]:w-[32%]">
          <thead>
            <tr>
              <th scope="col">Cover</th>
              <th scope="col" className="hda-num">Closed at</th>
              <th scope="col" className="hda-num">Open at</th>
              <th scope="col">Range</th>
              <th scope="col"><span className="hda-sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>
                <span className="hda-table__name">Every blind</span>
                <span className="hda-table__meta">The default, unless a cover below says otherwise</span>
              </td>
              <RangeCells
                label="Every blind"
                value={draft.default}
                onChange={(next) => setDraft({ ...draft, default: next })}
              />
              <td />
            </tr>
            {overrides.map(([entityId, range]) => (
              <tr key={entityId}>
                <td><code className="hda-id">{entityId}</code></td>
                <RangeCells
                  label={entityId}
                  value={range}
                  onChange={(next) =>
                    setDraft({ ...draft, per_entity: { ...draft.per_entity, [entityId]: next } })
                  }
                />
                <td>
                  <div className="hda-table__actions">
                    <Button
                      size="tiny"
                      variant="quiet"
                      onClick={() => {
                        const { [entityId]: _dropped, ...rest } = draft.per_entity;
                        setDraft({ ...draft, per_entity: rest });
                      }}
                    >
                      Use the default
                    </Button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </Table>
      )}

      {draft !== null && (
        <div className="hda-fields hda-fields--pair">
          <EntityPicker
            label="Give one blind its own limit"
            value={null}
            domains={['cover']}
            onChange={(entityId) => {
              if (!entityId || draft.per_entity[entityId]) return;
              setDraft({
                ...draft,
                per_entity: { ...draft.per_entity, [entityId]: { ...draft.default } },
              });
            }}
          />
        </div>
      )}

      {invalid && (
        <p className="hda-field__error" role="alert">A closed position has to be below its open position.</p>
      )}
      <Status status={status} />
    </Section>
  );
}
