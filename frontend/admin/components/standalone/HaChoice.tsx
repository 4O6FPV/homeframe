/**
 * The guide's "Do you use Home Assistant?" (docs/STANDALONE.md), above the
 * Home Assistant step. Yes is the connection form, as before. No says plainly
 * what Homeframe cannot do without it, and carries on: the guide passes over
 * the steps that need it and asks for the weather town and calendar links
 * instead. Either answer can be changed later; connecting Home Assistant
 * afterwards keeps everything set up here.
 */

import { useState } from 'react';

import { api } from '../../api';
import { t } from '../../../src/core/i18n.js';
import { refreshFeatures } from '../features/useFeatures';
import { Segmented, Status } from '../ui/ad';

type Feedback = { tone: 'ok' | 'error' | 'busy'; message: string } | null;

/** What a house without Home Assistant goes without (catalog keys). */
const LOSES = ['devices', 'alerts', 'presence', 'rules', 'voice'];

export function HaChoice({ standalone, onChange }: { standalone: boolean; onChange: (standalone: boolean) => void }) {
  const [status, setStatus] = useState<Feedback>(null);
  const choose = async (answer: 'yes' | 'no') => {
    const next = answer === 'no';
    if (next === standalone) return;
    onChange(next);
    setStatus({ tone: 'busy', message: t('admin.solo.saving') });
    try {
      await api.setStandaloneMode(next ? 'standalone' : 'full');
      void refreshFeatures();
      setStatus(null);
    } catch (error) {
      onChange(!next);
      setStatus({ tone: 'error', message: (error as Error).message });
    }
  };
  return (
    <div className="grid gap-sm">
      <div className="grid gap-2xs">
        <p className="m-0 font-semibold">{t('admin.solo.guide.question')}</p>
        <Segmented
          label={t('admin.solo.guide.question')}
          value={standalone ? 'no' : 'yes'}
          onChange={(answer) => void choose(answer)}
          options={[
            { value: 'yes', label: t('admin.solo.guide.yes') },
            { value: 'no', label: t('admin.solo.guide.no') },
          ]}
        />
      </div>
      {standalone ? (
        <>
          {/* Not a Note: its body is one paragraph, and this is a sentence and a list. */}
          <div className="hda-note hda-note--accent">
            <p className="m-0">{t('admin.solo.guide.without')}</p>
            <ul className="m-0 mt-2xs pl-lg">
              {LOSES.map((key) => <li key={key}>{t(`admin.solo.guide.loses.${key}`)}</li>)}
            </ul>
          </div>
          <p className="m-0">{t('admin.solo.guide.still')}</p>
          <p className="hda-hint m-0">{t('admin.solo.guide.later')}</p>
        </>
      ) : null}
      <Status status={status} />
    </div>
  );
}
