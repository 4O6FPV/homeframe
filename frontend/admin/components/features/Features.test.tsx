import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ features: vi.fn(), switchFeature: vi.fn() }));
vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});

import type { FeatureCatalog, FeatureInfo } from '../../api/features';
vi.mock('./connectionFor', () => ({
  CONNECTION_FOR: { music_assistant: { section: 'connection-music', Form: () => <p>the Music Assistant form</p> } },
}));

import { Features } from './Features';
import { ConnectionsOverview } from './ConnectionsOverview';
import { FeatureGate } from './FeatureGate';
import { DependencyBadge } from './DependencyBadge';
import { _setFeatures } from './useFeatures';

const MA = {
  id: 'music_assistant', name: 'Music Assistant', kind: 'service', core: false, state: 'missing' as const,
  checked: true, what_it_is: 'A music server.', why: 'Music on screens.', setup_link: '', help: 'music-assistant',
};

function feature(over: Partial<FeatureInfo>): FeatureInfo {
  return {
    id: 'music_mode', name: 'Whole-house music', tier: 'optional', maturity: 'stable', maturity_note: '',
    summary: 'One queue in any rooms.',
    devices: ['wall'], where: 'Household → Music', help: 'music-assistant', enabled: false,
    state: 'unavailable', builds_on: [],
    needs: [{ ids: ['music_assistant'], required: true, explanation: 'Needs Music Assistant to play.', adds: '',
      help: 'music-assistant', satisfied: false, dependency: MA }],
    ...over,
  };
}

const CATALOG: FeatureCatalog = {
  migrated: 'fresh',
  features: [
    feature({}),
    feature({ id: 'boards', name: 'Boards', tier: 'core', enabled: true, state: 'ready', needs: [], summary: 'What screens show.' }),
    feature({ id: 'weather', name: 'Weather', tier: 'recommended', enabled: true, state: 'ready', needs: [], summary: 'The forecast.' }),
    feature({
      id: 'tablet_voice', name: 'Tablet as a voice assistant', enabled: false, state: 'ready', needs: [],
      summary: 'A tablet listens for a wake word.', maturity: 'beta',
      maturity_note: 'Built and unit-tested, but not yet run on a real tablet. Tell us on GitHub how it went.',
    }),
  ],
  dependencies: [MA],
  attention: [],
};

describe('Features', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.features.mockResolvedValue(CATALOG);
    mocks.switchFeature.mockResolvedValue({ id: 'music_mode', enabled: true });
    _setFeatures(CATALOG);
  });

  it('lists features by tier, core with no switch', () => {
    render(<Features />);
    expect(screen.getByRole('heading', { name: 'Recommended' })).toBeTruthy();
    expect(screen.getByRole('heading', { name: 'Optional' })).toBeTruthy();
    const boards = screen.getByRole('listitem', { name: 'Boards' });
    expect(within(boards).queryByRole('switch')).toBeNull();
    expect(within(boards).getByText('Always on')).toBeTruthy();
  });

  it('turns a feature on and says what it still needs', async () => {
    render(<Features />);
    const music = screen.getByRole('listitem', { name: 'Whole-house music' });
    fireEvent.click(within(music).getByRole('switch'));
    await waitFor(() => expect(mocks.switchFeature).toHaveBeenCalledWith('music_mode', true));
    expect(await screen.findByText('Whole-house music is on. Set up Music Assistant below so it can work.')).toBeTruthy();
    // The walk-through: only what it still needs, with its connection form in place.
    const walk = within(music).getByRole('region', { name: 'Set up what Whole-house music needs' });
    expect(within(walk).getByText('Needs Music Assistant to play.')).toBeTruthy();
    expect(within(walk).getByText('the Music Assistant form')).toBeTruthy();
  });

  it('marks a beta feature with a badge that opens its note, and no other', () => {
    render(<Features />);
    const voice = screen.getByRole('listitem', { name: 'Tablet as a voice assistant' });
    // A word, in a real button (keyboard-reachable), named for what it opens.
    const badge = within(voice).getByRole('button', { name: /^Beta \(what this means\)$/ });
    expect(badge.textContent).toContain('Beta');
    expect(badge.getAttribute('aria-expanded')).toBe('false');
    const note = document.getElementById(badge.getAttribute('aria-controls')!)!;
    expect(note.hidden).toBe(true);
    fireEvent.click(badge);
    expect(badge.getAttribute('aria-expanded')).toBe('true');
    expect(note.hidden).toBe(false);
    expect(note.textContent).toContain('not yet run on a real tablet');
    fireEvent.click(badge);
    expect(note.hidden).toBe(true);
    // A stable feature has none.
    const music = screen.getByRole('listitem', { name: 'Whole-house music' });
    expect(within(music).queryByRole('button', { name: /Beta/ })).toBeNull();
  });

  it('filters by on and off, and by name', () => {
    render(<Features />);
    fireEvent.click(screen.getByRole('button', { name: /^Off/ }));
    expect(screen.queryByRole('listitem', { name: 'Weather' })).toBeNull();
    expect(screen.getByRole('listitem', { name: 'Whole-house music' })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'All' }));
    fireEvent.change(screen.getByLabelText('Find a feature'), { target: { value: 'forecast' } });
    expect(screen.getByRole('listitem', { name: 'Weather' })).toBeTruthy();
    expect(screen.queryByRole('listitem', { name: 'Whole-house music' })).toBeNull();
  });
});

describe('Connections, by dependency', () => {
  beforeEach(() => _setFeatures({ ...CATALOG, dependencies: [
    { ...MA, used_by: ['music_mode'] },
    { ...MA, id: 'bermuda', name: 'Bermuda', state: 'working' as const, help: 'bermuda', used_by: ['room_presence'] },
  ] }));

  it('lists what features use, worst first, with where each is set up', () => {
    render(<ConnectionsOverview />);
    const items = screen.getAllByRole('listitem');
    expect(items[0]!.textContent).toContain('Music Assistant');
    expect(items[0]!.textContent).toContain('Used by Whole-house music.');
    expect(within(items[0]!).getByRole('button', { name: 'Set up' })).toBeTruthy();
    // Set up in Home Assistant: no form here, the article says how.
    expect(within(items[1]!).getByText('In Home Assistant')).toBeTruthy();
    expect(within(items[1]!).getByRole('link', { name: 'How' })).toBeTruthy();
  });
});

describe('a page whose feature is off', () => {
  beforeEach(() => _setFeatures(CATALOG));

  it('says so, with the switch, instead of its controls', () => {
    render(<FeatureGate feature="music_mode"><p>the music page</p></FeatureGate>);
    expect(screen.queryByText('the music page')).toBeNull();
    expect(screen.getByText('Whole-house music is off')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Turn on Whole-house music' })).toBeTruthy();
  });

  it('says a beta feature is beta before it is turned on', () => {
    render(<FeatureGate feature="tablet_voice"><p>the voice page</p></FeatureGate>);
    expect(screen.getByText(/not yet run on a real tablet/)).toBeTruthy();
  });

  it('shows the page when it is on', () => {
    render(<FeatureGate feature="weather"><p>the weather page</p></FeatureGate>);
    expect(screen.getByText('the weather page')).toBeTruthy();
  });
});

describe('the dependency badge', () => {
  beforeEach(() => _setFeatures(CATALOG));

  it('names what is missing, with its article', () => {
    render(<DependencyBadge feature="music_mode" />);
    expect(screen.getByText(/Needs Music Assistant to play\./)).toBeTruthy();
    expect(screen.getByRole('link', { name: 'About Music Assistant' })).toBeTruthy();
  });

  it('is silent when the feature is ready', () => {
    const { container } = render(<DependencyBadge feature="weather" />);
    expect(container.textContent).toBe('');
  });
});
