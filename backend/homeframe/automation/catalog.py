"""Every action, registered by importing the modules that define them
(automation/core.py `run` imports this before it looks one up)."""

from homeframe.automation import (  # noqa: F401
    access,
    board_drafts,
    boards,
    frames,
    lists,
    media,
    messages,
    reads,
    screens,
    tv,
)
