"""
Capability Schema — the abstract model extracted from an MCP server.

This is a faithful representation of what an MCP server exposes,
organized into three categories:
  1. Agent-facing capabilities (tools, prompts, resources)
  2. Operational features (logging, tasks, listChanged, subscriptions)
  3. Client requirements (sampling, elicitation, roots)
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field


# ─── Tool Models ────────────────────────────────────────────────────────────────

class CapabilityToolAnnotations(BaseModel):
    """Tool behavior hints — critical for LDAP policy filtering."""

    title: str | None = None
    read_only_hint: bool | None = Field(None, alias="readOnlyHint")
    destructive_hint: bool | None = Field(None, alias="destructiveHint")
    idempotent_hint: bool | None = Field(None, alias="idempotentHint")
    open_world_hint: bool | None = Field(None, alias="openWorldHint")

    model_config = {"populate_by_name": True}


class CapabilityToolExecution(BaseModel):
    """Tool execution metadata from MCP."""

    task_support: Literal["forbidden", "optional", "required"] | None = Field(
        None, alias="taskSupport"
    )

    model_config = {"populate_by_name": True}


class CapabilityTool(BaseModel):
    """A single executable operation exposed by an MCP server."""

    name: str
    title: str | None = None
    description: str | None = None
    input_schema: dict[str, Any] = Field(..., alias="inputSchema")
    output_schema: dict[str, Any] | None = Field(None, alias="outputSchema")
    annotations: CapabilityToolAnnotations | None = None
    execution: CapabilityToolExecution | None = None

    model_config = {"populate_by_name": True}


# ─── Prompt Models ──────────────────────────────────────────────────────────────

class CapabilityPromptArgument(BaseModel):
    """A single argument for a prompt template."""

    name: str
    description: str | None = None
    required: bool | None = None


class CapabilityPrompt(BaseModel):
    """An instruction template exposed by an MCP server."""

    name: str
    title: str | None = None
    description: str | None = None
    arguments: list[CapabilityPromptArgument] | None = None


# ─── Resource Models ────────────────────────────────────────────────────────────

class ResourceAnnotations(BaseModel):
    """Resource-level annotations."""

    audience: list[Literal["user", "assistant"]] | None = None
    priority: float | None = Field(None, ge=0.0, le=1.0)


class CapabilityResource(BaseModel):
    """A concrete addressable data source exposed by an MCP server."""

    name: str
    title: str | None = None
    uri: str
    description: str | None = None
    mime_type: str | None = Field(None, alias="mimeType")
    size: int | None = None
    annotations: ResourceAnnotations | None = None

    model_config = {"populate_by_name": True}


class CapabilityResourceTemplate(BaseModel):
    """A parameterized URI pattern for discovering resources."""

    name: str
    title: str | None = None
    uri_template: str = Field(..., alias="uriTemplate")
    description: str | None = None
    mime_type: str | None = Field(None, alias="mimeType")
    annotations: ResourceAnnotations | None = None

    model_config = {"populate_by_name": True}


# ─── Operational Features ───────────────────────────────────────────────────────

class TaskFeatures(BaseModel):
    """What task-related features the server supports."""

    supported: bool = False
    listable: bool = False
    cancellable: bool = False


class ListChangedFeatures(BaseModel):
    """Whether the server can notify about list changes."""

    tools: bool = False
    prompts: bool = False
    resources: bool = False


class SchemaFeatures(BaseModel):
    """Operational features the server supports — matters for control plane execution."""

    logging: bool = False
    completions: bool = False
    tasks: TaskFeatures = Field(default_factory=TaskFeatures)
    list_changed: ListChangedFeatures = Field(
        default_factory=ListChangedFeatures, alias="listChanged"
    )
    resource_subscription: bool = Field(False, alias="resourceSubscription")

    model_config = {"populate_by_name": True}


# ─── Client Requirements ────────────────────────────────────────────────────────

class SchemaRequirements(BaseModel):
    """What the server needs FROM the client/control-plane to operate.

    If sampling=True, the control plane must provide an LLM when executing tools.
    If elicitation=True, the control plane needs a user interaction channel.
    If roots=True, the control plane must expose filesystem roots.
    """

    sampling: bool = False
    sampling_with_tools: bool = Field(False, alias="samplingWithTools")
    elicitation: bool = False
    elicitation_url: bool = Field(False, alias="elicitationUrl")
    roots: bool = False

    model_config = {"populate_by_name": True}


# ─── Top-Level Schema ──────────────────────────────────────────────────────────

class ServerOrigin(BaseModel):
    """Preserved from the MCP server's initialize response."""

    name: str
    version: str
    protocol_version: str = Field(..., alias="protocolVersion")

    model_config = {"populate_by_name": True}


class SchemaMetadata(BaseModel):
    """Identity and provenance of this capability schema."""

    name: str = Field(..., description="kebab-case identifier")
    version: str = Field("0.0.0", description="semver")
    description: str = ""
    server_origin: ServerOrigin = Field(..., alias="serverOrigin")
    extracted_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        alias="extractedAt",
    )
    tags: list[str] = Field(default_factory=list)

    model_config = {"populate_by_name": True}


class CapabilitySchema(BaseModel):
    """The complete capability model extracted from a single MCP server.

    Organized into:
      - metadata: identity and provenance
      - tools: executable operations (agent-facing)
      - prompts: instruction templates (agent-facing)
      - resources: concrete data sources (agent-facing)
      - resource_templates: parameterized data patterns (agent-facing)
      - features: operational metadata (control-plane)
      - requirements: client needs (control-plane)
    """

    api_version: str = Field("capabilityschema.io/v1", alias="apiVersion")
    kind: Literal["CapabilitySchema"] = "CapabilitySchema"
    metadata: SchemaMetadata

    # Agent-facing capabilities
    tools: list[CapabilityTool] = Field(default_factory=list)
    prompts: list[CapabilityPrompt] = Field(default_factory=list)
    resources: list[CapabilityResource] = Field(default_factory=list)
    resource_templates: list[CapabilityResourceTemplate] = Field(
        default_factory=list, alias="resourceTemplates"
    )

    # Control plane concerns
    features: SchemaFeatures = Field(default_factory=SchemaFeatures)
    requirements: SchemaRequirements = Field(default_factory=SchemaRequirements)

    model_config = {"populate_by_name": True}

    # ─── Serialization ──────────────────────────────────────────────────────

    def to_yaml(self) -> str:
        """Serialize to YAML using camelCase field names."""
        data = self.model_dump(by_alias=True, exclude_none=True)
        return yaml.dump(data, default_flow_style=False, sort_keys=False, width=120)

    def to_json(self, indent: int = 2) -> str:
        """Serialize to JSON using camelCase field names."""
        return self.model_dump_json(by_alias=True, exclude_none=True, indent=indent)

    @classmethod
    def from_yaml(cls, yaml_str: str) -> "CapabilitySchema":
        """Deserialize from YAML."""
        data = yaml.safe_load(yaml_str)
        return cls.model_validate(data)

    @classmethod
    def from_json(cls, json_str: str) -> "CapabilitySchema":
        """Deserialize from JSON."""
        data = json.loads(json_str)
        return cls.model_validate(data)

    # ─── Queries ────────────────────────────────────────────────────────────

    def get_tool(self, name: str) -> CapabilityTool | None:
        """Look up a tool by name."""
        return next((t for t in self.tools if t.name == name), None)

    def get_readonly_tools(self) -> list[CapabilityTool]:
        """Return only tools annotated as read-only (safe for restricted agents)."""
        return [
            t for t in self.tools
            if t.annotations and t.annotations.read_only_hint is True
        ]

    def get_destructive_tools(self) -> list[CapabilityTool]:
        """Return tools annotated as destructive (need elevated permissions)."""
        return [
            t for t in self.tools
            if t.annotations and t.annotations.destructive_hint is True
        ]

    @property
    def tool_names(self) -> list[str]:
        return [t.name for t in self.tools]

    @property
    def prompt_names(self) -> list[str]:
        return [p.name for p in self.prompts]

    @property
    def summary(self) -> str:
        """One-line summary of what this schema contains."""
        parts = []
        if self.tools:
            parts.append(f"{len(self.tools)} tools")
        if self.prompts:
            parts.append(f"{len(self.prompts)} prompts")
        if self.resources:
            parts.append(f"{len(self.resources)} resources")
        if self.resource_templates:
            parts.append(f"{len(self.resource_templates)} resource templates")
        return f"{self.metadata.name}@{self.metadata.version}: {', '.join(parts) or 'empty'}"
