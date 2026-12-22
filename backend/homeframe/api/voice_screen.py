"""A wall screen's page about its voice turns (#241, docs/REALTIME-VOICE.md
"One way to talk").

  POST /api/voice/screen/barge-in   the page heard the person talk over Home
                                    Assistant's answer: the wall's agent stops
                                    the answer and starts a new turn

On a wall, Home Assistant's answer is played by the screen's satellite, and
the page decides whether someone talked over it (runtime/ha-voice-turns.js,
the same detector as realtime voice, runtime/barge-in.js). The page has no
line to its own agent, so it tells the server, which tells the agent
(`voice_turn`), which asks the satellite (agent voice.py `barge_in`). Panel
token only (the page's cookie, with its CSRF token); a screen that is not a
wall is refused.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from homeframe.auth.deps import require_csrf
from homeframe.core.logging import get_logger

log = get_logger(__name__)
router = APIRouter(prefix="/api/voice/screen", tags=["voice"])


@router.post("/barge-in")
async def barge_in(request: Request, _csrf: None = Depends(require_csrf)) -> dict:
    from homeframe.api.panels import authenticate_panel_async
    from homeframe.panels.av import is_wall

    ctx = request.app.state.ctx
    panel = await authenticate_panel_async(request, ctx)
    if panel is None:
        raise HTTPException(status_code=401, detail="Not a screen.")
    if not is_wall(panel):
        raise HTTPException(status_code=409, detail="Only a wall screen's agent can do this.")
    sent = ctx.directives.send(panel.id, {"type": "voice_turn", "action": "barge_in"})
    log.info("voice_barge_in", panel=panel.id, reached=bool(sent))
    return {"ok": bool(sent)}
