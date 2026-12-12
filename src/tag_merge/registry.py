"""Reference registry: the spine of reference migration.

Each object type registers one ReferenceTable describing where its tag
references live. Registration is a plain function call (``register_reference``)
so later tickets (S2-CRM, events, ...) plug their tables in without core
changes — documented in README as the ticket's extension contract.

``migrate_sql`` produces the two-step migration for one registered table:
  1) DELETE duplicate rows — source-pointing rows whose object already has a
     live row pointing at the target (these are "counted and skipped");
  2) UPDATE the remaining source-pointing rows onto the target.
Both steps run inside the merge transaction; live uniqueness of
(object_id, tag_id) on every reference table makes step 2 fail loudly if a
duplicate were missed, so the database itself backs the dedup contract.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ReferenceTable:
    key: str              # object type key, e.g. "enterprise"
    table: str            # physical table name
    object_column: str    # column holding the business object id
    tag_column: str = "tag_id"


REFERENCE_REGISTRY: list[ReferenceTable] = []


def register_reference(rt: ReferenceTable) -> None:
    """Register a reference table at runtime (extension contract).

    Re-registering the same key replaces the previous entry (idempotent),
    so tickets can re-register safely on module reload.
    """
    global REFERENCE_REGISTRY
    REFERENCE_REGISTRY = [x for x in REFERENCE_REGISTRY if x.key != rt.key]
    REFERENCE_REGISTRY.append(rt)


def unregister_reference(key: str) -> None:
    global REFERENCE_REGISTRY
    REFERENCE_REGISTRY = [x for x in REFERENCE_REGISTRY if x.key != key]


def migrate_sql(rt: ReferenceTable, source_id: str, target_id: str) -> tuple[str, str]:
    """(dedup_delete_sql, migrate_update_sql) for one registered table."""
    t = rt.table
    oc = rt.object_column
    tc = rt.tag_column
    delete_sql = (
        f'DELETE FROM "{t}" WHERE "{tc}" = :source_id AND deleted_at IS NULL '
        f'AND EXISTS (SELECT 1 FROM "{t}" t2 '
        f'WHERE t2."{oc}" = "{t}"."{oc}" AND t2."{tc}" = :target_id '
        f'AND t2.deleted_at IS NULL)'
    )
    update_sql = (
        f'UPDATE "{t}" SET "{tc}" = :target_id, updated_at = now() '
        f'WHERE "{tc}" = :source_id AND deleted_at IS NULL'
    )
    return delete_sql, update_sql


# Default registrations for the stub reference tables shipped with this repo.
# S2-CRM and later tickets register their REAL tables the same way.
for _rt in (
    ReferenceTable(key="enterprise", table="crm_enterprise_tag_ref", object_column="object_id"),
    ReferenceTable(key="sd_entry", table="sd_entry_tag_ref", object_column="object_id"),
    ReferenceTable(key="capability_card", table="capability_card_tag_ref", object_column="object_id"),
    ReferenceTable(key="event", table="event_tag_ref", object_column="object_id"),
):
    register_reference(_rt)
