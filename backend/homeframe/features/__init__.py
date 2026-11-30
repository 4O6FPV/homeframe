"""Features and what they need (docs/ADMIN-UX-PLAN.md §16.2).

`registry.yaml` is the data (written on its own branch, feature-deps); this
package is its consumer:

- `registry`: the loader, typed and validated once per process.
- `detect`: the detector runtime: each dependency's state, from what the
  server already knows (Home Assistant's registry, the connection records,
  the screens), never by installing or configuring anything.
- `gates`: which features are on, the upgrade migration that switches on
  every feature already in use, and the one `enabled()` question the admin
  nav, the runtime and ⌘K all ask.
- `help`: the help articles (docs/help/*.md), listed, read and searched.
"""
