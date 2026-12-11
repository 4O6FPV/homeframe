/**
 * People → Pets (#157): the household's pets. A pet is a People record with
 * no person behind it (backend models/person.py `PetInfo`): a name, a kind
 * and its meal times. No sign-in, no presence, never in a list of people.
 *
 * Each pet has a "fed" row on the chores chart, and the house can put a
 * "Pets fed" tile on a room's board. With meal times the fed mark starts
 * again at each meal; with none it lasts the day.
 */

import { useEffect, useState } from 'react';

import { choresApi } from '../../api/chores';
import type { Pet, PetSpecies } from '../../api/chores';
import { formatLocale, t } from '../../../src/core/i18n.js';
import { useAction, StatusLine } from '../action';
import { Section } from '../Shell';
import { Button, Empty, Field, Input, RowForm, Select } from '../ui/ad';

const SPECIES: PetSpecies[] = ['dog', 'cat', 'bird', 'fish', 'rabbit', 'other'];
const MAX_MEALS = 6;

interface Draft {
  /** null: a new pet. */
  id: string | null;
  name: string;
  species: PetSpecies;
  meals: string[];
}

const BLANK: Draft = { id: null, name: '', species: 'dog', meals: [] };

/** "7:00 AM, 6:00 PM" in the admin's language, or that it lasts the day. */
export function mealWords(meals: string[] | undefined): string {
  if (!meals?.length) return t('admin.pets.meals.none');
  const said = meals.map((meal) => {
    const [h, m] = meal.split(':').map(Number);
    return new Date(2000, 0, 1, h, m).toLocaleTimeString(formatLocale(), { hour: 'numeric', minute: '2-digit' });
  });
  return t('admin.pets.meals.at', { times: said.join(', ') });
}

export function Pets() {
  const [pets, setPets] = useState<Pet[] | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);
  const { status, run } = useAction();
  const load = async () => {
    try {
      setPets((await choresApi.pets()).pets);
    } catch {
      setPets([]);
    }
  };
  useEffect(() => { void load(); }, []);
  if (pets === null) return null;

  const meals = (draft?.meals ?? []).filter(Boolean);
  const ok = Boolean(draft?.name.trim()) && new Set(meals).size === meals.length;
  const save = () => {
    if (!draft) return;
    const body = { name: draft.name.trim(), species: draft.species, meals };
    void run(t('admin.pets.saving'), async () => {
      if (draft.id === null) await choresApi.addPet(body);
      else await choresApi.changePet(draft.id, body);
      setDraft(null);
      await load();
      return t('admin.pets.saved', { name: body.name });
    });
  };
  const remove = (pet: Pet) => run(t('admin.pets.saving'), async () => {
    await choresApi.deleteChoreItem('pets', pet.id);
    if (draft?.id === pet.id) setDraft(null);
    await load();
    return t('admin.pets.removed', { name: pet.name });
  });
  const setMeal = (index: number, value: string) => draft && setDraft({
    ...draft, meals: draft.meals.map((meal, at) => (at === index ? value : meal)),
  });

  return (
    <Section id="pets" title={t('admin.pets.title')} hint={t('admin.pets.hint')}>
      {pets.length ? (
        <ul className="hda-list" aria-label={t('admin.pets.title')}>
          {pets.map((pet) => (
            <li key={pet.id} className="hda-list__row">
              <span>
                <strong dir="auto">{pet.name}</strong>{' '}
                <span className="hda-hint">
                  {t('admin.chores.house.species', { species: pet.species })} · {mealWords(pet.meals)}
                </span>
              </span>
              <span className="flex flex-wrap gap-xs">
                <Button variant="quiet" aria-label={t('admin.pets.edit.name', { name: pet.name })}
                  onClick={() => setDraft({ id: pet.id, name: pet.name, species: pet.species, meals: [...(pet.meals ?? [])] })}>
                  {t('admin.pets.edit')}
                </Button>
                <Button variant="quiet" aria-label={t('admin.pets.remove.name', { name: pet.name })} onClick={() => remove(pet)}>
                  {t('admin.pets.remove')}
                </Button>
              </span>
            </li>
          ))}
        </ul>
      ) : <Empty nothingToDo>{t('admin.pets.empty')}</Empty>}
      {draft ? (
        <RowForm title={draft.id === null ? t('admin.pets.form.new') : t('admin.pets.form.change', { name: draft.name })}
          hint={t('admin.pets.form.hint')}>
          <div className="hda-fields hda-fields--pair">
            <Field label={t('admin.pets.name')}>
              <Input value={draft.name} maxLength={40} placeholder="Biscuit"
                onChange={(event) => setDraft({ ...draft, name: event.target.value })} />
            </Field>
            <Field label={t('admin.pets.species')}>
              <Select value={draft.species} onChange={(event) => setDraft({ ...draft, species: event.target.value as PetSpecies })}>
                {SPECIES.map((species) => (
                  <option key={species} value={species}>{t('admin.chores.house.species', { species })}</option>
                ))}
              </Select>
            </Field>
            {draft.meals.map((meal, index) => (
              // Rows have no id of their own and are edited in place: their place is their key.
              // eslint-disable-next-line react/no-array-index-key
              <Field key={index} label={t('admin.pets.meal', { n: index + 1 })}>
                <div className="flex flex-wrap items-center gap-xs">
                  <Input type="time" value={meal} onChange={(event) => setMeal(index, event.target.value)} />
                  <Button variant="quiet" aria-label={t('admin.pets.meal.remove', { n: index + 1 })}
                    onClick={() => setDraft({ ...draft, meals: draft.meals.filter((_, at) => at !== index) })}>
                    {t('admin.pets.remove')}
                  </Button>
                </div>
              </Field>
            ))}
          </div>
          <p className="hda-hint">{t('admin.pets.meals.hint')}</p>
          <div className="hda-actions">
            <Button variant="quiet" disabled={draft.meals.length >= MAX_MEALS}
              onClick={() => setDraft({ ...draft, meals: [...draft.meals, ''] })}>
              {t('admin.pets.meal.add')}
            </Button>
            <Button variant="primary" disabled={!ok} onClick={save}>{t('admin.pets.save')}</Button>
            <Button variant="quiet" onClick={() => setDraft(null)}>{t('admin.pets.cancel')}</Button>
          </div>
        </RowForm>
      ) : (
        <div className="hda-actions">
          <Button variant="primary" onClick={() => setDraft(BLANK)}>{t('admin.pets.add')}</Button>
        </div>
      )}
      <StatusLine status={status} />
    </Section>
  );
}
