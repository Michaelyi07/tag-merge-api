"""FastAPI application: POST /api/taxonomy/tags/{id}/merge {into_id}.

One endpoint, one transaction. Validation errors carry explicit statuses:
404 unknown ids; 400 cross-dictionary / deprecated target; 409 self-merge or
already-merged. Any unexpected database failure propagates after rollback,
leaving the source tag's state unchanged. Review rights go through the IAM
stub (same as the sibling review-queue ticket)."""
from __future__ import annotations

import os
import uuid
from contextlib import contextmanager

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session, sessionmaker

from tag_merge.db import make_engine
from tag_merge.service import MergeError, merge_tags

REVIEWER_ROLE = os.environ.get("REVIEWER_ROLE", "knowledge_admin")  # IAM stub


def require_reviewer(
    x_user_id: str | None = Header(default=None),
    x_user_role: str | None = Header(default=None),
) -> uuid.UUID:
    """IAM stub: reviewer/admin role gate. Replaced by the real IAM dependency."""
    if not x_user_id or not x_user_role:
        raise HTTPException(status_code=403, detail="reviewer identity required (IAM stub)")
    try:
        uid = uuid.UUID(x_user_id)
    except ValueError:
        raise HTTPException(status_code=403, detail="invalid X-User-Id")
    if x_user_role != REVIEWER_ROLE:
        raise HTTPException(status_code=403, detail="reviewer role required")
    return uid


class MergeBody(BaseModel):
    into_id: uuid.UUID


def create_app(database_url: str | None = None) -> FastAPI:
    """App factory. DB URL from the argument or DATABASE_URL env var only."""
    engine = make_engine(database_url)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)

    @contextmanager
    def db_session() -> Session:
        s = session_factory()
        try:
            yield s
        finally:
            s.close()

    app = FastAPI(
        title="Taxonomy Tag Merge API",
        description="Tag merging with reference migration and alias retention "
        "(registry-registered reference tables, single transaction, outbox event).",
        version="1.0.0",
    )

    @app.post("/api/taxonomy/tags/{tag_id}/merge")
    def merge_tag(
        tag_id: uuid.UUID,
        body: MergeBody,
        reviewer_id: uuid.UUID = Depends(require_reviewer),
    ) -> dict:
        with db_session() as session:
            try:
                payload = merge_tags(session, tag_id, body.into_id, reviewer_id)
                session.commit()
            except MergeError as exc:
                session.rollback()
                raise HTTPException(status_code=exc.status_code, detail=exc.message)
            except Exception:
                # Mid-migration failure: roll the whole transaction back so the
                # source tag's state remains exactly unchanged; report 500.
                session.rollback()
                return JSONResponse(status_code=500,
                                    content={"detail": "merge failed mid-migration and was rolled back"})
            return {"ok": True, "result": payload}

    return app
