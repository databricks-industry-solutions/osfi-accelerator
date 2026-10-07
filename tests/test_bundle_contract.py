"""Static checks on the bundle and notebooks (no workspace needed)."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PACKAGES = {"credit_pd", "claims_glm", "capital_sim", "underwriting_agent"}


def _bundle() -> tuple[dict, list[tuple[Path, dict]]]:
    root = yaml.safe_load((ROOT / "databricks.yml").read_text())
    resources = [(p, yaml.safe_load(p.read_text())) for p in sorted((ROOT / "resources").glob("*.yml"))]
    return root, resources


def _walk(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k, v
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def test_catalog_is_required_and_targets_are_workspace_agnostic():
    root, _ = _bundle()
    assert "default" not in root["variables"]["catalog"]
    for name, target in root["targets"].items():
        ws = target.get("workspace", {})
        assert "host" not in ws and "profile" not in ws, name
    assert root["targets"]["dev"]["default"] is True


def test_every_variable_reference_is_declared():
    root, resources = _bundle()
    declared = set(root["variables"])
    text = (ROOT / "databricks.yml").read_text() + "".join(p.read_text() for p, _ in resources)
    used = set(re.findall(r"\$\{var\.([a-z_]+)", text))
    assert used <= declared, used - declared


def test_every_notebook_path_exists():
    _, resources = _bundle()
    for path, doc in resources:
        for key, value in _walk(doc):
            if key == "notebook_path":
                assert (path.parent / value).resolve().exists(), f"{path.name}: {value}"


def test_install_chains_existing_jobs_in_order():
    _, resources = _bundle()
    jobs = {k: v for _, d in resources for k, v in d.get("resources", {}).get("jobs", {}).items()}
    install = jobs["osfi_mrm_install"]["tasks"]
    chained = [re.search(r"resources\.jobs\.(\w+)\.id", t["run_job_task"]["job_id"]).group(1)
               for t in install]
    assert chained == ["mrm_setup", "sample_models", "mrm_refresh", "mrm_validate"]
    assert all(c in jobs for c in chained)


def test_refresh_is_scheduled_but_paused():
    _, resources = _bundle()
    jobs = {k: v for _, d in resources for k, v in d.get("resources", {}).get("jobs", {}).items()}
    sched = jobs["mrm_refresh"]["schedule"]
    assert sched["quartz_cron_expression"] == "${var.refresh_schedule}"
    assert sched["pause_status"] == "PAUSED"


def test_core_package_never_imports_samples():
    for py in (ROOT / "src" / "osfi_mrm").rglob("*.py"):
        tree = ast.parse(py.read_text())
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            assert not SAMPLE_PACKAGES.intersection(names), f"{py}: imports {names}"


def test_notebooks_are_narrated_and_have_no_widget_defaults():
    for nb in sorted((ROOT / "notebooks").glob("*.py")):
        lines = nb.read_text().splitlines()
        assert lines[0] == "# Databricks notebook source", nb.name
        assert lines[1].startswith("# MAGIC %md"), nb.name
        defaults = re.findall(r'dbutils\.widgets\.text\("\w+",\s*"([^"]+)"\)', nb.read_text())
        assert defaults == [], f"{nb.name} hardcodes widget defaults {defaults}"


def test_app_queries_have_no_literal_schema():
    for sql in sorted((ROOT / "apps" / "mrm-registry" / "config" / "queries").glob("*.sql")):
        text = sql.read_text()
        assert "-- @param catalog STRING" in text and "-- @param schema STRING" in text, sql.name
        froms = re.findall(r"\bFROM\s+(\S+)", text, flags=re.IGNORECASE)
        assert froms and all(f.startswith("IDENTIFIER(") for f in froms), (sql.name, froms)


def test_app_resource_is_bundle_wired():
    app = yaml.safe_load((ROOT / "resources" / "app.yml").read_text())["resources"]["apps"]["mrm_registry"]
    assert app["name"] == "mrm-registry-${bundle.target}"
    env = {e["name"]: e for e in app["config"]["env"]}
    assert env["MRM_CATALOG"]["value"] == "${var.catalog}"
    assert env["MRM_REGISTRY_SCHEMA"]["value"] == "${var.registry_schema}"
    assert "DATABRICKS_GENIE_SPACE_ID" not in env
    assert [r["name"] for r in app["resources"]] == ["sql-warehouse"]
    assert app["user_api_scopes"] == ["dashboards.genie"]


def test_setup_passes_app_principal():
    setup = yaml.safe_load((ROOT / "resources" / "setup.job.yml").read_text())
    task = setup["resources"]["jobs"]["mrm_setup"]["tasks"][0]
    params = task["notebook_task"]["base_parameters"]
    assert params["app_principal"] == "${resources.apps.mrm_registry.service_principal_client_id}"


def test_docs_reference_real_artifacts():
    readme = (ROOT / "README.md").read_text()
    root, resources = _bundle()
    runnable = {k for _, d in resources for kind in ("jobs", "apps")
                for k in d.get("resources", {}).get(kind, {})}
    for key in re.findall(r"bundle run (\w+)", readme):
        assert key in runnable, f"README runs unknown job or app {key}"
    for var in re.findall(r"--var (\w+)=", readme):
        assert var in root["variables"], f"README sets unknown variable {var}"
    for doc in ["architecture", "e23-mapping", "bring-your-own-models", "configuration"]:
        assert f"docs/{doc}.md" in readme and (ROOT / "docs" / f"{doc}.md").exists()
    for f in ["LICENSE.md", "NOTICE.md", "SECURITY.md", "CONTRIBUTING.md", "env.example",
              "scripts/cleanup.sh"]:
        assert (ROOT / f).exists(), f
    byo = (ROOT / "docs" / "bring-your-own-models.md").read_text()
    for key in ["mrm_in_scope", "mrm_exclude", "mrm_use_case", "mrm_owner", "mrm_risk_tier",
                "mrm_model_type", "mrm_schema", "mrm_monitored_tables"]:
        assert key in byo, key


def test_sample_notebooks_guard_ownership_before_writing():
    for nb in sorted((ROOT / "notebooks").glob("0[1-4]_sample_*.py")):
        cells = nb.read_text().split("# COMMAND ----------")
        first_code = cells[1]
        assert re.findall(r"^catalog, schema = (\w+)\(", first_code, flags=re.MULTILINE) == [
            "require_managed_samples_schema"], nb.name
        assert first_code.index("require_managed_samples_schema(\n") < first_code.index(
            "mkdirs(experiments)"), nb.name
