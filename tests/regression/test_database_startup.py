"""Offline startup diagnostics. Never use a real database URL in these tests."""
from unittest.mock import MagicMock, Mock

import psycopg
import pytest
from sqlalchemy.exc import OperationalError, TimeoutError as PoolTimeout

from app.database import engine as db


URI = ("postgresql://PRIVATE_USER:PRIVATE_PASSWORD@ep-PRIVATE-pooler.region.neon.tech:5432/"
       "PRIVATE_DATABASE?sslmode=verify-full&sslrootcert=system&channel_binding=require")


@pytest.fixture
def engine(monkeypatch):
    monkeypatch.setenv("WAYFARER_ENV", "production")
    monkeypatch.setenv("WAYFARER_DATABASE_URL", URI)
    instance = db.engine_for()
    monkeypatch.setattr(db, "engine_for", lambda: instance)
    try:
        yield instance
    finally:
        instance.dispose()


def check_failure(caplog, step, category, state="none"):
    with pytest.raises(db.Unavailable, match="Storage unavailable or migration required") as exc:
        db.connect()
    assert exc.value.__suppress_context__
    records = [r for r in caplog.records if r.name == "wayfarer.diagnostics"]
    assert len(records) == 1 and records[0].exc_info is None
    message = records[0].getMessage()
    assert f"step={step} category={category} sqlstate={state}" in message
    assert "endpoint=neon_pooler verify_full=True trust=system psycopg=" in message
    assert "libpq=" in message
    for private in ("PRIVATE", "postgresql://", "neon.tech", "SELECT ", "SECRET"):
        assert private not in caplog.text + str(exc.value) + repr(records[0].args)


@pytest.mark.parametrize("reason,category", [
    ("password authentication failed", "password_rejected"),
    ("could not translate host name", "dns"),
    ("endpoint ID is not specified", "endpoint_routing"),
    ("timeout expired", "connect_timeout"),
    ("connection refused", "connection_refused"),
    ("root certificate file does not exist", "tls_root"),
    ("SSL error: certificate verify failed", "tls_untrusted"),
    ("server certificate does not match host name", "tls_hostname"),
    ("channel binding required", "channel_binding"),
    ("too many clients", "connection_limit"),
    ('database "PRIVATE" does not exist', "database_missing"),
    ("invalid connection option", "driver_option"),
    ("unknown server rejection", "driver_error"),
])
def test_driver_startup_failure(engine, monkeypatch, caplog, reason, category):
    # Let SQLAlchemy wrap the actual Psycopg exception and exercise transaction().
    error = psycopg.OperationalError(reason + " " + URI + "\nSECRET")
    connect = Mock(side_effect=error)
    monkeypatch.setattr(engine.dialect, "connect", connect)
    check_failure(caplog, "connect", category)
    connect.assert_called_once()
    kwargs = connect.call_args.kwargs
    assert kwargs["connect_timeout"] == 4 and kwargs["sslmode"] == "verify-full"
    assert kwargs["sslrootcert"] == "system" and kwargs["channel_binding"] == "require"


@pytest.mark.parametrize("step,kind,state,category", [
    ("statement_timeout", psycopg.errors.InsufficientPrivilege, "42501", "permission_denied"),
    ("revision", psycopg.errors.UndefinedTable, "42P01", "relation_missing"),
    ("sandbox_schema", psycopg.errors.UndefinedColumn, "42703", "column_missing"),
    ("trip_schema", psycopg.errors.InsufficientPrivilege, "42501", "permission_denied"),
    ("transaction_exit", psycopg.errors.ConnectionFailure, "08006", "connection_lost"),
])
def test_probe_location(engine, monkeypatch, caplog, step, kind, state, category):
    cm = MagicMock()
    monkeypatch.setattr(engine, "begin", lambda: cm)
    conn = cm.__enter__.return_value
    conn.scalars.return_value.all.return_value = ["l001"]
    sql = db._SET_TIMEOUT if step == "statement_timeout" else "SELECT PRIVATE"
    failure = OperationalError(sql, {"private": "SECRET"}, kind("PRIVATE"))
    if step == "revision":
        conn.scalars.side_effect = failure
    elif step == "transaction_exit":
        cm.__exit__.side_effect = failure
    else:
        position = ["statement_timeout", "sandbox_schema", "trip_schema"].index(step)
        conn.execute.side_effect = [None] * position + [failure]
    check_failure(caplog, step, category, state)


def test_mismatched_revision_stops_before_tables(engine, monkeypatch, caplog):
    cm = MagicMock()
    monkeypatch.setattr(engine, "begin", lambda: cm)
    conn = cm.__enter__.return_value
    conn.scalars.return_value.all.return_value = ["SECRET"]
    check_failure(caplog, "revision", "revision_mismatch")
    conn.execute.assert_called_once()


def test_pool_timeout_quiet_on_readiness(engine, monkeypatch, caplog):
    monkeypatch.setattr(engine, "begin", Mock(side_effect=PoolTimeout("PRIVATE")))
    with pytest.raises(db.Unavailable):
        db.verify(engine)
    assert not caplog.records
    check_failure(caplog, "connect", "pool_timeout")


def test_production_configuration_failure(monkeypatch, caplog):
    monkeypatch.setenv("WAYFARER_ENV", "production")
    monkeypatch.setenv("WAYFARER_DATABASE_URL", URI.replace("verify-full", "require"))
    with pytest.raises(ValueError, match="Configure a PostgreSQL WAYFARER_DATABASE_URL"):
        db.connect()
    assert "category=verify_full_required" in caplog.text
    assert "PRIVATE" not in caplog.text
