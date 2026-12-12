# Releasing

## The first public push

Homeframe was developed in one home before it was published, and its commit
history is full of that home: names, addresses, devices, dated incidents. The
tree has been cleaned of them; the history has not, and rewriting thousands of
commits to match is not worth the risk of missing one. So the first public push
is a **fresh history**: one commit holding the current tree. The private
development history stays in the maintainer's local clone and is never pushed.

`scripts/make-public-history.sh` makes that commit in a new directory, from
any ref, and checks it on the way:

```bash
# 1. Everything green, and nothing private left in the tree.
scripts/gate.sh
scripts/check-private.sh            # must say "clean", not "skipped"

# 2. The tree of <ref>, with the owner filled in, as one commit in a new repo.
scripts/make-public-history.sh --owner <owner> --repo <repo> \
  --author "Name <email>" <ref> ../homeframe-public
cd ../homeframe-public

# 3. A secret scan of that one commit.
docker run --rm -v "$PWD:/repo:ro" zricethezav/gitleaks:v8.21.2 \
  detect -s /repo -c /repo/.gitleaks.toml --redact

# 4. Publish it.
git remote add origin git@github.com:<owner>/<repo>.git
git push origin main
```

Changes are written as changelog fragments (`changelog.d/<name>.md`,
[CONTRIBUTING.md](../CONTRIBUTING.md)) so that branches never conflict in
`CHANGELOG.md`. `scripts/changelog.py assemble` folds them into the
**Unreleased** section: the maintainer runs it after merging a batch of
branches and before a release, and `make-public-history.sh` runs it in the
exported tree, so the published `CHANGELOG.md` is complete either way.

The script refuses, and commits nothing, when the new directory already has
something in it, or when `scripts/check-private.sh` finds a private word in
the exported tree — or cannot run because there is no deny-list (a "skipped"
check proves nothing). It never adds a remote. The new repository has no link
to this one: no other branch, tag or commit can follow the push.

Before step 4, set the `HOMEFRAME_PRIVATE_WORDS` repository secret (one term
per line, the same list as `~/.config/homeframe-private-words`) so CI's
private-words job checks every later change.

## Publish-time placeholders

The owner and the repository's name are decided when it is published, so the
files that must name them carry placeholders, and `scripts/set-owner.sh
<owner> <repo>` is the one place that fills them (`make-public-history.sh
--owner --repo` runs it):

| Placeholder | Means | Where |
| --- | --- | --- |
| `REPLACE_OWNER` | GitHub owner, as written | `repository.yaml` (url), `addon/config.yaml` (url), `custom_components/homeframe/manifest.json` (`codeowners`, `documentation`, `issue_tracker`), `README.md` (clone command), `agent/systemd/hadash-agent.service` (`Documentation=`), `.github/ISSUE_TEMPLATE/config.yml` (security and Discussions links), `mkdocs.yml` (`repo_url`), `frontend/admin/components/screen/DeviceImage.tsx` (the image downloads), `backend/homeframe/system/server_update.py` (`REPOSITORY`, the releases a source build checks), `deploy/compose.release.yml` (the updater helper's `HOMEFRAME_REPOSITORY`), `tools/media/tour.json` (the filmed tour's closing card) |
| `replace_owner` | the same, lower-case (container images must be) | `addon/config.yaml` (`image: ghcr.io/replace_owner/homeframe-addon`), `docs/INSTALL.md` (`ghcr.io/replace_owner/homeframe:latest`), `README.md` and `docs/DEMO.md` (`ghcr.io/replace_owner/homeframe-demo`), `README.md` (the docs site address), `mkdocs.yml` (`site_url: https://replace_owner.github.io/…`), `deploy/compose.release.yml` (the server and updater images), the docs site and live demo addresses (`README.md`, `docs/DEMO.md`, `tools/media/tour.json`, `mkdocs.yml` `site_url`) |
| `REPLACE_REPO` | the repository's name | the same URLs as `REPLACE_OWNER` |

The image names themselves are fixed — `ghcr.io/<owner>/homeframe` and
`ghcr.io/<owner>/homeframe-addon` — and the release workflow takes the owner
from the repository it runs in, so the workflows have no placeholder.
`scripts/set-owner.sh --check` lists any placeholder left anywhere in the
tree; the release workflow runs it and refuses to publish while one is.

## After the first push

Either develop in the public repository from then on, or keep working in the
private clone and bring changes across as patches, never as history:

```bash
# in the private clone: the changes since the last published commit
git diff <last-published> <branch> --binary > ../changes.patch
# in the public repository
git apply ../changes.patch && scripts/check-private.sh && git add -A && git commit -m "…"
```

Never fetch, merge or push between the two repositories: one shared commit
would bring the private history with it.

## Dependency updates

Dependabot runs on the public repository (`.github/dependabot.yml`): security
updates as soon as an advisory lands, version updates once a week, grouped per
ecosystem. Never merge its pull requests on GitHub: the next publish from the
private source would undo them. Instead:

1. Read each pull request's diff: the package, the versions and the advisory.
2. Make the same bump in the private source, on a branch (for npm,
   `npm install --package-lock-only` in a `node:22` container, so the lockfile
   changes only what the pull request changes), and run `scripts/ci.sh`.
   Regenerate `THIRD_PARTY_NOTICES` if the license check asks for it.
3. Deploy and publish as usual.
4. Close each pull request with a comment: "Applied in <public commit>; this
   repository is published from a private source, so we apply updates there."

A major version bump in a pull request is a hint, not an instruction: take the
smallest version that fixes the advisory, and say so when closing.

## Releases after the first push

A release is made on a branch, `release-X.Y.Z`, and `main` gets its commit
only once the images exist. Home Assistant reads `addon/config.yaml` on `main`
and offers the add-on update at once; the Supervisor then pulls
`<image>:<version>`. A version set on `main` before the release workflow has
pushed that image is an update that fails for everybody until it has.

1. On a branch `release-X.Y.Z` cut from a green `main`, set the version,
   without the `v`, in all four places — the release refuses a tag they do
   not all match:
   - `backend/homeframe/__init__.py` (`__version__`) and `backend/pyproject.toml`
   - `custom_components/homeframe/manifest.json` (`version`: HACS offers the
     GitHub release by its tag, and Home Assistant reads the manifest)
   - `addon/config.yaml` (`version`: the Supervisor pulls `<image>:<version>`)
2. Run `scripts/changelog.py assemble`: it folds the changelog fragments
   (`changelog.d/*.md`, one per change) into **Unreleased** and deletes them.
   Then add a `## [X.Y.Z]` section to `CHANGELOG.md`. It becomes the release's
   notes, and the release refuses a tag without one. A release that fixes a
   security problem lists those fixes under a `### Security` heading: the
   admin marks it, and an install set to "Install security fixes" with the
   updater helper takes a PATCH release that has one by itself
   (backend/homeframe/system/server_update.py).
3. Push the branch (`git push origin release-X.Y.Z`) and wait for CI on it:
   CI runs on every branch, and this commit is the one that gets the tag.
4. Tag that commit and push the tag:
   `git tag vX.Y.Z release-X.Y.Z && git push origin vX.Y.Z`. The release and
   images workflows build from the tag. Nothing else is pushed to `main`
   until step 5: it must still fast-forward.
5. When both images exist, move `main` to the tagged commit and delete the
   branch:

   ```bash
   docker manifest inspect ghcr.io/<owner>/homeframe:X.Y.Z > /dev/null
   docker manifest inspect ghcr.io/<owner>/homeframe-addon:X.Y.Z > /dev/null
   git push origin vX.Y.Z^{commit}:refs/heads/main     # a fast-forward, or it is refused
   git push origin --delete release-X.Y.Z
   ```

Two workflows run on `main` only, so they run at step 5, not at the tag: the
docs site (`docs.yml`) and CodeQL (`codeql.yml`; its weekly run and pull
requests to `main` cover the time between). HACS offers the integration from
the GitHub release, by its tag, and does not wait for `main`.

`.github/workflows/release.yml`, on the tag:

- **preflight**: the versions, the changelog section, no placeholder left, and
  the add-on's `image:` naming the image this repository publishes;
- **tv-app**: the TV app and the tablet app, unit-tested and built signed with
  the release key;
- **image**: the server image for x86-64 and ARM (`linux/amd64`,
  `linux/arm64`) with both APKs inside, pushed as
  `ghcr.io/<owner>/homeframe:<version>`, `:vX.Y.Z` and `:latest`; and the
  add-on's image (the Dockerfile's `addon` stage) for the same two, as
  `ghcr.io/<owner>/homeframe-addon:<version>`; and the optional updater
  helper (`deploy/updater/Dockerfile`) as `ghcr.io/<owner>/homeframe-updater`.
  `image-digests.txt` lists each image's digest: the helper installs the
  server image by the digest on its line, after `cosign verify` for that tag. Both are single multi-arch
  images: Docker, and the Supervisor through it, picks the architecture;
  Every image carries build provenance and an SBOM, and is signed by digest
  with Sigstore (cosign, keyless: the signature names this repository's
  release workflow; there is no signing key to keep);
- **publish**: the GitHub release, with the changelog section as its notes,
  the two APKs, the integration as a zip (for a manual install),
  `THIRD_PARTY_NOTICES.md`, the images' digests, and `SHA256SUMS.txt` with its
  Sigstore bundle.

`.github/workflows/images.yml` runs on the same tag, builds the install images
and attaches them once the release exists, each with its `.sha256` and its
`.sig` (the image-signing key, below), plus `homeframe-images.pub.pem`:

| File | What it is | Its package list |
| --- | --- | --- |
| `homeframe-pi-arm64.img.xz` (and the Raspberry Pi Imager list: `os_list_homeframe.json`, `os_sublist_homeframe.json`, `homeframe.rpi-imager-manifest`, `homeframe-icon.svg`) | The Raspberry Pi image (`image/pi/build.sh`) | `pi-arm64-packages.txt` |
| `homeframe-pc-amd64.iso` | The mini PC image: the setup stick, a live system that starts into Homeframe's own setup screens and installs from itself (`image/pc/build-live.sh`). The admin's **Add a screen** and the help link to this name. | `pc-amd64-packages.txt` |
| `homeframe-pc-amd64-text.iso` | The fallback for a PC the setup stick cannot start: Debian's installer with our answers, installing over the network (`image/pc/build.sh`) | `pc-amd64-text-packages.txt` |

The setup stick is built from one day of Debian's archive, named in
`image/pc/live/snapshot` (snapshot.debian.org at that time): the tag builds
the same packages whenever the workflow runs, and a rebuilt release does not
quietly pick up newer ones. Move the day forward before a release to take in
Debian's security updates; the file says how. The Docker image the build runs
in (`debian:trixie`) and its tools are not pinned, so two builds carry the
same packages but are not the same bytes. The mini PC job needs about 10 GB of
disk and 15 to 30 minutes on a hosted runner (its limit is two hours); the
Raspberry Pi job about 15 GB and one to three hours.

### Verifying a release

```bash
# the downloads
cosign verify-blob SHA256SUMS.txt --bundle SHA256SUMS.txt.sigstore.json \
  --certificate-identity-regexp '^https://github.com/<owner>/<repo>/\.github/workflows/release\.yml@' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
sha256sum -c SHA256SUMS.txt --ignore-missing
# an image
cosign verify ghcr.io/<owner>/homeframe:<version> \
  --certificate-identity-regexp '^https://github.com/<owner>/<repo>/\.github/workflows/release\.yml@' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com
```

The docs site (`mkdocs.yml`, docs/ and docs/help) is published to GitHub
Pages by `.github/workflows/docs.yml` on every push to main that touches the
docs; once, set Settings → Pages → Source to **GitHub Actions**. Build it
locally with `pip install -r docs/requirements.txt && mkdocs build --strict`.

After the first release, make the GHCR packages public (`homeframe`,
`homeframe-addon`, `homeframe-demo`, `homeframe-updater`; GitHub → Packages →
each package → Package settings → Change visibility): a new package is
private, and Home Assistant, `docker compose pull` and the README's demo
command cannot read it. The release workflow's **public-images** job checks
this on every tag by asking the registry signed out, and so does
`scripts/check-public-images.sh <owner> X.Y.Z` on any machine.

### Signing keys: who holds what

Four things are signed. Only two of them need a key a maintainer keeps:

| What is signed | Key | Held by | Where it lives |
| --- | --- | --- | --- |
| Container images, `SHA256SUMS.txt` | none: Sigstore keyless | GitHub's OIDC identity for `release.yml` | nowhere (there is no key) |
| Pi and mini-PC install images (`.sig` beside each) | **image-signing key**, ed25519 | the maintainers | the secret `HOMEFRAME_IMAGE_SIGNING_KEY`, plus an offline backup |
| TV and tablet apps (APKs) | **app release key**, a Java keystore | the maintainers | four `TV_*` secrets (below), plus an offline backup |
| Screen software updates (the agent bundle a screen installs over the air) | **update key**, ed25519 | each Homeframe server, for its own screens | that server's encrypted secret store (`provision.update_key`) |

**The update key is not a release key.** Every Homeframe server makes its own
the first time it is needed (`backend/homeframe/provision/updatekey.py`) and
signs the screen software it serves with it; a screen pins that key when it is
set up and installs only what that key signed, from that server. The project
never holds one, nothing in a release is signed with one, and there is nothing
to create or store for it here. A server proves the same key when a screen
looks for it at a new address (`/agent/identity-proof`), which is how screens
follow a server whose IP address changed.

#### Creating the image-signing key (once)

On a trusted machine, not a CI runner, and never inside the repository:

```bash
umask 077
openssl genpkey -algorithm ed25519 -out homeframe-images.key.pem
openssl pkey -in homeframe-images.key.pem -pubout -out homeframe-images.pub.pem
# its fingerprint, to publish (below)
openssl pkey -pubin -in homeframe-images.pub.pem -outform DER | sha256sum
# into the repository's Actions secrets (needs the gh CLI and admin on the repo)
gh secret set HOMEFRAME_IMAGE_SIGNING_KEY < homeframe-images.key.pem
```

Then:

1. Keep the private key **offline in two places** (for example, an encrypted
   USB stick and a password manager's file vault), each readable by at least
   two maintainers. A GitHub secret cannot be read back: without a backup, a
   lost repository or a mistaken delete means a new key.
2. Delete every other copy: `shred -u homeframe-images.key.pem` on the
   machine that made it.
3. Publish the **fingerprint** outside the release it protects: in
   `docs/help/images.md` and the README. A user compares
   the `homeframe-images.pub.pem` attached to a release with it; a key that
   only travels with the release would prove nothing about the release.
4. A tagged release fails if the secret is missing or is not an ed25519 key
   (`image/sign.sh`), so nothing unsigned is published.

#### Rotating the image-signing key

- **Planned** (every two years, or when a maintainer with access leaves):
  make the new key as above. Sign a short statement naming the new key's
  fingerprint with the *old* key:

  ```bash
  printf 'Homeframe image-signing key from vX.Y.Z: sha256 %s\n' "<new fingerprint>" > key-rotation.txt
  openssl pkeyutl -sign -inkey homeframe-images.key.pem -rawin \
    -in key-rotation.txt -out key-rotation.txt.sig     # the OLD key
  ```

  Attach both files to the first release signed with the new key, replace the
  secret (`gh secret set` again), update the published fingerprint and say so
  in the release notes. Keep the old key's backup until that release is out,
  then destroy it.
- **Compromised or lost**: delete the secret at once, make a new key, publish
  the new fingerprint with a security advisory (GitHub → Security →
  Advisories) that names the last release signed with the old key, and rebuild
  the images of the current release so they carry the new signature. There is
  no statement signed by the old key in this case: users re-check the
  fingerprint from the docs.

Screens already set up are not affected either way: the image key is only for
checking a download before it is written to a card. Once adopted, a screen
trusts its own server's update key, never the image key.

#### The update key, when a server loses it or should change it

A screen refuses an update signed by any other key, and an update can never
change the pinned key: that is what stops anybody else updating it. So a
server whose data directory is lost (or restored from a backup without its
secret store) makes a new key, and its screens say "the download was not
signed by your Homeframe server". The fix is the same as for a planned
change: reinstall each screen from the admin (Screens, the screen, Device,
Reinstall), which pins the new key. Restoring a backup that includes the
secret store keeps the old key and needs nothing.

#### What users verify

- **An install image**, before writing it: `sha256sum -c` with the `.sha256`,
  then the signature with `homeframe-images.pub.pem`, after comparing that
  key's fingerprint with the published one (docs/help/images.md).
- **A release's downloads and container images**: `cosign verify-blob` and
  `cosign verify` (above). No key to compare: the certificate names this
  repository's release workflow.
- **The apps**: Android checks the APK signature on every update against the
  one installed; a user compares the signing certificate only on a first
  install from outside the server (`apksigner verify --print-certs`).
- **Screen software updates**: nothing by hand. The screen checks every update
  against its server's key, and its server's identity against the same key
  (`agent/systemd/hadash-helper`); Activity says when one was refused.

### The app release key

The TV and tablet apps are signed with one release key, which never goes in
the repository (`*.jks`, `*.keystore`, `*.lineage`, `tv-app/keystore.properties`
and `signing.properties` are git-ignored). Since the key rotation (below) it is
`homeframe-signing.jks` (certificate `CN=Homeframe, O=Homeframe`). The workflow
takes it from four repository secrets (Settings → Secrets and variables →
Actions):

| Secret | Value |
| --- | --- |
| `TV_KEYSTORE_BASE64` | the keystore file, base64-encoded |
| `TV_KEYSTORE_PASSWORD` | the keystore's password |
| `TV_KEY_ALIAS` | the key's alias in it (`homeframe`) |
| `TV_KEY_PASSWORD` | the key's password (the same as the store's: PKCS12) |

and, optionally, the repository **variable** (not a secret: every APK shows it)
`TV_SIGNING_CERT_SHA256`, the certificate's SHA-256 in lower-case hex, which
the release checks each APK against. Set them from the key machine; the values
go through stdin, never a command line or the terminal:

```bash
K=~/homeframe-keys; R=homeframe/homeframe
base64 -w0 $K/homeframe-signing.jks | gh secret set TV_KEYSTORE_BASE64 -R $R
sed -n 's/^storePassword=//p' $K/signing.properties | tr -d '\n' | gh secret set TV_KEYSTORE_PASSWORD -R $R
printf homeframe | gh secret set TV_KEY_ALIAS -R $R
sed -n 's/^keyPassword=//p' $K/signing.properties | tr -d '\n' | gh secret set TV_KEY_PASSWORD -R $R
gh variable set TV_SIGNING_CERT_SHA256 -R $R --body <the SHA-256 rotate-key.sh printed>
```

The workflow writes them to a temporary `keystore.properties` and keystore for
the build and deletes both afterwards. Without them the release stops before
publishing anything. Android refuses to update an app to one signed by a
different key, so every release must use this key. Keep a backup of the
keystore outside GitHub: a secret cannot be read back.

**No lineage in a release.** A published APK carries the release key alone,
and the release fails if one carries a signing lineage: a lineage holds the
earlier key's certificate, which is exactly what the rotation took out of
public view. Nothing published was ever signed with the earlier key, so no
public install needs the lineage.

#### Rotating the app key

The first key (`homeframe-release.jks`) has a certificate naming the
maintainer's private setup. Before the first public release it was replaced by
`homeframe-signing.jks`, using APK Signature Scheme v3 key rotation: the old key
signs a *lineage* that hands its apps over to the new key, so the apps already
installed on the maintainer's own TVs and tablets update to new-key builds
without a reinstall and keep their data. The apps need Android 11 (minSdk 30);
rotation works from Android 9.

1. **Make the new key and the lineage** (once, on the machine with the old key;
   it only reads the old key):

   ```bash
   tools/signing/rotate-key.sh --backup <a second, backed-up directory>
   ```

   It writes `homeframe-signing.jks`, `homeframe-signing.lineage` and
   `signing.properties` (passwords generated into it, or typed with `--ask`;
   never printed) next to the old key in `~/homeframe-keys`, all mode 600, checks
   the lineage (two certificates, the old one granting installed data, shared
   UID, permissions and auth, but no rollback), checks the old key's files are
   unchanged, and writes a tar of all of them to the backup directory. Copy that
   tar offline too.
2. **Move every existing install over**, with builds that carry the lineage:
   `tv-app/scripts/build.sh` and `build-tablet.sh` use `signing.properties` once
   it exists, and `scripts/sign-apk.sh` signs the APK again with the new key
   and the lineage (v3, rotation from API 28; apksigner's default would put the
   rotation in a v3.1 block that only Android 13 reads, and the Android 11
   Shields would stay on the old key). Deploy that build to every TV and tablet
   as usual. After it, each install's signer is the new key, and any build
   signed by the new key alone (a GitHub release, Google Play) updates it.
   An install still on the old key refuses a new-key build without the lineage
   (`INSTALL_FAILED_UPDATE_INCOMPATIBLE`): give it a lineage build first.
3. **The secrets** (above): the new key, never the lineage.
4. **Google Play**: the new key is the app-signing key (docs/store/README.md,
   "Signing").
5. Keep the old key and the lineage backed up (offline is fine): a lost
   lineage can only be made again with the old key, and a later rotation
   extends this lineage (`apksigner rotate --in homeframe-signing.lineage`,
   signed by the current key). The lineage refuses the old key rollback, so an
   APK signed by the old key alone can no longer update a rotated install.

### Other secrets

| Secret | Used by | Without it |
| --- | --- | --- |
| `HOMEFRAME_PRIVATE_WORDS` | CI's private-words job | the job says it skipped |

`GITHUB_TOKEN` (automatic) pushes the images and makes the release.

## The Home Assistant add-on and integration

`repository.yaml` and `addon/` make this repository a Home Assistant add-on
repository, and `custom_components/homeframe/` with `hacs.json` a HACS custom
repository for the integration (docs/HOME-ASSISTANT.md). Both follow the
release's version (above). CI checks them as Home Assistant does: `hassfest`,
HACS's validation action and the add-on linter, plus the integration's own
tests (`scripts/test-ha-integration.sh`).

Getting into the Marketplace's default list (hacs/default) needs a full
GitHub release, the repository's description and topics (set on GitHub), and
passing hassfest and HACS runs with no check ignored. No home-assistant/brands
pull request is needed: since Home Assistant 2026.3 the integration's own
`brand/` folder is the brand, and the brands site reads it from the latest
release. The submission itself is in docs/HOME-ASSISTANT.md.

## Release checklist

Copy this into the release's tracking issue and tick it off. A release is cut
from `main` when CI on that commit is green, on a branch `release-X.Y.Z`;
`main` itself does not move until the images exist (above).

**Before the tag**

- [ ] `main` is green in CI, including the private-words and secret-scan jobs,
      and `release-X.Y.Z` is cut from that commit. The changelog and version
      commits below go to the branch, not to `main`.
- [ ] `scripts/changelog.py assemble` has run (`scripts/changelog.py check
      --assembled` passes: no fragment is left in `changelog.d/`).
- [ ] Everything under **Unreleased** in `CHANGELOG.md` is moved to a new
      `## [X.Y.Z]` section. Breaking changes come first, under **Breaking**,
      each with what to do ([VERSIONING.md](VERSIONING.md)).
- [ ] The version is set in all four places (above), on `release-X.Y.Z`.
- [ ] Docs match the release: new settings and features have a help article,
      changed admin wording is changed in `docs/` too, screenshots still match.
- [ ] Anything still beta is labeled beta, in the admin and in
      [HARDWARE.md](HARDWARE.md).
- [ ] Upgrade tested from the previous release with real data: the data
      directory migrates, screens reconnect, a Pi takes the signed update and
      a TV and a tablet take the new app.
- [ ] Fresh install tested from the published docs: the demo image, Docker
      Compose, and the add-on on a clean Home Assistant OS.
- [ ] The mini PC image starts and installs. Move `image/pc/live/snapshot` to
      a recent day if Debian has published security updates since it was set,
      then build both ISOs from the commit to be tagged
      (`image/pc/build-live.sh`, `image/pc/build.sh`) and run the setup stick
      in the VM driver: `image/pc/test-vm-live.sh live
      out/homeframe-pc-amd64.iso`, then `shot`, `click` and `key` through the
      start menu, the splash, Welcome, Network (skip), Disk, the erase
      confirmation and "Homeframe is installed"; `test-vm-live.sh boot` must
      then start the screen from the disk: "Plug in a network cable", as the
      VM has no network. For the pairing code the screen needs a Homeframe to
      ask: start a server with no data in a container on a Docker network of
      its own, `NET=user HF_TEST_NETWORK=<that network> test-vm-live.sh
      boot`, then "Type the address instead" and the server's address there.
      Once with the default UEFI,
      once with `FIRMWARE=secure` (Secure Boot) and once with `FIRMWARE=bios`.
      When the setup's language or keyboard code changed
      (`image/pc/live/setup/hf_locale.py`, `hf-install.sh`), with a TEST build
      (`HF_TEST=1`, for its shell and its pretend Wi-Fi): on Welcome choose
      a keyboard layout, `test-vm-live.sh sh 'sh
      /usr/lib/homeframe-setup/test-wifi.sh'` (the VM has no Wi-Fi card
      until then), "My network is not listed", type `z` and `y` into the
      name with `key` (German swaps them), go back, install, and read
      `/etc/systemd/system/hadash-kiosk.service.d/30-homeframe-setup.conf` and
      `/etc/default/keyboard` on the installed disk (`sh`, with the disk's
      third partition mounted read-only, before the restart). After `boot`,
      `z` and `y` swap in "Type the address instead" too, and at the login
      prompt of `key ctrl-alt-f2`.
      On this machine only, never on the CI runner; `test-vm-live.sh stop`
      when done. When `image/pc/files` or `image/pc/build.sh` changed, install
      the text installer too (`image/pc/test-vm.sh`; `test-vm.sh stop` when done),
      and start it once with
      `HF_VM_NET=nodhcp` and once with `HF_VM_NET=offline`: each must stop at
      Homeframe's own message ("Your network did not give this PC an
      address", "This PC cannot reach the internet"), never at Debian's
      "Network autoconfiguration failed" or "Bad archive mirror". The
      installer has no serial log: `shot`, and `key alt-f2` for its shell.
      `HF_VM_NET=static` (no DHCP, a router with internet at 10.0.2.2) takes
      "Type the network settings by hand" through a whole install: address
      `10.0.2.50/24`, router `10.0.2.2`, name server `1.1.1.1`.
      `test-vm.sh boot` shows the installed screen "Looking for Homeframe";
      the pairing code as above (`HF_TEST_NETWORK`).
- [ ] When `deploy/updater`, `backend/homeframe/system/helper.py` or
      `deploy/compose.release.yml` changed: `tools/updater-e2e/run.sh` is green
      (the real updater image and release compose file: update, rollback, a
      broken release put back, a wrongly signed one refused; ~10 minutes,
      `E2E_RUNNER=user@host` runs it on the CI runner). Not part of CI.

- [ ] The signing secrets are present (`gh secret list`: `HOMEFRAME_IMAGE_SIGNING_KEY`
      and the four `TV_*`, holding `homeframe-signing.jks`, with the variable
      `TV_SIGNING_CERT_SHA256` set), and the published image-key fingerprint matches the
      key that will sign (a rotation follows "Rotating the image-signing key").

- [ ] `release-X.Y.Z` is pushed and green in CI at the commit to be tagged.

**Tag and watch**

- [ ] `git tag vX.Y.Z release-X.Y.Z && git push origin vX.Y.Z`. Nothing is
      pushed to `main` from here until it is moved (below).
- [ ] The release workflow is green: preflight, signed apps, images, release.
- [ ] The GitHub release has the notes, both APKs and `SHA256SUMS.txt`.
- [ ] The images workflow attached every install image: the Raspberry Pi
      image and its Imager list, `homeframe-pc-amd64.iso` (the setup stick)
      and `homeframe-pc-amd64-text.iso` (the text installer), each with its
      `.sha256` and `.sig`, the three `*-packages.txt` lists and
      `homeframe-images.pub.pem`.
- [ ] The published `homeframe-pc-amd64.iso` is the one that was tried: its
      `pc-amd64-packages.txt` matches the local build's (the same pinned day),
      and it starts in the VM driver to the Welcome screen.

**After the workflow**

- [ ] `docker manifest inspect ghcr.io/<owner>/homeframe:X.Y.Z` and
      `…/homeframe-addon:X.Y.Z` both answer. Only then:
      `git push origin vX.Y.Z^{commit}:refs/heads/main` (a fast-forward), and
      `git push origin --delete release-X.Y.Z`.
- [ ] CI, CodeQL and the docs workflow are green on `main` at the tagged
      commit.
- [ ] The workflow's **public-images** job is green, or
      `scripts/check-public-images.sh <owner> X.Y.Z` passes: the server,
      add-on, demo and updater images all answer while signed out of GitHub
      (the packages are public).
- [ ] `docker pull ghcr.io/<owner>/homeframe:X.Y.Z` and `…-addon:X.Y.Z` work
      while signed out of GitHub, on amd64 and arm64.
- [ ] Home Assistant offers the add-on update (Settings → Apps → Homeframe;
      **Check for updates** in the app store's ⋮ menu).
- [ ] HACS offers the integration update.
- [ ] The docs site redeployed and shows the new version.
- [ ] Announce: GitHub Discussions (Announcements), and the community threads
      for a minor or major release.

**If it goes wrong**

- A release workflow that fails before `main` has moved has reached nobody
  through Home Assistant: leave `main` where it is, and make the PATCH release
  on a new branch cut from the failed one, so `main` takes both when it moves.
- A broken release is fixed forward with a PATCH release; a tag is never
  moved or reused. If the images are broken, re-point `:latest` at the last
  good version
  (`docker buildx imagetools create -t ghcr.io/<owner>/homeframe:latest ghcr.io/<owner>/homeframe:<good>`)
  until the fix is out, and say so in the release notes.
