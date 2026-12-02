from osfi_mrm import tags


def test_get_prefers_namespaced_then_plain():
    assert tags.get({"mrm_use_case": "a", "use_case": "b"}, "use_case") == "a"
    assert tags.get({"use_case": "b"}, "use_case") == "b"
    assert tags.get({"mrm_use_case": "", "use_case": "b"}, "use_case") == "b"
    assert tags.get({}, "use_case") is None
    assert tags.get(None, "use_case") is None


def test_first_walks_dicts_in_order():
    assert tags.first("owner", None, {}, {"owner": "x"}, {"mrm_owner": "y"}) == "x"
    assert tags.first("owner", {}, None) is None


def test_is_true_variants():
    values = ["true", " TRUE ", "1", "yes", "false", "", None]
    assert [tags.is_true(v) for v in values] == [True, True, True, True, False, False, False]


def test_is_excluded_any_source():
    assert tags.is_excluded({}, {"mrm_exclude": "true"})
    assert tags.is_excluded({"exclude": "yes"})
    assert not tags.is_excluded({"mrm_exclude": "false"}, None)


def test_split_list():
    assert tags.split_list(" a.b.c , ,d.e.f ") == ["a.b.c", "d.e.f"]
    assert tags.split_list(None) == []


def test_tag_keys_are_unity_catalog_safe():
    # Unity Catalog rejects "." and "=" in registered-model / model-version tag keys.
    import re
    from pathlib import Path

    keys = [tags.NAMESPACE, tags.IN_SCOPE, tags.EXCLUDE]
    root = Path(__file__).resolve().parents[3]
    for path in list((root / "samples").rglob("*.py")) + list((root / "notebooks").glob("*.py")):
        keys += re.findall(r"""["'](mrm[._][a-z_]+)["']""", path.read_text())
    assert keys
    for key in keys:
        assert "." not in key and "=" not in key, key


_KEY_ARG = {"set_registered_model_tag": 1, "set_model_version_tag": 2}


def _uc_tag_keys(source: str, filename: str) -> list[str]:
    """Every key passed to a UC tag setter, including keys bound by a
    ``for key, value in {...}.items()`` loop. An unresolvable key is reported as
    ``<unresolved:...>`` so it fails the namespace check instead of being missed."""
    import ast

    tree = ast.parse(source, filename)
    loop_keys: dict[int, dict[str, list[str]]] = {}  # call node id -> {loop var: keys}

    def visit(node, bound):
        if (isinstance(node, ast.For) and isinstance(node.target, ast.Tuple)
                and isinstance(node.iter, ast.Call)
                and isinstance(node.iter.func, ast.Attribute) and node.iter.func.attr == "items"
                and isinstance(node.iter.func.value, ast.Dict)
                and isinstance(node.target.elts[0], ast.Name)):
            keys = [k.value if isinstance(k, ast.Constant) else "<unresolved:dict key>"
                    for k in node.iter.func.value.keys]
            bound = {**bound, node.target.elts[0].id: keys}
        if isinstance(node, ast.Call):
            loop_keys[id(node)] = bound
        for child in ast.iter_child_nodes(node):
            visit(child, bound)

    visit(tree, {})
    found = []
    calls = sorted((n for n in ast.walk(tree) if isinstance(n, ast.Call)),
                   key=lambda n: (n.lineno, n.col_offset))
    for node in calls:
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in _KEY_ARG):
            continue
        kw = {k.arg: k.value for k in node.keywords}
        pos = _KEY_ARG[node.func.attr]
        arg = kw.get("key", node.args[pos] if len(node.args) > pos else None)
        if isinstance(arg, ast.Constant):
            found.append(arg.value)
        elif isinstance(arg, ast.Name) and arg.id in loop_keys[id(node)]:
            found += loop_keys[id(node)][arg.id]
        else:
            found.append(f"<unresolved:{filename}:{node.lineno}>")
    return found


def test_uc_tag_key_finder_sees_literal_and_loop_keys():
    src = """
for key, value in {"mrm_a": 1, "plain_b": 2}.items():
    client.set_registered_model_tag(name, key, value)
client.set_model_version_tag(name, "1", "mrm_c", "v")
client.set_registered_model_tag(name, key="plain_d", value="v")
client.set_registered_model_tag(name, some_var, "v")
"""
    assert _uc_tag_keys(src, "x.py") == [
        "mrm_a", "plain_b", "mrm_c", "plain_d", "<unresolved:x.py:6>"]


def test_samples_write_only_namespaced_uc_tags():
    # Plain keys such as model_type can collide with workspace governed-tag policies
    # (live: "Tag value agent is not an allowed value for tag policy key model_type").
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    found = {}
    for path in sorted(list((root / "samples").rglob("*.py"))
                       + list((root / "notebooks").glob("*.py"))):
        keys = _uc_tag_keys(path.read_text(), path.name)
        if keys:
            found[str(path.relative_to(root))] = keys
    assert found["samples/credit_pd/train.py"] == [
        "mrm_use_case", "mrm_model_type", "mrm_risk_tier", "mrm_materiality", "mrm_complexity",
        "mrm_review_status", "mrm_monitored_tables"]
    assert found["samples/capital_sim/register.py"] == [
        "mrm_use_case", "mrm_model_type", "mrm_risk_tier", "mrm_monitored_tables",
        "mrm_config_fingerprint", "mrm_upstream_models"]
    plain = {f: [k for k in keys if not k.startswith(tags.NAMESPACE)]
             for f, keys in found.items()}
    assert plain == {f: [] for f in found}
