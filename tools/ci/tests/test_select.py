"""scripts/ci_select.py: which changes run actionlint over GitHub's workflows."""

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


if __name__ == "__main__":
    unittest.main()
