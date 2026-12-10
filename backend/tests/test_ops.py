"""Guards for everything around the code: backup, health probe, configuration docs and the Docker packaging."""
import ast
import http.server
import os
import re
import shutil
import socket
import sqlite3
import threading
from datetime import datetime
from pathlib import Path

import pytest
import yaml

from app.db.database import Database
from app.db.repositories import LeadRepository
from scripts.backup_db import backup_database
from scripts.healthcheck import is_healthy

ROOT = Path(__file__).resolve().parents[2]            # the repository root (parent of backend/ and frontend/)
BACKEND = ROOT / "backend"


# ---------------------------------------------------------------- backup
def seeded_db(tmp_path):
    db = Database(tmp_path / "live" / "app.db"); db.migrate()
    LeadRepository(db).upsert_for_conversation("c1", name="Asha", email="a@x.com", phone=None, service_id=None,
                                               requirement="school app", consent_statement="agreed", now="2026-12-08T10:00:00+05:30")
    return db


def test_backup_is_a_complete_consistent_copy_including_uncheckpointed_wal_data(tmp_path):
    db = seeded_db(tmp_path)
    hold = sqlite3.connect(db._path)                       # an open reader keeps the WAL from being checkpointed away
    hold.execute("SELECT * FROM leads").fetchall()
    target = backup_database(db._path, tmp_path / "bk", datetime(2026, 12, 8, 10, 0, 0))
    hold.close()
    copy = sqlite3.connect(target)
    assert copy.execute("SELECT name, email FROM leads").fetchall() == [("Asha", "a@x.com")]
    assert copy.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    copy.close()


def test_backup_file_is_private_to_its_owner(tmp_path):
    target = backup_database(seeded_db(tmp_path)._path, tmp_path / "bk")
    if os.name == "posix":
        assert (target.stat().st_mode & 0o777) == 0o600     # it contains personal data


def test_two_backups_in_the_same_second_never_overwrite_each_other(tmp_path):
    db, when = seeded_db(tmp_path), datetime(2026, 12, 8, 10, 0, 0)
    a = backup_database(db._path, tmp_path / "bk", when)
    b = backup_database(db._path, tmp_path / "bk", when)
    assert a != b and a.exists() and b.exists()


def test_only_the_newest_backups_are_kept(tmp_path):
    db = seeded_db(tmp_path)
    made = [backup_database(db._path, tmp_path / "bk", datetime(2026, 12, d, 10, 0, 0), keep=3) for d in range(1, 8)]
    left = sorted(p.name for p in (tmp_path / "bk").glob("app-*.db"))
    assert left == [p.name for p in made[-3:]]


def test_keep_zero_keeps_everything(tmp_path):
    db = seeded_db(tmp_path)
    for d in range(1, 6):
        backup_database(db._path, tmp_path / "bk", datetime(2026, 12, d, 10, 0, 0), keep=0)
    assert len(list((tmp_path / "bk").glob("app-*.db"))) == 5


def test_a_missing_database_is_an_error_not_a_silently_created_empty_one(tmp_path):
    with pytest.raises(FileNotFoundError):
        backup_database(tmp_path / "nope.db", tmp_path / "bk")
    assert not (tmp_path / "nope.db").exists() and not list((tmp_path / "bk").glob("*.db"))


def test_a_corrupt_source_fails_and_leaves_no_partial_backup(tmp_path):
    bad = tmp_path / "bad.db"; bad.write_bytes(b"not a database" * 200)
    with pytest.raises(sqlite3.DatabaseError):
        backup_database(bad, tmp_path / "bk")
    assert list((tmp_path / "bk").glob("app-*.db")) == []


# ---------------------------------------------------------------- health probe
def serve(status):
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(status); self.end_headers(); self.wfile.write(b"x")
        def log_message(self, *a): pass
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/ready"


def test_healthy_only_for_a_2xx_answer():
    ok, url_ok = serve(200)
    bad, url_bad = serve(503)
    missing, url_missing = serve(404)
    try:
        assert is_healthy(url_ok) is True
        assert is_healthy(url_bad) is False and is_healthy(url_missing) is False
    finally:
        for s in (ok, bad, missing): s.shutdown()


def test_nothing_listening_is_unhealthy_not_a_crash():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); free = s.getsockname()[1]
    assert is_healthy(f"http://127.0.0.1:{free}/ready", timeout=1) is False


def test_a_server_that_accepts_but_never_answers_times_out():
    with socket.socket() as srv:
        srv.bind(("127.0.0.1", 0)); srv.listen(1)
        assert is_healthy(f"http://127.0.0.1:{srv.getsockname()[1]}/ready", timeout=0.5) is False


# ---------------------------------------------------------------- configuration documentation
def settings_fields():
    tree = ast.parse((BACKEND / "app/core/config.py").read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Settings")
    return {n.target.id.upper() for n in cls.body if isinstance(n, ast.AnnAssign)}


def env_example_names():
    text = (BACKEND / ".env.example").read_text(encoding="utf-8")
    return set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]+)=", text, re.M))


def test_every_setting_is_documented_in_env_example_and_nothing_stale_is():
    fields, documented = settings_fields(), env_example_names()
    assert fields - documented == set(), f"undocumented settings: {sorted(fields - documented)}"
    assert documented - fields == set(), f"stale entries in .env.example: {sorted(documented - fields)}"


def test_env_example_contains_no_real_secrets():
    text = (BACKEND / ".env.example").read_text(encoding="utf-8")
    for name in ("LLM_API_KEY", "ADMIN_API_KEY"):
        assert re.search(rf"^#?\s*{name}=\s*$", text, re.M), f"{name} must be left blank in the example"
    assert not re.search(r"(gsk_|AIza|sk-)[A-Za-z0-9_-]{10,}", text)


def test_required_settings_have_no_default_so_a_missing_key_fails_loudly():
    tree = ast.parse((BACKEND / "app/core/config.py").read_text(encoding="utf-8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "Settings")
    required = {n.target.id for n in cls.body if isinstance(n, ast.AnnAssign) and n.value is None}
    assert required == {"llm_api_key", "llm_base_url", "llm_model"}


# ---------------------------------------------------------------- requirements
def test_runtime_requirements_are_bounded_and_contain_no_test_tools():
    lines = [l.strip() for l in (BACKEND / "requirements.txt").read_text().splitlines() if l.strip() and not l.startswith("#")]
    for line in lines:
        name = re.split(r"[=<>\[]", line)[0].lower()
        assert name in {"tzdata"} or re.search(r"(==|<)", line), f"unbounded dependency: {line}"
        assert name not in {"pytest", "pytest-asyncio", "playwright"}, f"test tool in runtime requirements: {line}"
    dev = (BACKEND / "requirements-dev.txt").read_text()
    assert "-r requirements.txt" in dev and "pytest" in dev


# ---------------------------------------------------------------- Docker packaging
DOCKERFILE = (ROOT / "Dockerfile").read_text(encoding="utf-8")


def _instructions(text):
    """Dockerfile instructions with backslash line-continuations joined, as Docker reads them."""
    out, current = [], ""
    for raw in text.splitlines():
        line = raw.strip()
        if not current and (not line or line.startswith("#")):
            continue
        current += (" " if current else "") + line.rstrip("\\").strip()
        if not line.endswith("\\"):
            out.append(current); current = ""
    return out


DOCKER_LINES = _instructions(DOCKERFILE)


def test_container_runs_as_a_non_root_user_and_never_switches_back():
    users = [l.split()[1] for l in DOCKER_LINES if l.startswith("USER ")]
    assert users and users[-1] not in ("root", "0") and "root" not in users


def test_container_has_a_healthcheck_that_uses_the_readiness_endpoint():
    health = " ".join(l for l in DOCKER_LINES if "healthcheck.py" in l or l.startswith("HEALTHCHECK"))
    assert "HEALTHCHECK" in DOCKERFILE and "/ready" in health and "scripts/healthcheck.py" in health


def test_secrets_are_never_baked_into_the_image():
    forbidden = re.compile(r"(LLM_API_KEY|ADMIN_API_KEY)\s*=\s*\S", re.I)
    assert not forbidden.search(DOCKERFILE)
    for line in DOCKER_LINES:
        if line.startswith(("COPY", "ADD")):
            assert ".env" not in line.replace(".env.example", "") and not re.search(r"(COPY|ADD)\s+\.\s", line), line


def test_safe_runtime_defaults():
    env = " ".join(l for l in DOCKER_LINES if l.startswith("ENV") or l.startswith("DATABASE_PATH") or l.startswith("ENABLE") or l.startswith("ESTIMATOR"))
    assert "ENABLE_DOCS=false" in env and "ESTIMATOR_ENABLED=false" in env
    assert re.search(r"DATABASE_PATH=/var/lib/\S+", env), "database must live on a volume outside the code directory"
    cmd = next(l for l in DOCKER_LINES if l.startswith("CMD"))
    assert '"--workers", "1"' in cmd, "SQLite and in-memory rate limits need exactly one worker"
    assert "--no-proxy-headers" in cmd, "client IPs must come from the app's own TRUSTED_PROXY_COUNT logic"


def _ignore_regex(pattern):
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i): out += "(?:.*/)?"; i += 3
        elif pattern[i] == "*": out += "[^/]*"; i += 1
        elif pattern[i] == "?": out += "[^/]"; i += 1
        else: out += re.escape(pattern[i]); i += 1
    return re.compile(out)


def is_ignored(rel, patterns):
    parts = rel.split("/")
    return any(_ignore_regex(p).fullmatch("/".join(parts[:i])) for p in patterns for i in range(1, len(parts) + 1))


def simulate_build(dest_root: Path, root: Path = ROOT):
    """Run the Dockerfile's WORKDIR/COPY steps against a repo tree (read-only), honouring .dockerignore."""
    patterns = [l.strip() for l in (root / ".dockerignore").read_text().splitlines() if l.strip() and not l.startswith("#")]
    workdir = Path("/")
    for line in DOCKER_LINES:
        if line.startswith("WORKDIR"):
            workdir = Path(line.split()[1])
        elif line.startswith("COPY") and "--from" not in line:
            *sources, dest = [t for t in line.split()[1:] if not t.startswith("--")]
            dest_path = dest_root / (Path(dest).relative_to("/") if dest.startswith("/") else (workdir / dest).relative_to("/"))
            for src in sources:
                src_path = root / src
                assert src_path.exists(), f"COPY source does not exist: {src}"
                files = [p for p in src_path.rglob("*") if p.is_file()] if src_path.is_dir() else [src_path]
                for f in files:
                    if is_ignored(f.relative_to(root).as_posix(), patterns):
                        continue
                    if src_path.is_dir():
                        target = dest_path / f.relative_to(src_path)
                    else:
                        target = dest_path / f.name if (dest.endswith("/") or dest in (".", "./")) else dest_path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy(f, target)


def clone_build_inputs(dst: Path) -> Path:
    """A throw-away copy of everything the Dockerfile reads. Tests plant fake secrets HERE, never in the real tree
    (the real backend/.env and backend/data/app.db hold a live API key and real leads)."""
    dst.mkdir(parents=True)
    for rel in ("Dockerfile", ".dockerignore", "backend/requirements.txt"):
        (dst / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / rel, dst / rel)
    skip = shutil.ignore_patterns("__pycache__", "*.pyc", "*.db", "*.db-wal", "*.db-shm", ".env")
    for rel in ("backend/app", "backend/data", "backend/scripts", "frontend/public"):
        shutil.copytree(ROOT / rel, dst / rel, ignore=skip)
    return dst


def test_simulated_image_contains_everything_the_app_needs_at_the_paths_the_code_expects(tmp_path):
    simulate_build(tmp_path)
    app_root = tmp_path / "app" / "backend"                       # WORKDIR; BASE_DIR in config.py resolves to this
    assert (app_root / "app" / "main.py").is_file()
    assert (app_root / "scripts" / "healthcheck.py").is_file()
    assert (app_root / "data" / "pricing.yaml").is_file()
    assert len(list((app_root / "data" / "knowledge").glob("*.md"))) >= 15, "knowledge base missing from the image"
    assert (tmp_path / "app" / "frontend" / "public" / "index.html").is_file(), "UI must sit at BASE_DIR/../frontend/public"
    assert (app_root / "requirements.txt").is_file()


def test_simulated_image_actually_loads_its_own_knowledge_and_pricing(tmp_path):
    from app.knowledge.loader import load_knowledge
    from app.services.pricing_config import load_pricing_config
    simulate_build(tmp_path)
    app_root = tmp_path / "app" / "backend"
    assert len(load_knowledge(app_root / "data" / "knowledge")) >= 15
    assert load_pricing_config(app_root / "data" / "pricing.yaml").is_sample is True


def test_simulated_image_leaves_out_secrets_and_local_state(tmp_path):
    clone = clone_build_inputs(tmp_path / "repo")
    (clone / "backend/app/.env").write_text("LLM_API_KEY=should-never-ship")      # planted inside a COPIED folder,
    (clone / "backend/app/__pycache__").mkdir()                                  # so only .dockerignore can stop them
    (clone / "backend/app/__pycache__/x.pyc").write_bytes(b"x")
    simulate_build(tmp_path / "image", root=clone)
    shipped = {p.relative_to(tmp_path / "image").as_posix() for p in (tmp_path / "image").rglob("*") if p.is_file()}
    assert shipped, "the simulated image is empty"
    assert not any(Path(s).name == ".env" for s in shipped), shipped
    assert not any("__pycache__" in s or "/tests/" in s or "/evals/" in s for s in shipped), shipped


def test_these_tests_never_modify_the_real_repository(tmp_path):
    before = sorted((p, p.stat().st_size) for p in BACKEND.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    clone_build_inputs(tmp_path / "repo")
    simulate_build(tmp_path / "image")
    after = sorted((p, p.stat().st_size) for p in BACKEND.rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    assert before == after


def test_dockerignore_does_not_swallow_the_knowledge_base():
    patterns = [l.strip() for l in (ROOT / ".dockerignore").read_text().splitlines() if l.strip() and not l.startswith("#")]
    assert not is_ignored("backend/data/knowledge/contact-details.md", patterns)
    assert not is_ignored("backend/data/pricing.yaml", patterns)
    assert is_ignored("backend/.env", patterns) and is_ignored(".env", patterns)
    for local_state in ("backend/data/app.db", "backend/data/app.db-wal", "backend/data/app.db-shm"):
        assert is_ignored(local_state, patterns), f"{local_state} (personal data) must never enter the image"


def test_ignore_matcher_behaves_like_dockerignore():
    pats = ["**/.env", "backend/tests", "*.md", "**/__pycache__"]
    assert is_ignored("backend/.env", pats) and is_ignored("backend/tests/test_x.py", pats)
    assert is_ignored("README.md", pats) and not is_ignored("docs/README.md", pats)     # *.md is root-level only
    assert is_ignored("backend/app/__pycache__/x.pyc", pats) and not is_ignored("backend/app/main.py", pats)


# ---------------------------------------------------------------- compose + CI + git hygiene
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text(encoding="utf-8"))


def test_compose_runs_the_image_with_a_persistent_volume_and_safe_ports():
    svc = COMPOSE["services"]["assistant"]
    assert svc["build"] == "." and svc["env_file"] == "./backend/.env"
    assert any(v.endswith(":/var/lib/shellsort") for v in svc["volumes"]) and "shellsort-data" in COMPOSE["volumes"]
    assert svc["environment"]["DATABASE_PATH"].startswith("/var/lib/shellsort/")
    assert all(p.startswith("127.0.0.1:") or p.startswith("8000") for p in svc["ports"])
    assert svc["ports"][0].startswith("127.0.0.1:"), "default must not expose the app to the whole network"
    assert int(str(svc["stop_grace_period"]).rstrip("s")) >= 20, "must outlast uvicorn's graceful shutdown"


def test_compose_contains_no_inline_secrets():
    env = COMPOSE["services"]["assistant"].get("environment", {})
    for key, value in env.items():
        if re.search(r"KEY|SECRET|TOKEN|PASSWORD", key, re.I):
            assert not value, f"secret {key} must come from backend/.env, not the compose file"


def test_ci_runs_both_test_suites_and_builds_the_image():
    ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    jobs = ci["jobs"]
    assert {"backend", "frontend", "image"} <= set(jobs)
    runs = lambda job: " ".join(str(s.get("run", "")) for s in jobs[job]["steps"])
    assert "pytest" in runs("backend") and "npm test" in runs("frontend") and "docker build" in runs("image")
    assert set(jobs["image"]["needs"]) == {"backend", "frontend"}


def test_git_ignores_secrets_and_local_databases_but_keeps_the_env_example():
    text = (ROOT / ".gitignore").read_text()
    assert re.search(r"^\.env$", text, re.M) and "*.db" in text.replace("backend/data/*.db", "*.db")
    assert "!.env.example" in text or "!backend/.env.example" in text