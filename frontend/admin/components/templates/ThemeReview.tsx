/**
 * A theme from a `.homeframe` file or the community gallery, before it is
 * installed (ADMIN-UX-PLAN §8.5): what it is, its colors at each stage, how
 * readable they are, exactly what the file holds and never holds, and what
 * installing will change, from the server, with Keep both / Replace for a name
 * you have. Installing adds it to Design → Themes; no screen wears it until
 * someone chooses it there.
 */

import { useEffect, useState } from 'react';

import { api, ApiError, type StagedTheme } from '../../api';
import { useUnsaved } from '../../hooks/useUnsavedGuard';
import { withBase } from '../../lib/base';
import { Button, Note, Segmented, Status } from '../ui/ad';
import { fromGallery } from '../gallery/words';
import { t } from '../../../src/core/i18n.js';

type Feedback = { tone: 'busy' | 'ok' | 'error'; message: string } | null;
type Choice = 'keep_both' | 'replace';
const STAGES = ['day', 'evening', 'night', 'resting'] as const;

export function ThemeReview({ staged, go, back }: {
  staged: StagedTheme;
  go: (path: string) => void;
  /** Where Back and Cancel go (the gallery, or Templates' import). */
  back: { label: string; to: string };
}) {
  const summary = staged.summary;
  const conflict = summary.conflict;
  const [choice, setChoice] = useState<Choice>('keep_both');
  const [changes, setChanges] = useState<string[] | null>(null);
  const [installing, setInstalling] = useState<Feedback>(null);
  const [done, setDone] = useState<string | null>(null);
  const onConflict = conflict ? (conflict.builtin ? 'keep_both' : choice) : null;

  useUnsaved(done === null && !summary.gallery, t('admin.themeImport.unsaved'));

  useEffect(() => {
    let live = true;
    setChanges(null);
    api.installPackage(staged.token, { on_conflict: onConflict, dry_run: true })
      .then((out) => live && setChanges(out.changes))
      .catch((error: ApiError) => live && setInstalling({ tone: 'error', message: error.message }));
    return () => { live = false; };
  }, [staged.token, onConflict]);

  const install = async () => {
    setInstalling({ tone: 'busy', message: t('admin.themeImport.installing') });
    try {
      const out = await api.installPackage(staged.token, { on_conflict: onConflict });
      setDone(out.theme?.name ?? summary.name);
      setInstalling(null);
    } catch (error) {
      setInstalling({ tone: 'error', message: (error as ApiError).message });
    }
  };

  const backButton = <Button variant="quiet" size="sm" onClick={() => go(back.to)}>{back.label}</Button>;

  if (done) {
    return (
      <div className="grid min-w-0 gap-sm">
        <div>{backButton}</div>
        <Note tone="ok">{t('admin.themeImport.done', { name: done })}</Note>
        <div className="flex flex-wrap gap-sm">
          <Button variant="primary" onClick={() => go('themes')}>{t('admin.themeImport.seeThemes')}</Button>
        </div>
      </div>
    );
  }

  const meta = [
    summary.author ? t('admin.themeImport.by', { author: summary.author }) : t('admin.themeImport.noAuthor'),
    t('admin.themeImport.license', { license: summary.license }),
    t('admin.themeImport.checksum', { sha: summary.sha256.slice(0, 12) }),
  ].join(' · ');

  return (
    <div className="grid min-w-0 gap-lg">
      <div>{backButton}</div>

      <section className="grid min-w-0 gap-xs" aria-labelledby="theme-import-what">
        <h2 id="theme-import-what" className="m-0 text-md font-[650]" dir="auto">{summary.name}</h2>
        {summary.gallery ? <p className="m-0 text-sm text-ink-2">{fromGallery(summary.gallery)}</p> : null}
        {summary.description ? <p className="m-0 max-w-[65ch] text-sm" dir="auto">{summary.description}</p> : null}
        <p className="m-0 text-sm text-ink-2 tabular-nums">{meta}</p>
        <p className="m-0 max-w-[65ch] text-sm text-ink-2">{t('admin.themeImport.hint')}</p>
        {summary.notes.map((note) => <Note key={note}>{note}</Note>)}
        {summary.gallery ? (
          <img
            src={withBase(summary.gallery.preview)}
            alt={summary.gallery.preview_alt}
            className="h-auto w-full max-w-[32rem] rounded-(--radius-sm) border border-rule"
          />
        ) : null}
      </section>

      <section className="grid min-w-0 gap-sm" aria-labelledby="theme-import-colors">
        <h2 id="theme-import-colors" className="m-0 text-md font-[650]">{t('admin.themeImport.colors')}</h2>
        <ul className="m-0 grid list-none gap-sm p-0 [grid-template-columns:repeat(auto-fill,minmax(8rem,1fr))]">
          {STAGES.map((stage) => {
            const swatch = summary.swatch[stage];
            return (
              <li key={stage} className="grid gap-2xs">
                {/* The theme's own colors: checked on the server as OKLCH values, nothing else. */}
                <div
                  className="grid h-20 place-items-center rounded-(--radius-sm) border border-rule"
                  style={{ background: swatch.paper }}
                  aria-hidden="true"
                >
                  <span className="rounded-(--radius-chip) px-sm py-2xs text-sm font-[650]" style={{ background: swatch.card, color: swatch.ink }}>
                    Aa <i className="ml-2xs inline-block size-3 rounded-full align-middle" style={{ background: swatch.accent }} />
                  </span>
                </div>
                <span className="text-sm text-ink-2">{t(`admin.themeImport.stage.${stage}`)}</span>
              </li>
            );
          })}
        </ul>
        {summary.contrast.ok
          ? <p className="m-0 text-sm">{t('admin.themeImport.contrast.ok')}</p>
          : <Note tone="alert">{t('admin.themeImport.contrast.bad', { list: summary.contrast.failing.join(', ') })}</Note>}
      </section>

      <section className="grid min-w-0 max-w-[48rem] gap-sm" aria-labelledby="theme-import-file">
        <h2 id="theme-import-file" className="m-0 text-md font-[650]">{t('admin.themeImport.inFile')}</h2>
        <ul className="m-0 grid list-disc gap-2xs pl-[1.2em] text-sm">
          {summary.privacy.included.map((line) => <li key={line}>{line}</li>)}
        </ul>
        <h3 className="m-0 mt-xs text-md font-[650]">{t('admin.themeImport.never')}</h3>
        <ul className="m-0 grid list-disc gap-2xs pl-[1.2em] text-sm text-ink-2">
          {summary.privacy.never.map((line) => <li key={line}>{line}</li>)}
        </ul>
      </section>

      <section className="grid min-w-0 gap-sm" aria-labelledby="theme-import-changes">
        <h2 id="theme-import-changes" className="m-0 text-md font-[650]">{t('admin.themeImport.changes')}</h2>
        {conflict && (
          conflict.builtin ? (
            <Note>{t('admin.themeImport.conflict.builtin', { name: conflict.name })}</Note>
          ) : (
            <div className="grid gap-xs">
              <p className="m-0 text-sm">{t('admin.themeImport.conflict.have', { name: conflict.name })}</p>
              <Segmented<Choice>
                label={t('admin.themeImport.conflict.label')}
                value={choice}
                onChange={setChoice}
                options={[
                  { value: 'keep_both', label: t('admin.themeImport.keepBoth') },
                  { value: 'replace', label: t('admin.themeImport.replace') },
                ]}
              />
            </div>
          )
        )}
        {changes ? (
          <ul className="m-0 grid list-disc gap-2xs pl-[1.2em] text-sm">
            {changes.map((line) => <li key={line}>{line}</li>)}
          </ul>
        ) : null}
        <div className="flex flex-wrap items-center gap-sm">
          <Button
            variant="primary"
            state={installing?.tone === 'busy' ? 'loading' : 'idle'}
            disabled={installing?.tone === 'busy' || !changes}
            onClick={() => void install()}
          >
            {t('admin.themeImport.install')}
          </Button>
          <Button variant="quiet" onClick={() => go(back.to)}>{t('admin.themeImport.cancel')}</Button>
        </div>
        {installing && <Status status={installing} />}
      </section>
    </div>
  );
}
