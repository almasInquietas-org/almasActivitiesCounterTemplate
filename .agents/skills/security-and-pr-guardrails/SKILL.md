---
name: security-and-pr-guardrails
description: >-
  Pre-PR security, architecture, and verification checklist codifying hardened
  audit invariants (secret scanning, log redaction, fail-closed CORS, stateless
  HMAC/OAuth CSRF, zero-pip stdlib Lambda code, and CI parity). Use before
  opening a PR or when working on api/, .github/workflows/, scripts/, or
  remaining audit tickets (T-09, T-10, T-15).
---

# Security & PR Guardrails Skill

Codifies the security and reliability invariants established during the audit remediation waves so future PRs (including `T-09`, `T-10`, `T-15`) do not regress them.

## 1. Secrets & Credential Hygiene
- **Never commit** credentials, `.env*` files, private keys, or live API/webhook tokens. Gitleaks (`8.28.0`) runs in `.github/workflows/ci-qa.yaml` on both the working tree and PR commit range.
- **Never prefix secrets with `VITE_`** in `frontend/`. Keep `API_KEY` and `API_SIGNING_SECRET` server-only in Vercel Project Settings and AWS Lambda env vars.

## 2. Logging & Error Handling
- **Never log** plaintext secrets, `Authorization` headers, OAuth `code` / `access_token` values, or raw stack traces in HTTP 500 responses.
- Preserve log redaction and sanitized `500 Internal Server Error` JSON responses across all handlers.

## 3. Auth, CORS, OAuth CSRF & Rate Limiting
- **Fail-Closed CORS:** When `CORS_ALLOWED_ORIGINS` is empty, emit **no** `Access-Control-Allow-Origin` header. When echoing a matched origin, always emit `Vary: Origin`.
- **Stateless HMAC Auth (`/auth/token`):** Verify `X-Api-Key`, `X-Timestamp` (bounded by `AUTH_TOLERANCE_SECONDS`), `X-Nonce` replay protection, and `X-Signature` (`HMAC-SHA256`). Never bypass auth when secrets are configured.
- **OAuth CSRF Double-Submit:** `GET /oauth/start` sets an `HttpOnly` `oauth_state` cookie and signed `state` token; `GET /oauth/callback` must verify both and enforce `ALLOWED_CLUBS` (`^[a-zA-Z0-9_-]{1,64}$`) when configured.
- **Rate Limiting:** Keep `RATE_LIMIT_MAX` / `RATE_LIMIT_WINDOW` configurable (`0` disables explicitly; never default to `0` or fail closed into `429` outages).

## 4. Backend Packaging & DynamoDB Safety
- **Zero External Pip Dependencies in `api/`:** Use Python 3.12 stdlib + Lambda-provided `boto3` only. Do **not** import `requests`, `flask`, or other third-party packages inside production `api/` runtime modules.
- **Production Seed Guard (`scripts/seed_demo_data.py`):** Preserve the explicit allowlist rejecting `env="prod"` and any table name containing `"prod"` (case-insensitive).
- **No New Full-Table Scans:** Do not introduce new `table.scan()` paths in `api/db.py`.

## 5. Branch Protection & Pre-PR Verification Gate
- **Protected Branches:** Never push directly to `main` (`PROD`) or `pre` (`PRE`). Work on isolated branches (`feature/*`, `fix/*`, `chore/*`, `ci/*`) and merge via PRs passing `ci-qa`.
- **Required Checks Before Finishing a PR:**
  1. Full Python test suite:
     ```bash
     pytest tests/ -q --tb=short
     ```
  2. Frontend checks (whenever `frontend/` changed):
     ```bash
     npm --prefix frontend run lint && npm --prefix frontend test && npm --prefix frontend run build
     ```
  3. Working tree sanity check:
     ```bash
     git status -s && git diff --stat
     ```
     Confirm no `.env*`, secrets, or stray artifacts are included.
