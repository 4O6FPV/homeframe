"""The automation layer: one set of actions behind every way in (docs/AUTOMATION-API.md).

Home Assistant's integration (api/integration.py), the HTTP API and its
webhooks (api/automation.py) and the MCP server (api/mcp.py, automation/mcp.py)
all call `core.run`, so validation, permissions, the safety rules and the
audit trail are written once.
"""
