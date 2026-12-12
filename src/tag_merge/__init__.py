"""tag_merge — Tag merging with reference migration and alias retention.

Tables (schema shapes verbatim from the sibling Dictionary & Tag Center ticket;
README documents the stub/integration boundary):
  - taxonomy_dict / taxonomy_tag   dictionaries and tags (merge operates here)
  - crm_enterprise_tag_ref etc.    stub reference tables registered in the
                                   ReferenceRegistry (S2-CRM & siblings own the
                                   real ones; registration is a runtime API)
  - event_outbox                   taxonomy.tag_merged events (outbox pattern)

Unified conventions: every business table carries id (UUID), org_id, site_id,
created_at, created_by, updated_at, deleted_at (soft delete).
Status vocabulary (sibling ticket, verbatim): draft / pending_review / active /
deprecated / merged.
"""
from tag_merge.models import (
    TAG_STATUSES,
    Base,
    CapabilityCardTagRef,
    CrmEnterpriseTagRef,
    EventOutbox,
    EventTagRef,
    SdEntryTagRef,
    TaxonomyDict,
    TaxonomyTag,
)
from tag_merge.registry import ReferenceTable, REFERENCE_REGISTRY, register_reference

__all__ = [
    "TAG_STATUSES",
    "Base",
    "CapabilityCardTagRef",
    "CrmEnterpriseTagRef",
    "EventOutbox",
    "EventTagRef",
    "SdEntryTagRef",
    "TaxonomyDict",
    "TaxonomyTag",
    "ReferenceTable",
    "REFERENCE_REGISTRY",
    "register_reference",
]
