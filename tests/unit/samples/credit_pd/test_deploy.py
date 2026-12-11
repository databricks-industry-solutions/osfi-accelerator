from unittest.mock import MagicMock

from credit_pd.deploy import endpoint_name, ensure_endpoint
from databricks.sdk.errors import NotFound
from databricks.sdk.service.serving import EndpointStateConfigUpdate


def test_endpoint_name_is_deterministic_and_valid():
    assert endpoint_name("my_cat", "mrm_samples") == "mrm-pd-my-cat-mrm-samples"
    long = endpoint_name("c" * 80, "s")
    assert len(long) <= 63 and not long.endswith("-")
    assert endpoint_name("Cat_A", "S") == "mrm-pd-cat-a-s"


def test_ensure_endpoint_creates_when_absent_then_sets_gateway():
    w = MagicMock()
    w.serving_endpoints.get.side_effect = NotFound("missing")
    ensure_endpoint(w, "ep", "c.s.m", 3, "c", "s")
    kwargs = w.serving_endpoints.create_and_wait.call_args.kwargs
    entity = kwargs["config"].served_entities[0]
    assert (entity.entity_name, entity.entity_version) == ("c.s.m", "3")
    assert entity.scale_to_zero_enabled is True
    w.serving_endpoints.update_config_and_wait.assert_not_called()
    gw = w.serving_endpoints.put_ai_gateway.call_args.kwargs["inference_table_config"]
    assert (gw.catalog_name, gw.schema_name, gw.table_name_prefix) == ("c", "s", "pd_inference")


def test_ensure_endpoint_updates_when_present():
    w = MagicMock()
    ensure_endpoint(w, "ep", "c.s.m", "4", "c", "s")
    kwargs = w.serving_endpoints.update_config_and_wait.call_args.kwargs
    assert kwargs["served_entities"][0].entity_version == "4"
    w.serving_endpoints.create_and_wait.assert_not_called()
    w.serving_endpoints.put_ai_gateway.assert_called_once()


def test_separate_lifecycle_endpoint_keeps_its_own_inference_log():
    w = MagicMock()
    ensure_endpoint(w, "lifecycle", "c.s.pd_lifecycle", "2", "c", "s",
                    inference_prefix="lifecycle_inference")
    config = w.serving_endpoints.put_ai_gateway.call_args.kwargs["inference_table_config"]
    assert config.table_name_prefix == "lifecycle_inference"


def test_ensure_endpoint_waits_for_in_progress_update_before_updating():
    w = MagicMock()
    w.serving_endpoints.get.return_value.state.config_update = EndpointStateConfigUpdate.IN_PROGRESS
    calls = []
    w.serving_endpoints.wait_get_serving_endpoint_not_updating.side_effect = (
        lambda *a, **k: calls.append("wait"))
    w.serving_endpoints.update_config_and_wait.side_effect = lambda **k: calls.append("update")
    ensure_endpoint(w, "ep", "c.s.m", "5", "c", "s")
    assert calls == ["wait", "update"]
    assert w.serving_endpoints.wait_get_serving_endpoint_not_updating.call_args.args == ("ep",)


def test_ensure_endpoint_does_not_wait_when_not_updating():
    w = MagicMock()
    w.serving_endpoints.get.return_value.state.config_update = EndpointStateConfigUpdate.NOT_UPDATING
    ensure_endpoint(w, "ep", "c.s.m", "5", "c", "s")
    w.serving_endpoints.wait_get_serving_endpoint_not_updating.assert_not_called()
    w.serving_endpoints.update_config_and_wait.assert_called_once()
