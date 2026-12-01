"""Everything the agent imports at runtime arrives with every way it is installed.

An over-the-air update (systemd/hadash-helper `_install_venv`) builds the new
slot's venv offline, without pip, and copies in only the `hadash_agent`
package. A pip dependency is therefore lost by the first update. That is how
0.4.2 dropped websocket-client on 2026-11-30: the agent lost its live link to
the server (admin screenshots refused, directives a minute late) and DevTools
(no homing of a blank page after a reboot), and said so only in one log line.

So the agent declares no pip dependencies and carries what it needs in
`hadash_agent/_vendor`. These tests hold that:

- every non-stdlib import in the agent is vendored;
- a slot built the way the helper builds it, by this helper or by the helpers
  already on screens (which copy the same directory), imports every agent
  module and the vendored websocket-client from inside the slot;
- an install.sh venv (pip, offline, as the image build does it) and an OTA
  slot run the same modules and the same websocket-client.
"""

from __future__ import annotations

import ast
import importlib.util
import json
import shutil
import subprocess
import sys
import tomllib
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

AGENT = Path(__file__).resolve().parents[1]
PACKAGE = AGENT / "hadash_agent"
VENDOR = PACKAGE / "_vendor"
WEBSOCKET_CLIENT = "1.9.0"

# What a venv says about itself: where the agent and websocket-client come
# from, and every agent module it can import. Run with -I (no cwd, no
# PYTHONPATH, no user site), as the agent's unit runs it.
PROBE = r"""
import importlib, json, os, pkgutil, sys
import hadash_agent
root = os.path.dirname(hadash_agent.__file__)
modules, failed = [], {}
for info in pkgutil.walk_packages(hadash_agent.__path__, "hadash_agent."):
    name = info.name
    if name.startswith("hadash_agent._vendor") or name == "hadash_agent.__main__":
        continue
    try:
        importlib.import_module(name)
        modules.append(name)
    except Exception as exc:  # report every one, not the first
        failed[name] = f"{type(exc).__name__}: {exc}"
import websocket
print(json.dumps({
    "version": hadash_agent.__version__,
    "agent": root,
    "websocket": os.path.relpath(websocket.__file__, root),
    "websocket_version": websocket.__version__,
    "create_connection": callable(getattr(websocket, "create_connection", None)),
    "modules": sorted(modules),
    "failed": failed,
}))
"""


def _helper():
    path = str(AGENT / "systemd" / "hadash-helper")
    loader = SourceFileLoader("hadash_helper_for_deps", path)
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


def _source(tmp_path: Path) -> Path:
    """The agent as a bundle carries it: a copy, so a build here writes
    nothing into the checkout."""
    source = tmp_path / "bundle" / "agent"
    shutil.copytree(
        AGENT, source,
        ignore=shutil.ignore_patterns("tests", "__pycache__", "*.pyc", "build", "dist", "*.egg-info", ".venv"),
    )
    return source


def _probe(python: Path) -> dict:
    out = subprocess.run([str(python), "-I", "-c", PROBE], capture_output=True, text=True, check=False)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _legacy_install(venv: str, source: str) -> bool:
    """What the helpers already on screens (0.4.0 to 0.4.2) do: a venv with no
    pip, and the `hadash_agent` directory copied into it, nothing else. The
    first update to a new agent is installed by the old helper, so the new
    agent must be complete under this too."""
    if subprocess.run([sys.executable, "-m", "venv", "--without-pip", venv], check=False).returncode:
        return False
    site = subprocess.run(
        [str(Path(venv) / "bin" / "python"), "-I", "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    shutil.copytree(Path(source) / "hadash_agent", Path(site) / "hadash_agent",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    return True


def _agent_imports() -> dict[str, set[str]]:
    """Top-level names the agent's own code imports (absolute imports only)."""
    names: dict[str, set[str]] = {}
    for path in PACKAGE.rglob("*.py"):
        if VENDOR in path.parents:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                found = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                found = [node.module]
            else:
                continue
            for name in found:
                names.setdefault(name.split(".")[0], set()).add(str(path.relative_to(AGENT)))
    return names


def test_the_agent_declares_no_pip_dependencies() -> None:
    """A declared dependency (or an extra install.sh turns on) is one an
    update silently drops: the helper never runs pip."""
    project = tomllib.loads((AGENT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert project.get("dependencies", []) == []
    assert not project.get("optional-dependencies")


def test_every_third_party_import_is_vendored() -> None:
    third_party = {
        name: where for name, where in _agent_imports().items()
        if name not in sys.stdlib_module_names and name != "hadash_agent"
    }
    missing = {
        name: sorted(where) for name, where in third_party.items()
        if not ((VENDOR / name / "__init__.py").is_file() or (VENDOR / f"{name}.py").is_file())
    }
    assert not missing, f"imported but not in hadash_agent/_vendor: {missing}"
    # The one the live link, the keyboard and the kiosk watchdog need.
    assert "websocket" in third_party


def test_the_package_puts_its_vendored_code_first() -> None:
    import hadash_agent

    assert hadash_agent._VENDOR == str(VENDOR)
    assert str(VENDOR) in sys.path


@pytest.mark.parametrize("installer", ["helper", "legacy-helper"])
def test_an_updated_slot_imports_every_runtime_dependency(tmp_path: Path, installer: str) -> None:
    source = _source(tmp_path)
    venv = tmp_path / "slot" / "venv"
    install = _helper()._install_venv if installer == "helper" else _legacy_install
    assert install(str(venv), str(source))
    found = _probe(venv / "bin" / "python")
    assert found["failed"] == {}
    assert Path(found["agent"]).is_relative_to(venv), "the agent came from outside the slot"
    assert found["websocket"] == "_vendor/websocket/__init__.py"
    assert found["websocket_version"] == WEBSOCKET_CLIENT
    assert found["create_connection"]
    assert "hadash_agent.server" in found["modules"] and "hadash_agent.kiosk" in found["modules"]


def test_an_installed_venv_and_an_updated_slot_match(tmp_path: Path) -> None:
    """install.sh's venv (pip, offline, the image build's way) against an OTA
    slot: the same agent modules import, and both run the vendored
    websocket-client. A screen must not behave differently because of how it
    got its agent."""
    # Not a skip: without setuptools this check would quietly stop running
    # (scripts/ci.sh installs it in PY_EXTRAS).
    import setuptools  # noqa: F401
    source = _source(tmp_path)
    wheels = tmp_path / "wheels"
    subprocess.run(
        [sys.executable, "-m", "pip", "wheel", "--quiet", "--no-index", "--no-build-isolation",
         "--no-deps", "-w", str(wheels), str(source)],
        check=True,
    )
    installed = tmp_path / "installed"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(installed)], check=True)
    subprocess.run(
        [sys.executable, "-m", "pip", "--python", str(installed / "bin" / "python"), "install",
         "--quiet", "--no-index", "--no-deps", *map(str, wheels.glob("hadash_agent-*.whl"))],
        check=True,
    )
    slot = tmp_path / "slot" / "venv"
    assert _helper()._install_venv(str(slot), str(source))

    by_pip, by_update = _probe(installed / "bin" / "python"), _probe(slot / "bin" / "python")
    assert by_pip["failed"] == {} and by_update["failed"] == {}
    for key in ("version", "websocket", "websocket_version", "modules"):
        assert by_pip[key] == by_update[key], key
    assert Path(by_pip["agent"]).is_relative_to(installed)
    # The licence travels with the vendored code, however it is installed.
    licences = list(installed.glob("lib/python3*/site-packages/hadash_agent/_vendor/websocket-client.LICENSE"))
    assert licences, "pip left out the vendored code's license (pyproject package-data)"
