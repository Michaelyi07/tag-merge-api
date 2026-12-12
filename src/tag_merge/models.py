"""SQLAlchemy 2 typed models. Dict/tag shapes verbatim from the sibling
Dictionary & Tag Center ticket (integration boundary documented in README);
reference tables and the event outbox are this ticket's own tables."""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.sql import func

# Exact status literals from the sibling ticket, used verbatim.
TAG_STATUSES = ("draft", "pending_review", "active", "deprecated", "merged")


class Base(DeclarativeBase):
    pass


class ConventionMixin:
    """Unified per-ticket columns shared by every business table."""

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, onupdate=func.now()
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)


class TaxonomyDict(ConventionMixin, Base):
    """A dictionary such as industry / demand type / capability supply type."""

    __tablename__ = "taxonomy_dict"

    code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    allow_multi: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    max_depth: Mapped[int] = mapped_column(Integer, nullable=False)
    owner_role: Mapped[str] = mapped_column(String(64), nullable=False)


class TaxonomyTag(ConventionMixin, Base):
    """A tag belonging to a dictionary; merge source/target."""

    __tablename__ = "taxonomy_tag"
    __table_args__ = (
        CheckConstraint(
            "status IN ('draft', 'pending_review', 'active', 'deprecated', 'merged')",
            name="ck_taxonomy_tag_status",
        ),
        CheckConstraint("level >= 1", name="ck_taxonomy_tag_level_positive"),
        Index(
            "ux_taxonomy_tag_dict_code_live",
            "dict_id",
            "code",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )

    dict_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("taxonomy_dict.id"), nullable=False, index=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("taxonomy_tag.id", use_alter=True), nullable=True
    )
    path: Mapped[str] = mapped_column(String(1024), nullable=False)
    level: Mapped[int] = mapped_column(Integer, nullable=False)
    aliases: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    definition: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="draft")
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("taxonomy_tag.id", use_alter=True), nullable=True
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))


class _RefTableMixin:
    """Columns shared by registry-registered reference tables."""

    object_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    tag_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)


def _ref_table_args(table: str) -> tuple:
    """Live uniqueness of (object_id, tag_id): the dedup contract is enforced by
    the database itself — migrating a reference onto an existing target pair
    would raise, so the service deletes duplicates before updating."""
    return (
        Index(
            f"ux_{table}_object_tag_live",
            "object_id",
            "tag_id",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )


class CrmEnterpriseTagRef(ConventionMixin, _RefTableMixin, Base):
    """STUB: enterprise↔tag references. Real table owned by S2-CRM."""

    __tablename__ = "crm_enterprise_tag_ref"
    __table_args__ = _ref_table_args("crm_enterprise_tag_ref")


class SdEntryTagRef(ConventionMixin, _RefTableMixin, Base):
    """STUB: supply/demand entry↔tag references."""

    __tablename__ = "sd_entry_tag_ref"
    __table_args__ = _ref_table_args("sd_entry_tag_ref")


class CapabilityCardTagRef(ConventionMixin, _RefTableMixin, Base):
    """STUB: capability card↔tag references."""

    __tablename__ = "capability_card_tag_ref"
    __table_args__ = _ref_table_args("capability_card_tag_ref")


class EventTagRef(ConventionMixin, _RefTableMixin, Base):
    """STUB: event↔tag references."""

    __tablename__ = "event_tag_ref"
    __table_args__ = _ref_table_args("event_tag_ref")


class EventOutbox(ConventionMixin, Base):
    """Outbox row written inside the merge transaction; dispatch is a separate
    concern (documented integration point)."""

    __tablename__ = "event_outbox"

    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    payload: Mapped[dict] = mapped_column(JSONB, nullable=False)
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
