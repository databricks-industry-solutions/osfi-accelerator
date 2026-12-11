"""Idempotent write layer for the MRM registry.

``write_records`` persists a batch of harvest results into the three registry
Delta tables.  Idempotency is achieved by deleting all existing rows for the
``model_key`` values in the batch (one DELETE per table, keys bound as an array) before
inserting the new rows.

VARIANT column strategy
-----------------------
``model_inventory.details`` is declared as ``VARIANT`` in the DDL.  Spark
DataFrames cannot natively express the VARIANT type, so the write path:

1. Builds a DataFrame that holds the 17 scalar/array columns **plus** a
   ``details_json STRING`` column (``json.dumps`` of the ``details`` dict).
2. Registers that DataFrame as a temp view (``_mrm_inv_tmp``).
3. Issues ``INSERT INTO … SELECT <17 cols>, parse_json(details_json) FROM
   _mrm_inv_tmp`` so the ``details`` column lands as native VARIANT.

The ``parse_json`` function is confirmed supported on the Serverless Starter
Warehouse (see research doc §F).

Imports
-------
- Standard library: ``json``
- Spark/pyspark types are imported **lazily inside the function** so this
  module can be imported without a running Spark runtime (ruff / py_compile
  safe).
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime


def _ts(value):
    """ISO-8601 string → aware ``datetime`` (or ``None``) for TIMESTAMP columns."""
    return datetime.fromisoformat(value) if value else None

def _delete_keys(spark, table: str, keys: list[str]) -> None:
    """Delete every row of *table* for *keys* in ONE statement, the keys bound as an array.

    ``spark.sql(args=...)`` wraps each value in ``lit()``, and ``lit(list)`` builds an
    ``array(...)`` of literals (pyspark >= 3.4, classic and Spark Connect), which Spark
    accepts as a named parameter. Nothing is issued for an empty key list.
    """
    if keys:
        spark.sql(f"DELETE FROM {table} WHERE array_contains(:model_keys, model_key)",
                  args={"model_keys": list(keys)})


# Column order matches the DDL in ``schema.registry_ddl`` (excluding details).
_INV_SCALAR_COLS = (
    "model_key",
    "catalog",
    "schema",
    "use_case",
    "registered_model_name",
    "model_version",
    "champion_version",
    "model_type",
    "owner",
    "experiment_id",
    "run_id",
    "endpoint_name",
    "inference_table",
    "monitor_tables",
    "uc_functions",
    "registration_status",
    "harvested_at",
)


def write_records(
    spark,
    catalog: str,
    registry_schema: str,
    records: list[dict],
) -> None:
    """Write a batch of harvest records to the MRM registry tables idempotently.

    For each ``model_key`` present in *records*, existing rows in all three
    tables (``model_inventory``, ``lineage_edges``, ``monitoring_snapshots``)
    are deleted before the new rows are inserted.  This makes the function
    safe to re-run without duplicating data.

    Parameters
    ----------
    spark:
        Active ``SparkSession``.
    catalog:
        Unity Catalog catalog name.
    registry_schema:
        Schema (database) that holds the three registry tables.
    records:
        List of ``{"inventory": dict, "edges": list[dict], "snapshots":
        list[dict]}`` dicts as returned by ``harvest_target``.

    Notes
    -----
    Empty *records* lists are handled gracefully (early return).  Empty
    ``edges`` / ``snapshots`` sub-lists skip their insert while still
    executing the idempotent delete.
    """
    if not records:
        return

    # Lazy pyspark import — keeps the module importable without a Spark runtime.
    from pyspark.sql.types import (
        ArrayType,
        DoubleType,
        StringType,
        StructField,
        StructType,
        TimestampType,
    )

    cat_reg = f"{catalog}.{registry_schema}"

    # -------------------------------------------------------------------
    # 1. Collect all model_keys in this batch
    # -------------------------------------------------------------------
    all_keys: list[str] = [r["inventory"]["model_key"] for r in records]

    # -------------------------------------------------------------------
    # 2. Delete existing rows for all three tables (idempotency). Keys come
    #    from model names and experiment paths, so they are bound, never
    #    interpolated into the SQL text.
    # -------------------------------------------------------------------
    for table in ("model_inventory", "lineage_edges", "monitoring_snapshots"):
        _delete_keys(spark, f"{cat_reg}.{table}", all_keys)
    _write_documentation(spark, cat_reg, all_keys,
                         [r["documentation"] for r in records if r.get("documentation")])

    # -------------------------------------------------------------------
    # 3a. model_inventory — VARIANT details via parse_json
    # -------------------------------------------------------------------
    inv_rows: list[dict] = []
    for r in records:
        row = dict(r["inventory"])
        row["details_json"] = json.dumps(row.pop("details") or {})
        row["harvested_at"] = _ts(row.get("harvested_at"))
        inv_rows.append(row)

    # Explicit schema avoids NullType inference for ARRAY<STRING> columns
    # when all records in the batch happen to have None for those columns.
    ordered_schema = StructType([
        StructField("model_key", StringType(), True),
        StructField("catalog", StringType(), True),
        StructField("schema", StringType(), True),
        StructField("use_case", StringType(), True),
        StructField("registered_model_name", StringType(), True),
        StructField("model_version", StringType(), True),
        StructField("champion_version", StringType(), True),
        StructField("model_type", StringType(), True),
        StructField("owner", StringType(), True),
        StructField("experiment_id", StringType(), True),
        StructField("run_id", StringType(), True),
        StructField("endpoint_name", StringType(), True),
        StructField("inference_table", StringType(), True),
        StructField("monitor_tables", ArrayType(StringType()), True),
        StructField("uc_functions", ArrayType(StringType()), True),
        StructField("registration_status", StringType(), True),
        StructField("harvested_at", TimestampType(), True),
        StructField("details_json", StringType(), True),
    ])
    inv_df = spark.createDataFrame(inv_rows, schema=ordered_schema)
    inv_df.createOrReplaceTempView("_mrm_inv_tmp")

    # Backtick-quote column names in the INSERT SELECT because `schema` is a
    # reserved word in SQL; quoting all cols is safe and consistent.
    scalar_cols_sql = ", ".join(f"`{c}`" for c in _INV_SCALAR_COLS)
    spark.sql(f"""
        INSERT INTO {cat_reg}.model_inventory
        SELECT
            {scalar_cols_sql},
            parse_json(`details_json`)
        FROM _mrm_inv_tmp
    """)

    # -------------------------------------------------------------------
    # 3b. lineage_edges — explicit schema (TIMESTAMP harvested_at)
    # -------------------------------------------------------------------
    edge_rows: list[dict] = [dict(edge) for r in records for edge in r["edges"]]
    if edge_rows:
        for e in edge_rows:
            e["harvested_at"] = _ts(e.get("harvested_at"))
        edges_schema = StructType([
            StructField("model_key", StringType(), True),
            StructField("edge_type", StringType(), True),
            StructField("target", StringType(), True),
            StructField("provenance", StringType(), True),
            StructField("context", StringType(), True),
            StructField("harvested_at", TimestampType(), True),
        ])
        edges_df = spark.createDataFrame(edge_rows, schema=edges_schema)
        edges_df.write.mode("append").saveAsTable(f"{cat_reg}.lineage_edges")

    # -------------------------------------------------------------------
    # 3c. monitoring_snapshots — explicit schema (None windows would infer
    # NullType; harvested_at/window_* are TIMESTAMP columns)
    # -------------------------------------------------------------------
    snap_rows: list[dict] = [dict(snap) for r in records for snap in r["snapshots"]]
    if snap_rows:
        for s in snap_rows:
            s["window_start"] = _ts(s.get("window_start"))
            s["window_end"] = _ts(s.get("window_end"))
            s["harvested_at"] = _ts(s.get("harvested_at"))
        snaps_schema = StructType([
            StructField("model_key", StringType(), True),
            StructField("source", StringType(), True),
            StructField("metric_name", StringType(), True),
            StructField("metric_value", DoubleType(), True),
            StructField("window_start", TimestampType(), True),
            StructField("window_end", TimestampType(), True),
            StructField("harvested_at", TimestampType(), True),
        ])
        snaps_df = spark.createDataFrame(snap_rows, schema=snaps_schema)
        snaps_df.write.mode("append").saveAsTable(f"{cat_reg}.monitoring_snapshots")


def write_gap_findings(
    spark,
    catalog: str,
    registry_schema: str,
    findings: list[dict],
    analyzed_at: str,
    delete_keys: list[str] | None = None,
) -> None:
    """Write gap-analysis findings to ``gap_findings`` idempotently.

    Existing rows are deleted before insert. The delete scope is *delete_keys*
    when supplied — pass the full set of analyzed model_keys so a model that has
    CLOSED all its gaps (no findings this run) has its stale rows cleared — else
    it falls back to the distinct ``model_key`` values present in *findings*.
    Safe to re-run without duplicating data.

    Parameters
    ----------
    spark:
        Active ``SparkSession``.
    catalog:
        Unity Catalog catalog name.
    registry_schema:
        Schema (database) that holds the ``gap_findings`` table.
    findings:
        List of finding dicts as returned by ``analyze_model`` (keys:
        ``model_key``, ``dimension``, ``severity``, ``message``, ``detail``, ``rule_id``,
        ``guideline``, ``requirement``).
    analyzed_at:
        ISO-8601 UTC timestamp string for the analysis run (added to every row
        as the ``analyzed_at`` column).
    delete_keys:
        The model_key universe to clear before insert (pass ALL analyzed keys so
        a model that resolved every gap loses its stale rows). When ``None``,
        the delete scope falls back to the distinct keys present in *findings*.

    Notes
    -----
    When both *findings* and *delete_keys* are empty there is nothing to do.
    When *delete_keys* is given but *findings* is empty, stale rows for those
    keys are still cleared (a model whose gaps were all resolved).
    """
    cat_reg = f"{catalog}.{registry_schema}"

    # -------------------------------------------------------------------
    # 1. Determine the delete scope: the analyzed key universe if supplied
    #    (clears resolved-gap rows), else the keys present in this batch.
    # -------------------------------------------------------------------
    clear_keys: list[str] = (
        list(delete_keys)
        if delete_keys is not None
        else list(dict.fromkeys(f["model_key"] for f in findings))
    )
    _delete_keys(spark, f"{cat_reg}.gap_findings", clear_keys)

    if not findings:
        return

    # Lazy pyspark import — keeps the module importable without a Spark runtime.
    from pyspark.sql.types import (
        StringType,
        StructField,
        StructType,
        TimestampType,
    )

    # -------------------------------------------------------------------
    # 2. Build rows — attach analyzed_at TIMESTAMP via _ts helper
    # -------------------------------------------------------------------
    ts = _ts(analyzed_at)
    rows: list[dict] = []
    for f in findings:
        row = dict(f)
        row["analyzed_at"] = ts
        rows.append(row)

    gap_schema = StructType([
        StructField("model_key", StringType(), True),
        StructField("dimension", StringType(), True),
        StructField("severity", StringType(), True),
        StructField("message", StringType(), True),
        StructField("detail", StringType(), True),
        StructField("analyzed_at", TimestampType(), True),
        StructField("rule_id", StringType(), True),
        StructField("guideline", StringType(), True),
        StructField("requirement", StringType(), True),
    ])
    gap_df = spark.createDataFrame(rows, schema=gap_schema)
    # mergeSchema adds rule_id / guideline / requirement to a registry created before rule packs.
    (gap_df.write.mode("append").option("mergeSchema", "true")
     .saveAsTable(f"{cat_reg}.gap_findings"))


def write_rule_catalog(spark, catalog: str, registry_schema: str, rows: list[dict],
                       loaded_at: str) -> None:
    """Replace ``rule_catalog`` with the rules of the packs evaluated this run."""
    from pyspark.sql.types import ArrayType, StringType, StructField, StructType, TimestampType

    names = ("pack", "pack_version", "guideline", "rule_id", "dimension", "requirement",
             "requirement_title", "title", "status", "severities", "citation", "source",
             "controls")
    arrays = ("severities", "controls")
    schema = StructType(
        [StructField(n, ArrayType(StringType()) if n in arrays else StringType(), True)
         for n in names]
        + [StructField("loaded_at", TimestampType(), True)]
    )
    ts = _ts(loaded_at)
    data = [{**{n: r.get(n) for n in names}, "loaded_at": ts} for r in rows]
    df = spark.createDataFrame(data, schema=schema)
    df.write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(
        f"{catalog}.{registry_schema}.rule_catalog")


def write_tier_policy(spark, catalog: str, registry_schema: str, rows: list[dict],
                      loaded_at: str) -> None:
    """Replace ``tier_policy`` with the risk-tier policy of the packs evaluated this run."""
    from pyspark.sql.types import (
        ArrayType,
        IntegerType,
        StringType,
        StructField,
        StructType,
        TimestampType,
    )

    names = ("pack", "pack_version", "guideline", "tier", "review_interval_days",
             "approver_group", "reviewer_group", "description", "required_documentation",
             "security_attestation")
    types = {"review_interval_days": IntegerType(), "required_documentation": ArrayType(StringType())}
    schema = StructType(
        [StructField(n, types.get(n, StringType()), True) for n in names]
        + [StructField("loaded_at", TimestampType(), True)])
    ts = _ts(loaded_at)
    df = spark.createDataFrame([{**{n: r.get(n) for n in names}, "loaded_at": ts} for r in rows],
                               schema=schema)
    df.write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(
        f"{catalog}.{registry_schema}.tier_policy")


def write_rule_candidates(spark, catalog: str, registry_schema: str, rows: list[dict]) -> None:
    """Atomically refresh drafts while preserving concurrent human review decisions."""
    if not rows:
        return
    from pyspark.sql.types import (
        ArrayType,
        IntegerType,
        LongType,
        StringType,
        StructField,
        StructType,
        TimestampType,
    )

    table = f"{catalog}.{registry_schema}.rule_candidates"
    s = StringType()
    schema = StructType([
        StructField("candidate_id", s), StructField("pack", s), StructField("guideline", s),
        StructField("section", s), StructField("element_ids", ArrayType(LongType())),
        StructField("rule_id", s), StructField("rule_json", s), StructField("status", s),
        StructField("validation_errors", ArrayType(s)), StructField("dry_run_hits", IntegerType()),
        StructField("proposed_by", s), StructField("proposed_at", TimestampType()),
        StructField("reviewed_by", s), StructField("reviewed_at", TimestampType()),
    ])
    # The same proposal can occur twice in a batch. MERGE requires one source per key.
    unique = {}
    for row in rows:
        if row.get("status") != "proposed" or row.get("reviewed_by") is not None or \
                row.get("reviewed_at") is not None:
            raise ValueError("Proposal writes may only contain unreviewed drafts")
        unique[row["candidate_id"]] = row
    view = f"_mrm_candidates_{uuid.uuid4().hex}"
    spark.createDataFrame(list(unique.values()), schema=schema).createOrReplaceTempView(view)
    try:
        # Delta evaluates the status predicate inside the transaction, so a proposal rerun
        # cannot erase an acceptance that committed after proposal generation began.
        spark.sql(
            f"MERGE INTO {table} AS target USING {view} AS source "
            "ON target.candidate_id = source.candidate_id "
            "WHEN MATCHED AND target.status = 'proposed' THEN UPDATE SET * "
            "WHEN NOT MATCHED THEN INSERT *"
        )
    finally:
        spark.catalog.dropTempView(view)


def write_prevalidation(spark, catalog: str, registry_schema: str, run: dict,
                        findings: list[dict]) -> None:
    """Append one pre-validation run and its findings (history is kept; the
    ``prevalidation_latest`` view picks the newest successful run)."""
    from pyspark.sql.types import (
        ArrayType,
        BooleanType,
        IntegerType,
        LongType,
        StringType,
        StructField,
        StructType,
        TimestampType,
    )

    s, ts = StringType(), TimestampType()
    r = f"{catalog}.{registry_schema}"
    run_schema = StructType([
        StructField(n, ArrayType(s) if n == "domains" else s)
        for n in ("run_id", "model_key", "model_version", "guideline", "endpoint", "status",
                  "error", "domains", "verdict_counts", "summary", "notes")
    ] + [StructField("started_at", ts), StructField("finished_at", ts)])
    spark.createDataFrame([run], schema=run_schema).write.mode("append").saveAsTable(
        f"{r}.prevalidation_runs")
    if not findings:
        return
    types = {"section_id": IntegerType(), "element_ids": ArrayType(LongType()),
             "cited": BooleanType(), "assessed_at": ts}
    names = ("run_id", "model_key", "model_version", "guideline", "domain", "section_id",
             "section_title", "anchor", "requirement", "stage", "verdict", "evidence",
             "rationale", "next_step", "element_ids", "cited", "assessed_at")
    schema = StructType([StructField(n, types.get(n, s)) for n in names])
    spark.createDataFrame(findings, schema=schema).write.mode("append").saveAsTable(
        f"{r}.prevalidation_findings")



def _write_documentation(spark, cat_reg: str, keys: list[str], docs: list[dict]) -> None:
    """Replace ``model_documentation`` rows for *keys* (skipped, with a warning, on a registry
    created before the table existed: re-run setup)."""
    from osfi_mrm.harvest.documentation import COLUMNS, to_row

    if not docs:
        return
    table = f"{cat_reg}.model_documentation"
    if not spark.catalog.tableExists(table):
        print(f"WARNING: {table} does not exist; re-run setup to harvest model documentation")
        return
    _delete_keys(spark, table, keys)
    from pyspark.sql.types import StringType, StructField, StructType, TimestampType

    rows = []
    for d in docs:
        row = to_row(d)
        row["harvested_at"] = _ts(row.get("harvested_at"))
        rows.append(row)
    schema = StructType([StructField(c, TimestampType() if c == "harvested_at" else StringType())
                         for c in COLUMNS])
    spark.createDataFrame(rows, schema=schema).write.mode("append").saveAsTable(table)
