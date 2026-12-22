/**
 * Settings → API and assistants → Voice assistant (#241, docs/help/realtime-voice.md):
 * which AI does what by voice (realtime or fast conversation), and the
 * household's own OpenAI or Gemini key for realtime voice, with a Test that
 * asks one made-up question. Locks, the garage and the alarm stay out of
 * reach unless an adult ticks the box here, and even then only for a voice
 * the house recognizes as a grown-up's. A key is never shown back.
 *
 * The on switch and the wall screens that use it: after its wake word a
 * picked screen talks to the provider through the server (runtime
 * realtime-voice.js). While no key is stored, or the provider just failed,
 * the screens use Home Assistant's pipeline, and this says so and why.
 *
 * Follow-up questions: one setting for every wall screen, realtime or Home
 * Assistant's pipeline (runtime realtime-voice.js, agent voice.py): listen
 * again without the wake word when the answer asks something back, or after
 * every answer.
 */

import { useEffect, useState } from 'react';

import { t } from '../../../src/core/i18n.js';
import { voiceRealtimeApi, type RealtimeSettings, type VoiceMode } from '../../api/voiceRealtime';
import { Section } from '../Shell';
import { Button, Check, Field, FieldGroup, Input, Note, Segmented, Select, Status, Table } from '../ui/ad';

type Said = { tone: 'busy' | 'ok' | 'error'; message: string } | null;

export function modeWords(mode: VoiceMode): string {
  return mode === 'realtime' ? t('admin.voiceRealtime.mode.realtime') : t('admin.voiceRealtime.mode.fast');
}

export function VoiceRealtime() {
  const [form, setForm] = useState<RealtimeSettings | null>(null);
  const [key, setKey] = useState('');
  const [said, setSaid] = useState<Said>(null);

  useEffect(() => {
    voiceRealtimeApi.get().then(setForm)
      .catch((problem) => setSaid({ tone: 'error', message: String(problem?.message ?? problem) }));
  }, []);

  if (!form) return <Section id="voice-realtime" title={t('admin.voiceRealtime.title')}><Status status={said} /></Section>;

  const chosen = form.providers.find((p) => p.id === form.provider);
  const set = (change: Partial<RealtimeSettings>) => setForm({ ...form, ...change });
  const pick = (id: string, on: boolean) => set({
    screens: on ? [...form.screens.filter((s) => s !== id), id] : form.screens.filter((s) => s !== id),
  });
  const fallback = form.fallback;

  const save = async () => {
    setSaid({ tone: 'busy', message: t('admin.voiceRealtime.saving') });
    try {
      const saved = await voiceRealtimeApi.save({
        enabled: form.enabled,
        provider: form.provider,
        model: form.model,
        voice: form.voice,
        screens: form.screens,
        follow_up: form.follow_up ?? 'asked',
        allow_sensitive: form.sensitive !== null,
        keys: { [form.provider]: key ? key.trim() : null },
      });
      setForm(saved);
      setKey('');
      setSaid({ tone: 'ok', message: t('admin.voiceRealtime.saved') });
    } catch (problem) {
      setSaid({ tone: 'error', message: problem instanceof Error ? problem.message : String(problem) });
    }
  };
  const test = async () => {
    setSaid({ tone: 'busy', message: t('admin.voiceRealtime.testing') });
    try {
      const answer = await voiceRealtimeApi.test();
      setSaid({ tone: answer.ok ? 'ok' : 'error', message: answer.message });
    } catch (problem) {
      setSaid({ tone: 'error', message: problem instanceof Error ? problem.message : String(problem) });
    }
  };

  return (
    <Section id="voice-realtime" title={t('admin.voiceRealtime.title')} hint={t('admin.voiceRealtime.hint')}>
      <Table>
        <thead>
          <tr>
            <th scope="col">{t('admin.voiceRealtime.col.ai')}</th>
            <th scope="col">{t('admin.voiceRealtime.col.mode')}</th>
            <th scope="col">{t('admin.voiceRealtime.col.via')}</th>
          </tr>
        </thead>
        <tbody>
          {form.providers.map((p) => (
            <tr key={p.id}>
              <td>{p.name}</td>
              <td className="text-ink-2">{modeWords(p.mode)}</td>
              <td className="text-ink-2">{p.via === 'homeframe' ? t('admin.voiceRealtime.via.homeframe') : t('admin.voiceRealtime.via.ha')}</td>
            </tr>
          ))}
        </tbody>
      </Table>
      <Field as="div" label={t('admin.voiceRealtime.provider')} hint={chosen ? modeWords(chosen.mode) : undefined}>
        <Segmented
          label={t('admin.voiceRealtime.provider')}
          value={form.provider}
          onChange={(provider) => set({ provider, model: '', voice: '' })}
          options={form.providers.filter((p) => p.via === 'homeframe').map((p) => ({ value: p.id as 'openai' | 'gemini', label: p.name }))}
        />
      </Field>
      <Note>{form.provider === 'gemini' ? t('admin.voiceRealtime.cost.gemini') : t('admin.voiceRealtime.cost.openai')}</Note>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label={t('admin.voiceRealtime.model')}>
          <Select value={form.model} onChange={(e) => set({ model: e.target.value })}>
            {(chosen?.models ?? []).map((m, i) => (
              <option key={m} value={i === 0 ? '' : m}>{i === 0 ? t('admin.voiceRealtime.suggested', { name: m }) : m}</option>
            ))}
          </Select>
        </Field>
        <Field label={t('admin.voiceRealtime.voice')}>
          <Select value={form.voice} onChange={(e) => set({ voice: e.target.value })}>
            {(chosen?.voices ?? []).map((v, i) => (
              <option key={v} value={i === 0 ? '' : v}>{i === 0 ? t('admin.voiceRealtime.suggested', { name: v }) : v}</option>
            ))}
          </Select>
        </Field>
        <Field label={t('admin.voiceRealtime.key')} hint={form.has_key[form.provider] ? t('admin.voiceRealtime.keyStored') : t('admin.voiceRealtime.keyHint')}>
          <Input type="password" autoComplete="off" value={key} onChange={(e) => setKey(e.target.value)} />
        </Field>
      </div>
      <Field as="div" label={t('admin.voiceRealtime.followUp.title')} hint={t('admin.voiceRealtime.followUp.hint')}>
        <Segmented
          label={t('admin.voiceRealtime.followUp.title')}
          value={form.follow_up ?? 'asked'}
          onChange={(follow_up) => set({ follow_up })}
          options={[
            { value: 'asked' as const, label: t('admin.voiceRealtime.followUp.asked') },
            { value: 'always' as const, label: t('admin.voiceRealtime.followUp.always') },
          ]}
        />
      </Field>
      <FieldGroup legend={t('admin.voiceRealtime.sensitive.title')} hint={t('admin.voiceRealtime.sensitive.hint')}>
        <Check
          label={t('admin.voiceRealtime.sensitive.on')}
          checked={form.sensitive !== null}
          onChange={(e) => set({ sensitive: e.target.checked ? (form.sensitive ?? { by: '', at: '' }) : null })}
        />
        {form.sensitive?.at ? <p className="text-sm text-ink-2">{t('admin.voiceRealtime.sensitive.since', { date: new Date(form.sensitive.at).toLocaleDateString() })}</p> : null}
      </FieldGroup>
      <FieldGroup legend={t('admin.voiceRealtime.screens.title')} hint={t('admin.voiceRealtime.screens.hint')}>
        <Check
          label={t('admin.voiceRealtime.on')}
          checked={form.enabled}
          onChange={(e) => set({ enabled: e.target.checked })}
        />
        {form.screen_choices.length ? (
          <ul className="grid gap-1">
            {form.screen_choices.map((choice) => {
              const picked = form.screens.includes(choice.id);
              const note = !choice.voice_on
                ? t('admin.voiceRealtime.screens.voiceOff')
                : picked && form.enabled && choice.hands_over === false ? t('admin.voiceRealtime.screens.waiting') : '';
              return (
                <li key={choice.id}>
                  <Check label={choice.name} checked={picked} disabled={!form.enabled} onChange={(e) => pick(choice.id, e.target.checked)} />
                  {note ? <p className="text-sm text-ink-2">{note}</p> : null}
                </li>
              );
            })}
          </ul>
        ) : <p className="text-sm text-ink-2">{t('admin.voiceRealtime.screens.none')}</p>}
        <p className="text-sm text-ink-2">{t('admin.voiceRealtime.screens.tablets')}</p>
      </FieldGroup>
      {fallback ? (
        <Note tone="alert">
          {fallback.why === 'no_key'
            ? t('admin.voiceRealtime.fallback.noKey')
            : t('admin.voiceRealtime.fallback.failing', {
              time: fallback.at ? new Date(fallback.at).toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' }) : '',
              detail: fallback.detail ?? '',
            })}
        </Note>
      ) : null}
      <div className="flex flex-wrap gap-2">
        <Button variant="primary" onClick={save}>{t('admin.voiceRealtime.save')}</Button>
        {form.has_key[form.provider] ? <Button onClick={test}>{t('admin.voiceRealtime.test')}</Button> : null}
      </div>
      <Status status={said} />
    </Section>
  );
}
