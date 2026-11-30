/**
 * Choosing from a row's "More…" menu in a test. jsdom has no real pointer, so
 * the menu is opened the way a keyboard opens it; its items render in a portal,
 * so they are found on the page rather than in the row.
 */
import { fireEvent, screen, within } from '@testing-library/react';

export function openMenu(row: HTMLElement) {
  fireEvent.keyDown(within(row).getByRole('button', { name: /^More for / }), { key: 'Enter' });
}

export function choose(row: HTMLElement, item: string) {
  openMenu(row);
  fireEvent.click(screen.getByRole('menuitem', { name: item }));
}
