# AgentGuard

An authorization and security gateway for AI agents.

## Overview

AgentGuard intercepts AI agent tool requests, evaluates their
context and consequences, checks authorization policies, and
controls whether protected actions can execute.

## Technology Stack

- Python 3.12
- FastAPI
- PostgreSQL
- SQLAlchemy
- Alembic
- MCP
- Pytest
- Docker

## Current Development Stage

Phase 1: Foundation

## Project Goals

1. Intercept AI agent actions.
2. Evaluate action risk.
3. Enforce authorization policies.
4. Require human approval for restricted actions.
5. Maintain an auditable action history.