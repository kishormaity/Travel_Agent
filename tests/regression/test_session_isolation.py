import pytest
from app.agents.coordinator_agent import CoordinatorAgent


@pytest.mark.xfail(reason="ISSUE-01: CoordinatorAgent shares a single ConversationMemory across all sessions", strict=True)
def test_coordinator_memory_isolated_per_session():
    coord = CoordinatorAgent()
    # Simulate two distinct sessions using the same CoordinatorAgent singleton
    mem_a = coord.get_memory("thread_a") if hasattr(coord, "get_memory") else coord.memory
    mem_b = coord.get_memory("thread_b") if hasattr(coord, "get_memory") else coord.memory
    mem_a.add_user_message("SECRET_USER_A_MARKER")
    mem_b.add_user_message("SECRET_USER_B_MARKER")

    texts_a = [m.content for m in mem_a.get_messages()]
    texts_b = [m.content for m in mem_b.get_messages()]
    assert "SECRET_USER_A_MARKER" in texts_a
    assert "SECRET_USER_B_MARKER" not in texts_a
    assert "SECRET_USER_B_MARKER" in texts_b
    assert "SECRET_USER_A_MARKER" not in texts_b
