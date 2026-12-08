/**
 * One step of a step-by-step guide (Add a TV, Add a wall screen): "Step n of
 * m", a short heading, a few numbered lines with the exact names the device's
 * own menus use, its controls, then Back/Next. Shared so the two guides read
 * as one voice.
 */

import type { ReactNode } from 'react';

import { Button } from '../ui/ad';
import { t } from '../../../src/core/i18n.js';

export function GuideStep({ number, total, labelId, title, lines, children, back, next, nextLabel = 'Next', nextDisabled }: {
  number: number;
  total: number;
  /** The heading's id, which the step's group is labeled by. */
  labelId: string;
  title: string;
  lines?: ReactNode[];
  children?: ReactNode;
  back?: () => void;
  next?: () => void;
  nextLabel?: string;
  nextDisabled?: boolean;
}) {
  return (
    <div className="hda-stack" role="group" aria-labelledby={labelId}>
      <div className="grid gap-2xs">
        <p className="hda-dim hda-small m-0">{t('admin.guide.stepOf', { number, total })}</p>
        <h3 className="hda-h3 m-0" id={labelId}>{title}</h3>
      </div>
      {lines && lines.length > 0 && (
        <ol className="m-0 grid gap-2xs ps-[1.4em] text-sm text-ink-2 [overflow-wrap:anywhere]">
          {lines.map((line, index) => <li key={index}>{line}</li>)}
        </ol>
      )}
      {children}
      {(back || next) && (
        <div className="hda-row">
          {back && <Button variant="quiet" onClick={back}>Back</Button>}
          {next && <Button variant="primary" disabled={nextDisabled} onClick={next}>{nextLabel}</Button>}
        </div>
      )}
    </div>
  );
}

/** An on-screen name, the way the device (or the program) spells it. */
export const On = ({ children }: { children: ReactNode }) => <strong className="text-ink">{children}</strong>;
