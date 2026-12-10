"""Rule packs: load, validate and evaluate deterministic evidence rules.

A pack is one YAML file per guideline (see ``packs/``). Every rule names the guideline
requirement it evidences, the universal controls it evidences (``controls``: ids from
``osfi_mrm/frameworks/controls.yaml``, which is how one rule serves every framework that maps a
requirement to those controls), the gap dimension it reports under, and an ordered list of outcomes
(severity, message, detail); the first outcome whose ``when`` matches wins. Rules are pure data
(see ``osfi_mrm.rules.dsl``), so the same loader accepts a rule written by a person and one
proposed by an agent.
"""

from __future__ import annotations

import datetime as _dt
import functools
import re
import string
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from osfi_mrm.rules import dsl, evidence

SEVERITIES = ("info", "warn", "high")
STATUSES = ("active", "proposed")
SOURCES = ("authored", "agent")
_RULE_ID = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,80}$")
_DIMENSION = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
_TEMPLATE_FIELD = re.compile(r"^[a-z_][a-z0-9_]*$")


class PackError(ValueError):
    """A pack or rule failed validation."""


@dataclass(frozen=True)
class Outcome:
    severity: str
    message: str
    detail: str
    when: dict | None = None


@dataclass(frozen=True)
class Rule:
    id: str
    title: str
    dimension: str
    requirement: str
    when: dict
    outcomes: tuple[Outcome, ...]
    requirement_title: str = ""
    status: str = "active"
    source: str = "authored"
    citation: dict = field(default_factory=dict)
    controls: tuple[str, ...] = ()

    @property
    def severities(self) -> list[str]:
        return list(dict.fromkeys(o.severity for o in self.outcomes))


@dataclass(frozen=True)
class TierPolicy:
    """How intensely a risk tier is governed (E-23 2.3): the rating drives review frequency and
    the authority needed to approve. Groups are Unity Catalog / account groups; ``None`` means
    any reviewer or approver may decide (separation of duties still applies)."""

    tier: str
    review_interval_days: int
    approver_group: str | None = None
    reviewer_group: str | None = None
    description: str = ""
    required_documentation: tuple[str, ...] = ()
    security_attestation: str = "off"


@dataclass(frozen=True)
class RulePack:
    pack: str
    version: str
    guideline: str
    title: str
    rules: tuple[Rule, ...]
    tier_policy: tuple[TierPolicy, ...] = ()

    def active(self) -> list[Rule]:
        return [r for r in self.rules if r.status == "active"]

    @property
    def dimensions(self) -> set[str]:
        return {r.dimension for r in self.rules}


# --------------------------------------------------------------------------- validation


def _template_errors(text: Any, where: str) -> list[str]:
    """Templates may only use ``{field}`` / ``{field!r}`` over top-level model fields."""
    if not isinstance(text, str) or not text.strip():
        return [f"{where}: must be a non-empty string"]
    errs = []
    try:
        parsed = list(string.Formatter().parse(text))
    except ValueError as e:
        return [f"{where}: {e}"]
    for _, name, spec, conv in parsed:
        if name is None:
            continue
        if not _TEMPLATE_FIELD.fullmatch(name) or not evidence.record_field_ok(name):
            errs.append(f"{where}: unknown template field {name!r}")
        if spec or conv not in (None, "r"):
            errs.append(f"{where}: only {{field}} and {{field!r}} are allowed")
    return errs


def rule_errors(raw: Any) -> list[str]:
    """Validate one raw rule mapping; return a list of problems (empty when valid)."""
    if not isinstance(raw, dict):
        return ["rule must be a mapping"]
    rid = raw.get("id")
    w = f"rule {rid!r}"
    errs: list[str] = []
    allowed = {"id", "title", "dimension", "requirement", "requirement_title", "status",
               "source", "citation", "controls", "when", "outcomes"}
    if set(raw) - allowed:
        errs.append(f"{w}: unknown keys {sorted(set(raw) - allowed)}")
    if not isinstance(rid, str) or not _RULE_ID.fullmatch(rid):
        errs.append(f"{w}: id must match {_RULE_ID.pattern}")
    for key in ("title", "requirement"):
        if not isinstance(raw.get(key), str) or not raw[key].strip():
            errs.append(f"{w}: {key} is required")
    if not isinstance(raw.get("dimension"), str) or not _DIMENSION.fullmatch(raw["dimension"]):
        errs.append(f"{w}: dimension must match {_DIMENSION.pattern}")
    if raw.get("status", "active") not in STATUSES:
        errs.append(f"{w}: status must be one of {STATUSES}")
    if raw.get("source", "authored") not in SOURCES:
        errs.append(f"{w}: source must be one of {SOURCES}")
    if "citation" in raw and not isinstance(raw["citation"], dict):
        errs.append(f"{w}: citation must be a mapping")
    ctrls = raw.get("controls", [])
    if not isinstance(ctrls, list) or not all(isinstance(c, str) for c in ctrls):
        errs.append(f"{w}: controls must be a list of control ids")
    else:
        unknown = sorted(set(ctrls) - _control_ids())
        if unknown:
            errs.append(f"{w}: unknown control ids {unknown}")
    errs += [f"{w}: {e}" for e in dsl.validate(raw.get("when"), "when")]
    outcomes = raw.get("outcomes")
    if not isinstance(outcomes, list) or not outcomes:
        errs.append(f"{w}: outcomes must be a non-empty list")
        return errs
    for i, o in enumerate(outcomes):
        ow = f"{w}: outcomes[{i}]"
        if not isinstance(o, dict):
            errs.append(f"{ow}: must be a mapping")
            continue
        if set(o) - {"when", "severity", "message", "detail"}:
            errs.append(f"{ow}: unknown keys {sorted(set(o) - {'when', 'severity', 'message', 'detail'})}")
        if o.get("severity") not in SEVERITIES:
            errs.append(f"{ow}: severity must be one of {SEVERITIES}")
        errs += _template_errors(o.get("message"), f"{ow}.message")
        errs += _template_errors(o.get("detail"), f"{ow}.detail")
        if "when" in o:
            errs += [f"{ow}: {e}" for e in dsl.validate(o["when"], "when")]
    if "when" in outcomes[-1]:
        errs.append(f"{w}: the last outcome must have no 'when' (it is the default)")
    return errs


def parse_rule(raw: dict) -> Rule:
    errs = rule_errors(raw)
    if errs:
        raise PackError("; ".join(errs))
    return Rule(
        id=raw["id"], title=raw["title"].strip(), dimension=raw["dimension"],
        requirement=str(raw["requirement"]).strip(), when=raw["when"],
        outcomes=tuple(Outcome(o["severity"], o["message"], o["detail"], o.get("when"))
                       for o in raw["outcomes"]),
        requirement_title=(raw.get("requirement_title") or "").strip(),
        status=raw.get("status", "active"), source=raw.get("source", "authored"),
        citation=dict(raw.get("citation") or {}),
        controls=tuple(dict.fromkeys(raw.get("controls") or [])),
    )


def parse_pack(doc: dict) -> RulePack:
    if not isinstance(doc, dict):
        raise PackError("pack must be a mapping")
    for key in ("pack", "version", "guideline", "title", "rules"):
        if key not in doc:
            raise PackError(f"pack is missing {key!r}")
    rules = tuple(parse_rule(r) for r in doc["rules"])
    ids = [r.id for r in rules]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        raise PackError(f"duplicate rule ids: {dupes}")
    return RulePack(str(doc["pack"]), str(doc["version"]), str(doc["guideline"]),
                    str(doc["title"]), rules, parse_tier_policy(doc.get("tier_policy")))


_TIER = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")
# Documentation elements a tier can require (E-23 3.3), each read from model_documentation.
DOC_ELEMENTS = {
    "model_description": "Registered model description (purpose, scope, intended use)",
    "version_description": "Description of the version (what changed and why)",
    "run_description": "Training run notes",
    "notebook": "The training notebook",
    "params": "Logged parameters",
    "metrics": "Logged performance metrics (developer tests)",
    "signature": "Model signature (inputs and outputs)",
    "data_dependencies": "Logged training datasets",
}
_GROUP = re.compile(r"^[A-Za-z0-9 _.@-]{1,128}$")


def parse_tier_policy(raw: Any) -> tuple[TierPolicy, ...]:
    """Validate the optional ``tier_policy`` list of a pack."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise PackError("tier_policy must be a list")
    out, seen = [], set()
    for i, t in enumerate(raw):
        w = f"tier_policy[{i}]"
        if not isinstance(t, dict) or set(t) - {"tier", "review_interval_days", "approver_group",
                                                "reviewer_group", "description",
                                                "required_documentation",
                                                "security_attestation"}:
            raise PackError(f"{w}: must be a mapping of tier, review_interval_days, "
                            "approver_group, reviewer_group, description, required_documentation")
        docs = t.get("required_documentation") or []
        if not isinstance(docs, list) or set(docs) - set(DOC_ELEMENTS):
            raise PackError(f"{w}: required_documentation must be a list of {sorted(DOC_ELEMENTS)}")
        tier = t.get("tier")
        if not isinstance(tier, str) or not _TIER.fullmatch(tier) or tier in seen:
            raise PackError(f"{w}: tier must be a unique name matching {_TIER.pattern}")
        days = t.get("review_interval_days")
        if not isinstance(days, int) or not 30 <= days <= 3650:
            raise PackError(f"{w}: review_interval_days must be an integer from 30 to 3650")
        for g in ("approver_group", "reviewer_group"):
            if t.get(g) is not None and (not isinstance(t[g], str) or not _GROUP.fullmatch(t[g])):
                raise PackError(f"{w}: {g} must be a group name or null")
        seen.add(tier)
        sec = t.get("security_attestation", "off")
        if sec not in ("off", "alert", "block"):
            raise PackError(f"{w}: security_attestation must be off, alert or block")
        out.append(TierPolicy(tier, days, t.get("approver_group"), t.get("reviewer_group"),
                              str(t.get("description") or ""), tuple(docs), sec))
    return tuple(out)


def tier_policy_rows(packs: tuple[RulePack, ...] | None = None) -> list[dict]:
    """One ``tier_policy`` row per pack and tier (without ``loaded_at``)."""
    return [{"pack": p.pack, "pack_version": p.version, "guideline": p.guideline,
             "tier": t.tier, "review_interval_days": t.review_interval_days,
             "approver_group": t.approver_group, "reviewer_group": t.reviewer_group,
             "description": t.description or None,
             "required_documentation": list(t.required_documentation),
             "security_attestation": t.security_attestation}
            for p in (packs or default_packs()) for t in p.tier_policy]


@functools.lru_cache(maxsize=1)
def _control_ids() -> frozenset[str]:
    from osfi_mrm.frameworks.contract import active_control_ids, load_controls

    return frozenset(active_control_ids(load_controls()))


def automated_controls(packs: tuple[RulePack, ...] | None = None) -> set[str]:
    """Control ids that at least one ACTIVE rule evidences: the automated controls."""
    return {c for p in (packs or default_packs()) for r in p.rules if r.status == "active"
            for c in r.controls}


def load_pack(path: str | Path) -> RulePack:
    return parse_pack(yaml.safe_load(Path(path).read_text()))


@functools.lru_cache(maxsize=1)
def default_packs() -> tuple[RulePack, ...]:
    """Every pack shipped in ``osfi_mrm/rules/packs``, sorted by file name."""
    root = resources.files("osfi_mrm.rules") / "packs"
    files = sorted((p for p in root.iterdir() if p.name.endswith((".yaml", ".yml"))),
                   key=lambda p: p.name)
    return tuple(parse_pack(yaml.safe_load(p.read_text())) for p in files)


def all_dimensions(packs: tuple[RulePack, ...] | None = None) -> set[str]:
    return set().union(*(p.dimensions for p in (packs or default_packs())))


# --------------------------------------------------------------------------- evaluation


class _Fields(dict):
    def __missing__(self, key):  # a field absent from the record renders as None
        return None


def _render(template: str, record: dict) -> str:
    return string.Formatter().vformat(template, (), _Fields(record))


def evidence_record(inventory: dict, edges: list[dict], snapshots: list[dict],
                    signoffs: list[dict] | None = None) -> dict:
    record = {k: dsl._plain(v) for k, v in dict(inventory).items()}
    signoffs = [{k: dsl._plain(v) for k, v in dict(dsl._plain(s)).items()} for s in signoffs or []]
    record.update(edges=list(edges), snapshots=list(snapshots), signoffs=signoffs,
                  approval_state=evidence.approval_state(signoffs, record.get("model_version")))
    return record


def evaluate_rule(rule: Rule, record: dict, now: _dt.datetime) -> dict | None:
    if not dsl.evaluate(rule.when, record, now):
        return None
    for o in rule.outcomes:
        if o.when is None or dsl.evaluate(o.when, record, now):
            return {"severity": o.severity, "message": _render(o.message, record),
                    "detail": _render(o.detail, record)}
    return None


def evaluate_packs(record: dict, packs: tuple[RulePack, ...] | None = None,
                   now: _dt.datetime | None = None, include_proposed: bool = False) -> list[dict]:
    """Findings for one evidence record across *packs* (default: the shipped packs)."""
    now = now or _dt.datetime.now(_dt.UTC)
    findings = []
    for pack in packs or default_packs():
        for rule in pack.rules if include_proposed else pack.active():
            hit = evaluate_rule(rule, record, now)
            if hit:
                findings.append({
                    "model_key": record["model_key"], "dimension": rule.dimension, **hit,
                    "rule_id": rule.id, "guideline": pack.guideline,
                    "requirement": rule.requirement,
                })
    return findings


def catalog_rows(packs: tuple[RulePack, ...] | None = None) -> list[dict]:
    """One ``rule_catalog`` row per rule (without ``loaded_at``)."""
    rows = []
    for pack in packs or default_packs():
        for r in pack.rules:
            cite = r.citation
            citation = "; ".join(f"{k} {cite[k]}" for k in sorted(cite)) if cite else None
            rows.append({
                "pack": pack.pack, "pack_version": pack.version, "guideline": pack.guideline,
                "rule_id": r.id, "dimension": r.dimension, "requirement": r.requirement,
                "requirement_title": r.requirement_title or None, "title": r.title,
                "status": r.status, "severities": r.severities, "citation": citation,
                "source": r.source, "controls": list(r.controls),
            })
    return rows
