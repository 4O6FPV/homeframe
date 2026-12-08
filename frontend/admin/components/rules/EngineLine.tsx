import { Chip } from '../ui/ad';
import type { RuleEngineStatus } from '../../api';
import { DecisionLine } from './RuleHistory';
import { t } from '../../../src/core/i18n.js';

/** The engine line: a chip, a sentence, the numbers as chips. */
const ENGINE_LINE = 'm-0 flex flex-wrap items-center gap-sm text-base text-ink tabular-nums';

/**
 * The engine's own read-out, not a count of the list. A sentence for the
 * shape of things and chips for the numbers — only the fields the status
 * endpoint actually reports (`RuleEngineStatus`), nothing invented — and
 * under them its latest decisions with their reasons, so "it didn't show"
 * has an answer here: held back by the cooldown, by a recognized face, by
 * nobody being in a room with a screen on.
 */
export function EngineLine({
  status,
  names = {},
}: {
  status: RuleEngineStatus | null;
  /** Rule id → name, for the decisions. */
  names?: Record<string, string>;
}) {
  if (!status) {
    return (
      <p className={ENGINE_LINE} data-testid="engine-status">
        <Chip tone="idle">unreachable</Chip>
        <span className="hda-dim">Engine status unavailable — the panels bus could not be asked.</span>
      </p>
    );
  }
  const rules = `${status.rules_loaded} ${status.rules_loaded === 1 ? 'rule' : 'rules'} loaded`;
  const fired = `reacted ${status.fired} ${status.fired === 1 ? 'time' : 'times'}`;
  const screens = `${status.connected_panels.length} ${
    status.connected_panels.length === 1 ? 'screen' : 'screens'
  } connected`;
  const recent = status.recent ?? [];
  return (
    <div className="grid gap-sm">
      <div className={ENGINE_LINE} data-testid="engine-status">
        <Chip tone="live">running</Chip>
        <span>
          {t('admin.engine.running', { rules })}
        </span>
        <span className="hda-chips">
          <Chip tone="plain">{fired}</Chip>
          {status.suppressed ? <Chip tone="plain">{t('admin.engine.heldBack', { count: status.suppressed })}</Chip> : null}
          <Chip tone={status.connected_panels.length ? 'ok' : 'idle'}>{screens}</Chip>
        </span>
      </div>
      {recent.length ? (
        <ul className="m-0 grid list-none gap-2xs p-0" data-testid="engine-recent">
          {recent.map((decision, index) => (
            <DecisionLine
              key={`${decision.at}-${index}`}
              decision={decision}
              name={names[decision.rule_id] ?? decision.rule_id}
            />
          ))}
        </ul>
      ) : null}
    </div>
  );
}
