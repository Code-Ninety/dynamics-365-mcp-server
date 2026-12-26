# Changelog

All notable changes to `dynamics365-mcp-server` are documented in this file.

## [1.1.1] - 2026-12-27

Documentation only, no code changes.

- Rewrote the README in plain words, with a list of what the server does not do and the Docker and conda commands.
- New short description and keywords in `pyproject.toml` and `server.json`.
- The release texts carry keywords and a line that says who maintains the project.

## [1.1.0] - 2026-12-06

### Security

- Enforced true out-of-band human-in-the-loop write approvals: `bc_request_write_approval` now returns only the pending request payload (`payload_sha256`, `requested_at`, and operator CLI command) without minting an approval token.
- Added the `d365-mcp-approve` CLI entrypoint (`cli_approve.py`) for human operators to mint short-lived HMAC-SHA256 approval tokens out-of-band.
- Added single-use `jti` nonce tracking with expired entry pruning inside `RBACPolicy.authorize_write` (`APPROVAL_TOKEN_REPLAYED` on replay).
- Rejected the default sandbox `D365_APPROVAL_SECRET` and secrets shorter than 32 characters whenever `D365_MODE=live` and `D365_READ_ONLY=false`.
- Added `escape_odata_string()` and GUID validation to neutralize OData `$filter` injection and path manipulation.

### Changed

- Aligned Business Central API v2.0 live endpoints: `get_gl_trial_balance` queries `trialBalances` with `dateFilter`, and `create_draft_journal` resolves the batch GUID via `GET .../journals` before posting lines to `POST .../journals({journalId})/journalLines`.
- Added read-only Business Central AL API Page `al/CustomerLedgerAPI.al` (`page 50100 "CN Customer Ledger API"`) and routed `get_customer_ledger` in live mode to `/api/{publisher}/{group}/{version}/companies({company_id})/customerLedgerEntries`.
- Added `@odata.nextLink` pagination (capped by `D365_MAX_PAGES`) with same-host validation and shared `httpx.AsyncClient` connection pooling (`aclose()` lifecycle).
- Implemented binary ZATCA Phase 2 Base64 TLV decoding (`decode_zatca_tlv()`) validating Tags 1-8 against invoice fields and rejecting malformed Base64, truncated frames, and VAT/total mismatches.
- Bound `MCPServer(version=__version__)` dynamically and read the package version dynamically in `.github/workflows/publish.yml`.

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
