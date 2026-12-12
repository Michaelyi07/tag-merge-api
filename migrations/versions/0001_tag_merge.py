"""create taxonomy_dict, taxonomy_tag, reference tables, event_outbox

Revision ID: 0001_tag_merge
Revises:
Create Date: 2026-12-12

Dict/tag shapes verbatim from the sibling Dictionary & Tag Center ticket.
Reference tables are stubs registered in the ReferenceRegistry; each carries a
live partial unique index on (object_id, tag_id) enforcing the dedup contract.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0001_tag_merge"
down_revision = None
branch_labels = None
depends_on = None


def _convention_columns() -> list[sa.Column]:
    return [
        sa.Column("id", UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("org_id", UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("site_id", UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("created_by", UUID(as_uuid=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True, index=True),
    ]


def upgrade() -> None:
    op.create_table(
        "taxonomy_dict",
        *_convention_columns(),
        sa.Column("code", sa.String(64), nullable=False, unique=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("allow_multi", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("max_depth", sa.Integer, nullable=False),
        sa.Column("owner_role", sa.String(64), nullable=False),
    )
    op.create_table(
        "taxonomy_tag",
        *_convention_columns(),
        sa.Column("dict_id", UUID(as_uuid=True),
                  sa.ForeignKey("taxonomy_dict.id"), nullable=False, index=True),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("parent_id", UUID(as_uuid=True), nullable=True),
        sa.Column("path", sa.String(1024), nullable=False),
        sa.Column("level", sa.Integer, nullable=False),
        sa.Column("aliases", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("definition", sa.Text, nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("merged_into_id", UUID(as_uuid=True), nullable=True),
        sa.Column("sort_order", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("version", sa.Integer, nullable=False, server_default=sa.text("1")),
        sa.CheckConstraint(
            "status IN ('draft', 'pending_review', 'active', 'deprecated', 'merged')",
            name="ck_taxonomy_tag_status",
        ),
        sa.CheckConstraint("level >= 1", name="ck_taxonomy_tag_level_positive"),
    )
    op.create_index(
        "ux_taxonomy_tag_dict_code_live", "taxonomy_tag", ["dict_id", "code"], unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index("ix_taxonomy_tag_parent_id", "taxonomy_tag", ["parent_id"])
    op.create_index("ix_taxonomy_tag_merged_into_id", "taxonomy_tag", ["merged_into_id"])

    for table in ("crm_enterprise_tag_ref", "sd_entry_tag_ref",
                  "capability_card_tag_ref", "event_tag_ref"):
        op.create_table(
            table,
            *_convention_columns(),
            sa.Column("object_id", UUID(as_uuid=True), nullable=False, index=True),
            sa.Column("tag_id", UUID(as_uuid=True), nullable=False, index=True),
        )
        op.create_index(
            f"ux_{table}_object_tag_live", table, ["object_id", "tag_id"], unique=True,
            postgresql_where=sa.text("deleted_at IS NULL"),
        )

    op.create_table(
        "event_outbox",
        *_convention_columns(),
        sa.Column("event_type", sa.String(64), nullable=False, index=True),
        sa.Column("payload", JSONB, nullable=False),
        sa.Column("dispatched_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("event_outbox")
    for table in ("crm_enterprise_tag_ref", "sd_entry_tag_ref",
                  "capability_card_tag_ref", "event_tag_ref"):
        op.drop_index(f"ux_{table}_object_tag_live", table_name=table)
        op.drop_table(table)
    op.drop_index("ix_taxonomy_tag_merged_into_id", table_name="taxonomy_tag")
    op.drop_index("ix_taxonomy_tag_parent_id", table_name="taxonomy_tag")
    op.drop_index("ux_taxonomy_tag_dict_code_live", table_name="taxonomy_tag")
    op.drop_table("taxonomy_tag")
    op.drop_table("taxonomy_dict")
