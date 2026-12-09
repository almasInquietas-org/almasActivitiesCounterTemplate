"""
Validation tests for Antigravity workspace rule files under .agents/rules/.
"""
from pathlib import Path
import yaml

RULES_DIR = Path(".agents") / "rules"
VALID_TRIGGERS = {"always_on", "glob"}
MAX_RULE_BYTES = 24_000

EXPECTED_RULE_FILES = (
    "project-context.md",
    "token-hygiene.md",
    "backend-guardrails.md",
    "frontend-guardrails.md",
)


def _parse_rule_file(path: Path) -> tuple[dict, str]:
    """Parse YAML frontmatter and markdown body from an Antigravity rule file."""
    content = path.read_text(encoding="utf-8")
    lines = content.splitlines()
    assert lines and lines[0].strip() == "---", f"{path} must start with YAML frontmatter '---'"

    closing_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            closing_idx = idx
            break
    assert closing_idx is not None, f"{path} is missing closing YAML frontmatter '---'"

    raw_frontmatter = "\n".join(lines[1:closing_idx])
    frontmatter = yaml.safe_load(raw_frontmatter)
    assert isinstance(frontmatter, dict), f"{path} frontmatter must parse as a YAML mapping"

    body = "\n".join(lines[closing_idx + 1 :]).strip()
    return frontmatter, body


def _parse_globs(raw_globs: object) -> list[str]:
    """Normalize a rule file's globs field into a list of non-empty pattern strings."""
    if isinstance(raw_globs, str):
        return [part.strip() for part in raw_globs.split(",") if part.strip()]
    if isinstance(raw_globs, list):
        return [str(part).strip() for part in raw_globs if isinstance(part, str) and part.strip()]
    return []


def test_expected_agent_rule_files_exist():
    """Verify .agents/rules/ exists and contains the expected rule files."""
    assert RULES_DIR.is_dir(), f"Expected rules directory at {RULES_DIR}"
    for filename in EXPECTED_RULE_FILES:
        assert (RULES_DIR / filename).is_file(), f"Missing expected rule file: {RULES_DIR / filename}"


def test_all_agent_rules_have_valid_frontmatter_and_size():
    """Verify every .agents/rules/*.md file has valid trigger/description/globs and fits size cap."""
    rule_files = sorted(RULES_DIR.glob("*.md"))
    assert rule_files, f"No markdown rule files found in {RULES_DIR}"

    for rule_path in rule_files:
        assert rule_path.stat().st_size <= MAX_RULE_BYTES, (
            f"{rule_path} exceeds {MAX_RULE_BYTES} bytes"
        )

        frontmatter, body = _parse_rule_file(rule_path)
        trigger = frontmatter.get("trigger")
        assert trigger in VALID_TRIGGERS, f"{rule_path} has invalid trigger: {trigger!r}"

        description = frontmatter.get("description")
        assert isinstance(description, str) and description.strip(), (
            f"{rule_path} must define a non-empty string description"
        )
        assert body, f"{rule_path} must have a non-empty markdown body"

        if trigger == "glob":
            raw_globs = frontmatter.get("globs")
            if isinstance(raw_globs, str):
                segments = [seg.strip() for seg in raw_globs.split(",")]
                assert raw_globs.strip() and all(segments), (
                    f"{rule_path} has empty glob segment in {raw_globs!r}"
                )
            elif isinstance(raw_globs, list):
                assert raw_globs and all(isinstance(g, str) and g.strip() for g in raw_globs), (
                    f"{rule_path} has invalid globs list: {raw_globs!r}"
                )
            else:
                raise AssertionError(f"{rule_path} with trigger 'glob' must define globs")
        else:
            assert "globs" not in frontmatter, (
                f"{rule_path} with trigger 'always_on' must not define globs"
            )


def test_rule_triggers_and_globs_match_architecture():
    """Verify always_on vs path-scoped glob triggers align with repo layout."""
    for filename in ("project-context.md", "token-hygiene.md"):
        fm, _ = _parse_rule_file(RULES_DIR / filename)
        assert fm["trigger"] == "always_on", f"{filename} must use trigger: always_on"

    backend_fm, _ = _parse_rule_file(RULES_DIR / "backend-guardrails.md")
    assert backend_fm["trigger"] == "glob"
    backend_globs = _parse_globs(backend_fm.get("globs"))
    for expected in ("api/**/*.py", "tests/**/*.py", "scripts/**/*.py"):
        assert expected in backend_globs, f"Missing backend glob {expected!r} in {backend_globs}"

    frontend_fm, _ = _parse_rule_file(RULES_DIR / "frontend-guardrails.md")
    assert frontend_fm["trigger"] == "glob"
    frontend_globs = _parse_globs(frontend_fm.get("globs"))
    assert "frontend/**" in frontend_globs, f"Missing frontend glob 'frontend/**' in {frontend_globs}"


def test_project_context_has_no_stale_references():
    """Verify project-context.md does not retain obsolete pre-audit instructions."""
    content = (RULES_DIR / "project-context.md").read_text(encoding="utf-8")
    stale_tokens = (
        "MIGRATION_PLAN.md",
        "MIGRATION_STORIES.md",
        "Flat Imports Inside",
        "NEVER use `from api",
        "POST /auth/token",
    )
    for token in stale_tokens:
        assert token not in content, f"Stale reference {token!r} still present in project-context.md"
