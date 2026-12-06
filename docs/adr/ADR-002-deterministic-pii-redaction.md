# ADR-002: Deterministic Recursive PII Redaction

- **Status**: Accepted
- **Date**: 2026-12-06

## Context

Dynamics 365 Business Central customer ledger entries, vendor contacts, and invoice notes frequently embed bank IBANs, national tax or identity numbers (CNIC, SSN), email addresses, and phone numbers. Sending raw payloads into third-party LLM context windows violates enterprise data-minimization policies.

## Decision

1. Apply a deterministic, regex-based recursive `PIIRedactor` (`D365_REDACT_PII=true` by default) to every tool response payload prior to serialization.
2. Scrub nested dictionaries, lists, tuples, and strings without mutating underlying datasets.
3. Tune phone and identifier patterns so Business Central document numbers (`INV-2026-0412`, `PO-2026-104`), ISO dates, and general ledger account codes (`10100`) remain intact for financial reasoning.

## Consequences

- Consistent, zero-latency redaction with no external NER model dependency.
- Audit logs hash tool parameters with SHA-256 rather than storing raw inputs, ensuring PII does not leak into log sinks.
