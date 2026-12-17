from typing import Any

from pydantic import BaseModel, Field


class PlannerTask(BaseModel):
    """
    Represents a single task returned by the Planner LLM.

    This is NOT an execution task.
    It is simply the planner's proposed task.
    """

    model_config = {"extra":"forbid","strict":True,"str_strip_whitespace":True}

    description: str = Field(min_length=1,max_length=1000,
        description="Description of the task."
    )

    tool_name: str = Field(
        ...,
        description="Tool to execute."
    )

    arguments: dict[str, Any] = Field(
        default_factory=dict,
        description="Arguments for the tool."
    )

    depends_on: list[int] = Field(
        default_factory=list,
        description="List of task IDs (1-indexed integers) this task depends on."
    )

    priority: int = Field(ge=1,
        default=1,
        description="Priority of the task (lower is higher priority)."
    )
