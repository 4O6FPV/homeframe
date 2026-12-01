/**
 * Adding an Android tablet running Fully Kiosk Browser (#114).
 *
 * The same register-and-done promise as a Pi panel, minus the installer: there
 * is nothing to install onto a tablet, so registering *is* provisioning. The
 * server stores the device's address and admin password, points the tablet at
 * its kiosk URL itself, and from then on drives the screen and polls health —
 * the device appears in the panel list above like any other.
 *
 * Two rules carried over from Provision.tsx:
 *
 * - **Test before add, always.** The test writes nothing and reports what
 *   answered (device name, app version), so "it worked" is evidence. The Add
 *   button stays disabled until a test has succeeded against the current
 *   credentials — registering a typo'd address creates a record whose tablet
 *   will never answer.
 * - **The password lives in this component and nowhere else on this side.**
 *   It is sent, stored in the server's encrypted secret store, and cleared
 *   from the form the moment registration succeeds.
 */

import { useState } from 'react';
import { api } from '../api';
import type { FullyTestResult } from '../api';
import { Button, Field, Input, Status } from './ui/ad';
import { Section } from './Shell';

interface AddFullyProps {
  /** Registration returns the one-time kiosk URL; the parent shows it. */
  onCreated: (issued: { id: string; token: string; url: string; note: string }) => void;
}

export function AddFully({ onCreated }: AddFullyProps) {
  const [id, setId] = useState('');
  const [name, setName] = useState('');
  const [host, setHost] = useState('');
  const [password, setPassword] = useState('');
  const [tested, setTested] = useState<FullyTestResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const ready = id.trim() && name.trim() && host.trim() && password.trim();

  const runTest = async () => {
    setBusy(true);
    setError(null);
    setTested(null);
    try {
      const result = await api.testFully({ host: host.trim(), password });
      if (!result.ok) {
        setError(result.error ?? 'The tablet did not answer.');
      } else {
        setTested(result);
      }
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(false);
    }
  };

  const runAdd = async () => {
    setBusy(true);
    setError(null);
    try {
      const result = await api.createFullyPanel({
        id: id.trim(),
        name: name.trim(),
        host: host.trim(),
        password,
      });
      // The server holds it now; keeping a copy in form state would be a
      // password sitting in a closed component's heap.
      setPassword('');
      setTested(null);
      setId('');
      setName('');
      setHost('');
      onCreated({
        id: result.panel.id,
        token: result.token,
        url: result.kiosk_url,
        // Registered either way; if the tablet itself could not be pointed at
        // its URL, the reason leads, so it is set up by hand rather than missed.
        note: result.device_configured
          ? result.note
          : `The tablet did not take its address (${result.device_error ?? 'no answer'}) — open the URL on it by hand. ${result.note}`,
      });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : String(caught));
    } finally {
      setBusy(false);
    }
  };

  const found = tested
    ? `Found ${tested.device_name ?? 'the tablet'}`
      + `${tested.app_version ? ` · Fully ${tested.app_version}` : ''}`
      + `${typeof tested.battery_level === 'number' ? ` · ${tested.battery_level}% battery` : ''}.`
    : null;

  return (
    <Section
      id="add-fully"
      title="Add a Fully Kiosk tablet (compatibility)"
      hint="For a tablet already running Fully Kiosk Browser (Plus license) with Remote Administration on. A new tablet is better with the Homeframe app above. Only the remote admin password is needed."
    >
      <div className="hda-fields hda-fields--pair max-w-[48rem] [&>.hda-field]:content-start">
        <Field label="Id">
          <Input
            mono
            value={id}
            placeholder="hall-tablet"
            onChange={(event) => setId(event.target.value)}
          />
        </Field>
        <Field label="Name">
          <Input
            value={name}
            placeholder="Hall tablet"
            onChange={(event) => setName(event.target.value)}
          />
        </Field>
      </div>
      <div className="hda-fields hda-fields--pair max-w-[48rem] [&>.hda-field]:content-start">
        <Field label="Address" hint="Where Fully's Remote Administration answers, port 2323 unless you changed it.">
          <Input
            mono
            value={host}
            placeholder="192.0.2.40"
            autoComplete="off"
            onChange={(event) => {
              setHost(event.target.value);
              setTested(null);
            }}
          />
        </Field>
        <Field label="Remote admin password">
          <Input
            type="password"
            value={password}
            autoComplete="off"
            onChange={(event) => {
              setPassword(event.target.value);
              setTested(null);
            }}
          />
        </Field>
      </div>

      <div className="hda-row">
        <Button
          disabled={!host.trim() || !password.trim() || busy}
          state={busy && !tested ? 'loading' : 'idle'}
          onClick={runTest}
        >
          {busy && !tested ? 'Testing…' : 'Test connection'}
        </Button>
        {/* Gated on a successful test against the *current* credentials —
            editing the address or password clears the evidence. Registering
            unreachable credentials makes a record whose tablet never answers,
            which reads as a broken feature rather than a typo. */}
        <Button
          variant="primary"
          disabled={!ready || busy || !tested}
          state={busy && tested ? 'loading' : 'idle'}
          onClick={runAdd}
          title={tested ? undefined : 'Test the connection first'}
        >
          {busy && tested ? 'Adding…' : 'Add device'}
        </Button>
        <Status
          className="hda-grow"
          status={error ? { tone: 'error', message: error } : found ? { tone: 'ok', message: found } : null}
        />
      </div>
    </Section>
  );
}
