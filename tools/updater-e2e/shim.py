"""TEST ONLY: the updater helper with GitHub and Sigstore played locally.

tools/updater-e2e/run.sh mounts this file into the real updater image
(deploy/updater/Dockerfile, built unchanged) and starts it instead of the
image's own entry point. Nothing of it is in the image, so a production
helper cannot be switched into it. It also refuses to start unless it is
pointed at the e2e repository name and a registry on this machine.

What it changes, and nothing more:

- `fetch`: "GitHub" is two files the run writes (/e2e-release: release.json,
  image-digests.txt), answered only for exactly the addresses the helper asks.
- `run`: `cosign verify` keeps the helper's own arguments, checked here as
  production passes them (the release workflow's identity for that tag), and
  is run against the test key instead, with the tag bound by an annotation
  (`-a tag=vX.Y.Z`, the key-based equivalent of the identity's tag).
- the image name: the run's local registry (`localhost:<port>/e2e/homeframe`)
  in place of `ghcr.io/<owner>/homeframe`.

Everything else (the request, the state, `docker compose`, the data copy and
restore, `.env`, the health wait, the put-back) is helper.py as shipped.
"""

from __future__ import annotations

import contextlib
import importlib.util
import os
import re
import sys
from pathlib import Path

REPOSITORY = "e2e/homeframe-e2e"
RELEASE_DIR = Path("/e2e-release")
PUBLIC_KEY = "/e2e-keys/cosign.pub"


def load_helper():
    spec = importlib.util.spec_from_file_location("helper", "/app/helper.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def main() -> None:
    registry = os.environ.get("E2E_REGISTRY", "")
    if os.environ.get("HOMEFRAME_REPOSITORY") != REPOSITORY or not re.fullmatch(r"localhost:\d{2,5}", registry):
        sys.exit("updater-e2e shim: refusing to start outside the e2e test (repository or registry).")
    helper = load_helper()
    image = f"{registry}/e2e/homeframe"
    helper.image_name = lambda _repository: image
    helper._IMAGE_REF = re.compile(rf"^{re.escape(image)}@sha256:[0-9a-f]{{64}}$")

    latest = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
    download = f"https://github.com/{REPOSITORY}/releases/download/"

    def fetch(url: str, limit: int) -> bytes:
        if url == latest:
            data = (RELEASE_DIR / "release.json").read_bytes()
        elif url.startswith(download) and url.endswith("/image-digests.txt"):
            data = (RELEASE_DIR / "image-digests.txt").read_bytes()
        else:
            raise helper.Refused(f"e2e: no such address {url}")
        if len(data) > limit:
            raise helper.Refused("GitHub's answer is too big.")
        return data

    def run(args: list[str], **kwargs) -> str:
        if args[:2] == ["cosign", "verify"]:
            ref, *rest = args[2:]
            m = re.search(r"/release\\\.yml@refs/tags/v(.+)\$$", rest[1]) if len(rest) == 4 else None
            if not (m and rest[0] == "--certificate-identity-regexp" and rest[2:] == [
                    "--certificate-oidc-issuer", helper.OIDC_ISSUER]):
                raise helper.Refused(f"e2e: cosign called unlike production: {args}")
            tag = "v" + m.group(1).replace("\\", "")
            if rest[1] != helper.identity_regexp(REPOSITORY, tag[1:]):
                raise helper.Refused(f"e2e: identity not for this repository and tag: {rest[1]}")
            args = ["cosign", "verify", "--key", PUBLIC_KEY, "--insecure-ignore-tlog=true",
                    "--allow-insecure-registry", "-a", f"tag={tag}", ref]
        return helper._run(args, **kwargs)

    updates = Path(os.environ.get("HOMEFRAME_UPDATES_DIR", "/updates"))
    with contextlib.suppress(OSError):
        helper.prepare_shared(updates, int(os.environ.get("HOMEFRAME_SERVER_UID", "10001")))
    print(f"updater-e2e shim: helper with {image}, test key {PUBLIC_KEY}", flush=True)
    helper.Helper(
        repository=os.environ["HOMEFRAME_REPOSITORY"],
        updates_dir=updates,
        state_dir=Path(os.environ.get("HOMEFRAME_UPDATER_STATE", "/state")),
        data_dir=Path(os.environ.get("HOMEFRAME_UPDATER_DATA", "/homeframe-data")),
        project_dir=Path(os.environ.get("HOMEFRAME_PROJECT_DIR") or os.getcwd()),
        backup=os.environ.get("HOMEFRAME_UPDATER_BACKUP", "1") != "0",
        run=run,
        fetch=fetch,
    ).forever()


if __name__ == "__main__":
    main()
