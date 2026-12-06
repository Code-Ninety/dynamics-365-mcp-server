# ADR-001: Read-Only Default RBAC and HMAC Write Approvals

- **Status**: Accepted
- **Date**: 2026-12-06

## Context

Connecting autonomous LLM agents directly to ERP systems creates an elevated risk of unintended financial ledger mutations, duplicate postings, or prompt-injection-induced writes.

## Decision

1. Default `D365_READ_ONLY=true` in configuration so all Business Central write operations fail closed out of the box.
2. When `D365_READ_ONLY=false` is explicitly set, write tools remain blocked unless accompanied by a short-lived HMAC-SHA256 approval token generated via `bc_request_write_approval`.
3. Every approval token binds the action name, canonical SHA-256 payload digest, and expiration epoch, preventing token replay across modified payloads or unintended actions.
4. Write support is scoped exclusively to unposted draft general journal batches (`status: "Draft"`, `posted: false`).

## Consequences

- Zero accidental ERP mutations during evaluation, prompt testing, or read-only reporting.
- Operators opting into draft automation gain cryptographic binding between approved parameters and executed Business Central calls.
