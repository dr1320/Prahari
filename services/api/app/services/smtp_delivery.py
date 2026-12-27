"""The one place this service puts a message on a wire to a person.

Three features in depth 5.2 need to send mail — scheduled reports, the
weekly digest, and the one-click approval email whose issuer and verifier
have shipped since parity 5.2 with nothing calling the sender. One sender
rather than three, because a second copy is a second place for TLS, the
envelope sender and the "did it actually go" answer to be slightly
different, and the generous copy is the one that ends up used.

Off by default
--------------
No ``SMTP_HOST`` means disabled, and disabled is reported as ``skipped``
with a reason rather than as a success. A product that silently starts
emailing a customer's analysts on upgrade is the failure this rule exists
to prevent, and the honest no-op is what lets a caller say "a report was
generated and not delivered, because no relay is configured" instead of
pretending it landed.

``smtplib``, not a dependency
----------------------------
The send blocks, so it runs in a worker thread. ``aiosmtplib`` would be the
obvious alternative and is not worth a new dependency in the service that
already carries the most: the call is one connection, one message, and the
thread pool is where a blocking library belongs.

What it does not do
-------------------
Queue, retry or deduplicate. A caller that needs those has them already —
``outbound_webhooks`` carries its own retry ladder and dead-letter table —
and burying a retry loop here would make every caller inherit a policy none
of them chose.
"""

from __future__ import annotations

import asyncio
import os
import smtplib
import socket
import ssl
import time
from dataclasses import dataclass, replace
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from typing import Any

import httpx
import structlog

from app._vendor.ssrf_guard import _approved_addresses, pinned_transport, validate_outbound_url

logger = structlog.get_logger(__name__)

_TIMEOUT_SECONDS = 15.0


@dataclass(frozen=True)
class SmtpSettings:
    """What a relay needs, from the console (``email_settings``) or the process environment.

    A frozen dataclass rather than reads scattered through the sender, so a
    test can drive a real relay without monkeypatching ``os.environ`` and so
    "is this configured" is one question with one answer.
    """

    host: str = ""
    port: int = 587
    username: str = ""
    password: str = ""
    use_tls: bool = True
    sender: str = ""
    sender_name: str = "Prahari"
    #: Encrypted from the first byte (port 465) rather than after STARTTLS.
    implicit_tls: bool = False
    #: A PEM certificate to trust besides the public ones: an organisation's own CA.
    ca_certificate: str = ""
    #: Set for OAuth 2.0 (client credentials). ``password`` is the client secret.
    oauth_token_url: str = ""
    oauth_client_id: str = ""
    oauth_scope: str = ""
    reply_to: str = ""
    #: Typed into the console rather than set by whoever runs the deployment, so
    #: the address is judged before anything connects to it.
    guarded: bool = False
    #: Why this cannot be used, when that is already known.
    problem: str = ""

    @classmethod
    def from_env(cls) -> SmtpSettings:
        return cls(
            host=os.getenv("SMTP_HOST", "").strip(),
            port=int(os.getenv("SMTP_PORT", "587") or 587),
            username=os.getenv("SMTP_USERNAME", "").strip(),
            password=os.getenv("SMTP_PASSWORD", ""),
            use_tls=os.getenv("SMTP_USE_TLS", "true").strip().lower() not in {"0", "false", "no", "off"},
            sender=os.getenv("SMTP_SENDER", "").strip(),
            sender_name=os.getenv("SMTP_SENDER_NAME", "Prahari").strip() or "Prahari",
        )

    @property
    def configured(self) -> bool:
        return bool(self.host and self.sender)


@dataclass(frozen=True)
class MailResult:
    """What happened, in terms a caller can record without guessing.

    ``delivered`` is the single field that means a relay accepted the
    message — the same rule the action layer applies to ``executed``. A
    skipped send and a refused send are both ``delivered=False`` and each
    says which it was, because "no relay is configured" and "the relay
    rejected the recipient" send an operator to opposite places.
    """

    delivered: bool
    status: str  # "sent" | "skipped" | "failed"
    detail: str
    recipients: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, object]:
        return {
            "delivered": self.delivered,
            "status": self.status,
            "detail": self.detail,
            "recipient_count": len(self.recipients),
        }


def _normalise(recipients: object) -> list[str]:
    if isinstance(recipients, str):
        candidates = recipients.split(",")
    elif isinstance(recipients, list | tuple | set):
        candidates = list(recipients)
    else:
        return []
    return [str(r).strip() for r in candidates if str(r).strip()]


def _build(
    settings: SmtpSettings,
    *,
    recipients: list[str],
    subject: str,
    text_body: str,
    html_body: str = "",
    attachment: tuple[str, bytes, str] | None = None,
) -> EmailMessage:
    message = EmailMessage()
    message["From"] = formataddr((settings.sender_name, settings.sender))
    message["To"] = ", ".join(recipients)
    # A newline in a header is refused by the library, and titles come from logs.
    message["Subject"] = " ".join(subject.split())[:200]
    message["Date"] = formatdate(localtime=False)
    domain = _domain(settings.sender)
    message["Message-ID"] = make_msgid(domain=domain)
    # Keeps out-of-office replies from answering.
    message["Auto-Submitted"] = "auto-generated"
    if settings.reply_to:
        message["Reply-To"] = settings.reply_to
    message.set_content(text_body)
    if html_body:
        # A plain-text alternative is always set first, so a client that
        # cannot render HTML — or an analyst reading on a locked-down mail
        # gateway — still gets the decision link and the summary.
        message.add_alternative(html_body, subtype="html")
    if attachment is not None:
        filename, payload, mime = attachment
        maintype, _, subtype = mime.partition("/")
        message.add_attachment(payload, maintype=maintype or "application", subtype=subtype or "octet-stream", filename=filename)
    return message


def _domain(address: str) -> str:
    return address.rpartition("@")[2].strip("> ") or "localhost"


def _connect_approved(host: str, port: int, timeout: float) -> socket.socket:
    """Connect to an address of *host* that was judged in the same breath.

    Looking the name up, checking it and letting the library look it up again
    would let whoever runs that DNS answer the second time with an internal one.
    """
    addresses = [str(ip) for ip in _approved_addresses(host.lower(), allow_private=None)] or [host]
    for index, address in enumerate(addresses):
        try:
            return socket.create_connection((address, port), timeout)
        except OSError:
            if index == len(addresses) - 1:
                raise
    raise OSError(f"no address for {host}")  # pragma: no cover - the list is never empty


class _GuardedSMTP(smtplib.SMTP):
    def _get_socket(self, host: str, port: int, timeout: float) -> socket.socket:
        return _connect_approved(host, port, timeout)


class _GuardedSMTPS(smtplib.SMTP_SSL):
    def _get_socket(self, host: str, port: int, timeout: float) -> socket.socket:
        return self.context.wrap_socket(_connect_approved(host, port, timeout), server_hostname=host)


def _tls_context(settings: SmtpSettings) -> ssl.SSLContext:
    context = ssl.create_default_context()
    if settings.ca_certificate:
        context.load_verify_locations(cadata=settings.ca_certificate)
    return context


def _send_blocking(settings: SmtpSettings, message: EmailMessage, token: str = "") -> dict[str, tuple[int, bytes]]:
    """Send, and return the recipients the server refused."""
    # Servers that check the greeting reject a container's bare host name.
    options: dict[str, Any] = {"timeout": _TIMEOUT_SECONDS, "local_hostname": _domain(settings.sender)}
    if settings.implicit_tls:
        secure = _GuardedSMTPS if settings.guarded else smtplib.SMTP_SSL
        server: smtplib.SMTP = secure(settings.host, settings.port, context=_tls_context(settings), **options)
    else:
        plain = _GuardedSMTP if settings.guarded else smtplib.SMTP
        server = plain(settings.host, settings.port, **options)
    with server:
        if settings.use_tls and not settings.implicit_tls:
            server.starttls(context=_tls_context(settings))
        if token:
            server.ehlo_or_helo_if_needed()
            answer = f"user={settings.username}\x01auth=Bearer {token}\x01\x01"
            # On refusal the server sends a challenge holding the reason and
            # waits for an empty line before it gives its verdict.
            server.auth("XOAUTH2", lambda challenge=None: answer if challenge is None else "")
        elif settings.username:
            server.login(settings.username, settings.password)
        return dict(server.send_message(message) or {})


#: Access tokens by the settings they were issued for, until shortly before they expire.
_tokens: dict[SmtpSettings, tuple[str, float]] = {}


async def _access_token(settings: SmtpSettings) -> str:
    cached = _tokens.get(settings)
    if cached and cached[1] > time.monotonic():
        return cached[0]
    validate_outbound_url(settings.oauth_token_url)
    form = {
        "grant_type": "client_credentials",
        "client_id": settings.oauth_client_id,
        "client_secret": settings.password,
    }
    if settings.oauth_scope:
        form["scope"] = settings.oauth_scope
    async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS, transport=pinned_transport()) as client:
        response = await client.post(settings.oauth_token_url, data=form)
    try:
        body = response.json()
    except ValueError:
        body = {}
    if not isinstance(body, dict):
        body = {}
    token = body.get("access_token")
    if response.status_code != 200 or not token:
        reason = str(body.get("error_description") or body.get("error") or f"HTTP {response.status_code}").splitlines()[0]
        raise RuntimeError(f"the sign-in service gave no token: {reason[:200]}")
    if len(_tokens) > 100:
        _tokens.clear()
    _tokens[settings] = (str(token), time.monotonic() + max(0, int(body.get("expires_in") or 300) - 120))
    return str(token)


def explain(exc: BaseException) -> str:
    """What went wrong with the mail server, for the person who set it up."""
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        said = exc.smtp_error.decode("utf-8", "replace") if isinstance(exc.smtp_error, bytes) else str(exc.smtp_error)
        return f"The mail server refused the sign-in ({exc.smtp_code}): {said}"
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return "The mail server refused every recipient: " + _refusals(exc.recipients)
    if isinstance(exc, smtplib.SMTPNotSupportedError):
        return f"The mail server does not offer this: {exc} Check the encryption and sign-in settings."
    if isinstance(exc, ssl.SSLCertVerificationError):
        return (
            f"The mail server's certificate is not trusted: {exc.verify_message}. "
            "Check the server name, or add your organisation's CA certificate."
        )
    if isinstance(exc, ssl.SSLError):
        return "The encrypted connection failed. Port 465 usually needs TLS, and port 587 STARTTLS."
    if isinstance(exc, TimeoutError):
        return "The mail server did not answer. Check the name and port, and that a firewall lets this server reach it."
    if isinstance(exc, smtplib.SMTPServerDisconnected):
        return "The mail server closed the connection. Port 465 usually needs TLS, and port 587 STARTTLS."
    return str(exc) or type(exc).__name__


def _refusals(refused: dict[str, tuple[int, bytes]]) -> str:
    return "; ".join(
        f"{address} ({code} {text.decode('utf-8', 'replace') if isinstance(text, bytes) else text})"
        for address, (code, text) in refused.items()
    )


async def send_mail(
    *,
    recipients: object,
    subject: str,
    text_body: str,
    html_body: str = "",
    attachment: tuple[str, bytes, str] | None = None,
    settings: SmtpSettings | None = None,
) -> MailResult:
    """Send one message. Never raises; the result says what happened."""
    resolved = settings or SmtpSettings.from_env()
    addresses = _normalise(recipients)

    if resolved.problem:
        return MailResult(False, "failed", resolved.problem, tuple(addresses))
    if not resolved.configured:
        return MailResult(
            False,
            "skipped",
            "no SMTP relay is configured (Administration → Email, or SMTP_HOST and SMTP_SENDER); nothing was sent and nothing was lost",
            tuple(addresses),
        )
    if not addresses:
        return MailResult(False, "skipped", "no recipient addresses", ())

    try:
        message = _build(
            resolved,
            recipients=addresses,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
            attachment=attachment,
        )
        token = await _access_token(resolved) if resolved.oauth_token_url else ""
        refused = await asyncio.to_thread(_send_blocking, resolved, message, *([token] if token else []))
    except Exception as exc:  # noqa: BLE001 — a relay failure is reported, never silent
        _tokens.pop(resolved, None)
        logger.warning("smtp.send_failed", recipients=len(addresses), error=str(exc)[:300])
        return MailResult(False, "failed", explain(exc)[:500], tuple(addresses))

    logger.info("smtp.sent", recipients=len(addresses), subject=subject[:120])
    detail = f"delivered to {len(addresses) - len(refused or {})} recipient(s)"
    if refused:
        # The library raises only when every recipient is refused.
        detail += f"; refused for {_refusals(refused)}"
    return MailResult(True, "sent", detail[:500], tuple(addresses))


class SmtpApprovalMailer:
    """An SMTP arm for ``email_approval.MailDeliveryClient``.

    Lives here rather than in ``email_approval.py`` so the sender is one
    implementation of one Protocol, and so adding a transport does not edit
    the module that owns the token format. ``MailgunClient`` next door is
    the hosted alternative; both satisfy the same Protocol and neither knows
    about the other.
    """

    def __init__(self, settings: SmtpSettings | None = None) -> None:
        self._settings = settings or SmtpSettings.from_env()

    @property
    def configured(self) -> bool:
        return self._settings.configured

    async def send(
        self,
        *,
        to: list[str],
        subject: str,
        html: str,
        text: str,
        from_addr: str | None = None,
        from_name: str | None = None,
    ) -> dict[str, Any]:
        # `from_name` is part of the Protocol and was missing here, so this
        # class did not in fact implement it -- caught as an arg-type finding
        # at the call site rather than at the class, which is the usual way
        # round for a Protocol. A caller setting a display name would have
        # raised TypeError at runtime.
        overrides: dict[str, Any] = {}
        if from_addr is not None:
            overrides["sender"] = from_addr
        if from_name is not None:
            overrides["sender_name"] = from_name
        settings = replace(self._settings, **overrides) if overrides else self._settings
        result = await send_mail(
            recipients=to,
            subject=subject,
            text_body=text,
            html_body=html,
            settings=settings,
        )
        return result.as_dict()
