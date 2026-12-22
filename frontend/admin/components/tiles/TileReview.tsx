/**
 * What a custom tile asks for, before anything is kept (docs/CUSTOM-TILES.md):
 * one review for both ways a tile arrives, a file the admin chose and a tile
 * from the community gallery. Nothing is installed until the admin presses
 * the button under it.
 *
 * Where it came from is said plainly: a gallery tile shows "Reviewed and
 * signed" (the server verified the maintainers' signature on exactly this
 * fingerprint before answering, backend api/gallery.py), a file says nobody
 * reviewed it. A tile the gallery withdrew can't be added either way.
 */

import { Button, Chip, Id, Note } from '../ui/ad';
import { isolate } from '../../../src/core/format.js';
import { sentence } from '../../lib/sentence';
import { formatList, t } from '../../../src/core/i18n.js';
import type { InspectedTile, TileSlot } from '../../api';
import { fromGallery } from '../gallery/words';
import { actionsOf, kindsOf, revokeReason } from './words';

/** Everything one tile asks for, a line per entity. */
export function Asks({ slots }: { slots: TileSlot[] }) {
  if (!slots.length) return <p className="m-0 text-sm text-ink-2">{t('admin.customTiles.review.asksNothing')}</p>;
  return (
    <ul className="m-0 grid list-none gap-xs p-0 text-sm text-ink-2">
      {slots.map((slot) => (
        <li key={slot.slot} className="grid gap-px">
          <span className="text-ink">
            {t('admin.customTiles.slot.reads', { label: isolate(slot.label), kinds: kindsOf(slot) })}
            {slot.optional ? ` (${t('admin.customTiles.slot.optional')})` : ''}
          </span>
          {slot.attributes.length > 0 && (
            <span>{t('admin.customTiles.slot.attributes', { list: formatList(slot.attributes.map((name) => name.replace(/_/g, ' '))) })}</span>
          )}
          {slot.actions.length > 0 && <span>{t('admin.customTiles.slot.actions', { list: actionsOf(slot.actions) })}</span>}
        </li>
      ))}
    </ul>
  );
}

export function TileReview({ found, busy, onInstall, onCancel }: {
  found: InspectedTile;
  busy: boolean;
  onInstall: () => void;
  onCancel: () => void;
}) {
  const { tile, gallery } = found;
  const revoked = found.revoked ?? null;
  return (
    <section className="grid min-w-0 gap-sm" aria-labelledby="tile-review" data-tile-review={gallery ? 'gallery' : 'file'}>
      <div className="flex min-w-0 flex-wrap items-center gap-x-sm gap-y-xs">
        <h2 id="tile-review" className="m-0 text-md font-[650]">
          {t('admin.customTiles.review.title', { name: isolate(tile.name) })}
        </h2>
        {gallery
          ? <Chip tone="ok">{t('admin.customTiles.review.reviewed')}</Chip>
          : <Chip tone="idle">{t('admin.customTiles.row.fromFile')}</Chip>}
      </div>
      <p className="m-0 text-sm text-ink-2">
        {t('admin.customTiles.review.version', { version: tile.version })}
        {gallery
          ? ` · ${fromGallery(gallery)}`
          : tile.author ? ` · ${t('admin.customTiles.review.by', { author: isolate(tile.author) })}` : ''}
      </p>
      {tile.description ? <p className="m-0 max-w-[65ch] text-sm" dir="auto">{tile.description}</p> : null}
      <div className="grid gap-xs">
        <h3 className="m-0 text-sm font-[650]">{t('admin.customTiles.review.asks')}</h3>
        <Asks slots={tile.entities} />
      </div>
      <p className="m-0 text-sm text-ink-2">
        {sentence('admin.customTiles.review.hash', { hash: <Id>{tile.hash}</Id> })}
        <br />
        {gallery ? t('admin.customTiles.review.hashGallery') : t('admin.customTiles.review.hashHint')}
      </p>
      {revoked ? <Note tone="alert">{t('admin.customTiles.review.revoked', { reason: revokeReason(revoked) })}</Note> : null}
      {!revoked && found.installed ? <Note>{t('admin.customTiles.review.already')}</Note> : null}
      {!revoked && !found.installed && found.other_versions.length > 0 ? (
        <Note>{t('admin.customTiles.review.update', { version: found.other_versions[0]?.version ?? '' })}</Note>
      ) : null}
      <Note>{gallery ? t('admin.customTiles.review.reviewedNote') : t('admin.customTiles.review.fromFile')}</Note>
      <Note>{t('admin.customTiles.review.note')}</Note>
      <div className="flex flex-wrap gap-sm">
        <Button variant="primary" disabled={found.installed || Boolean(revoked) || busy} onClick={onInstall}>
          {t('admin.customTiles.review.install')}
        </Button>
        <Button variant="quiet" onClick={onCancel}>{t('admin.customTiles.review.cancel')}</Button>
      </div>
    </section>
  );
}
