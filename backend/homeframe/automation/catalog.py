"""Every action, registered by importing the modules that define them
(automation/core.py `run` imports this before it looks one up)."""

from homeframe.automation import boards, frames, lists, messages, reads, screens, tv  # noqa: F401
