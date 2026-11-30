/**
 * The device-profile form's arithmetic, kept out of the component.
 *
 * Two conversions and an error mapper. They are separate from the JSX because
 * each one has a wrong version that looks right:
 *
 *   - `Number('')` is `0`, so a cleared "columns" field would save a 0-column
 *     grid unless emptiness is rejected before conversion;
 *   - a FastAPI 422 arrives as a *list* of `{loc, msg}` objects, and the API
 *     client's generic "stringify the detail" renders that as
 *     `[object Object]` — the one screen where the message names a field is
 *     the one screen that must not do that.
 */

import type { DeviceClass, DeviceProfile } from '../types';

/** Every editable field, as the strings an `<input>` actually holds. */
export interface ProfileFormValues {
  name: string;
  width: string;
  height: string;
  /** Empty means "nobody has measured this panel", which the model allows. */
  diagonal_inches: string;
  scale: string;
  columns: string;
  row_height: string;
  gap: string;
  safe_top: string;
  safe_right: string;
  safe_bottom: string;
  safe_left: string;
  device_class: DeviceClass;
  performance_tier: string;
  max_band: string;
}

export type ProfileFormErrors = Partial<Record<keyof ProfileFormValues | 'general', string>>;

const asField = (value: number | null | undefined): string =>
  value === null || value === undefined ? '' : String(value);

export function formFromProfile(profile: DeviceProfile): ProfileFormValues {
  return {
    name: profile.name,
    width: asField(profile.width),
    height: asField(profile.height),
    diagonal_inches: asField(profile.diagonal_inches),
    scale: asField(profile.scale),
    columns: asField(profile.grid.columns),
    row_height: asField(profile.grid.row_height),
    gap: asField(profile.grid.gap),
    safe_top: asField(profile.safe_area.top),
    safe_right: asField(profile.safe_area.right),
    safe_bottom: asField(profile.safe_area.bottom),
    safe_left: asField(profile.safe_area.left),
    device_class: profile.device_class,
    performance_tier: profile.performance_tier ?? 'auto',
    max_band: asField(profile.max_band ?? 3),
  };
}

/** Dirty means "differs from what the record says", not "was touched". */
export function isDirty(profile: DeviceProfile, form: ProfileFormValues): boolean {
  const original = formFromProfile(profile);
  return (Object.keys(original) as (keyof ProfileFormValues)[]).some(
    (key) => original[key] !== form[key],
  );
}

const NUMBER_FIELDS = [
  'width', 'height', 'scale', 'columns', 'row_height', 'gap',
  'safe_top', 'safe_right', 'safe_bottom', 'safe_left', 'max_band',
] as const;

/**
 * Builds the PUT body, or says which fields cannot become one.
 *
 * Only parseability is checked here — emptiness and non-numbers, the states a
 * number input can reach that JSON cannot express. Ranges are deliberately left
 * to the backend: it is the authority on them, its messages name the limit, and
 * checking them twice is how the two copies drift.
 */
export function profileFromForm(
  profile: DeviceProfile,
  form: ProfileFormValues,
): { profile: DeviceProfile | null; errors: ProfileFormErrors } {
  const errors: ProfileFormErrors = {};
  const numbers = {} as Record<(typeof NUMBER_FIELDS)[number], number>;

  for (const key of NUMBER_FIELDS) {
    const raw = form[key].trim();
    const value = raw === '' ? NaN : Number(raw);
    if (!Number.isFinite(value)) {
      errors[key] = 'Needs a number';
      continue;
    }
    numbers[key] = value;
  }

  if (!form.name.trim()) errors.name = 'Needs a name';

  let diagonal: number | null = null;
  if (form.diagonal_inches.trim() !== '') {
    diagonal = Number(form.diagonal_inches.trim());
    if (!Number.isFinite(diagonal)) errors.diagonal_inches = 'Needs a number, or leave it empty';
  }

  if (Object.keys(errors).length) return { profile: null, errors };

  return {
    profile: {
      ...profile,
      name: form.name.trim(),
      width: numbers.width,
      height: numbers.height,
      diagonal_inches: diagonal,
      scale: numbers.scale,
      grid: { columns: numbers.columns, row_height: numbers.row_height, gap: numbers.gap },
      safe_area: {
        top: numbers.safe_top,
        right: numbers.safe_right,
        bottom: numbers.safe_bottom,
        left: numbers.safe_left,
      },
      device_class: form.device_class,
      performance_tier: form.performance_tier,
      max_band: numbers.max_band,
    },
    errors: {},
  };
}

/** Where each backend `loc` path lands on the form. */
const LOC_TO_FIELD: Record<string, keyof ProfileFormValues> = {
  name: 'name',
  width: 'width',
  height: 'height',
  diagonal_inches: 'diagonal_inches',
  scale: 'scale',
  'grid.columns': 'columns',
  'grid.row_height': 'row_height',
  'grid.gap': 'gap',
  'safe_area.top': 'safe_top',
  'safe_area.right': 'safe_right',
  'safe_area.bottom': 'safe_bottom',
  'safe_area.left': 'safe_left',
  device_class: 'device_class',
  performance_tier: 'performance_tier',
  max_band: 'max_band',
};

/**
 * Turns a FastAPI 422 body into per-field messages.
 *
 * `detail` is a list of `{loc: ['body', 'grid', 'columns'], msg}` entries.
 * Anything that does not land on a known field — or a detail that is a plain
 * string, which is what the 400s here send — becomes `general`, because an
 * error that exists and is shown nowhere reads as a save that quietly worked.
 */
export function errorsFromDetail(detail: unknown): ProfileFormErrors {
  const errors: ProfileFormErrors = {};
  const body =
    typeof detail === 'object' && detail !== null && 'detail' in detail
      ? (detail as { detail: unknown }).detail
      : detail;

  if (typeof body === 'string') return { general: body };
  if (!Array.isArray(body)) return { general: 'The server refused the save' };

  const general: string[] = [];
  for (const entry of body) {
    if (typeof entry !== 'object' || entry === null) continue;
    const { loc, msg } = entry as { loc?: unknown; msg?: unknown };
    const message = typeof msg === 'string' ? msg : 'Invalid value';
    const path = Array.isArray(loc)
      ? loc.filter((part) => part !== 'body').join('.')
      : '';
    const field = LOC_TO_FIELD[path];
    if (field) errors[field] = message;
    else general.push(path ? `${path}: ${message}` : message);
  }
  if (general.length) errors.general = general.join('; ');
  return errors;
}
