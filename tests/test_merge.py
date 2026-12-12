"""AC1: after merging, all references point to the target tag and there are
no duplicate references. Alias retention + lifecycle flip + outbox event."""
from __future__ import annotations

import uuid

from tests.conftest import fetch_all, seed_dict, seed_ref, seed_tag

REF_TABLES = ["crm_enterprise_tag_ref", "sd_entry_tag_ref",
              "capability_card_tag_ref", "event_tag_ref"]


def test_merge_migrates_all_refs_dedup(authed_client, migrated_engine):
    d1 = seed_dict(migrated_engine, "industry")
    target = seed_tag(migrated_engine, d1, "ai-label", "人工智能标签（虚构）",
                      aliases=["AI 标签"])
    source = seed_tag(migrated_engine, d1, "ml-label", "机器学习标签（虚构）")

    # Reference rows across all four registered types:
    #  - plain refs to migrate
    #  - a duplicate pair (object already pointing at target) -> must be deleted
    plain = {}
    for t in REF_TABLES:
        plain[t] = seed_ref(migrated_engine, t, uuid.uuid4(), source)
    dup_rows = {}
    for t in REF_TABLES[:2]:  # duplicate (object, target) pair on two types
        dup_obj = uuid.uuid4()  # one object, already pointing at the target
        dup_rows[t] = seed_ref(migrated_engine, t, dup_obj, source)
        seed_ref(migrated_engine, t, dup_obj, target)

    resp = authed_client.post(
        f"/api/taxonomy/tags/{source}/merge", json={"into_id": str(target)}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is True
    refs = body["result"]["references"]
    # migrated counts: plain rows minus the deleted duplicate rows
    for t in REF_TABLES:
        key = dict(zip(REF_TABLES, ["enterprise", "sd_entry", "capability_card", "event"]))[t]
        assert refs[key]["migrated"] == 1  # the plain reference row migrates
        assert refs[key]["deduplicated"] == (1 if t in dup_rows else 0)

    # Every live reference row points at the target; zero duplicates.
    for t in REF_TABLES:
        rows = fetch_all(
            migrated_engine,
            f"SELECT object_id, tag_id FROM \"{t}\" WHERE deleted_at IS NULL",
        )
        assert rows, f"{t} must still hold references"
        assert all(str(r[1]) == str(target) for r in rows)
        objs = [str(r[0]) for r in rows]
        assert len(objs) == len(set(objs)), "no duplicate (object, tag) pairs"

    # Alias retention + lifecycle flip.
    tag = fetch_all(migrated_engine,
                    "SELECT status, merged_into_id, aliases FROM taxonomy_tag WHERE id=:id",
                    {"id": str(target)})[0]
    assert tag[0] == "active"
    assert "机器学习标签（虚构）" in tag[2] and "AI 标签" in tag[2]
    src = fetch_all(migrated_engine,
                    "SELECT status, merged_into_id FROM taxonomy_tag WHERE id=:id",
                    {"id": str(source)})[0]
    assert src[0] == "merged" and str(src[1]) == str(target)

    # Outbox event with per-type counts.
    ev = fetch_all(migrated_engine,
                   "SELECT event_type, payload FROM event_outbox WHERE dispatched_at IS NULL")
    assert len(ev) == 1
    assert ev[0][0] == "taxonomy.tag_merged"
    p = ev[0][1]
    assert p["source_id"] == str(source) and p["target_id"] == str(target)
    assert set(p["references"].keys()) == {"enterprise", "sd_entry", "capability_card", "event"}
    assert p["references"]["enterprise"]["deduplicated"] == 1


def test_alias_append_idempotent(authed_client, migrated_engine):
    d = seed_dict(migrated_engine, "demand")
    target = seed_tag(migrated_engine, d, "t-target", "目标标签（虚构）", aliases=["源标签（虚构）"])
    source = seed_tag(migrated_engine, d, "t-source", "源标签（虚构）")
    resp = authed_client.post(f"/api/taxonomy/tags/{source}/merge", json={"into_id": str(target)})
    assert resp.status_code == 200
    assert body_alias_updated(resp) is False  # skipped, not duplicated
    aliases = fetch_all(migrated_engine, "SELECT aliases FROM taxonomy_tag WHERE id=:id",
                        {"id": str(target)})[0][0]
    assert aliases.count("源标签（虚构）") == 1
    # No duplicate entries in the target alias list after merge (uniqueness).
    assert len(aliases) == len(set(aliases))


def body_alias_updated(resp) -> bool:
    return resp.json()["result"]["aliases_updated"]
