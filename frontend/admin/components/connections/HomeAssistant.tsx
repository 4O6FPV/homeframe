import { useEffect, useState } from 'react';

import { api } from '../../api';
import type { DiscoveredHa, HaTestResult } from '../../api';
import { StatusLine, useAction } from '../action';
import { Section } from '../Shell';
import { Button, ChipButton, Field, Input } from '../ui/ad';
import { ActionRow, StateChip, forget, usePending, type ConnectionState } from './shared';

// --- Home Assistant --------------------------------------------------------

/**
 * A failed test, said in words somebody setting this up for the first time
 * can act on. The server names the kind of failure; the exception text behind
 * it ("[Errno 111] Connect call failed") is for the logs, not for this line.
 */
export function haProblem(result: Pick<HaTestResult, 'reason'>): string {
  switch (result.reason) {
    case 'invalid_url':
      return 'That address does not look right. It should look like http://homeassistant.local:8123.';
    case 'not_ha':
      return 'Something answered at that address, but it is not Home Assistant. Check the address and the port (usually 8123).';
    case 'unreachable':
      return 'Could not reach Home Assistant at that address. Check it is switched on, and that the address and port are right.';
    case 'timeout':
      return 'Home Assistant did not answer in time. Check the address, and that this server can reach it on your network.';
    case 'ssl':
      return 'The secure (https) connection failed. Try the http:// address instead, or check Home Assistant’s certificate.';
    case 'auth':
      return 'Home Assistant turned the token down. Make a new long-lived access token and paste all of it.';
    default:
      return 'Could not connect to Home Assistant. Check the address and the token, then test again.';
  }
}

/** "Home Assistant 2026.8.1 — 14 areas, 2 people": what a passing test found. */
export function haFound(result: HaTestResult): string {
  const counts = [
    result.areas === undefined ? null : `${result.areas} area${result.areas === 1 ? '' : 's'}`,
    result.people === undefined ? null : `${result.people} ${result.people === 1 ? 'person' : 'people'}`,
  ].filter(Boolean);
  return `Home Assistant ${result.ha_version ?? ''}`.trim() + (counts.length ? `, ${counts.join(', ')}` : '');
}

/** What a sign-in that came back (`/admin?ha=…`) says, in words. */
export function signInOutcome(code: string): { tone: 'ok' | 'error'; message: string } | null {
  switch (code) {
    case '': return null;
    case 'signed-in': return { tone: 'ok', message: 'Signed in with Home Assistant. Connected.' };
    case 'expired': return { tone: 'error', message: 'That sign-in took too long or was already used. Sign in again.' };
    case 'refused': return { tone: 'error', message: 'Home Assistant did not finish the sign-in. Try again, or use a long-lived token instead.' };
    case 'not_admin': return { tone: 'error', message: 'That Home Assistant user is not an administrator. Sign in as one, or use an administrator’s token.' };
    default: return { tone: 'error', message: haProblem({ reason: code as HaTestResult['reason'] }) };
  }
}

/** The outcome of a sign-in, read once from the address and then taken out of it. */
function takeSignInOutcome(): string {
  const params = new URLSearchParams(window.location.search);
  const code = params.get('ha') ?? '';
  if (code) {
    params.delete('ha');
    const rest = params.toString();
    window.history.replaceState(null, '', `${window.location.pathname}${rest ? `?${rest}` : ''}${window.location.hash}`);
  }
  return code;
}

/**
 * `onSaved` is for the guided setup, which waits on a saved, working
 * connection before it lets anybody past this step; `back` is where Home
 * Assistant's sign-in returns to.
 */
export function HomeAssistant({ onSaved, back = 'settings' }: { onSaved?: () => void; back?: 'guide' | 'settings' } = {}) {
  const [outcome] = useState(takeSignInOutcome);
  const [viaOAuth, setViaOAuth] = useState(false);
  const [useToken, setUseToken] = useState(false);
  const [baseUrl, setBaseUrl] = useState('');
  const [token, setToken] = useState('');
  const [configured, setConfigured] = useState<{ base_url: string | null } | null>(null);
  const [viaAddon, setViaAddon] = useState(false);
  const [connected, setConnected] = useState(false);
  const [version, setVersion] = useState<string | null>(null);
  const [found, setFound] = useState<DiscoveredHa[] | null>(null);
  // The address+token pair that last passed a test. Save is enabled only while
  // the fields still hold it: edit either and the evidence is stale.
  const [tested, setTested] = useState<{ baseUrl: string; token: string } | null>(null);
  const { status, run } = useAction();
  const { pending, track } = usePending<'discover' | 'signin' | 'test' | 'save' | 'forget'>();

  useEffect(() => {
    // Two calls because they answer different questions: the connection record
    // has the address, the live status has whether the socket is actually up.
    api
      .getHaConnection()
      .then((current) => {
        setConfigured(current.configured ? current : null);
        setViaAddon(current.via === 'addon');
        setViaOAuth(current.via === 'oauth');
        // A house that pasted a token keeps the token form open: that is its way in.
        if (current.via === 'token') setUseToken(true);
        if (current.configured && outcome === 'signed-in') onSaved?.();
        if (current.base_url) setBaseUrl(current.base_url);
      })
      .catch(() => setConfigured(null));
    api
      .haStatus()
      .then((info) => {
        setConnected(info.connected);
        setVersion(info.ha_version ?? null);
      })
      .catch(() => undefined);
  }, []);

  // As an add-on there is no token here to test with: the test is whether the
  // Supervisor's connection is up, which is what the server already knows.
  const testAddon = () =>
    track('test', () =>
      run('Testing…', async () => {
        const info = await api.haStatus();
        setConnected(info.connected);
        setVersion(info.ha_version ?? null);
        if (!info.connected) {
          throw new Error('Home Assistant is not answering right now. It may be restarting; test again in a minute.');
        }
        return `Connected to Home Assistant ${info.ha_version ?? ''}`.trim() + '.';
      }));

  const discover = () =>
    track('discover', () =>
      run('Looking for Home Assistant…', async () => {
        const { instances } = await api.discoverHa();
        setFound(instances);
        if (instances.length === 1 && instances[0]?.base_url) {
          setBaseUrl(instances[0].base_url);
        }
        // An empty result is the everyday case behind a Docker bridge, and the
        // address field is right there — so it is a fact, not a failure.
        return instances.length
          ? `Found ${instances.length} instance${instances.length > 1 ? 's' : ''}.`
          : 'Nothing answered on the network. Type the address instead.';
      }));

  // Sign in with Home Assistant (the default, §15.1): the browser goes to Home
  // Assistant's own sign-in page and comes back here with the outcome.
  const signIn = () =>
    track('signin', () =>
      run('Opening Home Assistant’s sign-in…', async () => {
        const { authorize_url: to } = await api.startHaSignIn(baseUrl, back);
        window.location.assign(to);
        return 'Opening Home Assistant’s sign-in…';
      }));

  const test = () =>
    track('test', () =>
      run('Testing…', async () => {
        const result = await api.testHa(baseUrl, token);
        if (!result.ok) throw new Error(haProblem(result));
        setTested({ baseUrl, token });
        return `Connected to ${haFound(result)}. Save to keep it.`;
      }));

  const save = () =>
    track('save', () =>
      run('Saving…', async () => {
        const result = await api.saveHa(baseUrl, token);
        if (!result.ok) throw new Error('Saved, but the connection failed');
        setToken('');
        setTested(null);
        setConfigured({ base_url: baseUrl });
        setConnected(true);
        setVersion(result.ha_version ?? null);
        onSaved?.();
        return `Connected and saved. Home Assistant ${result.ha_version}.`;
      }));

  const forgetHa = () =>
    track('forget', () =>
      run('Forgetting…', async () => {
        const done = await forget(
          'Home Assistant',
          'The address and token are removed. Screens stop showing live data until Home Assistant is connected again.',
          () => api.forgetHa(),
        );
        if (!done) return 'Nothing changed.';
        setConfigured(null);
        setConnected(false);
        setVersion(null);
        setToken('');
        setTested(null);
        return 'Forgotten. Nothing is stored for Home Assistant.';
      }));

  const canTest = Boolean(baseUrl && token);
  const canSave = tested !== null && tested.baseUrl === baseUrl && tested.token === token;
  const state: ConnectionState = connected ? 'connected' : configured ? 'configured' : 'unconfigured';

  if (viaAddon) {
    return (
      <Section
        id="connection-ha"
        title="Home Assistant"
        hint="Homeframe shows and controls what Home Assistant knows."
        actions={<StateChip state={state} detail={version ? `Home Assistant ${version}` : null} />}
      >
        <p className="m-0">Connected through the Home Assistant add-on — nothing to set up.</p>
        <ActionRow>
          <Button onClick={testAddon} disabled={pending !== null} state={pending === 'test' ? 'loading' : 'idle'}>
            {pending === 'test' ? 'Testing…' : 'Test'}
          </Button>
        </ActionRow>
        <StatusLine status={status} />
      </Section>
    );
  }

  return (
    <Section
      id="connection-ha"
      title="Home Assistant"
      hint="Homeframe shows and controls what Home Assistant knows."
      actions={<StateChip state={state} detail={version ? `Home Assistant ${version}` : null} />}
    >
      <Field label="Address" hint="Type it, or ask the network with Find it." className="max-w-[32rem]">
        <Input
          value={baseUrl}
          placeholder="http://homeassistant.local:8123"
          autoComplete="off"
          onChange={(event) => setBaseUrl(event.target.value)}
        />
      </Field>
      {found && found.length > 0 && (
        <div className="hda-chips" aria-label="Instances found on the network">
          {found.map((instance) => (
            <ChipButton
              key={`${instance.name}-${instance.base_url}`}
              tone="plain"
              pressed={Boolean(instance.base_url) && instance.base_url === baseUrl}
              onClick={() => setBaseUrl(instance.base_url ?? '')}
              title={instance.name}
            >
              {/* The chip's own ink, so the pressed (accent-filled) one stays readable. */}
              <span className="font-mono">{instance.base_url ?? instance.name}</span>
              {instance.version ? <span className="font-medium text-ink-2 in-aria-pressed:text-inherit in-aria-pressed:opacity-80">{instance.version}</span> : null}
            </ChipButton>
          ))}
        </div>
      )}

      <ActionRow>
        <Button onClick={discover} disabled={pending !== null} state={pending === 'discover' ? 'loading' : 'idle'}>
          {pending === 'discover' ? 'Looking…' : 'Find it'}
        </Button>
        {!useToken ? (
          <Button
            variant="primary"
            onClick={signIn}
            disabled={!baseUrl || pending !== null}
            state={pending === 'signin' ? 'loading' : 'idle'}
          >
            {pending === 'signin' ? 'Opening…' : viaOAuth ? 'Sign in again' : 'Sign in with Home Assistant'}
          </Button>
        ) : null}
        {configured ? (
          <Button variant="danger" onClick={forgetHa} disabled={pending !== null} state={pending === 'forget' ? 'loading' : 'idle'}>
            {pending === 'forget' ? 'Forgetting…' : 'Forget'}
          </Button>
        ) : null}
      </ActionRow>
      {viaOAuth && configured ? <p className="m-0 text-sm text-ink-2">Signed in with Home Assistant. Homeframe renews the sign-in on its own.</p> : null}

      {/* The fallback (§15.1): a long-lived token, for a Home Assistant this
          browser cannot reach, or a house that already uses one. */}
      <button type="button" className="hda-btn hda-btn--quiet hda-btn--sm justify-self-start" aria-expanded={useToken} onClick={() => setUseToken((open) => !open)}>
        {useToken ? 'Sign in with Home Assistant instead' : 'Use a long-lived token instead'}
      </button>
      {useToken ? (
        <>
          <Field
            label="Long-lived access token"
            className="max-w-[32rem]"
            hint={configured && !viaOAuth
              ? 'A token is stored. Type a new one to replace it.'
              : 'In Home Assistant: your profile → Security → Create token. Paste all of it.'}
          >
            <Input
              type="password"
              value={token}
              autoComplete="off"
              placeholder={configured && !viaOAuth ? '••••••••' : ''}
              onChange={(event) => setToken(event.target.value)}
            />
          </Field>
          <ActionRow>
            <Button onClick={test} disabled={!canTest || pending !== null} state={pending === 'test' ? 'loading' : 'idle'}>
              {pending === 'test' ? 'Testing…' : 'Test'}
            </Button>
            <Button
              variant="primary"
              onClick={save}
              disabled={!canSave || pending !== null}
              state={pending === 'save' ? 'loading' : 'idle'}
              title={canSave ? undefined : 'Test the connection first'}
            >
              {pending === 'save' ? 'Saving…' : 'Save'}
            </Button>
          </ActionRow>
        </>
      ) : null}
      <StatusLine status={status ?? signInOutcome(outcome)} />
    </Section>
  );
}
