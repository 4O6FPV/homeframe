# Translating Homeframe

Homeframe is written in US English, and speaks British English too. Its screens also speak Arabic, laid out right to left. This page is how its words move into catalogs so that other languages can follow, and how to add one.

## Where the words live

| Surface | Catalog | Format |
| --- | --- | --- |
| Screens (walls, tablets, phones) | `frontend/src/i18n/en/screens.json` | ICU message subset (below) |
| Admin | `frontend/src/i18n/en/admin/<feature>.json`, one file per feature (below) | the same |
| TV app | `tv-app/app/src/main/res/values/strings.xml` | Android string resources |
| Tablet app | `tv-app/tablet/src/main/res/values/strings.xml` | Android string resources |
| E-ink faces, and the basic view for old iPads (`basic_*`, [BASIC-FACE.md](BASIC-FACE.md)) | `backend/homeframe/eink/words.py` (`WORDS`, per language) | plain strings with `{placeholders}` |

A language is a sibling folder (`frontend/src/i18n/de/screens.json`) or an Android `values-de/strings.xml`. The folder's name is the locale (`ar`, `de`, `pt-BR`). Nothing registers it by hand: `frontend/src/core/i18n.js` finds every `i18n/<locale>/screens.json` when the bundle is built (`import.meta.glob`), and the admin finds every `i18n/<locale>/admin.json` the same way (`admin/components/Shell.tsx`). Each is its own small file in the build, fetched only by a screen or an admin that says that language, so a wall carries English and the one language it speaks, never all of them. A screen paints in English until the file arrives, then redraws.

A missing id falls back to the language's base ("pt-BR" to "pt"), then to English, so a partial catalog is useful from its first line, and English growing a new sentence never breaks a translation: the sentence is said in English until someone translates it.

## Coverage

How much of English each language has, per surface, is counted in one place: `frontend/tools/i18n-languages.js` (`coverage()`). Nothing else keeps its own count.

| Surface | Counted from | Against |
| --- | --- | --- |
| Screens | `i18n/<tag>/screens.json` and the files beside it that load on demand (`calendar`, `nowplaying`, `doorbell`, `meals`, `groceries`, `music`, `wallwatch`, `intercom`, `speaker`, `talk`; not `demo`) | the same files in `i18n/en/` |
| Admin | `i18n/<tag>/admin.json` | `i18n/en/admin/*.json` |
| TV app, tablet app | `values-<lang>/strings.xml` (`values-pt-rBR` for `pt-BR`; a region falls back to its language), `string`, `plurals` and `string-array` names that are not `translatable="false"` | `values/strings.xml` |
| E-ink | the language's entry in `WORDS` | the `en` entry |

US English and British English hold every word (British is made from US English). A surface whose source is not there reads "not measured".

- `node tools/i18n-languages.js` in `frontend/` prints each language's manifest line; `--coverage` prints the table above per language (`--json` for the data) and `--check` fails when a language is under the minimum.
- **The minimum:** a language needs at least 75% of the screens' words (`MIN_SCREENS`) to be listed. The admin's language page shows where each language stands today. The check names each language that is under, how many words it has, and the groups of the missing ones (`doorbell (13), meals (44)`, or the first part of an id such as `window`).
- **CI:** `scripts/ci.sh` runs the check (step `translation-coverage`, no browser) whenever a catalog, an app's `strings.xml`, `eink/words.py`, `core/languages.py` or the tool itself changes (`scripts/ci_select.py`, `is_i18n_trigger`).
- **Admin:** Design → Look → Language and units shows each language's share per surface, from a module the admin fetches when the card opens (`virtual:homeframe/coverage`), so the admin's bundle does not carry it. The deploy's Docker build copies the apps' resources and the e-ink words in for it.
- The screens' share in the pickers (`partial`) now counts the on-demand files too, so a language that lacks the doorbell's words reads as partly translated.
- Each on-demand file needs a loader beside the code that says its words (`registerCatalogLoaders(import.meta.glob(['../i18n/*/<name>.json', '!../i18n/en/**'], ...))`): without one a translation is counted and never shown. A test in `frontend/tools/i18n-languages.test.js` holds every file in `i18n/en/` to this.
- The shares are of the words in the catalogs. Words still hard-coded in the code are not in them: `tools/i18n-scan.js` counts those apart (below).

## Machine-translated languages

Simplified Chinese (`zh`), Traditional Chinese (`zh-Hant`, used for `zh-TW`, `zh-HK`, `zh-MO` and the Hant script) and Japanese (`ja`) are in the screens' catalogs (`frontend/src/i18n/<tag>/`, every file but `demo.json` and the admin's) and in the words of the ESP32 screens and the basic view (`eink/words.py`). **These are machine translations**: no native speaker has read them, so some will read stiffly or wrongly. Each folder holds a `MACHINE-TRANSLATED.md`; while that file is there, the language pickers say "machine-translated" beside the language (`machine` in the languages manifest). If you read one of these languages, please open an issue or a pull request with corrections to the JSON, keeping the `{placeholders}` and the ICU structure; short words matter, since they are drawn on small screens. Delete the marker file once a native speaker has reviewed a language. The admin itself is not translated into them yet (it says English), and the e-ink faces still say English for them (their fonts have no Chinese or Japanese glyphs).

**Fonts.** The screens use the system's Chinese and Japanese fonts: Android, iOS, macOS, Windows and ChromeOS have them. A Raspberry Pi kiosk needs one installed: the agent's installer adds `fonts-droid-fallback` (about 4 MB) for it; a Pi set up before that can run `sudo apt install fonts-droid-fallback`.

## US English, and British English

The catalogs are US English (`en-US`; the folder is `i18n/en/`, and `en` is another name for the same catalog). Write new words, docs and comments people read in US English: color, center, gray, favorite, organize, canceled, license (the noun too), dialog, toward. `python3 scripts/us_spelling.py sweep PATH...` lists British spellings in Markdown prose, catalog values, Android strings, YAML values, and the sentences, comments and docstrings in source files; `--write` changes them. It never touches ids, keys, class names, paths, code or `inline code`, and it leaves quoted titles and license texts alone. A line that quotes a British word on purpose (an API's own `"cancelled"`) says `us-spelling: ignore` in a comment. `scripts/ci.sh` runs `python3 scripts/us_spelling.py check` on every changed file (step `us-spelling`), so a British spelling fails the run; the files that hold British English on purpose (the en-GB word map, its tests, license texts) are listed in the script's `EXEMPT`.

British English (`en-GB`) is not a second catalog to keep in step. The screens and the admin make it from the US words as they say them (`frontend/src/core/spelling.js`), changing only the spelling of the text: `Color` becomes `Colour`, never a `{placeholder}` or a select key. The rules come from the same word map the sweep uses (`scripts/us_spelling.py map` writes `frontend/src/i18n/spelling-en-GB.json`). A word with two meanings in US English ("program", "check", "meter", "licensed") is never changed. A catalog registered as `en-GB` wins for any id it holds, for the rare sentence where the words differ, not only their spelling. English from Ireland, Australia, New Zealand and South Africa gets the British words, with its own dates and numbers.

The Android apps get theirs as generated `values-en-rGB/strings.xml` files: run `python3 scripts/us_spelling.py android` after changing `values/strings.xml` (`--check` says whether one is stale). Words still hard-coded outside a catalog stay US English in every locale until they move into one.

### Which language, which units

| Setting | Where | Default |
| --- | --- | --- |
| Language: English (US), English (UK), Arabic (and any language with a catalog), or each device's own | Design → Look → Language and units (the house), a screen's page → Language on this screen (one screen; an e-ink display's settings), Account → Your language (a person: their admin and their phone) | English (US). A screen uses the house's until it is given its own. A person who has not chosen gets British English in their own admin when their browser asks for en-GB. Walls never follow their browser unless the house says "each device's own": a Raspberry Pi's browser says en-GB out of the box. |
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

## The admin's words: one file per feature

The admin's English catalog is a folder, `frontend/src/i18n/en/admin/`, with one file per feature. The file is named for the second part of the id: `admin.health.check.title` lives in `health.json`, `admin.photoRules.add` in `photoRules.json`. Two branches that add words to different features then never edit the same file.

- **Adding words to a feature that has a file:** add them to that file.
- **A new feature:** make a new file, `frontend/src/i18n/en/admin/<group>.json`, and start every id in it with `admin.<group>.`. That is all: the file is found on its own (`frontend/src/i18n/en/admin.ts` merges the folder with `import.meta.glob`, and the languages manifest reads the same folder), with no list to add it to.
- **Code and tests** import the merged catalog, never a part: `import adminWords from '…/src/i18n/en/admin';`.
- **Feature names** (the household report's list) are `admin.featureName.<id>` in `featureName.json`, the registry's own words (`backend/homeframe/features/registry.yaml`). A test holds the two the same: a feature added or renamed in the registry is added or renamed there too, and other languages translate it in their `admin.json`.
- There is no `frontend/src/i18n/en/admin.json` anymore. A branch cut before the split that still adds words to it moves them to the file for their feature.

`frontend/src/i18n/en/admin.test.js` holds the folder to this: every file is non-empty JSON whose ids all start with its own `admin.<group>.`, no id is written twice (in one file or in two), and the merged catalog is what the admin registers and what every other language's coverage is counted against. Other languages keep a single `admin.json` each.

## The rule for new code

`frontend/tools/i18n-scan.test.js` counts the English sentences each screen, boot page (`frontend/runtime`) and admin file still holds outside a catalog (`frontend/tools/i18n-scan.js`) and compares them with `frontend/tools/i18n-baseline.json`. New words go through `t()`.

The baseline is exact, in both directions:

- A count above its baseline fails: put the words through `t()`.
- A count below its baseline fails too, until the baseline follows it down. When you move a file's words into the catalog (or delete code that held some), run `node tools/i18n-scan.js --write` in `frontend/` and commit the baseline in the same change. `--write` only ever lowers, and prints each line it lowered. This keeps the room a change made from being spent, unnoticed, by the next change's new hard-coded words.
- Renaming or splitting a file moves its count to the new path: rewrite the baseline with `--write --raise` in that change and say so in the review.

## Choosing the language

The house chooses under Design → Look → Language and units, a screen under its own page (Language on this screen), and a person under Account → Your language (above).

### Which language on which screen

A screen says its words in the first of these that is set:

1. **A screen's address**, `?locale=<tag>` (for example `?locale=en-GB`, or `?locale=en-XA` below): for checking a page, over everything else.
2. **The signed-in person's own language**, on a screen that is theirs: their phone, or a browser they signed in on. A person's language never reaches a wall: walls are not anybody's.
3. **The screen's own language**: on its page, "Language on this screen". "Use the house's" (the default) leaves it to the house. A guest room or a grandparent's bedside can speak Arabic while the kitchen speaks English.
4. **The house's language**, which may be "each device's own": then the screen's browser decides, and a language Homeframe has no words for is English with the device's own dates and numbers.

The server makes this choice in one place (`screen_choice` in `backend/homeframe/core/languages.py`) and sends the answer with `hello` (`appearance.locale`), so the screen only resolves "each device's own". The clock and the units follow the language the screen says its words in wherever the house leaves them to the language ("As the language uses"): a screen in British English in a US house reads 24-hour, °C and kilometers.

That includes Homeframe's own weather (#95). The server fetches it once, in the house's units; when neither the weather's place (Settings → Calendars & weather → Weather) nor the house chose the units, its state says `units_follow_language`, and a screen whose language implies other units converts it as it arrives (`core/weather-units.js`; the forecast from `/api/ha/weather/forecast`, which says its `units`, too): °C, km/h and millimeters in British English, °F, mph and inches in US English. A unit the house or the place chose is never converted. Home Assistant's weather keeps Home Assistant's units.

Changing a screen's language reaches it while it runs, without a reload (`runtime/screen-language.js`): the server sends a `language` directive, the screen fetches the language's catalog if it does not have it yet, then switches its words, its `lang` and its direction (right to left for Arabic) and draws the board again. The new language is written into the screen's offline cache, so a reboot paints in it before the server answers. A screen that is off when it changes gets it with its next `hello`.

**E-ink displays** have the same choice in their settings (Language on this display). The server draws their faces, in that language, from their next wake, with Homeframe's own weather in its units as above (`standalone/weather_units.py`). The preview for a display not added yet takes the language too (Screens → E-ink → Preview → Language; `GET /api/eink/preview.png?locale=en-GB`).

**TVs** take it too (#95). A TV's page has the same **Language on this screen** row; its own language, else the house's, is sent with its config (`language`: the tag, which way it is written, and the units and clock it gives where the house leaves them to the language), and the app sets it as its own language, so a TV whose system language is set for its other apps still says Homeframe's words, dates and numbers in the household's. On Android 13 and later that is Android's per-app language (the catalogs are listed in `res/xml/locales_config.xml`); on Android 11 and 12 (a Shield) each screen of the app is made in that language. The house's "auto" leaves a TV in its system language. Dates and times use the language's own patterns ("Thursday 3 December" in British English), and Homeframe's own weather reads in the TV's units, as on the walls.

## Checking a translation

- `?locale=en-XA` on a screen (or the crawl's `pseudo` variant) shows the pseudo-locale: every catalog sentence accented, a third longer and in brackets. Plain English on screen is a string not yet in a catalog; a cut or overflowing line is one that will break in a longer language.
- The TV app: a debug or qa build (`isPseudoLocalesEnabled`) carries Android's pseudo-locales. `python3 -m tools.tvcrawl run tools/tvcrawl/scenarios/pseudo.json --target <tv>` sets the app to `en-XA` (Android 13+ per-app locales: a Google TV Streamer; on a Shield, pick the language in Settings), reads Home and the screens a server opens, and lists in `result.json` which words came from `strings.xml` (accented, in brackets) and which are plain English still in code. It puts the app back to the system's language at the end. A language set this way holds until the server sends the TV a different one. By hand: `adb shell cmd locale set-app-locales app.homeframe.tv --locales en-XA`, and `--locales ''` to undo.
- Right-to-left languages: `?locale=ar` shows the screens in Arabic, laid out right to left; `?locale=ar-XB` is the right-to-left pseudo-locale: the page mirrored, every catalog sentence shown reversed (English that reads forwards never went through a catalog), names and numbers readable. The crawl's `rtl` variant and `scripts/uiqa-crawl.sh rtl` crawl every board in Arabic. The admin crawl's `seeded-rtl` state opens a few key admin pages in Arabic (desk and phone) and fails on a page that is not mirrored, anything pushed off the page, and (as ratchet findings) a sentence said in pieces around a value (`rtl-split-sentence`: say it as one message, `t('id', { name })`) or English whose number or full stop would land at the wrong end (`rtl-english-edge`).
- The frontend tests (`frontend/src/core/i18n.test.js`) check every translated catalog against English: each id exists in English, each message parses, and its `{placeholders}` match the English message's. They print how much of English each language covers (`i18n ar: 26 of 40 screen messages`) and which ids are still said in English. That is a report, never a failure.

## Right to left

Arabic, Hebrew, Persian and Urdu (and any tag with an Arabic or Hebrew script subtag) are written right to left. The table is `RTL_LANGUAGES` in `frontend/src/core/i18n.js` and in `backend/homeframe/core/languages.py`. When the active language is one of them, `core/i18n.js` puts `dir="rtl"` and `lang` on the page's root, and the whole layout mirrors:

- **Stylesheets say start and end.** Margins, paddings, positions, borders and text alignment are logical properties (`margin-inline-start`, `inset-inline-end`, `text-align: start`). `frontend/tools/physical-css.test.js` fails on `margin-left`, `padding-right`, `left:`, `text-align: right` and lopsided shorthands in the screens' and the admin's CSS. A line that is physical on purpose says why in a comment on that line: `/* rtl-physical: <why> */`. What CSS has no logical form for reads `--hd-inline-sign`, `--hd-to-inline-end` and `--hd-inline-start-side` (`runtime/css/tokens/root.css`), which flip right to left.
- **Icons that point along the line mirror.** Chevrons, Back and the keyboard's backspace (`core/icons.js` `m`, `.hd-icon--flip`; `.hda-flip-rtl` in the admin). Play and pause, a clock, a chart, a map, a camera view and numbers do not.
- **Media stays left to right.** A track's previous, play and next buttons and its timeline run left to right in every language, as Material's bidirectionality guidance has it (they depict the tape, not the reading). So do a TV remote's D-pad keys, and a timeline's own arrow keys (Right moves forward in the track). A round dial keeps Right for up. Everything else that moves along a line mirrors: sliders and level bars fill from the right, drag-to-dim follows the finger toward the reading end, arrow keys on a slider or a tab list move along the reading direction (`inlineStep`), and a page slides in from the reading end.
- **A surface with none of the language's words stays left to right.** An admin in a right-to-left language with no `i18n/<locale>/admin.json` yet stays in English, left to right, with `lang="en"`: English mirrored, and read aloud in an Arabic voice, helps nobody. It mirrors once that file holds words, as Arabic's does. A sentence a right-to-left screen says in English (not translated yet) is isolated left to right, so its full stop stays at its end. In the admin, a sentence a component still holds outside a catalog gets the same isolation where it is the whole of its element (`frontend/admin/hooks/usePageTextIsolation.ts`); one written in pieces around a value or an element is not touched until it is said from a catalog. `?locale=ar-XB` on the admin's address lays it out right to left anyway, for checking a page.
- **Names stay whole.** A name put into a sentence is isolated when it runs against the page: a right-to-left name on a left-to-right page, and on a right-to-left page a Latin one ("Living Room 2" keeps its number). Do not add your own direction marks.
- **Fonts.** Every font stack falls back to Noto Sans Arabic (SIL OFL) right after its own face. The screens fetch it only when Arabic letters are on the glass. The e-ink renderer sets Arabic with it, shaped (joined letters, right to left) by Pillow's raqm layout.
- **Android.** The TV and tablet apps support right to left: Compose lays them out by the app's language (a TV's: its screen's, sent by the server). Both carry Arabic strings (`values-ar/strings.xml`, every string and plural of `values/strings.xml`, written by the project and waiting for a native speaker's review). Words still hard-coded in the apps' code (most of the TV's screens) are English until they move into `strings.xml`: there a TV in Arabic shows English words in a mirrored layout, with Arabic dates and digits. Arabic plurals carry all six forms (`zero`, `one`, `two`, `few`, `many`, `other`). Media transport and track progress stay left to right there too, and the D-pad's Left and Right follow the mirrored screen where they mean previous and next (the camera grid, favorites, a level). Try it on a debug or qa build with Android's right-to-left pseudo-locale: `adb shell cmd locale set-app-locales app.homeframe.tv --locales ar-XB`. The tablet app's page mirrors itself.

### Digits

Numbers and dates are Intl's for the chosen tag. For bare `ar`, current browsers (CLDR 42 and later) write Western digits (123) with Arabic month and day names. Regional tags follow their region (`ar-EG`, `ar-SA` write Arabic-Indic digits: ١٢٣). The pickers offer Arabic twice: as Intl writes it, and "digits ١٢٣" (`ar-u-nu-arab`), which asks for Arabic-Indic digits whatever the browser's default. `-u-nu-latn` asks for Western ones. The extension changes the digits only: the words are the language's catalog. The server accepts a catalog's language with a region or a numbering system (`homeframe.core.languages`).

### For translators

- Translate words, not directions: a sentence never says "on the left" for something the layout puts at the start. If English has one, ask for it to be reworded.
- Leave `{placeholders}` where the grammar wants them. The value is isolated, so it keeps its own direction.
- Punctuation and numbers are your language's: write the Arabic comma (،) and question mark (؟) in Arabic text; numbers come from `{n, number}` and `#`, never typed.
- Check a screen with `?locale=<tag>` and with `?locale=ar-XB` for layout alone.

## Adding a language

1. Make your language's folder, named for its locale: `frontend/src/i18n/<locale>/` (`ar`, `de`, `pt-BR`). Use the language alone unless the words differ by region; `pt-BR` falls back to `pt`, then to English.
2. Copy `frontend/src/i18n/en/screens.json` into it and translate the values. Keep every id and `{placeholder}`. Leave out an id you are not sure of: it is said in English. That is all the code there is: the file is found and loaded on its own, with nothing to register.
3. Optionally, translate the admin too, as one file: `frontend/src/i18n/<locale>/admin.json`, holding the ids of every file in `frontend/src/i18n/en/admin/` together. It is large, and fine as a pull request of its own.
4. Add the tag to `CATALOGS` in `backend/homeframe/core/languages.py` (a test holds it the same as the catalog folders). The languages manifest (each language, its direction and how much of English it covers) is made from the catalogs whenever the frontend is built or tested (`frontend/tools/i18n-languages.js`), so there is no file to regenerate; `node tools/i18n-languages.js` in `frontend/` prints it. The admin's language pickers then list it, with its coverage while it is partial. Try it with `?locale=<locale>` on a screen's address.
5. For the Android apps, copy each `strings.xml` to `values-<lang>/strings.xml` and translate.
6. Run `node tools/i18n-languages.js --check` in `frontend/`: the language needs at least 75% of the screens' words (see Coverage) to be listed.
7. Run the i18n tests (`npx vitest run src/core/i18n.test.js` in `frontend/`), add a changelog fragment (`changelog.d/<short-name>.md`, see `changelog.d/README.md`), and open a pull request.
