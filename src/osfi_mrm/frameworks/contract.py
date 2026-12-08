"""The control and framework contracts (pure, stdlib + PyYAML).

Two documents, both YAML:

* the **control catalog** (``controls.yaml`` in this package, contract ``osfi-mrm/controls@1``):
  universal, regulation-neutral controls. Rule-pack rules name the controls they evidence
  (``controls:`` on a rule), so a control is *automated* when an active rule names it;
* a **framework map** (contract ``osfi-mrm/framework@1``): one regulation or internal policy, its
  requirements, and the control ids each requirement maps to. Written by people or by the parse
  agent, stored in the ``frameworks`` volume. ``framework_id`` is the guideline key
  (``guidelines/MANIFEST.md``), so a map joins to rule packs, pre-validation and the corpus.

``validate_framework`` is the single gate every map passes before it is loaded, whoever wrote it.
"""

from __future__ import annotations

import re
import unicodedata
from importlib import resources

import yaml

CONTROLS_CONTRACT = "osfi-mrm/controls@1"
FRAMEWORK_CONTRACT = "osfi-mrm/framework@1"
DOMAINS = ("governance", "data", "development", "testing", "validation", "fairness")
STAGES = ("development", "validation", "production")
REVIEW = ("draft", "approved")
# The guideline key (osfi_mrm.guidelines._KEY): the PDF file name without ``.pdf``.
FRAMEWORK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{2,120}$")
CONTROL_ID = re.compile(r"^[a-z]+\.[a-z][a-z0-9_]*$")
MAX_QUOTE = 400
MAX_CONTROLS_PER_REQUIREMENT = 10
MAX_TITLE = 160
_REQUIRED_TOP = ("contract", "framework_id", "title", "source", "review", "requirements")
_ALLOWED_TOP = {*_REQUIRED_TOP, "issuer", "jurisdiction", "version", "effective_date",
                "generated_by", "reviewed_by", "reviewed_at"}
_ALLOWED_CONTROL = {"id", "domain", "stage", "title", "description", "deprecated"}
_ALLOWED_REQ = {"id", "title", "quote", "page", "controls", "rationale"}


class ContractError(ValueError):
    """A document violates its contract; ``errors`` lists every violation found."""

    def __init__(self, what: str, errors: list[str]):
        self.errors = errors
        super().__init__(f"{what}: " + "; ".join(errors))


def _str(value, *, max_len: int | None = None) -> bool:
    return isinstance(value, str) and value.strip() != "" and (
        max_len is None or len(value) <= max_len)


def validate_controls(doc: dict) -> list[dict]:
    """Return the control list from a catalog document, or raise ``ContractError``."""
    errors: list[str] = []
    if doc.get("contract") != CONTROLS_CONTRACT:
        errors.append(f"contract must be {CONTROLS_CONTRACT!r}")
    controls = doc.get("controls") or []
    seen: set[str] = set()
    for i, c in enumerate(controls):
        cid = c.get("id")
        where = f"controls[{i}] {cid!r}"
        if not (isinstance(cid, str) and CONTROL_ID.fullmatch(cid)):
            errors.append(f"{where}: id must match {CONTROL_ID.pattern}")
            continue
        if cid in seen:
            errors.append(f"{where}: duplicate id")
        seen.add(cid)
        if c.get("domain") not in DOMAINS or cid.split(".")[0] != c.get("domain"):
            errors.append(f"{where}: domain must be one of {DOMAINS} and prefix the id")
        if c.get("stage") not in STAGES:
            errors.append(f"{where}: stage must be one of {STAGES}")
        for field in ("title", "description"):
            if not _str(c.get(field)):
                errors.append(f"{where}: {field} is required")
        for key in sorted(set(c) - _ALLOWED_CONTROL):
            errors.append(f"{where}: unknown field {key}")
    if not controls:
        errors.append("controls is empty")
    if errors:
        raise ContractError("control catalog", errors)
    return controls


def load_controls() -> list[dict]:
    """The packaged control catalog, validated."""
    text = resources.files("osfi_mrm.frameworks").joinpath("controls.yaml").read_text("utf-8")
    return validate_controls(yaml.safe_load(text))


def active_control_ids(controls: list[dict]) -> set[str]:
    return {c["id"] for c in controls if not c.get("deprecated")}


def with_automation(controls: list[dict], automated: set[str]) -> list[dict]:
    """*controls* with ``automated`` set from the ids active rules name (rule packs).

    The parse agent sees the flag (``catalog_prompt``), so it is part of the content key: a rule
    that starts evidencing a new control changes the key, as it should."""
    return [{**c, "automated": c["id"] in automated} for c in controls]


def validate_framework(doc: dict, control_ids: set[str]) -> dict:
    """Return *doc* if it satisfies ``osfi-mrm/framework@1``, else raise ``ContractError``.

    Structural rules only; quote grounding against the source text is ``ground_quote``'s job,
    because a hand-written map may not have its source document available.
    """
    errors: list[str] = []
    if not isinstance(doc, dict):
        raise ContractError("framework", ["document must be a mapping"])
    fid = doc.get("framework_id")
    what = f"framework {fid!r}"
    for key in _REQUIRED_TOP:
        if key not in doc:
            errors.append(f"missing {key}")
    for key in sorted(set(doc) - _ALLOWED_TOP):
        errors.append(f"unknown field {key}")
    if doc.get("contract") != FRAMEWORK_CONTRACT:
        errors.append(f"contract must be {FRAMEWORK_CONTRACT!r}")
    if not (isinstance(fid, str) and FRAMEWORK_ID.fullmatch(fid)):
        errors.append(f"framework_id must match {FRAMEWORK_ID.pattern}")
    if not _str(doc.get("title"), max_len=MAX_TITLE):
        errors.append(f"title is required (<= {MAX_TITLE} chars)")
    if doc.get("review") not in REVIEW:
        errors.append(f"review must be one of {REVIEW}")
    elif doc["review"] == "approved":
        # An approved map is audit evidence: who reviewed it and when must be on the record.
        if not _str(doc.get("reviewed_by")):
            errors.append("an approved map needs reviewed_by")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(doc.get("reviewed_at") or "")):
            errors.append("an approved map needs reviewed_at (YYYY-MM-DD)")
    source = doc.get("source")
    if not (isinstance(source, dict) and (_str(source.get("document")) or _str(source.get("url")))):
        errors.append("source needs a document filename or a url")
    reqs = doc.get("requirements")
    if not isinstance(reqs, list) or not reqs:
        errors.append("requirements must be a non-empty list")
        reqs = []
    seen: set[str] = set()
    for i, r in enumerate(reqs):
        rid = r.get("id") if isinstance(r, dict) else None
        where = f"requirements[{i}] {rid!r}"
        if not isinstance(r, dict):
            errors.append(f"{where}: must be a mapping")
            continue
        for key in sorted(set(r) - _ALLOWED_REQ):
            errors.append(f"{where}: unknown field {key}")
        if not _str(rid, max_len=MAX_TITLE):
            errors.append(f"{where}: id is required")
        elif rid in seen:
            errors.append(f"{where}: duplicate id")
        seen.add(rid)
        if not _str(r.get("title"), max_len=MAX_TITLE):
            errors.append(f"{where}: title is required (<= {MAX_TITLE} chars)")
        if not _str(r.get("quote"), max_len=MAX_QUOTE):
            errors.append(f"{where}: quote is required (<= {MAX_QUOTE} chars)")
        page = r.get("page")
        if page is not None and not (isinstance(page, int) and page >= 1):
            errors.append(f"{where}: page must be a positive integer")
        ctrls = r.get("controls")
        if not isinstance(ctrls, list):
            errors.append(f"{where}: controls must be a list (empty when nothing maps)")
            continue
        unknown = [c for c in ctrls if c not in control_ids]
        if unknown:
            errors.append(f"{where}: unknown control ids {unknown}")
        if len(set(ctrls)) != len(ctrls):
            errors.append(f"{where}: duplicate control ids")
        if len(ctrls) > MAX_CONTROLS_PER_REQUIREMENT:
            errors.append(f"{where}: at most {MAX_CONTROLS_PER_REQUIREMENT} controls")
    if errors:
        raise ContractError(what, errors)
    return doc


_DASHES = dict.fromkeys(map(ord, "‐‑‒–—−"), "-")
_QUOTES = {ord("‘"): "'", ord("’"): "'", ord("“"): '"', ord("”"): '"'}


def normalize(text: str) -> str:
    """Normalize text so a verbatim quote matches across PDF extractors.

    NFKC, unified dashes and quotes, private-use glyphs (PDF bullets) dropped, a hyphen split
    across a line break rejoined, whitespace collapsed, casefolded.
    """
    text = unicodedata.normalize("NFKC", text).translate(_DASHES).translate(_QUOTES)
    text = "".join(" " if unicodedata.category(ch) == "Co" else ch for ch in text)
    text = re.sub(r"-\s*\n\s*", "-", text)
    return re.sub(r"\s+", " ", text).strip().casefold()


# Han, kana, Hangul and CJK compatibility ranges: scripts written without spaces between words.
_CJK = "\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\uff66-\uff9f\uac00-\ud7af"
_CJK_GAP = re.compile(rf"(?<=[{_CJK}])\s+(?=[{_CJK}])")


def words(text: str) -> str:
    """The normalized word sequence of *text*: punctuation, bullets and layout removed.

    Whitespace between two CJK characters is layout (a PDF wraps Japanese or Chinese lines in
    the middle of a word), not a word boundary, so it is removed before splitting.
    """
    return " ".join(re.findall(r"\w+", _CJK_GAP.sub("", normalize(text))))


def ground_quote(quote: str, source_text: str) -> bool:
    """True when *quote* is verbatim in *source_text*, word for word and in order.

    Punctuation and layout are ignored (a bulleted list quoted with commas still matches), but
    every word must be present, contiguous and unchanged.
    """
    q = words(quote)
    return bool(q) and q in words(source_text)
