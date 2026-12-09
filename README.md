# Almas Activities Counter (Intervals.icu Edition)

Real-time multi-club activity counter and leaderboard powered by **Intervals.icu OAuth 2.0 & Webhooks**, **AWS Lambda (Python 3.12)**, **Amazon DynamoDB**, and a **React + Vite** dashboard deployed on **Vercel**.

---

## 1. 3-Environment Architecture (`DEV/QA`, `PRE`, `PROD`)

All cloud resources reside in **`eu-north-1` (Stockholm)** using environment suffixes (`_PRE`, `_PROD`).

| Dimension | `DEV / QA` | `PRE` (Pre-Production / Client Demo) | `PROD` (Production) |
|---|---|---|---|
| **Git Branch** | `feature/*` & Pull Requests | `pre` | `main` (Protected) |
| **GitHub Workflow** | `.github/workflows/ci-qa.yaml` | `.github/workflows/deploy-pre.yaml` | `.github/workflows/deploy-prod.yaml` |
| **Backend Compute** | Local Flask (`:5000`) & CI Runner | AWS Lambda `ClubCounterAPI-PRE` | AWS Lambda `ClubCounterAPI-PROD` |
| **DynamoDB Tables** | `ATHLETES_DEV`, `ACTIVITIES_DEV` (`moto`) | `ATHLETES_PRE`, `ACTIVITIES_PRE` | `ATHLETES_PROD`, `ACTIVITIES_PROD` |
| **Intervals OAuth URL** | Local WireMock (`http://localhost:8089`) | WireMock Cloud (`https://<id>.wiremockapi.cloud`) | Real Intervals.icu (`https://intervals.icu`) |
| **Frontend Hosting** | Vite Dev (`http://localhost:5173`) | Vercel Preview (`pre` branch) | Vercel Production (`main` branch) |

---

## 2. AWS Provisioning (`eu-north-1`)

### 2.1 DynamoDB Tables
Provision 4 tables in `eu-north-1` (On-Demand / `PAY_PER_REQUEST` billing):

```bash
# PRE Environment Tables
aws dynamodb create-table \
  --table-name ATHLETES_PRE \
  --attribute-definitions AttributeName=athlete_id,AttributeType=S \
  --key-schema AttributeName=athlete_id,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST \
  --region eu-north-1

aws dynamodb create-table \
  --table-name ACTIVITIES_PRE \
  --attribute-definitions \
    AttributeName=activity_id,AttributeType=S \
    AttributeName=gsi_pk,AttributeType=S \
    AttributeName=gsi_sk,AttributeType=S \
  --key-schema AttributeName=activity_id,KeyType=HASH \
  --global-secondary-indexes '[{"IndexName":"club_date_index","KeySchema":[{"AttributeName":"gsi_pk","KeyType":"HASH"},{"AttributeName":"gsi_sk","KeyType":"RANGE"}],"Projection":{"ProjectionType":"ALL"}}]' \
  --billing-mode PAY_PER_REQUEST \
  --region eu-north-1

# PROD Environment Tables
aws dynamodb create-table \
  --table-name ATHLETES_PROD \
  --attribute-definitions AttributeName=athlete_id,AttributeType=S \
  --key-schema AttributeName=athlete_id,KeyType=HASH \
  --billing-mode PAY_PER_REQUEST \
  --region eu-north-1

aws dynamodb create-table \
  --table-name ACTIVITIES_PROD \
  --attribute-definitions \
    AttributeName=activity_id,AttributeType=S \
    AttributeName=gsi_pk,AttributeType=S \
    AttributeName=gsi_sk,AttributeType=S \
  --key-schema AttributeName=activity_id,KeyType=HASH \
  --global-secondary-indexes '[{"IndexName":"club_date_index","KeySchema":[{"AttributeName":"gsi_pk","KeyType":"HASH"},{"AttributeName":"gsi_sk","KeyType":"RANGE"}],"Projection":{"ProjectionType":"ALL"}}]' \
  --billing-mode PAY_PER_REQUEST \
  --region eu-north-1
```

If `ACTIVITIES_PRE` or `ACTIVITIES_PROD` already exists without `club_date_index`, add the GSI online and run the idempotent backfill script:

```bash
# 1. Add club_date_index GSI to an existing table (PRE or PROD)
aws dynamodb update-table \
  --table-name ACTIVITIES_PRE \
  --attribute-definitions AttributeName=gsi_pk,AttributeType=S AttributeName=gsi_sk,AttributeType=S \
  --global-secondary-index-updates '[{"Create":{"IndexName":"club_date_index","KeySchema":[{"AttributeName":"gsi_pk","KeyType":"HASH"},{"AttributeName":"gsi_sk","KeyType":"RANGE"}],"Projection":{"ProjectionType":"ALL"}}}]' \
  --region eu-north-1

# 2. Ensure Lambda execution roles allow dynamodb:Query on:
#    arn:aws:dynamodb:eu-north-1:<account-id>:table/ACTIVITIES_<ENV>/index/club_date_index

# 3. Preview and execute idempotent backfill for GSI keys & materialized summaries
python scripts/backfill_activities_gsi.py --env pre --dry-run
python scripts/backfill_activities_gsi.py --env pre
python scripts/backfill_activities_gsi.py --env prod
```

### 2.2 AWS Lambda Functions (`ClubCounterAPI-PRE` & `ClubCounterAPI-PROD`)
- **Runtime:** Python 3.12 (`api.backend_source.process_activities` handler)
- **Packaging:** Zero third-party dependencies (uses Python stdlib + built-in `boto3`), packaged with the `api/` directory intact (`zip -r function.zip api -x "*.env*" -x "*__pycache__*" -x "*.pyc"`). `.github/workflows/_deploy-lambda.yaml` runs `aws lambda update-function-configuration --handler api.backend_source.process_activities` before `update-function-code --publish` (requires `lambda:UpdateFunctionConfiguration` in the deploy IAM policy, or run the handler update once manually on `ClubCounterAPI-PRE` and `ClubCounterAPI-PROD`).
- **Environment Variables:**

| Variable | Default | `ClubCounterAPI-PRE` (`PRE`) | `ClubCounterAPI-PROD` (`PROD`) |
|---|---|---|---|
| `AWS_REGION` | `""` | `eu-north-1` | `eu-north-1` |
| `ATHLETES_TABLE_NAME` | `""` | `ATHLETES_PRE` | `ATHLETES_PROD` |
| `ACTIVITIES_TABLE_NAME` | `""` | `ACTIVITIES_PRE` | `ACTIVITIES_PROD` |
| `INTERVALS_OAUTH_BASE_URL` | `https://intervals.icu` | `https://<mock>.wiremockapi.cloud` | `https://intervals.icu` |
| `INTERVALS_CLIENT_ID` | `""` | `pre-demo-client-id` | `<real-client-id>` |
| `INTERVALS_CLIENT_SECRET` | `""` | `pre-demo-secret` | `<real-client-secret>` |
| `INTERVALS_WEBHOOK_SECRET` | `""` | `<pre-webhook-secret>` | `<real-webhook-secret>` |
| `GOAL_KM` | `None` *(disabled)* | `5000` | `<club-goal>` |
| `LAST_ACT` | `10` | `10` | `10` |
| `TITLE` | `Almas Inquietas Activities` | `Almas Rides the Wave (Demo)` | `<club-challenge-title>` |
| `CHECKPOINTS` | `""` *(empty)* | `1000,2500,4000` | `<comma-separated-checkpoints>` |
| `ACT_TYPE_FILTER` | `""` *(all types)* | `""` | `<optional-comma-list>` |
| `ACT_TITLE_FILTER` | `""` *(disabled)* | `""` | `<optional-exclusion-substring>` |
| `START_DATE` | `""` *(all dates)* | `""` | `<optional-iso-date>` |
| `CLUB_FILTER` | `""` *(all clubs)* | `""` | `<optional-default-club>` |
| `API_KEY` | `""` *(passthrough)* | `<pre-api-key>` *(or empty)* | `<prod-api-key>` |
| `API_SIGNING_SECRET` | `""` *(passthrough)* | `<pre-signing-secret>` *(or empty)* | `<prod-signing-secret>` |
| `AUTH_TOLERANCE_SECONDS` | `300` | `300` | `300` |
| `TOKEN_TTL_SECONDS` | `300` | `300` | `300` |
| `RATE_LIMIT_MAX` | `60` | `60` | `60` |
| `RATE_LIMIT_WINDOW` | `60` | `60` | `60` |
| `CORS_ALLOWED_ORIGINS` | `""` *(fail closed)* | `https://<pre-frontend-host>.vercel.app` | `https://<prod-frontend-host>.vercel.app` |
| `ALLOWED_CLUBS` | `""` *(any valid club ID)* | `""` | `<optional-comma-list>` |

> **Notes:**
> - Set `RATE_LIMIT_MAX=0` or `RATE_LIMIT_WINDOW=0` to explicitly disable in-process rate limiting.
> - `CORS_ALLOWED_ORIGINS` accepts comma-separated origins (trailing slashes are stripped automatically) or `*`. Leaving it empty fails closed (no `Access-Control-Allow-Origin` header emitted).
> - `ALLOWED_CLUBS` optionally restricts OAuth registration to a comma-separated list of club IDs matching `^[a-zA-Z0-9_-]{1,64}$`.

---

## 3. Branch Protection & GitHub Actions Setup

### 3.1 GitHub Branch Protection Rules
Configure branch protection in **Settings → Branches** on GitHub:
1. **Protected Branch: `main`**
   - Enable **Require a pull request before merging**.
   - Enable **Require status checks to pass before merging** and select the required status check **`ci-qa`** (from `.github/workflows/ci-qa.yaml`).
   - Enable **Do not allow bypassing the above settings** to prevent direct pushes to `main`.
2. **Pre-Production Branch: `pre`**
   - Pull requests targeting `pre` also trigger `ci-qa`. Merging into `pre` triggers `.github/workflows/deploy-pre.yaml` to update `ClubCounterAPI-PRE` when `api/**` or `.github/workflows/deploy-pre.yaml` changes (or via manual `workflow_dispatch`); frontend-, documentation-, or test-only changes do not deploy `ClubCounterAPI-PRE`.

### 3.2 GitHub Actions Secrets
Add the following repository/environment secrets in **Settings → Secrets and variables → Actions**:
- `AWS_ACCESS_KEY_ID`
- `AWS_SECRET_ACCESS_KEY`

---

## 4. Vercel Environment Setup (`PRE` vs `PROD`)

Connect the repository to **Vercel** with Root Directory set to `frontend`. The browser requests `/api/dashboard` (Vercel Serverless BFF), which signs requests server-to-server to AWS Lambda and returns cached JSON:

| Setting / Env Var | Vercel Preview (`pre` branch -> `PRE`) | Vercel Production (`main` branch -> `PROD`) |
|---|---|---|
| **Git Branch** | `pre` | `main` |
| `API_URL` *(Server-only)* | `https://<pre-lambda-url>.lambda-url.eu-north-1.on.aws` | `https://<prod-lambda-url>.lambda-url.eu-north-1.on.aws` |
| `API_KEY` *(Server-only)* | `<pre-api-key>` (or empty for passthrough) | `<prod-api-key>` |
| `API_SIGNING_SECRET` *(Server-only)* | `<pre-signing-secret>` (used by `/api/dashboard`; never expose via `VITE_*`) | `<prod-signing-secret>` (used by `/api/dashboard`; never expose via `VITE_*`) |

---

## 5. Local Development & Client Demo Playbook

### 5.1 Local Development & Testing (`DEV / QA`)
```bash
# Run full unit & Moto test suite
pytest tests/ -v

# Run local Flask dev server (defaults to http://127.0.0.1:5000)
python scripts/dev_server.py

# Start local WireMock on http://localhost:8089
docker compose -f mocks/docker-compose.yml up -d
```

### 5.2 Client Demo Playbook (`PRE`)
Before a client meeting, reset and seed `PRE` with 12 realistic club athletes and 45 varied workouts (`Run`, `Ride`, `Swim`, `Hike`, `Walk`):

```bash
python scripts/seed_demo_data.py --env pre --reset
```

During the live call:
1. **Show Club Onboarding (`GET /oauth/start` -> `GET /oauth/callback`):** Open the `PRE` registration entrypoint (`https://<pre-lambda-url>/oauth/start?club=almas_inquietas`), which sets a signed CSRF state cookie and redirects to Intervals.icu / WireMock before returning the styled registration confirmation page.
2. **Simulate a Real-Time Workout Upload (`POST /webhook`):**
   ```bash
   PRE_API_URL="https://<pre-lambda-url>.lambda-url.eu-north-1.on.aws" \
   INTERVALS_WEBHOOK_SECRET="<pre-webhook-secret>" \
   python scripts/simulate_webhook.py --env pre --athlete-id i_demo_01 --km 15.4 --type Run
   ```
   Refresh or observe the `PRE` dashboard as total kilometers, recent activities, and leaderboard rankings update immediately.

---

## 6. Backend Module Architecture & API Schema Contract

### 6.1 Focused `api/` Modules
- `api/backend_source.py`: AWS Lambda Function URL entrypoint (`api.backend_source.process_activities`).
- `scripts/dev_server.py`: Local Flask development runner forwarding HTTP requests to `process_activities`.
- `api/handlers.py`: Route handlers (`handle_oauth_start`, `handle_oauth_callback`, `handle_oauth_name`, `handle_webhook`, `handle_auth_token`, `handle_dashboard`).
- `api/http_utils.py`: Lambda v1/v2 event parsing, fail-closed CORS headers, JSON/HTML response builders, cookie/HTTPS helpers, and redacted CloudWatch logging.
- `api/auth.py`: Stateless HMAC-SHA256 handshake/Bearer verification, club ID validation, OAuth CSRF `state` tokens, and post-OAuth name submission tokens.
- `api/intervals_oauth.py`: Zero-dependency `urllib.request` OAuth token-exchange client (`exchange_code_for_token`).
- `api/templates.py`: XSS-escaped HTML confirmation/form/error renderers (`render_oauth_name_form`, `render_oauth_success`, `render_oauth_error`).
- `api/db.py`: Pooled DynamoDB access layer and canonical activity schema normalization boundary (`normalize_activity_item` at write ingress, `resolve_canonical_activity` at read boundary).
- `api/services.py`: Dashboard aggregation (`build_dashboard_data`) consuming canonical activity records from `api/db.py`.
- `api/api_config.py`, `api/rate_limiter.py`, `api/utils.py`: Typed configuration, in-memory rate limiting, and JSON/UTC timestamp utilities.

### 6.2 Versioned Migration Plan for `top_athletes` Casing (`snake_case`)
The v1 `GET /` response currently emits `snake_case` everywhere except `top_athletes[].currentKm` and `top_athletes[].lastIncrement` (kept for backward compatibility with existing frontend/embed consumers). To unify casing without breaking live embeds:
1. **Phase 1 — Additive Dual-Field or Opt-In `v2` Contract:** Add `current_km` and `last_increment` alongside `currentKm` and `lastIncrement` in `_format_top_athlete` (or gate behind `?api_version=2` / `Accept` header) while preserving v1 defaults.
2. **Phase 2 — Frontend Consumer Cutover:** Update `frontend/src/utils/dashboardSafety.js` and `frontend/src/App.jsx` to prefer `current_km` / `last_increment` with a fallback to `currentKm` / `lastIncrement`, and deploy to Vercel `PRE` and `PROD`.
3. **Phase 3 — Legacy Key Removal:** Once all embedded iframes and external consumers have migrated past the deprecation window, drop `currentKm` and `lastIncrement` from the v1 response (or promote `v2` to default).
