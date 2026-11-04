"""Fail if anything workspace-, customer- or person-specific is in the tracked tree."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKIP_FILES = {"uv.lock", "apps/mrm-registry/package-lock.json", "tests/test_public_safety.py"}
# Nothing is skipped by prefix: every tracked path, including .github/, is scanned.
SKIP_PREFIXES: tuple[str, ...] = ()
SKIP_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".woff", ".woff2")
ALLOWED_EMAILS = {"bugbounty@databricks.com", "no-reply@databricks.com"}

PATTERNS = {
    "workspace host": re.compile(
        r"[a-z0-9-]+\.(cloud\.databricks\.com|azuredatabricks\.net|gcp\.databricks\.com"
        r"|databricksapps\.com)",
        re.IGNORECASE,
    ),
    # No word boundaries: an id glued to other text ("wh_<id>", "<id>abc") must still match.
    "warehouse id (16 hex)": re.compile(r"[0-9a-f]{16}", re.IGNORECASE),
    "space/object id (32 hex)": re.compile(r"[0-9a-f]{32}", re.IGNORECASE),
    "user home path": re.compile(r"/(Workspace/)?Users/[A-Za-z0-9._%+-]+"),
    "dev-mode user prefix": re.compile(r"\bdev_[a-z]+_[a-z]+_"),
    # TLD must start with a letter so npm version specs (pkg@7.1.14) are not flagged.
    "email": re.compile(r"[\w.+-]+@[\w-]+\.[A-Za-z][\w.-]*"),
    "deny-listed name": re.compile(
        r"\b(cmhc|scotia\w*|canada life|manulife|sun life|desjardins|cibc|bmo|rbc|"
        r"td bank|patrick|labelle|sharath|mckean|fevm|we3nfd|classic_stable|e2-demo)\b",
        re.IGNORECASE,
    ),
}


def _files() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True)
    return [
        f
        for f in out.stdout.splitlines()
        if f not in SKIP_FILES
        and not f.startswith(SKIP_PREFIXES)
        and not f.endswith(SKIP_SUFFIXES)
        and (ROOT / f).is_file()
    ]


def _hits(name: str, pattern: re.Pattern) -> list[str]:
    hits = []
    for f in _files():
        try:
            lines = (ROOT / f).read_text().splitlines()
        except UnicodeDecodeError:
            continue
        for n, line in enumerate(lines, 1):
            for m in pattern.finditer(line):
                value = m.group(0)
                if name == "email" and value in ALLOWED_EMAILS:
                    continue
                hits.append(f"{f}:{n}: {value}")
    return hits


@pytest.mark.parametrize("name", list(PATTERNS))
def test_no_identifying_content(name):
    hits = _hits(name, PATTERNS[name])
    assert hits == [], f"{name}:\n" + "\n".join(hits)
