"""smoke_check.py — live-boot smoke: uvicorn serves the merge API on a real
PostgreSQL 16 database; scripted sequence per the verification promise:
merge with per-type migrated counts -> SQL recheck (zero references left on
the source, zero duplicate (object, tag) pairs) -> re-running the same merge
returns 409 with state unchanged.

Run:  python tools/smoke_check.py
Requires a reachable PostgreSQL 16 instance; TEST_DATABASE_URL selects it
(database dropped/recreated and migrated per run).
"""
from __future__ import annotations

import os
import sys
import threading
import time
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

import httpx
import uvicorn
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADMIN_HEADERS = {"X-User-Id": "00000000-0000-0000-0000-00000000000c", "X-User-Role": "knowledge_admin"}
T0 = "2026-12-12T08:00:00Z"


def provision_and_seed(url: str):
    admin_url = str(make_url(url).set(database="postgres"))
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT", future=True)
    dbname = make_url(url).database
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{dbname}"'))
        conn.execute(text(f'CREATE DATABASE "{dbname}"'))
    admin.dispose()
    cfg = Config(os.path.join(BASE, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(BASE, "migrations"))
    os.environ["DATABASE_URL"] = url
    command.upgrade(cfg, "head")

    engine = create_engine(url, future=True)
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO taxonomy_dict (id, org_id, site_id, created_at, code, name,"
            " max_depth, owner_role) VALUES (gen_random_uuid(), gen_random_uuid(),"
            " gen_random_uuid(), :t, 'industry', '行业字典（虚构）', 3, 'knowledge_admin')"
        ), {"t": T0})
        did = conn.execute(text("SELECT id FROM taxonomy_dict LIMIT 1")).scalar_one()
        conn.execute(text(
            "INSERT INTO taxonomy_tag (id, org_id, site_id, created_at, dict_id, code,"
            " name, path, level, aliases, status)"
            " VALUES (:id, gen_random_uuid(), gen_random_uuid(), :t, :d, :c, :n, :p, 1,"
            " CAST(:al AS jsonb), 'active')"
        ), [
            {"id": str(uuid.uuid4()), "t": T0, "d": str(did), "c": "target-tag",
             "n": "目标标签（虚构）", "p": "/target-tag/", "al": "[]"},
            {"id": str(uuid.uuid4()), "t": T0, "d": str(did), "c": "source-tag",
             "n": "源标签（虚构）", "p": "/source-tag/", "al": "[]"},
        ])
        target = conn.execute(text("SELECT id FROM taxonomy_tag WHERE code='target-tag'")).scalar_one()
        source = conn.execute(text("SELECT id FROM taxonomy_tag WHERE code='source-tag'")).scalar_one()
        refs = []
        for table, key in (("crm_enterprise_tag_ref", "enterprise"),
                           ("sd_entry_tag_ref", "sd_entry")):
            obj = str(uuid.uuid4())
            conn.execute(text(
                f'INSERT INTO "{table}" (id, org_id, site_id, created_at, object_id, tag_id)'
                " VALUES (gen_random_uuid(), gen_random_uuid(), gen_random_uuid(), :t, :o, :s)"
            ), {"t": T0, "o": obj, "s": str(source)})
            # duplicate pair: same object already pointing at the target
            conn.execute(text(
                f'INSERT INTO "{table}" (id, org_id, site_id, created_at, object_id, tag_id)'
                " VALUES (gen_random_uuid(), gen_random_uuid(), gen_random_uuid(), :t, :o, :tg)"
            ), {"t": T0, "o": obj, "tg": str(target)})
            refs.append((table, key))
        for table, key in (("capability_card_tag_ref", "capability_card"),
                           ("event_tag_ref", "event")):
            conn.execute(text(
                f'INSERT INTO "{table}" (id, org_id, site_id, created_at, object_id, tag_id)'
                " VALUES (gen_random_uuid(), gen_random_uuid(), gen_random_uuid(), :t, :o, :s)"
            ), {"t": T0, "o": str(uuid.uuid4()), "s": str(source)})
            refs.append((table, key))
    engine.dispose()
    return str(target), str(source), refs


def main() -> int:
    url = os.environ.get(
        "TEST_DATABASE_URL",
        "postgresql+psycopg2://postgres@127.0.0.1:5433/tag_merge_smoke",
    )
    target, source, refs = provision_and_seed(url)

    from tag_merge.api import create_app

    port = 8766
    config = uvicorn.Config(create_app(url), host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(100):
        time.sleep(0.1)
        if server.started:
            break

    base = f"http://127.0.0.1:{port}"
    with httpx.Client(base_url=base, headers=ADMIN_HEADERS, timeout=30) as c:
        r = c.post(f"/api/taxonomy/tags/{source}/merge", json={"into_id": target})
        print(f"POST /api/taxonomy/tags/{source[:8]}.../merge -> {r.status_code}")
        result = r.json()["result"]
        print("  references:", {k: v for k, v in result["references"].items()})
        print(f"  aliases_updated={result['aliases_updated']}")

        engine = create_engine(url, future=True)
        with engine.connect() as conn:
            n_source_refs = sum(
                conn.execute(text(f'SELECT count(*) FROM "{t}" WHERE tag_id=:s'),
                             {"s": source}).scalar_one()
                for t, _ in refs
            )
            print(f"  psql check: references left on source = {n_source_refs}")
            dup = sum(
                conn.execute(text(
                    f'SELECT count(*) FROM "{t}" t WHERE deleted_at IS NULL AND EXISTS ('
                    f'SELECT 1 FROM "{t}" t2 WHERE t2.object_id = t.object_id'
                    f' AND t2.tag_id = t.tag_id AND t2.id != t.id AND t2.deleted_at IS NULL)'
                )).scalar_one()
                for t, _ in refs
            )
            print(f"  psql check: duplicate (object, tag) pairs = {dup}")
        engine.dispose()

        r2 = c.post(f"/api/taxonomy/tags/{source}/merge", json={"into_id": target})
        print(f"POST same merge again -> {r2.status_code} {r2.json()}")
        passed = (
            r.status_code == 200 and n_source_refs == 0 and dup == 0
            and r2.status_code == 409
        )

    server.should_exit = True
    time.sleep(0.5)
    print("SMOKE " + ("PASS" if passed else "FAIL"))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
