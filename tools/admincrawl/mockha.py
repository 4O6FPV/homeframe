"""The repo's mock Home Assistant (backend/tests/doubles/mock_ha.py) on 127.0.0.1,
for the admin crawl: the same fake houses the backend's integration tests use.

    mockha.py [backend_dir] [default|house] [port]

`default` (8123): the small house the fresh and seeded crawls connect to.
`house`: the realistic multi-area house (`build_house_state`), which the
first-run crawl connects to on its own server.
"""

import asyncio
import sys

sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else "/repo/backend")
from tests.doubles import mock_ha

WHICH = sys.argv[2] if len(sys.argv) > 2 else "default"
PORT = int(sys.argv[3]) if len(sys.argv) > 3 else 8123

_serve = mock_ha.serve
mock_ha.serve = lambda handler, host, port, **kw: _serve(handler, "127.0.0.1", PORT, **kw)


async def main() -> None:
    state = mock_ha.build_house_state() if WHICH == "house" else mock_ha.build_default_state()
    mock = mock_ha.MockHA(state=state)
    await mock.start()
    print(f"mock HA ({WHICH}) on 127.0.0.1:{PORT}", flush=True)
    await asyncio.Event().wait()


asyncio.run(main())
