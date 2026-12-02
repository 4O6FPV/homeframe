"""The Home Assistant test helpers, from whichever harness is installed.

Home Assistant 2026.11 and later publish their own, `pytest-homeassistant`
(`pytest_homeassistant`), released with each Home Assistant beta and stable;
the nightly run against beta and dev uses it (scripts/ha-nightly.sh). The
older `pytest-homeassistant-custom-component` serves the Home Assistant
releases before it, which requirements.txt installs. Only one may be installed.
"""

from __future__ import annotations

try:
    from pytest_homeassistant.common import MockConfigEntry, async_mock_service
    from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker
except ImportError:
    from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service
    from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

__all__ = ["AiohttpClientMocker", "MockConfigEntry", "async_mock_service"]
