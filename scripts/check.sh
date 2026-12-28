#!/usr/bin/env bash
# Local check: ruff, then the full test suite. Starts a throwaway PostgreSQL when one is installed,
# so the database tests run instead of skipping. Needs no network and no secrets.
set -euo pipefail
cd "$(dirname "$0")/.."

PG_DIR=""
LOG="$(mktemp)"
cleanup() {
  if [[ -n "$PG_DIR" ]]; then
    pg_ctl -D "$PG_DIR/data" stop -m fast >/dev/null 2>&1 || true
    rm -rf "$PG_DIR"
  fi
  rm -f "$LOG"
}
trap cleanup EXIT

echo "==> ruff check ."
ruff check .

DB="no"
if [[ -n "${MRM_TEST_POSTGRES_DSN:-}" ]]; then
  DB="yes (MRM_TEST_POSTGRES_DSN)"
elif command -v initdb >/dev/null && command -v pg_ctl >/dev/null; then
  export LC_ALL=en_US.UTF-8
  PG_DIR="$(mktemp -d /tmp/pgXXXX)"
  PORT="$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
  initdb -D "$PG_DIR/data" -A trust -U postgres >/dev/null
  pg_ctl -D "$PG_DIR/data" -o "-k $PG_DIR -p $PORT -c listen_addresses=''" -l "$PG_DIR/log" -w start >/dev/null
  export MRM_TEST_POSTGRES_DSN="host=$PG_DIR port=$PORT dbname=postgres user=postgres"
  DB="yes (throwaway PostgreSQL)"
else
  echo "WARNING: no PostgreSQL (initdb/pg_ctl) on PATH and MRM_TEST_POSTGRES_DSN unset;" \
    "the database tests will skip." >&2
fi

echo "==> python -m pytest -q"
python -m pytest -q -rs 2>&1 | tee "$LOG"
SUMMARY="$(tail -n 1 "$LOG")"
SKIPPED="$(grep -Eo '[0-9]+ skipped' <<<"$SUMMARY" | grep -Eo '[0-9]+' || echo 0)"

if [[ "$DB" != "no" && "$SKIPPED" != "0" ]]; then
  echo "FAIL: $SKIPPED test(s) skipped although a database was available." >&2
  exit 1
fi
echo "PASS: ruff clean; $SUMMARY; skipped=$SKIPPED; database=$DB"
