"""The release workflow's store bundles (#272): the play AABs for Google Play and the
amazon AABs (docs/store/AMAZON.md) built, checked and kept in the same artifact."""
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]


def _bundle_step() -> str:
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text())
    steps = workflow["jobs"]["play-bundles"]["steps"]
    return next(s["run"] for s in steps if s.get("name") == "Unit tests and the signed bundles")


def test_release_builds_and_checks_both_store_flavors():
    run = _bundle_step()
    for task in ("bundlePlayRelease", "bundleAmazonRelease",
                 "checkPlayReleaseStoreManifest", "checkAmazonReleaseStoreManifest"):
        assert task in run, task


def test_every_store_bundle_is_copied_into_the_artifact():
    run = _bundle_step()
    copied = re.findall(
        r"cp (\S+)/build/outputs/bundle/(\w+)Release/(\S+\.aab) \"\.\./play/(\S+)\"", run
    )
    got = {(module, flavor, src, dest) for module, flavor, src, dest in copied}
    for module, name in (("app", "tv"), ("tablet", "tablet")):
        assert (module, "play", f"{module}-play-release.aab",
                f"homeframe-{name}-${{HF_VERSION_NAME}}.aab") in got
        assert (module, "amazon", f"{module}-amazon-release.aab",
                f"homeframe-{name}-amazon-${{HF_VERSION_NAME}}.aab") in got
    # the signature check covers every AAB in the folder, amazon ones included
    assert "for aab in ../play/*.aab" in run
