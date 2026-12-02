/**
 * Things the panel should stop noticing on its own.
 *
 * Home Assistant calls a great many things a `media_player`. A Tesla is one, and
 * the now-playing dock will happily put a podcast playing on the driveway onto
 * the kitchen wall.
 *
 * Deliberately narrow, and the copy says so: this hides an entity from the
 * surfaces that work it out for themselves, not from a tile somebody placed.
 * Putting a card on a dashboard is an explicit statement that you want to see
 * it, and a setting that silently overrode that would be a mystery.
 *
 * Picking an entity adds it to the list straight away; the list is what is
 * hidden only once it is saved, and the Save button says so by going amber the
 * moment the list differs from what the server holds.
 */

import { useCallback, useEffect, useState } from 'react';

import { api, ApiError } from '../api';
import { EntityPicker } from './EntityPicker';
import { Section } from './Shell';
import { Button, Chip, ChipAction, Empty, Status } from './ui/ad';

type Feedback = { tone: 'ok' | 'error' | 'busy'; message: string } | null;

export function Ignored() {
  /** What the server holds. `null` until the first load answers. */
  const [saved, setSaved] = useState<string[] | null>(null);
  /** What the screen shows — the list being edited. */
  const [entityIds, setEntityIds] = useState<string[]>([]);
  const [status, setStatus] = useState<Feedback>(null);
  const [saving, setSaving] = useState(false);

  /** Why the list could not be read. Nothing is editable until it has been:
   *  saving over an unread list would replace it with whatever was typed. */
  const [loadError, setLoadError] = useState<string | null>(null);
  const load = useCallback(() => {
    setLoadError(null);
    api
      .ignored()
      .then((body) => {
        setSaved(body.entity_ids);
        setEntityIds(body.entity_ids);
      })
      .catch((problem) => setLoadError((problem as ApiError).message));
  }, []);
  useEffect(load, [load]);

  const dirty = saved !== null && (saved.length !== entityIds.length || saved.some((id, i) => entityIds[i] !== id));

  const save = useCallback(async () => {
    setSaving(true);
    setStatus({ tone: 'busy', message: 'Saving…' });
    try {
      const body = await api.saveIgnored(entityIds);
      setSaved(body.entity_ids);
      setEntityIds(body.entity_ids);
      setStatus({
        tone: 'ok',
        message: body.entity_ids.length === 0
          ? 'Saved. Nothing is hidden now.'
          : `Saved. ${body.entity_ids.length === 1 ? '1 entity is' : `${body.entity_ids.length} entities are`} hidden from the panels.`,
      });
    } catch (problem) {
      setStatus({ tone: 'error', message: (problem as ApiError).message });
    } finally {
      setSaving(false);
    }
  }, [entityIds]);

  if (saved === null) {
    return (
      <Section id="ignored" title="Hidden entities">
        {loadError ? (
          <div className="hda-row">
            <Status status={{ tone: 'error', message: `Could not read the list: ${loadError}` }} className="hda-grow" />
            <Button onClick={load}>Try again</Button>
          </div>
        ) : (
          <Empty nothingToDo>Loading…</Empty>
        )}
      </Section>
    );
  }

  return (
    <Section
      id="ignored"
      title="Hidden entities"
      hint="Left out of the now-playing bar, the status strip and suggestions. A tile you put on a board always shows."
      actions={
        entityIds.length > 0 ? (
          <Chip tone="ok">{entityIds.length === 1 ? '1 hidden' : `${entityIds.length} hidden`}</Chip>
        ) : (
          <Chip>Nothing hidden</Chip>
        )
      }
    >
      <EntityPicker
        label="Hide an entity"
        value={null}
        onChange={(entityId) => {
          if (entityId && !entityIds.includes(entityId)) setEntityIds([...entityIds, entityId]);
        }}
      />

      {entityIds.length === 0 ? (
        <Empty nothingToDo>Nothing hidden: every entity is being watched.</Empty>
      ) : (
        <ul className="hda-chips m-0 list-none p-0 [&>li]:contents" aria-label="Hidden entities">
          {entityIds.map((entityId) => (
            <li key={entityId}>
              <Chip mono tone="plain" className="max-w-full gap-1 pe-1">
                <span className="min-w-0 truncate">{entityId}</span>
                <ChipAction label={`Notice ${entityId} again`} onClick={() => setEntityIds(entityIds.filter((id) => id !== entityId))}>
                  ×
                </ChipAction>
              </Chip>
            </li>
          ))}
        </ul>
      )}

      <div className="hda-row">
        <Button variant="primary" onClick={save} disabled={!dirty || saving} state={saving ? 'loading' : 'idle'}>
          {saving ? 'Saving…' : 'Save'}
        </Button>
        {dirty && !saving ? (
          <Button variant="quiet" onClick={() => setEntityIds(saved ?? [])}>
            Discard changes
          </Button>
        ) : null}
        <Status status={status} className="hda-grow" />
      </div>
    </Section>
  );
}
