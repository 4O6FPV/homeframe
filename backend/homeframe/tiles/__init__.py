"""Custom tiles (#42): a small, safe widget SDK. See docs/CUSTOM-TILES.md.

A custom tile is a package (a manifest, one script, one optional stylesheet)
an admin installs from a file. Its code is treated as hostile: it runs on a
screen in a sandboxed frame with an opaque origin and no network (frame.py),
it is handed only the entities an admin bound to the slots its manifest
declares, and every action it asks for is checked here on the server
(grants.py) against what the admin approved, then against the screen's own
permissions like any other press.

  manifest.py   the manifest format and its checks
  package.py    a package file (zip), its content hash, export
  store.py      installed packages on disk, by id and content hash
  grants.py     what a tile placed on a board may read and do
  frame.py      the document a screen loads into the sandboxed frame
"""
