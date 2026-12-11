"""The archival E-23 reference remains complete outside the app."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "apps" / "mrm" / "mrm_app" / "static" / "e23-guide.html"
DOCS = ROOT / "docs" / "e23-guide.html"


def _steps() -> list[dict]:
    text = DOCS.read_text()
    block = re.search(r"const STEPS = (\[.*?\n  \]);", text, re.DOTALL).group(1)
    # The steps are a JS literal; make it JSON for the test (keys, single quotes, trailing commas).
    js = re.sub(r"(?m)^(\s*)//.*$", "", block)
    js = re.sub(r"([{,]\s*)([a-z_]+):", r'\1"\2":', js)
    js = re.sub(r"'((?:[^'\\]|\\.)*)'", lambda m: json.dumps(m.group(1).replace("\\'", "'")), js)
    js = re.sub(r",(\s*[\]}])", r"\1", js)
    return json.loads(js)


def test_reference_stays_outside_the_app():
    assert DOCS.exists()
    assert not APP.exists()
    navigation = (APP.parent / "index.html").read_text()
    assert "e23-guide.html" not in navigation
    assert 'data-route="walkthrough"' in navigation


def test_every_step_is_complete():
    steps = _steps()
    assert len(steps) >= 20
    for s in steps:
        assert s["status"] in {"met", "partial", "process"}, s["ref"]
        for key in ("section", "ref", "title", "crumb", "quote", "how", "native"):
            assert s.get(key), (s["ref"], key)
        assert len(s["quote"].split()) <= 40, f"{s['ref']}: keep quotes short"
        if s["status"] != "met":
            assert s.get("gap"), f"{s['ref']}: say what is not covered"


def test_every_principle_and_appendix_is_covered():
    refs = " ".join(s["ref"] for s in _steps())
    for p in ("1.1", "1.2", "1.3", "2.1", "2.2", "2.3", "3.1", "3.2", "3.3", "3.4", "3.5", "3.6",
              "Appendix 1"):
        assert p in refs, p


def test_anchors_fit_the_locate_endpoint():
    for s in _steps():
        a = s.get("anchor")
        if a is not None:
            assert 4 <= len(a) <= 200 and "%" not in a and "_" not in a, s["ref"]
