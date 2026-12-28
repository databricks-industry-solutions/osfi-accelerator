#!/usr/bin/env bash
# Local check: ruff, then the full test suite against a throwaway PostgreSQL when one is installed,
# so the database tests run instead of skipping. No network, no secrets.
set -euo pipefail
cd "$(dirname "$0")/.."

WHY=""
DIR=""
DB="no"
DETAIL=""
fail() { WHY="$1"; exit "$2"; }

# True only when pg_ctl reports not running (exit 3) and the postmaster PID is dead.
server_down() {
  local rc=0 pid=""
  [[ -n "$DIR" && -d "$DIR/data" ]] || return 0
  pg_ctl -D "$DIR/data" status >/dev/null 2>&1 || rc=$?
  [[ $rc -eq 3 ]] || return 1
  [[ -f "$DIR/data/postmaster.pid" ]] || return 0
  pid="$(head -n 1 "$DIR/data/postmaster.pid")"
  ! kill -0 "$pid" 2>/dev/null
}

# Stop only the server started from $DIR: fast, then immediate.
halt_server() {
  server_down && return 0
  pg_ctl -D "$DIR/data" -m fast -w stop >/dev/null 2>&1 || true
  server_down && return 0
  pg_ctl -D "$DIR/data" -m immediate -w stop >/dev/null 2>&1 || true
  server_down
}

# Runs once on every exit. Signals are ignored here so cleanup finishes.
on_exit() {
  local rc=$?
  trap '' INT TERM
  set +e
  if halt_server; then
    [[ -z "$DIR" ]] || rm -rf "$DIR"
  else
    [[ $rc -ne 0 ]] || rc=1
    WHY="${WHY:-postgres did not stop}; kept $DIR (log: $DIR/log)"
  fi
  if [[ $rc -eq 0 ]]; then
    echo "PASS: $DETAIL"
  else
    echo "FAIL: ${WHY:-step failed} (exit $rc)"
  fi
  exit "$rc"
}
trap on_exit EXIT
trap 'WHY="interrupted (INT)"; exit 130' INT
trap 'WHY="terminated (TERM)"; exit 143' TERM

echo "==> ruff check ."
ruff check . || fail "ruff check reported problems" $?

DIR="$(mktemp -d /tmp/pg-check-XXXX)"
if [[ -n "${MRM_TEST_POSTGRES_DSN:-}" ]]; then
  DB="yes (MRM_TEST_POSTGRES_DSN)"
elif command -v initdb >/dev/null && command -v pg_ctl >/dev/null; then
  export LC_ALL=en_US.UTF-8
  initdb -D "$DIR/data" -A trust -U postgres >/dev/null || fail "initdb failed" $?
  PORT="$(python3 -I -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
  pg_ctl -D "$DIR/data" -o "-k $DIR -p $PORT -c listen_addresses=''" -l "$DIR/log" -w start \
    >/dev/null 2>&1 || fail "postgres did not start" $?
  export MRM_TEST_POSTGRES_DSN="host=$DIR port=$PORT dbname=postgres user=postgres"
  DB="yes (throwaway PostgreSQL)"
else
  echo "WARNING: no PostgreSQL (initdb/pg_ctl) on PATH and MRM_TEST_POSTGRES_DSN unset;" \
    "the database tests will skip." >&2
fi

echo "==> python -m pytest -q"
python -m pytest -q -rs --junitxml="$DIR/junit.xml" || fail "pytest exited $?" $?

# pytest's status covers failures, errors and zero collected. The XML gives totals and skips.
TOTALS="$(python3 -I -c '
import sys, xml.etree.ElementTree as ET
suites = list(ET.parse(sys.argv[1]).getroot().iter("testsuite"))
print(sum(int(s.get("tests", 0)) for s in suites), sum(int(s.get("skipped", 0)) for s in suites))
' "$DIR/junit.xml")" || fail "junit XML missing or unreadable" 1
read -r TOTAL SKIPPED <<<"$TOTALS"
if [[ "$SKIPPED" -gt 0 && "$DB" != "no" ]]; then
  fail "$SKIPPED test(s) skipped although a database was available" 1
fi
DETAIL="ruff clean; $((TOTAL - SKIPPED)) not skipped, $SKIPPED skipped; database=$DB"
