/**
 * The basic view's note on a screen's page (issue 77): there only for a screen
 * on the basic page, with the count of tiles it leaves out.
 */
import { render, screen } from '@testing-library/react';
import type { ReactNode } from 'react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('../help/HelpSheet', () => ({
  HelpLink: ({ article, children }: { article: string; children: ReactNode }) => <a href={`#help/${article}`}>{children}</a>,
}));

import adminWords from '../../../src/i18n/en/admin';
import { registerCatalog } from '../../../src/core/i18n.js';
import { BasicFaceNote } from './BasicFaceNote';

registerCatalog('en', adminWords);

const report = { at: '2026-12-11T09:00:00+00:00', shown: 3, skipped: 0, skipped_kinds: {}, attached: true };

describe('the basic view note', () => {
  it('is not there for a screen that shows the full boards', () => {
    const { container } = render(<BasicFaceNote report={undefined} />);
    expect(container.textContent).toBe('');
  });

  it('says the screen shows the basic view, and why', () => {
    render(<BasicFaceNote report={report} />);
    expect(screen.getByText(/shows the basic view/)).toBeTruthy();
    expect(screen.queryByText(/left out/)).toBeNull();
    expect(screen.getByRole('link', { name: 'What old iPads get' }).getAttribute('href')).toBe('#help/hardware-guide');
  });

  it('counts the tiles with no basic version', () => {
    const { rerender } = render(<BasicFaceNote report={{ ...report, skipped: 1, skipped_kinds: { camera: 1 } }} />);
    expect(screen.getByText(/1 tile of its board has no basic version and is left out\./)).toBeTruthy();
    rerender(<BasicFaceNote report={{ ...report, skipped: 3, skipped_kinds: { camera: 2, speaker: 1 } }} />);
    expect(screen.getByText(/3 tiles of its board have no basic version and are left out\./)).toBeTruthy();
  });
});
