"""Per-section evidence-pack guidance, read once from ``guidance.md``.

The file is plain markdown so it is easy to edit: each section starts with
``## <section_id> | <Header>`` and its paragraphs follow.
"""

from __future__ import annotations

import functools
import re
from pathlib import Path

GUIDANCE_FILE = Path(__file__).with_name("guidance.md")
_HEAD = re.compile(r"^##\s+([a-z][a-z0-9_]*)\s*\|\s*(.+?)\s*$")


def parse(text: str) -> dict[str, dict]:
    """``{section_id: {"header": str, "text": str}}`` from the markdown."""
    out: dict[str, dict] = {}
    current = None
    for line in (text or "").splitlines():
        m = _HEAD.match(line)
        if m:
            current = {"header": m.group(2), "lines": []}
            out[m.group(1)] = current
        elif current is not None:
            current["lines"].append(line)
    return {k: {"header": v["header"], "text": "\n".join(v["lines"]).strip()}
            for k, v in out.items()}


@functools.lru_cache(maxsize=1)
def sections() -> dict[str, dict]:
    return parse(GUIDANCE_FILE.read_text(encoding="utf-8"))
