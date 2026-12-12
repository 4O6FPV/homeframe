# Contributing

Thank you for helping. This page is where to start, how to run the checks CI
runs, and the habits the code keeps. Everyone taking part follows the
[code of conduct](CODE_OF_CONDUCT.md). Security problems are reported
privately ([SECURITY.md](SECURITY.md)), never in an issue.

## Ways to help

You do not need to write code to make a difference:

- **Device reports.** Tell us how Homeframe runs on a screen, tablet, TV or
  e-ink display we have not listed (the *Device report* issue form).
  [docs/HARDWARE.md](docs/HARDWARE.md) grows from these.
- **Bug reports** with the steps to reproduce them. Remove names, addresses,
  calendars and camera images from screenshots and logs first.
- **Docs and help articles** (`docs/`, `docs/help/`): if a step confused you,
  the fix is probably a sentence. Every help article is shown inside the admin
  too.
- **Themes and board templates**: shareable `.homeframe` packages.
- **Translations** (below).
- **Code**: issues labeled `good first issue` are small and well described;
  `help wanted` ones are bigger. For anything large, open an issue or a
  discussion first so the design can be agreed before you build it.

The [demo image](docs/DEMO.md) is the fastest way to look around without a
Home Assistant: a made-up house that resets on every start.

## Layout

| Folder | What | Language |
| --- | --- | --- |
| `backend/` | The server | Python 3.12+ (the image ships 3.13), FastAPI |
| `frontend/src`, `frontend/runtime` | The screen runtime | JavaScript, no framework |
| `frontend/admin` | The admin | React + TypeScript |
| `agent/` | The Raspberry Pi screen agent (Homeframe agent) and its installer | Python (standard library), bash |
| `tv-app/` | Homeframe for TV (`app/`) and the Homeframe tablet app (`tablet/`), Android | Kotlin, Jetpack Compose |
| `ios-app/` | The Homeframe app for iPhone and iPad, in development (built with Xcode on a Mac, not by CI) | Swift, SwiftUI |
| `custom_components/homeframe/` | The Home Assistant integration (HACS); its tests are in `ha_tests/` | Python |
| `addon/` | The Home Assistant add-on (`repository.yaml` at the root makes this an add-on repository) | YAML |
| `deploy/` | Dockerfile, compose helpers, backup scripts | |
| `docs/` | User guides, the requirements list, the board prototype | |

[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) is the one-page tour.

## Running the checks

These are the same commands `.github/workflows/ci.yml` runs. A change is ready
when all of them pass.

### Backend

```bash
cd backend
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.lock
pip install --no-deps -e .
pip install "pytest>=8.3" "pytest-asyncio>=0.24" aiohttp "mcp==1.30.0"   # mcp: the MCP server test's client
python -m pytest
```

The full suite takes several minutes. `python -m pytest tests/unit` is quick,
and `-k <name>` runs one area.

### Frontend

```bash
cd frontend
npm ci
npx vitest run                          # unit tests
npx tsc --noEmit                        # types
npm run lint                            # eslint
npm run build:runtime                   # the screen runtime
npm run build:admin                     # the admin
node scripts/check-bundle-budget.mjs    # the runtime and the admin must stay small
```

The builds write into `backend/homeframe/web/`, where a local server picks them
up. End-to-end tests (`npm run test:e2e`, Playwright) are not in CI; run them
when you change what a screen draws.

### Agent

```bash
cd agent
PYTHONPATH=. python3 -m pytest tests
```

It needs nothing but pytest.

### TV app

In the toolchain container (nothing to install on the host), or with Gradle
8.10.2, JDK 17 and the Android SDK as CI has them:

```bash
cd tv-app
gradle --no-daemon testDirectDebugUnitTest lintDirectDebug assembleDirectDebug
```

[tv-app/README.md](tv-app/README.md) has the container command and the signed
release build. Signing keys never go in the repository.

### Shell scripts

```bash
for script in agent/*.sh deploy/*.sh tv-app/scripts/*.sh scripts/*.sh; do bash -n "$script"; done
shellcheck -S warning agent/*.sh deploy/*.sh tv-app/scripts/*.sh scripts/*.sh
```

### Image and secrets

```bash
docker build -f deploy/Dockerfile -t homeframe-local/server:dev .
docker run --rm -v "$PWD:/repo:ro" zricethezav/gitleaks:v8.21.2 \
  detect --no-git -s /repo -c /repo/.gitleaks.toml --redact
```

If gitleaks flags a value that is a deliberate fake in a test, add that exact
value to `.gitleaks.toml` — never a whole file or folder.

### Home Assistant integration

```bash
scripts/test-ha-integration.sh      # in Docker; or: cd ha_tests && pip install -r requirements.txt && pytest
```

CI also runs Home Assistant's `hassfest`, HACS's validation and the add-on
linter, which have no local equivalent worth the setup.

### Private words

```bash
scripts/check-private.sh            # add --counts for a per-term tally
```

Fails if the tree contains any term from a private deny-list — the names,
addresses and Home Assistant ids of a real home, which must never be
published. The list is not in the repo: the script reads
`~/.config/homeframe-private-words` (one term per line, `#` comments), or a
path in `HOMEFRAME_PRIVATE_WORDS`; CI passes the `HOMEFRAME_PRIVATE_WORDS`
repository secret. With no list it skips and says so. Examples in code, tests
and docs use neutral stand-ins: people Alex and Sam, `example.com`, and the
documentation address range `192.0.2.0/24`.

### Running it locally

```bash
docker compose up -d --build      # then http://localhost:8080/admin
```

## How the code is written

- **Tests come with the change.** A fix gets a test that fails without it; a
  feature gets tests for what it promises and for how it fails. Backend tests
  run against scripted doubles of Home Assistant, Frigate and the rest
  (`backend/tests/doubles/`) — never against a real house.
- **Comments say why, in sentences.** The code already says what. A comment
  explains the reason, the failure it prevents, or the incident that taught it
  ("a container with no TZ is UTC, so 22:00 meant 3 pm here"). Requirement ids
  (`FR-…`, `NFR-…`) point into [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md).
- **Small files.** Keep a file under about 400 lines. When one grows past that,
  split it by responsibility (the Pi guide is `PiSetup.tsx` plus
  `components/pi/`, one file per pair of steps).
- **No inline JavaScript or CSS from Python.** Pages ship as static files built
  by the frontend; the Content-Security-Policy allows no `'unsafe-inline'`, and
  a test checks it. If the server needs to pass data to a page, pass data, not
  code.
- **Secrets stay on the server.** Tokens and passwords go into the encrypted
  secret store, are never returned by the API, and never appear in a log line,
  a board's JSON or the backup file.
- **Words a person reads are plain.** Errors say what to do next, not the
  exception. Buttons and headings in the admin use the same names the guides
  in `docs/` use — change both together.
- **The admin's words go in the file for their feature.** Its English catalog
  is one file per feature, `frontend/src/i18n/en/admin/<group>.json`, holding
  the ids that start `admin.<group>.`. Add your strings to the file for your
  feature, or to a new file for a new one (nothing lists the files); see
  [docs/TRANSLATING.md](docs/TRANSLATING.md).
- **The runtime stays light.** It must run on a Raspberry Pi 3. Nothing from
  the admin (React and friends) may reach the runtime bundle; the budget script
  enforces its size.
- **Configuration belongs to the server.** A screen holds as little as possible
  ([ENDPOINT-CONTRACT.md](ENDPOINT-CONTRACT.md)).

## Translations

Everything a person reads is in English today. Translations are welcome as
pull requests:

- **The Home Assistant integration**: add
  `custom_components/homeframe/translations/<language>.json`, a copy of
  `en.json` with the values translated (the keys stay as they are).
  `strings.json` is the English source Home Assistant's tools read; keep
  `en.json` the same as it.
- The admin, the screens and the Android apps are not set up for translation
  yet. If you would like to do that groundwork, open an issue first.

## Commits and pull requests

One change per commit, with a message that says what changed and why. Run the
checks above before opening a pull request; CI runs them again. The pull
request template has a short checklist: tests, nothing private, plain words,
docs, and a changelog fragment for anything a user would notice: one small
file, `changelog.d/<short-name>.md`, holding the line (the format is in
[changelog.d/README.md](changelog.d/README.md)). Do not edit `CHANGELOG.md`
itself: every pull request adding a line at its top conflicted with every
other; the fragments are folded into it for you.

By contributing you agree that your contribution is licensed under the
project's license ([LICENSE](LICENSE)), the same terms everyone else uses it
under.
There is no separate contributor agreement.

Releases, version numbers and what counts as a breaking change:
[docs/VERSIONING.md](docs/VERSIONING.md) and [docs/RELEASING.md](docs/RELEASING.md).

The public history starts at a single squashed commit; the development history
before it stays private. [docs/RELEASING.md](docs/RELEASING.md) has how that
first push is made.

## How contributions land

This repository is published from a private source, so a pull request is not
merged with GitHub's button. A maintainer reviews it here, applies the same
change in the private source (sometimes adjusted to code that has moved on
since you branched), runs the checks, and publishes. The pull request is then
closed with a comment that links the commit carrying your change, and you are
named on that commit as a co-author (`Co-authored-by:`), so it counts as yours
on GitHub. Review comments, questions and follow-up commits on your pull
request are all still welcome while it is open.

Dependabot's pull requests are not merged here either: maintainers apply the
same update in the source the repository is published from, and close the pull
request with a link to the commit that carries it
([docs/RELEASING.md](docs/RELEASING.md), "Dependency updates").
