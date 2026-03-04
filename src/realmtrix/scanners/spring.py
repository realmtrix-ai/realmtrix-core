"""
Spring Boot Scanner — extract CapabilitySchemas from annotated Spring services.

The idea: a Java/Kotlin developer annotates their Spring Boot service methods
with @ToolCapability, and this scanner reads those annotations (via a small
actuator endpoint or classpath scan) and produces a CapabilitySchema.

The Spring service becomes a tool source alongside MCP servers, and the
developer building agents doesn't know or care that it's Spring underneath.

== How it works ==

Option A: Actuator endpoint (recommended for production)
  The Spring Boot app includes a small library that exposes:
    GET /actuator/capabilities → CapabilitySchema JSON

Option B: Source scanning (for dev tooling / VS Code)
  This scanner parses Java/Kotlin source files to find @ToolCapability
  annotations and builds schemas from them.

== Spring Annotations (the Java side) ==

  @ToolCapability(
      name = "calculateTax",
      description = "Calculate tax for an invoice based on jurisdiction",
      readOnly = true,
      idempotent = true
  )
  @PostMapping("/api/tax/calculate")
  public TaxResult calculateTax(@RequestBody TaxRequest request) { ... }

  // The annotations map directly to CapabilitySchema tools:
  //   name         → tool.name
  //   description  → tool.description
  //   readOnly     → tool.annotations.readOnlyHint
  //   idempotent   → tool.annotations.idempotentHint
  //   destructive  → tool.annotations.destructiveHint
  //   HTTP method  → tool binding type
  //   Request body → tool.inputSchema (from Jackson/OpenAPI schema)
  //   Return type  → tool.outputSchema

== Example: What a Spring Boot team provides ==

  // TaxService.java
  @RestController
  @CapabilitySchema(
      name = "tax-calculator",
      version = "1.2.0",
      description = "Tax calculation and compliance service",
      tags = {"finance", "tax", "compliance"}
  )
  public class TaxService {

      @ToolCapability(
          name = "calculateTax",
          description = "Calculate tax for a given amount and jurisdiction",
          readOnly = true
      )
      @PostMapping("/api/tax/calculate")
      public TaxResult calculateTax(@RequestBody TaxRequest request) {
          // implementation
      }

      @ToolCapability(
          name = "submitTaxFiling",
          description = "Submit a tax filing to the IRS",
          destructive = true,
          openWorld = true
      )
      @PostMapping("/api/tax/file")
      public FilingResult submitFiling(@RequestBody FilingRequest request) {
          // implementation
      }
  }

== What the scanner produces ==

  CapabilitySchema:
    name: tax-calculator
    version: 1.2.0
    tools:
      - name: calculateTax
        inputSchema: {from TaxRequest class}
        outputSchema: {from TaxResult class}
        annotations: {readOnly: true}
        binding: {type: http, target: /api/tax/calculate, method: POST}
      - name: submitTaxFiling
        inputSchema: {from FilingRequest class}
        outputSchema: {from FilingResult class}
        annotations: {destructive: true, openWorld: true}
        binding: {type: http, target: /api/tax/file, method: POST}
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from ..schema import (
    CapabilitySchema,
    CapabilityTool,
    CapabilityToolAnnotations,
    SchemaMetadata,
    ServerOrigin,
)


# ─── Option A: Actuator Endpoint Scanner ───────────────────────────────────────


class SpringActuatorScanner:
    """Scan a Spring Boot app via its /actuator/capabilities endpoint.

    The Spring app must include the realmtrix-spring-boot-starter library,
    which auto-registers an actuator endpoint that exposes the schema.

    This is the simplest integration: add a Maven/Gradle dependency,
    annotate your methods, and the scanner picks it up.
    """

    async def scan(
        self,
        base_url: str,
        actuator_path: str = "/actuator/capabilities",
        tags: list[str] | None = None,
    ) -> CapabilitySchema:
        """Fetch the CapabilitySchema from a Spring Boot actuator endpoint."""
        import httpx

        url = base_url.rstrip("/") + actuator_path
        async with httpx.AsyncClient() as client:
            resp = await client.get(url)
            resp.raise_for_status()
            data = resp.json()

        # The actuator endpoint returns a CapabilitySchema-compatible JSON
        schema = CapabilitySchema.model_validate(data)

        if tags:
            schema.metadata.tags = tags

        return schema


# ─── Option B: Source Code Scanner ─────────────────────────────────────────────


@dataclass
class ScannedTool:
    """A tool found by scanning Java/Kotlin source."""
    name: str
    description: str
    http_method: str
    http_path: str
    read_only: bool | None = None
    destructive: bool | None = None
    idempotent: bool | None = None
    open_world: bool | None = None
    request_type: str | None = None
    return_type: str | None = None


class SpringSourceScanner:
    """Scan Java/Kotlin source files for @ToolCapability annotations.

    For dev tooling and VS Code — doesn't need the app running.
    Parses annotations from source code and builds a schema.
    """

    # Regex patterns for Java annotation parsing
    _TOOL_ANNOTATION = re.compile(
        r'@ToolCapability\s*\(([^)]+)\)',
        re.DOTALL,
    )
    _SCHEMA_ANNOTATION = re.compile(
        r'@CapabilitySchema\s*\(([^)]+)\)',
        re.DOTALL,
    )
    _MAPPING_ANNOTATION = re.compile(
        r'@(Get|Post|Put|Delete|Patch)Mapping\s*\(\s*"([^"]+)"\s*\)',
    )
    _REQUEST_BODY = re.compile(
        r'@RequestBody\s+(\w+)',
    )
    _RETURN_TYPE = re.compile(
        r'public\s+(\w+)\s+\w+\s*\(',
    )
    _ATTR_PATTERN = re.compile(
        r'(\w+)\s*=\s*("([^"]*)"|(\w+))',
    )

    def scan_file(self, source_code: str) -> CapabilitySchema | None:
        """Scan a single Java/Kotlin file and extract a CapabilitySchema.

        Returns None if no @CapabilitySchema annotation is found.
        """
        # Extract class-level schema metadata
        schema_match = self._SCHEMA_ANNOTATION.search(source_code)
        if not schema_match:
            return None

        schema_attrs = self._parse_annotation_attrs(schema_match.group(1))

        # Extract all @ToolCapability methods
        tools = []
        for tool_match in self._TOOL_ANNOTATION.finditer(source_code):
            tool_attrs = self._parse_annotation_attrs(tool_match.group(1))

            # Find the HTTP mapping that follows this annotation
            # (search in the ~500 chars after the annotation)
            after_annotation = source_code[tool_match.end():tool_match.end() + 500]

            http_method = "POST"
            http_path = ""
            mapping_match = self._MAPPING_ANNOTATION.search(after_annotation)
            if mapping_match:
                http_method = mapping_match.group(1).upper()
                http_path = mapping_match.group(2)

            # Find request body type
            request_type = None
            body_match = self._REQUEST_BODY.search(after_annotation)
            if body_match:
                request_type = body_match.group(1)

            # Find return type
            return_type = None
            return_match = self._RETURN_TYPE.search(after_annotation)
            if return_match:
                return_type = return_match.group(1)

            annotations = CapabilityToolAnnotations(
                read_only_hint=tool_attrs.get("readOnly") == "true",
                destructive_hint=tool_attrs.get("destructive") == "true",
                idempotent_hint=tool_attrs.get("idempotent") == "true",
                open_world_hint=tool_attrs.get("openWorld") == "true",
            )

            # Build a basic input schema from the request type name
            # (In production, this would parse the actual Java class)
            input_schema: dict[str, Any] = {"type": "object", "properties": {}}
            if request_type:
                input_schema["x-java-type"] = request_type

            output_schema: dict[str, Any] | None = None
            if return_type and return_type != "void":
                output_schema = {"type": "object", "x-java-type": return_type}

            tools.append(CapabilityTool(
                name=tool_attrs.get("name", "unnamed"),
                description=tool_attrs.get("description", ""),
                input_schema=input_schema,
                output_schema=output_schema,
                annotations=annotations,
            ))

        if not tools:
            return None

        # Parse tags from annotation
        tags_str = schema_attrs.get("tags", "")
        tags = [t.strip().strip('"') for t in tags_str.split(",") if t.strip()] if tags_str else []

        return CapabilitySchema(
            metadata=SchemaMetadata(
                name=schema_attrs.get("name", "unknown"),
                version=schema_attrs.get("version", "0.0.0"),
                description=schema_attrs.get("description", ""),
                server_origin=ServerOrigin(
                    name=schema_attrs.get("name", "unknown"),
                    version=schema_attrs.get("version", "0.0.0"),
                    protocol_version="spring-boot",
                ),
                tags=tags,
            ),
            tools=tools,
        )

    def _parse_annotation_attrs(self, attrs_str: str) -> dict[str, str]:
        """Parse key=value pairs from a Java annotation body."""
        result = {}
        for match in self._ATTR_PATTERN.finditer(attrs_str):
            key = match.group(1)
            value = match.group(3) or match.group(4)  # quoted or unquoted
            result[key] = value
        return result


# ─── Example Java Annotations (for documentation/reference) ───────────────────

EXAMPLE_JAVA_ANNOTATIONS = '''
// pom.xml dependency:
// <dependency>
//     <groupId>io.realmtrix</groupId>
//     <artifactId>realmtrix-spring-boot-starter</artifactId>
//     <version>0.1.0</version>
// </dependency>

package com.example.tax;

import io.realmtrix.annotations.CapabilitySchema;
import io.realmtrix.annotations.ToolCapability;

@RestController
@CapabilitySchema(
    name = "tax-calculator",
    version = "1.2.0",
    description = "Tax calculation and compliance service",
    tags = {"finance", "tax", "compliance"}
)
public class TaxService {

    @ToolCapability(
        name = "calculateTax",
        description = "Calculate tax for a given amount and jurisdiction",
        readOnly = true,
        idempotent = true
    )
    @PostMapping("/api/tax/calculate")
    public TaxResult calculateTax(@RequestBody TaxRequest request) {
        // ...
    }

    @ToolCapability(
        name = "lookupTaxRate",
        description = "Look up the current tax rate for a jurisdiction",
        readOnly = true,
        idempotent = true
    )
    @GetMapping("/api/tax/rate/{jurisdiction}")
    public TaxRate lookupRate(@PathVariable String jurisdiction) {
        // ...
    }

    @ToolCapability(
        name = "submitTaxFiling",
        description = "Submit a completed tax filing to the IRS",
        destructive = true,
        openWorld = true
    )
    @PostMapping("/api/tax/file")
    public FilingResult submitFiling(@RequestBody FilingRequest request) {
        // ...
    }
}
'''
