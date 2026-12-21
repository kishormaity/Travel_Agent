from app.core import operations as ops
from typing import Callable
from threading import RLock
from collections import OrderedDict
from loguru import logger

from langchain_core.runnables import RunnableConfig
from langgraph.graph import StateGraph, START, END
from langgraph.types import Send, Overwrite
from uuid import uuid4
from app.schemas.planner.task import TaskStatus

from app.agents.response_agent import ResponseAgent
from app.core import get_llm
from app.memory import ConversationMemory
from app.schemas.planner import ProgressEvent, ExecutionPolicy

from app.config import MODEL_NAME
from app.agents.graph_state import (
    TravelAgentState,
    PlannerContext,
    MemoryContext,
    MetadataContext,
    ExecutionPlan,
    ValidationResult,
    SchedulerResult,
    Recoverability,
    RetryPolicy,
)
from app.agents.checkpoint_provider import MemoryCheckpointProvider
from app.agents.graph_nodes import (
    user_request_node,
    load_memory_node,
    plan_validator_node,
    scheduler_node,
    responder_node,
    update_memory_node,
)
from app.agents.planner_subgraph import planner_subgraph
from app.agents.execution_subgraph import execute_task_subgraph
from app.agents.executor_router import ExecutorRouter

def route_after_validator(state: TravelAgentState):
    """Router gate evaluating validation status after PlanValidator node."""
    val_result = state.get("validation_result")
    replan_count = state.get("replan_count", 0)
    max_replan_attempts = state.get("max_replan_attempts", 3)
    
    if val_result and not val_result.valid:
        if val_result.recoverable == Recoverability.RECOVERABLE and replan_count < max_replan_attempts:
            logger.warning(f"Plan validation failed with recoverable error:. Returning to planner.")
            return "planner"
        else:
            logger.error(f"Plan validation failed with fatal error or max replans reached:. Aborting.")
            return "responder"
    
    return "scheduler"

def route_after_scheduler(state: TravelAgentState):
    """Routing edge evaluating execution outcomes from Scheduler node."""
    if (flag := ops.quota_event.get()) is not None and flag.is_set():
        # A failed tool can report a normal task failure after setting the shared stop.
        # No further scheduling or model repair can restore its allowance.
        raise ops.QuotaExceeded()
    scheduler_result = state.get("scheduler_result")
    replan_count = state.get("replan_count", 0)
    max_replan_attempts = state.get("max_replan_attempts", 3)
    policy = state.get("execution_policy") or "best_effort"
    tasks = state["execution_plan"].tasks
    # A denied flight search is terminal. Replanning cannot grant access.
    if any(t.tool_name == "search_flights" and t.error == "access_denied" for t in tasks.values()):
        return "responder"
    
    # 1. Check if all tasks are completed
    if len(scheduler_result.completed_tasks) == len(tasks):
        logger.info("Execution plan completed successfully with all tasks completed.")
        return "responder"
        
    # 2. Dynamic Parallel Task Scheduler (concurrency resolution)
    if scheduler_result.has_ready_tasks:
        logger.info(f"Scheduling {len(scheduler_result.ready_tasks)} parallel execution task(s): {scheduler_result.ready_tasks}")
        return [Send("execute_task", {
            "task_id": t_id, "task": tasks[t_id],
            "request_id": state["execution_plan"].request_id,
        }) for t_id in scheduler_result.ready_tasks]
        
    # 3. Evaluate failures when no ready tasks remain
    if any(tid > state["execution_plan"].history_through for tid in scheduler_result.failed_tasks):
        from app.core.provider_limits import usage
        if (usage.get() or {}).get("blocked"):
            # Finish ready work first. Replanning cannot authorize a denied provider.
            return "responder"
        if policy == "fail_fast":
            logger.warning("Fail-fast policy triggered by task failure. Aborting execution loop.")
            return "responder"
            
        if replan_count >= max_replan_attempts:
            logger.warning("Maximum replanning attempts reached. Ending execution.")
            return "responder"
            
        logger.info(f"Replanning attempt {replan_count + 1}/{max_replan_attempts} triggered by task failure.")
        return "planner"
        
    # 4. Deadlock / Finish fallback
    if scheduler_result.waiting_tasks or scheduler_result.blocked_tasks:
        logger.warning(f"No ready tasks available. Waiting tasks: {scheduler_result.waiting_tasks}. Blocked tasks: {scheduler_result.blocked_tasks}.")
        return "responder"
        
    return "responder"

def prepare_replan(state: TravelAgentState) -> dict:
    """Both recovery edges spend one attempt here after the budget check."""
    ops.remaining()
    ops.record("replan")
    update = {"replan_count": state["replan_count"] + 1}
    if not state["validation_result"].valid:
        # A rejected proposal never ran. Keep only actual execution history.
        plan = state["execution_plan"]
        history = {i: t for i, t in plan.tasks.items()
                   if t.status in (TaskStatus.COMPLETED, TaskStatus.FAILED)}
        update["execution_plan"] = Overwrite(plan.model_copy(update={"tasks": history}))
    return update


class CoordinatorAgent:
    def __init__(self):
        self.llm_client = get_llm()
        self.responder = ResponseAgent()
        self._lock = RLock()
        self._local_memory = OrderedDict()
        self._running = set()
        self.executor_router = ExecutorRouter()
        self.retry_policy = RetryPolicy()
        
        # Build base coordinator graph
        builder = StateGraph(TravelAgentState)
        
        # Define nodes
        builder.add_node("user_request", user_request_node)
        builder.add_node("load_memory", load_memory_node)
        builder.add_node("prepare_replan", prepare_replan)
        builder.add_edge("prepare_replan", "planner")
        builder.add_node("planner", planner_subgraph)
        builder.add_node("plan_validator", plan_validator_node)
        builder.add_node("scheduler", scheduler_node)
        builder.add_node("execute_task", execute_task_subgraph)
        builder.add_node("responder", responder_node)
        builder.add_node("update_memory", update_memory_node)
        
        # Define edges
        builder.add_edge(START, "user_request")
        builder.add_edge("user_request", "load_memory")
        builder.add_edge("load_memory", "planner")
        builder.add_edge("planner", "plan_validator")
        
        # Validation router
        builder.add_conditional_edges(
            "plan_validator",
            route_after_validator,
            {
                "planner": "prepare_replan",
                "responder": "responder",
                "scheduler": "scheduler",
            }
        )
        
        # Scheduler router
        builder.add_conditional_edges(
            "scheduler",
            route_after_scheduler,
            {
                "execute_task": "execute_task",
                "planner": "prepare_replan",
                "responder": "responder",
            }
        )
        
        # Loopback execute task output into scheduler node
        builder.add_edge("execute_task", "scheduler")
        
        builder.add_edge("responder", "update_memory")
        builder.add_edge("update_memory", END)
        
        # Compile
        self.checkpoint_provider = MemoryCheckpointProvider()
        self.graph = builder.compile(checkpointer=self.checkpoint_provider.get_checkpointer())

    def get_memory(self, thread_id: str) -> ConversationMemory:
        """Trusted in-process CLI callers only. HTTP supplies its own owned memory."""
        with self._lock:
            if thread_id not in self._local_memory:
                if len(self._local_memory) >= 32:
                    idle = next((k for k in self._local_memory if k not in self._running), None)
                    if idle is None:
                        raise RuntimeError("All local conversations busy")
                    del self._local_memory[idle]
                self._local_memory[thread_id] = ConversationMemory()
            self._local_memory.move_to_end(thread_id)
            return self._local_memory[thread_id]

    def run(
        self,
        user_goal: str,
        on_progress: Callable[[ProgressEvent], None] = None,
        policy: ExecutionPolicy = ExecutionPolicy.BEST_EFFORT,
    ) -> str:
        """Run the travel agent workflow via compiled LangGraph and return the text response."""
        res = self.run_full(user_goal=user_goal, on_progress=on_progress, policy=policy)
        return res["final_response"]

    def run_full(
        self,
        user_goal: str,
        on_progress: Callable[[ProgressEvent], None] = None,
        policy: ExecutionPolicy = ExecutionPolicy.BEST_EFFORT,
        thread_id: str = "session-default",
        max_replan_attempts: int = 3,
        memory: ConversationMemory | None = None,
        request_id: str | None = None,
    ) -> dict:
        """Run the travel agent workflow and return full state including execution plan and final response."""
        logger.info("Invoking travel graph")
        
        initial_state = {
            "user_request": user_goal,
            "messages": [],
            "execution_plan": Overwrite(ExecutionPlan(request_id=request_id or str(uuid4()))),
            "replan_count": 0,
            "max_replan_attempts": max_replan_attempts,
            "execution_policy": policy.value if hasattr(policy, "value") else policy,
            "interrupt": None,
            "planner_context": PlannerContext(),
            "memory_context": MemoryContext(),
            "metadata_context": MetadataContext(),
            "final_response": "",
            "validation_result": ValidationResult(valid=True),
            "scheduler_result": SchedulerResult(),
        }
        
        config = {
            "configurable": {
                "thread_id": thread_id,
                "llm_client": self.llm_client,
                "model_name": MODEL_NAME,
                "response_agent": self.responder,
                "executor_router": self.executor_router,
                "retry_policy": self.retry_policy,
                "on_progress": on_progress,
                "validation_history": {"seen": set()},
                "user_request": user_goal,
            }
        }
        
        with self._lock:
            if thread_id in self._running:
                raise RuntimeError("Conversation already executing")
            memory = memory if memory is not None else self.get_memory(thread_id)
            self._running.add(thread_id)
        from app.core.llm import TRACE
        trace = {"request_id":initial_state["execution_plan"].value.request_id, "attempts":[], "truncated":False}
        token = TRACE.set(trace)
        config["configurable"]["conversation_memory"] = memory
        try:
            ops.remaining()
            final_state = self.graph.invoke(initial_state, config)
        finally:
            TRACE.reset(token)
            # Only conversational context survives a turn. Do not retain tool snapshots.
            with self._lock:
                try:
                    self.checkpoint_provider.get_checkpointer().delete_thread(thread_id)
                    memory.trim()
                finally:
                    self._running.remove(thread_id)
            if identity := ops.diagnostic_id():
                import logging
                from collections import Counter
                counts = Counter(a["purpose"] for a in trace["attempts"])
                stopped = ops.quota_event.get()
                logging.getLogger("wayfarer.diagnostics").log(
                    logging.WARNING if stopped and stopped.is_set() else logging.INFO,
                    "request_id=%s stage=model_usage memory=%d preferences=%d planner=%d "
                    "reasoning=%d replanner=%d recommendation=%d fallbacks=%d truncated=%s",
                    identity, counts["memory"], counts["preferences"], counts["planner"],
                    counts["reasoning"], counts["replanner"], counts["recommendation"],
                    sum(a["fallback"] for a in trace["attempts"]), trace["truncated"])
        trace["logical_calls"] = len({a["logical_id"] for a in trace["attempts"]})
        trace["provider_attempts"] = sum(a["provider"] is not None for a in trace["attempts"])
        return {
            "model_usage": trace,
            "final_response": final_state.get("final_response", ""),
            "execution_plan": final_state.get("execution_plan"),
            "planner_context": final_state.get("planner_context"),
            "validation_result": final_state.get("validation_result"),
            "state": final_state,
        }
