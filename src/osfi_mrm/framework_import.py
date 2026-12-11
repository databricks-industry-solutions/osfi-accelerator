"""Bounded Excel framework import with immutable, human-readable source references."""

from __future__ import annotations

import hashlib
import io
import zipfile
from datetime import UTC, datetime
from xml.etree.ElementTree import ParseError

HEADERS = ("requirement_id", "requirement", "control", "evidence")
MAX_BYTES = 10 * 1024 * 1024
MAX_EXPANDED_BYTES = 50 * 1024 * 1024
MAX_ROWS = 2000
MAX_TEXT = 2 * 1024 * 1024


def source_hash(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def excel_elements(
    content: bytes,
    *,
    guideline: str,
    source_path: str,
    source_snapshot: str,
    modified: datetime,
    now: datetime | None = None,
) -> list[dict]:
    """One requirement section per workbook data row; never evaluate workbook formulas.

    Exact headers may appear in any order. Every nonempty worksheet needs all four.
    Hidden sheets/rows remain source content; no source text silently disappears.
    The original workbook supplies the cell formatting and visual presentation.
    """
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter
    from openpyxl.utils.exceptions import InvalidFileException

    if not content or len(content) > MAX_BYTES:
        raise ValueError("Excel source must contain between 1 byte and 10 MiB")
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            if (
                len(archive.infolist()) > 1000
                or sum(item.file_size for item in archive.infolist()) > MAX_EXPANDED_BYTES
            ):
                raise ValueError("Excel archive exceeds 1000 entries or 50 MiB expanded")
            if any("vbaProject" in item.filename for item in archive.infolist()):
                raise ValueError("Only macro-free .xlsx workbooks are supported")
        workbook = load_workbook(
            io.BytesIO(content), read_only=True, data_only=False, keep_links=False
        )
    except (zipfile.BadZipFile, KeyError, OSError, ParseError, InvalidFileException) as exc:
        raise ValueError("Excel source must be a valid macro-free .xlsx workbook") from exc
    rows, count, text_size = [], 0, 0
    digest = source_hash(content)
    parsed_at = now or datetime.now(UTC)
    try:
        if len(workbook.worksheets) > 20:
            raise ValueError("Excel source exceeds 20 worksheets")
        for sheet in workbook.worksheets:
            # Reject forged sparse dimensions before iterating an unbounded empty grid.
            if (sheet.max_row or 0) > MAX_ROWS + 1 or (sheet.max_column or 0) > 100:
                raise ValueError(f"Worksheet {sheet.title!r} exceeds 2001 rows or 100 columns")
            iterator = sheet.iter_rows()
            header = next(iterator, ())
            names = [str(cell.value).strip() if cell.value is not None else "" for cell in header]
            if not any(names) and not (sheet.max_row or 0) > 1:
                continue
            if any(names.count(name) != 1 for name in HEADERS):
                raise ValueError(f"Worksheet {sheet.title!r} needs unique headers {HEADERS}")
            indices = {name: names.index(name) for name in HEADERS}
            for number, cells in enumerate(iterator, start=2):
                selected = {name: cells[index] for name, index in indices.items()}
                if not any(cell.value is not None for cell in selected.values()):
                    continue
                values = {}
                for name, cell in selected.items():
                    if cell.data_type == "f":
                        raise ValueError(
                            f"Formula at {sheet.title}!{cell.coordinate}: use literal text"
                        )
                    value = str(cell.value).strip() if cell.value is not None else ""
                    if not value or len(value) > 4000:
                        raise ValueError(
                            f"{sheet.title}!{cell.coordinate} needs 1–4000 text characters"
                        )
                    values[name] = value
                count += 1
                text_size += sum(len(value.encode("utf-8")) for value in values.values())
                if count > MAX_ROWS or text_size > MAX_TEXT:
                    raise ValueError("Excel source exceeds 2000 requirements or 2 MiB source text")
                addresses = [
                    f"{get_column_letter(index + 1)}{number}" for index in indices.values()
                ]
                locator = f"{sheet.title}!" + ",".join(addresses)
                base = {
                    "guideline": guideline,
                    "page_id": None,
                    "x1": None,
                    "y1": None,
                    "x2": None,
                    "y2": None,
                    "image_uri": None,
                    "source_path": source_path,
                    "source_modified": modified,
                    "parsed_at": parsed_at,
                    "source_sha256": digest,
                    "source_locator": locator,
                    "source_snapshot": source_snapshot,
                }
                rows.append(
                    {
                        **base,
                        "element_id": len(rows),
                        "element_type": "section_header",
                        "content": f"{sheet.title} row {number}: {values['requirement_id']}",
                    }
                )
                rows.append(
                    {
                        **base,
                        "element_id": len(rows),
                        "element_type": "paragraph",
                        "content": "\n".join(f"{name}: {values[name]}" for name in HEADERS),
                    }
                )
    finally:
        workbook.close()
    if not rows:
        raise ValueError("Excel source contains no complete requirement rows")
    return rows
