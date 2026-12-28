"""Fail if anything workspace-, customer- or person-specific is in the tracked tree."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKIP_FILES = {"uv.lock", "tests/test_public_safety.py"}
# Nothing is skipped by prefix: every tracked path, including .github/, is scanned.
SKIP_PREFIXES: tuple[str, ...] = ()
SKIP_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico", ".woff", ".woff2")
ALLOWED_EMAILS = {"bugbounty@databricks.com", "no-reply@databricks.com"}
# A full 40-hex commit SHA pinned in a workflow `uses:` line is not an ID. Only the SHA itself is
# exempt, and only from the hex-ID patterns below; anything else on the line is still scanned.
WORKFLOW_DIR = ".github/workflows/"
HEX_ID_PATTERNS = {"warehouse id (16 hex)", "space/object id (32 hex)"}
PINNED_SHA = re.compile(
    r"^\s*(?:-\s+)?uses:\s+[\w.-]+/[\w.-]+@([0-9a-f]{40})(?=\s|$)", re.IGNORECASE
)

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


def _in_pinned_sha(name: str, path: str, line: str, start: int, end: int) -> bool:
    """True only when the match [start, end) lies inside the 40-hex SHA of a workflow `uses:` pin."""
    if name not in HEX_ID_PATTERNS or not path.startswith(WORKFLOW_DIR):
        return False
    pin = PINNED_SHA.match(line)
    return pin is not None and pin.start(1) <= start and end <= pin.end(1)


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
                if _in_pinned_sha(name, f, line, m.start(), m.end()):
                    continue
                hits.append(f"{f}:{n}: {value}")
    return hits


@pytest.mark.parametrize("name", list(PATTERNS))
def test_no_identifying_content(name):
    hits = _hits(name, PATTERNS[name])
    assert hits == [], f"{name}:\n" + "\n".join(hits)


SHA = "0123456789abcdef0123456789abcdef01234567"


@pytest.mark.parametrize(
    ("name", "path", "line", "flagged"),
    [
        # The pinned SHA itself is exempt from the hex-ID patterns.
        (
            "warehouse id (16 hex)",
            ".github/workflows/tests.yml",
            f"        uses: actions/checkout@{SHA} # v7.0.1",
            False,
        ),
        (
            "space/object id (32 hex)",
            ".github/workflows/tests.yml",
            f"      - uses: actions/setup-python@{SHA}",
            False,
        ),
        # A 16- or 32-hex ID elsewhere in a workflow file is still flagged.
        (
            "warehouse id (16 hex)",
            ".github/workflows/tests.yml",
            "      run: echo 0123456789abcdef",
            True,
        ),
        (
            "space/object id (32 hex)",
            ".github/workflows/tests.yml",
            "      run: echo 0123456789abcdef0123456789abcdef",
            True,
        ),
        # A hex ID in a comment on a pinned line is not the SHA, so it is flagged.
        (
            "warehouse id (16 hex)",
            ".github/workflows/tests.yml",
            f"        uses: actions/checkout@{SHA} # id 0123456789abcdef",
            True,
        ),
        # Only workflow `uses:` pins are exempt; the same line elsewhere is flagged.
        (
            "space/object id (32 hex)",
            "docs/notes.md",
            f"        uses: actions/checkout@{SHA}",
            True,
        ),
        ("warehouse id (16 hex)", ".github/workflows/tests.yml", f"      run: echo {SHA}", True),
        # Non-hex-ID patterns are never exempted by this rule.
        (
            "email",
            ".github/workflows/tests.yml",
            f"        uses: actions/checkout@{SHA} # ops@example.com",
            True,
        ),
    ],
)
def test_workflow_sha_exemption_is_narrow(name, path, line, flagged):
    pattern = PATTERNS[name]
    hits = [
        m
        for m in pattern.finditer(line)
        if not _in_pinned_sha(name, path, line, m.start(), m.end())
    ]
    assert bool(hits) is flagged
