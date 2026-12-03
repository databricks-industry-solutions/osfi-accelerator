from __future__ import annotations

from types import SimpleNamespace as N

from osfi_mrm.config import Settings
from osfi_mrm.consumers import notice_spec, share_rows, usage_sql

S = Settings("cat", "reg", "smp", (), "ep")


def test_usage_sql_reads_system_tables_and_excludes_the_registry():
    sql = usage_sql(S)
    for t in ("system.serving.endpoint_usage", "system.serving.served_entities",
              "system.access.table_lineage", "cat.reg.model_inventory"):
        assert t in sql
    assert "<> 'reg'" in sql and "output_tables" in sql


def test_share_rows_finds_recipients_of_output_tables():
    share = N(name="s1")
    w = N(shares=N(
        list_shares=lambda: [share],
        get=lambda name, include_shared_data=None: N(objects=[N(name="c.s.scores"), N(name="x")]),
        share_permissions=lambda name: N(privilege_assignments=[N(principal="partner-bank")])))
    rows = share_rows(w, {"c.s.scores": "c.s.m"}, "t")
    assert rows == [{"model_key": "c.s.m", "consumer_type": "share_recipient",
                     "consumer": "partner-bank", "via": "c.s.scores via share s1",
                     "events": None, "last_seen": None}]


def test_notice_alert_targets_the_model_and_its_users():
    spec = notice_spec(S, "cat.s.old", "2026-12-01", ["no-reply@databricks.com"], "wh")
    assert spec.display_name == "MRM decommission notice: cat.s.old"
    assert "model_key = 'cat.s.old'" in spec.query_text and "'2026-12-01'" in spec.query_text
    assert spec.evaluation.source.name == "uses"
    assert spec.evaluation.notification.subscriptions[0].user_email == "no-reply@databricks.com"
