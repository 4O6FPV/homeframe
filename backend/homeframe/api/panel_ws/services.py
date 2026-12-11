"""Service calls from a panel — security-1/2 scope, then the FR-SEC-5 PIN."""

from __future__ import annotations

from typing import Any

from homeframe.api.panel_ws._package import package
from homeframe.api.panel_ws.scope import (
    HOMEASSISTANT_VERBS,
    MEDIA_VERBS,
    MUSIC_ASSISTANT_VERBS,
)
from homeframe.ha.service import PinRequired, ServiceCallError, entity_refs
from homeframe.system import household_report


class ServiceCallMixin:
    """`PanelConnection`'s `call_service` path: scope, PIN, then HA.

    Mixed into `PanelConnection`, which owns every attribute used here.
    """

    def _permits(self, domain: str, service: str, refs: set[str]) -> bool:
        """Whether a scoped caller may aim this service at these entities.

        Every entity must be on the board or in the chrome; a service must
        belong to the domain of what it targets, with `homeassistant.toggle`
        and friends as the one generic exception the runtime actually uses;
        and an entity reached only through the chrome — a speaker no tile
        names — takes the playback verbs and nothing else. A call naming no
        entity at all is refused, unless it is a board script being run by
        name (`script.goodnight` names no target; the script is the entity).
        """
        if not refs:
            return domain == "script" and f"script.{service}" in self._allowed
        if any(ref not in self._allowed and ref not in self._chrome for ref in refs):
            return False
        if any(ref not in self._allowed for ref in refs) and (
            domain != "media_player" or service not in MEDIA_VERBS
        ):
            return False
        for ref in refs:
            if ref.partition(".")[0] == domain:
                continue
            if domain == "homeassistant" and service in HOMEASSISTANT_VERBS:
                continue
            # Music Assistant acts on media players: "Play here" is its
            # transfer_queue aimed at this room's speaker. Refused as a
            # cross-domain call, Play here could never work from a panel
            # (found pressing it on the kitchen wall).
            if (domain == "music_assistant" and service in MUSIC_ASSISTANT_VERBS
                    and ref.partition(".")[0] == "media_player"):
                continue
            return False
        return True

    async def _handle_call_service(self, message: dict[str, Any]) -> None:
        message_id = message.get("id")

        # A service call is proof of a person. The agent's evdev watcher can
        # miss the taps that drive the board — a wedged touch device still
        # delivers pointer events to the browser — and then the only evidence
        # anyone is standing there is the commands they send. Without this the
        # idle clock ran out mid-errand and the screen went to its resting face
        # under the user's finger.
        if self._panel_id:
            self._ctx.screens.note_activity(self._panel_id, source="service_call")

        domain = str(message.get("domain", ""))
        service = str(message.get("service", ""))
        service_data = message.get("service_data") or {}
        target = message.get("target") or {}
        refs = entity_refs(service_data, target)

        # security-1: a device token is worth exactly the board it was handed.
        # Judged before the PIN, so an off-board lock is "not allowed" rather
        # than an invitation to guess.
        if self._scoped and not self._permits(domain, service, refs):
            package().log.warning(
                "service_call_not_allowed",
                caller=self._caller,
                domain=domain,
                service=service,
                entities=sorted(refs),
            )
            await self._send(
                {
                    "type": "result",
                    "id": message_id,
                    "success": False,
                    "error": "Not allowed on this panel",
                    "code": "not_allowed",
                }
            )
            return

        # The screen's or person's profile (docs/PERMISSIONS.md), before the
        # PIN: a kid's screen is told to ask an adult, not asked for a PIN.
        try:
            self._ctx.services.check(self._caller, domain, service, service_data, target)
        except ServiceCallError as exc:
            await self._send(
                {"type": "result", "id": message_id, "success": False,
                 "error": exc.message, "code": exc.code, "reason": getattr(exc, "reason", None)}
            )
            return

        # FR-SEC-5: a PIN-protected action is verified *server-side*, against
        # the stored hash. Whether a PIN is needed is decided here, from the
        # published board (`control_scope`): a client that omits `require_pin`
        # for an entity the board guards is asked all the same. The frame's own
        # flag is still honored, so a client may ask for the check on more
        # than the board demands, never less.
        pin_hash = None
        pin_user = None
        if message.get("require_pin") or refs & self._pin_entities:
            owner = next(
                (self._ctx.users.get(user_id) for user_id in self._ctx.users_with_pin()),
                None,
            )
            if owner is None or not owner.pin_hash:
                await self._send(
                    {
                        "type": "result",
                        "id": message_id,
                        "success": False,
                        "error": "No PIN is configured; set one in the admin first",
                        "code": "pin_not_configured",
                    }
                )
                return
            pin_hash = owner.pin_hash
            # Whose PIN this is: for the audit trail, once it was typed (#150).
            pin_user = owner.id

        try:
            result = await self._ctx.services.call(
                domain,
                service,
                service_data=service_data,
                target=target,
                caller=self._caller,
                pin=message.get("pin"),
                pin_hash=pin_hash,
                pin_user=pin_user,
            )
        except PinRequired as exc:
            await self._send(
                {"type": "result", "id": message_id, "success": False,
                 "error": exc.message, "code": exc.code}
            )
            return
        except ServiceCallError as exc:
            frame = {"type": "result", "id": message_id, "success": False,
                     "error": exc.message, "code": exc.code}
            # A profile's refusal (docs/PERMISSIONS.md): what the glass says.
            if getattr(exc, "reason", None):
                frame["reason"] = exc.reason
            await self._send(frame)
            return

        if result.ok:
            # The household report's count of a board being used (opt-in).
            household_report.used_service(domain)
        await self._send(
            {
                "type": "result",
                "id": message_id,
                "success": result.ok,
                "error": result.error,
                "code": result.code,
            }
        )
