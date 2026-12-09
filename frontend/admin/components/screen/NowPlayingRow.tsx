/**
 * A screen's own Now Playing switch (#202), on its page: on unless somebody
 * turns it off. Off, the screen shows no Now Playing card while music plays
 * in its room, no line for it at rest and no new-track chip; the music is
 * untouched. The screen hears the change at once (backend panels/registry.py).
 */

import type { PanelInfo } from '../../api';
import { isolate } from '../../../src/core/format.js';
import { t } from '../../../src/core/i18n.js';
import { Switch } from '../ui/ad';

export function NowPlayingRow({ panel, onSave }: {
  panel: PanelInfo;
  onSave: (patch: Partial<PanelInfo>, said: (next: PanelInfo) => string, before: Partial<PanelInfo>) => Promise<void>;
}) {
  const shown = panel.now_playing !== false;
  return (
    <div className="hda-frow" data-now-playing="">
      <span className="hda-frow__label">{t('admin.screen.nowPlaying.label')}</span>
      <div className="hda-frow__control">
        <Switch
          checked={shown}
          label={t('admin.screen.nowPlaying.switch')}
          onChange={(next: boolean) => {
            void onSave(
              { now_playing: next },
              (saved) => t(
                saved.now_playing === false ? 'admin.screen.nowPlaying.saved.off' : 'admin.screen.nowPlaying.saved.on',
                { name: isolate(saved.name) },
              ),
              { now_playing: shown },
            );
          }}
        />
        <p className="hda-frow__from">{t('admin.screen.nowPlaying.hint')}</p>
      </div>
    </div>
  );
}
