"""An organisation's mail server, and who asked for which email (migration 196)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Text
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.database import Base


def _now() -> datetime:
    return datetime.now(UTC)


class EmailSettings(Base):
    __tablename__ = "prahari_email_settings"

    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), primary_key=True)
    host: Mapped[str] = mapped_column(Text, nullable=False)
    port: Mapped[int] = mapped_column(Integer, nullable=False)
    security: Mapped[str] = mapped_column(Text, nullable=False)
    auth_method: Mapped[str] = mapped_column(Text, nullable=False)
    username: Mapped[str] = mapped_column(Text, nullable=False, default="")
    #: The password, or the OAuth client secret. Vault ciphertext.
    secret_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    oauth_token_url: Mapped[str] = mapped_column(Text, nullable=False, default="")
    oauth_client_id: Mapped[str] = mapped_column(Text, nullable=False, default="")
    oauth_scope: Mapped[str] = mapped_column(Text, nullable=False, default="")
    ca_certificate: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sender: Mapped[str] = mapped_column(Text, nullable=False)
    sender_name: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reply_to: Mapped[str] = mapped_column(Text, nullable=False, default="")
    console_url: Mapped[str] = mapped_column(Text, nullable=False, default="")
    include_details: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


class EmailSubscription(Base):
    __tablename__ = "prahari_email_subscriptions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    #: NULL is the tenant's shared mailbox.
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=True)
    #: Empty means the address the person signs in with.
    addresses: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    min_severity: Mapped[str] = mapped_column(Text, nullable=False, default="off")
    frequency: Mapped[str] = mapped_column(Text, nullable=False, default="immediate")
    approvals: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: Nothing older than this is ever sent, so turning email on is quiet.
    active_since: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
    last_alerts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)


class EmailSent(Base):
    """An alert or an approval a subscription was already told about."""

    __tablename__ = "prahari_email_sent"

    subscription_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("prahari_email_subscriptions.id", ondelete="CASCADE"), primary_key=True)
    item_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    tenant_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=_now)
