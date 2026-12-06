# Security Policy

## Supported Versions

| Version | Supported |
| :--- | :--- |
| 1.0.x | Yes |

## Reporting a Vulnerability

Please do not open public GitHub issues for suspected security vulnerabilities, credential leaks, or RBAC bypasses.

Send a detailed report to **engineering@codeninety.com** with:

- Affected module and version (`dynamics365-mcp-server`).
- Steps to reproduce or minimal proof-of-concept payload.
- Impact assessment (token forgery, PII redaction bypass, OData injection, or privilege escalation).

We acknowledge security reports within 48 business hours and coordinate remediation and disclosure before publishing advisories.

## Operational Security Baseline

- Keep `D365_READ_ONLY=true` unless controlled draft journal creation is explicitly required.
- Generate `D365_APPROVAL_SECRET` with at least 32 random bytes per environment.
- Never commit `.env` files, Microsoft Entra ID client secrets, or live Business Central payloads to source control.
- Restrict the Entra ID app registration in Business Central to the minimum required permission sets (`D365 READ` for read-only deployments).
