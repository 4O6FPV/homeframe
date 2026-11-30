import { useEffect, useState } from 'react';

import { api } from '../../api';
import { StatusLine, useAction } from '../action';
import { Section } from '../Shell';
import { Button, Check, Field, Input } from '../ui/ad';
import { ActionRow, StateChip, forget, usePending, type ConnectionState } from './shared';

// --- MQTT ------------------------------------------------------------------

export function Mqtt() {
  const [host, setHost] = useState('');
  const [port, setPort] = useState(1883);
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [tls, setTls] = useState(false);
  const [prefix, setPrefix] = useState('hadash');
  const [current, setCurrent] = useState<{ configured: boolean; connected?: boolean } | null>(null);
  const { status, run } = useAction();
  const { pending, track } = usePending<'save' | 'forget'>();

  useEffect(() => {
    api
      .getMqtt()
      .then((existing) => {
        setCurrent(existing);
        if (existing.connection) {
          setHost(existing.connection.host);
          setPort(existing.connection.port);
          setUsername(existing.connection.username ?? '');
          setTls(Boolean(existing.connection.tls));
          setPrefix(existing.connection.prefix ?? 'hadash');
        }
      })
      .catch(() => undefined);
  }, []);

  const save = () =>
    track('save', () =>
      run('Connecting…', async () => {
        const result = await api.saveMqtt({
          host,
          port,
          username: username || undefined,
          password: password || undefined,
          tls,
          prefix: prefix.trim() || 'hadash',
        });
        // `connected`, not `ok`: the endpoint saves and *then* dials, so it
        // reports success for a broker that will never answer.
        if (!result.connected) {
          setCurrent({ configured: true, connected: false });
          throw new Error('Saved, but the broker did not answer. Check the host, port and credentials.');
        }
        setPassword('');
        setCurrent({ configured: true, connected: true });
        return 'Connected. Screens will appear in Home Assistant as devices.';
      }));

  const forgetMqtt = () =>
    track('forget', () =>
      run('Forgetting…', async () => {
        const done = await forget(
          'MQTT',
          'Screens stop appearing in Home Assistant as devices. The broker itself is untouched.',
          () => api.forgetMqtt(),
        );
        if (!done) return 'Nothing changed.';
        setCurrent({ configured: false, connected: false });
        setPassword('');
        return 'Forgotten. Nothing is stored for MQTT.';
      }));

  const state: ConnectionState = current?.configured ? (current.connected ? 'connected' : 'configured') : 'unconfigured';

  return (
    <Section
      id="connection-mqtt"
      title="MQTT broker"
      hint="Optional. Shows each screen in Home Assistant as a device, and carries camera events."
      actions={<StateChip state={state} />}
    >
      <div className="hda-fields hda-fields--pair">
        {/* Host takes the room; a port is five digits wide. A pair at every width. */}
        <div className="hda-fields grid-cols-[minmax(0,1fr)_7.5rem]">
          <Field label="Host">
            <Input mono value={host} placeholder="192.0.2.110" autoComplete="off" onChange={(event) => setHost(event.target.value)} />
          </Field>
          <Field label="Port">
            <Input
              mono
              type="number"
              inputMode="numeric"
              min={1}
              max={65535}
              value={port}
              onChange={(event) => setPort(Number(event.target.value) || 1883)}
            />
          </Field>
        </div>
        <div className="hda-fields hda-fields--pair">
          <Field label="Username">
            <Input value={username} autoComplete="off" onChange={(event) => setUsername(event.target.value)} />
          </Field>
          <Field label="Password" hint={current?.configured ? 'Stored. Type a new one to replace it.' : undefined}>
            <Input
              type="password"
              value={password}
              autoComplete="off"
              placeholder={current?.configured ? '••••••••' : ''}
              onChange={(event) => setPassword(event.target.value)}
            />
          </Field>
        </div>
        <div className="hda-fields hda-fields--pair">
          <Field
            label="Topic prefix"
            hint="Change it only if another Homeframe server uses the same broker."
            error={/[+#]/.test(prefix) ? 'No + or # — they are MQTT wildcards.' : undefined}
          >
            <Input mono value={prefix} autoComplete="off" onChange={(event) => setPrefix(event.target.value)} />
          </Field>
          <Check label="TLS (the broker's encrypted port, usually 8883)" checked={tls} onChange={(event) => setTls(event.target.checked)} />
        </div>
      </div>

      <ActionRow>
        <Button variant="primary" disabled={!host || /[+#]/.test(prefix) || pending !== null} onClick={save} state={pending === 'save' ? 'loading' : 'idle'}>
          {pending === 'save' ? 'Connecting…' : 'Save'}
        </Button>
        {current?.configured ? (
          <Button variant="danger" onClick={forgetMqtt} disabled={pending !== null} state={pending === 'forget' ? 'loading' : 'idle'}>
            {pending === 'forget' ? 'Forgetting…' : 'Forget'}
          </Button>
        ) : null}
      </ActionRow>
      <StatusLine status={status} />
    </Section>
  );
}
