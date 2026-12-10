/**
 * A wall screen's microphone, speaker and camera, on its Device tab (#232):
 * what the screen has, which it uses (automatic unless chosen), how loud, the
 * three tests with their results and the camera's one still, the screen as
 * a voice assistant satellite, and the screen in intercom calls (#242): off
 * as it comes, and its camera in them a second switch, off as well.
 *
 * Loaded on demand (ScreenPage's Device tab asks for it), so none of this is
 * in the admin's first download. Only a Pi or PC screen with Homeframe's own
 * agent has it; a tablet's are on its Audio page and its console.
 *
 * Privacy, said on the page itself: nothing opens the microphone or camera
 * but a test started here or a feature that is switched on; a microphone test
 * returns levels, never sound; every test is written to Activity.
 */

import { useCallback, useEffect, useRef, useState } from 'react';

import type { PanelInfo } from '../../api';
import {
  screenAvApi, type AvDevice, type AvSettings, type AvSetup, type AvTest, type AvTestKind, type AvView,
  type WallVoice,
} from '../../api/screenAv';
import { isolate } from '../../../src/core/format.js';
import { t } from '../../../src/core/i18n.js';
import { whenWords } from '../../lib/deviceHealth';
import { useAction } from '../action';
import { HelpLink } from '../help/HelpSheet';
import { Button, Input, Select, Status, StatusWord, Switch } from '../ui/ad';

/** How often a running test is asked after, and for how long at most. */
export const POLL_MS = 700;
/** The server ends a test that got no answer; this only bounds the asking
 * (a microphone the screen restarts first takes about half a minute). */
const POLL_TRIES = 160;
/** How often the page asks how a sound setup that is running is going. */
export const SETUP_POLL_MS = 4000;
const VOLUMES = [20, 40, 60, 80, 100];
/** The speaker's volume while none is chosen (agent av.py DEFAULT_SPEAKER_VOLUME). */
const STANDARD_VOLUME = 80;
/** The models the satellite carries; their names are in the catalog. */
/** How readily the wake word wakes the screen (agent voice.py SENSITIVITY); '' is the wake word's own. */
const SENSITIVITIES = ['less', '', 'more', 'most'];
const WAKE_WORDS = ['okay_nabu', 'hey_jarvis', 'hey_mycroft', 'alexa'];
const ESPHOME_NAME = /^[a-z0-9][a-z0-9-]{0,30}$/;
const KNOWN_WHY = ['unsupported', 'bad_settings', 'download_failed', 'install_failed'];
/** Why a sound setup did not finish (hadash-helper `sound`, agent av.py). */
const SETUP_WHY = [
  'no_bundle', 'no_agent_user', 'not_64_bit', 'download_failed', 'wrong_download', 'packages_failed',
  'install_failed', 'no_helper',
];

/** Why sound setup failed, in words; a reason this page does not know is quoted. */
function setupWhy(why: string | null | undefined): string {
  return SETUP_WHY.includes(why ?? '')
    ? t(`admin.sound.setup.why.${why}`) : t('admin.sound.setup.why.other', { why: why ?? '?' });
}

/** How the screen's sound setup stands, in a sentence. */
export function setupLine(setup: AvSetup): string {
  const when = whenWords(setup.at) ?? '';
  if (setup.state === 'failed') return t('admin.sound.setup.state.failed', { when, why: setupWhy(setup.reason) });
  return t(`admin.sound.setup.state.${setup.state}`, { when });
}

type Kind = AvTestKind;
const SETTING: Record<Kind, 'microphone' | 'speaker' | 'camera'> = {
  microphone: 'microphone', speaker: 'speaker', camera: 'camera',
};

function label(device: AvDevice): string {
  return `${device.name} (${t(`admin.sound.bus.${device.bus}`)})`;
}

/** A test's result in a sentence (the agent's code, worded here). */
export function resultLine(test: AvTest): string {
  const code = test.result ?? 'failed';
  const device = test.device ? isolate(test.device) : '';
  if (code === 'no_answer' && test.test !== 'camera') return t('admin.sound.result.no_answer.audio');
  if (code === 'failed' && !device) return t('admin.sound.result.failed.none');
  // Played as a voice reply is: at the assistant's own volume, then the speaker's.
  if (code === 'played' && test.voice_volume === 0) return t('admin.sound.result.played.silent', { device });
  if (code === 'played' && test.voice_volume != null && test.voice_volume < 100) {
    return t('admin.sound.result.played.voice', { device, level: test.voice_volume });
  }
  return t(`admin.sound.result.${code}`, { device });
}

export default function ScreenSound({ panel }: { panel: PanelInfo }) {
  const [view, setView] = useState<AvView | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [tests, setTests] = useState<Partial<Record<Kind, AvTest>>>({});
  const { status, run, busy } = useAction();
  const alive = useRef(true);

  const load = useCallback(async () => {
    try {
      const next = await screenAvApi.get(panel.id);
      if (!alive.current) return;
      setView(next);
      setFailed(null);
    } catch (cause) {
      if (alive.current) setFailed((cause as Error).message);
    }
  }, [panel.id]);
  useEffect(() => {
    alive.current = true;
    void load();
    return () => { alive.current = false; };
  }, [load]);
  // While the screen is setting up sound, ask how it is going: the result
  // (and then the device list) appears without a reload.
  const settingUp = view?.setup?.state === 'asked' || view?.setup?.state === 'running';
  useEffect(() => {
    if (!settingUp) return undefined;
    const timer = setInterval(() => { void load(); }, SETUP_POLL_MS);
    return () => clearInterval(timer);
  }, [settingUp, load]);

  if (failed) return <Section><Status status={{ tone: 'error', message: failed }} /></Section>;
  if (!view) return <Section><p className="hda-dim m-0">{t('admin.sound.loading')}</p></Section>;

  const devices = view.devices;
  const audio = devices?.audio;
  const lists: Record<Kind, AvDevice[]> = {
    microphone: audio?.inputs ?? [], speaker: audio?.outputs ?? [], camera: devices?.cameras ?? [],
  };

  const save = (patch: Partial<AvSettings>) => {
    void run(t('admin.sound.saving'), async () => {
      setView(await screenAvApi.save(panel.id, patch));
      return t('admin.sound.saved');
    });
  };

  const test = async (kind: Kind) => {
    // No volume chosen: the screen plays at its standard one.
    const volume = kind === 'speaker' ? view.settings.speaker_volume ?? undefined : undefined;
    try {
      let now: AvTest | null = await screenAvApi.startTest(panel.id, { test: kind, volume });
      setTests((all) => ({ ...all, [kind]: now ?? undefined }));
      for (let i = 0; i < POLL_TRIES && alive.current && now?.state === 'running'; i += 1) {
        await new Promise((resolve) => { setTimeout(resolve, POLL_MS); });
        now = (await screenAvApi.test(panel.id)).test;
        if (!now || now.test !== kind) return;
        const latest = now;
        if (alive.current) setTests((all) => ({ ...all, [kind]: latest }));
      }
    } catch (cause) {
      const said: AvTest = { id: '', test: kind, state: 'done', ok: false, result: 'error', device: (cause as Error).message };
      if (alive.current) setTests((all) => ({ ...all, [kind]: said }));
    }
  };
  const running = Object.values(tests).some((one) => one?.state === 'running');

  const setup = () => {
    void run(t('admin.sound.setup.busy'), async () => {
      const { delivered } = await screenAvApi.setup(panel.id);
      void load();
      return t(delivered ? 'admin.sound.setup.done' : 'admin.sound.setup.undelivered');
    });
  };

  const row = (kind: Kind) => {
    const list = lists[kind];
    const chosen = view.settings[SETTING[kind]];
    const pickedId = devices?.picked[kind] ?? null;
    const picked = list.find((device) => device.id === pickedId);
    const auto = devices?.picked[`${kind}_auto`] ?? true;
    const last = tests[kind];
    const voiceLevel = view.voice.status?.service === 'running' ? view.voice.status.volume : null;
    return (
      <div className="hda-frow" key={kind} data-sound-row={kind}>
        <label className="hda-frow__label" htmlFor={`sound-${kind}`}>{t(`admin.sound.${kind}`)}</label>
        <div className="hda-frow__control grid gap-2xs">
          <Select
            id={`sound-${kind}`}
            value={chosen ?? ''}
            disabled={busy}
            onChange={(event) => save({ [SETTING[kind]]: event.target.value || null })}
          >
            <option value="">{picked && auto ? t('admin.sound.auto.picked', { name: picked.name }) : t('admin.sound.auto')}</option>
            {list.map((device) => <option key={device.id} value={device.id}>{label(device)}</option>)}
            {chosen && !list.some((device) => device.id === chosen)
              ? <option value={chosen}>{t('admin.sound.missing', { name: chosen })}</option> : null}
          </Select>
          <p className="hda-frow__from m-0" dir="auto">
            {picked
              ? t(auto ? 'admin.sound.using.auto' : 'admin.sound.using', { name: isolate(picked.name) })
              : t(`admin.sound.none.${kind}`)}
          </p>
          {kind === 'camera' ? null : (
            <label className="hda-row gap-xs text-sm">
              <span>{t('admin.sound.volume')}</span>
              <Select
                aria-label={t(`admin.sound.volume.${kind}`)}
                value={String(view.settings[`${kind}_volume`] ?? '')}
                disabled={busy}
                onChange={(event) => save({ [`${kind}_volume`]: event.target.value ? Number(event.target.value) : null })}
              >
                <option value="">
                  {kind === 'speaker' ? t('admin.sound.volume.standard', { level: STANDARD_VOLUME }) : t('admin.sound.volume.keep')}
                </option>
                {[...new Set([...VOLUMES, view.settings[`${kind}_volume`] ?? 60])].sort((a, b) => a - b)
                  .map((level) => <option key={level} value={level}>{level}%</option>)}
              </Select>
            </label>
          )}
          {kind === 'speaker' && voiceLevel != null && voiceLevel < 100 ? (
            <p className="hda-frow__from m-0" data-sound-voice-level={voiceLevel}>
              {t('admin.sound.voice.level', { level: voiceLevel })}
            </p>
          ) : null}
          {kind === 'microphone' && view.voice.enabled ? (
            <>
              <label className="hda-row gap-xs text-sm">
                <span>{t('admin.sound.sensitivity')}</span>
                <Select
                  aria-label={t('admin.sound.sensitivity')}
                  value={view.settings.wake_sensitivity ?? ''}
                  disabled={busy}
                  onChange={(event) => save({ wake_sensitivity: (event.target.value || null) as AvSettings['wake_sensitivity'] })}
                >
                  {SENSITIVITIES.map((level) => (
                    <option key={level} value={level}>{t(`admin.sound.sensitivity.${level || 'standard'}`)}</option>
                  ))}
                </Select>
              </label>
              <p className="hda-frow__from m-0">{t('admin.sound.sensitivity.hint')}</p>
            </>
          ) : null}
          <div className="hda-row flex-wrap gap-sm">
            <Button
              disabled={!view.connected || running}
              state={last?.state === 'running' ? 'loading' : 'idle'}
              onClick={() => void test(kind)}
            >
              {t(`admin.sound.test.${kind}`)}
            </Button>
          </div>
          <TestResult panelId={panel.id} test={last} />
        </div>
      </div>
    );
  };

  return (
    <Section>
      <p className="hda-dim m-0 max-w-(--measure) text-sm">{t('admin.sound.privacy')}</p>
      {!view.connected ? <p className="m-0"><StatusWord tone="warn">{t('admin.sound.offline')}</StatusWord></p> : null}
      {!devices ? <p className="hda-dim m-0" data-sound-unknown="">{t('admin.sound.unknown')}</p> : null}
      {audio && !audio.ok ? (
        <div className="grid gap-2xs" data-sound-setup="">
          <p className="m-0 max-w-(--measure)">
            {t('admin.sound.noService')}{' '}
            {audio.hardware?.length
              ? t('admin.sound.noService.hardware', {
                list: audio.hardware.map((card) => `${isolate(card.name)} (${t(`admin.sound.bus.${card.bus}`)})`).join(', '),
              })
              : ''}
          </p>
          <div className="hda-row">
            <Button disabled={busy || !view.connected || settingUp} onClick={setup}>{t('admin.sound.setup')}</Button>
          </div>
        </div>
      ) : null}
      {view.setup ? (
        <p className="m-0 max-w-(--measure)" role="status" data-sound-setup-state={view.setup.state}>
          <StatusWord tone={view.setup.state === 'failed' ? 'alert' : view.setup.state === 'done' ? 'ok' : 'warn'}>
            {setupLine(view.setup)}
          </StatusWord>
        </p>
      ) : null}
      {devices ? (['microphone', 'speaker', 'camera'] as Kind[])
        .filter((kind) => kind === 'camera' || audio?.ok).map(row) : null}
      <Status status={status} />
      {devices ? <Voice panel={panel} voice={view.voice} muted={view.settings.voice_muted} onChanged={() => void load()} /> : null}
      {devices ? (
        <Intercom
          panelId={panel.id}
          settings={view.settings}
          microphone={Boolean(audio?.ok && lists.microphone.length)}
          camera={lists.camera.length > 0}
          onSaved={setView}
        />
      ) : null}
      <p className="m-0 text-sm"><HelpLink article="wall-screen-sound">{t('admin.sound.help')}</HelpLink></p>
    </Section>
  );
}

/**
 * The screen in intercom calls (#242, backend intercom/calls.py): two
 * switches, both off as they come. The second (its camera in calls) means
 * nothing without the first, and each needs its device.
 */
function Intercom({ panelId, settings, microphone, camera, onSaved }: {
  panelId: string; settings: AvSettings; microphone: boolean; camera: boolean; onSaved: (view: AvView) => void;
}) {
  const { status, run, busy } = useAction();
  const save = (patch: Partial<AvSettings>) => {
    void run(t('admin.sound.saving'), async () => {
      onSaved(await screenAvApi.save(panelId, patch));
      return patch.intercom ? t('admin.sound.intercom.saved.on') : t('admin.sound.saved');
    });
  };
  const on = Boolean(settings.intercom);
  return (
    <div className="hda-stack" data-sound-intercom="">
      <h3 className="hda-h3">{t('admin.sound.intercom.title')}</h3>
      <p className="hda-dim m-0 max-w-(--measure) text-sm">{t('admin.sound.intercom.intro')}</p>
      <Switch
        checked={on}
        disabled={busy || (!microphone && !on)}
        label={t('admin.sound.intercom.on')}
        onChange={(next) => save({ intercom: next })}
      />
      {!microphone ? <p className="m-0 text-sm">{t('admin.sound.intercom.noMicrophone')}</p> : null}
      <Switch
        checked={Boolean(settings.intercom_camera)}
        disabled={busy || !on || (!camera && !settings.intercom_camera)}
        label={t('admin.sound.intercom.camera')}
        onChange={(next) => save({ intercom_camera: next })}
      />
      <p className="hda-dim m-0 max-w-(--measure) text-sm">
        {t(camera ? 'admin.sound.intercom.camera.hint' : 'admin.sound.intercom.noCamera')}
      </p>
      <Status status={status} />
    </div>
  );
}

function Section({ children }: { children: React.ReactNode }) {
  return (
    <section className="hda-stack" data-sound="" aria-labelledby="sound-title">
      <h3 className="hda-h3" id="sound-title">{t('admin.sound.title')}</h3>
      {children}
    </section>
  );
}

function TestResult({ panelId, test }: { panelId: string; test?: AvTest }) {
  if (!test) return null;
  if (test.state === 'running') {
    return (
      <p className="hda-dim m-0" role="status" data-sound-running={test.stage ?? 'test'}>
        {test.stage === 'fixing' ? t('admin.sound.test.fixing') : t(`admin.sound.test.running.${test.test}`)}
      </p>
    );
  }
  // A request the server refused carries its own words.
  const line = test.result === 'error' ? test.device ?? '' : resultLine(test);
  const quiet = test.result === 'low' || test.result === 'silent' || test.voice_volume === 0;
  const tone = !test.ok ? 'alert' : quiet ? 'warn' : 'ok';
  return (
    <div className="grid gap-2xs" role="status" data-sound-result={test.result}>
      <p className="m-0"><StatusWord tone={tone}>{line}</StatusWord></p>
      {test.test === 'microphone' && test.series?.length ? (
        <div
          className="flex h-8 items-end gap-px"
          role="img"
          aria-label={t('admin.sound.levels', { peak: test.peak_db ?? '?' })}
        >
          {test.series.map((level, index) => (
            // eslint-disable-next-line react/no-array-index-key -- a fixed series, never reordered
            <span key={index} className="w-1 bg-current opacity-60" style={{ height: `${Math.max(4, level)}%` }} />
          ))}
        </div>
      ) : null}
      {test.test === 'camera' && test.ok && test.still ? (
        <img
          className="max-w-full rounded-sm"
          style={{ maxHeight: '18rem' }}
          src={screenAvApi.stillUrl(panelId, test.id)}
          alt={t('admin.sound.still.alt')}
        />
      ) : null}
    </div>
  );
}

function voiceStatus(voice: WallVoice): string {
  const status = voice.status;
  if (!status) return t('admin.sound.voice.status.off');
  if (status.service === 'running' && status.connected) return t('admin.sound.voice.status.running.connected');
  if (status.service === 'error') {
    const why = status.why ?? '';
    return t('admin.sound.voice.status.error', {
      // The satellite is installed by the sound setup: its reasons are that job's.
      why: KNOWN_WHY.includes(why) ? t(`admin.sound.voice.why.${why}`) : setupWhy(why),
    });
  }
  return t(`admin.sound.voice.status.${status.service}`);
}

function Voice({ panel, voice, muted, onChanged }: {
  panel: PanelInfo; voice: WallVoice; muted: boolean; onChanged: () => void;
}) {
  const { status, run, busy } = useAction();
  const [word, setWord] = useState(voice.wake_word);
  const [second, setSecond] = useState(voice.second_wake_word ?? '');
  const [name, setName] = useState(voice.name ?? '');
  const badName = name !== '' && !ESPHOME_NAME.test(name);
  const held = voice.held_by
    ? t(`admin.voice.held.${voice.held_why ?? 'profile_off'}`, { profile: voice.held_by })
    : voice.scoped ? t('admin.voice.scoped', { profile: voice.scoped }) : null;

  const put = (body: Parameters<typeof screenAvApi.setVoice>[1], said: (saved: WallVoice) => string) => {
    void run(t('admin.sound.saving'), async () => {
      const saved = await screenAvApi.setVoice(panel.id, body);
      onChanged();
      return said(saved);
    });
  };

  return (
    <div className="hda-stack" data-sound-voice="">
      <h3 className="hda-h3">{t('admin.sound.voice.title')}</h3>
      <p className="hda-dim m-0 max-w-(--measure) text-sm">{t('admin.sound.voice.intro')}</p>
      {held ? <p className="m-0 max-w-(--measure) text-sm">{held}</p> : null}
      <Switch
        checked={Boolean(voice.enabled)}
        disabled={busy || Boolean(voice.held_by)}
        label={t('admin.sound.voice.on')}
        onChange={(on) => put({ enabled: on }, (saved) => t(saved.enabled ? 'admin.sound.voice.saved.on' : 'admin.sound.voice.saved.off'))}
      />
      <p className="m-0 text-sm" data-sound-voice-status={voice.status?.service ?? 'off'}>{voiceStatus(voice)}</p>
      <div className="hda-frow">
        <label className="hda-frow__label" htmlFor="sound-wake">{t('admin.sound.voice.word')}</label>
        <div className="hda-frow__control">
          <Select id="sound-wake" value={word} onChange={(event) => { setWord(event.target.value); if (event.target.value === second) setSecond(''); }}>
            {WAKE_WORDS.map((id) => <option key={id} value={id}>{t(`admin.sound.voice.word.${id}`)}</option>)}
          </Select>
        </div>
      </div>
      <div className="hda-frow">
        <label className="hda-frow__label" htmlFor="sound-wake2">{t('admin.sound.voice.second')}</label>
        <div className="hda-frow__control">
          <Select id="sound-wake2" value={second} onChange={(event) => setSecond(event.target.value)}>
            <option value="">{t('admin.sound.voice.second.none')}</option>
            {WAKE_WORDS.filter((id) => id !== word).map((id) => <option key={id} value={id}>{t(`admin.sound.voice.word.${id}`)}</option>)}
          </Select>
        </div>
      </div>
      <div className="hda-frow">
        <label className="hda-frow__label" htmlFor="sound-name">{t('admin.sound.voice.name')}</label>
        <div className="hda-frow__control">
          <Input
            id="sound-name"
            mono
            value={name}
            maxLength={31}
            placeholder={voice.device_name}
            aria-invalid={badName || undefined}
            onChange={(event) => setName(event.target.value.trim())}
          />
          {badName ? <p className="hda-frow__from m-0">{t('admin.sound.voice.name.bad')}</p> : null}
        </div>
      </div>
      <div className="hda-row">
        <Button
          disabled={busy || badName}
          onClick={() => put({ wake_word: word, second_wake_word: second || null, name }, () => t('admin.sound.voice.saved'))}
        >
          {t('admin.sound.voice.save')}
        </Button>
      </div>
      <Switch
        checked={muted}
        disabled={busy}
        label={t('admin.sound.voice.mute')}
        onChange={(on) => {
          void run(t('admin.sound.saving'), async () => {
            await screenAvApi.save(panel.id, { voice_muted: on });
            onChanged();
            return t('admin.sound.voice.saved');
          });
        }}
      />
      <Status status={status} />
    </div>
  );
}
