"""The parse is idempotent even though the model is not."""

import itertools
import json
import threading

import pytest

from osfi_mrm.frameworks import idempotent as idem
from osfi_mrm.frameworks.contract import load_controls
from osfi_mrm.frameworks.parse import ChunkCallError

CONTROLS = load_controls()
PAGES = [(1, "1. Keep an inventory of all models. " + "a " * 10),
         (2, "2. Every model has a named owner. " + "b " * 10)]
MODEL = "test-model"


class NondeterministicModel:
    """Answers differently on every call (title changes), like a real LLM can."""

    def __init__(self, fail_on_page: int | None = None):
        self.calls = 0
        self.fail_on_page = fail_on_page
        self._n = itertools.count()
        self._lock = threading.Lock()

    def __call__(self, system: str, user: str) -> str:
        with self._lock:
            self.calls += 1
            n = next(self._n)
        if self.fail_on_page and f"=== PAGE {self.fail_on_page} ===" in user:
            raise TimeoutError("endpoint timed out")
        page = 2 if "=== PAGE 2 ===" in user else 1
        quote, cid, ev = (("Every model has a named owner.", "governance.ownership",
                           "a named owner") if page == 2 else
                          ("Keep an inventory of all models.", "governance.inventory",
                           "an inventory of all models"))
        return json.dumps({"requirements": [{"id": str(page), "title": f"variant {n}",
                                             "quote": quote,
                                             "controls": [{"id": cid, "evidence": ev}]}]})


def run(model, ledger, **kw):
    return idem.parse_idempotent("ZZ_Body_Policy_2026.pdf", PAGES, None, CONTROLS, model, MODEL,
                                 ledger, max_chunk_words=12, **kw)


def test_repeat_requests_return_the_stored_map_without_calling_the_model():
    model, ledger = NondeterministicModel(), idem.MemoryLedger()
    first = run(model, ledger)
    second = run(model, ledger)
    assert first["cached"] is False and second["cached"] is True
    assert second["document"] == first["document"]
    assert model.calls == 2 and second["model_calls"] == {"made": 0, "reused": 0}
    assert [a["outcome"] for a in ledger.attempts] == ["computed", "cached"]


def test_without_the_ledger_the_same_input_gives_a_different_map():
    model = NondeterministicModel()
    a = run(model, idem.MemoryLedger())["document"]
    b = run(model, idem.MemoryLedger())["document"]
    assert a != b  # the non-idempotent baseline the ledger protects against


def test_recovery_after_a_failed_chunk_reuses_finished_calls_and_matches():
    ledger = idem.MemoryLedger()
    with pytest.raises(ChunkCallError):
        run(NondeterministicModel(fail_on_page=2), ledger, attempt=1)
    assert ledger.results == {} and len(ledger.calls) == 1  # partial map never stored
    retry = run(NondeterministicModel(), ledger, attempt=2)
    assert retry["model_calls"] == {"made": 1, "reused": 1}
    assert [r["id"] for r in retry["document"]["requirements"]] == ["1", "2"]
    assert [a["outcome"] for a in ledger.attempts] == ["failed", "computed"]


def test_concurrent_duplicates_converge_on_one_map():
    ledger, model = idem.MemoryLedger(), NondeterministicModel()
    barrier = threading.Barrier(4)
    out = []

    def worker():
        barrier.wait()
        out.append(run(model, ledger, max_workers=1)["document"])

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert all(d == out[0] for d in out) and len(ledger.results) == 1


def test_key_changes_only_when_an_input_changes():
    base = idem.content_key("a.pdf", PAGES, None, CONTROLS, MODEL)
    assert base == idem.content_key("a.pdf", [list(p) for p in PAGES], {}, CONTROLS, MODEL)
    edited = [dict(c) for c in CONTROLS]
    edited[0]["description"] += " Changed."
    for other in (idem.content_key("a.pdf", PAGES, None, CONTROLS, "other-model"),
                  idem.content_key("a.pdf", PAGES[:1], None, CONTROLS, MODEL),
                  idem.content_key("a.pdf", PAGES, {1: ["Heading"]}, CONTROLS, MODEL),
                  idem.content_key("a.pdf", PAGES, None, edited, MODEL)):
        assert other != base
    assert idem.invocation_id_for(base) == idem.invocation_id_for(base)
    assert idem.invocation_id_for(base) != idem.invocation_id_for(base + "x")


def test_group_elements_drops_furniture_and_collects_headings():
    from osfi_mrm.frameworks.extract import group_elements
    pages, headings = group_elements([
        (0, "page_header", "Guideline E-23"), (0, "section_header", "C.1  Model identification"),
        (0, "text", "Principle 2.1: track models."), (1, "page_number", "2"),
        (1, "text", "More text."), (1, "text", None)])
    assert pages == [(1, "C.1  Model identification\nPrinciple 2.1: track models."),
                     (2, "More text.")]
    assert headings == {1: ["C.1 Model identification"]}


class _FakeApps:
    def get(self, name):
        from types import SimpleNamespace
        return SimpleNamespace(url="https://agent.example/")


class _FakeW:
    apps = _FakeApps()

    class config:
        @staticmethod
        def authenticate():
            return {"Authorization": "Bearer t"}


class _FakeHttp:
    def __init__(self, states):
        self.states, self.posts, self.gets = list(states), [], []

    def _resp(self):
        from types import SimpleNamespace
        state = self.states.pop(0)
        return SimpleNamespace(json=lambda: state, raise_for_status=lambda: None)

    def post(self, url, json, headers, timeout):
        self.posts.append(json)
        return self._resp()

    def get(self, url, headers, timeout):
        self.gets.append(url)
        return self._resp()


def test_agent_client_uses_a_content_derived_invocation_id_and_polls():
    from osfi_mrm.frameworks.agent_client import invoke_parse_agent
    out = {"document": {"framework_id": "x"}, "notes": [], "cached": True}
    calls = []
    for _ in range(2):  # a retry of the same submission
        http = _FakeHttp([{"status": "queued"}, {"status": "completed", "output": out}])
        assert invoke_parse_agent(_FakeW(), "app", "a.pdf", PAGES, {}, CONTROLS, MODEL,
                                  poll_s=0, session=http) == out
        calls.append(http.posts[0])
    assert calls[0]["id"] == calls[1]["id"] == idem.invocation_id_for(
        idem.content_key("a.pdf", PAGES, {}, CONTROLS, MODEL))
    assert calls[0]["background"] is True and calls[0]["input"]["filename"] == "a.pdf"
    assert http.gets == [f"https://agent.example/api/invocations/{calls[0]['id']}"]


def test_agent_client_retries_a_failed_invocation_under_the_next_deterministic_id():
    from osfi_mrm.frameworks.agent_client import invoke_parse_agent
    out = {"document": {}, "notes": [], "cached": False}
    http = _FakeHttp([{"status": "queued"}, {"status": "failed", "error": {"code": "X"}},
                      {"status": "queued"}, {"status": "completed", "output": out}])
    assert invoke_parse_agent(_FakeW(), "app", "a.pdf", PAGES, {}, CONTROLS, MODEL,
                              session=http, poll_s=0) == out
    key = idem.content_key("a.pdf", PAGES, {}, CONTROLS, MODEL)
    assert [b["id"] for b in http.posts] == [idem.invocation_id_for(key),
                                             idem.invocation_id_for(key, 1)]


def test_agent_client_gives_up_after_max_retries_of_its_own_runs():
    from osfi_mrm.frameworks.agent_client import invoke_parse_agent
    run = [{"status": "queued"}, {"status": "failed", "error": {"code": "X"}}]
    http = _FakeHttp(run * 3)
    with pytest.raises(RuntimeError, match="parse agent failed"):
        invoke_parse_agent(_FakeW(), "app", "a.pdf", PAGES, {}, CONTROLS, MODEL, session=http,
                           poll_s=0)
    assert len({b["id"] for b in http.posts}) == 3


def test_agent_client_steps_past_earlier_failures_without_spending_retries():
    from osfi_mrm.frameworks.agent_client import invoke_parse_agent
    out = {"document": {}, "notes": [], "cached": True}
    stale = {"status": "failed", "error": None}
    http = _FakeHttp([stale, stale, stale, {"status": "queued"},
                      {"status": "completed", "output": out}])
    assert invoke_parse_agent(_FakeW(), "app", "a.pdf", PAGES, {}, CONTROLS, MODEL,
                              session=http, poll_s=0, max_retries=0) == out
    assert len(http.posts) == 4


def test_agent_client_rereads_a_completed_status_until_its_output_is_visible():
    from osfi_mrm.frameworks.agent_client import invoke_parse_agent
    out = {"document": {}, "notes": [], "cached": False}
    http = _FakeHttp([{"status": "queued"}, {"status": "completed"},
                      {"status": "completed", "output": out}])
    assert invoke_parse_agent(_FakeW(), "app", "a.pdf", PAGES, {}, CONTROLS, MODEL,
                              session=http, poll_s=0) == out


def test_engine_version_bump_rebuilds_maps_from_stored_model_answers(monkeypatch):
    model, ledger = NondeterministicModel(), idem.MemoryLedger()
    before = run(model, ledger)
    monkeypatch.setattr(idem, "ENGINE_VERSION", idem.ENGINE_VERSION + 1)
    after = run(model, ledger)
    assert after["content_key"] != before["content_key"]
    assert after["model_calls"] == {"made": 0, "reused": 2} and model.calls == 2
    assert after["document"] == before["document"]
