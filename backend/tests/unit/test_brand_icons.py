"""The Homeframe mark reaches every page: the admin, a screen's shell and the
pages served before any bundle, rooted under Home Assistant's ingress too."""

import json
import re

from homeframe.api.admin import shell_for
from homeframe.api.pages import PAGES_DIR, icon_links
from homeframe.api.runtime import root_assets

PREFIX = "/api/hassio_ingress/abc"


def test_every_icon_the_links_and_manifest_name_ships() -> None:
    named = re.findall(r'href="/pages/([^"]+)"', icon_links())
    manifest = json.loads((PAGES_DIR / "manifest.json").read_text())
    named += [icon["src"] for icon in manifest["icons"]]
    for name in named:
        assert (PAGES_DIR / name).is_file(), name


def test_a_screen_s_shell_swaps_the_empty_icon_for_the_mark() -> None:
    shell = '<html><head><link rel="icon" href="data:," /><title>x</title></head></html>'
    assert 'href="/pages/favicon.svg"' in root_assets(shell)
    inside = root_assets(shell, PREFIX)
    assert f'href="{PREFIX}/pages/favicon.svg"' in inside
    assert f'href="{PREFIX}/pages/manifest.json"' in inside
    assert "data:," not in inside


def test_the_admin_shell_carries_the_mark_under_ingress() -> None:
    html = shell_for("<html><head><title>x</title></head><body></body></html>", PREFIX)
    assert f'href="{PREFIX}/pages/favicon.svg"' in html
    assert f'href="{PREFIX}/pages/apple-touch-icon.png"' in html


def test_the_pages_before_any_bundle_carry_the_mark() -> None:
    pages = ("pair", "login", "enroll", "enroll-expired", "no-board", "offline")
    for page in (f"{name}.html" for name in pages):
        assert 'href="/pages/favicon.svg"' in (PAGES_DIR / page).read_text(), page
