"""Evidence pack, guidance, citations, guideline catalog and on-demand pre-validation."""

from __future__ import annotations

import dataclasses
import io
import json
import re
from pathlib import Path

import pytest
from mrm_app import guidance
from mrm_app.citations import CitationError, highlight, parse_args

from tests.unit.app.fakes import (
    OBO,
    SETTINGS,
    TOKEN,
    FakeClient,
    FakeExecutor,
    FakeFiles,
    make_app,
)
from tests.unit.app.fakes import missing as missing_table

APP_JS = Path(__file__).resolve().parents[3] / "apps" / "mrm" / "mrm_app" / "static" / "app.js"
KEY = "cat.s.credit"
G = "CA_OSFI_E-23_Model-Risk-Management_2027"
DOC = {"model_key": KEY, "model_version": "2", "model_description": "Retail PD",
       "versions": json.dumps([{"version": "2", "aliases": ["champion"]}]),
       "notebook": json.dumps([{"type": "markdown", "source": "## Purpose"}]),
       "artifacts": json.dumps({"flavors": {"xgboost": {}}, "signature": {"inputs": []}}),
       "params": json.dumps({"max_depth": "4"}), "errors": json.dumps({})}


def png(w=40, h=30) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (w, h), "white").save(out, format="PNG")
    return out.getvalue()


AI_ON = dataclasses.replace(SETTINGS, llm_endpoint="test-llm")


def client(responses=None, fake_client=None, complete=None, settings=AI_ON):
    ex = FakeExecutor(responses)
    app = make_app(ex, fake_client, settings=settings, complete=complete)
    return app.test_client(), ex, app


# --- evidence pack -------------------------------------------------------------------------

def test_model_document_decodes_documentation_and_carries_guidance():
    c, _, _ = client({"MODEL_INVENTORY": [{"model_key": KEY}], "MODEL_DOCUMENTATION": [DOC]})
    body = c.get(f"/api/registry/models/{KEY}", headers=OBO).get_json()
    d = body["documentation"]
    assert body["documentation_available"] is True
    assert d["versions"][0]["aliases"] == ["champion"]
    assert d["notebook"][0]["type"] == "markdown" and d["params"] == {"max_depth": "4"}
    assert body["guidance"]["summary"]["header"] == "Executive summary"


def test_model_document_without_documentation_table_or_row():
    c, _, _ = client({"MODEL_INVENTORY": [{"model_key": KEY}],
                      "MODEL_DOCUMENTATION": missing_table()})
    body = c.get(f"/api/registry/models/{KEY}", headers=OBO).get_json()
    assert body["documentation_available"] is False and body["documentation"] is None
    c, _, _ = client({"MODEL_INVENTORY": [{"model_key": KEY}]})
    body = c.get(f"/api/registry/models/{KEY}", headers=OBO).get_json()
    assert body["documentation_available"] is True and body["documentation"] is None


def test_every_rendered_section_has_guidance():
    rendered = set(re.findall(r"section\('([a-z_]+)'", APP_JS.read_text()))
    assert rendered, "no sections found in app.js"
    g = guidance.sections()
    assert rendered <= set(g), rendered - set(g)
    assert all(g[k]["header"] and g[k]["text"] for k in rendered)


def test_guidance_is_regime_neutral():
    text = guidance.GUIDANCE_FILE.read_text()
    assert not re.search(r"E-23|OSFI|SR 11-7|SR 26-2|PRA", text)


def test_guidance_parser():
    g = guidance.parse("# Title\nintro\n## a | Alpha\n\nOne.\n\nTwo.\n## b_2 | Beta\nThree")
    assert g == {"a": {"header": "Alpha", "text": "One.\n\nTwo."},
                 "b_2": {"header": "Beta", "text": "Three"}}


# --- guideline catalog ---------------------------------------------------------------------

def test_guideline_catalog_and_missing_table():
    rows = [{"guideline": G, "title": "E-23", "jurisdiction": "Canada", "status": "current",
             "loaded": True, "n_sections": 46}]
    c, _, _ = client({"GUIDELINE_CATALOG": rows})
    assert c.get("/api/guidelines", headers=OBO).get_json() == {"available": True,
                                                                "guidelines": rows}
    c, _, _ = client({"GUIDELINE_CATALOG": missing_table()})
    assert c.get("/api/guidelines", headers=OBO).get_json() == {"available": False,
                                                                "guidelines": []}


# --- citations -----------------------------------------------------------------------------

ELEMENT = {"guideline": G, "element_id": 41, "element_type": "text", "content": "Data must...",
           "page_id": 3, "x1": 5, "y1": 5, "x2": 20, "y2": 15,
           "image_uri": "/Volumes/c/r/guidelines/images/p3.png"}


def test_citation_returns_highlighted_png_read_as_the_user():
    files = FakeFiles({ELEMENT["image_uri"]: png()})
    c, ex, _ = client({"GUIDELINE_ELEMENT": [ELEMENT]}, FakeClient(files=files))
    r = c.get(f"/api/guidelines/citation?guideline={G}&element_id=41", headers=OBO)
    assert r.status_code == 200 and r.mimetype == "image/png"
    assert r.data[:8] == b"\x89PNG\r\n\x1a\n"
    assert files.calls == [ELEMENT["image_uri"]]
    assert ex.calls[0][1]["element_id"] == 41 and ex.calls[0][1]["guideline"] == G


def test_highlight_draws_the_box():
    from PIL import Image

    out = Image.open(io.BytesIO(highlight(png(), (5, 5, 20, 15)))).convert("RGB")
    assert out.getpixel((5, 5)) != (255, 255, 255)      # outline
    assert out.getpixel((39, 29)) == (255, 255, 255)    # untouched corner


@pytest.mark.parametrize("q, status", [
    ("guideline=..%2Fetc&element_id=1", 400),
    (f"guideline={G}&element_id=abc", 400),
    (f"guideline={G}&element_id=-1", 400),
    (f"guideline={G}", 400),
])
def test_citation_rejects_bad_input(q, status):
    c, ex, _ = client({"GUIDELINE_ELEMENT": [ELEMENT]})
    assert c.get(f"/api/guidelines/citation?{q}", headers=OBO).status_code == status
    assert ex.calls == []


def test_citation_404_when_missing_or_without_image():
    c, _, _ = client({"GUIDELINE_ELEMENT": []})
    assert c.get(f"/api/guidelines/citation?guideline={G}&element_id=1",
                 headers=OBO).status_code == 404
    c, _, _ = client({"GUIDELINE_ELEMENT": [{**ELEMENT, "image_uri": None}]})
    assert c.get(f"/api/guidelines/citation?guideline={G}&element_id=41",
                 headers=OBO).status_code == 404
    c, _, _ = client({"GUIDELINE_ELEMENT": [{**ELEMENT, "image_uri": "https://evil/x.png"}]})
    assert c.get(f"/api/guidelines/citation?guideline={G}&element_id=41",
                 headers=OBO).status_code == 404


def test_element_endpoint_returns_passage_without_paths():
    c, _, _ = client({"GUIDELINE_ELEMENT": [ELEMENT]})
    body = c.get(f"/api/guidelines/element?guideline={G}&element_id=41", headers=OBO).get_json()
    assert body == {"guideline": G, "element_id": 41, "element_type": "text",
                    "content": "Data must...", "page_id": 3, "has_image": True}


def test_parse_args():
    assert parse_args(G, "7") == (G, 7)
    with pytest.raises(CitationError):
        parse_args("x", "1")


# --- on-demand pre-validation --------------------------------------------------------------

def _fake_llm(messages):
    system = messages[0]["content"]
    if "You plan an MRM readiness review" in system:
        return json.dumps({"assignments": [{"section_id": 4, "domain": "data"}]})
    if "You consolidate" in system:
        return json.dumps({"scope": "s", "pov": "p", "confidence": "c"})
    return json.dumps({"requirements": [{"section_id": 4, "anchor": "3.2", "requirement": "r",
                                         "stage": "development", "verdict": "missing",
                                         "evidence": "none", "rationale": "x",
                                         "next_step": "add", "element_ids": [41, 999]}]})


PV = {"MODEL_INVENTORY": [{"model_key": KEY, "model_type": "classifier"}],
      "GUIDELINE_TOC": [{"section_id": 4, "section_title": "Data"}],
      "GUIDELINE_TEXT": [{"section_id": 4, "element_id": 41, "content": "Data must be fit."}],
      "MODEL_DOCUMENTATION": [DOC]}


def _events(text: str) -> list[tuple[str, dict]]:
    out = []
    for frame in text.split("\n\n"):
        lines = frame.strip().splitlines()
        ev = [ln[6:].strip() for ln in lines if ln.startswith("event:")]
        data = [ln[5:].strip() for ln in lines if ln.startswith("data:")]
        if ev and data:
            out.append((ev[0], json.loads("\n".join(data))))
    return out


def test_stream_runs_the_shared_engine_and_returns_grounded_result():
    c, ex, app = client(PV, complete=_fake_llm)
    r = c.get(f"/api/prevalidate/stream?model_key={KEY}&guideline={G}", headers=OBO)
    assert r.status_code == 200 and r.mimetype == "text/event-stream"
    text = r.get_data(as_text=True)
    kinds = [k for k, _ in _events(text)]
    assert kinds[0] == "start" and kinds[1] == "plan"
    assert kinds.index("domain_started") < kinds.index("domain_finished") < kinds.index("result")
    result = dict(_events(text))["result"]
    assert result["status"] == "succeeded" and result["counts"] == {"missing": 1}
    assert result["findings"][0]["element_ids"] == [41]      # 999 dropped by grounding
    assert TOKEN not in text
    assert ("endpoint", "test-llm") in app.config["SEEN_TOKENS"]
    assert all(p.get("guideline") == G for n, p in ex.calls if n.startswith("GUIDELINE"))


def test_stream_is_off_without_an_llm_endpoint():
    c, ex, app = client(PV, complete=_fake_llm, settings=SETTINGS)
    r = c.get(f"/api/prevalidate/stream?model_key={KEY}&guideline={G}", headers=OBO)
    assert r.status_code == 503 and "MRM_LLM_ENDPOINT" in r.get_json()["message"]
    assert ex.calls == []  # nothing read, no model client built
    assert not any(isinstance(t, tuple) and t[0] == "endpoint" for t in app.config["SEEN_TOKENS"])


def test_stream_reports_engine_failure_generically():
    def broken(messages):
        raise RuntimeError(f"secret {TOKEN}")
    c, _, _ = client(PV, complete=broken)
    text = c.get(f"/api/prevalidate/stream?model_key={KEY}&guideline={G}",
                 headers=OBO).get_data(as_text=True)
    events = dict(_events(text))
    assert "error" in events and TOKEN not in text


@pytest.mark.parametrize("responses, q, status", [
    (PV, f"guideline={G}", 400),
    (PV, f"model_key={KEY}&guideline=bad'", 400),
    ({**PV, "MODEL_INVENTORY": []}, f"model_key={KEY}&guideline={G}", 404),
    ({**PV, "GUIDELINE_TOC": []}, f"model_key={KEY}&guideline={G}", 404),
    ({**PV, "GUIDELINE_TOC": missing_table()}, f"model_key={KEY}&guideline={G}", 404),
])
def test_stream_validates_before_streaming(responses, q, status):
    c, _, _ = client(responses, complete=_fake_llm)
    assert c.get(f"/api/prevalidate/stream?{q}", headers=OBO).status_code == status


@pytest.mark.parametrize("path", [
    f"/api/prevalidate/stream?model_key={KEY}&guideline={G}",
    f"/api/guidelines/citation?guideline={G}&element_id=1",
    f"/api/guidelines/element?guideline={G}&element_id=1",
    "/api/guidelines",
])
def test_new_routes_require_the_forwarded_token(path):
    c, ex, _ = client(PV, complete=_fake_llm)
    assert c.get(path).status_code == 401 and ex.calls == []
