"""Which tables' monitors count as a model's monitoring evidence."""

from __future__ import annotations

from osfi_mrm import tags


def declared_monitored_tables(*tag_dicts: dict | None) -> list[str]:
    """Fully qualified tables a model declares in ``mrm_monitored_tables`` (first tag wins)."""
    return tags.split_list(tags.first("monitored_tables", *tag_dicts))
