/**
 * Who sees this board — the dashboard's audience table (#75).
 *
 * Edits `dashboard.presence_rules` through the same patch → dirty → Save →
 * Publish contract as every other dashboard field: nothing here talks to the
 * API to *write*, so a half-built rule cannot reach a wall (rules live on the
 * published record and take effect at publish).
 *
 * The precedence is document order — the first matching row wins — so the
 * editor's one structural feature is reordering, and the copy says the rule
 * out loud rather than leaving it to be discovered on a wall.
 *
 * People are offered from HA's own `person.*` list (via the people API), not
 * typed: a selector that silently never matches is a board that silently
 * never switches, and free-typed entity ids are how that happens.
 *
 * It is a table because it is one: a row per rule, in precedence order, with
 * the rule said in words and its conditions beside it.
 */

import { useEffect, useState } from 'react';

import { api, type DashboardSummary, type PersonInfo } from '../api';
import { isWindowBoard } from '../lib/boards';
import type { Dashboard, HouseholdShape, NetworkSide, PresenceRule } from '../types';
import { Section } from './Shell';
import { Button, Check, Select, Table } from './ui/ad';
import { isolate } from '../../src/core/format.js';
import { t } from '../../src/core/i18n.js';

const HOUSEHOLDS: { value: HouseholdShape | ''; label: string }[] = [
  { value: '', label: 'Any household' },
  { value: 'anyone_home', label: 'Someone is home' },
  { value: 'nobody_home', label: 'Nobody is home' },
  { value: 'everyone_home', label: 'Everyone is home' },
];

const NETWORKS: { value: NetworkSide | ''; label: string }[] = [
  { value: '', label: 'Any network' },
  { value: 'local', label: 'On the home network' },
  { value: 'remote', label: 'Away from home' },
];

/** Where one person sits in a rule: unconstrained, must-be-home, must-be-away. */
type PersonStance = 'any' | 'home' | 'away';

function stanceOf(rule: PresenceRule, entityId: string): PersonStance {
  if ((rule.when.persons_home ?? []).includes(entityId)) return 'home';
  if ((rule.when.persons_away ?? []).includes(entityId)) return 'away';
  return 'any';
}

function withStance(rule: PresenceRule, entityId: string, stance: PersonStance): PresenceRule {
  const home = (rule.when.persons_home ?? []).filter((p) => p !== entityId);
  const away = (rule.when.persons_away ?? []).filter((p) => p !== entityId);
  if (stance === 'home') home.push(entityId);
  if (stance === 'away') away.push(entityId);
  return { ...rule, when: { ...rule.when, persons_home: home, persons_away: away } };
}

function summarise(rule: PresenceRule, people: PersonInfo[]): string {
  const parts: string[] = [];
  const name = (entityId: string) =>
    people.find((p) => p.entity_id === entityId)?.name ?? entityId;
  if (rule.when.viewer) parts.push(`${isolate(name(rule.when.viewer))} is asking`);
  if (rule.when.viewer_home === true) parts.push('the asker is home');
  if (rule.when.viewer_home === false) parts.push('the asker is away');
  for (const p of rule.when.persons_home ?? []) parts.push(`${isolate(name(p))} home`);
  for (const p of rule.when.persons_away ?? []) parts.push(`${isolate(name(p))} away`);
  const household = HOUSEHOLDS.find((h) => h.value === (rule.when.household ?? ''));
  if (household && household.value) parts.push(household.label.toLowerCase());
  const network = NETWORKS.find((n) => n.value === (rule.when.network ?? ''));
  if (network && network.value) parts.push(network.label.toLowerCase());
  return parts.length ? `When ${parts.join(' and ')}` : 'Always (a default row)';
}

/** A small labeled select inside a rule's "when" cell. The label is the accessible name. */
function When({
  caption,
  children,
}: {
  caption: string;
  children: React.ReactNode;
}) {
  return (
    <span className="grid min-w-0 gap-0.5">
      <span className="text-(length:--text-cap) font-semibold text-ink-2" aria-hidden="true">{caption}</span>
      {children}
    </span>
  );
}

function Row({
  rule,
  index,
  count,
  people,
  boards,
  ownId,
  networkReady,
  onChange,
  onMove,
  onRemove,
}: {
  rule: PresenceRule;
  index: number;
  count: number;
  people: PersonInfo[];
  boards: DashboardSummary[];
  ownId: string;
  /** Whether the server can classify home/away at all — null while unknown. */
  networkReady: boolean | null;
  onChange: (next: PresenceRule) => void;
  onMove: (direction: -1 | 1) => void;
  onRemove: () => void;
}) {
  const patchWhen = (fields: Partial<PresenceRule['when']>) =>
    onChange({ ...rule, when: { ...rule.when, ...fields } });

  return (
    <tr data-testid={`presence-rule-${index}`} className={rule.enabled === false ? 'is-off' : undefined}>
      <td className="hda-num hda-table__hug text-ink-2">
        {/* Off keeps the rule and its place in the order, so it can come back. */}
        <span className="inline-flex items-center gap-2xs">
          <Check
            checked={rule.enabled !== false}
            aria-label={`Rule ${index + 1} on`}
            label={<span className="hda-sr-only">On</span>}
            onChange={(event) => onChange({ ...rule, enabled: event.target.checked })}
          />
          {index + 1}
        </span>
      </td>
      <td className="min-w-36">
        <Select
          className="hda-input--sm"
          value={rule.dashboard_id}
          aria-label={`Rule ${index + 1} serves`}
          onChange={(event) => onChange({ ...rule, dashboard_id: event.target.value })}
        >
          {boards.map((board) => (
            <option
              key={board.id}
              value={board.id}
              // A never-published target is skipped by the server so a rule
              // cannot blank a wall, and a retired grid board is one no screen
              // can show; disabling them here says why up front.
              disabled={(!board.published || !isWindowBoard(board)) && board.id !== rule.dashboard_id}
            >
              {board.name}
              {board.id === ownId ? ' (this board)' : ''}
              {!isWindowBoard(board) ? ' — retired grid board' : !board.published ? ' — not published yet' : ''}
            </option>
          ))}
        </Select>
      </td>
      <td className="min-w-56">
        <p className="mt-0 mb-xs text-sm text-ink">{summarise(rule, people)}</p>
        <div className="grid grid-cols-[repeat(auto-fill,minmax(8rem,1fr))] gap-xs">
          <When caption="Household">
            <Select
              className="hda-input--sm"
              value={rule.when.household ?? ''}
              aria-label={`Rule ${index + 1} household`}
              onChange={(event) =>
                patchWhen({ household: (event.target.value || null) as HouseholdShape | null })
              }
            >
              {HOUSEHOLDS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </Select>
          </When>

          {people.map((person) => (
            <When caption={person.name} key={person.entity_id}>
              <Select
                className="hda-input--sm"
                value={stanceOf(rule, person.entity_id)}
                aria-label={`Rule ${index + 1}: ${isolate(person.name)}`}
                onChange={(event) =>
                  onChange(withStance(rule, person.entity_id, event.target.value as PersonStance))
                }
              >
                <option value="any">Either way</option>
                <option value="home">Must be home</option>
                <option value="away">Must be away</option>
              </Select>
            </When>
          ))}

          <When caption="Who is asking">
            <Select
              className="hda-input--sm"
              value={rule.when.viewer ?? ''}
              aria-label={`Rule ${index + 1} viewer`}
              onChange={(event) => patchWhen({ viewer: event.target.value || null })}
            >
              <option value="">Anyone</option>
              {people.map((person) => (
                <option key={person.entity_id} value={person.entity_id}>
                  {t('admin.presence.signedIn', { name: person.name })}
                </option>
              ))}
            </Select>
          </When>

          <When caption="The asker is">
            <Select
              className="hda-input--sm"
              value={rule.when.viewer_home === true ? 'home' : rule.when.viewer_home === false ? 'away' : ''}
              aria-label={`Rule ${index + 1} asker presence`}
              onChange={(event) =>
                patchWhen({
                  viewer_home:
                    event.target.value === '' ? null : event.target.value === 'home',
                })
              }
            >
              <option value="">Anywhere</option>
              <option value="home">Home</option>
              <option value="away">Away</option>
            </Select>
          </When>

          <When caption="Network">
            <Select
              className="hda-input--sm"
              value={rule.when.network ?? ''}
              aria-label={`Rule ${index + 1} network`}
              onChange={(event) =>
                patchWhen({ network: (event.target.value || null) as NetworkSide | null })
              }
            >
              {NETWORKS.map((option) => (
                <option
                  key={option.value}
                  value={option.value}
                  // Home/away can only be told apart when the server has a trusted
                  // LAN configured. Without it these silently never match, so they
                  // are disabled — unless one is already set on this rule, which
                  // stays selectable so it can be changed or cleared.
                  disabled={
                    networkReady === false &&
                    option.value !== '' &&
                    option.value !== (rule.when.network ?? '')
                  }
                >
                  {option.label}
                </option>
              ))}
            </Select>
          </When>
        </div>
        {networkReady === false && (
          <p className="mt-xs mb-0 text-(length:--text-cap) text-alert">
            Home and away need your home network first. <a href="#/settings/network">Set home network</a>
          </p>
        )}
      </td>
      <td className="hda-table__hug">
        <div className="hda-table__actions">
          <Button
            size="tiny"
            icon
            variant="quiet"
            aria-label={`Move rule ${index + 1} up`}
            disabled={index === 0}
            onClick={() => onMove(-1)}
          >
            ↑
          </Button>
          <Button
            size="tiny"
            icon
            variant="quiet"
            aria-label={`Move rule ${index + 1} down`}
            disabled={index === count - 1}
            onClick={() => onMove(1)}
          >
            ↓
          </Button>
          <Button
            size="tiny"
            variant="danger"
            aria-label={`Remove rule ${index + 1}`}
            onClick={onRemove}
          >
            Remove
          </Button>
        </div>
      </td>
    </tr>
  );
}

export function PresenceRules({
  dashboard,
  onChange,
}: {
  dashboard: Dashboard;
  onChange: (patch: Partial<Dashboard>) => void;
}) {
  const [people, setPeople] = useState<PersonInfo[]>([]);
  const [boards, setBoards] = useState<DashboardSummary[]>([]);
  // null until the access record answers. Unknown is treated as "allowed" so a
  // transient failure never grays out a control that in fact works — the gate
  // only trips on a definite `false`.
  const [networkReady, setNetworkReady] = useState<boolean | null>(null);

  useEffect(() => {
    // Quiet on failure, like every picker in this sheet: the rules already on
    // the record still render (ids instead of names), and an error banner
    // over a working editor is worse than a plain one.
    api.listPeople().then((body) => setPeople(body.people)).catch(() => {});
    api.listDashboards().then((body) => setBoards(body.dashboards)).catch(() => {});
    // Whether the home/away conditions can ever match: they classify by trusted
    // LAN, and with no CIDR configured on the server they never do.
    api.getAccess().then((body) => setNetworkReady(body.local_network_configured)).catch(() => {});
  }, []);

  const rules = dashboard.presence_rules ?? [];
  const setRules = (next: PresenceRule[]) => onChange({ presence_rules: next });

  const addRule = () => {
    // Seeded pointing at this board: harmless until edited, and every select
    // starts on an honest value rather than an empty string the server
    // would refuse.
    setRules([...rules, { enabled: true, when: {}, dashboard_id: dashboard.id }]);
  };

  const move = (index: number, direction: -1 | 1) => {
    const next = [...rules];
    const [row] = next.splice(index, 1);
    if (row === undefined) return;
    next.splice(index + direction, 0, row);
    setRules(next);
  };

  return (
    <Section
      className="hda-section--pane"
      title="Who sees this board"
      hint={
        rules.length === 0
          ? 'Everyone assigned this board sees this board. Add a rule to serve someone — or some state of the house — a different one.'
          : 'Checked top to bottom; the first matching rule wins, so put the specific row above the general one. Takes effect when this board is published.'
      }
      actions={
        <Button size="sm" onClick={addRule}>
          Add rule
        </Button>
      }
    >
      {rules.length > 0 && (
        <Table className="[&_td]:align-top">
          <thead>
            <tr>
              <th scope="col" className="hda-num">#</th>
              <th scope="col">Serve</th>
              <th scope="col">When</th>
              <th scope="col"><span className="hda-sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            {rules.map((rule, index) => (
              <Row
                // Index-keyed on purpose: rows have no identity of their own and
                // reordering is explicit, so the index is the identity.
                key={index}
                rule={rule}
                index={index}
                count={rules.length}
                people={people}
                boards={boards}
                ownId={dashboard.id}
                networkReady={networkReady}
                onChange={(next) => setRules(rules.map((r, i) => (i === index ? next : r)))}
                onMove={(direction) => move(index, direction)}
                onRemove={() => setRules(rules.filter((_, i) => i !== index))}
              />
            ))}
          </tbody>
        </Table>
      )}
    </Section>
  );
}
