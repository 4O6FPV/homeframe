# Homeframe — NFR-8.
#
# Three stages so the runtime image carries no build toolchain: argon2-cffi and
# the websockets speedups compile C extensions, and shipping gcc (or Node) to
# production is both weight and attack surface.
#
# The panel runtime is built here rather than committed, so a clean checkout
# plus `docker compose up` yields a working system — the M0 gate's first line —
# without anyone having to remember to run `npm run build` first.

FROM node:22-slim AS frontend

WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
# `npm ci` for a reproducible install from the lockfile. Playwright's browser
# download is skipped: this stage builds the bundle, it does not run e2e.
ENV PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD=1
RUN npm ci --no-audit --no-fund

COPY frontend/ ./
# What the admin's language page counts translations from, beside the catalogs
# (frontend/tools/i18n-languages.js, at the repository's root: /): the apps'
# strings and the e-ink faces' words. Without them those columns read "not measured".
COPY tv-app/app/src/main/res/ /tv-app/app/src/main/res/
COPY tv-app/tablet/src/main/res/ /tv-app/tablet/src/main/res/
COPY backend/homeframe/eink/words.py /backend/homeframe/eink/words.py
# Both bundles. `build:runtime` alone produces a working panel and a 404 on
# /admin — which is exactly the kind of thing that only shows up the first time
# someone actually deploys, because every test here builds them separately.
# The budget check reads both outputs (the screens' and the admin's), so it runs last.
RUN npm run build:runtime \
    && npm run build:admin \
    && node scripts/check-bundle-budget.mjs


FROM python:3.13-slim AS builder

ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY backend/pyproject.toml backend/requirements.lock ./
COPY backend/homeframe ./homeframe

# The lock first, then the package with `--no-deps`: the image resolves to
# the set the running container was tested with (backend/requirements.lock),
# not to whatever pip finds on the day. `--no-deps` checks nothing, so `pip
# check` is what makes a floor bumped in pyproject.toml without regenerating
# the lock fail the build instead of shipping a mismatch.
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --upgrade pip \
    && /opt/venv/bin/pip install -r requirements.lock \
    && /opt/venv/bin/pip install --no-deps . \
    && /opt/venv/bin/pip check


FROM python:3.13-slim AS runtime

# Which commit this image was built from, readable off the image itself:
#   docker image inspect homeframe-local/server:latest --format '{{index .Config.Labels "org.opencontainers.image.revision"}}'
# deploy/build.sh passes the sha and refuses to tag an image whose label
# disagrees. The base images above are pinned by tag, not digest: pinning
# by digest needs the digests, which are only known once the images are
# pulled, and this host has never pulled them separately from a build.
ARG HOMEFRAME_BUILD_SHA=unknown
LABEL org.opencontainers.image.revision=$HOMEFRAME_BUILD_SHA
# A release image says what it is (release.yml): its name, so the update
# centre knows this is a published image and not a local build, and the
# GitHub repository whose releases it checks (system/server_update.py). A
# local build leaves both empty.
ARG HOMEFRAME_RELEASE_IMAGE=
ARG HOMEFRAME_REPOSITORY=
ENV HOMEFRAME_IMAGE=$HOMEFRAME_RELEASE_IMAGE \
    HOMEFRAME_REPOSITORY=$HOMEFRAME_REPOSITORY

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH" \
    HOMEFRAME_DATA_DIR=/data \
    HOMEFRAME_RUNTIME_DIR=/app/web/runtime \
    ADB_VENDOR_KEYS=/data/tv/android/adbkey
# ADB_VENDOR_KEYS: the hub's key, the one every TV trusts (tv/adb.py _env). Set for the
# whole image so an adb started by hand (`docker exec <container> adb ...`) before the server
# started its own presents it too: one started without it minted a fresh key, and both
# Streamers asked "Allow USB debugging?" for that stranger (RSA C5:9A:CE..., 2026-11-26).

# curl is the healthcheck's; ffmpeg turns a camera's go2rtc restream into MJPEG for
# the panels whose only live transport that is (the Pi 3 desk; frigate/client.py).
# adb (installing and updating the TV and tablet apps) is Debian's package,
# built from AOSP's Apache-2.0 source, on every architecture: Google's prebuilt
# platform-tools may not be redistributed in an image (docs/LICENSING.md, H1).
# Debian 13's 34.0.5 has `adb pair` (Android 11+ wireless debugging).
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl ffmpeg adb libfribidi0 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --system --uid 10001 --create-home --home-dir /home/homeframe homeframe

COPY --from=builder /opt/venv /opt/venv
# The signed TV app, when a release build put one here (release.yml); a
# source build carries none and TVs use an uploaded APK (tv/bundled_app.py).
COPY tv-apk/ /app/tv-apk/
# The signed tablet app, the same way (panels/tablet store; bundled seed).
COPY tablet-apk/ /app/tablet-apk/
# The panel runtime, built in the frontend stage. Read-only to the app user;
# nothing at runtime writes here.
COPY --from=frontend /backend/homeframe/web /app/web
# Point the app at them explicitly. `Settings` otherwise resolves these
# relative to the installed package, which is under /opt/venv here — so the
# bundles land in one place and are looked for in another, and the container
# serves no UI at all. That is invisible until you actually deploy: every test
# runs from a source checkout where the two paths coincide.
ENV HOMEFRAME_RUNTIME_DIR=/app/web/runtime \
    HOMEFRAME_ADMIN_DIR=/app/web/admin

# The agent's source, so the server can install it onto a panel over SSH.
#
# Shipped with the server rather than fetched from a release, because the two
# have to agree: the agent reads a policy the server writes, and a panel
# running a version older than its server is exactly the drift this is meant
# to remove. Whatever server you are looking at installs the agent it was
# built with.
#
# Read-only to the app user. Nothing at runtime writes here — the installer
# streams a tarball of it and never modifies the source.
COPY agent /app/agent
ENV HOMEFRAME_AGENT_DIR=/app/agent

# The help articles every feature and badge links to (homeframe/features/help.py),
# read from here by the admin's help sheet. Text only; read-only to the app user.
COPY docs/help /app/docs/help
ENV HOMEFRAME_HELP_DIR=/app/docs/help

# The project's licence and every third-party notice the image owes (fonts,
# libraries, sounds, the Debian programs): generated by
# scripts/third-party-notices.py, checked current by CI (docs/LICENSING.md).
COPY LICENSE NOTICE THIRD_PARTY_NOTICES.md /app/

# The secret key file is written 0600 by the app; the data volume must be owned
# by the unprivileged user for that to be possible.
RUN mkdir -p /data && chown -R homeframe:homeframe /data

# Started as root only where /data comes root-owned (the Home Assistant add-on):
# the entrypoint hands /data over and drops to `homeframe` before the server
# starts. Everywhere else it already runs as that user.
COPY deploy/entrypoint.sh /usr/local/bin/homeframe-entrypoint
USER homeframe
WORKDIR /app
VOLUME ["/data"]
# 8520 is the TVs' listener, opened only where HOMEFRAME_TV_PORT is set.
EXPOSE 8080 8520

# The port the server chose (the add-on's is set in Home Assistant: addon.py
# writes it), else HOMEFRAME_PORT, else 8080.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -fsS "http://127.0.0.1:$(cat /tmp/homeframe.port 2>/dev/null || echo ${HOMEFRAME_PORT:-8080})/healthz" || exit 1

ENTRYPOINT ["/usr/local/bin/homeframe-entrypoint"]
CMD ["python", "-m", "homeframe"]


# The try-it demo (docs/DEMO.md): the same server, plus a made-up house played
# by the repo's mock Home Assistant (backend/tests/doubles) and a seeder
# (demo/), so one command shows a working Homeframe with no Home Assistant:
#   docker build --target demo -f deploy/Dockerfile -t homeframe-demo .
#   docker run --rm -p 8080:8080 homeframe-demo
# Its data lives in a fresh directory, so every start is a new demo house.
# HOMEFRAME_DEMO_READONLY=1 refuses changes (a hosted demo; core/demo.py).
# Not the last stage: the add-on's local build takes the last one.
FROM runtime AS demo
COPY --chown=root:root backend/tests/doubles/__init__.py backend/tests/doubles/mock_ha.py backend/tests/doubles/mock_house.py /app/demo-house/tests/doubles/
COPY --chown=root:root demo/__init__.py demo/clock.py demo/drawings.py demo/house.py demo/kiosk.py demo/seed.py demo/run.py /app/demo-house/demo/
ENV PYTHONPATH=/app/demo-house \
    HOMEFRAME_INSTALL=demo \
    HOMEFRAME_DATA_DIR=/tmp/homeframe-demo \
    HOMEFRAME_LOG_FORMAT=console \
    HOMEFRAME_LOG_LEVEL=warning
WORKDIR /app/demo-house
CMD ["python", "-m", "demo.run"]


# The Home Assistant add-on's image: the same server, started as root, because
# the Supervisor gives an add-on a root-owned /data. The entrypoint chowns it
# and drops to `homeframe` before the server starts, so nothing runs as root
# after the first line of homeframe-entrypoint. Last stage, so the add-on's
# local build (Home Assistant builds the folder's Dockerfile, default target)
# gets it; compose and the release's server image build `--target runtime`.
FROM runtime AS addon
USER root
