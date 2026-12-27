"""Passwords of accounts that sign in without single sign-on.

An administrator never learns or chooses somebody's password. They hand over a
temporary one, which opens no session: `POST /auth/login` answers it with a
short-lived token that is only good for choosing a real password.
"""

from __future__ import annotations

import secrets
import string
from datetime import timedelta

from app.core.security import verify_password

# No O/0, l/1/I: these are read off a screen and typed into another one.
ALPHABET = (
    "".join(c for c in string.ascii_uppercase if c not in "OI")
    + "".join(c for c in string.ascii_lowercase if c not in "l")
    + "".join(c for c in string.digits if c not in "01")
)

MIN_PASSWORD_LENGTH = 12
#: bcrypt reads 72 bytes and ignores the rest.
MAX_PASSWORD_LENGTH = 72

#: Long enough to hand over across a weekend.
TEMPORARY_PASSWORD_TTL = timedelta(days=3)
_TEMPORARY_PASSWORD_LENGTH = 16


def generate_password(length: int = _TEMPORARY_PASSWORD_LENGTH) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def is_local(hashed_password: str | None) -> bool:
    """Whether this account has a password at all. SSO, SCIM and invited
    accounts hold a marker there that no password matches."""
    return (hashed_password or "").startswith("$2")


def problem_with(password: str, *, email: str, current_hash: str) -> str | None:
    """Why this cannot be somebody's new password, or `None`."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Use at least {MIN_PASSWORD_LENGTH} characters."
    if len(password.encode("utf-8")) > MAX_PASSWORD_LENGTH:
        return f"Use at most {MAX_PASSWORD_LENGTH} characters."
    if len(set(password)) < 5:
        return "Use a password with more different characters."
    if password.strip().lower() == email.strip().lower():
        return "Do not use your email address as the password."
    if verify_password(password, current_hash):
        return "Choose a password different from the current one."
    return None
