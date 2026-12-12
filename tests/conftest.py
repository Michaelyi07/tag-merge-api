"""Test fixtures: fresh PostgreSQL 16 database + real Alembic migration per run.

  TEST_DATABASE_URL — default
  postgresql+psycopg2://postgres@127.0.0.1:5433/tag_merge_test
"""
from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ORG_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
SITE_ID = uuid.UUID("00000000-0000-0000-0000-000000000002")
ADMIN_ID = uuid.UUID("00000000-0000-0000-0000-00000000000c")
ADMIN_HEADERS = {"X-User-Id": str(ADMIN_ID), "X-User-Role": "knowledge_admin"}


def _test_url() -> str:
    return os.environ.get(
        "TEST_DATABASE_URL",
        "postgresql+psycopg2://postgres@127.0.0.1:5433/tag_merge_test",
    )


@pytest.fixture(scope="session")
def db_url() -> str:
    url = _test_url()
    admin_url = str(make_url(url).set(database="postgres"))
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT", future=True)
    dbname = make_url(url).database
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{dbname}"'))
        conn.execute(text(f'CREATE DATABASE "{dbname}"'))
    admin.dispose()
    return url


@pytest.fixture(scope="session")
def alembic_cfg() -> Config:
    cfg = Config(os.path.join(BASE_DIR, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(BASE_DIR, "migrations"))
    return cfg


@pytest.fixture(scope="session")
def migrated_engine(db_url: str, alembic_cfg: Config):
    os.environ["DATABASE_URL"] = db_url
    command.upgrade(alembic_cfg, "head")
    engine = create_engine(db_url, future=True)
    yield engine
    engine.dispose()
    command.downgrade(alembic_cfg, "base")


@pytest.fixture()
def clean_db(migrated_engine):
    yield
    with migrated_engine.begin() as conn:
        conn.execute(text(
            "TRUNCATE event_outbox, crm_enterprise_tag_ref, sd_entry_tag_ref,"
            " capability_card_tag_ref, event_tag_ref, taxonomy_tag, taxonomy_dict CASCADE"
        ))


@pytest.fixture()
def client(migrated_engine):
    from tag_merge.api import create_app

    with TestClient(create_app(migrated_engine.url)) as c:
        yield c


@pytest.fixture()
def authed_client(client, clean_db):
    client.headers.update(ADMIN_HEADERS)
    return client


T0 = datetime(2026, 12, 1, 8, 0, 0, tzinfo=timezone.utc)


def seed_dict(engine, code: str = "industry") -> uuid.UUID:
    did = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO taxonomy_dict (id, org_id, site_id, created_at, code, name,"
            " max_depth, owner_role) VALUES (:id, :o, :s, :t, :c, :n, 3, 'knowledge_admin')"
        ), {"id": str(did), "o": str(ORG_ID), "s": str(SITE_ID), "t": T0.isoformat(),
            "c": code, "n": f"{code} 字典（虚构）"})
    return did


def seed_tag(engine, dict_id: uuid.UUID, code: str, name: str,
             status: str = "active", aliases: list | None = None) -> uuid.UUID:
    tid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO taxonomy_tag (id, org_id, site_id, created_at, dict_id, code,"
            " name, path, level, aliases, status)"
            " VALUES (:id, :o, :s, :t, :d, :c, :n, :p, 1, CAST(:al AS jsonb), :st)"
        ), {"id": str(tid), "o": str(ORG_ID), "s": str(SITE_ID), "t": T0.isoformat(),
            "d": str(dict_id), "c": code, "n": name, "p": f"/{code}/", "level": 1,
            "al": json.dumps(aliases or [], ensure_ascii=False), "st": status})
    return tid


def seed_ref(engine, table: str, object_id: uuid.UUID, tag_id: uuid.UUID) -> uuid.UUID:
    rid = uuid.uuid4()
    with engine.begin() as conn:
        conn.execute(text(
            f'INSERT INTO "{table}" (id, org_id, site_id, created_at, object_id, tag_id)'
            " VALUES (:id, :o, :s, :t, :obj, :tag)"
        ), {"id": str(rid), "o": str(ORG_ID), "s": str(SITE_ID), "t": T0.isoformat(),
            "obj": str(object_id), "tag": str(tag_id)})
    return rid


def fetch_all(engine, sql: str, params: dict | None = None):
    with engine.connect() as conn:
        return conn.execute(text(sql), params or {}).all()
