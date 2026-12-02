# AgentGuard — Foundation Completion and Development Handover

**Project:** AgentGuard  
**Purpose:** Security and authorization gateway for AI agents  
**Current milestone:** Initial backend foundation and authorization/security core  
**Verification baseline:** 48 automated tests passed

---

## 1. Project objective

AgentGuard is being built to prevent AI agents from taking consequential actions without authorization. An agent submits an action request; AgentGuard evaluates it against deterministic policy rules, blocks denied actions, requires human approval for sensitive actions, and allows a trusted execution service to reserve only a valid, approved action.

The fundamental security principle is:

> The AI model can propose an action, but it must not make the final authorization decision or hold the credentials required to perform protected actions.

The policy engine is deterministic. An LLM may later provide contextual risk analysis, but it must not override the final allow/deny/approval policy decision.

---

## 2. What has been completed

### 2.1 Project and application foundation

- Created the modular backend project structure.
- Configured FastAPI as the HTTP API framework.
- Added application settings through `pydantic-settings` and `.env`.
- Configured local development with Python virtual environment and PowerShell commands.
- Added root and health endpoints.

### 2.2 Database and persistence

- Configured PostgreSQL 16 using Docker Compose.
- Configured SQLAlchemy 2.x models and database sessions.
- Initialized Alembic and created migrations.
- Applied the initial schema and the follow-up integrity migration.
- The local database uses host port `5433` because host port `5432` was unavailable in the development environment.

The database tables implemented are:

| Table | Purpose |
|---|---|
| `agents` | Registered agent identities and active/inactive state |
| `authorization_policies` | Named, versioned policy configurations |
| `action_requests` | Submitted action, target resource, payload, hash and lifecycle status |
| `approvals` | Human decision, expiry, payload binding and consumption timestamp |
| `executions` | One execution reservation per action and unique idempotency key |
| `audit_events` | Records authorization, approval and execution-reservation events |

### 2.3 Deterministic policy engine

Implemented policy evaluation with three decisions:

- `allow`
- `require_approval`
- `deny`

The policy engine supports enabled/disabled rules and a default decision. Unknown actions are denied by default. When multiple matching rules exist, the implemented precedence is `deny` over `require_approval` over `allow`.

### 2.4 Policy repository and authorization service

- Implemented policy creation, active-policy retrieval and deactivation.
- A new policy with the same name deactivates the previous active version through the repository service.
- Authorization checks that the agent exists and is active.
- Missing or invalid policy configuration fails closed with a deny decision.

### 2.5 Action submission

- Implemented action request submission.
- Canonical JSON is used to calculate a SHA-256 payload hash.
- The hash binds the agent ID, action type, target resource and payload.
- Actions requiring human approval create an approval record with a 15-minute expiry in the current implementation.
- Action submission records an `action_evaluated` audit event.
- Submission does not execute an external action.

### 2.6 Human approval workflow

Implemented:

- Retrieve an approval and its associated action details.
- Approve a pending approval.
- Reject a pending approval.
- Expiry detection.
- Payload-integrity validation before approval/rejection.
- Rejection of duplicate decisions and invalid state transitions.
- PostgreSQL row-level locking when processing approval/action records.
- Audit events for approval, rejection, expiry and integrity failure.

The approval remains separate from execution. Approving an action does not send an email or perform another external side effect.

### 2.7 Approver authentication

Added a server-side API-key dependency for human approval/retrieval endpoints:

- Header: `X-AgentGuard-Approver-Key`
- Configuration: `APPROVER_API_KEY`
- Server-side identity: `APPROVER_IDENTITY`

The caller no longer supplies the approver identity in the JSON body. The configured server-side identity is recorded by the approval service.

This is a single configured approver identity for the local development implementation, not a multi-user identity system.

### 2.8 Execution reservation and replay protection

Implemented an execution reservation service that:

- Locks the approval and associated action records using `SELECT FOR UPDATE`.
- Requires the approval to be `approved` and the action to be `approved`.
- Rejects an already-consumed approval without a matching existing execution record.
- Rechecks expiry at reservation time.
- Recalculates and verifies the payload hash against both the action and approval records.
- Creates one `Execution` record for the action.
- Uses a unique `idempotency_key`.
- Uses the unique `action_request_id` constraint to prevent multiple execution records for one action.
- Sets `Approval.consumed_at` and changes the action state to `execution_pending` in the same transaction as execution-record creation and audit insertion.
- Returns the existing reservation for a repeat request with the same key.
- Rejects a different idempotency key for an action that already has a reservation.
- Does not perform an external action.

The caller is responsible for committing the transaction. A rollback restores the unconsumed approval and removes the reservation/audit writes from that transaction.

### 2.9 Separate execution-service authentication

Added a separate server-side API key for the trusted execution service:

- Header: `X-AgentGuard-Execution-Key`
- Configuration: `EXECUTION_API_KEY`
- The key is separate from the human approver key.
- The dependency returns the configured service identity `trusted-execution-service`.
- Execution reservation audit metadata records `requested_by`.

The execution key must not be provided to an AI agent.

### 2.10 API routes implemented

| Method | Route | Purpose | Authentication |
|---|---|---|---|
| `GET` | `/` | Application information | None |
| `GET` | `/health` | API health | None |
| `GET` | `/health/database` | Database connectivity | None |
| `POST` | `/authorization/evaluate/{policy_name}` | Evaluate a request against policy | None in current implementation |
| `POST` | `/authorization/requests/{policy_name}` | Persist an action request and any required approval | None in current implementation |
| `GET` | `/authorization/approvals/{approval_id}` | Retrieve approval/action details | Approver API key |
| `POST` | `/authorization/approvals/{approval_id}/approve` | Approve a pending action | Approver API key |
| `POST` | `/authorization/approvals/{approval_id}/reject` | Reject a pending action | Approver API key |
| `POST` | `/authorization/approvals/{approval_id}/execute` | Reserve an approved action for execution | Execution API key + `Idempotency-Key` header |

### 2.11 Testing completed

The latest reported full test run collected **48 tests and passed all 48**. The two concurrency tests use independent SQLAlchemy sessions and threads against PostgreSQL.

Test modules in the current project include:

| Test file | Coverage |
|---|---|
| `tests/test_health.py` | Root and API health endpoints |
| `tests/test_policy_engine.py` | Allow, approval, deny, defaults and rule precedence |
| `tests/test_policy_repository.py` | Policy create/load/replace/deactivate behavior |
| `tests/test_authorization_api.py` | Authorization API decisions and fail-closed cases |
| `tests/test_action_submission.py` | Payload hashing and action/approval creation |
| `tests/test_approval_workflow.py` | Approval retrieval, approval, rejection, expiry, tampering and approver authentication |
| `tests/test_execution_service.py` | Reservation, retry, conflict, expiry, tampering and rollback |
| `tests/test_execution_api.py` | Execution API authentication and reservation behavior |
| `tests/test_execution_concurrency.py` | Concurrent same-key and different-key reservation attempts |

**Most recently reported result:**

```text
48 passed, 1 warning
```

The remaining warning is a `StarletteDeprecationWarning` from the current `httpx` integration with `starlette.testclient`. It did not cause test failures.

---

## 3. Current architecture and action flow

```text
AI Agent / Client
       |
       | Submit action request
       v
FastAPI Authorization API
       |
       v
Deterministic Policy Engine
       |
       +---- deny ----------------------> Denied + audit event
       |
       +---- allow ---------------------> Authorized decision
       |
       +---- require_approval ----------> Pending approval record
                                                |
                                                v
                                      Authenticated human approver
                                                |
                                      Approve or reject
                                                |
                             +------------------+------------------+
                             |                                     |
                           Reject                                Approve
                             |                                     |
                         Rejected                                  v
                                                       Trusted execution service
                                                       + execution API key
                                                       + idempotency key
                                                                  |
                                                                  v
                                                        Execution reservation
                                                        - verify expiry
                                                        - verify payload hash
                                                        - consume approval
                                                        - create one execution row
                                                        - write audit event
                                                                  |
                                                                  v
                                                        Execution status: pending
```

**Current stopping point:** the flow ends at `Execution status: pending`. There is not yet a worker or protected provider adapter that performs the external action and manages its final result.

---

## 4. Important gaps and boundaries

The foundation is implemented and has a passing automated test baseline. It is not yet a production-ready security gateway. The following gaps must remain explicit:

1. **Agent authentication is not implemented.** The authorization evaluation and action-submission endpoints currently accept an `agent_id` in the request, but do not authenticate the calling agent. A UUID is an identifier, not proof of identity.
2. **Approver authentication is a local single-key implementation.** It does not provide multi-user OAuth2/OIDC, user lifecycle, role management, MFA or per-user credential revocation.
3. **Execution authentication is a static configured key.** Production deployment needs secret rotation, restricted network access, secure secret management and a stronger service identity model.
4. **No execution worker exists yet.** Reservations are created with status `pending`; there is no worker lifecycle for claiming, starting, succeeding or failing an execution.
5. **No protected provider adapter exists yet.** Gmail, document signing and other external tools are not connected.
6. **Provider-side idempotency and uncertain-outcome recovery are not implemented.** Database uniqueness prevents duplicate reservations, but it cannot on its own guarantee exactly-once external side effects after network failures.
7. **Credential isolation is not implemented.** Before external integrations, protected-provider credentials must be held only by the trusted connector/worker, not the agent or LLM.
8. **MCP gateway is not implemented.** MCP is a future tool interface, not a replacement for credential isolation or the execution enforcement boundary.
9. **Audit immutability and retention controls need further hardening.** Current audit events are recorded in the database, but append-only enforcement, access controls, retention and tamper-evidence need review.
10. **The `Approval` schema currently uses `approved_by` and `approved_at` for both approval and rejection responses.** A later schema refinement should use neutral decision fields such as `decided_by` and `decided_at`, with a migration.
11. **The test suite does not prove production security.** More threat-focused tests, isolation tests, load tests and deployment controls are required.
12. **One deprecation warning remains.** Review the compatible Starlette/TestClient and HTTPX dependency path without destabilizing the working suite.

---

## 5. Files and folders to know

```text
AgentGuard/
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── core/
│   │   │   ├── config.py
│   │   │   └── security.py
│   │   ├── api/routes/
│   │   │   ├── health.py
│   │   │   └── authorization.py
│   │   ├── database/
│   │   │   ├── base.py
│   │   │   └── connection.py
│   │   ├── models/
│   │   │   ├── agent.py
│   │   │   ├── action_request.py
│   │   │   ├── authorization_policy.py
│   │   │   ├── approval.py
│   │   │   ├── execution.py
│   │   │   └── audit_event.py
│   │   ├── schemas/authorization.py
│   │   └── services/
│   │       ├── policy_engine.py
│   │       ├── policy_repository.py
│   │       ├── authorization_service.py
│   │       ├── action_submission_service.py
│   │       ├── approval_service.py
│   │       └── execution_service.py
│   └── migrations/
├── tests/
│   ├── conftest.py
│   ├── test_health.py
│   ├── test_policy_engine.py
│   ├── test_policy_repository.py
│   ├── test_authorization_api.py
│   ├── test_action_submission.py
│   ├── test_approval_workflow.py
│   ├── test_execution_service.py
│   ├── test_execution_api.py
│   └── test_execution_concurrency.py
├── docker-compose.yml
├── alembic.ini
├── requirements.txt
├── .env
└── README.md
```

The structure above reflects the project state described during the foundation work. Check the actual working tree before assuming no additional files have been added.

---

## 6. Local development commands

Activate the existing virtual environment:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned
& D:\projects\AgentGuard\backend\.venv\Scripts\Activate.ps1
```

Start PostgreSQL:

```powershell
cd D:\projects\AgentGuard
docker compose up -d
docker compose ps
```

Apply migrations:

```powershell
alembic upgrade head
```

Start the API:

```powershell
python -m uvicorn backend.app.main:app --reload
```

Run the full test suite:

```powershell
python -m pytest -v
```

Run the main security-related test modules individually:

```powershell
python -m pytest tests/test_approval_workflow.py -v
python -m pytest tests/test_execution_service.py -v
python -m pytest tests/test_execution_api.py -v
python -m pytest tests/test_execution_concurrency.py -v
```

---

## 7. Where to start next

The current session's agreed scope was **foundation only**. Do not begin Gmail, MCP, Ollama/Qwen, frontend or production deployment as part of this foundation milestone.

When beginning the next development phase, start with an execution-worker design review, not an immediate Gmail API call.

### Recommended next development phase: execution worker and lifecycle

**Starting file to inspect:** `backend/app/models/execution.py`  
**Related service:** `backend/app/services/execution_service.py`  
**Related API:** `backend/app/api/routes/authorization.py`

Recommended order:

1. Define an explicit execution state machine, for example `pending -> running -> succeeded | failed`, including a deliberate policy for retryable failures and uncertain provider outcomes.
2. Design a worker-claim mechanism using PostgreSQL transactions/row locks so two workers cannot claim the same pending execution simultaneously.
3. Add attempt count, lease/claim timestamp, safe retry metadata and failure classification. Decide how stale `running` executions are recovered after a worker crash.
4. Introduce an outbox/job-dispatch strategy so the committed execution reservation can reliably become work for a worker without losing the handoff between database commit and job dispatch.
5. Define a provider adapter interface that receives only the exact action payload whose hash was approved. The worker must revalidate the stored payload hash before calling a provider.
6. Define provider-side idempotency and reconciliation behavior. A local database key alone cannot resolve whether a provider performed an action when the network response is lost.
7. Add tests for worker claiming, simultaneous workers, worker crash/recovery, retryable and permanent failures, and provider timeout/unknown outcome.
8. Only after the worker and provider boundary are designed should the first protected connector (Gmail) be integrated.

### Future phases after the execution worker

- Protected Gmail connector with credentials isolated from the agent.
- MCP gateway exposing approved protected tools through AgentGuard.
- Contextual risk analysis using local Ollama/Qwen, with the deterministic policy engine retaining final authority.
- Human approval dashboard.
- Multi-user identity management and production hardening.

---

## 8. Foundation completion statement

The initial AgentGuard backend foundation and authorization/security core have been implemented. The latest reported automated test run passed **48/48 tests**, including policy evaluation, action submission, approval lifecycle, execution reservation, replay/idempotency behavior and two PostgreSQL concurrency scenarios.

The system currently stops at a protected execution reservation. External side effects, provider integrations, worker orchestration, MCP, LLM analysis and frontend workflows are intentionally outside this completed foundation milestone.

**Handover starting point for the next session:** review `execution.py` and `execution_service.py`, then design the worker lifecycle and reliable job handoff before implementing any external provider integration.
