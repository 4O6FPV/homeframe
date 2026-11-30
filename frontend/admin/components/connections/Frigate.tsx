import { useEffect, useState } from 'react';

import { api } from '../../api';
import { StatusLine, useAction } from '../action';
import { Section } from '../Shell';
import { Button, Check, Field, Id, Input, Table } from '../ui/ad';
import { ActionRow, StateChip, forget, usePending, type ConnectionState } from './shared';

// --- Frigate ---------------------------------------------------------------

/** Frigate and the camera names it brings: the names appear once it connects. */
export function FrigateAndCameras() {
  const [connected, setConnected] = useState(0);
  return (
    <>
      <Frigate onConnected={() => setConnected((n) => n + 1)} />
      <CameraNames key={connected} />
    </>
  );
}

export function Frigate({ onConnected }: { onConnected?: () => void } = {}) {
  const [baseUrl, setBaseUrl] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [clearLogin, setClearLogin] = useState(false);
  const [configured, setConfigured] = useState(false);
  const [verified, setVerified] = useState(false);
  // Whether a username/password is stored — separate from `configured`,
  // because an open Frigate has an address and no credential at all.
  const [credentialsSet, setCredentialsSet] = useState(false);
  const [cameraCount, setCameraCount] = useState<number | null>(null);
  // go2rtc's own RTSP login (port 8554), for the server's MJPEG reads. The
  // username comes back; the password is write-only, so the field is "set"
  // or "change", never a value.
  const [rtspUsername, setRtspUsername] = useState('');
  const [savedRtspUsername, setSavedRtspUsername] = useState('');
  const [rtspPassword, setRtspPassword] = useState('');
  const [rtspAuth, setRtspAuth] = useState(false);
  const { status, run } = useAction();
  const { pending, track } = usePending<'save' | 'forget'>();

  useEffect(() => {
    api
      .getFrigate()
      .then((current) => {
        setConfigured(current.configured);
        setVerified(current.verified);
        setCredentialsSet(current.credentials_set);
        if (current.base_url) setBaseUrl(current.base_url);
        setRtspAuth(Boolean(current.rtsp_auth));
        setRtspUsername(current.rtsp_username ?? '');
        setSavedRtspUsername(current.rtsp_username ?? '');
      })
      .catch(() => undefined);
  }, []);

  // Sent only when touched: nothing sent keeps the stored login.
  const rtspTouched = rtspUsername.trim() !== savedRtspUsername || Boolean(rtspPassword);
  const save = () =>
    track('save', () =>
      run('Testing…', async () => {
        const result = await api.saveFrigate({
          base_url: baseUrl,
          username: username || undefined,
          password: password || undefined,
          clear_credentials: clearLogin || undefined,
          ...(rtspTouched ? { rtsp_username: rtspUsername.trim(), rtsp_password: rtspPassword } : {}),
        });
        if (result.connection) {
          setRtspAuth(Boolean(result.connection.rtsp_auth));
          setRtspUsername(result.connection.rtsp_username ?? '');
          setSavedRtspUsername(result.connection.rtsp_username ?? '');
        }
        setRtspPassword('');
        if (!result.ok) {
          setConfigured(true);
          setVerified(false);
          throw new Error(result.error ?? 'Could not reach Frigate');
        }
        setCredentialsSet(Boolean(password) || (credentialsSet && !clearLogin));
        setPassword('');
        setUsername('');
        setClearLogin(false);
        setConfigured(true);
        setVerified(true);
        // The camera count is the answer to "did that work", and it is the
        // number you need next anyway when placing a camera widget.
        const { cameras } = await api.listCameras();
        setCameraCount(cameras.length);
        onConnected?.();
        return `Connected. ${cameras.length} camera${cameras.length === 1 ? '' : 's'}.`;
      }));

  const forgetFrigate = () =>
    track('forget', () =>
      run('Forgetting…', async () => {
        const done = await forget(
          'Frigate',
          'Camera widgets stop streaming until Frigate is connected again.',
          () => api.forgetFrigate(),
        );
        if (!done) return 'Nothing changed.';
        setConfigured(false);
        setVerified(false);
        setCredentialsSet(false);
        setCameraCount(null);
        setPassword('');
        setRtspAuth(false);
        setRtspUsername('');
        setSavedRtspUsername('');
        setRtspPassword('');
        return 'Forgotten. Nothing is stored for Frigate.';
      }));

  const halfLogin = Boolean(username) !== Boolean(password);
  // A password alone, or a new username with no password stored to keep.
  const halfRtsp = rtspUsername.trim() ? !rtspPassword && !rtspAuth : Boolean(rtspPassword);
  const state: ConnectionState = configured ? (verified ? 'connected' : 'configured') : 'unconfigured';
  const detail = cameraCount === null ? null : `${cameraCount} camera${cameraCount === 1 ? '' : 's'}`;

  return (
    <Section
      id="connection-frigate"
      title="Frigate"
      hint="Optional — needed only for camera widgets. Saving tests the address and counts the cameras."
      actions={<StateChip state={state} detail={detail} />}
    >
      <div className="hda-fields">
        <Field label="Address">
          <Input
            mono
            value={baseUrl}
            placeholder="http://frigate.local:5000"
            autoComplete="off"
            onChange={(event) => setBaseUrl(event.target.value)}
          />
        </Field>
        {/* The credential is the pair here, not the address: an open Frigate
            needs neither, and a locked one needs both. */}
        <div className="hda-fields hda-fields--pair">
          <Field label="Username" hint="Only if Frigate asks for one.">
            <Input value={username} autoComplete="off" onChange={(event) => setUsername(event.target.value)} />
          </Field>
          <Field
            label="Password"
            hint={credentialsSet ? 'A login is stored and kept. Type a new pair to replace it.' : undefined}
            error={halfLogin ? 'Give both a username and a password, or neither.' : undefined}
          >
            <Input
              type="password"
              value={password}
              autoComplete="off"
              placeholder={credentialsSet ? '••••••••' : ''}
              onChange={(event) => setPassword(event.target.value)}
            />
          </Field>
        </div>
        {credentialsSet ? (
          <Check
            label="Remove the stored login (for a Frigate that no longer asks for one)"
            checked={clearLogin}
            onChange={(event) => setClearLogin(event.target.checked)}
          />
        ) : null}
        <div className="hda-fields hda-fields--pair">
          <Field
            label="go2rtc RTSP username"
            hint="Only if go2rtc's RTSP server asks for a password (go2rtc → rtsp → username/password in Frigate's config)."
          >
            <Input value={rtspUsername} autoComplete="off" onChange={(event) => setRtspUsername(event.target.value)} />
          </Field>
          <Field
            label={rtspAuth ? 'go2rtc RTSP password (change)' : 'go2rtc RTSP password'}
            hint={rtspAuth ? 'A password is stored and kept. Type a new one to change it; empty both to remove the login.' : undefined}
            error={halfRtsp ? 'Give both an RTSP username and password, or neither.' : undefined}
          >
            <Input
              type="password"
              value={rtspPassword}
              autoComplete="new-password"
              placeholder={rtspAuth ? '••••••••' : ''}
              onChange={(event) => setRtspPassword(event.target.value)}
            />
          </Field>
        </div>
      </div>

      <ActionRow>
        <Button variant="primary" disabled={!baseUrl || halfLogin || halfRtsp || pending !== null} onClick={save} state={pending === 'save' ? 'loading' : 'idle'}>
          {pending === 'save' ? 'Testing…' : 'Save'}
        </Button>
        {configured ? (
          <Button variant="danger" onClick={forgetFrigate} disabled={pending !== null} state={pending === 'forget' ? 'loading' : 'idle'}>
            {pending === 'forget' ? 'Forgetting…' : 'Forget'}
          </Button>
        ) : null}
      </ActionRow>
      <StatusLine status={status} />
    </Section>
  );
}

// --- Camera names ----------------------------------------------------------

/**
 * What the household calls each camera. Frigate's names are not where they
 * point ('frontdoor' watches the patio), and the panels, the TVs and the voice
 * each kept a list of their own that disagreed. One list here; every board's
 * camera tiles and the voice read it.
 */
export function CameraNames() {
  const [names, setNames] = useState<Record<string, string> | null>(null);
  const [cameras, setCameras] = useState<string[]>([]);
  const { status, busy, run } = useAction();
  useEffect(() => {
    api.listCameras()
      .then((r) => {
        setCameras(r.cameras.map((c) => c.name));
        setNames(Object.fromEntries(r.cameras.map((c) => [c.name, c.label ?? ''])));
      })
      .catch(() => setNames({}));
  }, []);
  if (!names || !cameras.length) return null;
  const save = () => run('Saving…', async () => {
    const out = await api.saveCameraNames(names);
    return `Saved ${Object.keys(out.names).length} names. Republish a room's window to pick them up.`;
  });
  return (
    <Section id="connection-camera-names" title="Camera names" hint="What the house calls each camera, on screens and by voice.">
      <Table>
        <tbody>
          {cameras.map((cam) => (
            <tr key={cam}>
              <td><Id>{cam}</Id></td>
              <td>
                <Input
                  size="sm"
                  aria-label={`Name for ${cam}`}
                  value={names[cam] ?? ''}
                  onChange={(event) => setNames((current) => ({ ...(current ?? {}), [cam]: event.target.value }))}
                />
              </td>
            </tr>
          ))}
        </tbody>
      </Table>
      <ActionRow>
        <Button variant="primary" onClick={save} disabled={busy} state={busy ? 'loading' : 'idle'}>
          Save names
        </Button>
      </ActionRow>
      <StatusLine status={status} />
    </Section>
  );
}
