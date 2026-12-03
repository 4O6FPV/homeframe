/**
 * View as panel (#120): the real runtime, at a device's size, at any phase of
 * the day — the board as that screen would draw it.
 */

import { useEffect, useRef, useState } from 'react';
import { type DashboardSummary } from '../api';
import { Button, Id, Segmented } from './ui/ad';
import type { DeviceProfile } from '../types';
import { isolate } from '../../src/core/format.js';
import { withBase } from '../lib/base';

export function ViewAsPanel({
  dashboard,
  profile,
  onClose,
  as,
  asLabel,
}: {
  dashboard: Pick<DashboardSummary, 'id' | 'name'>;
  profile: DeviceProfile | undefined;
  onClose: () => void;
  /** Preview as (docs/PERMISSIONS.md): a profile (`kid`) or a screen (`panel:kitchen`). */
  as?: string;
  /** What `as` is, in words, for the bar ("as a kid would see it"). */
  asLabel?: string;
}) {
  const [phase, setPhase] = useState<'day' | 'evening' | 'night'>('day');
  const width = profile?.width ?? 1920;
  const height = profile?.height ?? 1080;
  // Fit the device into the window with honest pixels — scaled, never reflowed.
  const [viewport, setViewport] = useState({ w: window.innerWidth, h: window.innerHeight });
  useEffect(() => {
    const onResize = () => setViewport({ w: window.innerWidth, h: window.innerHeight });
    window.addEventListener('resize', onResize);
    return () => window.removeEventListener('resize', onResize);
  }, []);
  const scale = Math.min(1, (viewport.w - 120) / width, (viewport.h - 160) / height);
  /* Escape leaves, as `role="dialog"` promises. Focus starts on the bar (its
   * first Tab stop is the phase group) rather than being marooned behind the
   * iframe. */
  const barRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    barRef.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  return (
    <div className="fixed inset-0 z-(--z-modal) grid grid-rows-[auto_minmax(0,1fr)] bg-(--color-scrim)" role="dialog" aria-modal="true" aria-label={`${isolate(dashboard.name)} as its panel`}>
      <div className="flex min-h-15 flex-wrap items-center gap-x-md gap-y-xs border-b border-rule bg-paper-2 px-xl py-xs text-ink focus-visible:outline-none max-[720px]:px-md [&_.hda-segmented]:ms-auto" ref={barRef} tabIndex={-1}>
        <strong className="text-md font-[650] tracking-(--tracking-display) font-(family-name:--font-display)" dir="auto">{dashboard.name}</strong>
        <Id>{width}×{height}</Id>
        {asLabel ? <span className="text-sm text-ink-2" dir="auto">{asLabel}</span> : null}
        <Segmented
          label="Phase"
          value={phase}
          onChange={setPhase}
          options={[
            { value: 'day', label: 'day' },
            { value: 'evening', label: 'evening' },
            { value: 'night', label: 'night' },
          ]}
        />
        <Button variant="quiet" onClick={onClose}>Close</Button>
      </div>
      <div className="grid [place-content:safe_center] overflow-auto px-xl pt-lg pb-xl max-[720px]:px-md">
        {/* Sized to width × scale, so the scroll area matches what is visible. */}
        <div className="overflow-hidden rounded-(--radius-chip) border border-rule bg-paper" style={{ width: width * scale, height: height * scale }}>
          {/* Scaled from the corner the box starts at: right to left an over-wide
              iframe lines up with the box's right edge, so it scales from there. */}
          <iframe
            key={phase}
            className="origin-top-left rtl:origin-top-right"
            title={`${isolate(dashboard.name)} at ${phase}`}
            src={withBase(`/dashboards/${encodeURIComponent(dashboard.id)}?phase=${phase}${as ? `&as=${encodeURIComponent(as)}` : ''}`)}
            style={{ width, height, transform: `scale(${scale})`, border: 0 }}
          />
        </div>
      </div>
    </div>
  );
}

/** No session: one sentence and the way in. The builder is behind the sign-in, not beside it. */
