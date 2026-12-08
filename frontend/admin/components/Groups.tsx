/**
 * Groups — the unit of control.
 *
 * The screen opens with the answer already on it. Home Assistant's areas
 * describe the house, so "Kitchen lights" and "Living Room blinds" are offered
 * before anybody has typed anything, and the first action is accepting them
 * rather than building them. On a real house that is seventeen groups derived
 * from thirteen areas — an afternoon of clicking that nobody has to do.
 *
 * The rule that keeps it from being annoying: a suggestion is only ever offered
 * for a group that does not exist yet, and accepting never overwrites. Somebody
 * who takes the hallway lamp out of "kitchen lights" must not find it back the
 * next morning.
 *
 * The row is the shared NamedRow (Rooms uses it too). Never style it with an
 * `.hd-group*` class: the runtime owns `.hd-group__count` for the entity-group
 * tile's readout, and reusing it once put the editor's count forty-six pixels
 * above its own row.
 */

import { goTo } from '../lib/utils';
import { useCallback, useEffect, useState } from 'react';

import { api, ApiError, type GroupInfo } from '../api';
import { slugify } from '../lib/ids';
import { Button, Chip, Empty, EmptyState, Field, Input, Select, Status, Table } from './ui/ad';
import { AddRow, NamedList, NamedRow, RowDrawer } from './NamedRow';
import { Section } from './Shell';
import { EntityPicker } from './EntityPicker';
import { confirmDialog } from './ui/confirm';
import { isolate } from '../../src/core/format.js';
import { t } from '../../src/core/i18n.js';

type Feedback = { tone: 'ok' | 'error'; message: string } | null;

/** What a mixed group's one card can be told to act as. */
const ACTS_AS = ['light', 'switch', 'fan', 'cover', 'media_player', 'climate'];

/** A `group:` member is a nested group; the arrow says so without the prefix. */
function memberLabel(member: string): string {
  return member.startsWith('group:') ? `↳ ${member.slice(6)}` : member;
}

function GroupRow({
  group,
  onSaved,
  onDeleted,
  onStatus,
}: {
  group: GroupInfo;
  onSaved: (next: GroupInfo) => void;
  onDeleted: (id: string) => void;
  onStatus: (status: Feedback) => void;
}) {
  const [open, setOpen] = useState(false);

  // PATCH, not PUT: a rename or a member change must not reset what else the
  // group carries (its domain, its icon).
  async function patch(change: { name?: string; members?: string[]; domain?: string | null }): Promise<boolean> {
    try {
      onSaved(await api.patchGroup(group.id, change));
      return true;
    } catch (error) {
      onStatus({ tone: 'error', message: (error as ApiError).message });
      return false;
    }
  }
  const save = (members: string[]) => void patch({ members });

  async function rename(name: string): Promise<boolean> {
    const saved = await patch({ name });
    if (saved) onStatus({ tone: 'ok', message: `Renamed to ${isolate(name)}.` });
    return saved;
  }

  return (
    <NamedRow
      id={group.id}
      name={group.name}
      onRename={rename}
      holds={<>
          <Chip tone={group.resolved_domain ? 'accent' : 'idle'}>{group.resolved_domain ?? 'mixed'}</Chip>
          <span className="hda-num hda-small text-start text-ink-2">
            {group.member_count} {group.member_count === 1 ? 'entity' : 'entities'}
          </span>
          {group.members.slice(0, 4).map((member) => (
            <Chip key={member} mono tone="plain"><bdi>{memberLabel(member)}</bdi></Chip>
          ))}
          {group.members.length > 4 && (
            <span className="hda-dim hda-small">{t('admin.groups.more', { count: group.members.length - 4 })}</span>
          )}
      </>}
      actions={<>
          <Button
            size="tiny"
            aria-expanded={open}
            aria-pressed={open}
            onClick={() => setOpen((current) => !current)}
          >
            {open ? 'Close' : 'Members'}
          </Button>
          <Button
            size="tiny"
            variant="danger"
            onClick={async () => {
              if (!(await confirmDialog({
                title: `Delete group “${isolate(group.name)}”?`,
                body: 'Boards that reference it lose the card.',
              }))) return;
              try {
                await api.deleteGroup(group.id);
                onDeleted(group.id);
              } catch (error) {
                // A group that failed to delete stays visible rather than
                // silently disappearing from the list while still existing.
                onStatus({ tone: 'error', message: (error as ApiError).message });
              }
            }}
          >
            Delete
          </Button>
      </>}
    >

      {open && (
        <RowDrawer>
          {group.members.length > 0 && (
            <Table>
              <thead>
                <tr>
                  <th scope="col">Member</th>
                  <th scope="col"><span className="hda-sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {group.members.map((member, index) => (
                  <tr key={`${member}-${index}`}>
                    <td dir="auto">{memberLabel(member)}</td>
                    <td>
                      <div className="hda-table__actions">
                        <Button
                          size="tiny"
                          variant="quiet"
                          onClick={() => save(group.members.filter((_, at) => at !== index))}
                        >
                          Remove
                        </Button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </Table>
          )}
          <div className="hda-fields hda-fields--pair">
            <Field label="Acts as" hint="What one card for this group controls. Automatic follows the members; pick one for a mixed group.">
              <Select value={group.domain ?? ''} onChange={(event) => void patch({ domain: event.target.value || null })}>
                <option value="">{group.resolved_domain && !group.domain ? t('admin.groups.automaticAs', { domain: group.resolved_domain }) : t('admin.groups.automatic')}</option>
                {ACTS_AS.map((domain) => <option key={domain} value={domain}>{domain.replace('_', ' ')}</option>)}
              </Select>
            </Field>
            <EntityPicker
              label="Add an entity"
              value={null}
              domains={group.resolved_domain ? [group.resolved_domain] : undefined}
              onChange={(entityId) => {
                if (entityId && !group.members.includes(entityId)) {
                  save([...group.members, entityId]);
                }
              }}
            />
          </div>
        </RowDrawer>
      )}
    </NamedRow>
  );
}

export function Groups() {
  const [groups, setGroups] = useState<GroupInfo[] | null>(null);
  const [suggestions, setSuggestions] = useState<GroupInfo[]>([]);
  const [status, setStatus] = useState<Feedback>(null);
  const [newName, setNewName] = useState('');
  const [creating, setCreating] = useState(false);
  /** Which suggestion ids are mid-accept — "all" when the whole list is. */
  const [accepting, setAccepting] = useState<Set<string> | 'all' | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [stored, offered] = await Promise.all([
        api.listGroups(),
        api.suggestedGroups().catch(() => ({ synced: false, suggestions: [] })),
      ]);
      setGroups(stored.groups);
      setSuggestions(offered.suggestions);
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
      setGroups([]);
    }
  }, []);

  useEffect(() => {
    refresh();
  }, [refresh]);

  async function accept(ids: string[], all: boolean) {
    setAccepting(all ? 'all' : new Set(ids));
    try {
      const created = await api.acceptGroups(ids);
      setStatus({
        tone: 'ok',
        message: created.created.length === 1
          ? `Created ${created.created[0]?.name ?? '1 group'} from your Home Assistant areas`
          : `Created ${created.created.length} groups from your Home Assistant areas`,
      });
      await refresh();
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    } finally {
      setAccepting(null);
    }
  }

  async function createEmpty() {
    const name = newName.trim();
    if (!name) return;
    // Saving by id replaces: a second "Kitchen lights" would empty the first.
    const id = slugify(name, 'group');
    const existing = (groups ?? []).find((group) => group.id === id);
    if (existing) {
      setStatus({ tone: 'error', message: `There is already a group called ${isolate(existing.name)}.` });
      return;
    }
    setCreating(true);
    try {
      await api.saveGroup(id, { name, members: [] });
      setNewName('');
      await refresh();
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    } finally {
      setCreating(false);
    }
  }

  return (
    <>
      <Section
        id="groups"
        title="Groups"
        hint="Lights that one tile controls together, like “Kitchen lights” instead of four tiles."
      >
        {groups === null && <p className="hda-empty" data-nothing-to-do="">Loading…</p>}
        {groups !== null && groups.length === 0 && (
          <EmptyState
            title="No groups yet"
            action={<Button variant="primary" onClick={() => goTo('groups-new-name')}>Add a group</Button>}
          >
            {suggestions.length > 0
              ? 'A group is what one card controls. Accept one Home Assistant suggests below, or add your own.'
              : 'A group is what one card controls. Home Assistant has no areas to suggest any from: assign areas to your devices there and they are offered here, or add your own.'}
          </EmptyState>
        )}

        {groups !== null && groups.length > 0 && (
          <NamedList>
            {groups.map((group) => (
              <GroupRow
                key={group.id}
                group={group}
                onSaved={(next) =>
                  setGroups((current) =>
                    (current ?? []).map((item) => (item.id === next.id ? next : item)),
                  )
                }
                onDeleted={(id) =>
                  setGroups((current) => (current ?? []).filter((item) => item.id !== id))
                }
                onStatus={setStatus}
              />
            ))}
          </NamedList>
        )}

        <AddRow>
          <Field label="New group">
            <Input
              id="groups-new-name"
              value={newName}
              placeholder="Porch lights"
              onChange={(event) => setNewName(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Enter') createEmpty();
              }}
            />
          </Field>
          <Button
            onClick={createEmpty}
            state={creating ? 'loading' : 'idle'}
            findable
            disabled={!/[a-z0-9]/i.test(newName) || creating}
          >
            {creating ? 'Adding…' : 'Create'}
          </Button>
        </AddRow>

        <Status status={status} />
      </Section>

      {suggestions.length > 0 && (
        <Section
          id="suggested-groups"
          title="Suggested from Home Assistant"
          hint={`Home Assistant’s areas suggest ${suggestions.length} ${suggestions.length === 1 ? 'group' : 'groups'} you do not have yet. Accepting one never overwrites a group you already have.`}
          actions={
            <Button
              variant="primary"
              state={accepting === 'all' ? 'loading' : 'idle'}
              disabled={accepting !== null}
              onClick={() => void accept(suggestions.map((group) => group.id), true)}
            >
              {accepting === 'all' ? 'Creating…' : 'Create them'}
            </Button>
          }
        >
          <Table>
            <thead>
              <tr>
                <th scope="col">Group</th>
                <th scope="col">Domain</th>
                <th scope="col" className="hda-num">Members</th>
                <th scope="col"><span className="hda-sr-only">Actions</span></th>
              </tr>
            </thead>
            <tbody>
              {suggestions.map((group) => {
                const busy = accepting === 'all' || (accepting?.has(group.id) ?? false);
                return (
                  <tr key={group.id}>
                    <td>
                      <span className="hda-table__name" dir="auto">{group.name}</span>
                    </td>
                    <td><Chip tone={group.domain ? 'accent' : 'idle'}>{group.domain ?? 'mixed'}</Chip></td>
                    <td className="hda-num">{group.members.length}</td>
                    <td>
                      <div className="hda-table__actions">
                        <Button
                          size="tiny"
                          state={busy ? 'loading' : 'idle'}
                          disabled={accepting !== null}
                          onClick={() => void accept([group.id], false)}
                        >
                          {busy ? 'Creating…' : 'Accept'}
                        </Button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
        </Section>
      )}
    </>
  );
}
