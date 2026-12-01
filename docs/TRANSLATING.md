# Translating Homeframe

Homeframe is written in US English, and speaks British English too. Its screens also speak Arabic. This page is how its words move into catalogs so that other languages can follow, and how to add one.

## Where the words live

| Surface | Catalog | Format |
| --- | --- | --- |
| Screens (walls, tablets, phones) | `frontend/src/i18n/en/screens.json` | ICU message subset (below) |
| Admin | `frontend/src/i18n/en/admin.json` | the same |
| TV app | `tv-app/app/src/main/res/values/strings.xml` | Android string resources |
| Tablet app | `tv-app/tablet/src/main/res/values/strings.xml` | Android string resources |

A language is a sibling folder (`frontend/src/i18n/de/screens.json`) or an Android `values-de/strings.xml`. The folder's name is the locale (`ar`, `de`, `pt-BR`). Nothing registers it by hand: `frontend/src/core/i18n.js` finds every `i18n/<locale>/screens.json` when the bundle is built (`import.meta.glob`), and the admin finds every `i18n/<locale>/admin.json` the same way (`admin/components/Shell.tsx`). Each is its own small file in the build, fetched only by a screen or an admin that says that language, so a wall carries English and the one language it speaks, never all of them. A screen paints in English until the file arrives, then redraws.

A missing id falls back to the language's base ("pt-BR" to "pt"), then to English, so a partial catalog is useful from its first line, and English growing a new sentence never breaks a translation: the sentence is said in English until someone translates it.

## US English, and British English

The catalogs are US English (`en-US`; the folder is `i18n/en/`, and `en` is another name for the same catalog). Write new words, docs and comments people read in US English: color, center, gray, favorite, organize, canceled, license (the noun too), dialog, toward. `python3 scripts/us_spelling.py sweep PATH...` lists British spellings in Markdown prose, catalog values, Android strings, YAML values, and the sentences, comments and docstrings in source files; `--write` changes them. It never touches ids, keys, class names, paths, code or `inline code`, and it leaves quoted titles and license texts alone. A line that quotes a British word on purpose (an API's own `"cancelled"`) says `us-spelling: ignore` in a comment. `scripts/ci.sh` runs `python3 scripts/us_spelling.py check` on every changed file (step `us-spelling`), so a British spelling fails the run; the files that hold British English on purpose (the en-GB word map, its tests, license texts) are listed in the script's `EXEMPT`.

British English (`en-GB`) is not a second catalog to keep in step. The screens and the admin make it from the US words as they say them (`frontend/src/core/spelling.js`), changing only the spelling of the text: `Color` becomes `Colour`, never a `{placeholder}` or a select key. The rules come from the same word map the sweep uses (`scripts/us_spelling.py map` writes `frontend/src/i18n/spelling-en-GB.json`). A word with two meanings in US English ("program", "check", "meter", "licensed") is never changed. A catalog registered as `en-GB` wins for any id it holds, for the rare sentence where the words differ, not only their spelling. English from Ireland, Australia, New Zealand and South Africa gets the British words, with its own dates and numbers.

The Android apps get theirs as generated `values-en-rGB/strings.xml` files: run `python3 scripts/us_spelling.py android` after changing `values/strings.xml` (`--check` says whether one is stale). Words still hard-coded outside a catalog stay US English in every locale until they move into one.

### Which language, which units

| Setting | Where | Default |
| --- | --- | --- |
| Language: English (US), English (UK), or each device's own | Design → Look → Language and units (the house), Account → Your language (a person: their admin and their phone) | English (US). A person who has not chosen gets British English in their own admin when their browser asks for en-GB. Walls follow only the house: a Raspberry Pi's browser says en-GB out of the box, so "each device's own" is a choice, never the default. |
| Clock | Design → Look → Clock | As the language writes it for a new house: 12-hour in US English, 24-hour in British English. A house that saved 12-hour or 24-hour keeps it. |
| Temperature | Language and units | As the language uses: °F in US English (and where the region is unknown), °C in British English. |
| Distance | Language and units | As the language uses: miles in US English, kilometers in British English. |

Dates follow the language: "Monday, December 1" in US English, "Monday 1 December" in British English. A device in another language (de-DE) gets its own dates and units, and English words until a catalog for it exists.

The units are for what Homeframe reports itself: its own weather, a tablet's battery temperature, a distance it works out. Home Assistant's readings keep Home Assistant's units: a thermostat set up in °C shows °C. In code, `core/locale.js` (`formatTemperature`, `formatDistance`, `temperatureUnit`) on the screens and in the admin, and `homeframe.core.locale` on the server. Pass dates and times through `formatLocale()` (`core/i18n.js`), never `[]` or `undefined`, so they follow the house rather than the browser's default.

## Writing a message

The screens and the admin use one small subset of ICU MessageFormat (`frontend/src/core/i18n.js`):

```text
{room} is warm                                         a value
{count, plural, =0 {No lights on} one {# light on} other {# lights on}}
{kind, select, door {Door open} window {Window open} other {Open}}
{level, number, percent}                               a number: plain, integer or percent
{at, date, medium}   {at, time, short}                 a date, a time (Intl)
'{'                                                    a literal brace
```

- Plural categories come from the locale (`Intl.PluralRules`): write the ones your language has (`zero`, `one`, `two`, `few`, `many`, `other`). `other` is required. `=0` is an exact match.
- `#` is the number, written the locale's way.
- A value put in is isolated when it is in a right-to-left script, so a name never reorders the sentence around it. Do not add your own marks.
- Keep the whole sentence in one message. Never build a sentence from pieces ("Turn" + " off"): word order differs between languages.
- Ids are stable and say where the words are shown: `window.lights.on`, `alerts.door.open`. Changing English wording keeps the id; changing the meaning makes a new id.

In code:

```js
import { t } from '../core/i18n.js';
el('b', { text: t('window.lights.count', { count: on.length }) });
```

On Android, use `stringResource(R.string.…)` in Compose and `getString` elsewhere, with `plurals` resources for counts.

## The rule for new code

`frontend/tools/i18n-scan.test.js` counts the English sentences each screen, boot page (`frontend/runtime`) and admin file still holds outside a catalog (`frontend/tools/i18n-scan.js`) and compares them with `frontend/tools/i18n-baseline.json`. New words go through `t()`.

The baseline is exact, in both directions:

- A count above its baseline fails: put the words through `t()`.
- A count below its baseline fails too, until the baseline follows it down. When you move a file's words into the catalog (or delete code that held some), run `node tools/i18n-scan.js --write` in `frontend/` and commit the baseline in the same change. `--write` only ever lowers, and prints each line it lowered. This keeps the room a change made from being spent, unnoticed, by the next change's new hard-coded words.
- Renaming or splitting a file moves its count to the new path: rewrite the baseline with `--write --raise` in that change and say so in the review.

## Choosing the language

The house chooses under Design → Look → Language and units, and a person under Account → Your language (above). A screen's address can still pin one with `?locale=<tag>` (for example `?locale=en-GB`, or `?locale=en-XA` below), over both.

## Checking a translation

- `?locale=en-XA` on a screen (or the crawl's `pseudo` variant) shows the pseudo-locale: every catalog sentence accented, a third longer and in brackets. Plain English on screen is a string not yet in a catalog; a cut or overflowing line is one that will break in a longer language.
- The TV app: a debug or qa build (`isPseudoLocalesEnabled`) carries Android's pseudo-locales. `python3 -m tools.tvcrawl run tools/tvcrawl/scenarios/pseudo.json --target <tv>` sets the app to `en-XA` (Android 13+ per-app locales: a Google TV Streamer; on a Shield, pick the language in Settings), reads Home and the screens a server opens, and lists in `result.json` which words came from `strings.xml` (accented, in brackets) and which are plain English still in code. It puts the app back to the system's language at the end. By hand: `adb shell cmd locale set-app-locales app.homeframe.tv --locales en-XA`, and `--locales ''` to undo.
- Right-to-left languages (Arabic): the screens isolate names today, but each line still starts on the left, so a sentence that mixes Arabic and a Latin name can sit in an unexpected order. A full right-to-left layout (the board mirrored, `dir="rtl"` on the page) is not built yet.
- The frontend tests (`frontend/src/core/i18n.test.js`) check every translated catalog against English: each id exists in English, each message parses, and its `{placeholders}` match the English message's. They print how much of English each language covers (`i18n ar: 26 of 40 screen messages`) and which ids are still said in English. That is a report, never a failure.

## Adding a language

1. Make your language's folder, named for its locale: `frontend/src/i18n/<locale>/` (`ar`, `de`, `pt-BR`). Use the language alone unless the words differ by region; `pt-BR` falls back to `pt`, then to English.
2. Copy `frontend/src/i18n/en/screens.json` into it and translate the values. Keep every id and `{placeholder}`. Leave out an id you are not sure of: it is said in English. That is all the code there is: the file is found and loaded on its own, with nothing to register.
3. Optionally, do the same for `admin.json`. It is large, and fine as a pull request of its own.
4. Try it: `?locale=<locale>` on a screen's address. The house can choose it too, when its language is set to each device's own and the device is in that language. The admin's language list is English only until the server accepts more.
5. For the Android apps, copy each `strings.xml` to `values-<lang>/strings.xml` and translate.
6. Run the i18n tests (`npx vitest run src/core/i18n.test.js` in `frontend/`), add a line under "Unreleased" in `CHANGELOG.md`, and open a pull request.
