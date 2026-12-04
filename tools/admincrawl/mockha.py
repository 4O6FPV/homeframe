"""The repo's mock Home Assistant (backend/tests/doubles/mock_ha.py) on 127.0.0.1,
for the admin crawl: the same fake houses the backend's integration tests use.

    mockha.py [backend_dir] [default|house] [port]

`default` (8123): the small house the fresh and seeded crawls connect to. Its
AI Task answers a pasted email with made-up proposals, and a made-up
OpenAI-compatible server on 8125 reads the seeded house's school flyer
(house.py `_inbox`), so the household inbox has something to show (#52).
`house`: the realistic multi-area house (`build_house_state`), which the
first-run crawl connects to on its own server.
"""

import asyncio
import json
import sys
from datetime import date, timedelta

sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else "/repo/backend")
from tests.doubles import mock_ha

WHICH = sys.argv[2] if len(sys.argv) > 2 else "default"
PORT = int(sys.argv[3]) if len(sys.argv) > 3 else 8123

_serve = mock_ha.serve
mock_ha.serve = lambda handler, host, port, **kw: _serve(handler, "127.0.0.1", PORT, **kw)


AI_PORT = 8125


def _day(days: int, weekday: int | None = None) -> str:
    day = date.today() + timedelta(days=days)
    if weekday is not None:
        day += timedelta(days=(weekday - day.weekday()) % 7)
    return day.isoformat()


def flyer_answer() -> dict:
    """What the made-up AI reads on the seeded house's school flyer."""
    return {
        "title": "the school flyer",
        "events": [
            {"title": "Spring concert", "date": _day(9, 3), "start_time": "18:30", "end_time": "19:45",
             "location": "School gym", "who": ["Jamie"], "confidence": 0.95,
             "source": "Spring Concert, Thursday 6:30-7:45 PM in the gym"},
            {"title": "Soccer practice", "date": _day(1, 1), "start_time": "17:00", "end_time": "18:00",
             "repeat": "weekly", "repeat_days": ["TU"], "who": ["Jamie"], "confidence": 0.8,
             "source": "Practice every Tuesday at 5"},
        ],
        "tasks": [
            {"title": "Sign the field trip permission slip", "due": _day(4), "list": "shopping",
             "confidence": 0.9, "source": "Return the signed slip by Friday"},
        ],
        "meals": [],
    }


EMAIL_ANSWER = {
    "title": "the potluck email",
    "events": [],
    "tasks": [{"title": "Paper plates", "list": "shopping", "confidence": 0.7, "source": "Bring plates or cups"}],
    "meals": [{"title": "Lasagna for the potluck", "date": _day(5), "slot": "dinner", "confidence": 0.6,
               "source": "Everyone brings a dish"}],
}


async def _ai(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """POST /v1/chat/completions, answered with the flyer's proposals."""
    length = 0
    while (line := await reader.readline()) not in (b"\r\n", b""):
        if line.lower().startswith(b"content-length:"):
            length = int(line.split(b":", 1)[1])
    await reader.readexactly(length)
    body = json.dumps({"choices": [{"message": {"content": json.dumps(flyer_answer())}}]}).encode()
    writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: "
                 + str(len(body)).encode() + b"\r\nConnection: close\r\n\r\n" + body)
    await writer.drain()
    writer.close()


async def main() -> None:
    state = mock_ha.build_house_state() if WHICH == "house" else mock_ha.build_default_state()
    if WHICH != "house":
        state.ai_task_data = EMAIL_ANSWER
        await asyncio.start_server(_ai, "127.0.0.1", AI_PORT)
    mock = mock_ha.MockHA(state=state)
    await mock.start()
    print(f"mock HA ({WHICH}) on 127.0.0.1:{PORT}", flush=True)
    await asyncio.Event().wait()


asyncio.run(main())
