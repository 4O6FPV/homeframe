/**
 * Design → Templates (ADMIN-UX-PLAN §8.4): the starting points a room's board
 * can be made from: the built-in ones, then the ones installed from a
 * `.homeframe` file somebody shared. Each can be shared as a file; an
 * installed one can be uninstalled, which Activity can undo for 30 days.
 *
 *   #/design/templates                        the gallery
 *   #/design/templates/import                 import a file (ImportTemplate)
 *   #/design/templates/share/template/<id>    share a template (ShareTemplate)
 *   #/design/templates/share/board/<id>       share a room's board
 *   #/design/templates/share/theme/<id>       share a custom theme (from Design → Themes)
 */

import { useCallback, useEffect, useState } from 'react';

import { api, ApiError, type TemplateEntry } from '../../api';
import { Button, Chip, EmptyState, Status } from '../ui/ad';
import { confirmDialog } from '../ui/confirm';
import { RESTORED_EVENT, showUndo } from '../ui/UndoToast';
import { ImportTemplate } from './ImportTemplate';
import { ShareTemplate } from './ShareTemplate';
import { widgetName } from './words';
import { isolate } from '../../../src/core/format.js';
import { formatLocale, t } from '../../../src/core/i18n.js';

const NAME = 'm-0 min-w-0 text-md leading-(--leading-tight) font-[650] tracking-(--tracking-display) text-ink [overflow-wrap:anywhere] font-(family-name:--font-display)';

function installedOn(at: string): string {
  const date = new Date(at);
  return Number.isNaN(date.getTime()) ? '' : date.toLocaleDateString(formatLocale(), { day: 'numeric', month: 'short', year: 'numeric' });
}

export function Templates({ route, go }: { route: string[]; go: (path: string) => void }) {
  const [view, kind, id] = route.slice(1);
  if (view === 'import') return <ImportTemplate go={go} />;
  if (view === 'share' && (kind === 'template' || kind === 'board' || kind === 'theme') && id) {
    return <ShareTemplate kind={kind} id={id} go={go} />;
  }
  return <Gallery go={go} />;
}

function Gallery({ go }: { go: (path: string) => void }) {
  const [templates, setTemplates] = useState<TemplateEntry[] | null>(null);
  const [status, setStatus] = useState<{ tone: 'busy' | 'ok' | 'error'; message: string } | null>(null);
  const load = useCallback(() => {
    api.boardTemplates()
      .then(({ templates: list }) => setTemplates(list))
      .catch((error: ApiError) => setStatus({ tone: 'error', message: error.message }));
  }, []);
  useEffect(() => {
    load();
    window.addEventListener(RESTORED_EVENT, load);
    return () => window.removeEventListener(RESTORED_EVENT, load);
  }, [load]);

  const uninstall = async (entry: TemplateEntry) => {
    const boards = entry.boards?.length ?? 0;
    if (!(await confirmDialog({
      title: `Uninstall “${entry.name}”?`,
      body: (boards ? `The board it made goes too, unless a screen or room uses it. ` : '')
        + 'Settings → Activity can put it back for 30 days.',
      action: 'Uninstall',
    }))) return;
    setStatus({ tone: 'busy', message: `Uninstalling ${entry.name}…` });
    try {
      const out = await api.uninstallTemplate(entry.id);
      setStatus(out.kept_boards.length ? { tone: 'ok', message: out.sentence } : null);
      // Undo puts back everything the uninstall took: the template and its board.
      showUndo(`Uninstalled “${isolate(entry.name)}”.`, out.undo.length > 1
        ? () => Promise.all(out.undo.map((id) => api.restoreDeleted(id)))
        : out.undo[0]);
      load();
    } catch (error) {
      setStatus({ tone: 'error', message: (error as ApiError).message });
    }
  };

  const builtin = (templates ?? []).filter((entry) => entry.builtin);
  const installed = (templates ?? []).filter((entry) => !entry.builtin);

  const row = (entry: TemplateEntry) => (
    <li key={entry.id} className="hda-rowitem grid-cols-[minmax(0,1fr)_auto] items-start gap-lg py-md max-[720px]:grid-cols-1">
      <div className="grid min-w-0 gap-xs">
        <div className="flex min-w-0 flex-wrap items-center gap-x-sm gap-y-xs">
          <h3 className={NAME} dir="auto">{entry.name}</h3>
          {entry.origin ? (
            <Chip
              tone="idle"
              title={entry.origin.source === 'gallery'
                ? t('admin.templates.fromGallery', { when: installedOn(entry.origin.installed_at) })
                : `From ${entry.origin.file_name}, installed ${installedOn(entry.origin.installed_at)}`}
            >
              Installed · {entry.release}
            </Chip>
          ) : null}
        </div>
        {entry.description ? <p className="m-0 max-w-[65ch] text-sm text-ink-2">{entry.description}</p> : null}
        <p className="m-0 text-sm text-ink-2">
          {entry.tiles.map((tile) => widgetName(tile.widget)).join(' · ')}
          {entry.author ? ` — by ${entry.author}` : ''}
        </p>
      </div>
      <div className="hda-rowitem__actions self-start pt-px max-[720px]:justify-start">
        <Button size="sm" variant="quiet" onClick={() => go(`templates/share/template/${entry.id}`)}>Share…</Button>
        {!entry.builtin && (
          <Button size="sm" variant="danger" disabled={status?.tone === 'busy'} onClick={() => void uninstall(entry)}>
            Uninstall
          </Button>
        )}
      </div>
    </li>
  );

  return (
    <div className="grid min-w-0 gap-lg">
      <div className="flex flex-wrap items-end justify-between gap-sm">
        <p className="hda-pagehead__hint m-0 max-w-[65ch]">
          A template is where a room’s board starts: which tiles lead, its scenes, and what it shows at rest.
          Pick one under Rooms, in a room’s tiles. Share one as a file, or import one somebody shared with you.
        </p>
        <div className="flex flex-wrap gap-sm">
          <Button onClick={() => go('gallery')}>{t('admin.templates.gallery')}</Button>
          <Button variant="primary" onClick={() => go('templates/import')}>Import a file…</Button>
        </div>
      </div>
      {status && <Status status={status} />}
      {templates === null && !status ? <p className="hda-empty" data-nothing-to-do="">Loading…</p> : null}

      {templates !== null && (
        <>
          <section className="grid min-w-0 gap-xs" aria-labelledby="templates-installed">
            <h2 id="templates-installed" className="m-0 text-md font-[650]">Installed from a file</h2>
            {installed.length === 0 ? (
              <EmptyState
                title="Nothing installed yet"
                action={<Button onClick={() => go('templates/import')}>Import a file…</Button>}
              >
                A .homeframe file somebody shared shows up here once you install it, beside the built-in ones.
              </EmptyState>
            ) : (
              <ul className="hda-rows border-t border-rule">{installed.map(row)}</ul>
            )}
          </section>
          <section className="grid min-w-0 gap-xs" aria-labelledby="templates-builtin">
            <h2 id="templates-builtin" className="m-0 text-md font-[650]">Built in</h2>
            <ul className="hda-rows border-t border-rule">{builtin.map(row)}</ul>
          </section>
        </>
      )}
    </div>
  );
}
