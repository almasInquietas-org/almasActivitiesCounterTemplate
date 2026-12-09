---
name: react-vite-vercel-bff
description: >-
  Guidelines for the React 19 + Vite 7 dashboard, the /api/dashboard Vercel
  Serverless BFF (and Vite dev/preview middleware), iframe embed views, ESLint
  scopes, and frontend testing (vitest + node --test). Use when editing
  frontend/src/**, frontend/api/**, frontend/vite.config.js,
  frontend/eslint.config.js, or frontend/embed_test.html.
---

# React + Vite + Vercel BFF Skill

## 1. Architecture & `/api/dashboard` BFF Contract
Files: `frontend/api/dashboard.js`, `frontend/vite.config.js`, `frontend/.env.example`, `frontend/src/config.js`.

- **Browser-to-BFF Boundary:**
  - Browser code calls only `GET /api/dashboard` (optionally `?club=<id>`) via `DASHBOARD_API_PATH` in `frontend/src/config.js`.
  - **NEVER** expose `API_KEY` or `API_SIGNING_SECRET` with a `VITE_` prefix or read credentials in `frontend/src/**`.
- **Server-Only Environment Variables (`frontend/.env.example`):**
  - `API_URL`, `API_KEY`, `API_SIGNING_SECRET` (copied locally to gitignored `.env.development.local`; configured in Vercel Project Settings for Preview `pre` and Production `main`).
- **Server-to-Server Auth & Caching (`frontend/api/dashboard.js`):**
  - Exchanges credentials via `POST /auth/token` signed with HMAC-SHA256 (`X-Api-Key`, `X-Timestamp`, `X-Nonce`, `X-Signature` over `"{timestamp}.{nonce}"`).
  - Caches Bearer tokens in memory with a 30s safety buffer (`TOKEN_SAFETY_BUFFER_MS = 30_000`).
  - Forwards only the `?club=` query parameter, enforces an 8s upstream timeout (`DEFAULT_TIMEOUT_MS = 8000`), and returns `Cache-Control: public, s-maxage=30, stale-while-revalidate=60` on success (`no-store` on errors).
- **Local Vite Parity (`frontend/vite.config.js`):**
  - Mounts the exact same `fetchDashboardData` handler at `/api/dashboard` in both `vite dev` (`configureServer`) and `vite preview` (`configurePreviewServer`), loading env vars via `loadEnv(mode, import.meta.dirname, '')`.

## 2. React 19 UI, Embed Views & Runtime Safety
- **Single `#root` & Layout:**
  - `#root` lives solely in `frontend/index.html`. `frontend/src/App.jsx` renders `<main className="dashboard-shell ...">`. Do not duplicate `id="root"` or reintroduce `!important` CSS overrides.
- **Embed Query Parameters:**
  - `?view=counter|ranking|activities` (parsed via `getViewParam()`; default renders all sections) and `?club=<id>`.
  - Verify iframe sizing and view modes against `frontend/embed_test.html`.
- **Defensive Rendering & Accessibility:**
  - Keep `<ErrorBoundary>` wrapped around `<App />` in `frontend/src/main.jsx`.
  - Use `AbortController` cleanup in data-fetching `useEffect` hooks.
  - Validate and normalize incoming payloads via `frontend/src/utils/dashboardSafety.js` (`goalKm > 0`, finite numbers, safe date parsing) and guard sport lookups in `frontend/src/config.js` with `Object.hasOwn`.
  - Preserve accessibility semantics: `aria-label` + rounded `aria-valuenow` on the progress bar, `<ol>/<li>` leaderboard markup, and singular/plural activity labels.

## 3. ESLint Scopes (`frontend/eslint.config.js`)
- `src/**/*.{js,jsx}` runs with `globals.browser` + `reactHooks` + `reactRefresh` — **never** reference `process.env` or Node APIs in `src/`.
- `api/**/*.js` and `*.config.js` run with `globals.node` — **never** reference `window` or `document` in `api/`.

## 4. Verification Commands
Run from repo root (or inside `frontend/` without `--prefix frontend`):
```bash
npm --prefix frontend run lint
npm --prefix frontend test
npm --prefix frontend run build
```
- `npm test` runs both `node --test api/*.test.js` (BFF unit tests) and `vitest run` (`src/**/*.test.{js,jsx}` in `jsdom`).
