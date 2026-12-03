/**
 * A screen's Rotation row (backend models/rotation.py): which way up its
 * picture is, changed at any time with no SSH or reinstall.
 *
 * Who turns it decides what the row offers:
 * - a Pi with the agent: 0°, 90°, 180° or 270° clockwise, and Flip (a mirror,
 *   left to right): the agent turns the display itself, and touch with it;
 * - the tablet app: Android's orientations (Android has no mirror), saved as
 *   the tablet's own `orientation` (Display care);
 * - anything else (a plain browser, Fully Kiosk, another kiosk app): the same
 *   turns, done by the page in CSS, labeled as the fallback it is.
 * TVs are not panels and have no row.
 *
 * Beside the turns, a small preview: a page with an "F" on it (its mirror
 * shows) and its top edge drawn heavier, as it ends up on the screen. A
 * tablet's choices are the way it is held, and say so in their names.
 */

import { useState } from 'react';

import { api, type PanelInfo, type ScreenTransform, type TabletOrientation } from '../../api';
import { isolate } from '../../../src/core/format.js';
import { t } from '../../../src/core/i18n.js';
import { Check, Segmented, Status } from '../ui/ad';
import { HelpLink } from '../help/HelpSheet';
import { useAction } from '../action';

type Degrees = 0 | 90 | 180 | 270;

const DEGREES: Array<{ value: `${Degrees}`; label: string }> = [
  { value: '0', label: '0°' },
  { value: '90', label: '90°' },
  { value: '180', label: '180°' },
  { value: '270', label: '270°' },
];

/** The transform for a clockwise turn and a mirror (the agent's display.py, the same table). */
export function transformFor(degrees: Degrees, flip: boolean): ScreenTransform {
  if (flip) return (degrees === 0 ? 'flipped' : `flipped-${degrees}`) as ScreenTransform;
  return (degrees === 0 ? 'normal' : String(degrees)) as ScreenTransform;
}

/** `[degrees, flipped]` for a transform name. */
export function partsOf(transform: ScreenTransform | null | undefined): [Degrees, boolean] {
  const name = transform ?? 'normal';
  const flipped = name.startsWith('flipped');
  const rest = name.replace(/^flipped-?/, '');
  const degrees = rest === '' || rest === 'normal' ? 0 : Number(rest);
  return [([0, 90, 180, 270].includes(degrees) ? degrees : 0) as Degrees, flipped];
}

const EDGE: Record<Degrees, string> = { 0: 'top', 90: 'right', 180: 'bottom', 270: 'left' };

/** How it is turned, in a few words ("Turned 90° clockwise and mirrored"). */
export function turnWords(transform: ScreenTransform | null | undefined): string {
  const [degrees, flipped] = partsOf(transform);
  const turn = degrees === 0 ? t('admin.screen.rotation.none') : t('admin.screen.rotation.turned', { degrees });
  return flipped ? t('admin.screen.rotation.mirrored', { turn }) : turn;
}

/** Where the picture's top ends up, in words (the preview's label). */
export function rotationWords(transform: ScreenTransform | null | undefined): string {
  const [degrees] = partsOf(transform);
  return t(`admin.screen.rotation.top.${EDGE[degrees]}`, { turn: turnWords(transform) });
}

/** The CSS transform the preview draws the picture with: mirrored first, then turned. */
function previewTransform(degrees: number, flipped: boolean): string {
  return `rotate(${degrees}deg)${flipped ? ' scaleX(-1)' : ''}`;
}

/** The picture as it ends up: a landscape screen, and on it a page with an "F" and its top marked. */
export function RotationPreview({ degrees, flipped, label }: { degrees: number; flipped: boolean; label: string }) {
  return (
    <svg className="hda-rotation-preview" width="64" height="48" viewBox="0 0 64 48" role="img" aria-label={label}>
      <rect x="1" y="1" width="62" height="46" rx="4" fill="none" stroke="currentColor" strokeWidth="2" opacity="0.5" />
      <g style={{ transform: previewTransform(degrees, flipped), transformOrigin: '32px 24px', transformBox: 'view-box' }}>
        <rect x="18" y="10" width="28" height="28" rx="2" fill="currentColor" opacity="0.12" />
        {/* The page's top edge, drawn heavier. */}
        <rect x="18" y="10" width="28" height="4" fill="currentColor" />
        <path d="M27 34 V19 H38 M27 26 H35" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="square" />
      </g>
    </svg>
  );
}

const ORIENTATIONS: TabletOrientation[] = ['auto', 'landscape', 'portrait', 'landscape_reverse', 'portrait_reverse'];

const WHY_NOT = new Set(['no-kiosk-compositor', 'no-wlr-randr', 'no-wayland']);

function agentNote(panel: PanelInfo): string {
  const health = panel.health ?? {};
  if (health.rotate_ok === false) {
    const why = health.rotate_why_not ?? '';
    return WHY_NOT.has(why) ? t(`admin.screen.rotation.why.${why}`) : t('admin.screen.rotation.why.other', { reason: why });
  }
  if (health.rotate_ok == null) return t('admin.screen.rotation.agent.old');
  const touch = health.touch_follows === false
    ? ` ${t('admin.screen.rotation.touch.later')}`
    : health.touch_follows
      ? ` ${t('admin.screen.rotation.touch.follows')}`
      : '';
  return `${t('admin.screen.rotation.agent.ok')}${touch}`;
}

function browserNote(panel: PanelInfo): string {
  const own = panel.kind === 'fully'
    ? ` ${t('admin.screen.rotation.browser.fully')}`
    : panel.kind === 'kiosk'
      ? ` ${t('admin.screen.rotation.browser.kiosk')}`
      : '';
  return `${t('admin.screen.rotation.browser')}${own}`;
}

/** The row, for a screen's Overview. `onSave` saves a patch the page's way (Undo, the apply line). */
export function RotationRow({ panel, onSave, onChanged }: {
  panel: PanelInfo;
  onSave: (patch: Partial<PanelInfo>, said: (next: PanelInfo) => string, before: Partial<PanelInfo>) => Promise<void>;
  /** The tablet's orientation was saved through its own endpoint: load the screen again. */
  onChanged: () => void;
}) {
  if (panel.rotation_by === 'android') return <TabletRotation panel={panel} onChanged={onChanged} />;

  const by = panel.rotation_by ?? 'browser';
  // Not set here: what the agent last read back, else unturned.
  const shown = panel.rotation ?? (by === 'agent' ? panel.health?.display_transform : null) ?? 'normal';
  const [degrees, flipped] = partsOf(shown);
  const save = (next: ScreenTransform) => {
    if (next === panel.rotation) return;
    void onSave(
      { rotation: next },
      (saved) => t('admin.screen.rotation.saved', { name: isolate(saved.name), turn: turnWords(saved.rotation) }),
      // Undo puts the picture back: on a Pi whose turn was not set here, that
      // is the turn it reported (back to "not set" would leave the glass as is).
      { rotation: panel.rotation ?? (by === 'agent' ? panel.health?.display_transform ?? null : null) },
    );
  };

  return (
    <div className="hda-frow">
      <span className="hda-frow__label">{t('admin.screen.rotation.label')}</span>
      <div className="hda-frow__control">
        <div className="hda-row flex-wrap items-center gap-sm">
          <Segmented<`${Degrees}`>
            label={t('admin.screen.rotation.clockwise')}
            value={String(degrees) as `${Degrees}`}
            options={DEGREES}
            onChange={(value) => save(transformFor(Number(value) as Degrees, flipped))}
          />
          <Check
            label={t('admin.screen.rotation.flip')}
            checked={flipped}
            onChange={(event) => save(transformFor(degrees, event.target.checked))}
          />
          <RotationPreview degrees={degrees} flipped={flipped} label={rotationWords(shown)} />
        </div>
        <p className="hda-frow__from">
          {rotationWords(shown)}{' '}
          {panel.rotation == null && by === 'agent'
            ? `${t('admin.screen.rotation.notSet')} `
            : ''}
          {by === 'agent' ? agentNote(panel) : browserNote(panel)}{' '}
          <HelpLink article="screen-rotation">{t('admin.screen.rotation.help')}</HelpLink>
        </p>
      </div>
    </div>
  );
}

function TabletRotation({ panel, onChanged }: { panel: PanelInfo; onChanged: () => void }) {
  const saved = panel.tablet_display?.orientation ?? 'auto';
  const [orientation, setOrientation] = useState<TabletOrientation>(saved);
  const { status, run } = useAction();
  return (
    <div className="hda-frow">
      <span className="hda-frow__label">{t('admin.screen.rotation.label')}</span>
      <div className="hda-frow__control">
        <div className="hda-row flex-wrap items-center gap-sm">
          <Segmented<TabletOrientation>
            label={t('admin.screen.rotation.label')}
            value={orientation}
            options={ORIENTATIONS.map((value) => ({ value, label: t(`admin.screen.rotation.tablet.${value}`) }))}
            onChange={(value) => {
              const before = orientation;
              setOrientation(value);
              run(t('admin.screen.rotation.saving'), async () => {
                try {
                  await api.tabletDisplay(panel.id, { orientation: value });
                } catch (cause) {
                  setOrientation(before);
                  throw cause;
                }
                onChanged();
                return t('admin.screen.rotation.tablet.saved');
              });
            }}
          />
        </div>
        <Status status={status} />
        <p className="hda-frow__from">
          {t('admin.screen.rotation.tablet.note')}{' '}
          <HelpLink article="screen-rotation">{t('admin.screen.rotation.help')}</HelpLink>
        </p>
      </div>
    </div>
  );
}
