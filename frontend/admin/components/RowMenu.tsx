/**
 * A row's occasional actions, behind one "More" button.
 *
 * A list row keeps its everyday actions as buttons and puts the rest — tokens,
 * installs, removal, one-off commands — here, so a row is one line of buttons
 * at any width instead of a column of them.
 */

import { Button } from './ui/ad';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from './ui/dropdown-menu';
import { isolate } from '../../src/core/format.js';

export interface RowAction {
  label: string;
  onSelect: () => void;
  disabled?: boolean;
  /** Destructive actions are set apart at the bottom, in the alert colour. */
  danger?: boolean;
}

export function RowMenu({ name, actions }: { name: string; actions: RowAction[] }) {
  const plain = actions.filter((action) => !action.danger);
  const danger = actions.filter((action) => action.danger);
  const item = (action: RowAction) => (
    <DropdownMenuItem
      key={action.label}
      variant={action.danger ? 'destructive' : 'default'}
      disabled={action.disabled}
      onSelect={action.onSelect}
    >
      {action.label}
    </DropdownMenuItem>
  );
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button size="tiny" aria-label={`More for ${isolate(name)}`}>More…</Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {plain.map(item)}
        {plain.length > 0 && danger.length > 0 && <DropdownMenuSeparator />}
        {danger.map(item)}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
