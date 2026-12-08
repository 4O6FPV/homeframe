/**
 * Boards — "who sees what": every screen and person, the board the one rule
 * gives them and why, and a screen showing something else right now says so.
 */

import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => ({
  ApiError: class extends Error {},
  api: {
    listPanels: vi.fn(),
    deleteDashboard: vi.fn(),
    whoSeesWhat: vi.fn(async () => ({
      screens: [
        { id: 'desk', name: 'Desk', room_id: 'office', board_id: 'office-window', entry_id: 'office-window',
          source: 'room', reason: "its room's board (Office)", showing: 'office-window', matches: true },
        { id: 'tab', name: 'Tablet', room_id: null, board_id: 'living-window', entry_id: 'living-window',
          source: 'screen', reason: 'picked for this screen', showing: 'office-window', matches: false },
      ],
      people: [{ id: 'alex', name: 'Alex', board_id: 'phone-window', source: 'person', reason: "Alex's board" }],
      guest_board_id: null,
    })),
  },
}));

import { DashboardList } from './Boards';
import { registerCatalog } from '../../src/core/i18n.js';
import adminWords from '../../src/i18n/en/admin';

registerCatalog('en', adminWords);

const board = (id: string, name: string) => ({ id, name, kind: 'window', published: true, profile_id: 'p', pages: [] });

describe('who sees what', () => {
  it('says which board each screen and phone gets, and why', async () => {
    render(
      <DashboardList
        dashboards={[board('office-window', 'Office'), board('living-window', 'Living room'), board('phone-window', 'Phone')] as never}
        profiles={[]}
        panels={[]}
        error={null}
        onOpen={() => undefined}
        onDeleted={() => undefined}
      />,
    );
    expect(await screen.findByText("Its room's board (Office)")).toBeTruthy();
    expect(screen.getByText("Alex's phone")).toBeTruthy();
    expect(screen.getByText("Alex's board")).toBeTruthy();
    expect([...document.querySelectorAll('.hda-chip')].some((chip) => chip.textContent === 'Showing Office right now')).toBe(true);
  });

  it('isolates a right-to-left board name in the list, the table and the warning chip', async () => {
    render(
      <DashboardList
        dashboards={[board('office-window', 'غرفة المعيشة 2'), board('living-window', 'Living room'), board('phone-window', 'Phone')] as never}
        profiles={[]}
        panels={[]}
        error={null}
        onOpen={() => undefined}
        onDeleted={() => undefined}
      />,
    );
    await screen.findByText("Its room's board (Office)");
    const shown = screen.getAllByText('غرفة المعيشة 2');
    // Every place the name is drawn on its own holds its own direction: the
    // list's button and the table cells in a <bdi>, never loose beside the English.
    expect(shown.length).toBeGreaterThan(0);
    for (const el of shown) expect(el.tagName === 'BDI' || el.getAttribute('dir') === 'auto').toBe(true);
    // In a sentence (the warning chip) the message isolates it (core/format isolate()).
    const chip = [...document.querySelectorAll('.hda-chip')].find((el) => el.textContent?.startsWith('Showing'));
    expect(chip?.textContent).toBe('Showing \u2068غرفة المعيشة 2\u2069 right now');
  });
});
