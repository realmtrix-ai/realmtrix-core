# ADR-001: Abstract Schema for Modeling AI Capabilities with MCP Conversion

**Status:** Proposed
**Date:** 2026-03-04
**Deciders:** Duncan, Architecture Team

---

## Context

We are building a **control plane** that:

1. Registers and manages MCP servers
2. Converts MCP primitives (tools, prompts, resources) into an **abstract capability model**
3. Controls agent access to capabilities via **LDAP-based permissions**
4. **Executes MCP calls** on behalf of agents through the control plane

We need three things decided:

- **A schema** for modeling AI capabilities at an abstraction layer above MCP
- **A name** for a bundled set of capabilities (the packaging unit)
- **Python utilities** to convert MCP server manifests into this abstract model

### Forces at Play

- MCP defines tools, prompts, and resources — but has no concept of typed domain entities or capability bundling
- The control plane must mediate *all* MCP execution, so the abstract model must carry enough metadata for routing, authorization, and auditing
- LDAP groups map naturally to capability sets — we need a clean permission surface
- The system must support multiple MCP servers providing overlapping capabilities (e.g., two servers that can both "send email")

---

## Decision

Adopt the **Semantic Artifact** model, where the fundamental packaging unit is called an **Artifact**.

An Artifact is a self-contained, versioned bundle of:

| Component     | Purpose                                           | MCP Equivalent          |
|---------------|---------------------------------------------------|-------------------------|
| **Entities**  | Typed domain schemas (the "nouns")                | *No direct equivalent*  |
| **Tools**     | Executable operations with typed I/O and bindings | `tools/*`               |
| **Prompts**   | Template-driven LLM instructions with typed I/O   | `prompts/*`             |
| **Resources** | Addressable data sources with URI patterns         | `resources/*`           |

### Why "Artifact"?

The term conveys a **produced, self-contained, versioned object** — like a build artifact in CI/CD. It's familiar to engineers, carries no overloaded AI/ML baggage, and naturally supports composition ("this agent has artifacts X, Y, Z assigned").

Alternative names considered in Options below.

---

## Proposed Schema (v1)

```yaml
apiVersion: interrealm.io/semantic-artifacts/v1
kind: Artifact
metadata:
  name: string            # kebab-case identifier
  version: string         # semver
  description: string
  authors: [string]
  tags: [string]

entities:                  # Typed domain schemas
  - name: string
    description: string
    schema: JSONSchema     # Standard JSON Schema object

prompts:                   # LLM instruction templates
  - name: string
    description: string
    input:
      - name: string
        type: string       # "string" | "boolean" | "number" | "resource"
        entity: string     # Reference to entities[].name (optional)
        required: boolean
        default: any
    output:
      entity: string       # Reference to entities[].name
    template: string       # Mustache/Handlebars template

tools:                     # Executable operations
  - name: string
    description: string
    input:
      - name: string
        type: string
        entity: string     # Reference to entities[].name (optional)
        required: boolean
    output:
      entity: string       # Reference to entities[].name
    binding:               # How this tool is actually executed
      type: string         # "mcp" | "http" | "grpc" | "local"
      target: string       # URI or MCP server address
      config: object       # Binding-specific configuration
    annotations:
      destructive: boolean
      idempotent: boolean
      readOnly: boolean

resources:                 # Addressable data sources
  - name: string
    description: string
    uriPattern: string     # URI template with {placeholders}
    entity: string         # Entity type of the resource content
    mimeTypes: [string]
```

### Key Design Decisions in the Schema

**1. Entities as first-class citizens.** MCP has no entity concept — tools just have `inputSchema` and `outputSchema` as inline JSON Schema. By extracting entities, we get reusable types that connect prompts, tools, and resources into a coherent domain model. This is the primary abstraction gain over raw MCP.

**2. Bindings decouple "what" from "how".** A tool's abstract definition (name, typed I/O, annotations) is separated from its execution binding. This means:
   - The same logical tool can be fulfilled by different MCP servers
   - The control plane can re-route bindings without changing the artifact
   - LDAP permissions target the abstract tool, not the backing server

**3. Prompts have typed I/O.** MCP prompts only have `arguments` (list of `{name, description, required}`). The artifact schema adds entity-typed inputs and outputs, turning prompts into composable functions rather than opaque text templates.

**4. Annotations carry authorization metadata.** The `destructive`, `idempotent`, and `readOnly` annotations map directly to permission tiers — LDAP groups can grant read-only access without write tools.

---

## Options Considered

### Option A: "Artifact" (Recommended)

| Dimension         | Assessment |
|-------------------|------------|
| Complexity        | Medium — requires entity extraction logic |
| Familiarity       | High — CI/CD, Maven, Docker all use "artifact" |
| LDAP mapping      | Clean — assign artifacts to groups |
| Composability     | High — artifacts can depend on other artifacts |
| MCP gap coverage  | Full — entities, typed prompts fill MCP gaps |

**Naming:** `Artifact` for the bundle. A *set* of artifacts assigned to an agent = **Artifact Profile** or **Capability Profile**.

**Pros:**
- Familiar term, no jargon
- Natural versioning story (artifacts have versions)
- Clean LDAP mapping: `cn=invoice-processor-v1,ou=artifacts,dc=corp`
- Entities solve the "shared schema" problem MCP doesn't address
- Binding abstraction enables control plane routing and failover

**Cons:**
- "Artifact" is overloaded in some contexts (build systems, archaeology)
- Entity extraction from MCP requires inference (MCP tools have inline schemas)
- More complex than a 1:1 MCP wrapper

### Option B: "Capability Bundle"

| Dimension         | Assessment |
|-------------------|------------|
| Complexity        | Medium |
| Familiarity       | Medium — "bundle" is used in OSGi, webpack |
| LDAP mapping      | Adequate — `ou=bundles` |
| Composability     | Medium — bundle-of-bundles is awkward |
| MCP gap coverage  | Full (same schema, different name) |

**Pros:**
- Descriptive — you know what it is from the name
- "Capability" aligns with MCP's capability negotiation concept

**Cons:**
- "Bundle" implies packaging/deployment more than domain modeling
- "CapabilityBundle" is verbose in code (`cb = CapabilityBundle(...)`)
- Nesting is awkward: "a bundle of bundles"

### Option C: "Toolkit"

| Dimension         | Assessment |
|-------------------|------------|
| Complexity        | Low |
| Familiarity       | High |
| LDAP mapping      | Clean — `ou=toolkits` |
| Composability     | Low — toolkits don't naturally compose |
| MCP gap coverage  | Partial — emphasizes tools, underrepresents prompts/resources |

**Pros:**
- Very intuitive
- Simple mental model

**Cons:**
- Implies tools only — doesn't convey prompts, entities, resources
- "Toolkit" in Python usually means a UI framework (tkinter, etc.)
- Doesn't convey the semantic/typed nature of the model

### Option D: Thin MCP Wrapper (No Abstraction)

| Dimension         | Assessment |
|-------------------|------------|
| Complexity        | Low |
| Familiarity       | High (it's just MCP) |
| LDAP mapping      | Per-server or per-tool only |
| Composability     | None — MCP servers are atomic |
| MCP gap coverage  | None — no added value |

**Pros:**
- Simplest to implement
- No translation layer to maintain

**Cons:**
- No entity reuse across tools
- Prompts remain untyped
- Permission model is coarse (per-server) or extremely fine (per-tool)
- No way to bundle related capabilities from different servers
- Lock-in to MCP's limitations

---

## Trade-off Analysis

The core trade-off is **abstraction cost vs. control plane power**:

**Artifact model (Option A)** adds a translation layer but gives us typed entities, composable prompts, binding-agnostic tools, and clean LDAP surfaces. The entity extraction from MCP is the main complexity cost — but it's a one-time conversion per MCP server, and the control plane already needs to introspect tool schemas for routing.

**Thin wrapper (Option D)** is fast to build but leaves us with MCP's limitations as our limitations. We'd eventually need to add entity typing and bundling anyway when the permission model gets complex.

**The naming decision** matters for developer ergonomics. "Artifact" wins because it's short, versioning-native, and doesn't overemphasize one component (tools) at the expense of others (prompts, entities, resources).

### Naming Summary

| Concept | Recommended Term | Alternatives |
|---------|-----------------|--------------|
| The bundle itself | **Artifact** | Bundle, Toolkit, Module |
| A set of artifacts assigned to an agent | **Capability Profile** | Artifact Set, Role |
| The typed domain schemas | **Entity** | Model, Schema, Type |
| The execution backend | **Binding** | Provider, Adapter, Backend |

---

## MCP-to-Artifact Conversion Strategy

The Python conversion utilities need to handle these mappings:

```
MCP Server
 ├── tools/list        →  Artifact.tools[]
 │   ├── name          →  tool.name
 │   ├── description   →  tool.description
 │   ├── inputSchema   →  tool.input[] + Entity extraction
 │   ├── outputSchema  →  tool.output entity + Entity extraction
 │   └── annotations   →  tool.annotations (destructive, readOnly, etc.)
 │
 ├── prompts/list      →  Artifact.prompts[]
 │   ├── name          →  prompt.name
 │   ├── description   →  prompt.description
 │   └── arguments[]   →  prompt.input[] (type inference needed)
 │
 ├── resources/list    →  Artifact.resources[]
 │   ├── uri           →  resource.uriPattern
 │   ├── name          →  resource.name
 │   ├── description   →  resource.description
 │   └── mimeType      →  resource.mimeTypes[]
 │
 └── (inferred)        →  Artifact.entities[]
     └── Extracted from tool inputSchema/outputSchema
         via JSON Schema deduplication
```

### Entity Extraction Algorithm

The key challenge: MCP tools have inline JSON Schema for inputs/outputs. We need to extract shared entities:

1. Collect all `inputSchema` and `outputSchema` from tools
2. Identify structurally similar schemas (same required fields, overlapping properties)
3. Deduplicate into named entities
4. Replace inline schemas with entity references
5. Handle `$ref` within schemas (MCP allows JSON Schema `$ref`)

### Proposed Python Module Structure

```
interrealm/
├── __init__.py
├── schema/
│   ├── __init__.py
│   ├── artifact.py          # Pydantic models for Artifact, Entity, Tool, etc.
│   ├── validators.py        # Schema validation and cross-reference checks
│   └── serialization.py     # YAML/JSON serialization
├── mcp/
│   ├── __init__.py
│   ├── client.py            # MCP client wrapper (connect, list tools/prompts/resources)
│   ├── converter.py         # MCP → Artifact conversion logic
│   ├── entity_extractor.py  # JSON Schema → Entity extraction
│   └── binding_factory.py   # Create bindings from MCP server metadata
├── ldap/
│   ├── __init__.py
│   ├── mapper.py            # Artifact → LDAP group mapping
│   └── policy.py            # Permission evaluation (artifact × LDAP group → allowed tools)
└── controlplane/
    ├── __init__.py
    ├── registry.py          # Artifact registry (CRUD, versioning)
    ├── executor.py          # Execute tool calls via bindings
    └── router.py            # Route abstract tool calls to MCP servers
```

---

## LDAP Integration Design

```
dc=corp
└── ou=interrealm
    ├── ou=artifacts                          # Artifact definitions
    │   ├── cn=invoice-processor-v1.0.0
    │   └── cn=vendor-lookup-v2.1.0
    ├── ou=profiles                           # Capability Profiles
    │   ├── cn=finance-agent                  # memberOf: invoice-processor, vendor-lookup
    │   └── cn=readonly-agent                 # filtered: readOnly tools only
    └── ou=policies                           # Fine-grained overrides
        └── cn=no-destructive-writes          # deny: annotations.destructive=true
```

**Permission resolution flow:**
1. Agent authenticates → LDAP lookup → get group memberships
2. Groups map to Capability Profiles
3. Profile resolves to set of Artifacts
4. Each Artifact's tools are filtered by annotation-based policies
5. Result: the agent's **effective capability set**

---

## Consequences

### What becomes easier
- Agents get a typed, discoverable capability surface instead of raw MCP tool lists
- LDAP admins can manage AI permissions using familiar group-based patterns
- Multiple MCP servers can back the same abstract artifact (failover, load balancing)
- Prompt engineering gets guardrails via entity-typed I/O contracts
- Auditing becomes possible at the artifact/tool level, not just the MCP server level

### What becomes harder
- Every new MCP server needs a conversion pass (automated but may need manual entity naming)
- Schema evolution requires artifact versioning discipline
- The control plane is now a critical path component (latency, availability concerns)
- Entity extraction heuristics may produce false deduplication — needs human review initially

### What we'll need to revisit
- Entity inheritance/composition (does `InvoiceLineItem` extend `LineItem`?)
- Cross-artifact entity references (can artifact A reference an entity from artifact B?)
- Artifact dependency declarations (artifact A requires artifact B's entities)
- Caching strategy for MCP → Artifact conversion results
- Whether `Capability Profile` should support conditional logic (e.g., "grant artifact X only during business hours")

---

## Action Items

1. [ ] **Validate schema** — Apply the artifact schema to 3 real MCP servers and verify the entity extraction produces sensible results
2. [ ] **Build `interrealm.schema`** — Pydantic models for Artifact, Entity, Tool, Prompt, Resource with YAML/JSON serialization
3. [ ] **Build `interrealm.mcp.converter`** — MCP introspection → Artifact conversion, starting with tools
4. [ ] **Build `interrealm.mcp.entity_extractor`** — JSON Schema deduplication and entity naming
5. [ ] **Prototype LDAP mapping** — Map 2-3 artifacts to LDAP groups and verify permission resolution
6. [ ] **Decide on cross-artifact references** — Whether entities can be shared across artifacts or must be self-contained
7. [ ] **Write ADR-002** — Control plane execution model (sync vs. async, task tracking, MCP session management)

---

## Appendix A: Full Example — Invoice Processor Artifact

```yaml
apiVersion: interrealm.io/semantic-artifacts/v1
kind: Artifact
metadata:
  name: invoice-processor
  version: 1.0.0
  description: Extract, validate, and submit invoices from documents
  authors:
    - Realmtrix
  tags:
    - finance
    - document-processing
    - extraction

entities:
  - name: Invoice
    description: A vendor invoice with line items
    schema:
      type: object
      properties:
        vendor:
          type: string
        invoiceNumber:
          type: string
        date:
          type: string
          format: date
        dueDate:
          type: string
          format: date
        amount:
          type: number
        currency:
          type: string
          enum: [USD, EUR, GBP, CAD]
          default: USD
        lineItems:
          type: array
          items:
            $ref: "#/entities/LineItem"
        notes:
          type: string
      required: [vendor, invoiceNumber, date, amount]

  - name: LineItem
    description: A single line item on an invoice
    schema:
      type: object
      properties:
        description:
          type: string
        quantity:
          type: integer
          minimum: 1
        unitPrice:
          type: number
          minimum: 0
        total:
          type: number
      required: [description, quantity, unitPrice]

  - name: ValidationResult
    description: Result of invoice validation
    schema:
      type: object
      properties:
        valid:
          type: boolean
        score:
          type: number
          minimum: 0
          maximum: 100
        errors:
          type: array
          items:
            $ref: "#/entities/ValidationError"
        warnings:
          type: array
          items:
            type: string
      required: [valid, score]

tools:
  - name: submitToErp
    description: Submit a validated invoice to the ERP system
    input:
      - name: invoice
        entity: Invoice
      - name: approver
        type: string
        required: false
    output:
      entity: SubmissionResult
    binding:
      type: http
      target: https://erp.internal.example.com/api/v2/invoices
      config:
        method: POST
        auth:
          type: oauth2
          scope: invoices:write
    annotations:
      destructive: true
      idempotent: false

  - name: lookupVendor
    description: Look up vendor details from the vendor database
    input:
      - name: vendorName
        type: string
    output:
      entity: VendorInfo
    binding:
      type: mcp
      target: mcp://vendor-service.internal
    annotations:
      readOnly: true

prompts:
  - name: extract-invoice
    description: Extract structured invoice data from a document
    input:
      - name: document
        type: resource
      - name: hints
        type: string
        required: false
    output:
      entity: Invoice
    template: |
      Analyze the provided invoice document and extract all relevant information.
      Return a structured Invoice object.

resources:
  - name: invoice-documents
    description: Uploaded invoice documents pending processing
    uriPattern: "documents://invoices/{invoiceId}"
    mimeTypes:
      - application/pdf
      - image/png
      - image/jpeg
```

## Appendix B: MCP Tool → Artifact Tool Conversion Example

**MCP Tool (raw from `tools/list`):**
```json
{
  "name": "submit_invoice",
  "description": "Submit invoice to ERP",
  "inputSchema": {
    "type": "object",
    "properties": {
      "vendor": {"type": "string"},
      "invoiceNumber": {"type": "string"},
      "date": {"type": "string", "format": "date"},
      "amount": {"type": "number"},
      "approver": {"type": "string"}
    },
    "required": ["vendor", "invoiceNumber", "date", "amount"]
  },
  "outputSchema": {
    "type": "object",
    "properties": {
      "success": {"type": "boolean"},
      "transactionId": {"type": "string"}
    }
  },
  "annotations": {
    "destructiveHint": true,
    "idempotentHint": false
  }
}
```

**Converted Artifact Tool:**
```yaml
# Entity extracted from inputSchema (minus non-domain fields like "approver")
entities:
  - name: Invoice
    schema:
      type: object
      properties:
        vendor: {type: string}
        invoiceNumber: {type: string}
        date: {type: string, format: date}
        amount: {type: number}
      required: [vendor, invoiceNumber, date, amount]

  - name: SubmissionResult
    schema:
      type: object
      properties:
        success: {type: boolean}
        transactionId: {type: string}

tools:
  - name: submitInvoice
    description: Submit invoice to ERP
    input:
      - name: invoice
        entity: Invoice
      - name: approver
        type: string
        required: false
    output:
      entity: SubmissionResult
    binding:
      type: mcp
      target: mcp://erp-server
      config:
        originalToolName: submit_invoice
    annotations:
      destructive: true
      idempotent: false
```
