"""scripts/cleanup.sh against a stub `databricks` CLI that records its calls."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

STUB = """#!/bin/bash
echo "$*" >> "$CALLS"
if [[ "$1 $2" == "bundle run" && "$TEARDOWN_FAILS" == 1 ]]; then exit 1; fi
exit 0
"""


def _run(tmp_path, args, reply="y\n", teardown_fails=False):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    stub = bin_dir / "databricks"
    stub.write_text(STUB)
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    calls = tmp_path / "calls.txt"
    calls.write_text("")
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "CALLS": str(calls),
           "TEARDOWN_FAILS": "1" if teardown_fails else "0"}
    proc = subprocess.run(["bash", str(ROOT / "scripts" / "cleanup.sh"), *args], input=reply,
                          capture_output=True, text=True, env=env, check=False)
    return proc, calls.read_text().splitlines()


ARGS = ["--var", "catalog=c", "-p", "prof"]


def test_cleanup_runs_teardown_then_auto_approved_destroy(tmp_path):
    proc, calls = _run(tmp_path, ARGS)
    assert proc.returncode == 0, proc.stderr
    assert calls == ["bundle summary --var catalog=c -p prof",
                     "bundle run mrm_teardown --var catalog=c -p prof",
                     "bundle destroy --auto-approve --var catalog=c -p prof"]


def test_cleanup_stops_when_teardown_fails(tmp_path):
    proc, calls = _run(tmp_path, ARGS, teardown_fails=True)
    assert proc.returncode == 1
    assert calls == ["bundle summary --var catalog=c -p prof",
                     "bundle run mrm_teardown --var catalog=c -p prof"]
    assert proc.stderr.splitlines()[0] == (
        "[ERROR] mrm_teardown failed (it may have partly run); bundle destroy was not run.")


def test_cleanup_force_destroys_after_failed_teardown(tmp_path):
    proc, calls = _run(tmp_path, ["--force", *ARGS], teardown_fails=True)
    assert proc.returncode == 0, proc.stderr
    assert calls[-1] == "bundle destroy --auto-approve --var catalog=c -p prof"


@pytest.mark.parametrize("reply", ["n\n", ""])
def test_cleanup_cancelled_without_confirmation(tmp_path, reply):
    proc, calls = _run(tmp_path, ARGS, reply=reply)
    assert proc.returncode == 0
    assert calls == ["bundle summary --var catalog=c -p prof"]
    assert proc.stdout.splitlines()[-1] == "[INFO] Cleanup cancelled"


def test_cleanup_output_has_no_emoji():
    text = (ROOT / "scripts" / "cleanup.sh").read_text()
    assert [c for c in text if ord(c) > 0x2000] == []
