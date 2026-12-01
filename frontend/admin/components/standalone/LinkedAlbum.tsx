/**
 * Pictures → An album from a link: an iCloud shared album (its public link) or
 * a list of picture links (backend pictures/remote.py). No account: Homeframe
 * reads what is already public, downloads each picture once and keeps it.
 */

import { useState } from 'react';

import { tvHub } from '../../tvhub';
import { t } from '../../../src/core/i18n.js';
import { useAction, StatusLine } from '../action';
import { HelpLink } from '../help/HelpSheet';
import { Section } from '../Shell';
import { Button, Field, Input, Segmented, Textarea } from '../ui/ad';

type Kind = 'icloud' | 'links';

export function LinkedAlbum({ onDone }: { onDone: () => void }) {
  const [kind, setKind] = useState<Kind>('icloud');
  const [name, setName] = useState('');
  const [source, setSource] = useState('');
  const { status, run } = useAction();
  const create = () => run(t('admin.solo.saving'), async () => {
    await tvHub.createAlbum({ name: name.trim(), kind, source });
    setName('');
    setSource('');
    onDone();
    return t('admin.solo.photos.added', { name: name.trim() });
  });
  return (
    <Section
      id="picture-albums-link"
      title={t('admin.solo.photos.title')}
      hint={<>{t('admin.solo.photos.hint')} <HelpLink article="without-home-assistant">{t('admin.solo.howItWorks')}</HelpLink></>}
    >
      <Field as="div" label={t('admin.solo.photos.from')}>
        <Segmented
          label={t('admin.solo.photos.from')}
          value={kind}
          onChange={(next) => setKind(next)}
          options={[
            { value: 'icloud', label: t('admin.solo.photos.kind.icloud') },
            { value: 'links', label: t('admin.solo.photos.kind.links') },
          ]}
        />
      </Field>
      <p className="hda-hint m-0">{kind === 'icloud' ? t('admin.solo.photos.icloud.steps') : t('admin.solo.photos.links.steps')}</p>
      <div className="hda-fields hda-fields--pair">
        <Field label={t('admin.solo.photos.name')}>
          <Input value={name} maxLength={128} onChange={(event) => setName(event.target.value)} />
        </Field>
        {kind === 'icloud' ? (
          <Field label={t('admin.solo.photos.icloud.link')}>
            <Input mono value={source} autoComplete="off" spellCheck={false}
              placeholder={t('admin.solo.cal.paste')} onChange={(event) => setSource(event.target.value)} />
          </Field>
        ) : (
          <Field label={t('admin.solo.photos.links.list')}>
            <Textarea mono rows={4} value={source} spellCheck={false} onChange={(event) => setSource(event.target.value)} />
          </Field>
        )}
      </div>
      {kind === 'icloud' ? <p className="hda-hint m-0">{t('admin.solo.photos.icloud.caveat')}</p> : null}
      <div className="hda-actions">
        <Button variant="primary" disabled={!name.trim() || !source.trim()} onClick={create}>{t('admin.solo.photos.add')}</Button>
      </div>
      <StatusLine status={status} />
    </Section>
  );
}
