import { useEffect, useState } from 'react';

import { StatusLine, useAction } from '../action';
import { Section } from '../Shell';
import { Button, Chip, Field, Input } from '../ui/ad';
import { confirmDialog } from '../ui/confirm';

// --- shared bits -----------------------------------------------------------

/** What a section knows about its service, in the chip's three words. */
export type ConnectionState = 'connected' | 'configured' | 'unconfigured';

/**
 * The state chip. Live green for a connection that has answered, a square
 * alert for one that is stored but has not, dim for nothing stored. `detail`
 * is the evidence — "HA 2026.8", "3 cameras" — shown after the state.
 */
export function StateChip({ state, detail }: { state: ConnectionState; detail?: string | null }) {
  if (state === 'connected') {
    return <Chip tone="live">{detail ? `Connected · ${detail}` : 'Connected'}</Chip>;
  }
  if (state === 'configured') return <Chip tone="alert">Configured, not connected</Chip>;
  return <Chip>Not configured</Chip>;
}

/**
 * Which button is the one running. `useAction` keeps the status line; this
 * keeps the label — "Testing…" on Test, "Saving…" on Save — so the loading
 * state is the button's own word changing, not a spinner beside it.
 */
export function usePending<K extends string>() {
  const [pending, setPending] = useState<K | null>(null);
  const track = async (key: K, work: () => Promise<unknown>) => {
    setPending(key);
    try {
      await work();
    } finally {
      setPending(null);
    }
  };
  return { pending, track };
}

/** Forget a connection: confirm, then call, then the section resets itself. */
export async function forget(
  service: string,
  consequence: string,
  call: () => Promise<unknown>,
): Promise<boolean> {
  const agreed = await confirmDialog({
    title: `Forget the ${service} connection?`,
    body: consequence,
    action: 'Forget',
  });
  if (!agreed) return false;
  await call();
  return true;
}

export const ActionRow = ({ children }: { children: React.ReactNode }) => (
  // Test · Save · Forget, the danger one pushed to the far end so it is never beside Save.
  <div className="hda-row gap-sm pt-2xs [&>.hda-btn--danger]:ml-auto">{children}</div>
);

/**
 * A service reached by an address and an API key — the shape most connections
 * share. The key is write-only: the form shows that one is stored, never the
 * key, and saving with an empty key keeps the stored one.
 */
export function KeyedConnection({ id, title, hint, keyHint, placeholder, consequence, load, save, forgetIt, connectedText }: {
  id: string;
  title: string;
  hint: string;
  keyHint: string;
  placeholder: string;
  consequence: string;
  load: () => Promise<{ configured: boolean; verified: boolean; base_url: string }>;
  save: (body: { base_url: string; api_key?: string }) => Promise<{ ok: boolean; error?: string }>;
  forgetIt: () => Promise<unknown>;
  connectedText: (result: { ok: boolean } & Record<string, unknown>) => string;
}) {
  const [baseUrl, setBaseUrl] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [configured, setConfigured] = useState(false);
  const [verified, setVerified] = useState(false);
  const { status, run } = useAction();
  const { pending, track } = usePending<'save' | 'forget'>();

  useEffect(() => {
    load().then((current) => {
      setConfigured(current.configured);
      setVerified(current.verified);
      if (current.base_url) setBaseUrl(current.base_url);
    }).catch(() => undefined);
  }, [load]);

  const onSave = () =>
    track('save', () =>
      run('Testing…', async () => {
        const result = await save({ base_url: baseUrl, api_key: apiKey || undefined });
        setConfigured(true);
        setVerified(result.ok);
        if (!result.ok) throw new Error(result.error ?? `Could not reach ${title}`);
        setApiKey('');
        return connectedText(result as { ok: boolean } & Record<string, unknown>);
      }));

  const onForget = () =>
    track('forget', () =>
      run('Forgetting…', async () => {
        const done = await forget(title, consequence, forgetIt);
        if (!done) return 'Nothing changed.';
        setConfigured(false);
        setVerified(false);
        setApiKey('');
        return `Forgotten. Nothing is stored for ${title}.`;
      }));

  const state: ConnectionState = configured ? (verified ? 'connected' : 'configured') : 'unconfigured';
  return (
    <Section id={id} title={title} hint={hint} actions={<StateChip state={state} detail={null} />}>
      <div className="hda-fields hda-fields--pair">
        <Field label="Address">
          <Input mono value={baseUrl} placeholder={placeholder} autoComplete="off" onChange={(event) => setBaseUrl(event.target.value)} />
        </Field>
        <Field label="API key" hint={configured ? 'A key is stored. Type a new one to replace it.' : keyHint}>
          <Input type="password" value={apiKey} autoComplete="off" placeholder={configured ? '••••••••' : ''} onChange={(event) => setApiKey(event.target.value)} />
        </Field>
      </div>
      <ActionRow>
        <Button variant="primary" disabled={!baseUrl || (!configured && !apiKey) || pending !== null} onClick={onSave} state={pending === 'save' ? 'loading' : 'idle'}>
          {pending === 'save' ? 'Testing…' : 'Save'}
        </Button>
        {configured ? (
          <Button variant="danger" onClick={onForget} disabled={pending !== null} state={pending === 'forget' ? 'loading' : 'idle'}>
            {pending === 'forget' ? 'Forgetting…' : 'Forget'}
          </Button>
        ) : null}
      </ActionRow>
      <StatusLine status={status} />
    </Section>
  );
}
