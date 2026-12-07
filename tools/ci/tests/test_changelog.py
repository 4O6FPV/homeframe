"""scripts/changelog.py: a change's line is a file in changelog.d/, checked on
every CI run and folded into CHANGELOG.md's Unreleased section by `assemble`."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location("changelog", REPO / "scripts/changelog.py")
changelog = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(changelog)

LOG = """# Changelog

## Unreleased

Changes since the last release.

- **Old line:** already here
  on two lines.

## [0.1.0]

- First release.
"""


class Tree(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="hf-changelog-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "changelog.d").mkdir()
        (self.root / "changelog.d/README.md").write_text("# Changelog fragments\n")
        (self.root / "CHANGELOG.md").write_text(LOG)

    def add(self, name: str, text: str) -> None:
        (self.root / "changelog.d" / name).write_text(text)

    def run_main(self, *args: str) -> int:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return changelog.main(["--root", str(self.root), *args])

    def log(self) -> str:
        return (self.root / "CHANGELOG.md").read_text()


class CheckTests(Tree):
    def test_no_fragments_is_fine(self) -> None:
        self.assertEqual(changelog.check(self.root), [])

    def test_a_bullet_with_continuation_lines_and_sub_bullets_is_fine(self) -> None:
        self.add("lists.md", "- **Lists:** one\n  two\n  - a sub-bullet\n    more\n- **Second:** line\n")
        self.assertEqual(changelog.check(self.root), [])

    def test_the_readme_is_not_a_fragment(self) -> None:
        self.assertEqual(changelog.fragments(self.root), [])

    def test_each_malformed_fragment_is_named(self) -> None:
        bad = {
            "empty.md": "",
            "prose.md": "Lists can be shared.\n",
            "heading.md": "- a line\n## Unreleased\n",
            "blank.md": "- one\n\n- two\n",
            "tab.md": "- one\n\ttwo\n",
            "trailing.md": "- one \n",
            "no-newline.md": "- one",
            "Upper Case.md": "- one\n",
            "notes.txt": "- one\n",
        }
        for name, text in bad.items():
            self.add(name, text)
        said = changelog.check(self.root)
        for name in bad:
            self.assertTrue(any(line.startswith(f"changelog.d/{name}: ") for line in said), name)

    def test_a_fragment_needs_the_unreleased_heading(self) -> None:
        (self.root / "CHANGELOG.md").write_text("# Changelog\n\n## [0.1.0]\n")
        self.assertEqual(changelog.check(self.root), [])
        self.add("lists.md", "- **Lists:** one\n")
        self.assertEqual(len(changelog.check(self.root)), 1)

    def test_assembled_fails_while_a_fragment_is_left(self) -> None:
        self.add("lists.md", "- **Lists:** one\n")
        self.assertEqual(changelog.check(self.root), [])
        self.assertEqual(len(changelog.check(self.root, assembled=True)), 1)
        self.assertEqual(self.run_main("check", "--assembled"), 1)

    def test_this_repository_is_well_formed(self) -> None:
        self.assertEqual(changelog.check(REPO), [])


class AssembleTests(Tree):
    def test_fragments_go_above_the_old_lines_in_name_order(self) -> None:
        self.add("b-second.md", "- **B:** second\n  more\n")
        self.add("a-first.md", "- **A:** first\n")
        self.assertEqual(changelog.assemble(self.root), 2)
        self.assertEqual(self.log(), LOG.replace(
            "- **Old line:**", "- **A:** first\n- **B:** second\n  more\n- **Old line:**"))

    def test_the_fragments_are_deleted_and_the_readme_stays(self) -> None:
        self.add("a-first.md", "- **A:** first\n")
        changelog.assemble(self.root)
        self.assertEqual([p.name for p in (self.root / "changelog.d").iterdir()], ["README.md"])

    def test_a_second_run_changes_nothing(self) -> None:
        self.add("a-first.md", "- **A:** first\n")
        changelog.assemble(self.root)
        once = self.log()
        self.assertEqual(changelog.assemble(self.root), 0)
        self.assertEqual(self.log(), once)

    def test_no_fragments_leaves_the_file_untouched(self) -> None:
        self.assertEqual(changelog.assemble(self.root), 0)
        self.assertEqual(self.log(), LOG)

    def test_an_unreleased_section_with_no_lines_yet(self) -> None:
        (self.root / "CHANGELOG.md").write_text(
            "# Changelog\n\n## Unreleased\n\nChanges since the last release.\n\n## [0.1.0]\n\n- First release.\n")
        self.add("a-first.md", "- **A:** first\n")
        changelog.assemble(self.root)
        self.assertEqual(self.log(), "# Changelog\n\n## Unreleased\n\nChanges since the last release.\n\n"
                                     "- **A:** first\n\n## [0.1.0]\n\n- First release.\n")

    def test_an_unreleased_section_at_the_end_of_the_file(self) -> None:
        (self.root / "CHANGELOG.md").write_text("# Changelog\n\n## Unreleased\n")
        self.add("a-first.md", "- **A:** first\n")
        changelog.assemble(self.root)
        self.assertEqual(self.log(), "# Changelog\n\n## Unreleased\n\n- **A:** first\n")

    def test_released_sections_are_never_touched(self) -> None:
        self.add("a-first.md", "- **A:** first\n")
        changelog.assemble(self.root)
        self.assertTrue(self.log().endswith("## [0.1.0]\n\n- First release.\n"))

    def test_a_malformed_fragment_stops_the_assembly(self) -> None:
        self.add("a-first.md", "- **A:** first\n")
        self.add("prose.md", "Lists can be shared.\n")
        self.assertEqual(self.run_main("assemble"), 1)
        self.assertEqual(self.log(), LOG)
        self.assertTrue((self.root / "changelog.d/a-first.md").exists())


if __name__ == "__main__":
    unittest.main()
