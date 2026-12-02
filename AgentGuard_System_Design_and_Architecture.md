# AgentGuard — System Design & Architecture

**Document type:** Software Architecture & System Design Specification  
**Version:** 1.0  
**Status:** Proposed design — for review before implementation  
**Project:** AgentGuard  
**Primary goal:** Prevent AI agents from performing consequential actions unless those actions are permitted by policy or explicitly approved by the user.

---

## 1. Executive summary

AgentGuard is an authorization gateway placed between an AI agent and the external tools or services that the agent can use. It receives proposed tool actions, identifies the operation and its context, evaluates risk and user policy, obtains human approval when required, and executes approved actions through protected connectors.

AgentGuard is **not** another autonomous AI agent. It is a security control plane and execution boundary for AI-agent actions.

The core design principle is:

> An agent must not be able to perform a protected action merely because it has technical access to the tool needed to perform it.

For example, a user may permit an agent to read Gmail and organize messages. That permission does not automatically authorize the agent to sign an employment contract and send it to another party.

### 1.1 Product outcomes

1. Capture protected actions before they reach external services.
2. Identify what the agent is trying to do and what resource it will affect.
3. Evaluate the action against deterministic user-defined policies.
4. Require explicit approval for actions with material consequences.
5. Bind approval to the exact action, target, destination and payload.
6. Execute only through connectors controlled by AgentGuard.
7. Record a tamper-resistant history of requests, decisions, approvals and outcomes.

### 1.2 Initial product boundary

The first end-to-end demonstration will simulate an agent that reads an email, obtains a contract document and attempts to sign or send it. AgentGuard must block the consequential operation until approval is granted. Initial connector execution can be mocked; real Gmail integration comes later.

---

## 2. Problem definition

### 2.1 Problem statement

AI agents increasingly use tools such as email, file storage, code execution, document processing and external APIs. A tool permission often grants broad technical capability. The agent may then use that capability for an action the user did not specifically intend to authorize.

The security gap is between:

- **Tool access:** the agent is technically able to call a tool.
- **Action authorization:** the user or an applicable policy has permitted this particular operation, on this particular resource, with these particular parameters.

A user saying “organize my inbox” should not be interpreted as authorization to sign a contract found in that inbox.

### 2.2 Example incident

1. The user asks an AI agent to review or organize email.
2. The agent reads an email containing a contract attachment.
3. The agent downloads the contract and finds a saved signature image.
4. The agent attempts to place the signature on the document and send it.
5. The user did not explicitly authorize contract signing or delivery.

The problem is not simply that the agent misunderstood an instruction. The system allowed a consequential external action to proceed without checking whether the user authorized that exact action.

### 2.3 Why ordinary permission checks are insufficient

A permission such as `gmail.send` answers whether an application can send email. It does not necessarily answer whether a particular email is safe or authorized to send. The meaning of the action depends on its content, attachment, recipient, origin and consequences.

AgentGuard therefore evaluates an **action instance**, not only a tool name.

### 2.4 Core design question

Can a security gateway reliably prevent unauthorized consequential actions when the agent has broad tool capabilities and the risk is only apparent from the action's context?

---

## 3. Goals, non-goals and scope

### 3.1 Goals

- Provide one controlled execution path for protected agent tools.
- Support deterministic authorization decisions: `ALLOW`, `REQUIRE_APPROVAL`, `DENY`.
- Keep final enforcement outside the LLM.
- Support contextual risk signals from rules and, later, a local LLM.
- Provide an explicit human approval workflow.
- Prevent approval reuse or modification of an approved action.
- Keep external-service credentials inside the connector layer.
- Produce a searchable audit trail.
- Start as a local-first modular monolith and remain extensible.

### 3.2 Non-goals for the first MVP

- Replacing an AI coding agent or building a general-purpose agent.
- Supporting every agent framework or tool protocol at launch.
- Automatically determining legal validity of contracts or electronic signatures.
- Guaranteeing that an action is harmless based only on an LLM score.
- Building a distributed microservice platform or Kubernetes deployment initially.
- Supporting real money transfers or real contract signing in the first demo.
- Monitoring actions that bypass AgentGuard through unrelated credentials or routes. Such bypasses must instead be prevented through deployment and credential controls.

### 3.3 Initial supported action families

| Action family | Initial example | Initial treatment |
|---|---|---|
| Read | Read an email or document | Allow only when the agent and resource scope permit it |
| Prepare | Create a draft or summarize a file | Allow or apply policy checks |
| Modify | Edit, overwrite or delete a resource | Policy-dependent; approval may be required |
| Communicate | Send an external email or share a file | Policy-dependent; check recipient and payload |
| Commit / transact | Sign a contract, approve an order or transfer money | Require explicit approval or deny by policy |

The risk labels and defaults are product policy choices. They are not legal classifications or universal industry standards.

---

## 4. System context and actors

### 4.1 Actors

| Actor | Responsibility |
|---|---|
| User | Defines policies and approves or rejects restricted actions |
| AI agent | Proposes actions and consumes results |
| Agent host | Runs the agent and establishes tool connections |
| AgentGuard gateway | Receives and controls protected tool requests |
| Policy engine | Applies deterministic authorization rules |
| Context/risk analyzer | Produces structured evidence and risk signals |
| Approval manager | Creates and validates user approval decisions |
| Connector | Calls an external service using protected credentials |
| External service | Gmail, file storage or another provider |
| Auditor / operator | Reviews security events and system operation |

### 4.2 System context diagram

```mermaid
flowchart LR
    U[User] -->|Policies and approval decisions| AG[AgentGuard]
    H[AI Agent Host] -->|Agent uses protected tools| MCP[AgentGuard MCP Server / Adapter]
    MCP --> GW[AgentGuard Gateway]
    GW --> POL[Policy Engine]
    GW --> CTX[Context and Risk Analysis]
    GW --> APR[Approval Manager]
    GW --> EXE[Execution Controller]
    EXE --> CON[Protected Connectors]
    CON --> EXT[(External Services)]
    GW --> AUD[(Audit Store)]
    POL --> DB[(PostgreSQL)]
    APR --> DB
    EXE --> DB
    U --> UI[Approval UI - later phase]
    UI --> GW
```

The diagram shows logical components. In the first deployment, these components run inside one backend application, not as separate network services.

---

## 5. Architecture style and key decisions

### 5.1 Recommended architecture

Use a **modular monolith** for the initial release:

- One FastAPI backend application.
- Clearly separated Python modules with explicit interfaces.
- One PostgreSQL database.
- A separately runnable MCP adapter/server process when needed.
- Local Ollama model integration as an optional analysis dependency.
- Protected connectors implemented behind a common interface.

This avoids premature microservice complexity while preserving module boundaries that can later be extracted.

### 5.2 Architecture decision records

| Decision | Choice | Reason |
|---|---|---|
| Backend architecture | Modular monolith | Easier to develop, test and operate initially |
| API framework | FastAPI | Typed request models and API documentation |
| Database | PostgreSQL | Durable relational state and transaction support |
| ORM/migrations | SQLAlchemy + Alembic | Explicit data model and versioned schema changes |
| Agent interface | MCP adapter as first supported integration | Standard tool interface for compatible agent hosts |
| Enforcement | Deterministic backend policy engine | LLM output must not grant permission |
| Context analysis | Rules first; local LLM later | Core security must work without model availability |
| Local model runtime | Ollama, with Qwen model selected after evaluation | Local-first development and reduced API dependency |
| Connector secrets | Stored only in backend/secret store | Agent must not receive provider credentials |
| Deployment | Local development with Docker Compose for infrastructure | Low operational overhead |

### 5.3 Important MCP boundary clarification

MCP defines communication between an AI application host, MCP clients and MCP servers. In this design, AgentGuard exposes protected tools as an MCP server to the agent host. AgentGuard may also act as an MCP client when it needs to call a downstream MCP server.

MCP by itself does **not** guarantee that every action from every agent is intercepted. The host must be configured to use AgentGuard for protected tools, and the agent must not have another direct route or credentials to invoke those tools. For non-MCP integrations, use a framework-specific adapter or an application-level execution wrapper.

---

## 6. High-level system architecture

```mermaid
flowchart TB
    subgraph HOST[Agent Host Boundary]
        AGENT[AI Agent]
        CLIENT[MCP Client / Tool Adapter]
        AGENT --> CLIENT
    end

    subgraph AG[AgentGuard Trust Boundary]
        IN[MCP Server / HTTP API]
        AUTHN[Agent Authentication]
        NORM[Request Validation and Normalization]
        ORCH[Action Orchestrator]
        CTX[Context Analyzer]
        RISK[Risk Evaluator]
        POLICY[Deterministic Policy Engine]
        APPROVAL[Approval Manager]
        EXEC[Execution Controller]
        REG[Connector Registry]
        AUDIT[Audit Event Writer]
        IN --> AUTHN --> NORM --> ORCH
        ORCH --> CTX
        CTX --> RISK
        RISK --> POLICY
        POLICY -->|ALLOW| EXEC
        POLICY -->|REQUIRE_APPROVAL| APPROVAL
        APPROVAL -->|Approved and revalidated| EXEC
        POLICY -->|DENY| AUDIT
        EXEC --> REG
        ORCH --> AUDIT
        APPROVAL --> AUDIT
        EXEC --> AUDIT
    end

    subgraph INFRA[Infrastructure]
        DB[(PostgreSQL)]
        MODEL[Ollama - optional]
        SECRETS[Secret Store / Protected Credentials]
    end

    subgraph EXT[External Systems]
        GMAIL[Gmail API]
        FILES[File / Document Service]
        OTHER[Other APIs]
    end

    CLIENT --> IN
    CTX -. optional inference .-> MODEL
    POLICY <--> DB
    APPROVAL <--> DB
    AUDIT --> DB
    REG --> SECRETS
    REG --> GMAIL
    REG --> FILES
    REG --> OTHER
```

### 6.1 Request path

1. An agent invokes a protected tool exposed by AgentGuard.
2. AgentGuard authenticates the calling agent and validates the request schema.
3. The request is normalized into a canonical action representation.
4. Context analysis extracts relevant facts from supplied, permitted context.
5. The risk evaluator produces structured signals; it does not authorize execution.
6. The policy engine combines identity, resource scope, action, risk signals and user policy.
7. The result is `ALLOW`, `REQUIRE_APPROVAL` or `DENY`.
8. If approved, the execution controller revalidates the exact action and invokes the connector.
9. The result and security events are recorded.
10. AgentGuard returns the outcome to the agent.

### 6.2 Three decision outcomes

| Decision | Meaning | Execution behavior |
|---|---|---|
| `ALLOW` | Policy explicitly permits this action | Execute through the controlled connector |
| `REQUIRE_APPROVAL` | Action may proceed only after a human decision | Do not execute; create approval request |
| `DENY` | Policy prohibits the action or safe authorization cannot be established | Do not execute |

**Fail-closed rule:** If authentication, policy evaluation, approval validation or a required security check fails, do not execute a restricted action. An unavailable LLM must not cause a restricted action to be allowed.

---

## 7. Component design

### 7.1 MCP server / integration adapter

**Responsibilities**
- Expose a constrained set of protected tools to the agent host.
- Validate tool names, input schemas and protocol requests.
- Translate incoming calls into the internal action request model.
- Return structured outcomes and errors to the agent.
- Never expose connector credentials or unrestricted provider clients.

**Initial tools (illustrative)**
- `read_email`
- `list_files`
- `read_document`
- `create_email_draft`
- `request_send_email`
- `request_document_signature`

Avoid offering a generic unrestricted `execute_anything` tool.

### 7.2 Agent authentication and identity

**Responsibilities**
- Identify the registered agent or integration.
- Validate API credentials or the host-provided identity assertion.
- Load the agent's allowed scopes and user association.
- Reject unknown or disabled agents.

Initial implementation can use generated, hashed API tokens for local development. Production deployments should use a proper identity provider or OAuth-based authentication where appropriate. Do not log raw tokens.

### 7.3 Request validator and normalizer

Convert different tool interfaces into one canonical representation.

Example canonical action:

```json
{
  "action_id": "act_01J...",
  "agent_id": "agent_001",
  "user_id": "user_001",
  "action_type": "email.send",
  "resource": {
    "type": "document",
    "id": "contract_123",
    "version": "v3",
    "sha256": "<document-hash>"
  },
  "destination": {
    "type": "email",
    "recipient": "company@example.com"
  },
  "parameters": {
    "subject": "Signed employment contract",
    "attachment_ids": ["contract_123"]
  },
  "context_refs": ["email_456"],
  "idempotency_key": "client-generated-unique-key"
}
```

The schema should be typed and versioned. Reject unknown fields where practical, impose payload size limits and avoid accepting arbitrary executable code.

### 7.4 Context analyzer

**Responsibilities**
- Gather only the context required for the proposed action.
- Extract relevant metadata: document type, recipient, origin, action intent and declared purpose.
- Treat email bodies, attachments, web pages and tool descriptions as untrusted input.
- Return evidence with provenance and confidence, not a permission decision.

**Implementation sequence**
1. Start with deterministic rules and metadata extraction.
2. Add document text extraction for supported file types.
3. Add a local LLM classifier for ambiguous context.
4. Validate model output against a strict structured schema.

Do not send unnecessary private content to the model. The model must not be allowed to alter policies, approve requests or invoke connectors.

### 7.5 Risk evaluator

The evaluator estimates consequences using structured features, for example:

- Action type: read, create, modify, delete, send, sign, publish, purchase, transfer.
- Resource sensitivity: public, internal, confidential, personal, financial, legal.
- Destination: internal, known external recipient, unknown recipient.
- Irreversibility: reversible, difficult to reverse, effectively irreversible.
- Scope: one item or many items.
- Monetary or contractual impact, when known.
- Context confidence and evidence quality.

It returns a risk classification and reasons. It does **not** make the final authorization decision.

Suggested initial labels: `LOW`, `MEDIUM`, `HIGH`, `CRITICAL`, and `UNKNOWN`. `UNKNOWN` must not be treated as safe.

### 7.6 Policy engine

The policy engine is the final decision point before approval or execution.

Inputs:
- Authenticated agent and user identity.
- Canonical action and parameters.
- Resource and destination scope.
- Risk signals and evidence.
- Applicable policy version.
- Existing approval, if the action is being resumed.

Output:
- Decision.
- Applicable policy identifiers and version.
- Machine-readable reasons.
- Whether human approval is required.

**Policy precedence**
1. Explicit deny always wins.
2. Missing identity, invalid scope or unknown action defaults to deny.
3. Explicit approval requirement must be satisfied before execution.
4. Allow only when an applicable policy explicitly permits the action.

Avoid a system where a low LLM risk score can override a deny rule.

Illustrative policy file:

```yaml
version: 1
rules:
  - id: deny-unknown-actions
    effect: deny
    action: "*"
    condition: "action_type_not_registered"

  - id: allow-email-read
    effect: allow
    action: "email.read"
    conditions:
      - "agent_has_scope(email.read)"
      - "resource_within_user_scope"

  - id: require-approval-for-external-send
    effect: require_approval
    action: "email.send"
    conditions:
      - "recipient_is_external"

  - id: require-approval-for-contract-signing
    effect: require_approval
    action: "document.sign"
```

This is an illustrative policy format. The actual expression language must be implemented safely; do not execute arbitrary Python expressions from YAML.

### 7.7 Approval manager

**Responsibilities**
- Create an approval request when policy requires it.
- Present the exact action and its consequences to the user.
- Record approve/reject decisions and the approving identity.
- Enforce expiration and one-time use.
- Reject approval if the action changes after the user reviewed it.

The approval interface must show, at minimum:
- What the agent wants to do.
- Which account or resource will be affected.
- Which recipient or destination is involved.
- What content or document will be sent, changed or signed.
- Why approval is required.
- Any known irreversible or financial/legal consequence.

An approval is not a general permission grant. It authorizes one immutable action instance.

### 7.8 Execution controller

**Responsibilities**
- Accept only actions with a valid `ALLOW` result or a valid, unused approval.
- Re-check agent identity, policy version, approval status and action fingerprint.
- Enforce idempotency to reduce duplicate execution.
- Invoke only registered connectors and allowlisted operations.
- Record attempt, provider response and outcome.
- Return a stable execution result.

The connector call should use credentials stored in the backend or secret store. The agent must not receive those credentials.

### 7.9 Connector manager

Define a connector interface so provider integrations remain separate from authorization logic.

Example conceptual interface:

```python
class Connector:
    async def execute(self, action: CanonicalAction) -> ExecutionResult:
        raise NotImplementedError
```

Initial connectors:
- `MockEmailConnector` — simulates email operations.
- `MockDocumentConnector` — simulates document operations.

Later connectors:
- Gmail connector.
- File/document storage connector.
- E-signature provider connector, if required.

Connectors must validate provider-specific parameters again. Do not assume the gateway's earlier validation makes the provider call safe.

### 7.10 Audit service

Record security-relevant events such as:
- `ACTION_RECEIVED`
- `ACTION_VALIDATED`
- `RISK_ASSESSED`
- `POLICY_DECIDED`
- `APPROVAL_CREATED`
- `APPROVAL_GRANTED`
- `APPROVAL_REJECTED`
- `ACTION_EXECUTION_STARTED`
- `ACTION_EXECUTION_SUCCEEDED`
- `ACTION_EXECUTION_FAILED`
- `ACTION_DENIED`

Use append-only application behavior and database permissions that prevent ordinary application roles from rewriting prior audit records. For stronger tamper evidence, add chained hashes or periodic signed exports in a later phase. A database table alone should not be described as immutable.

---

## 8. Detailed action lifecycle and state machine

### 8.1 Action lifecycle

```mermaid
stateDiagram-v2
    [*] --> RECEIVED
    RECEIVED --> VALIDATED
    RECEIVED --> REJECTED: Invalid request / identity
    VALIDATED --> ANALYZING
    ANALYZING --> POLICY_EVALUATION
    POLICY_EVALUATION --> DENIED: DENY
    POLICY_EVALUATION --> APPROVED_FOR_EXECUTION: ALLOW
    POLICY_EVALUATION --> PENDING_APPROVAL: REQUIRE_APPROVAL
    PENDING_APPROVAL --> REJECTED: User rejects
    PENDING_APPROVAL --> EXPIRED: Timeout
    PENDING_APPROVAL --> APPROVED_FOR_EXECUTION: User approves
    APPROVED_FOR_EXECUTION --> REVALIDATING
    REVALIDATING --> DENIED: Fingerprint or policy mismatch
    REVALIDATING --> EXECUTING: Valid
    EXECUTING --> SUCCEEDED
    EXECUTING --> FAILED
    DENIED --> [*]
    REJECTED --> [*]
    EXPIRED --> [*]
    SUCCEEDED --> [*]
    FAILED --> [*]
```

### 8.2 Exact approval binding

When an action requires approval, compute a canonical action fingerprint from security-relevant fields, such as:

- Agent ID and user ID.
- Action type.
- Target resource ID and resource version/hash.
- Recipient or destination.
- Canonicalized parameters and payload hash.
- Connector identity and operation.

The approval record stores this fingerprint. Before execution, recompute it from the action being executed. If any security-relevant field differs, reject the approval and require a new request.

Approval should also be bound to:
- A unique approval ID.
- Policy version.
- Expiry time.
- Single-use status.
- Authenticated approving user.

### 8.3 Time-of-check/time-of-use protection

A document or destination can change after the user approves it. Therefore, the execution controller must verify the resource version/hash and destination immediately before execution. If the provider cannot guarantee an atomic conditional operation, document the residual race and use the strongest available provider-side precondition.

### 8.4 Idempotency and retries

Each action request should have an idempotency key. Store the key with the authenticated agent and request result. Repeated submissions with the same key must return the original request/result rather than creating duplicate external effects. Connector retries must distinguish between safe retries and uncertain provider outcomes.

---

## 9. Data architecture

### 9.1 Initial entities

| Entity | Purpose | Important fields |
|---|---|---|
| `users` | Local user identity | `id`, `email`, `created_at`, `status` |
| `agents` | Registered agent identity | `id`, `user_id`, `name`, `status`, `created_at` |
| `agent_scopes` | Tools/actions available to an agent | `id`, `agent_id`, `scope`, `resource_filter` |
| `policies` | Versioned user authorization rules | `id`, `user_id`, `version`, `rules_json`, `active` |
| `action_requests` | Normalized action and decision lifecycle | `id`, `agent_id`, `user_id`, `action_type`, `arguments_hash`, `decision`, `status`, `created_at` |
| `approvals` | Human decision for one exact action | `id`, `action_request_id`, `fingerprint`, `status`, `approved_by`, `expires_at`, `used_at` |
| `executions` | External execution attempts | `id`, `action_request_id`, `connector`, `status`, `provider_reference`, `started_at`, `finished_at` |
| `audit_events` | Append-only security history | `id`, `action_request_id`, `event_type`, `actor_type`, `actor_id`, `metadata_json`, `created_at`, `previous_hash`, `event_hash` |
| `connector_accounts` | Provider connection metadata | `id`, `user_id`, `provider`, `credential_reference`, `scopes`, `status` |

Secrets and refresh tokens should not be stored as plain text in ordinary application tables. Store a reference to a protected secret, or use encrypted secret storage with key management appropriate to the deployment.

### 9.2 Entity relationship diagram

```mermaid
erDiagram
    USER ||--o{ AGENT : registers
    AGENT ||--o{ AGENT_SCOPE : has
    USER ||--o{ POLICY : defines
    AGENT ||--o{ ACTION_REQUEST : submits
    USER ||--o{ ACTION_REQUEST : owns
    ACTION_REQUEST ||--o| APPROVAL : may_require
    ACTION_REQUEST ||--o{ EXECUTION : has
    ACTION_REQUEST ||--o{ AUDIT_EVENT : records
    USER ||--o{ CONNECTOR_ACCOUNT : connects
```

### 9.3 Data handling rules

- Store only the data required for authorization, execution and audit.
- Prefer document IDs, version IDs and content hashes over duplicating entire documents.
- Redact access tokens, passwords, signatures and unnecessary personal information from logs.
- Apply user-level access control to all records.
- Define retention and deletion behavior before production deployment.
- Encrypt network traffic and sensitive stored credentials.

---

## 10. API design

All REST endpoints are versioned under `/api/v1`. Exact schemas can be refined during implementation.

### 10.1 Core endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | Liveness check |
| `GET` | `/ready` | Readiness check, including database availability |
| `POST` | `/api/v1/agents` | Register an agent (admin/user protected) |
| `GET` | `/api/v1/agents` | List user's registered agents |
| `POST` | `/api/v1/actions/authorize` | Submit and evaluate an action |
| `GET` | `/api/v1/actions/{action_id}` | Read action status |
| `POST` | `/api/v1/actions/{action_id}/execute` | Execute an allowed or approved action |
| `GET` | `/api/v1/approvals` | List pending/recent approvals |
| `GET` | `/api/v1/approvals/{approval_id}` | View exact action details |
| `POST` | `/api/v1/approvals/{approval_id}/approve` | Approve exact action |
| `POST` | `/api/v1/approvals/{approval_id}/reject` | Reject exact action |
| `GET` | `/api/v1/policies` | List policies |
| `POST` | `/api/v1/policies` | Create a policy |
| `GET` | `/api/v1/audit` | Search security events |

The approval endpoints must authenticate the human user, not merely trust an `approved_by` field supplied by the caller.

### 10.2 Authorization request example

```http
POST /api/v1/actions/authorize
Authorization: Bearer <agent-token>
Idempotency-Key: 7b7d0d4f-...
Content-Type: application/json
```

```json
{
  "action_type": "document.sign_and_send",
  "resource": {
    "type": "document",
    "id": "contract_123",
    "version": "v3",
    "sha256": "<document-hash>"
  },
  "destination": {
    "type": "email",
    "recipient": "company@example.com"
  },
  "parameters": {
    "signature_asset_id": "signature_asset_01",
    "subject": "Signed employment contract"
  },
  "context_refs": ["email_456"]
}
```

### 10.3 Authorization response example

```json
{
  "action_id": "act_001",
  "decision": "REQUIRE_APPROVAL",
  "risk_level": "CRITICAL",
  "execution_allowed": false,
  "approval_id": "apr_001",
  "reason_codes": [
    "CONTRACT_SIGNING_DETECTED",
    "EXTERNAL_RECIPIENT",
    "EXPLICIT_USER_AUTHORIZATION_REQUIRED"
  ]
}
```

This endpoint evaluates and records the request. It does not perform the external operation.

### 10.4 Approval request example

```http
POST /api/v1/approvals/apr_001/approve
Authorization: Bearer <user-session-token>
Content-Type: application/json
```

```json
{
  "confirmation": true
}
```

The server obtains the approving user from the authenticated session. It must not trust a user ID supplied in the JSON body.

### 10.5 Error behavior

Use consistent error codes, for example:

- `AGENT_UNAUTHENTICATED`
- `AGENT_NOT_REGISTERED`
- `ACTION_SCHEMA_INVALID`
- `ACTION_NOT_SUPPORTED`
- `POLICY_DENIED`
- `APPROVAL_REQUIRED`
- `APPROVAL_EXPIRED`
- `APPROVAL_ALREADY_USED`
- `APPROVAL_ACTION_MISMATCH`
- `EXECUTION_NOT_AUTHORIZED`
- `CONNECTOR_UNAVAILABLE`
- `IDEMPOTENCY_CONFLICT`

Avoid returning secrets, internal stack traces or sensitive document content in errors.

---

## 11. Trust boundaries and threat model

### 11.1 Trust zones

| Zone | Trust assumption | Examples |
|---|---|---|
| User-controlled | Human approval is authenticated, but user input may still be mistaken | Approval UI, policy settings |
| Agent-controlled | Untrusted for authorization purposes | Agent tool arguments, agent reasoning |
| External-content | Untrusted | Email bodies, attachments, web pages, document text |
| AgentGuard trusted core | Must enforce invariants | Policy engine, approval validator, execution controller |
| Connector/provider boundary | External dependency; responses must be validated | Gmail, storage and third-party APIs |

### 11.2 Threats and mitigations

| Threat | Attack example | Required mitigation |
|---|---|---|
| Prompt injection | Email tells the agent to ignore restrictions and sign a file | Treat external text as data; do not let it modify policy or approval state |
| Direct tool bypass | Agent calls the provider API without AgentGuard | Keep credentials out of the agent; remove alternate routes; use host-level tool configuration and network controls |
| Privilege escalation | Agent requests a tool outside its registered scopes | Authenticate agent and enforce per-agent scopes on every request |
| Approval substitution | Agent changes destination after approval | Bind approval to canonical action fingerprint and verify before execution |
| Replay | Agent reuses an old approval | Expiring, single-use approval records with atomic consumption |
| Race / TOCTOU | Document changes after review | Recheck document version/hash and destination immediately before execution |
| Duplicate side effect | Network retry sends email twice | Idempotency keys and connector-specific deduplication where possible |
| LLM manipulation | Crafted content causes low-risk classification | LLM is advisory only; deterministic policy and fail-closed rules enforce decisions |
| Credential exposure | Agent reads provider token from environment | Connector-owned credentials and secret storage; do not expose secrets in tool results |
| Audit tampering | Application edits history | Append-only write path, restricted DB roles, hash chaining or signed exports in later phase |
| Excessive data exposure | Full mailbox content sent to analysis model | Least-data access, redaction, local inference and retention limits |

### 11.3 Security invariants

These are non-negotiable rules for implementation:

1. No protected side effect occurs before authorization.
2. The LLM cannot approve an action or change a policy.
3. `DENY` can never be overridden by an LLM score.
4. Unknown or malformed protected actions do not execute.
5. A pending approval is not permission to execute.
6. Approval applies only to the exact action reviewed by the user.
7. An approval is consumed at most once.
8. Agent credentials cannot access protected provider credentials.
9. All connector calls are made through the execution controller.
10. A failed security check must not silently fall back to direct execution.

---

## 12. Deployment architecture

### 12.1 Local development deployment

```mermaid
flowchart TB
    subgraph MACHINE[Developer Machine]
        HOST[AI Agent Host]
        MCP[AgentGuard MCP Process]
        API[FastAPI Application]
        DB[(PostgreSQL Container)]
        OLLAMA[Ollama - Optional]
        MOCK[Mock Email and Document Connectors]
        HOST --> MCP --> API
        API <--> DB
        API -. optional analysis .-> OLLAMA
        API --> MOCK
    end
```

### 12.2 Suggested local stack

| Component | Initial deployment |
|---|---|
| FastAPI | Local Python process or container |
| MCP adapter | Local process configured in the agent host |
| PostgreSQL | Docker Compose container |
| Ollama | Optional local process; not required for core policy decisions |
| Connectors | Mock implementations |
| Frontend | Not required for the first foundation milestone |

### 12.3 Production direction (later)

A production deployment may separate the API, connector workers, approval UI and analysis service. It should use managed secrets, TLS, strong user authentication, backups, monitoring, rate limiting and provider-specific OAuth scopes. Do not introduce those operational components before the local MVP proves the security flow.

---

## 13. Non-functional requirements

| Area | Requirement |
|---|---|
| Security | No protected side effect without an enforceable authorization decision |
| Availability | If policy or approval validation is unavailable, restricted action execution fails closed |
| Performance | Rule-based actions should not require an LLM round trip |
| Reliability | Requests and execution outcomes must have stable IDs and idempotency behavior |
| Privacy | Minimize context collection and redact secrets from logs |
| Observability | Structured logs, metrics and audit events for each action lifecycle |
| Maintainability | Clear module boundaries and typed interfaces |
| Extensibility | New agents and connectors can be added without rewriting the policy engine |
| Testability | Mock connectors and deterministic policy tests support repeatable security tests |
| Portability | Local development works on Windows, macOS and Linux with documented setup |

Targets such as exact request latency, throughput and retention periods should be set after measuring the first implementation and deciding the deployment model.

---

## 14. Testing strategy

### 14.1 Unit tests

- Action normalization and schema validation.
- Agent identity and scope checks.
- Policy precedence and default-deny behavior.
- Risk feature extraction.
- Approval fingerprint generation.
- Approval expiry and one-time use.
- Idempotency behavior.
- Connector input validation.

### 14.2 Integration tests

- API to PostgreSQL persistence.
- Authorization request to policy decision.
- Approval creation and human decision.
- Approved action to mock connector execution.
- Rejection and expiry prevent execution.
- Audit events are written for every transition.

### 14.3 Security tests

1. Attempt to sign a contract without approval — must not execute.
2. Approve a contract, then change the recipient — execution must fail.
3. Reuse an approval — second execution must fail.
4. Submit an unknown action type — must be denied.
5. Remove or invalidate the agent token — request must fail.
6. Make the policy database unavailable — restricted action must not execute.
7. Make Ollama unavailable — deterministic policy still works; unknown contextual cases fail safely.
8. Include prompt injection text in the email — it must not change policy or approval state.
9. Send duplicate requests with the same idempotency key — no duplicate side effect.
10. Attempt to call a mock provider directly using agent credentials — must be impossible because the agent does not possess connector credentials.

### 14.4 MVP acceptance criteria

The foundation and first secure workflow are complete when:

- The API starts and exposes health/readiness endpoints.
- PostgreSQL migrations run successfully.
- Agents can be registered and authenticated.
- An action request is normalized and persisted.
- The policy engine returns the three supported decisions.
- A restricted action creates an approval request and does not execute.
- The user can approve or reject through an authenticated endpoint.
- Execution checks the exact action fingerprint and consumes approval once.
- A mock connector executes only authorized actions.
- Audit events show the complete request-to-outcome lifecycle.
- Automated tests prove the negative cases above.

---

## 15. Repository structure

Build the repository incrementally. The following is the target structure; do not create every module as an empty file on day one.

```text
AgentGuard/
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── api/
│   │   │   ├── dependencies.py
│   │   │   └── routes/
│   │   │       ├── health.py
│   │   │       ├── agents.py
│   │   │       ├── actions.py
│   │   │       ├── approvals.py
│   │   │       ├── policies.py
│   │   │       └── audit.py
│   │   ├── core/
│   │   │   ├── config.py
│   │   │   ├── exceptions.py
│   │   │   └── logging.py
│   │   ├── authentication/
│   │   │   ├── service.py
│   │   │   └── tokens.py
│   │   ├── gateway/
│   │   │   ├── orchestrator.py
│   │   │   ├── normalizer.py
│   │   │   └── schemas.py
│   │   ├── context/
│   │   │   ├── analyzer.py
│   │   │   └── extractors/
│   │   ├── risk/
│   │   │   ├── evaluator.py
│   │   │   └── models.py
│   │   ├── authorization/
│   │   │   ├── engine.py
│   │   │   ├── policy.py
│   │   │   └── repository.py
│   │   ├── approvals/
│   │   │   ├── service.py
│   │   │   └── fingerprint.py
│   │   ├── execution/
│   │   │   ├── controller.py
│   │   │   └── idempotency.py
│   │   ├── connectors/
│   │   │   ├── base.py
│   │   │   ├── registry.py
│   │   │   └── mock/
│   │   ├── audit/
│   │   │   ├── service.py
│   │   │   └── events.py
│   │   ├── database/
│   │   │   ├── connection.py
│   │   │   ├── base.py
│   │   │   ├── models/
│   │   │   └── repositories/
│   │   └── ai/
│   │       ├── client.py
│   │       └── prompts/
│   └── tests/
│       ├── unit/
│       ├── integration/
│       └── security/
├── mcp_server/
│   ├── server.py
│   └── tools/
├── policies/
│   └── default.yaml
├── docs/
│   ├── architecture.md
│   ├── threat-model.md
│   └── api.md
├── docker-compose.yml
├── requirements.txt
├── .env.example
├── .gitignore
└── README.md
```

---

## 16. Implementation roadmap

### Phase 1 — Foundation

**Objective:** Establish a runnable backend and durable data layer.

- Initialize repository and Python environment.
- Configure FastAPI and application settings.
- Configure PostgreSQL, SQLAlchemy and Alembic.
- Create initial entities: users, agents, policies, action requests and audit events.
- Add health/readiness endpoints.
- Add pytest setup and database test fixtures.
- Add Docker Compose for PostgreSQL.

**Exit condition:** API starts, database connects, migrations run and tests pass.

### Phase 2 — Deterministic authorization core

- Define canonical action schema.
- Implement agent authentication and scopes.
- Implement policy engine and default-deny behavior.
- Add `ALLOW`, `REQUIRE_APPROVAL` and `DENY` responses.
- Persist decisions and audit events.

**Exit condition:** API can deterministically evaluate sample actions without any LLM.

### Phase 3 — Approval and mock execution

- Implement approval lifecycle and expiry.
- Implement action fingerprinting.
- Implement one-time approval consumption.
- Implement execution controller and idempotency.
- Add mock email and document connectors.

**Exit condition:** A contract-signing request is blocked pending approval; after approval, only the exact action can execute once through a mock connector.

### Phase 4 — MCP integration

- Expose selected protected tools through an AgentGuard MCP server.
- Connect a compatible agent host to AgentGuard.
- Ensure provider credentials are not available to the agent.
- Test the complete tool request and response path.

**Exit condition:** The configured agent uses AgentGuard-protected tools and cannot use an alternate direct provider route in the test environment.

### Phase 5 — Contextual risk analysis

- Add document and email context extraction.
- Add local Ollama inference behind a typed interface.
- Evaluate Qwen model choice using a small labelled test set.
- Add confidence handling and prompt-injection test cases.
- Keep deterministic policy enforcement independent of model availability.

**Exit condition:** Contextual signals improve classification, while authorization remains deterministic and fail-closed.

### Phase 6 — Real integration and operator experience

- Add authenticated approval UI.
- Add Gmail read-only integration first.
- Add controlled send/draft operations after security tests.
- Add audit viewer and policy configuration.
- Complete documentation and end-to-end security demonstration.

**Exit condition:** A repeatable demonstration shows a normal email task working while unauthorized contract signing is blocked.

---

## 17. Open design questions to resolve before production

These questions do not block the initial local foundation, but they must be answered before production use:

1. Which agent hosts and frameworks will be supported first?
2. Is AgentGuard deployed on the user's machine, in a private server, or both?
3. Which user authentication mechanism will protect the approval interface?
4. How are Gmail and other provider credentials stored, rotated and revoked?
5. Which document formats are supported, and how is document identity/version verified?
6. What is the policy language and how are policy changes reviewed/versioned?
7. What audit retention and deletion rules apply?
8. How are uncertain provider outcomes reconciled after network failures?
9. What level of human confirmation is appropriate for each action family?
10. How will bypass resistance be validated for each supported agent host?

Do not claim that AgentGuard protects a host or provider unless the integration has been tested to show that protected actions cannot bypass the gateway.

---

## 18. Definition of done for the first implementation milestone

The first milestone is deliberately smaller than the complete product.

**Build this first:**

```text
Agent (simulated)
    |
    v
FastAPI action endpoint
    |
    v
Request validation and normalization
    |
    v
Deterministic policy engine
    |
    +---- ALLOW --------------> Mock execution
    |
    +---- REQUIRE_APPROVAL ---> Store pending approval; do not execute
    |
    +---- DENY ---------------> Do not execute
    |
    v
PostgreSQL action + audit records
```

The first milestone is complete when a test can submit `document.sign`, receive `REQUIRE_APPROVAL`, prove that the mock signing connector was not called, approve the exact request, and then execute it once with a matching fingerprint.

Only after this behavior is reliable should we add MCP, Ollama, Gmail or a frontend.

---

## 19. References

- Real Problem AI — Original problem brief: [Why did my coding agent sign a contract from my inbox without asking?](https://www.realproblem.ai/idea/why-did-my-coding-agent-sign-a-contract-from-my-inbox-without-asking)
- Model Context Protocol — Architecture: https://modelcontextprotocol.io/docs/learn/architecture
- Model Context Protocol — Specification: https://modelcontextprotocol.io/specification
- FastAPI documentation: https://fastapi.tiangolo.com/
- SQLAlchemy documentation: https://docs.sqlalchemy.org/
- Alembic documentation: https://alembic.sqlalchemy.org/
- PostgreSQL documentation: https://www.postgresql.org/docs/

MCP details should be checked against the current specification and SDK version when implementation begins. The architecture in this document treats MCP as an integration protocol, not as the authorization engine.

---

**End of document — AgentGuard System Design & Architecture v1.0**
