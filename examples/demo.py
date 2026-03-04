#!/usr/bin/env python3
"""
Demo: MCP Capability Adapter in action.

Connects to a local MCP test server (invoice-processor),
extracts a CapabilitySchema, prints it as YAML, then invokes
tools through the abstract capability model.

Usage:
    cd mcp_capability_adapter/
    PYTHONPATH=. python demo.py
"""

import asyncio
import os

from mcp_capability_adapter import MCPCapabilityAdapter, CapabilitySchema
from mcp_capability_adapter.adapter import StdioTransport


async def main():
    adapter = MCPCapabilityAdapter()

    # ─── Step 1: Introspect a local MCP server ─────────────────────────────
    print("=" * 70)
    print("STEP 1: Connecting to MCP test server and extracting schema...")
    print("=" * 70)

    # Use our local test server (Python MCP server, no network needed)
    demo_dir = os.path.dirname(os.path.abspath(__file__))
    transport = StdioTransport(
        command="python3",
        args=[os.path.join(demo_dir, "test_server.py")],
    )

    async with adapter.connect(transport, tags=["finance", "invoicing"]) as conn:
        schema = conn.schema

        # Print summary
        print(f"\n  {schema.summary}\n")

        # ─── Step 2: Print the full YAML schema ────────────────────────────
        print("=" * 70)
        print("STEP 2: Full CapabilitySchema (YAML)")
        print("=" * 70)
        print()
        print(schema.to_yaml())

        # ─── Step 3: Query the schema ──────────────────────────────────────
        print("=" * 70)
        print("STEP 3: Querying the schema")
        print("=" * 70)

        print(f"  All tools:      {schema.tool_names}")
        print(f"  Read-only:      {[t.name for t in schema.get_readonly_tools()]}")
        print(f"  Destructive:    {[t.name for t in schema.get_destructive_tools()]}")
        print(f"  Prompts:        {schema.prompt_names}")
        print(f"  Features:       logging={schema.features.logging}, "
              f"tasks={schema.features.tasks.supported}")
        print(f"  Requirements:   sampling={schema.requirements.sampling}, "
              f"elicitation={schema.requirements.elicitation}")

        # Show a tool's input/output schema
        tool = schema.get_tool("extractInvoice")
        if tool:
            print(f"\n  Tool detail — {tool.name}:")
            print(f"    Description:   {tool.description}")
            print(f"    Input fields:  {list(tool.input_schema.get('properties', {}).keys())}")
            if tool.output_schema:
                print(f"    Output fields: {list(tool.output_schema.get('properties', {}).keys())}")
            if tool.annotations:
                print(f"    Read-only:     {tool.annotations.read_only_hint}")
                print(f"    Destructive:   {tool.annotations.destructive_hint}")
        print()

        # ─── Step 4: Invoke tools through the abstract model ──────────────
        print("=" * 70)
        print("STEP 4: Invoking tools through abstract capability model")
        print("=" * 70)

        # Extract an invoice
        print("\n  -> Invoking: extractInvoice")
        result = await adapter.invoke_tool(
            conn,
            "extractInvoice",
            {"documentUri": "documents://invoices/INV-2024-001"},
        )
        print(f"     {result}")

        # Validate it
        print("\n  -> Invoking: validateInvoice")
        result = await adapter.invoke_tool(
            conn,
            "validateInvoice",
            {"invoice": {"vendor": "Acme", "amount": 1250.00}, "strictMode": True},
        )
        print(f"     {result}")

        # Submit to ERP (destructive operation)
        print("\n  -> Invoking: submitToErp (destructive!)")
        result = await adapter.invoke_tool(
            conn,
            "submitToErp",
            {"invoice": {"vendor": "Acme", "invoiceNumber": "INV-2024-001"}, "approver": "duncan"},
        )
        print(f"     {result}")

        # ─── Step 5: Test error handling ───────────────────────────────────
        print("\n" + "=" * 70)
        print("STEP 5: Error handling — calling a nonexistent tool")
        print("=" * 70)

        try:
            await adapter.invoke_tool(conn, "nonexistent_tool", {})
        except Exception as e:
            print(f"  Caught expected error: {type(e).__name__}")
            print(f"    {e}")

        # ─── Step 6: Serialize and round-trip ─────────────────────────────
        print("\n" + "=" * 70)
        print("STEP 6: Serialize and round-trip verification")
        print("=" * 70)

        # Save YAML
        yaml_path = os.path.join(demo_dir, "output-schema.yaml")
        with open(yaml_path, "w") as f:
            f.write(schema.to_yaml())
        print(f"  YAML saved to {yaml_path}")

        # Save JSON
        json_path = os.path.join(demo_dir, "output-schema.json")
        with open(json_path, "w") as f:
            f.write(schema.to_json())
        print(f"  JSON saved to {json_path}")

        # Round-trip YAML
        reloaded = CapabilitySchema.from_yaml(schema.to_yaml())
        assert reloaded.tool_names == schema.tool_names, "YAML round-trip failed!"
        print(f"  YAML round-trip verified ({len(reloaded.tools)} tools)")

        # Round-trip JSON
        reloaded_json = CapabilitySchema.from_json(schema.to_json())
        assert reloaded_json.tool_names == schema.tool_names, "JSON round-trip failed!"
        print(f"  JSON round-trip verified ({len(reloaded_json.tools)} tools)")

    print("\n" + "=" * 70)
    print("DONE — all steps passed")
    print("=" * 70)


if __name__ == "__main__":
    asyncio.run(main())
