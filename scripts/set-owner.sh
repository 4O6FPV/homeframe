#!/usr/bin/env bash
# Set the GitHub owner and repository name the published files point at.
#
#   scripts/set-owner.sh <owner> <repo>   rewrite the placeholders below
#   scripts/set-owner.sh --check          list placeholders still in the tree;
#                                         exit 1 if there are any
#   scripts/set-owner.sh --check-listed   list files with a placeholder that are
#                                         neither in FILES nor in EXCLUDE; exit 1
#                                         if there are any (scripts/ci.sh runs it
#                                         on every run: such a file fails the
#                                         publish, which it did three times)
#
# Until the project is published, the files that must name its GitHub home
# carry three placeholders, and this script is the one place that fills them:
#
#   REPLACE_OWNER   the GitHub user or organisation, as written (Some-Org)
#   replace_owner   the same, lower-case: container image names (GHCR) must be
#   REPLACE_REPO    the repository name (homeframe)
#
# The files (FILES below), and what each one carries:
#
#   repository.yaml                         add-on repository url
#   addon/config.yaml                       add-on url, and its image
#                                           ghcr.io/<owner>/homeframe-addon
#   custom_components/homeframe/manifest.json  codeowners, documentation,
#                                           issue_tracker (HACS requires them)
#   README.md                               the clone command
#   docs/INSTALL.md                         the release image name
#   docs/DEMO.md                            the demo image's name
#   docs/guides/*.md                        the live demo's address and the demo image's name
#   agent/systemd/hadash-agent.service      Documentation= on every Pi
#   .github/ISSUE_TEMPLATE/config.yml       the security-report and Discussions links
#   .github/ISSUE_TEMPLATE/feature.yml      the roadmap link
#   docs/ROADMAP.md                         issue links, the feature request form
#   docs/SOURCE-OFFER.md                    where to ask for source (written offer)
#   mkdocs.yml                              the docs site's site_url and repo_url
#                                           (GitHub Pages: <owner>.github.io/<repo>)
#   frontend/admin/components/screen/DeviceImage.tsx
#                                           where Add a screen downloads the
#                                           Pi and mini PC images (releases)
#   backend/homeframe/system/server_update.py  the repository a source build
#                                           checks for new releases
#   backend/homeframe/api/gallery.py        the community gallery's address
#                                           (the docs site's /gallery/)
#                                           Its requests follow no redirect: a Pages
#                                           site moved to a custom domain needs
#                                           that domain here (or HOMEFRAME_GALLERY_URL)
#   deploy/compose.release.yml              the release images, and the
#                                           repository the updater helper trusts
#   tools/media/tour.json                   the live demo's address on the
#                                           filmed tour's closing card
#   tools/media/promo.json                  the same, on the promo's end card
#   docs/COMPETITORS.md                     links to Homeframe's own issues and changelog
#   docs/HARDWARE.md                        the device report form link
#   frontend/admin/components/screen/OwnedDevices.tsx  the same link, in the
#                                           admin's "A device you already own"
#
# The image names are ghcr.io/<owner>/homeframe and .../homeframe-addon
# whatever the repository is called: the release workflow builds them from the
# repository's owner (.github/workflows/release.yml), so they need nothing here
# beyond the add-on's `image:`, which must match it.
#
# Run it once, at publish time, on the tree that will be published (or let
# scripts/make-public-history.sh run it: --owner/--repo). It refuses to run
# twice: with no placeholder left there is nothing to set.

set -euo pipefail
cd "$(dirname "$0")/.."

FILES=(
  repository.yaml
  addon/config.yaml
  custom_components/homeframe/manifest.json
  README.md
  docs/INSTALL.md
  docs/DEMO.md
  docs/guides/best-family-hub.md
  docs/guides/family-uses-home-assistant.md
  docs/guides/index.md
  docs/guides/manage-wall-panels.md
  docs/guides/old-tablets-and-tvs.md
  docs/guides/skylight-hearth-alternative.md
  frontend/demo/fixtures/capture.json
  docs/help/hardware-guide.md
  docs/ROADMAP.md
  docs/ROADMAP-PARITY.md
  docs/COMPETITORS.md
  docs/HARDWARE.md
  agent/systemd/hadash-agent.service
  .github/ISSUE_TEMPLATE/config.yml
  .github/ISSUE_TEMPLATE/feature.yml
  docs/SOURCE-OFFER.md
  mkdocs.yml
  frontend/admin/components/screen/DeviceImage.tsx
  frontend/admin/components/screen/OwnedDevices.tsx
  image/imager/fill_os_list.py
  backend/homeframe/system/server_update.py
  backend/homeframe/api/gallery.py
  deploy/compose.release.yml
  tools/media/tour.json
  tools/media/promo.json
)
TOKENS='REPLACE_OWNER|replace_owner|REPLACE_REPO'
# The files allowed to name the placeholders without being filled: this script
# and the docs and tools that describe them.
EXCLUDE=(
  scripts/set-owner.sh
  scripts/make-public-history.sh
  docs/RELEASING.md
  .github/workflows/release.yml
)

# Files of the tree (tracked, and untracked but not ignored) with a placeholder.
with_tokens() {
  git ls-files -z --cached --others --exclude-standard 2>/dev/null \
    | xargs -0 grep -lIE "$TOKENS" -- 2>/dev/null || true
}

remaining() {
  # Every file in the tree, not only FILES: a placeholder added somewhere new
  # must be found too. EXCLUDE are the only places allowed to name them.
  local f
  git ls-files -z --cached --others --exclude-standard 2>/dev/null \
    | xargs -0 grep -nIE "$TOKENS" -- 2>/dev/null \
    | while IFS= read -r f; do
        case " ${EXCLUDE[*]} " in *" ${f%%:*} "*) continue ;; esac
        printf '%s\n' "$f"
      done || true
}

if [ "${1:-}" = "--check-listed" ]; then
  unlisted=()
  while IFS= read -r f; do
    [ -n "$f" ] || continue
    case " ${FILES[*]} ${EXCLUDE[*]} " in *" $f "*) continue ;; esac
    unlisted+=("$f")
  done < <(with_tokens)
  if [ "${#unlisted[@]}" -gt 0 ]; then
    for f in "${unlisted[@]}"; do
      echo "$f: $(grep -nIoE "$TOKENS" "$f" | head -n 3 | tr '\n' ' ')"
    done
    echo "set-owner: ${#unlisted[@]} file(s) with a publish-time placeholder are not in scripts/set-owner.sh FILES (or EXCLUDE): publishing would stop on them. Add each to FILES (and say what it carries in the list above)." >&2
    exit 1
  fi
  echo "set-owner: every file with a placeholder is listed ($(with_tokens | grep -c . || true) file(s))."
  exit 0
fi

if [ "${1:-}" = "--check" ]; then
  left="$(remaining)"
  if [ -n "$left" ]; then
    echo "$left"
    echo "set-owner: placeholders are still set (run scripts/set-owner.sh <owner> <repo>)." >&2
    exit 1
  fi
  echo "set-owner: no placeholders left."
  exit 0
fi

if [ $# -ne 2 ]; then
  echo "usage: scripts/set-owner.sh <owner> <repo> | --check | --check-listed" >&2
  exit 2
fi
owner="$1"
repo="$2"
# GitHub's rules: owner 1-39 of letters, digits and single hyphens; repo
# letters, digits, '.', '-' and '_'.
if ! [[ "$owner" =~ ^[A-Za-z0-9]([A-Za-z0-9-]{0,37}[A-Za-z0-9])?$ ]]; then
  echo "set-owner: '$owner' is not a GitHub owner name." >&2
  exit 2
fi
if ! [[ "$repo" =~ ^[A-Za-z0-9._-]{1,100}$ ]]; then
  echo "set-owner: '$repo' is not a GitHub repository name." >&2
  exit 2
fi
lower="$(printf '%s' "$owner" | tr '[:upper:]' '[:lower:]')"

changed=0
for f in "${FILES[@]}"; do
  [ -f "$f" ] || { echo "set-owner: $f is missing" >&2; exit 1; }
  if grep -qE "$TOKENS" "$f"; then
    sed -i -e "s/REPLACE_OWNER/$owner/g" -e "s/replace_owner/$lower/g" -e "s/REPLACE_REPO/$repo/g" "$f"
    echo "set: $f"
    changed=$((changed + 1))
  fi
done
if [ "$changed" -eq 0 ]; then
  echo "set-owner: no placeholders in the listed files; already set?" >&2
  exit 1
fi

left="$(remaining)"
if [ -n "$left" ]; then
  echo "$left"
  echo "set-owner: placeholders outside the listed files; add those files to FILES." >&2
  exit 1
fi
echo "set-owner: owner $owner, repository $repo, images ghcr.io/$lower/homeframe(-addon)."
