# A06 — Replanning and State Isolation Evidence

- `route_after_scheduler` (`app/agents/coordinator_agent.py:60-85`) checks `replan_count >= max_replan_attempts` and routes to `responder`.
- `merge_plans` (`app/agents/graph_state.py:146-160`) merges `ExecutionPlan(tasks={})` with prior checkpointed tasks on the same `thread_id`.
- `CoordinatorAgent.self.memory` (`app/agents/coordinator_agent.py:96`) is a single shared instance across all sessions (`ISSUE-01`, `xfail`).
