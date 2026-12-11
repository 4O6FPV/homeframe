/**
 * "Sound in other rooms" on a screen's page (#265,
 * docs/help/screen-sound-in-rooms.md): what this screen's own speakers do
 * while its sound plays in rooms and its own room is one of them. By default
 * the room's speaker plays and the screen is muted, so every room is in step;
 * this switch keeps the screen's own speakers instead.
 *
 * Shown only where the household turned the feature on and the screen's agent
 * says it can share its sound (the server's `sound_rooms`).
 */

import type { PanelInfo } from '../../api';
import { isolate } from '../../../src/core/format.js';
import { t } from '../../../src/core/i18n.js';
import { Switch } from '../ui/ad';

export function SoundInRoomsRow({ panel, onSave }: {
  panel: PanelInfo;
  onSave: (patch: Partial<PanelInfo>, said: (next: PanelInfo) => string, before: Partial<PanelInfo>) => Promise<void>;
}) {
  if (!panel.sound_rooms) return null;
  const keeps = panel.sound_keep_speakers === true;
  return (
    <div className="hda-frow" data-sound-rooms="">
      <span className="hda-frow__label">{t('admin.screen.soundRooms.label')}</span>
      <div className="hda-frow__control">
        <Switch
          checked={keeps}
          label={t('admin.screen.soundRooms.switch')}
          onChange={(next: boolean) => {
            void onSave(
              { sound_keep_speakers: next },
              (saved) => t(
                saved.sound_keep_speakers ? 'admin.screen.soundRooms.saved.on' : 'admin.screen.soundRooms.saved.off',
                { name: isolate(saved.name) },
              ),
              { sound_keep_speakers: keeps },
            );
          }}
        />
        <p className="hda-frow__from">{t('admin.screen.soundRooms.hint')}</p>
      </div>
    </div>
  );
}
