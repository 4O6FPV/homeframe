/**
 * Chores the house knows about (#145): the parts of the Chores page that only
 * a system that knows the house can offer.
 *
 * - `TriggerFields`, inside a chore's form: "a sensor makes it". The likely
 *   appliances (a dishwasher, a washer, a dryer, a litter box, a trash day,
 *   found by the server by name and device class) are one tap each and fill in
 *   the entity and the state that means "finished"; any other entity is the
 *   picker's.
 * - `HouseFields`, inside a chore's form: whose turn (a rotation) and the pet
 *   it is for.
 * - `UnlockForm`: "when all of this person's chores are done, turn on …". Only
 *   a switch or a helper is offered, and the server refuses a lock, the alarm
 *   or a garage door whatever is typed.
 * - `PetForm`: a pet, who gets a "fed" row on the chart.
 */

import { useState } from 'react';

import type {
  Chore, ChoreMember, ChoreSuggestions, Pet, PetSpecies, RotateKind, Trigger, TriggerSuggestion, Unlock,
} from '../../api/chores';
import { EntityPicker } from '../EntityPicker';
import { Button, Check, ChipButton, Field, FIELD_FLOW, Input, RowForm, Select } from '../ui/ad';
import { t } from '../../../src/core/i18n.js';

/** Where a trigger can live (backend chores/house.py TRIGGER_DOMAINS). */
const TRIGGER_DOMAINS = ['sensor', 'binary_sensor', 'calendar', 'schedule', 'input_select', 'select', 'input_boolean'];
const UNLOCK_DOMAINS = ['switch', 'input_boolean'];
const DUE_MINUTES = [30, 60, 120, 240, 720];
export const SPECIES: PetSpecies[] = ['dog', 'cat', 'bird', 'fish', 'rabbit', 'other'];

export const blankTrigger: Trigger = { entity_id: '', to: [], due_minutes: 120 };

/** "clean, done" → ['clean', 'done']. */
export function statesFrom(text: string): string[] {
  return [...new Set(text.split(',').map((state) => state.trim().toLowerCase()).filter(Boolean))].slice(0, 6);
}

export function triggerOk(trigger: Trigger | null | undefined): boolean {
  return !trigger || Boolean(trigger.entity_id && trigger.to.length);
}

/** "When Dishwasher is clean": a sensor chore's "when" in its table cell. */
export function triggerWords(trigger: Trigger, suggestions: ChoreSuggestions | null): string {
  const known = suggestions?.triggers.find((s) => s.entity_id === trigger.entity_id);
  return t('admin.chores.house.trigger.words', { entity: known?.name ?? trigger.entity_id, states: trigger.to.join(', ') });
}

export function TriggerFields({ value, suggestions, onChange }: {
  value: Trigger; suggestions: ChoreSuggestions | null; onChange: (next: Trigger) => void;
}) {
  // What is typed, kept as typed: the list is made from it on every keystroke.
  const [statesText, setStatesText] = useState(value.to.join(', '));
  const found = suggestions?.triggers ?? [];
  const known = found.find((s) => s.entity_id === value.entity_id);
  const pick = (suggestion: TriggerSuggestion) => {
    setStatesText(suggestion.states.join(', '));
    onChange({ ...value, entity_id: suggestion.entity_id, to: suggestion.states });
  };
  return (
    <>
      <Field label={t('admin.chores.house.trigger.suggest')} as="div"
        hint={found.length ? undefined : t('admin.chores.house.trigger.suggest.none')}>
        <div className="flex flex-wrap gap-xs">
          {found.map((suggestion) => (
            <ChipButton key={suggestion.entity_id} pressed={suggestion.entity_id === value.entity_id}
              title={suggestion.entity_id} onClick={() => pick(suggestion)}>
              {suggestion.name}
            </ChipButton>
          ))}
        </div>
      </Field>
      <EntityPicker label={t('admin.chores.house.trigger.entity')} value={value.entity_id || null} domains={TRIGGER_DOMAINS}
        onChange={(entityId) => onChange({ ...value, entity_id: entityId ?? '' })} />
      <Field label={t('admin.chores.house.trigger.to')}
        hint={known?.options.length ? t('admin.chores.house.trigger.to.known', { states: known.options.join(', ') }) : t('admin.chores.house.trigger.to.hint')}
        error={value.entity_id && !value.to.length ? t('admin.chores.house.trigger.missing') : undefined}>
        <Input value={statesText} placeholder="clean" maxLength={120} onChange={(event) => {
          setStatesText(event.target.value);
          onChange({ ...value, to: statesFrom(event.target.value) });
        }} />
      </Field>
      <Field label={t('admin.chores.house.trigger.due')} hint={t('admin.chores.house.trigger.due.hint')}>
        <Select value={String(value.due_minutes)} onChange={(event) => onChange({ ...value, due_minutes: Number(event.target.value) })}>
          {[...new Set([...DUE_MINUTES, value.due_minutes])].sort((a, b) => a - b).map((minutes) => (
            <option key={minutes} value={minutes}>{t('admin.chores.house.trigger.due.option', { minutes })}</option>
          ))}
        </Select>
      </Field>
    </>
  );
}

/** Whose turn, and the pet it is for. */
export function HouseFields({ value, people, pets, onChange }: {
  value: Chore; people: ChoreMember[]; pets: Pet[]; onChange: (next: Chore) => void;
}) {
  const rotation = value.rotation ?? [];
  const toggle = (id: string) => {
    const next = rotation.includes(id) ? rotation.filter((p) => p !== id) : [...rotation, id];
    onChange({ ...value, rotation: next, assignee: next[0] ?? value.assignee });
  };
  const ROTATE: RotateKind[] = ['done', 'daily', 'weekly'];
  // A chore for anyone ('anyone', #157) is nobody's turn: it does not go round.
  const anyone = value.assignee === 'anyone';
  return (
    <>
      {!anyone && <Field label={t('admin.chores.house.rotation.label')} as="div" hint={t('admin.chores.house.rotation.hint')}>
        <div className="flex flex-wrap gap-sm" role="group" aria-label={t('admin.chores.house.rotation.label')}>
          {people.map((p) => (
            <Check key={p.id} label={p.name}
              checked={rotation.includes(p.id)} onChange={() => toggle(p.id)} />
          ))}
        </div>
      </Field>}
      {rotation.length > 1 && (
        <Field label={t('admin.chores.house.rotate.label')} hint={t('admin.chores.house.rotate.hint')}>
          <Select value={value.rotate ?? 'done'} onChange={(event) => onChange({ ...value, rotate: event.target.value as RotateKind })}>
            {ROTATE.map((kind) => <option key={kind} value={kind}>{t('admin.chores.house.rotate.option', { kind })}</option>)}
          </Select>
        </Field>
      )}
      {rotation.length > 1 && (
        <Field label={t('admin.chores.house.skipAway.title')} as="div" hint={t('admin.chores.house.skipAway.hint')}>
          <Check label={t('admin.chores.house.skipAway.label')} checked={Boolean(value.skip_away)}
            onChange={(event) => onChange({ ...value, skip_away: event.target.checked })} />
        </Field>
      )}
      {pets.length > 0 && (
        <Field label={t('admin.chores.house.pet.label')}>
          <Select value={value.pet ?? ''} onChange={(event) => {
            const pet = event.target.value || null;
            onChange({ ...value, pet, feeds: pet ? (value.feeds ?? false) : false });
          }}>
            <option value="">{t('admin.chores.house.pet.none')}</option>
            {pets.map((pet) => <option key={pet.id} value={pet.id}>{pet.name}</option>)}
          </Select>
        </Field>
      )}
      {value.pet && (
        <Field label={t('admin.chores.house.pet.feeds.label')} as="div">
          <Check label={t('admin.chores.house.pet.feeds')} checked={Boolean(value.feeds)}
            onChange={(event) => onChange({ ...value, feeds: event.target.checked })} />
        </Field>
      )}
    </>
  );
}

function Actions({ ok, saving, onSave, onCancel }: { ok: boolean; saving: boolean; onSave: () => void; onCancel: () => void }) {
  return (
    <div className="flex flex-wrap gap-xs">
      <Button variant="primary" disabled={!ok || saving} state={saving ? 'loading' : 'idle'} onClick={onSave}>
        {t('admin.chores.house.action.save')}
      </Button>
      <Button variant="quiet" onClick={onCancel}>{t('admin.chores.house.action.cancel')}</Button>
    </div>
  );
}

export function UnlockForm({ initial, people, suggestions, saving, onSave, onCancel }: {
  initial: Unlock; people: ChoreMember[]; suggestions: ChoreSuggestions | null; saving: boolean;
  onSave: (item: Unlock) => void; onCancel: () => void;
}) {
  const [draft, setDraft] = useState(initial);
  // Offered only when the server would take it: never a lock, the alarm or a garage door.
  const allowed = suggestions ? new Set(suggestions.unlockable.map((u) => u.entity_id)) : null;
  const refused = Boolean(draft.entity_id && allowed && !allowed.has(draft.entity_id));
  const ok = Boolean(draft.person && draft.entity_id) && !refused;
  return (
    <RowForm title={t('admin.chores.house.unlocks.form')} hint={t('admin.chores.house.unlocks.form.hint')}>
      <div className={FIELD_FLOW}>
        <Field label={t('admin.chores.house.unlocks.person')}>
          <Select value={draft.person} onChange={(event) => setDraft({ ...draft, person: event.target.value })}>
            {!draft.person && <option value="">…</option>}
            {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </Select>
        </Field>
        <Field label={t('admin.chores.house.unlocks.off')} hint={t('admin.chores.house.unlocks.off.hint')}>
          <Input type="time" value={draft.off_at ?? ''} onChange={(event) => setDraft({ ...draft, off_at: event.target.value || null })} />
        </Field>
      </div>
      <EntityPicker label={t('admin.chores.house.unlocks.entity')} value={draft.entity_id || null} domains={UNLOCK_DOMAINS}
        onChange={(entityId) => setDraft({ ...draft, entity_id: entityId ?? '' })} />
      <p className={refused ? 'hda-field__error' : 'hda-field__hint'} role={refused ? 'alert' : undefined}>
        {refused ? t('admin.chores.house.unlocks.refused') : t('admin.chores.house.unlocks.entity.hint')}
      </p>
      <Actions ok={ok} saving={saving} onSave={() => onSave(draft)} onCancel={onCancel} />
    </RowForm>
  );
}

export function PetForm({ initial, saving, onSave, onCancel }: {
  initial: Pet; saving: boolean; onSave: (item: Pet) => void; onCancel: () => void;
}) {
  const [draft, setDraft] = useState(initial);
  return (
    <RowForm title={t('admin.chores.house.pets.form')} hint={t('admin.chores.house.pets.form.hint')}>
      <div className={FIELD_FLOW}>
        <Field label={t('admin.chores.house.pets.name')}>
          <Input value={draft.name} placeholder="Biscuit" maxLength={40} onChange={(event) => setDraft({ ...draft, name: event.target.value })} />
        </Field>
        <Field label={t('admin.chores.house.pets.species')}>
          <Select value={draft.species} onChange={(event) => setDraft({ ...draft, species: event.target.value as PetSpecies })}>
            {SPECIES.map((species) => <option key={species} value={species}>{t('admin.chores.house.species', { species })}</option>)}
          </Select>
        </Field>
      </div>
      <Actions ok={Boolean(draft.name.trim())} saving={saving} onSave={() => onSave({ ...draft, name: draft.name.trim() })} onCancel={onCancel} />
    </RowForm>
  );
}
