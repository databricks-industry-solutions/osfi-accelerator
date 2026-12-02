"""Citation highlighting: draw a cited element's bounding box on its rendered page image.

The guideline loader stores, for every parsed element, its page image (``image_uri``, a
``/Volumes/...`` PNG written by ``ai_parse_document``) and its bounding box in that image's own
pixel space. Highlighting a citation is therefore: look up the element, read the page image as the
signed-in user (Files API), and draw the box. No PDF and no coordinate scaling are involved.
"""

from __future__ import annotations

import io
import re

GUIDELINE_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{2,120}$")
LAVA = (255, 54, 33)


class CitationError(Exception):
    """Bad input (400) or nothing to highlight (404)."""

    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


def parse_args(guideline: str | None, element_id: str | None) -> tuple[str, int]:
    if not guideline or not GUIDELINE_KEY.fullmatch(guideline):
        raise CitationError("guideline must be a guideline key from the catalog", 400)
    try:
        eid = int(element_id)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise CitationError("element_id must be an integer", 400) from None
    if eid < 0:
        raise CitationError("element_id must be an integer", 400)
    return guideline, eid


def _read_bytes(client, path: str) -> bytes:
    resp = client.files.download(path)
    body = resp.contents
    return body.read() if hasattr(body, "read") else bytes(body or b"")


def highlight(image: bytes, box: tuple[int, int, int, int]) -> bytes:
    """PNG bytes of *image* with *box* (x1, y1, x2, y2) outlined and lightly shaded."""
    from PIL import Image, ImageDraw  # lazy: only when a citation is opened

    base = Image.open(io.BytesIO(image)).convert("RGBA")
    x1, y1, x2, y2 = box
    x1, x2 = sorted((max(0, x1), min(base.width, x2)))
    y1, y2 = sorted((max(0, y1), min(base.height, y2)))
    pad = 4
    overlay = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    draw.rectangle((x1 - pad, y1 - pad, x2 + pad, y2 + pad), fill=(*LAVA, 40),
                   outline=(*LAVA, 255), width=4)
    out = io.BytesIO()
    Image.alpha_composite(base, overlay).convert("RGB").save(out, format="PNG")
    return out.getvalue()


def render(element: dict | None, client) -> bytes:
    """The highlighted page for one ``guideline_elements`` row."""
    if not element:
        raise CitationError("No such element in the guideline corpus", 404)
    uri = element.get("image_uri")
    coords = [element.get(k) for k in ("x1", "y1", "x2", "y2")]
    if not uri or not str(uri).startswith("/Volumes/") or any(c is None for c in coords):
        raise CitationError("This element has no page image; re-run load guidelines", 404)
    return highlight(_read_bytes(client, str(uri)), tuple(int(c) for c in coords))
