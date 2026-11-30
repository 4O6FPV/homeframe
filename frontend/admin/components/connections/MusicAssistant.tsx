import { useEffect, useState } from 'react';

import { api } from '../../api';
import { StatusLine, useAction } from '../action';
import { Section } from '../Shell';
import { Button, Field, Input } from '../ui/ad';
import { ActionRow, StateChip, forget, usePending, type ConnectionState } from './shared';

// --- Music Assistant -------------------------------------------------------

export function MusicAssistant() {
  const [baseUrl, setBaseUrl] = useState('');
  const [token, setToken] = useState('');
  const [current, setCurrent] = useState<{ configured: boolean; verified: boolean } | null>(null);
  const [server, setServer] = useState<string | null>(null);
  const { status, run } = useAction();
  const { pending, track } = usePending<'save' | 'forget'>();

  useEffect(() => {
    api
      .getMusic()
      .then((existing) => {
        setCurrent({ configured: existing.configured, verified: existing.verified });
        if (existing.base_url) setBaseUrl(existing.base_url);
      })
      .catch(() => undefined);
  }, []);

  const save = () =>
    track('save', () =>
      run('Testing…', async () => {
        // The save verifies by actually connecting: a reachable server that
        // rejects the token looks identical from the outside, so "saved"
        // against a broken credential is the least useful thing this can say.
        const result = await api.saveMusic({ base_url: baseUrl, token: token || undefined });
        if (result.error) {
          setCurrent({ configured: true, verified: false });
          throw new Error(
            `Saved, but Music Assistant did not answer: ${result.error}. The address is kept; fix it and test again.`,
          );
        }
        setToken('');
        setCurrent({ configured: true, verified: result.verified });
        const health = await api.musicStatus().catch(() => ({ server: '' }));
        setServer(health.server || null);
        return health.server ? `Connected. Music Assistant ${health.server}.` : 'Connected.';
      }));

  const forgetMusic = () =>
    track('forget', () =>
      run('Forgetting…', async () => {
        const done = await forget(
          'Music Assistant',
          'The music widget goes quiet until a server is connected again.',
          () => api.forgetMusic(),
        );
        if (!done) return 'Nothing changed.';
        setCurrent({ configured: false, verified: false });
        setServer(null);
        setToken('');
        return 'Forgotten. Nothing is stored for Music Assistant.';
      }));

  const state: ConnectionState = current?.configured ? (current.verified ? 'connected' : 'configured') : 'unconfigured';

  return (
    <Section
      id="connection-music"
      title="Music Assistant"
      hint="Optional — needed only for the music widget. Music Assistant is its own server, separate from the Home Assistant add-on."
      actions={<StateChip state={state} detail={server ? `Music Assistant ${server}` : null} />}
    >
      <div className="hda-fields hda-fields--pair">
        <Field label="Address">
          <Input
            mono
            value={baseUrl}
            placeholder="http://music.local:8095"
            autoComplete="off"
            onChange={(event) => setBaseUrl(event.target.value)}
          />
        </Field>
        <Field
          label="Token"
          hint={current?.configured ? 'A token is stored. Type a new one to replace it.' : 'Only if the server asks for one.'}
        >
          <Input
            type="password"
            value={token}
            autoComplete="off"
            placeholder={current?.configured ? '••••••••' : ''}
            onChange={(event) => setToken(event.target.value)}
          />
        </Field>
      </div>

      <ActionRow>
        <Button variant="primary" disabled={!baseUrl || pending !== null} onClick={save} state={pending === 'save' ? 'loading' : 'idle'}>
          {pending === 'save' ? 'Testing…' : current?.configured ? 'Test and save' : 'Save'}
        </Button>
        {current?.configured ? (
          <Button variant="danger" onClick={forgetMusic} disabled={pending !== null} state={pending === 'forget' ? 'loading' : 'idle'}>
            {pending === 'forget' ? 'Forgetting…' : 'Forget'}
          </Button>
        ) : null}
      </ActionRow>
      <StatusLine status={status} />
    </Section>
  );
}
