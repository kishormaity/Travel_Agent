import os
import socket
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

# Keep offline invocations independent of the developer's .env and credentials.
OFFLINE_FILES = {
    "test_engineering.py", "test_evaluation.py",
    "test_persistence.py", "test_geographic_and_hotel_hardening.py", "test_hasdata_accommodation.py",
    "test_flight_quality_reliability.py", "test_flight_data_integrity.py",
    "test_rajasthan_reliability.py", "test_tools.py",
    "test_api_endpoints.py", "test_dag_validation.py", "test_scheduler.py",
    "test_resilience.py", "test_response_formatting.py", "test_state_reconciliation.py",
}
if any(Path(arg.split("::")[0]).name in OFFLINE_FILES | {"test_fli_integration.py", "test_flight_ccu_blr_oneway.py"} or "llm" in arg or "regression" in arg for arg in sys.argv):
    os.environ.pop("RUN_LIVE_OCTOTRIP_TEST", None)
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    for key in list(os.environ):
        if key.endswith(("_API_KEY", "_API_TOKEN")) or key == "APIFY_TOKEN":
            os.environ.pop(key)
    os.environ["LANGSMITH_TRACING"] = os.environ["LANGCHAIN_TRACING_V2"] = "false"

from unittest.mock import MagicMock
from app.schemas.planner.task import Task, TaskStatus
from app.schemas.planner.execution_plan import ExecutionPlan, PlanStatus
from app.agents.graph_state import ValidationResult, SchedulerResult


@pytest.fixture
def sample_task_factory():
    def _create(
        task_id: int,
        tool_name: str = "get_current_weather",
        description: str = "Test task",
        arguments: dict = None,
        depends_on: list[int] = None,
        status: TaskStatus = TaskStatus.PENDING,
        priority: int = 1,
        error: str = None,
        failure_type: str = None,
    ) -> Task:
        return Task(
            id=task_id,
            tool_name=tool_name,
            description=description,
            arguments=arguments if arguments is not None else {"city": "Bengaluru"},
            depends_on=depends_on or [],
            status=status,
            priority=priority,
            error=error,
            failure_type=failure_type,
        )

    return _create


@pytest.fixture
def mock_runnable_config():
    return {
        "configurable": {
            "thread_id": "test-session",
            "model_name": "llama-3.3-70b-versatile",
            "conversation_memory": MagicMock(),
            "llm_client": MagicMock(),
            "response_agent": MagicMock(),
            "executor_router": MagicMock(),
            "retry_policy": MagicMock(),
            "user_request": "Test trip",
        }
    }

_unexpected = []


@pytest.fixture
def offline_attempts(monkeypatch, request):
    import httpx
    import requests
    from curl_cffi import requests as curl
    from langchain_core.runnables import RunnableLambda
    from app.mcp.remote.manager import RemoteMCPClientManager

    from app.core.provider_limits import limits

    # Isolate synthetic cases without relaxing any within-case rate or credit limits.
    monkeypatch.setattr(limits, "calls", {})
    monkeypatch.setattr(limits, "spent", {})
    attempts = []
    monkeypatch.setenv("WAYFARER_ENV", "development")
    monkeypatch.delenv("WAYFARER_SESSION_SECRET", raising=False)
    monkeypatch.delenv("WAYFARER_ORIGINS", raising=False)
    # API fixtures patch app.main before entering its lifespan.

    def block(owner, name):
        original = getattr(owner, name)

        def blocked(*args, **kwargs):
            # Windows asyncio creates a private loopback pair for its self-pipe.
            if (owner is socket.socket and sys._getframe(1).f_code is getattr(socket.socketpair, "__code__", None)
                    and args[1][0] in ("127.0.0.1", "::1")):
                return original(*args, **kwargs)
            attempts.append(f"{owner.__name__}.{name}")
            raise RuntimeError(f"External operation blocked: {attempts[-1]}")
        monkeypatch.setattr(owner, name, blocked)

    from langchain_mcp_adapters.client import MultiServerMCPClient
    for owner, name in (
        (MultiServerMCPClient, "get_tools"),
        (httpx.HTTPTransport, "handle_request"),
        (httpx.AsyncHTTPTransport, "handle_async_request"),
        (requests.Session, "send"),
        (curl.Session, "request"), (curl.AsyncSession, "request"),
        (socket.socket, "connect"), (socket.socket, "connect_ex"),
        (socket, "getaddrinfo"), (RemoteMCPClientManager, "_build_client"),
        (RemoteMCPClientManager, "execute_tool"),
    ):
        block(owner, name)

    def unexpected_llm(*args, **kwargs):
        attempts.append("LLM.invoke")
        raise RuntimeError("LLM invocation blocked")

    monkeypatch.setattr("app.core.llm.init_chat_model", lambda *a, **kw: RunnableLambda(unexpected_llm))
    monkeypatch.setattr(RemoteMCPClientManager(), "_tools_cache", {})
    # The offline singleton has completed synthetic discovery. Keep transport guards active.
    monkeypatch.setattr(RemoteMCPClientManager(), "_initialized", True)
    monkeypatch.setattr(RemoteMCPClientManager, "initialize", AsyncMock())
    monkeypatch.setattr("app.agents.flight.agent._ensure_fli_running", lambda: False)
    yield attempts
    if attempts:
        _unexpected.append((request.node.nodeid, attempts))
        pytest.fail(f"Unexpected offline calls: {attempts}")


@pytest.fixture(autouse=True)
def protect_offline_suite(request):
    if request.path.name in OFFLINE_FILES or request.path.parent.name == "regression":
        request.getfixturevalue("offline_attempts")


def pytest_sessionfinish(session, exitstatus):
    # Strict xfail can absorb teardown errors. Never let it hide network use.
    if _unexpected:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
        session.config.pluginmanager.get_plugin("terminalreporter").write_line(str(_unexpected))


@pytest.fixture
def isolated_database(monkeypatch):
    """Only create/drop our generated schema on the explicit loopback test database."""
    from uuid import uuid4
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text
    from sqlalchemy.engine import make_url

    url = make_url(os.environ["WAYFARER_TEST_DATABASE_URL"])
    if (url.host != "127.0.0.1" or url.database != "wayfarer_test" or url.query
            or url.drivername != "postgresql+psycopg"):
        raise ValueError("Use a dedicated loopback wayfarer_test database")
    name = "wf_" + uuid4().hex
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {name}"))
    try:
        scoped = url.update_query_dict({"options": "-csearch_path=" + name})
        monkeypatch.setenv("WAYFARER_DATABASE_URL", scoped.render_as_string(hide_password=False))
        command.upgrade(Config("alembic.ini"), "head")
        # Release the setup pool before tests that restart the isolated postmaster.
        engine.dispose()
        yield name
    finally:
        with engine.begin() as conn:
            conn.execute(text(f"DROP SCHEMA {name} CASCADE"))
        engine.dispose()


@pytest.fixture(autouse=True)
def api_database(request):
    if request.path.name in {"test_api_endpoints.py", "test_streaming.py", "test_api_boundaries.py",
                             "test_persistence.py"}:
        request.getfixturevalue("isolated_database")
