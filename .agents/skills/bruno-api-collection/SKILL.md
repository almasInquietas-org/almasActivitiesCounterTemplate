---
name: bruno-api-collection
description: >-
  Guidelines for maintaining and running the Bruno API request collection
  (bruno/) and environments (Local.bru, PRE.bru) in sync with backend auth,
  OAuth CSRF, webhook, and /api/dashboard BFF contracts. Use when editing bruno/
  or changing HTTP routes, headers, or query params in api/ or frontend/api/.
---

# Bruno API Collection Skill

## 1. Collection Layout (`bruno/`)
- `01-Dashboard.bru`, `02-Dashboard-ClubFilter.bru` — `GET {{baseUrl}}` with `Authorization: Bearer {{token}}`.
- `03-AuthToken.bru` — `POST {{baseUrl}}/auth/token` with `x-api-key`, `x-timestamp`, `x-nonce`, and `x-signature` (`HMAC-SHA256` hex of `"{x-timestamp}.{x-nonce}"`).
- `04-OAuthCallback.bru`, `05-OAuthCallback-Error.bru` — `GET {{baseUrl}}/oauth/callback` with `state={{oauthStateToken}}` and `Cookie: oauth_state={{oauthStateNonce}}`. End-to-end browser OAuth begins at `GET {{baseUrl}}/oauth/start?club=<club_id>`.
- `06-Webhook-Activity.bru`, `07-Webhook-InvalidSecret.bru` — `POST {{baseUrl}}/webhook` with JSON `secret: "{{webhookSecret}}"` and `events[]`.
- `08-CORS-Preflight.bru` — `OPTIONS` preflight check against `{{baseUrl}}`.
- `09-Frontend-TokenProxy.bru` — `GET {{frontendUrl}}/api/dashboard` targeting the Vite/Vercel `/api/dashboard` BFF directly.

## 2. Environments (`bruno/environments/`)
- `Local.bru`: Defaults `baseUrl` to `http://127.0.0.1:5000` and `frontendUrl` to `http://localhost:5173` with dev/passthrough defaults.
- `PRE.bru`: Uses placeholder hostnames (`https://<pre-lambda-url>.lambda-url.eu-north-1.on.aws`, `https://<pre-frontend-host>.vercel.app`) and keeps `webhookSecret` and `apiKey` inside `vars:secret [...]`.

## 3. Maintenance Rules
- **No Committed Secrets or Live URLs:** Never commit real Lambda URLs, `apiKey`, `webhookSecret`, or Bearer tokens into `PRE.bru` or any `.bru` file. Keep sensitive variables in `vars:secret [...]` with no hardcoded values.
- **Contract Sync:** Whenever an endpoint path, query parameter, required header, auth flow, or BFF route changes in `api/` or `frontend/api/`, update the corresponding `.bru` request(s) and `docs {}` block in the same PR.
