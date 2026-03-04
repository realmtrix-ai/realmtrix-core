# ADR-001: MCP Server Capability Schema

**Status:** Proposed
**Date:** 2026-03-04

---

## Context

We need a control plane that registers MCP servers, extracts their capabilities into an abstract model, controls agent access via LDAP, and proxies execution. The first step is answering: **what exactly does an MCP server expose, and how do we model it?**

---

## What an MCP Server Actually Has

An MCP server, after initialization, exposes primitives across three categories:

### 1. Things it offers (agent-facing)

| Primitive | What it is | Key fields |
|-----------|-----------|------------|
| **Tools** | Executable operations | `name`, `description`, `inputSchema` (JSON Schema), `outputSchema` (JSON Schema), `annotations` |
| **Prompts** | Instruction templates for an LLM | `name`, `description`, `arguments[]` (name, description, required) |
| **Resources** | Concrete addressable data | `uri`, `name`, `description`, `mimeType`, `annotations` |
| **Resource Templates** | Parameterized URI patterns for data | `uriTemplate`, `name`, `description`, `mimeType` |

### 2. Operational features it supports

| Feature | What it means |
|---------|--------------|
| **Logging** | Server emits structured log messages |
| **Completions** | Server provides argument autocompletion hints |
| **Tasks** | Server supports async task tracking (list, cancel, status) |
| **listChanged** | Server can notify when tools/prompts/resources change at runtime |
| **subscribe** | Client can subscribe to resource change notifications |

### 3. Things it needs FROM the client

| Requirement | What it means |
|-------------|--------------|
| **Sampling** | Server can request LLM completions from the client |
| **Elicitation** | Server can request user input from the client (forms, OAuth URLs) |
| **Roots** | Server can access client filesystem roots |

### What this tells us

The control plane cares about all three categories differently:

- **Category 1** is the **capability surface** — what we expose to agents and gate with LDAP
- **Category 2** is **operational metadata** — what the control plane needs to know for execution (can I do async? will the tool list change?)
- **Category 3** is **client requirements** — what the control plane must provide *to* the MCP server when executing on behalf of an agent

---

## The Model: Capability Schema

A **Capability Schema** is the extracted, structured representation of a single MCP server's full surface. It captures what the server can do, what it needs, and how it behaves — everything the control plane needs to register, authorize, and execute.

### Naming

| Concept | Term |
|---------|------|
| One server's full extracted model | **Capability Schema** |
| A set of schemas assigned to an agent | **Capability Profile** |
| A single executable operation | **Tool** |
| A single instruction template | **Prompt** |
| An addressable data source | **Resource** |

### Why "Capability Schema" and not "Capability Bundle"?

"Schema" emphasizes that this is a **typed, structural definition** — not just a bag of tools. It declares shapes (input/output schemas), contracts (annotations), and requirements (sampling, elicitation). "Bundle" would imply packaging, which isn't what we're doing — we're *modeling*.

---

## Proposed Schema

```yaml
apiVersion: capabilityschema.io/v1
kind: CapabilitySchema

# ─── Identity ───────────────────────────────────────────
metadata:
  name: string                    # kebab-case, e.g. "invoice-processor"
  version: string                 # semver from MCP server info
  description: string
  serverInfo:                     # preserved from MCP initialize response
    name: string
    version: string
    protocolVersion: string       # e.g. "2025-11-25"
  tags: [string]

# ─── Category 1: Agent-facing capabilities ──────────────

tools:
  - name: string
    description: string
    inputSchema: JSONSchema       # preserved from MCP as-is
    outputSchema: JSONSchema      # preserved from MCP as-is (optional, newer servers)
    annotations:
      title: string               # human-readable title
      readOnlyHint: boolean       # true = no side effects
      destructiveHint: boolean    # true = may delete/modify data irreversibly
      idempotentHint: boolean     # true = safe to retry
      openWorldHint: boolean      # true = interacts with external entities
      audience: [string]          # ["user"] | ["assistant"] | ["user", "assistant"]

prompts:
  - name: string
    description: string
    arguments:
      - name: string
        description: string
        required: boolean

resources:
  - uri: string
    name: string
    description: string
    mimeType: string
    annotations:
      audience: [string]

resourceTemplates:
  - uriTemplate: string           # RFC 6570 URI template
    name: string
    description: string
    mimeType: string

# ─── Category 2: Operational metadata ───────────────────

features:
  logging: boolean
  completions: boolean
  tasks:
    supported: boolean
    listable: boolean
    cancellable: boolean
  listChanged:
    tools: boolean
    prompts: boolean
    resources: boolean
  resourceSubscription: boolean

# ─── Category 3: Client requirements ───────────────────

requirements:
  sampling: boolean               # server will request LLM completions
  samplingWithTools: boolean      # server will request LLM completions with tool defs
  elicitation: boolean            # server will request user input
  elicitationUrl: boolean         # server will request URL-based user flows (OAuth, etc.)
  roots: boolean                  # server needs filesystem root access
```

### Design Decisions

**1. Preserve MCP schemas verbatim.** `inputSchema` and `outputSchema` stay as raw JSON Schema. No entity extraction at this layer. The Capability Schema is a *faithful model* of the MCP server, not a reinterpretation. Entity extraction, if we want it, is a higher-level concern built on top.

**2. Separate features from requirements.** "Features" are what the server *can do* operationally. "Requirements" are what the server *needs from us*. This distinction matters for the control plane — a server that requires `sampling` means the control plane must provide an LLM when executing tools. A server that requires `elicitation` means the control plane needs a user interaction channel.

**3. Annotations are first-class.** MCP's tool annotations (`readOnlyHint`, `destructiveHint`, etc.) are critical for LDAP policy. A policy like "this group can only use readOnly tools" needs these surfaced cleanly, not buried in a nested object.

**4. ResourceTemplates are separate from Resources.** MCP treats these as distinct — a Resource is a concrete URI, a ResourceTemplate is a pattern. We preserve that distinction because the control plane may need to enumerate concrete resources vs. knowing what patterns are available.

---

## What a Capability Profile Looks Like

A **Capability Profile** assigns capabilities to an agent. It references Capability Schemas and applies filters:

```yaml
apiVersion: capabilityschema.io/v1
kind: CapabilityProfile

metadata:
  name: finance-agent
  description: Agent for processing invoices and vendor management

# Which schemas this profile includes
schemas:
  - ref: invoice-processor@1.0.0
    toolFilter:                    # optional: restrict which tools from this schema
      include: [extractInvoice, validateInvoice]
      # OR
      exclude: [deleteInvoice]
    annotationPolicy:
      allowDestructive: false      # override: block destructive tools even if schema has them
      allowOpenWorld: true

  - ref: vendor-lookup@2.1.0      # full access, no filters

# Global constraints across all schemas
constraints:
  maxConcurrentCalls: 10
  requireApproval:
    - when: annotations.destructiveHint == true
      approver: ldap://cn=finance-managers,ou=groups,dc=corp
```

---

## MCP → Capability Schema Extraction

The conversion from a live MCP server to a Capability Schema is mechanical:

```
┌─────────────────────┐
│  MCP Server          │
│                      │
│  initialize()        │──→ metadata.serverInfo + features{} + requirements{}
│                      │
│  tools/list          │──→ tools[]
│  prompts/list        │──→ prompts[]
│  resources/list      │──→ resources[]
│  resources/templates │──→ resourceTemplates[]
│                      │
│  (capabilities obj)  │──→ features.logging, features.tasks, etc.
│  (client needs)      │──→ requirements.sampling, requirements.elicitation, etc.
└─────────────────────┘
```

### Conversion steps

1. **Connect** to MCP server, complete `initialize` handshake
2. **Read server info** — `name`, `version`, `protocolVersion` from the init response
3. **Read capabilities** — parse the `ServerCapabilities` object into `features{}` and `requirements{}`
4. **List tools** — call `tools/list`, map each to `tools[]` preserving schemas and annotations
5. **List prompts** — call `prompts/list`, map each to `prompts[]`
6. **List resources** — call `resources/list`, split into `resources[]` and `resourceTemplates[]`
7. **Serialize** — output as YAML or JSON

### What requires inference (not just mapping)

| Field | Source | Notes |
|-------|--------|-------|
| `metadata.name` | Server name, kebab-cased | May need manual override |
| `metadata.tags` | Not in MCP | Must be manually assigned or inferred from tool descriptions |
| `requirements.sampling` | Client capabilities requested during init | Server requests this during capability negotiation |
| `requirements.elicitation` | Client capabilities requested during init | Same |
| `metadata.version` | `serverInfo.version` | Direct mapping |

---

## LDAP Permission Model

```
Capability Schema (what a server can do)
        │
        ▼
Capability Profile (what an agent is allowed to do)
        │
        ▼
LDAP Group (who gets which profile)
```

```
dc=corp
└── ou=capabilities
    ├── ou=schemas                           # registered capability schemas
    │   ├── cn=invoice-processor-v1.0.0
    │   └── cn=vendor-lookup-v2.1.0
    │
    ├── ou=profiles                          # capability profiles
    │   ├── cn=finance-agent                 # includes: invoice-processor, vendor-lookup
    │   └── cn=readonly-agent                # includes: vendor-lookup (readOnly filter)
    │
    └── ou=agents                            # agent → profile bindings
        ├── cn=agent-001                     # memberOf: finance-agent
        └── cn=agent-002                     # memberOf: readonly-agent
```

**Resolution flow:**
1. Agent authenticates → LDAP lookup → group membership → Capability Profile(s)
2. Profile resolves to Capability Schema(s) + filters
3. Each schema's tools filtered by `toolFilter` and `annotationPolicy`
4. Result: **effective tool set** — the exact tools this agent can call

---

## Control Plane Execution Model

Since the control plane proxies all MCP calls, it must handle all three categories:

```
Agent                Control Plane              MCP Server
  │                      │                          │
  │ call: extractInvoice │                          │
  │─────────────────────>│                          │
  │                      │ 1. Auth check (LDAP)     │
  │                      │ 2. Schema lookup          │
  │                      │ 3. Route to server        │
  │                      │─────────────────────────>│
  │                      │                          │
  │                      │     (server may request   │
  │                      │      sampling/elicitation) │
  │                      │<─────────────────────────│
  │                      │ 4. Handle requirements    │
  │                      │    - Sampling: use CP LLM │
  │                      │    - Elicitation: proxy   │
  │                      │      to agent/user        │
  │                      │─────────────────────────>│
  │                      │                          │
  │                      │     CallToolResult        │
  │                      │<─────────────────────────│
  │  result              │ 5. Audit log              │
  │<─────────────────────│                          │
```

The `requirements` section of the Capability Schema tells the control plane what it needs to be prepared for when executing tools from this server.

---

## Open Questions

1. **Schema versioning**: When an MCP server's tools change (via `listChanged` notification), do we auto-generate a new schema version? Or treat schemas as snapshots that must be manually re-extracted?

2. **Cross-schema tool overlap**: Two MCP servers might both expose a "send_email" tool. Should the Capability Profile handle routing (prefer server A over B), or is that a control plane routing concern separate from the schema model?

3. **Entity layer**: Should there be an optional higher-level layer that extracts typed entities from tool `inputSchema`/`outputSchema` for cross-tool type sharing? This would sit *on top of* the Capability Schema, not replace it.

4. **Prompt output typing**: MCP prompts don't declare output types. Should the Capability Schema extend this (adding an `outputSchema` to prompts), or stay faithful to MCP's definition?

5. **Resource authorization granularity**: Can LDAP policies filter at the resource level (allow access to `documents://invoices/*` but not `documents://payroll/*`), or only at the schema level?

---

## Action Items

1. [ ] Build Python `CapabilitySchema` Pydantic models matching this spec
2. [ ] Build MCP extractor — connect to a server, introspect, produce a `CapabilitySchema`
3. [ ] Test extraction against 2-3 real MCP servers (filesystem, GitHub, a custom one)
4. [ ] Define `CapabilityProfile` schema with filtering and constraint support
5. [ ] Prototype LDAP mapping — bind profiles to groups, resolve effective tool sets
6. [ ] Decide on open questions #1-5 above
