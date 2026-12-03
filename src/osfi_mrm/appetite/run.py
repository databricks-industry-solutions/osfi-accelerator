"""The refresh job's risk_appetite task: measure every limit, keep history, email on breach."""

from __future__ import annotations

from datetime import UTC, datetime

from osfi_mrm.appetite.limits import default_appetites, evaluate
from osfi_mrm.config import Settings

STATUS_COLUMNS = ("appetite", "appetite_version", "limit_id", "title", "statement_ref", "measure",
                  "operator", "threshold", "mode", "actual", "numerator", "denominator",
                  "headroom", "status", "breached_since", "evaluated_at")
ALERT_PREFIX = "MRM risk appetite breach"


def alert_spec(settings: Settings, warehouse_id: str, emails: list[str]):
    """The native SQL alert that emails *emails* when any appetite limit is breached."""
    from databricks.sdk.service.sql import (
        AlertV2,
        AlertV2Evaluation,
        AlertV2Notification,
        AlertV2Operand,
        AlertV2OperandColumn,
        AlertV2OperandValue,
        AlertV2Subscription,
        ComparisonOperator,
        CronSchedule,
    )

    return AlertV2(
        display_name=f"{ALERT_PREFIX} ({settings.registry})",
        query_text=(f"SELECT count(*) AS breached_limits FROM {settings.table('appetite_status')} "
                    "WHERE status = 'breach'"),
        warehouse_id=warehouse_id,
        custom_description=("A limit of the published model risk appetite is exceeded (OSFI E-23 "
                            "1.2, 2.2). Open the MRM app's Risk appetite page and record a "
                            "remediation plan."),
        evaluation=AlertV2Evaluation(
            source=AlertV2OperandColumn(name="breached_limits"),
            comparison_operator=ComparisonOperator.GREATER_THAN,
            threshold=AlertV2Operand(value=AlertV2OperandValue(double_value=0)),
            notification=AlertV2Notification(
                notify_on_ok=True,
                subscriptions=[AlertV2Subscription(user_email=e) for e in emails]),
        ),
        schedule=CronSchedule(quartz_cron_schedule="0 30 6 * * ?", timezone_id="UTC"),
    )


def parse_emails(raw: str | None) -> list[str]:
    out = []
    for e in (raw or "").replace(";", ",").split(","):
        e = e.strip()
        if e:
            if "@" not in e or " " in e or len(e) > 254:
                raise ValueError(f"not an email address: {e!r}")
            out.append(e)
    return out


def upsert_alert(w, settings: Settings, warehouse_id: str, emails: list[str]) -> str | None:
    """Create or update the breach alert (matched by display name). Returns its id."""
    spec = alert_spec(settings, warehouse_id, emails)
    existing = next((a for a in w.alerts_v2.list_alerts()
                     if getattr(a, "display_name", None) == spec.display_name
                     and not str(getattr(a, "lifecycle_state", "")).upper().endswith("DELETED")),
                    None)
    if existing is None:
        return w.alerts_v2.create_alert(spec).id
    w.alerts_v2.update_alert(existing.id, spec,
                             update_mask="query_text,warehouse_id,evaluation,schedule,"
                                         "custom_description")
    return existing.id


def run_appetite(spark, w, settings: Settings, warehouse_id: str | None = None,
                 emails: str | None = None) -> dict:
    from pyspark.sql.types import (
        BooleanType,
        DoubleType,
        LongType,
        StringType,
        StructField,
        StructType,
        TimestampType,
    )

    from osfi_mrm.harvest.write import _ts

    now = datetime.now(UTC).isoformat()
    facts = [r.asDict() for r in spark.table(settings.table("model_facts")).collect()]
    previous = {}
    if spark.catalog.tableExists(settings.table("appetite_status")):
        for r in spark.table(settings.table("appetite_status")).collect():
            d = r.asDict()
            if d.get("breached_since") is not None:
                d["breached_since"] = d["breached_since"].isoformat()
            previous[d["limit_id"]] = d
    status, scope = evaluate(default_appetites(), facts, previous, now)

    types = {"threshold": DoubleType(), "actual": DoubleType(), "headroom": DoubleType(),
             "numerator": LongType(), "denominator": LongType(),
             "breached_since": TimestampType(), "evaluated_at": TimestampType()}
    schema = StructType([StructField(c, types.get(c, StringType()), True) for c in STATUS_COLUMNS])
    rows = [{**r, "breached_since": _ts(r["breached_since"]) if r["breached_since"] else None,
             "evaluated_at": _ts(r["evaluated_at"])} for r in status]
    df = spark.createDataFrame(rows, schema=schema)
    df.write.mode("overwrite").option("overwriteSchema", "true").saveAsTable(
        settings.table("appetite_status"))
    scope_schema = StructType([StructField("limit_id", StringType()),
                               StructField("model_key", StringType()),
                               StructField("matches", BooleanType())])
    spark.createDataFrame(scope, schema=scope_schema).write.mode("overwrite").option(
        "overwriteSchema", "true").saveAsTable(settings.table("appetite_scope"))
    if spark.catalog.tableExists(settings.table("appetite_history")):
        spark.sql(
            f"INSERT INTO {settings.table('appetite_history')} "
            "SELECT evaluated_at, appetite, appetite_version, limit_id, title, statement_ref, "
            "measure, operator, threshold, mode, actual, numerator, denominator, headroom, "
            f"status, breached_since FROM {settings.table('appetite_status')}")
    alert_id = None
    recipients = parse_emails(emails)
    if recipients and warehouse_id and w is not None:
        alert_id = upsert_alert(w, settings, warehouse_id, recipients)
    return {"limits": len(status), "breached": sum(1 for r in status if r["status"] == "breach"),
            "alert_id": alert_id}
