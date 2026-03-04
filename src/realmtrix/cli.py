#!/usr/bin/env python3
"""
realmtrix — CLI for browsing MCP server capabilities and generating agent code.

The developer workflow:
  1. Point at an MCP server (stdio command or SSE URL)
  2. Browse: see all tools, prompts, resources with their schemas
  3. Select: pick the tools you want in your agent
  4. Generate: get ready-to-run Python agent stub code

Usage:
  # Inspect a local MCP server
  realmtrix inspect --stdio "python3 my_server.py"

  # Inspect a remote MCP server
  realmtrix inspect --sse "https://mcp.example.com/sse"

  # Generate agent code with selected tools
  realmtrix generate --stdio "python3 my_server.py" --tools extractInvoice,validateInvoice --framework anthropic

  # Generate with all tools
  realmtrix generate --stdio "python3 my_server.py" --framework openai

  # Export capability schema
  realmtrix export --stdio "python3 my_server.py" --format yaml --output schema.yaml
"""

from __future__ import annotations

import argparse
import asyncio
import json
import shlex
import sys
from typing import Any

from .adapter import MCPCapabilityAdapter, StdioTransport, SSETransport
from .schema import CapabilitySchema, CapabilityTool
from .codegen import generate_agent_code, FRAMEWORKS


def make_transport(args: argparse.Namespace) -> StdioTransport | SSETransport:
    """Build a transport config from CLI args."""
    if args.stdio:
        parts = shlex.split(args.stdio)
        return StdioTransport(command=parts[0], args=parts[1:])
    elif args.sse:
        return SSETransport(url=args.sse)
    else:
        print("Error: must specify --stdio or --sse", file=sys.stderr)
        sys.exit(1)


# ─── inspect command ───────────────────────────────────────────────────────────


async def cmd_inspect(args: argparse.Namespace) -> None:
    """Connect to an MCP server and display its capabilities."""
    adapter = MCPCapabilityAdapter()
    transport = make_transport(args)

    schema = await adapter.extract_schema(transport)

    print(f"\n{'=' * 70}")
    print(f"  {schema.metadata.server_origin.name} v{schema.metadata.server_origin.version}")
    print(f"  Protocol: {schema.metadata.server_origin.protocol_version}")
    print(f"{'=' * 70}")

    # Tools
    if schema.tools:
        print(f"\n  TOOLS ({len(schema.tools)})")
        print(f"  {'─' * 66}")
        for t in schema.tools:
            flags = _tool_flags(t)
            print(f"  {t.name}{flags}")
            if t.description:
                print(f"    {t.description}")
            props = t.input_schema.get("properties", {})
            required = set(t.input_schema.get("required", []))
            if props:
                params = []
                for pname, pschema in props.items():
                    req = "*" if pname in required else ""
                    ptype = pschema.get("type", "any")
                    params.append(f"{pname}{req}: {ptype}")
                print(f"    params: {', '.join(params)}")
            if t.output_schema:
                out_props = list(t.output_schema.get("properties", {}).keys())
                if out_props:
                    print(f"    returns: {', '.join(out_props)}")
            print()

    # Prompts
    if schema.prompts:
        print(f"  PROMPTS ({len(schema.prompts)})")
        print(f"  {'─' * 66}")
        for p in schema.prompts:
            print(f"  {p.name}")
            if p.description:
                print(f"    {p.description}")
            if p.arguments:
                args_str = ", ".join(
                    f"{a.name}{'*' if a.required else ''}" for a in p.arguments
                )
                print(f"    args: {args_str}")
            print()

    # Resources
    if schema.resources or schema.resource_templates:
        total = len(schema.resources) + len(schema.resource_templates)
        print(f"  RESOURCES ({total})")
        print(f"  {'─' * 66}")
        for r in schema.resources:
            print(f"  {r.uri}")
            if r.description:
                print(f"    {r.description}")
            if r.mime_type:
                print(f"    type: {r.mime_type}")
            print()
        for rt in schema.resource_templates:
            print(f"  {rt.uri_template}  (template)")
            if rt.description:
                print(f"    {rt.description}")
            print()

    # Features & Requirements
    print(f"  FEATURES")
    print(f"  {'─' * 66}")
    features = []
    if schema.features.logging:
        features.append("logging")
    if schema.features.completions:
        features.append("completions")
    if schema.features.tasks.supported:
        features.append("async-tasks")
    if schema.features.resource_subscription:
        features.append("resource-subscriptions")
    print(f"  {', '.join(features) if features else '(none)'}")

    reqs = []
    if schema.requirements.sampling:
        reqs.append("sampling")
    if schema.requirements.elicitation:
        reqs.append("elicitation")
    if schema.requirements.roots:
        reqs.append("filesystem-roots")
    if reqs:
        print(f"\n  REQUIRES FROM CLIENT")
        print(f"  {'─' * 66}")
        print(f"  {', '.join(reqs)}")

    print()


# ─── generate command ──────────────────────────────────────────────────────────


async def cmd_generate(args: argparse.Namespace) -> None:
    """Generate agent stub code from MCP server capabilities."""
    adapter = MCPCapabilityAdapter()
    transport = make_transport(args)

    schema = await adapter.extract_schema(transport)

    # Filter tools if specified
    tool_names = None
    if args.tools:
        tool_names = [t.strip() for t in args.tools.split(",")]

    code = generate_agent_code(
        schema=schema,
        framework=args.framework,
        tool_names=tool_names,
        class_name=args.class_name,
    )

    if args.output:
        with open(args.output, "w") as f:
            f.write(code)
        print(f"Generated {args.output}", file=sys.stderr)
    else:
        print(code)


# ─── export command ────────────────────────────────────────────────────────────


async def cmd_export(args: argparse.Namespace) -> None:
    """Export the capability schema as YAML or JSON."""
    adapter = MCPCapabilityAdapter()
    transport = make_transport(args)

    schema = await adapter.extract_schema(transport)

    if args.format == "yaml":
        output = schema.to_yaml()
    else:
        output = schema.to_json(indent=2)

    if args.output:
        with open(args.output, "w") as f:
            f.write(output)
        print(f"Exported to {args.output}", file=sys.stderr)
    else:
        print(output)


# ─── Helpers ───────────────────────────────────────────────────────────────────


def _tool_flags(tool: CapabilityTool) -> str:
    """Format annotation flags for display."""
    if not tool.annotations:
        return ""
    flags = []
    if tool.annotations.read_only_hint:
        flags.append("read-only")
    if tool.annotations.destructive_hint:
        flags.append("DESTRUCTIVE")
    if tool.annotations.idempotent_hint:
        flags.append("idempotent")
    if tool.annotations.open_world_hint:
        flags.append("open-world")
    return f"  [{', '.join(flags)}]" if flags else ""


# ─── CLI entry point ──────────────────────────────────────────────────────────


def main():
    parser = argparse.ArgumentParser(
        prog="realmtrix",
        description="Browse MCP server capabilities and generate agent code",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # Shared transport args
    def add_transport_args(p):
        group = p.add_mutually_exclusive_group(required=True)
        group.add_argument("--stdio", help='Stdio command (e.g., "python3 server.py")')
        group.add_argument("--sse", help="SSE endpoint URL")

    # inspect
    p_inspect = subparsers.add_parser("inspect", help="Inspect MCP server capabilities")
    add_transport_args(p_inspect)

    # generate
    p_gen = subparsers.add_parser("generate", help="Generate agent stub code")
    add_transport_args(p_gen)
    p_gen.add_argument(
        "--framework", choices=list(FRAMEWORKS.keys()), default="anthropic",
        help="Target framework (default: anthropic)",
    )
    p_gen.add_argument(
        "--tools", help="Comma-separated tool names (default: all)",
    )
    p_gen.add_argument(
        "--class-name", default="Agent",
        help="Class name for generated agent (default: Agent)",
    )
    p_gen.add_argument("--output", "-o", help="Output file (default: stdout)")

    # export
    p_export = subparsers.add_parser("export", help="Export capability schema")
    add_transport_args(p_export)
    p_export.add_argument(
        "--format", choices=["yaml", "json"], default="yaml",
        help="Output format (default: yaml)",
    )
    p_export.add_argument("--output", "-o", help="Output file (default: stdout)")

    args = parser.parse_args()

    if args.command == "inspect":
        asyncio.run(cmd_inspect(args))
    elif args.command == "generate":
        asyncio.run(cmd_generate(args))
    elif args.command == "export":
        asyncio.run(cmd_export(args))


if __name__ == "__main__":
    main()
