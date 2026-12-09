---
trigger: always_on
description: "Universal repository architecture, branch protection, and verification gate for almasActivitiesCounterTemplate."
---

# almasActivitiesCounterTemplate — Workspace Rules

## 1. Project Overview
Multi-club activity dashboard powered by **Intervals.icu OAuth 2.0 + Webhooks**, **AWS Lambda (Python 3.12)**, **AWS DynamoDB (`eu-north-1`)**, and **React 19 + Vite 7** on **Vercel**.
Environment matrix, AWS provisioning, and demo commands are documented in `README.md`.

## 2. Branch Protection & Secret Hygiene
- `main` (`PROD`) and `pre` (`PRE`) are protected branches — **never push directly** to either.
- Work on isolated branches (`feature/*`, `fix/*`, `chore/*`, `ci/*`, `perf/*`, `refactor/*`) and merge via PRs passing `ci-qa`.
- Never commit `.env*` files, credentials, private keys, or live tokens (Gitleaks scans working tree and PR commits in CI).

## 3. Verification Gate
- Never mark a task complete without running the relevant verification commands and checking `git status -s && git diff --stat` for stray files or secrets:
  - Python / CI changes: `pytest tests/ -q --tb=short`
  - Frontend changes: `npm --prefix frontend run lint && npm --prefix frontend test && npm --prefix frontend run build`

## 4. Scoped Rules & On-Demand Skills
- Backend-only invariants load automatically via `.agents/rules/backend-guardrails.md`; frontend-only invariants load via `.agents/rules/frontend-guardrails.md`.
- Follow task-specific runbooks on demand from `.agents/skills/`.
