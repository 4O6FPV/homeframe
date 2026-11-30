# Versions

Homeframe uses [semantic versioning](https://semver.org): **MAJOR.MINOR.PATCH**.
One number covers everything released together: the server image, the Home
Assistant add-on and integration, the TV and tablet apps, and the screen
software the server installs on Raspberry Pis.

## What each number means

| Change | Example | When |
| --- | --- | --- |
| **PATCH** | 0.4.1 → 0.4.2 | Fixes only. Nothing you set up changes, nothing new to learn. |
| **MINOR** | 0.4.2 → 0.5.0 | New features, new settings, new supported devices. Your setup keeps working as it is; new features start off. |
| **MAJOR** | 1.4.0 → 2.0.0 | Something you set up must change: a removed feature or setting, a newer minimum Home Assistant, an integration service renamed, screens that must be reinstalled. |

**Before 1.0**, as semver allows, a MINOR release (0.4 → 0.5) may also contain
a breaking change. When it does, the release notes start with a **Breaking**
section that says exactly what to do, and the admin says it after the update
too.

## What counts as "breaking"

The public surfaces are:

- the Home Assistant integration's services, entities and events
  (docs/HOME-ASSISTANT.md) and its API (`/api/integration/v1`);
- anything in the data directory: an update migrates it forward by itself,
  never the other way (docs/UPGRADE.md says how to go back a version);
- the screens' protocol: a server never leaves an installed screen, TV app or
  tablet app unable to update itself;
- the minimum versions: Home Assistant (docs/FEATURES.md), Raspberry Pi OS,
  Android;
- shareable `.homeframe` packages (themes, board templates): a newer Homeframe
  opens an older package.

The admin's internal API (`/api/…` other than the integration's) is not public
and can change in any release.

## Where the version lives

The release refuses a tag that does not match all four
([RELEASING.md](RELEASING.md)):

- `backend/homeframe/__init__.py` and `backend/pyproject.toml`;
- `custom_components/homeframe/manifest.json`;
- `addon/config.yaml`.

The TV and tablet apps take theirs from the tag when CI builds them.

## Support

Only the latest release gets fixes, security fixes included
([SECURITY.md](../SECURITY.md)). Updating is one click for the add-on, or
`docker compose pull && docker compose up -d`.
