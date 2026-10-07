"""Create a Data Profiling (inference-log) monitor on the unpacked inference table."""
from databricks.sdk import WorkspaceClient
from databricks.sdk.service.dataquality import (
    AggregationGranularity,
    DataProfilingConfig,
    InferenceLogConfig,
    InferenceProblemType,
    Monitor,
)


def create_inference_monitor(
    table_name: str,
    output_schema: str,
    prediction_col: str,
    timestamp_col: str,
    model_id_col: str,
    assets_dir: str,
    label_col: str | None = None,
    slicing_exprs: list[str] | None = None,
) -> Monitor:
    """Create an inference-log Data Profiling monitor on a Delta table.

    The table must have scalar DOUBLE prediction_col and TIMESTAMP timestamp_col
    columns (i.e. already unpacked from raw JSON).  The monitor writes its output
    to two metric tables in output_schema:
      <table_name>_profile_metrics
      <table_name>_drift_metrics

    Args:
        table_name:     Three-part UC table name being monitored.
        output_schema:  Three-part UC schema where metric tables are written.
        prediction_col: Column name of the scalar model prediction (DOUBLE).
        timestamp_col:  Column name of the request timestamp (TIMESTAMP).
        model_id_col:   Column name used to identify the model/entity version.
        assets_dir:     Required workspace path for auto-generated dashboard assets.
        label_col:      Optional ground-truth label column (omit when unavailable).
        slicing_exprs:  Optional SQL expressions for sub-population slicing.

    Returns:
        The created Monitor object (status may be PENDING/ACTIVE on return).
    """
    w = WorkspaceClient()

    table_info = w.tables.get(table_name)
    schema_info = w.schemas.get(output_schema)

    return w.data_quality.create_monitor(
        monitor=Monitor(
            object_type="table",
            object_id=table_info.table_id,
            data_profiling_config=DataProfilingConfig(
                assets_dir=assets_dir,
                output_schema_id=schema_info.schema_id,
                inference_log=InferenceLogConfig(
                    timestamp_column=timestamp_col,
                    granularities=[AggregationGranularity.AGGREGATION_GRANULARITY_1_DAY],
                    problem_type=InferenceProblemType.INFERENCE_PROBLEM_TYPE_CLASSIFICATION,
                    prediction_column=prediction_col,
                    model_id_column=model_id_col,
                    label_column=label_col,
                ),
                slicing_exprs=slicing_exprs,
            ),
        ),
    )


def create_monitor_tolerantly(create, what: str) -> str:
    """Run *create*; tolerate a monitor that already exists or a full monitor quota.

    Returns ``"created"``, ``"exists"`` (re-runs: it refreshes on its schedule) or ``"quota"``.
    The data-quality service caps monitors per metastore ("Cannot create Monitor because it
    exceeds the number of limit"); the SDK retries that 429 and then raises ``TimeoutError``
    chained to it. A sample without its monitor still installs, and the registry then reports
    the monitoring gap instead of the whole install failing.
    """
    try:
        create()
        return "created"
    except Exception as e:  # classified below; anything else is re-raised
        msg = f"{e} {e.__cause__ or ''}".lower()
        if "already exists" in msg:
            return "exists"
        if "exceeds the number of limit" in msg:
            print(f"WARNING: {what} monitor not created, the workspace monitor quota is full: {e.__cause__ or e}")
            return "quota"
        raise
