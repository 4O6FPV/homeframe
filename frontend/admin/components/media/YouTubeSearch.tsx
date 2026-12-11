/**
 * Settings → Integrations → YouTube search (#265, backend
 * api/youtube.py): the household's own YouTube Data API key, which is all
 * that searching YouTube from the Watch page needs. Optional: without a key
 * a link is pasted or sent instead.
 *
 * The key is kept with the server's other secrets and never shown again;
 * the page only knows whether one is set. The card says what the key is used
 * for and links YouTube's terms and Google's privacy policy, which apply to
 * what YouTube's API answers. It also clears the "recently played" row.
 */

import { useEffect, useState } from 'react';

import { api, type YouTubeConfig } from '../../api';
import { t } from '../../../src/core/i18n.js';
import { useAction } from '../action';
import { HelpLink } from '../help/HelpSheet';
import { Section } from '../Shell';
import { Button, Input, Status } from '../ui/ad';

export function YouTubeSearch() {
  const { status, run, busy } = useAction();
  const [config, setConfig] = useState<YouTubeConfig | null>(null);
  const [key, setKey] = useState('');

  useEffect(() => {
    let live = true;
    api.youtubeConfig().then((found) => { if (live) setConfig(found); }, () => {});
    return () => { live = false; };
  }, []);

  if (!config) return null;

  const save = () => void run(t('admin.youtube.key.checking'), async () => {
    setConfig({ ...config, ...(await api.saveYouTubeKey(key.trim())) });
    setKey('');
    return t('admin.youtube.key.saved');
  });
  const remove = () => void run(t('admin.youtube.key.removing'), async () => {
    setConfig({ ...config, ...(await api.removeYouTubeKey()) });
    return t('admin.youtube.key.removed');
  });
  const clear = () => void run(t('admin.youtube.recent.clearing'), async () => {
    await api.clearYouTubeRecent();
    setConfig({ ...config, recent: 0 });
    return t('admin.youtube.recent.cleared');
  });

  return (
    <Section id="youtube-search" title={t('admin.youtube.title')} hint={t('admin.youtube.hint')}>
      {!config.enabled ? <p className="hda-dim" data-youtube="off">{t('admin.youtube.off')}</p> : null}
      <p data-youtube-key={config.key_set ? 'set' : 'none'}>
        {t(config.key_set ? 'admin.youtube.key.set' : 'admin.youtube.key.none')}
      </p>
      <form
        className="hda-row flex-wrap gap-sm"
        onSubmit={(event) => { event.preventDefault(); if (key.trim()) save(); }}
      >
        <Input
          type="password" autoComplete="off" value={key} mono
          aria-label={t('admin.youtube.key.label')} placeholder={t('admin.youtube.key.placeholder')}
          onChange={(event) => setKey(event.target.value)}
        />
        <Button type="submit" disabled={busy || !key.trim()}>{t('admin.youtube.key.save')}</Button>
        {config.key_set ? <Button onClick={remove} disabled={busy}>{t('admin.youtube.key.remove')}</Button> : null}
      </form>
      <p className="hda-small hda-dim">{t('admin.youtube.quota')}</p>
      <p className="hda-small hda-dim">
        {t('admin.youtube.terms.before')}{' '}
        <a className="hda-link" href="https://www.youtube.com/t/terms" target="_blank" rel="noreferrer">{t('admin.youtube.terms.youtube')}</a>
        {' · '}
        <a className="hda-link" href="https://policies.google.com/privacy" target="_blank" rel="noreferrer">{t('admin.youtube.terms.google')}</a>
        {' · '}
        <HelpLink article="youtube-on-wall-screens" className="hda-small">{t('admin.youtube.help')}</HelpLink>
      </p>
      {config.recent > 0 ? (
        <div className="hda-row flex-wrap gap-sm">
          <span>{t('admin.youtube.recent.count', { n: config.recent })}</span>
          <Button onClick={clear} disabled={busy}>{t('admin.youtube.recent.clear')}</Button>
        </div>
      ) : null}
      <Status status={status} />
    </Section>
  );
}
