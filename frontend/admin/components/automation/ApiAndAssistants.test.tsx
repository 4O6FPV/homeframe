/**
 * Settings → API and assistants: a key is made with the default scopes (never
 * Delete or TVs), shown once with its webhook, its scopes changed in its row,
 * revoked behind a confirm; AI assistants say whether they are on, and where to
 * turn them on when they are not.
 */

import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('../../api', () => {
  class MockApiError extends Error {
    constructor(message: string, readonly status: number) {
      super(message);
    }
  }
  return {
    ApiError: MockApiError,
    api: {
      listAutomationKeys: vi.fn(),
      createAutomationKey: vi.fn(),
      changeAutomationKey: vi.fn(),
      newAutomationWebhook: vi.fn(),
      removeAutomationWebhook: vi.fn(),
      revokeAutomationKey: vi.fn(),
      disconnectAssistant: vi.fn(),
      changeAssistant: vi.fn(),
      takeBackAccess: vi.fn(),
      listAssistantRequests: vi.fn(),
      approveAssistantRequest: vi.fn(),
      denyAssistantRequest: vi.fn(),
    },
  };
});

import { api } from '../../api';
import { ApiAndAssistants } from './ApiAndAssistants';

type Name = 'listAutomationKeys' | 'createAutomationKey' | 'changeAutomationKey' | 'newAutomationWebhook'
  | 'removeAutomationWebhook' | 'revokeAutomationKey' | 'disconnectAssistant' | 'changeAssistant'
  | 'takeBackAccess' | 'listAssistantRequests' | 'approveAssistantRequest' | 'denyAssistantRequest';
const mocked = api as unknown as Record<Name, ReturnType<typeof vi.fn>>;

const SCOPES = [
  { id: 'read', default: true },
  { id: 'screens', default: true },
  { id: 'lists', default: true },
  { id: 'tv', default: false },
  { id: 'delete', default: false },
];
const KEY = {
  id: 'abc123def456', name: 'Node-RED', scopes: ['read', 'screens', 'lists'],
  created_at: '2026-10-01T10:00:00+00:00', created_by: 'admin', last_used_at: null,
  webhook: false, webhook_signed: false,
};
const ASSISTANT = {
  id: 'fed654cba321', name: 'Desk assistant', client_name: 'Desk assistant', scopes: ['read', 'lists'],
  created_at: '2026-10-02T10:00:00+00:00', last_used_at: null, approved_by: 'Admin',
};
const listing = (keys: unknown[], enabled = false, assistants: unknown[] = []) => ({
  keys, assistants, scopes: SCOPES, mcp: { enabled, path: '/api/mcp', feature: 'ai_assistants' },
});

beforeEach(() => {
  mocked.listAutomationKeys.mockResolvedValue(listing([]));
  mocked.listAssistantRequests.mockResolvedValue({ requests: [] });
});

afterEach(() => {
  vi.clearAllMocks();
  vi.restoreAllMocks();
});

describe('ApiAndAssistants', () => {
  it('makes a key with the default scopes and a signed webhook, shown once', async () => {
    mocked.createAutomationKey.mockResolvedValue({
      ...KEY, webhook: true, webhook_signed: true, token: 'hfm_secret-key',
      webhook_path: '/api/automation/v1/hooks/abc', webhook_secret: 'hfs_secret',
    });
    render(<ApiAndAssistants />);
    expect(await screen.findByText('No keys yet')).toBeTruthy();
    const newKey = screen.getByRole('group', { name: 'What it may do' });
    expect((within(newKey).getByRole('checkbox', { name: 'Read' }) as HTMLInputElement).checked).toBe(true);
    expect((within(newKey).getByRole('checkbox', { name: 'Delete' }) as HTMLInputElement).checked).toBe(false);
    expect((within(newKey).getByRole('checkbox', { name: 'TVs and music' }) as HTMLInputElement).checked).toBe(false);

    fireEvent.change(screen.getByRole('textbox', { name: /New key's name/ }), { target: { value: 'Node-RED' } });
    fireEvent.click(screen.getByRole('checkbox', { name: 'Give it a webhook' }));
    fireEvent.click(screen.getByRole('checkbox', { name: /Sign every call/ }));
    mocked.listAutomationKeys.mockResolvedValue(listing([{ ...KEY, webhook: true, webhook_signed: true }]));
    fireEvent.click(screen.getByRole('button', { name: 'New key' }));

    const shown = await screen.findAllByTestId('automation-secret');
    expect(shown.map((node) => node.textContent)).toEqual([
      'hfm_secret-key', `${window.location.origin}/api/automation/v1/hooks/abc`, 'hfs_secret',
    ]);
    expect(mocked.createAutomationKey).toHaveBeenCalledWith({
      name: 'Node-RED', scopes: ['read', 'screens', 'lists'], webhook: true, signed: true,
    });
    await screen.findByText('Webhook, signed');
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(screen.queryByText('hfm_secret-key')).toBeNull();
  });

  it('warns before a key may delete', async () => {
    render(<ApiAndAssistants />);
    await screen.findByText('No keys yet');
    fireEvent.click(screen.getByRole('checkbox', { name: 'Delete' }));
    expect(screen.getByText(/may delete boards, lists and countdowns/)).toBeTruthy();
  });

  it('changes a key’s scopes in its row', async () => {
    mocked.listAutomationKeys.mockResolvedValue(listing([KEY]));
    mocked.changeAutomationKey.mockResolvedValue({ ...KEY, scopes: ['read'] });
    render(<ApiAndAssistants />);
    fireEvent.click(await screen.findByRole('button', { name: 'Change what Node-RED may do' }));
    const row = screen.getByRole('row', { name: /Node-RED/ });
    fireEvent.click(within(row).getByRole('checkbox', { name: 'Screens' }));
    fireEvent.click(within(row).getByRole('checkbox', { name: 'Lists and notes' }));
    fireEvent.click(within(row).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.changeAutomationKey).toHaveBeenCalledWith(KEY.id, { scopes: ['read'] }));
  });

  it('revokes only after the confirm', async () => {
    mocked.listAutomationKeys.mockResolvedValue(listing([KEY]));
    mocked.revokeAutomationKey.mockResolvedValue({ ok: true });
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    render(<ApiAndAssistants />);
    fireEvent.click(await screen.findByRole('button', { name: 'Revoke Node-RED' }));
    await waitFor(() => expect(confirm).toHaveBeenCalled());
    expect(mocked.revokeAutomationKey).not.toHaveBeenCalled();
    confirm.mockReturnValue(true);
    fireEvent.click(screen.getByRole('button', { name: 'Revoke Node-RED' }));
    await waitFor(() => expect(mocked.revokeAutomationKey).toHaveBeenCalledWith(KEY.id));
  });

  it('says assistants are off and links to Features; on, it gives the address', async () => {
    const { unmount } = render(<ApiAndAssistants />);
    expect(await screen.findByText('Off')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Turn it on in Features' }).getAttribute('href'))
      .toBe('#/features/ai_assistants');
    unmount();
    mocked.listAutomationKeys.mockResolvedValue(listing([], true));
    render(<ApiAndAssistants />);
    expect(await screen.findByText(`${window.location.origin}/api/mcp`)).toBeTruthy();
    expect(screen.getByText(/never reach locks, garage doors or alarms/)).toBeTruthy();
  });

  it('lists an assistant that signed in by itself and disconnects it only after the confirm', async () => {
    mocked.listAutomationKeys.mockResolvedValue(listing([], true, [ASSISTANT]));
    mocked.disconnectAssistant.mockResolvedValue({ ok: true });
    render(<ApiAndAssistants />);
    expect(await screen.findByText('Connected assistants')).toBeTruthy();
    const row = screen.getByText('Desk assistant').closest('tr') as HTMLElement;
    expect(within(row).getByText('Read, Lists and notes')).toBeTruthy();
    expect(within(row).getByText(/Approved by/)).toBeTruthy();
    const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
    fireEvent.click(screen.getByRole('button', { name: 'Disconnect Desk assistant' }));
    await waitFor(() => expect(confirm).toHaveBeenCalled());
    expect(mocked.disconnectAssistant).not.toHaveBeenCalled();
    confirm.mockReturnValue(true);
    fireEvent.click(screen.getByRole('button', { name: 'Disconnect Desk assistant' }));
    await waitFor(() => expect(mocked.disconnectAssistant).toHaveBeenCalledWith(ASSISTANT.id));
  });

  it('changes a connected assistant’s scopes in place, without a new sign-in', async () => {
    mocked.listAutomationKeys.mockResolvedValue(listing([], true, [ASSISTANT]));
    mocked.changeAssistant.mockResolvedValue({ ...ASSISTANT, scopes: ['read'] });
    render(<ApiAndAssistants />);
    fireEvent.click(await screen.findByRole('button', { name: 'Change what Desk assistant may do' }));
    const row = screen.getByText('Desk assistant').closest('tr') as HTMLElement;
    fireEvent.click(within(row).getByRole('checkbox', { name: 'Lists and notes' }));
    fireEvent.click(within(row).getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mocked.changeAssistant).toHaveBeenCalledWith(ASSISTANT.id, { scopes: ['read'] }));
    expect(mocked.disconnectAssistant).not.toHaveBeenCalled();
  });

  it('shows a scope given for a while and takes it back', async () => {
    const until = '2026-12-21T18:00:00+00:00';
    mocked.listAutomationKeys.mockResolvedValue(listing([{ ...KEY, scopes: ['read'], temporary: [{ scope: 'tv', until }] }]));
    mocked.takeBackAccess.mockResolvedValue({ ok: true });
    render(<ApiAndAssistants />);
    expect(await screen.findByText(/TVs and music until/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Take TVs and music back from Node-RED' }));
    await waitFor(() => expect(mocked.takeBackAccess).toHaveBeenCalledWith(KEY.id, 'tv'));
  });

  it('approves what an assistant asked for, fewer and for a while, or turns it down', async () => {
    const asked = {
      id: '0123456789abcdef', kind: 'access', owner_id: ASSISTANT.id, owner_kind: 'assistant',
      name: 'Desk assistant', reason: 'Play music while cooking', created_at: '2026-12-21T10:00:00+00:00',
      scopes: ['tv', 'delete'], hours: 4, holds: ['read'],
    };
    mocked.listAssistantRequests.mockResolvedValue({ requests: [asked] });
    mocked.approveAssistantRequest.mockResolvedValue({ ok: true });
    mocked.denyAssistantRequest.mockResolvedValue({ ok: true });
    render(<ApiAndAssistants />);
    const list = await screen.findByRole('list', { name: 'Assistants are asking' });
    expect(within(list).getByText(/Play music while cooking/)).toBeTruthy();
    expect(within(list).getByText(/for 4 hours/)).toBeTruthy();
    fireEvent.click(within(list).getByRole('checkbox', { name: 'Delete' }));
    expect((within(list).getByRole('combobox', { name: 'For how long' }) as HTMLSelectElement).value).toBe('4');
    fireEvent.click(within(list).getByRole('button', { name: 'Approve what Desk assistant asks' }));
    await waitFor(() => expect(mocked.approveAssistantRequest).toHaveBeenCalledWith(asked.id, { scopes: ['tv'], hours: 4 }));
    fireEvent.click(within(list).getByRole('button', { name: 'Turn down what Desk assistant asks' }));
    await waitFor(() => expect(mocked.denyAssistantRequest).toHaveBeenCalledWith(asked.id));
  });

  it('shows who must be home or away in a proposed rule, by name', async () => {
    const proposed = {
      id: '0123456789abcdee', kind: 'rule', owner_id: ASSISTANT.id, owner_kind: 'assistant',
      name: 'Desk assistant', reason: 'Quiet while Sam sleeps', created_at: '2026-12-21T10:00:00+00:00',
      rule: {
        name: 'Hall light', trigger: { type: 'entity_state', entity_id: 'binary_sensor.door', to: 'on' },
        conditions: [
          { type: 'entity_state', entity_id: 'person.alex', state: 'home' },
          { type: 'entity_state', entity_id: 'person.sam', state_not: 'home' },
        ],
        action: { type: 'toast', message: 'Door' }, scope: { kind: 'global' },
      },
      names: { people: { 'person.alex': 'Alex', 'person.sam': 'Sam' } },
    };
    mocked.listAssistantRequests.mockResolvedValue({ requests: [proposed] });
    render(<ApiAndAssistants />);
    const list = await screen.findByRole('list', { name: 'Assistants are asking' });
    expect(within(list).getByText('Only while these people are home: Alex.')).toBeTruthy();
    expect(within(list).getByText('Only while these people are away: Sam.')).toBeTruthy();
    expect(within(list).queryByText(/person\./)).toBeNull();
  });
});
