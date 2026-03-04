"""
Tool format converters — bridge between CapabilitySchema and LLM-native tool definitions.

The chain:
    MCP Server → CapabilitySchema → ToolDefinition → Provider Format (Anthropic/OpenAI)

CapabilitySchema is your control plane's rich model (annotations, features, requirements).
ToolDefinition is the LLM-ready subset (name, description, input_schema).
Provider formats are the final JSON that goes into API calls.

This module handles the last two steps.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from .schema import CapabilitySchema, CapabilityTool


# ─── Generic Tool Definition (provider-agnostic) ───────────────────────────────


class ToolDefinition(BaseModel):
    """The minimal, LLM-ready tool definition.

    This is what you'd inject into a prompt or pass to an LLM API.
    It strips away control-plane concerns (annotations, bindings, output schemas)
    and keeps only what the LLM needs to decide whether and how to call the tool.
    """

    name: str
    description: str
    input_schema: dict[str, Any] = Field(..., alias="inputSchema")

    model_config = {"populate_by_name": True}


# ─── Conversion from CapabilitySchema ──────────────────────────────────────────


def schema_to_tool_definitions(
    schema: CapabilitySchema,
    namespace: bool = False,
    tool_filter: list[str] | None = None,
) -> list[ToolDefinition]:
    """Convert a CapabilitySchema into LLM-ready ToolDefinitions.

    Args:
        schema: The capability schema to convert.
        namespace: If True, prefix tool names with schema name
                   (e.g. "invoice-processor__extractInvoice").
                   Useful when an agent has tools from multiple schemas.
        tool_filter: If provided, only include tools with these names.

    Returns:
        List of ToolDefinitions ready for any LLM provider.
    """
    definitions = []
    for tool in schema.tools:
        if tool_filter and tool.name not in tool_filter:
            continue

        name = f"{schema.metadata.name}__{tool.name}" if namespace else tool.name
        description = tool.description or f"Tool: {tool.name}"

        definitions.append(
            ToolDefinition(
                name=name,
                description=description,
                input_schema=tool.input_schema,
            )
        )

    return definitions


def tool_to_definition(tool: CapabilityTool) -> ToolDefinition:
    """Convert a single CapabilityTool to a ToolDefinition."""
    return ToolDefinition(
        name=tool.name,
        description=tool.description or f"Tool: {tool.name}",
        input_schema=tool.input_schema,
    )


# ─── Anthropic Format ──────────────────────────────────────────────────────────
#
# Anthropic's Messages API expects:
# {
#   "name": "tool_name",
#   "description": "what it does",
#   "input_schema": { JSON Schema }
# }
#
# This is almost identical to ToolDefinition — just ensure snake_case key.


def to_anthropic_tools(
    schema: CapabilitySchema,
    namespace: bool = False,
    tool_filter: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Convert a CapabilitySchema to Anthropic Messages API tool format.

    Returns a list of dicts ready to pass as the `tools` parameter
    in anthropic.messages.create().

    Example:
        tools = to_anthropic_tools(schema)
        response = client.messages.create(
            model="claude-sonnet-4-20250514",
            tools=tools,
            messages=[...],
        )
    """
    definitions = schema_to_tool_definitions(schema, namespace, tool_filter)
    return [
        {
            "name": d.name,
            "description": d.description,
            "input_schema": d.input_schema,
        }
        for d in definitions
    ]


# ─── OpenAI Format ─────────────────────────────────────────────────────────────
#
# OpenAI's Chat Completions API expects:
# {
#   "type": "function",
#   "function": {
#     "name": "tool_name",
#     "description": "what it does",
#     "parameters": { JSON Schema },
#     "strict": true/false
#   }
# }


def to_openai_tools(
    schema: CapabilitySchema,
    namespace: bool = False,
    tool_filter: list[str] | None = None,
    strict: bool = False,
) -> list[dict[str, Any]]:
    """Convert a CapabilitySchema to OpenAI Chat Completions tool format.

    Returns a list of dicts ready to pass as the `tools` parameter
    in openai.chat.completions.create().

    Example:
        tools = to_openai_tools(schema)
        response = client.chat.completions.create(
            model="gpt-4",
            tools=tools,
            messages=[...],
        )
    """
    definitions = schema_to_tool_definitions(schema, namespace, tool_filter)
    return [
        {
            "type": "function",
            "function": {
                "name": d.name,
                "description": d.description,
                "parameters": d.input_schema,
                **({"strict": True} if strict else {}),
            },
        }
        for d in definitions
    ]


# ─── MCP Format (round-trip back to MCP) ──────────────────────────────────────
#
# If the SDK needs to re-expose tools as an MCP server itself
# (e.g., the control plane acts as a proxy MCP server to agents),
# we need to convert back to MCP Tool format.


def to_mcp_tools(
    schema: CapabilitySchema,
    tool_filter: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Convert a CapabilitySchema back to MCP Tool format.

    Useful when the control plane re-exposes tools as an MCP server
    (proxy pattern). Preserves annotations and output schemas.

    Returns dicts matching the MCP Tool type spec.
    """
    tools = []
    for tool in schema.tools:
        if tool_filter and tool.name not in tool_filter:
            continue

        t: dict[str, Any] = {
            "name": tool.name,
            "description": tool.description or "",
            "inputSchema": tool.input_schema,
        }

        if tool.output_schema:
            t["outputSchema"] = tool.output_schema

        if tool.annotations:
            ann = {}
            if tool.annotations.read_only_hint is not None:
                ann["readOnlyHint"] = tool.annotations.read_only_hint
            if tool.annotations.destructive_hint is not None:
                ann["destructiveHint"] = tool.annotations.destructive_hint
            if tool.annotations.idempotent_hint is not None:
                ann["idempotentHint"] = tool.annotations.idempotent_hint
            if tool.annotations.open_world_hint is not None:
                ann["openWorldHint"] = tool.annotations.open_world_hint
            if ann:
                t["annotations"] = ann

        tools.append(t)

    return tools


# ─── Convenience: schema → raw dicts for any provider ─────────────────────────


PROVIDERS = {
    "anthropic": to_anthropic_tools,
    "openai": to_openai_tools,
    "mcp": to_mcp_tools,
}


def to_provider_tools(
    schema: CapabilitySchema,
    provider: Literal["anthropic", "openai", "mcp"],
    namespace: bool = False,
    tool_filter: list[str] | None = None,
    **kwargs,
) -> list[dict[str, Any]]:
    """Convert a CapabilitySchema to any supported provider's tool format.

    Args:
        schema: The capability schema.
        provider: "anthropic", "openai", or "mcp".
        namespace: Prefix tool names with schema name (not applicable for mcp).
        tool_filter: Only include tools with these names.
        **kwargs: Provider-specific options (e.g., strict=True for OpenAI).
    """
    if provider == "mcp":
        return to_mcp_tools(schema, tool_filter)
    elif provider == "anthropic":
        return to_anthropic_tools(schema, namespace, tool_filter)
    elif provider == "openai":
        return to_openai_tools(schema, namespace, tool_filter, **kwargs)
    else:
        raise ValueError(f"Unknown provider: {provider}. Supported: {list(PROVIDERS.keys())}")


# ─── From ResolvedTools (post-resolver output) ────────────────────────────────
#
# These take the output of ToolResolver.resolve() and produce LLM-ready formats.
# This is the final step: Registry → Profile → Context → HERE → LLM prompt.

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .resolver import ResolvedTool, SelectionResult


def resolved_to_anthropic(
    resolved: list["ResolvedTool"] | "SelectionResult",
    namespace: bool = True,
) -> list[dict[str, Any]]:
    """Convert resolved tools to Anthropic format.

    Namespacing is True by default here because resolved tools may come
    from multiple schemas, so names need to be unique.
    """
    tools = resolved.tools if hasattr(resolved, "tools") else resolved
    result = []
    for rt in tools:
        name = rt.qualified_name if namespace else rt.tool.name
        result.append({
            "name": name,
            "description": rt.tool.description or f"Tool: {rt.tool.name}",
            "input_schema": rt.tool.input_schema,
        })
    return result


def resolved_to_openai(
    resolved: list["ResolvedTool"] | "SelectionResult",
    namespace: bool = True,
    strict: bool = False,
) -> list[dict[str, Any]]:
    """Convert resolved tools to OpenAI format."""
    tools = resolved.tools if hasattr(resolved, "tools") else resolved
    result = []
    for rt in tools:
        name = rt.qualified_name if namespace else rt.tool.name
        result.append({
            "type": "function",
            "function": {
                "name": name,
                "description": rt.tool.description or f"Tool: {rt.tool.name}",
                "parameters": rt.tool.input_schema,
                **({"strict": True} if strict else {}),
            },
        })
    return result
