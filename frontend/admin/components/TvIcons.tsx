/**
 * App icons for the TVs' home screens.
 *
 * Every app gets a themed icon — its mark tinted to the TV's theme — unless
 * its favourite on a TV's page says otherwise. For anything the themed mark
 * does not suit, an icon uploaded here is used wherever "Custom icon" is
 * picked, on every TV at once. The list is every app any TV has reported.
 */

import { useCallback, useEffect, useState } from 'react';

import { ApiError } from '../api';
import { tvHub, type TvIconApp } from '../tvhub';
import { confirmDialog } from './ui/confirm';
import { Button, Empty, EmptyState, FileButton, Id, Status } from './ui/ad';
import { Section } from './Shell';
import { useAction } from './action';
import { withBase } from '../lib/base';

export function TvIcons() {
  const [apps, setApps] = useState<TvIconApp[] | null>(null);
  /** Changes after every load, so a replaced icon is fetched again. */
  const [bust, setBust] = useState(() => Date.now());
  const { status, run, setStatus } = useAction();

  const load = useCallback(() => {
    tvHub.listIcons()
      .then((body) => {
        setApps(body.apps);
        setBust(Date.now());
      })
      .catch((cause) => {
        setApps([]);
        setStatus({ tone: 'error', message: cause instanceof ApiError ? cause.message : String(cause) });
      });
  }, [setStatus]);
  useEffect(load, [load]);

  const upload = (app: TvIconApp, file: File | undefined) => {
    if (!file) return;
    run('Uploading…', async () => {
      await tvHub.uploadIcon(app.package, file);
      load();
      return `${app.label}'s icon ${app.custom ? 'replaced' : 'uploaded'}.`;
    });
  };
  const remove = async (app: TvIconApp) => {
    if (!(await confirmDialog({
      title: `Remove ${app.label}'s own icon?`,
      body: 'It goes back to the themed icon. The uploaded picture is deleted; upload it again to bring it back.',
      action: 'Remove icon',
    }))) return;
    void run('Removing…', async () => {
      await tvHub.deleteIcon(app.package);
      load();
      return `${app.label} is back to its themed icon.`;
    });
  };

  return (
    <Section
      id="tv-icons"
      title="App icons"
      hint={
        "Every app gets a themed icon (its mark tinted to the TV's theme) unless you change it on a TV's page. For anything else, "
        + 'upload a square PNG or SVG-exported icon here (transparent background works best) and pick "Custom icon" for that app.'
      }
    >
      {apps === null ? (
        <Empty nothingToDo>Loading…</Empty>
      ) : apps.length === 0 ? (
        <EmptyState
          title="No apps yet"
          action={<a className="hda-btn hda-btn--primary" href="#/screens/add">Add a TV</a>}
        >
          Apps appear here once Homeframe has run on a TV and reported what is installed.
        </EmptyState>
      ) : (
        <div className="hda-rows">
          {apps.map((app) => (
            <div className="hda-rowitem" key={app.package}>
              <span className="hda-rowitem__lead">
                <span className="grid size-10 flex-none place-items-center rounded-(--radius-chip) bg-paper-3">
                  {app.custom ? <img className="max-h-9 max-w-9" src={withBase(tvHub.iconUrl(app.package, bust))} alt="" /> : <span className="hda-dim">—</span>}
                </span>
                <span>
                  <span className="hda-rowitem__title">{app.label}</span>
                  <span className="hda-rowitem__meta"><Id>{app.package}</Id></span>
                </span>
              </span>
              <span className="hda-rowitem__actions">
                <FileButton
                  size="tiny"
                  accept="image/*"
                  label={`${app.custom ? 'Replace' : 'Upload'} the icon for ${app.label}`}
                  onFile={(file) => upload(app, file)}
                >
                  {app.custom ? 'Replace' : 'Upload icon'}
                </FileButton>
                {app.custom && <Button size="tiny" onClick={() => remove(app)}>Remove</Button>}
              </span>
            </div>
          ))}
        </div>
      )}
      <Status status={status} />
    </Section>
  );
}
