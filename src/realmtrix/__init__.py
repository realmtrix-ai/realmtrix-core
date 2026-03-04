"""
Realmtrix — Universal tool registry for AI agents.

Register MCP servers, browse capabilities, generate typed agent code.
"""

__version__ = "0.1.0"

from .schema import (
    CapabilitySchema,
    CapabilityTool,
    CapabilityToolAnnotations,
    CapabilityToolExecution,
    CapabilityPrompt,
    CapabilityPromptArgument,
    CapabilityResource,
    CapabilityResourceTemplate,
    SchemaFeatures,
    SchemaRequirements,
    SchemaMetadata,
    ServerOrigin,
)

from .adapter import (
    MCPCapabilityAdapter,
    MCPConnection,
    InvocationResult,
    ToolNotFoundError,
    ToolInvocationError,
)

from .codegen import generate_agent_code

from .tool_formats import (
    schema_to_tool_definitions,
    to_anthropic_tools,
    to_openai_tools,
)

__all__ = [
    # Schema
    "CapabilitySchema",
    "CapabilityTool",
    "CapabilityToolAnnotations",
    "CapabilityToolExecution",
    "CapabilityPrompt",
    "CapabilityPromptArgument",
    "CapabilityResource",
    "CapabilityResourceTemplate",
    "SchemaFeatures",
    "SchemaRequirements",
    "SchemaMetadata",
    "ServerOrigin",
    # Adapter
    "MCPCapabilityAdapter",
    "MCPConnection",
    "InvocationResult",
    "ToolNotFoundError",
    "ToolInvocationError",
    # Codegen
    "generate_agent_code",
    # Tool formats
    "schema_to_tool_definitions",
    "to_anthropic_tools",
    "to_openai_tools",
]
