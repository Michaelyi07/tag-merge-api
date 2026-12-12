"""AC3 + validation edges: cross-dictionary 400, 404 unknown ids, 400
self-merge/deprecated target, 409 already-merged targets, RBAC gate,
registry extension contract."""
from __future__ import annotations

import uuid

from tag_merge.registry import ReferenceTable, register_reference, unregister_reference
from tests.conftest import fetch_all, seed_dict, seed_ref, seed_tag


def test_cross_dictionary_400(authed_client, migrated_engine):
    d1 = seed_dict(migrated_engine, "industry")
    d2 = seed_dict(migrated_engine, "demand")
    source = seed_tag(migrated_engine, d1, "s-x", "源（虚构）")
    target = seed_tag(migrated_engine, d2, "t-x", "目标（虚构）")
    resp = authed_client.post(f"/api/taxonomy/tags/{source}/merge", json={"into_id": str(target)})
    assert resp.status_code == 400
    assert "cross-dictionary" in resp.json()["detail"]
    # State untouched.
    src = fetch_all(migrated_engine,
                    "SELECT status, merged_into_id FROM taxonomy_tag WHERE id=:id",
                    {"id": str(source)})[0]
    assert src[0] == "active" and src[1] is None


def test_unknown_ids_404(authed_client, migrated_engine):
    d = seed_dict(migrated_engine, "industry")
    target = seed_tag(migrated_engine, d, "t1", "目标（虚构）")
    ghost = uuid.uuid4()
    r1 = authed_client.post(f"/api/taxonomy/tags/{ghost}/merge", json={"into_id": str(target)})
    r2 = authed_client.post(f"/api/taxonomy/tags/{target}/merge", json={"into_id": str(ghost)})
    assert r1.status_code == 404 and "source" in r1.json()["detail"]
    assert r2.status_code == 404 and "target" in r2.json()["detail"]


def test_self_merge_400(authed_client, migrated_engine):
    d = seed_dict(migrated_engine, "industry")
    tag = seed_tag(migrated_engine, d, "s1", "自合并（虚构）")
    resp = authed_client.post(f"/api/taxonomy/tags/{tag}/merge", json={"into_id": str(tag)})
    assert resp.status_code == 409 and "itself" in resp.json()["detail"]


def test_merge_into_merged_target_409(authed_client, migrated_engine):
    d = seed_dict(migrated_engine, "industry")
    target = seed_tag(migrated_engine, d, "t1", "目标（虚构）")
    source = seed_tag(migrated_engine, d, "s1", "源（虚构）")
    other = seed_tag(migrated_engine, d, "o1", "其他源（虚构）")
    assert authed_client.post(
        f"/api/taxonomy/tags/{source}/merge", json={"into_id": str(target)}
    ).status_code == 200
    # source now has status='merged'; it can no longer be a merge TARGET,
    # and the retry of the same merge is rejected as well.
    resp = authed_client.post(f"/api/taxonomy/tags/{other}/merge", json={"into_id": str(source)})
    assert resp.status_code == 409 and "already merged" in resp.json()["detail"]
    resp2 = authed_client.post(f"/api/taxonomy/tags/{source}/merge", json={"into_id": str(target)})
    assert resp2.status_code == 409 and "already merged" in resp2.json()["detail"]
    src = fetch_all(migrated_engine,
                    "SELECT status, merged_into_id FROM taxonomy_tag WHERE id=:id",
                    {"id": str(source)})[0]
    assert src[0] == "merged" and str(src[1]) == str(target)  # state unchanged by the retries


def test_merge_into_deprecated_target_400(authed_client, migrated_engine):
    d = seed_dict(migrated_engine, "industry")
    target = seed_tag(migrated_engine, d, "t1", "废弃目标（虚构）", status="deprecated")
    source = seed_tag(migrated_engine, d, "s1", "源（虚构）")
    resp = authed_client.post(f"/api/taxonomy/tags/{source}/merge", json={"into_id": str(target)})
    assert resp.status_code == 400 and "deprecated" in resp.json()["detail"]


def test_review_requires_reviewer_role(client, migrated_engine):
    d = seed_dict(migrated_engine, "industry")
    tag = seed_tag(migrated_engine, d, "s1", "源（虚构）")
    target = seed_tag(migrated_engine, d, "t1", "目标（虚构）")
    assert client.post(
        f"/api/taxonomy/tags/{tag}/merge", json={"into_id": str(target)}
    ).status_code == 403
    client.headers.update({"X-User-Id": str(uuid.uuid4()), "X-User-Role": "member"})
    assert client.post(
        f"/api/taxonomy/tags/{tag}/merge", json={"into_id": str(target)}
    ).status_code == 403


def test_registry_extension_contract(migrated_engine):
    """Later tickets register their reference tables without core changes."""
    before = len(__import__("tag_merge.registry", fromlist=["REFERENCE_REGISTRY"]).REFERENCE_REGISTRY)
    rt = ReferenceTable(key="ticket_stub", table="capability_card_tag_ref", object_column="object_id")
    register_reference(rt)
    after = __import__("tag_merge.registry", fromlist=["REFERENCE_REGISTRY"]).REFERENCE_REGISTRY
    assert len(after) == before + 1
    assert after[-1].key == "ticket_stub"
    unregister_reference("ticket_stub")
    assert len(__import__("tag_merge.registry", fromlist=["REFERENCE_REGISTRY"]).REFERENCE_REGISTRY) == before


def test_merge_sql_shape():
    from tag_merge.registry import ReferenceTable, migrate_sql
    rt = ReferenceTable(key="x", table="ref_x", object_column="object_id")
    del_sql, upd_sql = migrate_sql(rt, "SRC", "TGT")
    assert '"tag_id" = :source_id' in del_sql and '"tag_id" = :target_id' in upd_sql
    assert "deleted_at IS NULL" in del_sql and "deleted_at IS NULL" in upd_sql


def test_openapi_documents_merge_endpoint(migrated_engine):
    from tag_merge.api import create_app
    paths = create_app(migrated_engine.url).openapi()["paths"]
    assert "/api/taxonomy/tags/{tag_id}/merge" in paths
