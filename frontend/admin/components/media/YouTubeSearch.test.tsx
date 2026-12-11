/**
 * Settings → Integrations → YouTube search (YouTubeSearch, #265): the
 * household's own key is saved and removed, never shown; the card says when
 * the feature is off and links YouTube's terms and Google's privacy policy.
 */

import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { registerCatalog } from '../../../src/core/i18n.js';
import adminWords from '../../../src/i18n/en/admin';

const mocks = vi.hoisted(() => ({
  youtubeConfig: vi.fn(), saveYouTubeKey: vi.fn(), removeYouTubeKey: vi.fn(), clearYouTubeRecent: vi.fn(),
}));

vi.mock('../../api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../api')>()),
  api: mocks,
}));

import { YouTubeSearch } from './YouTubeSearch';

registerCatalog('en', adminWords);

beforeEach(() => {
  for (const mock of Object.values(mocks)) mock.mockReset();
});

describe('the household’s YouTube API key', () => {
  it('says the feature is off and that no key is set, with the terms beside it', async () => {
    mocks.youtubeConfig.mockResolvedValue({ enabled: false, key_set: false, recent: 0 });
    const { container } = render(<YouTubeSearch />);
    await waitFor(() => expect(container.querySelector('[data-youtube="off"]')).not.toBeNull());
    expect(container.querySelector('[data-youtube-key="none"]')).not.toBeNull();
    expect(screen.getByText('YouTube Terms of Service').getAttribute('href')).toBe('https://www.youtube.com/t/terms');
    expect(screen.getByText('Google Privacy Policy').getAttribute('href')).toBe('https://policies.google.com/privacy');
    expect(screen.queryByText('Remove the key')).toBeNull();
  });

  it('saves a key, then shows only that one is set', async () => {
    mocks.youtubeConfig.mockResolvedValue({ enabled: true, key_set: false, recent: 0 });
    mocks.saveYouTubeKey.mockResolvedValue({ enabled: true, key_set: true });
    const { container } = render(<YouTubeSearch />);
    const field = await screen.findByLabelText('YouTube Data API key');
    fireEvent.change(field, { target: { value: ' a-key-0123456789 ' } });
    fireEvent.click(screen.getByText('Save'));
    await waitFor(() => expect(container.querySelector('[data-youtube-key="set"]')).not.toBeNull());
    expect(mocks.saveYouTubeKey).toHaveBeenCalledWith('a-key-0123456789');
    expect((field as HTMLInputElement).value).toBe('');
    expect(container.textContent).not.toContain('a-key-0123456789');
  });

  it('says what the server said when YouTube refuses the key, and keeps nothing', async () => {
    mocks.youtubeConfig.mockResolvedValue({ enabled: true, key_set: false, recent: 0 });
    mocks.saveYouTubeKey.mockRejectedValue(new Error('YouTube did not accept the API key'));
    const { container } = render(<YouTubeSearch />);
    fireEvent.change(await screen.findByLabelText('YouTube Data API key'), { target: { value: 'wrong-key-000' } });
    fireEvent.click(screen.getByText('Save'));
    await screen.findByText('YouTube did not accept the API key');
    expect(container.querySelector('[data-youtube-key="none"]')).not.toBeNull();
  });

  it('removes the key and clears the recent row', async () => {
    mocks.youtubeConfig.mockResolvedValue({ enabled: true, key_set: true, recent: 3 });
    mocks.removeYouTubeKey.mockResolvedValue({ enabled: true, key_set: false });
    mocks.clearYouTubeRecent.mockResolvedValue({ ok: true });
    const { container } = render(<YouTubeSearch />);
    fireEvent.click(await screen.findByText('Clear recently played'));
    await waitFor(() => expect(mocks.clearYouTubeRecent).toHaveBeenCalled());
    await waitFor(() => expect(screen.queryByText('Clear recently played')).toBeNull());
    fireEvent.click(screen.getByText('Remove the key'));
    await waitFor(() => expect(container.querySelector('[data-youtube-key="none"]')).not.toBeNull());
  });
});
