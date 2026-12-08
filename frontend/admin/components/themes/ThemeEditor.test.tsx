/**
 * One theme's page (ThemeEditor): a custom theme is edited only through token
 * controls (OKLCH sliders, closed choices), measured by the server as it
 * changes; Save stays off while a pair fails, and Fix contrast shows each move
 * before it is used; the preview wears the unsaved draft; a shipped theme is
 * read-only with Customize; Compare says each change in words.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { detail, FAIL, PASS, themeFile } from './fixtures.testutil';

const mocks = vi.hoisted(() => ({
  getTheme: vi.fn(),
  checkTheme: vi.fn(),
  saveTheme: vi.fn(),
  fixThemeContrast: vi.fn(),
  forkTheme: vi.fn(),
  compareTheme: vi.fn(),
  revertThemeToOriginal: vi.fn(),
  deleteTheme: vi.fn(),
  confirmDialog: vi.fn(async () => true),
}));

vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});
vi.mock('../ui/confirm', () => ({ confirmDialog: mocks.confirmDialog }));

import { ThemeEditor } from './ThemeEditor';
import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';

registerCatalog('en', adminWords);

const BOARDS = [
  { id: 'kitchen', name: 'Kitchen board', profile_id: 'pi', type: 'panel', version: 1, updated_at: '', published: true, widget_count: 3, kind: 'window' as const },
];

function editor(id = 'linen-custom', { compare = false } = {}) {
  const go = vi.fn();
  render(<ThemeEditor id={id} compare={compare} dashboards={BOARDS} go={go} />);
  return go;
}

const save = () => screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement;

beforeEach(() => {
  vi.clearAllMocks();
  mocks.getTheme.mockImplementation(async (id: string) => detail(id, id === 'linen' ? 'Linen' : 'Linen (custom)'));
  mocks.checkTheme.mockImplementation(async (theme) => ({ contrast: PASS, compiled: { id: theme.id, name: theme.name, attrs: { world: 'x' }, base: {}, stages: {} } }));
});

describe('the theme editor', () => {
  it('moves a colour on its OKLCH sliders, has it measured, and saves it', async () => {
    mocks.saveTheme.mockImplementation(async (theme) => ({ ...detail('linen-custom', 'Linen (custom)'), theme, panels_reloaded: 3 }));
    editor();
    expect(await screen.findByRole('heading', { level: 1, name: 'Linen (custom)' })).toBeTruthy();
    expect(save().disabled).toBe(true);
    fireEvent.click(screen.getByRole('button', { name: /Background/ }));
    fireEvent.change(screen.getByLabelText('Background: lightness'), { target: { value: '88' } });
    expect(screen.getByText('Not saved')).toBeTruthy();
    await waitFor(() => expect(mocks.checkTheme).toHaveBeenCalled());
    expect(mocks.checkTheme.mock.calls.at(-1)?.[0].tokens.stages.day.paper).toBe('oklch(88% 0.014 82)');
    await waitFor(() => expect(save().disabled).toBe(false));
    fireEvent.click(save());
    await waitFor(() => expect(mocks.saveTheme).toHaveBeenCalled());
    expect(mocks.saveTheme.mock.calls[0]?.[0].tokens.stages.day.paper).toBe('oklch(88% 0.014 82)');
    expect(await screen.findByText('Saved. 3 screens reload to wear it.')).toBeTruthy();
  });

  it('edits the night stage, the type and a closed axis, never free text', async () => {
    editor();
    await screen.findByRole('heading', { level: 1 });
    fireEvent.click(within(screen.getByRole('group', { name: 'Colors for' })).getByRole('button', { name: 'Night' }));
    fireEvent.click(screen.getByRole('button', { name: /^Text Change/ }));
    fireEvent.change(screen.getByLabelText('Text: lightness'), { target: { value: '66' } });
    fireEvent.change(screen.getByLabelText('Heading typeface'), { target: { value: 'newsreader' } });
    fireEvent.click(within(screen.getByRole('group', { name: 'Cards' })).getByRole('button', { name: 'Glass' }));
    await waitFor(() => {
      const sent = mocks.checkTheme.mock.calls.at(-1)?.[0];
      expect(sent?.tokens.stages.night.ink).toBe('oklch(66% 0.025 55)');
      expect(sent?.tokens.type.display).toBe('newsreader');
      expect(sent?.variants.chrome).toBe('glass');
    });
  });

  it('keeps Save off while contrast fails, says why, and fixes it after showing the moves', async () => {
    mocks.getTheme.mockResolvedValue(detail('linen-custom', 'Linen (custom)', { contrast: FAIL }));
    mocks.checkTheme.mockResolvedValueOnce({ contrast: FAIL, compiled: detail('linen-custom', 'x').compiled });
    const fixed = themeFile('linen-custom', 'Linen (custom)');
    fixed.tokens.stages.day.accent_text = 'oklch(41% 0.08 235)';
    mocks.fixThemeContrast.mockResolvedValue({
      theme: fixed, contrast: PASS,
      moves: [{ stage: 'day', token: 'accent_text', before: 'oklch(47% 0.08 235)', after: 'oklch(41% 0.08 235)' }],
    });
    editor();
    await screen.findByRole('heading', { level: 1 });
    expect(screen.getByText(/Save is off while one pair of colors is hard to read/)).toBeTruthy();
    expect(screen.getByText('3.9:1, needs 4.5')).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Our linen' } });
    await waitFor(() => expect(mocks.checkTheme).toHaveBeenCalled());
    expect(save().disabled).toBe(true);

    fireEvent.click(screen.getByRole('button', { name: 'Fix contrast' }));
    const moves = await screen.findByRole('heading', { name: 'Fix contrast changes one color' });
    const box = moves.parentElement as HTMLElement;
    expect(within(box).getByText('Day: Accent as text')).toBeTruthy();
    expect(within(box).getByText('lightness, from 47% to 41%')).toBeTruthy();
    // Nothing changed until it is used.
    expect(save().disabled).toBe(true);
    fireEvent.click(within(box).getByRole('button', { name: 'Use these colors' }));
    await waitFor(() => expect(mocks.checkTheme.mock.calls.at(-1)?.[0].tokens.stages.day.accent_text).toBe('oklch(41% 0.08 235)'));
    await waitFor(() => expect(save().disabled).toBe(false));
  });

  it('previews the unsaved draft in the frame, posted to it rather than saved', async () => {
    editor();
    await screen.findByRole('heading', { level: 1 });
    const frame = screen.getByTitle('Linen (custom) on Kitchen board') as HTMLIFrameElement;
    expect(frame.getAttribute('src')).toBe('/dashboards/kitchen?phase=day&theme=draft&device=wall');
    const post = vi.fn();
    Object.defineProperty(frame, 'contentWindow', { value: { postMessage: post }, configurable: true });
    fireEvent.change(screen.getByLabelText('Corners'), { target: { value: '4' } });
    await waitFor(() => expect(post).toHaveBeenCalledWith(
      expect.objectContaining({ type: 'homeframe:preview', phase: 'day', theme: expect.objectContaining({ id: 'linen-custom' }) }),
      window.location.origin,
    ));
    expect(mocks.saveTheme).not.toHaveBeenCalled();
  });

  it('opens a shipped theme read-only, with Customise', async () => {
    mocks.forkTheme.mockResolvedValue(detail('linen-custom-2', 'Linen (custom)'));
    const go = editor('linen');
    await screen.findByRole('heading', { level: 1, name: 'Linen' });
    expect(screen.queryByRole('button', { name: 'Save' })).toBeNull();
    expect(screen.queryByLabelText('Background: lightness')).toBeNull();
    expect(screen.queryByRole('button', { name: /Background/ })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Customize' }));
    await waitFor(() => expect(go).toHaveBeenCalledWith('themes/edit/linen-custom-2'));
  });

  it('compares with the original in words, and says when the original changed', async () => {
    mocks.getTheme.mockResolvedValue(detail('linen-custom', 'Linen (custom)', {
      origin: { kind: 'fork', from: 'linen', original_changed: true, original_name: 'Linen' },
    }));
    mocks.compareTheme.mockResolvedValue({ changes: [
      { path: 'tokens.stages.night.ink', original: 'oklch(68% 0.03 72)', custom: 'oklch(62% 0.03 72)' },
      { path: 'variants.chrome', original: 'outlined', custom: 'glass' },
    ] });
    editor('linen-custom', { compare: true });
    expect(await screen.findByText(/The original changed/)).toBeTruthy();
    const table = await screen.findByRole('table');
    expect(within(table).getByText('Night: Text')).toBeTruthy();
    expect(within(table).getByText('Cards')).toBeTruthy();
    expect(within(table).getByText('Glass')).toBeTruthy();
  });
});
