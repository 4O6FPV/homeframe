import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ helpArticles: vi.fn(), helpArticle: vi.fn(), searchHelp: vi.fn() }));
vi.mock('../../api', async (importOriginal) => {
  const real = await importOriginal<typeof import('../../api')>();
  return { ...real, api: { ...real.api, ...mocks } };
});

import { HelpHost, HelpLink, openHelp } from './HelpSheet';
import { articleOf, parseBlocks } from './markdown';

const ARTICLE = {
  name: 'music-assistant', title: 'What Music Assistant adds',
  markdown: '# What Music Assistant adds\n\nIt plays **music**.\n\n## Steps\n\n1. Install it.\n2. See [Plex](plex.md) or [the site](https://example.org).\n',
};

describe('the help sheet', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.helpArticles.mockResolvedValue({ articles: [{ name: 'plex', title: 'Plex and Seasons', summary: 'TV rows.' }] });
    mocks.helpArticle.mockImplementation(async (name: string) => (name === 'plex'
      ? { name: 'plex', title: 'Plex and Seasons', markdown: '# Plex and Seasons\n\nRows.' } : ARTICLE));
    mocks.searchHelp.mockResolvedValue({ results: [{ name: 'plex', title: 'Plex and Seasons', line: 'Rows.' }] });
  });

  it('opens an article from a link, as text, and follows a link to another article', async () => {
    render(<><HelpHost /><HelpLink article="music-assistant">About it</HelpLink></>);
    fireEvent.click(screen.getByRole('link', { name: 'About it' }));
    expect(await screen.findByRole('heading', { name: 'What Music Assistant adds' })).toBeTruthy();
    expect(screen.getByText('music').tagName).toBe('STRONG');
    expect(screen.getByRole('link', { name: 'the site' }).getAttribute('rel')).toBe('noopener noreferrer');
    fireEvent.click(screen.getByRole('link', { name: 'Plex' }));
    expect(await screen.findByRole('heading', { name: 'Plex and Seasons' })).toBeTruthy();
  });

  it('searches every article', async () => {
    render(<HelpHost />);
    act(() => openHelp());
    fireEvent.change(await screen.findByLabelText('Search help'), { target: { value: 'plex rows' } });
    await waitFor(() => expect(mocks.searchHelp).toHaveBeenCalledWith('plex rows'));
    expect(await screen.findByRole('list', { name: 'Search results' })).toBeTruthy();
  });
});

describe('the help Markdown', () => {
  it('knows its blocks', () => {
    expect(parseBlocks('# T\n\n- a\n- b\n\ntext').map((b) => b.kind)).toEqual(['h', 'ul', 'p']);
  });

  it('draws a table as a table', () => {
    const blocks = parseBlocks('Intro\n\n| Pi | What you get |\n|---|---|\n| Pi 5 | Everything |\n\nAfter');
    expect(blocks.map((b) => b.kind)).toEqual(['p', 'table', 'p']);
    const table = blocks[1] as { head: string[]; rows: string[][] };
    expect(table.head).toEqual(['Pi', 'What you get']);
    expect(table.rows).toEqual([['Pi 5', 'Everything']]);
  });

  it('tells article links from web links', () => {
    expect(articleOf('plex.md')).toBe('plex');
    expect(articleOf('help:plex')).toBe('plex');
    expect(articleOf('https://example.org')).toBeNull();
    expect(articleOf('javascript:alert(1)')).toBeNull();
  });
});
