"""The Home Assistant integration (custom_components/homeframe) stays in step with the server.

Its own tests run under Home Assistant's harness (ha_tests/); these are the
facts that tie it to this server and to the repository's other role, the
add-on repository.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from homeframe import __version__
from homeframe.announce import SERVICE

ROOT = Path(__file__).resolve().parents[3]
INTEGRATION = ROOT / "custom_components" / "homeframe"

pytestmark = pytest.mark.skipif(
    not INTEGRATION.is_dir(), reason="only the backend is here (an installed package)"
)


def _manifest() -> dict:
    return json.loads((INTEGRATION / "manifest.json").read_text())


def test_the_integration_is_released_with_the_server() -> None:
    assert _manifest()["version"] == __version__


def test_it_listens_for_the_service_the_server_announces() -> None:
    # announce.SERVICE is "_homeframe._tcp.local."; HA's zeroconf matches the type.
    assert _manifest()["zeroconf"] == [SERVICE]


def test_hacs_finds_one_integration_with_what_it_requires() -> None:
    assert json.loads((ROOT / "hacs.json").read_text())["name"]
    assert [p.name for p in (ROOT / "custom_components").iterdir() if p.is_dir()] == ["homeframe"]
    manifest = _manifest()
    for key in ("domain", "documentation", "issue_tracker", "codeowners", "name", "version"):
        assert manifest.get(key), key
    assert (INTEGRATION / "brand" / "icon.png").is_file()


def test_nothing_in_it_looks_like_an_add_on_to_the_supervisor() -> None:
    # The add-on store treats any config.json/yaml/yml in the repository as an
    # add-on (supervisor store/data.py globs **/config.*); only addon/ may have one.
    # Git-ignored build trees (node_modules, build/) are not in the published
    # repository, so they are skipped rather than walked.
    skip = {"node_modules", "rootfs", "build", "dist", "__pycache__"}
    found = []
    for folder, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in skip]
        found += [
            (Path(folder) / name).relative_to(ROOT).as_posix()
            for name in files
            if name in ("config.json", "config.yaml", "config.yml")
        ]
    assert found == ["addon/config.yaml"]


def test_every_service_has_its_words() -> None:
    import re

    yaml_text = (INTEGRATION / "services.yaml").read_text()
    services = set(re.findall(r"^([a-z_]+):\s*$", yaml_text, re.M))
    strings = json.loads((INTEGRATION / "strings.json").read_text())
    assert services == set(strings["services"])
    assert (INTEGRATION / "translations" / "en.json").read_text() == (
        INTEGRATION / "strings.json"
    ).read_text()
