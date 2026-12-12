#!/usr/bin/env bash
# Build the Homeframe scheme for the iOS simulator and run its unit tests.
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
  exec ssh "$HF_IOS_SSH" "cd '$dir' && HF_IOS_SIM_ID='${HF_IOS_SIM_ID:-}' HF_IOS_DERIVED='${HF_IOS_DERIVED:-}' scripts/test.sh"
fi

cd "$here"

# The newest iPhone that is available on the newest iOS runtime, by UDID, so a
# runner image that renames or drops a device does not break the job.
pick_simulator() {
  xcrun simctl list devices available | awk '
    /^-- iOS / { ok = 1; ver = $3; next }
    /^-- /     { ok = 0; next }
    ok && /iPhone/ && match($0, /[0-9A-Fa-f]{8}(-[0-9A-Fa-f]{4}){3}-[0-9A-Fa-f]{12}/) {
      id = substr($0, RSTART, RLENGTH)
      split(ver, v, ".")
      key = sprintf("%04d%04d", v[1], v[2] + 0)
      if (key >= best) { best = key; pick = id }   # later lines win a tie
    }
    END { if (pick) print pick }'
}

sim="${HF_IOS_SIM_ID:-}"
[ -n "$sim" ] || sim="$(pick_simulator)"
[ -n "$sim" ] || { echo "No available iPhone simulator (xcrun simctl list devices available)." >&2; exit 1; }
echo "Simulator: $sim"
xcodebuild -version

derived="${HF_IOS_DERIVED:-}"
[ -n "$derived" ] || derived="$(mktemp -d "${TMPDIR:-/tmp}/homeframe-ios.XXXXXX")"

common=(-project Homeframe.xcodeproj -scheme Homeframe -sdk iphonesimulator
  -destination "id=$sim" -derivedDataPath "$derived" CODE_SIGNING_ALLOWED=NO)

xcodebuild "${common[@]}" build
xcodebuild "${common[@]}" test
