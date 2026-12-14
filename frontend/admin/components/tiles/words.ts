/** Custom tiles (#42): a manifest's kinds and actions in the household's words. */

import { formatList, t } from '../../../src/core/i18n.js';
import type { RevokeReason, TileSlot } from '../../api';

const known = (id: string) => t(id) !== id;

/** "lights", "speakers and TVs": the kind of entity, never the domain's code where a word exists. */
export function kindName(domain: string): string {
  const id = `admin.customTiles.kind.${domain}`;
  return known(id) ? t(id) : domain.replace(/_/g, ' ');
}

/** "switch it on and off": what an action does, from its service. */
export function actionName(action: string): string {
  const id = `admin.customTiles.action.${action.split('.')[1] ?? ''}`;
  return known(id) ? t(id) : action;
}

export const kindsOf = (slot: TileSlot) => formatList(slot.domains.map(kindName), { type: 'disjunction' });
/** In words, each said once: toggling a light and toggling a plug read the same. */
export const actionsOf = (actions: string[]) => formatList([...new Set(actions.map(actionName))]);

/** The first 12 characters of a content hash, grouped: enough to tell two files apart at a glance. */
export const shortHash = (hash: string) => `${hash.slice(0, 4)} ${hash.slice(4, 8)} ${hash.slice(8, 12)}`;

/** Why the community gallery withdrew a tile, from its closed list. */
export const revokeReason = (reason: RevokeReason) => t(`admin.customTiles.revoked.${reason}`);
