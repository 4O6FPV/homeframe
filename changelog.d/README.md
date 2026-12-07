# Changelog fragments

A change a user would notice gets one file here, not a line in
`CHANGELOG.md`. Two branches that each add a file never conflict; two that
each add a line at the top of `## Unreleased` always did.

- **Name:** `changelog.d/<short-name>.md`, lower-case letters, digits and
  hyphens (`grocery-list-sharing.md`). An issue number in the name keeps it
  unique (`138-caldav.md`).
- **Content:** what would have gone under `## Unreleased`: one bullet, or a
  few, each starting with `- `, with continuation lines and sub-bullets
  indented two spaces. No heading, no blank lines, one newline at the end.

```markdown
- **Shared grocery lists (#123):** a list can be shared with another
  household, from the list's menu. Each side sees the other's changes at once.
```

`scripts/changelog.py check` says whether every fragment is well formed (CI
runs it on every change). `scripts/changelog.py assemble` folds the fragments
into `CHANGELOG.md`, in name order, above the lines already under
`## Unreleased`, and deletes them. Maintainers run it when branches come
together and before a release ([docs/RELEASING.md](../docs/RELEASING.md));
a pull request only adds its fragment.
