import json
from typing import Any
from loguru import logger
from app.schemas.tool_result import ToolResult

def _format_tool_response_for_cli(result: Any) -> str:
    """Format tool result into clean, structured JSON for CLI output."""
    try:
        if isinstance(result, ToolResult):
            payload = result.model_dump()
        elif hasattr(result, "model_dump"):
            payload = result.model_dump()
        elif hasattr(result, "dict"):
            payload = result.dict()
        elif isinstance(result, (dict, list)):
            payload = result
        else:
            return str(result)

        return json.dumps(payload, indent=2, default=str, ensure_ascii=False)
    except Exception:
        return str(result)


def _detect_tool_provider(tool_name: str, result: Any = None) -> str:
    """Identify the exact provider or MCP server that fulfilled the tool call."""
    if result is not None:
        if hasattr(result, "metadata") and isinstance(result.metadata, dict):
            if result.metadata.get("provider"):
                return result.metadata["provider"]
            if result.metadata.get("mcp_tool"):
                return f"Remote MCP: {result.metadata['mcp_tool']}"

        data = result.data if hasattr(result, "data") else result
        if isinstance(data, list) and len(data) > 0 and isinstance(data[0], dict):
            src = data[0].get("data_source") or data[0].get("source_provider") or data[0].get("provider")
            if src == "apify_mcp":
                return "Apify MCP Server (happitap/city-tourism-attractions-finder)"
            if src == "geoapify_places":
                return "Geoapify Places API"
            if src == "hasdata_google_hotels":
                return "HasData Google Hotels MCP"
            if src == "fli_google_flights":
                return "Fli Google Flights MCP ('fli_search_flights')"
            if src == "octotrip":
                return "OctoTrip Flight MCP ('flight_octotrip')"
            if src:
                return str(src)

        if isinstance(data, dict):
            src = data.get("provider") or data.get("source_provider") or data.get("data_source")
            if src:
                return str(src)

    # Defaults by tool category
    if "place" in tool_name.lower():
        from app.core.config import settings
        if settings.apify_api_token:
            return "Apify MCP Server (happitap/city-tourism-attractions-finder) [Primary]"
        return "Apify MCP Server [Pending APIFY_TOKEN; Fallback: Geoapify Places API]"
    if "flight" in tool_name.lower():
        return "Remote MCP fli_search_flights / AviationStack API"
    if "hotel" in tool_name.lower():
        return "HasData Google Hotels MCP / Geoapify Places"
    if tool_name == "get_current_weather":
        return "Open-Meteo & WeatherAPI"
    if tool_name == "convert_currency":
        return "Frankfurter Currency API"
    if tool_name == "get_route":
        return "Geoapify Routing API"
    return tool_name


class ToolExecutor:
    """
    Executes tool calls requested by the LLM.
    """

    def execute(self, tool_name: str, arguments: dict):
        """
        Execute a tool with the provided arguments.

        Args:
            tool_name: Name of the tool selected by the LLM.
            arguments: Arguments required by the tool.

        Returns:
            Result returned by the tool.
        """
        from app.registry.tool_registry import AVAILABLE_TOOLS

        arguments = arguments or {}
        tool = AVAILABLE_TOOLS.get(tool_name)
        if tool is None:
            raise ValueError("Unknown tool")
        logger.info("Invoking registered tool {}", tool_name)
        return tool.invoke(arguments) if hasattr(tool,"invoke") else tool(**arguments)
