"""Homeframe agent — the Pi-side half of FR-P-1..6."""

# Bumped per release so agent_version in the report means something — the
# fleet ran three different builds all claiming 0.1.0.
__version__ = "0.7.21"

import os as _os
import sys as _sys

# Runtime dependencies ride inside the package (see _vendor/__init__.py): an
# over-the-air update copies only this package into a fresh venv, without pip.
# The vendored copy goes first so a screen runs the same code however it was
# installed (install.sh, an image, or any helper's update).
_VENDOR = _os.path.join(_os.path.dirname(__file__), "_vendor")
if _VENDOR not in _sys.path:
    _sys.path.insert(0, _VENDOR)
