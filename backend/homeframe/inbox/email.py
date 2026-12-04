"""Forward to the house: an IMAP mailbox read every few minutes (off by default).

The household makes a mailbox for this (a free one is fine) and forwards school
emails, invitations and booking confirmations to it. Each unread message
becomes inbox items: its text as one, and each photo or PDF attached as one
more. The message is then marked read, so it is taken once.

Only mail from the addresses under Inbox settings is taken when any are set;
anything else is marked read and left. The mailbox's password is in the
encrypted secret store. TLS always (IMAPS, port 993 by default).
"""

from __future__ import annotations

import asyncio
import email
import imaplib
import ssl
from email.header import decode_header, make_header
from email.message import Message
from email.utils import parseaddr
from typing import Any

from homeframe.core.errors import Invalid
from homeframe.core.logging import get_logger
from homeframe.inbox.settings import settings_of
from homeframe.panels.inbox import MAX_BYTES, TEXT_MAX, inbox_of, sniff

log = get_logger(__name__)

TIMEOUT_SECONDS = 30
#: Messages taken per poll at most; the rest wait for the next one.
PER_POLL = 10
ATTACHMENTS_MAX = 5


def _header(value: Any) -> str:
    try:
        return str(make_header(decode_header(str(value or ""))))[:200]
    except Exception:  # noqa: BLE001 - a mangled header is shown as sent
        return str(value or "")[:200]


def _body(message: Message) -> str:
    """The message's plain text (or its HTML with the tags taken out)."""
    plain, html = "", ""
    for part in message.walk():
        if part.get_content_maintype() == "multipart" or part.get_filename():
            continue
        try:
            payload = part.get_payload(decode=True) or b""
            text = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
        except (LookupError, AttributeError):
            continue
        if part.get_content_type() == "text/plain" and not plain:
            plain = text
        elif part.get_content_type() == "text/html" and not html:
            html = text
    if plain:
        return plain[:TEXT_MAX]
    import re
    from html import unescape

    stripped = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.S | re.I)
    stripped = re.sub(r"<br\s*/?>|</p>|</div>|</tr>", "\n", stripped, flags=re.I)
    stripped = unescape(re.sub(r"<[^>]+>", " ", stripped))
    return "\n".join(" ".join(line.split()) for line in stripped.splitlines()).strip()[:TEXT_MAX]


def _attachments(message: Message) -> list[tuple[str, bytes]]:
    out: list[tuple[str, bytes]] = []
    for part in message.walk():
        if not part.get_filename() or len(out) >= ATTACHMENTS_MAX:
            continue
        data = part.get_payload(decode=True) or b""
        if 0 < len(data) <= MAX_BYTES and sniff(data) is not None:
            out.append((_header(part.get_filename()), data))
    return out


def take(ctx: Any, raw: bytes, senders: list[str]) -> list[dict[str, Any]]:
    """One message as inbox items ([] when it is not from an allowed sender)."""
    message = email.message_from_bytes(raw)
    name, address = parseaddr(str(message.get("From") or ""))
    if senders and address.casefold() not in senders:
        log.info("inbox_email_sender_refused")
        return []
    subject = _header(message.get("Subject"))
    by_name = _header(name) or address or "Email"
    store = inbox_of(ctx)
    added: list[dict[str, Any]] = []
    body = _body(message)
    if body:
        text = f"Subject: {subject}\n\n{body}" if subject else body
        added.append(store.add_text(text, name=subject, note="", by=f"email:{address}",
                                    by_name=by_name, via="email"))
    for filename, data in _attachments(message):
        try:
            added.append(store.add(data, name=filename, note=subject, by=f"email:{address}",
                                   by_name=by_name, via="email"))
        except Invalid:
            continue
    return added


def _fetch(host: str, port: int, username: str, password: str, folder: str
           ) -> list[tuple[bytes, bytes]]:
    """(uid, raw message) for each unread message, at most PER_POLL."""
    context = ssl.create_default_context()
    with imaplib.IMAP4_SSL(host, port, ssl_context=context, timeout=TIMEOUT_SECONDS) as box:
        box.login(username, password)
        box.select(folder)
        status, found = box.uid("search", None, "UNSEEN")
        if status != "OK" or not found or not found[0]:
            return []
        out: list[tuple[bytes, bytes]] = []
        for uid in found[0].split()[:PER_POLL]:
            status, parts = box.uid("fetch", uid, "(BODY.PEEK[])")
            raw = next((p[1] for p in parts or [] if isinstance(p, tuple)), None)
            if status == "OK" and isinstance(raw, bytes):
                out.append((uid, raw))
            box.uid("store", uid, "+FLAGS", "(\\Seen)")
        return out


async def poll(ctx: Any) -> list[dict[str, Any]]:
    """Read the mailbox once: the items it added. Failures are logged, not raised."""
    store = settings_of(ctx)
    mail = store.get().email
    password = store.imap_password()
    if not (mail.enabled and mail.host and mail.username and password):
        return []
    try:
        messages = await asyncio.to_thread(_fetch, mail.host, mail.port, mail.username,
                                           password, mail.folder)
    except (OSError, imaplib.IMAP4.error, ssl.SSLError) as exc:
        log.warning("inbox_email_failed", error=type(exc).__name__)
        return []
    added: list[dict[str, Any]] = []
    for _uid, raw in messages:
        try:
            added.extend(await asyncio.to_thread(take, ctx, raw, mail.senders))
        except Exception:  # noqa: BLE001 - one bad message does not stop the rest
            log.exception("inbox_email_message_failed")
    for record in added:
        ctx.audit.record(actor="email", action="inbox.add", target=record["id"],
                         detail={"kind": record["kind"], "via": "email"})
    return added


async def check(ctx: Any) -> str:
    """Sign in once and say how it went, for the settings' Test button."""
    store = settings_of(ctx)
    mail = store.get().email
    password = store.imap_password()
    if not (mail.host and mail.username and password):
        raise Invalid("Give the mail server, the address and its password first.")

    def sign_in() -> int:
        context = ssl.create_default_context()
        with imaplib.IMAP4_SSL(mail.host, mail.port, ssl_context=context,
                               timeout=TIMEOUT_SECONDS) as box:
            box.login(mail.username, password)
            status, found = box.select(mail.folder, readonly=True)
            if status != "OK":
                raise Invalid(f"There is no folder called {mail.folder}.")
            status, unseen = box.search(None, "UNSEEN")
            return len(unseen[0].split()) if status == "OK" and unseen and unseen[0] else 0

    try:
        waiting = await asyncio.to_thread(sign_in)
    except imaplib.IMAP4.error:
        raise Invalid("The mail server refused the address or the password.") from None
    except (OSError, ssl.SSLError):
        raise Invalid("The mail server did not answer. Check its name and port.") from None
    return f"Signed in. {waiting} unread waiting."
