"""
Structural YAML and CI/CD configuration tests for the 3-environment pipelines,
pinned dependencies, WireMock setup, and repository hygiene.
"""
import os
import yaml


WORKFLOWS_DIR = os.path.join(".github", "workflows")
CI_QA_PATH = os.path.join(WORKFLOWS_DIR, "ci-qa.yaml")
REUSABLE_DEPLOY_PATH = os.path.join(WORKFLOWS_DIR, "_deploy-lambda.yaml")
DEPLOY_PRE_PATH = os.path.join(WORKFLOWS_DIR, "deploy-pre.yaml")
SEED_PRE_PATH = os.path.join(WORKFLOWS_DIR, "seed-pre.yaml")
DEPLOY_PROD_PATH = os.path.join(WORKFLOWS_DIR, "deploy-prod.yaml")
DOCKER_COMPOSE_PATH = os.path.join("mocks", "docker-compose.yml")
REQUIREMENTS_DEV_PATH = "requirements-dev.txt"
README_PATH = "README.md"


def _read_file(path: str) -> str:
    """Read and return the UTF-8 contents of a repository file after asserting it exists."""
    assert os.path.exists(path), f"Expected file {path} to exist"
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _load_yaml(path: str) -> dict:
    """Parse and return a YAML document as a dict."""
    doc = yaml.safe_load(_read_file(path))
    assert isinstance(doc, dict), f"Expected YAML mapping in {path}"
    return doc


def _get_triggers(workflow_doc: dict) -> dict:
    """Return workflow triggers handling PyYAML 1.1 parsing of 'on' as boolean True."""
    triggers = workflow_doc.get("on", workflow_doc.get(True))
    assert isinstance(triggers, dict), "Expected workflow 'on' triggers mapping"
    return triggers


# ---------------------------------------------------------------------------
# Pinned Dev Dependencies & WireMock Compose
# ---------------------------------------------------------------------------

def test_requirements_dev_pins_all_python_test_dependencies():
    """Verify requirements-dev.txt strictly pins pytest, moto[dynamodb], boto3, and PyYAML."""
    lines = [
        ln.strip()
        for ln in _read_file(REQUIREMENTS_DEV_PATH).splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    assert lines, "requirements-dev.txt must not be empty"
    for line in lines:
        assert "==" in line, f"Expected exact == pin for dependency: {line}"

    raw_text = "\n".join(lines)
    for expected in ("pytest==", "moto[dynamodb]==", "boto3==", "PyYAML=="):
        assert expected in raw_text, f"Missing pinned dependency {expected} in {REQUIREMENTS_DEV_PATH}"


def test_wiremock_compose_pins_non_latest_version_matching_ci():
    """Verify mocks/docker-compose.yml and ci-qa.yaml pin the same non-latest WireMock image."""
    compose = _load_yaml(DOCKER_COMPOSE_PATH)
    compose_image = compose["services"]["wiremock"]["image"]
    assert ":" in compose_image and not compose_image.endswith(":latest")

    ci_doc = _load_yaml(CI_QA_PATH)
    ci_image = ci_doc["jobs"]["ci-qa"]["services"]["wiremock"]["image"]
    assert ci_image == compose_image


# ---------------------------------------------------------------------------
# .github/workflows/ci-qa.yaml (DEV/QA)
# ---------------------------------------------------------------------------

def test_ci_qa_workflow_triggers_permissions_and_wiremock():
    """Verify ci-qa.yaml parsed structure for PR triggers, permissions, and pinned WireMock."""
    doc = _load_yaml(CI_QA_PATH)
    triggers = _get_triggers(doc)
    assert triggers["pull_request"]["branches"] == ["pre", "main"]
    assert doc["permissions"] == {"contents": "read"}

    ci_job = doc["jobs"]["ci-qa"]
    wiremock_svc = ci_job["services"]["wiremock"]
    assert not wiremock_svc["image"].endswith(":latest")
    assert "8089:8080" in wiremock_svc["ports"]


def test_ci_qa_workflow_steps_cover_gitleaks_python_wiremock_and_frontend():
    """Verify ci-qa.yaml runs Gitleaks, pinned pytest, curl -fsS WireMock check, and full frontend checks."""
    doc = _load_yaml(CI_QA_PATH)
    steps = doc["jobs"]["ci-qa"]["steps"]

    checkout = next(s for s in steps if str(s.get("uses", "")).startswith("actions/checkout@"))
    assert checkout["with"]["fetch-depth"] == 0

    gitleaks_step = next(s for s in steps if "gitleaks" in s.get("name", "").lower())
    assert "sha256sum -c" in gitleaks_step["run"]
    assert "gitleaks dir . --redact --exit-code 1" in gitleaks_step["run"]
    assert "gitleaks git --log-opts=" in gitleaks_step["run"]

    run_blocks = "\n".join(s.get("run", "") for s in steps)
    assert "pip install -r requirements-dev.txt" in run_blocks
    assert "pytest tests/ -v" in run_blocks
    assert "zip -r function.zip api" in run_blocks
    assert "import api.db, api.backend_source" in run_blocks
    assert "curl -fsS -X POST http://localhost:8089/__admin/mappings/import" in run_blocks
    assert "exchange_code_for_token" in run_blocks

    frontend_step = next(s for s in steps if s.get("working-directory") == "frontend")
    frontend_cmd = frontend_step["run"]
    for cmd in ("npm ci", "npm run lint", "npm test", "npm run build"):
        assert cmd in frontend_cmd, f"Expected '{cmd}' in ci-qa frontend verification step"


# ---------------------------------------------------------------------------
# Reusable Lambda Deploy + PRE / PROD Callers
# ---------------------------------------------------------------------------

def test_reusable_lambda_deploy_workflow_structure():
    """Verify _deploy-lambda.yaml defines concurrency, pinned deps, tests, zip rules, --publish, and smoke check."""
    doc = _load_yaml(REUSABLE_DEPLOY_PATH)
    triggers = _get_triggers(doc)
    inputs = triggers["workflow_call"]["inputs"]
    assert {"env", "function_name", "aws_region"}.issubset(inputs.keys())
    assert inputs["env"]["required"] is True
    assert inputs["function_name"]["required"] is True
    assert doc["permissions"] == {"contents": "read"}

    job = doc["jobs"]["test-and-deploy"]
    assert job["environment"] == "${{ inputs.env }}"
    assert job["concurrency"] == {
        "group": "deploy-${{ inputs.env }}",
        "cancel-in-progress": False,
    }

    run_blocks = "\n".join(s.get("run", "") for s in job["steps"])
    assert "pip install -r requirements-dev.txt" in run_blocks
    assert "pytest tests/ -v" in run_blocks
    assert "cd api" not in run_blocks
    assert "zip -r function.zip api" in run_blocks
    assert "import api.db, api.backend_source" in run_blocks
    assert "*.env*" in run_blocks
    assert "*__pycache__*" in run_blocks
    assert "pip install -t" not in run_blocks
    assert "--target" not in run_blocks
    assert "aws lambda update-function-configuration" in run_blocks
    assert "api.backend_source.process_activities" in run_blocks
    assert "aws lambda update-function-code" in run_blocks
    assert "--publish" in run_blocks
    assert "function-updated-v2" in run_blocks
    assert "aws lambda invoke" in run_blocks
    assert "FunctionError" in run_blocks
    assert "204" in run_blocks


def test_deploy_pre_and_prod_workflows_delegate_to_reusable_workflow():
    """Verify deploy-pre.yaml and deploy-prod.yaml delegate cleanly to _deploy-lambda.yaml."""
    expected = [
        (DEPLOY_PRE_PATH, "pre", "deploy-pre", "ClubCounterAPI-PRE"),
        (DEPLOY_PROD_PATH, "main", "deploy-prod", "ClubCounterAPI-PROD"),
    ]
    for path, branch, job_id, function_name in expected:
        doc = _load_yaml(path)
        triggers = _get_triggers(doc)
        assert doc["permissions"] == {"contents": "read"}
        assert triggers["push"]["branches"] == [branch]
        push_paths = triggers["push"]["paths"]
        assert "api/**" in push_paths
        assert path.replace("\\", "/") in push_paths
        assert ".github/workflows/_deploy-lambda.yaml" in push_paths
        assert "requirements-dev.txt" in push_paths
        assert "workflow_dispatch" in triggers

        job = doc["jobs"][job_id]
        assert job["uses"] == "./.github/workflows/_deploy-lambda.yaml"
        assert job["secrets"] == "inherit"
        assert job["with"] == {
            "env": branch if branch == "pre" else "prod",
            "function_name": function_name,
            "aws_region": "eu-north-1",
        }


# ---------------------------------------------------------------------------
# .github/workflows/seed-pre.yaml (Manual-Only PRE Demo Data Seeder)
# ---------------------------------------------------------------------------

def test_seed_pre_workflow_is_manual_only_and_serialized():
    """Verify seed-pre.yaml runs only on workflow_dispatch (no push trigger) with concurrency lock."""
    doc = _load_yaml(SEED_PRE_PATH)
    triggers = _get_triggers(doc)
    assert set(triggers.keys()) == {"workflow_dispatch"}
    assert triggers["workflow_dispatch"]["inputs"]["reset"]["type"] == "boolean"
    assert doc["permissions"] == {"contents": "read"}

    job = doc["jobs"]["seed-pre-demo-data"]
    assert job["environment"] == "pre"
    assert job["concurrency"] == {"group": "seed-pre", "cancel-in-progress": False}

    run_blocks = "\n".join(s.get("run", "") for s in job["steps"])
    assert "pip install -r requirements-dev.txt" in run_blocks
    assert "python scripts/seed_demo_data.py --env pre" in run_blocks


def test_backend_source_has_no_sys_modules_shim_or_flask_dev_server():
    """Verify api/backend_source.py omits sys.modules hacks and Flask runner, extracted to scripts/dev_server.py."""
    from scripts.dev_server import resolve_server_config

    backend_source = _read_file(os.path.join("api", "backend_source.py"))
    assert "sys.modules" not in backend_source
    assert "flask" not in backend_source.lower()
    assert 'if __name__ == "__main__":' not in backend_source

    assert resolve_server_config({}) == ("127.0.0.1", 5000, False)


# ---------------------------------------------------------------------------
# README.md Documentation & Secret Hygiene
# ---------------------------------------------------------------------------

def test_readme_documents_branch_protection_vercel_aws_and_demo_playbook():
    """Verify README.md documents branch protection, Vercel env vars, AWS provisioning, and demo scripts."""
    content = _read_file(README_PATH)
    assert "main" in content
    assert "ci-qa" in content
    assert "branch protection" in content.lower() or "protected" in content.lower()
    assert "api.backend_source.process_activities" in content
    assert "scripts/dev_server.py" in content

    assert "Vercel" in content
    assert "PRE" in content
    assert "PROD" in content
    assert "API_SIGNING_SECRET" in content
    assert "VITE_API_SIGNING_SECRET" not in content

    for resource in (
        "ATHLETES_PRE",
        "ACTIVITIES_PRE",
        "ATHLETES_PROD",
        "ACTIVITIES_PROD",
        "ClubCounterAPI-PRE",
        "ClubCounterAPI-PROD",
        "eu-north-1",
    ):
        assert resource in content, f"README.md missing documentation for {resource}"

    assert "seed_demo_data.py" in content
    assert "simulate_webhook.py" in content


def test_repo_secret_hygiene():
    """Verify tracked Bruno/env files contain no committed credentials or live secret values."""
    assert not os.path.exists(os.path.join("bruno", "Intervals post act.bru"))
    assert not os.path.exists(os.path.join("frontend", ".env.development"))
    assert not os.path.exists(os.path.join("frontend", ".env.production"))

    pre_bru = _read_file(os.path.join("bruno", "environments", "PRE.bru"))
    assert "vars:secret" in pre_bru
    assert "webhookSecret" in pre_bru
    assert "apiKey" in pre_bru
    assert "https://<pre-lambda-url>.lambda-url.eu-north-1.on.aws" in pre_bru

    env_example = _read_file(os.path.join("frontend", ".env.example"))
    for key in ("API_KEY", "API_SIGNING_SECRET"):
        lines = [ln.strip() for ln in env_example.splitlines() if ln.strip().startswith(f"{key}=")]
        assert lines == [f"{key}="], f"Expected {key}= to have an empty placeholder in .env.example"

    gitignore = _read_file(".gitignore")
    assert ".env.*" in gitignore
    assert "!.env.example" in gitignore
