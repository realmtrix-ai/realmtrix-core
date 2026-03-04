"""
MCP Capability Adapter — the runtime bridge between the abstract capability model
and concrete MCP servers.

Two jobs:
  1. INTROSPECT: Connect to an MCP server → extract a CapabilitySchema
  2. INVOKE: Take an abstract tool call → route to the correct MCP server → execute
"""

from __future__ import annotations

import logging
import re
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.sse import sse_client
from mcp.types import (
    CallToolResult,
    TextContent,
)

from .schema import (
    CapabilityPrompt,
    CapabilityPromptArgument,
    CapabilityResource,
    CapabilityResourceTemplate,
    CapabilitySchema,
    CapabilityTool,
    CapabilityToolAnnotations,
    CapabilityToolExecution,
    ListChangedFeatures,
    ResourceAnnotations,
    SchemaFeatures,
    SchemaMetadata,
    SchemaRequirements,
    ServerOrigin,
    TaskFeatures,
)

logger = logging.getLogger(__name__)


# ─── Transport Configuration ───────────────────────────────────────────────────


@dataclass
class StdioTransport:
    """Launch an MCP server as a subprocess via stdio."""

    command: str
    args: list[str] = field(default_factory=list)
    env: dict[str, str] | None = None


@dataclass
class SSETransport:
    """Connect to an MCP server via Server-Sent Events (HTTP)."""

    url: str
    headers: dict[str, str] | None = None
    timeout: float = 30.0


TransportConfig = StdioTransport | SSETransport


# ─── Connection Wrapper ────────────────────────────────────────────────────────


@dataclass
class MCPConnection:
    """A live connection to an MCP server with its extracted schema."""

    schema: CapabilitySchema
    session: ClientSession
    transport: TransportConfig


# ─── Adapter ───────────────────────────────────────────────────────────────────


class MCPCapabilityAdapter:
    """The runtime component that introspects MCP servers and invokes tools.

    Usage:
        adapter = MCPCapabilityAdapter()

        # Introspect: extract a capability schema from a running MCP server
        async with adapter.connect(StdioTransport("npx", ["-y", "@modelcontextprotocol/server-filesystem", "/tmp"])) as conn:
            print(conn.schema.to_yaml())

            # Invoke: call a tool through the abstract model
            result = await adapter.invoke_tool(conn, "list_directory", {"path": "/tmp"})
            print(result)
    """

    def __init__(self, client_name: str = "mcp-capability-adapter", client_version: str = "0.1.0"):
        self.client_name = client_name
        self.client_version = client_version

    # ─── Connect & Introspect ───────────────────────────────────────────────

    @asynccontextmanager
    async def connect(
        self,
        transport: TransportConfig,
        name_override: str | None = None,
        tags: list[str] | None = None,
    ) -> AsyncIterator[MCPConnection]:
        """Connect to an MCP server, introspect it, and yield a live connection.

        The connection stays open for tool invocation until the context exits.

        Args:
            transport: How to reach the MCP server (stdio or SSE).
            name_override: Override the schema name (defaults to server name, kebab-cased).
            tags: Optional tags to attach to the schema metadata.
        """
        if isinstance(transport, StdioTransport):
            server_params = StdioServerParameters(
                command=transport.command,
                args=transport.args,
                env=transport.env,
            )
            async with stdio_client(server_params) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    schema = await self._introspect(session, name_override, tags)
                    yield MCPConnection(schema=schema, session=session, transport=transport)

        elif isinstance(transport, SSETransport):
            async with sse_client(
                transport.url,
                headers=transport.headers or {},
                timeout=transport.timeout,
            ) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    schema = await self._introspect(session, name_override, tags)
                    yield MCPConnection(schema=schema, session=session, transport=transport)
        else:
            raise ValueError(f"Unknown transport type: {type(transport)}")

    async def _introspect(
        self,
        session: ClientSession,
        name_override: str | None,
        tags: list[str] | None,
    ) -> CapabilitySchema:
        """Run the full introspection flow against a connected MCP server."""

        # Phase 1: Initialize
        init_result = await session.initialize()
        server_info = init_result.serverInfo
        server_caps = init_result.capabilities or None

        logger.info(
            f"Connected to {server_info.name} v{server_info.version} "
            f"(protocol: {init_result.protocolVersion})"
        )

        # Phase 2: Extract primitives
        tools = await self._extract_tools(session, server_caps)
        prompts = await self._extract_prompts(session, server_caps)
        resources, resource_templates = await self._extract_resources(session, server_caps)

        # Phase 3: Map features and requirements
        features = self._map_features(server_caps)
        requirements = self._infer_requirements(session)

        # Phase 4: Assemble schema
        schema_name = name_override or self._to_kebab_case(server_info.name)

        return CapabilitySchema(
            metadata=SchemaMetadata(
                name=schema_name,
                version=server_info.version or "0.0.0",
                description=f"Capability schema extracted from MCP server: {server_info.name}",
                server_origin=ServerOrigin(
                    name=server_info.name,
                    version=server_info.version or "0.0.0",
                    protocol_version=init_result.protocolVersion,
                ),
                tags=tags or [],
            ),
            tools=tools,
            prompts=prompts,
            resources=resources,
            resource_templates=resource_templates,
            features=features,
            requirements=requirements,
        )

    # ─── Primitive Extraction ───────────────────────────────────────────────

    async def _extract_tools(
        self, session: ClientSession, caps: Any
    ) -> list[CapabilityTool]:
        """Extract all tools from the MCP server."""
        if caps and not caps.tools:
            return []

        try:
            result = await session.list_tools()
        except Exception as e:
            logger.warning(f"Failed to list tools: {e}")
            return []

        tools = []
        for t in result.tools:
            annotations = None
            if t.annotations:
                annotations = CapabilityToolAnnotations(
                    title=getattr(t.annotations, "title", None),
                    read_only_hint=t.annotations.readOnlyHint,
                    destructive_hint=t.annotations.destructiveHint,
                    idempotent_hint=t.annotations.idempotentHint,
                    open_world_hint=t.annotations.openWorldHint,
                )

            execution = None
            if t.execution:
                execution = CapabilityToolExecution(
                    task_support=t.execution.taskSupport,
                )

            tools.append(
                CapabilityTool(
                    name=t.name,
                    title=getattr(t, "title", None),
                    description=t.description,
                    input_schema=t.inputSchema,
                    output_schema=t.outputSchema,
                    annotations=annotations,
                    execution=execution,
                )
            )

        logger.info(f"Extracted {len(tools)} tools")
        return tools

    async def _extract_prompts(
        self, session: ClientSession, caps: Any
    ) -> list[CapabilityPrompt]:
        """Extract all prompts from the MCP server."""
        if caps and not caps.prompts:
            return []

        try:
            result = await session.list_prompts()
        except Exception as e:
            logger.warning(f"Failed to list prompts: {e}")
            return []

        prompts = []
        for p in result.prompts:
            arguments = None
            if p.arguments:
                arguments = [
                    CapabilityPromptArgument(
                        name=a.name,
                        description=a.description,
                        required=a.required,
                    )
                    for a in p.arguments
                ]

            prompts.append(
                CapabilityPrompt(
                    name=p.name,
                    title=getattr(p, "title", None),
                    description=p.description,
                    arguments=arguments,
                )
            )

        logger.info(f"Extracted {len(prompts)} prompts")
        return prompts

    async def _extract_resources(
        self, session: ClientSession, caps: Any
    ) -> tuple[list[CapabilityResource], list[CapabilityResourceTemplate]]:
        """Extract all resources and resource templates from the MCP server."""
        if caps and not caps.resources:
            return [], []

        resources = []
        templates = []

        # Concrete resources
        try:
            result = await session.list_resources()
            for r in result.resources:
                ann = None
                if r.annotations:
                    ann = ResourceAnnotations(
                        audience=r.annotations.audience,
                        priority=r.annotations.priority,
                    )
                resources.append(
                    CapabilityResource(
                        name=r.name,
                        title=getattr(r, "title", None),
                        uri=str(r.uri),
                        description=r.description,
                        mime_type=r.mimeType,
                        size=getattr(r, "size", None),
                        annotations=ann,
                    )
                )
        except Exception as e:
            logger.warning(f"Failed to list resources: {e}")

        # Resource templates
        try:
            result = await session.list_resource_templates()
            for rt in result.resourceTemplates:
                ann = None
                if rt.annotations:
                    ann = ResourceAnnotations(
                        audience=rt.annotations.audience,
                        priority=rt.annotations.priority,
                    )
                templates.append(
                    CapabilityResourceTemplate(
                        name=rt.name,
                        title=getattr(rt, "title", None),
                        uri_template=rt.uriTemplate,
                        description=rt.description,
                        mime_type=rt.mimeType,
                        annotations=ann,
                    )
                )
        except Exception as e:
            logger.warning(f"Failed to list resource templates: {e}")

        logger.info(f"Extracted {len(resources)} resources, {len(templates)} resource templates")
        return resources, templates

    # ─── Feature & Requirement Mapping ──────────────────────────────────────

    def _map_features(self, caps: Any) -> SchemaFeatures:
        """Map MCP ServerCapabilities to our features model."""
        if not caps:
            return SchemaFeatures()

        tasks = TaskFeatures()
        if caps.tasks:
            tasks = TaskFeatures(
                supported=True,
                listable=caps.tasks.list is not None,
                cancellable=caps.tasks.cancel is not None,
            )

        list_changed = ListChangedFeatures(
            tools=bool(caps.tools and caps.tools.listChanged),
            prompts=bool(caps.prompts and caps.prompts.listChanged),
            resources=bool(caps.resources and caps.resources.listChanged),
        )

        return SchemaFeatures(
            logging=caps.logging is not None,
            completions=caps.completions is not None,
            tasks=tasks,
            list_changed=list_changed,
            resource_subscription=bool(caps.resources and caps.resources.subscribe),
        )

    def _infer_requirements(self, session: ClientSession) -> SchemaRequirements:
        """Infer what the server needs from the client.

        Note: In MCP, requirements are negotiated during initialization via
        the client's declared capabilities. For now we return defaults —
        a production implementation would inspect the init handshake more deeply.
        """
        # TODO: inspect the init handshake to detect sampling/elicitation/roots needs.
        # The MCP SDK doesn't cleanly expose "what the server requested" after init,
        # so this requires either:
        #   - Wrapping the init call to capture the server's requests
        #   - Checking if the server's tools use execution.taskSupport
        return SchemaRequirements()

    # ─── Tool Invocation ────────────────────────────────────────────────────

    async def invoke_tool(
        self,
        connection: MCPConnection,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
    ) -> InvocationResult:
        """Invoke a tool through the abstract capability model.

        Args:
            connection: A live MCPConnection from adapter.connect().
            tool_name: The tool name as it appears in the CapabilitySchema.
            arguments: Tool arguments matching the tool's inputSchema.

        Returns:
            InvocationResult with the tool's output and metadata.

        Raises:
            ToolNotFoundError: If the tool doesn't exist in the schema.
            ToolInvocationError: If the MCP call fails.
        """
        # Validate tool exists in schema
        tool = connection.schema.get_tool(tool_name)
        if tool is None:
            available = connection.schema.tool_names
            raise ToolNotFoundError(
                f"Tool '{tool_name}' not found in schema '{connection.schema.metadata.name}'. "
                f"Available tools: {available}"
            )

        logger.info(
            f"Invoking {connection.schema.metadata.name}/{tool_name} "
            f"with {len(arguments or {})} arguments"
        )

        try:
            result: CallToolResult = await connection.session.call_tool(
                tool_name, arguments or {}
            )
        except Exception as e:
            raise ToolInvocationError(
                f"MCP call failed for {tool_name}: {e}"
            ) from e

        # Extract content from the result
        text_parts = []
        raw_content = []
        for content in result.content:
            if isinstance(content, TextContent):
                text_parts.append(content.text)
            raw_content.append(content)

        # Structured content (MCP 2025-06-18+) takes precedence over text
        structured = getattr(result, "structuredContent", None)

        return InvocationResult(
            tool_name=tool_name,
            schema_name=connection.schema.metadata.name,
            text="\n".join(text_parts) if text_parts else None,
            structured_content=structured,
            raw_content=raw_content,
            is_error=result.isError or False,
        )

    # ─── Introspect-only (no persistent connection) ─────────────────────────

    async def extract_schema(
        self,
        transport: TransportConfig,
        name_override: str | None = None,
        tags: list[str] | None = None,
    ) -> CapabilitySchema:
        """Connect, introspect, disconnect — returns just the schema.

        Use this when you only need the schema and won't invoke tools.
        """
        async with self.connect(transport, name_override, tags) as conn:
            return conn.schema

    # ─── Utilities ──────────────────────────────────────────────────────────

    @staticmethod
    def _to_kebab_case(name: str) -> str:
        """Convert a server name to a kebab-case identifier."""
        # "My Cool Server" → "my-cool-server"
        # "filesystem_server" → "filesystem-server"
        s = re.sub(r"[^\w\s-]", "", name)
        s = re.sub(r"[\s_]+", "-", s)
        s = re.sub(r"-+", "-", s)
        return s.strip("-").lower()


# ─── Result Types ──────────────────────────────────────────────────────────────


@dataclass
class InvocationResult:
    """The result of invoking a tool through the adapter."""

    tool_name: str
    schema_name: str
    text: str | None
    structured_content: dict[str, Any] | None
    raw_content: list[Any]
    is_error: bool

    def __str__(self) -> str:
        status = "ERROR" if self.is_error else "OK"
        if self.structured_content is not None:
            import json
            preview = json.dumps(self.structured_content, default=str)
            if len(preview) > 120:
                preview = preview[:117] + "..."
            return f"[{status}] {self.schema_name}/{self.tool_name}: {preview}"
        return f"[{status}] {self.schema_name}/{self.tool_name}: {self.text or '(no text content)'}"


# ─── Exceptions ────────────────────────────────────────────────────────────────


class ToolNotFoundError(Exception):
    """Raised when a tool name doesn't exist in the capability schema."""
    pass


class ToolInvocationError(Exception):
    """Raised when the underlying MCP tool call fails."""
    pass
