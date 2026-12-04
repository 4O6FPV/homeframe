/**
 * The signature move (ADMIN-UX-PLAN §10.3): the device frame. Every place that
 * shows "what a screen shows" draws that device's silhouette at its true
 * aspect with the real runtime inside: a read-only iframe of the board at the
 * device's own CSS size, scaled down, never reflowed. A stage strip under it
 * pins the runtime's phase (Day · Evening · Night) through the runtime's own
 * preview lever (`?phase=`, honored only for a signed-in admin, core/theme.js).
 *
 * The iframe is lazy and titled; the frame is the one component the screen
 * page, the board editor, the theme gallery and the import preview all use.
 *
 * With `theme`, the board wears that theme rather than the house's (the
 * runtime's `?theme=` pin, runtime/preview-theme.js), and the stage moves by a
 * message to the framed page instead of a reload, so switching Day to Night
 * across a gallery is instant. `theme="draft"` with `draft` wears an unsaved
 * theme: the compiled draft is posted to the frame, same origin only.
 */

import { useCallback, useEffect, useRef, useState } from 'react';

import type { CompiledTheme } from '../../api/themes';
import type { Arrange } from '../../types';
import { withBase } from '../../lib/base';

export type DeviceKind = 'wall' | 'tablet' | 'tv' | 'phone' | 'browser' | 'eink';
/** `resting` only with a theme: the runtime rests on a message, not a URL. */
export type Stage = 'day' | 'evening' | 'night' | 'resting';

const PREVIEW_MESSAGE = 'homeframe:preview';
const READY_MESSAGE = 'homeframe:preview-ready';

const DEFAULT_SIZE: Record<DeviceKind, [number, number]> = {
  wall: [1920, 1080], browser: [1920, 1080], tv: [1920, 1080],
  tablet: [1280, 800], phone: [393, 852], eink: [800, 480],
};

export function DevicePreview({ boardId, kind, width, height, stage = 'day', title, state, query, theme, draft, arrange }: {
  /** The board it shows; null draws the empty glass ("shows nothing yet"). */
  boardId: string | null;
  kind: DeviceKind;
  /** The device's CSS size, when it has said; otherwise its kind's usual size. */
  width?: number;
  height?: number;
  stage?: Stage;
  /** What the frame is, for a screen reader: "Hall screen, showing Kitchen's board". */
  title: string;
  /** offline: the glass is dark, with no board drawn. */
  state?: 'offline';
  /** More preview pins for the runtime (runtime/preview-pins.js): the morning
   *  brief's editor shows `{ morning: '1', person }` at any hour. */
  query?: Record<string, string>;
  /** A theme to wear instead of the house's: a theme id, or `draft` with `draft`. */
  theme?: string;
  /** The unsaved theme, compiled (`/api/themes/check`), for `theme="draft"`. */
  draft?: CompiledTheme | null;
  /** Arrange mode's unsaved arrangement (#121), posted to a `?draft=1&arrange=draft`
   *  frame as it changes (runtime/preview-arrange.js); null for none. */
  arrange?: Arrange | null;
}) {
  const themeDevice = kind === 'tv' || kind === 'phone' ? kind : 'wall';
  const pins = theme ? { theme, device: themeDevice } : null;
  // A themed frame keeps its first stage in the URL and moves by message after.
  const [firstStage] = useState(stage);
  const urlStage = theme ? firstStage : stage;
  const extra = new URLSearchParams({
    ...(query ?? {}),
    ...(pins ?? {}),
    ...(theme && urlStage === 'resting' ? { rest: '1' } : {}),
  }).toString();
  const urlPhase = urlStage === 'resting' ? 'day' : urlStage;
  const [w, h] = width && height ? [width, height] : DEFAULT_SIZE[kind];
  const frame = useRef<HTMLIFrameElement | null>(null);
  const post = useCallback((message: Record<string, unknown>) => {
    frame.current?.contentWindow?.postMessage({ type: PREVIEW_MESSAGE, ...message }, window.location.origin);
  }, []);
  const latest = useRef({ stage, draft });
  latest.current = { stage, draft };
  const tell = useCallback(() => {
    const now = latest.current;
    post({
      ...(now.stage === 'resting' ? { rest: true } : { phase: now.stage, rest: false }),
      ...(theme === 'draft' && now.draft ? { theme: now.draft } : {}),
    });
  }, [post, theme]);
  // The arrangement being edited, told to the frame when it can hear and on each change.
  const arranging = arrange !== undefined;
  const latestArrange = useRef(arrange);
  latestArrange.current = arrange;
  const tellArrange = useCallback(() => post({ arrange: latestArrange.current ?? null }), [post]);
  // The framed page says when it can hear; it is told the stage and the draft then and on each change.
  useEffect(() => {
    if (!theme && !arranging) return undefined;
    const onMessage = (event: MessageEvent) => {
      if (event.source !== frame.current?.contentWindow || event.origin !== window.location.origin) return;
      if ((event.data as { type?: string } | null)?.type !== READY_MESSAGE) return;
      if (theme) tell();
      if (arranging) tellArrange();
    };
    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, [theme, tell, arranging, tellArrange]);
  useEffect(() => { if (theme) tell(); }, [theme, stage, draft, tell]);
  useEffect(() => { if (arranging) tellArrange(); }, [arranging, arrange, tellArrange]);
  const glass = useRef<HTMLDivElement | null>(null);
  const [scale, setScale] = useState(0.2);
  useEffect(() => {
    const el = glass.current;
    if (!el) return undefined;
    const fit = () => setScale(el.clientWidth / w || 0.2);
    fit();
    if (typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(fit);
    observer.observe(el);
    return () => observer.disconnect();
  }, [w]);
  const frameKind = kind === 'browser' ? 'wall' : kind;
  return (
    <figure className={`hda-dev hda-dev--${frameKind}`} data-state={state} aria-label={title}>
      <div className="hda-dev__body">
        <div className="hda-dev__glass" ref={glass} style={{ aspectRatio: `${w} / ${h}` }}>
          {boardId && state !== 'offline' ? (
            <iframe
              key={`${boardId}-${urlStage}-${extra}`}
              ref={frame}
              title={title}
              loading="lazy"
              tabIndex={-1}
              src={withBase(`/dashboards/${encodeURIComponent(boardId)}?phase=${urlPhase}${extra ? `&${extra}` : ''}`)}
              style={{ width: w, height: h, transform: `scale(${scale})` }}
            />
          ) : null}
        </div>
      </div>
    </figure>
  );
}

const STAGES: Array<{ value: Stage; label: string }> = [
  { value: 'day', label: 'Day' },
  { value: 'evening', label: 'Evening' },
  { value: 'night', label: 'Night' },
  { value: 'resting', label: 'Resting' },
];

/** Under a device frame: the house's day, one press per stage. `resting`
 *  only where the frame wears a theme (DevicePreview's `theme`). */
export function StageStrip({ value, onChange, label, resting = false }: {
  value: Stage; onChange: (stage: Stage) => void; label: string; resting?: boolean;
}) {
  return (
    <div className="hda-stages" data-count={resting ? 4 : 3} role="group" aria-label={label}>
      {STAGES.filter((stage) => resting || stage.value !== 'resting').map((stage) => (
        <button key={stage.value} type="button" aria-pressed={value === stage.value} onClick={() => onChange(stage.value)}>
          {stage.label}
        </button>
      ))}
    </div>
  );
}
