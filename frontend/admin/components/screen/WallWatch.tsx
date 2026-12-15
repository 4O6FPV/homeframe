/**
 * "Watch on this screen" on a screen's Device tab (#234): whether a capable
 * mini PC plays video on its own glass, whether YouTube is allowed there, the
 * volume a video starts at (only where the screen's speaker has no level of
 * its own: `watch_own_volume`), and a box to send it a YouTube link.
 *
 * Offered only where the hardware can (the server's `watch_capable`); where it
 * cannot, one plain sentence says why (`watch_why_not`).
 */

import { useState } from 'react';

import { api, type PanelInfo } from '../../api';
import { isolate } from '../../../src/core/format.js';
import { t } from '../../../src/core/i18n.js';
import { Button, Input, Status, Switch } from '../ui/ad';
import { useAction } from '../action';

export function WallWatch({ panel, onChanged }: { panel: PanelInfo; onChanged: () => void }) {
  const { status, run, busy } = useAction();
  const [link, setLink] = useState('');
  const watch = panel.wall_watch ?? { enabled: false, youtube: false, volume: 40 };
  const [volume, setVolume] = useState(String(watch.volume));

  if (!panel.watch_capable) {
    return (
      <div className="hda-frow" data-watch="unavailable">
        <span className="hda-frow__label">{t('admin.watch.label')}</span>
        <div className="hda-frow__control">
          <p className="m-0">{t('admin.watch.unavailable')}</p>
          <p className="hda-frow__from">{t(`admin.watch.why.${panel.watch_why_not ?? 'not-measured'}`)}</p>
        </div>
      </div>
    );
  }

  const save = (next: Partial<typeof watch>, said: (saved: PanelInfo) => string) => {
    void run(t('admin.watch.saving'), async () => {
      // YouTube's CC is the screen's own choice (#240): never sent from here.
      const { youtube_captions: _screens, ...settings } = { ...watch, ...next };
      const saved = await api.updatePanel(panel.id, { wall_watch: settings }, panel.revision);
      onChanged();
      return said(saved);
    });
  };
  const saveVolume = () => {
    const level = Math.max(0, Math.min(100, Math.round(Number(volume))));
    if (!Number.isFinite(level) || level === watch.volume) return;
    save({ volume: level }, () => t('admin.watch.saved'));
  };
  const send = () => {
    void run(t('admin.watch.send.sending'), async () => {
      await api.sendToScreen(panel.id, link.trim());
      setLink('');
      return t('admin.watch.send.sent', { name: isolate(panel.name) });
    });
  };
  const stop = () => {
    void run(t('admin.watch.stop.stopping'), async () => {
      const { ok } = await api.watchCommand(panel.id, 'stop');
      onChanged();
      return t(ok ? 'admin.watch.stop.stopped' : 'admin.watch.stop.nothing');
    });
  };

  return (
    <div className="hda-stack" data-watch="">
      <div className="hda-frow">
        <span className="hda-frow__label">{t('admin.watch.label')}</span>
        <div className="hda-frow__control">
          <Switch
            checked={watch.enabled}
            disabled={busy}
            label={t('admin.watch.switch')}
            onChange={(enabled) => save({ enabled }, (saved) =>
              t(saved.wall_watch?.enabled ? 'admin.watch.saved.on' : 'admin.watch.saved.off', { name: isolate(saved.name) }))}
          />
          <p className="hda-frow__from">{t('admin.watch.hint')}</p>
          {watch.enabled ? (
            <>
              {panel.watch_own_volume ? (
                // The screen's speaker has a level of its own, and video plays at that.
                <p className="hda-frow__from" data-watch-volume="speaker">{t('admin.watch.volume.speaker')}</p>
              ) : (
                <>
                  <label className="grid gap-2xs max-w-[12rem]">
                    <span>{t('admin.watch.volume.label')}</span>
                    <Input
                      type="number" min={0} max={100} value={volume} disabled={busy}
                      onChange={(event) => setVolume(event.target.value)} onBlur={saveVolume}
                    />
                  </label>
                  <p className="hda-frow__from">{t('admin.watch.volume.hint')}</p>
                </>
              )}
              <Switch
                checked={watch.youtube}
                disabled={busy}
                label={t('admin.watch.youtube.switch')}
                onChange={(youtube) => save({ youtube }, () => t('admin.watch.saved'))}
              />
              <p className="hda-frow__from">{t('admin.watch.youtube.hint')}</p>
              {watch.youtube ? (
                <form
                  className="hda-row flex-wrap gap-sm"
                  onSubmit={(event) => { event.preventDefault(); if (link.trim()) send(); }}
                >
                  <Input
                    type="url" value={link} aria-label={t('admin.watch.send.label')}
                    placeholder={t('admin.watch.send.placeholder')}
                    onChange={(event) => setLink(event.target.value)}
                  />
                  <Button type="submit" disabled={busy || !link.trim()}>{t('admin.watch.send.button')}</Button>
                </form>
              ) : null}
              {panel.watch_now ? (
                <div className="hda-row flex-wrap gap-sm">
                  <span dir="auto">{t('admin.watch.now', { title: isolate(panel.watch_now.title || '') })}</span>
                  <Button onClick={stop} disabled={busy}>{t('admin.watch.stop.button')}</Button>
                </div>
              ) : null}
            </>
          ) : null}
          <Status status={status} />
        </div>
      </div>
    </div>
  );
}
