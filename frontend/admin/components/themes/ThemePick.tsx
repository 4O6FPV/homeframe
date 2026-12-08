/**
 * A room's or a screen's theme (ADMIN-UX-PLAN §8.1, §8.4): its own, or what
 * it inherits (a screen from its room, else the house; a room from the house),
 * said in words beside the picker. Saved as it changes, with Undo, and the
 * way back stays one click for 30 days ("Back to Linen").
 */

import { api, type ApiError, type ThemeAssignments, type ThemeSummary } from '../../api';
import { Button, Select } from '../ui/ad';
import { applyTheme, revertible, themeName } from './useThemes';
import { t } from '../../../src/core/i18n.js';

export function ThemePick({ scope, target, name, themes, assignments, roomId, onChanged, onError, id }: {
  scope: 'room' | 'screen';
  /** The room's or the screen's id. */
  target: string;
  /** Its name, for the sentences ("Hall wears Linen now."). */
  name: string;
  themes: ThemeSummary[];
  assignments: ThemeAssignments;
  /** A screen's room: what it inherits before the house. */
  roomId?: string | null;
  onChanged: (next: ThemeAssignments) => void;
  onError: (message: string) => void;
  /** The select's id, for an outside label. */
  id?: string;
}) {
  const own = (scope === 'room' ? assignments.rooms : assignments.screens)[target] ?? null;
  const roomTheme = scope === 'screen' && roomId ? assignments.rooms[roomId] ?? null : null;
  const inherited = roomTheme ?? assignments.house;
  const inheritedFrom = roomTheme ? 'its room' : 'the house';
  const followLabel = scope === 'room'
    ? `The house’s theme (${themeName(themes, assignments.house)})`
    : `${roomTheme ? 'The room’s' : 'The house’s'} theme (${themeName(themes, inherited)})`;
  const undo = revertible(assignments, scope, target);

  const pick = async (theme: string | null) => {
    try {
      await applyTheme({
        scope, target, theme, onChanged,
        said: theme ? `${name} wears ${themeName(themes, theme)} now.` : `${name} follows ${scope === 'room' ? 'the house' : inheritedFrom} again.`,
      });
    } catch (cause) {
      onError((cause as ApiError).message);
    }
  };
  const back = async () => {
    try {
      onChanged(await api.revertThemeAssignment(scope, target));
    } catch (cause) {
      onError((cause as ApiError).message);
    }
  };

  return (
    <div className="hda-themepick">
      <Select id={id} aria-label={id ? undefined : `Theme for ${name}`} value={own ?? ''} onChange={(event) => void pick(event.target.value || null)}>
        <option value="">{followLabel}</option>
        {themes.map((theme) => <option key={theme.id} value={theme.id}>{theme.name}</option>)}
      </Select>
      <p className="hda-frow__from">
        {own
          ? `Its own pick. Choose ${scope === 'room' ? 'the house’s' : `${inheritedFrom}’s`} theme to follow ${scope === 'room' ? 'the house' : inheritedFrom} again.`
          : scope === 'room'
            ? 'From the house. Every screen in the room wears it unless one picks another.'
            : `From ${inheritedFrom}.`}
        {undo ? (
          <>
            {' '}
            <Button size="tiny" variant="quiet" onClick={() => void back()}>
              {t('admin.themes.backTo', { theme: undo.previous ? themeName(themes, undo.previous) : `${scope === 'room' ? 'the house' : inheritedFrom}’s theme` })}
            </Button>
          </>
        ) : null}
      </p>
    </div>
  );
}
