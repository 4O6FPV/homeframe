import { useEffect, useState } from 'react';

import { api } from '../../api';
import { StatusLine, useAction } from '../action';
import { Section } from '../Shell';
import { Button, Field, Input } from '../ui/ad';
import { ActionRow, StateChip, forget, usePending, type ConnectionState } from './shared';

// --- Overseerr (#111) ------------------------------------------------------
//
// Seerr and Jellyseerr answer the same API, so this is their card too. Set up
// here only (P0-7): Screens → Seasons, which feeds the TVs' request tiles and
// Coming soon, says how it is and links back.

export function Overseerr() {
  const [baseUrl, setBaseUrl] = useState('');
  const [apiKey, setApiKey] = useState('');
  const [configured, setConfigured] = useState(false);
  const [verified, setVerified] = useState(false);
  const [version, setVersion] = useState<string | null>(null);
  const { status, run } = useAction();
  const { pending, track } = usePending<'save' | 'forget'>();

  useEffect(() => {
    api
      .getOverseerr()
      .then((current) => {
        setConfigured(current.configured);
        setVerified(current.verified);
        if (current.base_url) setBaseUrl(current.base_url);
      })
      .catch(() => undefined);
  }, []);

  const save = () =>
    track('save', () =>
      run('Testing…', async () => {
        const result = await api.saveOverseerr({
          base_url: baseUrl,
          api_key: apiKey || undefined,
        });
        if (!result.ok) {
          setConfigured(true);
          setVerified(false);
          throw new Error(result.error ?? 'Could not reach Overseerr');
        }
        setApiKey('');
        setConfigured(true);
        setVerified(true);
        setVersion(result.version ?? null);
        // The version is the evidence that it worked — "saved" with no
        // proof is the state that has you debugging the panel when the
        // problem is a typo in a hostname.
        return result.version ? `Connected. Overseerr ${result.version}.` : 'Connected.';
      }));

  const forgetOverseerr = () =>
    track('forget', () =>
      run('Forgetting…', async () => {
        const done = await forget(
          'Overseerr',
          'The media center widget loses search, requests and the recently-added rail, and the TVs their request tiles and Coming soon, until Overseerr is connected again.',
          () => api.forgetOverseerr(),
        );
        if (!done) return 'Nothing changed.';
        setConfigured(false);
        setVerified(false);
        setVersion(null);
        setApiKey('');
        return 'Forgotten. Nothing is stored for Overseerr.';
      }));

  const state: ConnectionState = configured ? (verified ? 'connected' : 'configured') : 'unconfigured';

  return (
    <Section
      id="connection-overseerr"
      title="Overseerr"
      hint="Optional — Seerr, Overseerr or Jellyseerr. For the media center widget (search, requests, the recently-added rail) and the TVs' request tiles in the seasonal rows and Coming soon."
      actions={<StateChip state={state} detail={version ? `Overseerr ${version}` : null} />}
    >
      <div className="hda-fields hda-fields--pair">
        <Field label="Address">
          <Input
            mono
            value={baseUrl}
            placeholder="https://requests.example.com"
            autoComplete="off"
            onChange={(event) => setBaseUrl(event.target.value)}
          />
        </Field>
        <Field
          label="API key"
          hint={configured ? 'A key is stored. Type a new one to replace it.' : 'Overseerr → Settings → General → API key.'}
        >
          <Input
            type="password"
            value={apiKey}
            autoComplete="off"
            placeholder={configured ? '••••••••' : ''}
            onChange={(event) => setApiKey(event.target.value)}
          />
        </Field>
      </div>

      <ActionRow>
        <Button
          variant="primary"
          disabled={!baseUrl || (!configured && !apiKey) || pending !== null}
          onClick={save}
          state={pending === 'save' ? 'loading' : 'idle'}
        >
          {pending === 'save' ? 'Testing…' : 'Save'}
        </Button>
        {configured ? (
          <Button variant="danger" onClick={forgetOverseerr} disabled={pending !== null} state={pending === 'forget' ? 'loading' : 'idle'}>
            {pending === 'forget' ? 'Forgetting…' : 'Forget'}
          </Button>
        ) : null}
      </ActionRow>
      <StatusLine status={status} />
    </Section>
  );
}
