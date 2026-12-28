import pytest

from osfi_mrm.config import Scope, Settings, identifier, parse_scopes, require_llm_endpoint


def test_identifier_accepts_plain_names():
    assert identifier("mrm_registry", "schema") == "mrm_registry"
    assert identifier("_x9", "schema") == "_x9"


@pytest.mark.parametrize("bad", ["my-cat", "a;drop", "1abc", "", "a b", "a.b", "`x`", "abc\n"])
def test_identifier_rejects_unsafe_names(bad):
    with pytest.raises(ValueError, match="invalid catalog"):
        identifier(bad, "catalog")


def test_parse_scopes_mixed_dedup_ordered():
    scopes = parse_scopes(" cat_a , cat_b.sch1,cat_a,  cat_b.sch1 ")
    assert scopes == [Scope("cat_a", None), Scope("cat_b", "sch1")]
    assert [str(s) for s in scopes] == ["cat_a", "cat_b.sch1"]


def test_parse_scopes_rejects_three_parts_and_bad_names():
    with pytest.raises(ValueError):
        parse_scopes("a.b.c")
    with pytest.raises(ValueError):
        parse_scopes("ok, bad-name")


def test_parse_scopes_empty_is_empty_list():
    assert parse_scopes("") == []
    assert parse_scopes(" , ") == []


def test_scope_contains():
    assert Scope("c", None).contains("c", "anything")
    assert Scope("c", "s").contains("c", "s")
    assert not Scope("c", "s").contains("c", "other")
    assert not Scope("c", None).contains("d", "s")


class _Widgets:
    def __init__(self, values):
        self._v = values

    def get(self, name):
        if name not in self._v:
            raise Exception(f"InputWidgetNotDefined: {name}")  # noqa: TRY002
        return self._v[name]


class _DBUtils:
    def __init__(self, values):
        self.widgets = _Widgets(values)


def test_settings_from_widgets_defaults():
    s = Settings.from_widgets(_DBUtils({
        "catalog": "c1", "registry_schema": "", "samples_schema": "",
        "discovery_scopes": "", "llm_endpoint": "",
    }))
    assert (s.catalog, s.registry_schema, s.samples_schema) == ("c1", "mrm_registry", "mrm_samples")
    assert s.discovery_scopes == (Scope("c1", "mrm_samples"),)
    assert s.llm_endpoint == ""  # AI is off unless an endpoint is set
    assert s.registry == "c1.mrm_registry"
    assert s.samples == "c1.mrm_samples"
    assert s.table("gap_findings") == "c1.mrm_registry.gap_findings"


def test_settings_from_widgets_explicit_values():
    s = Settings.from_widgets(_DBUtils({
        "catalog": "c1", "registry_schema": "reg", "samples_schema": "smp",
        "discovery_scopes": "c1, c2.s2", "llm_endpoint": "my-llm",
    }))
    assert (s.registry_schema, s.samples_schema) == ("reg", "smp")
    assert s.discovery_scopes == (Scope("c1", None), Scope("c2", "s2"))
    assert s.llm_endpoint == "my-llm"


def test_settings_requires_catalog():
    with pytest.raises(ValueError, match="catalog is required"):
        Settings.from_widgets(_DBUtils({"catalog": ""}))


def test_settings_rejects_unsafe_schema():
    with pytest.raises(ValueError, match="invalid registry_schema"):
        Settings.from_widgets(_DBUtils({"catalog": "c1", "registry_schema": "x;drop"}))


def test_settings_missing_optional_widgets_use_defaults():
    s = Settings.from_widgets(_DBUtils({"catalog": "c1"}))
    assert (s.registry_schema, s.samples_schema) == ("mrm_registry", "mrm_samples")


def test_settings_evidence_packs_source_from_widgets():
    base = {"catalog": "c1", "registry_schema": "", "samples_schema": "", "discovery_scopes": "",
            "llm_endpoint": ""}
    s = Settings.from_widgets(_DBUtils({**base, "evidence_packs": ""}))
    assert s.evidence_packs == "c1.mrm_registry.evidence_packs" and s.evidence_packs_in_registry
    s = Settings.from_widgets(_DBUtils(base))  # an older job without the parameter
    assert s.evidence_packs == "c1.mrm_registry.evidence_packs"
    s = Settings.from_widgets(_DBUtils({**base, "evidence_packs": " pub.signoff.evidence_packs "}))
    assert s.evidence_packs == "pub.signoff.evidence_packs" and not s.evidence_packs_in_registry
    s = Settings.from_widgets(_DBUtils({**base, "evidence_packs": "c1.mrm_registry.evidence_packs"}))
    assert s.evidence_packs_in_registry


@pytest.mark.parametrize("bad", ["evidence_packs", "a.b", "a.b.c.d", "a.b-c.d", "a.b.`c`",
                                 "a.b.c;drop"])
def test_settings_evidence_packs_must_be_a_three_part_name(bad):
    base = {"catalog": "c1", "evidence_packs": bad}
    with pytest.raises(ValueError, match="evidence_packs"):
        Settings.from_widgets(_DBUtils(base))


def test_a_blank_llm_endpoint_fails_closed_before_any_model_call():
    from osfi_mrm.rules.candidates import query_endpoint

    with pytest.raises(ValueError, match="llm_endpoint is not set"):
        require_llm_endpoint("  ")
    assert require_llm_endpoint(" my-llm ") == "my-llm"

    class _NoCalls:
        @property
        def serving_endpoints(self):
            raise AssertionError("no model call when llm_endpoint is blank")

    with pytest.raises(ValueError, match="llm_endpoint is not set"):
        query_endpoint(_NoCalls(), "", [{"role": "user", "content": "x"}])
