# Contributing

Contributions to `dynamics365-mcp-server` are welcome. Every pull request must preserve strict typing, deterministic tests, and the read-only-by-default governance model.

## Development Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

## Verification Gates

Before opening a pull request, confirm all automated checks pass with zero warnings:

```bash
.venv/bin/ruff check src tests
.venv/bin/mypy --strict src
.venv/bin/pytest -v
```

## Engineering Conventions

- Keep modules focused and under 220 lines where practical.
- Use `src/dynamics365_mcp_server/exceptions.py` domain exceptions; avoid bare `except Exception` handlers.
- Add failure-mode unit tests for any new OData endpoint, governance rule, or fiscal tax validator.
- Never include live tenant IDs, client secrets, or real customer PII in tests or documentation.
