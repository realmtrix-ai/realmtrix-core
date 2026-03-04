#!/usr/bin/env python3
"""
A minimal MCP server for testing the Capability Adapter.

Exposes:
  - 3 tools (readOnly, destructive, and normal)
  - 2 prompts
  - 1 resource
  - 1 resource template

This gives the adapter a rich surface to introspect.
"""

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import (
    CallToolResult,
    TextContent,
    Tool,
    ToolAnnotations,
    Prompt,
    PromptArgument,
    PromptMessage,
    GetPromptResult,
    Resource,
    ResourceTemplate,
)


app = Server("invoice-processor")


# ─── Tools ──────────────────────────────────────────────────────────────────────

@app.list_tools()
async def list_tools() -> list[Tool]:
    return [
        Tool(
            name="extractInvoice",
            description="Extract structured invoice data from a document image or PDF",
            inputSchema={
                "type": "object",
                "properties": {
                    "documentUri": {"type": "string", "description": "URI of the document to process"},
                    "hints": {"type": "string", "description": "Optional hints for extraction"},
                },
                "required": ["documentUri"],
            },
            outputSchema={
                "type": "object",
                "properties": {
                    "vendor": {"type": "string"},
                    "invoiceNumber": {"type": "string"},
                    "date": {"type": "string", "format": "date"},
                    "amount": {"type": "number"},
                    "currency": {"type": "string", "enum": ["USD", "EUR", "GBP"]},
                    "lineItems": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "description": {"type": "string"},
                                "quantity": {"type": "integer"},
                                "unitPrice": {"type": "number"},
                            },
                        },
                    },
                },
            },
            annotations=ToolAnnotations(
                readOnlyHint=True,
                destructiveHint=False,
                idempotentHint=True,
                openWorldHint=False,
            ),
        ),
        Tool(
            name="validateInvoice",
            description="Validate an extracted invoice against business rules",
            inputSchema={
                "type": "object",
                "properties": {
                    "invoice": {"type": "object", "description": "The extracted invoice object"},
                    "strictMode": {"type": "boolean", "default": False},
                },
                "required": ["invoice"],
            },
            outputSchema={
                "type": "object",
                "properties": {
                    "valid": {"type": "boolean"},
                    "score": {"type": "number", "minimum": 0, "maximum": 100},
                    "errors": {"type": "array", "items": {"type": "string"}},
                    "warnings": {"type": "array", "items": {"type": "string"}},
                },
            },
            annotations=ToolAnnotations(
                readOnlyHint=True,
                destructiveHint=False,
                idempotentHint=True,
            ),
        ),
        Tool(
            name="submitToErp",
            description="Submit a validated invoice to the ERP system for payment processing",
            inputSchema={
                "type": "object",
                "properties": {
                    "invoice": {"type": "object"},
                    "approver": {"type": "string"},
                    "priority": {"type": "string", "enum": ["normal", "urgent"]},
                },
                "required": ["invoice"],
            },
            outputSchema={
                "type": "object",
                "properties": {
                    "transactionId": {"type": "string"},
                    "status": {"type": "string", "enum": ["accepted", "rejected", "pending"]},
                    "estimatedProcessingTime": {"type": "string"},
                },
            },
            annotations=ToolAnnotations(
                readOnlyHint=False,
                destructiveHint=True,
                idempotentHint=False,
                openWorldHint=True,
            ),
        ),
    ]


@app.call_tool()
async def call_tool(name: str, arguments: dict) -> CallToolResult:
    if name == "extractInvoice":
        return CallToolResult(
            content=[TextContent(type="text", text="Invoice extracted successfully")],
            structuredContent={
                "vendor": "Acme Corp",
                "invoiceNumber": "INV-2024-001",
                "date": "2024-03-01",
                "amount": 1250.00,
                "currency": "USD",
                "lineItems": [{"description": "Widget A", "quantity": 10, "unitPrice": 125.00}],
            },
        )
    elif name == "validateInvoice":
        return CallToolResult(
            content=[TextContent(type="text", text="Invoice validated")],
            structuredContent={
                "valid": True,
                "score": 95,
                "errors": [],
                "warnings": ["Due date not specified"],
            },
        )
    elif name == "submitToErp":
        return CallToolResult(
            content=[TextContent(type="text", text="Invoice submitted to ERP")],
            structuredContent={
                "transactionId": "TXN-20240301-0042",
                "status": "accepted",
                "estimatedProcessingTime": "2 business days",
            },
        )
    else:
        return CallToolResult(
            content=[TextContent(type="text", text=f"Unknown tool: {name}")],
            isError=True,
        )


# ─── Prompts ────────────────────────────────────────────────────────────────────

@app.list_prompts()
async def list_prompts() -> list[Prompt]:
    return [
        Prompt(
            name="extract-invoice",
            description="Extract structured invoice data from a document",
            arguments=[
                PromptArgument(name="documentUri", description="URI of the document", required=True),
                PromptArgument(name="hints", description="Optional extraction hints", required=False),
            ],
        ),
        Prompt(
            name="summarize-invoices",
            description="Summarize a batch of invoices for review",
            arguments=[
                PromptArgument(name="invoiceIds", description="Comma-separated invoice IDs", required=True),
                PromptArgument(name="format", description="Output format: brief or detailed", required=False),
            ],
        ),
    ]


@app.get_prompt()
async def get_prompt(name: str, arguments: dict | None = None) -> GetPromptResult:
    if name == "extract-invoice":
        return GetPromptResult(
            messages=[
                PromptMessage(
                    role="user",
                    content=TextContent(
                        type="text",
                        text=f"Extract invoice data from: {arguments.get('documentUri', 'unknown')}",
                    ),
                )
            ]
        )
    raise ValueError(f"Unknown prompt: {name}")


# ─── Resources ──────────────────────────────────────────────────────────────────

@app.list_resources()
async def list_resources() -> list[Resource]:
    return [
        Resource(
            uri="documents://invoices/pending",
            name="Pending Invoices",
            description="List of invoices awaiting processing",
            mimeType="application/json",
        ),
    ]


@app.list_resource_templates()
async def list_resource_templates() -> list[ResourceTemplate]:
    return [
        ResourceTemplate(
            uriTemplate="documents://invoices/{invoiceId}",
            name="Invoice Document",
            description="A specific invoice document by ID",
            mimeType="application/pdf",
        ),
    ]


# ─── Run ────────────────────────────────────────────────────────────────────────

async def main():
    async with stdio_server() as (read, write):
        await app.run(read, write, app.create_initialization_options())


if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
