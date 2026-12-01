/**
 * Reaching the Pi: waiting for it to appear on the network, then signing in
 * to it once.
 *
 * The wait is the server asking, every few seconds, whether `<name>.local`
 * answers and whether it takes SSH — the two things that go wrong on a first
 * card (Wi-Fi details, SSH left unticked), each said as what to check. A typed
 * address is always accepted, because some networks never pass the name on.
 *
 * Signing in is the one time a password is typed. The server uses it to put
 * its own key on the Pi and forgets it; this component clears it the moment
 * the server answers, and never writes it anywhere.
 */

import { useEffect, useState } from 'react';

import { api } from '../../api';
import { FIND_MS, PATIENCE_MS, failure, plainError } from '../../lib/piSetup';
import type { FindResult, SignInResult } from '../../types';
import { On } from '../guide/GuideStep';
import { Button, Check, Field, Input, Note, Status, Textarea } from '../ui/ad';
import { confirmDialog } from '../ui/confirm';
import { useAction } from '../action';
import { Step, type StepProps } from './common';

type Looking = { state: 'looking'; result: FindResult | null } | { state: 'timeout'; result: FindResult | null };

export function PowerStep({ number, saved, update, go }: StepProps) {
  const [text, setText] = useState(saved.host ?? saved.hostname ?? '');
  const [target, setTarget] = useState(text.trim());
  const [round, setRound] = useState(0);
  const [looking, setLooking] = useState<Looking>({ state: 'looking', result: null });

  useEffect(() => {
    if (!target) return undefined;
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const started = Date.now();
    setLooking({ state: 'looking', result: null });
    const poll = async () => {
      let result: FindResult | null = null;
      try {
        result = await api.findHost(target);
      } catch {
        // A blip while the server restarts is not the Pi's answer; ask again.
      }
      if (!live) return;
      if (result?.found && result.ssh) {
        setLooking({ state: 'looking', result });
        return;
      }
      if (Date.now() - started >= PATIENCE_MS) {
        setLooking({ state: 'timeout', result });
        return;
      }
      setLooking({ state: 'looking', result });
      timer = setTimeout(() => void poll(), FIND_MS);
    };
    void poll();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [target, round]);

  const result = looking.result;
  const ready = Boolean(result?.found && result.ssh);
  const name = result?.name || target;
  return (
    <Step
      number={number}
      title="Plug it in and switch it on"
      lines={[
        'Put the card in the Pi and connect the screen (on a Pi 4 or 5, the HDMI port nearest the power socket).',
        'Plug in the power. The first start takes 2 to 5 minutes: the Pi sets itself up and restarts once.',
        'This page looks for it by name. If your network does not pass names on, type its IP address instead (your router\'s list of devices shows it).',
      ]}
      back={() => go('flash')}
      next={ready ? () => { update({ host: result!.address }); go('signin'); } : undefined}
    >
      <div className="hda-row">
        <Field label="Its name or IP address">
          <Input mono autoComplete="off" value={text} placeholder="kitchen-screen" onChange={(event) => setText(event.target.value)} />
        </Field>
        {text.trim() !== target && (
          <Button onClick={() => setTarget(text.trim())} disabled={!text.trim()}>Look for it</Button>
        )}
      </div>
      {!target ? null : ready ? (
        <Note tone="ok"><strong>Found it</strong> at {result!.address}.</Note>
      ) : result?.found ? (
        <Note tone="alert">
          <strong>Found the Pi at {result.address}, but it is not taking sign-ins.</strong> SSH was not turned on:
          flash the card again with <On>Services → Enable SSH</On> ticked.
        </Note>
      ) : looking.state === 'timeout' ? (
        <>
          <Note tone="alert">
            Still no sign of <bdi>{name}</bdi> after a few minutes. Check the power light is on, the Wi-Fi name and password
            in Imager were exact (capitals count), and this computer is on the same network. Then try again, or type its IP address.
          </Note>
          <div><Button onClick={() => setRound((value) => value + 1)}>Try again</Button></div>
        </>
      ) : (
        <Note>
          Looking for <strong dir="auto">{name}</strong>…{result ? ' Not there yet; still looking.' : ''}
        </Note>
      )}
    </Step>
  );
}

export function SignInStep({ number, saved, update, go }: StepProps) {
  const [user, setUser] = useState(saved.user ?? '');
  const [password, setPassword] = useState('');
  const [useKey, setUseKey] = useState(false);
  const [keyText, setKeyText] = useState('');
  const [done, setDone] = useState<SignInResult | null>(null);
  const [keyChanged, setKeyChanged] = useState(false);
  const { status, run, busy } = useAction();
  const host = saved.host ?? '';

  const signIn = () =>
    run('Signing in…', async () => {
      setKeyChanged(false);
      try {
        const result = await api.signIn({
          host,
          user: user.trim(),
          ...(useKey ? { private_key: keyText } : { password }),
        });
        setDone(result);
        update({ user: user.trim(), signedIn: true });
        return 'Signed in.';
      } catch (cause) {
        const { code, message } = failure(cause);
        setKeyChanged(code === 'host_key_changed');
        throw new Error(plainError(code, message));
      } finally {
        // Used once, then gone: a retry is one more thing to type, and a
        // password sitting in a finished step's state is one in a heap dump.
        setPassword('');
        setKeyText('');
      }
    });

  const trustNewKey = async () => {
    if (!(await confirmDialog({
      title: 'Trust this Pi’s new identity?',
      body: 'Only if you flashed its card again (or it is a different Pi given the same address). '
        + 'If neither, something else is answering there and should not be given the password.',
      action: 'Trust the new key',
    }))) return;
    await api.forgetHostKey(host).catch(() => undefined);
    setKeyChanged(false);
  };

  const ready = user.trim() && (useKey ? keyText.trim() : password);
  return (
    <Step
      number={number}
      title="Sign in to the Pi"
      lines={[
        'Type the username and password you chose in Imager.',
        'This server then puts its own key on the Pi, so it never needs the password again. The password is used once and not kept, here or on the server.',
      ]}
      back={() => go('power')}
      next={saved.signedIn ? () => go('check') : undefined}
    >
      <div className="hda-fields hda-fields--pair">
        <Field label="Username">
          <Input mono autoComplete="off" value={user} onChange={(event) => setUser(event.target.value)} />
        </Field>
        {!useKey && (
          <Field label="Password">
            <Input type="password" autoComplete="off" value={password} onChange={(event) => setPassword(event.target.value)} />
          </Field>
        )}
      </div>
      {useKey && (
        <Field label="Private key" hint="The whole key, from its BEGIN line to its END line, without a passphrase. Used once, not kept.">
          <Textarea mono rows={5} spellCheck={false} autoComplete="off" value={keyText} onChange={(event) => setKeyText(event.target.value)} />
        </Field>
      )}
      <Check label="Sign in with a private key instead" checked={useKey} onChange={(event) => setUseKey(event.target.checked)} />
      <div className="hda-row">
        <Button variant={saved.signedIn ? 'default' : 'primary'} disabled={busy || !ready || !host} state={busy ? 'loading' : 'idle'} onClick={() => void signIn()}>
          {busy ? 'Signing in…' : 'Sign in'}
        </Button>
        {keyChanged && <Button variant="danger" onClick={() => void trustNewKey()}>Trust the new key</Button>}
        {!saved.signedIn && (
          <Button variant="quiet" disabled={!user.trim()} onClick={() => { update({ user: user.trim(), signedIn: true }); go('check'); }}>
            This server's key is already on it
          </Button>
        )}
        <Status status={status} className="hda-grow" />
      </div>
      {done && (
        <Note tone="ok">
          <strong>Signed in, and this server's key is on the Pi.</strong> Your password was not kept.
          {done.sudo_granted && ' The user can now install software without typing it again.'}
          {done.first_contact && ' This server will recognize this Pi from now on, and refuse anything pretending to be it.'}
        </Note>
      )}
    </Step>
  );
}
