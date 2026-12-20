"""PostgreSQL-only driver selection and bounded synchronous transactions."""
import logging
import os
from contextlib import contextmanager

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from sqlalchemy.exc import TimeoutError as PoolTimeout

from app.core import operations as ops


_logger = logging.getLogger("wayfarer.diagnostics")
_SET_TIMEOUT = "SET LOCAL statement_timeout = '5s'"
_STATES = {
    "28P01": "password_rejected", "28000": "authorization_rejected",
    "3D000": "database_missing", "3F000": "schema_missing",
    "42501": "permission_denied", "42P01": "relation_missing",
    "42703": "column_missing", "57014": "query_cancelled",
    "53300": "connection_limit", "57P03": "server_unavailable",
    "08001": "connection_failed", "08006": "connection_lost",
    "26000": "prepared_statement_missing", "42P05": "prepared_statement_conflict",
}

# Startup failures from libpq often lack SQLSTATE. Match locally and emit
# only fixed labels. Never pass an exception, SQL or connection fields to logging.
_CONNECT_ERRORS = (
    ("tls_hostname", ("does not match host name", "hostname mismatch")),
    ("tls_root", ("root certificate file", "could not load root certificate",
                  "could not load system root certificates")),
    ("tls_untrusted", ("certificate verify failed", "unable to get local issuer")),
    ("channel_binding", ("channel binding required", "channel binding is required",
                         "server does not support channel binding", "invalid channel_binding value")),
    ("password_rejected", ("password authentication failed", "no password supplied")),
    ("authorization_rejected", ("authentication failed", "no pg_hba.conf entry")),
    ("endpoint_routing", ("endpoint id", "endpoint not found", "endpoint is disabled",
                          "endpoint is not specified", "project is not found")),
    ("dns", ("could not translate host", "failed to resolve host", "getaddrinfo",
             "name or service not known", "temporary failure in name resolution")),
    ("connect_timeout", ("timeout expired", "timed out", "connection timeout", "timeout reached")),
    ("connection_refused", ("connection refused", "actively refused")),
    ("network_unreachable", ("network is unreachable", "no route to host")),
    ("connection_limit", ("too many connections", "too many clients", "remaining connection slots")),
    ("driver_option", ("invalid connection option", "invalid sslmode", "invalid sslrootcert")),
    ("tls_handshake", ("ssl error", "does not support ssl", "tls handshake")),
)


def _classify(error):
    if isinstance(error, PoolTimeout):
        return "pool_timeout", "none"
    original = error.orig if isinstance(error, DBAPIError) else error
    state = getattr(original, "sqlstate", None)
    if isinstance(state, str) and state in _STATES:
        return _STATES[state], state
    if isinstance(original, TimeoutError):
        return "timeout", "none"
    if isinstance(error, DBAPIError):
        message = str(original).lower()
        if 'database "' in message and "does not exist" in message:
            return "database_missing", "none"
        for category, fragments in _CONNECT_ERRORS:
            if any(fragment in message for fragment in fragments):
                return category, "none"
        return "driver_error", "none"
    return "unexpected", "none"


def _startup_failure(stage, error, engine):
    # transaction() deliberately replaces SQLAlchemy exceptions for callers.
    if isinstance(error, Unavailable) and isinstance(error.__context__, SQLAlchemyError):
        error = error.__context__
    if stage == "connect" and getattr(error, "statement", None) == _SET_TIMEOUT:
        stage = "statement_timeout"
    category, state = _classify(error)
    if stage == "revision" and isinstance(error, Unavailable):
        category = "revision_mismatch"
    url = engine.url
    root = url.query.get("sslrootcert") or os.getenv("PGSSLROOTCERT")
    trust = "system" if root == "system" else "explicit" if root else "default"
    host = (url.host or "").lower()
    endpoint = "other"
    if host.endswith(".neon.tech"):
        endpoint = "neon_pooler" if host.split(".")[0].endswith("-pooler") else "neon_direct"
    driver = engine.dialect.dbapi
    _logger.error(
        "stage=db_startup step=%s category=%s sqlstate=%s endpoint=%s "
        "verify_full=%s trust=%s psycopg=%s libpq=%d",
        stage, category, state, endpoint, url.query.get("sslmode") == "verify-full",
        trust, driver.__version__, driver.pq.version(),
    )


class Unavailable(Exception):
    pass


def engine_for():
    category = "url_missing"
    try:
        value = os.environ["WAYFARER_DATABASE_URL"]
        category = "url_invalid"
        url = make_url(value)
        if url.drivername not in {"postgresql", "postgresql+psycopg"} or not url.database:
            raise ValueError()
        if os.getenv("WAYFARER_ENV", "development") != "development":
            if url.query.get("sslmode") != "verify-full":
                category = "verify_full_required"
                raise ValueError()
            if not url.username or not url.password or not url.host:
                category = "connection_fields_missing"
                raise ValueError()
        category = "driver_initialization"
        return create_engine(url.set(drivername="postgresql+psycopg"), pool_size=4, max_overflow=0,
                             pool_timeout=4, pool_pre_ping=True, hide_parameters=True,
                             connect_args={"connect_timeout": 4})
    except Exception:
        _logger.error("stage=db_startup step=configuration category=%s", category)
        raise ValueError("Configure a PostgreSQL WAYFARER_DATABASE_URL") from None


@contextmanager
def transaction(engine):
    try:
        with engine.begin() as conn:
            conn.execute(text(_SET_TIMEOUT))
            yield conn
    except SQLAlchemyError:
        ops.record("database_failure")
        raise Unavailable("Storage unavailable") from None


def verify(engine, *, startup=False):
    stage = "connect"
    try:
        with transaction(engine) as conn:
            stage = "revision"
            if conn.scalars(text("SELECT version_num FROM alembic_version")).all() != ["l001"]:
                raise Unavailable()
            stage = "sandbox_schema"
            conn.execute(text("SELECT o.digest,d.approved,a.consumed_at,b.state,r.reference,e.seq FROM "
                              "sandbox_offers o,sandbox_decisions d,sandbox_approvals a,sandbox_attempts b,"
                              "sandbox_receipts r,sandbox_events e LIMIT 0"))
            stage = "trip_schema"
            conn.execute(text("SELECT s.owner,c.id,m.position,t.id,r.snapshot FROM sessions s, conversations c, "
                              "messages m, trips t, trip_revisions r LIMIT 0"))
            stage = "transaction_exit"
    except Exception as error:
        if startup:
            try:
                _startup_failure(stage, error, engine)
            except Exception:
                # Diagnostics must never replace the original storage failure.
                _logger.error("stage=db_startup step=%s category=unclassified", stage)
        raise


def connect():
    engine = engine_for()
    try:
        verify(engine, startup=True)
        return engine
    except Exception:
        ops.record("database_connect_failure")
        engine.dispose()
        raise Unavailable("Storage unavailable or migration required") from None
