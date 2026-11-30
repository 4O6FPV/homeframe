import { useCallback, useEffect, useState } from 'react';

import { api, ApiError, type HaHooks as Hooks } from '../../api';
import { EntityPicker } from '../EntityPicker';
import { StatusLine, useAction } from '../action';
import { Section } from '../Shell';
import { Button, Note, Status } from '../ui/ad';
import { ActionRow } from './shared';

/**
 * The house's own Home Assistant scripts, for the few things that are each
 * household's business (backend ha/hooks.py). Every one is optional and empty on
 * a new install: Homeframe does the rest itself, through its own connection.
 */
export function HaHooks() {
  const [hooks, setHooks] = useState<Hooks | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [loadError, setLoadError] = useState<string | null>(null);
  const { status, run, busy } = useAction();

  const load = useCallback(() => {
    setLoadError(null);
    api
      .getHaHooks()
      .then((body) => {
        setHooks(body);
        setDraft(body.scripts);
      })
      .catch((problem) => setLoadError((problem as ApiError).message));
  }, []);
  useEffect(load, [load]);

  const changed = hooks !== null && JSON.stringify(draft) !== JSON.stringify(hooks.scripts);
  const save = () =>
    run('Saving…', async () => {
      const saved = await api.saveHaHooks(draft, hooks?.revision);
      setHooks(saved);
      setDraft(saved.scripts);
      return 'Saved. The TVs have been sent the change.';
    });

  return (
    <Section
      id="connection-ha-hooks"
      title="Your own Home Assistant scripts"
      hint="Optional. Homeframe does all of this itself; name one of your scripts here only where you want your own behaviour instead — what Goodnight does, how a TV is switched off, which voice assistant listens for a TV search."
    >
      {loadError ? (
        <div className="hda-row">
          <Status status={{ tone: 'error', message: `Could not read them: ${loadError}` }} className="hda-grow" />
          <Button onClick={load}>Try again</Button>
        </div>
      ) : hooks === null ? null : (
        <>
          <div className="hda-fields hda-fields--pair">
            {hooks.hooks.map((hook) => (
              <EntityPicker
                key={hook.id}
                label={hook.label}
                domains={['script']}
                value={draft[hook.id] || null}
                onChange={(id) =>
                  setDraft((current) => {
                    const next = { ...current };
                    if (id) next[hook.id] = id;
                    else delete next[hook.id];
                    return next;
                  })
                }
              />
            ))}
          </div>
          <Note>
            Each script is called with the fields its old Homeframe script took (docs/HOME-ASSISTANT.md, “Your own
            scripts”). Without a Plex search or Plex action script, Homeframe answers those itself from Plex.
          </Note>
          <ActionRow>
            <Button variant="primary" disabled={!changed || busy} onClick={save} state={busy ? 'loading' : 'idle'}>
              Save
            </Button>
          </ActionRow>
        </>
      )}
      <StatusLine status={status} />
    </Section>
  );
}
