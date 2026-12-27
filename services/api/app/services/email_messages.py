"""The emails Prahari writes to people.

Email leaves the network and is forwarded, so a message says what happened and
where to look, and holds computer, user and address names only where an
administrator switched that on. Nothing here can approve anything.

Titles come from logs, which an attacker writes. They are escaped, cut, and
their web addresses are broken up so that no mail program turns one into a link.
"""

from __future__ import annotations

import html
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

LISTED = 20

_COLOURS = {"critical": "#b91c1c", "high": "#c2410c", "medium": "#a16207", "low": "#1d4ed8"}


@dataclass(frozen=True)
class Message:
    subject: str
    text_body: str
    html_body: str

    def as_kwargs(self) -> dict[str, str]:
        return {"subject": self.subject, "text_body": self.text_body, "html_body": self.html_body}


def plain(value: Any, limit: int = 160) -> str:
    """One harmless line of somebody else's text."""
    line = " ".join("".join(c if c.isprintable() else " " for c in str(value or "")).split())
    line = re.sub(r"://", "[:]//", line)
    line = re.sub(r"(?i)\bwww\.", "www[.]", line)
    return line if len(line) <= limit else line[: limit - 1] + "…"


def _page(product: str, heading: str, body: str, link: str, label: str, footer: str) -> str:
    return (
        '<!doctype html><html><body style="margin:0;padding:24px;background:#f1f5f9;font-family:Arial,Helvetica,sans-serif;color:#0f172a">'
        '<div style="max-width:600px;margin:0 auto;background:#ffffff;border:1px solid #e2e8f0;border-radius:8px;padding:24px">'
        f'<p style="margin:0 0 4px;font-size:12px;color:#64748b">{html.escape(product)}</p>'
        f'<h1 style="margin:0 0 16px;font-size:18px">{html.escape(heading)}</h1>{body}'
        f'<p style="margin:20px 0 0"><a href="{html.escape(link, quote=True)}" '
        'style="display:inline-block;background:#1d4ed8;color:#ffffff;'
        f'text-decoration:none;padding:10px 16px;border-radius:6px;font-size:14px">{html.escape(label)}</a></p>'
        f'<p style="margin:20px 0 0;font-size:12px;color:#64748b">{html.escape(footer)}</p></div></body></html>'
    )


def _names(alert: Any) -> str:
    found = [("Computer", alert.affected_hosts), ("User", alert.affected_users), ("Address", alert.affected_ips)]
    parts = []
    for label, values in found:
        names = [plain(v.get("name") or v.get("value") if isinstance(v, dict) else v, 60) for v in (values or [])[:3]]
        names = [n for n in names if n]
        if names:
            parts.append(f"{label}: {', '.join(names)}")
    return " · ".join(parts)


def alerts(product: str, console: str, items: Sequence[Any], total: int, *, details: bool, shared: bool) -> Message:
    worst = items[0]
    if total == 1:
        subject = f"[{product}] {worst.severity.capitalize()}: {plain(worst.title, 120)}"
        heading = f"1 new {worst.severity} alert"
    else:
        subject = f"[{product}] {total} new alerts, worst is {worst.severity}: {plain(worst.title, 90)}"
        heading = f"{total} new alerts"
    text, rows = [heading, ""], []
    for a in items[:LISTED]:
        when = f"{a.created_at:%d %b %Y %H:%M} UTC"
        extra = _names(a) if details else ""
        url = f"{console}/alerts/{a.id}"
        text += [f"{a.severity.upper()}  {plain(a.title)}", f"  {when}" + (f"  {extra}" if extra else ""), f"  {url}", ""]
        rows.append(
            '<tr><td style="padding:8px 10px 8px 0;vertical-align:top;font-size:12px;font-weight:bold;'
            f'color:{_COLOURS.get(a.severity, "#334155")}">{html.escape(a.severity.upper())}</td><td style="padding:8px 0;font-size:14px">'
            f'<a href="{html.escape(url, quote=True)}" style="color:#0f172a">{html.escape(plain(a.title))}</a>'
            f'<br><span style="font-size:12px;color:#64748b">{when}{" · " + html.escape(extra) if extra else ""}</span></td></tr>'
        )
    if total > LISTED:
        more = f"and {total - LISTED} more in {product}."
        text += [more, ""]
        rows.append(f'<tr><td></td><td style="padding:8px 0;font-size:13px">{html.escape(more)}</td></tr>')
    footer = (
        "An administrator set this mailbox to receive alerts, under Administration → Email."
        if shared
        else "You asked for these emails. Change or stop them under Settings → Notifications."
    )
    text += [f"All alerts: {console}/alerts", "", footer]
    body = f'<table role="presentation" style="border-collapse:collapse;width:100%">{"".join(rows)}</table>'
    return Message(subject, "\n".join(text), _page(product, heading, body, f"{console}/alerts", "Open alerts", footer))


def approvals(product: str, console: str, items: Sequence[Any], *, details: bool) -> Message:
    count = len(items)
    heading = "An action is waiting for approval" if count == 1 else f"{count} actions are waiting for approval"
    lines = [
        f"{plain(a.risk_level, 20).capitalize()} risk, asked {a.created_at:%d %b %Y %H:%M} UTC" + (f": {plain(a.title)}" if details else "")
        for a in items[:LISTED]
    ]
    link = f"{console}/responder/approvals"
    footer = "Sign in to read and decide. Replying to this email does nothing."
    body = "".join(f'<p style="margin:0 0 8px;font-size:14px">{html.escape(line)}</p>' for line in lines)
    return Message(
        f"[{product}] {heading}",
        "\n".join([heading, "", *lines, "", link, "", footer]),
        _page(product, heading, body, link, "Review", footer),
    )


def _notice(product: str, heading: str, paragraphs: Sequence[str], link: str, label: str, footer: str) -> Message:
    body = "".join(f'<p style="margin:0 0 10px;font-size:14px">{html.escape(p)}</p>' for p in paragraphs)
    return Message(
        f"[{product}] {heading}",
        "\n".join([heading, "", *paragraphs, "", link, "", footer]),
        _page(product, heading, body, link, label, footer),
    )


def account(product: str, console: str, *, address: str, reset: bool) -> Message:
    heading = "Your password was reset" if reset else "Your account is ready"
    first = (
        "An administrator reset your password and signed you out everywhere."
        if reset
        else f"An administrator made you an account in {product}."
    )
    return _notice(
        product,
        heading,
        [first, f"Sign in as {address}. The administrator gives you a temporary password in person or by phone; it is never emailed."],
        f"{console}/login",
        "Sign in",
        "If you did not expect this, tell your administrator.",
    )


def password_changed(product: str, console: str) -> Message:
    return _notice(
        product,
        "Your password was changed",
        ["The password of your account was changed, and every session was signed out."],
        f"{console}/login",
        "Sign in",
        "If this was not you, tell your administrator at once.",
    )


def test(product: str, console: str) -> Message:
    return _notice(
        product,
        "Email works",
        [f"This is a test. {product} can send email through your mail server."],
        console,
        f"Open {product}",
        "Check that the button opens your console. If it does not, correct the console address under Administration → Email.",
    )
