/**
 * Photo rules (#122, backend pictures/rules.py): which of a collection's
 * photos show, and which come first. One set of fields for the three places
 * that carry them: a Frame, a screensaver and a room's photos.
 *
 * The filters judge Immich's photos (its favorites, its stars, its archive);
 * uploads and the built-in scenes are the household's own choice and stay.
 * Every word is in the admin catalog under `admin.photoRules.*`.
 */

import type { PhotoRules } from '../../api';
// Straight from its module: a test that stands in for the api whole still has the defaults.
import { NO_RULES } from '../../api/frames';
import { t } from '../../../src/core/i18n.js';
import { Check, Field, Select } from '../ui/ad';

const STARS = [0, 1, 2, 3, 4, 5];

export function PhotoRulesFields({ value, onChange, tvs = false }: {
  /** Unset on a record saved before the rules existed: the defaults. */
  value: PhotoRules | undefined;
  onChange: (rules: PhotoRules) => void;
  /** A screensaver's: TVs follow the rules too (#240), No repeats from TV app 0.16.5. */
  tvs?: boolean;
}) {
  const rules = { ...NO_RULES, ...(value ?? {}) };
  const set = (patch: Partial<PhotoRules>) => onChange({ ...rules, ...patch });
  return (
    <>
      <Field label={t('admin.photoRules.which.label')} hint={t('admin.photoRules.which.hint')} as="div">
        <div className="hda-row hda-wrap items-center">
          <Check
            label={t('admin.photoRules.favorites')}
            checked={rules.favorites_only}
            onChange={(event) => set({ favorites_only: event.target.checked })}
          />
          <Check
            label={t('admin.photoRules.archived')}
            checked={rules.skip_archived}
            onChange={(event) => set({ skip_archived: event.target.checked })}
          />
          <Select
            aria-label={t('admin.photoRules.rating.label')}
            value={String(rules.min_rating)}
            onChange={(event) => set({ min_rating: Number(event.target.value) })}
          >
            {STARS.map((stars) => (
              <option key={stars} value={stars}>
                {stars ? t('admin.photoRules.rating.atLeast', { count: stars }) : t('admin.photoRules.rating.any')}
              </option>
            ))}
          </Select>
        </div>
      </Field>
      <Field
        label={t('admin.photoRules.first.label')}
        hint={tvs ? t('admin.photoRules.first.hintTvs') : t('admin.photoRules.first.hint')}
        as="div"
      >
        <div className="hda-row hda-wrap">
          <Check
            label={t('admin.photoRules.noRepeats')}
            checked={rules.no_repeats}
            onChange={(event) => set({ no_repeats: event.target.checked })}
          />
          <Check
            label={t('admin.photoRules.recent')}
            checked={rules.favor_recent}
            onChange={(event) => set({ favor_recent: event.target.checked })}
          />
          <Check
            label={t('admin.photoRules.memories')}
            checked={rules.memories}
            onChange={(event) => set({ memories: event.target.checked })}
          />
          <Check
            label={t('admin.photoRules.birthdays')}
            checked={rules.birthdays}
            onChange={(event) => set({ birthdays: event.target.checked })}
          />
        </div>
      </Field>
    </>
  );
}
