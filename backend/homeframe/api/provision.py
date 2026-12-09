"""Provisioning a panel from the admin.

`POST /api/provision/probe` connects to a machine and reports what it is. It
writes nothing, which is the point: the answers it derives — device profile,
performance tier, and above all whether to install our own compositor or run
beside an existing desktop — are the ones a person currently guesses, and one
of those guesses is what made the kitchen panel unrecoverable twice.

**Credentials are never stored.** They are used for the length of one request
and dropped. A password reaching this endpoint is a password somebody typed
into a form to reach a machine on their own network, and keeping it would turn
this server into a place worth breaking into for reasons that have nothing to
do with dashboards. The install path that follows will use it to place a key
and then have no further use for it either.

`POST /api/provision/install` then acts on those answers: it mints the panel's
token — only the server can — pushes the agent that this server was built with,
and runs the installer with the flags the probe derived. It returns
immediately and reports progress through `GET /api/provision/install/{panel}`,
because apt on a Pi Zero booting from a slow card takes minutes and an HTTP
request held open that long is one a proxy eventually closes, leaving an
install running with nobody able to see how it went.

The probe was built and trusted first, deliberately: an installer that acts on
answers nobody has checked is an installer that reconfigures a working panel
wrongly, and both existing panels were verified against it before anything
here was allowed to write.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field

from fastapi import APIRouter, Depends, HTTPException, Request, status

from homeframe.api.panels import _kiosk_url
from homeframe.api.provision_requests import (
    ForgetHostKey,
    InstallRequest,
    ProbeRequest,
    credentials,
)
from homeframe.auth.deps import get_context, require_admin
from homeframe.auth.users import User
from homeframe.core.context import AppContext
from homeframe.core.discovery import discovery_secret
from homeframe.core.logging import get_logger
from homeframe.core.screen_url import screen_base
from homeframe.models.panel import issue_token
from homeframe.models.rotation import transform_for
from homeframe.provision.hostkeys import HostKeyPins
from homeframe.provision.install import InstallError, install_agent
from homeframe.provision.probe import ProbeError, probe_host
from homeframe.provision.stages import advance, board
from homeframe.provision.updatekey import public_pem

log = get_logger(__name__)

router = APIRouter(prefix="/api/provision", tags=["provision"])


@dataclass
class Job:
    """One install, in flight or finished.

    Held in memory rather than on disk, because it is about a request somebody
    is watching and not about the house. A server restart mid-install loses the
    progress, which is correct: the install is re-runnable and the panel's own
    state is what matters, not our record of having watched it.
    """

    panel_id: str
    host: str
    state: str = "running"
    steps: list[str] = field(default_factory=list)
    result: dict | None = None
    error: str | None = None
    code: str | None = None
    #: The guide's step the work has reached (provision/stages.py), from the
    #: installer's own markers — never from a clock.
    stage: str | None = None
    reboot: bool = False
    started_at: float = field(default_factory=time.monotonic)

    def reached(self, stage: str) -> None:
        self.stage = advance(self.stage, stage)

    def to_public(self) -> dict:
        return {
            "panel_id": self.panel_id,
            "host": self.host,
            "state": self.state,
            "steps": self.steps,
            "result": self.result,
            "error": self.error,
            "code": self.code,
            "stage": self.stage,
            "stages": board(self.stage, self.state, restart=self.reboot),
            "elapsed_seconds": round(time.monotonic() - self.started_at, 1),
        }


# panel_id → the most recent job. One at a time per panel: two installs racing
# onto the same Pi would each rotate the token the other just wrote.
_jobs: dict[str, Job] = {}
_tasks: dict[str, asyncio.Task] = {}

_STATUS = {
    "timeout": status.HTTP_504_GATEWAY_TIMEOUT,
    "unreachable": status.HTTP_502_BAD_GATEWAY,
    "host_key_changed": status.HTTP_409_CONFLICT,
}


def _pins(ctx: AppContext) -> HostKeyPins:
    """The provisioning host-key store (provision/hostkeys.py)."""
    return HostKeyPins(ctx.settings.data_dir / "ssh_host_keys.json")


@router.post("/probe")
async def probe(
    body: ProbeRequest,
    ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """Ask a machine what it is. Changes nothing on it."""
    signin = credentials(body, ctx)
    try:
        found = await probe_host(
            body.host,
            body.user,
            **signin,
            port=body.port,
            pins=_pins(ctx),
        )
    except ProbeError as exc:
        # Never echoes the credential back, not even in an error. An operator
        # pasting a server error into a chat window should not be pasting a
        # password with it.
        log.warning("probe_failed", host=body.host, code=exc.code)
        raise HTTPException(
            _STATUS.get(exc.code, status.HTTP_502_BAD_GATEWAY),
            {"error": str(exc), "code": exc.code},
        ) from exc

    return found.to_public()


@router.post("/install")
async def install(
    body: InstallRequest,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """Start an install. Returns immediately; poll `/install/{panel_id}`.

    Not synchronous, because it is not fast: apt on a Pi Zero booting from a
    slow card takes minutes, and an HTTP request held open that long is one
    that a proxy somewhere decides to close — leaving an install running with
    nobody able to see how it went.
    """
    signin = credentials(body, ctx)

    running = _jobs.get(body.panel_id)
    if running and running.state == "running":
        # Two installs racing onto one Pi would each rotate the token the other
        # just wrote, and the panel would end up holding neither.
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"An install is already running for {body.panel_id}.",
        )

    # `get` returns None for a missing panel rather than raising — so guarding
    # with `except RecordNotFound` here caught nothing, and the 404 surfaced
    # instead as an unhandled error out of `rotate_token` further down.
    if ctx.panels.get(body.panel_id) is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND,
            f"No panel {body.panel_id!r}. Register it before installing onto it.",
        )

    # Minted here and written into the panel's config by the installer.
    #
    # This replaces any token the panel already had, so a failed install leaves
    # it needing another run. That is the same action the failure calls for
    # anyway, and the alternative — installing a config whose token we cannot
    # know, because they are stored hashed — is not available.
    # Minted now, switched to only once the installer has written it on the
    # Pi (`on_token_written`): a reinstall that fails before then (apt refusing
    # a held package on the desk Pi, 2026-11-30) leaves the screen working on
    # its old token instead of locked out with a revoked one.
    panel = ctx.panels.get(body.panel_id)
    issued = issue_token()
    token = issued.token
    base = screen_base(request, ctx).rstrip("/")
    # `/panel?token=…`, the same URL the provisioning QR encodes — never the
    # board's own path. A dashboard id baked into the kiosk's boot URL is a
    # decision written onto the device: the admin reassigns the panel live,
    # the next reboot boots to the old board, and the change turns out not to
    # have been durable. `/panel` asks the server every time.
    kiosk_url = _kiosk_url(request, panel, token)
    # Minted once per install and shared by every panel: the proof an agent
    # demands from any host it finds over mDNS before adopting it.
    secret = discovery_secret(ctx.secrets)

    job = Job(panel_id=body.panel_id, host=body.host, reboot=body.reboot)
    _jobs[body.panel_id] = job

    # The guide's "which way up" is the screen's Rotation from here on: the
    # admin's row shows it, and the agent keeps it (models/rotation.py). The
    # installer gets the same, so the first boot is already the right way up.
    rotate: int | str | None = body.rotate
    if body.rotate is not None:
        transform = transform_for(body.rotate, body.flip)
        if body.flip:
            rotate = transform
        ctx.panels.update(body.panel_id, {"rotation": transform})

    ctx.audit.record(
        actor=admin.id, action="panel.install", target=body.panel_id, request=request
    )

    async def run() -> None:
        try:
            result = await install_agent(
                body.host,
                body.user,
                panel_id=body.panel_id,
                server_url=base,
                kiosk_url=kiosk_url,
                device_token=token,
                discovery_secret=secret,
                **signin,
                port=body.port,
                on_progress=job.steps.append,
                on_stage=job.reached,
                pins=_pins(ctx),
                rotate=rotate,
                timezone=body.timezone,
                reboot=body.reboot,
                replace_desktop=body.replace_desktop,
                update_key=public_pem(ctx.secrets),
                on_token_written=lambda: ctx.panels.rotate_token(body.panel_id, issued),
            )
            # Record what the machine turned out to be.
            #
            # The probe has always derived a tier and had nowhere to put it. It
            # belongs on the *panel* rather than the profile: a profile
            # describes a screen and two panels can share one while being a Pi
            # 5 and a Pi 3. The desk kiosk is exactly that — a tablet-shaped
            # 1080p profile on a Pi 3 that needs the reduced tier — and without
            # this it would start on `standard` and stutter until the runtime's
            # own frame measurement stepped it down.
            panel_now = ctx.panels.get(body.panel_id)
            if panel_now is not None and result.tier:
                from homeframe.models.panel import KioskTopology

                # The install is the one moment the server truly knows the
                # topology — it chose it. Recording it here is what lets the
                # recovery decision be served instead of living in a file on
                # the device (#130).
                topology = (
                    KioskTopology(service="kiosk.service", user_service=True)
                    if result.kiosk_mode == "desktop"
                    else KioskTopology()
                )
                # A mini PC stays on `auto`: its tier is what its agent
                # measures (panels/tiering.py), and that can be the top tier,
                # which no SSH probe can see (it is decided by what the
                # running browser accelerates). A Pi's tier is its model.
                tier = "auto" if result.pc else result.tier
                ctx.panels.save(
                    panel_now.model_copy(
                        update={"performance_tier": tier, "kiosk": topology}
                    )
                )

            job.result = result.to_public()
            job.state = "done" if result.agent_active else "finished-with-warnings"
        except InstallError as exc:
            # Never echoes the credential back, not even in an error. An
            # operator pasting a server error into a chat window should not be
            # pasting a password with it.
            log.warning("install_failed", host=body.host, panel=body.panel_id, code=exc.code)
            job.state = "failed"
            job.error = str(exc)
            job.code = exc.code
        except Exception:  # noqa: BLE001 — a job must always end in a state
            log.exception("install_crashed", host=body.host, panel=body.panel_id)
            job.state = "failed"
            # What broke is in the log above; the exception's own text (a
            # library's, with hosts and paths in it) is not for the page.
            job.error = "The install stopped unexpectedly. The server's log has the details."
            job.code = "crashed"
        finally:
            _tasks.pop(body.panel_id, None)

    _tasks[body.panel_id] = asyncio.create_task(run())
    return job.to_public()


@router.post("/forget-host-key")
def forget_host_key(
    body: ForgetHostKey,
    request: Request,
    ctx: AppContext = Depends(get_context),
    admin: User = Depends(require_admin),
) -> dict:
    """'Trust the new key': drop the pinned SSH key for a host that was
    reinstalled, so the next probe pins whatever it presents now. Deliberate
    and audited, because it is also exactly what an impostor would want."""
    forgotten = _pins(ctx).forget(body.host, body.port)
    ctx.audit.record(actor=admin.id, action="provision.forget_host_key", target=body.host,
                     request=request)
    return {"forgotten": forgotten}


@router.get("/install/{panel_id}")
async def install_status(
    panel_id: str,
    _ctx: AppContext = Depends(get_context),
    _admin: User = Depends(require_admin),
) -> dict:
    """How the install is going, or how it went."""
    job = _jobs.get(panel_id)
    if not job:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"No install has been started for {panel_id}."
        )
    return job.to_public()


def _reset_jobs() -> None:
    """For tests. Module state outlives a TestClient otherwise."""
    _jobs.clear()
    _tasks.clear()
