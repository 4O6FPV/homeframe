/**
 * Settings → **On its own**: what Homeframe does with no automation to write
 * (backend moments/, docs/MOMENTS.md). The doorbell (which doorbells, their
 * camera, the phones), Dinner's ready (its words), a guest's arrival (the
 * evening lights, the Wi-Fi card and its details, kept in the secret store)
 * and the morning (waking, the kitchen's briefs, the lights on the way and
 * when they go back off).
 *
 * Where Homeframe found the house's own automation doing the same and stepped
 * aside (the doorbell, a room's morning lights), it says so here, why, and
 * offers to take it back.
 */

import { ArrowDown, ArrowUp, Trash2 } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';

import { api } from '../api';
import type { ApiError, MomentSettings, MomentsOverview, WifiSecurity } from '../api';
import { t } from '../../src/core/i18n.js';
import { useAction } from './action';
import { Section } from './Shell';
import { Button, Check, Field, FieldGroup, Input, Note, Select, Status } from './ui/ad';

/** As the server keeps them (backend moments/settings.py). */
const REPLIES_MAX = 6;
const REPLY_LENGTH = 80;

export function Moments() {
  const [overview, setOverview] = useState<MomentsOverview | null>(null);
  const [form, setForm] = useState<MomentSettings | null>(null);
  const [error, setError] = useState<string | null>(null);
  const save = useAction();
  const back = useAction();
  const trial = useAction();
  // "Try the speaker" (#261): which doorbell's was tried last, for where the answer shows.
  const speakerTrial = useAction();
  const [spokenAt, setSpokenAt] = useState('');
  const [trialScreen, setTrialScreen] = useState('');
  const [trialSilent, setTrialSilent] = useState(false);
  const [trialTvs, setTrialTvs] = useState(false);
  const [quietLeft, setQuietLeft] = useState(false);

  const took = useCallback((body: MomentsOverview) => {
    setOverview(body);
    setForm(body.settings);
  }, []);

  useEffect(() => {
    Promise.resolve().then(() => api.moments()).then((body) => {
      took(body);
      setError(null);
    }).catch((cause: ApiError) => setError(cause.message));
  }, [took]);

  if (error) {
    return <Section id="moments" title={t('admin.moments.title')}><Status status={{ tone: 'error', message: error }} /></Section>;
  }
  if (!overview || !form) return null;

  const set = <K extends keyof MomentSettings>(key: K, value: MomentSettings[K]) => setForm({ ...form, [key]: value });
  const submit = () => {
    void save.run(t('admin.moments.saving'), async () => {
      took(await api.saveMoments(form));
      return t('admin.moments.saved');
    });
  };
  const takeDoorbell = () => {
    void back.run(t('admin.moments.saving'), async () => {
      took(await api.takeDoorbellBack());
      return t('admin.moments.doorbell.takenBack');
    });
  };
  const whyKey = { quiet: 'whyQuiet', busy: 'whyBusy', no_page: 'whyNoPage', access: 'whyAccess' } as const;
  const tryIt = (anyway = false) => {
    void trial.run(t('admin.moments.doorbell.trying'), async () => {
      const result = await api.testDoorbell({
        silent: trialSilent, tvs: trialTvs, ...(trialScreen ? { screen: trialScreen } : {}), ...(anyway ? { anyway } : {}),
      });
      const skipped = result.skipped ?? [];
      setQuietLeft(!result.rang && skipped.some((one) => one.why === 'quiet'));
      if (result.rang) return t('admin.moments.doorbell.tried', { count: result.rang });
      return skipped.length
        ? t('admin.moments.doorbell.triedNone', {
          reasons: skipped.map((one) => t(`admin.moments.doorbell.${whyKey[one.why]}`, { screen: one.name })).join(', '),
        })
        : t('admin.moments.doorbell.triedNobody');
    });
  };
  const takeLights = (room: string) => {
    void back.run(t('admin.moments.saving'), async () => {
      took(await api.takeLightsBack(room));
      return t('admin.moments.lights.takenBack');
    });
  };

  // Every doorbell found, and any the admin named that is not among them.
  const bells = overview.doorbells;
  const only = new Set(form.doorbell_entities);
  const toggleBell = (entity: string, on: boolean) => {
    const all = bells.map((b) => b.entity_id);
    // Nothing named means every one; naming one narrows to those ticked.
    const current = only.size ? [...only] : all;
    const next = on ? [...new Set([...current, entity])] : current.filter((e) => e !== entity);
    set('doorbell_entities', next.length === all.length && all.every((e) => next.includes(e)) ? [] : next);
  };

  // Quick replies at the door (#211). A saved record from before them has neither key.
  const speakers = form.doorbell_speakers ?? {};
  // Which text-to-speech speaks to a media player there (#261); none chosen: the first.
  const voices = form.doorbell_tts ?? {};
  const ttsEntities = overview.tts_entities ?? [];
  const replies = form.doorbell_replies ?? [];
  const setReply = (index: number, words: string) => set('doorbell_replies', replies.map((one, i) => (i === index ? words : one)));
  const moveReply = (index: number, to: number) => {
    const next = [...replies];
    const [moved] = next.splice(index, 1);
    if (moved === undefined) return;
    next.splice(to, 0, moved);
    set('doorbell_replies', next);
  };

  return (
    <>
      <Section id="moments" title={t('admin.moments.title')} hint={t('admin.moments.hint')}>
        <FieldGroup legend={t('admin.moments.doorbell.title')}>
        <Check label={t('admin.moments.doorbell.on')} checked={form.doorbell}
          onChange={(event) => set('doorbell', event.target.checked)} />
        {overview.doorbell_left_to_house ? (
          <Note tone="accent">
            <p>{t('admin.moments.doorbell.left')}</p>
            <Button onClick={takeDoorbell} disabled={back.busy}>{t('admin.moments.takeBack')}</Button>
          </Note>
        ) : null}
        {bells.length ? bells.map((bell) => (
          <div key={bell.entity_id} className="hda-moments__bell">
            <Check label={`${bell.name} · ${bell.says}`} checked={!only.size || only.has(bell.entity_id)}
              onChange={(event) => toggleBell(bell.entity_id, event.target.checked)} />
            <Field label={t('admin.moments.doorbell.camera')} htmlFor={`moments-camera-${bell.entity_id}`}>
              <Select id={`moments-camera-${bell.entity_id}`}
                value={form.doorbell_cameras[bell.entity_id] ?? '@found'}
                onChange={(event) => {
                  const cameras = { ...form.doorbell_cameras };
                  if (event.target.value === '@found') delete cameras[bell.entity_id];
                  else cameras[bell.entity_id] = event.target.value;
                  set('doorbell_cameras', cameras);
                }}>
                <option value="@found">{bell.camera
                  ? t('admin.moments.doorbell.found', { camera: bell.camera })
                  : t('admin.moments.doorbell.foundNone')}</option>
                {overview.cameras.map((camera) => <option key={camera} value={camera}>{camera}</option>)}
                <option value="">{t('admin.moments.doorbell.noCamera')}</option>
              </Select>
            </Field>
            <Field label={t('admin.moments.doorbell.speaker')} htmlFor={`moments-speaker-${bell.entity_id}`}
              hint={speakers[bell.entity_id]?.startsWith('media_player.') && overview.tts === false
                ? t('admin.moments.doorbell.speakerNoTts') : t('admin.moments.doorbell.speakerHint')}>
              <Select id={`moments-speaker-${bell.entity_id}`}
                value={speakers[bell.entity_id] ?? ''}
                onChange={(event) => {
                  const next = { ...speakers };
                  if (event.target.value) next[bell.entity_id] = event.target.value;
                  else delete next[bell.entity_id];
                  set('doorbell_speakers', next);
                }}>
                <option value="">{t('admin.moments.doorbell.speakerNone')}</option>
                {(overview.speakers ?? []).map((speaker) => (
                  <option key={speaker.entity_id} value={speaker.entity_id}>{speaker.name}</option>
                ))}
                {speakers[bell.entity_id] && !(overview.speakers ?? []).some((s) => s.entity_id === speakers[bell.entity_id])
                  ? <option value={speakers[bell.entity_id]}>{speakers[bell.entity_id]}</option> : null}
              </Select>
            </Field>
            {speakers[bell.entity_id]?.startsWith('media_player.') && ttsEntities.length ? (
              <Field label={t('admin.moments.doorbell.voice')} htmlFor={`moments-voice-${bell.entity_id}`}
                hint={t('admin.moments.doorbell.voiceHint')}>
                <Select id={`moments-voice-${bell.entity_id}`}
                  value={voices[bell.entity_id] ?? ''}
                  onChange={(event) => {
                    const next = { ...voices };
                    if (event.target.value) next[bell.entity_id] = event.target.value;
                    else delete next[bell.entity_id];
                    set('doorbell_tts', next);
                  }}>
                  <option value="">{t('admin.moments.doorbell.voiceFirst', { name: ttsEntities[0]?.name ?? '' })}</option>
                  {ttsEntities.map((voice) => (
                    <option key={voice.entity_id} value={voice.entity_id}>{voice.name}</option>
                  ))}
                  {voices[bell.entity_id] && !ttsEntities.some((v) => v.entity_id === voices[bell.entity_id])
                    ? <option value={voices[bell.entity_id]}>{voices[bell.entity_id]}</option> : null}
                </Select>
              </Field>
            ) : null}
            {speakers[bell.entity_id] ? (
              <div className="hda-row flex-wrap gap-sm">
                <Button disabled={speakerTrial.busy}
                  aria-label={t('admin.moments.doorbell.speakerTryFor', { name: bell.name })}
                  onClick={() => {
                    setSpokenAt(bell.entity_id);
                    void speakerTrial.run(t('admin.moments.doorbell.speakerTrying'), async () => {
                      const speaker = speakers[bell.entity_id] ?? '';
                      const voice = voices[bell.entity_id];
                      const result = await api.testDoorbellSpeaker({
                        speaker,
                        ...(voice && speaker.startsWith('media_player.') ? { tts: voice } : {}),
                        words: t('admin.moments.doorbell.speakerTestLine'),
                      });
                      if (!result.ok) {
                        throw new Error(result.code === 'no_tts'
                          ? t('admin.moments.doorbell.speakerNoTts')
                          : t('admin.moments.doorbell.speakerTryFailed'));
                      }
                      return t('admin.moments.doorbell.speakerTried', { words: result.said });
                    });
                  }}>
                  {t('admin.moments.doorbell.speakerTry')}
                </Button>
                {spokenAt === bell.entity_id ? <Status status={speakerTrial.status} /> : null}
              </div>
            ) : null}
          </div>
        )) : <p>{t('admin.moments.doorbell.none')}</p>}
        {Object.keys(speakers).length ? (
          <FieldGroup legend={t('admin.moments.doorbell.replies')} hint={t('admin.moments.doorbell.repliesHint')}>
            {replies.map((words, index) => (
              // By position: the words are what is being typed.
              // eslint-disable-next-line react/no-array-index-key
              <div key={index} className="hda-row">
                <Input value={words} maxLength={REPLY_LENGTH}
                  aria-label={t('admin.moments.doorbell.reply', { number: index + 1 })}
                  onChange={(event) => setReply(index, event.target.value)} />
                <Button size="tiny" variant="quiet" icon disabled={index === 0}
                  aria-label={t('admin.moments.doorbell.replyUp', { number: index + 1 })}
                  onClick={() => moveReply(index, index - 1)}>
                  <ArrowUp aria-hidden="true" size={16} />
                </Button>
                <Button size="tiny" variant="quiet" icon disabled={index === replies.length - 1}
                  aria-label={t('admin.moments.doorbell.replyDown', { number: index + 1 })}
                  onClick={() => moveReply(index, index + 1)}>
                  <ArrowDown aria-hidden="true" size={16} />
                </Button>
                <Button size="tiny" variant="quiet" icon
                  aria-label={t('admin.moments.doorbell.replyRemove', { number: index + 1 })}
                  onClick={() => set('doorbell_replies', replies.filter((_, i) => i !== index))}>
                  <Trash2 aria-hidden="true" size={16} />
                </Button>
              </div>
            ))}
            {replies.length < REPLIES_MAX ? (
              <div className="hda-row">
                <Button onClick={() => set('doorbell_replies', [...replies, ''])}>{t('admin.moments.doorbell.replyAdd')}</Button>
              </div>
            ) : null}
          </FieldGroup>
        ) : null}
        <Check label={t('admin.moments.doorbell.phones')} checked={form.doorbell_phones}
          onChange={(event) => set('doorbell_phones', event.target.checked)} />
        <Field label={t('admin.moments.doorbell.tryTitle')} htmlFor="moments-try-screen" hint={t('admin.moments.doorbell.tryHint')}>
          <Select id="moments-try-screen" value={trialScreen} onChange={(event) => setTrialScreen(event.target.value)}>
            <option value="">{t('admin.moments.doorbell.tryAll')}</option>
            {overview.screens.map((screen) => <option key={screen.id} value={screen.id}>{screen.name}</option>)}
          </Select>
        </Field>
        <Check label={t('admin.moments.doorbell.trySilent')} checked={trialSilent}
          onChange={(event) => setTrialSilent(event.target.checked)} />
        <Check label={t('admin.moments.doorbell.tryTvs')} checked={trialTvs}
          onChange={(event) => setTrialTvs(event.target.checked)} />
        <div className="hda-row">
          <Button onClick={() => tryIt()} disabled={trial.busy}>{t('admin.moments.doorbell.try')}</Button>
          {quietLeft ? <Button onClick={() => tryIt(true)} disabled={trial.busy}>{t('admin.moments.doorbell.anyway')}</Button> : null}
          {trial.status ? <Status status={trial.status} className="hda-grow" /> : null}
        </div>

        </FieldGroup>
        <FieldGroup legend={t('admin.moments.dinner.title')}>
        <Check label={t('admin.moments.dinner.on')} checked={form.dinner}
          onChange={(event) => set('dinner', event.target.checked)} />
        <Field label={t('admin.moments.dinner.text')} htmlFor="moments-dinner-text">
          <Input id="moments-dinner-text" maxLength={120} value={form.dinner_text}
            onChange={(event) => set('dinner_text', event.target.value)} />
        </Field>

        </FieldGroup>
        <FieldGroup legend={t('admin.moments.guest.title')}>
        <Check label={t('admin.moments.guest.lights')} checked={form.guest_lights}
          onChange={(event) => set('guest_lights', event.target.checked)} />
        <Check label={t('admin.moments.guest.wifi')} checked={form.guest_wifi}
          onChange={(event) => set('guest_wifi', event.target.checked)} />

        </FieldGroup>
        <FieldGroup legend={t('admin.moments.morning.title')}>
        <Check label={t('admin.moments.morning.wake')} checked={form.morning_wake}
          onChange={(event) => set('morning_wake', event.target.checked)} />
        <Check label={t('admin.moments.morning.wakeNext')} checked={form.morning_wake_next} disabled={!form.morning_wake}
          onChange={(event) => set('morning_wake_next', event.target.checked)} />
        {form.morning_wake ? (
          <Field label={t('admin.moments.morning.tripMinutes')} htmlFor="moments-trip-minutes" hint={t('admin.moments.morning.tripMinutesHint')}>
            <Input id="moments-trip-minutes" type="number" min={1} max={60} value={form.morning_trip_minutes}
              onChange={(event) => set('morning_trip_minutes', Math.min(60, Math.max(1, Math.round(Number(event.target.value)) || 1)))} />
          </Field>
        ) : null}
        <Check label={t('admin.moments.morning.kitchen')} checked={form.morning_kitchen}
          onChange={(event) => set('morning_kitchen', event.target.checked)} />
        <Field label={t('admin.moments.morning.kitchenRoom')} htmlFor="moments-kitchen">
          <Select id="moments-kitchen" value={form.kitchen_room} onChange={(event) => set('kitchen_room', event.target.value)}>
            <option value="">{overview.kitchen && !form.kitchen_room
              ? t('admin.moments.morning.kitchenFound', { room: overview.rooms.find((r) => r.id === overview.kitchen)?.name ?? overview.kitchen })
              : t('admin.moments.morning.kitchenAuto')}</option>
            {overview.rooms.map((room) => <option key={room.id} value={room.id}>{room.name}</option>)}
          </Select>
        </Field>
        <Check label={t('admin.moments.morning.lights')} checked={form.morning_lights}
          onChange={(event) => set('morning_lights', event.target.checked)} />
        {form.morning_lights ? (
          <>
            <Field label={t('admin.moments.morning.lightsOff')} htmlFor="moments-lights-off" hint={t('admin.moments.morning.lightsOffHint')}>
              <Select id="moments-lights-off" value={form.morning_lights_off}
                onChange={(event) => set('morning_lights_off', event.target.value as MomentSettings['morning_lights_off'])}>
                <option value="end">{t('admin.moments.morning.lightsOffEnd')}</option>
                <option value="left">{t('admin.moments.morning.lightsOffLeft')}</option>
                <option value="never">{t('admin.moments.morning.lightsOffNever')}</option>
              </Select>
            </Field>
            {form.morning_lights_off !== 'never' ? (
              <>
                <Field label={t('admin.moments.morning.lightsOffMinutes')} htmlFor="moments-lights-off-minutes">
                  <Input id="moments-lights-off-minutes" type="number" min={1} max={120} value={form.morning_lights_off_minutes}
                    onChange={(event) => set('morning_lights_off_minutes', Math.min(120, Math.max(1, Math.round(Number(event.target.value)) || 1)))} />
                </Field>
                <Check label={t('admin.moments.morning.lightsOffNoSensor')} checked={form.morning_lights_off_no_sensor}
                  onChange={(event) => set('morning_lights_off_no_sensor', event.target.checked)} />
              </>
            ) : null}
          </>
        ) : null}
        {overview.lights_tending.length ? (
          <ul className="hda-list" aria-label={t('admin.moments.tending.title')}>
            {overview.lights_tending.map((room) => (
              <li key={room.room}>
                {tendingLine(room)}
              </li>
            ))}
          </ul>
        ) : null}
        {overview.lights_left_to_house.map((room) => (
          <Note key={room.room} tone="accent">
            <p>{t('admin.moments.lights.left', { room: room.name })}</p>
            <Button onClick={() => takeLights(room.room)} disabled={back.busy}>{t('admin.moments.takeBack')}</Button>
          </Note>
        ))}
        </FieldGroup>
        {back.status ? <Status status={back.status} /> : null}

        <div className="hda-row">
          <Button variant="primary" onClick={submit} disabled={save.busy}>{t('admin.moments.save')}</Button>
          {save.status ? <Status status={save.status} className="hda-grow" /> : null}
        </div>
      </Section>
      <GuestWifi overview={overview} onSaved={took} />
    </>
  );
}

/** One room the morning lit: when it goes out, or what it waits for. */
function tendingLine(room: MomentsOverview['lights_tending'][number]): string {
  const room_ = { room: room.name };
  switch (room.why) {
    case 'empty': return t('admin.moments.tending.empty', { ...room_, time: new Date((room.at ?? 0) * 1000).toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' }) });
    case 'occupied': return t('admin.moments.tending.occupied', room_);
    case 'no_sensor': return t('admin.moments.tending.no_sensor', room_);
    case 'changed': return t('admin.moments.tending.changed', room_);
    case 'never': return t('admin.moments.tending.never', room_);
    default: return t('admin.moments.tending.settling', room_);
  }
}

/** The guests' Wi-Fi: its name and password go to the secret store; the
 *  password is never sent back, so the field is empty and says so. */
function GuestWifi({ overview, onSaved }: { overview: MomentsOverview; onSaved: (body: MomentsOverview) => void }) {
  const [ssid, setSsid] = useState(overview.wifi?.ssid ?? '');
  const [password, setPassword] = useState('');
  const [security, setSecurity] = useState<WifiSecurity>(overview.wifi?.security ?? 'WPA');
  const { status, run, busy } = useAction();
  const saveIt = (forget = false) => {
    void run(t('admin.moments.saving'), async () => {
      const body = forget
        ? { ssid: '', security }
        : { ssid: ssid.trim(), security, ...(password || security === 'nopass' ? { password: security === 'nopass' ? '' : password } : {}) };
      const saved = await api.saveWifi(body);
      setPassword('');
      if (forget) setSsid('');
      onSaved(saved);
      return forget ? t('admin.moments.wifi.forgotten') : t('admin.moments.wifi.saved');
    });
  };
  return (
    <Section id="guest-wifi" title={t('admin.moments.wifi.title')} hint={t('admin.moments.wifi.hint')}>
      <Field label={t('admin.moments.wifi.ssid')} htmlFor="guest-wifi-ssid">
        <Input id="guest-wifi-ssid" maxLength={32} value={ssid} onChange={(event) => setSsid(event.target.value)} />
      </Field>
      <Field label={t('admin.moments.wifi.security')} htmlFor="guest-wifi-security">
        <Select id="guest-wifi-security" value={security} onChange={(event) => setSecurity(event.target.value as WifiSecurity)}>
          <option value="WPA">{t('admin.moments.wifi.wpa')}</option>
          <option value="WEP">{t('admin.moments.wifi.wep')}</option>
          <option value="nopass">{t('admin.moments.wifi.open')}</option>
        </Select>
      </Field>
      {security !== 'nopass' ? (
        <Field label={t('admin.moments.wifi.password')} htmlFor="guest-wifi-password"
          hint={overview.wifi?.has_password ? t('admin.moments.wifi.passwordKept') : undefined}>
          <Input id="guest-wifi-password" type="password" autoComplete="new-password" maxLength={63}
            value={password} onChange={(event) => setPassword(event.target.value)} />
        </Field>
      ) : null}
      <div className="hda-row">
        <Button variant="primary" onClick={() => saveIt(false)} disabled={busy || !ssid.trim()}>{t('admin.moments.wifi.save')}</Button>
        {overview.wifi ? <Button onClick={() => saveIt(true)} disabled={busy}>{t('admin.moments.wifi.forget')}</Button> : null}
        {status ? <Status status={status} className="hda-grow" /> : null}
      </div>
    </Section>
  );
}
