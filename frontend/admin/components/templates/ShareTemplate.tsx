/**
 * Share… (ADMIN-UX-PLAN §8.5): a template or a room's board as a `.homeframe`
 * file, with the privacy preview first. The server builds the file from tile
 * kinds, roles, scene words and the board's settings only, so the preview is
 * what the file holds, said in full: what is in it, what never is, and what
 * of this board stayed home. The sharer names it; the name, description and
 * author are the only words in it they typed.
 *
 * A custom theme shares the same way (its colors, type and shapes; nothing
 * of the house is in a theme). Export for the gallery downloads a folder for
 * the community gallery: the file and a gallery.json to finish (docs/SUBMIT-TO-GALLERY.md).
 */

import { useEffect, useState } from 'react';

import { api, ApiError, type ExportResult, type ShareKind, type ShareLicense } from '../../api';
import { Button, Field, Input, Segmented, Status, Textarea } from '../ui/ad';
import { downloadGalleryFolder } from '../gallery/stub';
import { downloadPackage } from './words';
import { t } from '../../../src/core/i18n.js';

export function ShareTemplate({ kind, id, go }: { kind: ShareKind; id: string; go: (path: string) => void }) {
  const [result, setResult] = useState<ExportResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [author, setAuthor] = useState('');
  // The file's own license until the sharer picks one: re-sharing somebody's
  // CC BY-SA template never quietly makes it CC0.
  const [license, setLicense] = useState<ShareLicense | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    api.exportPackage({ [kind]: id })
      .then((out) => {
        if (!live) return;
        setResult(out);
        setName(out.document.name);
        setDescription(out.document.description);
        setAuthor(out.document.author);
        const own = out.document.license;
        if (own === 'CC0-1.0' || own === 'CC-BY-4.0') setLicense(own);
      })
      .catch((cause: ApiError) => live && setError(cause.message));
    return () => { live = false; };
  }, [kind, id]);

  /** The file as it will be with what is typed now; the preview follows it. */
  const build = async (chosen: ShareLicense | null = license): Promise<ExportResult | null> => {
    setBusy(true);
    try {
      const out = await api.exportPackage({ [kind]: id, name, description, author, ...(chosen ? { license: chosen } : {}) });
      setResult(out);
      setError(null);
      return out;
    } catch (cause) {
      setError((cause as ApiError).message);
      return null;
    } finally {
      setBusy(false);
    }
  };

  const download = async () => {
    const out = await build();
    if (out) downloadPackage(out.file_name, out.document);
  };

  const forGallery = async () => {
    const out = await build();
    if (out) downloadGalleryFolder(kind === 'theme' ? 'theme' : 'board', out);
  };

  const chooseLicense = (value: ShareLicense) => {
    setLicense(value);
    void build(value);
  };

  const back = kind === 'theme'
    ? <Button variant="quiet" size="sm" onClick={() => go('themes')}>{t('admin.share.back.themes')}</Button>
    : <Button variant="quiet" size="sm" onClick={() => go('templates')}>Back to templates</Button>;

  if (!result) {
    return (
      <div className="grid gap-sm">
        <div>{back}</div>
        <Status status={error ? { tone: 'error', message: error } : { tone: 'busy', message: 'Getting it ready…' }} />
      </div>
    );
  }

  const { privacy } = result;
  return (
    <div className="grid min-w-0 grid-cols-[minmax(0,1fr)] gap-lg">
      <div>{back}</div>
      <div className="grid gap-2xs">
        <h2 className="m-0 text-lg font-[650]">{t('admin.share.title', { name: result.document.name })}</h2>
        {kind === 'theme' ? (
          <p className="m-0 max-w-[65ch] text-sm text-ink-2">{t('admin.share.theme.hint')}</p>
        ) : (
          <p className="m-0 max-w-[65ch] text-sm text-ink-2">
            This makes a .homeframe file you can send to anyone. Whoever imports it picks their own room and
            their own devices for each tile.
          </p>
        )}
      </div>

      <div className="grid min-w-0 max-w-[40rem] gap-sm">
        <Field label="Name">
          <Input value={name} maxLength={60} onChange={(event) => setName(event.target.value)} onBlur={() => void build()} />
        </Field>
        <Field label="Description" hint={kind === 'theme' ? t('admin.share.theme.description') : 'Optional. What the board is good for.'}>
          <Textarea value={description} maxLength={300} rows={2} onChange={(event) => setDescription(event.target.value)} onBlur={() => void build()} />
        </Field>
        <Field label="Your name, as the author" hint="Optional. Leave it empty to share without a name.">
          <Input value={author} maxLength={60} onChange={(event) => setAuthor(event.target.value)} onBlur={() => void build()} />
        </Field>
        <Field as="div" label={t('admin.share.license.label')} hint={t('admin.share.license.hint')}>
          <Segmented<ShareLicense | ''>
            label={t('admin.share.license.label')}
            value={license ?? ''}
            onChange={(value) => { if (value) chooseLicense(value); }}
            options={[
              { value: 'CC0-1.0', label: t('admin.share.license.cc0') },
              { value: 'CC-BY-4.0', label: t('admin.share.license.ccby') },
            ]}
          />
        </Field>
      </div>

      <section className="grid min-w-0 max-w-[48rem] gap-sm" aria-labelledby="share-privacy">
        <h3 id="share-privacy" className="m-0 text-md font-[650]">What’s in the file</h3>
        <ul className="m-0 grid list-disc gap-2xs ps-[1.2em] text-sm">
          {privacy.included.map((line) => <li key={line}>{line}</li>)}
        </ul>
        <h3 className="m-0 mt-xs text-md font-[650]">Never in it</h3>
        <ul className="m-0 grid list-disc gap-2xs ps-[1.2em] text-sm text-ink-2">
          {privacy.never.map((line) => <li key={line}>{line}</li>)}
        </ul>
        {privacy.left_out.length > 0 && (
          <>
            <h3 className="m-0 mt-xs text-md font-[650]">Left out of this board</h3>
            <ul className="m-0 grid list-disc gap-2xs ps-[1.2em] text-sm text-ink-2">
              {privacy.left_out.map((line) => <li key={line}>{line}</li>)}
            </ul>
          </>
        )}
      </section>

      <div className="flex flex-wrap items-center gap-sm">
        <Button variant="primary" className="hda-btn--wrap" state={busy ? 'loading' : 'idle'} findable disabled={busy || !name.trim()} onClick={() => void download()}>
          {t('admin.share.download', { file: result.file_name })}
        </Button>
        <Button disabled={busy || !name.trim() || !license} onClick={() => void forGallery()}>{t('admin.share.gallery.button')}</Button>
      </div>
      <p className="m-0 max-w-[65ch] text-sm text-ink-2">{t('admin.share.gallery.hint')}</p>
      {error && <Status status={{ tone: 'error', message: error }} />}
    </div>
  );
}
