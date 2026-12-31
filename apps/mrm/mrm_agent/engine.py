"""Agentic pre-validation: planner, parallel domain specialists, grounded consolidation.

1. **Plan.** One model call maps the guideline's real table of contents onto the MRM domains (and
   judges whether the model is fairness-sensitive). Only real section ids are accepted.
2. **Assess.** One specialist per dispatched domain, in parallel. Each gets the text of its
   assigned sections (fetched up front, so a run is bounded) and the model submission, and returns
   requirement-level verdicts.
3. **Ground.** Every requirement is checked: its section must be one the specialist was given, its
   verdict must be a known verdict, and its ``element_id`` citations are filtered to ids that occur
   in that section. A requirement with no surviving citation is kept but marked ``cited = false``.
4. **Summarize.** An editor call writes the scope, point of view and confidence notes from the
   specialists' notes and the verdict counts only.

Model calls go through one injected function, ``complete(messages) -> str``. Progress is
reported through an optional ``on_event(dict)`` callback (called from worker threads): ``plan``,
``domain_started``, ``domain_finished``, ``summarizing`` and ``finished``.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from mrm_agent import domains
from mrm_agent.submission import digest

Complete = Callable[[list[dict]], str]
_ALIASES = {"over-indexed": "over_indexed", "overindexed": "over_indexed", "n/a": "not_applicable",
            "na": "not_applicable", "over": "over_indexed", "not applicable": "not_applicable",
            "evidence ready": "ready"}
MAX_FIELD = 1200


def extract_json(text: str) -> dict:
    """The JSON object in a model reply (tolerates code fences and surrounding prose)."""
    text = text or ""
    fenced = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, flags=re.DOTALL)
    candidate = fenced.group(1) if fenced else text[text.find("{"): text.rfind("}") + 1]
    try:
        doc = json.loads(candidate)
    except (json.JSONDecodeError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def _verdict(raw) -> str | None:
    v = str(raw or "").strip().lower()
    v = _ALIASES.get(v, v.replace(" ", "_"))
    return v if v in domains.VERDICTS else None


def _text(value) -> str:
    s = "" if value is None else str(value)
    return s if len(s) <= MAX_FIELD else s[:MAX_FIELD] + "…"


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def plan(complete: Complete, guideline: str, toc: list[dict], submission: dict,
         max_sections_per_domain: int) -> tuple[dict[str, list[int]], bool]:
    """Map real sections to domains. Returns ({domain: [section_id, ...]}, fairness_sensitive)."""
    reply = extract_json(complete([
        {"role": "system", "content": domains.router_system_prompt()},
        {"role": "user", "content": domains.router_user_prompt(guideline, toc, digest(submission))},
    ]))
    valid = {s["section_id"] for s in toc}
    buckets: dict[str, list[int]] = {d: [] for d in domains.DOMAIN_IDS}
    for a in reply.get("assignments") or []:
        if not isinstance(a, dict):
            continue
        sid, dom = _int(a.get("section_id")), a.get("domain")
        if sid in valid and dom in buckets and sid not in buckets[dom]:
            buckets[dom].append(sid)
    fairness_sensitive = bool(reply.get("fairness_sensitive"))
    if fairness_sensitive and not buckets["fairness"]:
        # No fairness section in this guideline: let the fairness lens read adjacent sections.
        borrowed = sorted({s for d in ("data", "governance", "development") for s in buckets[d]})
        buckets["fairness"] = borrowed[: max(1, max_sections_per_domain // 2)]
    return ({d: sorted(s)[:max_sections_per_domain] for d, s in buckets.items() if s},
            fairness_sensitive)


def _assess(complete: Complete, domain: str, guideline: str, submission_json: str,
            sections: list[dict]) -> dict:
    reply = extract_json(complete([
        {"role": "system", "content": domains.specialist_system_prompt(domain, guideline)},
        {"role": "user", "content": domains.specialist_user_prompt(submission_json, sections)},
    ]))
    by_id = {s["section_id"]: s for s in sections}
    ids_in = {s["section_id"]: {int(e["element_id"]) for e in s["elements"]} for s in sections}
    out, dropped = [], 0
    for r in reply.get("requirements") or []:
        if not isinstance(r, dict):
            dropped += 1
            continue
        sid, verdict = _int(r.get("section_id")), _verdict(r.get("verdict"))
        if sid not in by_id or verdict is None:
            dropped += 1
            continue
        cited = [i for i in (_int(x) for x in (r.get("element_ids") or [])) if i in ids_in[sid]]
        stage = str(r.get("stage") or "").lower()
        out.append({
            "domain": domain, "section_id": sid, "section_title": by_id[sid]["section_title"],
            "anchor": _text(r.get("anchor")), "requirement": _text(r.get("requirement")),
            "stage": stage if stage in domains.STAGES else None, "verdict": verdict,
            "evidence": _text(r.get("evidence")), "rationale": _text(r.get("rationale")),
            "next_step": _text(r.get("next_step")), "element_ids": sorted(set(cited)),
            "cited": bool(cited),
        })
    caveats = [_text(c) for c in (reply.get("caveats") or []) if c][:5]
    if dropped:
        caveats.append(f"{dropped} requirement(s) dropped: unknown section or verdict")
    if not reply:
        caveats.append("specialist reply was not a JSON object")
    return {"domain": domain, "findings": out, "pov_note": _text(reply.get("pov_note")),
            "caveats": caveats}


def run_prevalidation(complete: Complete, *, guideline: str, toc: list[dict],
                      read_section: Callable[[int], list[dict]], submission: dict,
                      max_sections_per_domain: int = 8, max_workers: int = 4,
                      on_event: Callable[[dict], None] | None = None) -> dict:
    """Assess one model submission against one guideline. Never raises for model-output problems;
    the result's ``status`` is ``succeeded`` or ``failed`` with an ``error``."""
    def emit(event: dict) -> None:
        if on_event is not None:
            try:
                on_event(event)
            except Exception:  # noqa: BLE001, S110 — a broken listener must not stop the run
                pass

    toc = [{"section_id": int(s["section_id"]), "section_title": s.get("section_title") or ""}
           for s in toc if s.get("section_id") is not None]
    if not toc:
        return {"status": "failed", "error": f"guideline {guideline!r} has no sections",
                "findings": [], "domains": [], "plan": {}}
    roster, fairness_sensitive = plan(complete, guideline, toc, submission,
                                      max_sections_per_domain)
    if not roster:
        emit({"type": "finished", "status": "failed"})
        return {"status": "failed", "error": "the planner assigned no sections", "findings": [],
                "domains": [], "plan": {}}
    emit({"type": "plan", "fairness_sensitive": fairness_sensitive,
          "domains": [{"id": d, "label": domains.DOMAIN_LABEL[d], "sections": roster[d]}
                      for d in roster]})
    titles = {s["section_id"]: s["section_title"] for s in toc}
    texts = {sid: read_section(sid) for sid in sorted({s for v in roster.values() for s in v})}
    sub_json = json.dumps(submission, default=str)

    def work(domain: str) -> dict:
        emit({"type": "domain_started", "domain": domain})
        result = _work(domain)
        emit({"type": "domain_finished", "domain": domain,
              "counts": dict(Counter(f["verdict"] for f in result["findings"])),
              "caveats": result["caveats"]})
        return result

    def _work(domain: str) -> dict:
        sections = [{"section_id": s, "section_title": titles[s], "elements": texts[s]}
                    for s in roster[domain] if texts.get(s)]
        if not sections:
            return {"domain": domain, "findings": [], "pov_note": "",
                    "caveats": ["assigned sections had no text"]}
        try:
            return _assess(complete, domain, guideline, sub_json, sections)
        except Exception as e:  # noqa: BLE001 — one failed domain must not sink the run
            return {"domain": domain, "findings": [], "pov_note": "",
                    "caveats": [f"specialist failed: {type(e).__name__}"]}

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        results = list(pool.map(work, list(roster)))

    findings = [f for r in results for f in r["findings"]]
    counts = dict(Counter(f["verdict"] for f in findings))
    notes = {r["domain"]: {"pov_note": r["pov_note"], "caveats": r["caveats"]} for r in results}
    emit({"type": "summarizing"})
    try:
        summary = extract_json(complete([
            {"role": "system", "content": domains.editor_system_prompt()},
            {"role": "user", "content": json.dumps({
                "model": (submission.get("model") or {}).get("model_key"),
                "guideline": guideline, "verdict_counts": counts, "domains": notes})},
        ]))
    except Exception:  # noqa: BLE001
        summary = {}
    emit({"type": "finished", "status": "succeeded", "counts": counts})
    return {
        "status": "succeeded", "error": None, "domains": list(roster), "plan": roster,
        "fairness_sensitive": fairness_sensitive, "findings": findings, "counts": counts,
        "summary": {k: _text(summary.get(k)) for k in ("scope", "pov", "confidence")},
        "notes": notes,
    }
