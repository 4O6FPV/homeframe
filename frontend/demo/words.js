/** The demo's own words (src/i18n/en/demo.json), beside the screens' catalog. */
import { registerCatalog, t } from '../src/core/i18n.js';
import demo from '../src/i18n/en/demo.json';

registerCatalog('en', demo);

export { t };
