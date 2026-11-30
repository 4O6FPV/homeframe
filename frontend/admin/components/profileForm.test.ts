/**
 * The profile form's three conversions.
 *
 * The cases worth pinning are the ones with a plausible wrong answer:
 * `Number('')` is 0, so a cleared field must become an error rather than a
 * zero-column grid; and a FastAPI 422 is a list of objects that the generic
 * error path renders as `[object Object]`, so the mapper has to put each
 * message on the field its `loc` names.
 */

import { describe, expect, it } from 'vitest';

import type { DeviceProfile } from '../types';
import { errorsFromDetail, formFromProfile, isDirty, profileFromForm } from './profileForm';

const PROFILE: DeviceProfile = {
  id: 'pi-15in-1080p',
  name: 'Pi 15" 1080p',
  width: 1920,
  height: 1080,
  orientation: 'landscape',
  scale: 1,
  diagonal_inches: 15,
  max_band: 3,
  grid: { columns: 8, row_height: 40, gap: 8 },
  safe_area: { top: 0, right: 0, bottom: 0, left: 0 },
  device_class: 'pi-hdmi',
  performance_tier: 'auto',
  schema_version: 1,
};

describe('formFromProfile', () => {
  it('renders every number as the string its input holds', () => {
    const form = formFromProfile(PROFILE);
    expect(form.width).toBe('1920');
    expect(form.columns).toBe('8');
    expect(form.diagonal_inches).toBe('15');
    expect(form.max_band).toBe('3');
  });

  it('shows an unmeasured diagonal as empty, not as "null"', () => {
    const form = formFromProfile({ ...PROFILE, diagonal_inches: null });
    expect(form.diagonal_inches).toBe('');
  });

  it('defaults the fields the model defaults, for a record that predates them', () => {
    const form = formFromProfile({
      ...PROFILE,
      max_band: undefined,
      performance_tier: undefined,
    });
    expect(form.max_band).toBe('3');
    expect(form.performance_tier).toBe('auto');
  });
});

describe('isDirty', () => {
  it('is clean against its own profile', () => {
    expect(isDirty(PROFILE, formFromProfile(PROFILE))).toBe(false);
  });

  it('notices a changed field', () => {
    expect(isDirty(PROFILE, { ...formFromProfile(PROFILE), columns: '5' })).toBe(true);
  });

  it('is clean again when the change is typed back', () => {
    const form = { ...formFromProfile(PROFILE), columns: '5' };
    expect(isDirty(PROFILE, { ...form, columns: '8' })).toBe(false);
  });
});

describe('profileFromForm', () => {
  it('round-trips an unchanged form', () => {
    const { profile, errors } = profileFromForm(PROFILE, formFromProfile(PROFILE));
    expect(errors).toEqual({});
    expect(profile).toEqual(PROFILE);
  });

  it('parses edits into numbers, nested where the model nests them', () => {
    const { profile } = profileFromForm(PROFILE, {
      ...formFromProfile(PROFILE),
      columns: '5',
      diagonal_inches: '7.0',
      safe_top: '59',
    });
    expect(profile?.grid.columns).toBe(5);
    expect(profile?.diagonal_inches).toBe(7);
    expect(profile?.safe_area.top).toBe(59);
  });

  it('keeps the identity fields the form does not edit', () => {
    const { profile } = profileFromForm(PROFILE, formFromProfile(PROFILE));
    expect(profile?.id).toBe('pi-15in-1080p');
    expect(profile?.schema_version).toBe(1);
  });

  it('rejects an emptied number instead of saving zero', () => {
    // Number('') is 0 — the exact bug this parser exists to not have.
    const { profile, errors } = profileFromForm(PROFILE, {
      ...formFromProfile(PROFILE),
      columns: '',
    });
    expect(profile).toBeNull();
    expect(errors.columns).toBeTruthy();
  });

  it('rejects a blank name', () => {
    const { profile, errors } = profileFromForm(PROFILE, {
      ...formFromProfile(PROFILE),
      name: '   ',
    });
    expect(profile).toBeNull();
    expect(errors.name).toBeTruthy();
  });

  it('treats an empty diagonal as "not measured", which the model allows', () => {
    const { profile, errors } = profileFromForm(PROFILE, {
      ...formFromProfile(PROFILE),
      diagonal_inches: '',
    });
    expect(errors).toEqual({});
    expect(profile?.diagonal_inches).toBeNull();
  });

  it('leaves range enforcement to the backend', () => {
    // 999 columns is out of range, but the server owns that answer and its
    // message names the limit; checking twice is how two copies drift.
    const { profile, errors } = profileFromForm(PROFILE, {
      ...formFromProfile(PROFILE),
      columns: '999',
    });
    expect(errors).toEqual({});
    expect(profile?.grid.columns).toBe(999);
  });
});

describe('errorsFromDetail', () => {
  it('puts a nested loc on the flat field that edits it', () => {
    const errors = errorsFromDetail({
      detail: [
        { loc: ['body', 'grid', 'columns'], msg: 'Input should be less than or equal to 96' },
        { loc: ['body', 'scale'], msg: 'Input should be less than or equal to 4' },
        { loc: ['body', 'safe_area', 'top'], msg: 'Input should be greater than or equal to 0' },
      ],
    });
    expect(errors.columns).toContain('96');
    expect(errors.scale).toContain('4');
    expect(errors.safe_top).toContain('0');
    expect(errors.general).toBeUndefined();
  });

  it('keeps a message for a field it does not know, rather than dropping it', () => {
    const errors = errorsFromDetail({
      detail: [{ loc: ['body', 'id'], msg: 'String should match pattern' }],
    });
    expect(errors.general).toContain('id');
    expect(errors.general).toContain('String should match pattern');
  });

  it('passes a plain-string detail through as the general error', () => {
    expect(errorsFromDetail({ detail: 'Profile id in body must match the URL' })).toEqual({
      general: 'Profile id in body must match the URL',
    });
  });

  it('never returns nothing for a refusal it cannot parse', () => {
    expect(errorsFromDetail(undefined).general).toBeTruthy();
    expect(errorsFromDetail({ weird: true }).general).toBeTruthy();
  });
});
