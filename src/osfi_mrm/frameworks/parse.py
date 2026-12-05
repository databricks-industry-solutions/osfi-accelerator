"""Parse agent: regulation text -> draft framework map (``osfi-mrm/framework@1``).

The model makes two judgments: what the requirement units are, and which controls each one asks
for. Everything checkable is checked in code afterwards (``ground``):

* an id must be printed in the source: a numbered anchor verbatim, or one of the document's
  headings (headings come from the parser, not from the model);
* a quote must be verbatim; it is only ever trimmed to a verbatim prefix, never repaired;
* every mapped control must come with an evidence phrase copied verbatim from the source, and
  its id must exist in the catalog; otherwise the control is dropped;
* page numbers are located, not trusted; requirement ids are de-duplicated across chunks.

The output is always ``review: draft``; a person approves it by changing that field.

``complete`` is injected (``(system, user) -> str``), so this module has no Databricks
dependency and is tested offline. On Databricks it is
``response_text(w.api_client.do("POST", f"/serving-endpoints/{name}/invocations",
body=request_body(system, user)))``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import PurePath

from osfi_mrm.frameworks.contract import (
    FRAMEWORK_CONTRACT,
    FRAMEWORK_ID,
    MAX_CONTROLS_PER_REQUIREMENT,
    MAX_QUOTE,
    MAX_TITLE,
    ground_quote,
    normalize,
    words,
)

MAX_CHUNK_WORDS = 6000
# A chunk's tool call can take minutes to generate; the SDK's 60 s default read timeout is too short.
MODEL_CALL_TIMEOUT_S = 600
MAX_EVIDENCE = 160
# Source formats the parse job accepts: ai_parse_document formats, plus plain text and markdown.
PARSED_SUFFIXES = (".pdf", ".docx", ".doc", ".pptx", ".ppt", ".png", ".jpg", ".jpeg")
TEXT_SUFFIXES = (".md", ".txt")
SOURCE_SUFFIXES = PARSED_SUFFIXES + TEXT_SUFFIXES

Pages = list[tuple[int, str]]
Headings = dict[int, list[str]]

SYSTEM_PROMPT = """You convert supervisory guidance or an internal policy into a requirement \
register mapped to a fixed catalog of universal model risk management controls.

You receive one excerpt of the document as numbered pages, the headings printed in it, and the \
control catalog. Return the requirement units in the excerpt.

Rules:
1. One entry per requirement unit: the most specific numbered unit (principle, article, \
section or paragraph) or, where the text is not numbered, the most specific heading that sets \
an expectation. Never split one unit into several entries; cover the whole unit in one entry. \
Skip front matter, tables of contents, definitions, footnotes and units that set no expectation.
2. "id" uses only text printed in the document. A numbered unit uses its number as printed \
(e.g. "Principle 2.1", "Article 9", "4.3", "VI"). An unnumbered unit uses its heading copied \
exactly from the HEADINGS list (e.g. "Conceptual Soundness"), without any number. Never invent, \
renumber, abbreviate or reformat an anchor.
3. "quote" is copied character for character from the excerpt: one contiguous span of one or \
two consecutive sentences, at most {max_quote} characters, that best states the unit's \
expectation. Never skip text inside the span, join sentences that are not adjacent, paraphrase, \
or change words. If the sentence is longer than {max_quote} characters, quote its beginning.
4. "controls" lists 0 to {max_controls} catalog controls the unit asks for evidence of. Map a \
control when the unit's text names or requires that evidence, including inside a list item \
(for example an owner, an approval, data lineage, monitoring, or evaluation of AI models). Do \
not map a control the unit only relates to in general terms. Check every unit against each \
control marked [checked automatically]: those drive the gap status shown for each model. For each control give "evidence": \
a phrase of at most {max_evidence} characters copied verbatim from the unit that names that \
evidence. If you cannot copy such a phrase, do not map the control. Use [] when none fits.
5. Submit "requirements" as an array of objects, not as a string. Escape every double \
quotation mark inside a string value as \\"."""


# The agent's output contract. It is requested as a forced tool call: tool arguments come back
# as JSON built by the serving layer. Models still occasionally return the array JSON-encoded
# or with unescaped quotes; ``parse_json``/``loads_lenient`` handle both.
RESPONSE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["requirements"],
    "properties": {"requirements": {"type": "array", "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["id", "title", "quote", "controls"],
        "properties": {
            "id": {"type": "string"},
            "title": {"type": "string"},
            "quote": {"type": "string"},
            "controls": {"type": "array", "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "evidence"],
                "properties": {"id": {"type": "string"}, "evidence": {"type": "string"}},
            }},
        },
    }}},
}
TOOL_NAME = "submit_requirements"


def request_body(system: str, user: str, max_tokens: int = 8000) -> dict:
    """Chat-completions body for a serving endpoint ``/invocations`` call, forcing the tool."""
    return {
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0,
        "max_tokens": max_tokens,
        "tools": [{"type": "function", "function": {
            "name": TOOL_NAME, "description": "Submit the requirement register for the excerpt.",
            "parameters": RESPONSE_SCHEMA}}],
        "tool_choice": {"type": "function", "function": {"name": TOOL_NAME}},
    }


def response_text(response: dict) -> str:
    """The tool-call arguments (JSON text) of a chat-completions response, else its content."""
    try:
        message = response["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as e:
        raise ValueError(f"not a chat-completions response: {str(response)[:300]}") from e
    for call in message.get("tool_calls") or []:
        if call.get("function", {}).get("name") == TOOL_NAME:
            return call["function"]["arguments"]
    return message.get("content") or ""


def system_prompt() -> str:
    return SYSTEM_PROMPT.format(max_quote=MAX_QUOTE, max_controls=MAX_CONTROLS_PER_REQUIREMENT,
                                max_evidence=MAX_EVIDENCE)


def catalog_prompt(controls: list[dict]) -> str:
    return "\n".join(
        f"- {c['id']}{' [checked automatically]' if c.get('automated') else ''}: {c['title']}. "
        f"{' '.join(c['description'].split())}" for c in controls if not c.get("deprecated"))


def chunk_pages(pages: Pages, max_words: int = MAX_CHUNK_WORDS) -> list[Pages]:
    """Group ``(page_number, text)`` pages into page-aligned chunks of at most *max_words*.

    A single page longer than the budget becomes its own chunk.
    """
    chunks: list[Pages] = []
    current: Pages = []
    words = 0
    for page in pages:
        n = len(page[1].split())
        if current and words + n > max_words:
            chunks.append(current)
            current, words = [], 0
        current.append(page)
        words += n
    if current:
        chunks.append(current)
    return chunks


def user_prompt(controls: list[dict], chunk: Pages, headings: Headings | None = None) -> str:
    listed = [h for n, _ in chunk for h in (headings or {}).get(n, [])]
    head = "\n".join(f"- {h}" for h in dict.fromkeys(listed)) or "(none detected)"
    body = "\n\n".join(f"=== PAGE {n} ===\n{text}" for n, text in chunk)
    return (f"CONTROL CATALOG:\n{catalog_prompt(controls)}\n\nHEADINGS:\n{head}\n\n"
            f"EXCERPT:\n{body}")


def text_pages(text: str) -> tuple[Pages, Headings]:
    """Pages and headings of a plain-text or markdown source.

    Form feeds separate pages (one page when there are none); markdown ``#`` lines are headings.
    """
    pages: Pages = []
    headings: Headings = {}
    for n, page in enumerate(text.split("\f"), start=1):
        if not page.strip():
            continue
        pages.append((n, page))
        found = [m.group(1).strip() for m in re.finditer(r"(?m)^#{1,6}\s+(.+?)\s*#*\s*$", page)]
        if found:
            headings[n] = found
    return pages, headings


_CLOSES = re.compile(r'\s*(?:[}\]:]|,\s*["{\[\-\dtfn]|$)')


def _escape_stray_quotes(text: str) -> str:
    """Escape ``"`` characters inside JSON strings that do not close the string.

    Models sometimes copy a source's quotation marks into a string unescaped. Inside a string,
    a ``"`` is taken to close it only when JSON structure follows (``,"``, ``}``, ``]``, ``:``
    or the end); any other ``"`` is escaped. Grounding re-checks every quote afterwards, so a
    wrong repair can only cause a rejection, never an unverified quote.
    """
    out: list[str] = []
    in_str = escaped = False
    for i, ch in enumerate(text):
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                if _CLOSES.match(text, i + 1):
                    in_str = False
                else:
                    out.append("\\")
        elif ch == '"':
            in_str = True
        out.append(ch)
    return "".join(out)


def loads_lenient(text: str):
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return json.loads(_escape_stray_quotes(text))


def parse_json(text: str) -> dict:
    """Parse a model response that should be one JSON object (tolerates code fences and
    unescaped quotation marks inside strings)."""
    text = text.strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("response contains no JSON object")
    return loads_lenient(text[start:end + 1])


_NUMBERING = re.compile(r"^(?:(?:[a-z]{1,2}|\d+)(?:\.\d+)*|[ivxlc]+)[.):]?\s+")


def _token(word: str, norm_text: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(word)}(?!\w)", norm_text) is not None


def heading_titles(headings) -> set[str]:
    """Normalized headings, each also without its leading numbering ("V. MODEL USE" -> both
    "v. model use" and "model use")."""
    out: set[str] = set()
    for h in headings:
        n = normalize(h).rstrip(" .:")
        if n:
            out |= {n, _NUMBERING.sub("", n)}
    return out


def anchor_ok(rid: str, text: str, headings: set[str] | None = None) -> bool:
    """True when a requirement id uses only text printed in the source.

    Accepted: a numbered anchor printed verbatim ("Principle 2.1", "Article 9", "VI"), or a
    heading. With *headings* (from the parser) the heading must be one of them; without, it must
    be printed in *text*.
    """
    norm = normalize(text)
    r = normalize(rid).rstrip(" .:")
    if re.search(r"\d|(?<!\w)[ivxlc]+(?!\w)", r) and _token(r, norm):
        return True
    if headings:
        return r in headings
    return bool(r) and words(r) in words(text)


def _verbatim_prefix(text: str, ok: Callable[[str], bool], min_words: int = 3) -> str:
    """The longest verbatim leading part of *text*: whole sentences first, else whole clauses
    (split at , ; :), never fewer than *min_words* words; "" when nothing qualifies."""
    for pattern in (r"(?<=[.;:!?])\s+", r"(?<=[,;:.!?])\s+"):
        parts = re.split(pattern, text)
        for k in range(len(parts) - 1, 0, -1):
            candidate = " ".join(parts[:k]).rstrip(" ,;:")
            if len(candidate.split()) >= min_words and ok(candidate):
                return candidate
    return ""


def _ground_evidence(phrase: str, text: str) -> str:
    """*phrase* (cut to ``MAX_EVIDENCE``) if verbatim in *text*, else its longest verbatim
    prefix, else ""."""
    if len(phrase) > MAX_EVIDENCE:
        phrase = phrase[:MAX_EVIDENCE + 1].rsplit(" ", 1)[0]
    if ground_quote(phrase, text):
        return phrase
    return _verbatim_prefix(phrase, lambda q: ground_quote(q, text))


def ground(items: list, chunk: Pages, control_ids: set[str], headings: set[str] | None = None
           ) -> tuple[list[dict], list[str]]:
    """Keep requirements whose anchor and quote are grounded in the chunk; return (kept, notes).

    *headings* are the document's normalized headings (``heading_titles``) when the parser
    provides them. A quote may run across a page break. When the full quote is not verbatim
    (typically two sentences that were not adjacent), the longest leading run of its sentences
    that is verbatim is kept instead. ``page`` is where the quote starts. A control is kept only
    when its id is in the catalog and its evidence phrase is verbatim in the chunk; the kept
    phrases become the requirement's ``rationale``. Every change or rejection is noted.
    """
    by_page = dict(chunk)
    chunk_text = "\n".join(t for _, t in chunk)

    def on(n: int) -> str:  # a quote may run across the break onto the next page
        return f"{by_page[n]}\n{by_page.get(n + 1, '')}"

    def locate(q: str) -> int | None:
        return next((n for n, t in chunk if ground_quote(q, t)), None) or next(
            (n for n, _ in chunk if ground_quote(q, on(n))), None)

    kept: list[dict] = []
    notes: list[str] = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            notes.append(f"non-object item {item!r:.60}")
            continue
        rid = " ".join(str(item.get("id") or "").split())[:MAX_TITLE]
        quote = " ".join(str(item.get("quote") or "").split())
        title = " ".join(str(item.get("title") or "").split())[:MAX_TITLE]
        if not rid or not quote or not title:
            notes.append(f"{rid or '?'}: rejected, missing id, title or quote")
            continue
        if not anchor_ok(rid, chunk_text, headings):
            notes.append(f"{rid}: rejected, anchor is not a printed number or heading")
            continue
        if len(quote) > MAX_QUOTE:  # keep a verbatim prefix, cut at a word boundary
            quote = quote[:MAX_QUOTE + 1].rsplit(" ", 1)[0]
        page = locate(quote)
        if page is None:
            quote = _verbatim_prefix(quote, lambda q: locate(q) is not None)
            if quote:
                page = locate(quote)
                notes.append(f"{rid}: quote trimmed to a verbatim prefix")
        if page is None:
            notes.append(f"{rid}: rejected, quote not found verbatim in the source")
            continue
        ctrls: list[str] = []
        evidence: list[str] = []
        for c in item.get("controls") if isinstance(item.get("controls"), list) else []:
            cid = c.get("id") if isinstance(c, dict) else c
            phrase = " ".join(str(c.get("evidence") or "").split()) if isinstance(c, dict) else ""
            if cid not in control_ids:
                notes.append(f"{rid}: dropped unknown control {cid!r}")
            elif not (phrase := _ground_evidence(phrase, chunk_text)):
                notes.append(f"{rid}: dropped {cid}, evidence phrase not verbatim in the source")
            elif cid not in ctrls and len(ctrls) < MAX_CONTROLS_PER_REQUIREMENT:
                ctrls.append(cid)
                evidence.append(f'{cid}: "{phrase}"')
        req = {"id": rid, "title": title, "quote": quote, "page": page, "controls": ctrls}
        if evidence:
            req["rationale"] = "; ".join(evidence)
        kept.append(req)
    return kept, notes


def merge(requirements: list[dict]) -> list[dict]:
    """De-duplicate by id across chunks: first quote wins, controls and their evidence are
    unioned (order kept, at most ``MAX_CONTROLS_PER_REQUIREMENT``)."""
    out: dict[str, dict] = {}
    for r in requirements:
        if r["id"] not in out:
            out[r["id"]] = {**r, "controls": list(r["controls"])}
            continue
        base = out[r["id"]]
        new = [c for c in r["controls"] if c not in base["controls"]]
        new = new[:MAX_CONTROLS_PER_REQUIREMENT - len(base["controls"])]
        if new:
            base["controls"] += new
            extra = [e for e in r.get("rationale", "").split("; ") if e.split(":")[0] in new]
            base["rationale"] = "; ".join(filter(None, [base.get("rationale"), *extra]))
    return list(out.values())


def framework_id_for(filename: str) -> str:
    """The framework id of a source document: its guideline key, the file name without the
    extension (``US_Fed_SR-26-2_Revised-MRM-Guidance_2026.pdf`` ->
    ``US_Fed_SR-26-2_Revised-MRM-Guidance_2026``), as in ``guidelines/MANIFEST.md``."""
    stem = PurePath(filename).stem
    if not FRAMEWORK_ID.fullmatch(stem):
        raise ValueError(f"not a guideline key: {stem!r} (letters, digits, _ . -; 3-121 chars)")
    return stem


def metadata_for(filename: str) -> dict:
    """Best-effort issuer/jurisdiction from a ``<REGION>_<BODY>_...`` filename."""
    parts = PurePath(filename).stem.split("_")
    meta = {"title": PurePath(filename).stem.replace("_", " ")[:MAX_TITLE]}
    if len(parts) >= 3 and re.fullmatch(r"[A-Z]{2,4}", parts[0]):
        meta["jurisdiction"], meta["issuer"] = parts[0], parts[1]
    return meta


def catalog_metadata(row: dict | None) -> dict:
    """Map fields from a ``guideline_catalog`` row (``guidelines/MANIFEST.md``), which beats the
    file-name guess: title, issuer, jurisdiction, effective date and source url."""
    if not row:
        return {}
    meta = {"title": (row.get("title") or "")[:MAX_TITLE] or None,
            "issuer": row.get("regulator"), "jurisdiction": row.get("jurisdiction"),
            "effective_date": row.get("effective")}
    return {k: v for k, v in meta.items() if v}


def parse_framework(
    filename: str,
    pages: Pages,
    controls: list[dict],
    complete: Callable[[str, str], str],
    generated_by: str,
    headings: Headings | None = None,
    max_workers: int = 1,
    max_chunk_words: int = MAX_CHUNK_WORDS,
    strict: bool = False,
) -> tuple[dict, list[str]]:
    """Run the agent over every chunk of *pages*; return (draft framework doc, notes).

    *headings* maps page numbers to the headings the parser found there; when given, ids of
    unnumbered units must use one of them. Chunks are sent concurrently up to *max_workers*.
    A failed model call becomes a note, or with *strict* raises ``ChunkCallError`` after every
    chunk has been attempted (so an idempotent caller never stores a partial map).
    """
    control_ids = {c["id"] for c in controls if not c.get("deprecated")}
    titles = heading_titles(h for hs in (headings or {}).values() for h in hs) or None
    chunks = chunk_pages(pages, max_chunk_words)

    def run(chunk: Pages) -> str:
        return complete(system_prompt(), user_prompt(controls, chunk, headings))

    with ThreadPoolExecutor(max_workers=max(1, max_workers)) as pool:
        responses = list(pool.map(_safe(run), chunks))
    errors = [f"chunk {i}: {e}" for i, (_, e) in enumerate(responses) if e]
    if strict and errors:
        raise ChunkCallError(errors)
    found: list[dict] = []
    notes: list[str] = []
    for i, (chunk, (response, error)) in enumerate(zip(chunks, responses, strict=True)):
        if error:
            notes.append(f"chunk {i}: model call failed ({error})")
            continue
        try:
            items = parse_json(response).get("requirements")
            if isinstance(items, str):  # models sometimes return the array JSON-encoded
                items = loads_lenient(items)
        except (ValueError, AttributeError) as e:  # includes json.JSONDecodeError
            notes.append(f"chunk {i}: unparseable response ({e})")
            continue
        if not isinstance(items, list):
            notes.append(f"chunk {i}: response has no requirements list")
            continue
        kept, chunk_notes = ground(items, chunk, control_ids, titles)
        found += kept
        notes += [f"chunk {i}: {n}" for n in chunk_notes]
    doc = {
        "contract": FRAMEWORK_CONTRACT,
        "framework_id": framework_id_for(filename),
        **metadata_for(filename),
        "source": {"document": PurePath(filename).name},
        "review": "draft",
        "generated_by": generated_by,
        "requirements": merge(found),
    }
    return doc, notes


class ChunkCallError(RuntimeError):
    """One or more model calls failed in strict mode; ``errors`` lists them."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors))


def _safe(fn: Callable[[Pages], str]) -> Callable[[Pages], tuple[str, str | None]]:
    def wrapped(chunk: Pages) -> tuple[str, str | None]:
        try:
            return fn(chunk), None
        except Exception as e:  # noqa: BLE001 # one failed chunk must not lose the others
            return "", f"{type(e).__name__}: {e}"
    return wrapped
