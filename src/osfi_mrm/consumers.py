"""Who uses each model (E-23 3.6 decommission; 1.1 stakeholders), from native system tables.

The refresh job's ``model_consumers`` task rebuilds ``model_consumers`` from three sources, over
the last ``WINDOW_DAYS`` days:

* **endpoint callers**: ``system.serving.endpoint_usage`` joined to ``served_entities``;
* **table readers**: ``system.access.table_lineage`` reads of the model's inference table and of
  the tables it declares in ``mrm_output_tables`` (excluding the registry's own reads);
* **share recipients**: Delta Sharing recipients of a share that contains one of those tables.

For every decommissioned model still in use, one Databricks SQL alert per model emails its users
(the consumer identities that are email addresses) while the use continues ("alerting all relevant
stakeholders", "monitoring downstream effects").
"""

from __future__ import annotations

from datetime import UTC, datetime

from osfi_mrm.config import Settings

WINDOW_DAYS = 90
NOTICE_PREFIX = "MRM decommission notice"


def usage_sql(settings: Settings) -> str:
    inv = settings.table("model_inventory")
    return f"""
SELECT i.model_key, 'endpoint_caller' AS consumer_type, u.requester AS consumer,
       i.endpoint_name AS via, count(*) AS events, max(u.request_time) AS last_seen
FROM system.serving.endpoint_usage u
JOIN system.serving.served_entities se ON se.served_entity_id = u.served_entity_id
JOIN {inv} i ON i.endpoint_name = se.endpoint_name
WHERE u.request_time >= current_date() - INTERVAL {WINDOW_DAYS} DAYS AND u.requester IS NOT NULL
GROUP BY ALL
UNION ALL
SELECT o.model_key, 'table_reader', coalesce(l.created_by, 'unknown'),
       concat(o.t, coalesce(concat(' via ', l.entity_type), '')), count(*), max(l.event_time)
FROM system.access.table_lineage l
JOIN (SELECT model_key, trim(t) AS t
      FROM {inv} LATERAL VIEW explode(array_compact(concat(array(inference_table),
           coalesce(split(details:output_tables::string, ','), array())))) x AS t) o
  ON l.source_table_full_name = o.t
WHERE l.event_date >= current_date() - INTERVAL {WINDOW_DAYS} DAYS
  AND coalesce(l.target_table_schema, '') <> '{settings.registry_schema}'
GROUP BY ALL
"""


def share_rows(w, outputs: dict[str, str], checked_at: str) -> list[dict]:
    """Recipients of shares that contain a model's output table. *outputs* maps table -> model."""
    rows = []
    for share in w.shares.list_shares():
        try:
            info = w.shares.get(share.name, include_shared_data=True)
            tables = {o.name for o in (info.objects or [])}
            hits = [t for t in tables if t in outputs]
            if not hits:
                continue
            perms = w.shares.share_permissions(share.name).privilege_assignments or []
        except Exception:  # noqa: BLE001, S112 - a share we cannot read is not evidence
            continue
        for t in hits:
            for p in perms:
                rows.append({"model_key": outputs[t], "consumer_type": "share_recipient",
                             "consumer": p.principal, "via": f"{t} via share {share.name}",
                             "events": None, "last_seen": None})
    return rows


def notice_spec(settings: Settings, model_key: str, since: str, emails: list[str],
                warehouse_id: str):
    from osfi_mrm.appetite.run import alert_spec

    spec = alert_spec(settings, warehouse_id, emails)
    key = model_key.replace("'", "")
    spec.display_name = f"{NOTICE_PREFIX}: {key}"
    spec.query_text = (f"SELECT count(*) AS uses FROM {settings.table('model_consumers')} "
                       f"WHERE model_key = '{key}' AND last_seen >= '{since}'")
    spec.custom_description = (f"{key} was decommissioned on {since} (OSFI E-23 3.6) and is still "
                               "in use. Move to its replacement or contact the model owner.")
    spec.evaluation.source.name = "uses"
    return spec


def run_consumers(spark, w, settings: Settings, warehouse_id: str | None = None) -> dict:
    from pyspark.sql.types import LongType, StringType, StructField, StructType, TimestampType

    from osfi_mrm.harvest.write import _ts

    checked_at = datetime.now(UTC).isoformat()
    try:
        rows = [r.asDict() for r in spark.sql(usage_sql(settings)).collect()]
    except Exception as e:  # noqa: BLE001 - system tables need access; report, don't fail
        print(f"WARNING: system tables not readable ({type(e).__name__}); no usage consumers")
        rows = []
    inv = [r.asDict() for r in spark.sql(
        f"SELECT model_key, inference_table, owner, details:output_tables::string AS outputs, "
        f"details:status::string AS status, details:decommissioned_on::string AS decom "
        f"FROM {settings.table('model_inventory')}").collect()]
    outputs = {}
    for m in inv:
        for t in [m.get("inference_table"), *((m.get("outputs") or "").split(","))]:
            if t and t.strip():
                outputs[t.strip()] = m["model_key"]
    if w is not None:
        rows += share_rows(w, outputs, checked_at)
    schema = StructType([StructField(n, StringType()) for n in
                         ("model_key", "consumer_type", "consumer", "via")]
                        + [StructField("events", LongType()), StructField("last_seen", TimestampType()),
                           StructField("checked_at", TimestampType())])
    data = [{**r, "last_seen": r.get("last_seen"), "checked_at": _ts(checked_at)} for r in rows]
    spark.createDataFrame(data, schema=schema).write.mode("overwrite").option(
        "overwriteSchema", "true").saveAsTable(settings.table("model_consumers"))

    notices = 0
    if w is not None and warehouse_id:
        for m in inv:
            if m.get("status") != "decommissioned":
                continue
            users = sorted({r["consumer"] for r in rows if r["model_key"] == m["model_key"]
                            and r.get("consumer") and "@" in r["consumer"]}
                           | ({m["owner"]} if m.get("owner") and "@" in m["owner"] else set()))
            if not users:
                continue
            spec = notice_spec(settings, m["model_key"], m.get("decom") or checked_at[:10],
                               users, warehouse_id)
            from osfi_mrm.appetite.run import _find_alert

            existing = _find_alert(w, spec.display_name)
            if existing is None:
                w.alerts_v2.create_alert(spec)
            else:
                w.alerts_v2.update_alert(existing.id, spec, update_mask=(
                    "query_text,warehouse_id,evaluation,schedule,custom_description"))
            notices += 1
    return {"consumers": len(rows), "notices": notices}
