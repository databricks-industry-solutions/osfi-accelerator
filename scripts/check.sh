#!/usr/bin/env bash
# Local check: ruff, then the full test suite. Uses a throwaway PostgreSQL when one is installed,
# so the database tests run instead of skipping. No network, no secrets.
set -euo pipefail
cd "$(dirname "$0")/.."

TMP="$(mktemp -d)"
PG_DIR=""
DB="no"
STEP="setup"
WHY=""
DETAIL=""

fail() { WHY="$1"; exit "$2"; }

# Down only when pg_ctl reports not running (exit 3) and the PID in postmaster.pid is not alive.
server_down() {
  local rc=0 pid=""
  [[ -n "$PG_DIR" && -d "$PG_DIR/data" ]] || return 0
  pg_ctl -D "$PG_DIR/data" status >/dev/null 2>&1 || rc=$?
  [[ $rc -eq 3 ]] || return 1
  [[ -f "$PG_DIR/data/postmaster.pid" ]] || return 0
  pid="$(head -n 1 "$PG_DIR/data/postmaster.pid")"
  ! kill -0 "$pid" 2>/dev/null
}

# Stop fast, then immediate; succeed only once the server is confirmed down.
halt_server() {
  server_down && return 0
  pg_ctl -D "$PG_DIR/data" -m fast -w stop >/dev/null 2>&1 || true
  server_down && return 0
  pg_ctl -D "$PG_DIR/data" -m immediate -w stop >/dev/null 2>&1 || true
  server_down
}

# Start on a free port; if pg_ctl start fails, stop any half-started server and retry once.
start_server() {
  local port
  for _ in 1 2; do
    port="$(python3 -I -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
    if pg_ctl -D "$PG_DIR/data" -o "-k $PG_DIR -p $port -c listen_addresses=''" -l "$PG_DIR/log" -w start >/dev/null 2>&1; then
      export MRM_TEST_POSTGRES_DSN="host=$PG_DIR port=$port dbname=postgres user=postgres"
      return 0
    fi
    halt_server || return 1
  done
  return 1
}

# The only cleanup path: runs once on every exit, and always prints one PASS or FAIL line.
on_exit() {
  local rc=$?
  set +e
  if halt_server; then
    [[ -z "$PG_DIR" ]] || rm -rf "$PG_DIR"
  else
    [[ $rc -ne 0 ]] || rc=1
    WHY="${WHY:-postgres did not stop}; kept $PG_DIR (log: $PG_DIR/log)"
  fi
  rm -rf "$TMP"
  if [[ $rc -eq 0 ]]; then
    echo "PASS: $DETAIL"
  else
    echo "FAIL: ${WHY:-step $STEP failed} (exit $rc)"
  fi
  exit "$rc"
}
trap on_exit EXIT
trap 'WHY="interrupted (INT)"; exit 130' INT
trap 'WHY="terminated (TERM)"; exit 143' TERM

if [[ -n "${MRM_TEST_POSTGRES_DSN:-}" ]]; then
  DB="yes (MRM_TEST_POSTGRES_DSN)"
elif command -v initdb >/dev/null && command -v pg_ctl >/dev/null; then
  export LC_ALL=en_US.UTF-8
  PG_DIR="$(mktemp -d /tmp/pgXXXX)"
  STEP="postgres start"
  initdb -D "$PG_DIR/data" -A trust -U postgres >/dev/null || fail "initdb failed" $?
  start_server || fail "postgres did not start after two attempts" 1
  DB="yes (throwaway PostgreSQL)"
else
  echo "WARNING: no PostgreSQL (initdb/pg_ctl) on PATH and MRM_TEST_POSTGRES_DSN unset;" \
    "the database tests will skip." >&2
fi

STEP="ruff"
echo "==> ruff check ."
ruff check . || fail "ruff check reported problems" $?

STEP="pytest"
echo "==> python -m pytest -q"
PYTEST_RC=0
python -m pytest -q -rs --junitxml="$TMP/junit.xml" 2>&1 | tee "$TMP/pytest.log" || PYTEST_RC=$?
[[ $PYTEST_RC -eq 0 ]] || fail "pytest exited $PYTEST_RC" "$PYTEST_RC"

# Counts come from this run's junit XML. A missing or unparsable file fails the check.
COUNTS="$(python3 -I -c '
import sys, xml.etree.ElementTree as ET
suites = list(ET.parse(sys.argv[1]).getroot().iter("testsuite"))
if not suites:
    raise SystemExit(1)
print(*(sum(int(s.get(k, 0)) for s in suites) for k in ("tests", "failures", "errors", "skipped")))
' "$TMP/junit.xml")" || fail "junit XML missing or unreadable" 1
read -r TOTAL FAILED ERRORS SKIPPED <<<"$COUNTS"
[[ "$TOTAL" -gt 0 ]] || fail "no tests were collected" 1
[[ "$FAILED" -eq 0 && "$ERRORS" -eq 0 ]] || fail "junit reports failures or errors" 1
if [[ "$SKIPPED" -gt 0 && "$DB" != "no" ]]; then
  fail "$SKIPPED test(s) skipped although a database was available" 1
fi
DETAIL="ruff clean; $((TOTAL - SKIPPED)) passed, $SKIPPED skipped; database=$DB"
