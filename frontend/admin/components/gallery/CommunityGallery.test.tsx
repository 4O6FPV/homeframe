/**
 * Design → Gallery (components/gallery/), against a stubbed API: the entries
 * with their pictures, licenses and needs; the filters; "Try in the demo"
 * leaving with nothing about the house; Install staging the entry and opening
 * the usual review (a board's ImportTemplate, a theme's ThemeReview); a custom
 * tile marked reviewed and signed, its review showing everything it asks for
 * and installing only the fingerprint shown; and a gallery that can't be
 * reached saying so with a way to try again.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { ApiError, type GalleryEntry, type GalleryListing, type InspectedTile, type StagedPackage, type StagedTheme } from '../../api';

const mocks = vi.hoisted(() => ({
  galleryEntries: vi.fn(),
  stageGalleryEntry: vi.fn(),
  installPackage: vi.fn(),
  listRooms: vi.fn(),
  reviewGalleryTile: vi.fn(),
  installGalleryTile: vi.fn(),
}));
vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});

import { CommunityGallery } from './CommunityGallery';
import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';

registerCatalog('en', adminWords);
import { galleryFolder, galleryStub } from './stub';

const entry = (over: Partial<GalleryEntry>): GalleryEntry => ({
  id: 'kitchen-counter', kind: 'board', title: 'Kitchen counter', author: 'homeframe',
  description: 'Timers first, then the lights and music.', devices: ['tablet', 'wall'],
  requires: [{ id: 'home_assistant', name: 'Home Assistant' }], license: 'CC0-1.0',
  preview: '/api/gallery/kitchen-counter/preview', preview_alt: 'A kitchen tablet with two timers.',
  preview_size: [1280, 800], demo: 'https://example.test/homeframe/demo/?device=tablet&room=kitchen&gallery=kitchen-counter',
  based_on: null, based_on_name: null, download: 'https://example.test/homeframe/gallery/kitchen-counter/kitchen-counter.homeframe',
  sha256: 'ab'.repeat(32), installed: false, tile: null,
  ...over,
});
const LISTING: GalleryListing = {
  source: 'example.test',
  page: 'https://example.test/homeframe/gallery/',
  contribute: 'https://example.test/homeframe/SUBMIT-TO-GALLERY/',
  skipped: 0,
  unsigned: 0,
  withdrawn: 0,
  tiles_on: true,
  entries: [
    entry({}),
    entry({
      id: 'family-board', title: 'Family board', devices: ['wall', 'tablet', 'phone'], requires: [],
      license: 'CC-BY-4.0', demo: 'https://example.test/homeframe/demo/?device=wall&solo=1&gallery=family-board',
      installed: true,
    }),
    entry({
      id: 'entryway-eink', title: 'Entryway e-ink', devices: ['eink'], demo: null,
    }),
    entry({
      id: 'harbor', kind: 'theme', title: 'Harbor', devices: ['wall', 'tablet', 'phone', 'tv'], requires: [],
      based_on: 'clear', based_on_name: 'Clear',
    }),
  ],
};
const STAGED_BOARD: StagedPackage = {
  token: 'tok',
  summary: {
    id: 'kitchen-counter', name: 'Kitchen counter', description: 'Timers first.', author: 'homeframe', license: 'CC0-1.0',
    release: '1.0.0', min_homeframe: '0.1.0', device_classes: ['tablet'],
    tiles: [{ widget: 'timer', role: 'timer', describe: 'A timer in the room', optional: true, supported: true }],
    scenes: ['cooking'], kind: 'board', sha256: 'abcdef0123456789', file_name: 'kitchen-counter.homeframe', notes: [],
    conflict: null, previews: [], privacy: { included: [], never: ['Rooms, people and addresses'], left_out: [] },
    source: 'gallery',
    gallery: {
      id: 'kitchen-counter', title: 'Kitchen counter', author: 'homeframe', license: 'CC0-1.0',
      preview: '/api/gallery/kitchen-counter/preview', preview_alt: 'A kitchen tablet with two timers.',
    },
  },
};
const SWATCH = { paper: 'oklch(97% 0.01 230)', card: 'oklch(99% 0 0)', ink: 'oklch(18% 0.02 230)', accent: 'oklch(50% 0.13 230)' };
const STAGED_THEME: StagedTheme = {
  token: 'theme-tok',
  summary: {
    kind: 'theme', id: 'harbor', name: 'Harbor', description: 'Sea blue on white.', author: 'homeframe',
    license: 'CC0-1.0', min_homeframe: '0.1.0', line: '',
    swatch: { day: SWATCH, evening: SWATCH, night: SWATCH, resting: SWATCH },
    contrast: { ok: true, failing: [] }, conflict: null,
    privacy: { included: ['The name “Harbor”'], never: ['Rooms, people and addresses'], left_out: [] },
    sha256: '0123456789abcdef', file_name: 'harbor.homeframe', notes: [], source: 'gallery',
    gallery: {
      id: 'harbor', title: 'Harbor', author: 'homeframe', license: 'CC0-1.0',
      preview: '/api/gallery/harbor/preview', preview_alt: 'A wall screen in sea blue.',
    },
  },
};

const go = vi.fn();
const cards = () => screen.getAllByRole('listitem').filter((item) => item.hasAttribute('data-gallery-entry'));

beforeEach(() => {
  mocks.galleryEntries.mockResolvedValue(LISTING);
  mocks.listRooms.mockResolvedValue({ rooms: [] });
  mocks.installPackage.mockImplementation(async (_token: string, body: { dry_run?: boolean }) => (body.dry_run
    ? { changes: ['Adds it.'] }
    : { changes: [], template: { id: 'kitchen-counter', name: 'Kitchen counter' }, theme: { id: 'harbor', name: 'Harbor' } }));
});
afterEach(() => vi.clearAllMocks());

describe('the gallery', () => {
  it('shows every entry with its picture, author, license and needs', async () => {
    render(<CommunityGallery route={['gallery']} go={go} />);
    expect(await screen.findByRole('heading', { name: 'Kitchen counter' })).toBeTruthy();
    expect(cards()).toHaveLength(4);
    const kitchen = within(cards()[0]!);
    expect((kitchen.getByRole('img') as HTMLImageElement).alt).toBe('A kitchen tablet with two timers.');
    expect(kitchen.getByText('By homeframe · CC0')).toBeTruthy();
    expect(kitchen.getByText('For Tablet, Wall · needs Home Assistant')).toBeTruthy();
    const family = within(cards()[1]!);
    expect(family.getByText('Installed')).toBeTruthy();
    expect(family.getByText('By homeframe · CC BY')).toBeTruthy();
    expect(family.getByText(/needs nothing extra/)).toBeTruthy();
    expect(within(cards()[3]!).getByText('The demo shows Clear, the theme it starts from.')).toBeTruthy();
    expect(screen.getByText('The list comes from example.test; nothing about this house is sent.', { exact: false })).toBeTruthy();
  });

  it('opens the demo in a new tab, sending nothing about the house', async () => {
    render(<CommunityGallery route={['gallery']} go={go} />);
    await screen.findByRole('heading', { name: 'Kitchen counter' });
    const link = within(cards()[0]!).getByRole('link', { name: /Try in the demo/ }) as HTMLAnchorElement;
    expect(link.href).toBe(LISTING.entries[0]!.demo);
    expect(link.target).toBe('_blank');
    expect(link.rel).toBe('noopener noreferrer');
    expect(link.getAttribute('referrerpolicy')).toBe('no-referrer');
    // The demo has no e-ink screen: no link rather than a wrong one.
    expect(within(cards()[2]!).queryByRole('link', { name: /Try in the demo/ })).toBeNull();
  });

  it('filters by kind, screen and what an entry needs', async () => {
    render(<CommunityGallery route={['gallery']} go={go} />);
    await screen.findByRole('heading', { name: 'Kitchen counter' });
    fireEvent.click(screen.getByRole('button', { name: 'Themes' }));
    expect(cards().map((card) => card.dataset.galleryEntry)).toEqual(['harbor']);
    fireEvent.click(screen.getByRole('button', { name: 'All' }));
    fireEvent.change(screen.getByLabelText('Screen'), { target: { value: 'eink' } });
    expect(cards().map((card) => card.dataset.galleryEntry)).toEqual(['entryway-eink']);
    fireEvent.change(screen.getByLabelText('Screen'), { target: { value: '' } });
    fireEvent.change(screen.getByLabelText('Works with'), { target: { value: '-' } });
    expect(cards().map((card) => card.dataset.galleryEntry)).toEqual(['family-board', 'harbor']);
    fireEvent.change(screen.getByLabelText('Works with'), { target: { value: 'home_assistant' } });
    expect(cards().map((card) => card.dataset.galleryEntry)).toEqual(['kitchen-counter', 'entryway-eink']);
    expect(screen.getByText('2 shown')).toBeTruthy();
  });

  it('says when the gallery can’t be reached, and tries again fresh', async () => {
    mocks.galleryEntries.mockRejectedValueOnce(new ApiError('Couldn’t reach the gallery. Check this server’s internet connection and try again.', 502));
    render(<CommunityGallery route={['gallery']} go={go} />);
    expect(await screen.findByText(/Couldn’t reach the gallery/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByRole('heading', { name: 'Kitchen counter' })).toBeTruthy();
    expect(mocks.galleryEntries).toHaveBeenLastCalledWith(true);
  });

  it('opens an entry to install it', async () => {
    render(<CommunityGallery route={['gallery']} go={go} />);
    await screen.findByRole('heading', { name: 'Kitchen counter' });
    fireEvent.click(within(cards()[0]!).getByRole('button', { name: 'Install…' }));
    expect(go).toHaveBeenLastCalledWith('gallery/kitchen-counter');
  });
});

describe('installing from the gallery', () => {
  it('reviews a board as any file, without choosing one, and installs it', async () => {
    mocks.stageGalleryEntry.mockResolvedValue(STAGED_BOARD);
    render(<CommunityGallery route={['gallery', 'kitchen-counter']} go={go} />);
    expect(await screen.findByText('“Kitchen counter”')).toBeTruthy();
    expect(mocks.stageGalleryEntry).toHaveBeenCalledWith('kitchen-counter');
    expect(screen.getByText('From the community gallery · by homeframe · CC0')).toBeTruthy();
    expect(screen.queryByText('Choose the file')).toBeNull();
    expect(await screen.findByText('Adds it.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Install' }));
    await waitFor(() => expect(mocks.installPackage).toHaveBeenLastCalledWith('tok', { room: null, on_conflict: null }));
    fireEvent.click(screen.getByRole('button', { name: 'Back to the gallery' }));
    expect(go).toHaveBeenLastCalledWith('gallery');
  });

  it('reviews a theme with its colors and installs it', async () => {
    mocks.stageGalleryEntry.mockResolvedValue(STAGED_THEME);
    render(<CommunityGallery route={['gallery', 'harbor']} go={go} />);
    expect(await screen.findByRole('heading', { name: 'Harbor' })).toBeTruthy();
    expect(screen.getByText('Every color is easy to read against the ones it sits on.')).toBeTruthy();
    expect((screen.getByAltText('A wall screen in sea blue.') as HTMLImageElement).src).toContain('/api/gallery/harbor/preview');
    expect(await screen.findByText('Adds it.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Install' }));
    expect(await screen.findByText(/^Installed “Harbor”/)).toBeTruthy();
  });

  it('says why an entry can’t be installed', async () => {
    mocks.stageGalleryEntry.mockRejectedValue(new ApiError('This file doesn’t match the gallery’s list, so nothing was installed.', 409));
    render(<CommunityGallery route={['gallery', 'harbor']} go={go} />);
    expect(await screen.findByText(/doesn’t match the gallery’s list/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Install' })).toBeNull();
  });
});

const FINGERPRINT = 'c0ffee'.repeat(10) + 'beef';
const TILE_ENTRY = entry({
  id: 'porch-glow', kind: 'tile', title: 'Porch glow', author: 'a-neighbor', license: 'MIT', demo: null,
  description: 'A lamp, large.', preview: '/api/gallery/porch-glow/preview', preview_alt: 'A tile.',
  tile: { version: '1.3.0', fingerprint: FINGERPRINT, installed_version: '1.2.0', update: true },
});
const TILE_LISTING: GalleryListing = { ...LISTING, unsigned: 2, entries: [...LISTING.entries, TILE_ENTRY] };
const REVIEWED: InspectedTile = {
  tile: {
    id: 'porch-glow', name: 'Porch glow', version: '1.3.0', api: 2, description: 'A lamp, large.', author: 'a-neighbor',
    license: 'MIT', hash: FINGERPRINT, bytes: 900,
    entities: [{ slot: 'lamp', label: 'A lamp', domains: ['light'], attributes: [], actions: ['light.toggle'], optional: false }],
  },
  installed: false,
  revoked: null,
  other_versions: [{ version: '1.2.0', hash: 'ab'.repeat(32) }],
  gallery: {
    id: 'porch-glow', title: 'Porch glow', author: 'a-neighbor', license: 'MIT',
    preview: '/api/gallery/porch-glow/preview', preview_alt: 'A tile.', reviewed: true,
  },
};

describe('custom tiles from the gallery', () => {
  it('marks a tile reviewed and signed, says a newer version is out, and counts the unsigned', async () => {
    mocks.galleryEntries.mockResolvedValue(TILE_LISTING);
    render(<CommunityGallery route={['gallery']} go={go} />);
    await screen.findByRole('heading', { name: 'Porch glow' });
    const card = within(cards()[4]!);
    expect(card.getByText('Custom tile')).toBeTruthy();
    expect(card.getByText('Reviewed and signed')).toBeTruthy();
    expect(card.getByText('By a-neighbor · MIT · Version 1.3.0')).toBeTruthy();
    expect(card.getByText('Version 1.2.0 is installed; this one is newer')).toBeTruthy();
    expect(card.queryByRole('link', { name: /Try in the demo/ })).toBeNull();
    expect(screen.getByText(/2 custom tiles in the list aren’t shown/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Custom tiles' }));
    expect(cards().map((one) => one.dataset.galleryEntry)).toEqual(['porch-glow']);
  });

  it('can’t be installed while Custom tiles are off', async () => {
    mocks.galleryEntries.mockResolvedValue({ ...TILE_LISTING, tiles_on: false });
    render(<CommunityGallery route={['gallery']} go={go} />);
    await screen.findByRole('heading', { name: 'Porch glow' });
    const card = within(cards()[4]!);
    expect(card.getByText('Switch on Custom tiles under Features to install it.')).toBeTruthy();
    expect((card.getByRole('button', { name: 'Install…' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('reviews everything it asks for, then installs exactly the fingerprint shown', async () => {
    mocks.galleryEntries.mockResolvedValue(TILE_LISTING);
    mocks.reviewGalleryTile.mockResolvedValue(REVIEWED);
    mocks.installGalleryTile.mockResolvedValue({ tile: REVIEWED.tile, new: true });
    render(<CommunityGallery route={['gallery', 'porch-glow']} go={go} />);
    expect(await screen.findByRole('heading', { name: 'Add “Porch glow”?' })).toBeTruthy();
    expect(mocks.stageGalleryEntry).not.toHaveBeenCalled();
    expect(screen.getByText('Reviewed and signed')).toBeTruthy();
    expect(screen.getByText('Reads A lamp: one of your lights')).toBeTruthy();
    expect(screen.getByText('Wants to: switch it on and off')).toBeTruthy();
    expect(screen.getByText(FINGERPRINT)).toBeTruthy();
    expect(screen.getByText(/isn’t a promise it’s safe/)).toBeTruthy();
    expect(mocks.installGalleryTile).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Add this tile' }));
    await waitFor(() => expect(mocks.installGalleryTile).toHaveBeenCalledWith('porch-glow', FINGERPRINT));
    expect(await screen.findByText(/^Added “Porch glow”/)).toBeTruthy();
  });

  it('refuses a tile the gallery withdrew', async () => {
    mocks.galleryEntries.mockResolvedValue(TILE_LISTING);
    mocks.reviewGalleryTile.mockResolvedValue({ ...REVIEWED, revoked: 'security' });
    render(<CommunityGallery route={['gallery', 'porch-glow']} go={go} />);
    expect(await screen.findByText(/withdrew this tile \(a security problem\)/)).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Add this tile' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('says why a tile that doesn’t match its signature wasn’t opened', async () => {
    mocks.galleryEntries.mockResolvedValue(TILE_LISTING);
    mocks.reviewGalleryTile.mockRejectedValue(new ApiError('This tile doesn’t match what the gallery’s maintainers signed, so it wasn’t opened and nothing was installed.', 422));
    render(<CommunityGallery route={['gallery', 'porch-glow']} go={go} />);
    expect(await screen.findByText(/doesn’t match what the gallery’s maintainers signed/)).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Add this tile' })).toBeNull();
  });
});

describe('export for the gallery', () => {
  const board = {
    id: 'quiet-mornings', name: 'Quiet mornings', description: '', author: '', license: 'CC-BY-4.0',
    device_classes: ['tablet'],
    roles: { timer: { describe: 'A timer', optional: true }, lights: { describe: 'Lights', optional: false }, tv: { describe: 'TV', optional: false } },
    layout: { tiles: [{ widget: 'timer', bind: 'timer' }, { widget: 'lights', bind: 'lights' }, { widget: 'tv', bind: 'tv' }] },
  };

  it('fills in what this Homeframe knows and leaves the rest to the sharer', () => {
    const stub = galleryStub('board', board);
    expect(stub).toMatchObject({
      format: 'homeframe-gallery/v1', id: 'quiet-mornings', kind: 'board', title: 'Quiet mornings', author: '',
      devices: ['tablet'], license: 'CC-BY-4.0', package: 'quiet-mornings.homeframe', preview: 'preview.png',
      preview_alt: '', demo: null, based_on: null,
    });
    // An optional tile needs nothing; the others say what they need.
    expect(stub.requires).toEqual(['home_assistant', 'media_players']);
    expect(galleryStub('theme', { id: 'harbor', name: 'Harbor', description: 'Sea blue.', author: '' }).requires).toEqual([]);
  });

  it('zips the folder the gallery takes', () => {
    const bytes = galleryFolder('board', { document: board, file_name: 'quiet-mornings.homeframe', privacy: { included: [], never: [], left_out: [] } });
    const text = new TextDecoder().decode(bytes);
    expect(text).toContain('quiet-mornings/gallery.json');
    expect(text).toContain('quiet-mornings/quiet-mornings.homeframe');
    expect(text).toContain('"format": "homeframe-gallery/v1"');
  });
});
