import { Button, Input, Select } from '../ui/ad';
import type { RuleCondition } from '../../api';
import { EntityPicker } from '../EntityPicker';

/** One line while there is room: the fields, then the remove. */
const ROW =
  'grid items-end gap-xs grid-cols-[minmax(12rem,1fr)_auto_minmax(6rem,10rem)_auto] max-[720px]:grid-cols-1 [&_.hda-select]:w-auto';

/**
 * The optional "only when" gates — kept plain: an entity is, or is not, a
 * value; or the time is inside a window (a morning preset's "05:00 to 10:00").
 * Rows are keyed by their place in the whole list, so editing one never
 * edits a condition of the other kind.
 */
export function ConditionRows({
  conditions,
  onChange,
}: {
  conditions: RuleCondition[];
  onChange: (conditions: RuleCondition[]) => void;
}) {
  const update = (index: number, next: RuleCondition) =>
    onChange(conditions.map((c, i) => (i === index ? next : c)));
  const remove = (index: number) => onChange(conditions.filter((_, i) => i !== index));

  return (
    <div className="grid gap-xs">
      <span className="hda-field__label">Only when — optional extra gates</span>
      {conditions.map((condition, index) => {
        if (condition.type === 'time_window') {
          return (
            <div className={ROW} key={index}>
              <Input
                type="time"
                aria-label={`Condition ${index + 1} from`}
                value={condition.after ?? ''}
                onChange={(event) => update(index, { ...condition, after: event.target.value || null })}
              />
              <span className="hda-dim self-center">until</span>
              <Input
                type="time"
                aria-label={`Condition ${index + 1} until`}
                value={condition.before ?? ''}
                onChange={(event) => update(index, { ...condition, before: event.target.value || null })}
              />
              <Button size="tiny" variant="quiet" aria-label={`Remove condition ${index + 1}`} onClick={() => remove(index)}>
                Remove
              </Button>
            </div>
          );
        }
        if (condition.type !== 'entity_state') return null;
        const isNot = condition.state_not !== undefined && condition.state_not !== null;
        return (
          // A picker, a comparison, a value and a remove.
          <div className={ROW} key={index}>
            <EntityPicker
              label=""
              value={condition.entity_id ?? null}
              onChange={(entityId) => update(index, { ...condition, entity_id: entityId })}
            />
            <Select
              aria-label={`Condition ${index + 1} comparison`}
              value={isNot ? 'is_not' : 'is'}
              onChange={(event) => {
                const value = condition.state ?? condition.state_not ?? '';
                update(
                  index,
                  event.target.value === 'is_not'
                    ? { ...condition, state: null, state_not: value }
                    : { ...condition, state: value, state_not: null },
                );
              }}
            >
              <option value="is">is</option>
              <option value="is_not">is not</option>
            </Select>
            <Input
              type="text"
              mono
              aria-label={`Condition ${index + 1} value`}
              placeholder="home"
              value={condition.state ?? condition.state_not ?? ''}
              onChange={(event) => {
                const value = event.target.value;
                update(
                  index,
                  isNot
                    ? { ...condition, state_not: value, state: null }
                    : { ...condition, state: value, state_not: null },
                );
              }}
            />
            <Button size="tiny" variant="quiet" aria-label={`Remove condition ${index + 1}`} onClick={() => remove(index)}>
              Remove
            </Button>
          </div>
        );
      })}
      <div className="hda-row gap-xs">
        <Button
          size="sm"
          onClick={() =>
            onChange([...conditions, { type: 'entity_state', entity_id: null, state: '' }])
          }
        >
          Add a condition
        </Button>
        <Button
          size="sm"
          onClick={() =>
            onChange([...conditions, { type: 'time_window', after: '05:00', before: '10:00' }])
          }
        >
          Add a time window
        </Button>
      </div>
    </div>
  );
}
