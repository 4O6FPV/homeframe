/* The setup screens' words: one catalog per language (strings.<lang>.json),
 * read through t(). English is always loaded and stands in for any key a
 * translation lacks. No build step: a classic script that hangs its parts on
 * hfSetupUI, so the page, the mock and the tests load the same file. */
(function (root) {
  'use strict';
  var ns = (root.hfSetupUI = root.hfSetupUI || {});

  var RTL = ['ar', 'fa', 'he', 'ur'];

  function has(obj, key) {
    return Object.prototype.hasOwnProperty.call(obj, key);
  }

  function baseLang(lang) {
    return String(lang || 'en').toLowerCase().split(/[-_]/)[0];
  }

  /** 'rtl' for a right-to-left language, or when the catalog says so in "_dir". */
  function dirFor(lang, catalog) {
    if (catalog && (catalog._dir === 'rtl' || catalog._dir === 'ltr')) return catalog._dir;
    return RTL.indexOf(baseLang(lang)) >= 0 ? 'rtl' : 'ltr';
  }

  function pluralForm(lang, count) {
    try {
      return new Intl.PluralRules(lang).select(count);
    } catch (e) {
      return count === 1 ? 'one' : 'other';
    }
  }

  /**
   * A translator over `catalog`, falling back to `fallback` (English), then to
   * the key itself so a missing string is visible rather than blank.
   * Values are strings with {name} slots, or plural tables
   * ({"one": "...", "other": "..."}) chosen by vars.count.
   */
  function createTranslator(lang, catalog, fallback) {
    catalog = catalog || {};
    fallback = fallback || {};
    function lookup(key) {
      if (has(catalog, key)) return catalog[key];
      if (has(fallback, key)) return fallback[key];
      return key;
    }
    function t(key, vars) {
      var value = lookup(key);
      if (value && typeof value === 'object') {
        var form = pluralForm(lang, vars && typeof vars.count === 'number' ? vars.count : 0);
        value = has(value, form) ? value[form] : has(value, 'other') ? value.other : key;
      }
      return String(value).replace(/\{(\w+)\}/g, function (slot, name) {
        return vars && vars[name] != null ? String(vars[name]) : slot;
      });
    }
    t.lang = lang;
    t.dir = dirFor(lang, has(catalog, '_dir') ? catalog : null);
    t.has = function (key) { return has(catalog, key) || has(fallback, key); };
    return t;
  }

  /**
   * Loads English, then the wanted language over it. `getJson(path)` resolves
   * to the parsed file or rejects; a language with no file is English.
   */
  function load(lang, getJson) {
    lang = lang || 'en';
    return getJson('strings.en.json').then(function (en) {
      if (baseLang(lang) === 'en') return createTranslator('en', en, en);
      return getJson('strings.' + lang + '.json')
        .catch(function () { return getJson('strings.' + baseLang(lang) + '.json'); })
        .then(
          function (catalog) { return createTranslator(lang, catalog, en); },
          function () { return createTranslator('en', en, en); }
        );
    });
  }

  ns.i18n = { createTranslator: createTranslator, dirFor: dirFor, load: load };
})(typeof globalThis !== 'undefined' ? globalThis : this);
