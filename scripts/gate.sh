#!/usr/bin/env bash
# The gate: what has to be green before a build is worth deploying.
#
# CI (.github/workflows/ci.yml) runs the same checks on every change; this is
# the local copy the deploy wrapper (deploy/deploy.sh) refuses to skip. Each stage is
# named and timed, and the first red one stops the run: a chain that runs
# everything and reports at the end is a chain nobody reads to the end.
#
#   scripts/gate.sh [--e2e] [--e2e-anytime] [--audit] [--skip <stage>]...
#
# Stages, in order:
#   lint        eslint over src/, runtime/ and e2e/
#   typecheck   tsc --noEmit (the admin is TypeScript and is not linted)
#   vitest      the unit suites, dot reporter
#   pytest      backend/tests with the backend venv
#   agent       agent/tests with the same venv (the agent has no deps)
#   build       the runtime bundle plus its size budget (NFR-2), then the admin bundle
#               (the e2e stage opens the admin; a fresh worktree has no build of it)
#   e2e         Playwright, only with --e2e. Runs at any hour: the board specs
#               pin the clock (e2e/fixtures/clock.mjs) and that pin was proved
#               green at night on this box on 2026-09-25 (542 passed at 20:57).
#               --e2e-anytime is now a no-op, accepted so older runbooks keep
#               working.
#   audit       only with --audit: pip-audit over requirements.lock if it is
#               installed, and npm audit over production deps
#
# HOMEFRAME_PY overrides the Python used for both pytest stages.

set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"

E2E=0
E2E_ANYTIME=0
AUDIT=0
SKIP=()
while [ $# -gt 0 ]; do
  # E2E_ANYTIME: the flag is accepted for compatibility; nothing reads it yet.
  # shellcheck disable=SC2034
  case "$1" in
    --e2e) E2E=1 ;;
    --e2e-anytime) E2E=1; E2E_ANYTIME=1 ;;
    --audit) AUDIT=1 ;;
    --skip) shift; SKIP+=("$1") ;;
    *) echo "gate.sh: unknown argument $1" >&2; exit 2 ;;
  esac
  shift
done

PY="${HOMEFRAME_PY:-${ROOT}/backend/.venv/bin/python}"
if [ ! -x "${PY}" ]; then
  # A worktree has no venv of its own; the main checkout's is the same
  # interpreter with the same packages.
  for candidate in "${ROOT}/../../../backend/.venv/bin/python" "${HOME}/hadash/backend/.venv/bin/python"; do
    if [ -x "${candidate}" ]; then PY="${candidate}"; break; fi
  done
fi
if [ ! -x "${PY}" ]; then
  echo "gate.sh: no Python found (set HOMEFRAME_PY or create backend/.venv)" >&2
  exit 1
fi

skipped() {
  local stage="$1"
  for s in "${SKIP[@]:-}"; do [ "${s}" = "${stage}" ] && return 0; done
  return 1
}

STARTED="$(date +%s)"
stage() {
  local name="$1"; shift
  if skipped "${name}"; then
    printf 'STAGE %-10s skipped on request\n' "${name}"
    return 0
  fi
  local t0 t1
  t0="$(date +%s)"
  printf 'STAGE %-10s ...\n' "${name}"
  if "$@"; then
    t1="$(date +%s)"
    printf 'STAGE %-10s ok    %4ss\n' "${name}" "$((t1 - t0))"
  else
    t1="$(date +%s)"
    printf 'STAGE %-10s FAIL  %4ss\n' "${name}" "$((t1 - t0))" >&2
    echo "gate.sh: stopped at ${name} after $((t1 - STARTED))s" >&2
    exit 1
  fi
}

run_in() { local dir="$1"; shift; (cd "${dir}" && "$@"); }

stage lint      run_in frontend npm run --silent lint
stage typecheck run_in frontend npm run --silent typecheck
stage vitest    run_in frontend npx vitest run --reporter=dot
stage pytest    run_in backend "${PY}" -m pytest -p no:cacheprovider
stage agent     run_in agent "${PY}" -m pytest -p no:cacheprovider
# The admin bundle too: the e2e stage opens the admin (settings, builder,
# rank-editor, profiles, a11y — 84 tests), and the fixture backend serves it
# from backend/homeframe/web/admin, which a fresh worktree does not have. On
# 2026-09-25 that read as 84 admin specs timing out at 10 s each on a branch
# that had not touched the admin. The budget check stays on the runtime; the
# admin is not shipped to a panel.
stage build     run_in frontend sh -c 'npm run --silent build:runtime && npm run --silent build:admin && node scripts/check-bundle-budget.mjs'

if [ "${E2E}" -eq 1 ]; then
  # The night curfew is gone, and this is the run that retired it.
  #
  # The Playwright stage used to refuse 20:00-07:00, because three board specs
  # read the wall clock and went red after dark. `e2e/fixtures/clock.mjs` pins
  # the clock, but a pin nobody had exercised at night is a claim, not a proof
  # — so the guard stayed and every build had to be gated by day and landed by
  # night. Proved 2026-09-25 at 20:57 PDT with `--e2e-anytime`: 542 passed,
  # green in 670s, zero failures. `--e2e-anytime` is kept as an accepted no-op
  # so the runbooks and the scheduled jobs that pass it do not break.
  stage e2e run_in frontend npx playwright test --config playwright.config.mjs
else
  printf 'STAGE %-10s not requested (--e2e)\n' e2e
fi

if [ "${AUDIT}" -eq 1 ]; then
  audit() {
    if "${PY}" -m pip_audit --version >/dev/null 2>&1; then
      "${PY}" -m pip_audit -r backend/requirements.lock
    else
      echo "gate.sh: pip-audit is not installed in ${PY}; skipping the Python half (pip install pip-audit)"
    fi
    run_in frontend npm audit --omit=dev
  }
  stage audit audit
else
  printf 'STAGE %-10s not requested (--audit)\n' audit
fi

echo "gate.sh: green in $(( $(date +%s) - STARTED ))s"
