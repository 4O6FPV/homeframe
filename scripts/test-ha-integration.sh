#!/bin/sh
# Run the Home Assistant integration's tests (custom_components/homeframe) in a
# container, with pytest-homeassistant-custom-component (ha_tests/).
#
#   scripts/test-ha-integration.sh            the whole suite
#   scripts/test-ha-integration.sh -k flow    extra pytest arguments
#
# The full python image, not -slim: some of Home Assistant's dependencies build
# from source. The virtualenv is kept in a named volume between runs.
set -eu
REPO=$(cd "$(dirname "$0")/.." && pwd)
VOLUME=${HOMEFRAME_HA_TEST_VOLUME:-homeframe-ha-tests-venv}
docker volume create "$VOLUME" >/dev/null
exec docker run --rm -v "$REPO:/repo:ro" -v "$VOLUME:/venv" -w /repo/ha_tests \
  -e PYTHONDONTWRITEBYTECODE=1 python:3.13 sh -c '
    [ -x /venv/bin/pytest ] || { python -m venv /venv && /venv/bin/pip -q install -r requirements.txt; } || exit 1
    # The conversation component the scoped voice agent is (hassil, the intents),
    # at the versions that Home Assistant release pins in its manifest.
    ha=$(/venv/bin/python -c "import homeassistant, os; print(os.path.dirname(homeassistant.__file__))") || exit 1
    want=$(/venv/bin/python -c "import json, sys; print(\" \".join(json.load(open(sys.argv[1]))[\"requirements\"]))" \
      "$ha/components/conversation/manifest.json") || exit 1
    /venv/bin/pip -q install --disable-pip-version-check $want || exit 1
    /venv/bin/python -m pytest -q -p no:cacheprovider "$@"' sh "$@"
