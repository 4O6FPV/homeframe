"""scripts/ci_select.py: which changes run actionlint over GitHub's workflows, the
other checks GitHub's ci.yml has a job for (shellcheck, the add-on linter,
hassfest), and the screens' bundle budget."""

from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("ci_select", REPO / "scripts/ci_select.py")
ci_select = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci_select)


def plan_for(*changed: str, full: bool = False) -> dict:
    plan = ci_select.build(list(changed), REPO, full)
    data, why = ci_select.render(plan, list(changed))
    data["why"] = why
    return data


class ActionlintTests(unittest.TestCase):
    def test_a_workflow_change_runs_actionlint(self) -> None:
        data = plan_for(".github/workflows/ha-nightly.yml")
        self.assertEqual(data["actionlint"], "1")
        self.assertIn("workflows: actionlint (1 changed workflow file(s))", data["why"])
        # The image checks still read the workflows too.
        self.assertEqual(data["image_mode"], "full")

    def test_yaml_spelling_counts(self) -> None:
        self.assertEqual(plan_for(".github/workflows/x.yaml")["actionlint"], "1")

    def test_other_changes_do_not(self) -> None:
        for path in ("README.md", "scripts/ci.sh", ".github/dependabot.yml",
                     ".github/workflows/README.md", "docs/CI.md"):
            with self.subTest(path=path):
                self.assertEqual(plan_for(path)["actionlint"], "")

    def test_full_runs_it(self) -> None:
        data = plan_for(full=True)
        self.assertEqual(data["actionlint"], "1")
        self.assertIn("workflows: actionlint (--full)", data["why"])

    def test_the_sh_plan_carries_it_to_ci_sh(self) -> None:
        import subprocess
        out = subprocess.run(
            ["python3", str(REPO / "scripts/ci_select.py"), "--format", "sh"],
            input=".github/workflows/ci.yml\n", capture_output=True, text=True, check=True,
        ).stdout
        self.assertIn("CI_ACTIONLINT=1", out.splitlines())

    def test_ci_sh_runs_the_step_with_ci_yml_s_actionlint(self) -> None:
        script = (REPO / "scripts/ci.sh").read_text()
        self.assertIn('[ -n "${CI_ACTIONLINT:-}" ] && step actionlint actionlint_run', script)
        workflow = (REPO / ".github/workflows/ci.yml").read_text()
        self.assertRegex(workflow, r"rhysd/actionlint:\d+\.\d+\.\d+")


class GitHubParityTests(unittest.TestCase):
    """Steps that run what a ci.yml job runs (docs/CI.md, "What GitHub runs that we
    run too"): main was red on GitHub for five publishes on a shellcheck warning
    no local step looked for (2026-12-09)."""

    def setUp(self) -> None:
        self.script = (REPO / "scripts/ci.sh").read_text()
        self.workflow = (REPO / ".github/workflows/ci.yml").read_text()

    # The rules are asked directly, and the plan built once: a plan for a path with
    # no tests of its own scans the whole Python tree (10 s each on the house server).
    def test_a_shell_script_github_checks_runs_shellcheck(self) -> None:
        for path in ("scripts/ci.sh", "agent/install.sh", "deploy/deploy.sh", "tv-app/scripts/build.sh",
                     "scripts/gone.sh"):
            with self.subTest(path=path):
                self.assertTrue(ci_select.is_shell_trigger(path))

    def test_only_the_files_of_github_s_globs_do(self) -> None:
        # A shell glob's `*` stops at `/`: agent/lib/common.sh is not in GitHub's list.
        for path in ("agent/lib/common.sh", "scripts/ci_select.py", "scripts/README.md", "image/pc/build.sh",
                     "tools/signing/rotate-key.sh", "docs/CI.md", ".github/workflows/ci.yml"):
            with self.subTest(path=path):
                self.assertFalse(ci_select.is_shell_trigger(path))

    def test_the_plan_names_each_step_and_why(self) -> None:
        data = plan_for("scripts/ci.sh", "addon/config.yaml", "custom_components/homeframe/manifest.json")
        self.assertEqual((data["shellcheck"], data["addon_lint"], data["hassfest"]), ("1", "1", "1"))
        self.assertEqual(data["ha_mode"], "full")          # hassfest beside the suite, not in its place
        for line in ("shell scripts: bash -n and shellcheck (1 changed file(s))",
                     "add-on config: the add-on linter (1 changed file(s))",
                     "ha integration: hassfest (1 changed file(s))"):
            self.assertIn(line, data["why"])
        data = plan_for("docs/CI.md")
        self.assertEqual((data["shellcheck"], data["addon_lint"], data["hassfest"]), ("", "", ""))

    def test_ci_sh_checks_the_globs_ci_yml_checks(self) -> None:
        globs = "agent/*.sh deploy/*.sh tv-app/scripts/*.sh scripts/*.sh"
        self.assertIn(f"shellcheck -S warning {globs}\n", self.workflow)
        self.assertIn(f"for script in {globs}; do", self.workflow)
        self.assertIn(f"for f in {globs}; do", self.script)
        self.assertEqual([g.rsplit("/", 1)[0] for g in globs.split()], list(ci_select.SHELL_DIRS))
        self.assertIn('"$SHELLCHECK_IMAGE" --color=never -S warning "${files[@]}"', self.script)

    def test_shellcheck_is_one_pinned_release(self) -> None:
        # Never :stable or :latest: a newer one reports what GitHub's does not (SC2337).
        self.assertRegex(self.script, r'\nSHELLCHECK_IMAGE="koalaman/shellcheck:v\d+\.\d+\.\d+"\n')

    def test_a_missing_image_or_docker_is_red_not_a_pass(self) -> None:
        self.assertIn('ci_image "$SHELLCHECK_IMAGE" || return 1', self.script)
        self.assertIn('ci_image "$HASSFEST_IMAGE" || return 1', self.script)
        start = self.script.index("ci_image() {")
        body = self.script[start:self.script.index("\n}\n", start)]
        self.assertIn("command -v docker", body)
        self.assertIn("NOT checked", body)
        self.assertTrue(body.rstrip().endswith("return 1"))

    def test_the_addon_config_and_the_linter_s_pin_run_the_addon_linter(self) -> None:
        for path in ("addon/config.yaml", "addon/build.yaml", ".github/workflows/ci.yml"):
            with self.subTest(path=path):
                self.assertTrue(ci_select.is_addon_lint_trigger(path))
        for path in ("addon/README.md", "addon/icon.png", ".github/workflows/release.yml", "scripts/ci.sh"):
            with self.subTest(path=path):
                self.assertFalse(ci_select.is_addon_lint_trigger(path))

    def test_ci_sh_builds_the_linter_ci_yml_pins(self) -> None:
        self.assertRegex(self.workflow, r"frenck/action-addon-linter@[0-9a-f]{40} ")
        self.assertIn("grep -o 'frenck/action-addon-linter@[0-9a-f]\\{40\\}' \"$ROOT/.github/workflows/ci.yml\"", self.script)
        self.assertIn("path: ./addon", self.workflow)
        self.assertIn("-e INPUT_PATH=./addon -e INPUT_COMMUNITY=false", self.script)

    def test_the_integration_runs_hassfest(self) -> None:
        self.assertTrue(ci_select.is_hassfest_trigger("custom_components/homeframe/manifest.json"))
        for path in ("ha_tests/test_init.py", "hacs.json", "backend/homeframe/app.py"):
            with self.subTest(path=path):
                self.assertFalse(ci_select.is_hassfest_trigger(path))
        self.assertIn("home-assistant/actions/hassfest@", self.workflow)
        self.assertIn('HASSFEST_IMAGE="ghcr.io/home-assistant/hassfest:latest"', self.script)

    def test_full_runs_all_three(self) -> None:
        data = plan_for(full=True)
        self.assertEqual((data["shellcheck"], data["addon_lint"], data["hassfest"]), ("1", "1", "1"))
        self.assertIn("shell scripts: bash -n and shellcheck (--full)", data["why"])

    def test_the_sh_plan_carries_them_to_ci_sh(self) -> None:
        import subprocess
        out = subprocess.run(
            ["python3", str(REPO / "scripts/ci_select.py"), "--format", "sh"],
            input="scripts/ci.sh\naddon/config.yaml\ncustom_components/homeframe/sensor.py\n",
            capture_output=True, text=True, check=True,
        ).stdout.splitlines()
        for line in ("CI_SHELLCHECK=1", "CI_ADDON_LINT=1", "CI_HASSFEST=1"):
            self.assertIn(line, out)
        self.assertIn("CI_SHELLCHECK CI_ADDON_LINT CI_HASSFEST", self.script)   # the runner's plan

    def test_where_the_steps_run(self) -> None:
        # The two quick ones with the cheap checks (so --lint runs them); hassfest
        # (an image of 400 MB, 10 to 30 s) after the suites, and never in --lint.
        order = [self.script.index(s) for s in (
            "step actionlint actionlint_run",
            '[ -n "${CI_SHELLCHECK:-}" ] && step shellcheck shellcheck_run',
            '[ -n "${CI_ADDON_LINT:-}" ] && step addon-lint addon_lint',
            "step tools tools_run", "\n  cheap_gate\n", "step pytest-backend pytest_in",
            '[ -n "${CI_HASSFEST:-}" ] && step hassfest hassfest_run')]
        self.assertEqual(order, sorted(order))
        start = self.script.index('if [ "$LINT" -eq 1 ]; then\n    echo "ci.sh: --lint: the cheap checks only')
        lint = self.script[start:self.script.index("\n  fi\n", start)]
        self.assertIn('CI_HASSFEST=""', lint)
        self.assertNotIn('CI_SHELLCHECK=""', lint)


class ImageTests(unittest.TestCase):
    """image/ and the workflow that builds it run `pytest image/tests`."""

    def test_the_setup_stick_its_brand_kit_and_the_workflow_run_the_image_tests(self) -> None:
        for path in ("image/pc/live/build-in-container.sh", "image/pc/live/snapshot",
                     "image/pc/build.sh", "image/brand/boot/grub/select-1x/select_c.png",
                     "image/brand/setup-ui/strings.en.json", ".github/workflows/images.yml"):
            with self.subTest(path=path):
                data = plan_for(path)
                self.assertEqual(data["image_mode"], "full")
                self.assertIn("image: pytest image/tests (1 changed file(s))", data["why"])

    def test_other_changes_do_not(self) -> None:
        for path in ("image/pc/live/README.md", "docs/help/mini-pc.md"):
            with self.subTest(path=path):
                self.assertEqual(plan_for(path)["image_mode"], "none")

    def test_ci_sh_runs_the_step(self) -> None:
        script = (REPO / "scripts/ci.sh").read_text()
        self.assertIn(
            '[ "${CI_IMAGE_MODE:-none}" != none ] && step image-tests pytest_in image tests', script
        )


class ServedPageTests(unittest.TestCase):
    """A page the server sends itself (homeframe/pages) has frontend tests that
    read it off disk: a changed page runs them (issue 77's old-WebKit guard)."""

    def test_the_basic_face_runs_its_guard_and_its_page_test(self) -> None:
        for name in ("basic.js", "basic.css", "basic.html"):
            with self.subTest(name=name):
                data = plan_for(f"backend/homeframe/pages/{name}")
                self.assertNotEqual(data["fe_mode"], "none")
                self.assertIn("frontend/tools/old-webkit.test.js", data["fe_related"])
        related = plan_for("backend/homeframe/pages/basic.js")["fe_related"]
        self.assertIn("frontend/src/core/basic-face-page.test.js", related)

    def test_another_page_runs_the_tests_that_name_it_and_no_others(self) -> None:
        related = plan_for("backend/homeframe/pages/login.js")["fe_related"]
        self.assertIn("frontend/src/core/login-page.test.js", related)
        self.assertNotIn("frontend/tools/old-webkit.test.js", related)
        # A picture is read by no frontend test: the frontend suite stays out of it.
        self.assertEqual(plan_for("backend/homeframe/pages/icon-192.png")["fe_mode"], "none")

    def test_a_python_module_does_not(self) -> None:
        self.assertEqual(plan_for("backend/homeframe/api/pages.py")["fe_mode"], "none")


class AndroidNoticesTests(unittest.TestCase):
    """#281: the Android library list and the apps' licences.json are checked
    locally (step android-notices) when what decides them changes."""

    def test_the_android_dependency_files_run_it(self) -> None:
        for path in ("tv-app/tablet/build.gradle.kts", "tv-app/app/build.gradle.kts",
                     "tv-app/build.gradle.kts", "tv-app/esphomeproto/build.gradle.kts",
                     "tv-app/gradle/wrapper/gradle-wrapper.properties", "licensing/android-deps.json",
                     "tv-app/app/src/main/assets/licences.json", "tv-app/tablet/src/main/assets/licences.json",
                     "scripts/third-party-notices.py"):
            with self.subTest(path=path):
                data = plan_for(path)
                self.assertEqual(data["android_notices"], "1")
                self.assertIn("licences", data["tools_suites"])
                self.assertTrue(any(w.startswith("android notices:") for w in data["why"]))

    def test_other_changes_do_not_and_full_does(self) -> None:
        for path in ("frontend/package-lock.json", "backend/requirements.lock", "licensing/inventory.toml",
                     "tv-app/tablet/src/main/java/app/homeframe/tablet/MainActivity.kt", "docs/LICENSING.md"):
            with self.subTest(path=path):
                self.assertEqual(plan_for(path)["android_notices"], "")
        self.assertEqual(plan_for(full=True)["android_notices"], "1")

    def test_ci_sh_runs_it_after_the_android_lanes(self) -> None:
        script = (REPO / "scripts/ci.sh").read_text()
        line = '[ "${CI_ANDROID_NOTICES:-}" = 1 ] && step android-notices android_notices'
        self.assertIn(line, script)
        self.assertGreater(script.index(line), script.index("step android-tablet android tablet"))
        self.assertIn("CI_ANDROID_NOTICES", script[script.index("plan_vars() {"):script.index("RED=0\n  PLAN_TMP")])
        # The lint pass never starts Gradle.
        start = script.index('if [ "$LINT" -eq 1 ]; then')
        self.assertIn('CI_ANDROID_NOTICES=""', script[start:script.index("\n  fi\n", start)])
        body = script[script.index("android_notices() {"):]
        for f in ("licensing/android-deps.json", "THIRD_PARTY_NOTICES.md",
                  "tv-app/app/src/main/assets/licences.json", "tv-app/tablet/src/main/assets/licences.json"):
            self.assertIn(f, body[:body.index("\n}\n")])


class EsphomeConfigTests(unittest.TestCase):
    """The small touchscreens' configs (#58): ESPHome's checker reads them again
    when what writes them changes, and not otherwise."""

    def test_the_generator_and_the_script_run_it(self) -> None:
        for path in ("backend/homeframe/esp/config.py", "backend/homeframe/esp/boards.py",
                     "backend/homeframe/esp/samples.py", "scripts/esphome-check.sh"):
            with self.subTest(path=path):
                data = plan_for(path)
                self.assertEqual(data["esphome_config"], "1")
                self.assertTrue(any(w.startswith("esphome config:") for w in data["why"]))

    def test_other_changes_and_full(self) -> None:
        self.assertEqual(plan_for("backend/homeframe/eink/esphome.py")["esphome_config"], "")
        self.assertEqual(plan_for("backend/homeframe/api/esp_screens.py")["esphome_config"], "")
        self.assertEqual(plan_for("docs/ESP32-SCREENS.md")["esphome_config"], "")
        self.assertEqual(plan_for(full=True)["esphome_config"], "1")

    def test_ci_sh_runs_the_step_in_the_plan(self) -> None:
        script = (REPO / "scripts/ci.sh").read_text()
        self.assertIn('[ "${CI_ESPHOME_CONFIG:-}" = 1 ] && step esphome-config esphome_config', script)
        self.assertIn("scripts/esphome-check.sh", script)
        # The image is pinned by the version the configs are written for.
        check = (REPO / "scripts/esphome-check.sh").read_text()
        self.assertIn('IMAGE="${ESPHOME_IMAGE:-esphome/esphome:$VERSION}"', check)
        self.assertRegex((REPO / "backend/homeframe/esp/boards.py").read_text(),
                         r'ESPHOME_VERSION = "\d{4}\.\d+\.\d+"')


class TranslationCoverageTests(unittest.TestCase):
    def test_catalogs_and_their_sources_run_it(self) -> None:
        for path in ("frontend/src/i18n/ar/screens.json", "frontend/src/i18n/en/admin/health.json",
                     "tv-app/app/src/main/res/values-ar/strings.xml", "tv-app/tablet/src/main/res/values/strings.xml",
                     "backend/homeframe/eink/words.py", "backend/homeframe/core/languages.py",
                     "frontend/tools/i18n-languages.js"):
            with self.subTest(path=path):
                data = plan_for(path)
                self.assertEqual(data["translation_coverage"], "1")
                self.assertTrue(any(w.startswith("translation coverage:") for w in data["why"]))

    def test_other_changes_and_full(self) -> None:
        self.assertEqual(plan_for("frontend/src/core/i18n.js")["translation_coverage"], "")
        self.assertEqual(plan_for("tv-app/app/src/main/res/layout/x.xml")["translation_coverage"], "")
        self.assertEqual(plan_for(full=True)["translation_coverage"], "1")

    def test_ci_sh_runs_the_step_in_the_plan(self) -> None:
        script = (REPO / "scripts/ci.sh").read_text()
        self.assertIn('[ "${CI_TRANSLATION_COVERAGE:-}" = 1 ] && step translation-coverage translation_coverage', script)
        self.assertIn("node_in node tools/i18n-languages.js --check", script)
        self.assertIn("CI_BUNDLE_BUDGET CI_TRANSLATION_COVERAGE", script)


class BundleBudgetTests(unittest.TestCase):
    def test_what_goes_into_the_runtime_bundle_runs_it(self) -> None:
        for path in ("frontend/src/core/i18n.js", "frontend/runtime/main.js", "frontend/runtime/css/base.css",
                     "frontend/src/i18n/en/screens.json", "frontend/vite.config.js",
                     "frontend/scripts/check-bundle-budget.mjs", "frontend/scripts/legacy-css.mjs",
                     "frontend/package-lock.json", "frontend/tools/i18n-languages.js"):
            with self.subTest(path=path):
                data = plan_for(path)
                self.assertEqual(data["bundle_budget"], "1")
                self.assertTrue(any(w.startswith("bundle budget:") for w in data["why"]))

    def test_the_admin_runs_it_for_its_own_budget(self) -> None:
        for path in ("frontend/admin/App.tsx", "frontend/admin/components/Home.tsx", "frontend/vite.admin.config.js"):
            with self.subTest(path=path):
                self.assertEqual(plan_for(path)["bundle_budget"], "1")

    def test_tests_and_docs_do_not(self) -> None:
        for path in ("frontend/src/core/i18n.test.js", "frontend/src/README.md", "frontend/admin/App.test.tsx",
                     "frontend/admin/README.md", "backend/homeframe/app.py", "docs/CI.md"):
            with self.subTest(path=path):
                self.assertEqual(plan_for(path)["bundle_budget"], "")

    def test_full_runs_it(self) -> None:
        self.assertEqual(plan_for(full=True)["bundle_budget"], "1")

    def test_ci_sh_runs_the_step_and_the_owner_files_check(self) -> None:
        script = (REPO / "scripts/ci.sh").read_text()
        self.assertIn('[ "${CI_BUNDLE_BUDGET:-}" = 1 ] && step bundle-budget bundle_budget', script)
        self.assertIn("node_in node scripts/check-bundle-budget.mjs", script)
        self.assertIn("node_in npm run --silent build:admin || return 1", script)
        self.assertIn("step owner-files owner_files", script)
        self.assertIn("step changelog changelog_check", script)

    def test_set_owner_and_ci_select_changes_run_the_ci_suite(self) -> None:
        for path in ("scripts/ci.sh", "scripts/ci_select.py", "scripts/set-owner.sh", "scripts/changelog.py"):
            with self.subTest(path=path):
                self.assertIn("ci", plan_for(path)["tools_suites"])


if __name__ == "__main__":
    unittest.main()


class OidcProvidersTests(unittest.TestCase):
    """Signing in and out against real providers (scripts/oidc-providers.sh, #239)
    runs for what sign-in with a provider is made of."""

    def test_the_oidc_code_and_the_check_run_it(self) -> None:
        for path in ("backend/homeframe/api/oidc.py", "backend/homeframe/auth/oidc.py",
                     "backend/homeframe/auth/oidc_logout.py", "backend/homeframe/auth/sessions.py",
                     "scripts/oidc-providers.sh", "tools/ci/oidc_e2e.py"):
            with self.subTest(path=path):
                data = plan_for(path)
                self.assertEqual(data["oidc_providers"], "1")
                self.assertTrue(any(w.startswith("identity providers") for w in data["why"]))

    def test_other_changes_do_not(self) -> None:
        for path in ("backend/tests/integration/test_oidc_logout.py", "docs/OIDC-SIGN-IN.md",
                     "backend/homeframe/api/oauth.py", "frontend/admin/components/OidcSignIn.tsx"):
            with self.subTest(path=path):
                self.assertEqual(plan_for(path)["oidc_providers"], "")

    def test_full_runs_it_fast_does_not_and_ci_sh_has_the_step(self) -> None:
        self.assertEqual(plan_for(full=True)["oidc_providers"], "1")
        script = (REPO / "scripts/ci.sh").read_text()
        self.assertIn('[ "${CI_OIDC_PROVIDERS:-}" = 1 ] && step oidc-providers', script)
        start = script.index('if [ "$FAST" -eq 1 ]; then\n    echo "ci.sh: --fast')
        self.assertIn('CI_OIDC_PROVIDERS=""', script[start:script.index("\n  fi\n", start)])


class RealtimeBrowserTests(unittest.TestCase):
    """Realtime voice on a wall screen in a real browser (scripts/realtime-voice-browser.sh,
    #241) runs for what realtime voice on a screen is made of."""

    def test_the_realtime_code_and_the_check_run_it(self) -> None:
        for path in ("backend/homeframe/voice/realtime/session.py",
                     "backend/homeframe/api/voice_realtime.py",
                     "frontend/src/runtime/realtime-voice.js", "agent/hadash_agent/voice.py",
                     "scripts/realtime-voice-browser.sh", "tools/ci/realtime_browser.py"):
            with self.subTest(path=path):
                data = plan_for(path)
                self.assertEqual(data["realtime_browser"], "1")
                self.assertTrue(any(w.startswith("realtime voice in a browser") for w in data["why"]))

    def test_other_changes_do_not(self) -> None:
        for path in ("backend/homeframe/voice/scoped.py", "docs/REALTIME-VOICE.md",
                     "frontend/admin/components/automation/VoiceRealtime.tsx"):
            with self.subTest(path=path):
                self.assertEqual(plan_for(path)["realtime_browser"], "")

    def test_full_runs_it_fast_does_not_and_ci_sh_has_the_step(self) -> None:
        self.assertEqual(plan_for(full=True)["realtime_browser"], "1")
        script = (REPO / "scripts/ci.sh").read_text()
        self.assertIn('[ "${CI_REALTIME_BROWSER:-}" = 1 ] && step realtime-browser', script)
        start = script.index('if [ "$FAST" -eq 1 ]; then\n    echo "ci.sh: --fast')
        self.assertIn('CI_REALTIME_BROWSER=""', script[start:script.index("\n  fi\n", start)])


class TilesSandboxTests(unittest.TestCase):
    """The custom tiles' sandbox spec (scripts/tiles-sandbox.sh, #42) runs for what the sandbox is made of."""

    def test_the_sandboxs_parts_run_it(self) -> None:
        for path in ("backend/homeframe/tiles/frame.py", "backend/homeframe/tiles/assets/relay.js",
                     "backend/homeframe/tiles/assets/sdk.js", "frontend/src/core/custom-tiles.js",
                     "frontend/src/pages/window-custom.js", "frontend/e2e/custom-tiles-sandbox.spec.mjs",
                     "scripts/tiles-sandbox.sh", "frontend/package-lock.json"):
            with self.subTest(path=path):
                data = plan_for(path)
                self.assertEqual(data["tiles_sandbox"], "1")
                self.assertTrue(any(w.startswith("custom tiles' sandbox") for w in data["why"]))

    def test_other_changes_and_tests_do_not(self) -> None:
        for path in ("frontend/src/core/custom-tiles.test.js", "frontend/src/pages/window-tiles.js",
                     "backend/homeframe/api/custom_tiles.py", "docs/CUSTOM-TILES.md",
                     "frontend/e2e/dock.spec.mjs"):
            with self.subTest(path=path):
                self.assertEqual(plan_for(path)["tiles_sandbox"], "")

    def test_full_runs_it_and_ci_sh_has_the_step(self) -> None:
        self.assertEqual(plan_for(full=True)["tiles_sandbox"], "1")
        script = (REPO / "scripts/ci.sh").read_text()
        self.assertIn('if [ "${CI_TILES_SANDBOX:-}" = 1 ]; then', script)
        self.assertIn('step tiles-sandbox env CI_CPU_SHARES="$CPU_SHARES" scripts/tiles-sandbox.sh', script)
        # Left to the merged batch's run by --fast, like every browser step.
        start = script.index('if [ "$FAST" -eq 1 ]; then\n    echo "ci.sh: --fast')
        self.assertIn('CI_TILES_SANDBOX=""', script[start:script.index("\n  fi\n", start)])

    def test_the_step_runs_the_spec_the_docs_name(self) -> None:
        step = (REPO / "scripts/tiles-sandbox.sh").read_text()
        self.assertIn("e2e/custom-tiles-sandbox.spec.mjs", step)
        self.assertTrue((REPO / "frontend/e2e/custom-tiles-sandbox.spec.mjs").exists())


class OutageTests(unittest.TestCase):
    """The outage checks (scripts/uiqa-outage.sh, #134) run for what decides a screen's offline behavior."""

    def test_offline_code_runs_them(self) -> None:
        for path in ("frontend/src/runtime/alarm-ring.js", "frontend/src/core/alarms.js",
                     "frontend/src/runtime/boot-status.js", "demo/run.py", "tools/uiqa/crawl/outage.py",
                     "backend/homeframe/pages/sw.js"):
            with self.subTest(path=path):
                self.assertEqual(plan_for(path)["outage"], "1")

    def test_other_changes_and_tests_do_not(self) -> None:
        for path in ("frontend/src/runtime/alarm-ring.test.js", "frontend/src/widgets/status/widget.js",
                     "docs/CI.md", "backend/homeframe/api/agent.py"):
            with self.subTest(path=path):
                self.assertEqual(plan_for(path)["outage"], "")

    def test_full_runs_them_and_ci_sh_has_the_step(self) -> None:
        self.assertEqual(plan_for(full=True)["outage"], "1")
        script = (REPO / "scripts/ci.sh").read_text()
        self.assertIn('[ "${CI_OUTAGE:-}" = 1 ] && step outage', script)


class SpeedRulesTests(unittest.TestCase):
    """The rules docs/CI.md "Speed" adds: escalations, and the apps' demo house."""

    def test_shared_core_escalates_the_backend(self) -> None:
        for path in ("backend/homeframe/auth/sessions.py", "backend/homeframe/permissions/service.py",
                     "backend/homeframe/storage/panels.py", "backend/homeframe/core/safepath.py",
                     "backend/homeframe/core/security_headers.py", "backend/homeframe/pictures/migrate.py",
                     "backend/homeframe/rules/board_migrate.py"):
            with self.subTest(path=path):
                self.assertEqual(plan_for(path)["backend_mode"], "full")

    def test_the_image_build_escalates_both(self) -> None:
        data = plan_for("deploy/Dockerfile")
        self.assertEqual(data["backend_mode"], "full")
        self.assertEqual(data["fe_mode"], "full")

    def test_a_plain_module_stays_targeted(self) -> None:
        self.assertNotEqual(plan_for("backend/homeframe/chores/service.py")["backend_mode"], "full")

    def test_the_demo_capture_builds_only_the_apps_demo_house(self) -> None:
        data = plan_for("frontend/demo/fixtures/capture.json")
        self.assertEqual(data["tv_mode"], "demo")
        self.assertEqual(data["tablet_mode"], "demo")
        self.assertTrue(any("demo house only" in w for w in data["why"]))

    def test_the_app_s_own_code_builds_the_module(self) -> None:
        data = plan_for("frontend/demo/fixtures/capture.json", "tv-app/app/src/main/java/app/homeframe/tv/X.kt")
        self.assertEqual(data["tv_mode"], "targeted")
        self.assertEqual(data["tablet_mode"], "demo")

    def test_gradle_config_builds_both_modules(self) -> None:
        data = plan_for("tv-app/build.gradle.kts")
        self.assertEqual((data["tv_mode"], data["tablet_mode"]), ("full", "full"))

    def test_full_builds_both_modules(self) -> None:
        data = plan_for(full=True)
        self.assertEqual((data["tv_mode"], data["tablet_mode"]), ("full", "full"))

    def test_the_ci_machinery_runs_its_own_tests(self) -> None:
        for path in ("scripts/ci_reuse.py", "scripts/ci_flaky.py", "scripts/ci_report.py", "scripts/ci-nightly.sh"):
            with self.subTest(path=path):
                self.assertIn("ci", plan_for(path)["tools_suites"])

    def test_the_installer_runs_the_debian_install(self) -> None:
        # The rule was a grep in ci.sh; here, so per-step credit reads the plan's own rule.
        for path in ("agent/install.sh", "agent/lib/common.sh", "agent/systemd/x.service", "agent/kiosk/start.sh",
                     "agent/tests/container/install-debian13.sh"):
            with self.subTest(path=path):
                self.assertEqual(plan_for(path)["deb13"], "1")
        self.assertEqual(plan_for("agent/hadash_agent/main.py", "frontend/src/x.js")["deb13"], "0")
        self.assertEqual(plan_for(full=True)["deb13"], "1")
        script = (REPO / "scripts/ci.sh").read_text()
        self.assertIn('if [ "${CI_DEB13:-0}" -eq 1 ]; then\n    step install-debian13', script)
        self.assertNotIn("grep -qE '^agent/(install", script)

    def test_ci_sh_runs_the_demo_modes(self) -> None:
        script = (REPO / "scripts/ci.sh").read_text()
        self.assertIn("demo) step android-tv android app demo ;;", script)
        self.assertIn('"app.homeframe.tv.DemoHouseTest"', script)
        self.assertTrue((REPO / "tv-app/app/src/test/java/app/homeframe/tv/DemoHouseTest.kt").is_file())


class RouteTests(unittest.TestCase):
    """A changed module that declares routes runs the tests that call them over
    HTTP: those import nothing of it, so the import scan alone missed them
    (issue 205: api/dashboards.py and tests/integration/test_live_reload_on_save.py)."""

    ROUTER = '''
from fastapi import APIRouter

from homeframe.rooms.store import ROOMS_PATH

VERSION = 1
FEED = "/feed"
router = APIRouter(prefix="/api/rooms", tags=["rooms"])
v1 = APIRouter(prefix=f"/api/house/v{VERSION}")
bare = APIRouter()


@router.get("")
def rooms(): ...


@router.put("/{room_id}/name")
async def rename(room_id: str): ...


@router.get("/plan/{floor}.svg")
def plan(floor: str): ...


@v1.post("/doors")
def doors(): ...


@bare.get(FEED + "/today")
def today(): ...


@bare.get(ROOMS_PATH)
def elsewhere(): ...


@bare.get("/{anything}")
def anything(anything: str): ...


@router.websocket("/live")
async def live(): ...


@property
def not_a_route(): ...
'''

    def tree(self, tests: dict[str, str]) -> Path:
        import tempfile
        root = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, root, True)
        files = {
            "backend/homeframe/__init__.py": "",
            "backend/homeframe/api/__init__.py": "",
            "backend/homeframe/api/rooms.py": self.ROUTER,
            "backend/homeframe/api/helper.py": "def helper(): ...\n",
            **{f"backend/tests/integration/{name}": text for name, text in tests.items()},
        }
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text)
        return root

    def chosen(self, root: Path, path: str) -> tuple[list[str], list[str]]:
        plan = ci_select.build([path], root, False)
        data, why = ci_select.render(plan, [path])
        return [Path(t).name for t in data["backend_tests"]], why

    def test_a_route_is_its_path_up_to_the_first_parameter(self) -> None:
        import ast
        stems, unread = ci_select.route_stems(ast.parse(self.ROUTER))
        self.assertEqual(stems, ["/api/house", "/api/rooms", "/api/rooms/live", "/api/rooms/plan", "/feed/today"])
        # A path from another module, and one that is all parameter: named, not guessed.
        self.assertEqual([entry.split(" ")[0] for entry in unread], ["elsewhere", "anything"])

    def test_the_tests_that_call_a_route_run_when_its_module_changes(self) -> None:
        root = self.tree({
            "test_plain.py": 'def test_it(client):\n    client.get("/api/rooms")\n',
            "test_built.py": 'def test_it(client, room):\n    client.put(f"/api/rooms/{room}/name")\n',
            "test_pieces.py": 'BASE = "/api/rooms/"\ndef test_it(client):\n    client.put(BASE + "hall" + "/name")\n',
            "test_query.py": 'def test_it(client):\n    client.get("/api/rooms?floor=1")\n',
            "test_versioned.py": 'def test_it(client):\n    client.post("/api/house/v1/doors")\n',
            "test_feed.py": 'def test_it(client):\n    client.get("/feed/today")\n',
            # Another router's paths, however alike.
            "test_other.py": 'def test_it(client):\n    client.get("/api/rooms-of-mine")\n    client.get("/api/roomsets")\n',
            "test_feeds.py": 'def test_it(client):\n    client.get("/feed/todays")\n    client.get("/api/people")\n',
        })
        tests, why = self.chosen(root, "backend/homeframe/api/rooms.py")
        self.assertEqual(tests, ["test_built.py", "test_feed.py", "test_pieces.py", "test_plain.py",
                                 "test_query.py", "test_versioned.py"])
        self.assertTrue(any("calls /api/rooms (a route of homeframe.api.rooms)" in line for line in why), why)
        # What it could not read is said, with the handlers' names.
        note = next(line for line in why if "cannot read" in line)
        self.assertIn("2 route(s)", note)
        self.assertIn("elsewhere", note)

    def test_a_module_without_routes_chooses_nothing_by_path(self) -> None:
        root = self.tree({"test_plain.py": 'def test_it(client):\n    client.get("/api/rooms")\n'})
        tests, why = self.chosen(root, "backend/homeframe/api/helper.py")
        self.assertEqual(tests, [])
        self.assertFalse(any("a route of" in line for line in why), why)

    def test_the_change_that_went_red_on_github_now_runs_its_test(self) -> None:
        for fast in (False, True):
            with self.subTest(fast=fast):
                plan = ci_select.build(["backend/homeframe/api/dashboards.py"], REPO, False, fast)
                data, _why = ci_select.render(plan, ["backend/homeframe/api/dashboards.py"])
                self.assertEqual(data["backend_mode"], "targeted")
                self.assertIn("backend/tests/integration/test_live_reload_on_save.py", data["backend_tests"])

    def test_it_stays_a_selection(self) -> None:
        # The price of a route being known by its path's start: a router under a
        # busy path (/api/panels) runs every test that names that path. A third
        # of the backend's test files is the most that may cost; past that the
        # rule has stopped choosing, and wants a narrower match.
        index = ci_select.Index(REPO)
        every = len([t for t, area in index.test_area.items() if area == "backend"])
        for module in ("dashboards", "panels", "integrations", "people"):
            with self.subTest(module=module):
                stems, _unread = index.routes_of(f"homeframe.api.{module}")
                self.assertTrue(stems)
                chosen = {t for stem in stems for t in index.tests_calling(stem)}
                self.assertTrue(chosen)
                self.assertLess(len(chosen), every / 3)
