"""Engine factory. Connection settings come exclusively from the environment.

DATABASE_URL — SQLAlchemy URL for the application database, e.g.:
    postgresql+psycopg2://user:password@host:5433/dbname
No credentials are ever hard-coded in this package.
"""
from __future__ import annotations

import os

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine


def make_engine(url: str | None = None) -> Engine:
    """Create an engine from ``url`` or from the ``DATABASE_URL`` env var."""
    resolved = url or os.environ.get("DATABASE_URL")
    if not resolved:
        raise RuntimeError(
            "DATABASE_URL is not set; configuration must come from the environment"
        )
    return create_engine(resolved, future=True)
