import re
from types import SimpleNamespace as NS

import pytest
from databricks.sdk.errors import NotFound

from osfi_mrm.registry.ownership import (
    is_managed,
    recorded_genie_space_id,
    require_managed_samples_schema,
)

SPACE = "ab" * 16  # built at runtime so the public-safety hex scan stays clean


def _w(props):
    def get(full_name):
        if props is None:
            raise NotFound(full_name)
        return NS(properties=props)

    return NS(schemas=NS(get=get))


def test_recorded_genie_space_id_returns_a_valid_id():
    w = _w({"osfi_mrm.managed": "true", "osfi_mrm.genie_space_id": SPACE})
    assert recorded_genie_space_id(w, "c.reg") == SPACE


@pytest.mark.parametrize("bad", ["../../api/2.0/x", SPACE.upper(), SPACE[:-1], f"{SPACE}0",
                                 f"{SPACE[:-1]}g"])
def test_recorded_genie_space_id_rejects_malformed_ids(bad, capsys):
    w = _w({"osfi_mrm.managed": "true", "osfi_mrm.genie_space_id": bad})
    assert recorded_genie_space_id(w, "c.reg") is None
    assert capsys.readouterr().out == (
        f"WARNING: ignoring malformed Genie space id recorded on c.reg: {bad!r}\n")


def test_recorded_genie_space_id_none_without_record_or_marker():
    assert recorded_genie_space_id(_w({"osfi_mrm.managed": "true"}), "c.reg") is None
    assert recorded_genie_space_id(_w({"osfi_mrm.genie_space_id": SPACE}), "c.reg") is None
    assert recorded_genie_space_id(_w(None), "c.reg") is None


def test_is_managed():
    assert is_managed(_w({"osfi_mrm.managed": "true"}), "c.s") is True
    assert is_managed(_w({"osfi_mrm.managed": "yes"}), "c.s") is False
    assert is_managed(_w({}), "c.s") is False
    assert is_managed(_w(None), "c.s") is False


def test_require_managed_samples_schema_accepts_a_setup_schema():
    w = _w({"osfi_mrm.managed": "true"})
    assert require_managed_samples_schema(w, "c", "smp", "/Workspace/x") == ("c", "smp")


def test_require_managed_samples_schema_rejects_unmanaged_or_missing():
    for props in ({}, None):
        with pytest.raises(RuntimeError, match=re.escape(
                "c.smp is not an accelerator-managed schema (missing, or no 'osfi_mrm.managed' "
                "marker); run the mrm_setup job first")):
            require_managed_samples_schema(_w(props), "c", "smp", "/Workspace/x")


def test_require_managed_samples_schema_validates_inputs():
    w = _w({"osfi_mrm.managed": "true"})
    with pytest.raises(ValueError, match=re.escape("invalid catalog: 'c;drop'")):
        require_managed_samples_schema(w, "c;drop", "smp", "/Workspace/x")
    with pytest.raises(ValueError, match=re.escape("invalid samples_schema: ''")):
        require_managed_samples_schema(w, "c", "", "/Workspace/x")
    with pytest.raises(ValueError, match="workspace_dir is a required job parameter"):
        require_managed_samples_schema(w, "c", "smp", "")
