---
id: email
title: Email
sidebar_label: Email
description: Connect your organisation's mail server, choose which alerts are emailed, and schedule reports.
---

# Email

Prahari sends alerts, approvals and reports through **your own mail server**. Nothing
is sent until an administrator sets one up and somebody asks for email.

## Connect your mail server

Open **Administration → Email**. The buttons at the top fill in a starting point.
Every field stays editable, so any server that speaks SMTP works.

| You have | Server and port | Encryption | Sign-in |
| --- | --- | --- | --- |
| Microsoft 365 | `smtp.office365.com`, 587 | STARTTLS | OAuth 2.0 |
| Google Workspace | `smtp.gmail.com`, 587 | STARTTLS | User name and an app password |
| Your own server (Exchange, Postfix, Zimbra and others) | Ask your mail administrator, usually 587 or 465 | STARTTLS on 587, TLS on 465 | User name and password |
| An internal relay | Usually port 25 | STARTTLS if it offers it, otherwise none | No sign-in |

Then:

1. Enter the **sender address**. The mail server has to allow the account to send as it.
2. Check the **console address**. Links in emails go there, so it must be the address
   other people use, not `localhost`.
3. Select **Save**, then **Send test email**. If it fails, the page shows the mail
   server's own answer.

### Microsoft 365

Microsoft is turning off password sign-in for SMTP, so use OAuth 2.0:

1. In Entra ID, register an application and give it the application permission
   `SMTP.SendAsApp` for Office 365 Exchange Online, with admin consent.
2. In Exchange Online, register the application's service principal and give it
   permission to send as the mailbox. SMTP has to be enabled for that mailbox.
3. In Prahari, enter the mailbox, the client ID, the client secret and your tenant ID
   in the token address.

### A server on your own network

- **"blocked: private address".** Prahari refuses private addresses until whoever runs
  the deployment allows them. Set `PRAHARI_SSRF_ALLOW_PRIVATE=1` in `.env`, or allow
  one server only with `PRAHARI_SSRF_ALLOW_HOSTS=mail.corp.example`, then run
  `docker compose up -d`.
- **"certificate is not trusted".** If your organisation issues its own certificates,
  paste the CA certificate under **Certificate of your own CA**. There is no option to
  skip the check.
- **No internet is needed.** Prahari only talks to the server you enter. OAuth 2.0 also
  needs the token address.

A password is only sent over an encrypted connection. It is stored encrypted and never
shown again. If you change the server, port, account or certificate, enter it again.

## Choose what is emailed

**For yourself:** **Settings → Notifications → Email to you**. Pick the lowest severity,
how often, and whether to hear about response actions that wait for approval. You can
use a different address from the one you sign in with.

**For a team:** the **Shared mailbox** on the Email page, set by an administrator.

- **Straight away** means within about a minute. More alerts within the next ten minutes
  come together in one email, so an attack does not flood anybody.
- Turning email on never sends old alerts. Closed, merged and snoozed alerts are left out.
- If the mail server is down, Prahari keeps trying. Alerts are sent when it is back, as
  long as that is within two days.

## Schedule reports

**Reports → Weekly Report → Email this report**. Choose daily, weekly or monthly, the
time, and who gets it. The report covers the same length of time as the schedule and
arrives as a PDF. **Send now** sends one straight away.

The page shows whether the last one was sent. A report that failed is tried again for a
day. Scheduling needs the `reports:write` permission.

## What an email contains

An alert email has the title, severity, time and a link. Computer, user and address
names are left out unless an administrator turns on **Put computer, user and address
names in emails**. A title can still name a computer, because it comes from the product
that raised the alert. Reports list alert titles too.

These emails cannot approve anything. An approval email has a link, and you decide after
signing in, so a forwarded email cannot isolate a computer.

Prahari also emails people when their account is ready, when an administrator resets
their password, and when it changes. A password is never in an email.

## Without the console

A deployment can set `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`,
`SMTP_USE_TLS` and `SMTP_SENDER` in `.env` instead. Settings saved in the console
replace them for that organisation. Playbook steps that send email keep their own
settings.
