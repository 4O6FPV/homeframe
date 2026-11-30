#!/usr/bin/env python3
"""Stage a test build of the screen agent for the admin's "Send a test build".

With nothing staged, "Send a test build" (a screen's Device tab, after "Allow
test builds" under Screen updates) sends the server's own agent, stamped as a
test. This tool stages something else to send instead, to try the update path
on one screen:

    tools/agent-test-build.py                 the agent in this checkout
    tools/agent-test-build.py --broken        one that never starts: the screen
                                              must switch back by itself
    tools/agent-test-build.py --tampered      one whose signature does not match:
                                              the screen must refuse it

It writes <out>/bundle.tar.gz (and, with --tampered, <out>/bundle.tar.gz.sig).
The server signs a staged build with its update key when it sends it, unless a
signature is staged beside it. Put the folder in the server's data directory
as `agent-test`, for example:

    tools/agent-test-build.py --broken --out /tmp/agent-test
    docker cp /tmp/agent-test <container>:/data/agent-test

Remove <data>/agent-test to send the server's own agent again. A staged build
expires (an hour by default, --minutes); the server will not send it after that,
and a screen will not install it.
"""

from __future__ import annotations

import argparse
import io
import os
import secrets
import sys
import tarfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from homeframe.provision.testbuild import LIFE_S, stamp

SKIP = {"__pycache__", ".venv", "venv", ".pytest_cache", "build", "dist", ".git", "tests"}


def agent_tarball(source: Path) -> bytes:
    """The agent source as the server bundles it (provision/payload.py), less
    its tests: an `agent/` tree, owned by root."""

    def keep(entry: tarfile.TarInfo) -> tarfile.TarInfo | None:
        if set(Path(entry.name).parts) & SKIP or entry.name.endswith((".pyc", ".pyo")):
            return None
        entry.uid = entry.gid = 0
        entry.uname = entry.gname = "root"
        return entry

    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as archive:
        archive.add(str(source), arcname="agent", filter=keep)
    return out.getvalue()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    kind = parser.add_mutually_exclusive_group()
    kind.add_argument("--broken", action="store_true", help="a build that never starts")
    kind.add_argument("--tampered", action="store_true", help="a build whose signature does not match")
    parser.add_argument("--agent", type=Path, default=ROOT / "agent", help="the agent source (default: this checkout's)")
    parser.add_argument("--out", type=Path, default=Path("agent-test"), help="where to stage it (default: ./agent-test)")
    parser.add_argument("--minutes", type=int, default=LIFE_S // 60, help="how long it may be sent and installed")
    args = parser.parse_args(argv)

    if not (args.agent / "hadash_agent" / "__init__.py").is_file():
        parser.error(f"{args.agent} is not the agent's source")
    if not 1 <= args.minutes <= 24 * 60:
        parser.error("--minutes is between 1 and 1440")
    data, version = stamp(
        agent_tarball(args.agent), life_s=args.minutes * 60, kind="broken" if args.broken else "normal"
    )
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "bundle.tar.gz").write_bytes(data)
    signature = args.out / "bundle.tar.gz.sig"
    if args.tampered:
        # Not a signature over these bytes by anybody's key: the screen checks
        # it against the key it pinned and must refuse the build.
        signature.write_bytes(secrets.token_bytes(64))
    elif signature.exists():
        os.unlink(signature)
    what = "tampered" if args.tampered else ("broken" if args.broken else "normal")
    print(f"staged {version} ({what}) in {args.out}; expires in {args.minutes} min")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
