---
trigger: glob
globs: "frontend/**"
description: "Non-negotiable React, Vite, Vercel BFF, and frontend security/a11y guardrails."
---

# Frontend Guardrails (React / Vite / Vercel BFF)

1. **No Secrets in Client Bundles:** Never prefix secrets with `VITE_`. Keep `API_KEY` and `API_SIGNING_SECRET` server-only (Vercel Project Settings and Vite server env).
2. **Same-Origin `/api/dashboard` BFF Only:** Browser code (`frontend/src/`) must fetch dashboard data exclusively via `GET /api/dashboard` (`frontend/api/dashboard.js` and Vite dev/preview middleware in `frontend/vite.config.js`), forwarding only `?club=` and ignoring client auth headers. Never call Lambda or `/auth/token` directly from the browser.
3. **Single `#root` & Clean Layout:** Keep `id="root"` exclusively in `frontend/index.html`; mount `<main className="dashboard-shell ...">` in `App.jsx` without `!important` layout overrides.
4. **Split ESLint Scopes:** Respect `frontend/eslint.config.js` — browser globals only in `src/**/*.{js,jsx}` (never reference `process.env` or Node APIs); Node globals only in `api/**/*.js` and `*.config.js` (never reference `window` or `document`).
5. **Embed & Runtime Safety:** Preserve iframe embed views (`?view=counter`, full view), `ErrorBoundary`, `AbortController` fetch cleanup, finite `goalKm > 0` guards, safe date parsing, `Object.hasOwn` sport lookups, and semantic accessibility markup (`<ol>/<li>` leaderboard, progress bar ARIA attributes).
6. **Verification:** Whenever `frontend/` files change, run `npm --prefix frontend run lint`, `npm --prefix frontend test`, and `npm --prefix frontend run build` and confirm all pass.
