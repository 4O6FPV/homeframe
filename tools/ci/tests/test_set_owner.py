"""scripts/set-owner.sh --check-listed (run by scripts/ci.sh on every run): every
file with a publish-time placeholder is in set-owner's FILES or EXCLUDE, so the
publish never stops on one (it did three times before the check, issue 76).

The placeholder words are spelled in parts here, so this file is not one of them.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
OWNER = "REPLACE_" + "OWNER"
LOWER = "replace_" + "owner"
REPO_WORD = "REPLACE_" + "REPO"


class CheckListedTests(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="hf-set-owner-"))
        (self.root / "scripts").mkdir()
        shutil.copy(REPO / "scripts" / "set-owner.sh", self.root / "scripts" / "set-owner.sh")
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.root, ignore_errors=True)

    def write(self, rel: str, text: str) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def check(self) -> subprocess.CompletedProcess:
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)
        return subprocess.run(["bash", "scripts/set-owner.sh", "--check-listed"], cwd=self.root,
                              capture_output=True, text=True, timeout=30)

    def test_listed_and_excluded_files_pass(self) -> None:
        self.write("README.md", f"git clone https://github.com/{OWNER}/{REPO_WORD}\n")
        self.write("addon/config.yaml", f"image: ghcr.io/{LOWER}/homeframe-addon\n")
        self.write("docs/RELEASING.md", f"set-owner fills {OWNER}\n")   # EXCLUDE: describes them
        self.write("notes.txt", "no placeholder here\n")
        out = self.check()
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("every file with a placeholder is listed", out.stdout)

    def test_an_unlisted_file_fails_and_is_named(self) -> None:
        self.write("README.md", f"{OWNER}\n")
        self.write("backend/homeframe/new_thing.py", f'URL = "https://{LOWER}.github.io/{REPO_WORD}/"\n')
        out = self.check()
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("backend/homeframe/new_thing.py", out.stdout)
        self.assertNotIn("README.md", out.stdout)
        self.assertIn("not in scripts/set-owner.sh FILES", out.stderr)

    def test_an_untracked_file_counts_too(self) -> None:
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)
        self.write("site/new.html", f"{REPO_WORD}\n")
        out = subprocess.run(["bash", "scripts/set-owner.sh", "--check-listed"], cwd=self.root,
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 1, out.stdout + out.stderr)
        self.assertIn("site/new.html", out.stdout)

    def test_the_tree_itself_passes(self) -> None:
        out = subprocess.run(["bash", "scripts/set-owner.sh", "--check-listed"], cwd=REPO,
                             capture_output=True, text=True, timeout=60)
        if not (REPO / ".git").exists():
            self.skipTest("no git checkout here (a runner lane's copy)")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)


if __name__ == "__main__":
    unittest.main()
