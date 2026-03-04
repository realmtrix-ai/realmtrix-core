# Realmtrix

Universal tool registry for AI agents. Register MCP servers, browse their capabilities, and generate typed agent code — all from the command line.

## What it does

Realmtrix connects to [MCP](https://modelcontextprotocol.io) servers, extracts a **CapabilitySchema** (tools, prompts, resources, annotations), and gives you developer tooling to work with it:

```
realmtrix inspect --stdio "python3 my_server.py"    # browse capabilities
realmtrix generate --stdio "python3 my_server.py"   # generate agent code
realmtrix export --stdio "python3 my_server.py"      # export schema as YAML/JSON
```

The generated code is a working agent stub with typed tool definitions, an execution router, and an agentic loop — ready to run against Anthropic or OpenAI APIs.

## Quick Start

### Install from source

```bash
git clone https://github.com/realmtrix/realmtrix.git
cd realmtrix
pip install -e .
```

### Docker (one-click)

```bash
docker build -t realmtrix .
docker run -it realmtrix inspect --stdio "python3 /app/examples/example_mcp_server.py"
```

### Try it

The repo includes an example MCP server with invoice processing tools:

```bash
# See what the server offers
realmtrix inspect --stdio "python3 examples/example_mcp_server.py"

# Generate an Anthropic agent with all tools
realmtrix generate --stdio "python3 examples/example_mcp_server.py" --framework anthropic -o agent.py

# Generate an OpenAI agent with specific tools
realmtrix generate --stdio "python3 examples/example_mcp_server.py" --framework openai --tools extractInvoice,validateInvoice

# Export the capability schema
realmtrix export --stdio "python3 examples/example_mcp_server.py" --format yaml
```

## CLI Commands

**`realmtrix inspect`** — Connect to an MCP server and display all capabilities: tools (with input/output schemas, annotations like read-only/destructive), prompts, resources, server features, and client requirements.

**`realmtrix generate`** — Generate ready-to-run agent stub code. Supports `--framework anthropic` (default), `--framework openai`, or `--framework mcp-client`. Use `--tools` to select specific tools.

**`realmtrix export`** — Export the full CapabilitySchema as YAML or JSON.

## Python API

```python
from realmtrix import MCPCapabilityAdapter, StdioTransport

# Extract a schema from any MCP server
adapter = MCPCapabilityAdapter()
transport = StdioTransport(command="python3", args=["my_server.py"])
schema = await adapter.extract_schema(transport)

# Browse tools
for tool in schema.tools:
    print(f"{tool.name}: {tool.description}")
    if tool.annotations and tool.annotations.destructive_hint:
        print("  ⚠️  destructive")

# Convert to LLM-native formats
from realmtrix import to_anthropic_tools, to_openai_tools
anthropic_tools = to_anthropic_tools(schema)
openai_tools = to_openai_tools(schema)

# Generate agent code
from realmtrix import generate_agent_code
code = generate_agent_code(schema, framework="anthropic")
```

## CapabilitySchema

The core abstraction. Every MCP server gets mapped to a CapabilitySchema:

```yaml
metadata:
  name: invoice-processor
  version: "1.0.0"
  tags: [finance, invoices]
tools:
  - name: extractInvoice
    description: Extract structured data from an invoice document
    inputSchema:
      type: object
      properties:
        documentUri: { type: string }
      required: [documentUri]
    annotations:
      readOnlyHint: true
  - name: submitToErp
    description: Submit invoice to the ERP system
    annotations:
      destructiveHint: true
      openWorldHint: true
prompts:
  - name: analyze-invoice
    description: Analyze an invoice and suggest next steps
resources:
  - uri: config://processing-rules
    description: Current invoice processing rules
```

This schema is protocol-agnostic — the same format works whether the source is MCP, Spring Boot (`@ToolCapability` annotations), or OpenAPI.

## Project Structure

```
src/realmtrix/
├── __init__.py          # Public API
├── schema.py            # CapabilitySchema models (Pydantic)
├── adapter.py           # MCP ↔ Schema bridge (introspect + invoke)
├── tool_formats.py      # Convert to Anthropic/OpenAI/MCP formats
├── codegen.py           # Generate agent stub code
├── cli.py               # CLI entry point
└── scanners/
    └── spring.py        # Spring Boot @ToolCapability scanner
examples/
├── example_mcp_server.py  # Sample MCP server for testing
└── demo.py                # End-to-end demo script
```

## Requirements

- Python 3.10+
- An MCP server to connect to (or use the included example)

## License

Apache 2.0
