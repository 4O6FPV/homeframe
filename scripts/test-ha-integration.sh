#!/bin/sh
# Run the Home Assistant integration's tests (custom_components/homeframe) in a
# container, under Home Assistant's own test harness (pytest-homeassistant, as
# ha_tests/requirements.txt pins it: the current stable Home Assistant).
#
#   scripts/test-ha-integration.sh            the whole suite
#   scripts/test-ha-integration.sh -k flow    extra pytest arguments
#
# First, the pin is compared with the newest stable Home Assistant
# (tools/ci/ha_harness.py check): a warning one release behind, red past that.
#
# The full python image, not -slim: some of Home Assistant's dependencies build
# from source. The virtualenv is kept in a named volume between runs, one
# directory per Python image and requirements.txt, so a new pin gets a new
# virtualenv and a checkout of an older pin still finds its own. Ones unused
# for 30 days are removed.
set -eu
REPO=$(cd "$(dirname "$0")/.." && pwd)
VOLUME=${HOMEFRAME_HA_TEST_VOLUME:-homeframe-ha-tests-venv}
IMAGE=python:3.14
python3 -I "$REPO/tools/ci/ha_harness.py" check "$REPO/ha_tests/requirements.txt"
# "bluetooth": the components installed below changed; a new word, a new virtualenv.
KEY=$( { echo "$IMAGE bluetooth"; cat "$REPO/ha_tests/requirements.txt"; } | sha256sum | cut -c1-16)
docker volume create "$VOLUME" >/dev/null
exec docker run --rm -v "$REPO:/repo:ro" -v "$VOLUME:/venvs" -w /repo/ha_tests \
  -e PYTHONDONTWRITEBYTECODE=1 -e VENV="/venvs/k-$KEY" "$IMAGE" sh -c '
    if [ ! -f "$VENV/.ready" ]; then
      rm -rf "$VENV"
      python -m venv "$VENV" && "$VENV/bin/pip" -q install --disable-pip-version-check -r requirements.txt || exit 1
      # The conversation component the scoped voice agent is (hassil, the intents)
      # and Bluetooth, which the harness patches (habluetooth: left open by pip, a
      # new major broke every test), at the versions that Home Assistant release
      # pins in their manifests.
      ha=$("$VENV/bin/python" -c "import homeassistant, os; print(os.path.dirname(homeassistant.__file__))") || exit 1
      want=$("$VENV/bin/python" -c "import json, sys; print(\" \".join(r for m in sys.argv[1:] for r in json.load(open(m))[\"requirements\"]))" \
        "$ha/components/conversation/manifest.json" "$ha/components/bluetooth/manifest.json") || exit 1
      "$VENV/bin/pip" -q install --disable-pip-version-check $want || exit 1
      touch "$VENV/.ready"
    fi
    touch "$VENV"
    find /venvs -maxdepth 1 -name "k-*" -mtime +30 -exec rm -rf {} + 2>/dev/null || true
    "$VENV/bin/python" -c "import homeassistant.const as c, sys; print(\"Home Assistant\", c.__version__, \"on Python\", sys.version.split()[0])"
    "$VENV/bin/python" -m pytest -q -p no:cacheprovider "$@"' sh "$@"
