from typing import Any
from pydantic import BaseModel, Field


class ToolResult(BaseModel):
    """
    Standard envelope for all tool execution outputs across the application.
    """

    success: bool = Field(
        ...,
        description="Indicates whether the tool operation succeeded.",
    )
    data: Any = Field(
        default=None,
        description="Primary payload returned by the tool (dict, list, or primitive).",
    )
    error: str | None = Field(
        default=None,
        description="Detailed error message if the tool operation failed.",
    )
    metadata: dict[str, Any] = Field(
        default_factory=dict,
        description="Optional execution metadata (timestamps, status codes, etc.).",
    )


def valid_tool_output(name: str, output: Any) -> bool:
    """Check registry payload shapes, including legacy unwrapped results."""
    if name == "llm_reasoning":
        return isinstance(output, str) and bool(output.strip())
    if isinstance(output, ToolResult):
        if output.success is not True or output.error:
            return False
        output = output.data
    if name in {"search_flights", "search_hotels", "search_places"}:
        return isinstance(output, list) and all(isinstance(row, dict) and row for row in output)
    return (isinstance(output, dict) and bool(output)
            and "success" not in output and not output.get("error"))
