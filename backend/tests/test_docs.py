"""The README and demo script make specific claims. These tests stop them drifting away from the code."""
import importlib.util
import re
from pathlib import Path

from evals.scenarios import SCENARIOS
from tests.test_ops import settings_fields

ROOT = Path(__file__).resolve().parents[2]
README = (ROOT / "README.md").read_text(encoding="utf-8")
DEMO = (ROOT / "docs" / "DEMO.md").read_text(encoding="utf-8")


def test_files_the_docs_point_to_exist():
    for rel in ("backend/.env.example", "backend/requirements-dev.txt", "docs/DEMO.md", "docker-compose.yml",
                "frontend/tests/e2e/run.py", "frontend/public/js/config.js", "backend/data/pricing.yaml",
                ".github/workflows/ci.yml"):
        assert (ROOT / rel).exists(), f"docs mention {rel} but it does not exist"


def test_python_modules_the_docs_run_exist():
    for module in re.findall(r"python -m ([\w.]+)", README):
        assert importlib.util.find_spec(module), f"README runs `python -m {module}` but it is not importable"


def test_endpoints_the_docs_mention_exist_in_the_routes():
    routes = (ROOT / "backend/app/api/routes.py").read_text(encoding="utf-8")
    for path in set(re.findall(r"/(?:api/admin/leads|api/chat|ready|health)\b", README + DEMO)):
        assert path in routes, f"docs mention {path} but no route defines it"


def test_every_setting_the_readme_names_really_exists():
    # inline code like `ESTIMATOR_ENABLED` or `HSTS_ENABLED=true` that looks like an environment variable
    named = set(re.findall(r"`([A-Z][A-Z0-9]*_[A-Z0-9_]+)(?:=[^`]*)?`", README))
    unknown = named - settings_fields()
    assert not unknown, f"README names settings that do not exist: {sorted(unknown)}"
    assert {"ESTIMATOR_ENABLED", "ADMIN_API_KEY", "RETENTION_DAYS"} <= named      # sanity: the pattern really finds them


def test_the_number_of_automated_checks_quoted_in_the_demo_is_current():
    quoted = {int(n) for n in re.findall(r"(\d+) automated behaviou?r checks", DEMO)}
    assert quoted == {len(SCENARIOS)}, f"demo says {quoted} but there are {len(SCENARIOS)} scenarios"


def test_the_demo_flow_only_relies_on_tools_the_agent_has():
    for tool in ("estimate_scope", "capture_lead", "request_consultation", "search_knowledge", "list_services"):
        assert tool in README, f"README should describe the {tool} tool"