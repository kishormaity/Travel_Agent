from app.agents.coordinator_agent import CoordinatorAgent


def test_coordinator_memory_isolated_per_session():
    coord = CoordinatorAgent()
    # Simulate two distinct sessions using the same CoordinatorAgent singleton
    mem_a = coord.get_memory("thread_a")
    mem_b = coord.get_memory("thread_b")
    mem_a.add_user_message("SECRET_USER_A_MARKER")
    mem_b.add_user_message("SECRET_USER_B_MARKER")

    texts_a = [m.content for m in mem_a.get_messages()]
    texts_b = [m.content for m in mem_b.get_messages()]
    assert "SECRET_USER_A_MARKER" in texts_a
    assert "SECRET_USER_B_MARKER" not in texts_a
    assert "SECRET_USER_B_MARKER" in texts_b
    assert "SECRET_USER_A_MARKER" not in texts_b


def test_planner_sees_only_current_conversation():
    from unittest.mock import Mock
    from langchain_core.messages import AIMessage

    coord = CoordinatorAgent()
    coord.llm_client = Mock()
    coord.llm_client.invoke.side_effect = lambda prompt: AIMessage(
        content="{}" if isinstance(prompt, str) else '{"tasks":[]}')
    coord.responder.generate_response = Mock(return_value="done")
    coord.run_full("SYNTHETIC_ALPHA", thread_id="one")
    ctx = coord.run_full("SYNTHETIC_BETA", thread_id="two")["planner_context"]
    assert "SYNTHETIC_BETA" in ctx.conversation_summary
    assert "SYNTHETIC_ALPHA" not in ctx.conversation_summary
    again = coord.run_full("follow up", thread_id="one")["planner_context"]
    assert "SYNTHETIC_ALPHA" in again.conversation_summary
    assert "SYNTHETIC_BETA" not in again.conversation_summary
