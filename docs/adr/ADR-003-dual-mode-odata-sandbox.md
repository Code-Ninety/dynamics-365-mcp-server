# ADR-003: Dual-Mode OData v4 Client and In-Memory Sandbox

- **Status**: Accepted
- **Date**: 2026-12-06

## Context

Evaluating an ERP MCP server normally requires provisioning a Microsoft Entra ID app registration, assigning Business Central permissions, and exposing tenant data. This slows developer onboarding and blocks reproducible automated CI testing.

## Decision

1. Implement `BusinessCentralClient` with an explicit `D365_MODE` switch (`sandbox` default, `live` for production).
2. Back `sandbox` mode with `SandboxDataset`, providing realistic synthetic Business Central customer ledger entries, trial balances, purchase orders, and draft journal validation without network calls or credentials.
3. Back `live` mode with an async `httpx` OData v4 client authenticated via `EntraOAuthProvider`, enforcing strict configuration validation at startup and exponential backoff on HTTP `429` and `503`.

## Consequences

- Immediate local evaluation and deterministic CI verification without Azure dependencies.
- Identical MCP tool schemas, governance checks, PII redaction, and audit logging across both modes.
