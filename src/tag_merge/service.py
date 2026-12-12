"""Merge service: validation, transactional migration, dedup, alias retention,
outbox event. All state changes happen inside ONE database transaction; any
failure raises and the caller's rollback restores the exact prior state."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from tag_merge.models import EventOutbox, TaxonomyTag
from tag_merge.registry import REFERENCE_REGISTRY, migrate_sql

EVENT_TAG_MERGED = "taxonomy.tag_merged"


class MergeError(Exception):
    """Domain error with an HTTP status and an explicit message."""

    def __init__(self, status_code: int, message: str):
        self.status_code = status_code
        self.message = message
        super().__init__(message)


def _load_live(session: Session, tag_id: uuid.UUID, for_update: bool = False):
    stmt = select(TaxonomyTag).where(
        TaxonomyTag.id == tag_id, TaxonomyTag.deleted_at.is_(None)
    )
    if for_update:
        stmt = stmt.with_for_update()
    return session.execute(stmt).scalar_one_or_none()


def validate_merge(session: Session, source_id: uuid.UUID, into_id: uuid.UUID) -> tuple[
    TaxonomyTag, TaxonomyTag
]:
    """Validate before any state change. Both rows are locked FOR UPDATE so
    concurrent merges touching the same tags serialize here — the alias append
    and reference migration therefore cannot race with another transaction on
    the same rows (READ COMMITTED; the row locks are held until commit)."""
    source = _load_live(session, source_id, for_update=True)
    if source is None:
        raise MergeError(404, "source tag not found")
    target = _load_live(session, into_id, for_update=True)
    if target is None:
        raise MergeError(404, "target tag not found")
    if source.id == target.id:
        raise MergeError(409, "cannot merge a tag into itself")
    if source.status == "merged":
        raise MergeError(409, f"source tag already merged (merged_into_id={source.merged_into_id})")
    if target.status == "merged":
        raise MergeError(409, f"target tag already merged (merged_into_id={target.merged_into_id})")
    if target.status == "deprecated":
        raise MergeError(400, "target tag is deprecated and cannot receive a merge")
    if source.dict_id != target.dict_id:
        raise MergeError(
            400,
            "cross-dictionary merge is not allowed "
            f"(source dict_id={source.dict_id}, target dict_id={target.dict_id})",
        )
    return source, target


def append_alias(target: TaxonomyTag, source: TaxonomyTag) -> bool:
    """Append the source tag's name to the target's aliases. Idempotent: a name
    already present in the target's aliases is skipped (returns False). The
    caller holds a FOR UPDATE row lock on the target (see validate_merge), so
    concurrent merges cannot duplicate the alias between read and write."""
    aliases = list(target.aliases or [])
    if source.name in aliases:
        return False
    aliases.append(source.name)
    target.aliases = aliases
    return True


def merge_tags(
    session: Session, source_id: uuid.UUID, into_id: uuid.UUID, actor_id: uuid.UUID
) -> dict:
    """Full merge inside the caller's transaction. Raises MergeError for
    validation problems and propagates any database failure (the caller rolls
    back, leaving the source tag's state unchanged)."""
    source, target = validate_merge(session, source_id, into_id)

    # 1) Reference migration across the registry (same transaction).
    references: dict[str, dict] = {}
    for rt in REFERENCE_REGISTRY:
        delete_sql, update_sql = migrate_sql(rt, str(source.id), str(target.id))
        dedup = session.execute(
            text(delete_sql), {"source_id": str(source.id), "target_id": str(target.id)}
        ).rowcount
        migrated = session.execute(
            text(update_sql), {"source_id": str(source.id), "target_id": str(target.id)}
        ).rowcount
        references[rt.key] = {"migrated": migrated, "deduplicated": dedup}

    # 2) Alias retention (idempotent).
    alias_added = append_alias(target, source)

    # 3) Source lifecycle flip.
    source.status = "merged"
    source.merged_into_id = target.id
    source.updated_at = datetime.now(timezone.utc)

    # 4) Outbox event inside the same transaction (dispatch is a separate
    #    concern; documented integration point).
    payload = {
        "event": EVENT_TAG_MERGED,
        "source_id": str(source.id),
        "target_id": str(target.id),
        "aliases_updated": alias_added,
        "references": references,
    }
    session.add(
        EventOutbox(
            event_type=EVENT_TAG_MERGED,
            payload=payload,
            org_id=source.org_id,
            site_id=source.site_id,
            created_by=actor_id,
        )
    )
    return payload
