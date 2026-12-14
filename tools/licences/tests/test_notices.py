"""scripts/third-party-notices.py: the licence policy, the parsers, and the
repository's own inventory (every asset covered, the snapshot within policy)."""

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("tpn", ROOT / "scripts" / "third-party-notices.py")
tpn = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tpn)


class Policy(unittest.TestCase):
    def test_permissive_passes_copyleft_fails(self):
        for ok in ("MIT", "Apache-2.0", "BSD-3-Clause", "OFL-1.1", "CC0-1.0", "MIT OR GPL-3.0",
                   "GPL-2.0-with-classpath-exception OR MIT", "Apache-2.0 AND BSD-3-Clause"):
            self.assertTrue(tpn.allowed(ok), ok)
        for bad in ("GPL-3.0", "AGPL-3.0-only", "LGPL-2.1-or-later", "SSPL-1.0", "CC-BY-NC-4.0",
                    "CC-BY-SA-4.0", "LicenseRef-Unknown", "MIT AND GPL-2.0"):
            self.assertFalse(tpn.allowed(bad), bad)

    def test_normalise(self):
        self.assertEqual(tpn.normalise("The Apache Software License, Version 2.0"), "Apache-2.0")
        self.assertEqual(tpn.normalise("(MIT OR Apache-2.0)"), "MIT OR Apache-2.0")
        self.assertEqual(tpn.normalise(None), "LicenseRef-Unknown")
        self.assertEqual(tpn.normalise("Permission is hereby granted, free of charge, to any person\n" * 3), "MIT")

    def test_project_licence_comes_from_license_file(self):
        first = (ROOT / "LICENSE").read_text().splitlines()[0]
        self.assertIn(tpn.project_licence(), ("MIT", "Apache-2.0"), first)

    def test_a_shipped_gpl_package_fails_unless_excepted(self):
        e = [{"ecosystem": "pip", "name": "x", "version": "1", "licence": "GPL-3.0", "shipped": True, "where": "w"}]
        self.assertEqual(len(tpn.check(e, {}, [])), 1)
        self.assertEqual(tpn.check(e, {("pip", "x"): "reviewed"}, []), [])
        e[0]["shipped"] = False   # a build tool: listed, not checked
        self.assertEqual(tpn.check(e, {}, []), [])

    def test_a_stale_exception_fails_only_for_collected_ecosystems(self):
        e = [{"ecosystem": "pip", "name": "y", "version": "1", "licence": "MIT", "shipped": True, "where": "w"}]
        self.assertEqual(len(tpn.check(e, {("pip", "gone"): "r"}, [])), 1)
        self.assertEqual(tpn.check(e, {("npm", "gone"): "r"}, []), [])


class Gradle(unittest.TestCase):
    TREE = """releaseRuntimeClasspath - Runtime classpath of '/release'.
+--- org.jetbrains.kotlin:kotlin-stdlib:2.0.21
|    +--- org.jetbrains:annotations:13.0 -> 23.0.0
|    \\--- org.jetbrains.kotlin:kotlin-stdlib-jdk7:1.8.0 -> 1.9.0 (c)
+--- androidx.compose.ui:ui -> 1.7.5
+--- project :esphomeproto
\\--- com.squareup.okhttp3:okhttp:4.12.0 (*)
"""

    def test_parse_dep_tree(self):
        self.assertEqual(tpn.parse_dep_tree(self.TREE), {
            ("org.jetbrains.kotlin", "kotlin-stdlib", "2.0.21"), ("org.jetbrains", "annotations", "23.0.0"),
            ("androidx.compose.ui", "ui", "1.7.5"), ("com.squareup.okhttp3", "okhttp", "4.12.0")})

    def test_pom_licence_follows_the_parent(self):
        with tempfile.TemporaryDirectory() as d:
            cache = Path(d)
            def pom(g, a, v, body):
                p = cache / g / a / v / "abc"
                p.mkdir(parents=True)
                (p / f"{a}-{v}.pom").write_text(
                    f'<project xmlns="http://maven.apache.org/POM/4.0.0"><url>https://x/{a}</url>{body}</project>')
            pom("g", "parent", "1", "<licenses><license><name>The Apache Software License, Version 2.0</name></license></licenses>")
            pom("g", "child", "2", "<parent><groupId>g</groupId><artifactId>parent</artifactId><version>1</version></parent>")
            self.assertEqual(tpn.pom_licence(cache, "g", "child", "2"), ("Apache-2.0", "https://x/child"))
            self.assertEqual(tpn.pom_licence(cache, "g", "missing", "1")[0], "LicenseRef-Unknown")

    def test_a_cache_without_poms_falls_back_to_the_snapshot(self):
        # A restored Gradle cache can lack .pom files: the reviewed snapshot
        # answers for the same library and version, and only for those.
        snap = {(e["name"], e["version"]): e["licence"]
                for e in json.loads((ROOT / "licensing" / "android-deps.json").read_text())}
        (name, version), licence = next(iter(snap.items()))
        g, a = name.split(":")
        with tempfile.TemporaryDirectory() as d:
            tree = Path(d) / "deps.txt"
            tree.write_text(f"+--- {g}:{a}:{version}\n+--- not.in:snapshot:9.9\n")
            got = {e["name"]: e["licence"] for e in tpn.collect_gradle([f"app={tree}"], Path(d) / "empty")}
        self.assertEqual(got[name], licence)
        self.assertEqual(got["not.in:snapshot"], "LicenseRef-Unknown")


class Repository(unittest.TestCase):
    """The committed inventory and snapshot, as CI's job sees them."""

    def test_every_asset_in_the_tree_is_in_the_inventory(self):
        self.assertEqual(tpn.uncovered_assets(tpn.load_inventory()), [])

    def test_inventory_and_android_snapshot_are_within_policy(self):
        entries = json.loads((ROOT / "licensing/android-deps.json").read_text()) + tpn.load_inventory()
        self.assertEqual(tpn.check(entries, tpn.load_allowlist(), []), [])

    def test_every_exception_has_a_reason(self):
        for k, reason in tpn.load_allowlist().items():
            self.assertGreater(len(reason), 20, k)

    def test_the_notices_carry_the_licence_texts(self):
        entries = tpn.load_inventory()
        text = tpn.render(entries, [])
        self.assertIn("SIL OPEN FONT LICENSE Version 1.1", text)
        self.assertIn(f"licensed under {tpn.project_licence()}", text)

    def test_the_apps_notices_assets_are_current(self):
        # Regenerate with: scripts/third-party-notices.py apps
        entries = tpn.apps_entries()
        for app, (_, rel) in tpn.APP_NOTICES.items():
            self.assertEqual((ROOT / rel).read_text(encoding="utf-8"), tpn.app_notices(app, entries), rel)

    def test_a_fresh_android_list_writes_the_files_it_implies_elsewhere(self):
        # ci.sh's android-notices step: a newly collected list, not the
        # committed snapshot, and the assets under --out-dir, the tree untouched.
        snap = json.loads((ROOT / "licensing/android-deps.json").read_text())
        bumped = [dict(e, version="9.9.9") if e["name"] == snap[0]["name"] else e for e in snap]
        before = {rel: (ROOT / rel).read_text(encoding="utf-8") for _, rel in tpn.APP_NOTICES.values()}
        with tempfile.TemporaryDirectory() as d:
            fresh = Path(d) / "android.json"
            fresh.write_text(json.dumps(bumped))
            argv, sys.argv = sys.argv, ["tpn", "apps", "--android", str(fresh), "--out-dir", d]
            try:
                self.assertEqual(tpn.main(), 0)
                sys.argv = ["tpn", "report", "--android", str(fresh), "--out", str(Path(d) / "N.md")]
                self.assertEqual(tpn.main(), 0)
            finally:
                sys.argv = argv
            where = snap[0]["where"]
            for app, (label, rel) in tpn.APP_NOTICES.items():
                if label in where:
                    self.assertIn('"9.9.9"', (Path(d) / rel).read_text(encoding="utf-8"), rel)
            self.assertIn("9.9.9", (Path(d) / "N.md").read_text(encoding="utf-8"))
        self.assertEqual(before, {rel: (ROOT / rel).read_text(encoding="utf-8") for _, rel in tpn.APP_NOTICES.values()})

    def test_each_app_lists_only_what_it_ships(self):
        entries = tpn.apps_entries()
        tv = json.loads(tpn.app_notices("tv", entries))
        tablet = json.loads(tpn.app_notices("tablet", entries))
        names = lambda d: {i["name"] for s in d["sections"] for i in s["items"]}
        self.assertIn("Inter", names(tv))
        self.assertNotIn("Ava (Android Voice Assistant)", names(tv))
        self.assertIn("Ava (Android Voice Assistant)", names(tablet))
        self.assertNotIn("TV app interface sounds (chime, tick)", names(tv))   # the project's own
        self.assertIn("Apache-2.0", [t["licence"] for t in tv["texts"]])
        self.assertEqual(tv["project"]["licence"], tpn.project_licence())
        # The project's own text: LICENSE, after NOTICE when there is one
        # (Apache-2.0 4(d); NOTICE holds the copyright line).
        text = tablet["project"]["text"]
        self.assertIn((tpn.ROOT / "LICENSE").read_text(encoding="utf-8").rstrip(), text)
        if (tpn.ROOT / "NOTICE").is_file():
            self.assertTrue(text.startswith((tpn.ROOT / "NOTICE").read_text(encoding="utf-8").rstrip()))


if __name__ == "__main__":
    unittest.main()
