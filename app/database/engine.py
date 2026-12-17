"""PostgreSQL-only driver selection and bounded synchronous transactions."""
import os
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError


class Unavailable(Exception):
    pass


def engine_for():
    try:
        url = make_url(os.environ["WAYFARER_DATABASE_URL"])
        if url.drivername not in {"postgresql", "postgresql+psycopg"} or not url.database:
            raise ValueError()
        if os.getenv("WAYFARER_ENV", "development") != "development":
            if not url.username or not url.password or not url.host:
                raise ValueError()
        return create_engine(url.set(drivername="postgresql+psycopg"), pool_size=4, max_overflow=0,
                             pool_timeout=4, pool_pre_ping=True, hide_parameters=True,
                             connect_args={"connect_timeout": 4})
    except Exception:
        raise ValueError("Configure a PostgreSQL WAYFARER_DATABASE_URL") from None


@contextmanager
def transaction(engine):
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL statement_timeout = '5s'"))
            yield conn
    except SQLAlchemyError:
        raise Unavailable("Storage unavailable") from None


def connect():
    engine = engine_for()
    try:
        with transaction(engine) as conn:
            if conn.scalar(text("SELECT version_num FROM alembic_version")) != "f001":
                raise Unavailable()
            conn.execute(text("SELECT 1 FROM sessions, conversations, messages, trips, trip_revisions LIMIT 0"))
        return engine
    except Exception:
        engine.dispose()
        raise Unavailable("Storage unavailable or migration required") from None
