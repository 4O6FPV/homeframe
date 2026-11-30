"""The repo's mock Home Assistant (backend/tests/doubles/mock_ha.py) on 127.0.0.1:8123,
for the admin crawl: the same fake house the backend's integration tests use."""

import asyncio
import sys

sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else "/repo/backend")
from tests.doubles import mock_ha

_serve = mock_ha.serve
mock_ha.serve = lambda handler, host, port, **kw: _serve(handler, "127.0.0.1", 8123, **kw)


async def main() -> None:
    mock = mock_ha.MockHA(state=mock_ha.build_default_state())
    await mock.start()
    print("mock HA on 127.0.0.1:8123", flush=True)
    await asyncio.Event().wait()


asyncio.run(main())
