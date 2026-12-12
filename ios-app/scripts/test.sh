#!/usr/bin/env bash
# Build the Homeframe scheme for the iOS simulator and run its unit tests, then
# the same for the Apple TV app (scheme HomeframeTV) on a tvOS simulator. A Mac
# with no tvOS simulator skips the Apple TV half and says so.
# No signing, no account, no extra tools: Xcode 16 or later on a Mac.
# The GitHub workflow (.github/workflows/ios.yml) runs exactly this script.
#
#   ios-app/scripts/test.sh              on a Mac
#   HF_IOS_SSH=user@mac ios-app/scripts/test.sh   from anywhere: copies
#                                         ios-app/ to the Mac and runs it there
#
# Environment (all optional):
#   HF_IOS_SIM_ID     UDID of the simulator to use (default: the newest iPhone
#                     on the newest installed iOS runtime)
#   HF_TVOS_SIM_ID    UDID of the Apple TV simulator to use (default: the
#                     newest Apple TV on the newest installed tvOS runtime)
#   HF_TVOS_SKIP      1 leaves the Apple TV app out
#   HF_IOS_DERIVED    derived data folder (default: a temp folder)
#   HF_IOS_SSH        ssh target of a Mac, used when this machine is not one
#   HF_IOS_REMOTE_DIR folder on that Mac (default: ~/homeframe-build/ios-app)
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

if [ "$(uname -s)" != "Darwin" ]; then
  [ -n "${HF_IOS_SSH:-}" ] || { echo "Not a Mac: set HF_IOS_SSH=user@host to run on one." >&2; exit 2; }
  dir="${HF_IOS_REMOTE_DIR:-homeframe-build/ios-app}"
  # shellcheck disable=SC2029  # the folder is expanded here on purpose
  ssh "$HF_IOS_SSH" "mkdir -p '$dir'"
  rsync -a --delete --exclude build --exclude .build --exclude xcuserdata \
    "$here/" "$HF_IOS_SSH:$dir/"
  # shellcheck disable=SC2029
  exec ssh "$HF_IOS_SSH" "cd '$dir' && HF_IOS_SIM_ID='${HF_IOS_SIM_ID:-}' HF_TVOS_SIM_ID='${HF_TVOS_SIM_ID:-}' HF_TVOS_SKIP='${HF_TVOS_SKIP:-}' HF_IOS_DERIVED='${HF_IOS_DERIVED:-}' scripts/test.sh"
fi

cd "$here"

# The newest device of a kind ("iPhone", "Apple TV") that is available on the
# newest runtime of a system ("iOS", "tvOS"), by UDID, so a runner image that
# renames or drops a device does not break the job.
pick_simulator() {
  xcrun simctl list devices available | awk -v system="$1" -v kind="$2" '
    /^-- / { ok = ($2 == system); ver = $3; next }
    ok && index($0, kind) && match($0, /[0-9A-Fa-f]{8}(-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}/) {
      id = substr($0, RSTART, RLENGTH)
      split(ver, v, ".")
      key = sprintf("%04d%04d", v[1], v[2] + 0)
      if (key >= best) { best = key; pick = id }   # later lines win a tie
    }
    END { if (pick) print pick }'
}

sim="${HF_IOS_SIM_ID:-}"
[ -n "$sim" ] || sim="$(pick_simulator iOS iPhone)"
[ -n "$sim" ] || { echo "No available iPhone simulator (xcrun simctl list devices available)." >&2; exit 1; }
echo "Simulator: $sim"
xcodebuild -version

derived="${HF_IOS_DERIVED:-}"
[ -n "$derived" ] || derived="$(mktemp -d "${TMPDIR:-/tmp}/homeframe-ios.XXXXXX")"

common=(-project Homeframe.xcodeproj -scheme Homeframe -sdk iphonesimulator
  -destination "id=$sim" -derivedDataPath "$derived" CODE_SIGNING_ALLOWED=NO)

xcodebuild "${common[@]}" build
xcodebuild "${common[@]}" test

# The Apple TV app: same project, its own scheme.
if [ "${HF_TVOS_SKIP:-}" = "1" ]; then
  echo "Apple TV app: skipped (HF_TVOS_SKIP=1)."
  exit 0
fi
tv="${HF_TVOS_SIM_ID:-}"
[ -n "$tv" ] || tv="$(pick_simulator tvOS "Apple TV")"
if [ -z "$tv" ]; then
  echo "Apple TV app: skipped, this Mac has no tvOS simulator (xcodebuild -downloadPlatform tvOS adds one)."
  exit 0
fi
echo "Apple TV simulator: $tv"
tvos=(-project Homeframe.xcodeproj -scheme HomeframeTV -sdk appletvsimulator
  -destination "id=$tv" -derivedDataPath "$derived" CODE_SIGNING_ALLOWED=NO)

xcodebuild "${tvos[@]}" build
xcodebuild "${tvos[@]}" test
