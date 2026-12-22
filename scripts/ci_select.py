#!/usr/bin/env python3
"""Map a list of changed files to the test sets `scripts/ci.sh` runs.

    git diff --name-only BASE HEAD | scripts/ci_select.py [--full] [--format sh|json]

Reads changed paths (repo-relative, one per line) on stdin and prints a plan:
what runs and why each file chose it. `--format sh` prints shell assignments
(arrays quoted with shlex) for ci.sh to `eval`; `--format json` the same as
JSON; both also print the human-readable reasons, as `CI_WHY` lines in sh form.

The rules, by area. When in doubt it escalates to the area's full suite: a
test not running is worse than one running for nothing.

backend (python, package `homeframe`, tests in backend/tests) and
agent (package `hadash_agent`, tests in agent/tests):
  * a changed module M: every test file of either area that imports M or names
    it in a string (`monkeypatch.setattr("homeframe.x.y.z", ...)`). A package's
    `__init__.py` counts as the package, so tests of anything under it run.
  * if nothing references M directly, the tests of the modules that import M,
    one and then two levels up the import graph.
  * a changed module that declares routes (an `APIRouter`: everything under
    backend/homeframe/api/, and the few routers elsewhere): every test file
    that names one of its routes' paths, because most tests reach a route
    through the HTTP app and import nothing of it. A route is known by its
    path up to its first `{parameter}` (`/api/dashboards/{id}/publish` is
    `/api/dashboards`), so a test that builds the rest of the path itself is
    still found; that also picks tests of other routes under the same path,
    which is the price. A path the module does not spell out (a constant from
    another module) or one that is all parameter is named in the plan's notes
    and chooses nothing.
  * a changed test file: that file. Another file under tests/ (conftest,
    doubles, helpers): the full suite of that area.
  * a non-Python file inside the package (pages/*, fonts): tests referencing
    the package directory it sits in.
  * ruff over every changed .py file that still exists.
frontend:
  * the full vitest suite when any source file changed (the invariant tests
    read the tree off disk, which `vitest related` cannot see), `tsc --noEmit`
    only when a .ts/.tsx file changed, and eslint over changed files that
    `npm run lint` covers (src/, runtime/, e2e/; the admin is tsc's job).
uiqa crawl (tools/uiqa/crawl, scripts/uiqa-crawl.sh): the UI regression gate,
  its fast set (two boards, two levels deep), when what a board draws or does may
  have changed: frontend source or CSS other than tests, the crawl page, the gate
  itself. `--full` (on demand, before a release or after a big UI change) runs
  its full set (every board and tier, frames judged).
tv-app/app, tv-app/tablet: that Gradle module's debug unit tests and lint. When
  only what its bundled demo house is made from changes (APP_DEMO: the web demo's
  capture, its board, tools/demo/app_house.py), not the module: mode "demo", the
  part that reads it (the TV: DemoHouseTest on the real house.json; the tablet:
  its demo board built), not the module's lint and release bundle; `--full` and
  the weekly full run build both modules whatever changed.
custom_components/, ha_tests/: the HA integration suite (it is small).
docs site (mkdocs.yml, docs/, tools/mkdocs/, the root CONTRIBUTING, SECURITY and
  CODE_OF_CONDUCT it includes): `mkdocs build --strict`, so a broken link is red.
tools/<suite>/ (tvcrawl, uiqa: the device test kits; licenses; demo; gallery; ci: ci.sh's
  lanes and locks, also run when scripts/ci.sh changes): that kit's unit
  tests (stdlib unittest, on the host, seconds). Their README.md files are docs.
gallery/ (the community gallery's entries): the check every entry passes
  (backend/tests/unit/test_gallery.py, the server's own reader), the index
  generator's tests (tools/gallery) and the docs site that publishes them.
image/ (the Pi image; the mini PC setup stick, image/pc/live, with its screens
  and boot pictures, image/brand; the text installer) and .github/workflows/
  (the image build workflow they check): `pytest image/tests` (no build, seconds).
.github/workflows/: actionlint over every workflow, the version GitHub's
  workflows job runs (ci.yml), so a workflow GitHub would refuse is red here first.
shell scripts (agent/*.sh, deploy/*.sh, tv-app/scripts/*.sh, scripts/*.sh: the
  files of ci.yml's `shell` job, top level only): `bash -n` and `shellcheck -S
  warning` over all of them (step `shellcheck`), when one changed.
addon/config.* and addon/build.*, and ci.yml (it pins the linter): the add-on
  linter of ci.yml's `addon-lint` job (step `addon-lint`).
custom_components/: Home Assistant's hassfest (step `hassfest`), beside the suite.
demo drift (tools/demo/drift.py, scripts/demo-capture.sh): the demo house captured
  afresh and compared, by shape, with the committed frontend/demo/fixtures/capture.json,
  when what shapes the server's answers changes (DEMO_DRIFT: the API routes and the
  models, the panels and alerts the screens are sent, the demo house, the capture
  itself). Minutes, so not for every backend edit; `--full` always runs it.
bundle budget (frontend/scripts/check-bundle-budget.mjs): the screens' start-up
  bundle against its budget, and no framework in it, and the admin's bundle against
  its own, as the deploy's Docker build checks it, when what goes into either
  bundle changes (BUNDLE: frontend/src, frontend/runtime, frontend/admin, the vite
  configs and what they load, the lockfile). It reuses the builds of this run's
  admin crawl or demo drift when one ran.
install on Debian 13 (agent/tests/container/install-debian13.sh): install.sh for
  real, when the installer or what it installs changes (DEB13_DIRS); `--full` always.
check-private, us-spelling (changed files), set-owner's list of the files with a
  publish-time placeholder (`scripts/set-owner.sh --check-listed`): always.

ESCALATE (below) lists the shared files that send an area to its full suite.

`--fast` (scripts/ci.sh --fast, a branch's check while it is worked on; docs/CI.md,
"Fast") selects harder, because the deploy gate runs the whole suites on the
merged batch anyway:
  * a shared backend module in FAST_SCAN (the models, sign-in, permissions, the
    stores, the app context, the router list): the tests that import or name it,
    not the whole suite. A shared module no test names, and everything else in
    ESCALATE (conftest, the doubles, settings, the app factory, a migration, the
    lockfile), still runs the whole suite.
  * frontend: `vitest related` over the changed files, plus every test that reads
    the tree off disk (the invariant tests, which no import graph finds). A
    deleted source or a config in ESCALATE still runs the whole suite.
  * pytest-public only when a file `scripts/set-owner.sh` fills changed, and
    pytest-bookworm only when the root helper or its test did.
Each of these says what it left to the deploy gate, as a `fast:` line.
"""

from __future__ import annotations

import argparse
import functools
import ast
import fnmatch
import json
import re
import shlex
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Shared files: a change sends the named areas to their full suites.
# Patterns are fnmatch globs over repo-relative paths (`*` crosses `/`).
ESCALATE: list[tuple[str, tuple[str, ...], str]] = [
    # backend: shared wiring, configuration, schemas, test scaffolding, deps
    ("backend/pyproject.toml", ("backend", "agent"), "python project/pytest/ruff config"),
    ("backend/requirements.lock", ("backend",), "backend lockfile"),
    ("backend/homeframe/__init__.py", ("backend",), "the package root"),
    ("backend/homeframe/core/settings.py", ("backend",), "settings.py"),
    ("backend/homeframe/core/context.py", ("backend",), "the app context every route shares"),
    ("backend/homeframe/app.py", ("backend",), "the app factory every integration test builds"),
    ("backend/homeframe/api/routers.py", ("backend",), "the routers the app factory includes"),
    ("backend/homeframe/models/*", ("backend",), "shared schema (pydantic models)"),
    ("backend/tests/conftest.py", ("backend",), "conftest"),
    ("backend/tests/doubles/*", ("backend",), "shared test doubles"),
    # Who may do what, and what is kept: a targeted run would trust the import
    # scan with the routes these guard, and a deploy cannot take a bad one back
    # (a migrated store stays migrated).
    ("backend/homeframe/auth/*", ("backend",), "sign-in, sessions and tokens every route relies on"),
    ("backend/homeframe/permissions/*", ("backend",), "permissions every route checks"),
    ("backend/homeframe/storage/*", ("backend",), "the stores every module keeps its data in"),
    ("backend/homeframe/core/security_headers.py", ("backend",), "headers on every answer"),
    ("backend/homeframe/core/safepath.py", ("backend",), "path checks every file route uses"),
    ("backend/homeframe/*migrat*.py", ("backend",), "a data migration"),
    # The image the deploy builds (its Docker build runs the bundle budget and installs the lockfiles).
    ("deploy/Dockerfile", ("backend", "frontend"), "the image the deploy builds"),
    # agent
    ("agent/pyproject.toml", ("agent",), "agent project/pytest config"),
    ("agent/tests/conftest.py", ("agent",), "conftest"),
    # frontend: deps, build/test/lint/type config, the widget contract
    ("frontend/package.json", ("frontend",), "package.json"),
    ("frontend/package-lock.json", ("frontend",), "lockfile"),
    ("frontend/vitest.config.js", ("frontend",), "vitest config"),
    ("frontend/vite.config.js", ("frontend",), "vite build config"),
    ("frontend/vite.admin.config.js", ("frontend",), "vite admin build config"),
    ("frontend/tools/i18n-languages.js", ("frontend",), "the languages manifest plugin every build and test uses"),
    ("frontend/tsconfig.json", ("frontend",), "tsconfig"),
    ("frontend/eslint.config.js", ("frontend",), "eslint config"),
    ("frontend/test-setup.js", ("frontend",), "vitest setup file"),
    ("frontend/test-clock.js", ("frontend",), "the suite's test clock"),
    ("frontend/src/widgets/contract.js", ("frontend",), "the shared widget contract"),
    # Android: the Gradle build shared by both modules
    ("tv-app/build.gradle.kts", ("tv", "tablet"), "Gradle build config"),
    ("tv-app/settings.gradle.kts", ("tv", "tablet"), "Gradle settings"),
    ("tv-app/gradle.properties", ("tv", "tablet"), "Gradle properties"),
    ("tv-app/gradle/*", ("tv", "tablet"), "Gradle wrapper/catalog"),
    ("tv-app/build-env/*", ("tv", "tablet"), "Android toolchain image"),
    # Library modules: the tablet builds them in (tablet/build.gradle.kts).
    ("tv-app/esphomeproto/*", ("tablet",), "the ESPHome protocol module the tablet uses"),
    ("tv-app/microfeatures/*", ("tablet",), "the wake-word features module the tablet uses"),
]

# --fast only: shared backend modules whose change runs the tests that import or
# name them, instead of the whole suite (their importers' tests run on the merged
# batch: the deploy gate escalates as above). Measured on the branch runs of
# 2026-12-08/09: models/panel.py, api/routers.py, core/context.py or auth/ sent
# 20 of 20 distinct "full" branch diffs to the whole suite (500-1180 s each);
# this scan runs 6-41% of the test functions for them (docs/CI.md, "Fast").
FAST_SCAN = (
    "backend/homeframe/models/*", "backend/homeframe/auth/*", "backend/homeframe/permissions/*",
    "backend/homeframe/storage/*", "backend/homeframe/core/context.py", "backend/homeframe/api/routers.py",
    "backend/homeframe/core/security_headers.py", "backend/homeframe/core/safepath.py",
)

# --fast only: what else runs pytest-public (the tree as published) and
# pytest-bookworm (the root helper on a Bookworm Pi's Python and OpenSSL).
PUBLIC_FILES = ("scripts/set-owner.sh", "scripts/make-public-history.sh")
BOOKWORM_FILES = ("agent/systemd/*", "agent/tests/test_root_helper.py", "agent/install.sh")

PY_AREAS = {
    "backend": {"src": "backend", "pkg": "homeframe", "tests": "backend/tests"},
    "agent": {"src": "agent", "pkg": "hadash_agent", "tests": "agent/tests"},
}
PKG_AREA = {cfg["pkg"]: area for area, cfg in PY_AREAS.items()}
REF_RE = re.compile(r"\b(?:" + "|".join(PKG_AREA) + r")(?:\.[A-Za-z_][A-Za-z0-9_]*)*")

FE_SRC_DIRS = ("frontend/src/", "frontend/admin/", "frontend/runtime/", "frontend/tools/", "frontend/demo/")
FE_LINT_DIRS = ("frontend/src/", "frontend/runtime/", "frontend/e2e/", "frontend/demo/")
FE_CODE_EXT = (".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx")
GENERIC_STEMS = {"index", "__init__", "main", "utils", "types", "config", "readme", "app",
                 "style", "styles", "test", "conftest", "setup", "constants"}

# Changed paths that no suite covers, said once so nobody assumes otherwise.
# Repo tools with their own stdlib unit tests (tools/<name>/tests), run on the host.
TOOL_SUITES = ("tvcrawl", "uiqa", "licences", "demo", "gallery", "ci")
#: The community gallery's entries (gallery/<id>/): checked by this backend test.
GALLERY_TEST = "backend/tests/unit/test_gallery.py"

# What the apps' demo house is built from (tv-app/scripts/demo-assets.sh): a change
# rebuilds the module that bundles it, besides whatever else the path is.
APP_DEMO: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("frontend/demo/fixtures/capture.json", ("tv", "tablet")),
    ("tools/demo/app_house.py", ("tv",)),
    ("backend/homeframe/pictures/samples/*", ("tv", "tablet")),
    ("tv-app/scripts/demo-assets.sh", ("tv", "tablet")),
    ("frontend/demo/shim/*", ("tablet",)),
    ("frontend/demo/app/*", ("tablet",)),
    ("frontend/demo/app.js", ("tablet",)),
    ("frontend/vite.demo.config.js", ("tablet",)),
    # Not the board's own sources (frontend/src, runtime): the demo-site step builds and
    # boots that same board on every change to them; the tablet only bundles it.
)

# What the docs site is built from (mkdocs.yml): a change rebuilds it, strict.
DOCS_SITE = ("mkdocs.yml", "docs/*", "tools/mkdocs/*", "CONTRIBUTING.md", "SECURITY.md",
             "CODE_OF_CONDUCT.md", "gallery/*", "tools/gallery/*")

# The device images' build files, and the workflows that build them (image/tests
# reads .github/workflows): a change runs `pytest image/tests`.
IMAGE_FILES = ("image/*", ".github/workflows/*")


# What shapes the server's answers to the demo house (docs/CI.md, "Demo drift"): a
# change captures the demo afresh and compares it with the committed capture.
DEMO_DRIFT = (
    "backend/homeframe/api/*", "backend/homeframe/models/*", "backend/homeframe/*/model.py",
    "backend/homeframe/*/models.py", "backend/homeframe/*/admin.py", "backend/homeframe/panels/*",
    "backend/homeframe/alerts/*", "backend/requirements.lock", "backend/tests/doubles/mock_ha.py",
    "demo/*", "tools/demo/capture.py", "tools/demo/drift.py", "scripts/demo-capture.sh",
    "frontend/demo/fixtures/*",
)


# What goes into the screens' runtime bundle (vite.config.js) or the admin's
# (vite.admin.config.js, frontend/admin): a change runs the
# deploy's bundle budget check (frontend/scripts/check-bundle-budget.mjs), which
# failed a deploy when it ran only in the Docker build (issue 76).
BUNDLE_FILES = (
    "frontend/vite.config.js", "frontend/vite.admin.config.js", "frontend/package.json", "frontend/package-lock.json",
    "frontend/scripts/check-bundle-budget.mjs", "frontend/scripts/legacy-css.mjs",
    "frontend/tools/i18n-languages.js",
)


# What the translation coverage is counted from (frontend/tools/i18n-languages.js
# --check): the catalogs, the apps' strings, the e-ink words, the list of languages.
I18N_FILES = (
    "frontend/tools/i18n-languages.js", "backend/homeframe/eink/words.py", "backend/homeframe/core/languages.py",
    "docs/TRANSLATING.md",
)


# What the small ESP32 touchscreens' ESPHome configs are written from
# (backend/homeframe/esp, #58): a change has ESPHome's own checker read every
# sample config again (scripts/esphome-check.sh, docs/ESP32-SCREENS.md).
def is_esphome_trigger(path: str) -> bool:
    if path == "scripts/esphome-check.sh":
        return True
    return path.startswith("backend/homeframe/esp/") and path.endswith(".py")


def is_i18n_trigger(path: str) -> bool:
    if path in I18N_FILES:
        return True
    if path.startswith("frontend/src/i18n/") and path.endswith(".json"):
        return True
    return path.startswith("tv-app/") and "/src/main/res/values" in path and path.endswith("strings.xml")


# install.sh for real on Debian 13 (agent/tests/container): the installer and
# what it installs. (The rule was a grep in ci.sh; here, so the per-step credit
# of scripts/ci_reuse.py reads the same rule as the plan.)
DEB13_DIRS = ("agent/install.sh", "agent/lib/", "agent/systemd/", "agent/kiosk/", "agent/tests/container/")


def is_deb13_trigger(path: str) -> bool:
    return path.startswith(DEB13_DIRS)


#: The CI machinery (scripts/ci_reuse.py MACHINERY) and what its tests also cover.
CI_SUITE_FILES = ("scripts/ci.sh", "scripts/ci_select.py", "scripts/ci_reuse.py", "scripts/ci_flaky.py",
                  "scripts/ci_report.py", "scripts/ci-nightly.sh", "scripts/set-owner.sh", "scripts/changelog.py",
                  "scripts/ci-runner-prune.sh", "scripts/pilab-nightly.sh")


def is_bundle_trigger(path: str) -> bool:
    if path in BUNDLE_FILES:
        return True
    if not path.startswith(("frontend/src/", "frontend/runtime/", "frontend/admin/")) or path.endswith(".md"):
        return False
    if ".test." in path or "/__snapshots__/" in path:
        return False
    return True


# GitHub's workflows: a change runs actionlint over all of them, as ci.yml's
# `workflows` job does (a lint failure reached GitHub on 2026-12-02).
WORKFLOW_FILES = (".github/workflows/*.yml", ".github/workflows/*.yaml")


def is_workflow_trigger(path: str) -> bool:
    return any(match(path, p) for p in WORKFLOW_FILES)


# The shell scripts GitHub's `shell` job checks (ci.yml): these directories'
# own *.sh files, not the ones further down (a shell glob's `*` stops at `/`;
# match()'s does not). scripts/ci.sh's shellcheck step runs the same globs.
SHELL_DIRS = ("agent", "deploy", "tv-app/scripts", "scripts")


def is_shell_trigger(path: str) -> bool:
    folder, _, name = path.rpartition("/")
    return folder in SHELL_DIRS and name.endswith(".sh")


# The Home Assistant add-on's config, as ci.yml's `addon-lint` job checks it; and
# ci.yml itself, which pins the linter (a bump is tried here before GitHub).
ADDON_LINT_FILES = ("addon/config.json", "addon/config.yaml", "addon/config.yml",
                    "addon/build.json", "addon/build.yaml", "addon/build.yml",
                    ".github/workflows/ci.yml")


def is_addon_lint_trigger(path: str) -> bool:
    return path in ADDON_LINT_FILES


# Home Assistant's own validator for the integration (ci.yml's `hassfest` job).
def is_hassfest_trigger(path: str) -> bool:
    return path.startswith("custom_components/")


def is_demo_drift_trigger(path: str) -> bool:
    return any(match(path, p) for p in DEMO_DRIFT) and not path.endswith(".md")


def is_image_trigger(path: str) -> bool:
    return any(match(path, p) for p in IMAGE_FILES) and not path.endswith(".md")


UNTESTED = [
    ("*.md", "documentation"),
    ("docs/*", "documentation: only the docs site build reads it"),
    ("mkdocs.yml", "docs site config: the docs-site step builds it"),
    ("tools/mkdocs/*", "docs site hooks: the docs-site step builds with them"),
    ("deploy/*", "image/deploy config: exercised by the build, not by ci.sh"),
    ("docker-compose.yml", "compose file"),
    ("addon/*", "HA add-on packaging (its config: the addon-lint step)"),
    ("examples/*", "examples"),
    ("scripts/*", "repo scripts: no tests of their own (a top-level .sh: the shellcheck step)"),
    ("tv-app/scripts/*", "build scripts: no tests of their own (a top-level .sh: the shellcheck step)"),
    ("frontend/e2e/*", "Playwright specs (not run by ci.sh; lint only)"),
    ("ios-app/*", "the iPhone and iPad app: built and tested with Xcode on a Mac (ios-app/README.md), not by ci.sh"),
    ("tv-apk/*", "build output"),
    ("tablet-apk/*", "build output"),
    (".github/*", "hosted CI config"),
]


def match(path: str, pattern: str) -> bool:
    return fnmatch.fnmatchcase(path, pattern)


# --- the python import index -------------------------------------------------


def module_of(path: str) -> tuple[str, str] | None:
    """`backend/homeframe/tv/store.py` -> ("backend", "homeframe.tv.store")."""
    for area, cfg in PY_AREAS.items():
        prefix = f"{cfg['src']}/{cfg['pkg']}/"
        if path.startswith(prefix):
            rel = path[len(cfg["src"]) + 1:]
            if rel.endswith(".py"):
                parts = rel[:-3].split("/")
                if parts[-1] == "__init__":
                    parts = parts[:-1]
            else:  # a data file: the package directory it sits in
                parts = rel.split("/")[:-1]
            return area, ".".join(parts)
    return None


def _parse(path: Path) -> tuple[ast.AST | None, str]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None, ""
    try:
        return ast.parse(text), text
    except SyntaxError:
        return None, text


def imports_of(tree: ast.AST | None, this_module: str = "", is_pkg: bool = False) -> set[str]:
    """Dotted names a file imports, `from a import b` giving both a and a.b."""
    out: set[str] = set()
    if tree is None:
        return out
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                pkg = this_module.split(".") if is_pkg else this_module.split(".")[:-1]
                pkg = pkg[: len(pkg) - (node.level - 1)] if node.level > 1 else pkg
                base = ".".join([*pkg, base] if base else pkg)
            if base:
                out.add(base)
                out.update(f"{base}.{a.name}" for a in node.names if a.name != "*")
    return out


ROUTE_METHODS = frozenset({"get", "post", "put", "patch", "delete", "head", "options",
                           "websocket", "api_route", "route", "websocket_route"})
#: What may not follow a route's path in a test for it to be that route:
#: `/api/brief` is not `/api/briefs` or `/api/brief-settings`.
_SEGMENT_CHARS = "[A-Za-z0-9_-]"


def _literal(node: ast.AST | None, constants: dict[str, str]) -> tuple[str, bool]:
    """A path as far as the source spells it out, and whether that is all of it.
    `"/a"`, `f"/a/v{N}/b"` (up to the first `{}`), a module-level NAME = "/a",
    and `+` of those."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value, True
    if isinstance(node, ast.Name) and node.id in constants:
        return constants[node.id], True
    if isinstance(node, ast.JoinedStr):
        out = ""
        for part in node.values:
            if isinstance(part, ast.Constant) and isinstance(part.value, str):
                out += part.value
            else:
                return out, False
        return out, True
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, whole = _literal(node.left, constants)
        if not whole:
            return left, False
        right, whole = _literal(node.right, constants)
        return left + right, whole
    return "", False


def route_stems(tree: ast.AST | None) -> tuple[list[str], list[str]]:
    """The paths a module's routes answer at, each up to its first parameter,
    and the routes whose path cannot be read or says too little to look for.

    `router = APIRouter(prefix="/api/rooms")` and `@router.put("/{room_id}")`
    give `/api/rooms`; a prefix of `f"/api/house/v{VERSION}"` gives `/api/house`. A prefix added where the router is included is not
    seen, and need not be: a test's `/api/tv/mode/x` contains `/mode/x`.
    """
    if tree is None:
        return [], []
    constants: dict[str, str] = {}
    routers: dict[str, tuple[str, bool]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assign, ast.AnnAssign)) or node.value is None:
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        names = [t.id for t in targets if isinstance(t, ast.Name)]
        value = node.value
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            constants.update(dict.fromkeys(names, value.value))
        elif isinstance(value, ast.Call):
            func = value.func
            called = func.id if isinstance(func, ast.Name) else getattr(func, "attr", "")
            if called == "APIRouter":
                prefix = next((kw.value for kw in value.keywords if kw.arg == "prefix"), None)
                routers.update(dict.fromkeys(names, (prefix, True)))
    stems: set[str] = set()
    unread: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for deco in node.decorator_list:
            if not (isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute)
                    and deco.func.attr in ROUTE_METHODS and isinstance(deco.func.value, ast.Name)
                    and deco.func.value.id in routers):
                continue
            prefix_node = routers[deco.func.value.id][0]
            prefix, whole = _literal(prefix_node, constants) if prefix_node is not None else ("", True)
            arg = deco.args[0] if deco.args else next(
                (kw.value for kw in deco.keywords if kw.arg == "path"), None)
            path, read = _literal(arg, constants) if whole else ("", True)
            full = prefix + path
            stem = full.split("{")[0]
            # Cut in the middle of a segment (`/v{VERSION}`, `/day-{n}`): the
            # segment is not known, so the route is the path above it.
            if not stem.endswith("/") and ("{" in full or not whole or (not read and path)):
                stem = stem.rsplit("/", 1)[0]
            stem = stem.rstrip("/")
            segments = [seg for seg in stem.split("/") if seg]
            # Nothing spelled out, or only `/api`: every test would "name" it.
            if (not read and not path and not prefix) or not segments or segments == ["api"]:
                unread.append(f"{node.name} ({full or 'a path from elsewhere'})")
            else:
                stems.add(stem)
    return sorted(stems), unread


class Index:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.test_refs: dict[str, set[str]] = {}  # test file -> referenced dotted names
        self.test_text: dict[str, str] = {}
        self.test_area: dict[str, str] = {}
        self.importers: dict[str, set[str]] = defaultdict(set)  # module -> modules importing it
        self.mod_text: dict[str, str] = {}
        for area, cfg in PY_AREAS.items():
            tdir = root / cfg["tests"]
            for f in sorted(tdir.rglob("test_*.py")) if tdir.is_dir() else []:
                rel = f.relative_to(root).as_posix()
                tree, text = _parse(f)
                refs = {r for r in imports_of(tree) if r.split(".")[0] in PKG_AREA}
                refs.update(REF_RE.findall(text))
                self.test_refs[rel] = refs
                self.test_text[rel] = text
                self.test_area[rel] = area
            pdir = root / cfg["src"] / cfg["pkg"]
            for f in sorted(pdir.rglob("*.py")) if pdir.is_dir() else []:
                rel = f.relative_to(root).as_posix()
                found = module_of(rel)
                if not found:
                    continue
                mod = found[1]
                tree, text = _parse(f)
                self.mod_text[mod] = text
                for imp in imports_of(tree, mod, f.name == "__init__.py"):
                    if imp.split(".")[0] in PKG_AREA and imp != mod:
                        self.importers[imp].add(mod)

    def tests_referencing(self, mod: str) -> list[str]:
        dotted = mod + "."
        return sorted(t for t, refs in self.test_refs.items()
                      if any(r == mod or r.startswith(dotted) for r in refs))

    def tests_mentioning(self, needle: str) -> list[str]:
        return sorted(t for t, text in self.test_text.items() if needle in text)

    def tests_calling(self, stem: str) -> list[str]:
        """Test files that name a route's path: `/api/rooms`, `/api/rooms/hall`,
        `f"/api/rooms/{room}"`, but not `/api/rooms-of-mine`."""
        found = re.compile(re.escape(stem) + f"(?!{_SEGMENT_CHARS})")
        return sorted(t for t, text in self.test_text.items() if found.search(text))

    def routes_of(self, mod: str) -> tuple[list[str], list[str]]:
        text = self.mod_text.get(mod, "")
        if "APIRouter" not in text:
            return [], []
        try:
            return route_stems(ast.parse(text))
        except SyntaxError:
            return [], []

    def modules_mentioning(self, needle: str) -> list[str]:
        return sorted(m for m, text in self.mod_text.items() if needle in text)

    def importers_of(self, mod: str) -> set[str]:
        out: set[str] = set()
        for imp, users in self.importers.items():
            if imp == mod or imp.startswith(mod + "."):
                out |= users
        return out - {mod}


# --- the plan -----------------------------------------------------------------


class Plan:
    def __init__(self) -> None:
        self.full: dict[str, list[str]] = defaultdict(list)  # area -> reasons
        self.py_tests: dict[str, dict[str, list[str]]] = {a: {} for a in PY_AREAS}
        self.ruff: list[str] = []
        self.fe_related: list[str] = []
        self.fe_lint: list[str] = []
        self.fe_tsc: list[str] = []
        self.fe_why: list[str] = []
        self.android: dict[str, list[str]] = {"tv": [], "tablet": []}
        self.android_demo: dict[str, list[str]] = {"tv": [], "tablet": []}
        self.ha: list[str] = []
        self.docs: list[str] = []
        self.image: list[str] = []
        self.workflows: list[str] = []
        self.shell: list[str] = []
        self.addon: list[str] = []
        self.hassfest: list[str] = []
        self.tools: set[str] = set()
        self.uiqa: list[str] = []
        self.outage: list[str] = []
        self.tiles_sandbox: list[str] = []
        self.oidc_providers: list[str] = []
        self.realtime_browser: list[str] = []
        self.android_notices: list[str] = []
        self.demo_drift: list[str] = []
        self.bundle: list[str] = []
        self.i18n: list[str] = []
        self.esphome: list[str] = []
        self.deb13: list[str] = []
        self.untested: list[str] = []
        self.notes: list[str] = []
        self.fast = False
        self.root: Path | None = None
        self.fast_left: list[str] = []      # --fast: what waits for the deploy gate, and why
        self.fast_scan: list[str] = []      # --fast: shared modules run by the import scan
        self.public: list[str] = []         # changed files scripts/set-owner.sh fills
        self.bookworm: list[str] = []       # changed files of the root helper

    def add_test(self, test: str, area: str, why: str) -> None:
        self.py_tests[area].setdefault(test, []).append(why)


# The UI crawl gate's own files, and what a board draws or does.
UIQA_FILES = ("frontend/vite.crawl.config.mjs", "scripts/uiqa-crawl.sh", "scripts/uiqa-harness.sh")


def is_uiqa_trigger(path: str) -> bool:
    if path.startswith(("tools/uiqa/crawl/", "frontend/crawl/")) or path in UIQA_FILES:
        return True
    if not path.startswith(("frontend/src/", "frontend/runtime/")) or path.endswith(".md"):
        return False
    if path.endswith((".test.js", ".test.mjs")) or "/__snapshots__/" in path:
        return False
    return path.endswith((".js", ".mjs", ".css", ".html"))


# What decides how a screen behaves with its server or Home Assistant away
# (#134): the outage checks (scripts/uiqa-outage.sh) run when one changes.
OUTAGE_FILES = ("scripts/uiqa-outage.sh", "tools/uiqa/crawl/outage.py", "demo/run.py",
                "frontend/src/core/connection.js", "frontend/src/core/alarms.js",
                "frontend/src/core/health.js", "frontend/runtime/main.js",
                "backend/homeframe/alarms/service.py", "backend/homeframe/pages/sw.js")


def is_outage_trigger(path: str) -> bool:
    if path in OUTAGE_FILES:
        return True
    return (path.startswith(("frontend/src/runtime/boot-", "frontend/src/runtime/alarm-ring"))
            and path.endswith(".js") and not path.endswith(".test.js"))


# What the custom tiles' sandbox is made of (#42, docs/CUSTOM-TILES.md): the
# frame document, its policy, the relay and the SDK (backend/homeframe/tiles),
# the board's bridge and card, the browser test itself, and the browser it
# runs in (the lockfile pins @playwright/test, and with it Chromium). The
# sandbox spec (scripts/tiles-sandbox.sh) runs when one changes.
TILES_SANDBOX_FILES = ("scripts/tiles-sandbox.sh", "frontend/e2e/custom-tiles-sandbox.spec.mjs",
                       "frontend/src/core/custom-tiles.js", "frontend/src/pages/window-custom.js",
                       "frontend/playwright.tiles.config.mjs", "frontend/package-lock.json")


# What signing in and out with an identity provider is made of (#140, #239;
# docs/OIDC-SIGN-IN.md): the OpenID Connect code, its endpoints, the sessions
# that remember the provider, and the real-provider check itself. The check
# (scripts/oidc-providers.sh: Keycloak and Authentik in containers) runs when
# one changes.
OIDC_PROVIDERS_FILES = ("scripts/oidc-providers.sh", "tools/ci/oidc_e2e.py", "tools/ci/oidc_browser.py",
                        "backend/homeframe/api/oidc.py", "backend/homeframe/auth/oidc.py",
                        "backend/homeframe/auth/oidc_logout.py", "backend/homeframe/auth/sessions.py")


def is_oidc_providers_trigger(path: str) -> bool:
    return path in OIDC_PROVIDERS_FILES


# Realtime voice on a wall screen (#241, docs/REALTIME-VOICE.md): the server's
# realtime code, the page's session and microphone, the agent's hand-over
# script, and the check itself. The check (scripts/realtime-voice-browser.sh:
# the demo image and headless Chromium with a WAV for a microphone, against
# the pretend provider) runs when one changes.
REALTIME_BROWSER_FILES = ("scripts/realtime-voice-browser.sh", "tools/ci/realtime_browser.py",
                          "tools/ci/ha_voice_browser.py",
                          "backend/homeframe/api/voice_realtime.py",
                          "backend/homeframe/api/voice_screen.py",
                          "frontend/src/runtime/realtime-voice.js",
                          "frontend/src/runtime/ha-voice-turns.js",
                          "frontend/src/runtime/barge-in.js",
                          "frontend/src/runtime/intercom-audio.js",
                          "agent/hadash_agent/voice.py")


def is_realtime_browser_trigger(path: str) -> bool:
    return path in REALTIME_BROWSER_FILES or path.startswith("backend/homeframe/voice/realtime/")


def is_tiles_sandbox_trigger(path: str) -> bool:
    if path in TILES_SANDBOX_FILES:
        return True
    return path.startswith("backend/homeframe/tiles/") and not path.endswith(".pyc")


CSS_READERS = re.compile(r"readRuntimeCss|readFileSync\([^)]*\.css|\.css['\"`]\s*\)")


@functools.lru_cache(maxsize=4)
def css_reading_tests(root: Path) -> tuple[str, ...]:
    """Frontend test files that read a stylesheet from disk (not by import)."""
    out = []
    for base in ("frontend/src", "frontend/runtime", "frontend/tools"):
        for f in sorted((root / base).rglob("*.test.*js")):
            if "node_modules" in f.parts:
                continue
            try:
                if CSS_READERS.search(f.read_text(encoding="utf-8", errors="ignore")):
                    out.append(str(f.relative_to(root)))
            except OSError:
                continue
    return tuple(out)


FE_TEST_DIRS = ("frontend/src", "frontend/runtime", "frontend/admin", "frontend/tools", "frontend/demo")

# The pages the server sends itself (homeframe/pages: sign in, pair, the basic
# face). Some have frontend tests that read them off disk: the script run in
# jsdom (src/core/login-page.test.js, basic-face-page.test.js) and the
# old-WebKit guard (tools/old-webkit.test.js, issue 77). No import leads from
# the page to its test, so a changed page names them.
SERVED_PAGES = "backend/homeframe/pages/"


@functools.lru_cache(maxsize=64)
def page_reading_tests(root: Path, name: str) -> tuple[str, ...]:
    """Frontend test files that name the served page `name` (`basic.js`)."""
    out = []
    needle = re.compile(r"(?<![\w.-])" + re.escape(name) + r"(?![\w-])")
    for base in FE_TEST_DIRS:
        d = root / base
        for f in sorted(d.rglob("*")) if d.is_dir() else []:
            if "node_modules" in f.parts or not f.is_file() or not FE_TEST_NAME.search(f.name):
                continue
            try:
                if needle.search(f.read_text(encoding="utf-8", errors="ignore")):
                    out.append(f.relative_to(root).as_posix())
            except OSError:
                continue
    return tuple(out)
DISK_READERS = re.compile(r"""from\s+['"](?:node:)?fs(?:/promises)?['"]|require\(['"](?:node:)?fs|import\.meta\.glob"""
                          r"""|readRuntimeCss|readFileSync|readdirSync""")
FS_USERS = re.compile(r"""from\s+['"](?:node:)?fs(?:/promises)?['"]|require\(['"](?:node:)?fs""")
FE_TEST_NAME = re.compile(r"\.test\.(?:m?js|tsx?)$")


@functools.lru_cache(maxsize=4)
def disk_reading_tests(root: Path) -> tuple[str, ...]:
    """Frontend test files that read the tree off disk: they use `fs` or
    `import.meta.glob` themselves, or import a helper that does (tools/*.js).
    `vitest related` follows imports only, so --fast always runs these."""
    helpers: set[str] = set()
    tests: list[tuple[str, str]] = []
    for base in FE_TEST_DIRS:
        d = root / base
        for f in sorted(d.rglob("*")) if d.is_dir() else []:
            if "node_modules" in f.parts or f.suffix not in (".js", ".mjs", ".ts", ".tsx") or not f.is_file():
                continue
            try:
                text = f.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            if FE_TEST_NAME.search(f.name):
                tests.append((f.relative_to(root).as_posix(), text))
            elif FS_USERS.search(text):
                helpers.add(f.stem)
    out = []
    for rel, text in tests:
        if DISK_READERS.search(text) or any(
                re.search(r"""['"][^'"]*/""" + re.escape(h) + r"""(?:\.m?js|\.tsx?)?['"]""", text) for h in helpers):
            out.append(rel)
    return tuple(out)


def set_owner_files(root: Path) -> tuple[str, ...]:
    """The files scripts/set-owner.sh fills at publish time (its FILES list)."""
    try:
        text = (root / "scripts/set-owner.sh").read_text(encoding="utf-8")
    except OSError:
        return ()
    m = re.search(r"^FILES=\(\n(.*?)^\)", text, re.M | re.S)
    return tuple(line.strip() for line in m.group(1).splitlines() if line.strip()) if m else ()


# What can change the third-party licenses: the notices tooling, the dependency
# lockfiles and Gradle builds, and any font, sound, image or model file.
LICENCE_FILES = ("scripts/third-party-notices.py", "frontend/package-lock.json",
                 "backend/requirements.lock", "LICENSE", "THIRD_PARTY_NOTICES.md",
                 # the apps' own notices (third-party-notices.py apps)
                 "tv-app/app/src/main/assets/licences.json", "tv-app/tablet/src/main/assets/licences.json")
LICENCE_ASSETS = (".ttf", ".otf", ".woff", ".woff2", ".ogg", ".wav", ".flac", ".mp3",
                  ".tflite", ".onnx", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".ico")


# What can change the Android apps' libraries or the files written from them
# (licensing/android-deps.json, the apps' licences.json): the Gradle builds and
# wrapper, the committed list and assets, and the tool that writes them. ci.sh's
# android-notices step resolves the release classpaths with the android lanes'
# Gradle home and compares, as GitHub's licenses job does with its artifact.
ANDROID_NOTICES_FILES = ("scripts/third-party-notices.py", "licensing/android-deps.json",
                         "tv-app/app/src/main/assets/licences.json",
                         "tv-app/tablet/src/main/assets/licences.json")


def is_android_notices_trigger(path: str) -> bool:
    return (path in ANDROID_NOTICES_FILES or path.startswith("tv-app/gradle/")
            or (path.startswith("tv-app/") and path.endswith(".gradle.kts")))


def is_licence_trigger(path: str) -> bool:
    # Frontend source too: a new bare import can make a build tool a shipped
    # package, which moves it in THIRD_PARTY_NOTICES.md (the notices step).
    fe_shipped = (path.startswith(("frontend/src/", "frontend/admin/", "frontend/runtime/"))
                  and path.endswith(FE_CODE_EXT) and ".test." not in path)
    return (path in LICENCE_FILES or path.startswith("licensing/") or fe_shipped
            or path.endswith(".gradle.kts") or is_android_notices_trigger(path) or path.lower().endswith(LICENCE_ASSETS))


def build(changed: list[str], root: Path, full: bool, fast: bool = False) -> Plan:
    plan = Plan()
    plan.fast = fast and not full
    plan.root = root
    fast = plan.fast
    owner_files = set(set_owner_files(root)) if fast else set()
    if full:
        for area in ("backend", "agent", "frontend", "tv", "tablet", "ha", "uiqa", "docs", "image",
                     "demo_drift", "workflows", "bundle", "outage", "tiles_sandbox", "oidc_providers", "realtime_browser", "android_notices", "i18n", "deb13", "esphome",
                     "shell", "addon", "hassfest"):
            plan.full[area].append("--full")
        plan.tools = set(TOOL_SUITES)
        plan.ruff = []  # full ruff runs over the whole python tree (see ci.sh)
        return plan

    index: Index | None = None

    def idx() -> Index:
        nonlocal index
        if index is None:
            index = Index(root)
        return index

    for path in changed:
        exists = (root / path).exists()
        if any(match(path, p) for p in DOCS_SITE):
            plan.docs.append(path)
        if is_licence_trigger(path):
            plan.tools.add("licences")   # third-party licenses: inventory and policy (docs/LICENSING.md)
        if path in CI_SUITE_FILES:
            plan.tools.add("ci")         # its lanes, locks and plan; set-owner's list check (tools/ci/tests)
        if is_bundle_trigger(path):
            plan.bundle.append(path)
        if is_i18n_trigger(path):
            plan.i18n.append(path)
        if is_esphome_trigger(path):
            plan.esphome.append(path)
        if is_deb13_trigger(path):
            plan.deb13.append(path)
        if path.startswith("docs/help/") and path.endswith(".md"):
            # The help articles the feature registry links to: their rules (no
            # addresses or emails, every article a badge names exists) live in
            # a backend test, so a help-only change still runs it.
            plan.add_test("backend/tests/unit/test_feature_registry.py", "backend", "help articles (docs/help)")
        for pattern, modules in APP_DEMO:
            if match(path, pattern):
                for module in modules:
                    plan.android_demo[module].append(path)
        if is_uiqa_trigger(path):
            plan.uiqa.append(path)
        if is_outage_trigger(path):
            plan.outage.append(path)
        if is_tiles_sandbox_trigger(path):
            plan.tiles_sandbox.append(path)
        if is_oidc_providers_trigger(path):
            plan.oidc_providers.append(path)
        if is_realtime_browser_trigger(path):
            plan.realtime_browser.append(path)
        if is_android_notices_trigger(path):
            plan.android_notices.append(path)
        if is_demo_drift_trigger(path):
            plan.demo_drift.append(path)
        if is_workflow_trigger(path):
            plan.workflows.append(path)
        if is_shell_trigger(path):
            plan.shell.append(path)
        if is_addon_lint_trigger(path):
            plan.addon.append(path)
        if is_hassfest_trigger(path):
            plan.hassfest.append(path)
        if is_image_trigger(path):
            plan.image.append(path)
            # Backend tests that read the file by name too (test_ha_addon.py: release.yml).
            _mention(plan, idx, path)
            continue
        if path.startswith(("tools/uiqa/crawl/", "frontend/crawl/")) or path in UIQA_FILES:
            if path.startswith("tools/uiqa/crawl/"):
                plan.tools.add("uiqa")      # the kit's own unit tests (tests/test_crawl_gate.py) too
            continue
        if fast and (path in owner_files or path in PUBLIC_FILES):
            plan.public.append(path)
        if fast and any(match(path, p) for p in BOOKWORM_FILES):
            plan.bookworm.append(path)
        escalated = False
        shared_why = ""
        for pattern, areas, why in ESCALATE:
            if match(path, pattern):
                # --fast: a shared module's own tests, by the import scan (FAST_SCAN).
                if fast and exists and path.endswith(".py") and pattern in FAST_SCAN:
                    shared_why = why
                    continue
                for area in areas:
                    plan.full[area].append(f"{path} ({why})")
                escalated = True
        if escalated:
            if path.endswith(".py") and exists:
                plan.ruff.append(path)
            continue

        # ---- python: backend + agent
        py_area = next((a for a, c in PY_AREAS.items() if path.startswith(c["src"] + "/")), None)
        if py_area:
            cfg = PY_AREAS[py_area]
            if path.endswith(".py") and exists:
                plan.ruff.append(path)
            if path.startswith(cfg["tests"] + "/"):
                name = path.rsplit("/", 1)[-1]
                if name.startswith("test_") and name.endswith(".py"):
                    if exists:
                        plan.add_test(path, py_area, "changed test file")
                    else:
                        plan.notes.append(f"{path}: deleted test file")
                elif path.endswith(".py"):
                    plan.full[py_area].append(f"{path} (shared test helper)")
                else:  # data under tests/ (golden images, fixtures)
                    sub = path[len(cfg["tests"]) + 1:].split("/")[0]
                    hits = idx().tests_mentioning(sub) or idx().tests_mentioning(Path(path).name)
                    if hits:
                        for t in hits:
                            plan.add_test(t, idx().test_area[t], f"mentions {sub}")
                    else:
                        plan.full[py_area].append(f"{path} (test data nobody names)")
                continue
            found = module_of(path)
            if found and not path.endswith(".py"):
                # A file the package ships (pages/*, fonts): the modules that
                # open it by name, then their tests; else the package's tests.
                name = Path(path).name
                folder = Path(path).parent.name
                users = (idx().modules_mentioning(name)
                         or idx().modules_mentioning(f'"{folder}"')
                         or idx().modules_mentioning(f"'{folder}'") or [found[1]])
                hits = {t: m for m in users for t in idx().tests_referencing(m)}
                for t, m in sorted(hits.items()):
                    plan.add_test(t, idx().test_area[t], f"imports {m}, which reads {name}")
                if path.startswith(SERVED_PAGES) and exists:
                    readers = page_reading_tests(root, name)
                    plan.fe_related.extend(readers)
                    if readers:
                        plan.fe_why.append(f"{path}: the {len(readers)} frontend test file(s) that read "
                                           "the page off disk (its script in jsdom, the old-WebKit guard)")
                before = sum(len(v) for v in plan.py_tests.values())
                _mention(plan, idx, path)
                if not hits and sum(len(v) for v in plan.py_tests.values()) == before:
                    plan.full[py_area].append(f"{path} (package data no test or module names)")
                continue
            if found:
                _, mod = found
                direct = idx().tests_referencing(mod)
                for t in direct:
                    plan.add_test(t, idx().test_area[t], f"imports {mod}")
                # Its routes, which tests reach through the HTTP app, not an import:
                # a change to api/dashboards.py's reload senders ran none of the
                # tests that publish a board over HTTP (0.6.1; issue 205).
                stems, unread = idx().routes_of(mod)
                for stem in stems:
                    for t in idx().tests_calling(stem):
                        plan.add_test(t, idx().test_area[t], f"calls {stem} (a route of {mod})")
                if unread:
                    plan.notes.append(
                        f"{path}: {len(unread)} route(s) whose path the plan cannot read, so only "
                        f"the tests that import it are chosen for them: {', '.join(unread[:4])}"
                        + (f" (+{len(unread) - 4} more)" if len(unread) > 4 else ""))
                if shared_why:
                    # Never up the import graph for a shared module: its importers are
                    # most of the backend, which is the whole suite: the deploy gate's.
                    plan.fast_scan.append(
                        f"{path} ({shared_why}): the {len(direct)} test file(s) that import or name it" if direct else
                        f"{path} ({shared_why}): NO test imports or names it; only the tests the other changed files choose")
                    continue
                if not direct:
                    frontier, seen, level = {mod}, {mod}, 0
                    while frontier and level < 2:
                        level += 1
                        nxt: set[str] = set()
                        for m in frontier:
                            nxt |= idx().importers_of(m)
                        nxt -= seen
                        seen |= nxt
                        hits = {t: m for m in sorted(nxt) for t in idx().tests_referencing(m)}
                        if hits:
                            for t, m in sorted(hits.items()):
                                plan.add_test(t, idx().test_area[t],
                                              f"imports {m}, which imports {mod}"
                                              + (" (2 levels)" if level == 2 else ""))
                            break
                        frontier = nxt
                    else:
                        plan.notes.append(f"{path}: no test imports {mod} or its importers")
                continue
            if path.startswith(cfg["src"] + "/") and not path.endswith(".md"):
                # agent/install.sh, agent/systemd/*, agent/kiosk/*: tests that name it
                hits = idx().tests_mentioning(Path(path).name)
                for t in hits:
                    plan.add_test(t, idx().test_area[t], f"mentions {Path(path).name}")
                if not hits:
                    plan.untested.append(f"{path} (no test names it)")
                continue

        # ---- frontend
        if path.startswith("frontend/"):
            if path.startswith(FE_SRC_DIRS) and not path.endswith(".md"):
                if exists:
                    plan.fe_related.append(path)
                elif fast and FE_TEST_NAME.search(path):
                    plan.notes.append(f"{path}: deleted test file")
                else:
                    plan.fe_why.append(f"{path} deleted: running the full vitest suite")
                    plan.full["frontend"].append(f"{path} (deleted source: importers unknown)")
                # A stylesheet is read by its tests through the file system
                # (tools/runtime-css.mjs, readFileSync), which `vitest related`
                # cannot see from an import graph: name them. A cq font-size the
                # design-rules ledger did not know shipped to production
                # (2026-11-28) because nothing ran the test that reads it.
                if path.endswith(".css"):
                    for test in css_reading_tests(root):
                        plan.fe_related.append(test)
                    plan.fe_why.append(f"{path}: the tests that read the stylesheets from disk too")
            if path.endswith((".ts", ".tsx")):
                plan.fe_tsc.append(path)
            if path.startswith(FE_LINT_DIRS) and path.endswith((".js", ".jsx", ".mjs", ".cjs")) and exists:
                plan.fe_lint.append(path)
            if not path.startswith(FE_SRC_DIRS) and not path.startswith(FE_LINT_DIRS):
                if path.startswith("frontend/scripts/"):
                    plan.untested.append(f"{path} (build script)")
                elif not path.endswith(".md"):
                    plan.untested.append(f"{path} (not under a tested frontend dir)")
                else:
                    plan.untested.append(f"{path} (documentation)")
            elif path.startswith("frontend/e2e/"):
                plan.untested.append(f"{path} (Playwright spec: lint only)")
            # backend tests that read a built/served frontend file by name
            _mention(plan, idx, path)
            continue

        # ---- android
        if path.startswith("tv-app/app/"):
            plan.android["tv"].append(path)
            continue
        if path.startswith("tv-app/tablet/"):
            plan.android["tablet"].append(path)
            continue

        # ---- the community gallery's entries
        if path.startswith("gallery/"):
            plan.add_test(GALLERY_TEST, "backend", "a gallery entry: every entry passes its check")
            plan.tools.add("gallery")
            continue

        # ---- repo tools with unit tests
        parts = path.split("/")
        if len(parts) > 2 and parts[0] == "tools" and parts[1] in TOOL_SUITES and not path.endswith(".md"):
            plan.tools.add(parts[1])
            continue

        # ---- HA integration
        if path.startswith(("custom_components/", "ha_tests/")) or path == "hacs.json":
            plan.ha.append(path)
            continue

        for pattern, why in UNTESTED:
            if match(path, pattern):
                plan.untested.append(f"{path} ({why})")
                break
        else:
            plan.untested.append(f"{path} (no rule: nothing runs for it)")
        _mention(plan, idx, path)

    return plan


def _mention(plan: Plan, idx, path: str) -> None:
    """Python tests that read a non-python file by name (served pages, the
    endpoint contract's examples). Docs are skipped: tests cite them in prose."""
    p = Path(path)
    if path.endswith((".md", ".py")) or not (idx().root / path).exists():
        return
    if p.stem.lower() in GENERIC_STEMS or len(p.stem) < 6:
        needle = "/".join(p.parts[-2:])  # e.g. "pages/login.html"
    else:
        needle = p.name
    for t in idx().tests_mentioning(needle):
        plan.add_test(t, idx().test_area[t], f"mentions {needle}")


# --- output -------------------------------------------------------------------


def render(plan: Plan, changed: list[str]) -> tuple[dict, list[str]]:
    why: list[str] = [f"changed files: {len(changed)}"]
    data: dict = {"changed": changed}
    for area in PY_AREAS:
        if plan.full.get(area):
            data[f"{area}_mode"] = "full"
            data[f"{area}_tests"] = []
            why.append(f"{area}: FULL suite, because " + "; ".join(sorted(set(plan.full[area]))))
        elif plan.py_tests[area]:
            data[f"{area}_mode"] = "targeted"
            data[f"{area}_tests"] = sorted(plan.py_tests[area])
            why.append(f"{area}: {len(plan.py_tests[area])} test file(s)")
            for t, reasons in sorted(plan.py_tests[area].items()):
                r = sorted(set(reasons))
                more = f" (+{len(r) - 3} more)" if len(r) > 3 else ""
                why.append(f"  {t}  <- {'; '.join(r[:3])}{more}")
        else:
            data[f"{area}_mode"] = "none"
            data[f"{area}_tests"] = []
    fast = plan.fast
    if fast:
        # pytest-public: the tree as published, only when a file set-owner fills
        # changed; pytest-bookworm: the root helper, only when it or its test did
        # (or the agent's whole suite runs). Else they wait for the deploy gate.
        data["public"] = "1" if plan.public and data["backend_mode"] != "none" else ""
        data["bookworm"] = "1" if data["agent_mode"] != "none" and (plan.bookworm or plan.full.get("agent")) else ""
    else:
        data["public"] = "1" if data["backend_mode"] != "none" else ""
        data["bookworm"] = "1" if data["agent_mode"] != "none" else ""
    full_py = bool(plan.full.get("backend") or plan.full.get("agent"))
    data["ruff_mode"] = "full" if (full_py and "--full" in plan.full.get("backend", [])) else (
        "targeted" if plan.ruff else "none")
    data["ruff_files"] = sorted(set(plan.ruff))
    if data["ruff_mode"] == "targeted":
        why.append(f"ruff: {len(data['ruff_files'])} changed .py file(s)")

    if plan.full.get("frontend"):
        data.update(fe_mode="full", fe_related=[], fe_tsc="1", fe_lint_mode="full", fe_lint=[])
        why.append("frontend: FULL vitest + tsc + lint, because "
                   + "; ".join(sorted(set(plan.full["frontend"]))))
    else:
        # Any frontend source change runs the whole vitest suite. The invariant
        # tests (component-names, the design-rules ledger, the source scans) read
        # the tree off disk, so `vitest related` cannot find them from an import
        # graph, and a collision two merges built shipped past a targeted run
        # (hd-win__empty, 2026-11-30). On a CI runner the full suite takes under
        # a minute. "targeted" (vitest related) stays in ci.sh for a plan that asks.
        data["fe_mode"] = "full" if plan.fe_related else "none"
        data["fe_related"] = sorted(set(plan.fe_related))
        data["fe_tsc"] = "1" if plan.fe_tsc else ""
        data["fe_lint"] = sorted(set(plan.fe_lint))
        data["fe_lint_mode"] = "targeted" if plan.fe_lint else "none"
        if plan.fe_related and fast:
            # --fast: the tests the changed files reach by import (`vitest related`),
            # and every test that reads the tree off disk, which no import graph
            # finds (the invariant tests: hd-win__empty, 2026-11-30). The whole
            # suite runs on the merged batch.
            readers = list(disk_reading_tests(plan.root or ROOT))
            data["fe_mode"] = "targeted"
            data["fe_related"] = sorted(set(plan.fe_related) | set(readers))
            why.append(f"frontend: vitest related over {len(set(plan.fe_related))} changed file(s), plus the "
                       f"{len(readers)} test file(s) that read the tree off disk")
            plan.fast_left.append("vitest, vitest-clock: the test files no changed file reaches by import")
        elif plan.fe_related:
            why.append(f"frontend: FULL vitest ({len(data['fe_related'])} source file(s) changed; "
                       "the invariant tests read the whole tree)")
        if plan.fe_tsc:
            why.append(f"frontend: tsc, because .ts/.tsx changed ({', '.join(sorted(set(plan.fe_tsc))[:3])})")
        elif plan.fe_related:
            why.append("frontend: tsc skipped (no .ts/.tsx changed)")
        if plan.fe_lint:
            why.append(f"frontend: eslint over {len(data['fe_lint'])} file(s)")
    why.extend(f"frontend: {w}" for w in plan.fe_why)

    for mod in ("tv", "tablet"):
        if plan.full.get(mod):
            data[f"{mod}_mode"] = "full"
            why.append(f"{mod} app: unit tests + lint, because " + "; ".join(sorted(set(plan.full[mod]))))
        elif plan.android[mod]:
            data[f"{mod}_mode"] = "targeted"
            why.append(f"{mod} app: unit tests + lint ({len(plan.android[mod])} changed file(s))")
        elif plan.android_demo[mod]:
            data[f"{mod}_mode"] = "demo"
            what = "DemoHouseTest on the rebuilt house.json" if mod == "tv" else "its demo board rebuilt"
            why.append(f"{mod} app: demo house only ({what}; {', '.join(sorted(set(plan.android_demo[mod]))[:3])}); "
                       "the module's own tests, lint and bundle wait for --full")
        else:
            data[f"{mod}_mode"] = "none"
    if plan.full.get("ha") or plan.ha:
        data["ha_mode"] = "full"
        why.append(f"ha integration: its suite ({len(plan.ha) or 'full'} changed file(s))"
                   if plan.ha else "ha integration: its suite (--full)")
    else:
        data["ha_mode"] = "none"
    if plan.full.get("docs") or plan.docs:
        data["docs_mode"] = "full"
        why.append(f"docs site: mkdocs build --strict ({len(plan.docs)} changed file(s))"
                   if plan.docs else "docs site: mkdocs build --strict (--full)")
    else:
        data["docs_mode"] = "none"
    if plan.full.get("image") or plan.image:
        data["image_mode"] = "full"
        why.append(f"image: pytest image/tests ({len(plan.image)} changed file(s))"
                   if plan.image else "image: pytest image/tests (--full)")
    else:
        data["image_mode"] = "none"
    if plan.full.get("workflows") or plan.workflows:
        data["actionlint"] = "1"
        why.append(f"workflows: actionlint ({len(plan.workflows)} changed workflow file(s))"
                   if plan.workflows else "workflows: actionlint (--full)")
    else:
        data["actionlint"] = ""
    for key, area, what in (
        ("shellcheck", "shell", "shell scripts: bash -n and shellcheck"),
        ("addon_lint", "addon", "add-on config: the add-on linter"),
        ("hassfest", "hassfest", "ha integration: hassfest"),
    ):
        files = getattr(plan, area)
        if plan.full.get(area) or files:
            data[key] = "1"
            why.append(f"{what} ({len(files)} changed file(s))" if files else f"{what} (--full)")
        else:
            data[key] = ""
    data["tools_suites"] = sorted(plan.tools)
    if plan.tools:
        why.append(f"tools: unit tests of {', '.join(sorted(plan.tools))}")
    if plan.full.get("uiqa"):
        data["uiqa_mode"] = "full"
        why.append("uiqa crawl: FULL set (every board and tier, frames judged)")
    elif plan.uiqa:
        data["uiqa_mode"] = "fast"
        why.append(f"uiqa crawl: fast set ({len(plan.uiqa)} file(s) a board draws with)")
    else:
        data["uiqa_mode"] = "none"
    if plan.full.get("outage") or plan.outage:
        data["outage"] = "1"
        why.append(f"outage checks: server and Home Assistant stopped under a screen ({len(plan.outage)} "
                   f"file(s) that decide what it does then)" if plan.outage else "outage checks (--full)")
    else:
        data["outage"] = ""
    if plan.full.get("tiles_sandbox") or plan.tiles_sandbox:
        data["tiles_sandbox"] = "1"
        why.append(f"custom tiles' sandbox: hostile tiles in a browser ({len(plan.tiles_sandbox)} "
                   f"file(s) the sandbox is made of)" if plan.tiles_sandbox
                   else "custom tiles' sandbox (--full)")
    else:
        data["tiles_sandbox"] = ""
    if plan.full.get("oidc_providers") or plan.oidc_providers:
        data["oidc_providers"] = "1"
        why.append(f"identity providers: signing in and out against Keycloak and Authentik "
                   f"({len(plan.oidc_providers)} file(s) sign-in with a provider is made of)"
                   if plan.oidc_providers else "identity providers (--full)")
    else:
        data["oidc_providers"] = ""
    if plan.full.get("realtime_browser") or plan.realtime_browser:
        data["realtime_browser"] = "1"
        why.append(f"realtime voice in a browser: a wall's page against the pretend provider "
                   f"({len(plan.realtime_browser)} file(s) realtime voice on a screen is made of)"
                   if plan.realtime_browser else "realtime voice in a browser (--full)")
    else:
        data["realtime_browser"] = ""
    if plan.full.get("android_notices") or plan.android_notices:
        data["android_notices"] = "1"
        why.append(f"android notices: the apps' release classpaths resolved and licensing/android-deps.json, "
                   f"THIRD_PARTY_NOTICES.md and the apps' licences.json compared ({len(plan.android_notices)} file(s))"
                   if plan.android_notices else "android notices: the Android library list compared (--full)")
    else:
        data["android_notices"] = ""
    if plan.full.get("demo_drift"):
        data["demo_drift"] = "1"
        why.append("demo drift: the demo captured afresh and compared (--full)")
    elif plan.demo_drift:
        data["demo_drift"] = "1"
        why.append(f"demo drift: the demo captured afresh and compared ({len(plan.demo_drift)} "
                   f"file(s) that shape the server's answers: {', '.join(sorted(plan.demo_drift)[:3])})")
    else:
        data["demo_drift"] = ""
    if plan.full.get("bundle"):
        data["bundle_budget"] = "1"
        why.append("bundle budget: the runtime build checked against its budget (--full)")
    elif plan.bundle:
        data["bundle_budget"] = "1"
        why.append(f"bundle budget: the runtime build checked against its budget ({len(plan.bundle)} "
                   f"file(s) that go into it: {', '.join(sorted(plan.bundle)[:3])})")
    else:
        data["bundle_budget"] = ""
    if plan.full.get("i18n"):
        data["translation_coverage"] = "1"
        why.append("translation coverage: every listed language's screens' words checked (--full)")
    elif plan.i18n:
        data["translation_coverage"] = "1"
        why.append(f"translation coverage: every listed language's screens' words checked ({len(plan.i18n)} "
                   f"catalog file(s): {', '.join(sorted(plan.i18n)[:3])})")
    else:
        data["translation_coverage"] = ""
    if plan.full.get("esphome"):
        data["esphome_config"] = "1"
        why.append("esphome config: ESPHome's checker on every room-screen sample config (--full)")
    elif plan.esphome:
        data["esphome_config"] = "1"
        why.append(f"esphome config: ESPHome's checker on every room-screen sample config ({len(plan.esphome)} "
                   f"file(s) the configs are written from: {', '.join(sorted(plan.esphome)[:3])})")
    else:
        data["esphome_config"] = ""
    if plan.full.get("deb13") or plan.deb13:
        data["deb13"] = "1"
        why.append(f"install on Debian 13: install.sh for real ({len(plan.deb13)} file(s) of the installer or what it installs)"
                   if plan.deb13 else "install on Debian 13: install.sh for real (--full)")
    else:
        data["deb13"] = "0"
    if fast:
        for line in plan.fast_scan:
            why.append(f"fast: {line}")
        if plan.fast_scan:
            plan.fast_left.insert(0, "pytest-backend: the tests of the modules that use "
                                  + ", ".join(sorted({line.split(" (")[0].rsplit("/", 1)[-1] for line in plan.fast_scan}))
                                  + " without naming it in a test (the deploy gate runs the whole suite for a shared module)")
        if data["backend_mode"] != "none" and not data["public"]:
            plan.fast_left.append("pytest-public: no file scripts/set-owner.sh fills changed")
        if data["agent_mode"] != "none" and not data["bookworm"]:
            plan.fast_left.append("pytest-bookworm: the root helper and its test did not change")
        for line in plan.fast_left:
            why.append(f"fast: left to the deploy gate: {line}")
    why.append("check-private, us-spelling, set-owner's placeholder list, the changelog fragments: always")
    for u in plan.untested:
        why.append(f"not tested: {u}")
    for n in plan.notes:
        why.append(f"note: {n}")
    return data, why


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--fast", action="store_true",
                    help="a branch's check: shared modules by the import scan, vitest related (docs/CI.md, Fast)")
    ap.add_argument("--format", choices=("sh", "json"), default="json")
    ap.add_argument("--root", default=str(ROOT))
    args = ap.parse_args()
    root = Path(args.root).resolve()
    changed = sorted({line.strip() for line in sys.stdin if line.strip()})
    plan = build(changed, root, args.full, args.fast)
    data, why = render(plan, changed)
    if args.format == "json":
        print(json.dumps({**data, "why": why}, indent=2))
        return 0
    for key, value in data.items():
        if key == "changed":
            continue
        name = "CI_" + key.upper()
        if isinstance(value, list):
            print(f"{name}=({' '.join(shlex.quote(v) for v in value)})")
        else:
            print(f"{name}={shlex.quote(str(value))}")
    print(f"CI_WHY=({' '.join(shlex.quote(w) for w in why)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
