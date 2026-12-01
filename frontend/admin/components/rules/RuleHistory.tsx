import { useEffect, useState } from 'react';

import { Chip } from '../ui/ad';
import { api, type RuleDecision } from '../../api';
import { formatLocale } from '../../../src/core/i18n.js';

/** "4:05 PM" from the server's Unix seconds, in the browser's local time. */
export function decisionTime(at: number): string {
  return new Date(at * 1000).toLocaleTimeString(formatLocale(), { hour: 'numeric', minute: '2-digit' });
}

/** One decision: when, fired or held back, and why — the server's sentence as it is. */
export function DecisionLine({ decision, name }: { decision: RuleDecision; name?: string }) {
  return (
    <li className="flex flex-wrap items-baseline gap-sm" data-testid="rule-decision">
      <span className="hda-dim tabular-nums">{decisionTime(decision.at)}</span>
      <Chip tone={decision.outcome === 'fired' ? 'ok' : 'plain'}>
        {decision.outcome === 'fired' ? 'did it' : 'held back'}
      </Chip>
      {name ? <b dir="auto">{name}</b> : null}
      <span>{decision.reason}</span>
    </li>
  );
}

/**
 * A rule's latest decisions (GET /api/rules/{id}/history), newest first: the
 * answer to "why didn't it show?" without reading a log. In memory on the
 * server, so a restart starts it empty.
 */
export function RuleHistory({ ruleId }: { ruleId: string }) {
  const [history, setHistory] = useState<RuleDecision[] | null>(null);

  useEffect(() => {
    let live = true;
    api.ruleHistory(ruleId)
      .then((body) => { if (live) setHistory(body.history); })
      .catch(() => { if (live) setHistory(null); });
    return () => { live = false; };
  }, [ruleId]);

  if (history === null) return null;
  return (
    <div className="grid gap-xs" data-testid="rule-history">
      <span className="hda-field__label">Lately</span>
      {history.length ? (
        <ul className="m-0 grid list-none gap-2xs p-0">
          {history.slice(0, 10).map((decision, index) => (
            <DecisionLine key={`${decision.at}-${index}`} decision={decision} />
          ))}
        </ul>
      ) : (
        <p className="hda-field__hint">Nothing yet — it has not been set off since the server started.</p>
      )}
    </div>
  );
}
