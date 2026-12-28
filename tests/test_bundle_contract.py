"""Static checks on the bundle and notebooks (no workspace needed)."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PACKAGES = {"credit_pd", "claims_glm", "capital_sim", "underwriting_agent"}


def _bundle() -> tuple[dict, list[tuple[Path, dict]]]:
    """The root config and every resource file the default bundle includes."""
    root = yaml.safe_load((ROOT / "databricks.yml").read_text())
    paths = sorted({p for pattern in root["include"] for p in ROOT.glob(pattern)})
    resources = [(p, yaml.safe_load(p.read_text())) for p in paths]
    return root, resources


# Optional extras: kept in the repository, left out of the default bundle (docs/configuration.md).
OPTIONAL_RESOURCES = {"ledger.yml"}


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


def test_default_bundle_leaves_out_the_lakebase_ledger():
    root, resources = _bundle()
    included = {p.name for p, _ in resources}
    present = {p.name for p in (ROOT / "resources").glob("*.yml")}
    assert OPTIONAL_RESOURCES <= present, "keep the optional resource files"
    assert included == present - OPTIONAL_RESOURCES
    assert not any("postgres_projects" in d.get("resources", {}) for _, d in resources)
    # Without the ledger project the parse job must not try to reach one.
    assert root["variables"]["framework_ledger"]["default"] == ""
    config = (ROOT / "docs" / "configuration.md").read_text()
    assert "resources/ledger.yml" in config and "include" in config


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
    # Essentials only: the samples are opt-in (README), so their job exists but is not chained.
    assert chained == ["mrm_setup", "mrm_refresh", "mrm_validate"]
    assert all(c in jobs for c in chained)
    assert "sample_models" in jobs
    assert [t.get("depends_on", [{}])[0].get("task_key") for t in install] == [
        None, "setup", "refresh"]
    readme = (ROOT / "README.md").read_text()
    assert "bundle run sample_models" in readme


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


def _app_queries() -> dict[str, str]:
    """The SQL constants in apps/mrm/mrm_app/queries.py, read statically (no Flask import)."""
    tree = ast.parse((ROOT / "apps" / "mrm" / "mrm_app" / "queries.py").read_text())
    ns: dict = {}
    exec(compile(tree, "queries.py", "exec"), ns)  # noqa: S102 # trusted repo file, constants only
    return {k: v for k, v in ns.items() if k.isupper() and isinstance(v, str) and k != "ALL"}


def test_app_queries_have_no_literal_schema():
    queries = _app_queries()
    assert queries, "no SQL constants found"
    tableless = {"WHOAMI", "IS_GROUP_MEMBER"}  # current_user() / group membership: no table
    for name, text in queries.items():
        if name in tableless:
            assert "FROM" not in text.upper(), name
            continue
        refs = re.findall(r"\b(?:FROM|JOIN|INSERT\s+INTO|UPDATE)\s+(\S+)", text, flags=re.IGNORECASE)
        refs += re.findall(r"\bSCHEMA\s+EXTENDED\s+(\S+)", text, flags=re.IGNORECASE)
        refs = [r for r in refs if not r.startswith("(")]  # derived table: its FROM is checked
        assert refs, name
        assert all(r.startswith("IDENTIFIER(") for r in refs), (name, refs)
        # The configured evidence_packs source is a bound three-part name (contract 0.3, 3.3).
        assert (":catalog" in text and ":schema" in text) or (
            refs == ["IDENTIFIER(:evidence_packs)"]), name
        assert "{" not in text and "%s" not in text, f"{name} looks interpolated"


def test_app_resource_is_bundle_wired():
    app = yaml.safe_load((ROOT / "resources" / "app.yml").read_text())["resources"]["apps"]["mrm_registry"]
    assert app["name"] == "mrm-registry-${bundle.target}"
    assert app["source_code_path"] == "../apps/mrm"
    assert (ROOT / "apps" / "mrm" / "requirements.txt").is_file()
    assert app["config"]["command"][:2] == ["gunicorn", "mrm_app.wsgi:app"]
    env = {e["name"]: e for e in app["config"]["env"]}
    assert env["MRM_CATALOG"]["value"] == "${var.catalog}"
    assert env["MRM_REGISTRY_SCHEMA"]["value"] == "${var.registry_schema}"
    assert env["DATABRICKS_WAREHOUSE_ID"]["value_from"] == "sql-warehouse"
    assert "DATABRICKS_GENIE_SPACE_ID" not in env
    assert "MRM_API_DOCS" not in env  # the API description is off in a deployed app by default
    assert [r["name"] for r in app["resources"]] == ["sql-warehouse"]
    assert env["MRM_LLM_ENDPOINT"]["value"] == "${var.llm_endpoint}"
    # On-behalf-of-user: SQL for registry reads, Genie for Ask MRM, serving for on-demand
    # pre-validation, files for guideline page images (citation highlighting).
    assert app["user_api_scopes"] == ["sql", "postgres", "iam.current-user:read", "dashboards.genie", "serving.serving-endpoints",
                                      "files.files"]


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


# AI is an optional extra: no model endpoint unless one is set, and every caller stops first.
_CODE = ("src", "apps", "agents", "scripts", "notebooks", "resources")


def test_ai_is_off_by_default_and_no_code_names_a_model():
    root, _ = _bundle()
    assert root["variables"]["llm_endpoint"]["default"] == ""
    for top in _CODE:
        for f in (ROOT / top).rglob("*"):
            if f.suffix in {".py", ".sh", ".yml", ".yaml", ".js", ".toml"} and f.is_file():
                assert "databricks-claude" not in f.read_text(), f"{f} names a default model"


def test_every_notebook_model_caller_requires_the_endpoint_first():
    for nb in sorted((ROOT / "notebooks").glob("*.py")):
        text = nb.read_text()
        if "settings.llm_endpoint" not in text:
            continue
        assert "require_llm_endpoint(settings.llm_endpoint)" in text, nb.name
        guard = text.index("require_llm_endpoint(settings.llm_endpoint)")
        first_use = min(text.index(m) for m in ("query_endpoint(", "/serving-endpoints/")
                        if m in text)
        assert guard < first_use, nb.name


# Decision history is append-only (Delta delta.appendOnly), and no code path rewrites it.
DECISION_TABLES = ("signoff_decisions", "signoff_conditions", "signoff_conditions_met",
                   "signoff_submissions", "control_attestations")
_APPEND_ONLY = "TBLPROPERTIES ('delta.appendOnly' = 'true')"
_REWRITE = re.compile(r"^\s*(?:UPDATE|DELETE\s+FROM|MERGE\s+INTO|TRUNCATE(?:\s+TABLE)?)\s+(\S+)",
                      re.IGNORECASE | re.MULTILINE)


def test_decision_tables_are_append_only_in_the_ddl():
    from osfi_mrm.config import Settings
    from osfi_mrm.registry.setup import APP_WRITE_TABLES, setup_statements

    stmts = setup_statements(Settings("c", "r", "s", (), ""), None)
    for t in DECISION_TABLES:
        create = next(x for x in stmts if x.startswith(f"CREATE TABLE IF NOT EXISTS c.r.{t} ("))
        assert create.rstrip().endswith(_APPEND_ONLY), t
        # Re-asserted on upgrade: CREATE TABLE IF NOT EXISTS keeps an existing table's properties.
        assert f"ALTER TABLE c.r.{t} SET {_APPEND_ONLY}" in stmts, t
    assert set(DECISION_TABLES) == set(APP_WRITE_TABLES)


def _string_literals(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node.value
        elif isinstance(node, ast.JoinedStr):
            yield ast.unparse(node)


def test_no_code_path_updates_deletes_or_merges_decision_history():
    for top in ("src", "apps", "notebooks", "samples", "scripts", "agents"):
        for py in (ROOT / top).rglob("*.py"):
            for text in _string_literals(ast.parse(py.read_text())):
                for target in _REWRITE.findall(text):
                    assert not any(t in target for t in DECISION_TABLES), f"{py}: {target}"
    # The Lakebase sync names its tables dynamically: it exports and imports by INSERT only.
    sync = (ROOT / "apps" / "mrm" / "mrm_app" / "lakebase_sync.py").read_text()
    assert "MERGE" not in sync and "UPDATE {}" not in sync and "UPDATE SET" not in sync


def test_prod_jobs_run_as_a_named_service_principal():
    root, resources = _bundle()
    # No value until one is given: a prod deploy stops with "no value assigned to required
    # variable run_as_service_principal". Dev runs as the deployer and never reads it.
    var = root["variables"]["run_as_service_principal"]
    assert "default" not in var and "service principal" in var["description"]
    assert root["targets"]["dev"]["variables"]["run_as_service_principal"]
    assert "resources" not in root["targets"]["dev"]
    # Per job, not bundle-wide: the CLI refuses a bundle run_as other than the deployer for
    # apps and dashboards.
    assert "run_as" not in root and "run_as" not in root["targets"]["prod"]
    jobs = {k for _, d in resources for k in d.get("resources", {}).get("jobs", {})}
    prod = root["targets"]["prod"]["resources"]["jobs"]
    assert set(prod) == jobs
    for name, job in prod.items():
        assert job == {"run_as": {"service_principal_name": "${var.run_as_service_principal}"}}, name
    for _, d in resources:
        for name, job in d.get("resources", {}).get("jobs", {}).items():
            assert "run_as" not in job, name
    config = (ROOT / "docs" / "configuration.md").read_text()
    assert "run_as_service_principal" in config and "## Run as" in config


def test_every_condition_reader_uses_the_one_first_valid_mark_met_rule():
    from mrm_app import queries
    from mrm_app.lakebase_sync import OWNED

    from osfi_mrm.registry.ops import first_met_sql, signoff_status_view_ddl

    app_rule = first_met_sql("IDENTIFIER(:catalog || '.' || :schema || '.signoff_conditions_met')")
    for name in ("MODEL_CONDITIONS", "CONDITION_ITEM"):
        text = getattr(queries, name)
        assert app_rule in text, name
        assert "c.met_" not in text, name  # legacy values are backfilled as events by setup
    assert first_met_sql("c.r.signoff_conditions_met") in signoff_status_view_ddl("c", "r")
    # Events are keyed by operation, never by condition, in both stores.
    assert OWNED["signoff_conditions_met"] == "met_op_id"
