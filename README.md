<!-- mcp-name: io.github.Code-Ninety/dynamics-365-mcp-server -->

# Business Central MCP server for Dynamics 365

[![Tests](https://github.com/Code-Ninety/dynamics-365-mcp-server/actions/workflows/ci.yml/badge.svg)](https://github.com/Code-Ninety/dynamics-365-mcp-server/actions/workflows/ci.yml) [![Security](https://github.com/Code-Ninety/dynamics-365-mcp-server/actions/workflows/security.yml/badge.svg)](https://github.com/Code-Ninety/dynamics-365-mcp-server/actions/workflows/security.yml)

This Business Central MCP server lets Claude, Cursor and other AI clients read customer ledger entries, the trial balance and purchase orders from Microsoft Dynamics 365 Business Central. It is read-only until you turn writing on.

It is for developers and Business Central partners who want to ask questions about the books from an AI client, with personal data masked before the model sees it.

Try it in Claude Code with one command:

```bash
claude mcp add business-central -- docker run --rm -i codeninety/dynamics365-mcp-server
```

It starts with sample data: three customer entries, five accounts and two purchase orders of invented companies. No Microsoft account is needed and nothing is sent to Business Central. Some field names in the sample data differ from the live ones. For your own data you need an app registration in Microsoft Entra ID, see [Connect it to Business Central](#connect-it-to-business-central).

## What it does not do

- This Dynamics 365 MCP server covers Business Central online only, not Sales, Finance, Supply Chain or an on-premises installation.
- It does not post anything. The one tool that writes adds unposted lines to a general journal that already exists.
- It does not sign users in. It uses one app registration, so everyone who uses the server sees what that app may see.
- It does not mask names or addresses, only known patterns such as email addresses and IBANs.
- It does not send invoices to a tax authority. The tax check looks at the format and the sums.

Microsoft has [its own MCP server for Business Central](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/ai/configure-mcp-server). Use that one if each person should sign in with their own permissions, or if you need other tables than the ones here. Use this one if you want personal data masked before the model sees it, a person to approve each write outside the chat, or sample data to build against.

## Tools

| Tool | What it does |
| :--- | :--- |
| `bc_get_customer_ledger` | Reads customer ledger entries, for one customer or only the open ones |
| `bc_get_gl_trial_balance` | Reads the trial balance for a period or for accounts that start with a number |
| `bc_get_purchase_orders` | Reads purchase orders by status or vendor |
| `bc_validate_tax_invoice` | Checks invoice data against the rules for Pakistan (FBR), Saudi Arabia (ZATCA Phase 2, with the QR code) or the UAE (VAT) |
| `bc_request_write_approval` | Prepares a write for a person to approve |
| `bc_create_draft_journal` | Adds unposted journal lines, only with that approval |

## Run the MCP server with Docker

```bash
docker run --rm -i codeninety/dynamics365-mcp-server
```

The server talks over standard input and output. Started by hand it prints nothing and waits for a client, so let your MCP client start it. For Claude Desktop (`claude_desktop_config.json`) or Cursor (`.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "business-central": {
      "command": "docker",
      "args": ["run", "--rm", "-i", "codeninety/dynamics365-mcp-server"]
    }
  }
}
```

## Install with pip or conda

```bash
pip install dynamics365-mcp-server
```

```bash
conda install -c conda-forge codeninety::dynamics365-mcp-server
```

Both install the command `dynamics365-mcp-server`. In the client settings above, use it as `command` and leave out `args`.

## Connect it to Business Central

You need:

- An app registration in Microsoft Entra ID with a client secret, [set up in Business Central](https://learn.microsoft.com/en-us/dynamics365/business-central/dev-itpro/administration/automation-apis-using-s2s-authentication) with the permissions it should have
- The name of your environment and the ID of the company in it
- For customer ledger entries, the small extension described below

The settings of the D365 MCP server all start with `D365_`:

```json
{
  "mcpServers": {
    "business-central": {
      "command": "dynamics365-mcp-server",
      "env": {
        "D365_MODE": "live",
        "D365_TENANT_ID": "your-tenant-id",
        "D365_CLIENT_ID": "your-client-id",
        "D365_CLIENT_SECRET": "your-client-secret",
        "D365_ENVIRONMENT_NAME": "Production",
        "D365_COMPANY_ID": "your-company-id"
      }
    }
  }
}
```

| Setting | Default | Meaning |
| :--- | :--- | :--- |
| `D365_MODE` | `sandbox` | `sandbox` for sample data, `live` for Business Central |
| `D365_READ_ONLY` | `true` | `false` allows draft journal lines with an approval |
| `D365_REDACT_PII` | `true` | Masks personal data in the answers |
| `D365_MAX_PAGES` | `20` | Most result pages read for one question |
| `D365_MAX_RETRIES` | `3` | Repeats when Business Central is busy (HTTP 429 or 503) |

The rest are in [`.env.example`](https://github.com/Code-Ninety/dynamics-365-mcp-server/blob/main/.env.example).

### Add customer ledger entries

The standard Business Central API has no address for customer ledger entries. The file [`al/CustomerLedgerAPI.al`](https://github.com/Code-Ninety/dynamics-365-mcp-server/blob/main/al/CustomerLedgerAPI.al) adds a read-only one (page 50100). Put it into an extension of your own and install that in your environment. If you change its publisher, group or version, set `D365_AL_API_PUBLISHER`, `D365_AL_API_GROUP` and `D365_AL_API_VERSION` to match. The other tools work without it.

## Business Central OData calls

| Tool | Address under the company |
| :--- | :--- |
| Trial balance | `trialBalances` (API v2.0) |
| Purchase orders | `purchaseOrders` (API v2.0) |
| Draft journal | `journals`, then `journals({id})/journalLines` (API v2.0) |
| Customer ledger | `customerLedgerEntries` (the extension above) |

Values that go into a filter are escaped, and values that contain OData syntax are refused. Links to further result pages are followed only on the same host. The sign-in token is renewed a minute before it runs out.

## What is masked and logged

Email addresses, phone numbers, IBANs, US social security numbers and Pakistani identity card numbers are masked in the answers of every tool that returns Business Central data. Invoice and account numbers stay readable. Each call writes one line of JSON to standard error: time, tool, result and a hash of the input, never the input itself.

## Turn on draft journal entries

Writing needs `D365_READ_ONLY=false` and a secret of at least 32 characters in `D365_APPROVAL_SECRET`, which the AI client must not know. In live mode the server does not start for writing without it.

1. The client calls `bc_request_write_approval` and gets a hash of the planned entry and a command.
2. A person looks at the entry and runs that command in a shell where the same secret is set:

   ```bash
   d365-mcp-approve \
     --action bc_create_draft_journal \
     --payload-sha256 HASH_FROM_STEP_1 \
     --requester finance-lead@example.com
   ```

3. The command prints a token. With it the client can call `bc_create_draft_journal` once, for exactly that entry, within five minutes.

The command reads the secret from the environment, not from a `.env` file. `openssl rand -hex 32` makes a suitable one.

## Run the tests

```bash
git clone https://github.com/Code-Ninety/dynamics-365-mcp-server.git
cd dynamics-365-mcp-server
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
```

Machines check every change, and [anyone can read the runs](https://github.com/Code-Ninety/dynamics-365-mcp-server/actions):

- The tests, a linter and strict types, with Python 3.10 to 3.13.
- CodeQL, a search for secrets in the whole history, and a check of the workflows themselves.

## Help and changes

[Issues](https://github.com/Code-Ninety/dynamics-365-mcp-server/issues) | [Changelog](https://github.com/Code-Ninety/dynamics-365-mcp-server/blob/main/CHANGELOG.md) | [Contributing](https://github.com/Code-Ninety/dynamics-365-mcp-server/blob/main/CONTRIBUTING.md) | [Security](https://github.com/Code-Ninety/dynamics-365-mcp-server/blob/main/SECURITY.md) | [MIT license](https://github.com/Code-Ninety/dynamics-365-mcp-server/blob/main/LICENSE)

Maintained by [Code Ninety, Dynamics 365 consulting](https://codeninety.com/services/microsoft-dynamics-365-partner)
