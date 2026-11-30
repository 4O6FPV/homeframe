"""Third-party code the agent carries inside its own package.

Why here and not as a pip dependency: an over-the-air update (the root
helper, agent/systemd/hadash-helper) builds the new slot's venv offline and
copies in only the `hadash_agent` package; it never runs pip. Anything the
agent needs at runtime has to ride inside this package, or the first update
silently drops it. websocket-client did exactly that on 2026-11-30 (0.4.2):
the agent lost its live link to the server and DevTools until a reinstall.

`hadash_agent/__init__.py` puts this directory on sys.path, so the code
imports `websocket` as usual. Every helper ever shipped copies the whole
package, so this works whichever helper installs the update.

Vendored (pure Python, no compiled parts):

  websocket-client 1.9.0, Apache-2.0 (websocket-client.LICENSE)
    from websocket_client-1.9.0-py3-none-any.whl,
    sha256 af248a825037ef591efbf6ed20cc5faa03d3b47b9e5a2230a529eeee1c1fc3ef,
    less its tests/ and the _wsdump.py command-line tool.

To update it: unpack the new wheel's `websocket/` here the same way, update
this note and the version pinned in tests/test_runtime_deps.py.
"""
