"""Homeframe — self-hosted, HA-driven dashboard system.

Backend: holds the single upstream Home Assistant WebSocket + credentials
(server-side only), registry sync, service proxy, storage, auth, and serves
the SPA. See docs/ARCHITECTURE.md and docs/REQUIREMENTS.md.
"""

__version__ = "0.3.4"
