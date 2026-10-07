"""Label-less output-distribution monitor (TimeSeries data-quality profile)."""
from databricks.sdk import WorkspaceClient


def create_output_monitor(outputs_table: str, output_schema: str, assets_dir: str):
    from databricks.sdk.service.dataquality import (
        AggregationGranularity,
        DataProfilingConfig,
        Monitor,
        TimeSeriesConfig,
    )

    w = WorkspaceClient()
    table_info = w.tables.get(outputs_table)
    schema_info = w.schemas.get(output_schema)
    return w.data_quality.create_monitor(
        monitor=Monitor(
            object_type="table",
            object_id=table_info.table_id,
            data_profiling_config=DataProfilingConfig(
                assets_dir=assets_dir,
                output_schema_id=schema_info.schema_id,
                time_series=TimeSeriesConfig(
                    timestamp_column="simulation_run_date",
                    granularities=[AggregationGranularity.AGGREGATION_GRANULARITY_1_DAY],
                ),
            ),
        )
    )
