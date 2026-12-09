# Local CI

The full suites take a long time (the backend alone is minutes, vitest and
Gradle more), and the build host is often also the house's own server. So a change
runs **the tests it touches**, and the full suites run **once a night** when the
host is quiet.

## Per change: `scripts/ci.sh`

```
scripts/ci.sh                 # changes since the last deployed build
scripts/ci.sh --base main     # changes since a ref
scripts/ci.sh --plan          # print what would run and why; run nothing
scripts/ci.sh --full          # every suite
scripts/ci.sh --keep-going    # don't stop at the first red step
```

It takes `git diff BASE HEAD` plus anything uncommitted or untracked, maps each
file to a test set (`scripts/ci_select.py`), prints the choice and the reason
for each, runs the steps one at a time, and ends with `CI-GREEN <sha>` or
`CI-RED <sha>`. A red run exits nonzero.

The default base is the last deployed commit: the `deployed-sha` file the deploy
writes into the state directory, then the commit tag of the image the running
container uses. If neither is there, it uses `HEAD~1`.

| Changed | Runs |
|---|---|
| `backend/homeframe/<module>` | backend and agent test files that import the module or name it in a string (`monkeypatch.setattr("homeframe.x.y", …)`), unit and integration. If none do, it runs the tests of the modules that import it, up to two levels up. Ruff runs on every changed `.py` file. |
| a backend or agent test file | that file |
| anything that runs backend tests | step `pytest-public`: the tree copied and published as `scripts/make-public-history.sh --owner homeframe --repo homeframe` would publish it (`scripts/set-owner.sh` fills the placeholders), and the backend tests that touch `set-owner.sh`'s files (a module, its route or its path) or a placeholder run on that copy. Code that only breaks once the placeholders are filled (a sentinel, the gallery's address) is red here, not first on GitHub |
| package data (`homeframe/pages/*`, fonts) | tests of the modules that read the file by name; the full suite if nothing names it |
| `agent/hadash_agent/<module>` | the same import scan over the agent and backend tests |
| `frontend/` sources | the full vitest suite (the invariant tests, such as component names, the design-rules ledger and the source scans, read the whole tree off disk, so `vitest related` cannot find them), `tsc --noEmit` only if a `.ts`/`.tsx` file changed, and eslint on the changed files that `npm run lint` covers |
| `tv-app/app/`, `tv-app/tablet/` | that Gradle module's `testDirectDebugUnitTest`, `lintDirectDebug`, `lintPlayDebug` and `bundlePlayRelease` (an unsigned AAB: the Play build still builds) |
| `tools/tvcrawl/`, `tools/uiqa/` (not their README) | that kit's stdlib unit tests, `python3 -m unittest discover -t . -s tools/<kit>/tests`, on the host |
| the third-party licenses: the lockfiles, `licensing/`, `scripts/third-party-notices.py`, `THIRD_PARTY_NOTICES.md`, a Gradle build, any font, sound, image or model, and shipped frontend sources (a new import can make a package shipped) | the `tools/licences/` unit tests, then step `notices`: `THIRD_PARTY_NOTICES.md` regenerated from this tree's npm and pip packages (Android from the committed `licensing/android-deps.json`) and compared with the committed copy, the license policy, and the apps' `licences.json`. When it is stale the step is red and the current file is in `logs/<sha>/notices/` |
| `custom_components/`, `ha_tests/`, `hacs.json` | `scripts/test-ha-integration.sh`: the integration's suite on the current stable Home Assistant ([below](#the-home-assistant-every-push-is-tested-against)) |
| `image/` (the Pi image, the mini PC setup stick in `image/pc/live`, its screens and boot pictures in `image/brand`, the text installer, the Imager list), `.github/workflows/` (image/tests checks the image workflow) | `pytest image/tests` (step `image-tests`, in the backend's test venv): the build files' checks, no build. The built ISO is tried by hand in the VM driver before a release ([RELEASING.md](RELEASING.md)) |
| `.github/workflows/*.yml` | actionlint over every workflow (step `actionlint`), the same version as GitHub's `workflows` job: ci.sh reads the `rhysd/actionlint:<version>` tag from `ci.yml`. A workflow GitHub would refuse is red here first (one reached GitHub on 2026-12-02) |
| the docs site: `mkdocs.yml`, `docs/`, `tools/mkdocs/`, the root `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md` | `mkdocs build --strict` (step `docs-site`, MkDocs from `docs/requirements.txt` in its own volume): a broken link or a nav entry with no page is red |
| what a board draws (`frontend/src`, `frontend/runtime`, the crawl page and gate; not tests or docs) | the UI crawl gate's fast set (`scripts/uiqa-crawl.sh fast`). It also runs when that tree differs from the last committed tree the crawl passed on (`$HOMEFRAME_CI_STATE/uiqa-crawled-tree`), whatever the diff against the base: a merge whose own diff touched no board can still ship board code the crawl never passed together |
| what shapes the server's answers to the demo house: the API routes (`backend/homeframe/api/`), the models, `*/model.py`, `*/models.py`, `*/admin.py`, `panels/`, `alerts/`, the lockfile, the mock Home Assistant, `demo/`, the capture and the drift check, the committed fixtures | the demo drift check (step `demo-drift`, below) |
| what decides how a screen behaves with its server or Home Assistant away (#134): the runtime's `boot-*` and `alarm-ring` modules, `core/connection.js`, `core/alarms.js`, `core/health.js`, `runtime/main.js`, the service worker, the alarms service, `demo/run.py`, the check and its script | step `outage`: `scripts/uiqa-outage.sh` starts the demo image with its outage control (`HOMEFRAME_DEMO_CONTROL_PORT`) and drives a bedside screen in Chromium while the real server process is stopped and started again, then the demo house's Home Assistant (`tools/uiqa/crawl/outage.py`, checks OUT-1 to OUT-3): a calm "Reconnecting…" within 8 s, no error page, blank glass or reload, the clock keeps time, an alarm rings at its time with the server down, its Dismiss reaches the server once it is back, and the Home Assistant notice comes and goes. About four minutes |
| what goes into the screens' runtime bundle or the admin's: `frontend/src`, `frontend/runtime`, `frontend/admin` (not tests or docs), `vite.config.js`, `vite.admin.config.js` and what they load (`scripts/legacy-css.mjs`, `tools/i18n-languages.js`), `package.json`, the lockfile, the budget script | step `bundle-budget`: `frontend/scripts/check-bundle-budget.mjs`, the check the deploy's Docker build runs (start-up bundle within 292 KB gzipped, under NFR-2's 300, no framework in it, the on-demand and old-browser caps; and the admin's whole JS and CSS within 600 KB gzipped, held a little above its size of 586 KB when its budget was added, issue 192: raise `ADMIN_BUDGET_BYTES` in the change that needs more). It reuses the runtime and admin that this run's `admin-crawl` or `demo-drift` step built, else it builds both first. Before this step a deploy failed on the budget (issue 76) |
| anything | `scripts/check-private.sh`, on every run, `scripts/us_spelling.py check` on the changed files (step `us-spelling`): a British spelling in their words, comments or docs is red ([TRANSLATING.md](TRANSLATING.md#us-english-and-british-english)), and `scripts/set-owner.sh --check-listed` (step `owner-files`): every file with a publish-time placeholder (the owner and repository words `set-owner.sh` fills) is in its `FILES` or `EXCLUDE`, or the publish would stop on it (it did three times), and `scripts/changelog.py check` (step `changelog`): every changelog fragment in `changelog.d/` is well formed, so folding them into `CHANGELOG.md` never stops on one |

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
the sha, base, changed files, chosen sets, each step's status and time, the
overall result, and `green_for_sha`. Each step's full log is in
`logs/<sha>/`. A run with uncommitted changes is recorded, but it is never
green for the sha, because the tests didn't run on that commit's tree.

**In parallel.** The backend and agent suites run under pytest-xdist
(`-n <workers> --dist worksteal`), and vitest forks that many workers. The
worker count is the number of cores the run may use: `CI_CPUS` when it is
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

## Speed: two gates, reuse, flaky steps

A default `scripts/ci.sh` run is the **deploy gate**: what the change touches,
lint, types, the crawls whose inputs changed. `scripts/ci.sh --full` is the
**publish gate**: every suite, the full crawl set, both apps built.
`publish-public.sh` is to refuse a tree without a green `--full` record
(`scripts/ci.sh --check-publish` exits 0 only then), and the nightly run
(below) makes one every night. The deploy gate stays absolute: a red run
never deploys.

**Fail fast.** The deploy gate runs the cheap, deterministic checks first
(check-private, us-spelling, owner-files, changelog, ruff, eslint, `tsc`, `secrets`:
gitleaks with `.gitleaks.toml` over the changed files, as GitHub's job and
`publish-public.sh` run it, then `actionlint` and `tools`: the tools' stdlib
unit tests, about 80 s), then the suites, then the crawls and the apps, and
stops at the first red step. `tools` ran after the crawls before, so a red one
was said 30 minutes late. `--keep-going` holds only for `--full` (the
nightly run, the publish gate) or with `CI_KEEP_GOING=1`: a release on
2026-12-05 failed ruff in 2 s and ran on for an hour before saying red.

**Preflight.** `scripts/ci.sh --preflight` runs only the cheap part: the
checks above (`tools` included) plus the targeted pytest files (not a full
suite, not vitest, no crawl, no app), in a few minutes, before a full run. Its record is
`runs/<sha>.preflight.json` with its logs in `logs/<sha>-preflight/`, never
green for the deploy gate, and it never touches a real run's record or logs.

**Fast.** `scripts/ci.sh --fast` is a branch's check while it is worked on:
everything the plan names (lint, types, vitest, the pytest suites, budgets,
the apps when they changed) except the browser steps: the crawls, the demo
site and its drift check, the outage check and the Debian install. Those took
8 to 36 minutes of each branch run on 2026-12-08 and ran again on the merged
batch anyway, so they run once, there: several branches land as one batch, and
that batch's default run is the deploy gate. Its record is
`runs/<sha>.fast.json` with its logs in `logs/<sha>-fast/`, never green for
the deploy gate. A batch whose browser step is red is looked at by branch.

**Caches** were measured warm already: of the step logs kept on 12-05, the
backend venv was reinstalled in 42 of 630 runs, `npm ci` ran in 39 of 675
(13-21 s each), MkDocs in 19 of 299, and a lane's Gradle home was seeded
once. That is a few seconds a run on average, so no prebuilt image was added.

**The nearest green tree.** A run diffs against the requested base (the
deployed build, or `--base`) unless an earlier green run's commit is an
ancestor of HEAD and nearer (fewer changed files): then it diffs against that
commit (`scripts/ci_reuse.py base`). The record's `base` stays the oldest
commit whose changes are covered, so the deploy gate in `homelab.sh` reads it
unchanged; `diff_base` says what the run diffed against, `reused_from` which
record. An identical tree diffs to nothing: only check-private, us-spelling,
owner-files and changelog run, here, in seconds, no lane taken, and the line names the
earlier run's logs. This is as sound as targeted selection itself: a test no
file of diff(green, HEAD) selects sees the inputs it passed on. A record is
only used when it is green on a clean tree, at most `CI_REUSE_MAX_AGE_H` (72)
hours since its tests ran, made by the same `ci.sh`, `ci_select.py`,
`ci_reuse.py` and `ci_flaky.py`, with no coverage-reducing override
(`CI_UIQA_SET`, `UIQA_BOARDS`, `CI_VITEST_ARGS`), and covering at least what
was asked (a full run, or its own `base` no newer than the requested one).
`--full`, `--no-reuse` and `CI_REUSE=0` never reuse.

**Content-addressed crawls.** The UI crawl, the admin crawl and the demo site
run exactly when the inputs they read have not passed them yet, on any
branch: `scripts/ci_reuse.py input-key <step>` hashes `git ls-tree` of their
paths (tests and docs left out; the crawl's key also names its set and the
frontend lockfile) and a pass writes `$STATE/passed/<step>/<key>`. Before, one
"last passed tree" file was shared by every worktree, so two agents on two
branches made each other crawl again.

**The apps' demo house.** A change to only what the apps' demo house is built
from (the demo capture, `tools/demo/app_house.py`, the demo shim) runs the
part that reads it: the TV's `DemoHouseTest` on the rebuilt `house.json`, and
the tablet's demo board built. The modules' own tests, lint and release
bundle run when `tv-app/` changes, in `--full` and every night.

**Escalation** also covers sign-in (`auth/`), `permissions/`, `storage/`,
`core/safepath.py`, `core/security_headers.py`, any `*migrat*.py`, and the
image the deploy builds (`deploy/Dockerfile`: backend and frontend in full).

**Flaky steps.** A failed step retries once, only what failed
(`scripts/ci_flaky.py`): the failed pytest ids (at most 25), the failed vitest
files (at most 10), the crawl's failed boards (at most 3; never a theme, the
board check or the theme check), or for the admin crawl, demo site, outage
check and app builds the whole step when the host failed it (a connection
reset or refused, a browser or Gradle daemon gone, out of memory; not a
timeout). Lint, types, drift and notices never retry. A step that passes its
retry is `FLAKY`: the run is green, the step is `flaky` in the record, the end
line says so, the first try's log stays next to it, and a line goes to
`$STATE/flaky.log` to be fixed. `CI_RETRY=0` turns retries off.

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
- **No nightly:** `scripts/ci-nightly.sh` was never scheduled (no cron line, no
  `nightly.json`), so `--full` ran 3 times in five days.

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

It takes about three and a half minutes on the runner (building the runtime and
the admin, starting the demo, a headless browser through every screen and admin
page), so it is selected, not run on every backend edit: `DEMO_DRIFT` in
`scripts/ci_select.py` lists what shapes the answers (the table above). Anything
it misses (a service deep in the backend that changes an answer) is caught by
`--full`, which always runs it, and so by the nightly run, and by the release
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
`result: green` and `dirty: false`. The run must also cover every change since
the build that is running now: either `full: true`, or its `base` is an ancestor
of the deployed commit. After each deploy and rollback, the wrapper writes the
deployed commit to `deployed-sha`, which is the next run's base. Rollbacks are
not gated. A `--force` override deploys anyway and prints a warning.

## Nightly: `scripts/ci-nightly.sh`

It runs `ci.sh --full --keep-going` with `CI_REUSE=0` (nothing reused: it also
catches what changed under a reused result, such as a floating image), under
`nice -n 15 ionice -c3`, with the containers at the lowest CPU weight. Its
green record is a publish gate for that tree. `--ref shore-up` first checks
out that ref (detached) in a dedicated, clean checkout and runs the ref's own
copy of the script. With a CI runner configured the steps run there in a
normal lane and the run is never skipped; without one it skips (`result:
skipped`) when this host's 15-minute load average is above
`HOMEFRAME_CI_MAX_LOAD` (half the CPU count), and `--force` runs it anyway.
The result goes to `nightly.json` and the output to `nightly.log`, both in the
state directory. A red night writes `NIGHTLY-RED` there (the time, the sha,
the failed steps, the logs), and every `scripts/ci.sh` run prints it until a
nightly is green again.

On the house server it runs from a dedicated checkout at 21:15 UTC, the
runner's least busy hour in the 12-01 to 12-05 records:

```
15 21 * * * cd $HOME/hf-wt-nightly && scripts/ci-nightly.sh --ref shore-up --force >/dev/null 2>&1
```

The Homeframe backend has no authenticated endpoint that accepts a failure
report from an outside process, so a red night is recorded only in
`nightly.json`. To be told about it, set `HOMEFRAME_CI_NOTIFY` to a command; it
runs with the status file's path when the result is red. Showing it in the admin
would need a new endpoint: a write route on the integration API, authenticated
with an API token, that records a "system" event the admin lists. That endpoint
does not exist yet.

Playwright (`npm run test:e2e`) is not part of either script. Run it on its own
when you need it.

A schedule is not installed by these scripts. On a host whose clock is UTC,
03:00 local falls on a different UTC hour in summer and in winter. Use one cron
line that fires at both UTC hours and runs only when it is 03:00 local. Replace
`<Area/City>` and the two UTC hours with your own:

```
0 10,11 * * * [ "$(TZ=<Area/City> date +\%H)" = 03 ] && /path/to/checkout/scripts/ci-nightly.sh >/dev/null 2>&1
```

## On GitHub: `.github/workflows/ci.yml`

Once the repository is on GitHub, every push (any branch) and every pull
request runs every suite in full on GitHub's machines, so the full runs no
longer need a local host:

| Job | Runs |
|---|---|
| Backend tests | the whole backend pytest suite, on Python 3.12 and 3.13, from the locked dependency set |
| Frontend | `vitest run`, `tsc --noEmit`, `npm run lint`, both builds and the bundle budget |
| Agent tests | the Pi agent's pytest suite |
| Root helper on Bookworm | `agent/tests/test_root_helper.py` on Python 3.11 and OpenSSL 3.0, what a Raspberry Pi OS Bookworm screen runs (also the local `pytest-bookworm` step) |
| Home Assistant integration | `ha_tests/` on the current stable Home Assistant, after the check that the pin is current ([below](#the-home-assistant-every-push-is-tested-against)) |
| hassfest | Home Assistant's validator on `custom_components/homeframe` |
| HACS validation | `hacs/action` with no check ignored (the Marketplace catalog asks for a link to a passing run without `ignore`) |
| Add-on config | the add-on linter on `addon/config.yaml` |
| TV and tablet apps | `testDirectDebugUnitTest`, `lintDirectDebug`, `lintPlayDebug` and `assembleDirectDebug` for `:app` and `:tablet` (debug APKs kept 7 days) |
| Shell scripts | `bash -n` and `shellcheck -S warning` |
| Workflow files | actionlint |
| Docker image builds | `deploy/Dockerfile`, not pushed |
| Private words | `scripts/check-private.sh`, with the `HOMEFRAME_PRIVATE_WORDS` secret |
| Secret scan | gitleaks over the whole history |
| Third-party licenses | `THIRD_PARTY_NOTICES.md`, `licensing/android-deps.json` (from the TV app job's fresh Gradle classpaths) and the apps' `licences.json` regenerated and compared, and the policy. The local `notices` step does the same except the Gradle side |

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
