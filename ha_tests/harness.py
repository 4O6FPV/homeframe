"""The Home Assistant test helpers, from whichever harness is installed.

Home Assistant 2026.11 and later publish their own, `pytest-homeassistant`
(`pytest_homeassistant`), released with each Home Assistant beta and stable.
Every run uses it: requirements.txt pins the current stable release for the
per-push run, and the nightly run takes it from core at the beta or dev image's
revision (scripts/ha-nightly.sh). The older
`pytest-homeassistant-custom-component` still works, to run the suite by hand
against a Home Assistant before 2026.11. Only one may be installed.
"""

from __future__ import annotations

try:
    from pytest_homeassistant.common import MockConfigEntry, async_mock_service
    from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker
except ImportError:
    from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service
    from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

__all__ = ["AiohttpClientMocker", "MockConfigEntry", "async_mock_service"]
