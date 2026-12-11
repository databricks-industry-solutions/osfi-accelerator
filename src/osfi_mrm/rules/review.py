"""Explicit human review and export of framework rule candidates; never publish a pack."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from osfi_mrm.config import identifier
from osfi_mrm.rules.candidates import accepted_yaml
from osfi_mrm.rules.pack import rule_errors

TABLE = "IDENTIFIER(:catalog || '.' || :schema || '.rule_candidates')"


def checked_rule(row: dict) -> dict:
    """Acceptance requires valid executable semantics and immutable source evidence."""
    try:
        rule = json.loads(row["rule_json"])
    except (TypeError, ValueError, KeyError) as exc:
        raise ValueError("Candidate rule_json must contain a valid rule object") from exc
    errors = rule_errors(rule)
    if row.get("validation_errors") or errors:
        raise ValueError(f"Candidate has validation errors: {errors or row['validation_errors']}")
    hits = row.get("dry_run_hits")
    if isinstance(hits, bool) or not isinstance(hits, int) or hits < 0:
        raise ValueError("Candidate needs a successful dry run before acceptance")
    sources = rule.get("citation", {}).get("source_snapshots")
    if not sources or not isinstance(sources, list):
        raise ValueError(
            "Candidate needs immutable source snapshots; reload and re-propose legacy sources"
        )
    for source in sources:
        if (
            not isinstance(source, dict)
            or not re.fullmatch(r"[a-f0-9]{64}", str(source.get("source_sha256") or ""))
            or not source.get("content")
            or not source.get("source_locator")
            or not str(source.get("source_snapshot") or "").startswith("/Volumes/")
        ):
            raise ValueError(
                "Candidate source snapshot lacks a SHA256, text, locator or archive path"
            )
    return rule


def review_candidate(
    executor, params: dict, candidate_id: str, decision: str, rationale: str
) -> dict:
    """Compare-and-set a draft decision; database identity records the human reviewer."""
    if decision not in {"accepted", "rejected"}:
        raise ValueError("decision must be accepted or rejected")
    if not isinstance(rationale, str) or not 10 <= len(rationale.strip()) <= 4000:
        raise ValueError("Review rationale must contain 10–4000 characters")
    bound = {**params, "candidate_id": candidate_id}
    rows = executor.run(f"SELECT * FROM {TABLE} WHERE candidate_id = :candidate_id", bound)
    if len(rows) != 1 or rows[0].get("status") != "proposed":
        raise ValueError(
            "Choose exactly one proposed candidate; reviewed candidates remain immutable"
        )
    row = rows[0]
    if decision == "accepted":
        rule = checked_rule(row)
    else:
        try:
            rule = json.loads(row["rule_json"])
        except (ValueError, TypeError):
            rule = None
    # Rationale sits alongside immutable source excerpts in the exported Git citation.
    if isinstance(rule, dict):
        if not isinstance(rule.get("citation"), dict):
            rule["citation"] = {}
        rule.setdefault("citation", {})["review_rationale"] = rationale.strip()
        reviewed_json = json.dumps(rule, sort_keys=True)
    else:
        # Invalid proposals still need a reason for rejection; no executable rule escapes.
        reviewed_json = json.dumps(
            {"rejected_proposal": row.get("rule_json"), "review_rationale": rationale.strip()}
        )
    executor.run(
        f"UPDATE {TABLE} SET status = :decision, reviewed_by = current_user(), "
        "reviewed_at = current_timestamp(), rule_json = :reviewed_json "
        "WHERE candidate_id = :candidate_id AND status = 'proposed' AND rule_json = :expected",
        {
            **bound,
            "decision": decision,
            "reviewed_json": reviewed_json,
            "expected": row["rule_json"],
        },
    )
    result = executor.run(f"SELECT * FROM {TABLE} WHERE candidate_id = :candidate_id", bound)
    if (
        not result
        or result[0].get("status") != decision
        or result[0].get("rule_json") != reviewed_json
    ):
        raise RuntimeError(
            "Concurrent candidate review changed this draft; reload before proceeding"
        )
    return result[0]


def export_candidates(executor, params: dict, guideline: str) -> str:
    rows = executor.run(
        f"SELECT * FROM {TABLE} WHERE guideline = :guideline "
        "AND status = 'accepted' ORDER BY rule_id",
        {**params, "guideline": guideline},
    )
    for row in rows:
        checked_rule(row)
    return accepted_yaml(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("profile", "catalog", "schema", "warehouse-id"):
        parser.add_argument(f"--{option}", required=True)
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list")
    listing.add_argument("--guideline", required=True)
    review = commands.add_parser("review")
    review.add_argument("--candidate-id", required=True)
    review.add_argument("--decision", choices=("accepted", "rejected"), required=True)
    review.add_argument("--rationale", required=True)
    export = commands.add_parser("export")
    export.add_argument("--guideline", required=True)
    export.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    from databricks.sdk import WorkspaceClient
    from mrm_app.sql import SqlExecutor

    params = {
        "catalog": identifier(args.catalog, "catalog"),
        "schema": identifier(args.schema, "schema"),
    }
    executor = SqlExecutor(WorkspaceClient(profile=args.profile), args.warehouse_id)
    if args.command == "list":
        rows = executor.run(
            f"SELECT * FROM {TABLE} WHERE guideline = :guideline ORDER BY proposed_at DESC",
            {**params, "guideline": args.guideline},
        )
        print(json.dumps(rows, indent=2, default=str))
    elif args.command == "review":
        row = review_candidate(executor, params, args.candidate_id, args.decision, args.rationale)
        print(
            json.dumps(
                {
                    key: row.get(key)
                    for key in ("candidate_id", "status", "reviewed_by", "reviewed_at")
                },
                default=str,
            )
        )
    else:
        output = export_candidates(executor, params, args.guideline)
        if not output:
            raise ValueError("No accepted candidates to export")
        args.output.write_text(output)
        print(f"Wrote {args.output}; Git review and active pack publication remain separate")


if __name__ == "__main__":
    main()
