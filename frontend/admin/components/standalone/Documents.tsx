/**
 * Where the household keeps its papers: Paperless-ngx, and a folder in a
 * connected Nextcloud (docs/help/paperless.md, nextcloud.md; backend
 * standalone/paperless.py).
 *
 * A document in the household inbox (Home) can then be stored there with the
 * household's tags, and Paperless documents with the inbox tag show up in the
 * inbox. The API token is kept encrypted on the server and never shown back.
 */

import { useState } from 'react';

import { api } from '../../api';
import type { DavAccountInfo, StandaloneState } from '../../api/standalone';
import { t } from '../../../src/core/i18n.js';
import { useAction, StatusLine } from '../action';
import { HelpLink } from '../help/HelpSheet';
import { Section } from '../Shell';
import { Button, Field, Input } from '../ui/ad';

const tagList = (text: string) => text.split(',').map((tag) => tag.trim()).filter(Boolean);

export function DocumentsSection({ state, onChange }: { state: StandaloneState; onChange: (next: StandaloneState) => void }) {
  const link = state.paperless ?? null;
  const [url, setUrl] = useState(link?.url ?? '');
  const [token, setToken] = useState('');
  const [tags, setTags] = useState((link?.tags ?? []).join(', '));
  const [inboxTag, setInboxTag] = useState(link?.inbox_tag ?? '');
  const { status, run } = useAction();
  const clouds = (state.dav_accounts ?? []).filter((account) => account.provider === 'nextcloud');
  const ready = Boolean(url.trim() && (token.trim() || link));

  const save = () => run(t('admin.solo.docs.checking'), async () => {
    onChange(await api.connectPaperless({
      url: url.trim(), ...(token.trim() ? { token: token.trim() } : {}), tags: tagList(tags), inbox_tag: inboxTag.trim(),
    }));
    setToken('');
    return t('admin.solo.docs.saved');
  });

  return (
    <Section
      id="standalone-documents"
      title={t('admin.solo.docs.title')}
      hint={<>{t('admin.solo.docs.hint')} <HelpLink article="paperless">{t('admin.solo.howItWorks')}</HelpLink></>}
    >
      <div className="hda-fields hda-fields--pair">
        <Field label={t('admin.solo.docs.url')} hint={t('admin.solo.docs.urlHint')}>
          <Input mono value={url} autoComplete="off" spellCheck={false} placeholder="http://"
            onChange={(event) => setUrl(event.target.value)} />
        </Field>
        <Field label={t('admin.solo.docs.token')} hint={link?.has_token ? t('admin.solo.docs.tokenKept') : t('admin.solo.docs.tokenHint')}>
          <Input type="password" value={token} autoComplete="off" onChange={(event) => setToken(event.target.value)} />
        </Field>
        <Field label={t('admin.solo.docs.tags')} hint={t('admin.solo.docs.tagsHint')}>
          <Input value={tags} autoComplete="off" onChange={(event) => setTags(event.target.value)} />
        </Field>
        <Field label={t('admin.solo.docs.inboxTag')} hint={t('admin.solo.docs.inboxTagHint')}>
          <Input value={inboxTag} maxLength={60} autoComplete="off" onChange={(event) => setInboxTag(event.target.value)} />
        </Field>
      </div>
      {link?.error ? <p className="hda-hint">{link.error}</p> : null}
      <div className="hda-actions">
        <Button disabled={!ready} onClick={save}>{link ? t('admin.solo.docs.save') : t('admin.solo.docs.connect')}</Button>
        {link?.inbox_tag ? (
          <Button variant="quiet" onClick={() => run(t('admin.solo.docs.looking'), async () => {
            const answer = await api.pullPaperless();
            return t('admin.solo.docs.brought', { count: answer.brought });
          })}>{t('admin.solo.docs.lookNow')}</Button>
        ) : null}
        {link ? (
          <Button variant="danger" onClick={() => run(t('admin.solo.saving'), async () => {
            onChange(await api.disconnectPaperless());
            setUrl(''); setTags(''); setInboxTag('');
            return t('admin.solo.docs.disconnected');
          })}>{t('admin.solo.acct.disconnect')}</Button>
        ) : null}
      </div>
      <StatusLine status={status} />
      {clouds.map((account) => <NextcloudFolder key={account.id} account={account} onChange={onChange} />)}
    </Section>
  );
}

function NextcloudFolder({ account, onChange }: { account: DavAccountInfo; onChange: (next: StandaloneState) => void }) {
  const [folder, setFolder] = useState(account.folder ?? '');
  const { status, run } = useAction();
  return (
    <>
      <div className="hda-fields hda-fields--pair">
        <Field label={t('admin.solo.docs.folder', { account: account.label })} hint={t('admin.solo.docs.folderHint')}>
          <Input value={folder} maxLength={300} autoComplete="off" spellCheck={false} placeholder="Documents/Homeframe"
            onChange={(event) => setFolder(event.target.value)} />
        </Field>
      </div>
      <div className="hda-actions">
        <Button disabled={folder.trim() === (account.folder ?? '')} onClick={() => run(t('admin.solo.saving'), async () => {
          onChange(await api.setDavFolder(account.id, folder.trim()));
          return t('admin.solo.saved');
        })}>{t('admin.solo.docs.useFolder')}</Button>
      </div>
      <StatusLine status={status} />
    </>
  );
}
