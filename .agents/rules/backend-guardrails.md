---
trigger: glob
globs: "api/**/*.py, tests/**/*.py, scripts/**/*.py"
description: "Non-negotiable Python, AWS Lambda, DynamoDB, and backend security guardrails."
---

# Backend Guardrails (Python / Lambda / DynamoDB)

1. **Package-Qualified Imports:** Always use `from api import ...` across `api/`, `tests/`, and `scripts/` (never bare flat imports or relative `from . import ...`). Preserve the `sys.modules['api']` compatibility shim in `api/backend_source.py` until Lambda packaging switches from flat `api/` contents to an intact `api/` package.
2. **Zero External Pip Dependencies in `api/`:** Production Lambda runtime modules in `api/` must use only Python 3.12 stdlib and Lambda-provided `boto3` (do not import `requests` or other third-party packages; keep optional local Flask dev code isolated from Lambda request paths).
3. **Pooled Lazy DynamoDB Access & No New Scans:** Access DynamoDB via `api/db.py` helpers (`get_dynamodb_resource()`, `get_athletes_table()`, `get_activities_table()`, `reset_dynamodb_resource()`) reading `config.AWS_REGION` and table names dynamically — never bind `Table(...)` at import time so `moto` and `monkeypatch` stay isolated. Do not introduce new full-table `table.scan()` paths; use `club_date_index` GSI queries and materialized `CLUB_SUMMARY` / `ATHLETE_SUMMARY` items.
4. **Centralized Config & 3-Environment Isolation:** Read all environment variables through `api/api_config.py` (`load_config()` / `AppConfig`). Never hardcode table names or OAuth base URLs; all AWS resources live in `eu-north-1` with `_DEV` / `_PRE` / `_PROD` suffixes. Treat `RATE_LIMIT_MAX <= 0` as explicit disable (never default to `0`).
5. **Security & Privacy Invariants:**
   - Never log plaintext secrets, `Authorization` headers, OAuth `code`/`access_token` values, or raw stack traces in HTTP `500` responses (preserve `api/http_utils.py` redaction and sanitized `500` JSON).
   - Keep CORS fail-closed (omit `Access-Control-Allow-Origin` when `CORS_ALLOWED_ORIGINS` is empty; always emit `Vary: Origin` on matched origins).
   - Preserve stateless HMAC-SHA256 `/auth/token` verification (timestamp tolerance + nonce replay protection) and OAuth CSRF double-submit (`oauth_state` `HttpOnly` cookie + signed `state` + `ALLOWED_CLUBS` validation).
   - Preserve the `scripts/seed_demo_data.py` production guard rejecting `env="prod"` and any table name containing `"prod"` (case-insensitive).
6. **Verification:** Run targeted `pytest tests/test_<module>.py -q --tb=short` during iteration and `pytest tests/ -q --tb=short` before completion.
