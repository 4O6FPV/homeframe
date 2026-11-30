# Licence checks

Unit tests for `scripts/third-party-notices.py` (docs/LICENSING.md), run by
`scripts/ci.sh` as the `licences` tools suite whenever a lockfile, a Gradle
build, the licensing/ inventory or any font, sound, image or model changes.
They check the inventory covers every asset in the tree and that the committed
Android snapshot passes the policy; CI's `licences` job checks npm and pip too.
