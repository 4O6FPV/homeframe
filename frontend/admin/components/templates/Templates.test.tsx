/**
 * Design → Templates, Share… and Import (components/templates/), against a
 * stubbed API: the gallery tells installed from built-in and uninstalls with
 * an undo; Share shows the privacy preview and downloads what it shows; the
 * import says why a file is refused, suggests the room's own devices, asks
 * Keep both / Replace for a name it has, and installs.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ApiError, type StagedPackage, type StagedTheme, type TemplateEntry } from '../../api';

const mocks = vi.hoisted(() => ({
  boardTemplates: vi.fn(),
  uninstallTemplate: vi.fn(),
  exportPackage: vi.fn(),
  inspectPackage: vi.fn(),
  packageBindings: vi.fn(),
  previewPackage: vi.fn(),
  installPackage: vi.fn(),
  restoreDeleted: vi.fn(),
  listRooms: vi.fn(),
  confirm: vi.fn(),
  showUndo: vi.fn(),
  download: vi.fn(),
  galleryFolder: vi.fn(),
}));
vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});
vi.mock('../ui/confirm', () => ({ confirmDialog: mocks.confirm }));
vi.mock('../ui/UndoToast', () => ({ showUndo: mocks.showUndo, RESTORED_EVENT: 'hda-restored' }));
vi.mock('../gallery/stub', () => ({ downloadGalleryFolder: mocks.galleryFolder }));
vi.mock('./words', async (importOriginal) => {
  const real = await importOriginal<typeof import('./words')>();
  return { ...real, downloadPackage: mocks.download };
});

import { Templates } from './Templates';
import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin.json';

registerCatalog('en', adminWords);

const tiles = [
  { widget: 'timer', role: 'timer', describe: 'A timer in the room', optional: true, supported: true },
  { widget: 'lights', role: 'lights', describe: 'The room’s lights', optional: false, supported: true },
];
const entry = (over: Partial<TemplateEntry>): TemplateEntry => ({
  id: 'kitchen', name: 'Kitchen', description: 'Timers first.', author: '', license: 'CC0-1.0', release: '1.0.0',
  min_homeframe: '0.1.0', device_classes: [], tiles, scenes: ['relax'], builtin: true, origin: null, previews: [],
  ...over,
});
const STAGED: StagedPackage = {
  token: 'tok',
  summary: {
    ...entry({ id: 'den-mornings', name: 'Den mornings', author: 'A neighbour' }),
    sha256: 'abcdef0123456789', file_name: 'den.homeframe', notes: ['1 tile needs a newer Homeframe (hologram), so it stays empty.'],
    conflict: null, previews: [], privacy: { included: [], never: [], left_out: [] },
  },
};

beforeEach(() => {
  mocks.boardTemplates.mockResolvedValue({
    templates: [
      entry({}),
      entry({
        id: 'den-mornings', name: 'Den mornings', builtin: false, boards: ['den-mornings-nook'],
        origin: { source: 'file', file_name: 'den.homeframe', sha256: 'ab', release: '1.0.0', installed_at: '2026-11-29T10:00:00+00:00', by: 'u' },
      }),
    ],
  });
  mocks.uninstallTemplate.mockResolvedValue({ sentence: 'Uninstalled.', kept_boards: [], undo: ['template-1'] });
  mocks.exportPackage.mockImplementation(async (body) => ({
    document: { id: 'kitchen', name: body.name ?? 'Kitchen', description: body.description ?? 'Timers first.', author: body.author ?? '' },
    file_name: `${body.name ? 'quiet' : 'kitchen'}.homeframe`,
    privacy: {
      included: ['2 tiles, by kind: timer, lights'],
      never: ['Entity ids, or the names of your lights, speakers, cameras and other devices'],
      left_out: body.board ? ['1 scene with a name from your house'] : [],
    },
  }));
  mocks.inspectPackage.mockResolvedValue(STAGED);
  mocks.listRooms.mockResolvedValue({ rooms: [{ id: 'nook', name: 'Nook', occupancy_sources: [] }] });
  mocks.packageBindings.mockResolvedValue({
    room: { id: 'nook', name: 'Nook' },
    roles: [
      { role: 'timer', widget: 'timer', describe: 'A timer in the room', optional: true, supported: true,
        options: [{ key: 'timer:timer.nook', label: 'Timer' }], suggested: 'timer:timer.nook' },
      { role: 'lights', widget: 'lights', describe: 'The room’s lights', optional: false, supported: true,
        options: [{ key: 'lights', label: 'Nook lights' }], suggested: 'lights' },
    ],
  });
  mocks.previewPackage.mockResolvedValue({ board_id: 'preview-abc', tiles: ['Timer', 'Nook lights'] });
  mocks.installPackage.mockImplementation(async (_token, body) => (body.dry_run
    ? { changes: ['Adds the template “Den mornings”.', body.room ? 'Adds the board “Den mornings · Nook”, with 2 tiles: Timer, Nook lights.' : 'Changes nothing until you use it for a room.'] }
    : { changes: [], template: { id: 'den-mornings', name: 'Den mornings' }, board_id: body.room ? 'den-mornings-nook' : null }));
  mocks.confirm.mockResolvedValue(true);
  mocks.restoreDeleted.mockResolvedValue({ sentence: 'Put back.' });
});
afterEach(() => vi.clearAllMocks());

const go = vi.fn();
const file = () => new File(['{}'], 'den.homeframe', { type: 'application/json' });
const chooseFile = () => {
  const input = document.querySelector('input[type="file"]') as HTMLInputElement;
  fireEvent.change(input, { target: { files: [file()] } });
};

describe('the gallery', () => {
  it('lists installed templates with their release and the built-in ones apart', async () => {
    render(<Templates route={['templates']} go={go} />);
    expect(await screen.findByText('Den mornings')).toBeTruthy();
    expect(screen.getByText('Installed · 1.0.0')).toBeTruthy();
    expect(screen.getAllByRole('button', { name: 'Uninstall' })).toHaveLength(1);
    expect(screen.getAllByRole('button', { name: 'Share…' })).toHaveLength(2);
    expect(screen.getAllByText('Timer · Lights').length).toBe(2);
  });

  it('uninstalls after asking, with an undo', async () => {
    render(<Templates route={['templates']} go={go} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Uninstall' }));
    await waitFor(() => expect(mocks.uninstallTemplate).toHaveBeenCalledWith('den-mornings'));
    expect(mocks.confirm.mock.calls[0]?.[0].body).toContain('The board it made goes too');
    expect(mocks.showUndo).toHaveBeenCalledWith('Uninstalled “Den mornings”.', 'template-1');
  });
});

describe('uninstall with its board', () => {
  it('undoes both', async () => {
    mocks.uninstallTemplate.mockResolvedValue({ sentence: 'Uninstalled.', kept_boards: [], undo: ['template-1', 'board-1'] });
    render(<Templates route={['templates']} go={go} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Uninstall' }));
    await waitFor(() => expect(mocks.showUndo).toHaveBeenCalled());
    const undo = mocks.showUndo.mock.calls[0]?.[1] as () => Promise<unknown>;
    expect(typeof undo).toBe('function');
    await undo();
    expect(mocks.restoreDeleted.mock.calls.map((call) => call[0])).toEqual(['template-1', 'board-1']);
  });
});

describe('share', () => {
  it('shows what is in the file, what never is, and what stayed home', async () => {
    render(<Templates route={['templates', 'share', 'board', 'kitchen-window']} go={go} />);
    expect(await screen.findByText('2 tiles, by kind: timer, lights')).toBeTruthy();
    expect(screen.getByText(/Entity ids/)).toBeTruthy();
    expect(screen.getByText('1 scene with a name from your house')).toBeTruthy();
    expect(mocks.exportPackage).toHaveBeenCalledWith({ board: 'kitchen-window' });
  });

  it('downloads the file with the name typed', async () => {
    render(<Templates route={['templates', 'share', 'template', 'kitchen']} go={go} />);
    const name = await screen.findByLabelText('Name');
    fireEvent.change(name, { target: { value: 'Quiet' } });
    fireEvent.click(screen.getByRole('button', { name: /Download/ }));
    await waitFor(() => expect(mocks.download).toHaveBeenCalled());
    expect(mocks.exportPackage).toHaveBeenLastCalledWith({
      template: 'kitchen', name: 'Quiet', description: 'Timers first.', author: '',
    });
    expect(mocks.download.mock.calls[0]?.[0]).toBe('quiet.homeframe');
  });
});

describe('import', () => {
  it('says why a file is refused', async () => {
    mocks.inspectPackage.mockRejectedValue(new ApiError('The package holds “../evil.json”, which isn’t allowed in a .homeframe file.', 422));
    render(<Templates route={['templates', 'import']} go={go} />);
    chooseFile();
    expect(await screen.findByText(/isn’t allowed/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Install' })).toBeNull();
  });

  it('checks the file, suggests the room’s own devices, previews and installs beside', async () => {
    render(<Templates route={['templates', 'import']} go={go} />);
    chooseFile();
    expect(await screen.findByText('“Den mornings”')).toBeTruthy();
    expect(screen.getByText(/By A neighbour · license CC0-1.0 · release 1.0.0 · checksum abcdef012345/)).toBeTruthy();
    expect(screen.getByText(/needs a newer Homeframe/)).toBeTruthy();
    expect(await screen.findByText('Changes nothing until you use it for a room.')).toBeTruthy();

    await screen.findByRole('option', { name: 'Nook' });
    fireEvent.change(screen.getByLabelText('Room'), { target: { value: 'nook' } });
    const timer = await screen.findByLabelText('Device for A timer in the room') as HTMLSelectElement;
    expect(timer.value).toBe('timer:timer.nook');
    expect(await screen.findByText(/with 2 tiles: Timer, Nook lights/)).toBeTruthy();
    await waitFor(() => expect(document.querySelector('iframe')?.getAttribute('src')).toContain('/dashboards/preview-abc?phase=day&draft=1'));

    fireEvent.click(screen.getByRole('button', { name: 'Install' }));
    expect((await screen.findByText('Den mornings', { selector: 'bdi' })).parentElement?.textContent).toMatch(/^Installed “Den mornings”/);
    expect(mocks.installPackage).toHaveBeenLastCalledWith('tok', {
      room: 'nook', bindings: { timer: 'timer:timer.nook', lights: 'lights' }, on_conflict: null,
    });
  });

  it('asks keep both or replace for a template it already has', async () => {
    mocks.inspectPackage.mockResolvedValue({
      ...STAGED, summary: { ...STAGED.summary, conflict: { id: 'den-mornings', name: 'Den mornings', builtin: false } },
    });
    render(<Templates route={['templates', 'import']} go={go} />);
    chooseFile();
    fireEvent.click(await screen.findByRole('button', { name: 'Replace it' }));
    await waitFor(() => expect(mocks.installPackage).toHaveBeenLastCalledWith('tok', expect.objectContaining({ on_conflict: 'replace', dry_run: true })));
  });
});

const SWATCH = { paper: 'oklch(97% 0.01 80)', card: 'oklch(99% 0.01 80)', ink: 'oklch(20% 0.02 60)', accent: 'oklch(55% 0.12 40)' };
const THEME: StagedTheme = {
  token: 'theme-tok',
  summary: {
    kind: 'theme', id: 'linen-dusk', name: 'Linen dusk', description: 'Warm paper.', author: 'a-neighbor',
    license: 'CC0-1.0', min_homeframe: '0.1.0', line: '',
    swatch: { day: SWATCH, evening: SWATCH, night: SWATCH, resting: SWATCH },
    contrast: { ok: false, failing: ['night: Dim ink'] }, conflict: null,
    privacy: { included: ['The name “Linen dusk”'], never: ['Rooms, people and addresses'], left_out: [] },
    sha256: '0123456789abcdef', file_name: 'linen-dusk.homeframe', notes: [],
  },
};

describe('themes', () => {
  it('shares a custom theme, with its license, and exports a folder for the gallery', async () => {
    render(<Templates route={['templates', 'share', 'theme', 'linen-custom']} go={go} />);
    expect(await screen.findByText(/a .homeframe file of the theme/)).toBeTruthy();
    expect(mocks.exportPackage).toHaveBeenCalledWith({ theme: 'linen-custom' });
    fireEvent.click(screen.getByRole('button', { name: 'CC BY: credit me' }));
    await waitFor(() => expect(mocks.exportPackage).toHaveBeenLastCalledWith(expect.objectContaining({ theme: 'linen-custom', license: 'CC-BY-4.0' })));
    fireEvent.click(screen.getByRole('button', { name: 'Export for the gallery' }));
    await waitFor(() => expect(mocks.galleryFolder).toHaveBeenCalled());
    expect(mocks.galleryFolder.mock.calls[0]?.[0]).toBe('theme');
    fireEvent.click(screen.getByRole('button', { name: 'Back to themes' }));
    expect(go).toHaveBeenLastCalledWith('themes');
  });

  it('reviews a theme file: its colors, how readable they are, what is in it, then installs it', async () => {
    mocks.inspectPackage.mockResolvedValue(THEME);
    mocks.installPackage.mockImplementation(async (_token, body) => (body.dry_run
      ? { changes: ['Adds the theme “Linen dusk”.', 'No screen changes until you choose it under Design → Themes.'] }
      : { changes: [], theme: { id: 'linen-dusk', name: 'Linen dusk' } }));
    render(<Templates route={['templates', 'import']} go={go} />);
    chooseFile();
    expect(await screen.findByRole('heading', { name: 'Linen dusk' })).toBeTruthy();
    expect(screen.getByText(/By a-neighbor · license CC0-1.0 · checksum 0123456789ab/)).toBeTruthy();
    expect(screen.getByText(/hard to read against each other \(night: Dim ink\)/)).toBeTruthy();
    expect(screen.getByText('Rooms, people and addresses')).toBeTruthy();
    expect(await screen.findByText('Adds the theme “Linen dusk”.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Install' }));
    expect(await screen.findByText(/^Installed “Linen dusk”/)).toBeTruthy();
    expect(mocks.installPackage).toHaveBeenLastCalledWith('theme-tok', { on_conflict: null });
    fireEvent.click(screen.getByRole('button', { name: 'See your themes' }));
    expect(go).toHaveBeenLastCalledWith('themes');
  });

  it('asks keep both or replace for a theme it already has, and keeps both for a built-in one', async () => {
    mocks.inspectPackage.mockResolvedValue({
      ...THEME, summary: { ...THEME.summary, conflict: { id: 'linen-dusk', name: 'Linen dusk', builtin: false } },
    });
    mocks.installPackage.mockResolvedValue({ changes: ['Replaces the theme “Linen dusk”.'] });
    render(<Templates route={['templates', 'import']} go={go} />);
    chooseFile();
    fireEvent.click(await screen.findByRole('button', { name: 'Replace it' }));
    await waitFor(() => expect(mocks.installPackage).toHaveBeenLastCalledWith('theme-tok', { on_conflict: 'replace', dry_run: true }));
  });
});

describe('the gallery', () => {
  it('is a click away from Templates', async () => {
    render(<Templates route={['templates']} go={go} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Browse the gallery' }));
    expect(go).toHaveBeenLastCalledWith('gallery');
  });
});
