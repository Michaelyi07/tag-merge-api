"""AC2: if the migration fails midway, the entire operation is rolled back and
the source tag's state remains unchanged. Plus idempotent retry."""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text

from tests.conftest import fetch_all, seed_dict, seed_ref, seed_tag


def _seed_pair(migrated_engine):
    d = seed_dict(migrated_engine, "industry")
    target = seed_tag(migrated_engine, d, "t-code", "目标标签（虚构）")
    source = seed_tag(migrated_engine, d, "s-code", "源标签（虚构）")
    # 2 refs on the FIRST registered table (would migrate), 2 on the SECOND
    # (the injected failure point), 1 on each remaining table.
    first = [
        seed_ref(migrated_engine, "crm_enterprise_tag_ref", uuid.uuid4(), source),
        seed_ref(migrated_engine, "crm_enterprise_tag_ref", uuid.uuid4(), source),
    ]
    second = [
        seed_ref(migrated_engine, "sd_entry_tag_ref", uuid.uuid4(), source),
        seed_ref(migrated_engine, "sd_entry_tag_ref", uuid.uuid4(), source),
    ]
    third = seed_ref(migrated_engine, "capability_card_tag_ref", uuid.uuid4(), source)
    fourth = seed_ref(migrated_engine, "event_tag_ref", uuid.uuid4(), source)
    return target, source, first, second, third, fourth


def test_rollback_midway_failure(authed_client, migrated_engine):
    target, source, first, second, third, fourth = _seed_pair(migrated_engine)

    # Inject failure: a BEFORE UPDATE trigger on the second registered table
    # raises on any update of its references (simulates a mid-migration crash
    # after the first table has already been migrated).
    with migrated_engine.begin() as conn:
        conn.execute(text("""
            CREATE FUNCTION _fail_sd_entry() RETURNS trigger AS $$
            BEGIN
                RAISE EXCEPTION 'injected mid-migration failure (test fixture)';
            END;
            $$ LANGUAGE plpgsql;
        """))
        conn.execute(text("""
            CREATE TRIGGER trg_fail_sd_entry BEFORE UPDATE ON sd_entry_tag_ref
            FOR EACH ROW EXECUTE FUNCTION _fail_sd_entry();
        """))

    resp = authed_client.post(
        f"/api/taxonomy/tags/{source}/merge", json={"into_id": str(target)}
    )
    assert resp.status_code == 500  # unexpected DB failure after rollback

    # Entire operation rolled back: references unchanged, source state intact.
    for rid in first + second + [third, fourth]:
        row = fetch_all(migrated_engine,
                        "SELECT tag_id FROM crm_enterprise_tag_ref WHERE id=:id"
                        " UNION ALL SELECT tag_id FROM sd_entry_tag_ref WHERE id=:id"
                        " UNION ALL SELECT tag_id FROM capability_card_tag_ref WHERE id=:id"
                        " UNION ALL SELECT tag_id FROM event_tag_ref WHERE id=:id",
                        {"id": str(rid)})
        assert row, f"reference {rid} must still exist"
        assert str(row[0][0]) == str(source), "all references must still point at source"
    src = fetch_all(migrated_engine,
                    "SELECT status, merged_into_id, name, aliases FROM taxonomy_tag WHERE id=:id",
                    {"id": str(source)})[0]
    assert src[0] == "active" and src[1] is None, "source tag state unchanged"
    tgt = fetch_all(migrated_engine,
                    "SELECT aliases FROM taxonomy_tag WHERE id=:id",
                    {"id": str(target)})[0]
    assert "源标签（虚构）" not in tgt[0], "no alias added on rollback"
    assert fetch_all(migrated_engine, "SELECT count(*) FROM event_outbox")[0][0] == 0

    # Idempotent retry: remove the fixture, merge again successfully.
    with migrated_engine.begin() as conn:
        conn.execute(text("DROP TRIGGER trg_fail_sd_entry ON sd_entry_tag_ref"))
        conn.execute(text("DROP FUNCTION _fail_sd_entry()"))
    resp2 = authed_client.post(
        f"/api/taxonomy/tags/{source}/merge", json={"into_id": str(target)}
    )
    assert resp2.status_code == 200
    for rid in first + second + [third, fourth]:
        row = fetch_all(migrated_engine,
                        "SELECT tag_id FROM crm_enterprise_tag_ref WHERE id=:id"
                        " UNION ALL SELECT tag_id FROM sd_entry_tag_ref WHERE id=:id"
                        " UNION ALL SELECT tag_id FROM capability_card_tag_ref WHERE id=:id"
                        " UNION ALL SELECT tag_id FROM event_tag_ref WHERE id=:id",
                        {"id": str(rid)})
        assert str(row[0][0]) == str(target), "retry migrates everything"
    assert fetch_all(migrated_engine, "SELECT count(*) FROM event_outbox")[0][0] == 1


def test_same_merge_retry_returns_409(authed_client, migrated_engine):
    d = seed_dict(migrated_engine, "industry")
    target = seed_tag(migrated_engine, d, "t1", "目标（虚构）")
    source = seed_tag(migrated_engine, d, "s1", "源（虚构）")
    r1 = authed_client.post(f"/api/taxonomy/tags/{source}/merge", json={"into_id": str(target)})
    assert r1.status_code == 200
    r2 = authed_client.post(f"/api/taxonomy/tags/{source}/merge", json={"into_id": str(target)})
    assert r2.status_code == 409 and "already merged" in r2.json()["detail"]
    src = fetch_all(migrated_engine,
                    "SELECT status, merged_into_id FROM taxonomy_tag WHERE id=:id",
                    {"id": str(source)})[0]
    assert src[0] == "merged" and str(src[1]) == str(target)  # state unchanged by the retry
