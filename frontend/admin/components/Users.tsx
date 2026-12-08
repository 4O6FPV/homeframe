/**
 * Accounts — the screen whose absence made enrollment curl-only.
 *
 * The accounts existed (#75 gave viewers a person link and an entry board) and
 * the invite flow existed (mint → QR → the phone's owner picks a password),
 * but every step ran through curl. This section is the smallest honest UI
 * over those endpoints, and it keeps their two hard-won rules:
 *
 * **No password ever crosses this screen.** Creating a viewer sends a
 * crypto-random throwaway that is never displayed and dies with the invite —
 * the enroll page is where the real password gets chosen, by its owner, on
 * the phone it belongs to. There is no password field here to leak, shoulder-
 * surf, or write on a sticky note.
 *
 * **The invite is the reset lever.** Re-minting replaces any outstanding
 * invite, and redeeming revokes every prior session — so "their phone is lost"
 * and "they forgot their password" are both answered by the same button, and
 * the admin never learns anybody's password along the way.
 *
 * Below the accounts sits the one other door into the house: **guest access
 * on the LAN** (`/api/access`). The record existed and the rule editor read
 * it, but nothing could write it — the only way to name a guest board was
 * curl. It is a setting about who gets in, so it lives with the accounts.
 */

import { useCallback, useEffect, useRef, useState } from 'react';
import QRCode from 'qrcode';

import { api, ApiError, type AccessConfig, type AccountInfo, type DashboardSummary, type PanelInfo } from '../api';
import { isWindowBoard } from '../lib/boards';
import { copyText } from '../lib/utils';
import { confirmDialog } from './ui/confirm';
import { Button, Chip, Field, Input, Note, Select, Status, Table } from './ui/ad';
import { Section } from './Shell';
import { EntityName, EntityPicker } from './EntityPicker';
import { isolate } from '../../src/core/format.js';
import { t } from '../../src/core/i18n.js';

type Feedback = { tone: 'ok' | 'error' | 'busy'; message: string } | null;

/**
 * A throwaway the server will accept and nobody will ever type. 24 characters
 * from `crypto` clears the 12-character floor with room to spare; the modulo
 * bias is irrelevant for a credential that exists only to be replaced by the
 * invite it is minted with.
 */
export function throwawayPassword(): string {
  const alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789';
  const bytes = new Uint8Array(24);
  crypto.getRandomValues(bytes);
  let out = '';
  for (const byte of bytes) out += alphabet[byte % alphabet.length];
  return out;
}

/** "in 24 hours" said as a clock time the person can compare to their watch. */
function expiryLine(expiresAt: string): string {
  const when = new Date(expiresAt);
  if (Number.isNaN(when.getTime())) return 'Works for 24 hours, one use.';
  return `Works until ${when.toLocaleString()} — one use.`;
}

/**
 * The minted invite, as a QR the phone scans and a URL the doubtful can read.
 *
 * A dialog rather than an inline row — the one departure from the settings
 * screens' edit-in-place rule, deliberate: the QR is scanned off this screen
 * by a *second* device, so it wants to be big, centered, and impossible to
 * mistake for part of the table. The code and the link sit on their own
 * surface inside it because they are the thing being revealed — a one-time
 * token, shown once. The `qrcode` package draws into a canvas locally, which
 * is what lets this work under the CSP's `script-src 'self'` — no chart
 * service, no external anything.
 */
export function InviteDialog({
  account,
  url,
  expiresAt,
  onClose,
}: {
  account: AccountInfo;
  url: string;
  expiresAt: string;
  onClose: () => void;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  /** null: not tried; true: on the clipboard; false: the browser refused. */
  const [copied, setCopied] = useState<boolean | null>(null);
  const [drawError, setDrawError] = useState<string | null>(null);

  /* `role="dialog"` promised keyboard behavior it never had: no Escape, no
   * focus. Focus lands on the card (it holds the whole flow, so the next Tab
   * is Copy link) and Escape is Done. */
  const cardRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    cardRef.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    QRCode.toCanvas(canvas, url, { width: 240, margin: 2 }).catch((cause: Error) =>
      // The URL below is still copyable, so a failed draw degrades to
      // "send them the link" rather than to a dead dialog.
      setDrawError(cause.message),
    );
  }, [url]);

  return (
    <div className="hda-dialog__scrim" role="dialog" aria-modal="true" aria-label={`Invite ${isolate(account.name)}`}>
      <div className="hda-dialog w-full max-w-[32rem] focus-visible:outline-none" ref={cardRef} tabIndex={-1}>
        <h3 className="hda-dialog__title">{t('admin.personal.inviteTitle', { name: account.name })}</h3>
        <p className="hda-dialog__body">
          Scan on the phone — they pick their own password and land on their board.
        </p>

        <div className="hda-surface hda-surface--inset grid justify-items-center gap-sm p-md">
          {drawError ? (
            <Status status={{ tone: 'error', message: `Could not draw the QR (${drawError}). Copy the link below instead.` }} />
          ) : (
            // The canvas paints its own quiet zone, so it scans on the dark surface without a second box.
            <canvas ref={canvasRef} className="block rounded-lg" />
          )}
          {/* One long token: without breaking anywhere it would set the dialog's width. */}
          <code className="hda-id max-w-full text-center text-xs [overflow-wrap:anywhere]">{url}</code>
        </div>

        {copied === false && (
          <Status status={{ tone: 'error', message: 'This browser would not copy it — select the link above and copy it by hand.' }} />
        )}
        <p className="hda-section__hint">{expiryLine(expiresAt)}</p>
        {account.must_change_password && (
          <p className="hda-section__hint">
            This account still owes a password change — enrolling clears that:
            re-inviting is how you reset a phone&rsquo;s password.
          </p>
        )}
        <p className="hda-section__hint">
          Signing in through the invite signs the account out everywhere else, and
          minting a new invite cancels this one.
        </p>

        <div className="hda-dialog__actions">
          <Button
            onClick={async () => setCopied(await copyText(url))}
          >
            {copied ? 'Copied' : 'Copy link'}
          </Button>
          <Button variant="primary" onClick={onClose}>
            Done
          </Button>
        </div>
      </div>
    </div>
  );
}

/**
 * The away-board picker, shared by the editor and the new-person form.
 *
 * A person's phone shows their away board while their own person entity in
 * Home Assistant says they are not home, and their home board otherwise —
 * each person independently, switched live (rules/presence.py,
 * `choose_for_user`). Unset is "the home board everywhere".
 */
function AwayBoardField({
  value,
  onChange,
  boards,
  current,
  hasPerson,
}: {
  value: string;
  onChange: (next: string) => void;
  boards: DashboardSummary[];
  current: string | null;
  hasPerson: boolean;
}) {
  return (
    <Field
      label="Away board"
      hint={
        hasPerson
          ? 'Shown instead while they are away from home; their phone switches by itself, live.'
          : 'Needs who they are in Home Assistant: without a person, the phone cannot tell they are away.'
      }
    >
      <Select value={value} onChange={(event) => onChange(event.target.value)}>
        <option value="">— same as the home board —</option>
        {current && !boards.some((dashboard) => dashboard.id === current) && (
          <option value={current} disabled>
            {current} — not a published window board
          </option>
        )}
        {boards.map((dashboard) => (
          <option key={dashboard.id} value={dashboard.id}>
            {dashboard.name}
          </option>
        ))}
      </Select>
    </Field>
  );
}

/** Person link and home/away boards, edited in place under the row they belong to. */
function EditAccount({
  account,
  boards,
  onSaved,
  onClose,
  onStatus,
}: {
  account: AccountInfo;
  boards: DashboardSummary[];
  onSaved: (next: AccountInfo) => void;
  onClose: () => void;
  onStatus: (status: Feedback) => void;
}) {
  const [name, setName] = useState(account.name);
  const [person, setPerson] = useState<string | null>(account.person_entity_id);
  const [board, setBoard] = useState<string>(account.dashboard_id ?? '');
  const [away, setAway] = useState<string>(account.away_dashboard_id ?? '');
  const [busy, setBusy] = useState(false);

  return (
    <div className="grid gap-md border-t border-rule pt-md">
      <h3 className="hda-h3">
        <bdi>{account.name}</bdi> <span className="hda-dim text-sm font-normal">{t('admin.personal.signsInAs', { id: account.id })}</span>
      </h3>
      <Field label="Name" hint="How the admin and their phone greet them." error={name.trim() ? undefined : 'A name is needed.'}>
        <Input value={name} maxLength={64} onChange={(event) => setName(event.target.value)} />
      </Field>
      <div className="hda-fields hda-fields--pair">
        <EntityPicker
          label="Who they are in Home Assistant"
          value={person}
          onChange={setPerson}
          domains={['person']}
        />
        <Field label="Home board">
          <Select value={board} onChange={(event) => setBoard(event.target.value)}>
            <option value="">— none — their phone is refused</option>
            {/* Still on a retired grid board: said, and not choosable again. */}
            {account.dashboard_id && !boards.some((dashboard) => dashboard.id === account.dashboard_id) && (
              <option value={account.dashboard_id} disabled>
                {account.dashboard_id} — retired grid board
              </option>
            )}
            {boards.map((dashboard) => (
              <option key={dashboard.id} value={dashboard.id}>
                {dashboard.name}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      <div className="hda-fields hda-fields--pair">
        <AwayBoardField
          value={away}
          onChange={setAway}
          boards={boards}
          current={account.away_dashboard_id ?? null}
          hasPerson={Boolean(person)}
        />
      </div>
      <div className="hda-row">
        <Button
          variant="primary"
          state={busy ? 'loading' : 'idle'}
          disabled={busy || !name.trim()}
          onClick={async () => {
            setBusy(true);
            try {
              // Explicit `null` clears a link; the server reads what was sent,
              // not what is truthy.
              const { user } = await api.updateUser(account.id, {
                name: name.trim(),
                person_entity_id: person,
                dashboard_id: board || null,
                away_dashboard_id: away || null,
              });
              onSaved(user);
              onStatus({ tone: 'ok', message: `${isolate(user.name)} updated.` });
              onClose();
            } catch (error) {
              onStatus({ tone: 'error', message: (error as ApiError).message });
            } finally {
              setBusy(false);
            }
          }}
        >
          {busy ? 'Saving…' : 'Save'}
        </Button>
        <Button variant="quiet" onClick={onClose}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

/** The new-viewer form. No password field — that is the point of the invite. */
function CreateViewer({
  boards,
  onCreated,
  onClose,
  onStatus,
}: {
  boards: DashboardSummary[];
  onCreated: (account: AccountInfo) => Promise<void>;
  onClose: () => void;
  onStatus: (status: Feedback) => void;
}) {
  const [id, setId] = useState('');
  const [name, setName] = useState('');
  const [person, setPerson] = useState<string | null>(null);
  const [board, setBoard] = useState('');
  const [away, setAway] = useState('');
  const [busy, setBusy] = useState(false);

  return (
    <div className="grid gap-md border-t border-rule pt-md">
      <h3 className="hda-h3">New person</h3>
      <p className="hda-section__hint">
        No password to type: creating them mints an invite, and they choose their
        own password on their phone when they scan it.
      </p>
      <div className="hda-fields hda-fields--pair">
        <Field label="Id">
          <Input
            mono
            value={id}
            placeholder="sam"
            autoCapitalize="none"
            onChange={(event) => setId(event.target.value)}
          />
        </Field>
        <Field label="Name">
          <Input
            value={name}
            placeholder="Sam"
            onChange={(event) => setName(event.target.value)}
          />
        </Field>
      </div>
      <div className="hda-fields hda-fields--pair">
        <EntityPicker
          label="Who they are in Home Assistant"
          value={person}
          onChange={setPerson}
          domains={['person']}
        />
        <Field label="Home board">
          <Select value={board} onChange={(event) => setBoard(event.target.value)}>
            <option value="">— choose later —</option>
            {/* Published window boards only: an unpublished entry board would
                greet the phone with a closed socket, and the server refuses it
                and a retired grid board alike. */}
            {boards.map((dashboard) => (
              <option key={dashboard.id} value={dashboard.id}>
                {dashboard.name}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      <div className="hda-fields hda-fields--pair">
        <AwayBoardField
          value={away}
          onChange={setAway}
          boards={boards}
          current={null}
          hasPerson={Boolean(person)}
        />
      </div>
      <div className="hda-row">
        <Button
          variant="primary"
          state={busy ? 'loading' : 'idle'}
          disabled={busy || !id || !name}
          onClick={async () => {
            setBusy(true);
            onStatus({ tone: 'busy', message: `Creating ${isolate(name)}…` });
            try {
              const { user } = await api.createViewer({
                id: id.trim().toLowerCase(),
                name: name.trim(),
                // Never displayed, never stored here; the invite replaces it.
                password: throwawayPassword(),
                person_entity_id: person ?? undefined,
                dashboard_id: board || undefined,
                away_dashboard_id: away || undefined,
              });
              await onCreated(user);
              onStatus({ tone: 'ok', message: `${isolate(user.name)} created — show them the QR.` });
              onClose();
            } catch (error) {
              onStatus({ tone: 'error', message: (error as ApiError).message });
            } finally {
              setBusy(false);
            }
          }}
        >
          {busy ? 'Creating…' : 'Create and invite'}
        </Button>
        <Button variant="quiet" onClick={onClose}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

/**
 * Guest access on the LAN — `PUT /api/access`, finally with a control.
 *
 * Two things have to be true before an anonymous phone is served anything: a
 * trusted CIDR on the server *and* a guest board here. The server reports the
 * first, so the section says plainly when the second cannot take effect yet
 * instead of letting somebody save a board that silently never serves.
 */
function GuestAccess({ boards }: { boards: DashboardSummary[] }) {
  const [access, setAccess] = useState<AccessConfig | null>(null);
  const [choice, setChoice] = useState('');
  const [status, setStatus] = useState<Feedback>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    api
      .getAccess()
      .then((body) => {
        setAccess(body);
        setChoice(body.guest_dashboard_id ?? '');
      })
      .catch((error: ApiError) => setStatus({ tone: 'error', message: error.message }));
  }, []);

  const dirty = access !== null && choice !== (access.guest_dashboard_id ?? '');

  const save = async () => {
    setSaving(true);
    try {
      const saved = await api.saveAccess({ guest_dashboard_id: choice || null });
      // The PUT answers with the record alone; the derived signal only the GET
      // carries is still what it was a moment ago.
      setAccess((current) => ({ ...saved, local_network_configured: current?.local_network_configured ?? saved.local_network_configured ?? false }));
      setStatus({
        tone: 'ok',
        message: saved.guest_dashboard_id
          ? `Saved — a phone on the house network gets ${boards.find((board) => board.id === saved.guest_dashboard_id)?.name ?? saved.guest_dashboard_id}.`
          : 'Saved — phones that are not signed in are refused.',
      });
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    } finally {
      setSaving(false);
    }
  };

  return (
    <Section
      id="guest-access"
      title="Guest access on the LAN"
      hint="What a phone on the house network is shown without signing in. Phones on the internet are always refused."
    >
      {access && !access.local_network_configured && (
        <Note tone="alert">
          Set your home network first, so Homeframe can tell a guest at home from someone
          on the internet. A guest board saved here takes effect once it is set.{' '}
          <a href="#/settings/network">Set home network</a>
        </Note>
      )}
      <div className="hda-fields hda-fields--pair">
        <Field label="Guest board">
          <Select
            value={choice}
            disabled={access === null}
            onChange={(event) => setChoice(event.target.value)}
          >
            <option value="">Off — guests are refused</option>
            {/* Published window boards only, the same guard as an account's entry board. */}
            {boards.map((dashboard) => (
              <option key={dashboard.id} value={dashboard.id}>
                {dashboard.name}
              </option>
            ))}
          </Select>
        </Field>
      </div>
      <div className="hda-row">
        <Button
          variant="primary"
          state={saving ? 'loading' : 'idle'}
          disabled={!dirty || saving}
          onClick={() => void save()}
        >
          {saving ? 'Saving…' : 'Save guest access'}
        </Button>
        <Status status={status} />
      </div>
    </Section>
  );
}

export function Users({ dashboards }: { dashboards: DashboardSummary[] }) {
  const [accounts, setAccounts] = useState<AccountInfo[] | null>(null);
  /** The Homeframe app as each person's own (#90): listed under them. */
  const [apps, setApps] = useState<PanelInfo[]>([]);
  const [status, setStatus] = useState<Feedback>(null);
  const [creating, setCreating] = useState(false);
  /** Which account's person/board editor is open. One at a time. */
  const [editing, setEditing] = useState<AccountInfo | null>(null);
  const [invite, setInvite] = useState<
    { account: AccountInfo; url: string; expires_at: string } | null
  >(null);

  const published = dashboards.filter((dashboard) => dashboard.published && isWindowBoard(dashboard));
  const retired = (id: string | null) =>
    dashboards.some((dashboard) => dashboard.id === id && !isWindowBoard(dashboard));
  const boardName = (id: string | null) =>
    id ? (dashboards.find((dashboard) => dashboard.id === id)?.name ?? null) : null;

  const refresh = useCallback(async () => {
    try {
      setAccounts((await api.listUsers()).users);
      // Beside the accounts, never in their way: a screen list that cannot be read lists no apps.
      void Promise.resolve(api.listPanels())
        .then(({ panels }) => setApps(panels.filter((panel) => panel.use === 'personal')))
        .catch(() => undefined);
    } catch (error) {
      // Out of "Loading…": the error below is the answer, and a retry is a reload.
      setAccounts((current) => current ?? []);
      setStatus({ tone: 'error', message: `Could not read the accounts: ${(error as ApiError).message}` });
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const mint = useCallback(async (account: AccountInfo) => {
    const minted = await api.mintInvite(account.id);
    setInvite({ account, url: minted.url, expires_at: minted.expires_at });
  }, []);

  const remove = useCallback(
    async (account: AccountInfo) => {
      // One question, in words about consequences rather than about records.
      const sure = await confirmDialog({
        title: `Remove ${isolate(account.name)}?`,
        body: t('admin.personal.account.removeUser'),
        action: 'Remove',
      });
      if (!sure) return;
      try {
        await api.deleteUser(account.id);
        setStatus({ tone: 'ok', message: `${isolate(account.name)} removed.` });
        await refresh();
      } catch (error) {
        setStatus({ tone: 'error', message: (error as ApiError).message });
      }
    },
    [refresh],
  );

  /** A personal app made a room's screen again: it keeps its person for next time. */
  const toRoom = useCallback(async (device: PanelInfo) => {
    try {
      await api.updatePanel(device.id, { use: 'room' }, device.revision);
      setStatus({ tone: 'ok', message: t('admin.personal.account.toRoomDone', { name: isolate(device.name) }) });
      await refresh();
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }, [refresh]);

  const unpair = useCallback(async (device: PanelInfo) => {
    const sure = await confirmDialog({
      title: t('admin.personal.account.removeTitle', { name: isolate(device.name) }),
      body: t('admin.personal.account.removeBody'),
      action: t('admin.personal.account.remove'),
    });
    if (!sure) return;
    try {
      await api.deletePanel(device.id);
      setStatus({ tone: 'ok', message: t('admin.personal.account.removed', { name: isolate(device.name) }) });
      await refresh();
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    }
  }, [refresh]);

  return (
    <>
      <Section
        id="accounts"
        title="Accounts"
        hint="Who can sign in from a phone, and which boards greet them: a home board, and an away board their phone switches to by itself while they are out. Nobody types a password here — each person scans an invite and chooses their own, and re-inviting is how you reset a lost one."
        actions={
          !creating ? (
            <Button onClick={() => setCreating(true)}>Add a person</Button>
          ) : null
        }
      >
        {accounts === null && <p className="hda-empty">Loading…</p>}

        {accounts !== null && accounts.length > 0 && (
          <Table>
            <thead>
              <tr>
                <th scope="col">Person</th>
                <th scope="col">Role</th>
                <th scope="col">In Home Assistant</th>
                <th scope="col">Phone boards</th>
                <th scope="col"><span className="hda-sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {accounts.map((account) => (
                <tr key={account.id}>
                  <td>
                    <span className="hda-table__name" dir="auto">{account.name}</span>{' '}
                    <span className="hda-table__meta">{t('admin.personal.signsInAs', { id: account.id })}</span>
                    {/* Owed, not merely flagged: this password was issued by
                        somebody else, and the invite button on this row is the
                        cure — the chip says which rows still need it. */}
                    {apps.filter((device) => device.user_id === account.id).map((device) => (
                      <span key={device.id} className="hda-table__meta hda-personal-app">
                        {t('admin.personal.account.app')} <bdi>{device.name}</bdi>{' '}
                        <Button size="tiny" variant="quiet" onClick={() => void toRoom(device)}>{t('admin.personal.account.toRoom')}</Button>{' '}
                        <Button size="tiny" variant="quiet" onClick={() => void unpair(device)}>{t('admin.personal.account.remove')}</Button>
                      </span>
                    ))}
                    {account.must_change_password && (
                      <span className="hda-table__meta">
                        <Chip tone="warn">owes a password change</Chip>
                      </span>
                    )}
                  </td>
                  <td>
                    <Chip tone={account.role === 'admin' ? 'accent' : 'idle'}>{account.role}</Chip>
                  </td>
                  <td>
                    {account.person_entity_id ? <EntityName id={account.person_entity_id} /> : <span className="hda-dim">—</span>}
                  </td>
                  <td>
                    {account.dashboard_id ? (
                      <>
                        <bdi>{boardName(account.dashboard_id) ?? account.dashboard_id}</bdi>
                        {retired(account.dashboard_id) && (
                          <span className="hda-table__meta">retired grid board: choose another</span>
                        )}
                      </>
                    ) : (
                      <span className="hda-dim">—</span>
                    )}
                    {account.dashboard_id && (
                      <span className="hda-table__meta">
                        Away:{' '}
                        {account.away_dashboard_id
                          ? boardName(account.away_dashboard_id) ?? account.away_dashboard_id
                          : 'same as home'}
                      </span>
                    )}
                  </td>
                  <td>
                    <div className="hda-table__actions">
                      <Button
                        size="tiny"
                        onClick={() =>
                          mint(account).catch((error: ApiError) =>
                            setStatus({ tone: 'error', message: error.message }),
                          )
                        }
                      >
                        Invite to phone
                      </Button>
                      <Button
                        size="tiny"
                        aria-pressed={editing?.id === account.id}
                        onClick={() =>
                          setEditing((current) =>
                            current?.id === account.id ? null : account,
                          )
                        }
                      >
                        Edit
                      </Button>
                      {/* Deleting an admin is refused by the server — locking
                          the house out of its own admin is a recovery-command
                          decision, so the button is not offered. */}
                      {account.role !== 'admin' && (
                        <Button size="tiny" variant="danger" onClick={() => void remove(account)}>
                          Remove
                        </Button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}

        {editing && (
          <EditAccount
            key={editing.id}
            account={editing}
            boards={published}
            onSaved={(next) =>
              setAccounts((current) =>
                (current ?? []).map((account) => (account.id === next.id ? next : account)),
              )
            }
            onClose={() => setEditing(null)}
            onStatus={setStatus}
          />
        )}

        {creating && (
          <CreateViewer
            boards={published}
            onCreated={async (account) => {
              await refresh();
              // Straight into the invite: a fresh account with only a throwaway
              // password is not done until its owner has scanned the QR.
              await mint(account);
            }}
            onClose={() => setCreating(false)}
            onStatus={setStatus}
          />
        )}

        <Status status={status} />
      </Section>

      <GuestAccess boards={published} />

      {invite && (
        <InviteDialog
          account={invite.account}
          url={invite.url}
          expiresAt={invite.expires_at}
          onClose={() => {
            setInvite(null);
            // The chip clears only when they actually enroll, but the list is
            // cheap to refresh and the invite may have been a re-mint.
            void refresh();
          }}
        />
      )}
    </>
  );
}
