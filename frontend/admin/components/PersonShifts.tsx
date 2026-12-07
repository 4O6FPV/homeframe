/**
 * A person's shift rotation (#129, backend models/shift_rotation.py): a repeating
 * work pattern ("4 on, 4 off", "2 days, 2 nights, 4 off") the family calendar
 * shows as a light band in their column and a line under each day.
 *
 * The pattern and the day its first part started: the screens count whole
 * days from there, so nothing has to be typed into a calendar for each shift.
 */

import { useState } from 'react';

import { api } from '../api';
import type { ApiError, PersonInfo, ShiftRotation } from '../api';
import { Button, Field, Input } from './ui/ad';
import { isolate } from '../../src/core/format.js';
import { formatLocale, t } from '../../src/core/i18n.js';

type Status = { tone: 'ok' | 'error'; message: string };
type Step = { label: string; days: string };

const PRESETS: { name: string; steps: { label: string; days: number }[] }[] = [
  { name: 'fourOn', steps: [{ label: 'on', days: 4 }, { label: 'off', days: 4 }] },
  { name: 'daysNights', steps: [{ label: 'days', days: 2 }, { label: 'nights', days: 2 }, { label: 'off', days: 4 }] },
  { name: 'oneTwo', steps: [{ label: 'on', days: 1 }, { label: 'off', days: 2 }] },
];
const MAX_PARTS = 8;

const ymd = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
const presetSteps = (index: number): Step[] =>
  (PRESETS[index]?.steps ?? []).map((step) => ({ label: t(`admin.people.shift.label.${step.label}`), days: String(step.days) }));

/** "Nights 4, Off 4, from Dec 7, 2026": what they keep, in a line. */
export function rotationWords(rotation: ShiftRotation | null | undefined): string {
  if (!rotation?.steps?.length) return t('admin.people.shift.none');
  const steps = rotation.steps.map((step) => t('admin.people.shift.part', { label: step.label || '–', days: step.days })).join(', ');
  const from = new Date(`${rotation.start}T00:00:00`).toLocaleDateString(formatLocale(), { month: 'short', day: 'numeric', year: 'numeric' });
  return t('admin.people.shift.summary', { steps, from });
}

export function PersonShifts({
  person,
  onSaved,
  onStatus,
}: {
  person: PersonInfo;
  onSaved: (person: PersonInfo) => void;
  onStatus: (status: Status) => void;
}) {
  const kept = person.rotation ?? null;
  const [open, setOpen] = useState(false);
  const [start, setStart] = useState(kept?.start ?? ymd(new Date()));
  const [steps, setSteps] = useState<Step[]>(
    kept ? kept.steps.map((step) => ({ label: step.label, days: String(step.days) })) : presetSteps(0),
  );
  const valid = steps.length > 0 && steps.length <= MAX_PARTS
    && steps.every((step) => Number.isInteger(Number(step.days)) && Number(step.days) >= 1 && Number(step.days) <= 28
      && step.label.length <= 24)
    && /^\d{4}-\d\d-\d\d$/.test(start);

  async function save(clear = false) {
    try {
      const patch = clear
        ? { clear_rotation: true }
        : { rotation: { start, steps: steps.map((step) => ({ label: step.label.trim(), days: Number(step.days) })) } };
      const after = await api.updatePerson(person.id, { ...patch, entity_id: person.entity_id || undefined }, person.revision);
      onSaved(after);
      onStatus({
        tone: 'ok',
        message: t(clear ? 'admin.people.shift.cleared' : 'admin.people.shift.saved', { name: isolate(person.name) }),
      });
    } catch (error) {
      onStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }

  const change = (index: number, patch: Partial<Step>) =>
    setSteps((current) => current.map((step, i) => (i === index ? { ...step, ...patch } : step)));

  return (
    <div className="flex flex-col gap-sm">
      <div className="flex flex-wrap items-center gap-sm text-xs">
        <span>{t('admin.people.shift.title')}: {rotationWords(kept)}</span>
        <Button size="tiny" aria-expanded={open} onClick={() => setOpen((now) => !now)}>
          {kept ? t('admin.people.shift.change') : t('admin.people.shift.setUp')}
        </Button>
      </div>
      {open && (
        <div className="flex flex-col gap-sm" role="group" aria-label={t('admin.people.shift.for', { name: isolate(person.name) })}>
          <p className="hda-field__hint">{t('admin.people.shift.hint')}</p>
          <div className="flex flex-wrap gap-2xs">
            {PRESETS.map((preset, index) => (
              <Button key={preset.name} size="tiny" onClick={() => setSteps(presetSteps(index))}>
                {t(`admin.people.shift.preset.${preset.name}`)}
              </Button>
            ))}
          </div>
          <Field label={t('admin.people.shift.start')} className="max-w-56">
            <Input size="sm" type="date" value={start} onChange={(event) => setStart(event.target.value)} />
          </Field>
          {steps.map((step, index) => (
            // A part has no id of its own: its place in the cycle is what it is.
            <div key={`part-${index}`} className="flex flex-wrap items-end gap-sm">
              <Field label={t('admin.people.shift.partName', { n: index + 1 })} className="max-w-56">
                <Input size="sm" value={step.label} maxLength={24} placeholder={t('admin.people.shift.labelHint')}
                  onChange={(event) => change(index, { label: event.target.value })} />
              </Field>
              <Field label={t('admin.people.shift.days')} className="max-w-24">
                <Input size="sm" type="number" min={1} max={28} value={step.days}
                  onChange={(event) => change(index, { days: event.target.value })} />
              </Field>
              <Button size="tiny" disabled={steps.length <= 1} onClick={() => setSteps((current) => current.filter((_, i) => i !== index))}>
                {t('admin.people.shift.remove')}
              </Button>
            </div>
          ))}
          <div className="flex flex-wrap gap-2xs">
            <Button size="tiny" disabled={steps.length >= MAX_PARTS} onClick={() => setSteps((current) => [...current, { label: '', days: '1' }])}>
              {t('admin.people.shift.add')}
            </Button>
            <Button size="tiny" variant="primary" disabled={!valid} onClick={() => void save()}>{t('admin.people.shift.save')}</Button>
            {kept && <Button size="tiny" onClick={() => void save(true)}>{t('admin.people.shift.clear')}</Button>}
          </div>
        </div>
      )}
    </div>
  );
}
