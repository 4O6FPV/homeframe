/**
 * Ids made from names — rooms, groups, alerts, rules. One rule for all of
 * them: lower case, anything else becomes `_`, at most 48 characters.
 */

export function slugify(name: string, fallback = 'item'): string {
  const slug = name.trim().toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_+|_+$/g, '').slice(0, 48);
  return slug || `${fallback}_${Date.now().toString(36)}`;
}

/**
 * An id for something new that is not already taken: the name's slug, or the
 * slug with `_2`, `_3`… The save routes write by id, so an id that is already
 * taken would replace that record rather than add one.
 */
export function freeId(name: string, taken: Iterable<string>, fallback?: string): string {
  const used = new Set(taken);
  const base = slugify(name, fallback);
  let id = base;
  for (let n = 2; used.has(id); n += 1) id = `${base}_${n}`;
  return id;
}
