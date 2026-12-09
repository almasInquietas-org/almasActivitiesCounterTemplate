---
name: github-actions-3env-cicd
description: >-
  Configures the 3-environment GitHub Actions CI/CD pipelines (ci-qa.yaml for PRs,
  deploy-pre.yaml for PRE, deploy-prod.yaml for protected main) and zero-dependency
  AWS Lambda zip packaging. Use when working on Story 8 or .github/workflows/.
---

# 3-Environment GitHub Actions CI/CD Skill

## 1. Pipeline Overview

| Workflow File | Trigger | Target Environment | Actions Performed |
|---|---|---|---|
| `.github/workflows/ci-qa.yaml` | `pull_request` to `pre` or `main` | `DEV / QA` | Runs Gitleaks, `pytest tests/ -v`, intact `api/` zip extraction smoke test, WireMock OAuth check, and frontend `lint`/`test`/`build` |
| `.github/workflows/deploy-pre.yaml` | `push` to `pre` branch (`api/**` changes) | `PRE` (`ClubCounterAPI-PRE`) | Delegates to `_deploy-lambda.yaml`: runs `pytest`, packages `api/` intact, verifies zip imports, sets handler `api.backend_source.process_activities`, and deploys to `ClubCounterAPI-PRE` (`eu-north-1`) |
| `.github/workflows/deploy-prod.yaml` | `push` to `main` branch (`api/**` changes) | `PROD` (`ClubCounterAPI-PROD`) | Delegates to `_deploy-lambda.yaml`: runs `pytest`, packages `api/` intact, verifies zip imports, sets handler `api.backend_source.process_activities`, and deploys to `ClubCounterAPI-PROD` (`eu-north-1`) |

## 2. Lambda Packaging Rules (`_deploy-lambda.yaml` & `ci-qa.yaml`)
1. **Always Run Tests Before Deploy:** Every deployment workflow must include `pytest tests/ -v` before packaging and uploading to AWS Lambda.
2. **Clean Intact `api/` Zip Packaging & Smoke Test:**
   - Package `api/` intact from the repo root so Lambda resolves `api.backend_source.process_activities` natively without `sys.modules` hacks:
     ```bash
     zip -r function.zip api -x "*.env*" -x "*__pycache__*" -x "*.pyc"
     ```
   - Verify zip extraction and `import api.db, api.backend_source` in a clean temp directory (`PYTHONPATH="$TMP_DIR"`).
   - Never include `.env` files in `function.zip`. All Lambda environment variables are managed in the AWS Lambda configuration.
3. **Zero Pip Install in Lambda Package:**
   - Because `api/` uses only Python 3.12 standard library + Lambda's built-in `boto3`, do **not** `pip install` third-party libraries into `api/` during packaging. Keep the zip tiny (<50 KB) for instant cold starts.
