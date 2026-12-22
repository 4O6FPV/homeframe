/**
 * House-wide appearance.
 *
 * The contract worth pinning: the clock format round-trips through the three
 * states (`true`/`false`/`null`), nothing is sent until Save, the night ink's
 * contrast on the night ground is measured and a failing one is said out loud,
 * and the save reports how many panels it reached rather than just "saved".
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => ({
  ApiError: class extends Error {},
  api: {
    getAppearance: vi.fn(),
    saveAppearance: vi.fn(),
    // The sleep entity's picker (Night) reads Home Assistant's entities.
    searchEntities: vi.fn(),
  },
}));

import { api } from '../api';
import { _resetEntityCache } from './EntityPicker';
import { contrastRatio, HouseAppearance } from './HouseAppearance';

const mocked = api as unknown as Record<string, ReturnType<typeof vi.fn>>;

const SETTINGS = {
  hour12: null,
  show_seconds: false,
  accent_light: '#c97a10',
  accent_dark: '#eda63f',
  night_ink: '#b9ab95',
  night_hide_cameras: true,
};

beforeEach(() => {
  _resetEntityCache();
  mocked.searchEntities?.mockResolvedValue({ total: 0, entities: [] });
});

afterEach(() => {
  vi.restoreAllMocks();
  for (const fn of Object.values(mocked)) fn.mockReset();
});

describe('contrastRatio', () => {
  it('matches WCAG for the pinned pairs', () => {
    // Black on white is the definition; the design language's night ink on the
    // night ground is the pair this screen exists to keep honest.
    expect(contrastRatio('#000000', '#ffffff')).toBeCloseTo(21, 0);
    expect(contrastRatio('#b9ab95', '#05070c')).toBeCloseTo(8.9, 1);
    expect(contrastRatio('#333333', '#05070c')).toBeLessThan(4.5);
    // Garbage is not a color; the ratio says "unreadable" rather than throwing.
    expect(contrastRatio('#zz', '#05070c')).toBe(1);
  });
});

describe('HouseAppearance', () => {
  it('loads the record, and Save is idle until something changes', async () => {
    mocked.getAppearance?.mockResolvedValue(SETTINGS);
    render(<HouseAppearance />);
    const save = (await screen.findByRole('button', { name: 'Save appearance' })) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    expect(screen.getByRole('button', { name: 'As the language writes it' }).getAttribute('aria-pressed')).toBe('true');
  });

  it('lists every language with a catalog, partial ones with their coverage, and says Arabic is right to left', async () => {
    mocked.getAppearance?.mockResolvedValue(SETTINGS);
    mocked.saveAppearance?.mockImplementation(async (body: unknown) => ({ ...(body as object), panels_reloaded: 0 }));
    render(<HouseAppearance />);
    await screen.findByRole('button', { name: 'Save appearance' });
    const select = screen.getByLabelText('Language') as HTMLSelectElement;
    const values = [...select.options].map((option) => option.value);
    expect(values).toEqual(['en-US', 'en-GB', 'ar', 'ar-u-nu-arab', 'ja', 'zh', 'zh-Hant', 'auto']);
    // The machine-translated languages say so in the picker.
    for (const tag of ['ja', 'zh', 'zh-Hant']) {
      expect([...select.options].find((option) => option.value === tag)!.textContent).toMatch(/machine-translated/);
    }
    const arabic = [...select.options].find((option) => option.value === 'ar')!;
    expect(arabic.textContent).toMatch(/العربية/);
    // The option carries a percentage only while the screens' words (the
    // on-demand files too) are not all there: Arabic has them all today, and
    // loses some each time English grows, so neither is held here.
    expect([...select.options].find((option) => option.value === 'ar-u-nu-arab')!.textContent).toMatch(/١٢٣/);

    fireEvent.change(select, { target: { value: 'ar' } });
    expect(screen.getByText(/Written right to left/)).toBeTruthy();
    expect(screen.getByText(/Partly translated/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Save appearance' }));
    await waitFor(() => expect(mocked.saveAppearance).toHaveBeenCalledWith({ ...SETTINGS, locale: 'ar' }));
  });

  it('sends the clock choice and reports how many panels it reached', async () => {
    mocked.getAppearance?.mockResolvedValue(SETTINGS);
    mocked.saveAppearance?.mockImplementation(async (body: unknown) => ({ ...(body as object), panels_reloaded: 3 }));
    render(<HouseAppearance />);
    await screen.findByRole('button', { name: 'Save appearance' });

    fireEvent.click(screen.getByRole('button', { name: '24-hour · 15:30' }));
    fireEvent.click(screen.getByLabelText('Show seconds'));
    expect(mocked.saveAppearance).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Save appearance' }));
    await waitFor(() =>
      expect(mocked.saveAppearance).toHaveBeenCalledWith({ ...SETTINGS, hour12: false, show_seconds: true }),
    );
    expect(await screen.findByText('Saved — 3 panels reloaded.')).toBeTruthy();
    // Settled: nothing dirty any more, and the reply's count did not become state.
    expect((screen.getByRole('button', { name: 'Save appearance' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('sends how screens look to Themes: no face, accent or night ink here any more', async () => {
    mocked.getAppearance?.mockResolvedValue(SETTINGS);
    render(<HouseAppearance />);
    await screen.findByRole('button', { name: 'Save appearance' });
    expect(screen.getByRole('link', { name: 'Themes' }).getAttribute('href')).toBe('#/design/themes');
    expect(screen.queryByRole('button', { name: 'Bloom' })).toBeNull();
    expect(screen.queryByLabelText('Accent in daylight — hex')).toBeNull();
    expect(screen.queryByLabelText('Night text — hex')).toBeNull();
  });

  it('keeps calendar words off every screen, as a list', async () => {
    mocked.getAppearance?.mockResolvedValue({ ...SETTINGS, calendar_hide: ['sam working'] });
    mocked.saveAppearance?.mockImplementation(async (body: unknown) => ({ ...(body as object), panels_reloaded: 1 }));
    render(<HouseAppearance />);

    const words = (await screen.findByLabelText(/Leave out events containing/)) as HTMLInputElement;
    expect(words.value).toBe('sam working');
    fireEvent.change(words, { target: { value: 'sam working, On Call ,' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save appearance' }));

    await waitFor(() =>
      expect(mocked.saveAppearance).toHaveBeenCalledWith({ ...SETTINGS, calendar_hide: ['sam working', 'On Call'] }),
    );
  });
});
