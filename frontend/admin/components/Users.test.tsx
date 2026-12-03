/**
 * Users & phones (the screen that ends curl-only enrollment).
 *
 * The behaviors worth pinning are the two security rules the card exists to
 * keep: no password is ever shown or asked for — creation sends a generated
 * throwaway and goes straight to an invite — and an admin account is never
 * offered a delete button, because the server refuses it and a button that
 * only ever errors teaches people to ignore errors.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('../api', () => {
  class MockApiError extends Error {
    constructor(
      message: string,
      readonly status: number,
      readonly detail?: unknown,
    ) {
      super(message);
    }
  }
  return {
    ApiError: MockApiError,
    api: {
      listUsers: vi.fn(),
      listPanels: vi.fn(),
      updatePanel: vi.fn(),
      deletePanel: vi.fn(),
      createViewer: vi.fn(),
      updateUser: vi.fn(),
      deleteUser: vi.fn(),
      mintInvite: vi.fn(),
      // Guest access shares the screen: the record loads with the accounts.
      getAccess: vi.fn(async () => ({ guest_dashboard_id: null, local_network_configured: true })),
      saveAccess: vi.fn(),
      // EntityPicker loads these through the same module; give it an empty
      // registry rather than letting its fetch reject noisily.
      searchEntities: vi.fn(async () => ({ total: 0, entities: [] })),
      listAreas: vi.fn(async () => ({ areas: [] })),
      listDomains: vi.fn(async () => ({ domains: [] })),
    },
  };
});

// jsdom's canvas has no 2d context, and the QR is not what these tests pin.
vi.mock('qrcode', () => ({
  default: { toCanvas: vi.fn(async () => undefined) },
}));

import { api } from '../api';
import type { AccountInfo, DashboardSummary } from '../api';
import { Users } from './Users';
import { registerCatalog } from '../../src/core/i18n.js';
import adminWords from '../../src/i18n/en/admin.json';

registerCatalog('en', adminWords);

const mocked = api as unknown as Record<string, ReturnType<typeof vi.fn>>;

const alex: AccountInfo = {
  id: 'alex',
  name: 'Alex',
  role: 'admin',
  must_change_password: false,
  person_entity_id: 'person.alex',
  dashboard_id: 'phone',
};

const sam: AccountInfo = {
  id: 'sam',
  name: 'Sam',
  role: 'viewer',
  must_change_password: true,
  person_entity_id: 'person.sam',
  dashboard_id: 'phone',
};

const boards: DashboardSummary[] = [
  { id: 'phone', name: 'Phone', profile_id: 'phone', type: 'standard',
    version: 3, updated_at: '2026-08-01T00:00:00Z', published: true, widget_count: 5 },
  { id: 'draft', name: 'Draft board', profile_id: 'phone', type: 'standard',
    version: 0, updated_at: '2026-08-01T00:00:00Z', published: false, widget_count: 2 },
];

afterEach(() => {
  vi.restoreAllMocks();
  for (const fn of Object.values(mocked)) fn.mockReset();
});

function seedList(users: AccountInfo[] = [alex, sam]) {
  mocked.listUsers?.mockResolvedValue({ users });
  mocked.getAccess?.mockResolvedValue({ guest_dashboard_id: null, local_network_configured: true });
}

describe('the account list', () => {
  it('shows each account with its person link, board and owed-password flag', async () => {
    seedList();
    render(<Users dashboards={boards} />);
    expect(await screen.findAllByText('Alex')).toBeTruthy();
    // The person link by name; the entity id only in its tooltip.
    expect(screen.getByTitle('person.sam')).toBeTruthy();
    // The flag is a sentence, not a boolean column: it names the cure's target.
    expect(screen.getByText(/owes a password change/)).toBeTruthy();
  });

  it('never offers to remove an admin — the server refuses, so the button lies', async () => {
    seedList();
    render(<Users dashboards={boards} />);
    await screen.findAllByText('Alex');
    const rows = screen.getAllByRole('row');
    const alexRow = rows.find((row) => within(row).queryAllByText('Alex').length > 0);
    const samRow = rows.find((row) => within(row).queryAllByText('Sam').length > 0);
    if (!alexRow || !samRow) throw new Error('rows not rendered');
    expect(within(alexRow).queryByRole('button', { name: 'Remove' })).toBeNull();
    expect(within(samRow).getByRole('button', { name: 'Remove' })).toBeTruthy();
  });

  it('removes a viewer only after the confirm', async () => {
    seedList();
    mocked.deleteUser?.mockResolvedValue({ ok: true });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    render(<Users dashboards={boards} />);
    await screen.findAllByText('Sam');

    fireEvent.click(screen.getByRole('button', { name: 'Remove' }));
    expect(mocked.deleteUser).not.toHaveBeenCalled();

    confirm.mockReturnValue(true);
    fireEvent.click(screen.getByRole('button', { name: 'Remove' }));
    await waitFor(() => expect(mocked.deleteUser).toHaveBeenCalledWith('sam'));
  });
});

describe('the Homeframe app as someone’s own (#90)', () => {
  it('lists it under its person, and makes it a room screen keeping who it was', async () => {
    seedList();
    mocked.listPanels?.mockResolvedValue({ panels: [
      { id: 'sams-pixel', name: 'Sam’s Pixel', use: 'personal', user_id: 'sam', revision: 4 },
      { id: 'hall', name: 'Hall', use: 'room' },
    ] });
    mocked.updatePanel?.mockResolvedValue({});
    render(<Users dashboards={boards} />);
    const line = await screen.findByText(/Homeframe app:/);
    expect(line.textContent).toContain('Sam’s Pixel');
    expect(screen.queryByText('Hall')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Make it a room screen' }));
    await waitFor(() => expect(mocked.updatePanel).toHaveBeenCalledWith('sams-pixel', { use: 'room' }, 4));
  });
});

describe('inviting a phone', () => {
  it('mints and shows the URL, the expiry and the scan instruction', async () => {
    seedList();
    mocked.mintInvite?.mockResolvedValue({
      url: 'https://homeframe.example/enroll?code=abc123',
      expires_at: '2026-08-04T12:00:00+00:00',
    });
    render(<Users dashboards={boards} />);
    await screen.findAllByText('Alex');

    const buttons = screen.getAllByRole('button', { name: 'Invite to phone' });
    fireEvent.click(buttons[0] as HTMLElement);

    expect(await screen.findByRole('dialog')).toBeTruthy();
    expect(mocked.mintInvite).toHaveBeenCalledWith('alex');
    expect(screen.getByText('https://homeframe.example/enroll?code=abc123')).toBeTruthy();
    expect(screen.getByText(/Scan on the phone/)).toBeTruthy();
    expect(screen.getByText(/one use/)).toBeTruthy();
  });

  it('says re-inviting is the password reset, on accounts that owe one', async () => {
    seedList();
    mocked.mintInvite?.mockResolvedValue({
      url: 'https://homeframe.example/enroll?code=xyz',
      expires_at: '2026-08-04T12:00:00+00:00',
    });
    render(<Users dashboards={boards} />);
    await screen.findAllByText('Sam');

    const buttons = screen.getAllByRole('button', { name: 'Invite to phone' });
    fireEvent.click(buttons[1] as HTMLElement); // Sam owes a change
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText(/re-inviting is how you reset/i)).toBeTruthy();
  });
});

describe('creating a viewer', () => {
  it('asks for no password, sends a generated throwaway, and never renders it', async () => {
    seedList([alex]);
    mocked.createViewer?.mockResolvedValue({
      user: { ...sam, must_change_password: true },
    });
    mocked.mintInvite?.mockResolvedValue({
      url: 'https://homeframe.example/enroll?code=fresh',
      expires_at: '2026-08-04T12:00:00+00:00',
    });
    const { container } = render(<Users dashboards={boards} />);
    await screen.findAllByText('Alex');

    fireEvent.click(screen.getByRole('button', { name: 'Add a person' }));
    // The rule itself: the form offers no password box to fill or to leak.
    expect(container.querySelector('input[type="password"]')).toBeNull();

    fireEvent.change(screen.getByPlaceholderText('sam'), { target: { value: 'Sam' } });
    fireEvent.change(screen.getByPlaceholderText('Sam'), { target: { value: 'Sam' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create and invite' }));

    await waitFor(() => expect(mocked.createViewer).toHaveBeenCalled());
    const body = mocked.createViewer?.mock.calls[0]?.[0] as {
      id: string;
      password: string;
    };
    expect(body.id).toBe('sam'); // lowercased from whatever was typed
    expect(body.password).toHaveLength(24);
    // The throwaway must never appear in the document — that is the contract.
    expect(container.textContent).not.toContain(body.password);

    // Creation flows straight into the invite: the account is not done until
    // its owner has a QR to scan.
    await waitFor(() => expect(mocked.mintInvite).toHaveBeenCalledWith('sam'));
    expect(await screen.findByRole('dialog')).toBeTruthy();
  });

  it('offers only published boards as the entry board', async () => {
    seedList([alex]);
    render(<Users dashboards={boards} />);
    await screen.findAllByText('Alex');
    fireEvent.click(screen.getByRole('button', { name: 'Add a person' }));

    const select = screen.getByLabelText('Home board');
    const labels = within(select).getAllByRole('option').map((option) => option.textContent);
    expect(labels).toContain('Phone');
    // An unpublished board would greet the phone with a closed socket; the
    // server refuses it, so the form does not offer it.
    expect(labels).not.toContain('Draft board');
  });
});

/**
 * Each person's home and away phone boards. The away board is what their
 * phone switches to by itself while their person entity says they are out;
 * unset is "the home board everywhere", and the save must say so with `null`.
 */
describe('home and away boards', () => {
  const withAway: DashboardSummary[] = [
    ...boards,
    { id: 'phone-away', name: 'Phone away', profile_id: 'phone', type: 'standard',
      version: 1, updated_at: '2026-08-01T00:00:00Z', published: true, widget_count: 1 },
  ];

  it('lists each person’s away board, or says it is the home board', async () => {
    seedList([alex, { ...sam, away_dashboard_id: 'phone-away' }]);
    render(<Users dashboards={withAway} />);
    await screen.findAllByText('Sam');
    const rows = screen.getAllByRole('row');
    const alexRow = rows.find((row) => within(row).queryAllByText('Alex').length > 0);
    const samRow = rows.find((row) => within(row).queryAllByText('Sam').length > 0);
    if (!alexRow || !samRow) throw new Error('rows not rendered');
    expect(within(alexRow).getByText(/Away:\s*same as home/)).toBeTruthy();
    expect(within(samRow).getByText(/Away:\s*Phone away/)).toBeTruthy();
  });

  it('saves the picked away board, and null to clear it', async () => {
    seedList([alex]);
    mocked.updateUser?.mockImplementation(async (_id: string, patch: Partial<AccountInfo>) => ({
      user: { ...alex, ...patch },
    }));
    render(<Users dashboards={withAway} />);
    await screen.findAllByText('Alex');

    fireEvent.click(screen.getByRole('button', { name: 'Edit' }));
    const away = screen.getByLabelText(/^Away board/);
    const labels = within(away).getAllByRole('option').map((option) => option.textContent);
    expect(labels).toContain('Phone away');
    expect(labels).not.toContain('Draft board');

    fireEvent.change(away, { target: { value: 'phone-away' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(mocked.updateUser).toHaveBeenCalledWith('alex', expect.objectContaining({
        dashboard_id: 'phone', away_dashboard_id: 'phone-away',
      })),
    );

    fireEvent.click(await screen.findByRole('button', { name: 'Edit' }));
    fireEvent.change(screen.getByLabelText(/^Away board/), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(mocked.updateUser).toHaveBeenLastCalledWith('alex', expect.objectContaining({
        away_dashboard_id: null,
      })),
    );
  });
});

/**
 * Guest access on the LAN (#75) had a PUT and no control: the only way to
 * name a guest board was curl. The contract worth pinning is that the save
 * sends exactly the record — `null` to turn it off — and that the screen says
 * when the server cannot honor it yet.
 */
describe('guest access on the LAN', () => {
  it('saves the chosen published board, and null to turn it off', async () => {
    seedList([alex]);
    mocked.saveAccess?.mockImplementation(async (body: { guest_dashboard_id: string | null }) => ({
      guest_dashboard_id: body.guest_dashboard_id,
    }));
    render(<Users dashboards={boards} />);
    await screen.findAllByText('Alex');

    const select = await screen.findByLabelText('Guest board');
    // Nothing to save until something changed.
    const save = screen.getByRole('button', { name: 'Save guest access' }) as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    // Only published boards are offered — the server refuses the rest.
    const labels = within(select).getAllByRole('option').map((option) => option.textContent);
    expect(labels).toContain('Phone');
    expect(labels).not.toContain('Draft board');

    fireEvent.change(select, { target: { value: 'phone' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save guest access' }));
    await waitFor(() => expect(mocked.saveAccess).toHaveBeenCalledWith({ guest_dashboard_id: 'phone' }));
    expect(await screen.findByText(/a phone on the house network gets Phone/)).toBeTruthy();

    fireEvent.change(select, { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save guest access' }));
    await waitFor(() => expect(mocked.saveAccess).toHaveBeenLastCalledWith({ guest_dashboard_id: null }));
  });

  it('says when the server has no trusted network, so a saved board cannot serve yet', async () => {
    seedList([alex]);
    mocked.getAccess?.mockResolvedValue({ guest_dashboard_id: null, local_network_configured: false });
    render(<Users dashboards={boards} />);
    expect(await screen.findByText(/Set your home network first/)).toBeTruthy();
  });
});
