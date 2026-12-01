/**
 * British spelling, made from the US English catalogs (docs/TRANSLATING.md).
 *
 * Homeframe's words are written in US English. en-GB is not a second set of
 * catalogs to keep in step: it is the US sentence with its spelling changed,
 * by the rules in i18n/spelling-en-GB.json ("color" -> "colour", "center" ->
 * "centre", "organize" -> "organise"). Those rules are generated, with the
 * sweep that keeps the source in US English, by scripts/us_spelling.py; a
 * word with two meanings in US English ("program", "license" the verb,
 * "check", "meter", "licensed") is never changed, so en-GB never guesses.
 */

import rules from '../i18n/spelling-en-GB.json';

function alternation(words) {
  return [...words].sort((a, b) => b.length - a.length).join('|');
}

const prefixes = alternation(rules.prefixes);
const izeEndings = Object.keys(rules.ize.endings);
const yzeEndings = Object.keys(rules.yze.endings);

// One pass over a sentence: whole words only, case kept.
const WORD = new RegExp(
  [
    `\\b((?:${prefixes})?)(${alternation(rules.ize.stems)})(${alternation(izeEndings)})\\b`,
    `\\b((?:${prefixes})?)(${alternation(rules.yze.stems)})(${alternation(yzeEndings)})\\b`,
    `\\b((?:${prefixes})?)(${alternation(rules.our.stems)})r(${alternation(rules.our.endings.filter(Boolean))})?\\b`,
    `\\b(${alternation(Object.keys(rules.words))})\\b`,
  ].join('|'),
  'gi',
);

function caseLike(model, word) {
  if (model.length > 1 && model === model.toUpperCase()) return word.toUpperCase();
  if (model[0] === model[0].toUpperCase()) return word[0].toUpperCase() + word.slice(1);
  return word;
}

function british(match, ...groups) {
  const lower = match.toLowerCase();
  const [p1, s1, e1, p2, s2, e2, p3, s3, e3, w] = groups;
  let out = null;
  if (s1) out = `${p1}${s1}${rules.ize.endings[e1.toLowerCase()]}`;
  else if (s2) out = `${p2}${s2}${rules.yze.endings[e2.toLowerCase()]}`;
  else if (s3) out = `${p3}${s3}ur${(e3 ?? '').replace(/iz(e|ed|es|ing|ation)$/i, 'is$1')}`;
  else if (w) out = rules.words[lower];
  return out ? caseLike(match, out.toLowerCase()) : match;
}

/** `text` in British spelling. Placeholders ({name}) and ICU keywords are words too, but none is in the map. */
export function toBritish(text) {
  return String(text).replace(WORD, british);
}
