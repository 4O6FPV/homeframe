# Local CI

The full suites take a long time (the backend alone is minutes, vitest and
Gradle more), and the build host is often also the house's own server. So a change
runs **the tests it touches**, and the full suites run **once a week** when the
host is quiet.

## What to run when

| When | Run | Where | How long |
|---|---|---|---|
| before every `ci.sh`, and after every fix | `scripts/ci.sh --lint --base shore-up` | here, no runner | 10 to 20 s (a changed shell script adds shellcheck: 12 s) |
| on a branch, as often as you like | `scripts/ci.sh --fast --base shore-up` | the runner | minutes (264 s measured, below) |
| one failing crawl job | `scripts/ci.sh --crawl-only board@variant` | the runner | minutes |
| the merged batch, before a deploy | `scripts/ci.sh` (the deploy gate) | the runner, lane 1 | about 40 min |
| weekly, and before a publish | `scripts/ci.sh --full` | the runner | hours |
| every night (a timer) | `scripts/pilab-nightly.sh`: the Pi lab, a backstop | the runner, all of it | about an hour |

`--lint` first: on 2026-12-08 the branch runs went red three and four times
each on a British spelling, a ruff line and an import order, and each cost a
whole run of 20 minutes and more to find out. `--fast` tests what the branch's
changes reach; the whole suites and the browser steps run once, on the merged
batch, where they ran again anyway ("Lint" and "Fast" under Speed, below).

## Per change: `scripts/ci.sh`

```
scripts/ci.sh --lint          # the cheap checks, here, in seconds
scripts/ci.sh --fast          # a branch's check: what its changes reach, no browser steps
scripts/ci.sh                 # changes since the last deployed build
scripts/ci.sh --base main     # changes since a ref
scripts/ci.sh --plan          # print what would run and why; run nothing
scripts/ci.sh --full          # every suite
scripts/ci.sh --keep-going    # run every step, whatever is red
scripts/ci.sh --fail-fast     # stop at the first red step
scripts/ci.sh --report        # print the last run's report again
scripts/ci.sh --crawl-only kitchen@larger-text --repeat 3 --load   # one crawl job, alone
```

It takes `git diff BASE HEAD` plus anything uncommitted or untracked, maps each
file to a test set (`scripts/ci_select.py`), prints the choice and the reason
for each, runs the steps one at a time, and ends with `CI-GREEN <sha>` or
`CI-RED <sha>`, under one report of what was red, flaky, warned about, reused
and not run ("Speed" below). A red run exits nonzero.

The default base is the last deployed commit: the `deployed-sha` file the deploy
writes into the state directory, then the commit tag of the image the running
container uses. If neither is there, it uses `HEAD~1`.

| Changed | Runs |
|---|---|
| `backend/homeframe/<module>` | backend and agent test files that import the module or name it in a string (`monkeypatch.setattr("homeframe.x.y", …)`), unit and integration. If none do, it runs the tests of the modules that import it, up to two levels up. Ruff runs on every changed `.py` file. |
| a module with routes (`backend/homeframe/api/*`, any other `APIRouter`) | also every test file that names one of its routes' paths, since most tests reach a route through the HTTP app and import nothing of it. A route is known by its path up to the first `{parameter}` (`/api/dashboards/{id}/publish` is `/api/dashboards`; `/api/brief` is not `/api/briefs`), so tests of its neighbors under the same path run too. A path the module does not spell out (a constant from another module) chooses nothing and is named in the plan's notes. What it costs is below the table. |
| a backend or agent test file | that file |
| anything that runs backend tests | step `pytest-public`: the tree copied and published as `scripts/make-public-history.sh --owner homeframe --repo homeframe` would publish it (`scripts/set-owner.sh` fills the placeholders), and the backend tests that touch `set-owner.sh`'s files (a module, its route or its path) or a placeholder run on that copy. Code that only breaks once the placeholders are filled (a sentinel, the gallery's address) is red here, not first on GitHub |
| package data (`homeframe/pages/*`, fonts) | tests of the modules that read the file by name; the full suite if nothing names it. A page (`homeframe/pages/*`) also runs the frontend tests that name it (`SERVED_PAGES` in `scripts/ci_select.py`): its script run in jsdom (`src/core/login-page.test.js`, `basic-face-page.test.js`) and, for the basic view's three files, the old-WebKit guard (`tools/old-webkit.test.js`: `basic.js` parses as ES5 and names nothing iOS 12 lacks, `basic.css` uses no `gap`, `clamp()`, `:is()` or logical properties; [BASIC-FACE.md](BASIC-FACE.md)) |
| `agent/hadash_agent/<module>` | the same import scan over the agent and backend tests |
| `frontend/` sources | (`--fast`: `vitest related` plus the tests that read the tree, see "Fast") the full vitest suite (the invariant tests, such as component names, the design-rules ledger and the source scans, read the whole tree off disk, so `vitest related` cannot find them), `tsc --noEmit` only if a `.ts`/`.tsx` file changed, and eslint on the changed files that `npm run lint` covers |
| `tv-app/app/`, `tv-app/tablet/` | that Gradle module's `testDirectDebugUnitTest`, `lintDirectDebug`, `lintPlayDebug` and `bundlePlayRelease` (an unsigned AAB: the Play build still builds), and the same for the Amazon Appstore's fallback build (`lintAmazonDebug`, `bundleAmazonRelease`) with `checkAmazonReleaseStoreManifest` and `checkPlayReleaseStoreManifest` (the amazon manifest has no "Display over other apps" and no home-screen activity, the play one still has both: docs/store/AMAZON.md) |
| `tools/tvcrawl/`, `tools/uiqa/` (not their README) | that kit's stdlib unit tests, `python3 -m unittest discover -t . -s tools/<kit>/tests`, on the host |
| the third-party licenses: the lockfiles, `licensing/`, `scripts/third-party-notices.py`, `THIRD_PARTY_NOTICES.md`, a Gradle build, any font, sound, image or model, and shipped frontend sources (a new import can make a package shipped) | the `tools/licences/` unit tests, then step `notices`: `THIRD_PARTY_NOTICES.md` regenerated from this tree's npm and pip packages (Android from the committed `licensing/android-deps.json`) and compared with the committed copy, the license policy, and the apps' `licences.json`. When it is stale the step is red and the current file is in `logs/<sha>/notices/` |
| an Android dependency: a Gradle build (`tv-app/**/*.gradle.kts`), `tv-app/gradle/`, `licensing/android-deps.json`, the apps' `licences.json`, `scripts/third-party-notices.py` | step `android-notices`, after the android lanes: both apps' release runtime classpaths resolved in the lane's Gradle home (the POMs the lanes fetched), and from them `licensing/android-deps.json`, THIRD_PARTY_NOTICES.md and both `licences.json` written and compared with the committed copies, with the policy over the Android libraries, as GitHub's licenses job does with the `android-licences` artifact. Stale: red, and the current files are in `logs/<sha>/notices/` at their own paths |
| `custom_components/`, `ha_tests/`, `hacs.json` | `scripts/test-ha-integration.sh`: the integration's suite on the current stable Home Assistant ([below](#the-home-assistant-every-push-is-tested-against)) |
| `image/` (the Pi image, the mini PC setup stick in `image/pc/live`, its screens and boot pictures in `image/brand`, the text installer, the Imager list), `.github/workflows/` (image/tests checks the image workflow) | `pytest image/tests` (step `image-tests`, in the backend's test venv): the build files' checks, no build. The built ISO is tried by hand in the VM driver before a release ([RELEASING.md](RELEASING.md)) |
| `.github/workflows/*.yml` | actionlint over every workflow (step `actionlint`), the same version as GitHub's `workflows` job: ci.sh reads the `rhysd/actionlint:<version>` tag from `ci.yml`. A workflow GitHub would refuse is red here first (one reached GitHub on 2026-12-02) |
| a shell script GitHub's `shell` job checks: `agent/*.sh`, `deploy/*.sh`, `tv-app/scripts/*.sh`, `scripts/*.sh` (top level only, as the job's globs) | step `shellcheck`: `bash -n`, then `shellcheck -S warning` over all of those files, with the `koalaman/shellcheck` image of the release GitHub's runner ships ([the pin](#what-github-runs-that-we-run-too)). 12 s; also in `--lint` |
| `addon/config.*`, `addon/build.*`, and `ci.yml` (it pins the linter) | step `addon-lint`: the add-on linter of GitHub's `addon-lint` job on `addon/`, built once per host from the commit `ci.yml` pins. 1 s; also in `--lint` |
| `custom_components/` | step `hassfest`: Home Assistant's validator, the image GitHub's `hassfest` job runs, beside `ha-integration`. 10 to 30 s; not in `--lint` |
| what the small ESP32 touchscreens' ESPHome configs are written from: `backend/homeframe/esp/*.py`, `scripts/esphome-check.sh` | step `esphome-config`: `scripts/esphome-check.sh`, which writes a config for every board and every made-up room in `backend/homeframe/esp/samples.py` and has ESPHome itself read each one (`esphome config`, in the `esphome/esphome` container at the version `boards.py` names, so the image is pinned). No toolchain, no build: seconds once the image is on the runner (about 1 GB). It needs the network the first time, for the image and the fonts ESPHome fetches from Google Fonts, which stay in a volume per lane (`homeframe-ci-esphome-lane<n>`). Compiling a config is by hand (`--compile`, [ESP32-SCREENS.md](ESP32-SCREENS.md)): it downloads several GB of toolchain |
| the docs site: `mkdocs.yml`, `docs/`, `tools/mkdocs/`, the root `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md` | `mkdocs build --strict` (step `docs-site`, MkDocs from `docs/requirements.txt` in its own volume): a broken link or a nav entry with no page is red |
| what a board draws (`frontend/src`, `frontend/runtime`, the crawl page and gate; not tests or docs) | the UI crawl gate's fast set (`scripts/uiqa-crawl.sh fast`). It also runs when that tree differs from the last committed tree the crawl passed on (`$HOMEFRAME_CI_STATE/uiqa-crawled-tree`), whatever the diff against the base: a merge whose own diff touched no board can still ship board code the crawl never passed together |
| what shapes the server's answers to the demo house: the API routes (`backend/homeframe/api/`), the models, `*/model.py`, `*/models.py`, `*/admin.py`, `panels/`, `alerts/`, the lockfile, the mock Home Assistant, `demo/`, the capture and the drift check, the committed fixtures | the demo drift check (step `demo-drift`, below) |
| what decides how a screen behaves with its server or Home Assistant away (#134): the runtime's `boot-*` and `alarm-ring` modules, `core/connection.js`, `core/alarms.js`, `core/health.js`, `runtime/main.js`, the service worker, the alarms service, `demo/run.py`, the check and its script | step `outage`: `scripts/uiqa-outage.sh` starts the demo image with its outage control (`HOMEFRAME_DEMO_CONTROL_PORT`) and drives a bedside screen in Chromium while the real server process is stopped and started again, then the demo house's Home Assistant (`tools/uiqa/crawl/outage.py`, checks OUT-1 to OUT-3): a calm "Reconnecting…" within 8 s, no error page, blank glass or reload, the clock keeps time, an alarm rings at its time with the server down, its Dismiss reaches the server once it is back, and the Home Assistant notice comes and goes. About four minutes |
| what the custom tiles' sandbox is made of (#42, [CUSTOM-TILES.md](CUSTOM-TILES.md)): `backend/homeframe/tiles/` (the frame document, its policy, the relay, the renderer, the keeper, the tile API), `frontend/src/core/custom-tiles.js`, `frontend/src/pages/window-custom.js`, the spec, its script, `playwright.tiles.config.mjs`, and the lockfile (it pins `@playwright/test`, and with it the browsers) | step `tiles-sandbox`: `scripts/tiles-sandbox.sh` runs `frontend/e2e/custom-tiles-sandbox.spec.mjs` in the Playwright image of the pinned `@playwright/test`, on a Docker network with no way out. Hostile tiles in Chromium and Firefox (one after the other; what an engine answers differently is said in the spec's header), and in WebKit, where no tile runs yet, that none starts and nothing reaches the attacker's server against the frame the server's own code builds and the board's real bridge: the board's page, cookies and storage, requests of every kind from the tile's worker, markup and addresses written as a tree or as text, loops and floods (with a counter on the board's own thread and a press on the board itself), the busy budget, the device's features, another tile, name lookups (read from the browser's net log, with controls that prove a lookup would have been seen), messages built to confuse the keeper and the bridge; and, run inside the frame's own page, what stands behind the renderer. About seven minutes; a browser step, so not in `--fast` or `--lint` |
| what signing in and out with an identity provider is made of (#140, #239, [OIDC-SIGN-IN.md](OIDC-SIGN-IN.md)): `backend/homeframe/api/oidc.py`, `auth/oidc.py`, `auth/oidc_logout.py`, `auth/sessions.py`, the check and its script | step `oidc-providers`: `scripts/oidc-providers.sh` builds this tree's Homeframe image and starts Keycloak and Authentik (with its Postgres) from pinned images on a Docker network with no way out, under made-up names, accounts and secrets made up per run; `tools/ci/oidc_e2e.py` then signs in through each and checks Homeframe-initiated sign-out, the provider's back-channel and front-channel logout ending one session and the AI assistant approved in it, and the front-channel page's headers; for Keycloak, Chromium (Playwright) signs out on Keycloak's own page, which must frame Homeframe and end the session, and another origin's frame must be refused ([OIDC-PROVIDERS.md](OIDC-PROVIDERS.md#checked-against-real-providers)). A few minutes once the images are on the runner (about 1.5 GB the first time); not in `--fast` or `--lint` |
| what realtime voice on a wall screen is made of (#241, [REALTIME-VOICE.md](REALTIME-VOICE.md)): `backend/homeframe/voice/realtime/`, `api/voice_realtime.py`, the page's `runtime/realtime-voice.js` and `intercom-audio.js`, the agent's `voice.py`, the check and its script | step `realtime-browser`: `scripts/realtime-voice-browser.sh` builds this tree's demo image and runs it on a Docker network with no way out, with the pretend provider (`HOMEFRAME_REALTIME_STUB=1`, `voice/realtime/stub.py`); `tools/ci/realtime_browser.py` turns realtime voice on for the demo's kitchen wall, opens its board in headless Chromium (Playwright) with a generated WAV as the microphone, hands the page the wake word with the agent's own script, and checks the edge light, the answer played at 24 kHz, the answer stopped when talked over, the key never on the page, and the server's log of the light it switched for that screen. A few minutes, most of it the image; not in `--fast` or `--lint` |
| what goes into the screens' runtime bundle or the admin's: `frontend/src`, `frontend/runtime`, `frontend/admin` (not tests or docs), `vite.config.js`, `vite.admin.config.js` and what they load (`scripts/legacy-css.mjs`, `tools/i18n-languages.js`), `package.json`, the lockfile, the budget script | step `bundle-budget`: `frontend/scripts/check-bundle-budget.mjs`, the check the deploy's Docker build runs (start-up bundle within 292 KB gzipped, under NFR-2's 300, no framework in it, the on-demand and old-browser caps; and the admin's whole JS and CSS within 600 KB gzipped, held a little above its size of 586 KB when its budget was added, issue 192: raise `ADMIN_BUDGET_BYTES` in the change that needs more). It reuses the runtime and admin that this run's `admin-crawl` or `demo-drift` step built, else it builds both first. Before this step a deploy failed on the budget (issue 76) |
| anything | `scripts/check-private.sh`, on every run, `scripts/us_spelling.py check` on the changed files (step `us-spelling`): a British spelling in their words, comments or docs is red ([TRANSLATING.md](TRANSLATING.md#us-english-and-british-english)), and `scripts/set-owner.sh --check-listed` (step `owner-files`): every file with a publish-time placeholder (the owner and repository words `set-owner.sh` fills) is in its `FILES` or `EXCLUDE`, or the publish would stop on it (it did three times), and `scripts/changelog.py check` (step `changelog`): every changelog fragment in `changelog.d/` is well formed, so folding them into `CHANGELOG.md` never stops on one |

**What the routes rule costs** (counted over the tree on 2026-12-09: 373
backend test files, about 5300 tests). For a one-file change under
`backend/homeframe/api/`, half of the 90-odd modules with routes choose 5 test
files or fewer (about 70 tests), which is seconds. The busy paths cost more:
`api/dashboards.py` went from 3 test files (none of which published a board)
to 51 (about 815 tests, 15% of the suite), and the nine routers under
`/api/panels` choose 91 to 95 files (about 1450 tests, 27%). By the whole
suite's 218 s on a calm lane ("The quick loop", below) that is under a minute
more for `dashboards.py` and about a minute for a panels router, and more on a
busy runner; estimated from the counts, not yet measured on a run.
`tools/ci/tests/test_select.py` fails if one of them comes to choose a third of
the suite, which would mean the match wants narrowing (a route's whole path
rather than its start).

**Escalation to the full suite.** A change to a shared file runs that area's
full suite. The list is `ESCALATE` in `scripts/ci_select.py`:

- backend: `settings.py`, `context.py`, `app.py`, `api/routers.py`, `homeframe/models/*` (the
  shared schemas), `conftest.py`, the test doubles, `pyproject.toml` and
  `requirements.lock`
- frontend: `package.json`, the lockfile, the vite, vitest, tsconfig and eslint
  configs, the languages manifest plugin every build and test uses
  (`tools/i18n-languages.js`), `test-setup.js`, `test-clock.js`, and the widget contract (`src/widgets/contract.js`)
- Android: the root Gradle files and the toolchain image

A deleted frontend source file also escalates, because its importers can't be
found from the diff.

Docs, deploy files and scripts run nothing except check-private. The output
lists each of them as `not tested: …` so it's clear what was skipped.

**Red means red.** vitest exits 1 when there is an unhandled error or rejection,
even when every test passed. `ci.sh` reports that run as red and says why. It
also checks the log, so a later vitest that exits 0 on unhandled errors still
fails.

**Twice, at two times.** The frontend tests run at a fixed clock and time
zone (`frontend/test-clock.js`: Wednesday noon, UTC, unless
`HOMEFRAME_TEST_CLOCK` / `HOMEFRAME_TEST_TZ` say otherwise), never the host's.
The `vitest-clock` step then runs the same selection at 01:45 on the night
Lord Howe Island's DST ends (`Australia/Lord_Howe`, +10:30/+11). A test that
needs a time of day pins it (`pinClock(...)`, or fake timers and
`vi.setSystemTime`); one that only passes at the default goes red there.

**Result.** Each run writes `runs/<sha>.json` and `last.json` to
`$HOMEFRAME_CI_STATE` (default `~/.local/state/homeframe-ci`). The record holds
the sha, base, changed files, chosen sets, each step's status and time (`ok`
or `flaky`: it ran green here; `reused`: from which tree, which run and when;
`fail`; `skipped`, with why), the overall result, and `green_for_sha`. Each
step's full log is in `logs/<sha>/`, with the run's report (`report.txt`,
`report.json`). A run with uncommitted changes is recorded, but it is never
green for the sha, because the tests didn't run on that commit's tree.

**In parallel.** The backend and agent suites run under pytest-xdist
(`-n <workers> --dist worksteal`), and vitest forks that many workers (each
runs one test file after another, every file in a vm context of its own; see
"The frontend suite" under Speed). The worker count is the number of cores the run may use: `CI_CPUS` when it is
capped (3 on the house server), every core on a runner. `CI_WORKERS` overrides
it, and `CI_WORKERS=1` runs pytest in one process, as it did before. A test
must be safe beside itself in another process: ports from the OS (`bind(0)`),
files under `tmp_path`, no fixed paths outside it, and no reliance on another
test having run first.

**No test leaves the machine.** Both conftests (`backend/tests`, `agent/tests`)
refuse any `connect` to an address off loopback (`ENETUNREACH`, at once), and
the test that tried fails, naming the address. Every service a test talks to
is a double on 127.0.0.1. Before this guard, two tablet tests port-scanned a
made-up tablet's address from the house server, 31,000 connects per test.

The UI crawl (`tools/uiqa/crawl/gate.py --jobs N|auto`, `UIQA_JOBS`) runs
its work as jobs, each in its own browser and DevTools port: one per board
state, per phone of the music probe, per theme. The longest start first (their
last durations are kept in `~/ci/uiqa/timings-<set>.json` on a runner), and the
report keeps the serial order. A local run uses 1 job, as before. A runner uses
`auto` (see "UI crawl jobs" under Runner): another browser starts only while
the host has room for it.
`CI_UIQA_SET=fast|full|none` picks the crawl's set whatever the plan chose:
`--full` with `CI_UIQA_SET=fast` runs every suite with the fast crawl. The full
set is 26 board states, about ten minutes each.

**Load.** When the steps run here, only one `ci.sh` runs at a time (`flock` on
the state directory); a second run waits. Containers run at a reduced CPU
weight (`CI_CPU_SHARES`, default 512), under `nice`, and capped at `CI_CPUS`
cores (default 3; 0 lifts the cap).

**Caches.** The backend test venv is in the `homeframe-ci-py312-xdist` volume and is
reinstalled when `requirements.lock` (or the test extras in `ci.sh`) changes.
Ruff is in `homeframe-ci-ruff`. `frontend/node_modules` gets `npm ci` when the
lockfile hash changes. Gradle uses `homeframe-gradle-merge`, which
`HOMEFRAME_CI_GRADLE_VOLUME` overrides. On a runner every volume is per lane
(`homeframe-ci-py312-xdist-lane1`, `homeframe-gradle-merge-lane1`, ...), so two
lanes on two lockfiles never reinstall a venv under each other, and two Gradle
builds never meet on one Gradle home's cache locks. A lane's Gradle home starts
as a copy of the shared one (its downloads), made the first time the lane builds.

## Speed: two gates, one report, credit, flaky steps

A default `scripts/ci.sh` run is the **deploy gate**: what the change touches,
lint, types, the crawls whose inputs changed. `scripts/ci.sh --full` is the
**publish gate**: every suite, the full crawl set, both apps built.
`publish-public.sh` is to refuse a tree without a green `--full` record
(`scripts/ci.sh --check-publish` exits 0 only then), and the weekly full run
(below) makes one. The deploy gate stays absolute: a red run never deploys. A
sha is deployable only when every step its plan names either ran green on that
tree or is covered by a result whose inputs are provably the same.

**What a red step does.** The cheap, deterministic checks run first:
check-private, us-spelling, owner-files, changelog, ruff, eslint, `tsc`,
`secrets` (gitleaks with `.gitleaks.toml` over the changed files, as GitHub's
job and `publish-public.sh` run it), `actionlint`, `shellcheck`, `addon-lint`
and `tools` (the tools' stdlib unit tests, about 80 s). All of them run, so one run names every cheap
failure, and when one is red **the run stops there**, before the suites: a
release on 2026-12-05 failed ruff in 2 s and ran on for an hour before saying
red, and that must not come back. They take seconds, their fix takes a minute
and often edits the files the suites read, and a red `secrets` or
check-private means the commit itself has to change.

Past that point a red step **does not stop the run**. Until 2026-12-08 it did,
and one intermittent crawl finding made a release run red three times: each
time the steps after the crawl were skipped (nobody knew whether they were
green), a one-file fix was committed, and every step started again. Now the
other steps run, their green results are kept (per-step credit, below), and
the run ends with one report. One exception: when `npm-deps` is red, the steps
that need `node_modules` are not run, since they could only fail for that.

| | |
|---|---|
| default | the cheap checks all run; a red one stops the run before the suites; after that everything runs |
| `--keep-going`, `CI_KEEP_GOING=1` | everything runs, whatever is red (the weekly full run) |
| `--fail-fast`, `CI_KEEP_GOING=0` | stop at the first red step |

**One report.** Every run ends with one block, printed above its `CI-GREEN` or
`CI-RED` line and kept as `logs/<sha>/report.txt` and `report.json`
(`scripts/ci_report.py`): every red step with its findings (for the crawls one
line each: the job as `board@variant`, the surface, the check, the detail, the
host's load, and the first try and the retry folded into one line; for the
suites the failed tests; else the log's last lines), every `FLAKY` step with
what failed first, every `WARN` the crawls printed, what the last red crawl
found beside what this one found, what was not run and why, and each step
reused and from where. `scripts/ci.sh --report [REF]` prints it again (the
deploy gate's run of that commit, else the newest of its `--fast`,
`--preflight` or `--crawl-only` runs). The steps' own logs stay where they
were, for the details.

```
===== CI report 9c489fbd: RED (deploy gate, not deployable; 1520 s, runner lane 2; 2026-12-08T17:27:02)
RED (1)
  uiqa-crawl (1131 s, failed its retry too)
    kitchen@larger-text | Front door#1 > Back yard | INV IMG-POP | hd-camera__frame > hd-camera__still (...) drawn before it loaded [first drawn unloaded: src blob: class "hd-camera__still" ...]  (host load 10.2; first try + retry)
PREVIOUSLY RED in the crawl of 16b4c7fb (2026-12-08T21:01); those jobs ran first
  kitchen@arranged: was red, now green
  kitchen@larger-text: still red
WARN (2): judged, not red
  uiqa-crawl: kitchen@rtl | House#1 > Recipes (back) | WARN-GHOST | over 400 ms at the first try, ...
NOT RUN (1)
  uiqa-crawl jobs: kitchen phone ...: the jobs red in the last crawl were red again (phase 1)
REUSED (3): green earlier, nothing changed since that would run them
  pytest-backend: tree 5d1c2e9a (16b4c7fb, 2026-12-08T21:01; step credit)
RAN GREEN (14): check-private us-spelling ...
===== logs: ~/.local/state/homeframe-ci/logs/9c489fbd...
```

**Credit for green steps.** A step that ran green in any earlier run, red or
green overall, is not run again while its inputs are unchanged
(`scripts/ci_reuse.py steps`). A step's inputs are defined by the rules that
decide whether it runs at all: the diff from the tree where it ran green to
this tree is put through `scripts/ci_select.py` and then through `ci.sh`'s own
list of steps (`ci.sh --steps-of`, the same `run_steps` a run executes), and if
that diff would not run the step, its result stands. So after a red crawl and
a fix to one frontend file, the frontend steps and the crawls run again, and
the backend, Android and Home Assistant steps are reused. The record says
which, per step: `"status": "ok"` or `"flaky"` (it ran green here), or
`"status": "reused"` with `from_tree`, `from_sha`, `when` and `by` (`step
credit`, or `input key` for the content-addressed three below). The record is
`green_for_sha` only when every step is one of those; `fail` and `skipped` are
red, and so is a reused step that names no source. A record with reused steps
is as old as its oldest one (`tested_at`), so reuse never makes an old result
look new.

A run's green step gives credit only when that run was: on a clean tree (a
dirty tree earns none and uses none); a deploy-gate or full run (not `--fast`,
`--preflight` or `--crawl-only`); without a coverage-reducing override
(`CI_UIQA_SET`, `UIQA_BOARDS`, `CI_VITEST_ARGS`); at most `CI_REUSE_MAX_AGE_H`
(72) hours ago; made by the same CI machinery (`scripts/ci.sh`,
`ci_select.py`, `ci_reuse.py`, `ci_flaky.py`, `ci_report.py`, byte for byte: a
fix to any of them, or to the selection rules, invalidates everything); of a
commit that is an ancestor of HEAD, or the same tree; and covering at least
what this run is asked to cover (a full run, or its `base` no newer than this
run's). Besides:

- a diff that touches anything under `scripts/` gives no credit at all: a
  step's own harness lives there (`test-ha-integration.sh`, `us_spelling.py`),
  and no selection rule names it;
- a step whose newest run on this line of commits was red runs again: an older
  green is never taken past a newer red;
- the always-run checks (check-private, us-spelling, owner-files, changelog,
  secrets) and `npm-deps` are never reused (seconds; `npm-deps` is left out
  when every step that reads `node_modules` is reused);
- `--full`, `--no-reuse` and `CI_REUSE=0` reuse nothing.

**What credit cannot see.** The tree hash holds the code, not the
environment: a floating container image (`python:3.12-slim`, `node:22`), the
runner's installed tools, its Docker, the Playwright image behind a pin. A
step reused for three days did not run against what moved under it in those
days. That is what the weekly full run is for: it reuses nothing, and the
72-hour age keeps any one result from standing in for longer than that.
Selection is also only as good as its rules: a test that depends on a file no
rule ties to it is reused, exactly as it is left out of a targeted run today.

**The nearest green tree.** A run diffs against the requested base (the
deployed build, or `--base`) unless an earlier green run's commit is an
ancestor of HEAD and nearer (fewer changed files): then it diffs against that
commit (`scripts/ci_reuse.py base`). The record's `base` stays the oldest
commit whose changes are covered, so the deploy gate in `homelab.sh` reads it
unchanged; `diff_base` says what the run diffed against, `reused_from` which
record. An identical tree diffs to nothing: only check-private, us-spelling,
owner-files, changelog and secrets run, here, in seconds, no lane taken, and
the line names the earlier run's logs. This is as sound as targeted selection
itself: a test no file of diff(green, HEAD) selects sees the inputs it passed
on. A record is only used when it is green on a clean tree, at most
`CI_REUSE_MAX_AGE_H` (72) hours since its tests ran, made by the same CI
machinery, with no coverage-reducing override, and covering at least what was
asked. Per-step credit is the same reasoning one step at a time, which is why
it can also take a red run's green steps.

**Content-addressed crawls.** The UI crawl, the admin crawl and the demo site
run exactly when the inputs they read have not passed them yet, on any
branch: `scripts/ci_reuse.py input-key <step>` hashes `git ls-tree` of their
paths (tests and docs left out; the crawl's key also names its set and the
frontend lockfile) and a pass writes `$STATE/passed/<step>/<key>`, in a red
run too. A passed key counts for `CI_REUSE_MAX_AGE_H` hours, like every reused
result (it had no age before). When one of the three is not run for its key,
the record lists it as `reused`, `by: input key`, with the commit and the time
it passed.

**The crawl after a fix: fail fast, then confirm.** When the last UI crawl of
this line of commits was red (`scripts/ci_report.py crawl-prev`: the newest
deploy-gate or full record of HEAD or an ancestor whose crawl ran, if that
crawl failed, within the max age, on at most 8 jobs), the next crawl runs in
two phases (`tools/uiqa/crawl/gate.py --first`, `UIQA_FIRST`): first exactly
the jobs that were red (`kitchen@larger-text`, not the whole kitchen), and the
rest of the set only when those are green. A fix that did not work is red in a
few minutes instead of after the whole set; the step is then red without a
retry (the rest never ran, so a retry could not make it green), the report
lists the jobs that were not run, and under `PREVIOUSLY RED` each of those
jobs says `still red`, `was red, now green` or `red on the first try, green on
the retry`, with the old finding beside the new one. Both phases together are
the whole set, so a green crawl is a full pass. `CI_UIQA_PHASES=0` runs it in
one phase, as before; `--full` always does.

**One failing case, checked alone.** Before any full run:

```
scripts/ci.sh --crawl-only kitchen@larger-text,kitchen@arranged --repeat 3 --load
```

runs only those crawl jobs, named as the report names them (`kitchen` is the
kitchen by day, `kitchen@*` every state of it, `theme-mono`, `phone-music`), on
this tree as it is (uncommitted changes included), on the runner, N times,
each repeat a step of its own (`crawl-1`, `crawl-2`, ...), and ends with the
same report: the findings per repeat. No board check, theme check or retry:
the findings are the point. `CI_UIQA_SET=full` picks a job only the full set
has. Its record is `runs/<sha>.crawl-only.json` with its logs in
`logs/<sha>-crawl-only/`: never green for the deploy gate, no passed key, no
credit.

`--load[=LANES]` crawls beside synthetic CPU load, because several findings
only show while the host is busy (the crawl's own "host load" read 10 to 17 on
8 cores while they appeared on 2026-12-08). It stands in for LANES busy lanes
(1 to 4, default 3): a container each with `CI_LOAD_LOOPS` (4) busy loops, at
the CPU weight of any CI step, so it competes as another lane's suite does and
no harder. Each ends by itself after `CI_LOAD_MAX_S` (1800 s), is removed when
the crawl ends, and carries the run's container label, so a lane's cleanup
takes it too. The step's log has the host's load before, at the start and at
the end. It slows every other lane while it runs: not beside a release run.

**Evidence for intermittent findings.** An `IMG-POP` line used to name the
picture and nothing about it, and its cause was guessed three times. The watch
(`tools/uiqa/crawl/glitches.js`) now records, when a picture is first drawn
unloaded, where its bytes come from (`blob:`, `http:`, `data:`), its class
list, the elements before and after it, what is drawn on top at its middle
(itself, a sibling, an ancestor, something else), its opacity and box, and at
the pop how many frames and milliseconds later it loaded and its classes then.
It rides at the end of the finding's line, in brackets. And whenever an
invariant is broken the crawl saves a picture of the glass as it is then
(`<board@variant>/inv-NN.jpg` in the step's output, at most 6 a job; the log
names it). Both happen only for a candidate or a finding: a green crawl pays
nothing. The frames around a press are only recorded in the full set (its
trace); the fast set has no frames to keep.

**Preflight.** `scripts/ci.sh --preflight` runs only the cheap part: the
checks above (`tools` included) plus the targeted pytest files (not a full
suite, not vitest, no crawl, no app), in a few minutes, before a full run. Its record is
`runs/<sha>.preflight.json` with its logs in `logs/<sha>-preflight/`, never
green for the deploy gate, and it never touches a real run's record or logs.

**Lint.** `scripts/ci.sh --lint [--base REF]` runs the cheap checks on this
host, with no runner, lane or lock, and writes no record: check-private,
us-spelling, owner-files, changelog, ruff, eslint, `tsc`, secrets, actionlint,
shellcheck, the add-on linter, the tools' unit tests and the translation
coverage, each only when the plan
names it for the branch's changes (the diff from the merge base with `--base`,
plus anything uncommitted). They are the run's own step functions, not a copy,
so what is green here is green there. All of them run, and the last line names
every red one: `LINT-RED 1a2b3c4 in 10s: us-spelling, ruff, tsc`. Two things
differ from the run on the runner. eslint and `tsc` read `node_modules` from a
docker volume kept per lockfile (`homeframe-lint-nm-<hash>`, `npm ci` once,
about 11 s, then shared by every worktree; a worktree's own `node_modules`
when they are current). And `tools/ci`'s own tests are left to the runner:
they start lanes and locks for real, 334 s here. Not in it, because they are
suites: pytest (so not the help articles' rules in
`test_feature_registry.py`), vitest, the builds. Logs: `logs/<sha>-lint/`.

**Fast.** `scripts/ci.sh --fast --base shore-up` is a branch's check while it
is worked on. It differs from the deploy gate in four ways, and says each in
its plan (`fast: ...` lines) and in its report (`LEFT TO THE DEPLOY GATE`):

- **The branch's own changes.** The diff is taken from the merge base with
  `--base`, not from the base's tip: `git diff shore-up HEAD` on a branch that
  is behind shore-up also lists what shore-up gained since, turned around (a
  branch 7 commits behind was tested for 113 files, 65 of them its own).
- **No browser steps:** the crawls, the demo site and its drift check, the
  outage check, the custom tiles' sandbox and the Debian install. They took 8 to 36 minutes of each
  branch run on 2026-12-08 and ran again on the merged batch anyway.
- **The tests the changes reach, not the whole suites** (`scripts/ci_select.py
  --fast`):
  - A shared backend module in `FAST_SCAN` (the models, `auth/`,
    `permissions/`, `storage/`, `core/context.py`, `api/routers.py`,
    `core/safepath.py`, `core/security_headers.py`) runs the test files that
    import or name it, with the tests the branch's other files choose, and
    never climbs the import graph (its importers are most of the backend).
    One that no test names says so (`NO test imports or names it`). On the
    20 distinct branch diffs of 2026-12-08/09 that ran the whole backend
    suite, every one for such a module, this is 6 to 41% of the test
    functions.
  - vitest (both clocks) runs `vitest related` over the changed files plus
    every test file that reads the tree off disk (`fs`, `import.meta.glob`, or
    a helper in `frontend/tools` that does: 46 of 347 files), since no import
    graph finds those.
  - `pytest-public` runs only when a file `scripts/set-owner.sh` fills (or
    the script) changed; `pytest-bookworm` only when the root helper, its
    test or `install.sh` did, or the agent's whole suite runs.
- **It builds on earlier `--fast` runs.** A green `--fast` run of an ancestor
  is the diff base, and the green steps of any earlier `--fast` run, red or
  green, are credit, by the rules of "Credit for green steps": after a red
  vitest and a frontend fix, the pytest steps are `reused`. A deploy-gate run
  never takes anything from a `--fast` record.

**The whole suite still runs in `--fast`** for everything else in `ESCALATE`:
`conftest.py`, the test doubles and helpers, `settings.py`, the app factory
(`app.py`), the package root, a migration (`*migrat*.py`), `pyproject.toml`,
the lockfiles, `deploy/Dockerfile`; for the agent, its `conftest.py` and
`pyproject.toml`; for the frontend, a deleted source file, `package.json`, the
lockfile, the vite, vitest, tsconfig and eslint configs, the test setup and
clock, and the widget contract. Android, the Home Assistant integration, the
docs site, the image checks, the bundle budget and the notices run as the
plan names them, as in any run.

**What can slip past `--fast`, and where it is caught.** A test of a module
that only uses a shared module (a route that reads a changed model field) and
is not itself named by the branch's changes; a vitest file the changed files
do not reach by import and that does not read the disk; the published tree
and the Bookworm helper for files outside their rules; every browser step.
All of them run in the deploy gate on the merged batch, which is unchanged,
and in the weekly full run. A batch that is red there is looked at by branch.

Its record is `runs/<sha>.fast.json` with its logs in `logs/<sha>-fast/`,
never green for the deploy gate.

**Caches** were measured warm already: of the step logs kept on 12-05, the
backend venv was reinstalled in 42 of 630 runs, `npm ci` ran in 39 of 675
(13-21 s each), MkDocs in 19 of 299, and a lane's Gradle home was seeded
once. That is a few seconds a run on average, so no prebuilt image was added.

**The apps' demo house.** A change to only what the apps' demo house is built
from (the demo capture, `tools/demo/app_house.py`, the demo shim) runs the
part that reads it: the TV's `DemoHouseTest` on the rebuilt `house.json`, and
the tablet's demo board built. The modules' own tests, lint and release
bundle run when `tv-app/` changes, in `--full` and in the weekly full run.

**Escalation** also covers sign-in (`auth/`), `permissions/`, `storage/`,
`core/safepath.py`, `core/security_headers.py`, any `*migrat*.py`, and the
image the deploy builds (`deploy/Dockerfile`: backend and frontend in full).

**Flaky steps.** A failed step retries once, only what failed
(`scripts/ci_flaky.py`): the failed pytest ids (at most 25), the failed vitest
files (at most 10), the crawl's failed boards (at most 3; never a theme, the
board check or the theme check, and never a crawl that stopped after its
first phase), or for the admin crawl, demo site, outage check and app builds
the whole step when the host failed it (a connection reset or refused, a
browser or Gradle daemon gone, out of memory; not a timeout). Lint, types,
drift and notices never retry. A step that passes its retry is `FLAKY`: the
run is green, the step is `flaky` in the record, the report and the end line
say so, the first try's log stays next to it, and a line goes to
`$STATE/flaky.log` to be fixed. `CI_RETRY=0` turns retries off.

**A worked example: a red crawl, a one-file frontend fix.** A release batch
touches the backend, the frontend and both apps. Its run is red on one job of
the UI crawl; every other step ran, the admin crawl and the demo site after it
too. The fix is one file under `frontend/src`. The next run:

| | |
|---|---|
| run again | check-private, us-spelling, owner-files, changelog, secrets (always); npm-deps, eslint, vitest, vitest-clock, bundle-budget; `tools` and notices (a shipped frontend source can change the licenses); the UI crawl and the demo site (`frontend/src` is among their inputs); the outage check only for the few files that decide it |
| reused | ruff, pytest-backend, pytest-public, pytest-agent, pytest-bookworm, install-debian13, demo-drift, ha-integration, docs-site, image-tests, android-tv, android-tablet (step credit), and the admin crawl (its input key: it reads `frontend/admin`, not `frontend/src`): whichever of them the batch's plan named |
| the crawl | the job that was red first (3 to 5 minutes): still red, and the run is red there; green, and the rest of the set follows |

By the medians measured on 2026-12-05, what is reused is about 1600 s of a run
(admin-crawl 745 s, pytest-backend 303 s, demo-drift 216 s, the two apps 200 s
and 129 s) and what runs again about 1650 s (the UI crawl 1131 s, vitest twice
190 s, the demo site 102 s, the cheap checks, budget and notices): the second
run is about half the first, so about 13 minutes where the whole run takes 25
on a calm runner and about 30 where it takes 55. A fix that did not work is
red after about 8 to 10 minutes (the cheap checks, vitest twice, the budget,
then phase 1 of the crawl) instead of after the whole run. The UI crawl stays
the long part, because it is the step whose inputs a frontend fix changes.

### The quick loop, measured 2026-12-09

Before, `--fast` on a branch (the records of 2026-12-08/09): 1230, 1237, 1584
and 1758 s for the green runs of the evening's branches, the whole backend
suite in each (505 to 1182 s of it, beside two other runs), and 509 s for a
branch of 8 files that ran no whole backend suite (vitest twice: 300 s).

After, one change of four files (a backend route and its test, a screen page,
an admin component), the runner at load 19 on 8 cores with other runs in
three lanes, 4 workers:

| | |
|---|---|
| `scripts/ci.sh --lint` here | 11 s of checks, 17 s in all (22 s the first time, with the `npm ci` into the lint volume); with a ruff, a spelling, an eslint and a `tsc` error planted: `LINT-RED` in 10 s, all four named |
| `scripts/ci.sh --fast` | `FAST-GREEN` in 264 s: pytest-backend 118 s (5 test files, 146 tests), vitest 44 s and vitest-clock 36 s (64 of 347 files each), bundle-budget 21 s, notices 14 s, the cheap checks 23 s, the tree copy 7 s |

Where pytest-backend's time is: the slowest 20 of those 146 tests were all
2.4 to 4.2 s, 18 of them in `setup` (the app each integration test builds),
at that load. Every pytest log now ends with its slowest 20 (`--durations`),
so the whole suite's own list is in the next deploy gate's log. Not measured:
`--fast` on a branch that changes a shared module (the plan for last night's
1237 s branch names 58 of 360 backend test files instead of all of them).

**The backend suite's setup, measured and cut (2026-12-09).** Three whole-suite
`--fast` runs on lane 2, one after another, the lanes beside them busy:

| | pytest-backend step | pytest's own time | setup | call | teardown |
|---|---|---|---|---|---|
| before | 993 s | 962 s | 2727 s | 985 s | 30 s |
| routes built once per worker | 552 s | 530 s | 1116 s | 715 s | 31 s |
| and cheap hashing, no fsync, three slow tests fixed | 218 s | 208 s | 247 s | 421 s | 28 s |

The last three columns are summed over the four workers; every pytest log now
ends with that line (`time in tests, summed over the workers`), beside its
slowest 20. What it was, all in `backend/tests/conftest.py` unless named:

- **Routes.** FastAPI builds each route's dependency tree and validators the
  first time a request reaches its router, per app: 1.35 s of a fresh app's
  first two requests, for every test that builds an app. Now built once per
  worker for each (route, how its router was included), and each app gets its
  own shallow copy with its own `dependency_overrides_provider`. Nothing of an
  app (store, context, session) is in it. `tests/unit/test_shared_route_state.py`
  compares every route's copy with what FastAPI builds itself and fails if a
  FastAPI release moves the hook (the suite would then be green and slow).
- **Password hashing.** Tests hash with Argon2id's smallest parameters through
  the same functions. Production's hasher is not changed, and
  `tests/unit/test_password_hasher_defaults.py` holds it to the library's
  defaults.
- **fsync** is a no-op in tests: it is about power cuts, which no test sees.
- **Three tests.** One spun 1.8 million polls to reach a timeout (50 to 60 s);
  the grants tests called the service funnel from a second event loop, where
  each allowed call sat out a 10 s timeout (90 s); the feature registry was
  parsed 33 times in one test (21 s).

Each test still builds its own app, context and stores in its own `tmp_path`.
A slow test now shows in the last lines of the log: look there first.

### The frontend suite: a context per file, not a process (measured 2026-12-09)

The suite (352 test files, 5804 tests, jsdom) runs twice in a run (`vitest`,
`vitest-clock`). Until 2026-12-09 every file had a forked process and a jsdom
of its own. Where that time went, from the gate of `daa2ca8c` (11 workers,
66.9 s and 69.2 s) and a `--fast` run on a shared lane (4 workers, 127 s):
environment 42 to 44% (loading jsdom in each new process, ~0.7 s a file),
tests 31 to 34%, import 12%, setup 8 to 9%, transform 3 to 4%, starting the
worker 1%. vitest's own note under the summary: "351 workers spawned, ~723 ms
startup each".

Now `frontend/vitest.config.js` has two projects:

- **`vm`** (343 files): `pool: 'vmForks'`. The workers are still forked
  processes, but each is reused, and every test file gets a new vm context: its
  own global object (the jsdom window itself), its own document, its own copy
  of every module (the sources, `node_modules`, vitest's `vi` and `expect`),
  its own timers. No test can see another file's globals, DOM, mocks, fake
  timers or module state. What the files of one worker share is the process:
  Node's built-in modules, `process` (its environment, its time zone), and the
  loaded jsdom package. A worker is replaced when its heap passes
  `vmMemoryLimit` (256 MB): a context is not given back whole when its file
  ends, and without a limit each worker may take total memory / workers.
- **`own-process`** (9 files, the `OWN_PROCESS` list): `pool: 'forks'`, a
  process per file as before. Five replace `window.location` (possible on
  Node's global with jsdom's properties copied on, not on a real jsdom window,
  as in a browser), `window-keep` counts microtask turns across a lazy import,
  `retention` measures the heap, and two assign `process.env.TZ`. A file that
  fails in `vm` for such a reason is added to the list with its reason, never
  skipped. `tools/vitest-projects.test.js` holds the list to files that exist.

`ci.sh` no longer passes `--pool`: the config owns it. `vitest related`
(`--fast`) and a retry's file list go to whichever project holds each file;
a failure is written `FAIL  |vm| src/x.test.js > ...` (`ci_flaky.py` reads it).

Measured on the runner, a shared lane with 4 workers, other runs in the other
lanes (load 10 to 12 on 11 cores), each row one run of `scripts/ci.sh --fast`
and vitest's own "Duration":

| Run | `vitest` | `vitest-clock` |
|---|---|---|
| before: a process per file | 127.0 s | (below) |
| the same, with Node's compile cache (`NODE_COMPILE_CACHE`) | | 137.6 s: no gain (startup 693 ms a file against 723 ms), not kept |
| before again, as the control of the next row | | 154.8 s |
| every file in `vmForks` | 82.2 s (6 files red: the reasons above) | |
| two projects, files shuffled (seed 11), limit 384 MB / 256 MB | 61.6 s | 49.5 s |
| two projects as committed (256 MB), files shuffled (seed 23), load 12 | 73.9 s | 69.0 s |

So about half: 127 to 155 s a step before, 50 to 74 s after, at 4 workers.
The share of "environment" went from 38 to 44% to 9 to 10%, and the tests'
own time did not grow (157 to 241 s summed over workers before, 125 to
177 s after). Not measured: the priority lane's 11 workers (67 s before).

Order: the files of `vm` share no JavaScript state by construction, and the
whole suite ran green with the files in a random order
(`CI_VITEST_ARGS="--sequence.shuffle.files --sequence.seed=N"`, both steps).

What was looked at and left:

- **`isolate: false`** (vitest's own hint, "at least ~63 s faster"): the files
  of a worker then share one window, one document and one module graph. 110
  test files use `vi.mock`, and a module another file already loaded keeps the
  real dependency it was bound to; 92 use fake timers, 110 write to
  `document.body`, 20 assign globals. Every one would lean on cleanup that
  nothing enforces, and a leak shows as a failure in some other file, in some
  orders. `vmForks` takes most of the same time back and shares none of that.
- **`pool: 'threads'`**: a thread per file still loads jsdom per file (starting
  the worker was 1% of the run), `--expose-gc` cannot be given to a thread, and
  `process.env.TZ` is one per process, which two test files assign.
- **happy-dom**: another DOM, not a faster jsdom. The tests assert against
  jsdom's behavior (what it implements, what it leaves out, how it parses the
  runtime's CSS), so each would mean something else. Not installed, not tried.
- **A `node` project for DOM-free tests**: by the import graph, 21 of 351 files
  reach nothing of the DOM (860 ms of tests). Worth 2 to 4 s before, and next
  to nothing now that a context costs little.
- **`vitest-clock` on the files that depend on the clock only**: by the import
  graph, 64 of 351 files reach no `Date`, `Intl` or locale formatting, and they
  are 2% of the tests' time. The other 287 can lean on the default hour, which
  is what the step is for; it stays the whole selection.
- **`deps.optimizer`**: import is 15% of what is left and transform 4% (the
  transformed modules are already cached on disk between runs,
  `node_modules/.vitest-cache`). Not tried.

### Where the time went (measured 2026-12-05)

From the 391 runs on the runner from 2026-12-01 to 12-05 (records in
`runs/*.json`, 186 green):

| Step | Runs | Median s | p90 s | Share of all step time |
|---|---|---|---|---|
| uiqa-crawl | 260 | 1131 | 3007 | 41.1% |
| admin-crawl | 218 | 745 | 1329 | 19.4% |
| pytest-backend | 340 | 303 | 624 | 12.1% |
| demo-drift | 224 | 216 | 233 | 5.5% |
| android-tv | 180 | 200 | 395 | 4.5% |
| vitest | 304 | 102 | 172 | 3.9% |
| vitest-clock | 276 | 89 | 175 | 3.3% |
| android-tablet | 185 | 129 | 291 | 3.2% |
| demo-site | 235 | 102 | 124 | 2.7% |
| everything else | | | | 4.3% |

A run's wall time: median 2375 s, p90 4298 s. A release (the lead's step on
shore-up, batches 30-39 on 12-04/05): CI 2076-5463 s (median about 3150 s), and
35-132 min from the demo capture to the deploy, after the branch's own run of
similar length.

Why nearly everything ran:

- **Crawls again on inputs that had passed:** 68 UI crawls (24.9 h of 99.8 h)
  and 39 admin crawls (8.1 h of 47.1 h) ran on exactly the inputs an earlier
  run had passed, because the "last passed" marker was one file for every
  worktree. Fixed by the content-addressed crawls.
- **The demo capture rebuilt both apps:** the lead commits a fresh capture
  after every merge; `capture.json` alone sent both Gradle builds (about 330 s,
  one Gradle slot for the whole runner) in 78 runs. Fixed by the demo-house mode.
- **The backend went full in 245 of 391 runs** (`app.py` 126 times,
  `models/panel.py` 115, `core/context.py` 53): shared files, so this stays.
- **Contention:** the crawl's own log of the host's load reads median 9.9 and
  p90 21.4 on 11 cores. Under it the same step takes two to three times as
  long (pytest-backend 300 s alone, 880 s beside three crawls), and the crawl's
  timing checks go red: sampled red crawls were `LONG ... ms task` at host load
  15-35. So steps are not run side by side inside a lane (the CPU is the limit,
  not the step order), and the crawl retries its failed boards once (FLAKY).
- **The shore-up run is not the branch's tree:** no run in the period had an
  identical tree to an earlier green run (the lead's merge commit plus the
  capture commit always change it). Diffing against the nearest green ancestor
  instead of the deployed build applies to 138 of 385 runs and cuts their
  modeled test time by 9% (168.9 h to 153.7 h); the identical-tree case pays
  off for repeated runs, and for the release step once it re-captures the demo
  only when the merge touched what the capture reads.
- **No scheduled full run:** `scripts/ci-nightly.sh` was never scheduled (no
  cron line, no `nightly.json`), so `--full` ran 3 times in five days. It is
  scheduled now, weekly (below).

## Demo drift

The in-browser demo replays `frontend/demo/fixtures/capture.json`, what the
real server answered about the demo house ([DEMO.md](DEMO.md#in-browser-demo)).
The `demo-drift` step makes sure it still is the product: it captures the demo
house afresh from the tree under test (`scripts/demo-capture.sh --out`, in the
run's own lane, with the lane's volumes) and compares the two with
`tools/demo/drift.py`. Shapes only: keys, kinds of values, endpoints, socket and
event frame types, the e-ink pictures listed; never the values, so the clock and
the weather are no drift. A difference is red, listed one per line ("GET
/api/panels .panels[].text_size: added (str)", "GET /api/updates: new"), with
what to do: run `scripts/demo-capture.sh` and commit `frontend/demo/fixtures/`.
The fresh capture is in the run's logs (`logs/<sha>/demo-drift/fresh/`).

Both captures run on the same set clock, 09:00 on a Tuesday in the demo house's
zone (`HOMEFRAME_DEMO_NOW` in `scripts/demo-capture.sh`, `demo/clock.py`): the
server, the mock Home Assistant and the capture's browser all start there. What
hangs on the time of day (the brief's events still to come, the calendar's
now/next, countdowns, timers, the greeting) is then the same whenever the step
runs. Before the clock was set, a capture after the demo dentist's appointment
lost the brief's `events[].location` and read as drift (2026-12-01).

**The capture is not taken twice.** A release re-captures the demo and commits
the fixtures just before its run, and the step then captured that same tree
again (219 s on 2026-12-09). `scripts/demo-capture.sh` now leaves a stamp when
it writes the committed fixtures (`$STATE/captured/<inputs>`, `scripts/ci_reuse.py
capture-stamp`): the hash of every tracked file but the fixtures, the demo
clock, and the hash of the fixtures it wrote; none when the tree has any
change outside the fixtures. When the tree under test has a stamp that names
the committed fixtures, at most `CI_REUSE_MAX_AGE_H` old, `demo-drift` is not
run and the record lists it as `reused`, `by: fresh capture`. Any other commit
since, an edit to the fixtures, a dirty tree, `--full` or `CI_REUSE=0` runs
the step as before.

It takes about three and a half minutes on the runner (building the runtime and
the admin, starting the demo, a headless browser through every screen and admin
page), so it is selected, not run on every backend edit: `DEMO_DRIFT` in
`scripts/ci_select.py` lists what shapes the answers (the table above). Anything
it misses (a service deep in the backend that changes an answer) is caught by
`--full`, which always runs it, and so by the weekly full run, and by the release
workflow, which captures the release's own server and stops before any image is
pushed when the committed capture differs (the fresh one is the run's
`demo-capture` artifact).

## Runner

The steps can run on a separate CI host, so the house server does no test work.
The plan, `check-private`, the locks and the record stay on the machine you run
`ci.sh` on; only the steps move.

```
CI_RUNNER=user@host scripts/ci.sh   # on that host (an error if it does not answer)
CI_RUNNER=local scripts/ci.sh       # here, capped, as before
scripts/ci.sh                       # the host in ~/.config/homeframe-ci/runner
                                    # when it answers, else here
```

`~/.config/homeframe-ci/runner` holds one `user@host` line (lines starting with
`#` are comments). The runner needs docker, rsync and python3, and the user's
ssh key.

A remote run:

1. takes a lane (below, "Lanes"): one run per lane, each under a lock in the
   state directory here (`lane-<host>-<n>.lock`). The same sha is tested once at
   a time (`sha-locks/<sha>`), since runs share `logs/<sha>`; a run waiting for
   its sha holds no lane.
2. copies the tree to `~/ci/lanes/<n>/repo` on the runner: every tracked and
   untracked, not ignored, file that exists (`git ls-files -co
   --exclude-standard`), with rsync. No `.git`, no ignored files. Files the list
   does not have are deleted there, except the lane's caches (`node_modules`,
   Gradle's `.gradle` and `build`).
3. runs `scripts/ci.sh --exec` there: the same steps, with no CPU cap, the
   output streamed back. Each step's result comes back on a `::ci-step::` line.
   A run that ends without its closing `::ci-done::` line (the connection
   dropped, the runner crashed) is red, with a `runner` step marked as failed.
4. copies the runner's logs, crawl screenshots included, into `logs/<sha>/`
   here, and writes `runs/<sha>.json` and `last.json` here as a local run does.
   The record says where the run happened in `runner` (`{host, lane,
   sync_seconds}`, or null) and `workers`. The deploy gate reads the same
   fields as before.

### Lanes

`~/.config/homeframe-ci/runner` can say more after its `user@host` line (keep
the host first: older copies of ci.sh read the first line that is not a
comment):

```
ci@ci-runner.lan
lanes=3                 # runs at once (CI_RUNNER_LANES wins; default 2)
priority=~/wt-prod      # a worktree whose runs are priority runs (repeatable)
gradle_slots=1          # Gradle builds at once across the lanes (CI_GRADLE_SLOTS)
```

**Lane 1 is the priority lane.** A priority run is one started from a
`priority=` worktree (the production worktree, whose CI gates deploys and
publishes), or with `CI_PRIORITY=1`; `CI_PRIORITY=0` makes a run from that
worktree an ordinary one.

- A priority run takes any free lane, lane 1 first. When every lane is busy it
  waits, and lane 1 is held back for it: it gets lane 1 as soon as the run
  there ends, or another lane if that one frees first. It never stops a run
  that has started.
- Other runs take lanes 2 and up, and borrow lane 1 only while no priority run
  is waiting. A borrowed lane 1 is not taken back: the borrower finishes.

**Superseded runs.** Each waiting run has a file in `queue-<host>/` in the state
directory, held under a lock (a file nobody holds is a run that went away, and
is dropped). When two runs from the same worktree are both waiting, the older
exits at once with `ci.sh: SUPERSEDED: ...` and exit status 3, writing no
record: the lane copies the worktree as it is when the run starts, so the older
run would test the newer tree under the older plan anyway. A run that has its
lane is never stopped, whatever is queued behind it.

**Stuck lanes.** A run's locks are held by a small keeper process that ends
within two seconds of the run's own shell, so the run's children (ssh, the
`tee` and `grep` that stream the output, docker, rsync) never hold a lane: a
run that dies frees its lane even when they live on. Runs from an older ci.sh
did leave such orphans holding a lane for hours. A waiting run looks at who
holds each busy lane, and when none of them is a ci.sh it says so, once a
minute: `ci.sh: lane 2 is held by orphaned pids 123 124 (...): ... Free it with:
kill 123 124`. It never kills them itself. The tests are in `tools/ci/tests`
(run whenever `scripts/ci.sh` changes).

**Memory and CPU.** The runner has 8 cores and 10 GB for every lane. One
Gradle build (about 3 GB at its peak) runs at a time across the lanes by
default (`gradle_slots`); another lane's Android step waits for the slot, which
its log says. The crawl's browsers follow the host's real load (below).

**UI crawl jobs.** The crawl is mostly waiting (the settles after each press,
the seconds a board is given to build its heavy pages), so a browser keeps well
under a core busy; what a crowded host breaks is its timing checks (PRESS,
LONG, GHOST). With `UIQA_JOBS=auto` (the runner's default), the gate
(`tools/uiqa/crawl/capacity.py`) starts one more browser, one every 4 s at
most, only while:

- the cores the rest of the host uses now (`/proc/stat` less the crawl's own
  container), plus the crawl's browsers at their measured average (never below
  `UIQA_JOB_CPU`, 0.5 core) and one more, stay within `UIQA_CPU_TARGET` (0.7)
  of the cores;
- `MemAvailable` stays above `UIQA_JOB_MEM_MB` + `UIQA_MEM_RESERVE_MB`
  (450 + 1200 MB);
- a browser slot is free in `~/ci/uiqa/slots`, which every lane's crawl shares
  (`UIQA_HOST_SLOTS`; flock'd files, so a lost run frees its slots);
- and this crawl has fewer than `UIQA_MAX_JOBS` running.

Timings are judged against what the browser achieved, not the clock alone. The
crawl records every frame's interval from each touch, and a press, long task or
leaving layer that is over budget after its retries gets a budget widened by how
late the frames were (drawn at 40 ms instead of 16.7 ms: 2.4 times), only while
the host is busy, and as a `WARN-` line with the numbers. One long frame (the
page's own jank) and late frames on a quiet host widen nothing. A press that
passed only on its retries is a `WARN-` line too. The waits that are for a slide
or a fade to land (a reopen before its Back, a way back read before what it
closes has gone) wait for the glass to be still, not a fixed time. A rapid
sequence that fails while the frames were late runs once more; a pass is a
`WARN-SEQ` with both tries' frames, a second failure is red. One that fails with
its frames on time is red at once (issue 94).

One job always runs, so a busy host slows the crawl and never stalls it. With
more than one job, the un-themed checks (boardcheck, themecheck: colors, not
timings) run beside the gate instead of after it. On the runner the fast crawl
takes about 5.5 minutes this way (it took 50 at one board at a time, 16 at four).
`UIQA_JOBS=N` runs N at once whatever the host does. The crawl's log says
each start and why it waits (`uiqa: 3 running, 9 waiting: cpu: ...`).

**Crawl image and page.** The Playwright image has the browsers but not the
Python package; `scripts/uiqa-crawl.sh` builds `homeframe-uiqa-crawl:pw<pin>-<recipe>`
from it once (pip at each start cost 3-4 s and a download), rebuilds when the
pin changes and removes the older tags. If that build fails it falls back to
pip at the start. The crawl page (`frontend/vite.crawl.config.mjs`) is built by
`scripts/uiqa-harness.sh`, cached per frontend tree in
`~/.cache/homeframe-uiqa/harness` (four kept): a rerun, and the WebKit checks
after the full crawl, copy it instead of building it again.

**One run per lane on the runner too.** The client's lane lock frees when the
client dies (^C, TaskStop, a killed tool call), but the runner side used to run
on for a minute or more: the next run in that lane cleared its logs and copied
its tree while it still wrote and chowned there, and its cleanup by the lane's
label removed the next run's container (2026-12-02). Now:

- The runner side holds `~/ci/lanes/<n>/run.lock` for its whole run.
- It prints a `::ci-alive::` line every 20 s (the client hides it). When that
  write fails, or the run's shell died on a write to the closed channel, the
  run removes its own containers and stops its own process group, then lets
  go of the lock.
- Containers carry the run's own id, `homeframe.ci.run=<lane>.<pid>.<start>`,
  so a cleanup takes exactly one run's containers.
- Before it copies the tree, a new run claims the lane (`lane_claim`, sent
  over ssh): a run still in the lane whose ssh session is gone (its parent is
  no longer sshd) is stopped, by its own process group only, and its
  containers are removed at once by its run id; one whose client
  is still connected is waited for (up to 2 minutes, `CI_LANE_WAIT`), and if it
  is still there the new run touches nothing and ends red (`runner` step).
  Then containers of runs that are gone are removed, by run id, before it
  waits for the lane's `run.lock` (and those of older ci.sh versions by their
  lane label, after it). A stopped run's `docker run` client does not end on
  the TERM: it passes the signal to its container and waits for it, and it
  holds `run.lock` (inherited from the run) as long as the container lives.
  A step's shell or `nice` as the container's pid 1 ignored the TERM, so the
  container, its client and the lane stayed held, and the next run refused
  the lane (issue 80, 2026-12-02). Removing the containers ends the clients.
- Containers run with `--init` (ci.sh's own, and the crawl, demo and admin
  scripts' on a runner): a small init is pid 1 and passes a TERM on to the
  step, so a stopped run's containers end with it.

The tests are in `tools/ci/tests/test_runner_lane.py`.

**Stopping a run safely.** Stop the `scripts/ci.sh` on the client: ^C, or kill
its process (TaskStop does this). Its lock keeper then ends the ssh that
streams the runner's output (a stream left going kept the runner side going),
the runner side notices within 20 s and stops itself with its containers, and
the next run in that lane waits for it. Do not edit `scripts/ci.sh` in a
worktree while a run from it is going: bash reads the script as it runs.
Do not kill runner processes or `docker rm` containers by the lane label by
hand: another run may be in that lane already.

**What the runner holds.** The source tree, public images and caches: no
secrets. `check-private` and its deny-list stay on the client, and no step reads
a token or a password, because every service the tests talk to is a double in
the repo. A runner set up as below refuses connections to the LANs at the firewall,
so a test that tried to reach a real house would fail rather than reach it.

### Disk

A runner's disk fills by itself: every image build leaves cache layers, and
removed containers leave their unnamed volumes. A full disk used to show as a
crawl dying in the middle of a run with no clear error. Two things keep that
from coming back.

**A check before every run.** Before it copies the tree, `ci.sh` asks the
machine the steps run on (the runner, or this one for a local run) how much is
free where a run writes: the lane's home directory and Docker's own directory.
Under 10 GB on either, the run stops there, red, with one line that says where
and how much (`the disk is nearly full on <host>: 3 GB free on /; a run needs
10 GB`), and a failed `runner` step in the record. Nothing is copied and no
lane's tree is touched. `CI_MIN_FREE_GB` moves the threshold; `0` turns the
check off. `--lint` does not check: it writes next to nothing.

**A prune on a schedule.** `scripts/ci-runner-prune.sh` removes Docker's build
cache that nothing has used for 72 hours (`CI_PRUNE_KEEP_HOURS`) and the unused
volumes that have no name, and prints the free space before and after. It
keeps the named volumes, which are the runs' caches (Gradle, pip, npm, the
browsers), every tagged image and every container, so it is safe while a run
is in a lane and the next run is no slower for it. On a Docker older than 23,
where `docker volume prune` would take the named caches too, it leaves volumes
alone and says so. `--dry-run` shows what Docker holds and removes nothing.

Nothing installs it for you. Once, from the machine you run `ci.sh` on, copy
the script to the runner and give the runner user a systemd timer for it
(daily, at an hour when nobody is working; a user timer, so it needs no root
and no cron on the runner):

```
R="$(sed -n '/^[^#[:space:]][^=]*$/{p;q}' ~/.config/homeframe-ci/runner)"
scp scripts/ci-runner-prune.sh "$R:ci/ci-runner-prune.sh"
ssh "$R" 'mkdir -p ~/.config/systemd/user && cd ~/.config/systemd/user &&
printf "%s\n" "[Unit]" "Description=Prune Docker build cache and unused volumes on the CI runner" \
  "[Service]" "Type=oneshot" "ExecStart=/usr/bin/flock -n %h/ci/prune.lock /bin/bash %h/ci/ci-runner-prune.sh" \
  "StandardOutput=append:%h/ci/prune.log" "StandardError=append:%h/ci/prune.log" > ci-runner-prune.service &&
printf "%s\n" "[Unit]" "Description=Daily CI runner prune" "[Timer]" "OnCalendar=*-*-* 11:17:00 UTC" \
  "Persistent=true" "[Install]" "WantedBy=timers.target" > ci-runner-prune.timer &&
systemctl --user daemon-reload && systemctl --user enable --now ci-runner-prune.timer &&
sudo loginctl enable-linger "$USER"'
```

`enable-linger` keeps the user's timers running with nobody logged in.
`ssh "$R" systemctl --user list-timers` shows the next run. The runner user
already runs Docker for the lanes, so it needs nothing more. The copy under
`~/ci/` is its own file, not a lane's tree, so whichever branch a lane holds
does not change what the schedule runs: copy it again when the script changes.
`~/ci/prune.log` gets a few lines a day. To take it out again:
`ssh "$R" systemctl --user disable --now ci-runner-prune.timer`. On a runner
that has cron and no systemd user session, one crontab line does the same:
`17 11 * * * flock -n $HOME/ci/prune.lock bash $HOME/ci/ci-runner-prune.sh >> $HOME/ci/prune.log 2>&1`.

### An example runner

A small VM is enough: Debian 13 (the cloud image), 8 vCPU, 12 GB of memory and
about 120 GB of disk. Give it a lower CPU weight than anything the house
depends on (Home Assistant first), and a static address. Setup, all of it in
the VM:

- `docker.io`, `rsync`, `python3`, `git`, and a 4 GB swap file. Rotate Docker
  logs (20 MB).
- Pre-pull the CI images: `python:3.12-slim`, `python:3.11-slim-bookworm`,
  `python:3.13-slim`, `python:3.13`, `python:3.14`, `node:22-bookworm`, the Playwright images
  (v1.49.1 for the Chromium crawl, v1.62.0 for the WebKit phone checks),
  `alpine`. `homeframe-android` builds there on the first Gradle step.
- Egress: let the VM and its containers reach the internet (pip, npm, Maven,
  Docker Hub) and your router's DNS, and refuse and log every other address in
  192.168/16, 10/8, 100.64/10 and 169.254/16, so a test can never reach a real
  house. Incoming ssh keeps working, since replies belong to an established
  connection.
- Refuse multicast and broadcast too (224.0.0.0/4, 255.255.255.255), and IPv6
  to the LAN (fc00::/7, fe80::/10, ff00::/8, letting ICMPv6 through for
  neighbor discovery). Without it, mDNS and SSDP answers leak back in: a
  Home Assistant run on the runner for an install test (a nested VM on QEMU's
  user network) "discovers" every device in the house, and IPv6 unique-local
  addresses reach the LAN past the IPv4 rules.
- Allow nested virtualization (`/dev/kvm` in the VM) if you want to test the
  add-on on a throwaway Home Assistant OS there (docs/LAUNCH.md, "Clean
  install proof").

## Deploy gate

A deploy wrapper should refuse a commit unless `runs/<full sha>.json` has
`result: green` and `dirty: false` (`green_for_sha: true` says both). A green
record is one whose every step ran green on that tree (`ok`, `flaky`) or is
`reused` with the tree and time it ran green on (step credit or an input key,
"Speed" above); the record is written red otherwise, so the wrapper needs no
new rule. The run must also cover every change since
the build that is running now: either `full: true`, or its `base` is an ancestor
of the deployed commit. After each deploy and rollback, the wrapper writes the
deployed commit to `deployed-sha`, which is the next run's base. Rollbacks are
not gated. A `--force` override deploys anyway and prints a warning.

## Weekly full run: `scripts/ci-nightly.sh`

The script keeps its name, and so do its files (`nightly.json`, `nightly.log`,
`NIGHTLY-RED`): other tooling reads them. It ran every night until 2026-12-08
and runs once a week now, because per-change runs carry more (the crawls and
the apps on every batch) and a nightly full run took a lane for hours beside
the day's release runs.

It runs `ci.sh --full --keep-going` with `CI_REUSE=0`: nothing is reused, no
step credit, no passed key, no first phase in the crawl. That is its job: it
is the run that sees what a reused result cannot, a floating container image
that moved, a tool on the runner that changed, a test tied to a file by no
selection rule ("What credit cannot see", above). It runs under
`nice -n 15 ionice -c3`, with the containers at the lowest CPU weight. Its
green record is a publish gate for that tree. `--ref shore-up` first checks
out that ref (detached) in a dedicated, clean checkout and runs the ref's own
copy of the script. With a CI runner configured the steps run there in a
normal lane and the run is never skipped for load; without one it skips
(`result: skipped`) when this host's 15-minute load average is above
`HOMEFRAME_CI_MAX_LOAD` (half the CPU count), and `--force` runs it anyway.
The result goes to `nightly.json` and the output to `nightly.log`, both in the
state directory. A red run writes `NIGHTLY-RED` there (the time, the sha, the
failed steps, the logs), and every `scripts/ci.sh` run prints it until a full
run is green again. Its report is the run's own (`scripts/ci.sh --report
<sha>`).

On the house server it runs from a dedicated checkout on Sundays at 21:15 UTC,
the runner's least busy hour in the 12-01 to 12-05 records, and not at all
while a CI run or a release is going (the `pgrep`: add your own release
script's name to it), so it never takes a lane from one:

```
15 21 * * 0 pgrep -f "scripts/ci[.]sh" >/dev/null || (cd $HOME/hf-wt-nightly && git checkout -q --detach shore-up && scripts/ci-nightly.sh --force >/dev/null 2>&1)
```

A week it skips is a week without a full run: `nightly.json`'s date says when
the last one was, and `scripts/ci.sh --full` runs one by hand.

The Homeframe backend has no authenticated endpoint that accepts a failure
report from an outside process, so a red run is recorded only in
`nightly.json`. To be told about it, set `HOMEFRAME_CI_NOTIFY` to a command; it
runs with the status file's path when the result is red. Showing it in the admin
would need a new endpoint: a write route on the integration API, authenticated
with an API token, that records a "system" event the admin lists. That endpoint
does not exist yet.

Of the Playwright specs in `frontend/e2e` (`npm run test:e2e`), one is a step
here: the custom tiles' sandbox (`tiles-sandbox`, in the table above), because
it is the only test of a security boundary that needs a browser. The same
spec also runs by hand in the tablet app's Android WebView,
`scripts/tiles-webview.sh` on the CI runner (an Android 14 tablet emulator,
`tv-app/build-env/Dockerfile.emulator`, needs `/dev/kvm`; there is no emulator
lane in CI): see [CUSTOM-TILES.md](CUSTOM-TILES.md), "Not in Android's
WebView". The others are not part of either script. Run them on their own when
you need them.

A schedule is not installed by these scripts. On a host whose clock is UTC,
03:00 local falls on a different UTC hour in summer and in winter. Use one cron
line that fires at both UTC hours and runs only when it is 03:00 local. Replace
`<Area/City>` and the two UTC hours with your own (`* * 0`: Sundays):

```
0 10,11 * * 0 [ "$(TZ=<Area/City> date +\%H)" = 03 ] && /path/to/checkout/scripts/ci-nightly.sh >/dev/null 2>&1
```

## Pi lab, nightly: `scripts/pilab-nightly.sh`

`tools/pilab` is the Raspberry Pi kiosk without a Pi (its README says what
each part proves): the kiosk matrix on Raspberry Pi OS's userland, the tap
check, and a whole Pi under KVM (install, pairing, themes, touch, rest and
wake by touch, a backlight that hangs, the labwc fallback, the touch guard's
give-back). None of it is a `ci.sh` step: it takes a quarter of an hour to
most of an hour, and it cannot share a machine with anything timed. It runs
every night instead, in a slot of its own on the runner.

**The slot.** The lab and CI share the runner and never run together.
`scripts/pilab-nightly.sh` runs on the machine `ci.sh` runs on, where the lane
locks are, and takes the runner the way a CI run takes a lane, only all of
it: every lane's lock (`lane-<host>-<n>.lock`) and the demo capture's
(`capture-<host>.lock`).

- CI runs that are going finish first: the lab takes each lane as it frees and
  waits for the rest, up to `--wait` minutes (60).
- A CI run that starts meanwhile queues, as behind any busy lane, and says why:
  `ci.sh: the Pi lab has <runner> to itself (scripts/pilab-nightly.sh, since
  09:41, at most 120 min); this run waits for it`. It starts when the lab ends.
- When the runner is not free within the wait, the night is skipped, with
  `result: skipped` and the lanes CI still had as the reason. So is a night
  when the runner does not answer, or another lab run has it.
- The lab holds the runner for `--limit` minutes at most (120); past that it is
  stopped and the night is red.
- The locks are held by a keeper process, as `ci.sh`'s are: stopping the
  script (^C, a TERM, a killed tool call) first stops the lab on the runner
  (its containers and its VM), then frees the lanes. The lab's ssh session has
  a terminal, so the runner side also stops itself when the connection ends.

**What runs.** HEAD as committed is copied to `~/pilab/nightly/repo` on the
runner (`git archive`), and `tools/pilab/nightly.sh` runs there:

| Stage | What | About |
|---|---|---|
| `matrix` | `matrix.sh`: 20 kiosk starts, labwc and cage, emulated arm64 | 12 min |
| `taps` | `taps.py --skip-window` against this tree's demo server | 7 min |
| `adopt` | `pair_offline.py`: a new screen whose server cannot be reached, then can; the agent's own page on a real browser | 1 min |
| `vm-boot` | the lab disk under KVM, `boot-check.sh`: the installer's one line, a restart | 5 min |
| `vm-devices` ... `vm-relisten` | `panel_check.py`, a stage at a time: `devices pair themes touch rest backlight fallback relisten` | 25 min |

The Pi OS image and the lab disk are built on the first night and when their
recipes change (`Dockerfile.pios`, `vm/build-rootfs.sh`; about 10 minutes
each); every night's VM starts from a fresh copy of the disk. A failed pairing
skips the VM stages after it. `--stages "matrix taps"` runs some of them.

**The record.** Under `pilab/` in the state directory:

- `<date>.json` (and `last.json`): `{"date", "sha", "ref", "result":
  green|red|skipped, "reason", "waited_seconds", "seconds", "stages": [{"name",
  "status": ok|fail|skipped, "seconds", "detail"}], "runner", "log"}`.
- `SUMMARY`: the last night in one line, for example `2026-12-10T10:31:07+00:00
  pilab 1a2b3c4d RED: failed: vm-rest. vm-rest: FAIL screen off: the waking
  touch pressed nothing ... (11 of 12 stages ok, 49 min, waited 3 min for the
  runner)`. `summary.log` keeps every night's line.
- `logs/<date>/`: the run's output (`run.log`) and each stage's own log from
  the runner, kept for two weeks.

**A backstop, not a gate.** A red night writes no `runs/<sha>.json` and no
`NIGHTLY-RED`, so it never stops a deploy or a publish; the script exits 1 and
`SUMMARY` says what failed. `HOMEFRAME_CI_NOTIFY`, when set, is run with the
record's path on a red night, as for the weekly full run.

**Schedule.** Nothing installs it for you. It is a systemd user timer on the
machine `ci.sh` runs on (`tools/pilab/systemd/`: 09:40 UTC every night), with a
checkout of its own that it moves to the production branch each night:

```
git worktree add --detach ~/hf-wt-pilab-nightly shore-up
mkdir -p ~/.config/systemd/user
cp tools/pilab/systemd/homeframe-pilab-nightly.service tools/pilab/systemd/homeframe-pilab-nightly.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now homeframe-pilab-nightly.timer
sudo loginctl enable-linger "$USER"      # once: user timers run with nobody logged in
```

The unit names the checkout (`%h/hf-wt-pilab-nightly`) and the branch
(`shore-up`): edit the copy for another path or branch. One night by hand:
`systemctl --user start homeframe-pilab-nightly.service`, or
`scripts/pilab-nightly.sh` from any checkout (its HEAD is what runs). To take
it out: `systemctl --user disable --now homeframe-pilab-nightly.timer`.

**On the runner.** The lab needs what `tools/pilab/README.md` lists: Docker
with arm64 emulation (`qemu-user-static`, `binfmt-support`), `qemu-system-x86`
and `/dev/kvm` for the runner user, `e2fsprogs`, and `sudo` without a password
for the loop mount when the lab disk is built. It keeps about 4 GB under
`~/pilab/nightly` (the disk, the night's copy, the logs). The tests of the slot
itself are in `tools/ci/tests/test_pilab_nightly.py`.

## On GitHub: `.github/workflows/ci.yml`

Once the repository is on GitHub, every push (any branch) and every pull
request runs every suite in full on GitHub's machines, so the full runs no
longer need a local host:

| Job | Runs |
|---|---|
| Backend tests | the whole backend pytest suite, on Python 3.12 and 3.13, from the locked dependency set |
| Gallery entries | every entry of `gallery/` through the server's own check, then the index built and its tests |
| Frontend | `vitest run`, `tsc --noEmit`, `npm run lint`, both builds and the bundle budget |
| Agent tests | the Pi agent's pytest suite |
| install.sh on Debian 13 | `agent/tests/container/install-debian13.sh` |
| Root helper on Bookworm | `agent/tests/test_root_helper.py` on Python 3.11 and OpenSSL 3.0, what a Raspberry Pi OS Bookworm screen runs |
| Home Assistant integration | `ha_tests/` on the current stable Home Assistant, after the check that the pin is current ([below](#the-home-assistant-every-push-is-tested-against)) |
| hassfest | Home Assistant's validator on `custom_components/homeframe` |
| HACS validation | `hacs/action` with no check ignored (the Marketplace catalog asks for a link to a passing run without `ignore`) |
| Add-on config | the add-on linter on `addon/config.yaml` |
| TV and tablet apps | `testDirectDebugUnitTest`, `lintDirectDebug`, `lintPlayDebug`, `lintAmazonDebug`, the two manifest checks and `assembleDirectDebug` for `:app` and `:tablet` (debug APKs kept 7 days) |
| Shell scripts | `bash -n` and `shellcheck -S warning` |
| Workflow files | actionlint |
| Docker image builds | `deploy/Dockerfile`, not pushed |
| Private words | `scripts/check-private.sh`, with the `HOMEFRAME_PRIVATE_WORDS` secret |
| Secret scan | gitleaks over the whole history |
| Third-party licenses | `THIRD_PARTY_NOTICES.md`, `licensing/android-deps.json` (from the TV app job's fresh Gradle classpaths) and the apps' `licences.json` regenerated and compared, and the policy |

### What GitHub runs that we run too

A job GitHub runs and nothing here runs goes red only after the publish: the
`Shell scripts` job was red on main for five publishes (2026-12-09) on one
shellcheck warning in `scripts/ci.sh`, because no local step ran shellcheck.
So every job has a line here: the local step that runs the same check, or why
none does. A new job in a workflow gets a line too.

| GitHub job (`ci.yml`) | Local step | What differs, or why not |
|---|---|---|
| Backend tests (3.12, 3.13) | `pytest-backend`, `pytest-public` | Python 3.12 only. **Not covered: the 3.13 run** (a second venv and the suite a second time, minutes a run); the image the deploy builds is 3.13, so GitHub's 3.13 job is the first full suite on it |
| Gallery entries | `pytest-backend` (`test_gallery.py` checks every entry of `gallery/`), `tools` (`tools/gallery`: the real index built) | when `gallery/` or the tool changes |
| Frontend | `vitest`, `vitest-clock`, `tsc`, `eslint`, `bundle-budget` (both builds) | eslint on the changed files; `npm run lint` whole with `--full` |
| Agent tests | `pytest-agent` | |
| install.sh on Debian 13 | `install-debian13` | the same script; not in `--fast` |
| Root helper on Bookworm | `pytest-bookworm` | |
| Home Assistant integration | `ha-integration` | the same pin and the same check that it is current |
| hassfest | `hassfest` | the same image, `ghcr.io/home-assistant/hassfest:latest`, with no network in the container. GitHub pulls it at every run; the step refreshes it when the registry answers and prints the build date of the copy it used, so an offline run can be one image behind |
| HACS validation | **not covered** | `hacs/action` asks GitHub's API about the repository itself (its description, topics, default branch, releases) with a token: there is no repository to ask about a tree that is not published yet, and nothing of it runs offline |
| Add-on config | `addon-lint` | the same linter at the commit `ci.yml` pins (ci.sh reads it there). The action has no published image, so the step builds it from the action's own Dockerfile as GitHub does, once per host and commit (the first time needs a network) |
| TV and tablet apps | `android-tv`, `android-tablet` | the unit tests, the three lints and the manifest checks; `bundlePlayRelease` and `bundleAmazonRelease` here where GitHub assembles the debug APKs |
| Shell scripts | `shellcheck` | `bash -n` and `shellcheck -S warning` over the same globs (a test in `tools/ci/tests/test_select.py` compares the two lists). **The pin:** GitHub's job runs the shellcheck its hosted runner ships and prints its version first; ci.sh runs that release's image, `SHELLCHECK_IMAGE` in `scripts/ci.sh` (`koalaman/shellcheck:v0.11.0`). When the job's log on GitHub prints another version, change that tag to it. Never `:stable`: it is a newer release and reports warnings (SC2337) GitHub's does not |
| Workflow files | `actionlint` | the same image tag, read from `ci.yml` |
| Docker image builds | **not in ci.sh** | minutes of build for every change to anything the image copies. Each deploy builds the same `deploy/Dockerfile` (with the bundle budget inside it), so a Dockerfile that does not build stops there |
| Private words | `check-private` | here with the real list, on every run |
| Secret scan | `secrets` | the changed files (every tracked file with `--full`), the same gitleaks and `.gitleaks.toml`. **Not covered: the history**; `publish-public.sh` scans what it publishes |
| Third-party licenses | `notices`, `android-notices`, `tools` (`tools/licences`) | npm and pip regenerated and compared, and the policy; when an Android dependency file changes, the Android library list resolved with Gradle, and `licensing/android-deps.json`, THIRD_PARTY_NOTICES.md and the apps' `licences.json` compared ([LICENSING.md](LICENSING.md)) |

The other workflows that run on a push to main:

| Workflow | Local step | What differs, or why not |
|---|---|---|
| `docs.yml`: the docs site built strict, the in-browser demo built and booted | `docs-site`, `demo-site` | publishing to GitHub Pages is GitHub's alone |
| `codeql.yml`: CodeQL over the workflow, JavaScript and TypeScript, Python, C and Kotlin code | **not covered** | it needs GitHub's CodeQL bundle and a build of both apps for each analysis, and its findings go to the repository's code scanning page, not to a red or green step |

`release.yml`, `images.yml` and `media.yml` run for a release tag, not for a
push ([RELEASING.md](RELEASING.md)); `ha-nightly.yml` runs once a night (below).

Where the three newest steps run: `shellcheck` (12 s) and `addon-lint` (1 s)
are cheap checks, so they are in `--lint`, `--fast` and the gate whenever a
file of theirs changed, and a red one stops a run before the suites.
`hassfest` (10 to 30 s, an image of 400 MB) runs after the suites in `--fast`
and the gate when `custom_components/` changed, and never in `--lint`.
`--full` runs all three. Each needs Docker and its image: when either is
missing and cannot be fetched the step is red and says so (`NOT checked`),
never green.

Playwright stays out of CI here too. A release (`v*` tag) runs
`.github/workflows/release.yml` instead ([RELEASING.md](RELEASING.md)), and
`ha-nightly.yml` runs once a night (below).

## The Home Assistant every push is tested against

The integration's suite (`ha_tests/`, for `custom_components/homeframe`) runs
on the **current stable Home Assistant**, in `scripts/test-ha-integration.sh`
(the local `ha-integration` step) and in the GitHub job alike. Both install
`ha_tests/requirements.txt`, which has one line that matters:

```
pytest-homeassistant==2026.12.0
```

`pytest-homeassistant` is Home Assistant's own test harness. Each release of
it has the number of the Home Assistant it is released with and installs
exactly that one, so the pin names the Home Assistant under test. It needs
Python 3.14 (the `python:3.14` image locally, `setup-python` on GitHub). Then
both install the conversation component's requirements (hassil and the
intents, from that Home Assistant's own manifest), which the scoped voice
agent's tests need. The run prints the version it tested.

Before 2026-12 the suite ran on Python 3.13 under
`pytest-homeassistant-custom-component`, whose newest release for that Python
was Home Assistant 2026.2.3: every push tested a Home Assistant ten months
old, and a break in a newer one showed only in the nightly run (#120, #144).

**The pin must not go stale again.** `tools/ci/ha_harness.py check` runs
first, in both places. It compares the pin with the newest stable
`homeassistant` on PyPI, by release (the year and month; a patch release never
counts):

| The pin is | Result |
|---|---|
| on the newest release | green |
| one release behind | a warning (an annotation on the GitHub run), still green |
| more than one behind | red, until the pin is raised |
| not an exact stable version (`>=`, a beta), or missing | red |

When PyPI does not answer, it warns and goes on. So a new Home Assistant gives
a month's notice, and nobody can miss the second one.

**Raising the pin** (each month, when Home Assistant releases): change the
version in `ha_tests/requirements.txt`, run `scripts/ci.sh`, and fix what the
new release broke. The local virtualenvs live in the `homeframe-ha-tests-venv`
volume (one per runner lane), one directory per Python image and
`requirements.txt`, so the new pin builds a new one (about two minutes, once)
and a branch still on the old pin keeps its own; one unused for 30 days is
removed.

**The oldest Home Assistant.** The integration declares Home Assistant 2025.2
as its minimum (`hacs.json`, [FEATURES.md](FEATURES.md)). No run installs
that release: the suite needs the harness of the Home Assistant it runs on,
and one job on a current release is what keeps it honest every push. Code in
`custom_components/homeframe` must therefore keep to what 2025.2 has, and
guard anything newer.

## Home Assistant beta and dev: `.github/workflows/ha-nightly.yml`

Homeframe promises to work the day a new Home Assistant ships. Every night
(05:23 UTC, and on demand from the Actions tab) GitHub checks that promise
against the two Home Assistants that have not shipped yet:

- **beta**: `ghcr.io/home-assistant/home-assistant:beta`, the newest beta while
  one is out, the stable release between betas;
- **dev**: `ghcr.io/home-assistant/home-assistant:dev`, last night's build of
  Home Assistant core's dev branch, a month or more ahead of the release.

For each, `scripts/ha-nightly.sh <channel> <outdir>` (run it by hand on any
host with docker, git and python3) does two things:

1. **The integration's tests** (`ha_tests/`, for `custom_components/homeframe`)
   run inside that image, under `pytest-homeassistant` taken from Home
   Assistant core at the image's own revision: the release tag for a beta, and
   for dev the commit of the dev branch the image was built from (the last one
   before the image's build time). The test helpers always match the Home
   Assistant they test. The per-push job uses the same harness, as PyPI
   releases it for the current stable Home Assistant (above).
2. **The websocket contract.** The image is started with
   `tools/ci/ha-live-config/configuration.yaml` (default_config, an
   input_boolean, a template sensor), onboarded (`tools/ci/ha_nightly.py
   onboard`: an owner and an access token, nothing else), and
   `backend/tests/integration/test_ha_live_contract.py` runs against it with the
   backend's locked dependencies. It sends the backend's own commands through
   the backend's own client: sign-in and a wrong token, `get_states`,
   `get_config`, `get_services`, `auth/current_user`, the three registries,
   `state_changed` events after a `call_service`, `subscribe_entities` (its
   first frame, a change, and the refusal of an invalid id),
   `render_template` and its errors, history, the logbook, statistics, the
   energy preferences and an unknown command. Where the mock Home Assistant
   (`tests/doubles/mock_ha.py`) answers the same command, every key of the
   mock's answer must be in the real one, with the same kind of value. So the
   rest of the backend suite, which trusts the mock, is held to the real thing.
   The known differences are listed, with the reason for each, in `MOCK_ONLY`
   in that file. Anywhere else, the file is skipped: it needs
   `HOMEFRAME_LIVE_HA_URL` and `HOMEFRAME_LIVE_HA_TOKEN`.

The backend's other Home Assistant tests (`test_ha_client.py` and the rest)
run against the mock, which does not change with Home Assistant, so the
nightly run does not repeat them: the contract test is what ties them to a
real Home Assistant.

**Why the container tags and not PyPI.** Home Assistant publishes betas to
PyPI (`pip install --pre homeassistant`) but no dev builds: dev exists only as
the container. The image comes with Home Assistant and every dependency already
built, so a free GitHub runner pulls about 1.5 GB once per channel instead of
resolving and compiling Home Assistant's dependencies, and it is what users
run. The contract test needs a running Home Assistant anyway. PyPI's newest
release, betas included, is only looked up and shown beside the image's version
in the run's summary. Each channel takes about five minutes.

**Red.** A red channel fails its job. The report job then opens one issue
labeled `ha-compat`, or updates the one that is open: the title names the red
channels and their versions, the body has each channel's steps, its Home
Assistant version, image and core commit, and the failing tests (up to 30;
the run's `ha-nightly-<channel>` artifact has the logs, the junit XML and
Home Assistant's own log). A channel whose job ended without a result counts as
red. The first night both channels are green, it closes the issue with a
link to the run.

**The badge.** The README's "works with Home Assistant" badge is a shields.io
endpoint badge. A green beta writes its version to `ha-compat.json` on the
`ha-compat-badge` branch, one commit replaced each time, and the badge reads it
from raw.githubusercontent.com. A red beta leaves the file alone, so the badge
always names the newest Home Assistant release (beta or stable) the suite passed
on. Dev builds never name it. GitHub Pages is not used for the file because
the docs workflow deploys the whole site as one artifact: a file written there
by another workflow would be gone with the next docs deploy. Until the first
green night, the badge reads "invalid". The branch is never part of the
publish, which pushes only `main`.

**Permissions.** The test jobs only read the repository (and run Home
Assistant's and PyPI's code). The report job runs none of that: it can write
issues (and the label) and contents (for the badge branch, which it
force-pushes; nothing else).
