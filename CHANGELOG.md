# Changelog

All notable changes to `dynamics365-mcp-server` are documented in this file.

## [1.0.1] - 2026-12-06

### Added

- Official MCP Registry (`registry.modelcontextprotocol.io`) manifest (`server.json`) and README package ownership metadata (`io.github.Code-Ninety/dynamics-365-mcp-server`).
- Automated GitHub Actions OIDC publication job for the Official MCP Registry following PyPI release.

## [1.0.0] - 2026-12-06

### Added

- Official `mcp` SDK server (`dynamics365-mcp-server`) exposing 6 typed Business Central tools: `bc_get_customer_ledger`, `bc_get_gl_trial_balance`, `bc_get_purchase_orders`, `bc_validate_tax_invoice`, `bc_request_write_approval`, and `bc_create_draft_journal`.
- Async Microsoft Entra ID OAuth 2.0 client-credentials provider with 60-second proactive expiry buffer and concurrency lock.
- Default-deny RBAC policy (`D365_READ_ONLY=true`) and HMAC-SHA256 write approval tokens bound to action, canonical payload digest, and TTL.
- Deterministic recursive PII redactor for IBAN, Pakistani CNIC, US SSN, email, and phone patterns.
- Structured JSON audit logger emitting SHA-256 parameter digests.
- Dual-mode Business Central OData v4 client with exponential backoff retry on HTTP `429`/`503` and an in-memory sandbox dataset.
- Fiscal tax invoice validators for Pakistan FBR IRIS (`PK_FBR_IRIS`), Saudi ZATCA Phase 2 (`SA_ZATCA_P2`), and UAE 5% VAT (`AE_UAE_VAT`).
