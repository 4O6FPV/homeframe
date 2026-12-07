/**
 * The admin's English words (docs/TRANSLATING.md), one catalog from one file
 * per feature: `admin/<group>.json` holds every id that starts
 * `admin.<group>.`, so two branches adding words to different features never
 * edit the same file.
 *
 * Everything that wants the catalog imports this module, never a part. A new
 * file in the folder is found on its own (`import.meta.glob`, which Vite
 * resolves the same way for the admin's build, the demo's, the crawl's and
 * vitest); there is no list to add it to. The languages manifest reads the
 * same folder from Node (frontend/tools/i18n-languages.js), and
 * `admin.test.js` beside this file holds the parts to their rules.
 *
 * Other languages keep one file each (`i18n/<tag>/admin.json`).
 */
const parts = import.meta.glob<Record<string, string>>('./admin/*.json', { eager: true, import: 'default' });

const words: Record<string, string> = {};
// By file name, so the catalog is the same whatever order the files are found in.
for (const path of Object.keys(parts).sort()) Object.assign(words, parts[path]);

export default words;
