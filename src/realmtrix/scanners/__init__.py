"""
Tool Source Scanners — extract CapabilitySchemas from various backends.

Each scanner takes a different type of service and produces the same
CapabilitySchema output. This is how the registry becomes universal:

  MCP Server       → MCPScanner       → CapabilitySchema
  Spring Boot      → SpringScanner    → CapabilitySchema
  OpenAPI/Swagger  → OpenAPIScanner   → CapabilitySchema
  gRPC + reflection → GRPCScanner    → CapabilitySchema

The registry doesn't care where a tool came from. It's all CapabilitySchemas.
"""
