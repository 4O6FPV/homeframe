"""The agent as the server serves it to a Pi that fetches it (§16.3): one
tarball, built once per agent source, signed, and the small bootstrap that
checks it.

Trust runs one way, from the admin's own signed-in page:

1. The admin shows one line with the bootstrap's SHA-256 in it. The line
   downloads the bootstrap to a fresh temporary file, checks that hash, and
   only then runs it.
2. The bootstrap carries the bundle's SHA-256 and checks the tarball against
   it before unpacking.
3. The bundle carries this server's update key (`agent/update-key.pem`), which
   the install pins as root; every later update must be signed with it
   (`/agent/bundle.tar.gz.sig`, checked by agent/systemd/hadash-helper).

So a Pi runs nothing it was not pinned to, even over plain HTTP on the house
network. The whole trust model is in provision/updatekey.py.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import re
import shlex
import tarfile
import threading
from dataclasses import dataclass
from pathlib import Path

import yaml

from homeframe import __version__
from homeframe.provision.payload import AGENT_DIR, build_tarball
from homeframe.provision.updatekey import public_pem, sign
from homeframe.storage.secrets import SecretStore


@dataclass(frozen=True)
class Bundle:
    data: bytes
    sha256: str
    version: str | None
    #: ed25519 over `data`, 64 bytes, with this server's update key.
    signature: bytes


_lock = threading.Lock()
_cache: dict[tuple[str, float, bytes], Bundle] = {}


def _newest_mtime(source: Path) -> float:
    return max((p.stat().st_mtime for p in source.rglob("*") if p.is_file()), default=0.0)


def _version(source: Path) -> str | None:
    try:
        text = (source / "hadash_agent" / "__init__.py").read_text()
    except OSError:
        return None
    match = re.search(r'^__version__\s*=\s*"([^"]+)"', text, re.MULTILINE)
    return match.group(1) if match else None


def _deterministic(data: bytes) -> bytes:
    """The same source, the same bytes: no build time in the gzip header or
    the entries, so the hash a Pi was pinned to survives a server restart."""
    out = io.BytesIO()
    with (
        tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as src,
        tarfile.open(fileobj=out, mode="w") as dst,
    ):
        for member in sorted(src.getmembers(), key=lambda m: m.name):
            member.mtime = 0
            fileobj = src.extractfile(member) if member.isfile() else None
            dst.addfile(member, fileobj)
    return gzip.compress(out.getvalue(), mtime=0)


def bundle(secrets: SecretStore, source: Path = AGENT_DIR) -> Bundle:
    """The agent tarball (with the update key in it), its hash and signature,
    built on first use and when the source or the key changes."""
    pem = public_pem(secrets)
    key = (str(source), _newest_mtime(source) if source.is_dir() else 0.0, pem)
    with _lock:
        found = _cache.get(key)
        if found is None:
            data = _deterministic(build_tarball(source, extra={"update-key.pem": pem}))
            found = Bundle(
                data, hashlib.sha256(data).hexdigest(), _version(source), sign(secrets, data)
            )
            _cache.clear()
            _cache[key] = found
        return found


_BOOTSTRAP = """#!/bin/bash
# Homeframe: install the screen agent on this Raspberry Pi, then show a
# pairing code on its screen. Served by your own Homeframe server.
set -euo pipefail
SERVER={server}
BUNDLE_SHA256={sha}
if [[ "$(id -u)" -ne 0 ]]; then
  echo "Run it with sudo." >&2
  exit 1
fi
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
echo "==> download"
curl -fsSL --retry 3 -4 "$SERVER/agent/bundle.tar.gz" -o "$work/agent.tar.gz"
echo "$BUNDLE_SHA256  $work/agent.tar.gz" | sha256sum -c --quiet - || {{
  echo "The download does not match what your Homeframe server pinned. Nothing was installed." >&2
  exit 1
}}
tar -xzf "$work/agent.tar.gz" -C "$work"
# Not `exec`: the EXIT trap above must still clean the download up.
bash "$work/agent/install.sh" --url "$SERVER" "$@"
"""


def bootstrap(server_url: str, secrets: SecretStore, source: Path = AGENT_DIR) -> str:
    return _BOOTSTRAP.format(
        server=shlex.quote(server_url), sha=bundle(secrets, source).sha256
    )


def _fetch_and_check(server_url: str, sha: str) -> str:
    """Download the bootstrap to a new temporary file and check its hash; `$f`
    names the file. Nothing runs unless the hash matches."""
    url = shlex.quote(f"{server_url}/agent/install.sh")
    return (
        f'f="$(mktemp)" && curl -fsSL -4 {url} -o "$f"'
        f" && echo '{sha}  '\"$f\" | sha256sum -c --quiet -"
    )


def one_line(server_url: str, secrets: SecretStore, source: Path = AGENT_DIR) -> dict[str, str]:
    """The line to paste on a Pi, and the first-boot lines for a fresh card."""
    script = bootstrap(server_url, secrets, source)
    sha = hashlib.sha256(script.encode()).hexdigest()
    fetch = _fetch_and_check(server_url, sha)
    found = bundle(secrets, source)
    health = shlex.quote(f"{server_url}/healthz")
    # cloud-init `runcmd` for the card's user-data (Raspberry Pi Imager writes
    # that file): wait for the server, then the same line, run as root once on
    # the first boot. Dumped by a YAML writer, so the quoting is right.
    first_boot = yaml.safe_dump(
        {
            "runcmd": [
                ["sh", "-c", f"until curl -fsS -4 -o /dev/null {health}; do sleep 5; done"],
                ["sh", "-c", f'{fetch} && bash "$f" --pair'],
            ]
        },
        # Each command on one line (`- [sh, -c, ...]`), to add under a
        # runcmd: the file may have already.
        default_flow_style=None,
        sort_keys=False,
        width=10_000,
    )
    return {
        "command": f'{fetch} && sudo bash "$f" --pair; rm -f "$f"',
        "first_boot": first_boot,
        "bootstrap_sha256": sha,
        "bundle_sha256": found.sha256,
        "version": found.version or "",
        # The server's own release: the images are release files, tagged with it
        # (the screen software above has its own version numbers).
        "release": __version__,
    }
