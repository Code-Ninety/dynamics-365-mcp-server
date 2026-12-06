<!-- mcp-name: io.github.Code-Ninety/dynamics-365-mcp-server -->

# Dynamics 365 Business Central MCP Server

A governed, read-only-by-default [Model Context Protocol (MCP)](https://modelcontextprotocol.io) server for **Microsoft Dynamics 365 Business Central** OData v4 APIs. Built in Python for finance, ERP operations, and engineering teams that need AI assistants to query ledgers, trial balances, and purchase orders without exposing unredacted PII or granting unapproved write access.

Maintained by [Code Ninety Dynamics 365 Engineering](https://codeninety.com/services/microsoft-dynamics-365-partner).

## Architecture Overview

Every tool call passes through a strict governance pipeline before reaching either the zero-credential in-memory sandbox or live Microsoft Dynamics 365 Business Central OData v4 endpoints.

```mermaid
flowchart LR
    Client["MCP Client (Claude Desktop / Cursor)"] -->|stdio JSON-RPC| Server["MCPServer (6 Typed Tools)"]
    Server --> RBAC["RBAC & Out-of-Band HMAC Gate"]
    RBAC -->|Read Allowed / Draft Approved| Mode{"D365_MODE"}
    Mode -->|sandbox| Sandbox["In-Memory BC Sandbox Dataset"]
    Mode -->|live| OAuth["Entra ID OAuth 2.0 Token Cache"]
    OAuth -->|Pooled HTTP + Pagination| OData["BC API v2.0 & Custom AL API"]
    Sandbox --> Redactor["Deterministic PII Redactor"]
    OData --> Redactor
    Redactor --> Audit["SHA-256 JSON Audit Logger"]
    Audit --> Client
```

## Governance and Security Controls

1. **Read-Only Default (`D365_READ_ONLY=true`)**: All mutation paths are disabled out of the box. Writes fail with `D365_GOVERNANCE_ERROR` unless `D365_READ_ONLY=false` is explicitly configured. In `D365_MODE=live` with `D365_READ_ONLY=false`, startup rejects the default sandbox secret and any `D365_APPROVAL_SECRET` shorter than 32 characters.
2. **True Out-of-Band Human Approval & Replay Guard**: `bc_request_write_approval` never mints a signed token; it returns only the canonical `payload_sha256` digest and the exact `d365-mcp-approve` CLI command for a human operator to run out-of-band with `D365_APPROVAL_SECRET`. Each token embeds a single-use `jti` nonce tracked in memory (with expired-entry pruning) so replaying a consumed token raises `APPROVAL_TOKEN_REPLAYED`.
3. **Deterministic Recursive PII Redaction (`D365_REDACT_PII=true`)**: Nested dictionaries, lists, tuples, and strings are scrubbed before leaving the server for IBANs, Pakistani CNICs, US SSNs, email addresses, and phone numbers while preserving invoice numbers and GL account codes.
4. **OData `$filter` Injection Protection & Bounded Pagination**: Filter inputs pass through `escape_odata_string()` (`'` escaped to `''`, control characters and OData operators rejected), journal batch IDs are GUID-validated, `@odata.nextLink` pagination enforces same-host checks and `D365_MAX_PAGES`, and HTTP connections share a pooled `httpx.AsyncClient`.
5. **Entra ID OAuth 2.0 Token Buffering & SHA-256 Audit Trail**: Bearer tokens refresh 60 seconds prior to expiry with exponential backoff on HTTP `429`/`503`, and every tool call emits a structured JSON audit record with the canonical SHA-256 parameter hash.

## Custom AL Extension for Customer Ledger Entries

Standard Business Central API v2.0 does not expose a built-in `customerLedgerEntries` endpoint. In `live` mode, `bc_get_customer_ledger` routes to the included read-only AL API page at [al/CustomerLedgerAPI.al](al/CustomerLedgerAPI.al) (`page 50100 "CN Customer Ledger API"`, `PageType = API`, `Editable = false`):

```text
/api/{D365_AL_API_PUBLISHER}/{D365_AL_API_GROUP}/{D365_AL_API_VERSION}/companies({company_id})/customerLedgerEntries
```

By default this resolves to `/api/codeninety/governance/v1.0/companies({company_id})/customerLedgerEntries`. Deploy [al/CustomerLedgerAPI.al](al/CustomerLedgerAPI.al) into your Business Central extension (or adjust `D365_AL_API_PUBLISHER`, `D365_AL_API_GROUP`, and `D365_AL_API_VERSION` to match your AppSource/PTE namespace).

Standard Business Central API v2.0 endpoints handle `trialBalances` (with `dateFilter` when `period` is supplied), `purchaseOrders`, `journals` batch lookup, and `journals({journalId})/journalLines` draft creation.

## Exposed MCP Tools and Operator CLI

| Interface | Access Level | Description |
| :--- | :--- | :--- |
| `bc_get_customer_ledger` | Read | Query customer ledger entries via sandbox or `al/CustomerLedgerAPI.al`. |
| `bc_get_gl_trial_balance` | Read | Retrieve `trialBalances` rows filtered by `dateFilter` period or account prefix. |
| `bc_get_purchase_orders` | Read | List `purchaseOrders` filtered by document status or vendor number. |
| `bc_validate_tax_invoice` | Read / Validate | Validate `PK_FBR_IRIS`, `SA_ZATCA_P2` (binary TLV Tags 1-8), or `AE_UAE_VAT`. |
| `bc_request_write_approval` | Governance | Prepare a pending approval digest and `d365-mcp-approve` CLI command. |
| `bc_create_draft_journal` | Controlled Write | Create unposted `journalLines` using a single-use out-of-band HMAC token. |
| `d365-mcp-approve` | Operator CLI | Out-of-band CLI run by a human approver to mint a single-use HMAC token. |

## Microsoft Native Business Central MCP Server vs. Governed Middleware

Microsoft provides a hosted Business Central MCP server (`mcp.businesscentral.dynamics.com`) for SaaS environments. Choose the right layer based on your security boundary and compliance scope:

- **Use Microsoft's native Business Central MCP server** when your workflow stays inside Business Central SaaS with interactive delegated Entra user permissions, standard out-of-the-box API surfaces, and zero custom pre-response filtering or regional tax validation.
- **Deploy this governed Python MCP server** when your architecture requires:
  - **Fail-closed write governance**: Default `D365_READ_ONLY=true` plus out-of-band human HMAC approval (`d365-mcp-approve`) with single-use `jti` replay protection so an LLM cannot self-approve ledger mutations.
  - **Pre-LLM PII redaction & audit logging**: Deterministic scrubbing of IBANs, CNICs, SSNs, emails, and phones before payloads enter model context, paired with SHA-256 parameter audit logs.
  - **Custom AL read-only surfaces & local sandbox**: Included read-only AL page for `Cust. Ledger Entry` and a zero-credential sandbox for deterministic CI/CD and agent evaluation.
  - **Regional fiscal validation**: Pre-submission schema and ZATCA Phase 2 binary Base64 TLV verification (`PK_FBR_IRIS`, `SA_ZATCA_P2`, `AE_UAE_VAT`).

## Quickstart (Sandbox Mode)

Sandbox mode runs immediately with zero Azure or Dynamics 365 credentials.

```bash
pip install dynamics365-mcp-server
dynamics365-mcp-server
```

Or install from source in an isolated virtual environment:

```bash
git clone https://github.com/Code-Ninety/dynamics-365-mcp-server.git
cd dynamics-365-mcp-server
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest -v
```

### Out-of-Band Write Approval Workflow

When `D365_READ_ONLY=false`, the MCP client calls `bc_request_write_approval` to obtain a canonical `payload_sha256` and operator command. A human operator reviews the payload and mints a single-use token out-of-band:

```bash
export D365_APPROVAL_SECRET="replace-with-32-byte-or-longer-production-secret"
d365-mcp-approve \
  --action bc_create_draft_journal \
  --payload-sha256 <64-char-hex-digest> \
  --requester finance-lead@example.com
```

## Claude Desktop and Cursor Configuration

Add the server to your `claude_desktop_config.json` or `.cursor/mcp.json`:

```json
{
  "mcpServers": {
    "dynamics365-business-central": {
      "command": "dynamics365-mcp-server",
      "env": {
        "D365_MODE": "sandbox",
        "D365_READ_ONLY": "true",
        "D365_REDACT_PII": "true"
      }
    }
  }
}
```

To connect to a live Microsoft Dynamics 365 Business Central tenant, copy `.env.example`, set `D365_MODE=live`, and supply `D365_TENANT_ID`, `D365_CLIENT_ID`, `D365_CLIENT_SECRET`, `D365_ENVIRONMENT_NAME`, and `D365_COMPANY_ID`.

## Architecture Decision Records

- [ADR-001: Read-Only Default RBAC and HMAC Write Approvals](docs/adr/ADR-001-readonly-default-rbac.md)
- [ADR-002: Deterministic Recursive PII Redaction](docs/adr/ADR-002-deterministic-pii-redaction.md)
- [ADR-003: Dual-Mode OData v4 Client and In-Memory Sandbox](docs/adr/ADR-003-dual-mode-odata-sandbox.md)

## Enterprise Dynamics 365 Services

This repository is published as an open-source reference architecture by Code Ninety. For production Business Central deployments, custom AL extensions, ZATCA Phase 2 / FBR IRIS integrations, or managed Entra ID governance, visit [Code Ninety Microsoft Dynamics 365 Services](https://codeninety.com/services/microsoft-dynamics-365-partner).

## License

MIT License. Copyright (c) 2026 Code Ninety (Private) Limited. See [LICENSE](LICENSE).
